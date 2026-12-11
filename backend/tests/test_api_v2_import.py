"""Smoke test: construct the API and its OpenAPI contract without lifespan or RDS."""
from app.main import app


def test_v2_routes_registered():
    paths = app.openapi()["paths"]
    assert "get" in paths["/admin/invitados/configuracion"]
    assert "put" in paths["/admin/invitados/configuracion"]
    assert "get" in paths["/admin/invitados/reservas-pendientes"]
    assert "get" in paths["/invitado/v2/vehiculos/{id_vehiculo}/sesion"]
    assert "post" in paths["/auth/login"]
    assert "post" in paths["/vehiculos/{id_vehiculo}/movimientos"]


def test_existing_websocket_paths_registered():
    from fastapi.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect
    import pytest

    # Exercise actual ASGI routing, not FastAPI's internal router layout.
    # No lifespan, RDS, hardware or valid credentials are needed.
    from types import SimpleNamespace
    from unittest.mock import patch
    from app.websocket import router as ws_router

    client = TestClient(app)
    app.state.ws_manager = object()
    app.state.guest_control = object()
    try:
        with patch.object(ws_router, "get_settings", return_value=SimpleNamespace(esp8266_ws_token=None)):
            for path in ("/ws/esp8266", "/ws/vehiculos/1", "/invitado/ws/vehiculos/1"):
                with pytest.raises(WebSocketDisconnect) as exc:
                    with client.websocket_connect(path):
                        pytest.fail("Una conexión sin credenciales no debe aceptarse")
                assert exc.value.code == 4401
    finally:
        del app.state.ws_manager
        del app.state.guest_control
