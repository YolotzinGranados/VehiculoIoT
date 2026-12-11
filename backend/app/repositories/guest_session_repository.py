"""Persistencia de invitados V2; no concede acceso físico por sí sola."""
import hashlib
import json
import secrets
import uuid


class GuestSessionRepository:
    def __init__(self, executor):
        self._sp = executor

    @staticmethod
    def _hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def _decode(row):
        if row is None:
            return None
        result = dict(row)
        if isinstance(result.get("permisos"), (str, bytes)):
            result["permisos"] = json.loads(result["permisos"])
        return result

    def configuration(self):
        return self._sp.call_one("sp_obtener_configuracion_invitado")

    def update_configuration(self, *, habilitado, duracion_minutos,
                             permitir_control, permitir_sol, permitir_demos,
                             permitir_gemelo_digital, permitir_laboratorio_cv,
                             permitir_laboratorio_sensorial, max_movimientos_demo,
                             max_duracion_demo_segundos):
        return self._sp.call_one("sp_actualizar_configuracion_invitado", (
            habilitado, duracion_minutos, permitir_control, permitir_sol,
            permitir_demos, permitir_gemelo_digital, permitir_laboratorio_cv,
            permitir_laboratorio_sensorial, max_movimientos_demo,
            max_duracion_demo_segundos,
        ))

    def reserve(self, vehicle_id: int, *, session_id=None):
        session_id = str(uuid.UUID(session_id)) if session_id is not None else str(uuid.uuid4())
        token = secrets.token_urlsafe(48)
        row = self._decode(self._sp.call_one(
            "sp_crear_sesion_invitado",
            (session_id, vehicle_id, self._hash(token)),
        ))
        if row is None:
            raise RuntimeError("La reserva no devolvió una sesión")
        return row, token

    def activate(self, session_id: str, token: str):
        return self._decode(self._sp.call_one(
            "sp_activar_sesion_invitado", (session_id, self._hash(token))
        ))

    def validate(self, session_id: str, token: str):
        return self._decode(self._sp.call_one(
            "sp_validar_sesion_invitado", (session_id, self._hash(token))
        ))

    def touch(self, session_id: str, token: str):
        return self._decode(self._sp.call_one(
            "sp_actualizar_actividad_invitado", (session_id, self._hash(token))
        ))

    def begin_close(self, session_id: str):
        return self._sp.call_one(
            "sp_finalizar_sesion_invitado", (session_id, "cancelada", 0)
        )

    def confirm_safe_close(self, session_id: str, final_state: str):
        """Solo invocar internamente tras resolver la parada y cancelar tareas."""
        if final_state not in {"finalizada", "cancelada", "expirada"}:
            raise ValueError("Estado final inválido")
        return self._sp.call_one(
            "sp_finalizar_sesion_invitado", (session_id, final_state, 1)
        )

    def pending_closures(self):
        return self._sp.call("sp_expirar_sesiones_invitado")
