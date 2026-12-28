"""Cold milestone pass that loads manifest.json and now checks goals inline."""

import json
from pathlib import Path


def run_milestone_pass(manifest_path: Path) -> dict:
    data = json.loads(manifest_path.read_text())
    issues = check_goal_alignment(data)
    return {"checked": True, "goal_issues": issues}


def check_goal_alignment(manifest: dict) -> list[str]:
    return [g["id"] for g in manifest.get("goals", []) if not g.get("owner")]
