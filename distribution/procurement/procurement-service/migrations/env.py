import os

from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool


if context.is_offline_mode():
    raise RuntimeError("Migrations must connect to the guarded development database")

# This runner is scoped to the isolated development service.
url = make_url(os.environ["DATABASE_URL"])
if url.get_backend_name() != "postgresql" or url.database != "procurement_dev":
    raise RuntimeError("Refusing to migrate anything other than procurement_dev")
if url.username != "procurement_migrator":
    raise RuntimeError("Migrations require the procurement_migrator login")

engine = create_engine(
    url.set(drivername="postgresql+psycopg"),
    poolclass=NullPool,
    connect_args={"connect_timeout": 5},
)
try:
    with engine.begin() as connection:
        target = connection.exec_driver_sql("SELECT current_database(), current_user").one()
        if target != ("procurement_dev", "procurement_migrator"):
            raise RuntimeError("Connected to the wrong database or role")
        # Serialize migrations before Alembic reads its version table.
        connection.exec_driver_sql("SELECT pg_advisory_xact_lock(582731, 1)")
        connection.exec_driver_sql("SET LOCAL search_path TO public")
        context.configure(connection=connection, version_table_schema="public")
        with context.begin_transaction():
            context.run_migrations()
finally:
    engine.dispose()
