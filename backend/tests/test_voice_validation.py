"""Validación conservadora de transcripciones antes de proponer movimientos."""
import pytest

from app.routers.voice_assistant import _es_orden_unica_afirmativa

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
