"""Monitor persistent guest expiry without releasing reservations."""
import asyncio
import logging

logger = logging.getLogger(__name__)


class GuestExpiryV2:
    def __init__(self, repository, interval_seconds=5, on_pending=None):
        if interval_seconds <= 0:
            raise ValueError("Intervalo inválido")
        self.repo = repository
        self.on_pending = on_pending
        self.interval_seconds = interval_seconds
        self._stop = asyncio.Event()
        self.pending = ()
        self.healthy = False

    async def poll(self):
        try:
            rows = await asyncio.to_thread(self.repo.pending_closures)
            if not isinstance(rows, list):
                raise ValueError("Respuesta de expiración inválida")
            pending = []
            for row in rows:
                if (not isinstance(row, dict) or not row.get("id_sesion")
                        or row.get("estado") != "finalizando"
                        or row.get("reserva_activa") not in (1, True)
                        or row.get("estado_final_sugerido") not in ("cancelada", "expirada")):
                    raise ValueError("Reserva pendiente inválida")
                pending.append({key: row[key] for key in (
                    "id_sesion", "id_vehiculo", "estado", "expiracion",
                    "reserva_activa", "estado_final_sugerido")})
            self.pending = tuple(pending)
            if self.on_pending:
                await self.on_pending(self.pending)
            self.healthy = True
        except Exception:
            # Keep last known pending reservations on failure. No release.
            self.healthy = False
            logger.warning("No se pudo supervisar la expiración de invitados V2")
        return self.healthy

    async def run(self):
        while not self._stop.is_set():
            await self.poll()
            try:
                await asyncio.wait_for(self._stop.wait(), self.interval_seconds)
            except asyncio.TimeoutError:
                pass

    def stop(self):
        self._stop.set()
