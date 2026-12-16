"""tasks.channel: 'text' or 'voice' (slice 1.4). Voice turns get a speakable-reply prompt.

Revision ID: 0005_task_channel
Revises: 0004_task_status_queued
"""
import sqlalchemy as sa
from alembic import op

revision = "0005_task_channel"
down_revision = "0004_task_status_queued"
branch_labels = None
depends_on = None

CHECK = "channel IN ('text', 'voice')"


def upgrade() -> None:
    # Existing rows were all typed, so the server default backfills them as 'text'.
    with op.batch_alter_table("tasks") as b:
        b.add_column(sa.Column("channel", sa.String(16), nullable=False, server_default="text"))
        b.create_check_constraint(op.f("ck_tasks_channel"), CHECK)


def downgrade() -> None:
    with op.batch_alter_table("tasks") as b:
        b.drop_constraint(op.f("ck_tasks_channel"), type_="check")
        b.drop_column("channel")
