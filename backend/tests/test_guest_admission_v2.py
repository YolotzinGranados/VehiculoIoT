from unittest.mock import Mock
from uuid import UUID
import pytest

from app.core.exceptions import ConflictError, ServiceUnavailableError
from app.services.device_reservation import DeviceReservation
from app.services.guest_admission_v2 import GuestAdmissionV2


def setup_admission():
    sessions = Mock()
    reservation = DeviceReservation()
    service = GuestAdmissionV2(sessions, reservation)
    return sessions, reservation, service


def test_reservation_identity_precedes_database_creation():
    sessions, reservation, service = setup_admission()

    def create(vehicle_id, module, *, session_id):
        UUID(session_id)
        assert reservation.current().owner == session_id
        return {"id_sesion": session_id, "estado": "reservada"}

    sessions.reserve.side_effect = create
    lease, result = service.reserve(1, "sol", 30)
    assert lease.owner == result["id_sesion"]
    assert reservation.current() == lease


def test_second_admission_does_not_call_database():
    sessions, reservation, service = setup_admission()
    reservation.acquire("existing", 1, 30)
    with pytest.raises(ConflictError):
        service.reserve(1, "sol", 30)
    sessions.reserve.assert_not_called()


@pytest.mark.parametrize("failure", ["lost_response", "wrong_id"])
def test_uncertain_creation_retains_identifiable_reservation(failure):
    sessions, reservation, service = setup_admission()
    if failure == "lost_response":
        sessions.reserve.side_effect = RuntimeError("RDS disconnected")
    else:
        sessions.reserve.return_value = {"id_sesion": "wrong"}
    with pytest.raises((RuntimeError, ServiceUnavailableError)):
        service.reserve(1, "sol", 30)
    lease = reservation.current()
    assert lease.closing
    assert lease.owner == sessions.reserve.call_args.kwargs["session_id"]
    assert not reservation.permits(lease.generation, 1)
    assert reservation.acquire("next", 1, 30) is None
