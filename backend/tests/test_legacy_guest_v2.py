import asyncio
from unittest.mock import Mock
import pytest

from app.core.exceptions import ForbiddenError
from app.routers.invitado import iniciar_demo_invitado


def test_legacy_guest_cannot_start_physical_demo():
    request, db, servicio, runner, manager = [Mock() for _ in range(5)]
    with pytest.raises(ForbiddenError):
        asyncio.run(iniciar_demo_invitado(
            1, 1, request, db, servicio, runner, manager))
    runner.iniciar.assert_not_called()
    manager.listo_para_vehiculo.assert_not_called()
    db.connection.assert_not_called()
