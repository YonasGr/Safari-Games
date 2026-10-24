"""
Postgres connection pool for the AWS RDS production database.

This module is the single place that knows how to connect to the
database. Every repository in `src/repositories` gets its connection pool
from here as the single database connection boundary.

We use `asyncpg` directly against a plain Postgres connection string
rather than any provider-specific REST client, so that:
  - queries don't add an extra HTTP hop on top of the DB round trip
    (this app is latency-sensitive - see the cartela-picking speed work
    in the history of this codebase), and
  - the async driver integrates directly with FastAPI's event loop the
    same way the application services expect.

The production connection is direct AWS RDS PostgreSQL. If a pooler is added
later, disable prepared statements through configuration.
"""
import hashlib
import json
import logging
import os
from contextlib import asynccontextmanager
from typing import Optional

import asyncpg

from src.core.config import settings

logger = logging.getLogger(__name__)

_pool: Optional[asyncpg.Pool] = None


def _advisory_lock_key(name: str) -> int:
    """Convert a stable task name into PostgreSQL's signed BIGINT range."""
    value = int.from_bytes(hashlib.sha256(name.encode("utf-8")).digest()[:8], "big")
    return value - (1 << 64) if value >= (1 << 63) else value


@asynccontextmanager
async def advisory_task_lock(name: str):
    """Hold a PostgreSQL advisory lock for one background task instance.

    The connection remains checked out for the lifetime of the lock because
    advisory locks are scoped to the PostgreSQL session. If another worker
    owns the lock, the context yields False without running the task.
    """
    if os.environ.get("MOCK_DB") == "1":
        yield True
        return
    if not _pool:
        raise RuntimeError("Database pool must be initialized before acquiring a task lock")

    async with _pool.acquire() as connection:
        acquired = await connection.fetchval(
            "SELECT pg_try_advisory_lock($1::bigint)",
            _advisory_lock_key(name),
        )
        if not acquired:
            yield False
            return
        try:
            yield True
        finally:
            await connection.execute(
                "SELECT pg_advisory_unlock($1::bigint)",
                _advisory_lock_key(name),
            )


async def _init_connection(conn: asyncpg.Connection) -> None:
    """Registers a JSON/JSONB codec so JSONB columns round-trip as plain
    Python dicts/lists automatically, the same shape the app already
    works with everywhere (Pydantic models and service payloads). Without this, asyncpg hands back raw JSON strings."""
    await conn.set_type_codec(
        "jsonb",
        encoder=json.dumps,
        decoder=json.loads,
        schema="pg_catalog",
        format="text",
    )
    await conn.set_type_codec(
        "json",
        encoder=json.dumps,
        decoder=json.loads,
        schema="pg_catalog",
        format="text",
    )


async def get_pool() -> asyncpg.Pool:
    """Returns the process-wide connection pool, creating it on first use.
    Deliberately lazy (not created at import time or in any __init__) so
    importing this module - or constructing a repository - never requires
    a live database connection; only actually running a query does."""
    global _pool
    if _pool is None:
        if not settings.database_url:
            raise RuntimeError(
                "DATABASE_URL is not set - point it at the production AWS RDS "
                "PostgreSQL instance."
            )
        _pool = await asyncpg.create_pool(
            dsn=settings.database_url,
            min_size=settings.db_pool_min_size,
            max_size=settings.db_pool_max_size,
            # Direct RDS PostgreSQL supports asyncpg's prepared statement
            # cache. It can be disabled explicitly if a pooler is introduced.
            statement_cache_size=100 if settings.db_use_prepared_statements else 0,
            command_timeout=settings.db_command_timeout_seconds,
            init=_init_connection,
        )
    return _pool


async def init_db() -> None:
    """Eagerly verify database connectivity on application startup so that
    configuration errors surface immediately instead of on first request."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.fetchval("SELECT 1")
        # Initialize broadcast_progress table
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS broadcast_progress (
                id TEXT PRIMARY KEY,
                total_users INTEGER NOT NULL DEFAULT 0,
                sent_users INTEGER NOT NULL DEFAULT 0,
                delivered_users INTEGER NOT NULL DEFAULT 0,
                failed_users INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'idle',
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            INSERT INTO broadcast_progress (id, total_users, sent_users, delivered_users, failed_users, status)
            VALUES ('active', 0, 0, 0, 0, 'idle')
            ON CONFLICT (id) DO NOTHING;
        """)
    logger.info("Database pool ready")


async def close_db() -> None:
    """Cleanly closes the pool on application shutdown."""
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
