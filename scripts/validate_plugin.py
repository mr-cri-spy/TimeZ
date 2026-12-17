"""Validate TimeZ's Agent Plugins 1.0 package shape and local invariants."""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
MCP_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"


def main() -> int:
    errors: list[str] = []
    try:
        manifest = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        config = json.loads((ROOT / "mcp.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Invalid plugin JSON: {exc}", file=sys.stderr)
        return 1
    if manifest.get("$schema") != PLUGIN_SCHEMA:
        errors.append("plugin.json has an unexpected Agent Plugins schema")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", manifest.get("name", "")):
        errors.append("plugin.json name is invalid")
    if config.get("$schema") != MCP_SCHEMA or set(config) != {"$schema", "mcpServers"}:
        errors.append("mcp.json must contain only the canonical schema and mcpServers")
    servers = config.get("mcpServers")
    if not isinstance(servers, dict) or not servers:
        errors.append("mcp.json must define at least one MCP server")
    else:
        for name, server in servers.items():
            if server.get("type") != "stdio" or server.get("command") != "python":
                errors.append(f"MCP server {name} must use the tested local stdio launcher")
            if server.get("cwd") != "${PLUGIN_ROOT}":
                errors.append(f"MCP server {name} must use the plugin-root working directory")
    skills = ROOT / "skills"
    if not skills.is_dir():
        errors.append("Missing portable skills/ directory")
    else:
        for folder in skills.iterdir():
            if folder.is_dir() and (folder / "SKILL.md").is_file():
                text = (folder / "SKILL.md").read_text(encoding="utf-8")
                frontmatter = text.split("---", 2)[1] if text.startswith("---\n") else ""
                if f"name: {folder.name}" not in frontmatter:
                    errors.append(f"Invalid skill frontmatter: {folder.name}")
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("Agent Plugins package structure is valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
