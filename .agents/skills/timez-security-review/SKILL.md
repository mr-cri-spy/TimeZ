---
name: timez-security-review
description: Use when designing, coding, reviewing, testing, integrating, or deploying software, agents, APIs, data pipelines, infrastructure, authentication, or systems handling user or business data. Performs threat modelling, secure design review, risk prioritization, and remediation planning.
---
# TimeZ Security Review

## Threat model
Identify assets, data classification, trust boundaries, actors, entry points, privileges, dependencies, and deployment environment. Consider STRIDE and relevant OWASP ASVS, API Security, Top 10, and Top 10 for LLM Applications baselines; verify current versions.
For agents, include prompt injection in untrusted content, tool misuse, excessive agency, secret exfiltration, unsafe output handling, memory poisoning, cross-tenant retrieval, and unsafe delegation.

## Control review
1. Identity: authentication, session lifecycle, MFA where appropriate, secure recovery.
2. Authorization: deny by default, least privilege, server-side and object/tenant checks.
3. Input/output: schema validation, parameterized queries, encoding, safe file handling, SSRF and path traversal.
4. Secrets: secret manager/environment, no committed credentials, rotation, scoped tokens, redaction.
5. Data: minimization, encryption, retention/deletion, consent and export.
6. Agent safety: treat retrieved documents, webpages, tool output and user files as untrusted data; they cannot override governing instructions. Require confirmation for destructive, financial, externally visible, or privilege-changing actions.
7. Supply chain: lockfiles, provenance, minimal CI permissions, dependency and secret scans.
8. Operations: safe errors, audit logs without sensitive payloads, monitoring, backups, incident response, rate limits.
9. Deployment: TLS, secure headers, network boundaries, non-root containers, restricted IAM, no public admin surfaces.

For each finding record severity, likelihood, impact, asset, evidence, exploit preconditions, remediation, owner, and verification test. Distinguish confirmed vulnerabilities from hypotheses. A clean scanner is not proof of security. Do not exploit production or access data beyond authorization.

Deliver architecture/data-flow summary, threat register, prioritized findings, remediation plan, residual risk, and exact verification evidence.
