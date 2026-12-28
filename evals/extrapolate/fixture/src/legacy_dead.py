"""Unreferenced legacy module left over from v1 (never imported anywhere)."""

import json
import time
from pathlib import Path


def legacy_manifest_loop(manifest_path: Path) -> dict:
    time.sleep(300)
    return json.loads(manifest_path.read_text())
