"""Exclusive physical-device reservation primitive for V2.

Not wired to routes yet. All physical command producers must share one
instance, and the database/worker recovery policy must be in place before
anonymous control is enabled. Expiration blocks work but never releases
ownership automatically.
"""
from dataclasses import dataclass
from threading import RLock
from time import monotonic
from uuid import uuid4


@dataclass(frozen=True)
class Reservation:
    owner: str
    vehicle_id: int
    generation: str
    deadline: float
    closing: bool = False


class DeviceReservation:
    def __init__(self, clock=monotonic):
        self._clock = clock
        self._lock = RLock()
        self._current = None

    def acquire(self, owner: str, vehicle_id: int, ttl_seconds: int):
        if not owner or vehicle_id <= 0 or ttl_seconds <= 0:
            raise ValueError("Reserva inválida")
        with self._lock:
            if self._current is not None:
                return None
            self._current = Reservation(
                owner, vehicle_id, uuid4().hex, self._clock() + ttl_seconds
            )
            return self._current

    def current(self):
        with self._lock:
            return self._current

    def permits(self, generation: str, vehicle_id: int) -> bool:
        with self._lock:
            r = self._current
            return bool(r and r.generation == generation
                        and r.vehicle_id == vehicle_id and not r.closing
                        and self._clock() < r.deadline)

    def begin_close(self, generation: str) -> bool:
        with self._lock:
            r = self._current
            if not r or r.generation != generation:
                return False
            self._current = Reservation(
                r.owner, r.vehicle_id, r.generation, r.deadline, True
            )
            return True

    def expired(self):
        with self._lock:
            r = self._current
            if r and self._clock() >= r.deadline:
                self.begin_close(r.generation)
                return self._current
            return None

    def confirm_close(self, generation: str) -> bool:
        """Internal caller must first resolve physical stop and pending tasks."""
        with self._lock:
            r = self._current
            if not r or r.generation != generation or not r.closing:
                return False
            self._current = None
            return True
