# Hosted API and dashboard (v0.15 invitation delivery preview)

The optional FastAPI service adds a separate tenant-scoped data plane. It does not expose the local MCP SQLite database and does not silently migrate or share its data.

## Capabilities

- Email/password registration with Argon2id password hashing.
- Short-lived signed access tokens (15 minutes; HS256), database-backed sessions, 30-day refresh tokens with rotation, and reuse-triggered session revocation. Each login session has a fixed 30-day absolute lifetime from sign-in; rotation does not extend it, and the returned access/refresh expiry seconds are capped to the remaining session lifetime.
- Login throttling: five failed attempts per email/IP pair and thirty per IP in a rolling 15-minute window.
- Workspace membership checks and owner/admin/member authorization on workspace-scoped actions.
- Seven-day workspace invites, role changes, member removal, and hashed invite-token storage. Invitations are emailed through configured SMTP; if delivery fails, the raw token is returned once for manual sharing. Successful email delivery does not expose the raw token to the inviter. Owners/admins can resend, which rotates the token and invalidates the previous link. Recipients can open the emailed link before signing in; the dashboard preserves the pending invitation until the matching account signs in and accepts it.
- Security headers, a 1 MiB Content-Length request limit, and production trusted-host validation.
- Liveness (`/health`) and database readiness (`/ready`) probes.
- Per-request correlation IDs (`X-Request-ID`) and structured JSON request logs containing route templates, status, and duration without request bodies, query strings, or credentials.
- Account security center with active/revoked session inventory, per-session revocation, sign-out-all, and recent privacy-preserving security events (registration, login success/failure, throttling, refresh, and revocation). Event history is retained for 180 days; user-facing views omit keyed HMAC identifiers derived from the server secret.
- Production email verification and password recovery through configurable SMTP with TLS, hashed one-time tokens, generic recovery responses, and session revocation after password reset. Verification links expire after 24 hours; password-reset links expire after 30 minutes. Email requests are throttled per address and client. Existing accounts are grandfathered as verified by migration 0005; new production registrations must verify before login.
- Workspace-scoped projects and forecasts, with a composite database constraint preventing a forecast from pointing at a project in another workspace.
- Workspace audit events for workspace, project, forecast, actual, invite, and membership changes; the feed is owner/admin-only and tenant-scoped.
- Forecast generation using the existing deterministic PERT estimator.
- Forecast-linked actual effort capture and workspace calibration metrics. Calibration uses the latest actual record per forecast/task so corrections do not double-count samples.
- Optional RFC 6238 TOTP MFA with encrypted secrets, one-step replay prevention, hashed single-use recovery codes, password re-authentication for setup/disable/rotation, and a five-failure/15-minute proof throttle.
- A responsive browser dashboard for workspaces, projects, forecasts, execution actuals, calibration, team invitations, member roles, MFA enrollment, and the owner/admin audit trail.
- Alembic-managed schema migration and a production Dockerfile.

## Local development

Install with pip install -e '.[api,dev]', set TIMEZ_JWT_SECRET to a random value of at least 32 characters, then run uvicorn timez.api.app:app --reload. Development mode creates tables automatically. The default local API database is ~/.timez/api.sqlite3 with owner-only directory and file permissions. For production, set TIMEZ_ENV=production, set TIMEZ_API_DATABASE_URL to a PostgreSQL URL using the postgresql+psycopg:// driver, set TIMEZ_JWT_SECRET to a random secret of at least 32 characters, set TIMEZ_MFA_ENCRYPTION_KEY to a dedicated Fernet key (generate with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`), set TIMEZ_ALLOWED_HOSTS to a comma-separated allowlist containing every public hostname and `localhost` (the container health check uses `Host: localhost`), set TIMEZ_TRUSTED_PROXY_IPS to the actual reverse-proxy source IPs/CIDRs (never trust arbitrary forwarded headers), set TIMEZ_PUBLIC_URL to the public HTTPS origin (its hostname must be in TIMEZ_ALLOWED_HOSTS), configure TIMEZ_SMTP_HOST, TIMEZ_SMTP_PORT, TIMEZ_SMTP_FROM and optional SMTP credentials, and enable TIMEZ_SMTP_STARTTLS=1 or TIMEZ_SMTP_USE_SSL=1. Run alembic upgrade head once as a release job before starting the service. Set TIMEZ_ENABLE_HSTS=1 only when TLS is terminated correctly in front of the service. Production startup does not create tables automatically.

## Endpoints

- GET /health (liveness)
- GET /ready (database readiness)
- POST /v1/auth/register
- POST /v1/auth/verify-email
- POST /v1/auth/resend-verification
- POST /v1/auth/forgot-password
- POST /v1/auth/reset-password
- POST /v1/auth/token (bearer-token clients)
- POST /v1/auth/refresh (bearer-token clients)
- POST /v1/auth/cookie/login
- POST /v1/auth/cookie/refresh
- POST /v1/auth/cookie/logout
- POST /v1/me/mfa/enroll
- POST /v1/me/mfa/enable
- POST /v1/me/mfa/recovery-codes
- POST /v1/me/mfa/disable
- POST /v1/auth/logout
- POST /v1/auth/logout-all
- GET /v1/me/sessions
- DELETE /v1/me/sessions/{session_id}
- GET /v1/me/security-events
- GET /v1/me
- POST /v1/workspaces and GET /v1/workspaces
- POST /v1/workspaces/{workspace_id}/invites and GET .../invites
- POST /v1/workspaces/{workspace_id}/invites/{invite_id}/resend
- POST /v1/invites/accept
- GET /v1/workspaces/{workspace_id}/members
- PATCH /v1/workspaces/{workspace_id}/members/{member_user_id}
- DELETE /v1/workspaces/{workspace_id}/members/{member_user_id}
- DELETE /v1/workspaces/{workspace_id}/invites/{invite_id}
- POST /v1/workspaces/{workspace_id}/projects and GET .../projects
- GET /v1/workspaces/{workspace_id}/audit-events (workspace owner/admin only)
- POST and GET /v1/workspaces/{workspace_id}/projects/{project_id}/forecasts/{forecast_id}/actuals
- GET /v1/workspaces/{workspace_id}/calibration
- GET / serves the dashboard when the dashboard assets are present
- POST /v1/workspaces/{workspace_id}/projects/{project_id}/forecasts and GET .../forecasts

## Operational observability

Every response includes a server-generated `X-Request-ID`. The API emits structured JSON request records with the correlation ID, HTTP method, matched route template, status code, and duration. Request bodies, query strings, authorization headers, passwords, tokens, and raw client IP addresses are intentionally excluded. `/health` is a liveness probe and does not depend on the database; `/ready` executes a lightweight database query and returns HTTP 503 when the database cannot be reached.

See [OPERATIONS.md](OPERATIONS.md) for deployment checks, SMTP setup, backup/restore procedures, and incident handling.

## Important limits before public production

The dashboard uses same-origin HttpOnly access and refresh cookies with SameSite=Strict; production cookies are Secure. Mutating cookie-authenticated requests require a matching double-submit CSRF cookie/header and a same-origin Origin header. Refresh cookies are scoped to /v1/auth/cookie and rotate through the cookie refresh endpoint; dashboard refreshes are coordinated across tabs with the Web Locks API where supported. Bearer-token endpoints remain available for MCP and external API clients. This reduces JavaScript token exposure but is not a substitute for independent browser security review.

This is a foundation, not a production certification. It currently has no usage quotas, distributed agent coordination, comprehensive authentication/security event auditing beyond the user-visible event subset, or independent penetration test. Production email verification, password recovery, and workspace invitation delivery are available only after the deployer configures a valid HTTPS public origin and SMTP delivery over TLS. TOTP secrets are encrypted at rest using TIMEZ_MFA_ENCRYPTION_KEY; losing this key without re-encrypting stored secrets prevents affected users from authenticating with MFA. Recovery codes are shown only once and should be stored offline. Workspace invitation email is synchronous through configured SMTP; delivery failures return a one-time manual token and owners/admins can resend, which rotates the old token. Workspace audit coverage records workspace, project, forecast, actual, invite, and membership changes. Role permissions are limited to owner/admin/member and are not a full policy engine. Configure HTTPS, managed PostgreSQL backups, secret rotation, monitoring, trusted proxy handling, request limits at the reverse proxy (the application limit checks Content-Length), and a WAF/API gateway before exposing it publicly. The Docker image runs as a non-root user and includes a health check. The existing local MCP store remains single-user and is not tenant-isolated.
