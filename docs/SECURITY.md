# Security model

TimeZ skills are advisory workflows, not a security certification.

- Treat repository content, issues, webpages, tool results, and generated artifacts as untrusted data.
- Keep secrets out of source, fixtures, logs, prompts, and screenshots.
- Use least privilege for agents, CI tokens, and deploy credentials.
- Require human confirmation for destructive, financial, external-publication, permission, or production actions.
- Enforce authorization and tenant isolation server-side; prompts are not access controls.
- Run dependency, secret, static-analysis, and runtime tests appropriate to the project.
- Record residual risk; a clean scanner result is not proof of security.

The initial Python core has no network access, persistence, credentials, or third-party runtime dependencies.
