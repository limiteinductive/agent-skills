#!/usr/bin/env python3
"""Keep a resumable lesson and its rubric cards together under one revision."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import unicodedata
import uuid
import ladder
import rubrics

from study import default_home, fmt_ts, nonnegative, normalize_text, parse_ts, store_lock, utc_now

SHORT_LIMIT = 120
NOTE_LIMIT = 240
SAVE_LIMITS = {
    "skill": SHORT_LIMIT, "next_exercise": SHORT_LIMIT,
    "goal": NOTE_LIMIT, "check": NOTE_LIMIT, "gap": NOTE_LIMIT, "topic": NOTE_LIMIT,
}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def parse_args(argv):
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--json", action="store_true", help="JSON is always enabled")
    commands = parser.add_subparsers(dest="op", required=True)
    commands.add_parser("score", allow_abbrev=False, help="Show current 4+ and 5 counts across all lessons")
    listing = commands.add_parser("list", allow_abbrev=False, help="List saved lesson topics, newest first")
    listing.add_argument("--limit", type=nonnegative, default=20, help="Maximum names (default 20)")
    listing.add_argument("--offset", type=nonnegative, default=0, help="Continue from next_offset")
    for op in ("lookup", "save", "delete"):
        command = commands.add_parser(op, allow_abbrev=False)
        command.add_argument("--topic", required=True)
        if op != "delete":
            command.add_argument("--focus", help="Mark the next skill on the displayed map only")
        if op == "save":
            command.add_argument("--scopes", default="{}", help="JSON mapping skills to bounded criteria, frozen at 4")
            command.add_argument("--links", default="{}", help="JSON mapping skills to related skills on this map")
            command.add_argument("--attempt", help="Skill with fresh assessed evidence in checks")
            command.add_argument("--invitations", choices=("on", "off"),
                                 help="Change this topic's recall invitations")
            command.add_argument("--snapshot", required=True, help=(
                'Full JSON snapshot, e.g. {"skills":{"trace":2},"next_exercise":"predict",'
                '"gaps":[]}. Character limits per field: ' +
                ", ".join(f"{field} {limit}" for field, limit in SAVE_LIMITS.items())
            ))
        if op != "lookup":
            command.add_argument("--revision", required=op == "delete",
                                 help="Last lookup revision. Omit only when creating.")
    return parser.parse_args(argv)


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def label(value, field, limit=None):
    if limit is None:
        limit = SAVE_LIMITS.get(field, SHORT_LIMIT)
    if not isinstance(value, str) or not 0 < len(value) <= limit or not normalize_text(value):
        raise ValueError(f"{field} must be nonblank text up to {limit} characters")
    value.encode("utf-8")
    return normalize_text(value)


def validate(snapshot):
    if not isinstance(snapshot, dict) or set(snapshot) - {"current", "goal", "checks", "phase"} != {"skills", "next_exercise", "gaps"}:
        raise ValueError("Expected skills, next_exercise, gaps and optional current, goal and checks")
    if snapshot.get("phase", "practice") not in ("diagnostic", "practice", "drill", "assessment", "paused", "complete"):
        raise ValueError("Unknown lesson phase")
    skills = snapshot["skills"]
    if not isinstance(skills, dict) or not 1 <= len(skills) <= 32:
        raise ValueError("skills must map 1 to 32 names to levels")
    if any(level is not None and (type(level) is not int or not 0 <= level <= 5) for level in skills.values()):
        raise ValueError("Skill levels must be integers from 0 to 5 or null for unchecked")
    if "current" in snapshot and (not isinstance(snapshot["current"], str) or snapshot["current"] not in skills):
        raise ValueError("current must name a skill")
    names = {label(name, "skill") for name in skills}
    if len(names) != len(skills):
        raise ValueError("Duplicate skill name")
    label(snapshot["next_exercise"], "next_exercise")
    if "goal" in snapshot:
        label(snapshot["goal"], "goal")
    # A compact note about the most recent check can carry evidence to another chat.
    if "checks" in snapshot:
        checks = snapshot["checks"]
        if not isinstance(checks, dict) or checks.keys() - skills.keys():
            raise ValueError("checks must map known skills to brief evidence")
        for name, check in checks.items():
            if skills[name] is None:
                raise ValueError("An unchecked skill cannot have evidence")
            label(check, "check")
    gaps = snapshot["gaps"]
    if not isinstance(gaps, list) or len(gaps) > 12:
        raise ValueError("gaps must be a list of at most 12 strings")
    if len({label(item, "gap") for item in gaps}) != len(gaps):
        raise ValueError("Duplicate gap")


def columns(text):
    return sum(0 if unicodedata.combining(ch) else
               2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def display_text(value):
    return " ".join("".join(ch if ch.isprintable() else " " for ch in value).split())


def skill_map(lesson, focus=None, previous=None):
    """Use the actual levels for every bar, including declines and muted promotions."""
    skills = lesson["skills"]
    if focus is not None and focus not in skills:
        raise ValueError("focus must name a skill")
    if lesson["next_exercise"] == "Complete":
        focus = None
    independent = sum(level is not None and level >= 4 for level in skills.values())
    progress = f"{independent} of {len(skills)} independent"
    title = f"{display_text(lesson['topic'])} · {progress}"
    lines = [title if columns(title) <= 36 else progress]
    labels = [display_text(skill) for skill in skills]
    width = min(18, max(map(columns, labels)))
    for (name, level), short in zip(skills.items(), labels):
        prefix = "→ " if name == focus else "  "
        if columns(short) > width:
            while columns(short) > width - 1:
                short = short[:-1]
            short = short.rstrip() + "…"
        if level is None:
            meter = "····· unchecked"
        else:
            old = (previous or {}).get(normalize_text(name))
            change = f"{old}→" if old is not None and old != level else ""
            meter = "█" * level + "░" * (5 - level) + f" {change}{level}/5"
        lines.append(prefix + short + " " * (width - columns(short) + 1) + meter)
    return "\n".join(lines)


def read_lesson(path: Path, key: str):
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    try:
        data = json.loads(raw, object_pairs_hook=unique_object)
        if not isinstance(data, dict) or label(data.get("topic"), "topic") != key:
            raise ValueError
        if not isinstance(data.get("revision"), str) or not re.fullmatch("[0-9a-f]{32}", data["revision"]):
            raise ValueError
        validate({k: v for k, v in data.items() if k not in ("topic", "revision", "peaks", "invitations", "updated_at", "rubrics")})
        if "updated_at" in data:
            label(data["updated_at"], "updated_at")
            parse_ts(data["updated_at"])
        if data.get("invitations") not in ("on", "off") or not isinstance(data.get("peaks"), dict):
            raise ValueError
        for name, peak in data["peaks"].items():
            if label(name, "skill", 512) != name or type(peak) is not int or not 0 <= peak <= 5:
                raise ValueError
        if "rubrics" not in data:
            data["rubrics"] = rubrics.initial(data, legacy=True)
        rubrics.validate(data)
        return data
    except (ValueError, RecursionError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise OSError("Invalid stored lesson. No changes made.") from exc


def replace_lesson(path: Path, data: dict):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temp = Path(file.name)
        try:
            file.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode())
            file.flush()
            os.fsync(file.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


class Conflict(Exception):
    pass


def list_topics():
    folder = default_home() / "lessons"
    entries = []
    for path in folder.glob("*.json"):
        try:
            entry = json.loads(path.read_bytes())
            topic = entry["topic"]
            key = label(topic, "topic")
            if path.stem != hashlib.sha256(key.encode()).hexdigest():
                raise ValueError
            modified = path.stat().st_mtime_ns
            saved = entry.get("updated_at")
            if saved is not None:
                label(saved, "updated_at")
                entries.append((parse_ts(saved).timestamp(), modified, topic))
            else:
                entries.append((modified / 1e9, modified, topic))
        except FileNotFoundError:
            continue
        except (ValueError, TypeError, KeyError, RecursionError) as exc:
            raise OSError("Invalid stored lesson. No changes made.") from exc
    return [topic for _, _, topic in sorted(entries, reverse=True)]


def run(args):
    key = label(args.topic, "topic")
    folder = default_home() / "lessons"
    path = folder / (hashlib.sha256(key.encode()).hexdigest() + ".json")
    if args.op == "lookup":
        return read_lesson(path, key)

    if args.op == "save":
        snapshot = json.loads(args.snapshot, object_pairs_hook=unique_object)
        validate(snapshot)
    if args.revision is not None and not re.fullmatch("[0-9a-f]{32}", args.revision):
        raise ValueError("Expected the revision from lookup")

    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = folder / "lessons.lock"
    if not lock.exists():
        lock.touch(mode=0o600, exist_ok=True)
    with store_lock(lock):
        current = read_lesson(path, key)
        if args.revision != (current["revision"] if current else None):
            raise Conflict("Lesson revision mismatch. Look up the topic again.")
        if args.op == "delete":
            path.unlink()
            return None
        now = utc_now()
        data = {"topic": args.topic.strip(), "revision": uuid.uuid4().hex,
                "updated_at": fmt_ts(now), **snapshot}
        if "phase" not in data and current and "phase" in current:
            data["phase"] = current["phase"]
        if data["next_exercise"] == "Complete" and "phase" in data:
            data["phase"] = "complete"
        elif data.get("phase") == "complete":
            data["phase"] = "practice"
        data["invitations"] = args.invitations or (current or {}).get("invitations", "on")
        peaks = data["peaks"] = dict((current or {}).get("peaks", {}))
        previous = {normalize_text(k): v for k, v in current["skills"].items()} if current else {}
        ups = []
        for skill, level in data["skills"].items():
            if level is None:
                continue
            name = normalize_text(skill)
            old = previous.get(name)
            if (old is not None and level > max(old, peaks.get(name, old))
                    and data["invitations"] == "on"):
                ups.append({"skill": skill, "from": old, "to": level})
            peaks[name] = max(level, peaks.get(name, level))
        rubrics.sync(data, current, json.loads(args.scopes, object_pairs_hook=unique_object),
                     json.loads(args.links, object_pairs_hook=unique_object), args.attempt, now)
        rendered = skill_map(data, args.focus, previous)
        replace_lesson(path, data)
        return data, ups, rendered, ladder.feedback(data, current, args.attempt)


def main(argv=None):
    try:
        args = parse_args(argv)
        result = {"ok": True, "op": args.op}
        if args.op == "score":
            result["score"] = ladder.score()
        elif args.op == "list":
            topics = list_topics()
            end = args.offset + args.limit
            result.update(topics=topics[args.offset:end], total=len(topics),
                          next_offset=end if args.limit and end < len(topics) else None)
        elif args.op == "save":
            result["lesson"], result["level_ups"], result["map"], feedback = run(args)
            result.update(feedback)
        else:
            result["lesson"] = run(args)
            if args.op == "lookup":
                result["max_chars"] = SAVE_LIMITS
            if result["lesson"]:
                result["map"] = skill_map(result["lesson"], args.focus)
                result.update(ladder.feedback(result["lesson"], resume=True))
        if result.get("lesson"):
            result["skill_review"] = rubrics.summary(result["lesson"], utc_now())
            del result["lesson"]["rubrics"]
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except Conflict as exc:
        code, message, status = "REVISION_CONFLICT", str(exc), 3
    except (ValueError, RecursionError) as exc:
        code, message, status = "INVALID_INPUT", str(exc), 2
    except OSError as exc:
        code, message, status = "STORAGE_ERROR", str(exc), 4
    print(json.dumps({"ok": False, "error": {"code": code, "message": message}}))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
