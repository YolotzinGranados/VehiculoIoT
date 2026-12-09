from pydantic import BaseModel, Field


class GuestControlSessionIn(BaseModel):
    id_vehiculo: int = Field(..., gt=0)


class GuestMovementIn(BaseModel):
    id_comando: int = Field(..., gt=0)


class VoiceInterpretOut(BaseModel):
    valido: bool
    transcripcion: str = ""
    comando: str | None = None
    id_comando: int | None = None
    codigo: int | None = None
    duracion_ms: int = 0
    mensaje: str

    tipo: str | None = None
    id_demo: int | None = None
    demo: str | None = None
