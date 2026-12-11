"""Control invitado temporal y propuesta de órdenes por voz.

El token de invitado no crea cuentas ni modifica RDS. El control se limita a un
vehículo habilitado para exhibición, una conexión WSS y un lease de corta duración.
"""
import asyncio
import logging
import re
import uuid
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from fastapi import APIRouter, Depends, File, Form, Header, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool

from app.core.config import FRONTEND_ALLOWED_ORIGINS, get_settings
from app.core.dependencies import crear_vehiculo_service, crear_estado_service, get_comando_service, get_db, get_demo_runner, get_demo_service, get_executor, get_historial_service, get_movimiento_service, get_ws_manager
from app.core.exceptions import ConflictError, ForbiddenError, ServiceUnavailableError, UnauthorizedError
from app.models.historial import HistorialOut
from app.models.voice import GuestControlSessionIn, GuestMovementIn, VoiceInterpretOut
from app.repositories.auth_repository import AuthRepository
from app.repositories.guest_session_repository import GuestSessionRepository
from app.services.guest_session_v2 import GuestSessionV2
from app.repositories.comando_repository import ComandoRepository
from app.repositories.demo_repository import DemoRepository
from app.services.comando_service import ComandoService
from app.services.demo_service import DemoService
from app.services.guest_demo_preview import ALLOWED_DEMOS, allowed_catalog, demo_intent, validate_preview, stream_preview
from app.services.voice_interpreter import GroqVoiceError, _groq_alias, _semantic_candidates, interpret_audio
from app.websocket import eventos as ev
from app.websocket.websocket_manager import WebSocketManager

logger = logging.getLogger(__name__)
router = APIRouter()
FIRMWARE_COMMANDS = {
    "AVANZAR", "RETROCEDER", "IZQUIERDA", "DERECHA", "GIRAR_IZQUIERDA", "GIRAR_DERECHA",
    "SUBIR_PALA", "BAJAR_PALA", "SUBIR_BRAZO", "BAJAR_BRAZO",
    "PALA_IZQUIERDA", "PALA_DERECHA", "ABRIR_PALA", "CERRAR_PALA",
    "ENCENDIDO", "ENCENDER_CONTROL", "APAGAR_CONTROL", "ENCENDER", "APAGAR", "APAGADO", "POWER",
    "MUTE", "MUTEAR_SONIDO", "MUTEAR", "DESMUTEAR",
    "VELOCIDAD", "CAMBIO_VELOCIDAD", "SUBIR_VELOCIDAD", "BAJAR_VELOCIDAD",
    "AUMENTAR_VELOCIDAD", "DISMINUIR_VELOCIDAD",
    "LUCES", "ENCENDER_LUCES", "APAGAR_LUCES", "DETENER", "DETENER_TODO",
}

AUDIO_MIMES = {
    "audio/webm", "audio/webm;codecs=opus", "audio/ogg", "audio/wav",
    "audio/x-wav", "audio/mpeg", "audio/mp4", "audio/aac",
}
NEGATION_RE = re.compile(r"\b(no|nunca|jamás|jamas|sin)\b", re.I)
MULTI_RE = re.compile(r"\b(y|e|o|u|pero|aunque|mientras|si|cuando|luego|después|despues|primero|posteriormente|también|además)\b", re.I)

PUNCTUATED_MULTI_RE = re.compile(
    r"[,;.!?]\s*(?=(avanza|avanzar|retrocede|retroceder|gira|girar|"
    r"mueve|mover|sube|subir|baja|bajar|levanta|levantar|"
    r"deten|detener|para|parar|enciende|encender|apaga|apagar)\b)", re.I,
)
ACTION_VERB_RE = re.compile(
    r"\b(avanza|avanzar|retrocede|retroceder|gira|girar|mueve|mover|"
    r"sube|subir|baja|bajar|levanta|levantar|deten|detener|parar|"
    r"enciende|encender|prende|prender|apaga|apagar|activa|activar|"
    r"desactiva|desactivar|mutea|mutear|desmutea|desmutear|silencia|"
    r"silenciar|aumenta|aumentar|disminuye|disminuir)\b", re.I,
)

def _es_orden_unica_afirmativa(transcript: str) -> bool:
    """Rechaza negaciones, conectores y dos verbos de acción aunque no haya conector."""
    text = (transcript or "").strip()
    if not text or NEGATION_RE.search(text) or MULTI_RE.search(text):
        return False
    if PUNCTUATED_MULTI_RE.search(text):
        return False
    actions = ACTION_VERB_RE.findall(text)
    # "para" también es preposición en "gira para la izquierda"; solo cuenta
    # como orden DETENER si aparece al inicio y no acompaña otra acción.
    if re.match(r"^para\b", text, re.I) and actions:
        return False
    return len(actions) <= 1


TOGGLE_COMMANDS = {
    "ENCENDIDO", "ENCENDER_CONTROL", "APAGAR_CONTROL", "ENCENDER", "APAGAR", "APAGADO", "POWER",
    "MUTE", "MUTEAR_SONIDO", "MUTEAR", "DESMUTEAR",
    "VELOCIDAD", "CAMBIO_VELOCIDAD", "SUBIR_VELOCIDAD", "BAJAR_VELOCIDAD",
    "AUMENTAR_VELOCIDAD", "DISMINUIR_VELOCIDAD",
    "LUCES", "ENCENDER_LUCES", "APAGAR_LUCES",
}

def _token_from_header(authorization: str | None) -> str:
    scheme, sep, token = (authorization or "").partition(" ")
    if not sep or scheme.lower() != "bearer" or not token.strip():
        raise UnauthorizedError("Se requiere el token temporal de control")
    return token.strip()


def _normal(value: str) -> str:
    import unicodedata
    value = unicodedata.normalize("NFD", str(value or "").strip().upper())
    value = "".join(c for c in value if unicodedata.category(c) != "Mn")
    return re.sub(r"[ -]+", "_", value)

def _es_comando_toggle(command_name: str) -> bool:
    """Identifica botones de pulso cuyo estado actual no se conoce."""
    return _normal(command_name) in TOGGLE_COMMANDS


def _firmware_compatible(command: dict) -> bool:
    return bool(command.get("activo")) and _normal(command.get("nombre", "")) in FIRMWARE_COMMANDS


def _assert_guest_vehicle(db, vehicle_id: int):
    settings = get_settings()
    if int(vehicle_id) != settings.guest_control_vehicle_id:
        raise ForbiddenError("El asistente solo está autorizado para el vehículo configurado")
    if not AuthRepository(db).can_access_guest_vehicle(vehicle_id):
        raise ForbiddenError("El vehículo no está habilitado para exhibición")


@router.post("/invitado/sesion-control", status_code=201)
async def crear_sesion_control(
    datos: GuestControlSessionIn,
    request: Request,
    db=Depends(get_db),
    runner=Depends(get_demo_runner),
):
    # La ruta se conserva para clientes existentes, sin emitir leases heredados.
    raise ServiceUnavailableError("Sesiones SOL V2 pendientes de integración segura")


@router.get("/invitado/v2/vehiculos/{id_vehiculo}/sesion")
def consultar_sesion_v2(
    id_vehiculo: int, response: Response,
    session_id: str = Header(alias="X-Guest-Session"),
    authorization: str | None = Header(default=None, alias="Authorization"),
    db=Depends(get_db), executor=Depends(get_executor),
):
    """Consulta sin actividad, reserva nueva ni acceso al dispositivo."""
    token = _token_from_header(authorization)
    service = GuestSessionV2(GuestSessionRepository(executor))
    result = service.validate(session_id, token, id_vehiculo, "sol", include_permissions=True)
    _assert_guest_vehicle(db, id_vehiculo)
    response.headers["Cache-Control"] = "no-store"
    return {**result, "control_fisico_habilitado": False}


@router.post("/invitado/v2/vehiculos/{id_vehiculo}/actividad")
def actualizar_actividad_v2(
    id_vehiculo: int, request: Request, response: Response,
    session_id: str = Header(alias="X-Guest-Session"),
    authorization: str | None = Header(default=None, alias="Authorization"),
    db=Depends(get_db),
):
    token = _token_from_header(authorization)
    _assert_guest_vehicle(db, id_vehiculo)
    result = request.app.state.guest_sessions_v2.validate(
        session_id, token, id_vehiculo, "sol", include_permissions=True, touch=True)
    response.headers["Cache-Control"] = "no-store"
    return {**result, "control_fisico_habilitado": False}


@router.delete("/invitado/sesion-control")
def cerrar_sesion_control(
    request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
):
    token = _token_from_header(authorization)
    released = request.app.state.guest_control.release_token(token)
    if released:
        request.app.state.ws_manager.liberar_control_invitado()
    return {"mensaje": "Sesión temporal cerrada"}


@router.get("/invitado/vehiculos/{id_vehiculo}/historial", response_model=HistorialOut)
async def historial_invitado(
    id_vehiculo: int, request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
    db=Depends(get_db), servicio=Depends(get_historial_service),
):
    token = _token_from_header(authorization)
    lease = request.app.state.guest_control
    lease.validate(token, id_vehiculo, require_attached=True)
    await run_in_threadpool(_assert_guest_vehicle, db, id_vehiculo)
    result = await run_in_threadpool(servicio.ultimos, id_vehiculo)
    lease.validate(token, id_vehiculo, require_attached=True)
    return result


@router.get("/invitado/vehiculos/{id_vehiculo}/comandos")
async def catalogo_control_invitado(
    id_vehiculo: int,
    request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
    db=Depends(get_db),
    servicio=Depends(get_comando_service),
):
    token = _token_from_header(authorization)
    request.app.state.guest_control.validate(token, id_vehiculo, require_attached=True)
    await run_in_threadpool(_assert_guest_vehicle, db, id_vehiculo)
    catalog = await run_in_threadpool(servicio.listar_por_vehiculo, id_vehiculo)
    return [command for command in catalog if _firmware_compatible(command)]


@router.post("/invitado/vehiculos/{id_vehiculo}/movimientos", status_code=201)
async def movimiento_invitado(
    id_vehiculo: int,
    datos: GuestMovementIn,
    request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
    db=Depends(get_db),
    servicio=Depends(get_movimiento_service),
    catalogo=Depends(get_comando_service),
    manager: WebSocketManager = Depends(get_ws_manager),
):
    token = _token_from_header(authorization)
    request.app.state.guest_control.validate(token, id_vehiculo, require_attached=True)
    await run_in_threadpool(_assert_guest_vehicle, db, id_vehiculo)
    comandos = await run_in_threadpool(catalogo.listar_por_vehiculo, id_vehiculo)
    seleccionado = next((c for c in comandos if int(c["id_comando"]) == datos.id_comando), None)
    if not seleccionado or not _firmware_compatible(seleccionado):
        raise ForbiddenError("El comando no está activo o no está admitido por el firmware de la excavadora")
    gate = request.app.state.guest_command_gate
    es_stop = _normal(seleccionado["nombre"]) in {"DETENER", "DETENER_TODO"}

    async def ejecutar_orden():
        if not manager.listo_para_vehiculo(id_vehiculo):
            raise ConflictError("La excavadora no está conectada y confirmada para este vehículo")

        if es_stop:
            # STOP llega primero al ESP8266, sin esperar la transacción RDS.
            evento_stop = ev.evento(
                ev.MOVIMIENTO, id_vehiculo,
                comando=seleccionado["nombre"], codigo=int(seleccionado["codigo"]),
                id_comando=int(seleccionado["id_comando"]), origen="ASISTENTE",
            )
            enviado = await manager.enviar_prioritario_a_dispositivo(id_vehiculo, evento_stop)
            if not enviado:
                raise ConflictError("No se pudo enviar DETENER a la placa ESP8266")
            await manager.notificar_clientes_web(id_vehiculo, evento_stop)
            persistido = True
            try:
                resultado = await run_in_threadpool(
                    servicio.ejecutar, id_vehiculo, datos.id_comando, "ASISTENTE"
                )
            except Exception:
                persistido = False
                logger.exception("DETENER fue enviado al ESP8266, pero no se pudo persistir en RDS")
                resultado = {
                    "id_vehiculo": id_vehiculo,
                    "id_comando": int(seleccionado["id_comando"]),
                    "comando": seleccionado["nombre"],
                    "codigo": int(seleccionado["codigo"]),
                    "origen": "ASISTENTE",
                }
            return {
                **resultado,
                "evento_enviado_dispositivo": True,
                "confirmacion_fisica": False,
                "estado_persistido": persistido,
            }

        resultado = await run_in_threadpool(
            servicio.ejecutar, id_vehiculo, datos.id_comando, "ASISTENTE"
        )
        notificados = await manager.enviar_a_vehiculo(
            id_vehiculo,
            ev.evento(
                ev.MOVIMIENTO, id_vehiculo,
                comando=resultado["comando"], codigo=resultado["codigo"],
                id_comando=resultado["id_comando"], origen=resultado["origen"],
            ),
        )
        return {**resultado, "clientes_notificados": notificados}

    if es_stop:
        return await gate.stop(ejecutar_orden)
    return await gate.movement(ejecutar_orden)


@router.get("/invitado/vehiculos/{id_vehiculo}/demos")
async def catalogo_demos_invitado(id_vehiculo: int, request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
    db=Depends(get_db), servicio=Depends(get_demo_service)):
    token = _token_from_header(authorization)
    request.app.state.guest_control.validate(token, id_vehiculo, require_attached=True)
    await run_in_threadpool(_assert_guest_vehicle, db, id_vehiculo)
    rows = await run_in_threadpool(servicio.listar, id_vehiculo)
    request.app.state.guest_control.validate(token, id_vehiculo, require_attached=True)
    return allowed_catalog(id_vehiculo, rows)


@router.post("/voice/interpret", response_model=VoiceInterpretOut)
async def interpretar_voz(
    request: Request,
    audio: UploadFile = File(...),
    provider: str = Form(default="groq"),
    duration_ms: int = Form(..., ge=1, le=8000),
    authorization: str | None = Header(default=None, alias="Authorization"),
    db=Depends(get_db),
    servicio=Depends(get_comando_service),
    demos=Depends(get_demo_service),
    session_id: str | None = Header(default=None, alias="X-Guest-Session"),
):
    token = _token_from_header(authorization)
    simulation = getattr(request.app.state, "guest_simulation_v2", None)
    persistent = isinstance(session_id, str) and bool(session_id)
    if persistent:
        if simulation is None:
            raise ServiceUnavailableError("SOL V2 no disponible")
        vehicle_id = get_settings().guest_control_vehicle_id
        await simulation.status(session_id, token, vehicle_id, module="sol")
    else:
        claims = request.app.state.guest_control.validate_token(token, require_attached=True)
        vehicle_id = int(claims["vehicle_id"])
    await run_in_threadpool(_assert_guest_vehicle, db, vehicle_id)

    received_mime = (audio.content_type or "").lower()
    mime_type = received_mime.split(";", 1)[0].strip()
    if received_mime not in AUDIO_MIMES and mime_type not in AUDIO_MIMES:
        raise ConflictError("Formato de audio no admitido")
    settings = get_settings()
    raw = await audio.read(settings.voice_max_audio_bytes + 1)
    if not raw or len(raw) > settings.voice_max_audio_bytes:
        raise ConflictError("El audio está vacío o supera el límite de 2 MB")

    catalog = await run_in_threadpool(servicio.listar_por_vehiculo, vehicle_id)
    active = [c for c in catalog if _firmware_compatible(c)]
    if not active:
        return VoiceInterpretOut(valido=False, mensaje="El vehículo no tiene comandos activos")

    selected_provider = (provider or "groq").strip().lower()
    try:
        proposal = await run_in_threadpool(
            interpret_audio, raw, mime_type, audio.filename or "voice.webm",
            selected_provider, active, settings,
        )
    except GroqVoiceError:
        raise
    except ValueError as exc:
        raise ConflictError(str(exc)) from exc
    except Exception as exc:
        logger.warning("Voice provider failure: type=%s", type(exc).__name__)
        raise ServiceUnavailableError(
            "No fue posible interpretar el audio. Revisa la configuración del proveedor."
        ) from None

    if persistent:
        await simulation.status(session_id, token, vehicle_id, module="sol")
    transcript = str(proposal.get("transcripcion") or "").strip()
    command_name = proposal.get("comando")
    if not transcript:
        return VoiceInterpretOut(valido=False, mensaje="No se detectó voz en el audio. Revisa el micrófono.")
    if proposal.get("audio_incierto"):
        return VoiceInterpretOut(valido=False, transcripcion=transcript,
                                 mensaje="Audio poco fiable o posible silencio. Graba nuevamente en un lugar tranquilo.")
    intent = demo_intent(transcript)
    if intent and vehicle_id == 1:
        if persistent:
            await simulation.status(session_id, token, vehicle_id, module="demos")
        kind, ident = intent
        if kind != "demo":
            return VoiceInterpretOut(valido=True, transcripcion=transcript, tipo="demo_"+kind,
                                     mensaje="Solicitud de demostraciones de prueba.")
        rows = allowed_catalog(vehicle_id, await run_in_threadpool(demos.listar, vehicle_id))
        selected = next((d for d in rows if d["id_demo"] == ident), None)
        if not selected:
            return VoiceInterpretOut(valido=False, transcripcion=transcript, mensaje="DEMO no autorizada o inactiva.")
        return VoiceInterpretOut(valido=True, transcripcion=transcript, tipo="demo_prueba",
                                 id_demo=ident, demo=selected["nombre"], mensaje="Simulación WSS sin movimiento físico.")
    # Revalidación independiente: alias exacto o propuesta semántica acotada.
    alias = _groq_alias(transcript, active)
    direct_ok = isinstance(command_name, str) and alias is not None and _normal(alias) == _normal(command_name)
    semantic_ok = (not alias and proposal.get("metodo") == "semantico"
                   and isinstance(command_name, str) and command_name in _semantic_candidates(transcript, active))
    if not (direct_ok or semantic_ok):
        return VoiceInterpretOut(
            valido=False, transcripcion=transcript,
            mensaje="No se identificó una única orden afirmativa. Especifica el movimiento y su dirección; brazo sube/baja, pala abre/cierra. Para luces, sonido, velocidad o encendido pide alternar o cambiar el estado.",
        )
    command = next((c for c in active if _normal(c["nombre"]) == _normal(command_name)), None)
    if not command:
        return VoiceInterpretOut(
            valido=False, transcripcion=transcript,
            mensaje="La orden no coincide con un comando activo del catálogo.",
        )

    toggle = _es_comando_toggle(command["nombre"])
    if toggle and _normal(command["nombre"]) not in {"LUCES", "MUTE", "VELOCIDAD", "ENCENDIDO"}:
        return VoiceInterpretOut(valido=False, transcripcion=transcript,
                                 mensaje="Esta variante de alternancia no está habilitada por voz.")

    return VoiceInterpretOut(
        valido=True,
        transcripcion=transcript,
        comando=command["nombre"],
        id_comando=int(command["id_comando"]),
        codigo=int(command["codigo"]),
        # El firmware aplica la duración configurada para cada comando.
        duracion_ms=0,
        mensaje=("Advertencia: este comando alterna el estado actual, que es desconocido. Confirma solo si deseas alternarlo." if toggle else "Propuesta lista. Confirma la orden para ejecutarla; aún no se ha enviado."),
    )


class DemoPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    tipo: Literal["iniciar_demo_prueba", "cancelar_demo_prueba"]
    id_demo: int = Field(gt=0)
    request_id: str = Field(min_length=1, max_length=80)


class VoiceTestConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    tipo: Literal["confirmar_prueba_voz"]
    id_comando: int = Field(gt=0)
    request_id: str = Field(min_length=1, max_length=80)


def _voice_test_event(id_vehiculo: int, command: dict, request_id: str) -> dict:
    if not _firmware_compatible(command):
        raise ForbiddenError("El comando no está activo o permitido")
    return ev.evento(
        "movimiento_prueba", id_vehiculo,
        comando=command["nombre"], codigo=int(command["codigo"]),
        id_comando=int(command["id_comando"]), origen="ASISTENTE",
        simulacion=True, confirmacion_fisica=False, estado_persistido=False,
        request_id=request_id, event_id=uuid.uuid4().hex,
    )


@router.websocket("/invitado/ws/vehiculos/{id_vehiculo}")
async def websocket_control_invitado(websocket: WebSocket, id_vehiculo: int):
    app = websocket.app
    lease = app.state.guest_control
    manager = app.state.ws_manager
    protocols = websocket.scope.get("subprotocols", [])
    token = protocols[1] if len(protocols) >= 2 and protocols[0] == "guest-control" else None
    if not token:
        await websocket.close(code=4401)
        return
    origin = websocket.headers.get("origin")
    if origin and origin not in FRONTEND_ALLOWED_ORIGINS:
        await websocket.close(code=4403)
        return

    claims = None
    registered = False
    demo_task = None
    demo_request = None
    try:
        claims = lease.attach(token, id_vehiculo)
        await run_in_threadpool(_assert_guest_vehicle, app.state.db, id_vehiculo)
        await websocket.accept(subprotocol="guest-control")
        estado_service = crear_estado_service(app.state.db, app.state.executor)
        estado = await run_in_threadpool(estado_service.obtener, id_vehiculo)
        if not manager.registrar(id_vehiculo, websocket, guest=True):
            raise ConflictError("La placa está ocupada por otra sesión de control")
        registered = True
        await manager.seleccionar_vehiculo(id_vehiculo)
        await websocket.send_json(ev.evento_estado_inicial(estado))

        seen_requests = set()
        while True:
            remaining = int(claims["exp"]) - int(__import__("time").time())
            if remaining <= 0:
                await websocket.close(code=4401)
                break
            try:
                message = await asyncio.wait_for(websocket.receive_text(), timeout=remaining)
            except asyncio.TimeoutError:
                await websocket.close(code=4401)
                break
            if message.strip().lower() == "ping":
                lease.validate(token, id_vehiculo, require_attached=True)
                await run_in_threadpool(_assert_guest_vehicle, app.state.db, id_vehiculo)
                await websocket.send_json(ev.evento(ev.PONG, id_vehiculo))
                continue
            # Simulación exclusivamente en este socket. No usa DemoRunner ni gestor físico.
            if '"demo_prueba"' in message or "demo_prueba" in message:
                try:
                    if len(message)>1024:
                        raise ValueError("mensaje demasiado largo")
                    d = DemoPreviewRequest.model_validate_json(message)
                    lease.validate(token,id_vehiculo,require_attached=True)
                    if d.tipo == "cancelar_demo_prueba":
                        if demo_task and not demo_task.done() and demo_request == (d.id_demo,d.request_id):
                            demo_task.cancel()
                            await asyncio.gather(demo_task,return_exceptions=True)
                            await websocket.send_json({"tipo":"demo_prueba_cancelada","id_vehiculo":id_vehiculo,"id_demo":d.id_demo,"request_id":d.request_id,"simulacion":True})
                        continue
                    if demo_task and not demo_task.done():
                        raise ConflictError("Ya hay una simulación en curso")
                    if id_vehiculo!=1 or d.id_demo not in ALLOWED_DEMOS:
                        raise ForbiddenError("DEMO no autorizada")
                    if d.request_id in seen_requests or len(seen_requests)>=200:
                        raise ConflictError("Solicitud repetida o límite alcanzado")
                    db,sp=app.state.db,app.state.executor
                    await run_in_threadpool(_assert_guest_vehicle,db,id_vehiculo)
                    svc=DemoService(db,crear_vehiculo_service(db,sp),DemoRepository(sp),ComandoRepository(sp))
                    prep=await run_in_threadpool(svc.preparar_ejecucion,id_vehiculo,d.id_demo)
                    cs=ComandoService(db,crear_vehiculo_service(db,sp),ComandoRepository(sp),DemoRepository(sp))
                    catalog=await run_in_threadpool(cs.listar_por_vehiculo,id_vehiculo)
                    moves=validate_preview(id_vehiculo,d.id_demo,prep,[c for c in catalog if _firmware_compatible(c)])
                    lease.validate(token,id_vehiculo,require_attached=True)
                    seen_requests.add(d.request_id)
                    demo_request=(d.id_demo,d.request_id)
                    async def simulate(ident=d.id_demo, rid=d.request_id, name=prep["demo"]["nombre"], steps=moves):
                        try:
                            await stream_preview(websocket.send_json,lambda:lease.validate(token,id_vehiculo,require_attached=True),id_vehiculo,ident,name,steps,rid)
                        except asyncio.CancelledError:
                            raise
                        except Exception:
                            try:
                                await websocket.send_json({"tipo":"demo_prueba_error","id_vehiculo":id_vehiculo,"id_demo":ident,"request_id":rid,"simulacion":True,"mensaje":"Simulación interrumpida"})
                            except Exception:
                                pass
                    demo_task=asyncio.create_task(simulate())
                except (ValidationError,ValueError,ConflictError,ForbiddenError) as exc:
                    await websocket.send_json({"tipo":"demo_prueba_error","id_vehiculo":id_vehiculo,"simulacion":True,"mensaje":getattr(exc,"mensaje","Solicitud inválida")})
                continue
            # Exclusivamente prueba WSS: no usa servicio de movimientos,
            # gestor de placa ni escrituras RDS.
            try:
                if len(message) > 1024:
                    raise ValueError("mensaje demasiado largo")
                data = VoiceTestConfirmation.model_validate_json(message)
            except (ValidationError, ValueError):
                await websocket.send_json(ev.evento("error_prueba_voz", id_vehiculo, mensaje="Solicitud de prueba inválida"))
                continue
            try:
                lease.validate(token, id_vehiculo, require_attached=True)
                await run_in_threadpool(_assert_guest_vehicle, app.state.db, id_vehiculo)
                if data.request_id in seen_requests or len(seen_requests) >= 200:
                    raise ConflictError("Prueba repetida o límite de sesión alcanzado")
                db, sp = app.state.db, app.state.executor
                catalog_service = ComandoService(db, crear_vehiculo_service(db, sp), ComandoRepository(sp), DemoRepository(sp))
                catalog = await run_in_threadpool(catalog_service.listar_por_vehiculo, id_vehiculo)
                selected = next((c for c in catalog if int(c["id_comando"]) == data.id_comando), None)
                if not selected:
                    raise ForbiddenError("Comando no encontrado")
                event = _voice_test_event(id_vehiculo, selected, data.request_id)
                lease.validate(token, id_vehiculo, require_attached=True)
                seen_requests.add(data.request_id)
                await websocket.send_json(event)
            except (ConflictError, ForbiddenError) as exc:
                await websocket.send_json(ev.evento("error_prueba_voz", id_vehiculo, request_id=data.request_id, mensaje=exc.mensaje))
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        code = 4403 if isinstance(exc, ForbiddenError) else 4401 if isinstance(exc, UnauthorizedError) else 4409
        try:
            await websocket.close(code=code, reason=str(getattr(exc, "mensaje", "Sesión rechazada"))[:120])
        except Exception:
            pass
    finally:
        if demo_task and not demo_task.done():
            demo_task.cancel()
            await asyncio.gather(demo_task,return_exceptions=True)
        if registered:
            manager.desconectar(id_vehiculo, websocket)
        if claims:
            lease.release(claims["jti"])
            manager.liberar_control_invitado()
