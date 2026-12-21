#!/usr/bin/env python3
"""Optional, read-only UserPromptSubmit hook for one explicitly marked Study Mode session."""

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys


LESSON = Path(__file__).resolve().with_name("lesson.py")
EVENT = "UserPromptSubmit"


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Ambiguous JSON")
    return obj


def timestamp(value):
    if not isinstance(value, str) or "T" not in value:
        raise ValueError("Expected an ISO timestamp")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Missing UTC offset")
    return dt


def duration(delta):
    minutes, seconds = divmod(int(delta.total_seconds()), 60)
    return f"{minutes}m {seconds:02d}s"


def lookup(home, topic, tool=LESSON):
    raw = subprocess.check_output(
        [sys.executable, "-B", "-E", "-S", str(tool), "lookup", f"--topic={topic}"],
        env=dict(os.environ, STUDY_MODE_HOME=str(home)), timeout=1,
        stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return json.loads(raw, object_pairs_hook=unique_object)


def context(event, home, now):
    if not home.is_absolute() or event["hook_event_name"] != EVENT:
        return
    session = event["session_id"]
    if not isinstance(session, str) or not session.strip():
        return
    path = home / "active-session.json"
    if not path.is_file():
        return
    marker = json.loads(path.read_bytes(), object_pairs_hook=unique_object)
    if marker["active"] is not True or marker["session_id"] != session:
        return
    start = timestamp(marker["started_at"])
    if not start <= now < timestamp(marker["expires_at"]):
        return
    parts = [f"Study Mode. Wall time elapsed {duration(now - start)}, including breaks."]
    if marker.get("deadline_at") is not None:
        deadline = timestamp(marker["deadline_at"])
        if deadline < start:
            return
        if deadline > now:
            parts.append(f"{duration(deadline - now)} remaining until the learner's deadline.")
        else:
            parts.append("Learner's deadline reached, 0m 00s remaining.")

    topic = marker["topic"]
    if not isinstance(topic, str) or not topic.strip() or len(topic) > 240:
        return
    data = lookup(home, topic)
    if data["ok"] is not True or not isinstance(data["lesson"], dict):
        return
    lesson, review = data["lesson"], data["skill_review"]
    phase = lesson.get("phase", "practice")
    if phase not in ("diagnostic", "practice", "drill", "assessment"):
        return
    if lesson.get("next_exercise") == "Complete":
        return
    skills, current = lesson["skills"], lesson["current"]
    if not isinstance(skills, dict) or not 1 <= len(skills) <= 32 or current not in skills:
        return
    level = skills[current]
    if level is not None and (type(level) is not int or not 0 <= level <= 5):
        return
    names = list(skills)
    index = names.index(current)
    rating = "unchecked" if level is None else f"level {level}/5"
    parts.append(f"Phase {phase}. Skill {index + 1} of {len(skills)}, {rating}.")
    if review["last_attempt_at"] is not None:
        attempt = timestamp(review["last_attempt_at"])
        if attempt > now:
            return
        parts.append(f"Last assessed attempt {duration(now - attempt)} ago.")
    due = review["due"]
    if not isinstance(due, list) or any(name not in skills for name in due):
        return
    if review.get("cards"):
        status = lookup(home, topic, LESSON.with_name("study.py"))
        if status.get("incomplete") or status.get("state") not in ("active", "focus"):
            return
    count = len(set(due).intersection(names[:index]))
    noun = "skill" if count == 1 else "skills"
    parts.append(f"{count} earlier {noun} due for a check.")
    if review.get("cards"):
        extra = len(set(due)) - count
        if extra:
            parts.append(f"{extra} more due elsewhere on this map.")
        focused = review["cards"][current]
        last = focused.get("last_attempt_at")
        if last and last != review["last_attempt_at"]:
            gap = now - timestamp(last)
            if gap.total_seconds() < 0:
                return
            parts.append(f"Current skill last attempted {duration(gap)} ago.")
        if any(c.get("practice") for c in review["cards"].values()):
            parts.append("A review left a practice step. Check the lesson before switching tasks.")
        elif any(c.get("pending") for c in review["cards"].values()):
            parts.append("A review is pending. Check the saved question before grading.")
        elif any(level is not None and level < 5 for level in list(skills.values())[:index]):
            parts.append("At the next transition consider rechecking earlier work below 5.")
    return " ".join(parts)


def mark(argv):
    """Marker changes are explicit CLI operations, separate from the passive hook."""
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--start", metavar="TOPIC")
    action.add_argument("--stop", action="store_true")
    parser.add_argument("--minutes", type=int)
    args = parser.parse_args(argv)
    session = os.environ.get("CODEX_THREAD_ID")
    home = Path(os.environ.get("STUDY_MODE_HOME", ""))
    if not home.is_absolute() or not session or not session.strip():
        parser.error("Supply an absolute STUDY_MODE_HOME and a verified CODEX_THREAD_ID.")
    if args.minutes is not None and not 1 <= args.minutes <= 1440:
        parser.error("Use a time budget from 1 to 1440 minutes.")
    from lesson import replace_lesson, store_lock
    path = home / "active-session.json"
    now = datetime.now(timezone.utc)
    with store_lock(path):
        if path.exists():
            marker = json.loads(path.read_bytes(), object_pairs_hook=unique_object)
            if marker["session_id"] != session and (args.stop or timestamp(marker["expires_at"]) > now):
                parser.error("Another session owns this reminder.")
        if args.stop:
            path.unlink(missing_ok=True)
            return
        saved = lookup(home, args.start)["lesson"]
        if not saved or not saved.get("current") or saved.get("phase") in ("paused", "complete"):
            parser.error("Choose a saved active lesson first.")
        deadline = now + timedelta(minutes=args.minutes) if args.minutes else None
        expires = (deadline + timedelta(minutes=15)) if deadline else now + timedelta(hours=2)
        marker = dict(active=True, session_id=session, topic=saved["topic"], started_at=now.isoformat(),
                      expires_at=expires.isoformat(), deadline_at=deadline.isoformat() if deadline else None)
        replace_lesson(path, marker)


def main():
    try:
        home = Path(os.environ["STUDY_MODE_HOME"])
        event = json.load(sys.stdin, object_pairs_hook=unique_object)
        message = context(event, home, datetime.now(timezone.utc))
        if message:
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": EVENT, "additionalContext": message,
            }}))
    except (KeyError, OSError, TypeError, ValueError, OverflowError, RecursionError, subprocess.SubprocessError):
        # Missing or malformed inputs and lookup failures leave the turn alone.
        return


if __name__ == "__main__":
    if len(sys.argv) > 1:
        mark(sys.argv[1:])
    else:
        main()
