"""Database engines: async (asyncpg) for the API, sync (psycopg) for Celery workers."""

from collections.abc import AsyncIterator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

async_engine = create_async_engine(
    settings.database_url,
    pool_size=10,
    max_overflow=10,
    pool_pre_ping=True,
    # statement_cache_size=0 is required behind transaction-mode poolers (Supabase Supavisor, PgBouncer)
    connect_args={"statement_cache_size": settings.db_statement_cache_size},
)
AsyncSessionLocal = async_sessionmaker(async_engine, expire_on_commit=False, class_=AsyncSession)

sync_engine = create_engine(
    settings.sync_database_url,
    # 8 worker threads, each running up to SHOOT_PARALLEL_IMAGES images in parallel
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
    connect_args={"prepare_threshold": None} if settings.db_statement_cache_size == 0 else {},
)
SyncSessionLocal = sessionmaker(sync_engine, expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with AsyncSessionLocal() as session:
        yield session


@contextmanager
def sync_session() -> Session:
    session = SyncSessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
