"""Internal reservation orchestration; not yet wired to physical routes."""
from uuid import uuid4
from app.core.exceptions import ConflictError, ServiceUnavailableError


class GuestAdmissionV2:
    def __init__(self, sessions, reservation):
        self.sessions = sessions
        self.reservation = reservation

    def reserve(self, vehicle_id, module, ttl_seconds):
        # Allocate the identity before the SQL call, so even a lost response
        # leaves an identifiable owner. The caller must serialize admission
        # with every other physical producer and check durable reservations.
        session_id = str(uuid4())
        lease = self.reservation.acquire(session_id, vehicle_id, ttl_seconds)
        if lease is None:
            raise ConflictError("El dispositivo está reservado")
        try:
            result = self.sessions.reserve(vehicle_id, module, session_id=session_id)
            if result.get("id_sesion") != session_id:
                raise ServiceUnavailableError("Identidad de reserva no confirmada")
            return lease, result
        except BaseException:
            # A failed response does not prove that SQL rolled back.
            self.reservation.begin_close(lease.generation)
            raise
