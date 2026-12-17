# TimeZ architecture

TimeZ separates reusable agent procedures from callable tools and evidence records.

1. **Plugin package**: Agent Plugins 1.0.0 root manifest, portable skills, and MCP configuration.
2. **Skills**: agent-readable workflows under `skills/`; `.agents/skills/` remains a compatibility mirror for repository-native discovery.
3. **MCP service**: tools for PERT estimation, dependency-aware scheduling, execution evidence, project history, and descriptive calibration.
4. **Estimation core**: pure Python PERT model with validation and explicit uncertainty assumptions.
5. **Scheduler**: deterministic DAG validation, earliest/latest windows, slack, a representative critical path, and an approximate critical-path interval.
6. **Local evidence store**: opt-in SQLite forecasts and actual effort records, schema migrations, project export/import, retention, and deletion controls.
7. **Quality system**: unit tests, skill/plugin validation, lint, compilation, and static analysis.

Forecast lifecycle: intake -> task decomposition -> O/M/P effort estimates -> dependency graph -> critical-path forecast -> execution -> evidence capture -> actual effort -> forecast comparison -> calibration review.

The scheduler uses PERT effort hours as task-duration proxies and assumes unlimited parallel capacity. It does not model staffing, resource contention, calendars, holidays, or task switching. Its confidence interval uses variance on one expected critical path; path switching under uncertainty is not simulated. Outputs are planning estimates, not delivery guarantees.

The current MCP storage model is local single-user storage. It is not a cloud tenancy, shared database, or authorization boundary. Future hosted architecture must add authenticated workspaces, tenant-scoped records, audit logs, service-level safeguards, and independent security review before multi-user deployment.
