import pytest
from app.core.exceptions import ForbiddenError
from app.services.guest_permissions_v2 import require_configuration, require_snapshot


def test_enabled_module():
    require_configuration({"habilitado": 1, "permitir_sol": 1}, "sol")
    require_snapshot({"permisos": '{"sol": true}'}, "sol")


@pytest.mark.parametrize("config", [
    None, {}, {"habilitado": 0, "permitir_sol": 1},
    {"habilitado": 1}, {"habilitado": 1, "permitir_sol": "false"},
])
def test_configuration_denies_missing_or_invalid_permission(config):
    with pytest.raises(ForbiddenError):
        require_configuration(config, "sol")


@pytest.mark.parametrize("session", [
    None, {}, {"permisos": "invalid"}, {"permisos": []},
    {"permisos": {"sol": False}}, {"permisos": {"permitir_sol": True}},
])
def test_snapshot_denies_invalid_permission(session):
    with pytest.raises(ForbiddenError):
        require_snapshot(session, "sol")
