"""Migration runner + schema contract tests (real MySQL, no mocks).

Pins: schema.md v1.1 DDL — table set, CHECK constraints, FK orphans rejected,
uniqueness, cascade delete semantics, ledger idempotency.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from agtm.ids import uuid7
from agtm.migrate import apply_migrations
from tests.conftest import Db, MySQLError

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"

EXPECTED_TABLES = {
    "users",
    "tasks",
    "subtasks",
    "tags",
    "task_tags",
    "sessions",
    "checkpoints",
    "events",
    "task_repos",
    "settings",
    "task_deletions",
    "schema_migrations",
}


async def test_schema_creates_expected_tables(db: Db) -> None:
    rows = await db.fetchall(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE()"
    )
    assert {r[0] for r in rows} == EXPECTED_TABLES


async def test_migration_ledger_records_version_1(db: Db) -> None:
    row = await db.fetchone("SELECT version, name FROM schema_migrations")
    assert row is not None
    assert row[0] == 1
    assert str(row[1]).startswith("001_")


async def test_rerun_is_idempotent(db: Db) -> None:
    ran = await apply_migrations(db.conn, MIGRATIONS_DIR)
    assert ran == []
    assert await db.count("tasks") == 0  # schema untouched, no data


async def test_check_rejects_bad_task_status(db: Db) -> None:
    uid = await db.seed_user()
    with pytest.raises(MySQLError, match="(?i)check constraint"):
        await db.execute(
            "INSERT INTO tasks (id, owner_user_id, title, status) VALUES (%s, %s, %s, %s)",
            (uuid7(), uid, "bad", "flying"),
        )


async def test_check_rejects_bad_priority(db: Db) -> None:
    uid = await db.seed_user()
    with pytest.raises(MySQLError, match="(?i)check constraint"):
        await db.execute(
            "INSERT INTO tasks (id, owner_user_id, title, priority) VALUES (%s, %s, %s, %s)",
            (uuid7(), uid, "bad", 5),
        )


async def test_check_rejects_bad_checkpoint_kind(db: Db) -> None:
    uid = await db.seed_user()
    tid = await db.seed_task(uid)
    with pytest.raises(MySQLError, match="(?i)check constraint"):
        await db.execute(
            "INSERT INTO checkpoints (id, task_id, author_user_id, brief, kind) "
            "VALUES (%s, %s, %s, %s, %s)",
            (uuid7(), tid, uid, '{"goal": "g"}', "bogus"),
        )


async def test_fk_rejects_orphan_subtask(db: Db) -> None:
    uid = await db.seed_user()
    with pytest.raises(MySQLError):
        await db.execute(
            "INSERT INTO subtasks (id, task_id, title, created_by_user_id, created_by_type) "
            "VALUES (%s, %s, %s, %s, %s)",
            (uuid7(), uuid7(), "orphan", uid, "agent"),
        )


async def test_fk_rejects_orphan_event(db: Db) -> None:
    uid = await db.seed_user()
    with pytest.raises(MySQLError):
        await db.execute(
            "INSERT INTO events (id, task_id, actor_user_id, actor_type, event_type) "
            "VALUES (%s, %s, %s, %s, %s)",
            (uuid7(), uuid7(), uid, "agent", "task_created"),
        )


async def test_unique_task_session_rejects_duplicate(db: Db) -> None:
    uid = await db.seed_user()
    tid = await db.seed_task(uid)
    await db.seed_session(tid, uid, session_id="sess-1")
    with pytest.raises(MySQLError):
        await db.seed_session(tid, uid, session_id="sess-1")


async def test_delete_task_cascades_children(db: Db) -> None:
    uid = await db.seed_user()
    tid = await db.seed_task(uid)
    sid = await db.seed_subtask(tid, uid)
    gid = await db.seed_session(tid, uid)
    cid = await db.seed_checkpoint(tid, uid)
    await db.execute(
        "INSERT INTO events (id, task_id, actor_user_id, actor_type, event_type) "
        "VALUES (%s, %s, %s, %s, %s)",
        (uuid7(), tid, uid, "agent", "task_created"),
    )

    await db.execute("DELETE FROM tasks WHERE id = %s", (tid,))

    assert await db.count("subtasks", "id = %s", (sid,)) == 0
    assert await db.count("sessions", "id = %s", (gid,)) == 0
    assert await db.count("checkpoints", "id = %s", (cid,)) == 0
    assert await db.count("events", "task_id = %s", (tid,)) == 0


async def test_checkpoint_brief_must_be_valid_json(db: Db) -> None:
    uid = await db.seed_user()
    tid = await db.seed_task(uid)
    with pytest.raises(MySQLError):
        await db.execute(
            "INSERT INTO checkpoints (id, task_id, author_user_id, brief, kind) "
            "VALUES (%s, %s, %s, %s, %s)",
            (uuid7(), tid, uid, "not-json", "milestone"),
        )
