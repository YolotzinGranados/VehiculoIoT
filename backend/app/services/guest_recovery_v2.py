"""Read-only durable reservation interlock; never releases a reservation."""
from app.core.exceptions import ConflictError, ServiceUnavailableError


def require_no_guest_reservation(db):
    try:
        with db.connection() as conn:
            cur = conn.cursor()
            try:
                cur.execute(
                    "SELECT 1 FROM auth_sesiones_invitado "
                    "WHERE reserva_activa = 1 LIMIT 1"
                )
                occupied = cur.fetchone() is not None
            finally:
                cur.close()
    except Exception as exc:
        raise ServiceUnavailableError(
            "No se pudo verificar la reserva persistente del dispositivo"
        ) from exc
    if occupied:
        raise ConflictError("Existe una reserva de invitado pendiente de cierre")
