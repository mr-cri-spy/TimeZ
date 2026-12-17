# TimeZ architecture

One portable Agent Skills source of truth, thin discovery adapters, and independently testable deterministic utilities.

1. Skills: agent-readable operating procedures in .agents/skills/.
2. Adapters: repository guidance (AGENTS.md, CLAUDE.md, GEMINI.md) and local installer.
3. Estimation core: pure Python PERT model with validation and explicit limitations.
4. Quality system: CI tests, lint, compilation, and static analysis.
5. Future calibration service: opt-in forecast/actual records with minimization, retention, access control, and tenant isolation.

Forecast lifecycle: intake -> repository discovery -> task decomposition -> O/M/P estimates -> risk adjustment -> execution -> evidence capture -> actual effort -> calibration -> revised forecast.

v0.1 does not include a hosted dashboard, background agent, telemetry, cloud service, ML-trained forecasts, or automatic modification of external systems.
