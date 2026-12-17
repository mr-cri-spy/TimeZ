# TimeZ Agent Plugin (v0.2)

TimeZ now packages its portable skills and MCP tools using the Agent Plugins 1.0.0 layout:
- `plugin.json`: plugin identity and canonical schema.
- `skills/`: portable Agent Skills.
- `mcp.json`: local stdio MCP server configuration.

## Install and run locally

From a checkout of this repository:

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[mcp]"
python -m timez.mcp_server
```

The plugin MCP entry launches `python -m timez.mcp_server` with the plugin root as its working directory. A compatible host must support Agent Plugins 1.0.0 and stdio MCP. Host-specific installation and approval steps remain controlled by that host.

## MCP tools

- `estimate_project`: validate tasks, compute PERT estimates, persist the forecast.
- `record_execution_actual`: record observed task effort and optional evidence reference.
- `compare_forecast_actual`: compare the latest forecast with accumulated actuals.
- `calibration_report`: report descriptive error metrics from available samples.

## Data and security

Records are local and opt-in. By default they are stored in `~/.timez/timez.sqlite3`; set `TIMEZ_DATA_DIR` to select another local directory. The directory is restricted to owner access (0700) and the database to owner read/write (0600) where supported. SQLite is not a multi-user server or a tenant-isolation boundary. Do not put secrets or personal data in project IDs, evidence references, or notes. Back up or delete the data directory according to your retention policy.

Forecasts and actuals are separate records. The calibration report is descriptive, not model training; it must not be represented as predictive learning. Actual effort is accumulated per task, so repeated records add together. Use comparable task definitions and evidence for meaningful metrics.

## Limitations

This is a local developer preview, not a hosted service. The MCP process inherits the permissions of the user running the agent. The plugin format does not sandbox that process. Hosts may not support this format or stdio transport. No automatic deployment, telemetry, cloud sync, authentication, team collaboration, or production security certification is included.
