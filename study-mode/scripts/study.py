#!/usr/bin/env python3
"""Zero-dependency Study Mode CLI with append-only events.jsonl and FSRS-7 scheduling."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import os
import re
import shlex
import sqlite3
import sys
import tempfile
import unicodedata
import uuid
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

if __name__ == "__main__":
    # The lesson and its cards share this CLI's clock, exceptions and scheduler.
    sys.modules["study"] = sys.modules[__name__]

# Official FSRS-7 default population weights (34 parameters, open-spaced-repetition/fsrs-rs).
FSRS7_W: tuple[float, ...] = (
    0.1104, 2.2395, 3.9221, 11.7841, 6.1686, 0.6457, 3.6807, 1.9795, 0.0, 1.3826,
    0.7024, 0.5999, 0.8146, 0.6398, 1.0, 1.3207, 0.6707, 3.8668, 0.4416, 0.0934,
    1.8631, 0.6162, 1.0869, 0.1567, 0.0801, 0.2421, 0.9464, 0.1433, 0.7145, 0.0,
    0.5667, 0.3734, 0.5333, 0.3048,
)
ALGORITHM_VERSION = "fsrs-7-v2"
DEFAULT_RETENTION = 0.90
S_MIN = 0.0001
S_MAX = 36500.0
D_MIN = 1.0
D_MAX = 10.0
BISECTION_ITERS = 50

GRADES = {"again": 1, "hard": 2, "good": 3, "easy": 4}
GRADE_NAMES = {v: k for k, v in GRADES.items()}
DEPTHS = ("recognition", "recall", "explanation", "application", "transfer")
HIGH_DEPTHS = {"application", "transfer"}
TOPIC_STATES = ("focus", "active", "paused", "archived")
TOPIC_STATE_ORDER = {s: i for i, s in enumerate(TOPIC_STATES)}
BANDS = ("untested", "fragile", "working", "solid", "mastered")


class CliError(Exception):
    def __init__(self, code: str, message: str, exit_code: int = 2, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code
        self.extra = extra


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def monotonic_now(existing_events: list[dict[str, Any]]) -> datetime:
    now = utc_now()
    if not existing_events:
        return now
    latest = max(parse_ts(e.get("ts")) for e in existing_events)
    return now if now >= latest else latest


def fmt_ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_ts(raw: str | None) -> datetime:
    if not raw:
        return utc_now()
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def default_home() -> Path:
    if env := os.environ.get("STUDY_MODE_HOME"):
        return Path(env).expanduser()
    if xdg := os.environ.get("XDG_DATA_HOME"):
        return Path(xdg).expanduser() / "study-mode"
    return Path.home() / ".study-mode"


def default_store_path() -> Path:
    return default_home() / "events.jsonl"


def normalize_text(text: str) -> str:
    s = unicodedata.normalize("NFKC", text).casefold().strip()
    return re.sub(r"\s+", " ", s)


def slugify(text: str) -> str:
    s = unicodedata.normalize("NFKC", text).casefold().strip()
    s = s.replace("c++", "c-plus-plus").replace("c#", "c-sharp").replace("f#", "f-sharp")
    s = s.replace("++", "-plus-plus").replace("#", "-sharp").replace("+", "-plus")
    out: list[str] = []
    prev_dash = False
    for ch in s:
        if ch.isalnum():
            out.append(ch)
            prev_dash = False
        elif not prev_dash and out:
            out.append("-")
            prev_dash = True
    slug = "".join(out).strip("-")
    if not slug:
        slug = "x-" + hashlib.sha1(s.encode("utf-8")).hexdigest()[:8]
    return slug[:64].strip("-")


def make_slug(topic: str, title: str) -> str:
    return f"{slugify(topic)}/{slugify(title)}"


def tokenize(text: str) -> set[str]:
    return {t for t in re.split(r"[^\w+#]+", normalize_text(text)) if len(t) >= 2}


def topic_tokens(text: str) -> set[str]:
    return {t for t in re.split(r"[^\w+#]+", normalize_text(text)) if t}


def clean_display_topic(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip())


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


# --- Exact Upstream FSRS-7 DSR Math (open-spaced-repetition/fsrs-rs model_v7.rs) ---

def fsrs7_init_s(grade: int) -> float:
    return clamp(FSRS7_W[int(clamp(grade, 1, 4)) - 1], S_MIN, S_MAX)


def _fsrs7_init_d_raw(grade: int) -> float:
    g = int(clamp(grade, 1, 4))
    return FSRS7_W[4] - math.exp(FSRS7_W[5] * (g - 1)) + 1.0


def fsrs7_init_d(grade: int) -> float:
    return clamp(_fsrs7_init_d_raw(grade), D_MIN, D_MAX)


def _fsrs7_fast_curve(t: float, s_fast: float) -> tuple[float, float]:
    decay = -clamp(FSRS7_W[23] * (s_fast ** (FSRS7_W[33] - 0.3)), 0.01, 0.95)
    factor = math.exp(min(math.log(FSRS7_W[25]) / decay, 60.0)) - 1.0
    base = 1.0 + factor * (t / s_fast)
    recall = base ** decay
    return recall, decay * recall / base * factor / s_fast


def _fsrs7_fast_recall(t: float, s_fast: float) -> float:
    return _fsrs7_fast_curve(max(0.0, t), clamp(s_fast, S_MIN, S_MAX))[0]


def _fsrs7_curve(t: float, s: float, s_fast: float, d: float) -> tuple[float, float]:
    """Return recall and its derivative with respect to elapsed days."""
    t = max(0.0, t)
    s = max(S_MIN, s)
    s_fast = max(S_MIN, s_fast)
    d = clamp(d, D_MIN, D_MAX)

    r1, slope1 = _fsrs7_fast_curve(t, s_fast)
    decay2 = -clamp(FSRS7_W[24], 0.01, 0.95)
    factor2 = (FSRS7_W[26] ** (1.0 / decay2)) - 1.0
    d_timescale = math.exp((d - 5.0) * (FSRS7_W[32] - 0.3))
    base2 = 1.0 + factor2 * d_timescale * (t / s)
    r2 = base2 ** decay2
    slope2 = decay2 * r2 / base2 * factor2 * d_timescale / s

    weight1 = FSRS7_W[27] * (s_fast ** (-FSRS7_W[29]))
    weight2 = FSRS7_W[28] * (s ** FSRS7_W[30]) * math.exp((d - 5.0) * (FSRS7_W[31] - 0.5))
    total = max(weight1 + weight2, 1e-9)
    retention = (weight1 * r1 + weight2 * r2) / total
    derivative = (weight1 * slope1 + weight2 * slope2) / total
    return retention * (1.0 - 2e-5) + 1e-5, derivative * (1.0 - 2e-5)


def fsrs7_retrievability(t: float, s: float, s_fast: float, d: float) -> float:
    return _fsrs7_curve(t, s, s_fast, d)[0]


def fsrs7_interval_days(s: float, s_fast: float, d: float, desired_retention: float = DEFAULT_RETENTION) -> float:
    dr = clamp(desired_retention, 0.0001, 0.9999)
    if dr >= 0.9999:
        return 0.0
    s = clamp(s, S_MIN, S_MAX)
    s_fast = clamp(s_fast, S_MIN, S_MAX)
    d = clamp(d, D_MIN, D_MAX)

    # Match fsrs-rs model_v7.rs. Newton evaluations start at one second,
    # but the final interval may be shorter. Fall back to bisection on a miss.
    min_t = 1.0 / 86400.0
    min_log, max_log = math.log(min_t), math.log(S_MAX)
    log_t = math.log(max(s, s_fast, min_t))
    for _ in range(7):
        log_t = clamp(log_t, min_log, max_log)
        t = clamp(math.exp(log_t), min_t, S_MAX)
        recall, derivative = _fsrs7_curve(t, s, s_fast, d)
        log_t -= clamp((recall - dr) / min(derivative * t, -1e-12), -4.0, 4.0)
        if not math.isfinite(log_t):
            break
    else:
        interval = clamp(math.exp(log_t), 0.0, S_MAX)
        if abs(fsrs7_retrievability(interval, s, s_fast, d) - dr) <= 1e-3:
            return interval

    low = 0.0
    high = max(s, s_fast, 1.0)
    while fsrs7_retrievability(high, s, s_fast, d) > dr and high < S_MAX:
        high = min(high * 2.0, S_MAX)
    for _ in range(BISECTION_ITERS):
        mid = (low + high) * 0.5
        if fsrs7_retrievability(mid, s, s_fast, d) > dr:
            low = mid
        else:
            high = mid
    return clamp((low + high) * 0.5, 0.0, S_MAX)


def _fsrs7_stability_for_set(last_s: float, last_d: float, r: float, rating: int, start: int) -> float:
    rating = int(clamp(rating, 1, 4))
    hard_penalty = FSRS7_W[start + 6] if rating == 2 else 1.0
    easy_bonus = FSRS7_W[start + 7] if rating == 4 else 1.0
    new_s_fail = (
        FSRS7_W[start + 3]
        * (((last_s + 1.0) ** FSRS7_W[start + 4]) - 1.0)
        * math.exp((1.0 - r) * FSRS7_W[start + 5])
    )
    pls = min(last_s, new_s_fail)
    sinc = (
        math.exp(FSRS7_W[start] - 1.5)
        * (11.0 - last_d)
        * (last_s ** (-FSRS7_W[start + 1]))
        * (math.exp((1.0 - r) * FSRS7_W[start + 2]) - 1.0)
        * hard_penalty
        * easy_bonus
        + 1.0
    )
    new_s_success = max(pls, last_s * sinc)
    return clamp(new_s_success if rating > 1 else pls, S_MIN, S_MAX)


def _fsrs7_next_d(d: float, rating: int, r: float) -> float:
    rating = int(clamp(rating, 1, 4))
    delta_d = -FSRS7_W[6] * (rating - 3.0)
    if rating == 1:
        delta_d *= r + 0.1
    new_d = d + (10.0 - d) * delta_d / 9.0
    return clamp(0.01 * _fsrs7_init_d_raw(4) + 0.99 * new_d, D_MIN, D_MAX)


def fsrs7_step(
    s: float | None,
    s_fast: float | None,
    d: float | None,
    last_review_at: datetime | None,
    now: datetime,
    grade: int,
    retention: float = DEFAULT_RETENTION,
) -> tuple[float, float, float, float, float, datetime]:
    if s is None or s_fast is None or d is None or last_review_at is None:
        s_new = fsrs7_init_s(grade)
        sf_new = clamp(s_new * 0.8, S_MIN, S_MAX)
        d_new = fsrs7_init_d(grade)
        ivl = fsrs7_interval_days(s_new, sf_new, d_new, retention)
        if grade >= 3:
            ivl = max(1.0, ivl)
        return (s_new, sf_new, d_new, 1.0, 0.0, now + timedelta(days=ivl))

    elapsed_days = max(0.0, (now - last_review_at).total_seconds() / 86400.0)
    r_before = fsrs7_retrievability(elapsed_days, s, s_fast, d)
    s_new = _fsrs7_stability_for_set(s, d, r_before, grade, 7)
    r_fast = _fsrs7_fast_recall(elapsed_days, s_fast)
    sf_new = _fsrs7_stability_for_set(s_fast, d, r_fast, grade, 15)
    if grade == 1:
        sf_new = min(sf_new, s_new * 0.8)
    sf_new = clamp(sf_new, S_MIN, S_MAX)
    d_new = _fsrs7_next_d(d, grade, r_before)
    ivl = fsrs7_interval_days(s_new, sf_new, d_new, retention)
    if grade >= 3:
        ivl = max(1.0, ivl)
    return (
        s_new,
        sf_new,
        d_new,
        r_before,
        elapsed_days,
        now + timedelta(days=ivl),
    )


def cap_grade(raw_grade: int, hints: int, depth: str, told: bool) -> tuple[int, str | None]:
    if told:
        return 1, "told=true (answer revealed -> again)"
    reasons: list[str] = []
    if hints >= 1:
        reasons.append(f"hints={hints}")
    if depth == "recognition":
        reasons.append("depth=recognition")
    if reasons and raw_grade > 2:
        return 2, f"{', '.join(reasons)} (capped at hard)"
    return raw_grade, None


# --- Event Folding & State ---

@dataclass
class ConceptState:
    cid: str
    topic: str
    title: str
    slug: str
    summary: str = ""
    learner_note: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None
    pending: dict[str, Any] | None = None
    evidence: str = ""
    next_step: str = ""
    archived: bool = False
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)
    aliases: list[str] = field(default_factory=list)
    active_misconceptions: list[str] = field(default_factory=list)
    resolved_misconceptions: list[str] = field(default_factory=list)
    stability_days: float | None = None
    stability_fast_days: float | None = None
    difficulty: float | None = None
    review_count: int = 0
    lapse_count: int = 0
    last_review_at: datetime | None = None
    due_at: datetime | None = None
    last_effective_grade: int | None = None
    passed_prompts: set[str] = field(default_factory=set)
    high_depth_windows: dict[str, tuple[datetime, datetime]] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)
    rubric: dict[str, Any] | None = None

    @property
    def post_lapse_unassisted_passes(self) -> int:
        return len(self.passed_prompts)

    @property
    def post_lapse_high_depth_passes(self) -> int:
        return len(self.high_depth_windows)

    def has_spaced_transfer(self) -> bool:
        if len(self.high_depth_windows) < 2:
            return False
        # If the earliest and latest passes share a prompt, either endpoint
        # can still form a spaced pair with another question.
        windows = self.high_depth_windows
        first = min(windows, key=lambda key: windows[key][0])
        last = max(windows, key=lambda key: windows[key][1])
        gap = timedelta(hours=24)
        return any(
            (key != first and end - windows[first][0] >= gap)
            or (key != last and windows[last][1] - start >= gap)
            for key, (start, end) in windows.items()
        )

    @property
    def stage(self) -> str:
        if self.review_count == 0:
            return "introduced"
        if (
            self.has_spaced_transfer()
            and (self.stability_days or 0.0) >= 7.0
            and (self.last_effective_grade or 0) >= 3
            and not self.active_misconceptions
        ):
            return "mastered"
        return "practiced"

    @property
    def band(self) -> str:
        if self.review_count == 0:
            return "untested"
        if self.stage == "mastered":
            return "mastered"
        if self.last_effective_grade == 1 or self.active_misconceptions:
            return "fragile"
        if (
            (self.last_effective_grade or 0) >= 3
            and self.post_lapse_unassisted_passes >= 2
            and self.post_lapse_high_depth_passes >= 1
        ):
            return "solid"
        return "working"

    def live_retrievability(self, now: datetime) -> float | None:
        if self.stability_days is None or self.stability_fast_days is None or self.difficulty is None or self.last_review_at is None:
            return None
        elapsed = max(0.0, (now - self.last_review_at).total_seconds() / 86400.0)
        return round(fsrs7_retrievability(elapsed, self.stability_days, self.stability_fast_days, self.difficulty), 4)

    @property
    def metadata_revision(self) -> str:
        # A grade or hint in a different chat need not invalidate an attachment preview.
        data = json.dumps([self.cid, self.metadata], sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(data.encode("utf-8")).hexdigest()[:32]

    def to_summary(self, now: datetime, topic_state: str = "active") -> dict[str, Any]:
        return {
            **({"rubric": self.rubric} if self.rubric else {}),
            "id": self.cid,
            "slug": self.slug,
            "topic": self.topic,
            "topic_state": topic_state,
            "title": self.title,
            "stage": self.stage,
            "band": self.band,
            "archived": self.archived,
            "review_count": self.review_count,
            "lapse_count": self.lapse_count,
            "last_effective_grade": GRADE_NAMES[self.last_effective_grade] if self.last_effective_grade else None,
            "post_lapse_unassisted_passes": self.post_lapse_unassisted_passes,
            "post_lapse_high_depth_passes": self.post_lapse_high_depth_passes,
            "stability_days": round(self.stability_days, 4) if self.stability_days is not None else None,
            "stability_fast_days": round(self.stability_fast_days, 4) if self.stability_fast_days is not None else None,
            "difficulty": round(self.difficulty, 4) if self.difficulty is not None else None,
            "retrievability": self.live_retrievability(now),
            "due_at": fmt_ts(self.due_at) if self.due_at else None,
            "active_misconceptions": self.active_misconceptions,
            "next_step": self.next_step or None,
        }


@dataclass
class TopicState:
    key: str
    name: str
    state: str = "active"
    goal: str = ""
    updated_at: datetime | None = None
    explicit: bool = False


@dataclass
class StoreState:
    concepts: dict[str, ConceptState] = field(default_factory=dict)
    topics: dict[str, TopicState] = field(default_factory=dict)
    preferences: list[dict[str, str]] = field(default_factory=list)
    desired_retention: float = DEFAULT_RETENTION
    events_by_id: dict[str, dict[str, Any]] = field(default_factory=dict)
    retracted_eids: set[str] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)

    def topic_state(self, topic: str) -> str:
        t = self.topics.get(normalize_text(topic))
        return t.state if t is not None else "active"

    def topic_goal(self, topic: str) -> str:
        t = self.topics.get(normalize_text(topic))
        return t.goal if t is not None else ""


def load_raw_events(path: Path, *, writing: bool = False) -> tuple[list[dict[str, Any]], list[str]]:
    if not path.exists():
        return [], []
    seen_eids: set[str] = set()
    ordered: list[tuple[datetime, int, dict[str, Any]]] = []
    warnings: list[str] = []
    with path.open("rb") as fh:
        data = fh.read()
    for lineno, raw_line in enumerate(data.splitlines(keepends=True), start=1):
        if not raw_line.strip():
            continue
        try:
            obj = json.loads(raw_line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            if writing and (raw_line.endswith(b"\n") or not raw_line.lstrip().startswith(b"{")):
                raise CliError("STORAGE_ERROR", f"Damaged history at line {lineno}. No changes made.", 4) from exc
            warnings.append(f"Ignored malformed JSON on line {lineno}: {exc}")
            continue
        if not isinstance(obj, dict) or not all(obj.get(k) for k in ("eid", "ts", "op")):
            raise CliError("STORAGE_ERROR", f"Incomplete event at line {lineno}.", 4)
        eid = str(obj["eid"])
        if eid in seen_eids:
            raise CliError("STORAGE_ERROR", f"Duplicate event ID at line {lineno}.", 4)
        seen_eids.add(eid)
        ordered.append((parse_ts(obj["ts"]), lineno, obj))
    ordered.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in ordered], warnings


def _reschedule_all(state: StoreState) -> None:
    for c in state.concepts.values():
        if c.stability_days is not None and c.stability_fast_days is not None and c.difficulty is not None and c.last_review_at is not None:
            ivl = fsrs7_interval_days(c.stability_days, c.stability_fast_days, c.difficulty, state.desired_retention)
            if (c.last_effective_grade or 0) >= 3:
                ivl = max(1.0, ivl)
            c.due_at = c.last_review_at + timedelta(days=ivl)


def fold_events(events: list[dict[str, Any]], warnings: list[str] | None = None, *, preview_retraction: bool = False) -> StoreState:
    state = StoreState(warnings=list(warnings or []))
    for ev in events:
        state.events_by_id[ev["eid"]] = ev
    # Resolve retractions in reverse order so retracting a retraction restores the original event.
    for ev in reversed(events):
        if ev["eid"] not in state.retracted_eids and ev.get("op") == "retract" and ev.get("target_eid"):
            state.retracted_eids.add(str(ev["target_eid"]))

    for ev in events:
        eid = ev["eid"]
        if eid in state.retracted_eids:
            continue
        op = ev.get("op")
        ts = parse_ts(ev.get("ts"))

        if op == "pref.set":
            if "retention" in ev and ev["retention"] is not None:
                state.desired_retention = clamp(float(ev["retention"]), 0.70, 0.97)
                _reschedule_all(state)
            if val := (ev.get("value") or "").strip():
                topic = (ev.get("topic") or "").strip()
                norm = (normalize_text(topic), normalize_text(val))
                if not any((normalize_text(p["topic"]), normalize_text(p["value"])) == norm for p in state.preferences):
                    state.preferences.append({"topic": topic, "value": val})
        elif op == "pref.remove":
            val = normalize_text(ev.get("value") or "")
            topic = normalize_text(ev.get("topic") or "")
            state.preferences = [
                p for p in state.preferences
                if not (normalize_text(p["value"]) == val and (not topic or normalize_text(p["topic"]) == topic))
            ]
        elif op == "topic.set":
            raw_changes = ev.get("changes")
            if not isinstance(raw_changes, list) and ev.get("topic"):
                raw_changes = [ev]
            changes_list = [ch for ch in (raw_changes or []) if isinstance(ch, dict)]
            if ev.get("exclusive_focus"):
                newly_focused = {
                    normalize_text(str(ch.get("topic") or ""))
                    for ch in changes_list
                    if ch.get("state") == "focus" and normalize_text(str(ch.get("topic") or ""))
                }
                for existing_t in state.topics.values():
                    if existing_t.state == "focus" and existing_t.key not in newly_focused:
                        existing_t.state = "active"
                        existing_t.updated_at = ts
            for ch in changes_list:
                raw_name = clean_display_topic(str(ch.get("topic") or ""))
                t_key = normalize_text(raw_name)
                if not t_key:
                    continue
                t_obj = state.topics.get(t_key)
                if t_obj is None:
                    t_obj = TopicState(key=t_key, name=raw_name, explicit=True, updated_at=ts)
                    state.topics[t_key] = t_obj
                else:
                    t_obj.name = raw_name
                    t_obj.explicit = True
                    t_obj.updated_at = ts
                new_state = ch.get("state")
                if new_state in TOPIC_STATES:
                    t_obj.state = new_state
                if "goal" in ch and ch["goal"] is not None:
                    t_obj.goal = str(ch["goal"]).strip()
        elif op == "concept.learn":
            cid = ev["cid"]
            c = state.concepts.get(cid)
            if c is None:
                if ev.get("update"):
                    continue
                title = (ev.get("title") or "").strip()
                topic = (ev.get("topic") or "").strip()
                if not title or not topic:
                    continue
                slug = normalize_text(ev.get("slug") or make_slug(topic, title))
                c = ConceptState(cid=cid, topic=topic, title=title, slug=slug, created_at=ts, updated_at=ts)
                state.concepts[cid] = c
            else:
                if ev.get("topic") and ev["topic"].strip():
                    c.topic = ev["topic"].strip()
                if ev.get("title") and ev["title"].strip():
                    c.title = ev["title"].strip()
                if ev.get("slug") and ev["slug"].strip():
                    c.slug = normalize_text(ev["slug"])
                # Topic recency orders untested cards. Attachments alone must not move them.
                if (not {"metadata", "add_resource"}.intersection(ev)
                        or ev.keys() - {"eid", "ts", "op", "cid", "update", "metadata", "add_resource"}):
                    c.updated_at = ts
            if "metadata" in ev:
                c.metadata = ev["metadata"]
            if "add_resource" in ev:
                c.metadata = _with_resource(c.metadata, ev["add_resource"])
            if ev.get("learner_note") and not ev.get("update"):
                c.learner_note = ev["learner_note"]
                # An authored note starts a first-check timer, never a synthetic review.
                c.due_at = ts + timedelta(days=1)
            if ev.get("summary") is not None:
                c.summary = ev["summary"].strip()
            if ev.get("evidence") is not None:
                c.evidence = ev["evidence"].strip()
            if ev.get("next_step") is not None:
                c.next_step = ev["next_step"].strip()
            if "archived" in ev and ev["archived"] is not None:
                c.archived = bool(ev["archived"])
            for alias in ev.get("aliases") or []:
                a = alias.strip()
                if a and normalize_text(a) not in {normalize_text(x) for x in c.aliases}:
                    c.aliases.append(a)
            _apply_misconceptions(c, ev.get("misconceptions") or [], ev.get("resolve_misconceptions") or [])
            if act := ev.get("activate_topic"):
                act_name = act if isinstance(act, str) else c.topic
                act_key = normalize_text(act_name)
                if act_key:
                    t_obj = state.topics.get(act_key)
                    if t_obj is not None and t_obj.state in {"paused", "archived"}:
                        t_obj.state = "active"
                        t_obj.updated_at = ts
            c.history.append({"eid": eid, "op": op, "ts": fmt_ts(ts), "summary": ev.get("summary") or ""})
        elif op == "concept.ask":
            c = state.concepts.get(ev["cid"])
            if c is None:
                if preview_retraction:
                    continue
                raise CliError("STORAGE_ERROR", f"Question {eid} has no preceding card.", 4)
            if (not isinstance(ev.get("prompt"), str) or not ev["prompt"].strip()
                    or type(ev.get("hints")) is not int or ev["hints"] < 0):
                raise CliError("STORAGE_ERROR", f"Invalid question {eid}.", 4)
            c.pending = {"ask_id": eid, "id": c.cid, "asked_at": ev["ts"],
                         "prompt": ev["prompt"], "hints": ev["hints"]}
        elif op == "concept.review":
            cid = ev["cid"]
            c = state.concepts.get(cid)
            if c is None:
                if preview_retraction:
                    continue  # The caller reports dependent event IDs as RETRACT_CONFLICT.
                raise CliError("STORAGE_ERROR", f"Review {eid} has no preceding concept.", 4)
            raw_g = GRADES.get(str(ev.get("grade")).lower())
            hints = ev.get("hints", 0)
            depth = str(ev.get("depth", "recall")).lower()
            told = ev.get("told", False)
            if (raw_g is None or depth not in DEPTHS or type(hints) is not int
                    or hints < 0 or type(told) is not bool):
                raise CliError("STORAGE_ERROR", f"Invalid grading evidence in review {eid}.", 4)
            eff_g, cap_reason = cap_grade(raw_g, hints, depth, told)
            c.pending = None
            s_new, sf_new, d_new, r_before, elapsed, due_at = fsrs7_step(
                c.stability_days, c.stability_fast_days, c.difficulty, c.last_review_at, ts, eff_g, state.desired_retention
            )
            c.stability_days = s_new
            c.stability_fast_days = sf_new
            c.difficulty = d_new
            c.review_count += 1
            if eff_g == 1:
                c.lapse_count += 1
                c.passed_prompts.clear()
                c.high_depth_windows.clear()
            c.last_review_at = ts
            c.due_at = due_at
            c.last_effective_grade = eff_g
            c.updated_at = ts
            prompt = ev.get("prompt")
            key = normalize_text(prompt) if isinstance(prompt, str) else ""
            if key and hints == 0 and not told and eff_g >= 3:
                c.passed_prompts.add(key)
                if depth in HIGH_DEPTHS:
                    start, end = c.high_depth_windows.get(key, (ts, ts))
                    c.high_depth_windows[key] = (min(start, ts), max(end, ts))
            if ev.get("evidence") is not None:
                c.evidence = ev["evidence"].strip()
            if ev.get("next_step") is not None:
                c.next_step = ev["next_step"].strip()
            _apply_misconceptions(c, ev.get("misconceptions") or [], ev.get("resolve_misconceptions") or [])
            c.history.append({
                "eid": eid,
                "op": op,
                "ts": fmt_ts(ts),
                "raw_grade": GRADE_NAMES[raw_g],
                "effective_grade": GRADE_NAMES[eff_g],
                "cap_reason": cap_reason,
                "hints": hints,
                "depth": depth,
                "told": told,
                "reply_seconds": ev.get("reply_seconds"),
                "stability_days": round(s_new, 4),
                "stability_fast_days": round(sf_new, 4),
                "difficulty": round(d_new, 4),
                "retrievability_before": round(r_before, 4),
                "elapsed_days": round(elapsed, 4),
                "prompt": prompt,
                "evidence": ev.get("evidence") or "",
            })
    return state


def _apply_misconceptions(c: ConceptState, add: list[str], resolve: list[str]) -> None:
    for m in add:
        text = m.strip()
        if not text:
            continue
        norm = normalize_text(text)
        c.resolved_misconceptions = [x for x in c.resolved_misconceptions if normalize_text(x) != norm]
        if norm not in {normalize_text(x) for x in c.active_misconceptions}:
            c.active_misconceptions.append(text)
    for m in resolve:
        norm = normalize_text(m)
        if not norm:
            continue
        kept = []
        for x in c.active_misconceptions:
            x_norm = normalize_text(x)
            if x_norm == norm or (len(norm) >= 4 and norm in x_norm):
                if x_norm not in {normalize_text(r) for r in c.resolved_misconceptions}:
                    c.resolved_misconceptions.append(x)
            else:
                kept.append(x)
        c.active_misconceptions = kept


# --- Locking, Append & Idempotency ---

@contextmanager
def store_lock(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_suffix(".lock")
    with lock_path.open("a+b") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


def payload_fingerprint(ev: dict[str, Any]) -> str:
    clean = {k: v for k, v in ev.items() if k not in {"eid", "ts"}}
    return hashlib.sha256(json.dumps(clean, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    written = 0
    while written < len(data):
        written += os.write(fd, view[written:])


def _topic_set_keys(ev: dict[str, Any]) -> set[str]:
    if ev.get("op") == "concept.learn" and ev.get("activate_topic"):
        act = ev["activate_topic"]
        raw = act if isinstance(act, str) else str(ev.get("topic") or "")
        k = normalize_text(raw)
        return {k} if k else set()
    changes = ev.get("changes")
    if isinstance(changes, list):
        return {normalize_text(str(ch.get("topic") or "")) for ch in changes if isinstance(ch, dict) and normalize_text(str(ch.get("topic") or ""))}
    if ev.get("topic"):
        k = normalize_text(str(ev["topic"]))
        return {k} if k else set()
    return set()


def _same_dedup_scope(prev: dict[str, Any], ev: dict[str, Any]) -> bool:
    if "cid" in ev:
        if ev.get("op") == "concept.learn" and ev.get("activate_topic") and prev.get("op") == "topic.set":
            return bool(prev.get("exclusive_focus") or (_topic_set_keys(prev) & _topic_set_keys(ev)))
        return prev.get("cid") == ev["cid"]
    if str(ev.get("op", "")).startswith("pref."):
        return str(prev.get("op", "")).startswith("pref.")
    if ev.get("op") == "topic.set":
        if prev.get("op") == "concept.learn" and prev.get("activate_topic"):
            return bool(ev.get("exclusive_focus") or (_topic_set_keys(prev) & _topic_set_keys(ev)))
        if prev.get("op") != "topic.set":
            return False
        if ev.get("exclusive_focus") or prev.get("exclusive_focus"):
            return True
        return bool(_topic_set_keys(prev) & _topic_set_keys(ev))
    return prev.get("op") == ev.get("op")


def append_event(
    path: Path,
    ev: dict[str, Any],
    existing_events: list[dict[str, Any]],
    retracted_eids: set[str],
    *,
    auto_eid: bool,
) -> tuple[dict[str, Any], bool]:
    by_id = {e["eid"]: e for e in existing_events}
    if ev["eid"] in by_id:
        prev = by_id[ev["eid"]]
        if ev["eid"] in retracted_eids:
            raise CliError("EID_CONFLICT", f"Event ID {ev['eid']} was retracted and cannot be reused.", 3)
        if payload_fingerprint(prev) != payload_fingerprint(ev):
            raise CliError("EID_CONFLICT", f"Event ID {ev['eid']} already exists with different payload.", 3)
        return prev, True

    if auto_eid:
        fp = payload_fingerprint(ev)
        now_dt = parse_ts(ev["ts"])
        for prev in reversed(existing_events):
            if prev["eid"] in retracted_eids:
                continue
            if not _same_dedup_scope(prev, ev):
                continue
            if abs((now_dt - parse_ts(prev["ts"])).total_seconds()) <= 60 and payload_fingerprint(prev) == fp:
                return prev, True
            break

    line = (json.dumps(ev, ensure_ascii=False) + "\n").encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 0:
        raw = path.read_bytes()
        if raw.startswith(b"SQLite format 3\x00"):
            raise CliError("STORAGE_ERROR", f"Refusing to write JSONL into SQLite database: {path}", 4)
        if not raw.endswith(b"\n"):
            # A complete final JSON object remains valid even without a delimiter.
            tail_start = raw.rfind(b"\n") + 1
            try:
                json.loads(raw[tail_start:].decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                os.truncate(str(path), tail_start)
            else:
                line = b"\n" + line
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        _write_all(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)
    return ev, False


# --- Concept Resolution ---

def candidate_brief(c: ConceptState, topic_state: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"id": c.cid, "slug": c.slug, "topic": c.topic, "title": c.title, "archived": c.archived}
    if topic_state is not None:
        out["topic_state"] = topic_state
    return out


def filter_concepts_by_topic(pool: list[ConceptState], topic_query: str) -> list[ConceptState]:
    t_norm = normalize_text(topic_query)
    if not t_norm:
        return pool
    exact = [c for c in pool if normalize_text(c.topic) == t_norm]
    if exact:
        return exact
    q_toks = topic_tokens(topic_query)
    if not q_toks:
        return []
    return [c for c in pool if q_toks <= topic_tokens(c.topic)]


def resolve_concept(
    state: StoreState,
    ref: str,
    topic: str | None = None,
    include_archived: bool = False,
    include_archived_topics: bool = False,
) -> ConceptState:
    needle = normalize_text(ref)
    if not needle:
        raise CliError("INVALID_ARG", "Concept reference cannot be empty.", 2)

    pool = [
        c for c in state.concepts.values()
        if (include_archived or not c.archived)
        and (include_archived or include_archived_topics or state.topic_state(c.topic) != "archived")
    ]
    if topic:
        pool = filter_concepts_by_topic(pool, topic)

    for matcher in (
        lambda c: normalize_text(c.cid) == needle,
        lambda c: normalize_text(c.slug) == needle,
        lambda c: normalize_text(c.title) == needle or needle in {normalize_text(a) for a in c.aliases},
    ):
        exact = [c for c in pool if matcher(c)]
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            raise CliError(
                "AMBIGUOUS_CONCEPT",
                f"Reference '{ref}' matched {len(exact)} concepts.",
                3,
                candidates=[candidate_brief(c) for c in exact[:5]],
                hint="Retry with --id <exact-id>.",
            )

    prefix_or_bare = [
        c for c in pool
        if (len(needle) >= 4 and normalize_text(c.cid).startswith(needle))
        or (len(needle) >= 3 and normalize_text(c.slug).split("/", 1)[-1] == needle)
    ]
    if len(prefix_or_bare) == 1:
        return prefix_or_bare[0]
    if len(prefix_or_bare) > 1:
        raise CliError(
            "AMBIGUOUS_CONCEPT",
            f"Reference '{ref}' matched multiple concepts.",
            3,
            candidates=[candidate_brief(c) for c in prefix_or_bare[:5]],
            hint="Retry with a more specific --id or full slug.",
        )

    q_toks = tokenize(ref)
    ranked = sorted(
        pool,
        key=lambda c: jaccard(q_toks, tokenize(f"{c.topic} {c.title} {c.slug} {' '.join(c.aliases)}")),
        reverse=True,
    )
    suggestions = [candidate_brief(c) for c in ranked[:3] if jaccard(q_toks, tokenize(f"{c.topic} {c.title} {c.slug}")) > 0]
    raise CliError(
        "CONCEPT_NOT_FOUND",
        f"No concept matches '{ref}'.",
        3,
        candidates=suggestions,
        hint="Use an exact --id/slug from candidates, or enroll a learner-approved item first.",
    )


# --- Legacy SQLite Read-Only Import ---

def import_from_sqlite(sqlite_path: Path, store_path: Path, dry_run: bool = False) -> dict[str, Any]:
    if not sqlite_path.exists():
        raise CliError("SOURCE_NOT_FOUND", f"SQLite database not found: {sqlite_path}", 3)
    if store_path.exists() and os.path.samefile(sqlite_path, store_path):
        raise CliError("INVALID_ARG", "Source SQLite database and destination store cannot be the same file.", 2)
    uri = sqlite_path.absolute().as_uri() + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("BEGIN")
            concepts = conn.execute("SELECT * FROM concepts ORDER BY created_at, rowid").fetchall()
            events = conn.execute("SELECT * FROM events ORDER BY created_at, rowid").fetchall()
            prefs = conn.execute("SELECT * FROM preferences ORDER BY created_at, rowid").fetchall()
            misconceptions = conn.execute("SELECT * FROM misconceptions ORDER BY created_at, rowid").fetchall()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise CliError("IMPORT_ERROR", f"Failed to read SQLite database: {exc}", 3) from exc

    def _parse_legacy_ts(raw_ts: Any, label: str) -> datetime:
        try:
            if not raw_ts:
                raise ValueError("missing timestamp")
            return parse_ts(raw_ts)
        except (ValueError, TypeError, AttributeError) as exc:
            raise CliError("IMPORT_ERROR", f"Malformed created_at for legacy {label}: {exc}", 3) from exc

    staged: list[tuple[datetime, int, int, dict[str, Any]]] = []
    seq = 0
    for p in prefs:
        ts = _parse_legacy_ts(p["created_at"], f"preference {p['id']}")
        staged.append((ts, 0, seq, {
            "eid": f"imp_pref_{p['id']}",
            "ts": fmt_ts(ts),
            "op": "pref.set",
            "topic": p["topic_norm"] or "",
            "value": p["value"],
        }))
        seq += 1

    misc_by_cid: dict[str, list[str]] = {}
    for m in misconceptions:
        if m["active"]:
            misc_by_cid.setdefault(m["concept_id"], []).append(m["text"])

    def _build_staged(existing_slugs: set[str], existing_pairs: set[tuple[str, str]]) -> list[dict[str, Any]]:
        local_staged = list(staged)
        local_seq = seq
        known_cids: dict[str, datetime] = {}
        used_slugs = set(existing_slugs)
        used_pairs = set(existing_pairs)
        for c in concepts:
            if not c["id"] or c["id"] in known_cids:
                raise CliError("IMPORT_ERROR", "Missing or duplicate legacy concept ID.", 3)
            ts = _parse_legacy_ts(c["created_at"], f"concept {c['id']}")
            known_cids[c["id"]] = ts
            is_dummy_pref = normalize_text(c["name"]) == "study preference"
            is_archived = bool(c["suspended"]) or is_dummy_pref
            topic = (c["topic"] or "").strip() or "general"
            base_title = (c["name"] or "").strip() or str(c["id"])
            title = base_title
            base_slug = make_slug(topic, base_title)
            slug = base_slug
            suffix = slugify(str(c["id"]))[:6]
            if not is_archived:
                if slug in used_slugs:
                    slug = f"{base_slug}-{suffix}"
                    counter = 2
                    while slug in used_slugs:
                        slug = f"{base_slug}-{suffix}-{counter}"
                        counter += 1
                used_slugs.add(slug)
                pair = (normalize_text(topic), normalize_text(title))
                if pair in used_pairs:
                    title = f"{base_title} ({suffix})"
                    counter = 2
                    while (normalize_text(topic), normalize_text(title)) in used_pairs:
                        title = f"{base_title} ({suffix}-{counter})"
                        counter += 1
                used_pairs.add((normalize_text(topic), normalize_text(title)))
            local_staged.append((ts, 1, local_seq, {
                "eid": f"imp_concept_{c['id']}",
                "ts": fmt_ts(ts),
                "op": "concept.learn",
                "cid": c["id"],
                "topic": topic,
                "title": title,
                **({"legacy_title": base_title} if title != base_title else {}),
                "slug": slug,
                "archived": is_archived,
                "misconceptions": misc_by_cid.get(c["id"], []),
            }))
            local_seq += 1

        for ev in events:
            etype = (ev["event_type"] or "").strip().lower()
            if not ev["concept_id"] or ev["concept_id"] not in known_cids:
                if etype == "review":
                    raise CliError("IMPORT_ERROR", f"Legacy review {ev['id']} references unknown concept {ev['concept_id']!r}.", 3)
                continue
            ts = _parse_legacy_ts(ev["created_at"], f"event {ev['id']}")
            if ts < known_cids[ev["concept_id"]]:
                raise CliError("IMPORT_ERROR", f"Legacy event {ev['id']} predates its concept.", 3)
            try:
                payload = json.loads(ev["payload_json"] or "{}")
                if not isinstance(payload, dict):
                    payload = {}
            except (json.JSONDecodeError, TypeError) as exc:
                raise CliError("IMPORT_ERROR", f"Malformed payload_json for legacy event {ev['id']}: {exc}", 3) from exc
            if etype == "review":
                recall = str(payload.get("recall_result") or payload.get("recallResult") or "").lower()
                if recall not in GRADES:
                    aq = payload.get("answer_quality", payload.get("answerQuality"))
                    if isinstance(aq, bool) or not isinstance(aq, (int, float)) or not 0 <= aq <= 1:
                        raise CliError("IMPORT_ERROR", f"Legacy review {ev['id']} needs a valid recall_result or answer_quality in [0, 1].", 3)
                    recall = "again" if aq < 0.35 else "hard" if aq < 0.65 else "easy" if aq >= 0.9 else "good"
                depth = str(payload.get("retrieval_depth") or payload.get("retrievalDepth") or "recall").lower()
                if depth not in DEPTHS:
                    depth = "recall"
                hints = payload.get("hints_used", payload.get("hintsUsed", 0))
                told = payload.get("told", False)
                if type(hints) is not int or hints < 0 or type(told) is not bool:
                    raise CliError("IMPORT_ERROR", f"Invalid hints_used or told for legacy event {ev['id']}.", 3)
                local_staged.append((ts, 2, local_seq, {
                    "eid": f"imp_ev_{ev['id']}",
                    "ts": fmt_ts(ts),
                    "op": "concept.review",
                    "cid": ev["concept_id"],
                    "grade": recall,
                    "depth": depth,
                    "hints": hints,
                    "told": told,
                    "evidence": ev["evidence"] or ev["summary"] or "",
                    "next_step": ev["next_step"] or "",
                }))
            else:
                local_staged.append((ts, 2, local_seq, {
                    "eid": f"imp_ev_{ev['id']}",
                    "ts": fmt_ts(ts),
                    "op": "concept.learn",
                    "cid": ev["concept_id"],
                    "summary": ev["summary"] or "",
                    "evidence": ev["evidence"] or "",
                    "next_step": ev["next_step"] or "",
                }))
            local_seq += 1

        local_staged.sort(key=lambda item: (item[0], item[1], item[2]))
        return [item[3] for item in local_staged]

    def same_import(previous: dict[str, Any], incoming: dict[str, Any]) -> bool:
        if not incoming["eid"].startswith("imp_concept_"):
            return previous == incoming
        # A duplicate title may have acquired a suffix on the first import.
        if any(previous.get(k) != incoming[k] for k in ("op", "cid", "ts", "topic", "archived", "misconceptions")):
            return False
        title = incoming.get("legacy_title", incoming["title"])
        if "legacy_title" in previous:
            return previous["legacy_title"] == title
        suffix = slugify(str(incoming["cid"]))[:6]
        return re.fullmatch(re.escape(title) + rf"(?: \({re.escape(suffix)}(?:-[0-9]+)?\))?",
                            previous.get("title", "")) is not None

    # Preview and commit must agree on conflicts before any events are appended.
    with nullcontext() if dry_run else store_lock(store_path):
        existing, warnings = load_raw_events(store_path)
        if warnings:
            raise CliError("STORAGE_ERROR", f"Cannot import into damaged event log: {warnings[0]}", 4)
        st = fold_events(existing, warnings)
        active = [c for c in st.concepts.values() if not c.archived]
        generated = _build_staged(
            {normalize_text(c.slug) for c in active},
            {(normalize_text(c.topic), normalize_text(c.title)) for c in active},
        )
        by_id = {e["eid"]: e for e in existing}
        pending = []
        seen = set()
        for ev in generated:
            eid = ev["eid"]
            if eid in seen:
                raise CliError("IMPORT_ERROR", f"Duplicate legacy event ID: {eid}", 3)
            seen.add(eid)
            prev = by_id.get(eid)
            if prev is None:
                if eid.startswith("imp_concept_") and ev["cid"] in st.concepts:
                    raise CliError("IMPORT_ERROR", f"Concept ID already in use: {ev['cid']}", 3)
                pending.append(ev)
                continue
            if not same_import(prev, ev):
                raise CliError("IMPORT_ERROR", f"Conflicting legacy event ID: {eid}", 3)

        # Replaying the combined history also catches dependencies on retracted records.
        try:
            fold_events(sorted(existing + pending, key=lambda event: parse_ts(event["ts"])))
        except CliError as exc:
            raise CliError("IMPORT_ERROR", f"Cannot replay imported history: {exc}", 3) from exc
        imported_count = len(pending)
        skipped_count = len(generated) - imported_count
        if not dry_run and pending:
            if not store_path.exists():
                # Atomic initial migration. The store lock created the parent directory.
                fd, tmp_name = tempfile.mkstemp(prefix=".events.import.", dir=str(store_path.parent))
                try:
                    with os.fdopen(fd, "wb") as tf:
                        for ev in pending:
                            tf.write((json.dumps(ev, ensure_ascii=False) + "\n").encode("utf-8"))
                        tf.flush()
                        os.fsync(tf.fileno())
                    os.replace(tmp_name, store_path)
                except Exception:
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass
                    raise
            else:
                for ev in pending:
                    saved, _ = append_event(store_path, ev, existing, st.retracted_eids, auto_eid=False)
                    existing.append(saved)

    return {
        "source": str(sqlite_path),
        "store": str(store_path),
        "dry_run": dry_run,
        "imported_events": imported_count,
        "skipped_existing": skipped_count,
        "concepts_seen": len(concepts),
    }


def legacy_sources(store_path: Path, custom_store: bool) -> list[Path]:
    candidates = [store_path.parent / "study.db"]
    if not custom_store and not os.environ.get("STUDY_MODE_HOME") and not os.environ.get("XDG_DATA_HOME"):
        codex_home = Path(os.environ.get("CODEX_HOME") or "~/.codex").expanduser()
        candidates.append(codex_home / "study-mode" / "study.db")
    sources: list[Path] = []
    for path in candidates:
        if path.is_file() and not any(path.samefile(other) for other in sources):
            sources.append(path)
    return sources


def legacy_hint(source: Path, store_path: Path) -> dict[str, str]:
    cmd = shlex.join([sys.executable, str(Path(__file__).absolute()), "--store",
                      str(store_path.absolute()), "import", "--from", str(source.absolute())])
    return {"source": str(source), "dry_run_command": cmd + " --dry-run", "import_command": cmd}


def collect_topic_summaries(
    state: StoreState,
    now: datetime,
    *,
    include_archived: bool = False,
) -> tuple[list[dict[str, Any]], int, dict[str, int]]:
    by_key: dict[str, list[ConceptState]] = {}
    for c in state.concepts.values():
        if c.archived:
            continue
        by_key.setdefault(normalize_text(c.topic), []).append(c)

    all_keys = set(by_key.keys()) | {k for k, t in state.topics.items() if t.explicit}
    due_counts = {s: 0 for s in TOPIC_STATES}
    archived_topics_count = 0
    rows: list[tuple[int, float, str, dict[str, Any]]] = []

    for key in all_keys:
        concepts = by_key.get(key, [])
        t_obj = state.topics.get(key)
        t_state = t_obj.state if t_obj is not None else "active"
        if t_state == "archived":
            archived_topics_count += 1
        if t_obj is not None and t_obj.name:
            display = t_obj.name
        elif concepts:
            display = max(concepts, key=lambda c: c.updated_at).topic
        else:
            display = key
        goal = t_obj.goal if t_obj is not None else ""

        band_counts = {b: 0 for b in BANDS}
        due_n = 0
        untested_n = 0
        lowest_r: float | None = None
        last_rev: datetime | None = None
        last_upd: datetime | None = t_obj.updated_at if t_obj is not None else None

        for c in concepts:
            band_counts[c.band] += 1
            if last_upd is None or c.updated_at > last_upd:
                last_upd = c.updated_at
            if c.review_count == 0 and c.due_at is None and c.rubric is None:
                untested_n += 1
                continue
            if c.last_review_at and (last_rev is None or c.last_review_at > last_rev):
                last_rev = c.last_review_at
            r = c.live_retrievability(now)
            if r is not None and (lowest_r is None or r < lowest_r):
                lowest_r = r
            if c.due_at is not None and c.due_at <= now:
                due_n += 1

        due_counts[t_state] += due_n
        if t_state == "archived" and not include_archived:
            continue

        days_since_rev = round(max(0.0, (now - last_rev).total_seconds() / 86400.0), 1) if last_rev else None
        summary = {
            "topic": display,
            "topic_key": key,
            "state": t_state,
            "goal": goal or None,
            "total": len(concepts),
            "due": due_n,
            "untested": untested_n,
            "bands": band_counts,
            "lowest_retrievability": lowest_r,
            "days_since_review": days_since_rev,
            "updated_at": fmt_ts(last_upd) if last_upd else None,
        }
        upd_ts = last_upd.timestamp() if last_upd else 0.0
        rows.append((TOPIC_STATE_ORDER.get(t_state, 1), -upd_ts, key, summary))

    rows.sort(key=lambda item: (item[0], item[1], item[2]))
    return [item[3] for item in rows], archived_topics_count, due_counts


# --- Commands ---

def cmd_lookup(store_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    """Route a tutoring request without exposing other topics or learner history."""
    _validate_non_blank("topic", args.topic)
    events, warnings = load_raw_events(store_path)
    state = fold_events(events, warnings)
    key = normalize_text(args.topic)
    topic = state.topics.get(key)
    exists = bool(topic and topic.explicit) or any(
        not c.archived and normalize_text(c.topic) == key for c in state.concepts.values()
    )
    if not args.store and not exists:
        import rubrics
        exists = any(rubrics.records(args.topic))
    return {
        "ok": True, "op": "lookup",
        "state": state.topic_state(args.topic) if exists and not state.warnings else None,
        "incomplete": bool(state.warnings),
    }


def _question_context(c: ConceptState) -> dict[str, Any]:
    """Only the information needed to ask a fresh question. Never include a card back."""
    resources = (c.metadata or {}).get("resources", [])
    recent = [h["prompt"] for h in c.history if h.get("prompt")][-2:]
    return {
        "id": c.cid, "topic": c.topic, "title": c.title,
        **({"rubric": c.rubric} if c.rubric else {}),
        "recall": (c.learner_note or {}).get("recall") or (c.summary if c.rubric else None),
        "recent_prompts": recent,
        "front_resources": sum(r.get("side") == "front" for r in resources),
        "has_metadata": bool(c.metadata),
    }


def cmd_status(store_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    if args.brief and args.topic is not None:
        raise CliError("INVALID_ARG", "Use --only-topic for an exact topic in brief status.", 2)
    if args.rubrics_only and args.store:
        raise CliError("INVALID_ARG", "Rubric cards live in the lesson home.", 2)
    events, warnings = load_raw_events(store_path)
    state = fold_events(events, warnings)
    lesson_found = False
    if not args.store:
        import rubrics
        if args.rubrics_only:
            state.concepts.clear()
        lesson_found = rubrics.add_to_queue(state, args.only_topic)
    if args.only_topic is not None:
        _validate_non_blank("only-topic", args.only_topic)
        key = normalize_text(args.only_topic)
        # Scope before ranking and limiting, so other topics cannot crowd out this one.
        state.concepts = {cid: c for cid, c in state.concepts.items() if normalize_text(c.topic) == key}
        state.topics = {k: t for k, t in state.topics.items() if k == key}
        state.preferences = [p for p in state.preferences if not p["topic"] or normalize_text(p["topic"]) == key]
        args.topic = args.only_topic
    now = utc_now()
    active = [c for c in state.concepts.values() if not c.archived]
    topics_list, archived_topics_count, due_counts = collect_topic_summaries(state, now, include_archived=False)

    topic_latest_ts: dict[str, float] = {}
    for c in active:
        k = normalize_text(c.topic)
        ts_val = c.updated_at.timestamp()
        if ts_val > topic_latest_ts.get(k, 0.0):
            topic_latest_ts[k] = ts_val
    for k, t_obj in state.topics.items():
        if t_obj.updated_at:
            ts_val = t_obj.updated_at.timestamp()
            if ts_val > topic_latest_ts.get(k, 0.0):
                topic_latest_ts[k] = ts_val

    due: list[tuple[int, float, datetime, ConceptState]] = []
    untested: list[tuple[int, float, datetime, ConceptState]] = []
    for c in active:
        t_state = state.topic_state(c.topic)
        if t_state not in {"focus", "active"}:
            continue
        tier = 0 if t_state == "focus" else 1
        if c.review_count == 0 and c.due_at is None:
            untested.append((tier, -topic_latest_ts.get(normalize_text(c.topic), 0.0), c.created_at, c))
            continue
        r = c.live_retrievability(now)
        if c.due_at is not None and c.due_at <= now:
            due.append((tier, r if r is not None else 0.0, c.due_at or now, c))
    due.sort(key=lambda item: (item[0], item[1], item[2]))
    untested.sort(key=lambda item: (item[0], item[1], item[2]))

    out: dict[str, Any] = {
        "ok": True, "op": "status", "as_of": fmt_ts(now),
        "due_total": len(due), "due_counts": due_counts,
        "preferences": state.preferences,
    }
    if args.only_topic is not None:
        out["review_gaps"] = [
            {"id": c.cid, "title": c.title, "last_review_at": fmt_ts(c.last_review_at),
             "misconceptions": c.active_misconceptions}
            for c in sorted(active, key=lambda item: item.last_review_at or item.created_at, reverse=True)
            if c.last_review_at and c.band == "fragile" and state.topic_state(c.topic) in {"active", "focus"}
        ][:args.topic_limit]
    out["pending"] = sorted(
        [dict(c.pending, topic=c.topic, title=c.title) for c in active
         if c.pending and state.topic_state(c.topic) in {"focus", "active"}],
        key=lambda question: question["asked_at"], reverse=True)
    if not events and not warnings:
        sources = legacy_sources(store_path, bool(args.store))
        if sources:
            out["legacy_sources"] = [legacy_hint(source, store_path) for source in sources]
    if state.warnings:
        out["warnings"] = state.warnings
    if args.brief:
        # Keep health warnings and exact counts even when questions are omitted.
        out["scope"] = "all_topics" if args.only_topic is None else "only_topic"
        if args.only_topic is not None:
            out["topic"] = args.only_topic
            known = active or state.topics or lesson_found
            out["state"] = state.topic_state(args.only_topic) if known else None
        out["pending_total"] = len(out["pending"])
        out["pending"] = out["pending"][:args.due_limit]
        # A due card awaiting an answer already has a question, even if the
        # pending preview was truncated. Never suggest asking it again.
        fresh = next((card for *_, card in due if not card.pending), None) if args.due_limit else None
        out["next"] = _question_context(fresh) if fresh else None
        return out

    if args.topic:
        all_topics, _, _ = collect_topic_summaries(state, now, include_archived=True)
        t_norm = normalize_text(args.topic)
        q_toks = topic_tokens(args.topic)
        exact_t = [t for t in all_topics if t["topic_key"] == t_norm]
        matched_topics = exact_t if exact_t else [t for t in all_topics if q_toks and q_toks <= topic_tokens(t["topic"])]
        matched_keys = {t["topic_key"] for t in matched_topics}
        matched = [c for c in active if normalize_text(c.topic) in matched_keys]
        matched.sort(key=lambda c: c.updated_at, reverse=True)
        out["topic"] = args.topic
        out["matched_topics"] = matched_topics
        out["topic_concepts"] = [c.to_summary(now, state.topic_state(c.topic)) for c in matched[: args.topic_limit]]

    out.update({
        "store": str(store_path),
        "algorithm": ALGORITHM_VERSION,
        "desired_retention": state.desired_retention,
        "total_concepts": len(active),
        "due": [c.to_summary(now, state.topic_state(c.topic)) for _, _, _, c in due[: args.due_limit]],
        "untested": [c.to_summary(now, state.topic_state(c.topic)) for _, _, _, c in untested[: args.due_limit]],
        "topics": topics_list,
        "archived_topics_count": archived_topics_count,
    })
    return out


def cmd_find(store_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    events, warnings = load_raw_events(store_path)
    state = fold_events(events, warnings)
    if not args.store:
        import rubrics
        rubrics.add_to_queue(state, args.topic, include_practice=True)
    now = utc_now()

    if args.front:
        c = state.concepts.get(args.query)
        if not c or c.archived or state.topic_state(c.topic) not in {"active", "focus"}:
            raise CliError("NOT_ACTIVE", "Use find CARD_ID --front with an exact active card ID from status.", 3)
        if args.topic is not None and normalize_text(args.topic) != normalize_text(c.topic):
            raise CliError("CONCEPT_NOT_FOUND", "The card does not belong to this exact topic.", 3)
        return {"ok": True, "op": "find", "as_of": fmt_ts(now), "id": c.cid,
                "resources": [r for r in (c.metadata or {}).get("resources", []) if r.get("side") == "front"]}

    if args.query:
        try:
            c = resolve_concept(
                state,
                args.query,
                topic=args.topic,
                include_archived=args.include_archived,
                include_archived_topics=args.include_archived,
            )
            detail = c.to_summary(now, state.topic_state(c.topic))
            detail["summary"] = c.summary
            detail["learner_note"] = c.learner_note
            if args.query == c.cid:
                detail["metadata_revision"] = c.metadata_revision
                if c.metadata is not None:
                    detail["metadata"] = c.metadata
            detail["evidence"] = c.evidence
            detail["aliases"] = c.aliases
            detail["resolved_misconceptions"] = c.resolved_misconceptions
            detail["history"] = c.history[-args.history :] if args.history else []
            return {"ok": True, "op": "find", "as_of": fmt_ts(now), "exact": True, "concept": detail}
        except CliError as err:
            if err.code not in {"CONCEPT_NOT_FOUND", "AMBIGUOUS_CONCEPT"}:
                raise

    pool = [
        c for c in state.concepts.values()
        if args.include_archived or (not c.archived and state.topic_state(c.topic) != "archived")
    ]
    if args.topic:
        pool = filter_concepts_by_topic(pool, args.topic)
    if args.query:
        q_norm = normalize_text(args.query)
        q_toks = tokenize(args.query)
        scored: list[tuple[float, ConceptState]] = []
        for c in pool:
            hay = f"{c.topic} {c.title} {c.slug} {c.summary} {' '.join(c.aliases)}"
            score = 1.0 if q_norm in normalize_text(hay) else jaccard(q_toks, tokenize(hay))
            if score > 0:
                scored.append((score, c))
        scored.sort(key=lambda pair: (pair[0], pair[1].updated_at), reverse=True)
        matches = [c.to_summary(now, state.topic_state(c.topic)) for _, c in scored[: args.limit]]
    else:
        pool.sort(key=lambda c: c.updated_at, reverse=True)
        matches = [c.to_summary(now, state.topic_state(c.topic)) for c in pool[: args.limit]]

    return {"ok": True, "op": "find", "as_of": fmt_ts(now), "exact": False, "count": len(matches), "concepts": matches}


MAX_METADATA_BYTES = 64 * 1024


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def _check_depth(value: Any, depth: int = 0) -> None:
    if depth > 32:
        raise ValueError("metadata too deep")
    if isinstance(value, (list, dict)):
        for child in value.values() if isinstance(value, dict) else value:
            _check_depth(child, depth + 1)


def _with_resource(metadata: dict | None, resource: dict) -> dict:
    current = metadata or {}
    merged = {**current, "resources": [*current.get("resources", []), resource]}
    if len(json.dumps(merged, ensure_ascii=False).encode("utf-8")) > MAX_METADATA_BYTES:
        raise CliError("INVALID_ARG", "Adding this resource would exceed the 64 KiB metadata limit.", 2)
    return merged


def _read_metadata(source: str, *, single_resource: bool = False) -> dict[str, Any]:
    """Read only the explicit JSON source. Resource contents and references are inert."""
    try:
        if source.startswith("@"):
            path = Path(source[1:]).expanduser()
            if not path.is_file():
                raise ValueError("expected a regular file")
            with path.open("rb") as fh:
                raw = fh.read(MAX_METADATA_BYTES + 1)
        else:
            raw = source.encode("utf-8")
        if len(raw) > MAX_METADATA_BYTES:
            raise CliError("INVALID_ARG", "Metadata exceeds 64 KiB.", 2)
        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
        if single_resource:
            obj = {"resources": [obj]}
        _check_depth(obj)
        # Reject nonfinite floats (including exponent overflow) and lone surrogates.
        json.dumps(obj, allow_nan=False, ensure_ascii=False).encode("utf-8")
    except (OSError, ValueError, RuntimeError, OverflowError) as exc:
        raise CliError("INVALID_ARG", "Expected strict UTF-8 JSON or @file, maximum depth 32.", 2) from exc
    if not isinstance(obj, dict) or not isinstance(obj.get("resources", []), list):
        raise CliError("INVALID_ARG", "Metadata must be an object with optional resources array.", 2)

    fields = {"link": ("url",), "html": ("html",), "illustration": ("svg", "url", "path"),
              "file": ("path",), "code": ("code",)}
    for resource in obj.get("resources", []):
        kind = resource.get("type") if isinstance(resource, dict) else None
        if not isinstance(kind, str) or not kind.strip():
            raise CliError("INVALID_ARG", "Each resource needs a nonblank type.", 2)
        if resource.get("author") not in ("learner", "tutor"):
            raise CliError("INVALID_ARG", "Resource author must be learner or tutor.", 2)
        if resource.setdefault("side", "back") not in ("front", "back"):
            raise CliError("INVALID_ARG", "Resource side must be front or back.", 2)
        if kind in fields and not any(isinstance(resource.get(k), str) and resource[k].strip()
                                      for k in fields[kind]):
            raise CliError("INVALID_ARG", f"{kind} needs nonblank {' or '.join(fields[kind])}.", 2)
    if len(json.dumps(obj, ensure_ascii=False).encode("utf-8")) > MAX_METADATA_BYTES:
        raise CliError("INVALID_ARG", "Stored metadata exceeds 64 KiB.", 2)
    return obj


def _build_learn_event(
    args: argparse.Namespace,
    cid: str,
    slug: str,
    now: datetime,
    *,
    activate_topic_name: str | None = None,
) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "eid": args.eid or f"e_{uuid.uuid4().hex[:8]}",
        "ts": fmt_ts(now),
        "op": "concept.learn",
        "cid": cid,
    }
    if args.cmd == "learn" and args.add_resource is not None:
        ev["add_resource"] = args.metadata["resources"][0]
    elif args.metadata is not None:
        ev["metadata"] = args.metadata
    if args.cmd == "enroll":
        ev["learner_note"] = {
            "understanding": args.understanding.strip(),
            "recall": args.recall.strip(),
            "level": args.level,
        }
    if args.id:
        ev["update"] = True
    if args.topic is not None:
        ev["topic"] = args.topic.strip()
    if args.title is not None:
        ev["title"] = args.title.strip()
    if not args.id or args.slug is not None:
        ev["slug"] = normalize_text(slug)
    if args.summary is not None:
        ev["summary"] = args.summary
    if args.evidence is not None:
        ev["evidence"] = args.evidence
    if args.next_step is not None:
        ev["next_step"] = args.next_step
    if args.misconception:
        ev["misconceptions"] = args.misconception
    if args.resolve_misconception:
        ev["resolve_misconceptions"] = args.resolve_misconception
    if args.alias:
        ev["aliases"] = args.alias
    if args.archive:
        ev["archived"] = True
    elif args.unarchive:
        ev["archived"] = False
    if activate_topic_name is not None:
        ev["activate_topic"] = activate_topic_name
    return ev


def _validate_non_blank(name: str, value: str | None) -> None:
    if value is not None and not value.strip():
        raise CliError("INVALID_ARG", f"--{name} cannot be blank.", 2)


def _resolve_for_learn(state: StoreState, ref: str, *, unarchive: bool) -> ConceptState:
    if unarchive:
        archived_only = StoreState(concepts={k: v for k, v in state.concepts.items() if v.archived}, topics=state.topics)
        try:
            return resolve_concept(archived_only, ref, topic=None, include_archived=True)
        except CliError as err:
            if err.code != "CONCEPT_NOT_FOUND":
                raise
        return resolve_concept(state, ref, topic=None, include_archived=True)
    for inc_arch, inc_arch_topics in ((False, False), (False, True), (True, True)):
        try:
            return resolve_concept(state, ref, topic=None, include_archived=inc_arch, include_archived_topics=inc_arch_topics)
        except CliError as err:
            if err.code != "CONCEPT_NOT_FOUND" or inc_arch:
                raise
    return resolve_concept(state, ref, topic=None, include_archived=True)


def cmd_enroll(store_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    """Admit one approved learner note, preserving the original wording."""
    for key in ("understanding", "recall", "eid"):
        _validate_non_blank(key, getattr(args, key))
    if not args.confirmed:
        raise CliError("CONFIRMATION_REQUIRED", "Confirm the learner's note before enrolling it.", 2)
    if args.summary is not None:
        _validate_non_blank("summary", args.summary)
    else:
        args.summary = args.understanding.strip()
    result = cmd_learn(store_path, args)
    result["op"] = "enroll"
    return result


def cmd_learn(store_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    _validate_non_blank("topic", args.topic)
    _validate_non_blank("title", args.title)
    _validate_non_blank("slug", args.slug)
    args.metadata = None
    adding = args.cmd == "learn" and args.add_resource is not None
    if args.cmd == "learn" and args.revision is not None and args.metadata_json is None and not adding:
        raise CliError("INVALID_ARG", "--revision applies only to a metadata edit.", 2)
    if args.metadata_json is not None or adding:
        if args.cmd == "learn" and not args.id:
            raise CliError("ENROLL_REQUIRED", "Use enroll or learn --id for metadata.", 2)
        if not args.confirmed:
            raise CliError("CONFIRMATION_REQUIRED", "Confirm the metadata edit with --confirmed.", 2)
        _validate_non_blank("eid", args.eid)
        if adding and not args.eid:
            raise CliError("INVALID_ARG", "Supply a fresh --eid when adding a resource. Reuse it for retries.", 2)
        args.metadata = _read_metadata(args.add_resource if adding else args.metadata_json, single_resource=adding)
    if args.cmd == "learn" and not args.id and not args.legacy_create:
        raise CliError("ENROLL_REQUIRED", "Use enroll for a learner-approved recall item.", 2)
    with store_lock(store_path):
        events, warnings = load_raw_events(store_path, writing=True)
        now = monotonic_now(events)
        state = fold_events(events, warnings)

        if args.eid and args.eid in state.events_by_id:
            prev = state.events_by_id[args.eid]
            if args.eid in state.retracted_eids:
                raise CliError("EID_CONFLICT", f"Event ID {args.eid} was retracted and cannot be reused.", 3)
            if prev.get("op") != "concept.learn":
                raise CliError("EID_CONFLICT", f"Event ID {args.eid} already exists for another operation.", 3)
            prev_cid = prev["cid"]
            if prev_cid not in state.concepts:
                raise CliError("EID_CONFLICT", f"Event ID {args.eid} references a non-existent concept.", 3)
            if args.id:
                req_target = _resolve_for_learn(state, args.id, unarchive=bool(args.unarchive))
                if req_target.cid != prev_cid:
                    raise CliError("EID_CONFLICT", f"Event ID {args.eid} belongs to {prev_cid}, not {req_target.cid}.", 3)
            prev_slug = prev.get("slug") or state.concepts[prev_cid].slug
            prev_act = prev.get("activate_topic") if args.activate_topic else None
            candidate_ev = _build_learn_event(args, prev_cid, args.slug or prev_slug, now, activate_topic_name=prev_act)
            if payload_fingerprint(candidate_ev) != payload_fingerprint(prev):
                raise CliError("EID_CONFLICT", f"Event ID {args.eid} already exists with different payload.", 3)
            return {
                "ok": True,
                "op": "learn",
                "eid": prev["eid"],
                "deduplicated": True,
                "as_of": fmt_ts(now),
                "concept": state.concepts[prev_cid].to_summary(now, state.topic_state(state.concepts[prev_cid].topic)),
            }

        notices: list[str] = []
        activate_topic_name: str | None = None

        def _canonical_topic_display(raw_t: str) -> str:
            t_obj = state.topics.get(normalize_text(raw_t))
            if t_obj is not None and t_obj.name:
                return t_obj.name
            return clean_display_topic(raw_t)

        if args.id:
            target = _resolve_for_learn(state, args.id, unarchive=bool(args.unarchive))
            cid = target.cid
            if args.metadata is not None:
                if args.id != cid:
                    raise CliError("INVALID_ARG", "Metadata edits require an exact card ID.", 2)
                replacing = not adding and target.metadata is not None and target.metadata != args.metadata
                if (args.revision is not None or replacing) and args.revision != target.metadata_revision:
                    raise CliError("REVISION_CONFLICT", "Missing or stale card metadata revision.", 3,
                                   hint=f"Read find {cid} again. Merge and confirm, then pass --revision with metadata_revision.")
                if adding:
                    resource = args.metadata["resources"][0]
                    if resource in (target.metadata or {}).get("resources", []):
                        raise CliError("RESOURCE_EXISTS", "This exact resource is already on the card.", 3)
                    _with_resource(target.metadata, resource)  # Validate combined size before appending.
            slug = normalize_text(args.slug) if args.slug is not None else normalize_text(target.slug)
            new_topic = args.topic.strip() if args.topic is not None else target.topic
            new_title = args.title.strip() if args.title is not None else target.title
            if not args.store and (args.title or args.topic) and not args.archive:
                import rubrics
                if rubrics.matches(new_topic, new_title):
                    raise CliError("LESSON_SKILL", "That name belongs to a rubric card.", 3)
            dest_t_state = state.topic_state(new_topic)
            moving_topic = args.topic is not None and normalize_text(args.topic) != normalize_text(target.topic)
            will_be_active = (not args.archive) and (args.unarchive or not target.archived)
            if will_be_active:
                if dest_t_state == "archived":
                    if args.activate_topic:
                        activate_topic_name = _canonical_topic_display(new_topic)
                    else:
                        raise CliError(
                            "TOPIC_ARCHIVED",
                            f"Topic '{new_topic}' is archived; cannot modify active concept '{cid}'.",
                            3,
                            hint=f"Run 'study.py topic --activate \"{new_topic}\"' first, or pass --activate-topic.",
                        )
                elif dest_t_state == "paused":
                    if args.activate_topic:
                        activate_topic_name = _canonical_topic_display(new_topic)
                    elif moving_topic:
                        raise CliError(
                            "TOPIC_PAUSED",
                            f"Destination topic '{new_topic}' is paused.",
                            3,
                            hint=f"Run 'study.py topic --activate \"{new_topic}\"' first, or pass --activate-topic.",
                        )
                    else:
                        notices.append(
                            f"Topic '{new_topic}' is paused (excluded from global due/untested queues). Run 'study.py topic --activate \"{new_topic}\"' to resume."
                        )
                for other in state.concepts.values():
                    if other.cid == cid or other.archived:
                        continue
                    if normalize_text(other.slug) == slug or (
                        normalize_text(other.topic) == normalize_text(new_topic)
                        and normalize_text(other.title) == normalize_text(new_title)
                    ):
                        raise CliError(
                            "CONCEPT_EXISTS",
                            f"Active concept already conflicts on slug or (topic, title): {other.cid} ({other.slug}).",
                            3,
                            candidates=[candidate_brief(other, state.topic_state(other.topic))],
                            hint="Pick a distinct --slug/--title or archive the conflicting concept first.",
                        )
        else:
            if not args.topic or not args.title:
                raise CliError("MISSING_ARGS", "Creating a concept requires --topic and --title (or pass --id to update).", 2)
            t_state = state.topic_state(args.topic)
            if t_state in {"paused", "archived"}:
                if args.activate_topic:
                    activate_topic_name = _canonical_topic_display(args.topic)
                else:
                    code = "TOPIC_PAUSED" if t_state == "paused" else "TOPIC_ARCHIVED"
                    raise CliError(
                        code,
                        f"Topic '{args.topic}' is {t_state}; new concepts would be hidden from due/untested queues.",
                        3,
                        hint=f"Run 'study.py topic --activate \"{args.topic}\"' first, or pass --activate-topic.",
                    )
            slug = normalize_text(args.slug) if args.slug is not None else make_slug(args.topic, args.title)
            t_norm = normalize_text(args.topic)
            t_slug = slugify(args.topic)
            seen_similar_topics: set[str] = set()
            for existing_c in state.concepts.values():
                if existing_c.archived:
                    continue
                other_key = normalize_text(existing_c.topic)
                if other_key != t_norm and slugify(existing_c.topic) == t_slug and other_key not in seen_similar_topics:
                    seen_similar_topics.add(other_key)
                    notices.append(
                        f"Similar existing topic '{existing_c.topic}' (state={state.topic_state(existing_c.topic)}) shares slug '{t_slug}'; verify topic name to avoid fragmentation."
                    )
            for other_key, t_obj in state.topics.items():
                if other_key != t_norm and slugify(t_obj.name) == t_slug and other_key not in seen_similar_topics:
                    seen_similar_topics.add(other_key)
                    notices.append(
                        f"Similar existing topic '{t_obj.name}' (state={t_obj.state}) shares slug '{t_slug}'; verify topic name to avoid fragmentation."
                    )
            title_norm = normalize_text(args.title)
            title_toks = tokenize(args.title)
            for c in state.concepts.values():
                if c.archived:
                    continue
                if normalize_text(c.slug) == slug or (normalize_text(c.topic) == t_norm and normalize_text(c.title) == title_norm):
                    raise CliError(
                        "CONCEPT_EXISTS",
                        f"Concept already exists: {c.cid} ({c.slug}).",
                        3,
                        candidates=[candidate_brief(c, state.topic_state(c.topic))],
                        hint=f"Update it with 'study learn --id {c.cid} ...'.",
                    )
                if not args.allow_similar and normalize_text(c.topic) == t_norm:
                    if jaccard(title_toks, tokenize(c.title)) >= 0.65:
                        raise CliError(
                            "NEAR_DUPLICATE_CONCEPT",
                            f"Very similar concept exists in topic '{c.topic}': {c.title} ({c.cid}).",
                            3,
                            candidates=[candidate_brief(c, state.topic_state(c.topic))],
                            hint=f"Reuse '--id {c.cid}', or pass --allow-similar with a distinct --slug.",
                        )
            cid = f"c_{uuid.uuid4().hex[:8]}"

        if activate_topic_name is not None:
            notices.append(f"Activated topic '{activate_topic_name}' via --activate-topic.")

        ev = _build_learn_event(args, cid, slug, now, activate_topic_name=activate_topic_name)
        saved, dedup = append_event(store_path, ev, events, state.retracted_eids, auto_eid=(args.eid is None))
        if not dedup:
            events.append(saved)
        new_state = fold_events(events, warnings)
        concept = new_state.concepts[cid]
        out: dict[str, Any] = {
            "ok": True,
            "op": "learn",
            "eid": saved["eid"],
            "deduplicated": dedup,
            "as_of": fmt_ts(now),
            "concept": concept.to_summary(now, new_state.topic_state(concept.topic)),
        }
        if notices and not dedup:
            out["notice"] = " ".join(notices)
        return out


def cmd_ask(store_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    """Checkpoint a question on an approved due card without grading it."""
    for key in ("id", "prompt", "eid"):
        _validate_non_blank(key, getattr(args, key))
    if args.hints < 0 or len(args.prompt) > 4096:
        raise CliError("INVALID_ARG", "Use nonnegative hints and a prompt up to 4096 characters.", 2)
    with store_lock(store_path):
        events, warnings = load_raw_events(store_path, writing=True)
        now = monotonic_now(events)
        state = fold_events(events, warnings)
        c = state.concepts.get(args.id)
        if not c or c.archived or state.topic_state(c.topic) not in {"active", "focus"}:
            raise CliError("NOT_ACTIVE", "Use the exact ID of an active card.", 3)
        if c.due_at is None or c.due_at > now:
            raise CliError("NOT_DUE", "This card is not due.", 3)
        pending = c.pending or {}
        if args.eid in state.events_by_id and args.eid != pending.get("ask_id"):
            raise CliError("EID_CONFLICT", "Question ID already used.", 3)
        if args.eid != pending.get("ask_id") and args.replace != pending.get("ask_id"):
            raise CliError("QUESTION_CONFLICT", "The pending question changed. Read status again.", 3)
        if args.prompt == pending.get("prompt") and args.hints < pending["hints"]:
            raise CliError("INVALID_ARG", "Cannot remove assistance from this question.", 2)
        ev = {"op": "concept.ask", "eid": args.eid, "cid": c.cid, "ts": fmt_ts(now),
              "prompt": args.prompt, "hints": args.hints}
        saved, dedup = append_event(store_path, ev, events, state.retracted_eids, auto_eid=False)
        return {"ok": True, "op": "ask", "ask_id": saved["eid"], "deduplicated": dedup}


def cmd_review(store_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    _validate_non_blank("evidence", args.evidence)
    _validate_non_blank("prompt", args.prompt)
    if args.hints < 0:
        raise CliError("INVALID_ARG", "--hints must be >= 0", 2)
    with store_lock(store_path):
        events, warnings = load_raw_events(store_path, writing=True)
        now = monotonic_now(events)
        state = fold_events(events, warnings)
        try:
            target = resolve_concept(state, args.id, topic=args.topic, include_archived=False, include_archived_topics=False)
        except CliError as err:
            if err.code != "CONCEPT_NOT_FOUND":
                raise
            target = resolve_concept(state, args.id, topic=args.topic, include_archived=False, include_archived_topics=True)
        target_t_state = state.topic_state(target.topic)
        if target_t_state == "archived":
            raise CliError(
                "TOPIC_ARCHIVED",
                f"Topic '{target.topic}' is archived; cannot review concept '{target.cid}'.",
                3,
                hint=f"Run 'study.py topic --activate \"{target.topic}\"' first.",
            )
        before_s, before_sf, before_d = target.stability_days, target.stability_fast_days, target.difficulty
        retry = args.eid in state.events_by_id
        if args.ask_id is not None:
            question = state.events_by_id.get(args.ask_id, {})
            if (question.get("op") != "concept.ask" or question.get("cid") != target.cid
                    or args.ask_id in state.retracted_eids
                    or (not retry and (target.pending or {}).get("ask_id") != args.ask_id)
                    or (args.prompt is not None and args.prompt != question["prompt"])):
                raise CliError("QUESTION_CONFLICT", "Question changed or already graded. Read status again.", 3)
            if target_t_state == "paused":
                raise CliError("TOPIC_PAUSED", "This topic is paused.", 3)
            args.prompt = question["prompt"]
            args.hints = max(args.hints, question["hints"])
        elif target.pending and not retry:
            raise CliError("QUESTION_CONFLICT", "Use --ask-id from the pending question in status.", 3)

        ev: dict[str, Any] = {
            "eid": args.eid or f"e_{uuid.uuid4().hex[:8]}",
            "ts": fmt_ts(now),
            "op": "concept.review",
            "cid": target.cid,
            "grade": args.grade,
            "depth": args.depth,
            "hints": args.hints,
            "told": bool(args.told),
            "evidence": args.evidence,
        }
        if args.prompt is not None:
            ev["prompt"] = args.prompt
        if args.ask_id is not None:
            ev["ask_id"] = args.ask_id
        if args.next_step is not None:
            ev["next_step"] = args.next_step
        if args.misconception:
            ev["misconceptions"] = args.misconception
        if args.resolve_misconception:
            ev["resolve_misconceptions"] = args.resolve_misconception
        if args.reply_seconds is not None:
            ev["reply_seconds"] = args.reply_seconds

        # Do not fuzzy-deduplicate a legitimate review when the concept is already due again.
        is_newly_due = target.due_at is not None and target.due_at <= now
        saved, dedup = append_event(
            store_path, ev, events, state.retracted_eids, auto_eid=(args.eid is None and not is_newly_due)
        )
        if not dedup:
            events.append(saved)
        new_state = fold_events(events, warnings)
        concept = new_state.concepts[target.cid]
        matched = next((h for h in reversed(concept.history) if h.get("eid") == saved["eid"]), None)
        if matched is None:
            raise CliError("EID_CONFLICT", f"Review event {saved['eid']} is not active (possibly retracted).", 3)
        out: dict[str, Any] = {
            "ok": True,
            "op": "review",
            "eid": saved["eid"],
            "deduplicated": dedup,
            "as_of": fmt_ts(now),
            "concept": concept.to_summary(now, new_state.topic_state(concept.topic)),
            "grading": {
                "raw_grade": matched["raw_grade"],
                "effective_grade": matched["effective_grade"],
                "cap_reason": matched["cap_reason"],
                "hints": matched["hints"],
                "depth": matched["depth"],
                "told": matched["told"],
            },
            "fsrs": {
                "algorithm": ALGORITHM_VERSION,
                "stability_days": {
                    "before": round(before_s, 4) if before_s is not None else None,
                    "after": round(concept.stability_days, 4) if concept.stability_days is not None else None,
                },
                "stability_fast_days": {
                    "before": round(before_sf, 4) if before_sf is not None else None,
                    "after": round(concept.stability_fast_days, 4) if concept.stability_fast_days is not None else None,
                },
                "difficulty": {
                    "before": round(before_d, 4) if before_d is not None else None,
                    "after": round(concept.difficulty, 4) if concept.difficulty is not None else None,
                },
                "retrievability_before": matched["retrievability_before"],
                "elapsed_days": matched["elapsed_days"],
                "due_at": fmt_ts(concept.due_at) if concept.due_at else None,
            },
        }
        if new_state.topic_state(concept.topic) == "paused":
            out["notice"] = (
                f"Topic '{concept.topic}' is paused (excluded from global due/untested queues). "
                f"Run 'study.py topic --activate \"{concept.topic}\"' to resume."
            )
        return out


def cmd_topic(store_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    requested_state: str | None = None
    if args.focus:
        requested_state = "focus"
    elif args.activate:
        requested_state = "active"
    elif args.pause:
        requested_state = "paused"
    elif args.archive:
        requested_state = "archived"

    has_goal_change = args.goal is not None or bool(args.clear_goal)
    is_mutation = requested_state is not None or has_goal_change or bool(args.exclusive)

    if not is_mutation:
        if args.names:
            raise CliError(
                "MISSING_ARGS",
                "Specify a topic action (--focus, --activate/--resume, --pause, --archive, --goal, or --clear-goal), or omit names to list topics.",
                2,
            )
        events, warnings = load_raw_events(store_path)
        state = fold_events(events, warnings)
        if not args.store:
            import rubrics
            rubrics.add_to_queue(state, include_practice=True)
        now = utc_now()
        topics_list, archived_count, due_counts = collect_topic_summaries(
            state, now, include_archived=bool(args.include_archived)
        )
        return {
            "ok": True,
            "op": "topic",
            "as_of": fmt_ts(now),
            "topics": topics_list,
            "due_counts": due_counts,
            "archived_topics_count": archived_count,
        }

    if not args.names:
        raise CliError("MISSING_ARGS", "Topic mutation requires at least one topic name.", 2)
    if args.exclusive and requested_state != "focus":
        raise CliError("INVALID_ARG", "--exclusive can only be used with --focus.", 2)
    if args.goal is not None and args.clear_goal:
        raise CliError("INVALID_ARG", "Cannot pass both --goal and --clear-goal.", 2)
    if has_goal_change and len(args.names) != 1:
        raise CliError("INVALID_ARG", "--goal and --clear-goal apply to exactly one topic.", 2)
    if args.goal is not None and not args.goal.strip():
        raise CliError("INVALID_ARG", "--goal cannot be blank; use --clear-goal to remove a goal.", 2)

    cleaned_names: list[str] = []
    seen_keys: set[str] = set()
    for raw in args.names:
        c_name = clean_display_topic(raw)
        if not c_name:
            raise CliError("INVALID_ARG", "Topic name cannot be blank.", 2)
        k = normalize_text(c_name)
        if k not in seen_keys:
            seen_keys.add(k)
            cleaned_names.append(c_name)

    with store_lock(store_path):
        events, warnings = load_raw_events(store_path, writing=True)
        now = monotonic_now(events)
        state = fold_events(events, warnings)

        if not args.store:
            import rubrics
            rubrics.add_to_queue(state, include_practice=True)
        all_summaries, _, _ = collect_topic_summaries(state, now, include_archived=True)
        known_by_key = {row["topic_key"]: row for row in all_summaries}

        changes: list[dict[str, Any]] = []
        created_topics: list[str] = []
        resumed_backlog: dict[str, int] = {}
        effective_changes: list[dict[str, Any]] = []
        topic_notices: list[str] = []

        for name in cleaned_names:
            key = normalize_text(name)
            existing = known_by_key.get(key)
            if existing is None:
                if requested_state in {"focus", "active"}:
                    created_topics.append(name)
                    q_toks = topic_tokens(name)
                    near = [
                        row["topic"]
                        for row in all_summaries
                        if row["topic_key"] != key
                        and (
                            slugify(row["topic"]) == slugify(name)
                            or key in row["topic_key"]
                            or row["topic_key"] in key
                            or jaccard(q_toks, topic_tokens(row["topic"])) >= 0.5
                        )
                    ]
                    if near:
                        topic_notices.append(
                            f"Created new topic '{name}'; similar existing topic(s) found: {', '.join(near[:3])}."
                        )
                else:
                    q_toks = topic_tokens(name)
                    scored = sorted(
                        all_summaries,
                        key=lambda row: (
                            1.0 if key in row["topic_key"] or row["topic_key"] in key else jaccard(q_toks, topic_tokens(row["topic"]))
                        ),
                        reverse=True,
                    )
                    cands = [
                        {"topic": row["topic"], "state": row["state"], "total": row["total"]}
                        for row in scored[:3]
                        if (key in row["topic_key"] or row["topic_key"] in key or jaccard(q_toks, topic_tokens(row["topic"])) > 0)
                    ]
                    raise CliError(
                        "TOPIC_NOT_FOUND",
                        f"No existing topic matches '{name}' exactly.",
                        3,
                        candidates=cands,
                        hint="Pass the exact topic name from 'study.py topic'.",
                    )

            prev_state = existing["state"] if existing else "active"
            prev_goal = (existing["goal"] or "") if existing else ""
            next_state = requested_state if requested_state is not None else prev_state
            next_goal = "" if args.clear_goal else (args.goal.strip() if args.goal is not None else prev_goal)
            display = existing["topic"] if existing is not None else name

            ch_item: dict[str, Any] = {"topic": display}
            if requested_state is not None:
                ch_item["state"] = next_state
            if args.clear_goal:
                ch_item["goal"] = ""
            elif args.goal is not None:
                ch_item["goal"] = next_goal
            changes.append(ch_item)

            if existing is None or next_state != prev_state or next_goal != prev_goal:
                effective_changes.append({"topic": display, "from_state": prev_state if existing else None, "to_state": next_state, "goal": next_goal or None})
                if existing is not None and prev_state in {"paused", "archived"} and next_state in {"focus", "active"}:
                    resumed_backlog[display] = existing["due"]

        demoted_focus: list[str] = []
        if args.exclusive:
            target_keys = {normalize_text(n) for n in cleaned_names}
            for row in all_summaries:
                if row["state"] == "focus" and row["topic_key"] not in target_keys:
                    demoted_focus.append(row["topic"])

        if args.eid and args.eid in state.events_by_id:
            prev = state.events_by_id[args.eid]
            if args.eid in state.retracted_eids:
                raise CliError("EID_CONFLICT", f"Event ID {args.eid} was retracted and cannot be reused.", 3)
            if prev.get("op") != "topic.set":
                raise CliError("EID_CONFLICT", f"Event ID {args.eid} already exists for another operation.", 3)
            candidate_ev: dict[str, Any] = {"eid": args.eid, "ts": fmt_ts(now), "op": "topic.set", "changes": changes}
            if args.exclusive:
                candidate_ev["exclusive_focus"] = True
            if payload_fingerprint(prev) != payload_fingerprint(candidate_ev):
                raise CliError("EID_CONFLICT", f"Event ID {args.eid} already exists with different payload.", 3)
            topics_list, archived_count, due_counts = collect_topic_summaries(state, now, include_archived=bool(args.include_archived))
            return {
                "ok": True,
                "op": "topic",
                "eid": prev["eid"],
                "deduplicated": True,
                "as_of": fmt_ts(now),
                "changed": [],
                "topics": topics_list,
                "due_counts": due_counts,
                "archived_topics_count": archived_count,
            }

        if not effective_changes and not demoted_focus:
            topics_list, archived_count, due_counts = collect_topic_summaries(state, now, include_archived=bool(args.include_archived))
            return {
                "ok": True,
                "op": "topic",
                "as_of": fmt_ts(now),
                "noop": True,
                "changed": [],
                "topics": topics_list,
                "due_counts": due_counts,
                "archived_topics_count": archived_count,
            }

        ev: dict[str, Any] = {
            "eid": args.eid or f"e_{uuid.uuid4().hex[:8]}",
            "ts": fmt_ts(now),
            "op": "topic.set",
            "changes": changes,
        }
        if args.exclusive:
            ev["exclusive_focus"] = True

        saved, dedup = append_event(store_path, ev, events, state.retracted_eids, auto_eid=(args.eid is None))
        if not dedup:
            events.append(saved)
        new_state = fold_events(events, warnings)
        if not args.store:
            rubrics.add_to_queue(new_state, include_practice=True)
        topics_list, archived_count, due_counts = collect_topic_summaries(
            new_state, now, include_archived=bool(args.include_archived)
        )
        out: dict[str, Any] = {
            "ok": True,
            "op": "topic",
            "eid": saved["eid"],
            "deduplicated": dedup,
            "as_of": fmt_ts(now),
            "changed": [] if dedup else effective_changes,
            "topics": topics_list,
            "due_counts": due_counts,
            "archived_topics_count": archived_count,
        }
        if not dedup:
            if created_topics:
                out["created_topics"] = created_topics
            if demoted_focus:
                out["demoted_focus"] = demoted_focus
            if resumed_backlog:
                out["resumed_due_backlog"] = resumed_backlog
            if topic_notices:
                out["notice"] = " ".join(topic_notices)
        return out


def cmd_pref(store_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    if args.remove and args.retention is not None:
        raise CliError("INVALID_ARG", "Cannot combine --remove with --retention; run them separately.", 2)
    if args.retention is not None and not (0.70 <= args.retention <= 0.97):
        raise CliError("INVALID_ARG", "--retention must be between 0.70 and 0.97", 2)
    mutating = args.set or args.remove or args.retention is not None
    with store_lock(store_path) if mutating else nullcontext():
        events, warnings = load_raw_events(store_path, writing=bool(mutating))
        now = monotonic_now(events)
        state = fold_events(events, warnings)
        if args.set or args.retention is not None:
            ev: dict[str, Any] = {
                "eid": args.eid or f"e_{uuid.uuid4().hex[:8]}",
                "ts": fmt_ts(now),
                "op": "pref.set",
                "topic": args.topic or "",
                "value": args.set or "",
            }
            if args.retention is not None:
                ev["retention"] = args.retention
            saved, dedup = append_event(store_path, ev, events, state.retracted_eids, auto_eid=(args.eid is None))
            if not dedup:
                events.append(saved)
        elif args.remove:
            ev = {
                "eid": args.eid or f"e_{uuid.uuid4().hex[:8]}",
                "ts": fmt_ts(now),
                "op": "pref.remove",
                "topic": args.topic or "",
                "value": args.remove,
            }
            saved, dedup = append_event(store_path, ev, events, state.retracted_eids, auto_eid=(args.eid is None))
            if not dedup:
                events.append(saved)
        state = fold_events(events, warnings)
        return {
            "ok": True,
            "op": "pref",
            "as_of": fmt_ts(now),
            "desired_retention": state.desired_retention,
            "preferences": state.preferences,
        }


def cmd_retract(store_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    with nullcontext() if args.dry_run else store_lock(store_path):
        events, warnings = load_raw_events(store_path, writing=not args.dry_run)
        now = monotonic_now(events)
        state = fold_events(events, warnings)
        if args.event_id not in state.events_by_id:
            raise CliError("EVENT_NOT_FOUND", f"No event found with id '{args.event_id}'.", 3)
        ev = {
            "eid": args.eid or f"e_{uuid.uuid4().hex[:8]}",
            "ts": fmt_ts(now),
            "op": "retract",
            "target_eid": args.event_id,
            "reason": args.reason,
        }
        if args.event_id in state.retracted_eids:
            # Allow only an idempotent retry of an existing active retraction; block stacking a second retraction.
            if args.eid and args.eid in state.events_by_id:
                prev = state.events_by_id[args.eid]
                if args.eid not in state.retracted_eids and payload_fingerprint(prev) == payload_fingerprint(ev):
                    return {"ok": True, "op": "retract", "eid": prev["eid"], "deduplicated": True, "target_eid": args.event_id}
                raise CliError("EID_CONFLICT", f"Event ID {args.eid} conflicts with existing event.", 3)
            if args.eid is None:
                fp = payload_fingerprint(ev)
                for prev in reversed(events):
                    if prev["eid"] in state.retracted_eids:
                        continue
                    if prev.get("op") == "retract":
                        if abs((now - parse_ts(prev["ts"])).total_seconds()) <= 60 and payload_fingerprint(prev) == fp:
                            return {"ok": True, "op": "retract", "eid": prev["eid"], "deduplicated": True, "target_eid": args.event_id}
                        break
            raise CliError(
                "RETRACT_CONFLICT",
                f"Event '{args.event_id}' is already retracted.",
                3,
                hint="Retract the retraction event itself to restore it.",
            )

        prospective = fold_events([*events, ev], warnings, preview_retraction=True)
        seen_retract_targets: set[str] = set()
        for pe in [*events, ev]:
            if pe["eid"] in prospective.retracted_eids:
                continue
            if pe.get("op") == "retract" and pe.get("target_eid"):
                tgt = str(pe["target_eid"])
                if tgt in seen_retract_targets:
                    raise CliError(
                        "RETRACT_CONFLICT",
                        f"Retracting '{args.event_id}' would leave multiple active retractions targeting '{tgt}'.",
                        3,
                        hint="Retract duplicate retractions in order before restoring.",
                    )
                seen_retract_targets.add(tgt)
        applied_eids = {h["eid"] for c in prospective.concepts.values() for h in c.history}
        for pe in events:
            if pe["eid"] in prospective.retracted_eids:
                continue
            if ((pe.get("op") == "concept.ask" and pe.get("cid") not in prospective.concepts)
                    or (pe.get("op") == "concept.review" and pe.get("ask_id") in prospective.retracted_eids)):
                raise CliError("RETRACT_CONFLICT", f"Retract dependent event {pe['eid']} first.", 3)
            if pe.get("op") in {"concept.learn", "concept.review"} and pe["eid"] not in applied_eids:
                raise CliError(
                    "RETRACT_CONFLICT",
                    f"Retracting '{args.event_id}' would orphan active event '{pe['eid']}' for concept '{pe.get('cid')}'.",
                    3,
                    hint="Retract dependent events first.",
                )
        seen_slugs: set[str] = set()
        seen_pairs: set[tuple[str, str]] = set()
        for c in prospective.concepts.values():
            if c.archived:
                continue
            s_norm = normalize_text(c.slug)
            pair = (normalize_text(c.topic), normalize_text(c.title))
            if s_norm in seen_slugs or pair in seen_pairs:
                raise CliError(
                    "RETRACT_CONFLICT",
                    f"Retracting '{args.event_id}' would create duplicate active concept '{c.slug}'.",
                    3,
                    hint="Archive or rename the conflicting concept before retracting.",
                )
            seen_slugs.add(s_norm)
            seen_pairs.add(pair)

        if args.dry_run:
            return {"ok": True, "op": "retract", "dry_run": True, "target_eid": args.event_id, "reason": args.reason}
        if not args.yes:
            raise CliError("CONFIRM_REQUIRED", "Retracting an event requires --yes (or pass --dry-run).", 2)
        saved, dedup = append_event(store_path, ev, events, state.retracted_eids, auto_eid=(args.eid is None))
        return {"ok": True, "op": "retract", "eid": saved["eid"], "deduplicated": dedup, "target_eid": args.event_id}


def cmd_import(store_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    if args.source:
        src = Path(args.source).expanduser()
    else:
        sources = legacy_sources(store_path, bool(args.store))
        if len(sources) > 1:
            raise CliError("AMBIGUOUS_SOURCE", "Multiple legacy databases found. Choose one with import --from PATH.",
                           sources=[str(path) for path in sources])
        src = sources[0] if sources else store_path.parent / "study.db"
    try:
        res = import_from_sqlite(src, store_path, dry_run=args.dry_run)
    except (IndexError, TypeError, AttributeError, ValueError, OverflowError) as exc:
        raise CliError("IMPORT_ERROR", f"Invalid legacy database or event data: {exc}", 3) from exc
    return {"ok": True, "op": "import", **res}


def format_human(payload: dict[str, Any]) -> str:
    if not payload.get("ok"):
        err = payload.get("error", {})
        lines = [f"Error [{err.get('code')}]: {err.get('message')}"]
        if err.get("candidates"):
            for c in err["candidates"]:
                if "id" in c:
                    lines.append(f"  - {c['id']} ({c['slug']}): {c['title']}")
                elif "topic" in c:
                    lines.append(f"  - {c['topic']} (state={c['state']}, total={c['total']})")
                else:
                    lines.append(f"  - {c}")
        if err.get("hint"):
            lines.append(f"Hint: {err['hint']}")
        return "\n".join(lines)

    op = payload.get("op")
    if op == "status" and "next" not in payload:
        lines = [f"Study Status ({payload['as_of']}): {payload['total_concepts']} concepts, {payload['due_total']} due"]
        for source in payload.get("legacy_sources", []):
            lines.append(f"Legacy database found (not imported). Preview with {source['dry_run_command']}")
            lines.append(f"Import with {source['import_command']}")
        if payload.get("topic"):
            matched_topics = payload.get("matched_topics", [])
            if matched_topics:
                for t in matched_topics:
                    goal_str = f" | goal: {t['goal']}" if t.get("goal") else ""
                    lines.append(f"  [MATCHED {t['state'].upper()}] {t['topic']}: {t['total']} concepts, {t['due']} due{goal_str}")
            else:
                lines.append(f"  [TOPIC '{payload['topic']}'] not tracked")
            for c in payload.get("topic_concepts", []):
                lines.append(f"  [CONCEPT {c['band']} R={c['retrievability']}] {c['id']} ({c['slug']}): {c['title']}")
        for t in payload.get("topics", []):
            goal_str = f" | goal: {t['goal']}" if t.get("goal") else ""
            lines.append(f"  [{t['state'].upper()}] {t['topic']}: {t['total']} concepts, {t['due']} due{goal_str}")
        for c in payload.get("due", []):
            lines.append(f"  [DUE R={c['retrievability']} {c['band']}] {c['id']} ({c['slug']}): {c['title']}")
        for c in payload.get("untested", []):
            lines.append(f"  [NEW {c['band']}] {c['id']} ({c['slug']}): {c['title']}")
        return "\n".join(lines)
    if op == "topic":
        lines = [f"Topics ({payload['as_of']}): {len(payload.get('topics', []))} shown, {payload.get('archived_topics_count', 0)} archived"]
        for t in payload.get("topics", []):
            goal_str = f" | goal: {t['goal']}" if t.get("goal") else ""
            lines.append(f"  [{t['state'].upper()}] {t['topic']}: {t['total']} total, {t['due']} due, {t['untested']} untested{goal_str}")
        return "\n".join(lines)
    return json.dumps(payload, indent=2, ensure_ascii=False)


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, allow_abbrev=False, **kwargs)

    def error(self, message):
        raise CliError("INVALID_ARG", message, 2, hint=f"See {self.prog} --help.")


def nonnegative(raw: str) -> int:
    number = int(raw)
    if number < 0:
        raise argparse.ArgumentTypeError("expected a nonnegative integer")
    return number


def build_parser() -> argparse.ArgumentParser:
    p = Parser(prog="study.py", description="Study Mode FSRS-7 event-sourced memory CLI.")
    p.add_argument("--store", help="Path to events.jsonl (default: $STUDY_MODE_HOME/events.jsonl)")
    output = p.add_mutually_exclusive_group()
    output.add_argument("--json", dest="force_json", action="store_true", help="Force JSON output")
    output.add_argument("--human", action="store_true", help="Human-readable output")
    sub = p.add_subparsers(dest="cmd", required=True)

    lookup = sub.add_parser("lookup", help="Read only the lifecycle state of an exact topic")
    lookup.add_argument("--topic", required=True)

    s = sub.add_parser("status", help="Session bootstrap: preferences, due queue (lowest R first), topic concepts")
    scope = s.add_mutually_exclusive_group()
    scope.add_argument("--topic")
    scope.add_argument("--only-topic", help="Limit all queues and counts to one exact topic")
    s.add_argument("--brief", action="store_true",
                   help="Read counts, open questions and one due target without an open question. Use --only-topic for lesson gaps.")
    s.add_argument("--rubrics-only", action="store_true", help="Only scheduled lesson cards, excluding standalone items")
    s.add_argument("--due-limit", type=nonnegative, default=5,
                   help="Queue rows or pending questions in brief mode (default 5). Use 0 for counts without questions.")
    s.add_argument("--topic-limit", type=nonnegative, default=20, help="Topic cards or recent gaps (default 20)")

    f = sub.add_parser("find", help="Inspect one concept by ID/slug or search")
    f.add_argument("query", nargs="?")
    f.add_argument("--topic")
    f.add_argument("--history", type=nonnegative, default=5, help="Latest events (default 5, 0 omits history)")
    f.add_argument("--limit", type=nonnegative, default=10)
    view = f.add_mutually_exclusive_group()
    view.add_argument("--include-archived", action="store_true")
    view.add_argument("--front", action="store_true", help="Only approved front resources for an exact active card ID")

    l = sub.add_parser("learn", help="Update an existing card. Use enroll for new cards.")
    l.add_argument("--revision", help="metadata_revision from find CARD_ID. Required to replace or clear existing metadata.")
    l.add_argument("--legacy-create", action="store_true",
                   help="Explicit compatibility option for legacy ungraded records only")
    l.add_argument("--id", help="Existing concept ID/slug to update")
    l.add_argument("--topic")
    l.add_argument("--title")
    l.add_argument("--slug")
    l.add_argument("--summary")
    l.add_argument("--evidence")
    l.add_argument("--next-step")
    l.add_argument("--misconception", action="append", default=[])
    l.add_argument("--resolve-misconception", action="append", default=[])
    l.add_argument("--alias", action="append", default=[])
    l.add_argument("--allow-similar", action="store_true")
    l_arch = l.add_mutually_exclusive_group()
    l_arch.add_argument("--archive", action="store_true")
    l_arch.add_argument("--unarchive", action="store_true")
    l.add_argument("--activate-topic", action="store_true", help="Activate a paused or archived topic before creating/updating in it")
    l.add_argument("--eid", help="Optional caller idempotency key")

    enroll = sub.add_parser("enroll", help="Personalize a matching rubric (scheduled at 5) or schedule a standalone note in 24 hours")
    for key in ("topic", "title", "understanding", "recall", "eid"):
        enroll.add_argument("--" + key, required=True)
    enroll.add_argument("--level", type=int, choices=range(1, 6), required=True)
    for command in (enroll, l):
        command.add_argument("--confirmed", action="store_true", help="Learner approved this exact item or metadata edit")
        content = command.add_mutually_exclusive_group()
        if command is l:
            content.add_argument("--add-resource", metavar="JSON|@FILE",
                                 help="Append one resource to an exact card ID without copying its back. Requires --confirmed and --eid.")
        content.add_argument("--metadata-json", metavar="JSON|@FILE",
                             help="Replace card metadata (64 KiB, {} clears). Optional resources array with "
                                  "type, author (learner/tutor), side (front/back, default back). Requires --confirmed.")
    enroll.add_argument("--summary", help="Optional approved edit, preserving the original separately")
    enroll.set_defaults(id=None, slug=None, evidence=None, next_step=None, misconception=None,
                        resolve_misconception=None, alias=None, archive=False, unarchive=False,
                        activate_topic=False, allow_similar=False)

    ask = sub.add_parser("ask", help="Remember an unanswered question on a due card")
    for field in ("id", "prompt", "eid"):
        ask.add_argument("--" + field, required=True)
    ask.add_argument("--hints", type=int, default=0)
    ask.add_argument("--replace", help="Previous ask ID when updating a hint count or changing questions")

    r = sub.add_parser("review", help="Grade a retrieval attempt and advance FSRS-7 DSR")
    r.add_argument("--id", required=True, help="Existing concept ID or slug")
    r.add_argument("--ask-id", help="Use a pending question once, restoring its prompt and assistance")
    r.add_argument("--topic")
    r.add_argument("--grade", required=True, choices=tuple(GRADES.keys()))
    r.add_argument("--level", type=int, choices=range(6), help="Demonstrated level after a missed rubric check")
    r.add_argument("--depth", required=True, choices=DEPTHS)
    r.add_argument("--hints", type=int, default=0)
    r.add_argument("--told", action="store_true")
    r.add_argument("--prompt", help="Actual question text, needed for solid and mastered credit")
    r.add_argument("--evidence", required=True)
    r.add_argument("--next-step")
    r.add_argument("--misconception", action="append", default=[])
    r.add_argument("--resolve-misconception", action="append", default=[])
    r.add_argument("--reply-seconds", type=nonnegative)
    r.add_argument("--eid", help="Optional caller idempotency key")

    tp = sub.add_parser("topic", help="List topics/goals or set topic state (focus, active, paused, archived)")
    tp.add_argument("names", nargs="*", help="Exact topic name(s) to update; omit to list topics")
    tp_state = tp.add_mutually_exclusive_group()
    tp_state.add_argument("--focus", action="store_true", help="Pin topic(s) to top of due/untested queues")
    tp_state.add_argument("--activate", "--resume", dest="activate", action="store_true", help="Set topic(s) to standard active retention")
    tp_state.add_argument("--pause", action="store_true", help="Pause topic(s) from global due/untested queues without archiving concepts")
    tp_state.add_argument("--archive", action="store_true", help="Retire topic(s) from global views and block mutations until reactivated")
    tp.add_argument("--exclusive", action="store_true", help="With --focus, demote other focused topics to active")
    tp.add_argument("--goal", help="Set a 1-line learning goal for a single topic")
    tp.add_argument("--clear-goal", action="store_true", help="Clear the learning goal for a single topic")
    tp.add_argument("--include-archived", action="store_true", help="Include archived topics in output")
    tp.add_argument("--eid", help="Optional caller idempotency key")

    pr = sub.add_parser("pref", help="Read or update learner preferences and desired retention")
    pr_act = pr.add_mutually_exclusive_group()
    pr_act.add_argument("--set")
    pr_act.add_argument("--remove")
    pr.add_argument("--topic")
    pr.add_argument("--retention", type=float)
    pr.add_argument("--eid")

    rt = sub.add_parser("retract", help="Retract an erroneous event and replay FSRS-7 state")
    rt.add_argument("--event-id", required=True)
    rt.add_argument("--reason", required=True)
    rt.add_argument("--dry-run", action="store_true")
    rt.add_argument("--yes", action="store_true")
    rt.add_argument("--eid")

    im = sub.add_parser("import", help="Append legacy study.db events to this store. Use --dry-run for a read-only preview.")
    im.add_argument("--from", dest="source", help="Path to SQLite study.db")
    im.add_argument("--dry-run", action="store_true")

    return p


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    use_json = "--json" in argv or not ("--human" in argv or sys.stdout.isatty())

    dispatch = {
        "lookup": cmd_lookup,
        "status": cmd_status,
        "find": cmd_find,
        "learn": cmd_learn,
        "ask": cmd_ask,
        "enroll": cmd_enroll,
        "review": cmd_review,
        "topic": cmd_topic,
        "pref": cmd_pref,
        "retract": cmd_retract,
        "import": cmd_import,
    }
    try:
        args = build_parser().parse_args(argv)
        store_path = Path(args.store).expanduser() if args.store else default_store_path()
        import rubrics
        if not args.store and args.cmd in ("ask", "review", "learn") and rubrics.is_card(args.id):
            result = rubrics.mutate(args)
        elif not args.store and args.cmd == "enroll" and rubrics.matches(args.topic, args.title):
            result = rubrics.attach_note(args)
        elif (not args.store and args.cmd == "learn" and args.legacy_create and args.topic and args.title
              and rubrics.matches(args.topic, args.title)):
            raise CliError("LESSON_SKILL", "This skill already has a rubric card.", 3)
        else:
            result = dispatch[args.cmd](store_path, args)
        print(json.dumps(result, ensure_ascii=False) if use_json else format_human(result))
        return 0
    except CliError as err:
        payload = {"ok": False, "error": {"code": err.code, "message": err.message, **err.extra}}
        print(json.dumps(payload, ensure_ascii=False) if use_json else format_human(payload))
        return err.exit_code
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        payload = {"ok": False, "error": {"code": "STORAGE_ERROR", "message": str(exc)}}
        print(json.dumps(payload, ensure_ascii=False) if use_json else format_human(payload))
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
