from __future__ import annotations

import logging
import sys
from collections.abc import Generator
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event, inspect
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings

logger = logging.getLogger(__name__)

engine = create_engine(
    settings.db_url,
    connect_args={"check_same_thread": False, "timeout": 30},
    future=True,
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
    """WAL so background email sync doesn't freeze the API/UI."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA busy_timeout=30000")
    cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    # Import models so they are registered on the metadata (env.py, backfills).
    from . import models  # noqa: F401

    run_migrations()
    _run_data_backfills()


def _resource_dir() -> Path:
    """backend/ in a checkout; the unpacked bundle when frozen by PyInstaller."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def alembic_config() -> Config:
    """Alembic config whose paths don't depend on the current directory."""
    base = _resource_dir()
    ini = base / "alembic.ini"
    config = Config(str(ini)) if ini.exists() else Config()
    # Escape % so configparser interpolation leaves the path alone.
    config.set_main_option(
        "script_location", str(base / "alembic").replace("%", "%%")
    )
    return config


def run_migrations(bind: Engine | None = None) -> None:
    """Bring the database to the latest revision.

    - Fresh database: the baseline creates every table, later revisions apply.
    - Pre-Alembic database (tables but no alembic_version): the baseline only
      adds whatever columns/indexes/tables are missing, then is recorded as
      applied, so it ends up stamped at the baseline before newer revisions.
    - Database at an older revision: the pending revisions apply.
    """
    config = alembic_config()
    with (bind or engine).begin() as conn:
        tables = set(inspect(conn).get_table_names())
        if tables and "alembic_version" not in tables:
            logger.info("Adopting pre-Alembic database at %s", conn.engine.url)
        config.attributes["connection"] = conn
        command.upgrade(config, "head")

        rows = conn.exec_driver_sql("PRAGMA table_info(email_accounts)").fetchall()
        cols = {r[1] for r in rows}
        if "uid_validity" not in cols:
            conn.exec_driver_sql(
                "ALTER TABLE email_accounts ADD COLUMN uid_validity INTEGER"
            )


def _run_data_backfills() -> None:
    """Idempotent row updates that run once after schema migrations."""
    from .services.oa_backfill import run_online_assessment_backfill

    db = SessionLocal()
    try:
        run_online_assessment_backfill(db)
    finally:
        db.close()
