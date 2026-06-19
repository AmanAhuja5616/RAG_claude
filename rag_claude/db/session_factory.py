"""
Database session factory providing async context manager.
"""
from typing import AsyncGenerator

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from db.engine import get_engine

logger = structlog.get_logger(__name__)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """
    Async context manager for database sessions.

    Handles commit on success, rollback on exception, always closes.

    Usage:
        async with get_db_session() as session:
            result = await session.execute(...)

    Yields:
        AsyncSession: A database session bound to the app engine.
    """
    engine = await get_engine()
    session = AsyncSession(engine, expire_on_commit=False, autoflush=False)

    try:
        yield session
        await session.commit()
        logger.debug("session_committed")
    except Exception as exc:
        await session.rollback()
        logger.warning("session_rolled_back", error=str(exc))
        raise
    finally:
        await session.close()
        logger.debug("session_closed")
