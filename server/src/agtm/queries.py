"""Shared read queries — one definition, consumed by both HTTP API and MCP reads.

v0.1: plain dicts, five small queries for task detail (the pydantic-resolve view
layer is P3 formalization; queries stay behind this module so the swap is local).
All ids are hex-encoded at this boundary; timestamps ISO UTC.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import aiomysql

_LIST_SQL = """
SELECT t.id, t.title, t.status, t.priority, t.due_at, t.work_dir,
       t.last_activity_at, c.created_at AS last_checkpoint_at,
       (SELECT COUNT(*) FROM subtasks s WHERE s.task_id = t.id) AS total,
       (SELECT COUNT(*) FROM subtasks s
         WHERE s.task_id = t.id AND s.status = 'done') AS done,
       (SELECT COUNT(*) FROM subtasks s
         WHERE s.task_id = t.id AND s.status = 'blocked') AS blocked,
       EXISTS(SELECT 1 FROM events e WHERE e.task_id = t.id
               AND e.event_type = 'task_created' AND e.actor_type = 'agent') AS agent_created
FROM tasks t LEFT JOIN checkpoints c ON c.id = t.current_checkpoint_id
"""


async def task_list(
    conn: aiomysql.Connection,
    status: str | None = None,
    tag: str | None = None,
    q: str | None = None,
    limit: int = 50,
) -> list[dict]:
    where = ["1=1"]
    args: list = []
    if status:
        where.append("t.status = %s")
        args.append(status)
    if tag:
        where.append(
            "EXISTS(SELECT 1 FROM task_tags tt JOIN tags g ON g.id = tt.tag_id "
            "WHERE tt.task_id = t.id AND g.name = %s)"
        )
        args.append(tag)
    if q:
        where.append(
            "(MATCH(t.title, t.description) AGAINST (%s IN BOOLEAN MODE) "
            "OR t.title LIKE %s OR t.description LIKE %s)"
        )
        args.extend([q, f"%{q}%", f"%{q}%"])
    sql = (
        _LIST_SQL + "WHERE " + " AND ".join(where)
        + " ORDER BY FIELD(t.status, 'in_progress', 'blocked', 'pending', 'done', 'cancelled'), "
        "t.priority, t.due_at, t.created_at LIMIT %s"
    )
    args.append(limit)
    async with conn.cursor() as cur:
        await cur.execute(sql, tuple(args))
        rows = await cur.fetchall()
    return [_task_card(r) for r in rows]


def _task_card(r) -> dict:
    return {
        "id": r[0].hex(),
        "title": r[1],
        "status": r[2],
        "priority": r[3],
        "due_at": _iso(r[4]),
        "work_dir": r[5],
        "last_activity_at": _iso(r[6]),
        "last_checkpoint_at": _iso(r[7]),
        "progress": {"done": r[9], "total": r[8], "blocked": r[10]},
        "created_by": "agent" if r[11] else "human",
    }


async def task_detail(conn: aiomysql.Connection, task_id: bytes) -> dict | None:
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT id, title, description, status, priority, due_at, work_dir, "
            "created_at, started_at, completed_at, last_activity_at "
            "FROM tasks WHERE id = %s",
            (task_id,),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        detail = {
            "id": row[0].hex(),
            "title": row[1],
            "description": row[2],
            "status": row[3],
            "priority": row[4],
            "due_at": _iso(row[5]),
            "work_dir": row[6],
            "created_at": _iso(row[7]),
            "started_at": _iso(row[8]),
            "completed_at": _iso(row[9]),
            "last_activity_at": _iso(row[10]),
        }

        await cur.execute(
            "SELECT s.id, s.title, s.status, s.sort_order, s.completed_at "
            "FROM subtasks s WHERE s.task_id = %s ORDER BY s.sort_order",
            (task_id,),
        )
        detail["subtasks"] = [
            {
                "id": r[0].hex(),
                "title": r[1],
                "status": r[2],
                "sort_order": r[3],
                "completed_at": _iso(r[4]),
            }
            for r in await cur.fetchall()
        ]

        await cur.execute(
            "SELECT repo_path, branch FROM task_repos WHERE task_id = %s",
            (task_id,),
        )
        detail["repos"] = [{"repo_path": r[0], "branch": r[1]} for r in await cur.fetchall()]

        await cur.execute(
            "SELECT g.name FROM task_tags tt JOIN tags g ON g.id = tt.tag_id "
            "WHERE tt.task_id = %s",
            (task_id,),
        )
        detail["tags"] = [r[0] for r in await cur.fetchall()]

        await cur.execute(
            "SELECT id, session_id, work_dir, status, started_at, ended_at "
            "FROM sessions WHERE task_id = %s ORDER BY started_at DESC",
            (task_id,),
        )
        detail["sessions"] = [
            {
                "id": r[0].hex(),
                "session_id": r[1],
                "work_dir": r[2],
                "status": r[3],
                "started_at": _iso(r[4]),
                "ended_at": _iso(r[5]),
                "resume_command": f"cd {r[2]} && pi --session-id {r[1]}",
            }
            for r in await cur.fetchall()
        ]

        await cur.execute(
            "SELECT id, kind, status, author_session_id, brief, git_anchors, created_at "
            "FROM checkpoints WHERE task_id = %s ORDER BY created_at DESC",
            (task_id,),
        )
        detail["checkpoints"] = [
            {
                "id": r[0].hex(),
                "kind": r[1],
                "status": r[2],
                "author_session_id": r[3],
                "brief": json.loads(r[4]) if r[4] else None,
                "git_anchors": json.loads(r[5]) if r[5] else None,
                "created_at": _iso(r[6]),
            }
            for r in await cur.fetchall()
        ]

        await cur.execute(
            "SELECT id, actor_type, actor_session_id, event_type, payload, created_at "
            "FROM events WHERE task_id = %s ORDER BY created_at DESC LIMIT 30",
            (task_id,),
        )
        detail["events"] = [
            {
                "id": r[0].hex(),
                "actor_type": r[1],
                "actor_session_id": r[2],
                "event_type": r[3],
                "payload": json.loads(r[4]) if r[4] else None,
                "created_at": _iso(r[5]),
            }
            for r in await cur.fetchall()
        ]
    return detail


async def active_sessions(conn: aiomysql.Connection, work_dir: str) -> list[dict]:
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT task_id, session_id, work_dir FROM sessions "
            "WHERE status = 'active' AND (%s = '' OR work_dir = %s "
            "OR work_dir LIKE %s OR %s LIKE CONCAT(work_dir, '/%%'))",
            (work_dir, work_dir, work_dir + "/%", work_dir),
        )
        rows = await cur.fetchall()
    return [
        {"task_id": r[0].hex(), "session_id": r[1], "work_dir": r[2]} for r in rows
    ]


async def all_tags(conn: aiomysql.Connection) -> list[str]:
    async with conn.cursor() as cur:
        await cur.execute("SELECT name FROM tags ORDER BY name")
        return [r[0] for r in await cur.fetchall()]


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    return str(value)
