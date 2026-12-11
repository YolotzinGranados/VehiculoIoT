"""Catálogo y demostraciones limitadas para el perfil invitado."""
from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool

from app.core.auth import require_roles
from app.core.dependencies import get_db, get_demo_runner, get_demo_service, get_vehiculo_service, get_ws_manager
from app.core.exceptions import ConflictError, ForbiddenError
from app.repositories.auth_repository import AuthRepository
from app.services.demo_runner import DemoRunner
from app.services.demo_service import DemoService
from app.services.vehiculo_service import VehiculoService
router = APIRouter(prefix="/invitado", tags=["Invitado"])
solo_invitado = require_roles("guest")


@router.get("/catalogo", dependencies=[Depends(solo_invitado)])
def catalogo(
    db=Depends(get_db),
    servicio: VehiculoService = Depends(get_vehiculo_service),
    demos: DemoService = Depends(get_demo_service),
):
    """Muestra vehículos de exhibición y solo DEMOs activas, configuradas y seguras."""
    with db.connection() as conn:
        cur = conn.cursor()
        try:
            cur.execute(
                """
                SELECT v.id_vehiculo
                FROM vehiculos v
                WHERE v.activo = TRUE
                  AND v.es_exhibicion = TRUE
                  AND NOT EXISTS (
                    SELECT 1
                    FROM auth_vehiculo_asignaciones a
                    WHERE a.id_vehiculo = v.id_vehiculo
                      AND a.estado = 'activa'
                      AND a.fecha_revocacion IS NULL
                  )
                ORDER BY v.id_vehiculo
                """
            )
            ids = [int(row[0]) for row in (cur.fetchall() or [])]
        finally:
            cur.close()

    result = []
    for vehicle_id in ids:
        vehicle = servicio.obtener(vehicle_id)
        demos_publicadas = []
        for demo in (vehicle.get("demos") or []):
            if not demo.get("activo"):
                continue
            movimientos = demos.movimientos(vehicle_id, int(demo["id_demo"]))
            if not movimientos or len(movimientos) > 30:
                continue
            duracion_total = sum(
                int(mov.get("duracion_ms") or 0) + int(mov.get("pausa_ms") or 0)
                for mov in movimientos
            )
            if duracion_total > 180000:
                continue
            demos_publicadas.append({
                "id_demo": int(demo["id_demo"]),
                "nombre": demo["nombre"],
                "descripcion": demo.get("descripcion"),
                "activo": True,
                "total_movimientos": len(movimientos),
            })

        if demos_publicadas:
            result.append({
                "id_vehiculo": int(vehicle["id_vehiculo"]),
                "nombre": vehicle["nombre"],
                "modelo": vehicle.get("modelo"),
                "descripcion": vehicle.get("descripcion"),
                "microcontrolador": vehicle.get("microcontrolador"),
                "demos": demos_publicadas,
            })
    return result

@router.post(
    "/vehiculos/{id_vehiculo}/demos/{id_demo}/iniciar",
    status_code=202,
    dependencies=[Depends(solo_invitado)],
)
async def iniciar_demo_invitado(
    id_vehiculo: int,
    id_demo: int,
    request: Request,
    db=Depends(get_db),
    servicio: DemoService = Depends(get_demo_service),
    runner: DemoRunner = Depends(get_demo_runner),
    manager=Depends(get_ws_manager),
):
    # Legacy guest JWTs must not bypass the V2 durable reservation lifecycle.
    raise ForbiddenError("La ejecución de DEMOs con cuentas de invitado heredadas está deshabilitada en V2")
