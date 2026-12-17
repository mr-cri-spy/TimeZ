---
name: timez-quality-gates
description: Use before merging, releasing, deploying, or declaring software work complete, and when diagnosing regressions or CI failures. Creates risk-based verification plans and reports exact test, lint, type, build, dependency, and security evidence.
---
# TimeZ Quality Gates

1. Derive tests from acceptance criteria and changed behavior.
2. Inspect existing CI and follow project conventions.
3. Run targeted tests first, then the full relevant suite.
4. Run formatter, linter, type checker, build, dependency audit, secret scan, and static analysis where supported.
5. Add regression tests for every fixed defect.
6. Test failure paths, boundaries, permissions, tenant separation, and rollback where applicable.
7. Review diffs for accidental files, secrets, debug code, generated artifacts, and unrelated changes.
8. Verify deployment configuration and health checks; a successful build is not a successful deployment.
9. Report command, exit status, scope, and limitations for each check.
10. Do not merge or deploy around failing required checks. Never report unexecuted checks as passed.

Release decision: PASS when required gates and acceptance evidence pass; CONDITIONAL when only documented non-blocking gaps remain; BLOCKED for critical/high unresolved security issues, failing required tests, missing approval, or unsafe deployment.
