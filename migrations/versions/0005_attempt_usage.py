"""Record provider-reported token counts even when an answer failed validation."""

from alembic import op

revision = "0005_attempt_usage"
down_revision = "0004_chat_memory"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE budget_reservations
            ADD COLUMN input_tokens INTEGER CHECK (input_tokens >= 0),
            ADD COLUMN output_tokens INTEGER CHECK (output_tokens >= 0);
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE budget_reservations DROP COLUMN input_tokens, DROP COLUMN output_tokens;
    """)
