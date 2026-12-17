# TimeZ architecture

TimeZ separates reusable agent procedures from callable tools and evidence records.

1. **Plugin package**: Agent Plugins 1.0.0 root manifest, portable skills, and MCP configuration.
2. **Skills**: agent-readable workflows under `skills/`; `.agents/skills/` remains a compatibility mirror for repository-native discovery.
3. **MCP service**: four deterministic tools for estimates, outcome capture, comparison, and descriptive calibration.
4. **Estimation core**: pure Python PERT model with validation and explicit limitations.
5. **Local evidence store**: opt-in SQLite forecasts and actual effort records, private local file permissions.
6. **Quality system**: unit tests, plugin layout validation, lint, compilation, and static analysis.

Forecast lifecycle: intake -> repository discovery -> task decomposition -> O/M/P estimates -> risk adjustment -> execution -> evidence capture -> actual effort -> calibration review.

The current MCP storage model is local single-user storage. It is not a cloud tenancy, shared database, or authorization boundary. Future hosted architecture must add authenticated workspaces, tenant-scoped records, retention controls, audit logs, migrations, and service-level operational safeguards before multi-user deployment.
