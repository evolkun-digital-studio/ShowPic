"""Database engines: async (asyncpg) for the API, sync (psycopg) for Celery workers.

The deployed app uses Supabase's pooler in SESSION mode (port 5432; docs/SUPABASE.md). Do not point DATABASE_URL at
transaction mode (6543): asyncpg's prepared-statement names collide there and queries can return wrong rows.
Keep the code ready for transaction mode, where nothing may outlive a transaction. Do not use session advisory locks
(pg_advisory_lock), LISTEN/NOTIFY, temp tables, WITH HOLD cursors, session-level SET or pipelining. They pass on the
local Docker Postgres and fail only when deployed. Transaction-scoped forms are fine: FOR UPDATE [SKIP LOCKED],
pg_advisory_xact_lock (credits/ledger.py), SET LOCAL.
"""

from collections.abc import AsyncIterator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

async_engine = create_async_engine(
    settings.database_url,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_pre_ping=True,
    # statement_cache_size=0 is required behind transaction-mode poolers (Supabase Supavisor, PgBouncer)
    connect_args={"statement_cache_size": settings.db_statement_cache_size},
)
AsyncSessionLocal = async_sessionmaker(async_engine, expire_on_commit=False, class_=AsyncSession)

sync_engine = create_engine(
    settings.sync_database_url,
    # 8 worker threads, each running up to SHOOT_PARALLEL_IMAGES images in parallel. Threads borrow a
    # connection only for short reads and writes (pipeline.release_connection), so the pool may be smaller than the
    # thread count and is what bounds database concurrency. Never open a second session while holding one.
    pool_size=settings.db_sync_pool_size,
    max_overflow=settings.db_sync_max_overflow,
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
