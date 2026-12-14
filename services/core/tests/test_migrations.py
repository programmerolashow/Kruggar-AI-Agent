"""The hand-written migration must produce exactly the schema the ORM models describe."""

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from pathlib import Path
from sqlalchemy import create_engine

from kruggar.models import Base

CORE = Path(__file__).resolve().parents[1]


def test_migration_matches_models(tmp_path):
    db = (tmp_path / "mig.db").as_posix()
    cfg = Config(str(CORE / "alembic.ini"))
    cfg.set_main_option("script_location", str(CORE / "migrations"))
    cfg.attributes["database_url"] = f"sqlite+aiosqlite:///{db}"
    command.upgrade(cfg, "head")

    engine = create_engine(f"sqlite:///{db}")
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    engine.dispose()
    assert diff == [], diff

    command.downgrade(cfg, "base")
