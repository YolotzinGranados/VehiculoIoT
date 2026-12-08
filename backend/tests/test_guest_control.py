import pytest

from app.core.exceptions import ConflictError, UnauthorizedError
from app.services.guest_control import GuestControlLease


SECRET = "test-secret-" + "x" * 48


def test_guest_lease_is_scoped_and_single_session():
    lease = GuestControlLease(SECRET, ttl_seconds=600)
    session = lease.issue(1)

    claims = lease.validate_token(session["access_token"])
    assert claims["vehicle_id"] == 1
    assert claims["scope"] == "guest_vehicle_control"

    with pytest.raises(ConflictError):
        lease.issue(1)

    with pytest.raises(UnauthorizedError):
        lease.validate(session["access_token"], 2)


def test_guest_lease_requires_attach_for_movement():
    lease = GuestControlLease(SECRET)
    session = lease.issue(1)

    with pytest.raises(ConflictError):
        lease.validate_token(session["access_token"], require_attached=True)

    lease.attach(session["access_token"], 1)
    assert lease.validate_token(session["access_token"], require_attached=True)["vehicle_id"] == 1

    lease.release_token(session["access_token"])
    with pytest.raises(UnauthorizedError):
        lease.validate_token(session["access_token"])


def test_guest_lease_rejects_tampered_token():
    lease = GuestControlLease(SECRET)
    session = lease.issue(1)
    token = session["access_token"]
    altered = token[:-1] + ("A" if token[-1] != "A" else "B")
    with pytest.raises(UnauthorizedError):
        lease.validate_token(altered)
