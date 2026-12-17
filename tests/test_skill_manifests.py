from pathlib import Path
from scripts.validate_skills import SKILLS, validate

def test_all_skill_manifests_are_valid():
    folders = [p for p in SKILLS.iterdir() if p.is_dir() and (p / "SKILL.md").is_file()]
    assert len(folders) >= 4
    assert all(not validate(folder) for folder in folders)
