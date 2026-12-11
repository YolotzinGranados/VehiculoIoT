from unittest.mock import Mock
import pytest
from app.core.exceptions import ForbiddenError, UnauthorizedError, ServiceUnavailableError
from app.services.guest_session_v2 import GuestSessionV2

SID = "f5ad8dbc-e6bc-4e6c-81a3-8f90c83406b2"
TOKEN = "a" * 64


def setup_session():
    repo = Mock()
    repo.configuration.return_value = {"habilitado": 1, "permitir_sol": 1}
    repo.validate.return_value = {
        "id_sesion": SID, "id_vehiculo": 1, "estado": "activa",
        "segundos_restantes": 30, "permisos": {"sol": True},
        "token_hash": "private"
    }
    return repo, GuestSessionV2(repo)


def test_valid_session_does_not_expose_token_hash():
    repo, service = setup_session()
    result = service.validate(SID, TOKEN, 1, "sol")
    assert result == {"id_sesion": SID, "id_vehiculo": 1, "estado": "activa", "segundos_restantes": 30}
    repo.validate.assert_called_once_with(SID, TOKEN)


@pytest.mark.parametrize("changes", [
    {"estado": "reservada"}, {"segundos_restantes": 0},
    {"segundos_restantes": -1}, {"segundos_restantes": True},
    {"id_vehiculo": 2}, {"id_sesion": "other"},
])
def test_invalid_session_denied(changes):
    repo, service = setup_session()
    repo.validate.return_value.update(changes)
    with pytest.raises(UnauthorizedError):
        service.validate(SID, TOKEN, 1, "sol")


def test_revoked_global_permission_denied_before_query():
    repo, service = setup_session()
    repo.configuration.return_value["permitir_sol"] = 0
    with pytest.raises(ForbiddenError):
        service.validate(SID, TOKEN, 1, "sol")
    repo.validate.assert_not_called()


def test_missing_snapshot_permission_denied():
    repo, service = setup_session()
    repo.validate.return_value["permisos"] = {}
    with pytest.raises(ForbiddenError):
        service.validate(SID, TOKEN, 1, "sol")


@pytest.mark.parametrize("sid,token", [("bad", TOKEN), (SID, "short")])
def test_invalid_credentials_denied_before_database(sid, token):
    repo, service = setup_session()
    with pytest.raises(UnauthorizedError):
        service.validate(sid, token, 1, "sol")
    repo.configuration.assert_not_called()


def test_reserve_matches_verified_mysql_contract():
    repo, service = setup_session()
    repo.reserve.return_value = ({
        "id_sesion": SID, "id_vehiculo": 1,
        "inicio": "2026-12-10 12:00:00",
        "expiracion": "2026-12-10 12:15:00",
        "estado": "reservada",
        "permisos": {"control": 1, "sol": 1, "demos": 1,
                     "gemelo_digital": 0, "laboratorio_cv": 0,
                     "laboratorio_sensorial": 0, "max_movimientos_demo": 30,
                     "max_duracion_demo_segundos": 180}
    }, TOKEN)
    result = service.reserve(1, "sol")
    assert result["id_sesion"] == SID
    assert result["estado"] == "reservada"
    assert result["access_token"] == TOKEN
    assert result["expiracion"] == "2026-12-10 12:15:00"
    repo.reserve.assert_called_once_with(1)


def test_effective_permissions_and_reduced_demo_limits():
    repo, service = setup_session()
    repo.validate.return_value["permisos"] = {
        "sol": 1, "control": 0, "demos": 1,
        "max_movimientos_demo": 10, "max_duracion_demo_segundos": 60,
        "unexpected": "private"
    }
    result = service.validate(SID, TOKEN, 1, "sol", include_permissions=True)
    assert result["permisos"] == {
        "sol": True, "control": False, "demos": True,
        "gemelo_digital": False, "laboratorio_cv": False,
        "laboratorio_sensorial": False,
        "max_movimientos_demo": 10, "max_duracion_demo_segundos": 60
    }
    assert "token_hash" not in result


def test_missing_effective_demo_limits_fail_closed():
    repo, service = setup_session()
    with pytest.raises(ServiceUnavailableError):
        service.validate(SID, TOKEN, 1, "sol", include_permissions=True)


def test_empty_validation_result_is_denied():
    repo, service = setup_session()
    repo.validate.return_value = None
    with pytest.raises(UnauthorizedError):
        service.validate(SID, TOKEN, 1, "sol")


def test_activation_matches_verified_sql_and_revalidates_effective_permissions():
    repo, service = setup_session()
    repo.activate.return_value = {
        "id_sesion": SID, "id_vehiculo": 1, "estado": "activa",
        "expiracion": "2026-12-10 12:15:00", "permisos": {"sol": 1}
    }
    result = service.activate(SID, TOKEN, 1, "sol")
    assert result["estado"] == "activa"
    assert result["segundos_restantes"] == 30
    repo.activate.assert_called_once_with(SID, TOKEN)
    repo.validate.assert_called_once_with(SID, TOKEN)


def test_activation_denied_when_effective_permission_revoked():
    repo, service = setup_session()
    repo.activate.return_value = {
        "id_sesion": SID, "id_vehiculo": 1, "estado": "activa",
        "expiracion": "2026-12-10 12:15:00", "permisos": {"sol": 1}
    }
    repo.validate.return_value["permisos"] = {"sol": 0}
    with pytest.raises(ForbiddenError):
        service.activate(SID, TOKEN, 1, "sol")


def test_activation_missing_row_denied():
    repo, service = setup_session()
    repo.activate.return_value = None
    with pytest.raises(UnauthorizedError):
        service.activate(SID, TOKEN, 1, "sol")
    repo.validate.assert_not_called()


def test_activity_uses_sql_touch_and_does_not_extend_expiry():
    repo, service = setup_session()
    repo.touch.return_value = dict(repo.validate.return_value)
    result = service.validate(SID, TOKEN, 1, "sol", touch=True)
    assert result["segundos_restantes"] == 30
    repo.touch.assert_called_once_with(SID, TOKEN)
    repo.validate.assert_not_called()


def test_activity_denied_when_sql_returns_no_valid_session():
    repo, service = setup_session()
    repo.touch.return_value = None
    with pytest.raises(UnauthorizedError):
        service.validate(SID, TOKEN, 1, "sol", touch=True)
