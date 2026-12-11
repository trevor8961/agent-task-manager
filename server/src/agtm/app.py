"""HTTP API + static dashboard (v0.1 trial: host-run, human ops + read views).

Run: uvicorn agtm.app:app --port 7847
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agtm import queries, service
from agtm.db import bootstrap, session
from agtm.domain.states import Actor, DomainError

_WEB_DIR = Path(__file__).resolve().parents[2] / "web_static"

_STATE: dict = {"user_id": None}


@asynccontextmanager
async def lifespan(app: FastAPI):
    _STATE["user_id"] = await bootstrap()
    yield


app = FastAPI(title="AgentTaskManager", version="0.1.0", lifespan=lifespan)


async def _human_ctx() -> service.CallCtx:
    if _STATE["user_id"] is None:
        _STATE["user_id"] = await bootstrap()
    return service.CallCtx(user_id=_STATE["user_id"], type=Actor.HUMAN)


def _fail(e: DomainError) -> None:
    raise HTTPException(status_code=400, detail={"code": e.code, "message": e.message})


# ---------- models ----------


class TaskIn(BaseModel):
    title: str = Field(min_length=1)
    description: str = ""
    priority: int = Field(default=2, ge=0, le=2)
    work_dir: str | None = None
    due_at: str | None = None
    tags: list[str] = Field(default_factory=list)


class TaskPatch(BaseModel):
    title: str | None = None
    description: str | None = None
    priority: int | None = Field(default=None, ge=0, le=2)
    work_dir: str | None = None
    due_at: str | None = None
    tags: list[str] | None = None


class ReasonIn(BaseModel):
    reason: str = Field(min_length=1)


# ---------- task routes ----------


@app.get("/api/tasks")
async def list_tasks(
    status: str | None = None, tag: str | None = None, q: str | None = None,
    limit: int = 50,
):
    async with session() as conn:
        return await queries.task_list(conn, status=status, tag=tag, q=q, limit=limit)


@app.post("/api/tasks", status_code=201)
async def create_task(body: TaskIn):
    try:
        async with session() as conn:
            tid = await service.create_task_human(
                conn, await _human_ctx(), body.title, body.description, body.work_dir,
                body.priority, body.due_at, body.tags,
            )
    except DomainError as e:
        _fail(e)
    return {"id": tid.hex()}


@app.get("/api/tasks/{task_id}")
async def task_detail(task_id: str):
    async with session() as conn:
        detail = await queries.task_detail(conn, bytes.fromhex(task_id))
    if detail is None:
        raise HTTPException(status_code=404, detail="task not found")
    return detail


@app.patch("/api/tasks/{task_id}")
async def update_task(task_id: str, body: TaskPatch):
    try:
        async with session() as conn:
            await service.update_task_human(
                conn, await _human_ctx(), bytes.fromhex(task_id), body.title,
                body.description, body.priority, body.due_at, body.work_dir, body.tags,
            )
    except DomainError as e:
        _fail(e)
    return {"ok": True}


@app.post("/api/tasks/{task_id}/cancel")
async def cancel_task(task_id: str, body: ReasonIn):
    try:
        async with session() as conn:
            await service.cancel_task(
                conn, bytes.fromhex(task_id), body.reason, await _human_ctx()
            )
    except DomainError as e:
        _fail(e)
    return {"ok": True}


# ---------- checkpoint curation (R-08, human-only) ----------


@app.post("/api/tasks/{task_id}/checkpoints/{cid}/mark-faulty")
async def mark_faulty(task_id: str, cid: str):
    try:
        uid = (await _human_ctx()).user_id
        async with session() as conn:
            await service.mark_checkpoint_faulty(
                conn, bytes.fromhex(task_id), bytes.fromhex(cid), uid
            )
    except DomainError as e:
        _fail(e)
    return {"ok": True}


@app.post("/api/tasks/{task_id}/checkpoints/{cid}/use-as-reference")
async def use_as_reference(task_id: str, cid: str):
    try:
        uid = (await _human_ctx()).user_id
        async with session() as conn:
            await service.set_reference_checkpoint(
                conn, bytes.fromhex(task_id), bytes.fromhex(cid), uid
            )
    except DomainError as e:
        _fail(e)
    return {"ok": True}


@app.get("/api/tags")
async def tags():
    async with session() as conn:
        return await queries.all_tags(conn)


app.mount("/", StaticFiles(directory=str(_WEB_DIR), html=True), name="web")
