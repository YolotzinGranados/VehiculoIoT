import asyncio
from unittest.mock import Mock
import pytest
from app.services.guest_expiry_v2 import GuestExpiryV2


def pending():
    return {"id_sesion": "session", "id_vehiculo": 1,
            "estado": "finalizando", "expiracion": "2026-12-10 12:15:00",
            "reserva_activa": 1, "estado_final_sugerido": "expirada"}


def test_poll_keeps_expired_reservation_without_releasing():
    repo = Mock()
    repo.pending_closures.return_value = [pending()]
    service = GuestExpiryV2(repo)
    assert asyncio.run(service.poll())
    assert service.pending == (pending(),)
    repo.confirm_safe_close.assert_not_called()


@pytest.mark.parametrize("bad", [None, [{"estado": "activa"}]])
def test_invalid_response_keeps_last_pending(bad):
    repo = Mock()
    repo.pending_closures.side_effect = [[pending()], bad]
    service = GuestExpiryV2(repo)
    assert asyncio.run(service.poll())
    assert not asyncio.run(service.poll())
    assert service.pending == (pending(),)
    repo.confirm_safe_close.assert_not_called()


def test_rds_failure_retains_last_pending():
    repo = Mock()
    repo.pending_closures.side_effect = [[pending()], RuntimeError("offline")]
    service = GuestExpiryV2(repo)
    assert asyncio.run(service.poll())
    assert not asyncio.run(service.poll())
    assert service.pending == (pending(),)


def test_stopped_supervisor_does_not_poll():
    async def run():
        repo = Mock()
        service = GuestExpiryV2(repo)
        service.stop()
        await service.run()
        repo.pending_closures.assert_not_called()
    asyncio.run(run())
