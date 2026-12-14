"""Default LLM model: gpt-5.5 -> gemini-4-hydrogen (provider switched from OpenAI to Gemini).

Users still on an OpenAI model id are moved to the new default, since the Gemini
endpoint cannot serve gpt-* models.

Revision ID: 0003_default_model_gemini
Revises: 0002_default_model_gpt55
"""
import sqlalchemy as sa
from alembic import op

revision = "0003_default_model_gemini"
down_revision = "0002_default_model_gpt55"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("user_settings") as b:
        b.alter_column("llm_model", existing_type=sa.String(100), existing_nullable=False,
                       server_default="gemini-4-hydrogen")
    op.execute("UPDATE user_settings SET llm_model = 'gemini-4-hydrogen' WHERE llm_model LIKE 'gpt-%'")


def downgrade() -> None:
    with op.batch_alter_table("user_settings") as b:
        b.alter_column("llm_model", existing_type=sa.String(100), existing_nullable=False, server_default="gpt-5.5")
    op.execute("UPDATE user_settings SET llm_model = 'gpt-5.5' WHERE llm_model LIKE 'gemini-%'")
