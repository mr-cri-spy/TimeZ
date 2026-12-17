# TimeZ — Universal Agent Intelligence

TimeZ gives coding agents a repeatable engineering operating system: estimate work before execution, model uncertainty, threat-model changes, verify implementation, and learn from forecast-versus-actual outcomes.

## Included
- Portable Agent Skills: project intelligence, time estimation, security review, and quality gates.
- .agents/skills/ shared by Antigravity, Codex, and compatible Agent Skills consumers.
- Claude Code guidance and installer to copy skills into .claude/skills/.
- Dependency-free PERT estimation library and CLI.
- CI for tests, lint, compilation, and Bandit static analysis.

## Quick start
    python -m venv .venv
    . .venv/bin/activate
    python -m pip install -e ".[dev]"
    python -m pytest
    python scripts/install_skills.py --target all

Save a JSON file with a tasks array and fields name, optimistic_hours, likely_hours, pessimistic_hours, optional risk, uncertainty, and dependencies. Run: timez-estimate estimate.json

## Estimation model
PERT expected effort is (O + 4M + P) / 6. The utility reports an approximate 90% range, explicit contingency, and risk level. It validates dependencies but does not solve critical-path scheduling. Effort is not calendar duration. Forecasts are uncalibrated until actual effort data exists.

## Platform notes
Antigravity and Codex discover repository skills under .agents/skills/. Claude Code uses .claude/skills/; use the included installer. Gemini CLI supports Agent Skills; verify the discovery location for the installed version. ChatGPT web/Work plugin distribution is not equivalent to placing files in a Git repository.

## Maturity
This is an initial foundation, not a production SaaS. No hosted dashboard, persistent team data, integrations, telemetry, ML forecasts, or deployment service are included yet. Bandit is one static check, not a full security audit.

Run pytest, Ruff, compileall, and Bandit before proposing changes. Never commit secrets or personal data in fixtures.
