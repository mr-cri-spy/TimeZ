# TimeZ roadmap

- [x] v0.1 — estimation foundation, portable skills, CI.
- [x] v0.2 — Agent Plugins 1.0.0 package, local MCP server, forecast/actual records, comparison and descriptive calibration.
- [x] v0.3 — versioned SQLite schema migrations, project history export/import, safe retention preview/cleanup, and explicit project deletion.
- [x] v0.4 — dependency-aware critical-path forecasting, task windows, slack, and approximate path uncertainty.
- [x] v0.5 — forecast-version-linked outcomes, historical calibration metrics, evidence-completeness reporting, synthetic benchmark fixture, and regression tests.
- [x] v0.6 — agent run traces, structured events, renewable task leases, exclusive local task claims, and trace backup/import.
- [ ] v0.7 — hosted API with authentication, workspace isolation, auditability and governance.
- [ ] v0.8 — human-facing dashboard for forecast, execution, risk and calibration.
- [ ] v1.0 — independently security-reviewed, documented, observable production release.

Calibration outputs remain descriptive. Local task leases coordinate processes sharing one SQLite database; they are not distributed locks for multi-host deployments.
