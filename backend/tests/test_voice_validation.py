"""Validación conservadora de transcripciones antes de proponer movimientos."""
import pytest

from app.routers.voice_assistant import _es_comando_toggle, _es_orden_unica_afirmativa

@pytest.mark.parametrize("transcript", [
    "avanza",
    "por favor avanza",
    "gira a la izquierda",
    "gira para la izquierda",
    "sube la pala",
    "retrocede",
])
def test_acepta_una_sola_orden_afirmativa(transcript):
    assert _es_orden_unica_afirmativa(transcript)

@pytest.mark.parametrize("transcript", [
    "no avances",
    "para avanzar",
    "avanza y gira",
    "avanza, gira",
    "avanza. retrocede",
    "avanza gira",
    "gira o avanza",
    "avanza después gira",
    "",
])
def test_rechaza_ordenes_negadas_compuestas_o_vacias(transcript):
    assert not _es_orden_unica_afirmativa(transcript)

@pytest.mark.parametrize("command", [
    "ENCENDIDO",
    "LUCES",
    "MUTEAR_SONIDO",
    "SUBIR_VELOCIDAD",
    "APAGAR_LUCES",
])
def test_identifica_botones_de_estado_alternante(command):
    assert _es_comando_toggle(command)

def test_permite_por_voz_comandos_de_movimiento_no_toggle():
    assert not _es_comando_toggle("AVANZAR")
    assert not _es_comando_toggle("SUBIR_PALA")


from types import SimpleNamespace
from app.services import voice_interpreter as voice


@pytest.mark.parametrize("status, expected", [
    (400, "GEMINI_SOLICITUD"), (401, "GEMINI_CREDENCIALES"),
    (403, "GEMINI_PERMISOS"), (404, "GEMINI_MODELO"),
    (429, "GEMINI_CUOTA"), (500, "GEMINI_SERVICIO"), (503, "GEMINI_SERVICIO"),
])
def test_gemini_provider_errors_are_safe(monkeypatch, caplog, status, expected):
    class ProviderError(Exception):
        code = status

    def fail(*args):
        raise ProviderError("SECRET_NEVER_LOG")

    monkeypatch.setattr(voice, "_gemini", fail)
    settings = SimpleNamespace(gemini_api_key=SimpleNamespace(get_secret_value=lambda: "secret"), voice_gemini_model="test")
    with pytest.raises(voice.GeminiVoiceError) as error:
        voice.interpret_audio(b"audio", "audio/webm", "voice.webm", "gemini", [], settings)
    assert error.value.codigo == expected
    assert error.value.status_code == 503
    assert "SECRET_NEVER_LOG" not in str(error.value) + caplog.text


def test_gemini_missing_key():
    with pytest.raises(voice.GeminiVoiceError) as error:
        voice.interpret_audio(b"audio", "audio/webm", "voice.webm", "gemini", [], SimpleNamespace(gemini_api_key=None))
    assert error.value.codigo == "GEMINI_CONFIG"


def test_gemini_valid_proposal(monkeypatch):
    proposal = {"transcripcion": "avanza", "comando": "AVANZAR"}
    monkeypatch.setattr(voice, "_gemini", lambda *args: proposal)
    settings = SimpleNamespace(gemini_api_key=SimpleNamespace(get_secret_value=lambda: "secret"), voice_gemini_model="test")
    assert voice.interpret_audio(b"audio", "audio/webm", "voice.webm", "gemini", [], settings) == proposal


def test_gemini_invalid_response(monkeypatch):
    def fail(*args):
        raise ValueError("invalid JSON")
    monkeypatch.setattr(voice, "_gemini", fail)
    settings = SimpleNamespace(gemini_api_key=SimpleNamespace(get_secret_value=lambda: "secret"), voice_gemini_model="test")
    with pytest.raises(voice.GeminiVoiceError) as error:
        voice.interpret_audio(b"audio", "audio/webm", "voice.webm", "gemini", [], settings)
    assert error.value.codigo == "GEMINI_RESPUESTA"


@pytest.mark.parametrize("phrase, expected", [
    ("Avanza.", "AVANZAR"),
    ("Por favor, avanza hacia adelante.", "AVANZAR"),
    ("retrocede hacia atrás", "RETROCEDER"),
    ("Gira para la izquierda", "GIRAR_IZQUIERDA"),
    ("levanta el brazo", "SUBIR_BRAZO"),
    ("abre la pala", "ABRIR_PALA"),
    ("detente", "DETENER"),
    ("no avances", None),
    ("avanza y retrocede", None),
    ("¿avanza?", None),
    ("avanza si puedes", None),
    ("avanza, gira", None),
    ("enciende las luces", None),
    ("", None),
])
def test_groq_controlled_aliases(phrase, expected):
    catalog = [{"nombre": n, "activo": True} for n in voice._GROQ_ALIASES]
    assert voice._groq_alias(phrase, catalog) == expected


def test_groq_alias_requires_active_catalog():
    assert voice._groq_alias("avanza", [{"nombre": "AVANZAR", "activo": False}]) is None
    assert voice._groq_alias("avanza", []) is None
    assert voice._groq_alias("avanza", [{"nombre": "AVANZAR", "activo": True}] * 2) is None


# Catálogo real del vehículo 1 aportado por el usuario; solo fixture de pruebas.
_REAL_CATALOG = [{"nombre": name, "id_comando": ident, "codigo": code, "activo": True}
                 for code, (name, ident) in enumerate([
    ("DETENER", 19), ("AVANZAR", 1), ("RETROCEDER", 2), ("GIRAR_IZQUIERDA", 3),
    ("GIRAR_DERECHA", 4), ("SUBIR_BRAZO", 5), ("BAJAR_BRAZO", 7),
    ("ABRIR_PALA", 6), ("CERRAR_PALA", 10), ("LUCES", 20), ("MUTE", 36),
    ("VELOCIDAD", 21), ("ENCENDIDO", 37)])]


@pytest.mark.parametrize("phrase, code", [
    ("detente", 0), ("avanza", 1), ("retrocede", 2), ("gira a la izquierda", 3),
    ("gira a la derecha", 4), ("sube el brazo", 5), ("baja el brazo", 6),
    ("abre la pala", 7), ("cierra la pala", 8), ("cambiar luces", 9),
    ("mute", 10), ("cambiar velocidad", 11), ("alternar encendido", 12),
    ("avanza, avanza", 1),
])
def test_real_catalog_alias(phrase, code):
    assert voice._groq_alias(phrase, _REAL_CATALOG) == _REAL_CATALOG[code]["nombre"]


@pytest.mark.parametrize("phrase", [
    "avanza, avanza, bebe", "avanza, retrocede", "no cambies luces",
    "enciende las luces", "apaga el motor", "aumenta velocidad", "luces y mute",
    "¿luces?", "avanza si puedes", "avanza gira", "",
])
def test_reject_ambiguous_real_catalog(phrase):
    assert voice._groq_alias(phrase, _REAL_CATALOG) is None


@pytest.mark.parametrize("status, expected", [(401,"GROQ_CREDENCIALES"), (429,"GROQ_CUOTA"), (503,"GROQ_SERVICIO")])
def test_groq_safe_errors(monkeypatch, caplog, status, expected):
    class ProviderError(Exception):
        status_code = status
    def fail(*args):
        raise ProviderError("SECRET_NEVER_LOG")
    monkeypatch.setattr(voice, "_groq", fail)
    settings = SimpleNamespace(groq_api_key=SimpleNamespace(get_secret_value=lambda: "secret"),
                               voice_groq_stt_model="test", voice_groq_chat_model="test")
    with pytest.raises(voice.GroqVoiceError) as error:
        voice.interpret_audio(b"audio", "audio/webm", "voice.webm", "groq", [], settings)
    assert error.value.codigo == expected
    assert "SECRET_NEVER_LOG" not in str(error.value) + caplog.text


def test_groq_missing_key():
    with pytest.raises(voice.GroqVoiceError) as error:
        voice.interpret_audio(b"audio", "audio/webm", "voice.webm", "groq", [], SimpleNamespace(groq_api_key=None))
    assert error.value.codigo == "GROQ_CONFIG"
