"""Read-only guest demo previews. No runner, device manager or state writes."""
import asyncio
import re
import unicodedata
import uuid
from datetime import datetime, timezone
from app.core.exceptions import ConflictError, ForbiddenError

ALLOWED_DEMOS = {2:"excavacion basica",3:"retroceso con paradas",4:"giro y brazo",5:"prueba del brazo",6:"recorrido completo"}

def normalize(text):
    text = unicodedata.normalize("NFD", str(text or "").lower())
    return " ".join("".join(c for c in text if unicodedata.category(c)!="Mn").strip(" .!?¡¿").split())

def demo_intent(text):
    phrase = normalize(text)
    phrase = re.sub(r"^por favor,? |,? por favor$", "", phrase)
    if phrase in {"muestrame el catalogo de demostraciones","muestrame el catalogo de demos","consulta el catalogo de demos","muestrame las demostraciones","muestrame las demos","que demos hay","que demostraciones hay","lista las demos","demos disponibles"}:
        return ("lista", None)
    if phrase in {"cancela la demo","cancela la demostracion","deten la demo","deten la demostracion","cancelar demo"}:
        return ("cancelar", None)
    if phrase in {"muestrame como funciona el brazo","muestrame el funcionamiento del brazo"}:
        return ("demo",5)
    numbers = {"dos":2,"tres":3,"cuatro":4,"cinco":5,"seis":6}
    short = re.fullmatch(r"(?:la )?(?:demo|demostracion)(?: numero)? (.+)", phrase)
    if short:
        target = short.group(1)
        for ident,name in ALLOWED_DEMOS.items():
            if target in {str(ident),name} or numbers.get(target)==ident:
                return ("demo",ident)
    prefix = r"(?:ejecuta|ejecutar|inicia|iniciar|realiza|haz|muestrame|quiero ver|quiero que ejecutes|necesito que realices) (?:la |el |una )?(?:(?:demo|demostracion)(?: de| numero)? )?"
    match = re.fullmatch(prefix + r"(.+)", phrase)
    if match:
        target = match.group(1)
        for ident,name in ALLOWED_DEMOS.items():
            if target in {name,str(ident)} or numbers.get(target)==ident:
                return ("demo",ident)
    return None

def allowed_catalog(vehicle, rows):
    if vehicle != 1:
        return []
    return [{"id_demo":int(d["id_demo"]),"nombre":str(d["nombre"]),"descripcion":d.get("descripcion")}
            for d in rows if int(d["id_demo"]) in ALLOWED_DEMOS and int(d["id_vehiculo"])==vehicle and d.get("activo")]

def validate_preview(vehicle, ident, prep, catalog):
    if vehicle!=1 or ident not in ALLOWED_DEMOS:
        raise ForbiddenError("DEMO no autorizada para SOL")
    if not allowed_catalog(vehicle,[prep["demo"]]) or int(prep["demo"]["id_demo"])!=ident:
        raise ForbiddenError("DEMO no disponible")
    moves=prep["movimientos"]
    active={int(c["id_comando"]):c for c in catalog}
    if not moves or len(moves)>100:
        raise ConflictError("Secuencia vacía o superior a 100 movimientos")
    total=0
    for m in moves:
        c=active.get(int(m["id_comando"]))
        if not c or not c.get("activo") or c["nombre"]!=m["comando"] or int(c["codigo"])!=int(m["codigo"]):
            raise ConflictError("Movimiento no coincide con catálogo activo")
        duration,pause=int(m["duracion_ms"]),int(m["pausa_ms"])
        if not 1<=duration<=600000 or not 0<=pause<=600000:
            raise ConflictError("Duración o pausa inválida")
        total+=duration+pause
    if total>300000:
        raise ConflictError("La simulación supera cinco minutos")
    if len({int(m["orden"]) for m in moves})!=len(moves):
        raise ConflictError("Orden duplicado")
    return sorted(moves,key=lambda m:int(m["orden"]))

async def stream_preview(send, check, vehicle, ident, name, moves, request_id):
    base={"id_vehiculo":vehicle,"id_demo":ident,"demo":name,"total_movimientos":len(moves),
          "request_id":request_id,"simulacion":True,"confirmacion_fisica":False,"estado_persistido":False}
    async def emit(kind, **fields):
        check()
        await send({"tipo":kind,**base,"marca_temporal":datetime.now(timezone.utc).isoformat(),**fields})
    await emit("demo_prueba_inicio")
    for index,m in enumerate(moves,1):
        await emit("demo_prueba_movimiento",indice=index,orden=int(m["orden"]),
                   id_comando=int(m["id_comando"]),comando=m["comando"],codigo=int(m["codigo"]),
                   duracion_ms=int(m["duracion_ms"]),pausa_ms=int(m["pausa_ms"]),event_id=uuid.uuid4().hex)
        await asyncio.sleep((int(m["duracion_ms"])+int(m["pausa_ms"]))/1000)
    await emit("demo_prueba_fin")
