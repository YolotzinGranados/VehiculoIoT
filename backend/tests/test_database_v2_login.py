from unittest.mock import Mock
import pytest

from app.core.auth_crypto import hash_password
from app.core.exceptions import UnauthorizedError
from app.models.auth import LoginIn
from app.services.auth_service import AuthService


@pytest.mark.parametrize("identifier,method", [
    ("admin", "get_by_username"),
    ("admin@example.com", "get_by_email"),
])
def test_login_accepts_both_identifiers(identifier, method):
    service = AuthService.__new__(AuthService)
    service.repo = Mock()
    service._issue = Mock(return_value={})
    password = "Test-only-password-123"
    user = {"activo": True, "password_hash": hash_password(password)}
    getattr(service.repo, method).return_value = user
    data = LoginIn(email=identifier, password=password)
    assert service.login(data.email, data.password, None)[0] == user
    getattr(service.repo, method).assert_called_once_with(identifier)


def test_wrong_password_rejected():
    service = AuthService.__new__(AuthService)
    service.repo = Mock()
    service.repo.get_by_username.return_value = {
        "activo": True, "password_hash": hash_password("Test-only-password-123")
    }
    service._issue = Mock()
    with pytest.raises(UnauthorizedError):
        service.login("admin", "wrong", None)
    service._issue.assert_not_called()
