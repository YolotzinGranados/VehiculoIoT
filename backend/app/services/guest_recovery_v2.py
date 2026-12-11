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


def list_pending_reservations(db):
    """Administrative diagnostic only; do not disclose credentials or release ownership."""
    try:
        with db.connection() as conn:
            cur = conn.cursor(dictionary=True)
            try:
                cur.execute(
                    "SELECT id_sesion, id_vehiculo, estado, expiracion, "
                    "(expiracion <= CURRENT_TIMESTAMP) AS vencida "
                    "FROM auth_sesiones_invitado WHERE reserva_activa = 1 "
                    "ORDER BY expiracion"
                )
                return cur.fetchall()
            finally:
                cur.close()
    except Exception as exc:
        raise ServiceUnavailableError("No se pudieron consultar las reservas pendientes") from exc
