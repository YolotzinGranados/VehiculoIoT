import asyncio
from unittest.mock import Mock, AsyncMock
import pytest
from app.core.exceptions import ServiceUnavailableError
from app.services.device_reservation import DeviceReservation
from app.services.guest_close_v2 import GuestCloseV2


def setup_close():
    repo = Mock()
    repo.confirm_safe_close.return_value = {
        "id_sesion": "session", "estado": "cancelada", "reserva_activa": 0}
    reservation = DeviceReservation()
    lease = reservation.acquire("session", 1, 30)
    return repo, reservation, lease, GuestCloseV2(repo, reservation)


def test_close_releases_only_after_stop_and_database():
    repo, reservation, lease, service = setup_close()
    stop = AsyncMock(return_value=True)
    asyncio.run(service.close(lease, "session", stop))
    stop.assert_awaited_once_with(1)
    repo.confirm_safe_close.assert_called_once_with("session", "cancelada")
    assert reservation.acquire("next", 1, 30)


@pytest.mark.parametrize("failure", ["stop", "database", "response", "begin"])
def test_failure_retains_reservation(failure):
    repo, reservation, lease, service = setup_close()
    stop = AsyncMock(return_value=failure != "stop")
    if failure == "database":
        repo.confirm_safe_close.side_effect = RuntimeError("RDS unavailable")
    elif failure == "response":
        repo.confirm_safe_close.return_value = None
    elif failure == "begin":
        repo.begin_close.side_effect = RuntimeError("RDS unavailable")
    with pytest.raises((ServiceUnavailableError, RuntimeError)):
        asyncio.run(service.close(lease, "session", stop))
    stop.assert_awaited_once_with(1)
    assert not reservation.permits(lease.generation, 1)
    assert reservation.acquire("next", 1, 30) is None
