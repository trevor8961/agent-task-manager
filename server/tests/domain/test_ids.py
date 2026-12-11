"""UUIDv7 generator (ADR-01: BINARY(16), app-generated, time-ordered)."""

from __future__ import annotations

from agtm.ids import uuid7


def test_uuid7_version_and_variant_bits() -> None:
    b = uuid7()
    assert len(b) == 16
    assert b[6] >> 4 == 7  # version nibble
    assert b[8] >> 6 == 0b10  # RFC 4122 variant


def test_uuid7_time_ordered_prefix() -> None:
    prefixes = [int.from_bytes(uuid7()[:6], "big") for _ in range(50)]
    # prefixes[1:] is intentionally one shorter — zip pairwise (strict=False is the point)
    assert all(a <= b for a, b in zip(prefixes, prefixes[1:], strict=False))


def test_uuid7_uniqueness() -> None:
    assert len({uuid7() for _ in range(1000)}) == 1000
