from kruggar.db import normalize_db_url


def test_neon_pooler_url():
    url, args = normalize_db_url(
        "postgresql://u:p@ep-x-pooler.c-8.us-east-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require"
    )
    assert url == "postgresql+asyncpg://u:p@ep-x-pooler.c-8.us-east-2.aws.neon.tech/neondb"
    assert args["ssl"] is True and args["statement_cache_size"] == 0
    assert args["prepared_statement_name_func"]() != args["prepared_statement_name_func"]()


def test_direct_url_and_passthrough():
    url, args = normalize_db_url("postgres://u:p@ep-x.neon.tech/db?sslmode=disable&application_name=k")
    assert url == "postgresql+asyncpg://u:p@ep-x.neon.tech/db?application_name=k" and args == {}
    assert normalize_db_url("sqlite+aiosqlite:///x.db") == ("sqlite+aiosqlite:///x.db", {})
