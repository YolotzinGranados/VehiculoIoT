import asyncio
from unittest.mock import Mock, patch
import pytest
from fastapi.testclient import TestClient
from app.core.exceptions import ConflictError, UnauthorizedError
from app.main import app
from app.services.device_reservation import DeviceReservation
from app.services.guest_admission_v2 import GuestAdmissionV2
from app.services.guest_close_v2 import GuestCloseV2
from app.services.guest_simulation_v2 import GuestSimulationV2


def setup_service():
    db, repo, sessions = Mock(), Mock(), Mock()
    repo.configuration.return_value = {"habilitado": 1, "permitir_sol": 1, "duracion_minutos": 15}
    reservation = DeviceReservation()
    def reserve(vehicle, module, *, session_id):
        return {"id_sesion": session_id, "access_token": "x" * 64}
    sessions.reserve.side_effect = reserve
    sessions.validate.return_value = {"estado": "activa", "segundos_restantes": 60, "permisos": {"sol": True}}
    def close(sid, state):
        return {"id_sesion": sid, "id_vehiculo": 1, "estado": state, "reserva_activa": 0}
    repo.confirm_safe_close.side_effect = close
    service = GuestSimulationV2(db, repo, GuestAdmissionV2(sessions, reservation),
                                sessions, reservation, GuestCloseV2(repo, reservation))
    return repo, sessions, reservation, service


def test_lifecycle_and_exclusive_ownership():
    async def run():
        repo, sessions, reservation, service = setup_service()
        with patch("app.services.guest_simulation_v2.require_no_guest_reservation"):
            result = await service.open(1, "sol")
            sid = reservation.current().owner
            assert result["control_fisico_habilitado"] is False
            with pytest.raises(ConflictError):
                await service.open(1, "sol")
            with pytest.raises(UnauthorizedError):
                await service.close(sid, "wrong", 1)
            await service.status(sid, result["access_token"], 1, touch=True)
            assert sessions.validate.call_args.kwargs["touch"] is True
            assert (await service.close(sid, result["access_token"], 1))["estado"] == "cancelada"
            assert reservation.current() is None
    asyncio.run(run())


def test_reconciliation_never_closes_unknown_reservation():
    async def run():
        repo, _, reservation, service = setup_service()
        await service.reconcile([{"id_sesion": "unknown", "id_vehiculo": 1}])
        repo.confirm_safe_close.assert_not_called()
        with patch("app.services.guest_simulation_v2.require_no_guest_reservation"):
            await service.open(1, "sol")
        sid = reservation.current().owner
        await service.reconcile([{"id_sesion": sid, "id_vehiculo": 1}])
        assert reservation.current() is None
    asyncio.run(run())


def test_public_route_disabled_by_default():
    with patch.object(app.state, "guest_simulation_v2", None, create=True):
        client = TestClient(app)
        assert client.get("/invitado/v2/disponibilidad").json()["habilitado"] is False
        assert client.post("/invitado/v2/sesiones", json={"modulo": "sol"}).status_code == 503
