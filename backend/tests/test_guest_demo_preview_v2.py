import pytest
from app.core.exceptions import ConflictError
from app.services.guest_demo_preview import allowed_catalog, demo_intent, validate_preview


@pytest.mark.parametrize("phrase,ident", [
    ("ejecuta la demo uno", 1),
    ("demo diez", 10),
    ("ejecuta la demo simulación de excavación", 8),
    ("muéstrame cómo funciona el brazo", 5),
])
def test_v2_demo_intent(phrase, ident):
    assert demo_intent(phrase) == ("demo", ident)


def test_catalog_rejects_old_names_and_inactive_demos():
    rows = [
        {"id_demo": 2, "id_vehiculo": 1, "nombre": "Excavacion basica", "activo": 1},
        {"id_demo": 1, "id_vehiculo": 1, "nombre": "Desplazamiento frontal", "activo": 1},
        {"id_demo": 10, "id_vehiculo": 1, "nombre": "Demostracion general", "activo": 0},
    ]
    assert [d["id_demo"] for d in allowed_catalog(1, rows)] == [1]


def test_preview_respects_configured_bounds():
    demo = {"id_demo": 1, "id_vehiculo": 1, "nombre": "Desplazamiento frontal", "activo": 1}
    move = {"id_comando": 2, "comando": "AVANZAR", "codigo": 1, "orden": 1,
            "duracion_ms": 1500, "pausa_ms": 500}
    prep = {"demo": demo, "movimientos": [move]}
    catalog = [{"id_comando": 2, "nombre": "AVANZAR", "codigo": 1, "activo": 1}]
    assert validate_preview(1, 1, prep, catalog, max_movimientos=1, max_duracion_segundos=2)
    with pytest.raises(ConflictError):
        validate_preview(1, 1, prep, catalog, max_duracion_segundos=1)
