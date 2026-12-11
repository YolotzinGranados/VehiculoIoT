"""Persistent guest session validation, not yet exposed to physical routes."""
from uuid import UUID
from app.core.exceptions import UnauthorizedError, ServiceUnavailableError
from app.services.guest_permissions_v2 import MODULE_FIELDS, require_configuration, require_snapshot


class GuestSessionV2:
    def __init__(self, repository):
        self.repo = repository

    def validate(self, session_id, token, vehicle_id, module, *, include_permissions=False, touch=False):
        try:
            session_id = str(UUID(session_id))
        except (TypeError, ValueError, AttributeError) as exc:
            raise UnauthorizedError("Sesión inválida") from exc
        if not isinstance(token, str) or not 32 <= len(token) <= 128:
            raise UnauthorizedError("Credencial inválida")
        require_configuration(self.repo.configuration(), module)
        row = (self.repo.touch(session_id, token) if touch else self.repo.validate(session_id, token))
        if (not isinstance(row, dict) or row.get("id_sesion") != session_id
                or row.get("id_vehiculo") != vehicle_id
                or row.get("estado") != "activa"
                or type(row.get("segundos_restantes")) is not int
                or row["segundos_restantes"] <= 0):
            raise UnauthorizedError("Sesión inválida o expirada")
        require_snapshot(row, module)
        result = {key: row[key] for key in (
            "id_sesion", "id_vehiculo", "estado", "segundos_restantes"
        )}
        if include_permissions:
            # The SQL validation procedure returns effective permissions, not
            # merely the original session snapshot.
            source = row["permisos"]
            if not isinstance(source, dict):
                raise ServiceUnavailableError("Permisos efectivos inválidos")
            permissions = {
                key: source.get(key) is True or
                (type(source.get(key)) is int and source[key] == 1)
                for key in MODULE_FIELDS
            }
            for key, maximum in (("max_movimientos_demo", 30), ("max_duracion_demo_segundos", 180)):
                value = source.get(key)
                if type(value) is not int or not 1 <= value <= maximum:
                    raise ServiceUnavailableError("Límites efectivos de DEMO inválidos")
                permissions[key] = value
            result["permisos"] = permissions
        return result

    def reserve(self, vehicle_id, module, *, session_id=None):
        """Internal operation; caller must first acquire exclusive device ownership."""
        require_configuration(self.repo.configuration(), module)
        expected_id = str(UUID(session_id)) if session_id is not None else None
        row, token = (self.repo.reserve(vehicle_id, session_id=expected_id)
                      if expected_id is not None else self.repo.reserve(vehicle_id))
        if (not isinstance(row, dict) or row.get("id_vehiculo") != vehicle_id
                or row.get("estado") != "reservada" or not row.get("expiracion")):
            raise ServiceUnavailableError("Respuesta de reserva no válida; requiere reconciliación")
        try:
            session_id = str(UUID(row["id_sesion"]))
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ServiceUnavailableError("Identificador de reserva no válido") from exc
        if expected_id is not None and session_id != expected_id:
            raise ServiceUnavailableError("La reserva devuelta no coincide con la solicitada")
        require_snapshot(row, module)
        return {"id_sesion": session_id, "id_vehiculo": vehicle_id,
                "estado": "reservada", "expiracion": row["expiracion"],
                "access_token": token, "token_type": "bearer"}

    def activate(self, session_id, token, vehicle_id, module):
        """Internal operation; caller retains reservation on any failure."""
        try:
            session_id = str(UUID(session_id))
        except (TypeError, ValueError, AttributeError) as exc:
            raise UnauthorizedError("Sesión inválida") from exc
        if not isinstance(token, str) or not 32 <= len(token) <= 128:
            raise UnauthorizedError("Credencial inválida")
        require_configuration(self.repo.configuration(), module)
        row = self.repo.activate(session_id, token)
        if (not isinstance(row, dict) or row.get("id_sesion") != session_id
                or row.get("id_vehiculo") != vehicle_id or row.get("estado") != "activa"):
            raise UnauthorizedError("No se pudo activar la sesión")
        require_snapshot(row, module)
        return self.validate(session_id, token, vehicle_id, module)
