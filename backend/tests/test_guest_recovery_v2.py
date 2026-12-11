from unittest.mock import MagicMock
import pytest
from app.core.exceptions import ConflictError, ServiceUnavailableError
from app.services.guest_recovery_v2 import require_no_guest_reservation, list_pending_reservations


def fake_db():
    db = MagicMock()
    cur = db.connection.return_value.__enter__.return_value.cursor.return_value
    return db, cur


def test_no_reservation_allows_admission():
    db, cur = fake_db()
    cur.fetchone.return_value = None
    require_no_guest_reservation(db)
    cur.close.assert_called_once()


def test_active_reservation_blocks_admission():
    db, cur = fake_db()
    cur.fetchone.return_value = (1,)
    with pytest.raises(ConflictError):
        require_no_guest_reservation(db)
    cur.close.assert_called_once()


def test_database_failure_blocks_admission():
    db, cur = fake_db()
    cur.execute.side_effect = RuntimeError("offline")
    with pytest.raises(ServiceUnavailableError):
        require_no_guest_reservation(db)
    cur.close.assert_called_once()


def test_diagnostics_are_read_only():
    db, cur = fake_db()
    cur.fetchall.return_value = [{"id_sesion": "s", "vencida": 1}]
    assert list_pending_reservations(db) == [{"id_sesion": "s", "vencida": 1}]
    sql = cur.execute.call_args.args[0]
    assert sql.startswith("SELECT ")
    assert "token_hash" not in sql
    assert "reserva_activa = 1" in sql
    cur.close.assert_called_once()
