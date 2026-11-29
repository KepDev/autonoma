"""Async SQLAlchemy engine/session + declarative base."""
import logging
from collections.abc import AsyncGenerator

from sqlalchemy import inspect
from sqlalchemy import literal as sa_literal
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

logger = logging.getLogger("autonoma.db")

engine = create_async_engine(settings.database_url, echo=False, future=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with SessionLocal() as session:
        yield session


def _add_missing_columns(sync_conn) -> list[str]:
    """create_all never alters existing tables: add any model column missing from
    the live schema (idempotent; PostgreSQL + SQLite). Columns are added with a
    scalar default when the model has one, otherwise as nullable."""
    dialect = sync_conn.dialect
    quote = dialect.identifier_preparer.quote
    insp = inspect(sync_conn)
    added: list[str] = []
    for table in Base.metadata.sorted_tables:
        if not insp.has_table(table.name):
            continue
        existing = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in existing or col.primary_key:
                continue
            ddl = f"ALTER TABLE {quote(table.name)} ADD COLUMN "
            if dialect.name == "postgresql":
                ddl += "IF NOT EXISTS "
            ddl += f"{quote(col.name)} {col.type.compile(dialect=dialect)}"
            default = getattr(col.default, "arg", None) if col.default is not None else None
            if default is not None and not callable(default):
                rendered = sa_literal(default, col.type).compile(
                    dialect=dialect, compile_kwargs={"literal_binds": True})
                ddl += f" DEFAULT {rendered}"
                if not col.nullable:
                    ddl += " NOT NULL"
            try:
                sync_conn.exec_driver_sql(ddl)
                added.append(f"{table.name}.{col.name}")
            except Exception:  # noqa: BLE001  e.g. concurrent boot already added it
                logger.warning("could not add column %s.%s", table.name, col.name)
    return added


async def init_models() -> None:
    """Create tables on boot and self-heal older schemas (missing columns)."""
    from app import models  # noqa: F401  ensure models are imported

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        added = await conn.run_sync(_add_missing_columns)
    if added:
        logger.info("schema self-heal: added columns %s", ", ".join(added))
