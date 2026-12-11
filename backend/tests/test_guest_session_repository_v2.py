"""Contract tests using a fake executor, without RDS or physical hardware."""
from unittest.mock import Mock
from uuid import UUID
import hashlib
from app.repositories.guest_session_repository import GuestSessionRepository


def test_reserve_stores_only_token_hash():
    sp = Mock()
    sp.call_one.return_value = {"estado": "reservada", "permisos": '{"permitir_sol": true}'}
    repo = GuestSessionRepository(sp)
    row, token = repo.reserve(1)
    proc, args = sp.call_one.call_args.args
    assert proc == "sp_crear_sesion_invitado"
    UUID(args[0])
    assert args[1] == 1
    assert args[2] == hashlib.sha256(token.encode()).hexdigest()
    assert token not in args
    assert row["permisos"]["permitir_sol"] is True


def test_session_validation_and_activity_use_hash():
    sp = Mock()
    sp.call_one.return_value = {"id_sesion": "session"}
    repo = GuestSessionRepository(sp)
    for method, proc in (
        (repo.activate, "sp_activar_sesion_invitado"),
        (repo.validate, "sp_validar_sesion_invitado"),
        (repo.touch, "sp_actualizar_actividad_invitado"),
    ):
        method("session", "secret")
        sp.call_one.assert_called_with(proc, (
            "session", hashlib.sha256(b"secret").hexdigest()))


def test_close_is_two_phase():
    sp = Mock()
    repo = GuestSessionRepository(sp)
    repo.begin_close("session")
    sp.call_one.assert_called_with("sp_finalizar_sesion_invitado", ("session", "cancelada", 0))
    repo.confirm_safe_close("session", "cancelada")
    sp.call_one.assert_called_with("sp_finalizar_sesion_invitado", ("session", "cancelada", 1))
