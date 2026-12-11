import asyncio
from types import SimpleNamespace
from unittest.mock import patch
import pytest

from app.core.config import require_database_v2
from app.main import app, lifespan


@pytest.mark.parametrize("name", ["vehiculo_iot", "", "vehiculo_iot_v3"])
def test_wrong_schema_rejected(name):
    with pytest.raises(RuntimeError, match="DB_NAME"):
        require_database_v2(SimpleNamespace(db_name=name))


def test_explicit_v2_schema_allowed():
    require_database_v2(SimpleNamespace(db_name="vehiculo_iot_v2"))


def test_startup_rejects_production_before_pool_creation():
    async def start():
        async with lifespan(app):
            pytest.fail("El backend no debe arrancar con el esquema original")

    with patch("app.main.get_settings", return_value=SimpleNamespace(db_name="vehiculo_iot")), patch("app.main.Database") as db:
        with pytest.raises(RuntimeError, match="DB_NAME"):
            asyncio.run(start())
        db.assert_not_called()
