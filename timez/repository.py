"""Bounded, opt-in repository inventory. Never open or execute project files."""
import os
from collections import Counter
from pathlib import Path

IGNORE = {"node_modules", "venv", "dist", "build", "vendor", "target", "__pycache__"}
LANGUAGES = {
    ".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript", ".ts": "TypeScript",
    ".tsx": "TypeScript", ".rs": "Rust", ".go": "Go", ".java": "Java", ".rb": "Ruby",
    ".cs": "C#", ".cpp": "C++", ".c": "C", ".sql": "SQL", ".kt": "Kotlin",
}
MANIFESTS = {"pyproject.toml", "requirements.txt", "package.json", "Cargo.toml", "go.mod",
             "pom.xml", "Gemfile", "Dockerfile"}


def inventory(scope: list[str] | None = None, limit: int = 20000) -> dict:
    root = os.environ.get("TIMEZ_REPO_ROOT")
    if not root or not Path(root).is_absolute() or not Path(root).is_dir():
        raise ValueError("Set TIMEZ_REPO_ROOT to an absolute project directory")
    if scope is not None:
        if not 1 <= len(scope) <= 500:
            raise ValueError("Provide 1 to 500 relative file names")
        for name in scope:
            if (not name or len(name) > 512 or "\\" in name or ":" in name
                    or any(not part or part.startswith(".") for part in name.split("/"))):
                raise ValueError("Use relative project paths without hidden or parent segments")
    requested = set(scope or [])
    languages = Counter()
    manifests = set()
    changes = set()
    areas = set()
    signals = set()
    tests = visited = matched = 0
    pending = [Path(root)]
    partial = False
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    visited += 1
                    if visited > limit:
                        pending.clear()
                        partial = True
                        break
                    if entry.name.startswith(".") or entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name not in IGNORE:
                            pending.append(Path(entry.path))
                        continue
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    path = Path(entry.path).relative_to(root)
                    lang = LANGUAGES.get(path.suffix.lower())
                    if entry.name in MANIFESTS:
                        manifests.add(entry.name)
                    if lang:
                        languages[lang] += 1
                        stem = path.stem.lower()
                        tests += int(bool({"test", "tests", "__tests__"} & set(path.parts))
                                     or stem.startswith("test_")
                                     or stem.endswith(("_test", ".test", ".spec")))
                    if path.as_posix() in requested:
                        matched += 1
                        areas.add(path.parts[0] if len(path.parts) > 1 else ".")
                        if lang:
                            changes.add(lang)
                        if entry.name in MANIFESTS:
                            signals.add("build_or_dependency_change")
                        if "migrations" in path.parts or lang == "SQL":
                            signals.add("database_change")
        except OSError:
            partial = True
    if len(areas) > 1:
        signals.add("multiple_top_level_areas")
    if len(changes) > 1:
        signals.add("multiple_languages")
    if len(requested) >= 8:
        signals.add("broad_change")
    if matched and not tests:
        signals.add("no_tests_detected")
    complete = not partial and matched == len(requested)
    level = "high" if len(signals) >= 2 else "medium" if signals else "low"
    return dict(source_files=sum(languages.values()), languages=dict(languages),
                test_files=tests, manifests=sorted(manifests), partial=partial,
                matched_files=matched, unmatched_files=len(requested) - matched,
                complexity=level if complete and requested else "unknown",
                signals=sorted(signals), basis="Filename heuristics only, no time multiplier")
