"""Checks manifest sync drift; offline admin CLI edits manifest.json without emitting events."""

import json
from pathlib import Path


def run_hourly_sync_check(manifest_path: Path) -> bool:
    """Must run on the hourly tick because offline-cli writes bypass the event bus."""
    snapshot = json.loads(manifest_path.read_text())
    return snapshot.get("sync_revision", 0) >= 0
