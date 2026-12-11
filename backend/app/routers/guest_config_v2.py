"""Configuración V2 de invitados: consulta administrativa sin secretos."""
from fastapi import APIRouter, Depends
from app.core.dependencies import get_executor
from app.core.security import requiere_admin
from app.core.exceptions import ServiceUnavailableError
from app.repositories.guest_session_repository import GuestSessionRepository

router = APIRouter(prefix="/admin/invitados", tags=["Administración"])

FIELDS = (
    "habilitado", "duracion_minutos", "permitir_control", "permitir_sol",
    "permitir_demos", "permitir_gemelo_digital", "permitir_laboratorio_cv",
    "permitir_laboratorio_sensorial", "max_movimientos_demo",
    "max_duracion_demo_segundos",
)

@router.get("/configuracion", dependencies=[Depends(requiere_admin)])
def configuration(executor=Depends(get_executor)):
    row = GuestSessionRepository(executor).configuration()
    if not row or any(field not in row for field in FIELDS):
        raise ServiceUnavailableError("Configuración de invitados V2 no disponible")
    return {field: row[field] for field in FIELDS}
