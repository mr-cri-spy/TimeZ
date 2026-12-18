# TimeZ Agent Plugin (v0.12)

TimeZ packages portable skills and MCP tools using the Agent Plugins 1.0.0 layout:
- `plugin.json`: plugin identity and version.
- `skills/`: portable Agent Skills.
- `mcp.json`: local stdio MCP server configuration.

## Install and run locally

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[mcp]"
python -m timez.mcp_server
```

A compatible host must support Agent Plugins 1.0.0 and stdio MCP. Host-specific installation and approval steps remain controlled by that host.

## MCP tools

- `list_projects`: discover local project IDs, timestamps, and record counts.
- `claim_agent_task`: atomically claim a forecast task and start an agent run.
- `renew_agent_task_claim`: renew an active task lease.
- `record_agent_event`: append a bounded structured event to a running agent trace.
- `finish_agent_run`: finish a run and release its task claim.
- `get_agent_run_trace` / `list_agent_runs`: inspect run traces and project run summaries.
- `estimate_project`: validate tasks, compute PERT estimates, persist a forecast.
- `schedule_project`: calculate dependency-aware task windows, slack, and a critical-path forecast.
- `record_execution_actual`: record observed task effort and optional evidence reference; include the originating forecast_id for valid calibration.
- `compare_forecast_actual`: compare the latest forecast with accumulated actuals.
- `calibration_report`: evaluate forecast-linked outcomes, interval coverage, metadata completeness, and exploratory calibration bins.
- `run_calibration_benchmark.py`: run the deterministic synthetic metric fixture from the repository root.
- `export_project_history`: export complete project history in a versioned JSON envelope.
- `import_project_history`: validate and atomically restore an export. Existing destination records are protected unless replacement is explicitly requested.
- `manage_project_retention`: preview old records by default; deletion requires dry_run=false.
- `delete_project_history`: permanently delete one project's records; requires confirm=true.

## Data lifecycle and security

Records are local and opt-in. By default they are stored in `~/.timez/timez.sqlite3`; set `TIMEZ_DATA_DIR` to select another local directory. The directory is restricted to owner access (0700) and the database to owner read/write (0600) where supported. SQLite is not a multi-user server or a tenant-isolation boundary. Task leases coordinate only processes sharing the same database on one host; they are not distributed locks for multi-host orchestration.

The database uses forward-only schema migrations tracked by SQLite `user_version` (currently version 4). The portable project-history export is version 3 and preserves forecast-to-actual associations. Actual effort records can reference their originating forecast version. Calibration excludes unlinked legacy records rather than guessing which forecast they belong to. Project exports preserve forecast links, agent runs, and ordered events; imports remap source IDs transactionally. Active runs restore as interrupted, and active leases are never restored. Project exports include the export format version, forecasts, actuals, and original record timestamps. Imports are bounded, validated, and transactional. They do not overwrite an existing destination unless `replace_existing=true`. Replacement, retention cleanup, and project deletion are destructive; export first and obtain explicit user approval.

Retention is scoped to one project and uses a day-based cutoff. Preview is the default. Deleting records changes later comparisons and calibration summaries. SQLite WAL sidecar files and backups may contain historical data; deleting rows is not a guarantee of forensic erasure. Apply your OS-level backup and retention policy as well.

Forecasts and actuals are separate records. Calibration is descriptive, not model training. Critical-path forecasts use effort hours as duration proxies and assume unlimited parallel capacity; they are not staffing-aware delivery-date predictions. Do not put secrets or personal data in project IDs, evidence references, or notes.

## Limitations

The MCP plugin remains a local developer preview, not a hosted service. The MCP process inherits the permissions of the user running the agent. The plugin format does not sandbox that process. Hosts may not support this format or stdio transport. The optional hosted API is a separate service and database; it adds basic authentication and workspace scoping but is not production-certified. See docs/API.md for its setup and remaining security controls.
