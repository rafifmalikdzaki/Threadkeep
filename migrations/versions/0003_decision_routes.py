"""Pin job routes and attribute every live model request to a budget reservation."""

from alembic import op

revision = "0003_decision_routes"
down_revision = "0002_conversations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # All columns inherit the existing forced RLS policies. Null routes denote legacy jobs.
    op.execute("""
        ALTER TABLE jobs
            ADD COLUMN decision_route JSONB,
            ADD COLUMN route_revision INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE decisions
            ADD COLUMN decision_source TEXT NOT NULL DEFAULT 'legacy',
            ADD COLUMN memory_count INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE budget_reservations
            ADD COLUMN decision_ref TEXT,
            ADD COLUMN attempt_number SMALLINT CHECK (attempt_number IN (1,2)),
            ADD COLUMN decision_target JSONB,
            ADD COLUMN attempt_outcome TEXT;
        CREATE UNIQUE INDEX decision_attempts_by_step
            ON budget_reservations (tenant_id, job_id, decision_ref, attempt_number)
            WHERE decision_ref IS NOT NULL;
    """)


def downgrade() -> None:
    op.execute("""
        DROP INDEX decision_attempts_by_step;
        ALTER TABLE budget_reservations DROP COLUMN decision_ref, DROP COLUMN attempt_number,
            DROP COLUMN decision_target, DROP COLUMN attempt_outcome;
        ALTER TABLE decisions DROP COLUMN decision_source, DROP COLUMN memory_count;
        ALTER TABLE jobs DROP COLUMN decision_route, DROP COLUMN route_revision;
    """)
