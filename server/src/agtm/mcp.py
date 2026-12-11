"""MCP server — 13 tools wrapping the service layer (mcp.md, R-16 closed set).

Run: python -m agtm.mcp  (stdio; the agent wires this via MCP config)
One server process serves one agent session (stdio is 1:1), so the session id
is captured at start_task/attach_session and remembered process-wide — every
write goes through the takeover gate with that identity.
DomainError propagates as tool error text "[code] message" — guidance included.
"""

from __future__ import annotations

from typing import Literal

from fastmcp import FastMCP

from agtm import queries, service
from agtm.db import bootstrap, session
from agtm.domain.brief import Brief
from agtm.domain.states import Actor

INSTRUCTIONS = """
You operate on AgentTaskManager. These rules are enforced structurally; violations are rejected.

PROGRESS & CHECKPOINTS
- Progress = completed subtasks / total. Never report abstract percentages: split work into
  subtasks and finish them one by one.
- Completing a subtask requires a brief: what changed, what pitfalls were hit, what comes next.
  Write for a fresh agent that has never seen this task — the goal is cold-start capability.
- Plan changes (add/remove/modify subtasks) must explain why.
- Planning standard: 3-7 subtasks, each objectively verifiable as done, comparable in size —
  split anything disproportionately large.

RECOVERY (taking over a task)
- Your first action is always get_task_context.
- Verify: brief claims vs git history vs current working tree. If they agree, update your
  understanding to match reality. If changes exist that map to NO subtask/event/checkpoint
  (orphan changes) — STOP, list them, and ask the human to adjudicate (rollback or keep).
  Never absorb them silently.
- Only after verification, write a takeover checkpoint (checkpoint_task kind=takeover);
  until then all your write calls are rejected.
- Golden rule: a takeover checkpoint must never silently absorb unexplained changes.

BLOCKING & HELP
- When stuck, call block_task with a reason — that is your channel to the human.
  Do not retry silently. Explain how it was resolved when unblocking.

BOUNDARIES
- You may create tasks (priority defaults to P2; tags must already exist).
- You cannot: delete tasks, replace sessions, set priorities, create tags.
  Those are human scheduling rights.
""".strip()

_CURRENT: dict = {"user_id": None, "session_id": None}

mcp = FastMCP(name="AgentTaskManager", instructions=INSTRUCTIONS)


def _ctx() -> service.CallCtx:
    return service.CallCtx(
        user_id=_CURRENT["user_id"],
        type=Actor.AGENT,
        session_id=_CURRENT["session_id"],
    )


async def _boot() -> bytes:
    if _CURRENT["user_id"] is None:
        _CURRENT["user_id"] = await bootstrap()
    return _CURRENT["user_id"]


# ---------- writes ----------


@mcp.tool
async def create_task(
    title: str,
    description: str = "",
    work_dir: str | None = None,
    tags: list[str] | None = None,
) -> dict:
    """Create a task you are about to work on. Priority defaults to P2 (humans assign it).
    tags must already exist — tag creation is a human right."""
    await _boot()
    async with session() as conn:
        tid = await service.create_task(
            conn, _ctx(), title, description, work_dir, tags or []
        )
    return {"task_id": tid.hex()}


@mcp.tool
async def start_task(task_id: str, session_id: str, work_dir: str) -> dict:
    """Begin working on a pending task under your session (attaches it). Idempotent per session.
    session_id = your pi session id."""
    await _boot()
    _CURRENT["session_id"] = session_id
    async with session() as conn:
        await service.start_task(
            conn, bytes.fromhex(task_id), session_id, work_dir, _ctx()
        )
    return {"ok": True}


@mcp.tool
async def attach_session(task_id: str, session_id: str, work_dir: str) -> dict:
    """Attach your session to an in-progress task (e.g. taking over after corruption).
    Prior active session is marked replaced. If the task has checkpoints you enter takeover
    mode: get_task_context, verify, write a takeover checkpoint — writes are rejected until then."""
    await _boot()
    _CURRENT["session_id"] = session_id
    async with session() as conn:
        result = await service.attach_session(
            conn, bytes.fromhex(task_id), session_id, work_dir, _ctx()
        )
    return result


@mcp.tool
async def plan_task(task_id: str, items: list[dict], brief: Brief) -> dict:
    """Modify the plan: items = [{op: add|remove|update, subtask_id?, title?, sort_order?}].
    brief is mandatory (why the plan changed). Removing cancels a subtask (kept, not deleted)."""
    await _boot()
    plan_items = [
        service.PlanItem(
            op=i["op"],
            subtask_id=bytes.fromhex(i["subtask_id"]) if i.get("subtask_id") else None,
            title=i.get("title"),
            sort_order=i.get("sort_order"),
        )
        for i in items
    ]
    async with session() as conn:
        result = await service.plan_task(
            conn, bytes.fromhex(task_id), plan_items, brief, _ctx()
        )
    return {"ok": True, "touched": len(result)}


@mcp.tool
async def update_subtask_status(
    task_id: str, subtask_id: str, status: str, note: str = ""
) -> dict:
    """Move a subtask to in_progress / blocked / cancelled. note is required for
    blocked and cancelled."""
    await _boot()
    async with session() as conn:
        await service.update_subtask_status(
            conn, bytes.fromhex(task_id), bytes.fromhex(subtask_id), status, note, _ctx()
        )
    return {"ok": True}


@mcp.tool
async def complete_subtask(task_id: str, subtask_id: str, brief: Brief) -> dict:
    """Complete a subtask and atomically write its checkpoint. brief = cognitive snapshot
    (what changed / pitfalls / next dependencies) enabling cold-start, not just 'done'."""
    await _boot()
    async with session() as conn:
        await service.complete_subtask(
            conn, bytes.fromhex(task_id), bytes.fromhex(subtask_id), brief, _ctx()
        )
    return {"ok": True}


@mcp.tool
async def checkpoint_task(
    task_id: str,
    brief: Brief,
    kind: Literal["milestone", "takeover"] = "milestone",
    git_anchors: list[dict] | None = None,
) -> dict:
    """Write a checkpoint at a non-boundary moment (pitfall, major decision, direction
    change) — or kind='takeover' to complete takeover after verifying."""
    await _boot()
    async with session() as conn:
        cid = await service.checkpoint_task(
            conn, bytes.fromhex(task_id), brief, kind, _ctx(), git_anchors
        )
    return {"checkpoint_id": cid.hex()}


@mcp.tool
async def block_task(task_id: str, reason: str) -> dict:
    """Block the task with a reason — your channel to the human. Never retry silently."""
    await _boot()
    async with session() as conn:
        await service.block_task(conn, bytes.fromhex(task_id), reason, _ctx())
    return {"ok": True}


@mcp.tool
async def unblock_task(task_id: str, note: str) -> dict:
    """Unblock the task; note explains how it was resolved."""
    await _boot()
    async with session() as conn:
        await service.unblock_task(conn, bytes.fromhex(task_id), note, _ctx())
    return {"ok": True}


@mcp.tool
async def complete_task(task_id: str, summary: str) -> dict:
    """Complete the task with a one-line outcome summary. All subtasks must be
    done or cancelled first."""
    await _boot()
    async with session() as conn:
        await service.complete_task(conn, bytes.fromhex(task_id), summary, _ctx())
    return {"ok": True}


# ---------- reads ----------


@mcp.tool
async def get_task_context(task_id: str) -> dict:
    """First action on any task: current checkpoint brief, subtasks, active sessions,
    recent events, takeover state, checkpoint staleness."""
    await _boot()
    tid = bytes.fromhex(task_id)
    async with session() as conn:
        detail = await queries.task_detail(conn, tid)
        if detail is None:
            return {"error": "task_not_found"}
        detail["sessions"] = [s for s in detail["sessions"] if s["status"] == "active"]
        detail["recent_events"] = detail.pop("events", [])[:20]
        detail["takeover_pending"] = (
            await service.gate_status(conn, tid, _CURRENT["session_id"]) == "armed"
        )
        latest = detail["checkpoints"][0]["created_at"] if detail["checkpoints"] else None
        detail["checkpoint_staleness"] = {"last_checkpoint_at": latest}
    return detail


@mcp.tool
async def list_tasks(
    status: str | None = None, tag: str | None = None, limit: int = 20
) -> list[dict]:
    """List tasks (filters: status, tag) with progress summaries."""
    async with session() as conn:
        return await queries.task_list(conn, status=status, tag=tag, limit=limit)


@mcp.tool
async def list_active_sessions(work_dir: str) -> list[dict]:
    """Check for active sessions in an equal or nested work_dir before starting
    work there (context pollution risk)."""
    async with session() as conn:
        return await queries.active_sessions(conn, work_dir)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
