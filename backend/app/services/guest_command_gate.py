"""Serialización de órdenes invitadas con prioridad para DETENER."""
import asyncio

from app.core.exceptions import ConflictError


class GuestCommandGate:
    """Una orden activa a la vez; STOP invalida movimientos que estén en cola."""

    def __init__(self):
        self._lock = asyncio.Lock()
        self._stop_requests = 0

    @property
    def stop_pending(self) -> bool:
        return self._stop_requests > 0

    async def movement(self, action):
        if self.stop_pending:
            raise ConflictError("Hay una orden DETENER prioritaria pendiente")
        async with self._lock:
            if self.stop_pending:
                raise ConflictError("La orden de movimiento fue desplazada por DETENER")
            return await action()

    async def stop(self, action):
        self._stop_requests += 1
        try:
            async with self._lock:
                return await action()
        finally:
            self._stop_requests = max(0, self._stop_requests - 1)
