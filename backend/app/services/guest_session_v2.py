"""Persistent guest session validation, not yet exposed to physical routes."""
from uuid import UUID
from app.core.exceptions import UnauthorizedError
from app.services.guest_permissions_v2 import require_configuration, require_snapshot


class GuestSessionV2:
    def __init__(self, repository):
        self.repo = repository

    def validate(self, session_id, token, vehicle_id, module):
        try:
            session_id = str(UUID(session_id))
        except (TypeError, ValueError, AttributeError) as exc:
            raise UnauthorizedError("Sesión inválida") from exc
        if not isinstance(token, str) or not 32 <= len(token) <= 128:
            raise UnauthorizedError("Credencial inválida")
        require_configuration(self.repo.configuration(), module)
        row = self.repo.validate(session_id, token)
        if (not isinstance(row, dict) or row.get("id_sesion") != session_id
                or row.get("id_vehiculo") != vehicle_id
                or row.get("estado") != "activa"
                or type(row.get("segundos_restantes")) is not int
                or row["segundos_restantes"] <= 0):
            raise UnauthorizedError("Sesión inválida o expirada")
        require_snapshot(row, module)
        return {key: row[key] for key in (
            "id_sesion", "id_vehiculo", "estado", "segundos_restantes"
        )}
