"""Service layer — one MySQL transaction per tool call (mcp.md §0).

Every public function validates domain rules, then writes state + event
(+ checkpoint on protocol moments) + last_activity_at bump in ONE transaction.
The takeover gate (R-09) is DERIVED, not stored: a session is gated when the
task already had checkpoints before it attached and it has not yet written a
takeover checkpoint — no schema column, no extra truth to drift.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import aiomysql
from pydantic import BaseModel

from agtm.domain.brief import Brief
from agtm.domain.states import (
    Actor,
    DomainError,
    SubtaskStatus,
    TaskStatus,
    check_subtask_transition,
    check_task_transition,
)
from agtm.ids import uuid7


@dataclass(slots=True)
class CallCtx:
    user_id: bytes
    type: Actor
    session_id: str | None = None


class PlanItem(BaseModel):
    op: str  # add | remove | update
    subtask_id: bytes | None = None
    title: str | None = None
    sort_order: int | None = None


TAKEOVER_GUIDANCE = (
    "Takeover pending: call get_task_context, verify the brief against the "
    "working tree and git history, then write a takeover checkpoint "
    "(checkpoint_task with kind=takeover)."
)


@asynccontextmanager
async def _tx(conn: aiomysql.Connection):
    await conn.begin()
    try:
        yield
    except BaseException:
        await conn.rollback()
        raise
    await conn.commit()


async def _execute(conn: aiomysql.Connection, sql: str, args: tuple = ()) -> int:
    async with conn.cursor() as cur:
        await cur.execute(sql, args)
        return cur.rowcount


async def _fetchone(conn: aiomysql.Connection, sql: str, args: tuple = ()) -> Any:
    async with conn.cursor() as cur:
        await cur.execute(sql, args)
        row = await cur.fetchone()
    return row


async def _exists(conn: aiomysql.Connection, sql: str, args: tuple = ()) -> bool:
    return await _fetchone(conn, sql, args) is not None


async def _load_task(conn: aiomysql.Connection, task_id: bytes) -> tuple:
    row = await _fetchone(
        conn, "SELECT id, status FROM tasks WHERE id = %s", (task_id,)
    )
    if row is None:
        raise DomainError("task_not_found", f"Task {task_id.hex()} does not exist.")
    return row


async def _write_event(
    conn: aiomysql.Connection,
    task_id: bytes,
    ctx: CallCtx,
    event_type: str,
    payload: dict | None = None,
) -> None:
    await _execute(
        conn,
        "INSERT INTO events (id, task_id, actor_user_id, actor_type, "
        "actor_session_id, event_type, payload) VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (
            uuid7(),
            task_id,
            ctx.user_id,
            ctx.type.value,
            ctx.session_id,
            event_type,
            json.dumps(payload, ensure_ascii=False) if payload else None,
        ),
    )
    await _execute(
        conn,
        "UPDATE tasks SET last_activity_at = CURRENT_TIMESTAMP(6) WHERE id = %s",
        (task_id,),
    )


async def _write_checkpoint(
    conn: aiomysql.Connection,
    task_id: bytes,
    ctx: CallCtx,
    brief: Brief,
    kind: str,
    git_anchors: list[dict] | None = None,
) -> bytes:
    """Supersede old current, insert new current, move pointer — one tx piece."""
    await _execute(
        conn,
        "UPDATE checkpoints SET status = 'superseded' "
        "WHERE task_id = %s AND status = 'current'",
        (task_id,),
    )
    cid = uuid7()
    await _execute(
        conn,
        "INSERT INTO checkpoints (id, task_id, author_user_id, author_session_id, "
        "brief, git_anchors, kind, status) VALUES (%s,%s,%s,%s,%s,%s,%s,'current')",
        (
            cid,
            task_id,
            ctx.user_id,
            ctx.session_id,
            json.dumps(brief.model_dump(), ensure_ascii=False),
            json.dumps(git_anchors, ensure_ascii=False) if git_anchors else None,
            kind,
        ),
    )
    await _execute(
        conn,
        "UPDATE tasks SET current_checkpoint_id = %s WHERE id = %s",
        (cid, task_id),
    )
    await _write_event(conn, task_id, ctx, "checkpoint_written", {"kind": kind})
    return cid


async def gate_status(
    conn: aiomysql.Connection, task_id: bytes, session_id: str | None
) -> str:
    """'no_session' | 'unarmed' | 'armed' | 'released' — shared by gate + get_task_context."""
    if session_id is None:
        return "unarmed"
    session = await _fetchone(
        conn,
        "SELECT started_at FROM sessions "
        "WHERE task_id = %s AND session_id = %s AND status = 'active'",
        (task_id, session_id),
    )
    if session is None:
        return "no_session"
    had_history = await _exists(
        conn,
        "SELECT 1 FROM checkpoints WHERE task_id = %s AND created_at < %s LIMIT 1",
        (task_id, session[0]),
    )
    if not had_history:
        return "unarmed"
    verified = await _exists(
        conn,
        "SELECT 1 FROM checkpoints WHERE task_id = %s AND author_session_id = %s "
        "AND kind = 'takeover' LIMIT 1",
        (task_id, session_id),
    )
    return "released" if verified else "armed"


async def _gate(conn: aiomysql.Connection, task_id: bytes, ctx: CallCtx) -> None:
    """R-09: agent sessions must verify before writing on a task with history."""
    if ctx.type is not Actor.AGENT or ctx.session_id is None:
        return
    state = await gate_status(conn, task_id, ctx.session_id)
    if state == "no_session":
        raise DomainError(
            "not_attached",
            "Your session is not attached to this task. Call start_task "
            "(new task) or attach_session (taking over) first.",
        )
    if state == "armed":
        raise DomainError("takeover_pending", TAKEOVER_GUIDANCE)


# ---------- create_task (R-15 guardrails) ----------


async def create_task(
    conn: aiomysql.Connection,
    ctx: CallCtx,
    title: str,
    description: str = "",
    work_dir: str | None = None,
    tags: list[str] | None = None,
) -> bytes:
    tags = tags or []
    async with _tx(conn):
        known = {}
        if tags:
            rows = await _fetch_rows(conn, "SELECT id, name FROM tags")
            known = {r[1]: r[0] for r in rows}
        unknown = [t for t in tags if t not in known]
        if unknown:
            raise DomainError(
                "unknown_tags",
                f"Tags not found (create them via the web UI first): {unknown}.",
            )
        tid = uuid7()
        await _execute(
            conn,
            "INSERT INTO tasks (id, owner_user_id, title, description, work_dir) "
            "VALUES (%s,%s,%s,%s,%s)",
            (tid, ctx.user_id, title, description or None, work_dir),
        )
        for t in tags:
            await _execute(
                conn,
                "INSERT INTO task_tags (task_id, tag_id) VALUES (%s,%s)",
                (tid, known[t]),
            )
        await _write_event(conn, tid, ctx, "task_created", {"title": title})
    return tid


async def _fetch_rows(conn: aiomysql.Connection, sql: str, args: tuple = ()) -> list:
    async with conn.cursor() as cur:
        await cur.execute(sql, args)
        return await cur.fetchall()


# ---------- sessions (R-11/R-12/R-13) ----------


async def start_task(
    conn: aiomysql.Connection,
    task_id: bytes,
    session_id: str,
    work_dir: str,
    ctx: CallCtx,
) -> None:
    async with _tx(conn):
        _, status = await _load_task(conn, task_id)
        if status == TaskStatus.PENDING.value:
            check_task_transition(TaskStatus.PENDING, TaskStatus.IN_PROGRESS, ctx.type)
            await _execute(
                conn,
                "UPDATE tasks SET status = 'in_progress', "
                "started_at = CURRENT_TIMESTAMP(6) WHERE id = %s",
                (task_id,),
            )
            await _insert_session(conn, task_id, session_id, work_dir)
            await _write_event(conn, task_id, ctx, "task_started")
            await _write_event(conn, task_id, ctx, "session_attached", {"session": session_id})
        elif status == TaskStatus.IN_PROGRESS.value:
            own = await _exists(
                conn,
                "SELECT 1 FROM sessions WHERE task_id=%s AND session_id=%s AND status='active'",
                (task_id, session_id),
            )
            if own:
                return  # idempotent
            raise DomainError(
                "session_conflict",
                "Task already in progress under another session. "
                "Use attach_session to join or take over.",
            )
        else:
            check_task_transition(
                TaskStatus(status), TaskStatus.IN_PROGRESS, ctx.type
            )  # raises for terminal/blocked states


async def attach_session(
    conn: aiomysql.Connection,
    task_id: bytes,
    session_id: str,
    work_dir: str,
    ctx: CallCtx,
) -> dict:
    async with _tx(conn):
        await _load_task(conn, task_id)
        existing = await _exists(
            conn,
            "SELECT 1 FROM sessions WHERE task_id=%s AND session_id=%s",
            (task_id, session_id),
        )
        if existing:
            return {"attached": session_id, "reattached": True, "warnings": []}
        overlap = await _workdir_overlap(conn, work_dir)
        prior = await _fetchone(
            conn,
            "SELECT COUNT(*) FROM sessions WHERE task_id=%s AND status='active'",
            (task_id,),
        )
        if prior[0] > 0:
            await _execute(
                conn,
                "UPDATE sessions SET status='replaced', ended_at=CURRENT_TIMESTAMP(6) "
                "WHERE task_id=%s AND status='active'",
                (task_id,),
            )
        await _insert_session(conn, task_id, session_id, work_dir)
        if prior[0] > 0:
            await _write_event(conn, task_id, ctx, "session_replaced", {})
        await _write_event(conn, task_id, ctx, "session_attached", {"session": session_id})
    return {"attached": session_id, "warnings": overlap}


async def _insert_session(
    conn: aiomysql.Connection, task_id: bytes, session_id: str, work_dir: str
) -> None:
    await _execute(
        conn,
        "INSERT INTO sessions (id, task_id, user_id, session_id, work_dir) "
        "VALUES (%s,%s,%s,%s,%s)",
        (uuid7(), task_id, await _session_owner(conn, task_id), session_id, work_dir),
    )


async def _session_owner(conn: aiomysql.Connection, task_id: bytes) -> bytes:
    row = await _fetchone(
        conn, "SELECT owner_user_id FROM tasks WHERE id = %s", (task_id,)
    )
    return row[0]


async def _workdir_overlap(conn: aiomysql.Connection, work_dir: str) -> list[str]:
    """Active sessions in equal or ancestor/descendant work_dirs (R-13)."""
    rows = await _fetch_rows(
        conn, "SELECT DISTINCT work_dir FROM sessions WHERE status = 'active'"
    )
    return [
        wd
        for (wd,) in rows
        if wd != work_dir and (wd.startswith(work_dir + "/") or work_dir.startswith(wd + "/"))
    ]


async def create_task_human(
    conn: aiomysql.Connection,
    ctx: CallCtx,
    title: str,
    description: str = "",
    work_dir: str | None = None,
    priority: int = 2,
    due_at: str | None = None,
    tags: list[str] | None = None,
) -> bytes:
    """HTTP creation: humans may set priority and create tags on the fly (R-15)."""
    tags = tags or []
    async with _tx(conn):
        for name in tags:
            await _execute(
                conn,
                "INSERT INTO tags (id, name) SELECT %s, %s FROM DUAL "
                "WHERE NOT EXISTS (SELECT 1 FROM tags WHERE name = %s)",
                (uuid7(), name, name),
            )
        tid = uuid7()
        await _execute(
            conn,
            "INSERT INTO tasks (id, owner_user_id, title, description, work_dir, "
            "priority, due_at) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (tid, ctx.user_id, title, description or None, work_dir, priority, due_at),
        )
        for name in tags:
            await _execute(
                conn,
                "INSERT INTO task_tags (task_id, tag_id) "
                "SELECT %s, id FROM tags WHERE name = %s",
                (tid, name),
            )
        await _write_event(
            conn, tid, ctx, "task_created", {"title": title, "via": "http"}
        )
    return tid


async def update_task_human(
    conn: aiomysql.Connection,
    ctx: CallCtx,
    task_id: bytes,
    title: str | None = None,
    description: str | None = None,
    priority: int | None = None,
    due_at: str | None = None,
    work_dir: str | None = None,
    tags: list[str] | None = None,
) -> None:
    """HTTP edit: human scheduling fields (R-15). Tag set replaced wholesale."""
    async with _tx(conn):
        _, _status = await _load_task(conn, task_id)
        sets, args = [], []
        for col, val in (
            ("title", title), ("description", description), ("priority", priority),
            ("due_at", due_at), ("work_dir", work_dir),
        ):
            if val is not None:
                sets.append(f"{col} = %s")
                args.append(val)
        if sets:
            args.append(task_id)
            await _execute(
                conn, f"UPDATE tasks SET {', '.join(sets)} WHERE id = %s", tuple(args)
            )
        if tags is not None:
            for name in tags:
                await _execute(
                    conn,
                    "INSERT INTO tags (id, name) SELECT %s, %s FROM DUAL "
                    "WHERE NOT EXISTS (SELECT 1 FROM tags WHERE name = %s)",
                    (uuid7(), name, name),
                )
            await _execute(
                conn, "DELETE FROM task_tags WHERE task_id = %s", (task_id,)
            )
            for name in tags:
                await _execute(
                    conn,
                    "INSERT INTO task_tags (task_id, tag_id) "
                    "SELECT %s, id FROM tags WHERE name = %s",
                    (task_id, name),
                )
        await _write_event(conn, task_id, ctx, "task_updated", {"via": "http"})


# ---------- protocol moments (R-05) ----------


async def checkpoint_task(
    conn: aiomysql.Connection,
    task_id: bytes,
    brief: Brief,
    kind: str,
    ctx: CallCtx,
    git_anchors: list[dict] | None = None,
) -> bytes:
    async with _tx(conn):
        await _load_task(conn, task_id)
        if kind not in ("milestone", "takeover"):
            raise DomainError("bad_kind", "kind must be 'milestone' or 'takeover'.")
        try:
            await _gate(conn, task_id, ctx)
        except DomainError as e:
            if kind == "takeover" and e.code == "takeover_pending":
                pass  # writing the takeover checkpoint IS the gate release
            else:
                raise
        return await _write_checkpoint(conn, task_id, ctx, brief, kind, git_anchors)


async def plan_task(
    conn: aiomysql.Connection,
    task_id: bytes,
    items: list[PlanItem],
    brief: Brief,
    ctx: CallCtx,
) -> list:
    async with _tx(conn):
        await _gate(conn, task_id, ctx)
        result = []
        for item in items:
            if item.op == "add":
                if not item.title:
                    raise DomainError("bad_plan_item", "add requires a title.")
                sid = uuid7()
                n = await _fetchone(
                    conn, "SELECT COUNT(*) FROM subtasks WHERE task_id = %s", (task_id,)
                )
                await _execute(
                    conn,
                    "INSERT INTO subtasks (id, task_id, title, sort_order, "
                    "created_by_user_id, created_by_type) VALUES (%s,%s,%s,%s,%s,%s)",
                    (
                        sid, task_id, item.title, item.sort_order or n[0],
                        ctx.user_id, ctx.type.value,
                    ),
                )
                await _write_event(
                    conn, task_id, ctx, "subtask_created",
                    {"subtask_id": sid.hex(), "title": item.title},
                )
                result.append((sid, item.title))
            elif item.op == "remove":
                await _cancel_subtask(conn, task_id, item.subtask_id, ctx, brief)
                result.append((item.subtask_id, "cancelled"))
            elif item.op == "update":
                if item.title:
                    await _execute(
                        conn,
                        "UPDATE subtasks SET title = %s WHERE id = %s AND task_id = %s",
                        (item.title, item.subtask_id, task_id),
                    )
                if item.sort_order is not None:
                    await _execute(
                        conn,
                        "UPDATE subtasks SET sort_order = %s WHERE id = %s AND task_id = %s",
                        (item.sort_order, item.subtask_id, task_id),
                    )
                await _write_event(
                    conn, task_id, ctx, "subtask_status_changed",
                    {"subtask_id": (item.subtask_id or b"").hex(), "op": "update"},
                )
        await _write_checkpoint(conn, task_id, ctx, brief, "milestone")
        return result


async def _cancel_subtask(
    conn: aiomysql.Connection, task_id: bytes, subtask_id: bytes | None, ctx: CallCtx, brief: Brief
) -> None:
    if subtask_id is None:
        raise DomainError("bad_plan_item", "remove requires subtask_id.")
    row = await _fetchone(
        conn,
        "SELECT status FROM subtasks WHERE id = %s AND task_id = %s",
        (subtask_id, task_id),
    )
    if row is None:
        raise DomainError("subtask_not_found", f"Subtask {subtask_id.hex()} not on this task.")
    check_subtask_transition(SubtaskStatus(row[0]), SubtaskStatus.CANCELLED)
    await _execute(
        conn,
        "UPDATE subtasks SET status = 'cancelled' WHERE id = %s",
        (subtask_id,),
    )
    await _write_event(
        conn, task_id, ctx, "subtask_cancelled",
        {"subtask_id": subtask_id.hex(), "reason": brief.current_state},
    )


async def update_subtask_status(
    conn: aiomysql.Connection,
    task_id: bytes,
    subtask_id: bytes,
    status: str,
    note: str,
    ctx: CallCtx,
) -> None:
    async with _tx(conn):
        await _gate(conn, task_id, ctx)
        row = await _fetchone(
            conn,
            "SELECT status FROM subtasks WHERE id = %s AND task_id = %s",
            (subtask_id, task_id),
        )
        if row is None:
            raise DomainError("subtask_not_found", f"Subtask {subtask_id.hex()} not on this task.")
        target = SubtaskStatus(status)
        if target in (SubtaskStatus.BLOCKED, SubtaskStatus.CANCELLED) and not note:
            raise DomainError(
                "note_required", f"note is required when moving a subtask to '{status}'."
            )
        check_subtask_transition(SubtaskStatus(row[0]), target)
        completed = "completed_at = CURRENT_TIMESTAMP(6), " if target is SubtaskStatus.DONE else ""
        await _execute(
            conn,
            f"UPDATE subtasks SET {completed}status = %s WHERE id = %s",
            (status, subtask_id),
        )
        await _write_event(
            conn, task_id, ctx, "subtask_status_changed",
            {"subtask_id": subtask_id.hex(), "from": row[0], "to": status, "note": note},
        )


async def complete_subtask(
    conn: aiomysql.Connection,
    task_id: bytes,
    subtask_id: bytes,
    brief: Brief,
    ctx: CallCtx,
) -> None:
    async with _tx(conn):
        await _gate(conn, task_id, ctx)
        row = await _fetchone(
            conn, "SELECT status FROM subtasks WHERE id = %s AND task_id = %s",
            (subtask_id, task_id),
        )
        if row is None:
            raise DomainError("subtask_not_found", f"Subtask {subtask_id.hex()} not on this task.")
        check_subtask_transition(SubtaskStatus(row[0]), SubtaskStatus.DONE)
        await _execute(
            conn,
            "UPDATE subtasks SET status = 'done', completed_at = CURRENT_TIMESTAMP(6) "
            "WHERE id = %s",
            (subtask_id,),
        )
        await _write_event(
            conn, task_id, ctx, "subtask_status_changed",
            {"subtask_id": subtask_id.hex(), "from": row[0], "to": "done"},
        )
        await _write_checkpoint(conn, task_id, ctx, brief, "milestone")


# ---------- block / unblock / complete / cancel ----------


async def block_task(
    conn: aiomysql.Connection, task_id: bytes, reason: str, ctx: CallCtx
) -> None:
    if not reason:
        raise DomainError("note_required", "block requires a reason (R-05).")
    async with _tx(conn):
        await _gate(conn, task_id, ctx)
        _, status = await _load_task(conn, task_id)
        check_task_transition(TaskStatus(status), TaskStatus.BLOCKED, ctx.type)
        await _execute(
            conn, "UPDATE tasks SET status = 'blocked' WHERE id = %s", (task_id,)
        )
        await _write_event(conn, task_id, ctx, "task_blocked", {"reason": reason})


async def unblock_task(
    conn: aiomysql.Connection, task_id: bytes, note: str, ctx: CallCtx
) -> None:
    if not note:
        raise DomainError("note_required", "unblock requires a note (how it was resolved).")
    async with _tx(conn):
        await _gate(conn, task_id, ctx)
        _, status = await _load_task(conn, task_id)
        check_task_transition(TaskStatus(status), TaskStatus.IN_PROGRESS, ctx.type)
        await _execute(
            conn, "UPDATE tasks SET status = 'in_progress' WHERE id = %s", (task_id,)
        )
        await _write_event(conn, task_id, ctx, "task_unblocked", {"note": note})


async def complete_task(
    conn: aiomysql.Connection, task_id: bytes, summary: str, ctx: CallCtx
) -> None:
    if not summary:
        raise DomainError("note_required", "complete requires a one-line summary.")
    async with _tx(conn):
        await _gate(conn, task_id, ctx)
        _, status = await _load_task(conn, task_id)
        open_count = await _fetchone(
            conn,
            "SELECT COUNT(*) FROM subtasks WHERE task_id = %s "
            "AND status NOT IN ('done','cancelled')",
            (task_id,),
        )
        if open_count[0] > 0:
            raise DomainError(
                "subtasks_pending",
                f"{open_count[0]} subtask(s) not done/cancelled. "
                "Finish or cancel them first (plan_task with op=remove keeps history).",
            )
        check_task_transition(TaskStatus(status), TaskStatus.DONE, ctx.type)
        await _execute(
            conn,
            "UPDATE tasks SET status = 'done', completed_at = CURRENT_TIMESTAMP(6) "
            "WHERE id = %s",
            (task_id,),
        )
        await _write_event(conn, task_id, ctx, "task_completed", {"summary": summary})


async def cancel_task(
    conn: aiomysql.Connection, task_id: bytes, reason: str, ctx: CallCtx
) -> None:
    if not reason:
        raise DomainError("note_required", "cancel requires a reason.")
    async with _tx(conn):
        await _gate(conn, task_id, ctx)
        _, status = await _load_task(conn, task_id)
        check_task_transition(TaskStatus(status), TaskStatus.CANCELLED, ctx.type)
        await _execute(
            conn,
            "UPDATE tasks SET status = 'cancelled', cancelled_at = CURRENT_TIMESTAMP(6) "
            "WHERE id = %s",
            (task_id,),
        )
        await _write_event(conn, task_id, ctx, "task_cancelled", {"reason": reason})


# ---------- human-only checkpoint curation (R-08) ----------


async def mark_checkpoint_faulty(
    conn: aiomysql.Connection, task_id: bytes, checkpoint_id: bytes, user_id: bytes
) -> None:
    async with _tx(conn):
        row = await _fetchone(
            conn, "SELECT status FROM checkpoints WHERE id = %s AND task_id = %s",
            (checkpoint_id, task_id),
        )
        if row is None:
            raise DomainError("checkpoint_not_found", "No such checkpoint on this task.")
        await _execute(
            conn, "UPDATE checkpoints SET status = 'faulty' WHERE id = %s", (checkpoint_id,)
        )
        await _execute(
            conn, "UPDATE tasks SET current_checkpoint_id = NULL "
            "WHERE id = %s AND current_checkpoint_id = %s",
            (task_id, checkpoint_id),
        )
        ctx = CallCtx(user_id=user_id, type=Actor.HUMAN)
        await _write_event(
            conn, task_id, ctx, "checkpoint_flagged_faulty",
            {"checkpoint_id": checkpoint_id.hex()},
        )


async def set_reference_checkpoint(
    conn: aiomysql.Connection, task_id: bytes, checkpoint_id: bytes, user_id: bytes
) -> None:
    async with _tx(conn):
        row = await _fetchone(
            conn, "SELECT status FROM checkpoints WHERE id = %s AND task_id = %s",
            (checkpoint_id, task_id),
        )
        if row is None:
            raise DomainError("checkpoint_not_found", "No such checkpoint on this task.")
        if row[0] == "faulty":
            raise DomainError(
                "checkpoint_faulty",
                "That checkpoint is marked faulty — unmark it first or pick another.",
            )
        await _execute(
            conn,
            "UPDATE checkpoints SET status = 'superseded' "
            "WHERE task_id = %s AND status = 'current'",
            (task_id,),
        )
        await _execute(
            conn, "UPDATE checkpoints SET status = 'current' WHERE id = %s", (checkpoint_id,)
        )
        await _execute(
            conn,
            "UPDATE tasks SET current_checkpoint_id = %s WHERE id = %s",
            (checkpoint_id, task_id),
        )
        ctx = CallCtx(user_id=user_id, type=Actor.HUMAN)
        await _write_event(
            conn, task_id, ctx, "checkpoint_set_current",
            {"checkpoint_id": checkpoint_id.hex()},
        )
