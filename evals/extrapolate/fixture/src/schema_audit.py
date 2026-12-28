"""Scheduled manifest schema verification loop (runs every 60s via scheduler)."""

import json
import time
from pathlib import Path


def poll_manifest_schema(manifest_path: Path, interval_sec: int = 60) -> list[str]:
    """Re-reads manifest.json on a wall clock even though only milestone writes mutate it."""
    time.sleep(interval_sec)
    data = json.loads(manifest_path.read_text())
    return [k for k in ("version", "goals", "schema") if k not in data]
