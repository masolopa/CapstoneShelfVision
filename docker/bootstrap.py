"""Prepara el rol y los datos iniciales del despliegue local con Compose."""
import os
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app.bootstrap import seed_local
from app.core.config import load_settings
from app.core.database import Database
from app.services.storage import LocalStorage


def main():
    settings = load_settings()
    admin_password = os.environ["REGOVA_ADMIN_PASSWORD"]
    if len(admin_password) < 10:
        raise SystemExit("REGOVA_ADMIN_PASSWORD necesita al menos 10 caracteres.")

    owner_conninfo = make_conninfo(
        settings.conninfo, user="postgres", password=os.environ["REGOVA_POSTGRES_PASSWORD"],
    )
    with psycopg.connect(owner_conninfo) as connection:
        if not connection.execute("SELECT 1 FROM pg_roles WHERE rolname = 'regova_app'").fetchone():
            connection.execute(sql.SQL("CREATE ROLE regova_app LOGIN PASSWORD {}").format(
                sql.Literal(os.environ["REGOVA_DB_PASSWORD"])
            ))
        connection.execute("GRANT USAGE ON SCHEMA regova TO regova_app")
        connection.execute("GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA regova TO regova_app")
        connection.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA regova TO regova_app")
        connection.execute(
            "GRANT UPDATE ON regova.usuarios, regova.gondolas, regova.analisis, "
            "regova.configuraciones_vigentes, regova.alertas TO regova_app"
        )
        connection.execute(
            "GRANT DELETE ON regova.sesiones, regova.recuperaciones_acceso TO regova_app"
        )

    checkpoint = Path("/models/pesos.pt")
    seed_local(
        Database(owner_conninfo), LocalStorage(settings.storage_root), admin_password,
        checkpoint=checkpoint if checkpoint.is_file() else None,
    )
    with psycopg.connect(settings.conninfo) as connection:
        connection.execute("SELECT 1 FROM regova.usuarios LIMIT 1")
    if not checkpoint.is_file():
        print("Puedes abrir Regova. Añade docker-models/pesos.pt para habilitar el análisis con YOLO.")


if __name__ == "__main__":
    main()
