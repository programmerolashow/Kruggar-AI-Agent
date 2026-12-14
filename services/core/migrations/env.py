import asyncio
import os

from alembic import context
from kruggar.db import make_engine
from kruggar.models import Base

target_metadata = Base.metadata


def _url() -> str:
    url = context.config.attributes.get("database_url") or os.environ.get("KRUGGAR_DATABASE_URL")
    if not url:
        from kruggar.config import get_settings  # falls back to services/core/.env

        url = get_settings().database_url
    if not url:
        raise RuntimeError("KRUGGAR_DATABASE_URL is not set")
    return url


def _run(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def _main() -> None:
    engine = make_engine(_url())
    async with engine.connect() as conn:
        await conn.run_sync(_run)
    await engine.dispose()


if context.is_offline_mode():
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(_main())
