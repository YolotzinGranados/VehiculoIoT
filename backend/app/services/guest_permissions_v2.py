"""Fail-closed permission checks for V2 guest configuration and snapshots."""
import json

from app.core.exceptions import ForbiddenError

MODULE_FIELDS = {
    "control": "permitir_control",
    "sol": "permitir_sol",
    "demos": "permitir_demos",
    "gemelo_digital": "permitir_gemelo_digital",
    "laboratorio_cv": "permitir_laboratorio_cv",
    "laboratorio_sensorial": "permitir_laboratorio_sensorial",
}


def _enabled(value):
    return value is True or (type(value) is int and value == 1)


def require_configuration(config, module):
    field = MODULE_FIELDS.get(module)
    if not field or not isinstance(config, dict):
        raise ForbiddenError("Configuración de invitados no disponible")
    if not _enabled(config.get("habilitado")) or not _enabled(config.get(field)):
        raise ForbiddenError("Módulo no habilitado para invitados")


def require_snapshot(session, module):
    field = MODULE_FIELDS.get(module)
    if not field or not isinstance(session, dict):
        raise ForbiddenError("Sesión o permiso inválido")
    permissions = session.get("permisos")
    if isinstance(permissions, (str, bytes)):
        try:
            permissions = json.loads(permissions)
        except (ValueError, TypeError):
            permissions = None
    if not isinstance(permissions, dict) or not _enabled(permissions.get(module)):
        raise ForbiddenError("La sesión no autoriza este módulo")
