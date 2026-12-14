"""Phase 1 core schema: users, settings, sessions, conversations, tasks, steps,
confirmations, memories, audit.

Revision ID: 0001_phase1_core
Revises:
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_phase1_core"
down_revision = None
branch_labels = None
depends_on = None

JSONB = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
TS = sa.DateTime(timezone=True)

TASK_STATUSES = ("understanding", "planning", "awaiting_permission", "awaiting_confirmation",
                 "executing", "verifying", "completed", "failed", "cancelled")
STEP_STATUSES = ("pending", "awaiting_confirmation", "executing", "verifying", "succeeded",
                 "failed", "blocked", "declined", "cancelled")
CONF_STATUSES = ("pending", "approved", "declined", "expired")


def _in(col, values):
    return f"{col} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def _user_fk(table):
    return sa.Column("user_id", sa.Uuid, sa.ForeignKey("users.id", ondelete="CASCADE",
                     name=f"fk_{table}_user_id_users"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("password_hash", sa.Text, nullable=False),
        sa.Column("display_name", sa.String(120)),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("disabled_at", TS),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )

    op.create_table(
        "user_settings",
        sa.Column("user_id", sa.Uuid, sa.ForeignKey("users.id", ondelete="CASCADE",
                  name="fk_user_settings_user_id_users"), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="UTC"),
        sa.Column("llm_model", sa.String(100), nullable=False, server_default="gpt-5"),
        sa.Column("auto_approved_tools", JSONB, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("memory_enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("updated_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("user_id", name="pk_user_settings"),
    )

    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid),
        _user_fk("sessions"),
        sa.Column("refresh_token_hash", sa.String(64), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("revoked_at", TS),
        sa.Column("user_agent", sa.String(400)),
        sa.Column("ip", sa.String(64)),
        sa.PrimaryKeyConstraint("id", name="pk_sessions"),
        sa.UniqueConstraint("refresh_token_hash", name="uq_sessions_refresh_token_hash"),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])

    op.create_table(
        "conversations",
        sa.Column("id", sa.Uuid),
        _user_fk("conversations"),
        sa.Column("title", sa.String(200)),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_conversations"),
    )
    op.create_index("ix_conversations_user_id", "conversations", ["user_id"])

    op.create_table(
        "tasks",
        sa.Column("id", sa.Uuid),
        _user_fk("tasks"),
        sa.Column("conversation_id", sa.Uuid, sa.ForeignKey("conversations.id", ondelete="CASCADE",
                  name="fk_tasks_conversation_id_conversations"), nullable=False),
        sa.Column("instruction", sa.Text, nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("summary", sa.Text),
        sa.Column("error", sa.Text),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.Column("completed_at", TS),
        sa.PrimaryKeyConstraint("id", name="pk_tasks"),
        sa.CheckConstraint(_in("status", TASK_STATUSES), name="ck_tasks_status"),
    )
    op.create_index("ix_tasks_user_id", "tasks", ["user_id"])
    op.create_index("ix_tasks_conversation_id", "tasks", ["conversation_id"])

    op.create_table(
        "messages",
        sa.Column("id", sa.Uuid),
        sa.Column("conversation_id", sa.Uuid, sa.ForeignKey("conversations.id", ondelete="CASCADE",
                  name="fk_messages_conversation_id_conversations"), nullable=False),
        _user_fk("messages"),
        sa.Column("task_id", sa.Uuid, sa.ForeignKey("tasks.id", ondelete="SET NULL",
                  name="fk_messages_task_id_tasks")),
        sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("content", sa.Text),
        sa.Column("tool_calls", JSONB),
        sa.Column("tool_call_id", sa.String(100)),
        sa.Column("created_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_messages"),
        sa.UniqueConstraint("conversation_id", "seq", name="uq_messages_conversation_id_seq"),
        sa.CheckConstraint("role IN ('user', 'assistant', 'tool')", name="ck_messages_role"),
    )
    op.create_index("ix_messages_conversation_id", "messages", ["conversation_id"])
    op.create_index("ix_messages_user_id", "messages", ["user_id"])

    op.create_table(
        "task_steps",
        sa.Column("id", sa.Uuid),
        sa.Column("task_id", sa.Uuid, sa.ForeignKey("tasks.id", ondelete="CASCADE",
                  name="fk_task_steps_task_id_tasks"), nullable=False),
        _user_fk("task_steps"),
        sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("tool_name", sa.String(100), nullable=False),
        sa.Column("tool_call_id", sa.String(100), nullable=False),
        sa.Column("arguments", JSONB, nullable=False),
        sa.Column("risk_level", sa.SmallInteger, nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("result", JSONB),
        sa.Column("verified", sa.Boolean),
        sa.Column("verification_detail", sa.Text),
        sa.Column("error", sa.Text),
        sa.Column("approved_at", TS),
        sa.Column("started_at", TS),
        sa.Column("finished_at", TS),
        sa.Column("created_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_task_steps"),
        sa.UniqueConstraint("task_id", "seq", name="uq_task_steps_task_id_seq"),
        sa.CheckConstraint(_in("status", STEP_STATUSES), name="ck_task_steps_status"),
        sa.CheckConstraint("risk_level BETWEEN 1 AND 3", name="ck_task_steps_risk_level"),
    )
    op.create_index("ix_task_steps_task_id", "task_steps", ["task_id"])
    op.create_index("ix_task_steps_user_id", "task_steps", ["user_id"])

    op.create_table(
        "confirmations",
        sa.Column("id", sa.Uuid),
        _user_fk("confirmations"),
        sa.Column("task_id", sa.Uuid, sa.ForeignKey("tasks.id", ondelete="CASCADE",
                  name="fk_confirmations_task_id_tasks"), nullable=False),
        sa.Column("step_id", sa.Uuid, sa.ForeignKey("task_steps.id", ondelete="CASCADE",
                  name="fk_confirmations_step_id_task_steps"), nullable=False),
        sa.Column("summary", sa.Text, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("requires_step_up", sa.Boolean, nullable=False),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("decided_at", TS),
        sa.Column("created_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_confirmations"),
        sa.UniqueConstraint("step_id", name="uq_confirmations_step_id"),
        sa.CheckConstraint(_in("status", CONF_STATUSES), name="ck_confirmations_status"),
    )
    op.create_index("ix_confirmations_user_id", "confirmations", ["user_id"])
    op.create_index("ix_confirmations_task_id", "confirmations", ["task_id"])

    op.create_table(
        "memories",
        sa.Column("id", sa.Uuid),
        _user_fk("memories"),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("content_ciphertext", sa.Text, nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.Column("last_used_at", TS),
        sa.PrimaryKeyConstraint("id", name="pk_memories"),
        sa.CheckConstraint("kind IN ('preference', 'fact', 'routine', 'contact', 'project')", name="ck_memories_kind"),
        sa.CheckConstraint("source IN ('user_explicit', 'assistant_saved')", name="ck_memories_source"),
    )
    op.create_index("ix_memories_user_id", "memories", ["user_id"])

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid),
        sa.Column("user_id", sa.Uuid, sa.ForeignKey("users.id", ondelete="SET NULL",
                  name="fk_audit_events_user_id_users")),
        sa.Column("actor", sa.String(16), nullable=False),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("target_type", sa.String(50)),
        sa.Column("target_id", sa.String(100)),
        sa.Column("detail", JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("ip", sa.String(64)),
        sa.Column("created_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_audit_events"),
    )
    op.create_index("ix_audit_events_user_id_created_at", "audit_events", ["user_id", "created_at"])


def downgrade() -> None:
    for table in ("audit_events", "memories", "confirmations", "task_steps", "messages",
                  "tasks", "conversations", "sessions", "user_settings", "users"):
        op.drop_table(table)
