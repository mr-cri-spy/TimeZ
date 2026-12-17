#!/usr/bin/env python3
"""Copy portable TimeZ skills into supported agent discovery directories."""
import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / ".agents" / "skills"
TARGETS = {
    "claude": Path(".claude/skills"),
    "codex": Path(".agents/skills"),
    "antigravity": Path(".agents/skills"),
    "gemini": Path(".agents/skills"),
}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", choices=[*TARGETS, "all"], default="all")
    parser.add_argument("--dest", type=Path, default=ROOT)
    args = parser.parse_args()
    names = list(TARGETS) if args.target == "all" else [args.target]
    for name in names:
        destination = args.dest / TARGETS[name]
        destination.mkdir(parents=True, exist_ok=True)
        for skill in sorted(SOURCE.iterdir()):
            if not skill.is_dir() or not (skill / "SKILL.md").is_file():
                continue
            target = destination / skill.name
            if target.resolve() == skill.resolve():
                continue
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(skill, target)
            print(f"Installed {skill.name} -> {target}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
