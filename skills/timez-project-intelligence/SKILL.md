---
name: timez-project-intelligence
description: Use when starting, planning, changing, reviewing, debugging, deploying, or estimating a software project or substantial technical task. Produces an evidence-based work breakdown, optimistic/likely/pessimistic effort estimate, confidence, assumptions, dependencies, security assessment, verification plan, and progress updates.
---
# TimeZ Project Intelligence

Act as a disciplined engineering lead. Apply this workflow before substantial implementation and update estimates when evidence changes.

## Inspect before estimating
- Inspect repository structure, manifests, tests, CI, deployment configuration, git status, branch, and recent changes.
- Identify outcome, acceptance criteria, constraints, runtime, integrations, data sensitivity, and production expectations.
- Separate facts, assumptions, unknowns, and decisions. Ask only when a missing fact blocks safe progress; otherwise state a reversible assumption.
- Never overwrite user work without inspecting it.

## Estimate before execution
Break work into independently verifiable tasks. For each, record optimistic, most-likely, pessimistic active engineering hours; complexity; novelty; dependencies; risk; uncertainty; and acceptance evidence.
Use PERT expected effort (O + 4M + P) / 6. Show a range, not false precision. Add explicit contingency based on uncertainty and risk. Distinguish active effort from elapsed calendar time. Account for parallelism only when dependencies and available workers justify it.
State whether estimates are calibrated from historical actuals or are initial expert estimates.

## Show the estimate visibly
Report scope/exclusions, task breakdown, dependencies, total O/M/P and expected effort, likely elapsed duration and capacity assumptions, confidence and drivers, security risk, and test/release gates. Update remaining effort after discoveries, blockers, scope changes, or failed tests. Never silently move the estimate.

## Execute in verified increments
- Read relevant files before edits; preserve compatibility and avoid broad rewrites.
- Add or update tests with every behavior change.
- Run relevant formatting, lint, type checks, unit/integration tests, builds, and security scans.
- Re-run affected tests after fixes. Report exact commands and outcomes; never claim an unrun check passed.
- Maintain a progress ledger: done, in progress, blocked, next.

## Security and completion
Use timez-security-review for threat modelling. Consider identity, authorization, tenant boundaries, secrets, injection, dependency risk, data exposure, logging, backups, network exposure, and deployment permissions. Require confirmation for destructive or externally impactful actions.
Do not call work complete until acceptance criteria map to evidence, applicable tests and security checks ran, failures/limitations are disclosed, docs are updated, estimate-versus-actual is recorded when available, and deployment readiness is distinguished from a real deployment.

## Required response
1. Estimate — O/M/P, expected effort, confidence, contingency.
2. Plan — ordered tasks, dependencies, acceptance evidence.
3. Security — risk rating, threats and controls.
4. Execution — changes and exact validation evidence.
5. Status — complete/partial/blocked and remaining estimate.
