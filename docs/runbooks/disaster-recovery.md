# Disaster Recovery & Restore Reconciliation Runbook

## Backup Ownership & Policy
- **Primary Store (PostgreSQL):** Automated daily base backups + continuous WAL archiving (PITR). Managed by platform SRE / RDS/CloudSQL operator.
- **Temporal Persistence:** Independent Temporal cluster backups; workflow state is reconstructed from Temporal history, while business truth and external effect receipts live in PostgreSQL.
- **Safety Rule:** **Never replay production external effects into staging.** Always boot restored environments with `THREADKEEP_WRITES_DISABLED=true` until provider receipt reconciliation completes.

## Mandatory Restore & Reconciliation Procedure
1. **Freeze Outbound Writes:** Set `THREADKEEP_WRITES_DISABLED=true` on API, worker, and relay deployments.
2. **Restore Database:** Restore PostgreSQL to target PITR timestamp or logical dump.
3. **Run Migrations Check:** Verify `alembic current` matches deployed application schema.
4. **Reconcile In-Flight Operations:** Query `SELECT operation_id, provider_idempotency_key, destination, status FROM operations WHERE status IN ('dispatching', 'unknown');`.
   - For idempotent providers, query provider receipts by `provider_idempotency_key` and update `operations.status = 'confirmed'` with the recovered receipt ID.
   - For non-idempotent providers, manually verify remote state and resolve via restricted `POST /v1/operations/{operation_id}/reconcile`.
5. **Re-enable Writes:** Only after zero unverified `dispatching`/`unknown` rows remain, set `THREADKEEP_WRITES_DISABLED=false`.

## Local Rehearsal Evidence
- **Date:** 2026-12-27
- **Drill:** Logical `pg_dump` of `threadkeep_demo` -> clean restore into `threadkeep_dr_restore` -> verified row integrity (`restored_jobs=1`, `restored_inbox=1`).
- **Measured Local RTO:** `2736 ms` (`2.74 s`).
- **RPO:** `0` for logical snapshot at quiesced state; in production PITR with continuous WAL archiving, RPO is bounded by WAL archive interval (typically `< 60 s`).
- **Staging/Production Gate:** Continuous WAL PITR restore and cloud KMS/S3 snapshot verification remain staging-environment checks.
