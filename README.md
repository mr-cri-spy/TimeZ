# TimeZ — Agent Intelligence

TimeZ is an evidence-based intelligence layer for AI-assisted engineering. It combines portable agent skills with callable MCP tools for project estimation, execution evidence, and forecast calibration.

## What TimeZ is

- **Agent Plugin**: a distributable package using the Agent Plugins 1.0.0 layout.
- **Skills**: reusable workflows under `skills/`.
- **MCP server**: callable tools for estimates, execution actuals, history lifecycle, and calibration.
- **Core library**: deterministic PERT estimation and local SQLite evidence storage.

## Quick start

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[dev,mcp]"
pytest
python scripts/validate_skills.py
python scripts/validate_plugin.py
python scripts/run_calibration_benchmark.py
```

## MCP capabilities

**Planning and calibration**
- `estimate_project` — estimate task effort and persist a forecast.
- `schedule_project` — forecast dependency-aware task windows, slack, and a representative critical path.
- `record_execution_actual` — record actual task effort and optional evidence, linked to the originating `forecast_id`.
- `compare_forecast_actual` — compare actual effort with the latest forecast or pass a specific `forecast_id`. Estimating and scheduling each save a new forecast. Pass the same ID when recording hours and comparing them, even after a restart. Hours recorded without an ID remain outside comparisons.
- `calibration_report` — evaluate historical forecast-linked outcomes, interval coverage, evidence completeness, and exploratory calibration bins.
- `claim_agent_task` — atomically claim a forecast task and start an agent run.
- `renew_agent_task_claim` — renew an active task lease.
- `record_agent_event` — append structured progress, tool, decision, approval, or error events.
- `finish_agent_run` — finish a run and release its claim.
- `get_agent_run_trace` / `list_agent_runs` — inspect run history.

**Project history**
- `list_projects` — discover known project IDs and record counts.
- `export_project_history` — export a versioned project backup.
- `import_project_history` — validate and restore an export without overwriting existing data by default.
- `manage_project_retention` — preview or delete old records for one project.
- `delete_project_history` — permanently delete all local records for one project with explicit confirmation.

See [Plugin setup and security notes](docs/PLUGIN.md). For hosted deployment operations, see [the operations runbook](docs/OPERATIONS.md).

## Optional hosted API

TimeZ also includes an optional FastAPI service for authenticated users, workspace-scoped projects and forecasts, forecast-linked actuals, descriptive calibration, workspace roles and invites, revocable sessions, login throttling, a security-header layer, and a responsive browser dashboard, database readiness checks, structured request observability, an account security center for session review/revocation, production email verification, password recovery, and HttpOnly browser sessions with CSRF protection. Install with `python -m pip install -e ".[api]"`. See [Hosted API setup, migrations, endpoints, and production limits](docs/API.md) and the [hosted operations runbook](docs/OPERATIONS.md). The hosted API uses a separate database from the local MCP store.

## Data and maturity

The SQLite schema is versioned and migrates forward automatically. Records are opt-in and stored in `~/.timez/timez.sqlite3` by default. This local store is single-user developer-preview storage, not a hosted multi-tenant database. Exports are portable JSON; imports are transactional and preserve run traces. Active task leases are never restored. Local claims coordinate only agents sharing the same SQLite database on one host; they are not distributed multi-host locks. The calibration report is descriptive and is not ML training. Actuals must be linked to their originating forecast version to enter calibration; legacy unlinked records are deliberately excluded. Synthetic benchmark fixtures test metric behavior, not real-world estimator accuracy. Critical-path forecasts use task effort as a duration proxy, assume unlimited parallel capacity, and do not model staffing or calendars.

The hosted preview now includes verified email, password recovery, HttpOnly browser sessions with CSRF protection, encrypted TOTP MFA with one-time recovery codes, workspace roles/invitations, and security-event visibility. It remains separate from the local MCP database and is not production-certified.

## Timing and duration suggestions in 0.15 (local MCP)

Call `claim_agent_task` at the start of work, renew the lease as needed, then
call `finish_agent_run`. The result and final trace event include elapsed,
active, approval and other waiting seconds. Active time is a wall-clock proxy.
Unreported idle time counts as active. Use `record_agent_event` with
`wait_started` / `wait_ended` or `approval_requested` / `approval_resolved`
and an empty JSON object for the payload. Approval takes precedence during
overlap. Existing manual actuals and calibration reports stay separate.

Before a repeated task, call `suggest_task_duration` with the project ID,
exact task and agent names, and original PERT hours. Keep the original PERT
inputs when saving forecasts to avoid applying a correction twice. This
optional suggestion leaves stored estimates and schedules unchanged.

TimeZ considers up to 100 recent local completed single attempts. It excludes
expired leases, unmatched waits, imported runs and missing or zero durations.
With at least 12 usable observations it fits the median active-to-PERT ratio
on the earliest two thirds, bounded to 0.5–2.0. It recommends the factor only
if mean absolute error falls by at least 10% on the remaining later runs.
These are initial heuristics. Review whether task scope stayed comparable.
Historical improvement does not guarantee future accuracy.

## Repository context and live estimates in 0.16 (local MCP)

Set `TIMEZ_REPO_ROOT` in the server environment to an absolute project folder.
Call `analyze_repository` with existing files, for example
`{"task_files":["timez/store.py","tests/test_timing.py"]}`.
The scan counts recognized languages, test filenames and manifests without
opening source files. Hidden entries, symlinks and common dependency/build
folders are skipped. The scan stops after 20,000 entries. Partial scans,
unmatched paths and unspecified scopes produce unknown complexity.
One signal means medium complexity and two or more mean high. Signals include
multiple top-level areas or languages, SQL/migrations, manifest changes, eight
or more files and absence of detectable tests. This is a scope heuristic,
not a measure of implementation difficulty or test coverage.

Call `estimate_remaining_time` with a local run ID to refresh active seconds
remaining. Initially it subtracts active time from task PERT. Send a
`progress` event via `record_agent_event` with payload_json `{"percent":25}`.
TimeZ extrapolates from active time at that report, assuming constant pace.
Only numeric percentages from 0 through 100 are used. Zero resets to PERT.
Declared waits pause the countdown. Overruns need fresh progress. A 100%
report awaits completion through `finish_agent_run`. Only completed runs
return zero. No background monitoring or changes to the saved forecast occur.

## Accuracy dashboard and similar tasks (0.17)

Run `python -m timez.insights demo > accuracy.html` to create a local HTML
snapshot for project `demo`. Use `python -m timez.insights demo --watch` for
one JSON snapshot every minute until stopped. MCP clients can call
`accuracy_dashboard` to refresh on demand. Monthly UTC groups compare original
PERT with measured active work for eligible runs among the latest 250 local
single-attempt completions. Positive bias means underestimation. Median
absolute percentage error uses actual time as denominator. The dashboard
excludes manual entries, imported traces, expired leases and unmatched waits.

To automatically read GitHub Actions during refresh, set
`TIMEZ_GITHUB_PROJECT=demo` and `TIMEZ_GITHUB_REPOSITORY=owner/repo` in the
server or CLI environment. Private repositories can use `TIMEZ_GITHUB_TOKEN`
with read-only Actions access. Keep tokens out of prompts and source control.
The client requests the latest 30 completed runs from api.github.com, using
run start to last update as an elapsed-time proxy. Reruns count once per ID.
No workflow logs or code are downloaded. Workflow summaries are separate from
task estimates. Network failures leave local metrics available. Watch mode
runs only while the process is open and does not install a background service.

Use `estimate_similar_tasks` with project_id, task_name, agent_name and
pert_hours for an optional suggestion. The recent sample must share the
project and agent, have baseline effort between half and twice the proposed
PERT, and match the name exactly or share at least two tokens with Jaccard
similarity of 0.6 or more. Similar wording can hide different work. Review
scope and keep original forecasts unchanged. The 0.15 chronological validation
rule still applies, including the 12-sample minimum and 10% error reduction.

## Execution planning in 0.18

1. Call `decompose_task` with a short goal and optimistic, likely and pessimistic
   hours. The keyword rules select feature, bug or migration. Override with
   `kind` if needed. Review the four sequential phases and adjust the heuristic
   weights before passing the tasks as JSON to `schedule_project`.
2. Use the returned forecast ID for task claims. Call `agent_profile` for
   project-specific status counts and recent eligible active hours and errors.
   Run counts include failed attempts. Accuracy excludes retries.
3. Call `execution_plan` with the project ID, forecast ID, a blended hourly
   rate and a three-letter currency code. It adds measured agent time across
   attempts to remaining effort. Manual actuals and provider token charges are
   excluded. Cost is a two-decimal planning estimate. Missing attempt time
   leaves the projected total unavailable. Parallelism shortens the critical
   path but does not reduce billed effort.

For a local preview run `python -m timez.planning demo 1 100 INR`.
Append `--watch --scope scope.json` to refresh every five seconds while
running. The scope file or MCP `revised_tasks` must be a complete task array
in the same format as scheduling. Omit the scope option to track the original.
Failures, cancellations, interruptions and unavailable live estimates assume
one full retry or remaining task. Changed tasks restart at their new estimate.
Unchanged completed tasks stay complete. Removed tasks retain past effort.
Use a new task name to reopen work whose requirements changed without an
estimate change. Previewing never mutates a forecast, starts work or retries
a task. Save a new forecast explicitly to execute a revised scope.

## Execution dashboard in 0.19

During a claimed run call `record_token_usage` once per provider request with
run_id, request_id, model, input_tokens, output_tokens, input_per_million,
output_per_million and currency. Use the provider's measured counts and your
own rates. Repeating the same request ID and payload on that run is safe.
Conflicting entries fail. Use distinct IDs for separately priced usage.
Amounts are estimates, exclude unreported usage and remain separate by
currency. No provider credentials or prompt contents are needed.

Call `execution_dashboard` with project_id, forecast_id, agents, hourly_rate,
currency and deadline. For an HTML snapshot of project demo and forecast 1 run

```sh
python -m timez.operations demo 1 2027-01-10T18:00:00+05:30 100 INR A B > plan.html
```

For terminal warnings omit the output redirection and add `--watch`. The
command checks every five seconds, printing the initial status and changes
until stopped. A negative margin is late. Less than 15% spare duration, open
waits or uncertain live estimates trigger an at-risk warning. An empty queue
reports no remaining effort. The tool does not send external notifications.

Assignments are a heuristic. Active claims keep their agents. Ready tasks
favor longer downstream chains. Supply every active agent. Agents are
assumed equally fast and continuously available with one task per agent.
This is a read-only suggestion for the saved scope. Agents are never launched.
Project accuracy uses recent eligible runs. Workflow and token costs are
excluded from the hourly projection. The HTML is a point-in-time snapshot.
