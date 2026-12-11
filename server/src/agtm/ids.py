"""UUIDv7 as 16 raw bytes (ADR-01: BINARY(16), time-ordered, stdlib-generated).

Python 3.14 ships uuid.uuid7 — the earlier hand-rolled implementation was
deleted (user review, 2026-12-12: never own code the stdlib already provides).
"""

from __future__ import annotations

from uuid import uuid7 as _stdlib_uuid7


def uuid7() -> bytes:
    return _stdlib_uuid7().bytes
