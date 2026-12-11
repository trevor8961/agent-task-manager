"""Connection + bootstrap shared by HTTP app and MCP server (single DB, one truth)."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

import aiomysql

from agtm import config
from agtm.ids import uuid7
from agtm.migrate import apply_migrations

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"

DEFAULT_USER = os.environ.get("ATM_USER", "dev")


async def connect(db_name: str | None = None) -> aiomysql.Connection:
    return await aiomysql.connect(
        host=config.DB_HOST,
        port=config.DB_PORT,
        user=config.DB_USER,
        password=config.DB_PASSWORD,
        db=db_name or config.DB_NAME,
        autocommit=True,
    )


@asynccontextmanager
async def session(db_name: str | None = None):
    conn = await connect(db_name)
    try:
        yield conn
    finally:
        conn.close()


async def bootstrap(db_name: str | None = None) -> bytes:
    """Apply pending migrations + ensure the default user exists; return user id."""
    conn = await connect(db_name)
    try:
        await apply_migrations(conn, MIGRATIONS_DIR)
        async with conn.cursor() as cur:
            await cur.execute(
                "INSERT INTO users (id, name) SELECT %s, %s FROM DUAL "
                "WHERE NOT EXISTS (SELECT 1 FROM users WHERE name = %s)",
                (uuid7(), DEFAULT_USER, DEFAULT_USER),
            )
            await cur.execute(
                "SELECT id FROM users WHERE name = %s", (DEFAULT_USER,)
            )
            row = await cur.fetchone()
        return row[0]
    finally:
        conn.close()
