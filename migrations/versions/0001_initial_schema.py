"""Initial Threadkeep relational schema with tenant-qualified keys and PostgreSQL RLS.

Revision ID: 0001_initial_schema
Revises: None
Create Date: 2026-12-27 10:55:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT_SCOPED_TABLES: tuple[str, ...] = (
    "principals",
    "agent_versions",
    "threads",
    "jobs",
    "inbox_events",
    "outbox_events",
    "timeline_events",
    "checkpoints",
    "decisions",
    "operations",
    "operation_attempts",
    "approvals",
    "memory_entries",
    "artifacts",
    "budget_reservations",
    "audit_log",
    "schedules",
    "mock_inbox_items",
)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # Non-owner runtime role for Row-Level Security enforcement
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'threadkeep_app') THEN
                CREATE ROLE threadkeep_app LOGIN PASSWORD 'threadkeep_app' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
            END IF;
        END
        $$;
        """
    )

    op.execute(
        """
        CREATE TABLE tenants (
            tenant_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            daily_spend_limit_usd NUMERIC(12, 4) NOT NULL DEFAULT 10.0000,
            max_concurrent_jobs INTEGER NOT NULL DEFAULT 10,
            retention_days INTEGER NOT NULL DEFAULT 90,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE principals (
            tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
            principal_id TEXT NOT NULL,
            roles TEXT[] NOT NULL DEFAULT ARRAY['operator']::TEXT[],
            scopes TEXT[] NOT NULL DEFAULT ARRAY['jobs:read', 'jobs:write']::TEXT[],
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tenant_id, principal_id)
        );

        CREATE TABLE agent_versions (
            tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
            agent_version_id TEXT NOT NULL,
            model_version TEXT NOT NULL,
            prompt_version TEXT NOT NULL,
            tool_version TEXT NOT NULL,
            policy_version TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tenant_id, agent_version_id)
        );

        CREATE TABLE threads (
            tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
            thread_id TEXT NOT NULL,
            workflow_id TEXT NOT NULL,
            next_seq BIGINT NOT NULL DEFAULT 0,
            last_processed_seq BIGINT NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tenant_id, thread_id),
            UNIQUE (tenant_id, workflow_id)
        );

        CREATE TABLE jobs (
            tenant_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            thread_id TEXT NOT NULL,
            workflow_id TEXT NOT NULL,
            temporal_run_id TEXT,
            status TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 0,
            objective TEXT NOT NULL,
            wake_condition TEXT,
            parent_job_id TEXT,
            effect_reuse_policy TEXT NOT NULL DEFAULT 'reuse_confirmed',
            policy_version TEXT NOT NULL DEFAULT 'policy-v1',
            created_by TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tenant_id, job_id),
            FOREIGN KEY (tenant_id, thread_id) REFERENCES threads(tenant_id, thread_id) ON DELETE CASCADE
        );
        CREATE INDEX idx_jobs_tenant_thread_created ON jobs (tenant_id, thread_id, created_at DESC);
        CREATE INDEX idx_jobs_tenant_status ON jobs (tenant_id, status);

        CREATE TABLE inbox_events (
            tenant_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            thread_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            thread_seq BIGINT NOT NULL,
            idempotency_key TEXT NOT NULL,
            payload_digest TEXT NOT NULL,
            event_type TEXT NOT NULL,
            payload JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tenant_id, event_id),
            UNIQUE (tenant_id, idempotency_key),
            UNIQUE (tenant_id, thread_id, thread_seq),
            FOREIGN KEY (tenant_id, thread_id) REFERENCES threads(tenant_id, thread_id) ON DELETE CASCADE
        );
        CREATE INDEX idx_inbox_tenant_job ON inbox_events (tenant_id, job_id, thread_seq);

        CREATE TABLE outbox_events (
            outbox_id BIGSERIAL PRIMARY KEY,
            tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
            thread_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            workflow_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            thread_seq BIGINT NOT NULL,
            signal_name TEXT NOT NULL,
            payload JSONB NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 5,
            lease_owner TEXT,
            leased_until TIMESTAMPTZ,
            next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            last_error TEXT,
            delivered_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (tenant_id, event_id)
        );
        CREATE INDEX idx_outbox_pending_due ON outbox_events (status, next_attempt_at, outbox_id)
            WHERE status IN ('pending', 'leased');

        CREATE TABLE timeline_events (
            seq BIGSERIAL PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            thread_id TEXT NOT NULL,
            transition_id TEXT,
            event_type TEXT NOT NULL,
            summary TEXT NOT NULL,
            payload JSONB NOT NULL DEFAULT '{}'::JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            FOREIGN KEY (tenant_id, job_id) REFERENCES jobs(tenant_id, job_id) ON DELETE CASCADE
        );
        CREATE UNIQUE INDEX idx_timeline_transition_idemp
            ON timeline_events (tenant_id, job_id, transition_id)
            WHERE transition_id IS NOT NULL;
        CREATE INDEX idx_timeline_job_seq ON timeline_events (tenant_id, job_id, seq);

        CREATE TABLE checkpoints (
            tenant_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            revision INTEGER NOT NULL,
            transition_id TEXT NOT NULL,
            schema_version INTEGER NOT NULL DEFAULT 2,
            payload JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tenant_id, job_id, revision),
            UNIQUE (tenant_id, job_id, transition_id),
            FOREIGN KEY (tenant_id, job_id) REFERENCES jobs(tenant_id, job_id) ON DELETE CASCADE
        );

        CREATE TABLE decisions (
            tenant_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            decision_id TEXT NOT NULL,
            step_index INTEGER NOT NULL,
            model_version TEXT NOT NULL,
            prompt_version TEXT NOT NULL,
            decision_kind TEXT NOT NULL,
            decision_payload JSONB NOT NULL,
            input_tokens INTEGER NOT NULL DEFAULT 0,
            output_tokens INTEGER NOT NULL DEFAULT 0,
            cost_usd NUMERIC(12, 6) NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tenant_id, job_id, decision_id),
            FOREIGN KEY (tenant_id, job_id) REFERENCES jobs(tenant_id, job_id) ON DELETE CASCADE
        );

        CREATE TABLE artifacts (
            tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
            artifact_id TEXT NOT NULL,
            job_id TEXT,
            content_type TEXT NOT NULL DEFAULT 'application/json',
            sha256_digest TEXT NOT NULL,
            size_bytes BIGINT NOT NULL,
            storage_uri TEXT NOT NULL,
            immutable BOOLEAN NOT NULL DEFAULT TRUE,
            expires_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tenant_id, artifact_id)
        );

        CREATE TABLE operations (
            tenant_id TEXT NOT NULL,
            operation_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            intent TEXT NOT NULL,
            tool_name TEXT NOT NULL,
            tool_version TEXT NOT NULL,
            destination TEXT NOT NULL,
            args_digest TEXT NOT NULL,
            args_payload JSONB NOT NULL,
            draft_artifact_id TEXT,
            provider_idempotency_key TEXT,
            provider_receipt_id TEXT,
            fencing_token BIGINT NOT NULL DEFAULT 1,
            status TEXT NOT NULL,
            error_message TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tenant_id, operation_id),
            FOREIGN KEY (tenant_id, job_id) REFERENCES jobs(tenant_id, job_id) ON DELETE CASCADE
        );
        CREATE INDEX idx_operations_job_status ON operations (tenant_id, job_id, status);

        CREATE TABLE operation_attempts (
            attempt_id BIGSERIAL PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            operation_id TEXT NOT NULL,
            attempt_number INTEGER NOT NULL,
            fencing_token BIGINT NOT NULL,
            status TEXT NOT NULL,
            provider_receipt_id TEXT,
            error_message TEXT,
            started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            finished_at TIMESTAMPTZ,
            FOREIGN KEY (tenant_id, operation_id) REFERENCES operations(tenant_id, operation_id) ON DELETE CASCADE
        );

        CREATE TABLE approvals (
            tenant_id TEXT NOT NULL,
            approval_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            operation_id TEXT NOT NULL,
            tool_name TEXT NOT NULL,
            destination TEXT NOT NULL,
            payload_digest TEXT NOT NULL,
            redacted_preview TEXT NOT NULL,
            rationale TEXT NOT NULL,
            decline_consequences TEXT NOT NULL,
            policy_version TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            reviewer_id TEXT,
            decision_note TEXT,
            expires_at TIMESTAMPTZ NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            decided_at TIMESTAMPTZ,
            PRIMARY KEY (tenant_id, approval_id),
            FOREIGN KEY (tenant_id, job_id) REFERENCES jobs(tenant_id, job_id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, operation_id) REFERENCES operations(tenant_id, operation_id) ON DELETE CASCADE
        );
        CREATE INDEX idx_approvals_pending ON approvals (tenant_id, status, expires_at);

        CREATE TABLE memory_entries (
            tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
            memory_id TEXT NOT NULL,
            thread_id TEXT,
            kind TEXT NOT NULL,
            owner_principal_id TEXT NOT NULL,
            scope TEXT NOT NULL DEFAULT 'tenant',
            content TEXT NOT NULL,
            content_tsv TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
            embedding VECTOR(16),
            source_event_id TEXT NOT NULL,
            confidence NUMERIC(4, 3) NOT NULL DEFAULT 1.000,
            corroborated BOOLEAN NOT NULL DEFAULT FALSE,
            valid_from TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            valid_until TIMESTAMPTZ,
            expires_at TIMESTAMPTZ,
            superseded_by TEXT,
            executable BOOLEAN NOT NULL DEFAULT FALSE CHECK (executable = FALSE),
            deleted_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tenant_id, memory_id)
        );
        CREATE INDEX idx_memory_fts ON memory_entries USING GIN (content_tsv);
        CREATE INDEX idx_memory_tenant_kind ON memory_entries (tenant_id, kind) WHERE deleted_at IS NULL;

        CREATE TABLE budget_reservations (
            tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
            reservation_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            decision_id TEXT NOT NULL,
            reserved_usd NUMERIC(12, 6) NOT NULL,
            actual_usd NUMERIC(12, 6),
            status TEXT NOT NULL DEFAULT 'reserved',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            reconciled_at TIMESTAMPTZ,
            PRIMARY KEY (tenant_id, reservation_id),
            UNIQUE (tenant_id, job_id, decision_id)
        );
        CREATE INDEX idx_budget_tenant_day ON budget_reservations (tenant_id, created_at);

        CREATE TABLE audit_log (
            audit_id BIGSERIAL PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            action TEXT NOT NULL,
            resource_type TEXT NOT NULL,
            resource_id TEXT NOT NULL,
            outcome TEXT NOT NULL,
            metadata JSONB NOT NULL DEFAULT '{}'::JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX idx_audit_tenant_created ON audit_log (tenant_id, created_at DESC);

        CREATE TABLE schedules (
            tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
            schedule_id TEXT NOT NULL,
            thread_id TEXT NOT NULL,
            cron_expression TEXT NOT NULL,
            timezone TEXT NOT NULL DEFAULT 'UTC',
            overlap_policy TEXT NOT NULL DEFAULT 'skip',
            catchup_window_seconds INTEGER NOT NULL DEFAULT 3600,
            objective TEXT NOT NULL,
            active BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tenant_id, schedule_id)
        );

        CREATE TABLE mock_inbox_items (
            tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
            receipt_id TEXT NOT NULL,
            destination TEXT NOT NULL,
            provider_idempotency_key TEXT,
            payload JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tenant_id, receipt_id)
        );
        CREATE UNIQUE INDEX idx_mock_inbox_idemp
            ON mock_inbox_items (tenant_id, destination, provider_idempotency_key)
            WHERE provider_idempotency_key IS NOT NULL;
        """
    )

    # Grant least-privilege runtime access to threadkeep_app
    op.execute("GRANT USAGE ON SCHEMA public TO threadkeep_app")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO threadkeep_app"
    )
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO threadkeep_app")

    # Enable and force PostgreSQL Row-Level Security on all tenant-scoped tables
    for table in TENANT_SCOPED_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        if table == "outbox_events":
            op.execute(
                """
                CREATE POLICY outbox_tenant_or_relay_isolation ON outbox_events
                USING (
                    current_setting('app.role', true) = 'relay'
                    OR tenant_id = current_setting('app.tenant_id', true)
                )
                WITH CHECK (
                    current_setting('app.role', true) = 'relay'
                    OR tenant_id = current_setting('app.tenant_id', true)
                )
                """
            )
        else:
            op.execute(
                f"""
                CREATE POLICY {table}_tenant_isolation ON {table}
                USING (tenant_id = current_setting('app.tenant_id', true))
                WITH CHECK (tenant_id = current_setting('app.tenant_id', true))
                """
            )


def downgrade() -> None:
    for table in reversed(TENANT_SCOPED_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    op.execute("DROP TABLE IF EXISTS tenants CASCADE")
