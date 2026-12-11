import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.core.config import BASE_DIR, FRONTEND_ALLOWED_ORIGINS, get_settings, require_database_v2
from app.core.database import Database
from app.core.dependencies import get_db
from app.core.exceptions import AppError
from app.core.stored_procedures import StoredProcedureExecutor
from app.models.common import ErrorValidacionResponse
from app.routers import admin, auth, comandos, demos, estado, historial, invitado, vehiculos
from app.routers import voice_assistant, guest_config_v2
from app.services.demo_runner import DemoRunner
from app.services.guest_control import GuestControlLease
from app.repositories.guest_session_repository import GuestSessionRepository
from app.services.guest_expiry_v2 import GuestExpiryV2
from app.services.device_reservation import DeviceReservation
from app.services.guest_session_v2 import GuestSessionV2
from app.services.guest_admission_v2 import GuestAdmissionV2
from app.services.guest_close_v2 import GuestCloseV2
from app.services.guest_simulation_v2 import GuestSimulationV2
from app.routers import guest_access_v2
from app.services.guest_command_gate import GuestCommandGate
from app.websocket import router as websocket_router
from app.websocket.websocket_manager import WebSocketManager

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        settings = get_settings()
    except ValidationError as exc:
        raise RuntimeError(
            f"Configuración incompleta. Revisa el archivo {BASE_DIR / '.env'} "
            f"(copia .env.example y complétalo):\n{exc}"
        ) from exc

    require_database_v2(settings)
    if not settings.db_user or not settings.db_password.get_secret_value():
        logger.warning("DB_USER o DB_PASSWORD están vacíos en .env: la conexión a RDS fallará")
    db = Database(settings)
    sp = StoredProcedureExecutor(db)
    manager = WebSocketManager()
    app.state.db = db
    app.state.executor = sp
    app.state.ws_manager = manager
    secret = settings.auth_secret_key.get_secret_value() if settings.auth_secret_key else ""
    app.state.guest_control = GuestControlLease(secret, settings.guest_control_ttl_seconds)
    app.state.guest_command_gate = GuestCommandGate()
    app.state.demo_runner = DemoRunner(db, sp, manager)
    guest_repository = GuestSessionRepository(sp)
    guest_reservation = DeviceReservation()
    app.state.guest_reservation_v2 = guest_reservation
    app.state.guest_sessions_v2 = GuestSessionV2(guest_repository)
    app.state.guest_admission_v2 = GuestAdmissionV2(app.state.guest_sessions_v2, guest_reservation)
    app.state.guest_close_v2 = GuestCloseV2(guest_repository, guest_reservation)
    app.state.guest_simulation_v2 = None
    if settings.guest_v2_simulation:
        app.state.guest_simulation_v2 = GuestSimulationV2(
            db, guest_repository, app.state.guest_admission_v2,
            app.state.guest_sessions_v2, guest_reservation, app.state.guest_close_v2)
    expiry = GuestExpiryV2(guest_repository, on_pending=(
        app.state.guest_simulation_v2.reconcile if app.state.guest_simulation_v2 else None))
    app.state.guest_expiry_v2 = expiry
    expiry_task = asyncio.create_task(expiry.run())
    try:
        yield
    finally:
        expiry.stop()
        try:
            await expiry_task
        finally:
            try:
                await app.state.demo_runner.apagar()
            finally:
                db.close()


app = FastAPI(
    title="API Vehículos IoT",
    description=(
        "Control de vehículos IoT. Datos en Amazon RDS (MySQL) mediante **Stored Procedures**; "
        "eventos en tiempo real por WebSocket en `/ws/vehiculos/{id_vehiculo}`.\n\n"
        "La plataforma utiliza perfiles admin, user y guest. El administrador gestiona inventario, "
        "clientes y asignaciones; el comprador controla únicamente sus unidades asignadas; el invitado "
        "consulta vehículos de exhibición y ejecuta DEMOs temporales."
    ),
    version="1.3.0",
    lifespan=lifespan,
    responses={422: {"model": ErrorValidacionResponse, "description": "Datos de entrada inválidos"}},
    openapi_tags=[
        {"name": "Vehículos", "description": "Consulta y administración de vehículos"},
        {"name": "Comandos", "description": "Catálogo de comandos por vehículo"},
        {"name": "Estado", "description": "Último estado y movimiento individual (estado + historial)"},
        {"name": "Historial", "description": "Últimos movimientos individuales (máx. 10)"},
        {"name": "DEMO", "description": "Secuencias de N movimientos: administración, ejecución y cancelación"},
        {"name": "Administración", "description": "Dashboard, clientes, inventario y asignaciones"},
        {"name": "Invitado", "description": "Catálogo de exhibición, DEMOs y control temporal"},
        {"name": "Asistente de voz", "description": "Interpretación de audio y propuestas de comandos IoT"},
        {"name": "Autenticación", "description": "Inicio de sesión, roles y sesiones"},
        {"name": "Sistema", "description": "Salud del servicio"},
    ],
)

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(guest_config_v2.router)
app.include_router(guest_access_v2.router)
app.include_router(invitado.router)
app.include_router(voice_assistant.router)
app.include_router(vehiculos.router)
app.include_router(comandos.router)
app.include_router(estado.router)
app.include_router(historial.router)
app.include_router(demos.router)
app.include_router(websocket_router.router)


@app.exception_handler(AppError)
async def app_error_handler(_: Request, exc: AppError):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"codigo": exc.codigo, "mensaje": exc.mensaje}},
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, exc: RequestValidationError):
    detalles = [
        {"campo": ".".join(str(p) for p in e["loc"] if p != "body"), "mensaje": e["msg"]}
        for e in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={"error": {"codigo": "VALIDACION", "mensaje": "Datos de entrada inválidos",
                           "detalles": detalles}},
    )


@app.exception_handler(Exception)
async def unhandled_error_handler(_: Request, exc: Exception):
    logger.exception("Error no controlado")  # el detalle solo queda en el log del servidor
    return JSONResponse(
        status_code=500,
        content={"error": {"codigo": "ERROR_INTERNO", "mensaje": "Error interno del servidor"}},
    )

@app.get("/health", tags=["Sistema"], summary="Verifica API y conexión a RDS",
         responses={503: {"description": "Base de datos no disponible"}})
def health(db: Database = Depends(get_db)):
    db.ping()
    return {"estado": "ok", "base_datos": "conectada"}

# ==========================================================
# CORS GLOBAL — CONTROL IoT
# Se registra como middleware para conservar la instancia FastAPI y su estado.
# ==========================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://yolotzingranados.github.io",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    max_age=600,
)
