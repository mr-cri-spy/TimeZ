# Platform compatibility

TimeZ v0.2 has two integration surfaces:

1. Agent Plugins 1.0.0 package at the repository root: `plugin.json`, `skills/`, and `mcp.json`.
2. Repository-native skills mirror at `.agents/skills/`, plus the Claude Code installer.

| Platform | Integration status |
|---|---|
| Agent Plugins 1.0.0-compatible clients | Portable manifest, skills, and MCP configuration; actual support depends on client version and supported transports |
| OpenAI Codex | Repository-native `.agents/skills/` mirror |
| Google Antigravity | Repository-native `.agents/skills/` mirror |
| Claude Code | Existing installer copies skills to `.claude/skills/`; native plugin support is client/version-specific |
| Gemini CLI | Agent Skills support exists; discovery path and Agent Plugins support must be checked against the installed CLI version |
| ChatGPT web / Work | A GitHub repository does not automatically install a plugin into a ChatGPT account |

Do not claim universal automatic installation. Agent Plugins defines a portable package format, not a universal marketplace, permission model, sandbox, or installation UX. Clients decide which components and transports they support. Confirm compatibility against official documentation for the exact client version before describing an integration as tested.
