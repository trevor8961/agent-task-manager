"""UUIDv7 contract (stdlib-backed since 2026-12-12; custom impl deleted).

Pins: 16 bytes, version nibble 7, RFC variant, time-ordered prefix, uniqueness.
"""

from __future__ import annotations

from agtm.ids import uuid7


def test_uuid7_version_and_variant_bits() -> None:
    b = uuid7()
    assert len(b) == 16
    assert b[6] >> 4 == 7
    assert b[8] >> 6 == 0b10


def test_uuid7_time_ordered_prefix() -> None:
    prefixes = [int.from_bytes(uuid7()[:6], "big") for _ in range(50)]
    # prefixes[1:] is intentionally one shorter — zip pairwise (strict=False is the point)
    assert all(a <= b for a, b in zip(prefixes, prefixes[1:], strict=False))


def test_uuid7_uniqueness() -> None:
    assert len({uuid7() for _ in range(1000)}) == 1000
