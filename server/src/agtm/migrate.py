"""Migration runner: ordered .sql files + schema_migrations ledger (schema.md §迁移).

The ledger table is owned by this runner (CREATE TABLE IF NOT EXISTS);
migration files must NOT create it. File naming: NNN_description.sql.
Statement splitting is naive (split on ';' at end of line, comment lines
skipped) — migration files must keep comments on their own lines only.
"""

from __future__ import annotations

from pathlib import Path

import aiomysql

LEDGER_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
  version    INT UNSIGNED PRIMARY KEY,
  name       VARCHAR(128) NOT NULL,
  applied_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
"""


async def apply_migrations(conn: aiomysql.Connection, migrations_dir: Path) -> list[int]:
    """Apply pending migrations in version order; return the versions applied."""
    async with conn.cursor() as cur:
        await cur.execute(LEDGER_DDL)
        await cur.execute("SELECT version FROM schema_migrations")
        applied = {row[0] for row in await cur.fetchall()}

    ran: list[int] = []
    for path in _migration_files(migrations_dir):
        version = int(path.name.split("_", 1)[0])
        if version in applied:
            continue
        async with conn.cursor() as cur:
            for statement in _split_statements(path.read_text(encoding="utf-8")):
                await cur.execute(statement)
            await cur.execute(
                "INSERT INTO schema_migrations (version, name) VALUES (%s, %s)",
                (version, path.name),
            )
        ran.append(version)
    return ran


def _migration_files(migrations_dir: Path) -> list[Path]:
    return sorted(
        migrations_dir.glob("*.sql"),
        key=lambda p: int(p.name.split("_", 1)[0]),
    )


def _split_statements(sql: str) -> list[str]:
    statements: list[str] = []
    buffer: list[str] = []
    for line in sql.splitlines():
        stripped = line.strip()
        if stripped.startswith("--"):
            continue
        buffer.append(line)
        if stripped.endswith(";"):
            statement = "\n".join(buffer).strip().rstrip(";").strip()
            if statement:
                statements.append(statement)
            buffer = []
    tail = "\n".join(buffer).strip()
    if tail:
        statements.append(tail)
    return statements
