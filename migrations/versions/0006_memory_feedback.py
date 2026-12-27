"""Private per-reader retrieval feedback and bounded chat provenance."""

from alembic import op

revision = "0006_memory_feedback"
down_revision = "0005_attempt_usage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE memory_preferences (
            tenant_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            memory_id TEXT NOT NULL,
            preference TEXT NOT NULL CHECK (preference IN ('prefer', 'hide')),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tenant_id, principal_id, memory_id),
            FOREIGN KEY (tenant_id, memory_id) REFERENCES memory_entries ON DELETE CASCADE
        );
        CREATE INDEX memory_preferences_by_note ON memory_preferences (tenant_id,memory_id);
        GRANT SELECT, INSERT, UPDATE, DELETE ON memory_preferences TO threadkeep_app;
        ALTER TABLE memory_preferences ENABLE ROW LEVEL SECURITY;
        ALTER TABLE memory_preferences FORCE ROW LEVEL SECURITY;
        CREATE POLICY memory_preferences_tenant_isolation ON memory_preferences
            USING (tenant_id = current_setting('app.tenant_id', true))
            WITH CHECK (tenant_id = current_setting('app.tenant_id', true));

        ALTER TABLE chat_turns
            ADD COLUMN memory_ids TEXT[] NOT NULL DEFAULT '{}',
            ADD COLUMN memory_backend TEXT CHECK (memory_backend IN ('postgres','postgres-fallback','mem0')),
            ADD COLUMN memory_policy TEXT CHECK (memory_policy ~ '^[a-z]{1,24}-[123]$'),
            ADD CONSTRAINT chat_turns_sources_consistent CHECK (
                (cardinality(memory_ids)=0 AND memory_backend IS NULL AND memory_policy IS NULL)
                OR (use_memory AND intent='chat' AND cardinality(memory_ids)=memory_count
                    AND memory_backend IS NOT NULL AND memory_policy IS NOT NULL)
            );
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE chat_turns DROP CONSTRAINT chat_turns_sources_consistent,
            DROP COLUMN memory_policy, DROP COLUMN memory_backend, DROP COLUMN memory_ids;
        DROP TABLE memory_preferences;
    """)
