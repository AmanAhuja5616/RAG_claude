"""
Async SQLAlchemy engine factory and session management.
"""
import logging
from typing import AsyncGenerator

import structlog
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    create_async_engine,
    async_sessionmaker,
)
from sqlalchemy.pool import NullPool, AsyncAdaptedQueuePool

from config.settings import settings
from models.employee import Base

logger = structlog.get_logger(__name__)

_engine: AsyncEngine | None = None


def _get_pool_class(url: str):
    """Determine which connection pool to use based on database URL."""
    if "sqlite" in url:
        return NullPool
    return AsyncAdaptedQueuePool


async def get_engine() -> AsyncEngine:
    """
    Get or create the async SQLAlchemy engine (singleton).

    For SQLite: uses NullPool (required for async SQLite).
    For Postgres: uses AsyncAdaptedQueuePool.
    """
    global _engine
    if _engine is not None:
        return _engine

    pool_class = _get_pool_class(settings.employee_db_url)
    pool_kwargs = {}

    if pool_class == AsyncAdaptedQueuePool:
        pool_kwargs = {"pool_size": 10, "max_overflow": 20}

    _engine = create_async_engine(
        settings.employee_db_url,
        echo=False,
        poolclass=pool_class,
        **pool_kwargs,
    )

    logger.info(
        "async_engine_created",
        url=settings.employee_db_url,
        pool_class=pool_class.__name__,
    )

    return _engine


async def create_all_tables(engine: AsyncEngine) -> None:
    """
    Create all tables defined in declarative models.

    Runs `CREATE TABLE IF NOT EXISTS` for all models.
    """
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("all_tables_created")


async def init_db() -> None:
    """Initialize database: create engine and tables."""
    engine = await get_engine()
    await create_all_tables(engine)
    logger.info("database_initialization_complete")


def get_session_maker(engine: AsyncEngine) -> async_sessionmaker:
    """Create an async session factory bound to the given engine."""
    return async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


async def get_db_session(
    engine: AsyncEngine,
) -> AsyncGenerator[AsyncSession, None]:
    """
    Get an async database session as a context manager.

    Usage:
        async with get_db_session(engine) as session:
            result = await session.execute(...)

    Yields:
        AsyncSession: A database session.
    """
    session_maker = get_session_maker(engine)
    async with session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
