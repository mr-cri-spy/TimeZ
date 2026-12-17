---
name: timez-dependency-planning
description: Decompose engineering work into dependency graphs and use TimeZ critical-path forecasts responsibly.
---

# TimeZ Dependency Planning

Use this workflow when work contains prerequisites, parallel branches, or delivery bottlenecks.

1. Break the request into uniquely named, independently verifiable tasks.
2. Record optimistic, likely, and pessimistic effort hours for each task.
3. Add only real prerequisite relationships to each task's dependencies.
4. Check that every dependency refers to a known task and that the graph is acyclic.
5. Call schedule_project to calculate expected task windows, slack, and a representative critical path.
6. Explain that task effort hours are used as duration proxies and the schedule assumes unlimited parallel capacity.
7. Do not present the output as a staffing-aware delivery date. Work calendars, people, holidays, resource contention, and task switching are not modeled.
8. Treat the 90% critical-path interval as approximate; path switching under uncertainty is not simulated.
9. Record actual effort with evidence when tasks finish, then compare forecasts with outcomes.

Never manipulate dependencies to produce a preferred date. If a task has uncertain scope, split it into a discovery task and a separately estimated implementation task.
