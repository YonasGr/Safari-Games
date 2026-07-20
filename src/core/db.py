"""
Supabase / Postgres connection pool.

This module is the single place that knows how to connect to the
database. Every repository in `src/repositories` gets its connection pool
from here - mirrors the role `src/core/firebase.py` used to play.

We use `asyncpg` directly against the Postgres connection string Supabase
provides (Project Settings -> Database -> Connection string), rather than
Supabase's REST client, so that:
  - queries don't add an extra HTTP hop on top of the DB round trip
    (this app is latency-sensitive - see the cartela-picking speed work
    in the history of this codebase), and
  - the async driver integrates directly with FastAPI's event loop the
    same way the old Firestore AsyncClient did.

Supabase's connection pooler (PgBouncer, transaction mode) is what
DATABASE_URL should normally point at - see MIGRATING_TO_SUPABASE.md.
Transaction-mode pooling doesn't support asyncpg's server-side prepared
statement cache, so it's disabled unconditionally below; harmless for our
query patterns and keeps this working the same whether DATABASE_URL points
at the pooler or a direct connection.
"""
import json
import logging
from typing import Optional

import asyncpg

from src.core.config import settings

logger = logging.getLogger(__name__)

_pool: Optional[asyncpg.Pool] = None


async def _init_connection(conn: asyncpg.Connection) -> None:
    """Registers a JSON/JSONB codec so JSONB columns round-trip as plain
    Python dicts/lists automatically, the same shape the app already
    works with everywhere (Pydantic models, Firestore documents before
    this migration). Without this, asyncpg hands back raw JSON strings."""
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
                "DATABASE_URL is not set - see MIGRATING_TO_SUPABASE.md for how to "
                "get your Supabase connection string."
            )
        _pool = await asyncpg.create_pool(
            dsn=settings.database_url,
            min_size=1,
            max_size=10,
            statement_cache_size=0,  # required for Supabase's transaction-mode pooler
            init=_init_connection,
        )
    return _pool


async def init_db() -> None:
    """Eagerly verify database connectivity on application startup so that
    configuration errors surface immediately instead of on first request."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.fetchval("SELECT 1")
    logger.info("Database pool ready")


async def close_db() -> None:
    """Cleanly closes the pool on application shutdown."""
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
