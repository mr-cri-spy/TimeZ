# TimeZ architecture

TimeZ separates reusable agent procedures from callable tools and evidence records.

1. **Plugin package**: Agent Plugins 1.0.0 root manifest, portable skills, and MCP configuration.
2. **Skills**: agent-readable workflows under `skills/`; `.agents/skills/` remains a compatibility mirror for repository-native discovery.
3. **MCP service**: tools for PERT estimation, critical-path forecasting, forecast-linked execution evidence, project history, and calibration.
4. **Estimation core**: pure Python PERT model with validation and explicit uncertainty assumptions.
5. **Scheduler**: deterministic DAG validation, earliest/latest windows, slack, representative critical path, and approximate path interval.
6. **Calibration engine**: version-linked forecast/actual samples, percentage error, signed bias, interval coverage, evidence metadata completeness, and exploratory forecast quantile bins.
7. **Local evidence store**: opt-in SQLite, schema migrations, forecast-linked actuals, project export/import, retention, and deletion.
8. **Benchmarks**: deterministic synthetic fixtures test metric calculations; they are not real-world performance evidence.

Forecast lifecycle: intake -> task decomposition -> O/M/P effort estimates -> dependency graph -> critical-path forecast -> execution -> forecast-linked actuals -> historical evaluation -> calibration review.

Actual effort must reference the forecast version it measures. Legacy unlinked actuals remain stored and exportable but are excluded from calibration to avoid false associations. Export version 2 preserves forecast links and import remaps source IDs.

Calibration metrics are descriptive. The evidence-completeness score measures whether forecast association, evidence reference, and notes are present; it does not verify evidence truth. Calibration bins are exploratory and require at least eight linked task samples. No automatic model retraining or parameter adjustment occurs.

The scheduler uses PERT effort hours as duration proxies and assumes unlimited parallel capacity. It does not model staffing, resource contention, calendars, holidays, or task switching. Its confidence interval uses variance on one expected critical path; path switching under uncertainty is not simulated.

The current MCP storage model is local single-user storage. It is not a cloud tenancy, shared database, or authorization boundary. Future hosted architecture must add authenticated workspaces, tenant-scoped records, audit logs, service-level safeguards, and independent security review before multi-user deployment.
