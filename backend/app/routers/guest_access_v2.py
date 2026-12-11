"""Guest access API for an explicitly isolated, hardware-disabled instance."""
import asyncio
from typing import Literal
from fastapi import APIRouter, Header, Request, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict
from app.core.config import get_settings, FRONTEND_ALLOWED_ORIGINS
from app.core.exceptions import AppError, ServiceUnavailableError, UnauthorizedError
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
