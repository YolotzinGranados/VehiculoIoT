"""Configuración V2 de invitados: consulta administrativa sin secretos."""
from fastapi import APIRouter, Depends, Request, Response
from app.core.dependencies import get_executor, get_db
from app.services.guest_recovery_v2 import list_pending_reservations
from app.core.auth import require_roles
from app.core.config import get_settings
from pydantic import BaseModel, ConfigDict, StrictBool, Field
from app.core.exceptions import ServiceUnavailableError, ConflictError
from app.repositories.guest_session_repository import GuestSessionRepository

router = APIRouter(prefix="/admin/invitados", tags=["Administración"])
solo_admin = require_roles("admin")

FIELDS = (
    "habilitado", "duracion_minutos", "permitir_control", "permitir_sol",
    "permitir_demos", "permitir_gemelo_digital", "permitir_laboratorio_cv",
    "permitir_laboratorio_sensorial", "max_movimientos_demo",
    "max_duracion_demo_segundos",
)

@router.get("/configuracion", dependencies=[Depends(solo_admin)])
def configuration(executor=Depends(get_executor)):
    row = GuestSessionRepository(executor).configuration()
    if not row or any(field not in row for field in FIELDS):
        raise ServiceUnavailableError("Configuración de invitados V2 no disponible")
    return {field: row[field] for field in FIELDS}


class GuestConfigurationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    habilitado: StrictBool
    duracion_minutos: int = Field(ge=1, le=30, strict=True)
    permitir_control: StrictBool
    permitir_sol: StrictBool
    permitir_demos: StrictBool
    permitir_gemelo_digital: StrictBool
    permitir_laboratorio_cv: StrictBool
    permitir_laboratorio_sensorial: StrictBool
    max_movimientos_demo: int = Field(ge=1, le=30, strict=True)
    max_duracion_demo_segundos: int = Field(ge=1, le=180, strict=True)


@router.put("/configuracion", dependencies=[Depends(solo_admin)])
def update_configuration(data: GuestConfigurationIn, executor=Depends(get_executor)):
    # Deliberately prevent enabling guest sessions until all command paths
    # enforce the durable lease and closure policy.
    if data.habilitado and not get_settings().guest_v2_simulation:
        raise ConflictError("El acceso de invitados aún no está disponible en V2")
    GuestSessionRepository(executor).update_configuration(**data.model_dump())
    return configuration(executor)


@router.get("/reservas-pendientes", dependencies=[Depends(solo_admin)])
def pending_reservations(response: Response, db=Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    rows = list_pending_reservations(db)
    return {"bloqueado": bool(rows), "reservas": rows}


@router.get("/supervision", dependencies=[Depends(solo_admin)])
async def supervision(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    supervisor = getattr(request.app.state, "guest_expiry_v2", None)
    if supervisor is None:
        raise ServiceUnavailableError("Supervisor de invitados no disponible")
    return {"saludable": supervisor.healthy,
            "intervalo_segundos": supervisor.interval_seconds,
            "pendientes_ultima_consulta": len(supervisor.pending)}
