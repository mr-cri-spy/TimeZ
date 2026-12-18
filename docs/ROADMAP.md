# TimeZ roadmap

- [x] v0.1 — estimation foundation, portable skills, CI.
- [x] v0.2 — Agent Plugins 1.0.0 package, local MCP server, forecast/actual records, comparison and descriptive calibration.
- [x] v0.3 — versioned SQLite schema migrations, project history export/import, safe retention preview/cleanup, and explicit project deletion.
- [x] v0.4 — dependency-aware critical-path forecasting, task windows, slack, and approximate path uncertainty.
- [x] v0.5 — forecast-version-linked outcomes, historical calibration metrics, evidence-completeness reporting, synthetic benchmark fixture, and regression tests.
- [x] v0.6 — agent run traces, structured events, renewable task leases, exclusive local task claims, and trace backup/import.
- [x] v0.7 — optional hosted API with Argon2 authentication, signed access tokens, workspace-scoped projects/forecasts, owner-only creation audit feed, PostgreSQL migrations, and Docker deployment image.
- [x] v0.8 — responsive human dashboard for workspaces, projects, forecasts, execution actuals, calibration, and audit history.
- [x] v0.9 — revocable sessions, refresh-token rotation, login throttling, workspace roles/invitations, security headers, trusted-host controls, and hardened container defaults.
- [x] v0.10 — operational readiness: database readiness checks, structured request observability, deploy/backup runbooks, one-off migration deployment, and operational regression tests.
- [x] v0.11 — account security center: session inventory/revocation, sign-out-all, privacy-preserving security events, 180-day retention, and migration tests.
- [x] v0.12 — verified email, SMTP delivery, one-time password recovery, and session revocation on credential reset.
- [x] v0.13 — HttpOnly browser access/refresh cookies, same-origin enforcement, double-submit CSRF protection, and dashboard migration off JavaScript-readable bearer tokens.
- [x] v0.14 — encrypted TOTP MFA, replay prevention, single-use recovery codes, and MFA account controls.
- [ ] v0.15 — SMTP workspace invitation delivery, one-time emailed acceptance links, delivery-state visibility, and safe resend/token rotation.
- [ ] v1.0 — independently security-reviewed, documented, observable production release.

Calibration outputs remain descriptive. Local task leases coordinate processes sharing one SQLite database; they are not distributed locks for multi-host deployments. The hosted API remains a preview: MFA, invite delivery, broader policy-based RBAC, comprehensive authentication/security audit coverage, external backup/restore verification, and independent penetration testing remain required before public production. Token revocation, login throttling, and owner/admin/member workspace permissions are implemented in v0.9.
