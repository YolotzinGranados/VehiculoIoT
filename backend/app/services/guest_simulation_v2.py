"""Isolated V2 session lifecycle. Never attaches to or commands hardware."""
import asyncio
import hashlib
import hmac
from app.core.exceptions import ConflictError, ForbiddenError, UnauthorizedError
from app.services.guest_permissions_v2 import require_configuration
from app.services.guest_recovery_v2 import require_no_guest_reservation


class GuestSimulationV2:
    def __init__(self, db, repository, admission, sessions, reservation, closer):
        self.db, self.repository = db, repository
        self.admission, self.sessions = admission, sessions
        self.reservation, self.closer = reservation, closer
        self.lock = asyncio.Lock()
        self.token_hash = None
        self.module = None

    async def open(self, vehicle, module):
        async with self.lock:
            config = await asyncio.to_thread(self.repository.configuration)
            require_configuration(config, module)
            ttl = config.get("duracion_minutos")
            if type(ttl) is not int or not 1 <= ttl <= 30:
                raise ForbiddenError("Duración de sesión inválida")
            await asyncio.to_thread(require_no_guest_reservation, self.db)
            lease, result = await asyncio.to_thread(
                self.admission.reserve, vehicle, module, ttl * 60)
            token = result["access_token"]
            self.token_hash = hashlib.sha256(token.encode()).hexdigest()
            self.module = module
            try:
                await asyncio.to_thread(self.sessions.activate, lease.owner, token, vehicle, module)
                status = await asyncio.to_thread(
                    self.sessions.validate, lease.owner, token, vehicle, module, include_permissions=True)
            except Exception:
                await self._close(lease)
                raise
            return {**status, "id_sesion": lease.owner, "access_token": token, "modulo": module,
                    "simulacion": True, "control_fisico_habilitado": False}

    def _authenticate(self, sid, token, vehicle):
        lease = self.reservation.current()
        if (not lease or lease.owner != sid or lease.vehicle_id != vehicle
                or not self.token_hash or not isinstance(token, str)
                or not hmac.compare_digest(self.token_hash, hashlib.sha256(token.encode()).hexdigest())):
            raise UnauthorizedError("Sesión temporal inválida")
        return lease

    async def status(self, sid, token, vehicle, *, touch=False, module=None):
        async with self.lock:
            lease = self._authenticate(sid, token, vehicle)
            if not self.reservation.permits(lease.generation, vehicle):
                raise UnauthorizedError("Sesión temporal expirada o finalizando")
            status = await asyncio.to_thread(
                self.sessions.validate, sid, token, vehicle, module or self.module,
                include_permissions=True, touch=touch)
            return {**status, "simulacion": True, "control_fisico_habilitado": False}

    async def _close(self, lease):
        # This service has no physical dispatch path. Only its own local lease
        # can be closed. Unknown reservations from previous processes remain blocked.
        async def no_physical_work(_vehicle):
            return True
        result = await self.closer.close(lease, lease.owner, no_physical_work)
        self.token_hash = None
        self.module = None
        return result

    async def close(self, sid, token, vehicle):
        async with self.lock:
            return await self._close(self._authenticate(sid, token, vehicle))

    async def reconcile(self, pending):
        async with self.lock:
            lease = self.reservation.current()
            if lease and any(row["id_sesion"] == lease.owner and row["id_vehiculo"] == lease.vehicle_id
                             for row in pending):
                await self._close(lease)
