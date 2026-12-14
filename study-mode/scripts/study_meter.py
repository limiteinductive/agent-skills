#!/usr/bin/env python3
"""Optional passive 1-line time-meter hook for turn-based LLM study sessions.

Usage:
  UserPromptSubmit / PreInvocation:
    python3 <SKILL_DIR>/scripts/study_meter.py [--session-key <id>]
  Optional Stop / PostInvocation (records assistant completion so dt_reply excludes LLM generation time):
    python3 <SKILL_DIR>/scripts/study_meter.py --mark-assistant [--session-key <id>]

Emits one ~15-token line on prompt submit. Never blocks, never modifies study memory,
and degrades silently on corrupt or unwritable state files.
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SESSION_BREAK_SECS = 1800  # 30 minutes idle starts a fresh session counter.


def meter_path() -> Path:
    if env := os.environ.get("STUDY_MODE_HOME"):
        base = Path(env).expanduser()
    else:
        codex = os.environ.get("CODEX_HOME")
        base = (Path(codex).expanduser() if codex else Path.home() / ".codex") / "study-mode"
    return base / "meter.json"


def fmt_dur(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m{seconds % 60:02d}s"
    hours = seconds // 3600
    if hours < 48:
        return f"{hours}h{(seconds % 3600) // 60:02d}m"
    return f"{hours // 24}d"


def _atomic_write(path: Path, payload: dict[str, dict[str, int]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".meter.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass


def main() -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--session-key", default="default")
    parser.add_argument("--mark-assistant", action="store_true")
    args, _ = parser.parse_known_args()

    now = datetime.now(timezone.utc)
    now_ts = int(now.timestamp())
    path = meter_path()

    data: dict[str, dict[str, int]] = {}
    try:
        if path.exists():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
    except Exception:
        data = {}

    raw_prev = data.get(args.session_key)
    prev = raw_prev if isinstance(raw_prev, dict) else {}

    if args.mark_assistant:
        updated = dict(prev)
        updated["assistant_ts"] = now_ts
        data[args.session_key] = updated
        try:
            _atomic_write(path, data)
        except Exception:
            pass
        return 0

    last_ts = prev.get("last_ts")
    assistant_ts = prev.get("assistant_ts")
    session_start = prev.get("session_start")
    if not isinstance(session_start, int):
        session_start = now_ts

    parts = [f"now={now.strftime('%Y-%m-%dT%H:%MZ')}"]
    if isinstance(last_ts, int) and now_ts >= last_ts:
        dt_turn = now_ts - last_ts
        if dt_turn > SESSION_BREAK_SECS:
            parts.append(f"gap_since_prev_session={fmt_dur(dt_turn)}")
            session_start = now_ts
        else:
            if isinstance(assistant_ts, int) and last_ts <= assistant_ts <= now_ts:
                parts.append(f"dt_reply={fmt_dur(now_ts - assistant_ts)}")
            else:
                parts.append(f"dt_turn={fmt_dur(dt_turn)}")
            parts.append(f"session={fmt_dur(max(0, now_ts - session_start))}")
    else:
        parts.append("session=0s")

    data[args.session_key] = {"last_ts": now_ts, "session_start": session_start}
    try:
        _atomic_write(path, data)
    except Exception:
        pass

    print(f"[study-meter] {' | '.join(parts)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
