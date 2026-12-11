"""Internal close coordinator. No route or physical stop implementation yet."""
import asyncio
from app.core.exceptions import ConflictError, ServiceUnavailableError


class GuestCloseV2:
    def __init__(self, repository, reservation):
        self.repo = repository
        self.reservation = reservation
        self._lock = asyncio.Lock()

    async def close(self, lease, session_id, stop_and_drain):
        """Caller must bind session_id to the lease and supply trusted stop proof.

        The callback must return True only after pending commands are drained
        and physical motion is safely resolved; a WebSocket send is not proof.
        """
        async with self._lock:
            if lease.owner != session_id:
                raise ConflictError("La sesión no corresponde a la reserva")
            if not self.reservation.begin_close(lease.generation):
                raise ConflictError("La reserva ya no corresponde a la sesión")
            # Stop even if RDS is temporarily unavailable. Never unlock on error.
            try:
                await asyncio.to_thread(self.repo.begin_close, session_id)
            finally:
                safe = await stop_and_drain(lease.vehicle_id)
            if safe is not True:
                raise ServiceUnavailableError("Parada no confirmada; reserva retenida")
            result = await asyncio.to_thread(
                self.repo.confirm_safe_close, session_id, "cancelada")
            if (not isinstance(result, dict) or result.get("id_sesion") != session_id
                    or result.get("id_vehiculo") != lease.vehicle_id
                    or result.get("estado") not in ("cancelada", "expirada")
                    or result.get("reserva_activa") not in (0, False)):
                raise ServiceUnavailableError("Cierre RDS no confirmado; reserva retenida")
            if not self.reservation.confirm_close(lease.generation):
                raise ConflictError("La reserva cambió durante el cierre")
            return {"id_sesion": session_id, "estado": result["estado"]}
