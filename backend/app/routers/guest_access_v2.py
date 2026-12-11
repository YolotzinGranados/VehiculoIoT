"""Guest access API for an explicitly isolated, hardware-disabled instance."""
import asyncio
from typing import Literal
from fastapi import APIRouter, Depends, Header, Request, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict
from app.core.config import get_settings, FRONTEND_ALLOWED_ORIGINS
from app.core.exceptions import AppError, ForbiddenError, ServiceUnavailableError, UnauthorizedError
from app.core.dependencies import get_comando_service, get_demo_service
from app.services.guest_demo_preview import allowed_catalog, validate_preview
from app.repositories.guest_session_repository import GuestSessionRepository
from app.services.guest_permissions_v2 import MODULE_FIELDS, _enabled

router = APIRouter(prefix="/invitado/v2", tags=["Invitado V2"])


class AccessIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    modulo: Literal["control", "sol", "demos", "gemelo_digital", "laboratorio_cv", "laboratorio_sensorial"]


def service_for(app):
    service = getattr(app.state, "guest_simulation_v2", None)
    if service is None:
        raise ServiceUnavailableError("Acceso temporal V2 no habilitado")
    return service


def credential(authorization):
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not 32 <= len(token) <= 128:
        raise UnauthorizedError("Credencial temporal inválida")
    return token


@router.get("/disponibilidad")
async def availability(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    service = getattr(request.app.state, "guest_simulation_v2", None)
    if service is None:
        return {"simulacion": False, "habilitado": False, "modulos": []}
    config = await asyncio.to_thread(service.repository.configuration)
    if not isinstance(config, dict):
        raise ServiceUnavailableError("Configuración no disponible")
    return {"simulacion": True, "habilitado": _enabled(config.get("habilitado")),
            "id_vehiculo": get_settings().guest_control_vehicle_id,
            "modulos": [module for module, field in MODULE_FIELDS.items() if _enabled(config.get(field))]}


@router.post("/sesiones", status_code=201)
async def open_session(data: AccessIn, request: Request, response: Response):
    service = service_for(request.app)
    response.headers["Cache-Control"] = "no-store"
    return await service.open(get_settings().guest_control_vehicle_id, data.modulo)


@router.delete("/sesiones/{session_id}")
async def close_session(session_id: str, request: Request, response: Response,
                        authorization: str | None = Header(default=None)):
    response.headers["Cache-Control"] = "no-store"
    return await service_for(request.app).close(
        session_id, credential(authorization), get_settings().guest_control_vehicle_id)


@router.websocket("/ws/sesiones/{session_id}")
async def session_socket(websocket: WebSocket, session_id: str):
    origin = websocket.headers.get("origin")
    if origin and origin not in FRONTEND_ALLOWED_ORIGINS:
        await websocket.close(code=4403)
        return
    protocols = websocket.scope.get("subprotocols", [])
    if len(protocols) != 2 or protocols[0] != "bearer":
        await websocket.close(code=4401)
        return
    token = protocols[1]
    try:
        service = service_for(websocket.app)
        vehicle = get_settings().guest_control_vehicle_id
        status = await service.status(session_id, token, vehicle)
    except AppError:
        await websocket.close(code=4403)
        return
    await websocket.accept(subprotocol="bearer")
    try:
        while True:
            await websocket.send_json({"tipo": "sesion", **status})
            try:
                message = await asyncio.wait_for(websocket.receive_text(), timeout=5)
            except asyncio.TimeoutError:
                message = None
            if message not in (None, "ping"):
                await websocket.close(code=4403)
                return
            status = await service.status(session_id, token, vehicle, touch=message == "ping")
    except WebSocketDisconnect:
        pass
    except AppError:
        await websocket.close(code=4401)


@router.get("/sesiones/{session_id}/comandos")
async def commands(session_id: str, request: Request, response: Response,
                   modulo: Literal["control", "sol"] = "control",
                   authorization: str | None = Header(default=None),
                   catalog=Depends(get_comando_service)):
    service, token = service_for(request.app), credential(authorization)
    vehicle = get_settings().guest_control_vehicle_id
    await service.status(session_id, token, vehicle, module=modulo)
    rows = await asyncio.to_thread(catalog.listar_por_vehiculo, vehicle)
    await service.status(session_id, token, vehicle, module=modulo)
    response.headers["Cache-Control"] = "no-store"
    return [row for row in rows if row.get("activo")]


@router.get("/sesiones/{session_id}/demos")
async def demos(session_id: str, request: Request, response: Response,
                authorization: str | None = Header(default=None),
                demo_service=Depends(get_demo_service)):
    service, token = service_for(request.app), credential(authorization)
    vehicle = get_settings().guest_control_vehicle_id
    await service.status(session_id, token, vehicle, module="demos")
    rows = await asyncio.to_thread(demo_service.listar, vehicle)
    await service.status(session_id, token, vehicle, module="demos")
    response.headers["Cache-Control"] = "no-store"
    return allowed_catalog(vehicle, rows)


@router.get("/sesiones/{session_id}/demos/{demo_id}/secuencia")
async def demo_sequence(session_id: str, demo_id: int, request: Request, response: Response,
                        authorization: str | None = Header(default=None),
                        demo_service=Depends(get_demo_service), catalog=Depends(get_comando_service)):
    service, token = service_for(request.app), credential(authorization)
    vehicle = get_settings().guest_control_vehicle_id
    await service.status(session_id, token, vehicle, module="demos")
    prep = await asyncio.to_thread(demo_service.preparar_ejecucion, vehicle, demo_id)
    rows = await asyncio.to_thread(catalog.listar_por_vehiculo, vehicle)
    status = await service.status(session_id, token, vehicle, module="demos")
    limits = status["permisos"]
    moves = validate_preview(vehicle, demo_id, prep, rows,
                             max_movimientos=limits["max_movimientos_demo"],
                             max_duracion_segundos=limits["max_duracion_demo_segundos"])
    response.headers["Cache-Control"] = "no-store"
    return {"simulacion": True, "confirmacion_fisica": False,
            "movimientos": moves, "id_demo": demo_id}
