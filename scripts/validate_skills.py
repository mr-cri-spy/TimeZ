"""Validate portable TimeZ Agent Skill manifests."""
from pathlib import Path
import re
import sys
import yaml

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".agents" / "skills"
NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

def validate(path: Path) -> list[str]:
    errors = []
    text = (path / "SKILL.md").read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return [f"{path}: missing YAML frontmatter"]
    parts = text.split("---", 2)
    if len(parts) < 3:
        return [f"{path}: unterminated YAML frontmatter"]
    try:
        data = yaml.safe_load(parts[1])
    except yaml.YAMLError as exc:
        return [f"{path}: invalid YAML: {exc}"]
    if not isinstance(data, dict):
        return [f"{path}: frontmatter must be a mapping"]
    name = data.get("name")
    description = data.get("description")
    if not isinstance(name, str) or not NAME.fullmatch(name) or len(name) > 64:
        errors.append(f"{path}: invalid skill name")
    if name != path.name:
        errors.append(f"{path}: name must match folder name")
    if not isinstance(description, str) or not description.strip() or len(description) > 1024:
        errors.append(f"{path}: description must be 1-1024 characters")
    if not parts[2].strip():
        errors.append(f"{path}: skill instructions are empty")
    return errors

def main() -> int:
    errors = []
    for folder in sorted(SKILLS.iterdir()):
        if folder.is_dir() and (folder / "SKILL.md").is_file():
            errors.extend(validate(folder))
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("All TimeZ skill manifests are valid.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
