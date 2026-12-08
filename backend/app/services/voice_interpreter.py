"""Adaptadores de interpretación de audio Gemini/Groq.

Los proveedores solo proponen un nombre de comando. El backend resuelve el ID y
el código desde el catálogo vigente; este módulo nunca ejecuta movimientos.
"""
import json
import re
import logging
import unicodedata

from app.core.exceptions import ServiceUnavailableError

logger = logging.getLogger(__name__)


class GeminiVoiceError(ServiceUnavailableError):
    """Diagnóstico seguro: nunca incluye el cuerpo de error del proveedor."""

    def __init__(self, codigo: str, mensaje: str):
        super().__init__(mensaje)
        self.codigo = codigo


def _gemini_error(exc: Exception) -> GeminiVoiceError:
    code = getattr(exc, "code", None)
    errors = {
        400: ("GEMINI_SOLICITUD", "Gemini rechazó la solicitud o el formato del audio (400)."),
        401: ("GEMINI_CREDENCIALES", "Gemini rechazó las credenciales (401)."),
        403: ("GEMINI_PERMISOS", "Gemini denegó el acceso; revisa permisos y clave API (403)."),
        404: ("GEMINI_MODELO", "Modelo Gemini no disponible; revisa VOICE_GEMINI_MODEL (404)."),
        429: ("GEMINI_CUOTA", "Gemini alcanzó su cuota o límite de solicitudes (429)."),
        500: ("GEMINI_SERVICIO", "Error interno del servicio Gemini (500)."),
        503: ("GEMINI_SERVICIO", "Servicio Gemini temporalmente no disponible (503)."),
    }
    # No registrar exc, response, URL, audio ni datos de autenticación.
    logger.warning("Gemini voice failure: type=%s status=%s", type(exc).__name__, code if isinstance(code, int) else "unknown")
    if isinstance(code, int) and code in errors:
        return GeminiVoiceError(*errors[code])
    if isinstance(exc, ImportError):
        return GeminiVoiceError("GEMINI_SDK", "SDK de Gemini no disponible; instala las dependencias del backend.")
    return GeminiVoiceError("GEMINI_CONEXION", "No se pudo consultar Gemini; revisa la conexión y el registro del servidor.")


class GroqVoiceError(ServiceUnavailableError):
    def __init__(self, codigo: str, mensaje: str):
        super().__init__(mensaje)
        self.codigo = codigo


def _groq_error(exc: Exception) -> GroqVoiceError:
    status = getattr(exc, "status_code", None)
    logger.warning("Groq voice failure: type=%s status=%s", type(exc).__name__, status if isinstance(status, int) else "unknown")
    errors = {
        400: ("GROQ_SOLICITUD", "Groq rechazó el audio o la solicitud (400)."),
        401: ("GROQ_CREDENCIALES", "Groq rechazó las credenciales (401)."),
        403: ("GROQ_PERMISOS", "Groq denegó el acceso (403)."),
        404: ("GROQ_MODELO", "Modelo Groq no disponible (404)."),
        413: ("GROQ_TAMANO", "Groq rechazó el tamaño del audio (413)."),
        422: ("GROQ_SOLICITUD", "Groq no pudo procesar el audio (422)."),
        429: ("GROQ_CUOTA", "Límite de Groq alcanzado (429). Intenta más tarde."),
    }
    if isinstance(status, int) and status in errors:
        return GroqVoiceError(*errors[status])
    if isinstance(status, int) and status >= 500:
        return GroqVoiceError("GROQ_SERVICIO", f"Servicio Groq temporalmente no disponible ({status}).")
    if isinstance(exc, ImportError):
        return GroqVoiceError("GROQ_SDK", "SDK Groq no instalado.")
    if type(exc).__name__ == "APITimeoutError" or isinstance(exc, TimeoutError):
        return GroqVoiceError("GROQ_TIMEOUT", "Groq excedió el tiempo de espera.")
    return GroqVoiceError("GROQ_CONEXION", "No se pudo consultar Groq; revisa la conexión y los registros.")


def _json_object(raw: str) -> dict:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^\`\`\`(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*\`\`\`$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("El proveedor no devolvió JSON")
    value = json.loads(text[start:end + 1])
    if not isinstance(value, dict):
        raise ValueError("La respuesta del proveedor no es un objeto")
    return value


def _prompt(catalog: list[dict]) -> str:
    safe_catalog = [
        {"nombre": str(c["nombre"])}
        for c in catalog if c.get("activo")
    ]
    return (
        "Eres un intérprete de órdenes de una excavadora IoT. Analiza el audio y "
        "devuelve exclusivamente JSON con las claves transcripcion y comando. "
        "comando debe ser exactamente un nombre de esta lista o null: "
        + json.dumps(safe_catalog, ensure_ascii=False)
        + ". No inventes comandos ni códigos. Si hay negación, duda, silencio, "
        "más de una instrucción, una instrucción condicional o un nombre que no "
        "coincida claramente con un único comando, devuelve comando null. "
        "No ejecutes nada. Ejemplo: "
        '{"transcripcion":"avanza","comando":"AVANZAR"}'
    )


def _gemini(audio: bytes, mime_type: str, catalog: list[dict], api_key: str, model: str) -> dict:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model,
        contents=[
            types.Part.from_bytes(data=audio, mime_type=mime_type),
            _prompt(catalog),
        ],
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    return _json_object(getattr(response, "text", "") or "")


# Coincidencias completas: no se extraen órdenes de frases ambiguas.
_GROQ_ALIASES = {
    "AVANZAR": ("avanza", "avanzar", "adelante", "avanza hacia adelante", "avanza hacia delante", "ve hacia adelante"),
    "RETROCEDER": ("retrocede", "retroceder", "reversa", "hacia atras", "ve hacia atras", "retrocede hacia atras"),
    "GIRAR_IZQUIERDA": ("gira a la izquierda", "gira hacia la izquierda", "gira para la izquierda", "girar izquierda", "girar a la izquierda", "izquierda"),
    "GIRAR_DERECHA": ("gira a la derecha", "gira hacia la derecha", "gira para la derecha", "girar derecha", "girar a la derecha", "derecha"),
    "SUBIR_BRAZO": ("sube el brazo", "subir brazo", "levanta el brazo", "subir el brazo"),
    "BAJAR_BRAZO": ("baja el brazo", "bajar brazo", "bajar el brazo"),
    "ABRIR_PALA": ("abre la pala", "abrir pala", "abrir la pala"),
    "CERRAR_PALA": ("cierra la pala", "cerrar pala", "cerrar la pala"),
    "SUBIR_PALA": ("sube la pala", "subir pala", "levanta la pala"),
    "BAJAR_PALA": ("baja la pala", "bajar pala"),
    "DETENER": ("detente", "deten", "detener", "para", "alto", "stop", "deten la excavadora"),
    "DETENER_TODO": ("deten todo", "detener todo"),
    "LUCES": ("luces", "cambiar luces", "cambia las luces", "alternar luces", "alternar las luces"),
    "MUTE": ("mute", "cambiar sonido", "cambia el sonido", "alternar sonido", "alternar el sonido"),
    "VELOCIDAD": ("velocidad", "cambiar velocidad", "cambia la velocidad", "alternar velocidad"),
    "ENCENDIDO": ("encendido", "alternar encendido", "cambiar encendido", "cambia el encendido"),
}


def _groq_alias(transcript: str, catalog: list[dict]) -> str | None:
    text = unicodedata.normalize("NFD", transcript.strip().lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    if "?" in text or "¿" in text:
        return None
    text = re.sub(r"\s+", " ", text).strip(" .!¡")
    text = re.sub(r"^por favor,? ", "", text)
    text = re.sub(r",? por favor$", "", text)
    # Solo se colapsan repeticiones idénticas completas; nunca se eliminan palabras desconocidas.
    parts = [p.strip() for p in re.split(r"[,;.!]+", text) if p.strip()]
    if len(parts) > 1 and len(set(parts)) == 1:
        text = parts[0]
    matches = []
    for command in catalog:
        if not command.get("activo"):
            continue
        name = str(command.get("nombre", ""))
        canonical = re.sub(r"[ -]+", "_", name.strip().upper())
        if text in _GROQ_ALIASES.get(canonical, ()):
            matches.append(name)
    return matches[0] if len(matches) == 1 else None


def _groq(audio: bytes, mime_type: str, filename: str, catalog: list[dict],
          api_key: str, stt_model: str, chat_model: str) -> dict:
    from groq import Groq

    client = Groq(api_key=api_key, timeout=30.0, max_retries=0)
    transcription = client.audio.transcriptions.create(
        file=(filename, audio),
        model=stt_model,
        language="es",
        response_format="verbose_json",
        temperature=0,
        prompt="Español de México. Terminología de maquinaria: excavadora, brazo, pala, dirección, luces, sonido, velocidad, encendido. Transcripción literal.",
    )
    transcript = str(getattr(transcription, "text", "") or "").strip()
    # Umbrales conservadores iniciales, sujetos a calibración con audio real.
    segments = getattr(transcription, "segments", None) or []
    def metric(segment, name):
        return segment.get(name) if isinstance(segment, dict) else getattr(segment, name, None)
    for segment in segments:
        silence = metric(segment, "no_speech_prob")
        confidence = metric(segment, "avg_logprob")
        if ((isinstance(silence, (int, float)) and silence >= 0.6)
                or (isinstance(confidence, (int, float)) and confidence < -1.0)):
            return {"transcripcion": transcript, "comando": None, "audio_incierto": True}
    # Un vocabulario cerrado evita inferencias de movimiento y ahorra una llamada LLM.
    # Las expresiones fuera del catálogo explícito se rechazan, no se adivinan.
    return {"transcripcion": transcript, "comando": _groq_alias(transcript, catalog)}


def interpret_audio(audio: bytes, mime_type: str, filename: str, provider: str,
                    catalog: list[dict], settings) -> dict:
    if provider == "gemini":
        key = settings.gemini_api_key.get_secret_value() if settings.gemini_api_key else ""
        if not key or not key.strip():
            logger.warning("Gemini voice failure: missing API key")
            raise GeminiVoiceError("GEMINI_CONFIG", "GEMINI_API_KEY no está configurada en el servidor.")
        try:
            return _gemini(audio, mime_type, catalog, key.strip(), settings.voice_gemini_model)
        except ValueError as exc:
            logger.warning("Gemini voice failure: invalid response or SDK input")
            raise GeminiVoiceError("GEMINI_RESPUESTA", "Gemini no devolvió una propuesta JSON válida o rechazó los datos de entrada.") from None
        except Exception as exc:
            raise _gemini_error(exc) from None
    if provider == "groq":
        key = settings.groq_api_key.get_secret_value() if settings.groq_api_key else ""
        if not key or not key.strip():
            raise GroqVoiceError("GROQ_CONFIG", "GROQ_API_KEY no está configurada en el servidor.")
        try:
            return _groq(
                audio, mime_type, filename, catalog, key.strip(),
                settings.voice_groq_stt_model, settings.voice_groq_chat_model,
            )
        except Exception as exc:
            raise _groq_error(exc) from None
    raise ValueError("Proveedor no válido; selecciona Gemini o Groq")
