# Platform compatibility

The canonical artifact is a folder containing SKILL.md with YAML frontmatter (name and description) and optional scripts, references, and assets. Keep core instructions platform-neutral.

| Platform | Integration |
|---|---|
| Google Antigravity | Repository .agents/skills/ |
| OpenAI Codex | Repository .agents/skills/ |
| Claude Code | .claude/skills/; use included installer |
| Gemini CLI | Agent Skills support; verify discovery path against installed CLI version |
| ChatGPT desktop | Skills can be created/discovered in the desktop app; repository files alone do not install into an account |
| ChatGPT web / Work | Plugin distribution is distinct from a repository skill folder |

Do not claim universal automatic installation. Discovery locations, feature availability, and UI surfaces differ and change. Use official platform documentation for the installed version. The portable source is designed for import when discovery differs.
