"""Default LLM model: gpt-5 -> gpt-5.5 (OpenAI deprecated gpt-5; it now returns 404).

Revision ID: 0002_default_model_gpt55
Revises: 0001_phase1_core
"""
import sqlalchemy as sa
from alembic import op

revision = "0002_default_model_gpt55"
down_revision = "0001_phase1_core"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("user_settings") as b:
        b.alter_column("llm_model", existing_type=sa.String(100), existing_nullable=False, server_default="gpt-5.5")
    op.execute("UPDATE user_settings SET llm_model = 'gpt-5.5' WHERE llm_model = 'gpt-5'")


def downgrade() -> None:
    with op.batch_alter_table("user_settings") as b:
        b.alter_column("llm_model", existing_type=sa.String(100), existing_nullable=False, server_default="gpt-5")
