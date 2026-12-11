"""Read-only V2 contract diagnostic. Run from backend; never starts FastAPI."""
import json
from app.core.config import Settings
from app.core.database import Database
from app.core.stored_procedures import ALLOWED_PROCEDURES


def main():
    settings = Settings()
    if settings.db_name != "vehiculo_iot_v2":
        raise SystemExit("Cancelado: DB_NAME debe ser vehiculo_iot_v2")
    db = Database(settings)
    try:
        with db.connection() as conn:
            cur = conn.cursor(dictionary=True)
            try:
                cur.execute("SELECT DATABASE() AS esquema")
                if cur.fetchone()["esquema"] != "vehiculo_iot_v2":
                    raise SystemExit("Cancelado: esquema conectado incorrecto")
                cur.execute(
                    "SELECT ROUTINE_NAME, ROUTINE_DEFINITION FROM information_schema.ROUTINES "
                    "WHERE ROUTINE_SCHEMA = DATABASE() AND ROUTINE_TYPE = 'PROCEDURE' "
                    "ORDER BY ROUTINE_NAME"
                )
                routines = cur.fetchall()
                found = {row["ROUTINE_NAME"] for row in routines}
                cur.execute(
                    "SELECT SPECIFIC_NAME, ORDINAL_POSITION, PARAMETER_MODE, PARAMETER_NAME, DTD_IDENTIFIER "
                    "FROM information_schema.PARAMETERS WHERE SPECIFIC_SCHEMA = DATABASE() "
                    "ORDER BY SPECIFIC_NAME, ORDINAL_POSITION"
                )
                params = cur.fetchall()
                cur.execute(
                    "SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE "
                    "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() "
                    "AND TABLE_NAME IN ('auth_sesiones_invitado','auth_configuracion_invitado') "
                    "ORDER BY TABLE_NAME, ORDINAL_POSITION"
                )
                columns = cur.fetchall()
                report = {
                    "esquema": "vehiculo_iot_v2",
                    "procedimientos_encontrados": len(found),
                    "procedimientos_faltantes": sorted(ALLOWED_PROCEDURES - found),
                    "parametros": params,
                    "columnas_invitados": columns,
                    "definiciones_invitados": [
                        row for row in routines if "invitado" in row["ROUTINE_NAME"]
                    ],
                }
                print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
            finally:
                cur.close()
                conn.rollback()
    finally:
        db.close()


if __name__ == "__main__":
    main()
