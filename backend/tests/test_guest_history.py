import asyncio
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from app.routers import voice_assistant as voice
from app.core.exceptions import ForbiddenError, UnauthorizedError

def test_guest_history_reuses_service(monkeypatch):
    lease=Mock()
    service=Mock()
    payload={"id_vehiculo":1,"limite":10,"total":0,"movimientos":[]}
    service.ultimos.return_value=payload
    request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(guest_control=lease)))
    auth=Mock()
    monkeypatch.setattr(voice,"_assert_guest_vehicle",auth)
    assert asyncio.run(voice.historial_invitado(1,request,"Bearer test",None,service))==payload
    assert lease.validate.call_count==2
    lease.validate.assert_called_with("test",1,require_attached=True)
    auth.assert_called_once_with(None,1)
    service.ultimos.assert_called_once_with(1)

@pytest.mark.parametrize("failure",["token","vehicle","expired"])
def test_guest_history_rejects_unauthorized(monkeypatch,failure):
    lease=Mock()
    service=Mock()
    auth=Mock()
    request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(guest_control=lease)))
    monkeypatch.setattr(voice,"_assert_guest_vehicle",auth)
    if failure=="token":lease.validate.side_effect=UnauthorizedError("Invalid token")
    elif failure=="vehicle":auth.side_effect=ForbiddenError("Invalid vehicle")
    else:lease.validate.side_effect=[None,UnauthorizedError("Expired")]
    with pytest.raises((ForbiddenError,UnauthorizedError)):
        asyncio.run(voice.historial_invitado(1,request,"Bearer test",None,service))
    assert service.ultimos.call_count==(1 if failure=="expired" else 0)
