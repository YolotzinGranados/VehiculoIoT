import pytest
from pydantic import ValidationError
from app.core.exceptions import ForbiddenError
from app.routers.voice_assistant import VoiceTestConfirmation, _voice_test_event


def test_preview_uses_catalog_and_distinct_event():
    event = _voice_test_event(1, {"nombre":"AVANZAR","codigo":1,"id_comando":1,"activo":True}, "test")
    assert event["tipo"] == "movimiento_prueba"
    assert event["simulacion"] is True
    assert event["confirmacion_fisica"] is False
    assert event["estado_persistido"] is False
    assert event["codigo"] == 1 and event["id_comando"] == 1
    assert event["request_id"] == "test" and event["event_id"]


@pytest.mark.parametrize("command", [
    {"nombre":"AVANZAR","activo":False},
    {"nombre":"DESCONOCIDO","activo":True},
])
def test_preview_rejects_unavailable_catalog(command):
    with pytest.raises(ForbiddenError):
        _voice_test_event(1, command, "test")


@pytest.mark.parametrize("data", [
    {"tipo":"movimiento","id_comando":1,"request_id":"a"},
    {"tipo":"confirmar_prueba_voz","id_comando":"1","request_id":"a"},
    {"tipo":"confirmar_prueba_voz","id_comando":1,"request_id":"a","codigo":99},
    {"tipo":"confirmar_prueba_voz","id_comando":0,"request_id":"a"},
])
def test_preview_strict_schema(data):
    with pytest.raises(ValidationError):
        VoiceTestConfirmation.model_validate(data)
