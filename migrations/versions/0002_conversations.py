"""Private conversations, ordered model turns, and tenant isolation."""

from alembic import op

revision = "0002_conversations"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE conversations (
            tenant_id TEXT NOT NULL,
            thread_id TEXT NOT NULL,
            owner_id TEXT NOT NULL,
            job_id TEXT,
            title TEXT NOT NULL,
            revision BIGINT NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tenant_id, thread_id),
            FOREIGN KEY (tenant_id, thread_id) REFERENCES threads ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, job_id) REFERENCES jobs ON DELETE CASCADE
        );
        CREATE INDEX conversations_recent ON conversations (tenant_id, owner_id, updated_at DESC);
        CREATE UNIQUE INDEX conversations_per_job ON conversations (tenant_id, owner_id, job_id)
            WHERE job_id IS NOT NULL;

        CREATE TABLE chat_turns (
            tenant_id TEXT NOT NULL,
            thread_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            thread_seq BIGINT NOT NULL,
            message TEXT NOT NULL,
            intent TEXT NOT NULL CHECK (intent IN ('chat', 'draft')),
            model_id TEXT NOT NULL,
            model_name TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
            answer TEXT,
            draft JSONB,
            evidence JSONB,
            error TEXT,
            input_tokens INTEGER NOT NULL DEFAULT 0,
            output_tokens INTEGER NOT NULL DEFAULT 0,
            estimated_cost_usd NUMERIC(12, 6),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tenant_id, turn_id),
            UNIQUE (tenant_id, thread_id, thread_seq),
            FOREIGN KEY (tenant_id, thread_id) REFERENCES conversations ON DELETE CASCADE,
            CHECK ((status = 'completed') = (answer IS NOT NULL))
        );
        CREATE UNIQUE INDEX chat_one_pending ON chat_turns (tenant_id, thread_id)
            WHERE status IN ('queued', 'running');
    """)
    for table in ("conversations", "chat_turns"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO threadkeep_app")
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY {table}_tenant_isolation ON {table}
            USING (tenant_id = current_setting('app.tenant_id', true))
            WITH CHECK (tenant_id = current_setting('app.tenant_id', true))
        """)


def downgrade() -> None:
    op.execute("DROP TABLE chat_turns")
    op.execute("DROP TABLE conversations")
