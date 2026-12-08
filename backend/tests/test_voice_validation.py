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
