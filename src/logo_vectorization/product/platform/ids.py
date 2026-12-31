"""Injectable UUIDv7 (RFC 9562) generator."""

from __future__ import annotations

import secrets
import threading
from typing import Protocol
from uuid import UUID

from .clock import Clock, SystemClock


class IdGenerator(Protocol):
    """Generates unique identifiers."""

    def new_id(self) -> UUID:
        """Return a new UUID."""
        ...


class Uuid7Generator:
    """Monotonic RFC 9562 UUIDv7 generator using an injectable clock."""

    def __init__(self, clock: Clock | None = None) -> None:
        self._clock = clock or SystemClock()
        self._lock = threading.Lock()
        self._last_ms = -1
        self._seq = 0

    def new_id(self) -> UUID:
        ts_ms = int(self._clock.now().timestamp() * 1000)
        with self._lock:
            if ts_ms <= self._last_ms:
                ts_ms = self._last_ms
                self._seq = (self._seq + 1) & 0x0FFF
                if self._seq == 0:
                    ts_ms += 1
                    self._last_ms = ts_ms
            else:
                self._last_ms = ts_ms
                self._seq = secrets.randbits(12)
            rand_a = self._seq

        rand_b = secrets.randbits(62)
        value = (
            ((ts_ms & 0xFFFFFFFFFFFF) << 80)
            | (0x7 << 76)
            | ((rand_a & 0x0FFF) << 64)
            | (0x2 << 62)
            | rand_b
        )
        return UUID(int=value)


def new_uuid7(clock: Clock | None = None) -> UUID:
    """Generate a single UUIDv7 using the given or system clock."""
    return Uuid7Generator(clock).new_id()
