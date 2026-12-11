"""UUIDv7 as 16 raw bytes (ADR-01: BINARY(16), app-generated, time-ordered).

Layout (RFC 9562): unix_ts_ms(48) | ver(4)=7 | rand_a(12) | var(2)=10 | rand_b(62).
Time-ordering keeps InnoDB clustered-index inserts append-friendly.
"""

from __future__ import annotations

import secrets
import time


def uuid7() -> bytes:
    b = bytearray(16)
    ts_ms = time.time_ns() // 1_000_000
    b[0:6] = ts_ms.to_bytes(6, "big")
    r = secrets.token_bytes(10)
    b[6] = 0x70 | (r[0] & 0x0F)
    b[7] = r[1]
    b[8] = 0x80 | (r[2] & 0x3F)
    b[9:16] = r[3:10]
    return bytes(b)
