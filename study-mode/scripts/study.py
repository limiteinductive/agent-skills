#!/usr/bin/env python3
"""Zero-dependency Study Mode CLI with append-only events.jsonl and exact upstream FSRS-7 DSR replay."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import os
import re
import sqlite3
import sys
import tempfile
import unicodedata
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

# Official FSRS-7 default population weights (34 parameters, open-spaced-repetition/fsrs-rs).
FSRS7_W: tuple[float, ...] = (
    0.1104, 2.2395, 3.9221, 11.7841, 6.1686, 0.6457, 3.6807, 1.9795, 0.0, 1.3826,
    0.7024, 0.5999, 0.8146, 0.6398, 1.0, 1.3207, 0.6707, 3.8668, 0.4416, 0.0934,
    1.8631, 0.6162, 1.0869, 0.1567, 0.0801, 0.2421, 0.9464, 0.1433, 0.7145, 0.0,
    0.5667, 0.3734, 0.5333, 0.3048,
)
ALGORITHM_VERSION = "fsrs-7-v1"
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
    codex = os.environ.get("CODEX_HOME")
    base = Path(codex).expanduser() if codex else Path.home() / ".codex"
    return base / "study-mode"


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


def _fsrs7_fast_recall(t: float, s_fast: float) -> float:
    t = max(0.0, t)
    s_fast = clamp(s_fast, S_MIN, S_MAX)
    decay1_mag = clamp(FSRS7_W[23] * (s_fast ** (FSRS7_W[33] - 0.3)), 0.01, 0.95)
    decay1 = -decay1_mag
    factor1 = math.exp(min(math.log(FSRS7_W[25]) / decay1, 60.0)) - 1.0
    return (1.0 + factor1 * (t / s_fast)) ** decay1


def fsrs7_retrievability(t: float, s: float, s_fast: float, d: float) -> float:
    t = max(0.0, t)
    s = max(S_MIN, s)
    s_fast = max(S_MIN, s_fast)
    d = clamp(d, D_MIN, D_MAX)

    r1 = _fsrs7_fast_recall(t, s_fast)

    decay2 = -clamp(FSRS7_W[24], 0.01, 0.95)
    factor2 = (FSRS7_W[26] ** (1.0 / decay2)) - 1.0
    d_timescale = math.exp((d - 5.0) * (FSRS7_W[32] - 0.3))
    r2 = (1.0 + factor2 * d_timescale * (t / s)) ** decay2

    weight1 = FSRS7_W[27] * (s_fast ** (-FSRS7_W[29]))
    weight2 = FSRS7_W[28] * (s ** FSRS7_W[30]) * math.exp((d - 5.0) * (FSRS7_W[31] - 0.5))
    retention = (weight1 * r1 + weight2 * r2) / max(weight1 + weight2, 1e-9)
    return retention * (1.0 - 2e-5) + 1e-5


def fsrs7_interval_days(s: float, s_fast: float, d: float, desired_retention: float = DEFAULT_RETENTION) -> float:
    dr = clamp(desired_retention, 0.0001, 0.9999)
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
    qualifying_high_depth_times: list[datetime] = field(default_factory=list)
    history: list[dict[str, Any]] = field(default_factory=list)

    @property
    def stage(self) -> str:
        if self.review_count == 0:
            return "introduced"
        spaced_transfer = (
            len(self.qualifying_high_depth_times) >= 2
            and (self.qualifying_high_depth_times[-1] - self.qualifying_high_depth_times[0]) >= timedelta(hours=24)
        )
        if (
            spaced_transfer
            and (self.stability_days or 0.0) >= 7.0
            and self.last_effective_grade != 1
            and not self.active_misconceptions
        ):
            return "mastered"
        return "practiced"

    def live_retrievability(self, now: datetime) -> float | None:
        if self.stability_days is None or self.stability_fast_days is None or self.difficulty is None or self.last_review_at is None:
            return None
        elapsed = max(0.0, (now - self.last_review_at).total_seconds() / 86400.0)
        return round(fsrs7_retrievability(elapsed, self.stability_days, self.stability_fast_days, self.difficulty), 4)

    def to_summary(self, now: datetime) -> dict[str, Any]:
        return {
            "id": self.cid,
            "slug": self.slug,
            "topic": self.topic,
            "title": self.title,
            "stage": self.stage,
            "archived": self.archived,
            "review_count": self.review_count,
            "lapse_count": self.lapse_count,
            "stability_days": round(self.stability_days, 4) if self.stability_days is not None else None,
            "stability_fast_days": round(self.stability_fast_days, 4) if self.stability_fast_days is not None else None,
            "difficulty": round(self.difficulty, 4) if self.difficulty is not None else None,
            "retrievability": self.live_retrievability(now),
            "due_at": fmt_ts(self.due_at) if self.due_at else None,
            "active_misconceptions": self.active_misconceptions,
            "next_step": self.next_step or None,
        }


@dataclass
class StoreState:
    concepts: dict[str, ConceptState] = field(default_factory=dict)
    preferences: list[dict[str, str]] = field(default_factory=list)
    desired_retention: float = DEFAULT_RETENTION
    events_by_id: dict[str, dict[str, Any]] = field(default_factory=dict)
    retracted_eids: set[str] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)


def load_raw_events(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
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
        if not raw_line.endswith(b"\n"):
            warnings.append(f"Ignored unterminated trailing line {lineno} in {path}")
            continue
        try:
            obj = json.loads(raw_line.decode("utf-8"))
        except Exception as exc:
            warnings.append(f"Ignored malformed JSON on line {lineno}: {exc}")
            continue
        if isinstance(obj, dict) and obj.get("eid"):
            eid = str(obj["eid"])
            if eid not in seen_eids:
                seen_eids.add(eid)
                ordered.append((parse_ts(obj.get("ts")), lineno, obj))
    ordered.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in ordered], warnings


def _reschedule_all(state: StoreState) -> None:
    for c in state.concepts.values():
        if c.stability_days is not None and c.stability_fast_days is not None and c.difficulty is not None and c.last_review_at is not None:
            ivl = fsrs7_interval_days(c.stability_days, c.stability_fast_days, c.difficulty, state.desired_retention)
            if (c.last_effective_grade or 0) >= 3:
                ivl = max(1.0, ivl)
            c.due_at = c.last_review_at + timedelta(days=ivl)


def fold_events(events: list[dict[str, Any]], warnings: list[str] | None = None) -> StoreState:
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
                c.updated_at = ts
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
            c.history.append({"eid": eid, "op": op, "ts": fmt_ts(ts), "summary": ev.get("summary") or ""})
        elif op == "concept.review":
            cid = ev["cid"]
            c = state.concepts.get(cid)
            if c is None:
                continue
            raw_g = GRADES.get(str(ev.get("grade", "good")).lower(), 3)
            hints = int(ev.get("hints", 0))
            depth = str(ev.get("depth", "recall")).lower()
            told = bool(ev.get("told", False))
            eff_g, cap_reason = cap_grade(raw_g, hints, depth, told)
            s_new, sf_new, d_new, r_before, elapsed, due_at = fsrs7_step(
                c.stability_days, c.stability_fast_days, c.difficulty, c.last_review_at, ts, eff_g, state.desired_retention
            )
            c.stability_days = s_new
            c.stability_fast_days = sf_new
            c.difficulty = d_new
            c.review_count += 1
            if eff_g == 1:
                c.lapse_count += 1
            c.last_review_at = ts
            c.due_at = due_at
            c.last_effective_grade = eff_g
            c.updated_at = ts
            if hints == 0 and not told and eff_g >= 3 and depth in HIGH_DEPTHS:
                c.qualifying_high_depth_times.append(ts)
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


def _same_dedup_scope(prev: dict[str, Any], ev: dict[str, Any]) -> bool:
    if "cid" in ev:
        return prev.get("cid") == ev["cid"]
    if str(ev.get("op", "")).startswith("pref."):
        return str(prev.get("op", "")).startswith("pref.")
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
            # Truncate incomplete torn trailing line so it is never resurrected as valid JSON.
            last_nl = raw.rfind(b"\n")
            os.truncate(str(path), last_nl + 1 if last_nl >= 0 else 0)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        _write_all(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)
    return ev, False


# --- Concept Resolution ---

def candidate_brief(c: ConceptState) -> dict[str, Any]:
    return {"id": c.cid, "slug": c.slug, "topic": c.topic, "title": c.title, "archived": c.archived}


def resolve_concept(state: StoreState, ref: str, topic: str | None = None, include_archived: bool = False) -> ConceptState:
    needle = normalize_text(ref)
    if not needle:
        raise CliError("INVALID_ARG", "Concept reference cannot be empty.", 2)

    pool = [c for c in state.concepts.values() if include_archived or not c.archived]
    if topic:
        t_norm = normalize_text(topic)
        pool = [c for c in pool if t_norm in normalize_text(c.topic)]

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
        hint="Use an exact --id/slug from candidates, or introduce it first with 'study learn'.",
    )


# --- Legacy SQLite Read-Only Import ---

def import_from_sqlite(sqlite_path: Path, store_path: Path, dry_run: bool = False) -> dict[str, Any]:
    if not sqlite_path.exists():
        raise CliError("SOURCE_NOT_FOUND", f"SQLite database not found: {sqlite_path}", 3)
    if store_path.exists() and os.path.samefile(sqlite_path, store_path):
        raise CliError("INVALID_ARG", "Source SQLite database and destination store cannot be the same file.", 2)
    uri = f"file:{sqlite_path}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
        try:
            concepts = conn.execute("SELECT * FROM concepts ORDER BY created_at, rowid").fetchall()
            events = conn.execute("SELECT * FROM events ORDER BY created_at, rowid").fetchall()
            prefs = conn.execute("SELECT * FROM preferences ORDER BY created_at, rowid").fetchall()
            misconceptions = conn.execute("SELECT * FROM misconceptions ORDER BY created_at, rowid").fetchall()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise CliError("IMPORT_ERROR", f"Failed to read SQLite database: {exc}", 3) from exc

    staged: list[tuple[datetime, int, int, dict[str, Any]]] = []
    seq = 0
    for p in prefs:
        ts = parse_ts(p["created_at"])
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
        known_cids: set[str] = set()
        used_slugs = set(existing_slugs)
        used_pairs = set(existing_pairs)
        for c in concepts:
            known_cids.add(c["id"])
            ts = parse_ts(c["created_at"])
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
                "slug": slug,
                "archived": is_archived,
                "misconceptions": misc_by_cid.get(c["id"], []),
            }))
            local_seq += 1

        for ev in events:
            if not ev["concept_id"] or ev["concept_id"] not in known_cids:
                continue
            ts = parse_ts(ev["created_at"])
            payload = json.loads(ev["payload_json"] or "{}")
            etype = (ev["event_type"] or "").lower()
            if etype == "review":
                recall = str(payload.get("recall_result") or payload.get("recallResult") or "").lower()
                if recall not in GRADES:
                    aq = payload.get("answer_quality", payload.get("answerQuality"))
                    if isinstance(aq, (int, float)):
                        recall = "again" if aq < 0.35 else "hard" if aq < 0.65 else "easy" if aq >= 0.9 else "good"
                    else:
                        recall = "good"
                depth = str(payload.get("retrieval_depth") or payload.get("retrievalDepth") or "recall").lower()
                if depth not in DEPTHS:
                    depth = "recall"
                hints = int(payload.get("hints_used", payload.get("hintsUsed", 0)) or 0)
                local_staged.append((ts, 2, local_seq, {
                    "eid": f"imp_ev_{ev['id']}",
                    "ts": fmt_ts(ts),
                    "op": "concept.review",
                    "cid": ev["concept_id"],
                    "grade": recall,
                    "depth": depth,
                    "hints": hints,
                    "told": False,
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

    imported_count = 0
    skipped_count = 0
    if not dry_run:
        with store_lock(store_path):
            if not store_path.exists():
                generated = _build_staged(set(), set())
                # Atomic initial migration: write to temp file + fsync + replace so interrupts never leave partial state.
                store_path.parent.mkdir(parents=True, exist_ok=True)
                fd, tmp_name = tempfile.mkstemp(prefix=".events.import.", dir=str(store_path.parent))
                try:
                    with os.fdopen(fd, "wb") as tf:
                        for ev in generated:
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
                imported_count = len(generated)
            else:
                existing, warnings = load_raw_events(store_path)
                st = fold_events(existing, warnings)
                existing_slugs = {normalize_text(c.slug) for c in st.concepts.values() if not c.archived}
                existing_pairs = {(normalize_text(c.topic), normalize_text(c.title)) for c in st.concepts.values() if not c.archived}
                generated = _build_staged(existing_slugs, existing_pairs)
                existing_ids = {e["eid"] for e in existing}
                for ev in generated:
                    if ev["eid"] in existing_ids:
                        skipped_count += 1
                    else:
                        saved, dedup = append_event(store_path, ev, existing, st.retracted_eids, auto_eid=False)
                        if dedup:
                            skipped_count += 1
                        else:
                            existing.append(saved)
                            existing_ids.add(saved["eid"])
                            imported_count += 1
    else:
        existing, warnings = load_raw_events(store_path)
        st = fold_events(existing, warnings)
        existing_slugs = {normalize_text(c.slug) for c in st.concepts.values() if not c.archived}
        existing_pairs = {(normalize_text(c.topic), normalize_text(c.title)) for c in st.concepts.values() if not c.archived}
        generated = _build_staged(existing_slugs, existing_pairs)
        existing_ids = {e["eid"] for e in existing}
        imported_count = sum(1 for e in generated if e["eid"] not in existing_ids)
        skipped_count = len(generated) - imported_count

    return {
        "source": str(sqlite_path),
        "store": str(store_path),
        "dry_run": dry_run,
        "imported_events": imported_count,
        "skipped_existing": skipped_count,
        "concepts_seen": len(concepts),
    }


def maybe_auto_import(store_path: Path) -> dict[str, Any] | None:
    if store_path.exists():
        return None
    legacy_db = store_path.parent / "study.db"
    if legacy_db.exists():
        return import_from_sqlite(legacy_db, store_path, dry_run=False)
    return None


# --- Commands ---

def cmd_status(store_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    imported = maybe_auto_import(store_path)
    events, warnings = load_raw_events(store_path)
    state = fold_events(events, warnings)
    now = utc_now()
    active = [c for c in state.concepts.values() if not c.archived]

    due: list[tuple[float, ConceptState]] = []
    untested: list[ConceptState] = []
    for c in active:
        if c.review_count == 0:
            untested.append(c)
            continue
        r = c.live_retrievability(now)
        if c.due_at is not None and c.due_at <= now:
            due.append((r if r is not None else 0.0, c))
    due.sort(key=lambda pair: (pair[0], pair[1].due_at or now))

    topic_concepts: list[dict[str, Any]] = []
    if args.topic:
        t_norm = normalize_text(args.topic)
        matched = [c for c in active if t_norm in normalize_text(c.topic)]
        matched.sort(key=lambda c: c.updated_at, reverse=True)
        topic_concepts = [c.to_summary(now) for c in matched[: args.topic_limit]]

    out: dict[str, Any] = {
        "ok": True,
        "op": "status",
        "as_of": fmt_ts(now),
        "store": str(store_path),
        "algorithm": ALGORITHM_VERSION,
        "desired_retention": state.desired_retention,
        "preferences": state.preferences,
        "total_concepts": len(active),
        "due_total": len(due),
        "due": [c.to_summary(now) for _, c in due[: args.due_limit]],
        "untested": [c.to_summary(now) for c in sorted(untested, key=lambda c: c.created_at)[: args.due_limit]],
    }
    if args.topic:
        out["topic"] = args.topic
        out["topic_concepts"] = topic_concepts
    if imported:
        out["auto_imported"] = imported
    if state.warnings:
        out["warnings"] = state.warnings
    return out


def cmd_find(store_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    maybe_auto_import(store_path)
    events, warnings = load_raw_events(store_path)
    state = fold_events(events, warnings)
    now = utc_now()

    if args.query:
        try:
            c = resolve_concept(state, args.query, topic=args.topic, include_archived=args.include_archived)
            detail = c.to_summary(now)
            detail["summary"] = c.summary
            detail["evidence"] = c.evidence
            detail["aliases"] = c.aliases
            detail["resolved_misconceptions"] = c.resolved_misconceptions
            detail["history"] = c.history[-args.history :]
            return {"ok": True, "op": "find", "as_of": fmt_ts(now), "exact": True, "concept": detail}
        except CliError as err:
            if err.code not in {"CONCEPT_NOT_FOUND", "AMBIGUOUS_CONCEPT"}:
                raise

    pool = [c for c in state.concepts.values() if args.include_archived or not c.archived]
    if args.topic:
        t_norm = normalize_text(args.topic)
        pool = [c for c in pool if t_norm in normalize_text(c.topic)]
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
        matches = [c.to_summary(now) for _, c in scored[: args.limit]]
    else:
        pool.sort(key=lambda c: c.updated_at, reverse=True)
        matches = [c.to_summary(now) for c in pool[: args.limit]]

    return {"ok": True, "op": "find", "as_of": fmt_ts(now), "exact": False, "count": len(matches), "concepts": matches}


def _build_learn_event(args: argparse.Namespace, cid: str, slug: str, now: datetime) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "eid": args.eid or f"e_{uuid.uuid4().hex[:8]}",
        "ts": fmt_ts(now),
        "op": "concept.learn",
        "cid": cid,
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
    return ev


def _validate_non_blank(name: str, value: str | None) -> None:
    if value is not None and not value.strip():
        raise CliError("INVALID_ARG", f"--{name} cannot be blank.", 2)


def _resolve_for_learn(state: StoreState, ref: str, *, unarchive: bool) -> ConceptState:
    if unarchive:
        archived_only = StoreState(concepts={k: v for k, v in state.concepts.items() if v.archived})
        try:
            return resolve_concept(archived_only, ref, topic=None, include_archived=True)
        except CliError as err:
            if err.code != "CONCEPT_NOT_FOUND":
                raise
        return resolve_concept(state, ref, topic=None, include_archived=True)
    try:
        return resolve_concept(state, ref, topic=None, include_archived=False)
    except CliError as err:
        if err.code != "CONCEPT_NOT_FOUND":
            raise
    return resolve_concept(state, ref, topic=None, include_archived=True)


def cmd_learn(store_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    maybe_auto_import(store_path)
    _validate_non_blank("topic", args.topic)
    _validate_non_blank("title", args.title)
    _validate_non_blank("slug", args.slug)
    with store_lock(store_path):
        events, warnings = load_raw_events(store_path)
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
            candidate_ev = _build_learn_event(args, prev_cid, args.slug or prev_slug, now)
            if payload_fingerprint(candidate_ev) != payload_fingerprint(prev):
                raise CliError("EID_CONFLICT", f"Event ID {args.eid} already exists with different payload.", 3)
            return {
                "ok": True,
                "op": "learn",
                "eid": prev["eid"],
                "deduplicated": True,
                "as_of": fmt_ts(now),
                "concept": state.concepts[prev_cid].to_summary(now),
            }

        if args.id:
            target = _resolve_for_learn(state, args.id, unarchive=bool(args.unarchive))
            cid = target.cid
            slug = normalize_text(args.slug) if args.slug is not None else normalize_text(target.slug)
            new_topic = args.topic.strip() if args.topic is not None else target.topic
            new_title = args.title.strip() if args.title is not None else target.title
            will_be_active = (not args.archive) and (args.unarchive or not target.archived)
            if will_be_active:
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
                            candidates=[candidate_brief(other)],
                            hint="Pick a distinct --slug/--title or archive the conflicting concept first.",
                        )
        else:
            if not args.topic or not args.title:
                raise CliError("MISSING_ARGS", "Creating a concept requires --topic and --title (or pass --id to update).", 2)
            slug = normalize_text(args.slug) if args.slug is not None else make_slug(args.topic, args.title)
            t_norm = normalize_text(args.topic)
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
                        candidates=[candidate_brief(c)],
                        hint=f"Update it with 'study learn --id {c.cid} ...'.",
                    )
                if not args.allow_similar and normalize_text(c.topic) == t_norm:
                    if jaccard(title_toks, tokenize(c.title)) >= 0.65:
                        raise CliError(
                            "NEAR_DUPLICATE_CONCEPT",
                            f"Very similar concept exists in topic '{c.topic}': {c.title} ({c.cid}).",
                            3,
                            candidates=[candidate_brief(c)],
                            hint=f"Reuse '--id {c.cid}', or pass --allow-similar with a distinct --slug.",
                        )
            cid = f"c_{uuid.uuid4().hex[:8]}"

        ev = _build_learn_event(args, cid, slug, now)
        saved, dedup = append_event(store_path, ev, events, state.retracted_eids, auto_eid=(args.eid is None))
        if not dedup:
            events.append(saved)
        new_state = fold_events(events, warnings)
        concept = new_state.concepts[cid]
        return {
            "ok": True,
            "op": "learn",
            "eid": saved["eid"],
            "deduplicated": dedup,
            "as_of": fmt_ts(now),
            "concept": concept.to_summary(now),
        }


def cmd_review(store_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    maybe_auto_import(store_path)
    _validate_non_blank("evidence", args.evidence)
    if args.hints < 0:
        raise CliError("INVALID_ARG", "--hints must be >= 0", 2)
    with store_lock(store_path):
        events, warnings = load_raw_events(store_path)
        now = monotonic_now(events)
        state = fold_events(events, warnings)
        target = resolve_concept(state, args.id, topic=args.topic, include_archived=False)
        before_s, before_sf, before_d = target.stability_days, target.stability_fast_days, target.difficulty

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
        return {
            "ok": True,
            "op": "review",
            "eid": saved["eid"],
            "deduplicated": dedup,
            "as_of": fmt_ts(now),
            "concept": concept.to_summary(now),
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


def cmd_pref(store_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    maybe_auto_import(store_path)
    if args.retention is not None and not (0.70 <= args.retention <= 0.97):
        raise CliError("INVALID_ARG", "--retention must be between 0.70 and 0.97", 2)
    with store_lock(store_path):
        events, warnings = load_raw_events(store_path)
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
    maybe_auto_import(store_path)
    with store_lock(store_path):
        events, warnings = load_raw_events(store_path)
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

        prospective = fold_events([*events, ev], warnings)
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
    src = Path(args.source).expanduser() if args.source else (store_path.parent / "study.db")
    res = import_from_sqlite(src, store_path, dry_run=args.dry_run)
    return {"ok": True, "op": "import", **res}


def format_human(payload: dict[str, Any]) -> str:
    if not payload.get("ok"):
        err = payload.get("error", {})
        lines = [f"Error [{err.get('code')}]: {err.get('message')}"]
        if err.get("candidates"):
            for c in err["candidates"]:
                lines.append(f"  - {c['id']} ({c['slug']}): {c['title']}")
        if err.get("hint"):
            lines.append(f"Hint: {err['hint']}")
        return "\n".join(lines)

    op = payload.get("op")
    if op == "status":
        lines = [f"Study Status ({payload['as_of']}) — {payload['total_concepts']} concepts, {payload['due_total']} due"]
        for c in payload.get("due", []):
            lines.append(f"  [DUE R={c['retrievability']}] {c['id']} ({c['slug']}) — {c['title']}")
        for c in payload.get("untested", []):
            lines.append(f"  [NEW] {c['id']} ({c['slug']}) — {c['title']}")
        return "\n".join(lines)
    return json.dumps(payload, indent=2, ensure_ascii=False)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="study.py", description="Study Mode FSRS-7 event-sourced memory CLI.")
    p.add_argument("--store", help="Path to events.jsonl (default: $STUDY_MODE_HOME/events.jsonl)")
    p.add_argument("--json", dest="force_json", action="store_true", help="Force JSON output")
    p.add_argument("--human", action="store_true", help="Human-readable output")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("status", help="Session bootstrap: preferences, due queue (lowest R first), topic concepts")
    s.add_argument("--topic")
    s.add_argument("--due-limit", type=int, default=5)
    s.add_argument("--topic-limit", type=int, default=20)

    f = sub.add_parser("find", help="Inspect one concept by ID/slug or search")
    f.add_argument("query", nargs="?")
    f.add_argument("--topic")
    f.add_argument("--history", type=int, default=5)
    f.add_argument("--limit", type=int, default=10)
    f.add_argument("--include-archived", action="store_true")

    l = sub.add_parser("learn", help="Introduce a new concept or update notes/misconceptions")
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
    l.add_argument("--archive", action="store_true")
    l.add_argument("--unarchive", action="store_true")
    l.add_argument("--eid", help="Optional caller idempotency key")

    r = sub.add_parser("review", help="Grade a retrieval attempt and advance FSRS-7 DSR")
    r.add_argument("--id", required=True, help="Existing concept ID or slug")
    r.add_argument("--topic")
    r.add_argument("--grade", required=True, choices=tuple(GRADES.keys()))
    r.add_argument("--depth", required=True, choices=DEPTHS)
    r.add_argument("--hints", type=int, default=0)
    r.add_argument("--told", action="store_true")
    r.add_argument("--evidence", required=True)
    r.add_argument("--next-step")
    r.add_argument("--misconception", action="append", default=[])
    r.add_argument("--resolve-misconception", action="append", default=[])
    r.add_argument("--reply-seconds", type=int)
    r.add_argument("--eid", help="Optional caller idempotency key")

    pr = sub.add_parser("pref", help="Read or update learner preferences and desired retention")
    pr.add_argument("--set")
    pr.add_argument("--remove")
    pr.add_argument("--topic")
    pr.add_argument("--retention", type=float)
    pr.add_argument("--eid")

    rt = sub.add_parser("retract", help="Retract an erroneous event and replay FSRS-7 state")
    rt.add_argument("--event-id", required=True)
    rt.add_argument("--reason", required=True)
    rt.add_argument("--dry-run", action="store_true")
    rt.add_argument("--yes", action="store_true")
    rt.add_argument("--eid")

    im = sub.add_parser("import", help="Read-only idempotent import from legacy study.db")
    im.add_argument("--from", dest="source", help="Path to SQLite study.db")
    im.add_argument("--dry-run", action="store_true")

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    store_path = Path(args.store).expanduser() if args.store else default_store_path()
    use_json = args.force_json or not (args.human or sys.stdout.isatty())

    dispatch = {
        "status": cmd_status,
        "find": cmd_find,
        "learn": cmd_learn,
        "review": cmd_review,
        "pref": cmd_pref,
        "retract": cmd_retract,
        "import": cmd_import,
    }
    try:
        result = dispatch[args.cmd](store_path, args)
        print(json.dumps(result, ensure_ascii=False) if use_json else format_human(result))
        return 0
    except CliError as err:
        payload = {"ok": False, "error": {"code": err.code, "message": err.message, **err.extra}}
        print(json.dumps(payload, ensure_ascii=False) if use_json else format_human(payload))
        return err.exit_code
    except OSError as exc:
        payload = {"ok": False, "error": {"code": "STORAGE_ERROR", "message": str(exc)}}
        print(json.dumps(payload, ensure_ascii=False) if use_json else format_human(payload))
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
