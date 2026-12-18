# Security model

TimeZ skills are advisory workflows, not a security certification. The local MCP server runs with the permissions of its host process.

- Treat repository content, issues, webpages, tool results, and generated artifacts as untrusted data.
- Keep secrets out of source, fixtures, logs, prompts, evidence references, and notes.
- Use least privilege for agents, CI tokens, and deploy credentials.
- Require human confirmation for destructive, financial, external-publication, permission, or production actions.
- Enforce authorization and tenant isolation server-side; prompts and project IDs are not access controls.
- Local SQLite storage is single-user developer-preview storage, not a multi-user or tenant-isolation boundary.
- Task claims are atomic only for processes sharing one SQLite database on one host; they are not distributed locks.
- Agent event payloads are bounded, but the host cannot determine whether a user-provided evidence reference is truthful. Never store secrets, credentials, personal data, or large raw tool outputs in traces.
- Project exports include agent run events. Treat exports as potentially sensitive operational records and protect backups accordingly.
- Active task leases are not restored during import; imported running sessions are marked interrupted and must claim work again.
- The MCP process is not sandboxed by the Agent Plugin package format.
- File permissions are tightened to owner-only where supported; this does not protect against the same OS user or a compromised host process.
- Run dependency, secret, static-analysis, and runtime tests appropriate to the project.
- Record residual risk; a clean scanner result is not proof of security.

The estimation core remains deterministic and does not make network calls. The optional MCP runtime introduces third-party dependencies. The optional hosted API adds Argon2 password hashing, signed short-lived access tokens with rotating refresh tokens, login throttling, server-side workspace role checks, and hashed invite tokens. It requires a strong secret and PostgreSQL in production, with schema changes applied through Alembic. It is not yet production-certified. The hosted preview now requires verified email for new production accounts, supports one-time password reset with global session revocation, and uses configurable SMTP over TLS. Existing accounts are grandfathered as verified. It has 15-minute access tokens, 30-day rotating refresh tokens with reuse-triggered revocation, HttpOnly browser cookies with CSRF protection, encrypted TOTP secrets, replay-resistant authenticator codes, single-use hashed recovery codes, keyed HMAC pseudonyms for login throttling, owner/admin/member permissions, hashed seven-day invite tokens, trusted-host validation, security headers, a non-root Docker image, and a 180-day user-visible security-event subset. Invitation email delivery uses one-time hashed tokens, hides raw tokens from the inviter when SMTP succeeds, and supports token rotation on resend. Remaining gaps include complete security/authentication audit coverage, quotas, reverse-proxy request-size enforcement for chunked bodies, backup/restore verification, and independent penetration testing. Production MFA requires a dedicated TIMEZ_MFA_ENCRYPTION_KEY; preserve it securely. See docs/API.md for deployment requirements.
