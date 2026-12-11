from app.services.device_reservation import DeviceReservation


def test_expiry_blocks_commands_but_retains_reservation():
    now = [0]
    gate = DeviceReservation(clock=lambda: now[0])
    a = gate.acquire("guest", 1, 10)
    assert gate.permits(a.generation, 1)
    assert not gate.permits(a.generation, 2)
    assert gate.acquire("admin", 2, 10) is None
    now[0] = 11
    assert not gate.permits(a.generation, 1)
    assert gate.acquire("admin", 2, 10) is None
    assert not gate.confirm_close(a.generation)
    assert gate.expired().closing
    assert gate.confirm_close(a.generation)
    b = gate.acquire("admin", 2, 10)
    assert b and not gate.confirm_close(a.generation)
    assert gate.permits(b.generation, 2)
