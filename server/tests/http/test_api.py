"""HTTP API — httpx ASGI against the real app + test DB (R-A3: no mocks)."""

from __future__ import annotations

import pytest

from agtm import service
from agtm.domain.states import Actor

pytest.importorskip("httpx")
import httpx  # noqa: E402

from agtm.app import app  # noqa: E402


@pytest.fixture
async def client(db):
    # db fixture recreates schema per test; inject THIS schema's default user id
    # into the app (module state persists across tests but rows do not).
    from agtm.app import _STATE
    from agtm.db import bootstrap

    _STATE["user_id"] = await bootstrap()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_create_and_list(client) -> None:
    r = await client.post("/api/tasks", json={
        "title": "Fix race", "priority": 0, "tags": ["debug", "api"],
        "work_dir": "/tmp/wd",
    })
    assert r.status_code == 201
    tid = r.json()["id"]

    r = await client.get("/api/tasks")
    row = next(t for t in r.json() if t["id"] == tid)
    assert row["title"] == "Fix race"
    assert row["priority"] == 0
    assert row["created_by"] == "human"


async def test_create_validates_priority(client) -> None:
    r = await client.post("/api/tasks", json={"title": "X", "priority": 5})
    assert r.status_code == 422


async def test_detail_shape(client) -> None:
    r = await client.post("/api/tasks", json={"title": "T", "description": "中文描述"})
    tid = r.json()["id"]
    r = await client.get(f"/api/tasks/{tid}")
    assert r.status_code == 200
    d = r.json()
    for key in ("subtasks", "sessions", "checkpoints", "events", "tags", "repos"):
        assert key in d
    assert d["description"] == "中文描述"


async def test_patch_updates_priority_and_tags(client) -> None:
    r = await client.post("/api/tasks", json={"title": "T", "tags": ["a"]})
    tid = r.json()["id"]
    r = await client.patch(f"/api/tasks/{tid}", json={"priority": 1, "tags": ["a", "b"]})
    assert r.status_code == 200
    d = (await client.get(f"/api/tasks/{tid}")).json()
    # priority is not in detail directly — check via list
    lst = (await client.get("/api/tasks")).json()
    row = next(t for t in lst if t["id"] == tid)
    assert row["priority"] == 1
    assert sorted(d["tags"]) == ["a", "b"]


async def test_cancel_flow(client) -> None:
    r = await client.post("/api/tasks", json={"title": "T"})
    tid = r.json()["id"]
    r = await client.post(f"/api/tasks/{tid}/cancel", json={"reason": "pivoting"})
    assert r.status_code == 200
    row = next(t for t in (await client.get("/api/tasks")).json() if t["id"] == tid)
    assert row["status"] == "cancelled"


async def test_checkpoint_curation_ops(client, db) -> None:
    uid = await db.seed_user()
    ctx = service.CallCtx(user_id=uid, type=Actor.AGENT, session_id="s1")
    tid = await service.create_task(db.conn, ctx, "T")
    await service.start_task(db.conn, tid, "s1", "/d", ctx)
    c1 = await service.checkpoint_task(db.conn, tid, service.Brief(
        goal="g", current_state="s"), "milestone", ctx)
    c2 = await service.checkpoint_task(db.conn, tid, service.Brief(
        goal="g", current_state="s2"), "milestone", ctx)

    r = await client.post(f"/api/tasks/{tid.hex()}/checkpoints/{c2.hex()}/mark-faulty")
    assert r.status_code == 200
    r = await client.post(f"/api/tasks/{tid.hex()}/checkpoints/{c2.hex()}/use-as-reference")
    assert r.status_code == 400  # faulty cannot be reference (R-08)
    r = await client.post(f"/api/tasks/{tid.hex()}/checkpoints/{c1.hex()}/use-as-reference")
    assert r.status_code == 200
    d = (await client.get(f"/api/tasks/{tid.hex()}")).json()
    by_id = {c["id"]: c for c in d["checkpoints"]}
    assert by_id[c1.hex()]["status"] == "current"
    assert by_id[c2.hex()]["status"] == "faulty"


async def test_search_chinese_and_english(client) -> None:
    await client.post("/api/tasks", json={"title": "修复登录竞态", "description": "race in mutex"})
    await client.post("/api/tasks", json={"title": "Refactor auth"})
    r = await client.get("/api/tasks", params={"q": "登录"})
    titles = [t["title"] for t in r.json()]
    assert "修复登录竞态" in titles and "Refactor auth" not in titles
    r = await client.get("/api/tasks", params={"q": "race"})
    assert any("修复登录竞态" == t["title"] for t in r.json())
    r = await client.get("/api/tasks", params={"q": "auth"})
    assert any("Refactor auth" == t["title"] for t in r.json())


async def test_tags_endpoint(client) -> None:
    await client.post("/api/tasks", json={"title": "T", "tags": ["alpha", "beta"]})
    r = await client.get("/api/tags")
    assert set(r.json()) >= {"alpha", "beta"}


async def test_agent_created_task_flagged(client, db) -> None:
    uid = await db.seed_user()
    ctx = service.CallCtx(user_id=uid, type=Actor.AGENT, session_id="s1")
    await service.create_task(db.conn, ctx, "From agent")
    rows = (await client.get("/api/tasks")).json()
    row = next(t for t in rows if t["title"] == "From agent")
    assert row["created_by"] == "agent"
