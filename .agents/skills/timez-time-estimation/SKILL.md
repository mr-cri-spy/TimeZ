---
name: timez-time-estimation
description: Use whenever an agent scopes, estimates, plans, schedules, prioritizes, or reports progress on a task, feature, bug fix, migration, project, or deployment. Produces transparent three-point effort and elapsed-time estimates with confidence, dependencies, and calibration.
---
# TimeZ Time Estimation

1. Inspect evidence: repository condition, patterns, tests, integrations, deployment, comparable actuals, and acceptance criteria.
2. Decompose until each work item has one observable completion condition.
3. Estimate active effort in hours: optimistic O, most likely M, pessimistic P. Compute PERT = (O + 4M + P) / 6.
4. Explain confidence using evidence quality, novelty, hidden dependencies, external approvals, environment uncertainty, and ambiguity.
5. Add explicit contingency; raise it for novel integrations, unclear scope, weak tests, security-sensitive work, and external dependencies.
6. Convert effort to elapsed time only after stating team capacity, work hours, parallelism, and dependency constraints.
7. Re-estimate when scope, evidence, blockers, or velocity changes.

Never guarantee an exact finish time. Never equate LOC, tokens, or file count with effort. Separate waiting from active effort. Avoid double-counting parallel work. Do not call confidence intervals calibrated without historical residual data.

## Learning loop
Capture forecast and actual effort per task with task class, size, novelty, risk, and variance reason. With a useful sample, compute bias, mean absolute error, and MAPE where valid. Segment by task class; avoid overfitting small samples. Label estimates uncalibrated until comparable observations exist.

## Required report
O/M/P, PERT expected effort, contingency, range, elapsed-time assumptions, confidence label, key drivers, dependencies, estimate version/date, and unknowns.

## Local MCP timing
When tracking authorized work, use claim_agent_task and finish_agent_run.
Record paired wait_started/wait_ended or approval_requested/approval_resolved
events and renew leases before expiry. Before repeating comparable work,
call suggest_task_duration with the original PERT hours, project, task and
agent. Report any suggestion separately and preserve the original baseline.

## Live estimates
When TIMEZ_REPO_ROOT is configured, call analyze_repository with the planned
existing file paths. Treat complexity signals as assumptions to investigate.
Record measured milestone progress as a numeric percent in a progress event.
Call estimate_remaining_time on the run and distinguish active time from waits.
Do not guess progress or treat an exhausted estimate as completion.

## Accuracy review
Use accuracy_dashboard for monthly active-time errors. Keep GitHub workflow
time separate. For comparable work, check estimate_similar_tasks and report
the validation sample size and fallback reason alongside the PERT baseline.

## Execution planning
Review decompose_task phases before scheduling. Use agent_profile to check
sample size. When rates are supplied, refresh execution_plan after failures
or scope changes. State retry assumptions, currency and unmeasured attempts.

## Capacity and usage
Use record_token_usage only with observed counts and supplied prices.
Use execution_dashboard to check staffing and deadline risk with an explicit
UTC offset. Report token and labor charges separately. Do not launch agents
based on a proposed assignment.
