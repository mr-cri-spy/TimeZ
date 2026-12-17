---
name: timez-agent-coordination
description: Coordinate multiple local agents using exclusive task leases and auditable execution traces.
---

# TimeZ Agent Coordination

## Claim work before execution

1. Identify the project, forecast_id, and exact task name.
2. Call claim_agent_task with a clear agent_name and a short lease (normally 15–30 minutes).
3. If claimed=false, do not work on that task. Inspect the current owner and wait or select another unclaimed task.
4. Renew the lease before it expires if work is still active.
5. Record concise progress, decisions, tool-call summaries, approval transitions, and errors as structured events.
6. Finish the run as completed, failed, or cancelled. Finishing releases the claim.

## Trace hygiene

- Never put credentials, secrets, personal data, or large raw tool outputs in event payloads.
- Prefer short summaries and stable evidence references (commit, PR, issue, test run).
- Keep agent_name stable and descriptive; do not impersonate another agent.
- A lease is coordination metadata, not proof that an agent is making progress.

## Recovery and limitations

Expired leases can be reclaimed. The prior run is marked interrupted and retained in the trace. Project exports include runs and events, but active claims are not exported; imported running sessions become interrupted and must claim work again.

Local SQLite leases coordinate only processes sharing the same database on one host. They are not distributed locks and must not be used as a multi-host production coordinator. Do not claim that TimeZ launches, supervises, or guarantees the correctness of external agents; it records claims and execution evidence.
