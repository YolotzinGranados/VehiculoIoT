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
def test_rechaza_por_voz_todos_los_botones_de_estado_alternante(command):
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
