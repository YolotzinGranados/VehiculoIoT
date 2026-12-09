import asyncio
import pytest
from app.services.guest_demo_preview import demo_intent, allowed_catalog, validate_preview, stream_preview
from app.core.exceptions import ConflictError, ForbiddenError

@pytest.mark.parametrize("phrase,expected",[
 ("Realiza una excavación básica",("demo",2)),
 ("Ejecuta el retroceso con paradas",("demo",3)),
 ("Haz la demostración de giro y brazo",("demo",4)),
 ("Muéstrame cómo funciona el brazo",("demo",5)),
 ("Realiza el recorrido completo",("demo",6)),
 ("Cancela la demostración",("cancelar",None)),
 ("Muéstrame las demostraciones",("lista",None)),
 ("Demo tres.",("demo",3)),
 ("Haz la demo tres.",("demo",3)),
 ("Ejecuta la demo número tres",("demo",3)),
 ("Demo dos",("demo",2)),("Demo cuatro",("demo",4)),
 ("Demo cinco",("demo",5)),("Demo seis",("demo",6)),
 ("Muéstrame el catálogo de demostraciones",("lista",None)),
 ("Demo nueve",None),("No hagas demo tres",None),("Demo tres y avanza",None),
 ("Ejecuta demo 9",None),("No ejecutes la demo 2",None),
 ("Ejecuta la demo 2 y avanza",None),
])
def test_intent(phrase,expected):
    assert demo_intent(phrase)==expected

def fixture():
    demo={"id_demo":2,"id_vehiculo":1,"nombre":"Excavación básica","activo":True}
    move={"id_comando":1,"comando":"AVANZAR","codigo":1,"orden":1,"duracion_ms":1,"pausa_ms":0}
    cat=[{"id_comando":1,"nombre":"AVANZAR","codigo":1,"activo":True}]
    return {"demo":demo,"movimientos":[move]},cat

def test_catalog_and_sequence():
    prep,cat=fixture()
    assert allowed_catalog(2,[prep["demo"]])==[]
    assert len(allowed_catalog(1,[prep["demo"]]))==1
    assert validate_preview(1,2,prep,cat)==prep["movimientos"]
    with pytest.raises(ForbiddenError):validate_preview(1,9,prep,cat)
    with pytest.raises(ConflictError):validate_preview(1,2,prep,[])
def test_stream_only_simulated_events():
    prep,cat=fixture()
    events=[]
    async def send(m):events.append(m)
    asyncio.run(stream_preview(send,lambda:None,1,2,"Excavación básica",validate_preview(1,2,prep,cat),"req"))
    assert [m["tipo"] for m in events]==["demo_prueba_inicio","demo_prueba_movimiento","demo_prueba_fin"]
    assert all(m["simulacion"] and not m["confirmacion_fisica"] and not m["estado_persistido"] for m in events)

    assert all(m["marca_temporal"].endswith("+00:00") for m in events)
