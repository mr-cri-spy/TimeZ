# TimeZ hosted operations runbook

This runbook describes operational controls for the optional hosted API. It is not a production certification. Before public launch, complete the external security review and the remaining controls in [SECURITY.md](SECURITY.md).

## Release sequence

1. Build and scan the immutable API image from the exact Git commit being released.
2. Provision managed PostgreSQL and take a verified pre-release backup.
3. Configure the environment variables below using the hosting provider's secret manager. SMTP credentials must be stored as secrets and delivery must use TLS. Invitation and account email delivery currently runs synchronously with a short SMTP timeout; configure alerting for delivery failures and use the dashboard resend action for workspace invites. Never place credentials in image layers, source control, deployment logs, or dashboard settings visible to end users.
4. Run `alembic upgrade head` exactly once as a release/migration job against the target database. Do not run migrations concurrently from every application replica.
5. Deploy the API image with at least one healthy instance.
6. Verify `GET /health` returns 200 and `GET /ready` returns 200 through the public ingress.
7. Verify registration/login, refresh rotation, logout revocation, workspace isolation, and dashboard navigation in a non-production smoke-test tenant.
8. Confirm backup scheduling, retention, restore access, alert routing, and an accountable on-call owner before public traffic.

The Docker image starts Uvicorn only; schema changes are an explicit release step. The container's built-in health check uses `/health` (liveness). Configure the hosting platform's readiness probe to use `/ready` so traffic is not routed to an instance that cannot reach PostgreSQL.

## Required configuration

- `TIMEZ_ENV=production`
- `TIMEZ_API_DATABASE_URL`: PostgreSQL URL using the `postgresql+psycopg://` driver.
- `TIMEZ_JWT_SECRET`: randomly generated secret with at least 32 characters; keep it in a secret manager and define a rotation/revocation procedure.
- `TIMEZ_MFA_ENCRYPTION_KEY`: dedicated Fernet key for encrypting TOTP secrets at rest. Generate with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`; store and back it up separately from the database. Losing it without re-encrypting stored secrets makes enrolled MFA accounts unusable.
- `TIMEZ_ALLOWED_HOSTS`: comma-separated public hostnames plus `localhost` for the container health check.
- `TIMEZ_TRUSTED_PROXY_IPS`: only the actual reverse-proxy source IPs/CIDRs. Never trust arbitrary forwarded headers.
- `TIMEZ_PUBLIC_URL`: the public HTTPS origin used to construct verification and password-reset links; its hostname must also appear in `TIMEZ_ALLOWED_HOSTS`.
- `TIMEZ_SMTP_HOST`, `TIMEZ_SMTP_PORT` (default 587), and `TIMEZ_SMTP_FROM`.
- Optional `TIMEZ_SMTP_USERNAME` and `TIMEZ_SMTP_PASSWORD`; store both in the hosting secret manager.
- Enable `TIMEZ_SMTP_STARTTLS=1` (default) or `TIMEZ_SMTP_USE_SSL=1`. Production refuses to start without HTTPS public URL and SMTP TLS configuration.
- `TIMEZ_ENABLE_HSTS=1` only when HTTPS is correctly terminated before the application.

Do not enable broad CORS or trust all proxy addresses to work around ingress configuration. Keep the database private to the application network.

## Health, readiness, and request correlation

- `/health` is a liveness check. It confirms the process can serve HTTP and deliberately does not depend on PostgreSQL.
- `/ready` runs a lightweight database query. HTTP 503 means the instance should not receive new traffic.
- Every response includes a server-generated `X-Request-ID`.
- Structured JSON request logs include the request ID, HTTP method, route template, status code, and duration. They intentionally exclude request/response bodies, query strings, authorization headers, tokens, passwords, and raw client IP addresses.

Monitor and alert on sustained readiness failures, elevated 5xx rates, latency regressions, unusual 401/429 rates, database connection exhaustion, storage growth, failed backups, and failed restore drills. Route 5xx and readiness alerts to a named operator. Do not use raw request IDs as metric labels.

## Backup and restore

The application does not schedule or verify database backups. Configure managed PostgreSQL backups or a dedicated backup job, define an RPO/RTO, restrict backup access, encrypt backups at rest and in transit, and test restores regularly.

Example manual custom-format backup (requires PostgreSQL client tools). Use standard libpq connection environment variables and a protected password file; do not put database passwords in shell arguments or source control:

```bash
umask 077
: "${PGHOST:?Set the database host}"
: "${PGUSER:?Set the database user}"
: "${PGDATABASE:?Set the database name}"
: "${PGPASSFILE:?Set the path to a protected .pgpass file}"
test -f "$PGPASSFILE"
chmod 600 "$PGPASSFILE"
BACKUP_FILE="timez-$(date -u +%Y%m%dT%H%M%SZ).dump"
pg_dump --host="$PGHOST" --port="${PGPORT:-5432}" --username="$PGUSER" \
  --dbname="$PGDATABASE" --format=custom --no-owner --file="$BACKUP_FILE"
```

Restore only into a new or explicitly approved recovery database first. Set `PGHOST`, `PGUSER`, and `PGDATABASE` to the isolated recovery target before running the restore. Never run a destructive restore against production as a routine validation step.

```bash
pg_restore --host="$PGHOST" --port="${PGPORT:-5432}" --username="$PGUSER" \
  --no-owner --dbname="$PGDATABASE" "$BACKUP_FILE"
```

After restore, verify the Alembic revision with `alembic current`, call `/ready`, and run tenant-isolation and authentication smoke tests. Record the backup timestamp, source revision, restore duration, and validation outcome. Keep backup retention and deletion aligned with the organization's legal and privacy obligations.

## Session revocation during an incident

If a signing secret or user session is suspected compromised, preserve incident evidence, restrict ingress as appropriate, and revoke affected sessions in a controlled database transaction. Example: revoke every session (global emergency response):

```sql
BEGIN;
UPDATE auth_sessions
SET revoked_at = CURRENT_TIMESTAMP
WHERE revoked_at IS NULL;
UPDATE refresh_tokens
SET revoked_at = CURRENT_TIMESTAMP
WHERE revoked_at IS NULL;
COMMIT;
```

This invalidates access-token checks backed by the session table and all refresh tokens. Rotate `TIMEZ_JWT_SECRET` as a separate coordinated operation; rotating it invalidates every signed access token. Review audit records and authentication logs, notify affected users where required, and document the incident. Do not run the global statement for a single-user issue unless a global revocation is intended.

## Rollback

- Prefer rolling back the application image while keeping the database at the latest compatible migration revision.
- Do not automatically downgrade the schema during an application rollback.
- If a migration is destructive or data must be restored, stop writes, take an incident backup, and follow the approved recovery plan against an isolated copy before production action.
- Record the commit, image digest, schema revision, operator, and validation results for every release/rollback.

## Known operational gaps

Invite email delivery, broader policy-based RBAC, comprehensive security-event auditing, automated backup scheduling, verified restore automation, and independent penetration testing remain outstanding before public production.
