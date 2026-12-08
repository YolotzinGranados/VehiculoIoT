"""Sesiones efímeras de control invitado, firmadas y sin escrituras en RDS.

El lease es de proceso: la API debe ejecutarse con un único worker mientras no
se configure un almacén compartido de locks (por ejemplo Redis).
"""
import base64
import hashlib
import hmac
import json
import secrets
import threading
import time

from app.core.exceptions import ConflictError, UnauthorizedError


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


class GuestControlLease:
    """Un único lease temporal para la única placa ESP8266 conectada."""

    def __init__(self, secret: str, ttl_seconds: int = 600):
        if not secret or len(secret) < 32:
            raise ValueError("AUTH_SECRET_KEY debe tener al menos 32 caracteres")
        self._secret = secret.encode("utf-8")
        self.ttl_seconds = max(60, min(int(ttl_seconds), 1800))
        self._lock = threading.RLock()
        self._active = None

    def _token(self, vehicle_id: int) -> tuple[str, dict]:
        now = int(time.time())
        payload = {
            "sub": "guest-control",
            "scope": "guest_vehicle_control",
            "vehicle_id": int(vehicle_id),
            "iat": now,
            "exp": now + self.ttl_seconds,
            "jti": secrets.token_urlsafe(18),
        }
        header = {"alg": "HS256", "typ": "JWT"}
        signing = (
            _b64(json.dumps(header, separators=(",", ":")).encode())
            + "."
            + _b64(json.dumps(payload, separators=(",", ":")).encode())
        )
        signature = hmac.new(self._secret, signing.encode("ascii"), hashlib.sha256).digest()
        return signing + "." + _b64(signature), payload

    def _decode(self, token: str) -> dict:
        try:
            head, body, signature = token.split(".")
            signing = f"{head}.{body}"
            expected = hmac.new(self._secret, signing.encode("ascii"), hashlib.sha256).digest()
            if not hmac.compare_digest(expected, _unb64(signature)):
                raise ValueError("firma")
            header = json.loads(_unb64(head))
            payload = json.loads(_unb64(body))
            if header.get("alg") != "HS256" or header.get("typ") != "JWT":
                raise ValueError("algoritmo")
            if payload.get("sub") != "guest-control" or payload.get("scope") != "guest_vehicle_control":
                raise ValueError("scope")
            if int(payload.get("exp", 0)) <= int(time.time()):
                raise ValueError("expirado")
            if int(payload.get("vehicle_id", 0)) <= 0 or not payload.get("jti"):
                raise ValueError("claims")
            return payload
        except Exception as exc:
            raise UnauthorizedError("Sesión temporal inválida o expirada") from exc

    def _purge(self):
        if self._active and self._active["exp"] <= int(time.time()):
            self._active = None

    def issue(self, vehicle_id: int) -> dict:
        with self._lock:
            self._purge()
            if self._active:
                raise ConflictError("La excavadora ya tiene una sesión de control invitado activa")
            token, claims = self._token(vehicle_id)
            self._active = {
                "jti": claims["jti"],
                "vehicle_id": int(vehicle_id),
                "exp": claims["exp"],
                "attached": False,
            }
            return {
                "access_token": token,
                "token_type": "bearer",
                "expires_in": self.ttl_seconds,
                "id_vehiculo": int(vehicle_id),
                "websocket": f"/invitado/ws/vehiculos/{int(vehicle_id)}",
            }

    def validate_token(self, token: str, require_attached: bool = False) -> dict:
        claims = self._decode(token)
        return self.validate(token, int(claims["vehicle_id"]), require_attached)

    def validate(self, token: str, vehicle_id: int, require_attached: bool = False) -> dict:
        claims = self._decode(token)
        with self._lock:
            self._purge()
            active = self._active
            if (
                not active
                or active["jti"] != claims["jti"]
                or active["vehicle_id"] != int(vehicle_id)
                or claims["vehicle_id"] != int(vehicle_id)
            ):
                raise UnauthorizedError("La sesión de control ya no está activa")
            if require_attached and not active["attached"]:
                raise ConflictError("Conecta el asistente al vehículo antes de enviar órdenes")
        return claims

    def attach(self, token: str, vehicle_id: int) -> dict:
        claims = self._decode(token)
        with self._lock:
            self._purge()
            active = self._active
            if (
                not active
                or active["jti"] != claims["jti"]
                or active["vehicle_id"] != int(vehicle_id)
                or claims["vehicle_id"] != int(vehicle_id)
            ):
                raise UnauthorizedError("La sesión de control ya no está activa")
            if active["attached"]:
                raise ConflictError("Esta sesión ya tiene una conexión de control abierta")
            active["attached"] = True
            return claims

    def release(self, jti: str) -> bool:
        with self._lock:
            self._purge()
            if self._active and self._active["jti"] == jti:
                self._active = None
                return True
            return False

    def release_token(self, token: str) -> bool:
        claims = self._decode(token)
        return self.release(claims["jti"])

    def is_active(self) -> bool:
        with self._lock:
            self._purge()
            return self._active is not None

    def is_attached(self) -> bool:
        with self._lock:
            self._purge()
            return bool(self._active and self._active["attached"])
