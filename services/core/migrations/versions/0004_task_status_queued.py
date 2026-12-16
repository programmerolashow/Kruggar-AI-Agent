"""Task status 'queued': a task waiting for a worker (slice 1.3).

Revision ID: 0004_task_status_queued
Revises: 0003_default_model_gemini
"""
import sqlalchemy as sa
from alembic import op

revision = "0004_task_status_queued"
down_revision = "0003_default_model_gemini"
branch_labels = None
depends_on = None

OLD = ("understanding", "planning", "awaiting_permission", "awaiting_confirmation",
       "executing", "verifying", "completed", "failed", "cancelled")
NEW = ("queued",) + OLD


def _in(values):
    return "status IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def _set_allowed(values) -> None:
    """Replace the CHECK on tasks.status. 0001's constraint got the naming convention applied twice
    (ck_tasks_ck_tasks_status), so the existing name is looked up rather than assumed."""
    bind = op.get_bind()
    old = [c["name"] for c in sa.inspect(bind).get_check_constraints("tasks") if "status" in (c.get("sqltext") or "")]
    name = op.f("ck_tasks_status")
    if bind.dialect.name == "sqlite":
        # SQLite can't alter a CHECK: batch mode rebuilds the table without the old one and with the new one.
        with op.batch_alter_table("tasks", recreate="always",
                                  table_args=(sa.CheckConstraint(_in(values), name=name),)) as b:
            for n in old:
                b.drop_constraint(op.f(n), type_="check")
    else:
        for n in old:
            op.drop_constraint(op.f(n), "tasks", type_="check")
        op.create_check_constraint(name, "tasks", _in(values))


def upgrade() -> None:
    _set_allowed(NEW)


def downgrade() -> None:
    # Queued tasks never started; there is no earlier status that means the same thing.
    op.execute("UPDATE tasks SET status = 'failed', error = 'queued task dropped by downgrade' WHERE status = 'queued'")
    _set_allowed(OLD)
