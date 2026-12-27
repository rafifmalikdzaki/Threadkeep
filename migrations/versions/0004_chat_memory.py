"""Keep chat memory requests and usage counts without copying notes into orchestration."""

from alembic import op

revision = "0004_chat_memory"
down_revision = "0003_decision_routes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE chat_turns
            ADD COLUMN use_memory BOOLEAN NOT NULL DEFAULT FALSE,
            ADD COLUMN memory_count SMALLINT NOT NULL DEFAULT 0
                CHECK (memory_count BETWEEN 0 AND 3);
        CREATE INDEX memory_recent_active ON memory_entries (tenant_id, created_at DESC, memory_id)
            WHERE deleted_at IS NULL AND superseded_by IS NULL AND corroborated;
    """)


def downgrade() -> None:
    op.execute("""
        DROP INDEX memory_recent_active;
        ALTER TABLE chat_turns DROP COLUMN memory_count, DROP COLUMN use_memory;
    """)
