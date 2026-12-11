from typing import List

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from app.services.guest_recovery_v2 import require_no_guest_reservation

from app.core.dependencies import get_db, get_demo_runner, get_demo_service, get_ws_manager
from app.core.exceptions import ConflictError, ForbiddenError
from app.core.security import requiere_admin, requiere_control, requiere_vehiculo
from app.models.common import MensajeOut
from app.models.demo import (
    DemoIn, DemoIniciadaOut, DemoOut, DemoUpdateIn, MovimientoDemoIn,
    MovimientoDemoOut, MovimientoDemoUpdateIn,
)
from app.routers.comunes import AUTH, BD, CONFLICTO, NO_ENCONTRADO, IdDemo, IdMovimientoDemo, IdVehiculo
from app.services.demo_runner import DemoRunner
from app.services.demo_service import DemoService
from app.repositories.auth_repository import AuthRepository

router = APIRouter(prefix="/vehiculos/{id_vehiculo}/demos", tags=["DEMO"])
ERR_LECTURA = {**AUTH, **NO_ENCONTRADO, **BD}
ERR_ADMIN = {**AUTH, **NO_ENCONTRADO, **CONFLICTO, **BD}


# ===================== consultas =====================
@router.get(
    "",
    response_model=List[DemoOut],
    summary="Listar DEMOs autorizadas para el vehículo",
    description=(
        "El administrador consulta el catálogo completo de su inventario autorizado. "
        "El cliente solo recibe las DEMOs que administración le asignó explícitamente."
    ),
    responses=ERR_LECTURA,
)
def listar_demos(
    id_vehiculo: IdVehiculo,
    identidad=Depends(requiere_vehiculo),
    db=Depends(get_db),
    servicio: DemoService = Depends(get_demo_service),
):
    demos = servicio.listar(id_vehiculo)
    if not isinstance(identidad, str) and "user" in identidad.roles:
        repo = AuthRepository(db)
        autorizadas = {d["id_demo"] for d in repo.list_assigned_demos(identidad.id_usuario, id_vehiculo)}
        demos = [demo for demo in demos if int(demo["id_demo"]) in autorizadas]
    return demos


@router.get(
    "/{id_demo}/movimientos",
    response_model=List[MovimientoDemoOut],
    summary="Movimientos ordenados de una DEMO autorizada",
    responses=ERR_LECTURA,
)
def listar_movimientos_demo(
    id_vehiculo: IdVehiculo,
    id_demo: IdDemo,
    identidad=Depends(requiere_vehiculo),
    db=Depends(get_db),
    servicio: DemoService = Depends(get_demo_service),
):
    if (not isinstance(identidad, str) and "user" in identidad.roles
            and not AuthRepository(db).can_access_demo(identidad.id_usuario, id_vehiculo, id_demo)):
        raise ForbiddenError("Esta DEMO no está asignada a tu cuenta.")
    return servicio.movimientos(id_vehiculo, id_demo)


# ===================== administración de demos (admin) =====================
@router.post(
    "", status_code=201, response_model=DemoOut, dependencies=[Depends(requiere_admin), Depends(requiere_vehiculo)],
    summary="Crear una DEMO",
    description="Requiere JWT Bearer con perfil **admin**.\n\n**Stored Procedures:** `sp_obtener_vehiculo`, `sp_crear_demo`, `sp_obtener_demos`.",
    responses=ERR_ADMIN,
)
def crear_demo(id_vehiculo: IdVehiculo, datos: DemoIn, servicio: DemoService = Depends(get_demo_service)):
    return servicio.crear(id_vehiculo, datos)


@router.post(
    "/{id_demo}/actualizar", response_model=DemoOut, dependencies=[Depends(requiere_admin), Depends(requiere_vehiculo)],
    summary="Actualizar una DEMO",
    description="Actualización parcial. Requiere JWT Bearer con perfil **admin**.\n\n**Stored Procedures:** `sp_obtener_demos` (pertenencia), `sp_actualizar_demo`.",
    responses=ERR_ADMIN,
)
def actualizar_demo(id_vehiculo: IdVehiculo, id_demo: IdDemo, datos: DemoUpdateIn,
                    servicio: DemoService = Depends(get_demo_service)):
    return servicio.actualizar(id_vehiculo, id_demo, datos)


@router.post(
    "/{id_demo}/eliminar", response_model=MensajeOut, dependencies=[Depends(requiere_admin), Depends(requiere_vehiculo)],
    summary="Eliminar una DEMO (destructivo)",
    description=(
        "Elimina la demo y, en cascada, sus movimientos. Se rechaza (409) si la demo se está ejecutando. "
        "Requiere JWT Bearer con perfil **admin**.\n\n**Stored Procedures:** `sp_obtener_demos` (pertenencia), `sp_eliminar_demo`."
    ),
    responses=ERR_ADMIN,
)
def eliminar_demo(id_vehiculo: IdVehiculo, id_demo: IdDemo,
                  servicio: DemoService = Depends(get_demo_service),
                  runner: DemoRunner = Depends(get_demo_runner)):
    ejecucion = runner.activa(id_vehiculo)
    if ejecucion and ejecucion.id_demo == id_demo:
        raise ConflictError("La demo se está ejecutando; cancélala primero")
    servicio.eliminar(id_vehiculo, id_demo)
    return {"mensaje": "Demo eliminada", "id": id_demo}


# ===================== movimientos de una demo (admin) =====================
@router.post(
    "/{id_demo}/movimientos", status_code=201, response_model=MovimientoDemoOut,
    dependencies=[Depends(requiere_admin), Depends(requiere_vehiculo)],
    summary="Agregar un movimiento a una DEMO",
    description=(
        "El comando debe ser un comando **activo de este vehículo**; `orden` debe ser único en la demo. "
        "Requiere JWT Bearer con perfil **admin**.\n\n"
        "**Stored Procedures:** `sp_obtener_demos`, `sp_obtener_comandos_vehiculo`, `sp_obtener_movimientos_demo` "
        "(validaciones), `sp_agregar_movimiento_demo`."
    ),
    responses=ERR_ADMIN,
)
def agregar_movimiento(id_vehiculo: IdVehiculo, id_demo: IdDemo, datos: MovimientoDemoIn,
                       servicio: DemoService = Depends(get_demo_service)):
    return servicio.agregar_movimiento(id_vehiculo, id_demo, datos)


@router.post(
    "/{id_demo}/movimientos/{id_demo_movimiento}/actualizar", response_model=MovimientoDemoOut,
    dependencies=[Depends(requiere_admin), Depends(requiere_vehiculo)],
    summary="Actualizar un movimiento de una DEMO",
    description=(
        "Actualización parcial. Requiere JWT Bearer con perfil **admin**.\n\n"
        "**Stored Procedures:** `sp_obtener_movimientos_demo` (pertenencia), `sp_actualizar_movimiento_demo`."
    ),
    responses=ERR_ADMIN,
)
def actualizar_movimiento(id_vehiculo: IdVehiculo, id_demo: IdDemo, id_demo_movimiento: IdMovimientoDemo,
                          datos: MovimientoDemoUpdateIn, servicio: DemoService = Depends(get_demo_service)):
    return servicio.actualizar_movimiento(id_vehiculo, id_demo, id_demo_movimiento, datos)


@router.post(
    "/{id_demo}/movimientos/{id_demo_movimiento}/eliminar", response_model=MensajeOut,
    dependencies=[Depends(requiere_admin), Depends(requiere_vehiculo)],
    summary="Eliminar un movimiento de una DEMO (destructivo)",
    description=(
        "Requiere JWT Bearer con perfil **admin**.\n\n"
        "**Stored Procedures:** `sp_obtener_movimientos_demo` (pertenencia), `sp_eliminar_movimiento_demo`."
    ),
    responses=ERR_ADMIN,
)
def eliminar_movimiento(id_vehiculo: IdVehiculo, id_demo: IdDemo, id_demo_movimiento: IdMovimientoDemo,
                        servicio: DemoService = Depends(get_demo_service)):
    servicio.eliminar_movimiento(id_vehiculo, id_demo, id_demo_movimiento)
    return {"mensaje": "Movimiento eliminado", "id": id_demo_movimiento}


# ===================== ejecución (control) =====================
@router.post(
    "/{id_demo}/iniciar", status_code=202, response_model=DemoIniciadaOut,
    summary="Iniciar una DEMO asignada (se emite por WebSocket)",
    description=(
        "Valida que la demo exista, esté activa y pertenezca al vehículo, y responde **202** de inmediato: "
        "la secuencia se emite en segundo plano por `/ws/vehiculos/{id_vehiculo}` (ws://<HOST_EC2>:8000 en el despliegue actual) "
        "(`demo_inicio`, un `demo_movimiento` por cada uno de los N movimientos y `demo_fin`).\n\n"
        "Respeta `duracion_ms` y `pausa_ms`, actualiza el último comando en RDS y **nunca escribe en el "
        "historial**. Solo una DEMO a la vez por vehículo (409 si ya hay una). Emitir un mensaje no "
        "confirma ejecución física. Requiere JWT Bearer con perfil **user** o **admin**.\n\n"
        "**Stored Procedures:** `sp_obtener_vehiculo`, `sp_obtener_demos`, `sp_obtener_comandos_vehiculo`, "
        "`sp_obtener_movimientos_demo` (lectura); `sp_obtener_estado` + `sp_actualizar_estado` en cada movimiento."
    ),
    responses={**AUTH, **NO_ENCONTRADO, **CONFLICTO, **BD},
)
async def iniciar_demo(
    id_vehiculo: IdVehiculo,
    id_demo: IdDemo,
    request: Request,
    identidad=Depends(requiere_vehiculo),
    control=Depends(requiere_control),
    db=Depends(get_db),
    servicio: DemoService = Depends(get_demo_service),
    runner: DemoRunner = Depends(get_demo_runner),
    manager=Depends(get_ws_manager),
):
    if (not isinstance(identidad, str) and "user" in identidad.roles
            and not AuthRepository(db).can_access_demo(identidad.id_usuario, id_vehiculo, id_demo)):
        raise ForbiddenError("Esta DEMO no está asignada a tu cuenta.")
    if request.app.state.guest_control.is_active():
        raise ConflictError("La placa está reservada por una sesión temporal del asistente")
    if not manager.listo_para_vehiculo(id_vehiculo):
        raise ConflictError(
            "El ESP8266 todavía no está conectado y configurado para este vehículo. "
            "Pulsa Conectar y espera la confirmación."
        )
    preparacion = await run_in_threadpool(servicio.preparar_ejecucion, id_vehiculo, id_demo)
    async with manager.command_admission:
        await run_in_threadpool(require_no_guest_reservation, request.app.state.db)
        if not manager.control_autorizado(id_vehiculo, getattr(control, "id_usuario", None)):
            raise ConflictError("Conecta tu sesión de control antes de iniciar una DEMO")
        if request.app.state.guest_control.is_active() or not manager.listo_para_vehiculo(id_vehiculo):
            raise ConflictError("La placa ya no está disponible")
        ejecucion = runner.iniciar(id_vehiculo, preparacion)
    return {
        "mensaje": "DEMO aceptada: sigue su avance por WebSocket",
        "id_vehiculo": id_vehiculo,
        "id_demo": ejecucion.id_demo,
        "demo": ejecucion.nombre,
        "total_movimientos": ejecucion.total,
        "websocket": f"/ws/vehiculos/{id_vehiculo}",
    }


@router.post(
    "/cancelar", response_model=MensajeOut, dependencies=[Depends(requiere_control), Depends(requiere_vehiculo)],
    summary="Cancelar (DETENER) la DEMO en ejecución",
    description=(
        "Suspende de inmediato la emisión de los movimientos posteriores y emite `demo_cancelada` por "
        "WebSocket. La cancelación tiene prioridad sobre cualquier espera. Si el catálogo del vehículo tiene "
        "un comando `DETENER`, queda como último comando (sin tocar el historial). "
        "Requiere JWT Bearer con perfil **user** o **admin**.\n\n**Stored Procedures:** `sp_actualizar_estado` (solo si hay comando DETENER)."
    ),
    responses={**AUTH, **NO_ENCONTRADO, **BD},
)
async def cancelar_demo(id_vehiculo: IdVehiculo, runner: DemoRunner = Depends(get_demo_runner)):
    ejecucion = await runner.cancelar(id_vehiculo)
    return {"mensaje": "DEMO cancelada", "id": ejecucion.id_demo}
