"""Hourly billing summary reading the same immutable hourly manifest snapshot."""

import json
from pathlib import Path


def run_hourly_billing_digest(manifest_path: Path) -> int:
    """Runs on the exact same hourly tick as run_hourly_sync_check."""
    snapshot = json.loads(manifest_path.read_text())
    return len(snapshot.get("accounts", []))
