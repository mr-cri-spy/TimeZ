# TimeZ architecture

TimeZ separates reusable agent procedures from callable tools and evidence records.

1. **Plugin package**: Agent Plugins 1.0.0 root manifest, portable skills, and MCP configuration.
2. **Skills**: agent-readable workflows under `skills/`; `.agents/skills/` remains a compatibility mirror for repository-native discovery.
3. **MCP service**: tools for PERT estimation, critical-path forecasting, forecast-linked execution evidence, project history, agent traces, and coordination.
4. **Estimation core**: pure Python PERT model with validation and explicit uncertainty assumptions.
5. **Scheduler**: deterministic DAG validation, earliest/latest windows, slack, representative critical path, and approximate path interval.
6. **Calibration engine**: version-linked forecast/actual samples, percentage error, signed bias, interval coverage, evidence metadata completeness, and exploratory forecast quantile bins.
7. **Agent trace engine**: run lifecycle, ordered structured events, task ownership, renewable leases, and exclusive task claims.
8. **Local evidence store**: opt-in SQLite, schema migrations, forecast-linked actuals, project export/import, retention, and deletion.
9. **Hosted API (optional)**: FastAPI, Argon2 password hashing, signed short-lived bearer tokens, SQLAlchemy persistence, Alembic migrations, workspace-scoped projects/forecasts/actuals, descriptive calibration, a browser dashboard, and owner-readable creation audit events. This data plane is separate from the local MCP store.
10. **Benchmarks**: deterministic synthetic fixtures test metric calculations; they are not real-world performance evidence.

Forecast lifecycle: intake -> task decomposition -> O/M/P effort estimates -> dependency graph -> critical-path forecast -> task claim -> agent execution -> structured events -> forecast-linked actuals -> historical evaluation -> calibration review.

Actual effort must reference the forecast version it measures. Agent runs may claim one forecast task at a time. A unique project/forecast/task key prevents another local agent process from claiming that task while its lease is active. Expired leases can be reclaimed; finishing a run releases the claim.

Project exports (format v3) include forecasts, actuals, agent runs, and ordered events. Import remaps run and forecast IDs. Active runs are restored as interrupted and active task leases are never restored. Retention and project deletion remove claims, runs, and dependent events.

Calibration metrics are descriptive. The evidence-completeness score measures whether forecast association, evidence reference, and notes are present; it does not verify evidence truth. Calibration bins are exploratory and require at least eight linked task samples. No automatic model retraining or parameter adjustment occurs.

The scheduler uses PERT effort hours as duration proxies and assumes unlimited parallel capacity. It does not model staffing, resource contention, calendars, holidays, or task switching. Its confidence interval uses variance on one expected critical path; path switching under uncertainty is not simulated.

The MCP storage model remains local single-user storage. SQLite task claims coordinate only processes sharing the same database on one host; they are not distributed locks and do not provide multi-host orchestration or tenant isolation. The optional hosted API introduces a separate PostgreSQL-capable, workspace-scoped data plane with membership checks and composite tenant constraints. It remains a foundation: distributed agent coordination, audit-event pipeline, operational controls, account recovery, MFA, token revocation, rate limiting, and independent security review are still required before production.
