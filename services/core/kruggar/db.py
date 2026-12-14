import uuid
from collections.abc import AsyncIterator
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

# libpq-style query params that asyncpg rejects; TLS is passed via connect_args instead.
_LIBPQ_ONLY = {"sslmode", "channel_binding"}
_SSL_REQUIRED = {"require", "verify-ca", "verify-full"}


def normalize_db_url(url: str) -> tuple[str, dict]:
    """Accept a plain libpq URL (as Neon hands out) and return an asyncpg URL + connect_args.

    - postgres:// / postgresql:// -> postgresql+asyncpg://
    - sslmode=require|verify-* -> ssl=True; sslmode/channel_binding stripped
    - Neon pooler hosts (-pooler) run PgBouncer in transaction mode: disable asyncpg's
      statement cache and use unique prepared-statement names so pooled connections never
      collide on server-side statements.
    Non-Postgres URLs (e.g. sqlite in tests) pass through untouched.
    """
    parts = urlsplit(url)
    scheme = parts.scheme
    if scheme in ("postgres", "postgresql"):
        scheme = "postgresql+asyncpg"
    if not scheme.startswith("postgresql+asyncpg"):
        return url, {}

    query = dict(parse_qsl(parts.query))
    connect_args: dict = {}
    sslmode = query.pop("sslmode", None)
    for k in _LIBPQ_ONLY:
        query.pop(k, None)
    if sslmode in _SSL_REQUIRED:
        connect_args["ssl"] = True
    if "-pooler" in (parts.hostname or ""):
        connect_args["statement_cache_size"] = 0
        connect_args["prepared_statement_name_func"] = lambda: f"__asyncpg_{uuid.uuid4()}__"
    return urlunsplit((scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)), connect_args


def make_engine(url: str) -> AsyncEngine:
    url, connect_args = normalize_db_url(url)
    return create_async_engine(url, pool_pre_ping=True, connect_args=connect_args)


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessionmaker() as session:
        yield session
