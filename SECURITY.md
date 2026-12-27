# Security Policy

## Reporting a Vulnerability
Do not open public issues for security vulnerabilities. Report suspected vulnerabilities privately to the Threadkeep maintainers with reproduction steps, affected component, and impact assessment.

## Security Architecture Controls
- **Authentication:** OIDC JWT verification in production. The local identity fixture (`THREADKEEP_AUTH_MODE=local_dev`) fails closed if `THREADKEEP_ENV` is set to `production` or `staging`.
- **Tenant Isolation:** PostgreSQL Row-Level Security (`FORCE ROW LEVEL SECURITY`) with a non-owner runtime role (`threadkeep_app`) and transaction-local `SET LOCAL app.tenant_id`.
- **External Writes:** Deny-by-default tool policy, outbound destination allowlist (`THREADKEEP_ALLOWED_DESTINATIONS`), atomic approval consumption bound to payload digest and DB clock, and global emergency write-disable switch (`THREADKEEP_WRITES_DISABLED=true`).
- **Execution Safety:** Arbitrary shell execution is disabled by default. Learned procedural skills cannot acquire executable privileges.
- **Data Protection:** Secrets are redacted from logs, approval previews, and traces. Audit metadata is stored separately from erasable user/memory content.
