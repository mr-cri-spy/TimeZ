# TimeZ — Agent Intelligence

TimeZ is an evidence-based intelligence layer for AI-assisted engineering. It combines portable agent skills with callable MCP tools for project estimation, execution evidence, and forecast calibration.

## What TimeZ is

- **Agent Plugin**: a distributable package using the Agent Plugins 1.0.0 layout.
- **Skills**: reusable instructions under `skills/` that teach agents repeatable engineering workflows.
- **MCP server**: callable tools that let agents estimate work and store/compare observed outcomes.
- **Core library**: deterministic PERT estimation and local evidence storage.

## Quick start

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[dev,mcp]"
pytest
python scripts/validate_skills.py
python scripts/validate_plugin.py
```

## MCP tools

- `estimate_project` — estimate task effort and persist a forecast.
- `record_execution_actual` — record actual task effort and optional evidence.
- `compare_forecast_actual` — compare actual effort with the latest forecast.
- `calibration_report` — summarize descriptive forecast error.

See [Plugin setup and security notes](docs/PLUGIN.md).

## Plugin package

The root `plugin.json`, `skills/`, and `mcp.json` follow Agent Plugins 1.0.0. Compatibility mirror skills remain in `.agents/skills/` for repository-native clients. Claude Code users can continue to use the existing installer. Client installation and permissions depend on the selected host; the portable format does not itself guarantee that every agent client can install or run a plugin.

## Data and maturity

MCP records are opt-in and stored locally in `~/.timez/timez.sqlite3` by default. This local store is single-user developer-preview storage, not a hosted multi-tenant database. The calibration report is descriptive and is not ML training. No cloud dashboard, team sync, auth service, automatic agent execution, or production certification is included.
