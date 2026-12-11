"""Test fixtures: real MySQL (localmysql), schema recreated per test (R-A3: no mocks)."""

from __future__ import annotations

import os

# Tests must hit the test database, never the real one. Set before importing agtm.config.
os.environ.setdefault("DB_NAME", "agenttaskmanager_test")

from pathlib import Path

import aiomysql
import pytest
from pymysql.err import Error as MySQLError  # noqa: E402  (re-exported for tests)

from agtm import config  # noqa: E402
from agtm.ids import uuid7  # noqa: E402
from agtm.migrate import apply_migrations  # noqa: E402

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"


class Db:
    """Thin helper over an autocommit connection + seed factories."""

    def __init__(self, conn: aiomysql.Connection) -> None:
        self.conn = conn

    async def execute(self, sql: str, args: tuple = ()) -> int:
        async with self.conn.cursor() as cur:
            await cur.execute(sql, args)
            return cur.rowcount

    async def fetchall(self, sql: str, args: tuple = ()) -> list[tuple]:
        async with self.conn.cursor() as cur:
            await cur.execute(sql, args)
            return await cur.fetchall()

    async def fetchone(self, sql: str, args: tuple = ()) -> tuple | None:
        async with self.conn.cursor() as cur:
            await cur.execute(sql, args)
            return await cur.fetchone()

    async def count(self, table: str, where: str = "1=1", args: tuple = ()) -> int:
        row = await self.fetchone(f"SELECT COUNT(*) FROM `{table}` WHERE {where}", args)
        return int(row[0])

    async def seed_user(self, name: str = "dev-user") -> bytes:
        uid = uuid7()
        await self.execute("INSERT INTO users (id, name) VALUES (%s, %s)", (uid, name))
        return uid

    async def seed_task(self, owner_id: bytes, title: str = "sample task") -> bytes:
        tid = uuid7()
        await self.execute(
            "INSERT INTO tasks (id, owner_user_id, title, status, priority) "
            "VALUES (%s, %s, %s, %s, %s)",
            (tid, owner_id, title, "pending", 2),
        )
        return tid

    async def seed_subtask(self, task_id: bytes, owner_id: bytes, title: str = "step") -> bytes:
        sid = uuid7()
        await self.execute(
            "INSERT INTO subtasks "
            "(id, task_id, title, status, created_by_user_id, created_by_type) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (sid, task_id, title, "todo", owner_id, "agent"),
        )
        return sid

    async def seed_session(
        self, task_id: bytes, user_id: bytes, session_id: str = "sess-1"
    ) -> bytes:
        gid = uuid7()
        await self.execute(
            "INSERT INTO sessions (id, task_id, user_id, session_id, work_dir, status) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (gid, task_id, user_id, session_id, "/tmp/fake-workdir", "active"),
        )
        return gid

    async def seed_tag(self, name: str) -> bytes:
        tid = uuid7()
        await self.execute("INSERT INTO tags (id, name) VALUES (%s, %s)", (tid, name))
        return tid

    async def seed_checkpoint(self, task_id: bytes, author_user_id: bytes) -> bytes:
        cid = uuid7()
        await self.execute(
            "INSERT INTO checkpoints (id, task_id, author_user_id, brief, kind, status) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (cid, task_id, author_user_id, '{"goal": "g"}', "milestone", "current"),
        )
        return cid


@pytest.fixture
async def db() -> Db:
    conn = await aiomysql.connect(
        host=config.DB_HOST,
        port=config.DB_PORT,
        user=config.DB_USER,
        password=config.DB_PASSWORD,
        db=config.DB_NAME,
        autocommit=True,
    )
    try:
        await _reset_schema(conn)
        yield Db(conn)
    finally:
        conn.close()


async def _reset_schema(conn: aiomysql.Connection) -> None:
    """Drop every table, then apply all migrations — full isolation per test."""
    async with conn.cursor() as cur:
        await cur.execute("SET FOREIGN_KEY_CHECKS=0")
        await cur.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = %s",
            (config.DB_NAME,),
        )
        for (table,) in await cur.fetchall():
            await cur.execute(f"DROP TABLE `{table}`")
        await cur.execute("SET FOREIGN_KEY_CHECKS=1")
    await apply_migrations(conn, MIGRATIONS_DIR)


__all__ = ["Db", "MySQLError", "MIGRATIONS_DIR", "db"]
