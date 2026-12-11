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
    paths = {route.path for route in app.routes}
    assert "/ws/esp8266" in paths
    assert "/ws/vehiculos/{id_vehiculo}" in paths
    assert "/invitado/ws/vehiculos/{id_vehiculo}" in paths
