"""Configuración central de FastAPI y Amazon RDS."""
import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")

DEFAULT_FRONTEND_ALLOWED_ORIGINS = ("https://yolotzingranados.github.io",)
FRONTEND_ALLOWED_ORIGINS = tuple(
    origin.strip()
    for origin in os.getenv("FRONTEND_ALLOWED_ORIGINS", ",".join(DEFAULT_FRONTEND_ALLOWED_ORIGINS)).split(",")
    if origin.strip()
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Amazon RDS
    db_host: str
    db_port: int = 3306
    db_user: str
    db_password: SecretStr
    db_name: str = "vehiculo_iot"
    db_pool_size: int = 10
    db_connect_timeout: int = 10

    # API Keys heredadas
    api_key_admin: Optional[SecretStr] = None
    api_key_control: Optional[SecretStr] = None
    enable_legacy_api_keys: bool = False

    # Autenticación de usuarios
    auth_secret_key: Optional[SecretStr] = None
    auth_access_ttl_minutes: int = 10
    auth_guest_ttl_minutes: int = 15
    auth_refresh_ttl_days: int = 14

    # Credencial privada de la única placa ESP8266 conectada por WSS
    esp8266_ws_token: Optional[SecretStr] = None

    # Asistente de voz y control temporal invitado
    guest_v2_simulation: bool = False
    guest_control_ttl_seconds: int = 600
    guest_control_vehicle_id: int = 1
    groq_api_key: Optional[SecretStr] = None
    voice_groq_stt_model: str = "whisper-large-v3-turbo"
    voice_groq_chat_model: str = "openai/gpt-oss-120b"
    voice_max_audio_bytes: int = 2_000_000

    # Cookies de sesión
    auth_refresh_cookie_name: str = "iot_refresh"
    auth_csrf_cookie_name: str = "iot_csrf"


@lru_cache
def get_settings() -> Settings:
    return Settings()


def require_database_v2(settings: Settings) -> None:
    """Fail closed before creating pools or accepting traffic on the V2 branch."""
    if settings.db_name != "vehiculo_iot_v2":
        raise RuntimeError("Arranque V2 cancelado: DB_NAME debe ser vehiculo_iot_v2")
