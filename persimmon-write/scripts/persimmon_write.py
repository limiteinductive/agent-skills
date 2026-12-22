#!/usr/bin/env python3
"""Causal left-to-right drafting and passage rerolls powered by humans& Persimmon (stdlib only).

Modes:
- `profile`: manage private local writing references, context-scoped taste notes,
  and preference history under $PERSIMMON_WRITE_HOME (default ~/.persimmon-write).
- `reroll` / `record`: stateless 1-beat passage rerolls (default: 3 takes) with
  keyed reroll snapshots and idempotent author preference recording.
- `start` / `show` / `draft` / `select` / `read` / `patch` / `next` / `more` /
  `status` / `export` / `clean`: staged SQLite multi-beat session enforcing
  strict reader blindness and single-use reread tickets.
"""
import argparse
from contextlib import contextmanager
import datetime as _dt
from decimal import Decimal, InvalidOperation, Overflow
import fcntl
import http.client
import importlib.util
import inspect
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import tempfile
import time

MODEL = "persimmon-v0.1"
API_HOST = "api.persimmon.humansand.ai"
API_PREFIX = "/v1/"
DEFAULT_TIER = "ultra"
DEFAULT_N = 3
DEFAULT_MAX_TOKENS = 260
DEFAULT_REROLL_MAX_TOKENS = 240
DEFAULT_STOP_USD = 1.50
DEFAULT_REROLL_STOP_USD = 1.00
VALID_CONTEXTS = ("blog", "x", "dm", "bio", "general")
MAX_AUTO_SAMPLES = 4
MIN_REF_SLOTS = 2
MAX_APPROVED_TAKE_SLOTS = 2
MAX_REF_CHARS = 4000
MAX_NOTES_CHARS = 8000
DRAFT_LOCK_STALE_SECONDS = 600
DISTILL_EVERY_N = 5

CONTEXT_PROFILES = {
    "blog": {
        "article_medium": "a personal technical blog post",
        "medium": "personal technical blog post",
        "unit": "blog prose",
        "paragraph_unit": "blog paragraph",
        "session_noun": "blog drafting session",
        "title_label": "Post title",
        "voice": "Writes clear, direct, first-person technical blog prose in a natural human voice.",
    },
    "x": {
        "article_medium": "an X post or reply",
        "medium": "X post or reply",
        "unit": "X post text",
        "paragraph_unit": "X post paragraph",
        "session_noun": "X drafting session",
        "title_label": "Topic",
        "voice": "Writes concise, natural, human-sounding X posts and replies without hype.",
    },
    "dm": {
        "article_medium": "a direct message",
        "medium": "direct message",
        "unit": "direct message reply",
        "paragraph_unit": "direct message paragraph",
        "session_noun": "direct message drafting session",
        "title_label": "Topic",
        "voice": "Writes warm, casual, direct messages in a natural human voice.",
    },
    "bio": {
        "article_medium": "a short personal bio",
        "medium": "short personal bio",
        "unit": "bio copy",
        "paragraph_unit": "bio paragraph",
        "session_noun": "bio drafting session",
        "title_label": "Heading",
        "voice": "Writes clear, grounded, first-person bio copy without hype or stiffness.",
    },
    "general": {
        "article_medium": "a piece of prose",
        "medium": "piece of prose",
        "unit": "prose",
        "paragraph_unit": "paragraph",
        "session_noun": "writing session",
        "title_label": "Title",
        "voice": "Writes clear, direct prose in a natural human voice.",
    },
}

KNOWN_TOP_KEYS_SESSION = {
    "title",
    "deck",
    "author",
    "context",
    "voice",
    "voice_samples",
    "setting",
    "editor_description",
    "beats",
}
KNOWN_TOP_KEYS_REROLL = KNOWN_TOP_KEYS_SESSION | {"original", "preceding"}
KNOWN_BEAT_KEYS_SESSION = {
    "id",
    "heading",
    "widget_before",
    "widget_after",
    "facts",
    "length",
    "direction",
}
KNOWN_BEAT_KEYS_REROLL = KNOWN_BEAT_KEYS_SESSION | {"original"}

# List rates in microdollars per token (= USD per 1M tokens).
RATES_MICRODOLLARS = {
    "standard": (2, 16),
    "ultra": (4, 32),
}
PRICING_NOTE = (
    "Estimate at Persimmon list rates (standard $2/$16, ultra $4/$32 per 1M tokens); "
    "check https://persimmon.humansand.ai/pricing"
)
ABSENT = object()

EM_DASH_RE = re.compile(
    r"[\u2014\u2015]|&(?:mdash|#8212|#x2014);|(?<=\w)---(?=\w)"
    r"|(?<=[\w.,;:!?)\]\"'\u2019\u201d*_])[ \t]+(?:--|\u2013|---)[ \t]+(?=[\w(\[\"'\u201c\u2018*_])"
    r"|(?<=[A-Za-z.,;:!?)\]\"'\u2019\u201d*_])[ \t]+-[ \t]+(?=[A-Za-z(\[\"'\u201c\u2018*_])"
)
FALLBACK_SLOP_RE = re.compile(
    r"\b(?:delv(?:e|es|ed|ing)\s+(?:into|deeper)|tapestry|testament\s+to"
    r"|paradigm\s+shift|game[- ]chang(?:er|ers|ing)|groundbreaking|seamlessly"
    r"|effortlessly|meticulous(?:ly)?|paramount|multifaceted"
    r"|it(?:'s|\u2019s|\s+is)\s+(?:worth|important\s+to)\s+(?:noting|note)"
    r"|let(?:'s|\u2019s)\s+(?:dive|delve|unpack)|here(?:'s|\u2019s)\s+the\s+(?:thing|kicker|twist)"
    r"|let\s+that\s+sink\s+in|without\s+further\s+ado|in\s+the\s+(?:realm|world)\s+of)\b",
    re.I,
)
META_CHATTER_PATTERNS = [
    re.compile(
        r"(?im)^\s*(?:here(?:'s|\u2019s|\s+is)\s+(?:the|a|your|my)\b"
        r"|sure[,!:]|certainly[,!:]|of\s+course[,!:]|as\s+requested\b"
        r"|(?:draft|note|editor|beat\s*\d+)\s*:|\[beat\b|```)"
    ),
    re.compile(
        r"(?i)\b(?:let\s+me\s+know\s+if\s+you(?:'d|\u2019d|\s+would|\s+want)"
        r"|i\s+hope\s+this\s+helps|feel\s+free\s+to\s+(?:adjust|tweak|edit|ask)"
        r"|happy\s+to\s+(?:revise|adjust|rewrite|tweak)|would\s+you\s+like\s+me\s+to"
        r"|as\s+an\s+ai\s+(?:language\s+)?model)\b"
    ),
]
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
URL_RE = re.compile(r"(?:https?://|www\.)\S+")
# Version tokens like v0.1, v2.3.1, persimmon-v0.1, GPT-6.1 (matched before bare numbers)
VERSION_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_.])(?:[A-Za-z][A-Za-z0-9_]*-v?\d+(?:\.\d+)+|v\d+(?:\.\d+)+)(?![A-Za-z0-9_]|\.\d)"
)
# Clock times (05:15, 8:35pm, 8:06 AM), ratios (3:1), and ISO dates (2026-12-20)
DATETIME_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_.\-])"
    r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}:\d{2}(?::\d{2})?(?:\s*[aApP][mM]\b)?|\d+:\d+)"
    r"(?![A-Za-z0-9_\-]|\.\d|:\d)"
)
_ATTACHED_UNIT_ALT = r"%|ms|us|\u00b5s|ns|mins|min|hrs|hr|s|h|d|x|\u00d7|kb|mb|gb|tb|KB|MB|GB|TB"
# Exclude plain ASCII 'us' and 'x' after whitespace so phrases like "4 us engineers" or "2024 x was" are not parsed as units
_SPACED_UNIT_ALT = r"%|ms|\u00b5s|ns|mins|min|hrs|hr|s|h|d|\u00d7|kb|mb|gb|tb|KB|MB|GB|TB"
# Numeric ranges like 5-90%, 5-90M, 10-20 ms (emits both lower and upper bounds with shared scale/unit)
RANGE_RE = re.compile(
    r"(?<![A-Za-z0-9_.\-:])"
    r"(?P<currency>\$)?"
    r"(?P<lo>\d+(?:,\d{3})*(?:\.\d+)?)"
    r"(?P<lo_scale>[kKMB])?"
    r"[-\u2013]"
    r"(?P<hi>\d+(?:,\d{3})*(?:\.\d+)?)"
    r"(?P<hi_scale>[kKMB])?"
    r"(?:(?P<unit>" + _ATTACHED_UNIT_ALT + r")|\s+(?P<spaced_unit>" + _SPACED_UNIT_ALT + r"))?"
    r"(?![A-Za-z0-9_]|\.\d|:\d)"
)
# Standalone signed/unsigned quantities with optional currency, scale suffix (k/K/M/B), and attached or spaced unit
NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_.:])"
    r"(?P<sign>[-\u2212])?"
    r"(?P<currency>\$)?"
    r"(?P<digits>\d+(?:,\d{3})*(?:\.\d+)?)"
    r"(?P<scale>[kKMB])?"
    r"(?:(?P<unit>" + _ATTACHED_UNIT_ALT + r")|\s+(?P<spaced_unit>" + _SPACED_UNIT_ALT + r"))?"
    r"(?![A-Za-z0-9_]|\.\d|:\d)"
)
SCALE_FACTORS = {
    "k": Decimal("1000"),
    "K": Decimal("1000"),
    "M": Decimal("1000000"),
    "B": Decimal("1000000000"),
}

_AI_ISMS_MOD = ABSENT


class Stop(Exception):
    """Actionable failure that never leaks secrets or future beat content."""


def session_dir():
    override = os.environ.get("PERSIMMON_WRITE_DIR")
    if override:
        return Path(override).expanduser().resolve()
    tmp = Path("/tmp")
    if tmp.is_dir() and os.access(tmp, os.W_OK):
        return tmp.resolve()
    return Path(tempfile.gettempdir()).resolve()


def profile_dir():
    override = os.environ.get("PERSIMMON_WRITE_HOME")
    if override:
        return Path(override)
    return Path.home() / ".persimmon-write"


def _chmod_private(path, mode):
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _ensure_profile_dir():
    pdir = profile_dir()
    pdir.mkdir(parents=True, exist_ok=True)
    _chmod_private(pdir, 0o700)
    return pdir


def _ensure_rerolls_dir():
    rdir = _ensure_profile_dir() / "rerolls"
    rdir.mkdir(parents=True, exist_ok=True)
    _chmod_private(rdir, 0o700)
    return rdir


@contextmanager
def _profile_lock():
    pdir = _ensure_profile_dir()
    lock_path = pdir / ".lock"
    fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o600)
    _chmod_private(lock_path, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            yield pdir
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _write_private_text(path, text):
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    _chmod_private(parent, 0o700)
    fd, tmp_name = tempfile.mkstemp(dir=parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        _chmod_private(tmp_name, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
        _chmod_private(path, 0o600)
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _append_private_jsonl(path, obj):
    _ensure_profile_dir()
    line_bytes = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o600)
    _chmod_private(path, 0o600)
    with os.fdopen(fd, "r+b") as fh:
        size = fh.seek(0, os.SEEK_END)
        if size > 0:
            fh.seek(size - 1)
            if fh.read(1) != b"\n":
                fh.seek(0, os.SEEK_END)
                fh.write(b"\n")
            else:
                fh.seek(0, os.SEEK_END)
        fh.write(line_bytes)
        fh.flush()
        os.fsync(fh.fileno())


def _utc_now():
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _notes_path(pdir, context="general"):
    if context == "general":
        return pdir / "voice_profile.md"
    return pdir / f"voice_profile.{context}.md"


def _load_references():
    path = profile_dir() / "references.json"
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Stop(
            f"Malformed or unreadable references.json at {path}. "
            "Repair or remove it manually before continuing."
        ) from None
    if not isinstance(data, list):
        raise Stop(
            f"Invalid structure in {path} (expected a JSON list of reference objects). "
            "Repair or remove it manually before continuing."
        )
    for idx, item in enumerate(data, 1):
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("text"), str)
            or item.get("context") not in VALID_CONTEXTS
        ):
            raise Stop(
                f"Invalid reference entry #{idx} in {path} (requires string 'text' and valid 'context'). "
                "Repair or remove it manually before continuing."
            )
    return data


def _load_preferences_raw():
    path = profile_dir() / "preferences.jsonl"
    if not path.is_file():
        return []
    items = []
    try:
        # Split strictly on literal LF ('\n') so Unicode U+2028/U+2029 inside JSON strings never split records
        raw_text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise Stop(f"Could not read preferences ledger at {path} (I/O error or invalid UTF-8).") from None
    for idx, raw in enumerate(raw_text.split("\n"), 1):
        raw = raw.rstrip("\r").strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except ValueError:
            raise Stop(
                f"Malformed JSON on line {idx} of {path}. "
                "Repair or remove the damaged line before continuing."
            ) from None
        if not isinstance(obj, dict):
            raise Stop(
                f"Invalid JSON object on line {idx} of {path}. "
                "Repair or remove the damaged line before continuing."
            )
        items.append(obj)
    return items


def _resolve_active_preferences_map(raw_items):
    """Collapse append-only preference ledger into (ordered_active_list, active_by_id)."""
    ordered_keys = []
    by_key = {}
    legacy_counter = 0
    for item in raw_items:
        rec_id = item.get("id")
        if not isinstance(rec_id, str) or not rec_id.strip():
            legacy_counter += 1
            key = f"__legacy_{legacy_counter}"
            ordered_keys.append(key)
            by_key[key] = item
            continue
        if item.get("outcome") == "undo":
            if rec_id in by_key:
                del by_key[rec_id]
                ordered_keys = [k for k in ordered_keys if k != rec_id]
            continue
        if rec_id in by_key:
            ordered_keys = [k for k in ordered_keys if k != rec_id]
        ordered_keys.append(rec_id)
        by_key[rec_id] = item
    return [by_key[k] for k in ordered_keys], {
        k: v for k, v in by_key.items() if not k.startswith("__legacy_")
    }


def _load_preferences(limit=None, context=None):
    active, _ = _resolve_active_preferences_map(_load_preferences_raw())
    if context is not None:
        active = [p for p in active if p.get("context") == context]
    if limit is not None and limit > 0:
        return active[-limit:]
    return active


def _load_voice_notes_for_context(context):
    pdir = profile_dir()
    parts = []
    gen_path = _notes_path(pdir, "general")
    if gen_path.is_file():
        try:
            txt = gen_path.read_text(encoding="utf-8").strip()
            if txt:
                parts.append(txt)
        except (OSError, UnicodeDecodeError):
            raise Stop(f"Could not read voice notes at {gen_path} (I/O error or invalid UTF-8).") from None
    if context != "general":
        ctx_path = _notes_path(pdir, context)
        if ctx_path.is_file():
            try:
                txt = ctx_path.read_text(encoding="utf-8").strip()
                if txt:
                    parts.append(f"[{context} notes]\n{txt}")
            except (OSError, UnicodeDecodeError):
                raise Stop(f"Could not read context voice notes at {ctx_path} (I/O error or invalid UTF-8).") from None
    return "\n\n".join(parts)


def _is_author_approved_pref(pref):
    if pref.get("approved") is True or pref.get("provenance") == "author":
        return True
    src = pref.get("source") or ""
    if pref.get("approved") is None and isinstance(src, str) and src.startswith("reroll:"):
        return True
    return False


def _profile_summary_for_context(context):
    """Collect strictly scoped voice samples: authentic refs stay separate from approved preference winners."""
    refs = _load_references()
    prefs = _load_preferences()
    notes = _load_voice_notes_for_context(context)

    authentic_samples = []
    approved_takes = []
    seen = set()

    def _add(bucket, txt):
        cleaned = (txt or "").strip()
        if not cleaned or cleaned in seen:
            return False
        seen.add(cleaned)
        bucket.append(cleaned)
        return True

    def _total():
        return len(authentic_samples) + len(approved_takes)

    # Strict context isolation: only matching context + explicit "general" references
    exact_refs = [r for r in reversed(refs) if r.get("context") == context]
    general_refs = (
        []
        if context == "general"
        else [r for r in reversed(refs) if r.get("context") == "general"]
    )
    scoped_refs = exact_refs + general_refs

    # 1. Reserve at least MIN_REF_SLOTS strictly for authentic reference excerpts from references.json
    for r in scoped_refs:
        if len(authentic_samples) >= MIN_REF_SLOTS:
            break
        _add(authentic_samples, r.get("text"))

    # 2. Author-approved preferences strictly in the same context (never cross-context; never labeled as raw references)
    scoped_prefs = [
        p
        for p in reversed(prefs)
        if _is_author_approved_pref(p) and p.get("context") == context
    ]

    # 2a. Prioritize edited/kept winners first, then raw picks, all under the separate approved_takes bucket
    for p in scoped_prefs:
        if _total() >= MAX_AUTO_SAMPLES or len(approved_takes) >= MAX_APPROVED_TAKE_SLOTS:
            break
        if p.get("outcome") == "keep":
            _add(approved_takes, p.get("edited") or p.get("chosen") or p.get("original"))
        elif p.get("edited"):
            _add(approved_takes, p.get("edited"))

    for p in scoped_prefs:
        if _total() >= MAX_AUTO_SAMPLES or len(approved_takes) >= MAX_APPROVED_TAKE_SLOTS:
            break
        if p.get("outcome") == "pick" and not p.get("edited"):
            _add(approved_takes, p.get("chosen"))

    # 3. Fill any remaining capacity with additional authentic references
    for r in scoped_refs:
        if _total() >= MAX_AUTO_SAMPLES:
            break
        _add(authentic_samples, r.get("text"))

    return {
        "authentic_samples": authentic_samples,
        "approved_takes": approved_takes,
        "notes": notes,
        "reference_count": len(refs),
        "scoped_reference_count": len(scoped_refs),
        "preference_count": len(prefs),
    }


def _merge_profile_into_meta(meta, context, use_profile=True):
    """Return a copy of meta enriched with strictly scoped voice notes and samples."""
    out = dict(meta)
    out["context"] = context
    out["use_profile"] = bool(use_profile)
    if not use_profile:
        return out, {
            "applied": False,
            "authentic_samples_added": 0,
            "approved_takes_added": 0,
            "notes_applied": False,
        }
    prof = _profile_summary_for_context(context)
    explicit = list(meta.get("voice_samples") or [])
    merged_auth = list(explicit)
    seen = set(explicit)
    auth_added = 0
    cap = max(MAX_AUTO_SAMPLES, len(explicit))
    for s in prof["authentic_samples"]:
        if len(merged_auth) >= cap:
            break
        if s not in seen:
            seen.add(s)
            merged_auth.append(s)
            auth_added += 1
    approved_added = []
    for s in prof["approved_takes"]:
        if len(merged_auth) + len(approved_added) >= cap:
            break
        if s not in seen:
            seen.add(s)
            approved_added.append(s)
    out["voice_samples"] = merged_auth
    if approved_added:
        out["approved_samples"] = approved_added
    notes = prof["notes"]
    if notes:
        out["voice_notes"] = notes
    return out, {
        "applied": bool(auth_added or approved_added or notes),
        "authentic_samples_added": auth_added,
        "approved_takes_added": len(approved_added),
        "notes_applied": bool(notes),
        "reference_count": prof["reference_count"],
        "preference_count": prof["preference_count"],
    }


def session_path(session_id):
    if not re.fullmatch(r"[a-zA-Z0-9_]+", session_id):
        raise Stop("Invalid session ID.")
    path = session_dir() / f"persimmon-write-{session_id}.db"
    if path.is_symlink() or not path.is_file():
        raise Stop("Session not found. Check the session ID.")
    return path


def _opt_str(obj, key, default=""):
    val = obj.get(key, default)
    if val is None:
        return default
    if not isinstance(val, str):
        raise Stop(f"Field '{key}' must be a string.")
    return val.strip()


def validate_beats_spec(data, context_override=None, mode="session"):
    if not isinstance(data, dict):
        raise Stop("Beats JSON must be a JSON object.")
    beats_raw = data.get("beats")
    if not isinstance(beats_raw, list) or not beats_raw:
        raise Stop("Beats JSON must contain a non-empty 'beats' list.")
    context = context_override or _opt_str(data, "context", "blog") or "blog"
    if context not in VALID_CONTEXTS:
        raise Stop(f"Invalid context '{context}'. Must be one of: {', '.join(VALID_CONTEXTS)}.")
    ctx_prof = CONTEXT_PROFILES[context]

    known_top = KNOWN_TOP_KEYS_REROLL if mode == "reroll" else KNOWN_TOP_KEYS_SESSION
    known_beat = KNOWN_BEAT_KEYS_REROLL if mode == "reroll" else KNOWN_BEAT_KEYS_SESSION
    ignored_keys = sorted(k for k in data.keys() if k not in known_top)

    author = _opt_str(data, "author", "Author") or "Author"
    if author.lower() == "editor":
        raise Stop("Global 'author' cannot be named 'Editor'.")
    title = _opt_str(data, "title", "")
    deck = _opt_str(data, "deck", "")
    voice = _opt_str(data, "voice", ctx_prof["voice"]) or ctx_prof["voice"]
    vs_raw = data.get("voice_samples") or []
    if isinstance(vs_raw, str):
        voice_samples = [vs_raw.strip()] if vs_raw.strip() else []
    elif isinstance(vs_raw, list):
        if not all(isinstance(x, str) for x in vs_raw):
            raise Stop("Global 'voice_samples' entries must be strings.")
        voice_samples = [x.strip() for x in vs_raw if x.strip()]
    else:
        raise Stop("Global 'voice_samples' must be a list of strings.")
    default_setting = (
        f"A focused {ctx_prof['session_noun']}. {author} is writing {ctx_prof['article_medium']} "
        f"one beat at a time from verified notes handed over by Editor. {author} "
        f"replies with only the raw {ctx_prof['unit']} for that beat: no preamble, no sign-off, "
        "no meta-commentary, no em dashes, and no invented facts, quotes, or numbers."
    )
    setting = _opt_str(data, "setting", default_setting) or default_setting
    default_editor = (
        f"Gives {author} one verified note at a time to write the next beat of the "
        f"{ctx_prof['medium']}. Expects raw {ctx_prof['unit']} only, no meta-commentary."
    )
    editor_desc = _opt_str(data, "editor_description", default_editor) or default_editor
    beats = []
    for idx, raw in enumerate(beats_raw, 1):
        if not isinstance(raw, dict):
            raise Stop(f"Beat {idx} must be a JSON object.")
        for k in sorted(raw.keys()):
            if k not in known_beat:
                ignored_keys.append(f"beats[{idx - 1}].{k}")
        facts_raw = raw.get("facts")
        if isinstance(facts_raw, str):
            facts = [facts_raw.strip()] if facts_raw.strip() else []
        elif isinstance(facts_raw, list):
            if not all(isinstance(x, str) for x in facts_raw):
                raise Stop(f"Beat {idx} 'facts' entries must be strings.")
            facts = [x.strip() for x in facts_raw if x.strip()]
        else:
            facts = []
        if not facts:
            raise Stop(f"Beat {idx} must include non-empty 'facts'.")
        beat = {"facts": facts}
        allowed_fields = (
            ("id", "heading", "widget_before", "widget_after", "length", "direction", "original")
            if mode == "reroll"
            else ("id", "heading", "widget_before", "widget_after", "length", "direction")
        )
        for key in allowed_fields:
            val = _opt_str(raw, key, "")
            if val:
                beat[key] = val
        beats.append(beat)
    meta = {
        "title": title,
        "deck": deck,
        "author": author,
        "context": context,
        "setting": setting,
        "voice": voice,
        "voice_samples": voice_samples,
        "editor_description": editor_desc,
        "total_beats": len(beats),
    }
    return meta, beats, ignored_keys


def format_heading(heading):
    h = heading.strip()
    if not h:
        return ""
    if re.match(r"^#{1,6}\s", h):
        return h
    return f"## {h}"


def format_title(title):
    t = title.strip()
    if not t:
        return ""
    if re.match(r"^#\s", t):
        return t
    return f"# {t}"


def assemble_markdown(meta, accepted_turns, pending=None, pending_beat=None, beat_header_emitted=False):
    parts = []
    title = format_title(meta.get("title", ""))
    if title:
        parts.append(title)
    deck = (meta.get("deck") or "").strip()
    if deck:
        parts.append(deck)
    for turn in accepted_turns:
        if turn.get("emit_heading"):
            parts.append(format_heading(turn["emit_heading"]))
        if turn.get("emit_widget_before"):
            parts.append(turn["emit_widget_before"].strip())
        if turn.get("text"):
            parts.append(turn["text"].strip())
        if turn.get("emit_widget_after"):
            parts.append(turn["emit_widget_after"].strip())
    if pending is not None:
        if pending_beat and not beat_header_emitted:
            if pending_beat.get("heading"):
                parts.append(format_heading(pending_beat["heading"]))
            if pending_beat.get("widget_before"):
                parts.append(pending_beat["widget_before"].strip())
        parts.append(pending.strip())
    return "\n\n".join(parts)


def usage_summary(usage):
    micro = int(usage.get("microdollars", 0))
    return {
        "calls": int(usage.get("calls", 0)),
        "prompt_tokens": int(usage.get("prompt_tokens", 0)),
        "completion_tokens": int(usage.get("completion_tokens", 0)),
        "est_usd": round(micro / 1_000_000.0, 6),
        "pricing_note": PRICING_NOTE,
    }


def build_setup_payload(meta):
    desc = meta["voice"]
    notes = (meta.get("voice_notes") or "").strip()
    if notes:
        desc = f"{desc}\n\nStored voice notes for {meta['author']}:\n{notes}"
    samples = meta.get("voice_samples") or []
    if samples:
        block = "\n".join(f"- {s}" for s in samples)
        desc = (
            f"{desc}\n\n"
            f"Real writing excerpts from {meta['author']} "
            f"(match this cadence, humor, and timing in idiomatic English; never copy verbatim):\n{block}"
        )
    approved = meta.get("approved_samples") or []
    if approved:
        block = "\n".join(f"- {s}" for s in approved)
        desc = (
            f"{desc}\n\n"
            f"Previously author-approved prose for {meta['author']} "
            f"(reference for tone and pacing only; never copy verbatim):\n{block}"
        )
    return {
        "model": MODEL,
        "setting": meta["setting"],
        "participants": [
            {
                "name": meta["author"],
                "description": desc,
                "generate_content": True,
            },
            {
                "name": "Editor",
                "description": meta["editor_description"],
                "generate_content": False,
            },
        ],
    }


def build_editor_prompt(meta, beat, beat_index, is_continuation=False, note=None, include_header=False):
    ctx_prof = CONTEXT_PROFILES.get(meta.get("context") or "blog", CONTEXT_PROFILES["blog"])
    lines = []
    if (beat_index == 1 and not is_continuation) or include_header:
        if meta.get("title"):
            lines.append(f"{ctx_prof['title_label']}: {meta['title']}")
        if meta.get("deck"):
            lines.append(f"Deck: {meta['deck']}")
    if is_continuation:
        lines.append("Continue the same beat with the next paragraph.")
        lines.append(
            "Verified facts for this beat (do not repeat what you already wrote; "
            "do not invent facts, quotes, or numbers):"
        )
    else:
        if beat.get("heading"):
            lines.append(
                f"Section heading (added automatically; do not repeat it): {beat['heading']}"
            )
        lines.append(
            "Verified facts to cover in this beat (stick strictly to these; "
            "do not invent facts, quotes, or numbers):"
        )
    for fact in beat["facts"]:
        lines.append(f"- {fact}")
    if beat.get("length"):
        lines.append(f"Target length: {beat['length']}")
    if beat.get("direction"):
        lines.append(f"Direction: {beat['direction']}")
    if note:
        lines.append(f"Note for this take: {note.strip()}")
    if is_continuation:
        lines.append(
            f"Write only the next raw {ctx_prof['paragraph_unit']}. No preamble, no meta-commentary, no em dashes."
        )
    else:
        lines.append(
            f"Write only the raw {ctx_prof['unit']} for this beat. No preamble, no meta-commentary, no em dashes."
        )
    return "\n".join(lines)


def build_turns_history(meta, accepted_turns, current_editor_prompt):
    history = []
    author = meta["author"]
    for turn in accepted_turns:
        history.append({"name": "Editor", "content": turn["editor_prompt"]})
        history.append({"name": author, "content": turn["text"]})
    history.append({"name": "Editor", "content": current_editor_prompt})
    return history


def _load_ai_isms_module():
    global _AI_ISMS_MOD
    if _AI_ISMS_MOD is not ABSENT:
        return _AI_ISMS_MOD
    checker = Path(__file__).resolve().parents[2] / "blog-post" / "scripts" / "check_ai_isms.py"
    if not checker.is_file():
        _AI_ISMS_MOD = None
        return None
    try:
        spec = importlib.util.spec_from_file_location("persimmon_check_ai_isms", checker)
        if spec is None or spec.loader is None:
            _AI_ISMS_MOD = None
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _AI_ISMS_MOD = mod
        return mod
    except Exception:
        _AI_ISMS_MOD = None
        return None


def _canonical_decimal_str(dec):
    normalized = dec.normalize()
    s = format(normalized, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def _normalize_unit(currency, unit):
    u = (unit or "").lower().replace("\u00d7", "x").replace("\u00b5s", "us")
    if u == "mins":
        u = "min"
    elif u in ("hr", "hrs"):
        u = "h"
    if currency == "$":
        return f"${u}" if u else "$"
    return u


def _num_key(digits_str, scale, currency, unit, sign=""):
    cleaned = digits_str.replace(",", "")
    norm_sign = "-" if sign in ("-", "\u2212") else ""
    try:
        val = Decimal(cleaned)
        if scale:
            val = val * SCALE_FACTORS[scale]
        if norm_sign == "-" and val != 0:
            val = -val
        canon = _canonical_decimal_str(val)
    except InvalidOperation:
        canon = f"{norm_sign}{cleaned}"
    return f"num:{canon}:{_normalize_unit(currency, unit)}"


def _extract_numbers(text):
    """Extract versions, dates/times/ratios, hyphen ranges, and exact signed quantities with unit parity."""
    stripped = URL_RE.sub(" ", HTML_COMMENT_RE.sub(" ", text or ""))
    out = []

    # 1. Version tokens (e.g., persimmon-v0.1, v0.2, GPT-6.1)
    def _mask_version(m):
        tok = m.group(0)
        ver_match = re.search(r"v?(\d+(?:\.\d+)+)$", tok)
        ver_core = ver_match.group(1) if ver_match else tok.lower()
        out.append((tok, {f"ver:{tok.lower()}", f"ver:{ver_core}"}))
        return " " * len(tok)

    masked = VERSION_TOKEN_RE.sub(_mask_version, stripped)

    # 2. ISO dates, clock times (with optional AM/PM), and ratios (emit normalized dt: keys)
    def _mask_datetime(m):
        tok = m.group(0)
        norm = re.sub(r"\s+", "", tok).lower()
        # Normalize leading zero on clock hours (05:15 == 5:15) while keeping ISO dates intact
        if ":" in norm and re.match(r"^0\d:", norm):
            norm = norm[1:]
        out.append((tok, {f"dt:{norm}"}))
        return " " * len(tok)

    masked = DATETIME_TOKEN_RE.sub(_mask_datetime, masked)

    # 3. Hyphen/en-dash ranges like 5-90%, 5-90M, or 10-20 ms (propagate shared scale & unit to both bounds)
    def _mask_range(m):
        raw_tok = m.group(0)
        currency = m.group("currency") or ""
        unit = m.group("unit") or m.group("spaced_unit") or ""
        hi_scale = m.group("hi_scale") or ""
        lo_scale = m.group("lo_scale") or hi_scale
        lo_digits = m.group("lo")
        hi_digits = m.group("hi")
        lo_tok = f"{currency}{lo_digits}{lo_scale}{unit}"
        hi_tok = f"{currency}{hi_digits}{hi_scale}{unit}"
        out.append((lo_tok, {_num_key(lo_digits, lo_scale, currency, unit)}))
        out.append((hi_tok, {_num_key(hi_digits, hi_scale, currency, unit)}))
        return " " * len(raw_tok)

    masked = RANGE_RE.sub(_mask_range, masked)

    # 4. Standalone signed/unsigned quantities (attached or spaced units)
    for m in NUMBER_RE.finditer(masked):
        raw_tok = m.group(0)
        sign = m.group("sign") or ""
        currency = m.group("currency") or ""
        digits = m.group("digits")
        scale = m.group("scale") or ""
        unit = m.group("unit") or m.group("spaced_unit") or ""
        out.append((raw_tok, {_num_key(digits, scale, currency, unit, sign=sign)}))
    return out


def check_hygiene(pending_text, grounded_texts):
    em_dashes = []
    for m in EM_DASH_RE.finditer(pending_text):
        lo = max(0, m.start() - 20)
        hi = min(len(pending_text), m.end() + 20)
        em_dashes.append(" ".join(pending_text[lo:hi].split()))

    ai_isms = []
    mod = _load_ai_isms_module()
    used_external = False
    if mod is not None:
        try:
            for line, level, rule, message, excerpt in sorted(mod.lint(pending_text, "md", set())):
                if rule == "em-dash":
                    continue
                ai_isms.append(
                    {
                        "line": line,
                        "level": level,
                        "rule": rule,
                        "message": message,
                        "excerpt": excerpt,
                    }
                )
            used_external = True
        except Exception:
            ai_isms = []
    if not used_external:
        for m in FALLBACK_SLOP_RE.finditer(pending_text):
            lo = max(0, m.start() - 20)
            hi = min(len(pending_text), m.end() + 20)
            ai_isms.append(
                {
                    "line": pending_text.count("\n", 0, m.start()) + 1,
                    "level": "error",
                    "rule": "slop",
                    "message": "LLM cliche: cut it or say the specific thing",
                    "excerpt": " ".join(pending_text[lo:hi].split()),
                }
            )

    grounded_keys = set()
    for txt in grounded_texts:
        for _, keys in _extract_numbers(txt):
            grounded_keys.update(keys)
    ungrounded_numbers = []
    seen_ungrounded = set()
    for token, keys in _extract_numbers(pending_text):
        if not (keys & grounded_keys) and token not in seen_ungrounded:
            seen_ungrounded.add(token)
            ungrounded_numbers.append(token)

    meta_chatter = []
    for pat in META_CHATTER_PATTERNS:
        for m in pat.finditer(pending_text):
            lo = max(0, m.start() - 10)
            hi = min(len(pending_text), m.end() + 30)
            snippet = " ".join(pending_text[lo:hi].split())
            if snippet not in meta_chatter:
                meta_chatter.append(snippet)

    return {
        "em_dashes": em_dashes,
        "ai_isms": ai_isms,
        "ungrounded_numbers": ungrounded_numbers,
        "meta_chatter": meta_chatter,
        "clean": not (em_dashes or ai_isms or ungrounded_numbers or meta_chatter),
    }


def load_api_key(key_file):
    try:
        key = (
            Path(key_file).read_text(encoding="utf-8")
            if key_file
            else os.environ.get("USER_MODEL_API_KEY", "")
        ).strip()
    except OSError:
        raise Stop("Could not open the key file.") from None
    if not key or not key.isascii() or any(c.isspace() for c in key):
        raise Stop("Need a valid Persimmon API key via --key-file PATH or USER_MODEL_API_KEY.")
    return key


def _extract_valid_usage(res):
    if not isinstance(res, dict):
        raise Stop("Persimmon returned a non-object response. Stopped without retry.")
    usage = res.get("usage")
    if not isinstance(usage, dict):
        raise Stop("Persimmon response missing valid usage object; stopped to protect budget cap.")
    pt = usage.get("prompt_tokens")
    ct = usage.get("completion_tokens")
    if (
        isinstance(pt, bool)
        or isinstance(ct, bool)
        or not isinstance(pt, int)
        or not isinstance(ct, int)
        or pt < 0
        or ct < 0
    ):
        raise Stop("Persimmon response missing valid integer token counts; stopped to protect budget cap.")
    return pt, ct


class PersimmonClient:
    """Minimal stdlib HTTP client for api.persimmon.humansand.ai."""

    def __init__(self, key, host=API_HOST, prefix=API_PREFIX, timeout=90):
        self.key = key
        self.host = host
        self.prefix = prefix
        self.timeout = timeout

    def _safe_error_code(self, raw_bytes):
        """Return only a short structured error code/type, never arbitrary echoed server text."""
        if not raw_bytes:
            return ""
        try:
            obj = json.loads(raw_bytes.decode("utf-8", errors="replace"))
        except ValueError:
            return ""
        if not isinstance(obj, dict):
            return ""
        err = obj.get("error")
        candidates = []
        if isinstance(err, dict):
            candidates.extend([err.get("code"), err.get("type")])
        candidates.extend([obj.get("code"), obj.get("type")])
        for val in candidates:
            if isinstance(val, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", val):
                return val
        return ""

    def call(self, method, path, payload=ABSENT):
        con = http.client.HTTPSConnection(self.host, timeout=self.timeout)
        try:
            body = None if payload is ABSENT else json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers = {
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.key,
            }
            con.request(method, self.prefix + path, body, headers)
            res = con.getresponse()
            data = res.read()
            if res.status not in (200, 201, 204):
                label = "archive" if method == "DELETE" else path.split("/")[-1]
                code = self._safe_error_code(data)
                suffix = f" ({code})" if code else ""
                raise Stop(
                    f"Persimmon HTTP {res.status} on {method} {label}{suffix}. Stopped without retry."
                )
            if not data:
                return {}
            try:
                parsed = json.loads(data.decode("utf-8"))
            except ValueError:
                raise Stop(f"Invalid JSON response from Persimmon on {method} {path.split('/')[-1]}.") from None
            if not isinstance(parsed, dict):
                raise Stop(f"Non-object JSON response from Persimmon on {method} {path.split('/')[-1]}.")
            return parsed
        except (http.client.HTTPException, OSError) as exc:
            raise Stop(
                f"Persimmon network error ({type(exc).__name__}). Stopped without retry."
            ) from None
        finally:
            con.close()

    def create_conversation(self, setup_payload):
        res = self.call("POST", "conversations", setup_payload)
        cid = res.get("id", "")
        if not isinstance(cid, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", cid):
            raise Stop("Unrecognized conversation identifier from Persimmon.")
        return cid

    def create_turn(self, cid, tier, speaker, max_tokens, turns):
        res = self.call(
            "POST",
            f"conversations/{cid}/turns",
            {
                "tier": tier,
                "speaker": speaker,
                "max_tokens": max_tokens,
                "turns": turns,
            },
        )
        pt, ct = _extract_valid_usage(res)
        return {
            "content": res.get("content"),
            "usage": {
                "prompt_tokens": pt,
                "completion_tokens": ct,
            },
            "finish_reason": res.get("finish_reason"),
        }

    def delete_conversation(self, cid):
        try:
            self.call("DELETE", f"conversations/{cid}")
            return None
        except Stop as exc:
            return f"Conversation {cid} cleanup failed: {exc}"

    def generate(self, setup_payload, tier, speaker, max_tokens, turns, before_turn=None):
        cid = self.create_conversation(setup_payload)
        turn_exc = None
        res = None
        try:
            if before_turn is not None:
                before_turn()
            res = self.create_turn(cid, tier, speaker, max_tokens, turns)
        except Stop as exc:
            turn_exc = exc
        finally:
            cleanup_warning = self.delete_conversation(cid)
        if turn_exc is not None:
            if cleanup_warning:
                raise Stop(f"{turn_exc} ({cleanup_warning})") from None
            raise turn_exc
        if cleanup_warning:
            res["cleanup_warning"] = cleanup_warning
        return res


def _read_db_snapshot(db):
    meta = json.loads(db.execute("SELECT value FROM meta WHERE key='config'").fetchone()[0])
    state = json.loads(db.execute("SELECT state FROM run").fetchone()[0])
    return meta, state


def _get_beat(db, idx):
    row = db.execute("SELECT body FROM beats WHERE idx=?", (idx,)).fetchone()
    return json.loads(row[0]) if row else None


def _next_action(phase):
    return {
        "draft": "draft",
        "select": "select",
        "read": "read",
        "decide": "next | more | patch | draft",
        "done": "export",
    }.get(phase, "show")


def _show_payload(db, meta, state):
    draft = assemble_markdown(meta, state["accepted_turns"])
    out = {
        "phase": state["phase"],
        "beat_index": state["beat_index"],
        "total_beats": meta["total_beats"],
        "draft": draft,
        "usage": usage_summary(state["usage"]),
        "action": _next_action(state["phase"]),
    }
    if state.get("candidate_batch_id"):
        out["candidate_batch_id"] = state["candidate_batch_id"]
    if state["phase"] != "done":
        out["current_beat"] = _get_beat(db, state["beat_index"])
        out["beat_header_emitted"] = bool(state.get("beat_header_emitted", False))
    if state.get("candidates"):
        out["candidates"] = [
            {
                "choice": c["choice"],
                "text": c["text"],
                "finish_reason": c.get("finish_reason"),
                "truncated": bool(c.get("truncated", c.get("finish_reason") == "length")),
                **({"checks": c["checks"]} if "checks" in c else {}),
            }
            for c in state["candidates"]
        ]
    if state.get("pending") is not None:
        out["pending"] = state["pending"]
    if state.get("pending_preferences"):
        out["pending_preference_count"] = len(state["pending_preferences"])
    return out


def cmd_start(args):
    try:
        raw = sys.stdin.read() if args.beats == "-" else Path(args.beats).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        raise Stop("Could not read beats JSON file.") from None
    try:
        data = json.loads(raw)
    except ValueError:
        raise Stop("Invalid JSON in beats file.") from None
    meta, beats, ignored_keys = validate_beats_spec(
        data, context_override=getattr(args, "context", None), mode="session"
    )
    context = meta["context"]
    use_profile = not getattr(args, "no_profile", False)
    meta, prof_info = _merge_profile_into_meta(meta, context, use_profile=use_profile)
    meta["profile_home"] = str(profile_dir().resolve())
    target_dir = session_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    fd, filename = tempfile.mkstemp(dir=target_dir, prefix="persimmon-write-", suffix=".db")
    os.close(fd)
    try:
        _chmod_private(filename, 0o600)
        with sqlite3.connect(filename) as db:
            db.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
            db.execute("CREATE TABLE beats (idx INTEGER PRIMARY KEY, body TEXT)")
            db.execute("CREATE TABLE run (state TEXT)")
            db.execute("INSERT INTO meta VALUES ('config', ?)", (json.dumps(meta, ensure_ascii=False),))
            db.executemany(
                "INSERT INTO beats VALUES (?, ?)",
                ((i, json.dumps(b, ensure_ascii=False)) for i, b in enumerate(beats, 1)),
            )
            state = {
                "phase": "draft",
                "rev": 0,
                "active_draft": None,
                "candidate_batch_id": None,
                "patched": False,
                "turn_counter": 0,
                "beat_index": 1,
                "beat_header_emitted": False,
                "accepted_turns": [],
                "candidates": [],
                "pending": None,
                "selected_choice": None,
                "pending_editor_prompt": None,
                "ticket": None,
                "pending_preferences": [],
                "usage": {
                    "calls": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "microdollars": 0,
                },
            }
            db.execute("INSERT INTO run VALUES (?)", (json.dumps(state, ensure_ascii=False),))
        db.close()
    except Exception:
        Path(filename).unlink(missing_ok=True)
        raise
    sid = Path(filename).stem.removeprefix("persimmon-write-")
    res = {
        "session": sid,
        "total_beats": len(beats),
        "context": context,
        "profile_used": prof_info,
        "action": "show",
    }
    if ignored_keys:
        res["ignored_keys"] = ignored_keys
    return res


def _decision_signature_from_entry(entry):
    sig = {
        "context": entry.get("context"),
        "outcome": entry.get("outcome"),
        "pick": entry.get("pick"),
        "edited": entry.get("edited"),
        "original": entry.get("original"),
        "note": entry.get("note"),
    }
    if entry.get("sources"):
        sig["sources"] = list(entry.get("sources"))
    return sig


def _record_preference_entry_locked(
    rec_id,
    context,
    outcome,
    chosen,
    rejected,
    pick=None,
    edited=None,
    original=None,
    note=None,
    source=None,
    sources=None,
    supersedes=None,
):
    entry = {
        "id": rec_id,
        "ts": _utc_now(),
        "provenance": "author",
        "approved": True,
        "context": context,
        "outcome": outcome,
        "pick": pick,
        "chosen": chosen,
        "edited": edited.strip() if isinstance(edited, str) and edited.strip() else None,
        "rejected": list(rejected),
        "original": original.strip() if isinstance(original, str) and original.strip() else None,
        "note": note.strip() if isinstance(note, str) and note.strip() else None,
    }
    if sources:
        entry["sources"] = list(sources)
    if source:
        entry["source"] = source
    if supersedes:
        entry["supersedes"] = supersedes
    _append_private_jsonl(profile_dir() / "preferences.jsonl", entry)
    return entry


def _reroll_snapshot_path(reroll_id):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{4,32}", reroll_id):
        raise Stop(f"Invalid reroll ID '{reroll_id}'.")
    return _ensure_rerolls_dir() / f"{reroll_id}.json"


def _parse_stop_usd_micro(raw_val):
    """Parse --stop-usd as an exact Decimal microdollar threshold (avoiding IEEE 754 float drift)."""
    try:
        dec = Decimal(str(raw_val).strip())
    except InvalidOperation:
        raise Stop("--stop-usd must be a positive finite decimal number.") from None
    if not dec.is_finite() or dec <= 0 or dec > Decimal("1000000"):
        raise Stop("--stop-usd must be between 0 and 1,000,000 USD.")
    try:
        micro = dec * Decimal("1000000")
    except (InvalidOperation, Overflow):
        raise Stop("--stop-usd magnitude is unsupported.") from None
    return dec, micro


def _validate_snapshot_obj(obj, label):
    if (
        not isinstance(obj, dict)
        or not isinstance(obj.get("reroll_id"), str)
        or not re.fullmatch(r"[a-zA-Z0-9_-]{4,32}", obj["reroll_id"])
        or (obj.get("ts") is not None and not isinstance(obj.get("ts"), str))
        or obj.get("context") not in VALID_CONTEXTS
        or not isinstance(obj.get("candidates"), list)
        or not all(isinstance(c, dict) and isinstance(c.get("text"), str) for c in obj["candidates"])
    ):
        raise Stop(f"Malformed reroll snapshot '{label}'.")
    return obj


def _list_reroll_snapshots():
    rdir = profile_dir() / "rerolls"
    if not rdir.is_dir():
        return []
    snaps = []
    for path in sorted(rdir.glob("*.json")):
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
            _validate_snapshot_obj(obj, path.stem)
            snaps.append((path, obj))
        except (OSError, ValueError, Stop):
            continue
    snaps.sort(key=lambda pair: str(pair[1].get("ts") or ""))
    return snaps


def _prune_old_snapshots(active_by_id, max_recorded=100, max_unrecorded=50):
    snaps = _list_reroll_snapshots()
    recorded = [(p, s) for p, s in snaps if f"reroll:{s['reroll_id']}" in active_by_id]
    unrecorded = [(p, s) for p, s in snaps if f"reroll:{s['reroll_id']}" not in active_by_id]
    if len(recorded) > max_recorded:
        for p, _ in recorded[: len(recorded) - max_recorded]:
            p.unlink(missing_ok=True)
    if len(unrecorded) > max_unrecorded:
        for p, _ in unrecorded[: len(unrecorded) - max_unrecorded]:
            p.unlink(missing_ok=True)


def cmd_reroll(args, client_factory=PersimmonClient):
    if args.n < 1 or args.n > 10:
        raise Stop("--n must be between 1 and 10.")
    if args.max_tokens < 1:
        raise Stop("--max-tokens must be positive.")
    stop_usd_dec, stop_micro = _parse_stop_usd_micro(args.stop_usd)
    try:
        raw = sys.stdin.read() if args.beats == "-" else Path(args.beats).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        raise Stop("Could not read beats JSON file.") from None
    try:
        data = json.loads(raw)
    except ValueError:
        raise Stop("Invalid JSON in beats file.") from None
    meta, beats, ignored_keys = validate_beats_spec(data, context_override=args.context, mode="reroll")
    if len(beats) != 1:
        raise Stop("reroll expects a 1-beat JSON file. Use start + draft for multi-beat posts.")
    context = meta["context"]
    beat = beats[0]
    original = (
        args.original
        if args.original is not None
        else (_opt_str(data, "original", "") or beat.get("original") or "")
    )
    prec_raw = data.get("preceding")
    if prec_raw is None:
        preceding = []
    elif isinstance(prec_raw, str):
        preceding = [p.strip() for p in re.split(r"\n\s*\n", prec_raw) if p.strip()]
    elif isinstance(prec_raw, list):
        if not all(isinstance(x, str) for x in prec_raw):
            raise Stop("Global 'preceding' entries must be strings.")
        preceding = [x.strip() for x in prec_raw if x.strip()]
    else:
        raise Stop("Global 'preceding' must be a string or list of strings.")
    meta, prof_info = _merge_profile_into_meta(meta, context, use_profile=not args.no_profile)
    # Always preserve title/deck context even when preceding paragraphs are supplied
    live_prompt = build_editor_prompt(
        meta,
        beat,
        len(preceding) + 1,
        is_continuation=False,
        note=args.note,
        include_header=bool(meta.get("title") or meta.get("deck")),
    )
    setup_payload = build_setup_payload(meta)
    prior_turns = [
        {"editor_prompt": f"Accepted paragraph {i} (already finalized; maintain continuity).", "text": p}
        for i, p in enumerate(preceding, 1)
    ]
    history = build_turns_history(meta, prior_turns, live_prompt)
    turn_request = {
        "tier": args.tier,
        "speaker": meta["author"],
        "max_tokens": args.max_tokens,
        "turns": history,
    }
    if args.dry_run:
        res = {
            "dry_run": True,
            "context": context,
            "n": args.n,
            "profile_used": prof_info,
            "setup": setup_payload,
            "turn_request": turn_request,
        }
        if ignored_keys:
            res["ignored_keys"] = ignored_keys
        return res
    key = load_api_key(args.key_file)
    client = client_factory(key)
    rate_in, rate_out = RATES_MICRODOLLARS[args.tier]
    usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "microdollars": 0}
    grounded = list(beat.get("facts", [])) + list(preceding)
    for fld in ("title", "deck"):
        if meta.get(fld):
            grounded.append(meta[fld])
    if beat.get("heading"):
        grounded.append(beat["heading"])
    if beat.get("direction"):
        grounded.append(beat["direction"])
    candidates = []
    cleanup_warnings = []
    stopped_reason = None
    for choice in range(1, args.n + 1):
        if Decimal(usage["microdollars"]) >= stop_micro:
            msg = f"Budget cap reached (${usage['microdollars'] / 1e6:.6f} >= --stop-usd ${stop_usd_dec})."
            if candidates:
                stopped_reason = msg
                break
            raise Stop(msg)
        try:
            res = client.generate(setup_payload, args.tier, meta["author"], args.max_tokens, history)
            pt, ct = _extract_valid_usage(res)
        except (Stop, KeyError, TypeError, ValueError) as exc:
            msg = str(exc) if isinstance(exc, Stop) else f"Malformed Persimmon response ({type(exc).__name__})."
            if candidates:
                stopped_reason = msg
                break
            raise Stop(msg) from None
        if res.get("cleanup_warning"):
            cleanup_warnings.append(res["cleanup_warning"])
        usage["calls"] += 1
        usage["prompt_tokens"] += pt
        usage["completion_tokens"] += ct
        usage["microdollars"] += rate_in * pt + rate_out * ct
        raw_content = res.get("content")
        if raw_content is not None and not isinstance(raw_content, str):
            msg = "Persimmon returned non-string content. Stopped without retry."
            if candidates:
                stopped_reason = msg
                break
            extra = f" (est_usd=${usage['microdollars'] / 1e6:.6f}"
            if cleanup_warnings:
                extra += f"; {cleanup_warnings[-1]}"
            extra += ")"
            raise Stop(msg + extra)
        text = (raw_content or "").strip()
        if not text:
            msg = "Persimmon returned empty content. Stopped without retry."
            if candidates:
                stopped_reason = msg
                break
            extra = f" (est_usd=${usage['microdollars'] / 1e6:.6f}"
            if cleanup_warnings:
                extra += f"; {cleanup_warnings[-1]}"
            extra += ")"
            raise Stop(msg + extra)
        finish_reason = res.get("finish_reason")
        candidates.append(
            {
                "choice": choice,
                "text": text,
                "finish_reason": finish_reason,
                "truncated": finish_reason == "length",
                "checks": check_hygiene(text, grounded),
            }
        )

    reroll_id = None
    snapshot_warning = None
    if not args.no_profile:
        cand_reroll_id = secrets.token_hex(4)
        snapshot = {
            "reroll_id": cand_reroll_id,
            "ts": _utc_now(),
            "context": context,
            "original": original or None,
            "candidates": [
                {
                    "choice": c["choice"],
                    "text": c["text"],
                    "truncated": bool(c.get("truncated")),
                    "checks": c.get("checks"),
                }
                for c in candidates
            ],
            "recorded": None,
        }
        try:
            with _profile_lock():
                snap_path = _reroll_snapshot_path(cand_reroll_id)
                _write_private_text(snap_path, json.dumps(snapshot, ensure_ascii=False, indent=2))
                reroll_id = cand_reroll_id
                try:
                    _, active_by_id = _resolve_active_preferences_map(_load_preferences_raw())
                    _prune_old_snapshots(active_by_id)
                except (OSError, Stop):
                    pass
        except (OSError, Stop) as exc:
            snapshot_warning = (
                f"Paid candidates preserved, but saving reroll snapshot failed ({type(exc).__name__}: {exc})."
            )

    out = {
        "reroll_id": reroll_id,
        "context": context,
        "profile_used": prof_info,
        "candidates": candidates,
        "usage": usage_summary(usage),
        "action": "present_choices_then_record" if reroll_id else "present_choices",
    }
    if snapshot_warning:
        out["snapshot_warning"] = snapshot_warning
    if stopped_reason:
        out["partial"] = True
        out["stopped_reason"] = stopped_reason
    if cleanup_warnings:
        out["cleanup_warnings"] = cleanup_warnings
    if ignored_keys:
        out["ignored_keys"] = ignored_keys
    return out


def _resolve_reroll_id_locked(explicit_id, active_by_id, for_undo=False):
    if explicit_id:
        snap_path = _reroll_snapshot_path(explicit_id)
        if not snap_path.is_file():
            raise Stop(f"Reroll snapshot '{explicit_id}' not found. Run reroll first or check the ID.")
        try:
            snap = json.loads(snap_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise Stop(f"Malformed reroll snapshot '{explicit_id}'.") from None
        return snap_path, _validate_snapshot_obj(snap, explicit_id)

    snaps = _list_reroll_snapshots()
    if for_undo:
        recorded = [(p, s) for p, s in snaps if f"reroll:{s['reroll_id']}" in active_by_id]
        if len(recorded) == 1:
            return recorded[0]
        if not recorded:
            raise Stop("No recorded reroll found to undo.")
        ids = ", ".join(s["reroll_id"] for _, s in recorded[-5:])
        raise Stop(f"Multiple recorded rerolls exist ({ids}). Pass the reroll ID explicitly with --undo.")

    unrecorded = [(p, s) for p, s in snaps if f"reroll:{s['reroll_id']}" not in active_by_id]
    if len(unrecorded) == 1:
        return unrecorded[0]
    if len(unrecorded) > 1:
        listing = ", ".join(f"{s['reroll_id']} ({s['context']})" for _, s in unrecorded[-5:])
        raise Stop(
            f"Multiple unrecorded rerolls exist: {listing}. Pass the reroll ID explicitly: record <reroll_id> --pick N."
        )
    raise Stop("No unrecorded reroll found. Run reroll first, or pass a specific reroll ID with --replace/--undo.")


def _split_paragraphs_preserve(text):
    return [p.strip() for p in re.split(r"\n\s*\n+", text.strip()) if p.strip()]


def _common_sentence_prefix(texts):
    if len(texts) < 2:
        return ""
    # Split into sentence chunks (keeping trailing whitespace) and take longest exact common prefix
    split_re = re.compile(r"(?<=[.!?])\s+")
    parts_list = []
    for t in texts:
        chunks = []
        pos = 0
        for m in split_re.finditer(t):
            chunks.append(t[pos : m.end()])
            pos = m.end()
        if pos < len(t):
            chunks.append(t[pos:])
        parts_list.append(chunks)
    prefix = []
    for group in zip(*parts_list):
        if len(set(group)) == 1:
            prefix.append(group[0])
        else:
            break
    candidate = "".join(prefix)
    # Never leave any variant completely empty after stripping the shared prefix
    if candidate and all(len(t) > len(candidate) for t in texts):
        return candidate
    return ""


def _build_remix_model(candidates, start_choice=None, context=None):
    choices = [str(c["choice"]) for c in candidates]
    if not choices:
        raise Stop("Reroll snapshot has no candidates.")
    start = str(start_choice) if start_choice is not None else choices[0]
    if start not in choices:
        raise Stop(f"--start must be one of {', '.join(choices)}.")

    para_lists = [_split_paragraphs_preserve(c["text"]) for c in candidates]
    same_count = len({len(pl) for pl in para_lists}) == 1 and len(para_lists[0]) > 0
    paragraphs = []
    fallback_whole = not same_count
    if same_count:
        for idx in range(len(para_lists[0])):
            col = [pl[idx] for pl in para_lists]
            if len(set(col)) == 1:
                paragraphs.append({"shared": col[0]})
            else:
                prefix = _common_sentence_prefix(col)
                entry = {}
                if prefix:
                    entry["shared"] = prefix
                entry["takes"] = {
                    str(c["choice"]): col[i][len(prefix) :] for i, c in enumerate(candidates)
                }
                paragraphs.append(entry)
    else:
        paragraphs.append(
            {"takes": {str(c["choice"]): c["text"].strip() for c in candidates}}
        )

    labels = ", ".join(choices)
    hint = f"Pick a version ({labels}). Click text to edit."
    copy_label = "Copy post" if context == "x" else "Copy text"
    return {
        "start": start,
        "hint": hint,
        "copyLabel": copy_label,
        "paragraphs": paragraphs,
        "fallback_whole_post": fallback_whole,
    }


def _render_remix_markdown(model, reroll_id):
    lines = []
    var_idx = 0
    for p in model["paragraphs"]:
        shared = p.get("shared")
        takes = p.get("takes")
        if shared and not takes:
            lines.append(shared)
            lines.append("")
            continue
        var_idx += 1
        letter = chr(ord("a") + var_idx - 1) if var_idx <= 26 else f"p{var_idx}"
        if shared:
            lines.append(f"**Shared opening:** {shared.strip()}")
        lines.append(f"**Part {letter}**")
        for k, val in takes.items():
            lines.append(f"- `{letter}{k}`: {val}")
        lines.append("")
    lines.append(f"Reply with a pick (e.g. `1`, `2`, `3`), a mix (e.g. `a2 b3`), `full 2`, or `keep` (reroll `{reroll_id}`).")
    return "\n".join(lines).strip()


def _detect_contributing_sources(candidates, edited_text):
    """Best-effort detection of which candidate numbers contributed verbatim paragraphs/clauses to an edited mix."""
    if not edited_text:
        return []
    edited_paras = _split_paragraphs_preserve(edited_text)
    if not edited_paras:
        return []
    sources = []
    for para in edited_paras:
        best_choices = []
        best_score = 0.0
        for c in candidates:
            c_paras = _split_paragraphs_preserve(c["text"])
            # Exact paragraph match or high token overlap against any paragraph in candidate
            if para in c_paras:
                score = 1.0
            else:
                p_words = set(re.findall(r"[a-zA-Z0-9']+", para.lower()))
                score = 0.0
                for cp in c_paras:
                    cp_words = set(re.findall(r"[a-zA-Z0-9']+", cp.lower()))
                    if p_words and cp_words:
                        inter = len(p_words & cp_words)
                        score = max(score, inter / max(len(p_words), len(cp_words)))
            if score > best_score + 1e-6:
                best_score = score
                best_choices = [c["choice"]]
            elif abs(score - best_score) <= 1e-6 and score > 0:
                best_choices.append(c["choice"])
        # Only attribute when one candidate uniquely wins this paragraph with strong overlap
        if len(best_choices) == 1 and best_score >= 0.65:
            if best_choices[0] not in sources:
                sources.append(best_choices[0])
    return sorted(sources)


def _parse_sources_arg(raw_sources, max_choice):
    if not raw_sources:
        return None
    parts = [p.strip() for p in str(raw_sources).split(",") if p.strip()]
    if not parts:
        raise Stop("--sources must be a comma-separated list of take numbers, e.g. --sources 2,3.")
    nums = []
    for p in parts:
        try:
            n = int(p)
        except ValueError:
            raise Stop(f"Invalid take number '{p}' in --sources.") from None
        if n < 1 or n > max_choice:
            raise Stop(f"--sources values must be between 1 and {max_choice}.")
        if n not in nums:
            nums.append(n)
    return sorted(nums)


def cmd_remix(args):
    pos_id = getattr(args, "reroll_id_pos", None)
    flag_id = getattr(args, "reroll_id_flag", None)
    if pos_id and flag_id and pos_id != flag_id:
        raise Stop(f"Conflicting reroll IDs passed: '{pos_id}' vs '{flag_id}'.")
    explicit_id = pos_id or flag_id

    with _profile_lock():
        raw_prefs = _load_preferences_raw()
        _, active_by_id = _resolve_active_preferences_map(raw_prefs)
        _, snap = _resolve_reroll_id_locked(explicit_id, active_by_id, for_undo=False)

    rid = snap["reroll_id"]
    candidates = snap["candidates"]
    model = _build_remix_model(candidates, start_choice=args.start, context=snap.get("context"))
    html_out = None
    if args.html:
        template_path = Path(__file__).resolve().parents[1] / "assets" / "remix.html"
        if not template_path.is_file():
            raise Stop(f"Remix HTML template missing at {template_path}.")
        template = template_path.read_text(encoding="utf-8")
        payload = json.dumps(
            {
                "start": model["start"],
                "hint": model["hint"],
                "copyLabel": model["copyLabel"],
                "paragraphs": model["paragraphs"],
            },
            ensure_ascii=False,
        ).replace("</", "<\\/")
        rendered = template.replace("__REMIX_DATA_JSON__", payload)
        out_path = Path(args.html).expanduser().resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
        html_out = str(out_path)

    res = {
        "reroll_id": rid,
        "context": snap.get("context"),
        "start": model["start"],
        "paragraph_count": len(model["paragraphs"]),
        "variable_paragraphs": sum(1 for p in model["paragraphs"] if "takes" in p),
        "fallback_whole_post": model["fallback_whole_post"],
        "markdown": _render_remix_markdown(model, rid),
    }
    if html_out:
        res["html_path"] = html_out
    return res


def cmd_record(args):
    pos_id = getattr(args, "reroll_id_pos", None)
    flag_id = getattr(args, "reroll_id_flag", None)
    if pos_id and flag_id and pos_id != flag_id:
        raise Stop(f"Conflicting reroll IDs passed: '{pos_id}' vs '{flag_id}'.")
    explicit_id = pos_id or flag_id

    raw_sources = getattr(args, "sources", None)
    mode_count = sum(bool(x) for x in (args.pick is not None, args.keep, args.undo))
    if mode_count == 0 and raw_sources is None:
        raise Stop("Pass exactly one of --pick N, --keep, --undo, or --sources N,M with --edited.")
    if mode_count > 1:
        raise Stop("Pass only one of --pick N, --keep, or --undo.")
    if raw_sources is not None and (args.keep or args.undo):
        raise Stop("--sources cannot be combined with --keep or --undo.")

    with _profile_lock():
        # Ledger is authoritative for whether a reroll is recorded, replaced, or undone
        raw_prefs = _load_preferences_raw()
        active_list, active_by_id = _resolve_active_preferences_map(raw_prefs)
        snap_path, snap = _resolve_reroll_id_locked(explicit_id, active_by_id, for_undo=args.undo)
        rid = snap["reroll_id"]
        rec_id = f"reroll:{rid}"
        context = snap["context"]  # Strictly bound to the snapshot context; never cross-retagged
        prior_entry = active_by_id.get(rec_id)

        if args.undo:
            if prior_entry is None:
                raise Stop(f"Reroll '{rid}' has no active recorded decision to undo.")
            _append_private_jsonl(
                profile_dir() / "preferences.jsonl",
                {
                    "id": rec_id,
                    "ts": _utc_now(),
                    "provenance": "author",
                    "context": context,
                    "outcome": "undo",
                },
            )
            snap["recorded"] = None
            snap_warning = None
            try:
                _write_private_text(snap_path, json.dumps(snap, ensure_ascii=False, indent=2))
            except OSError as exc:
                snap_warning = f"Ledger updated, but snapshot cache update failed ({type(exc).__name__})."
            total = len(_load_preferences())
            out = {
                "undone": True,
                "reroll_id": rid,
                "context": context,
                "preference_count": total,
                "profile_dir": str(profile_dir()),
            }
            if snap_warning:
                out["warning"] = snap_warning
            return out

        candidates = snap["candidates"]
        original = args.original if args.original is not None else snap.get("original")
        edited = sys.stdin.read() if args.edited == "-" else args.edited
        edited_clean = edited.strip() if isinstance(edited, str) and edited.strip() else None
        original_clean = original.strip() if isinstance(original, str) and original.strip() else None
        note_clean = args.note.strip() if isinstance(args.note, str) and args.note.strip() else None

        sources_list = _parse_sources_arg(raw_sources, len(candidates)) if raw_sources is not None else None
        if args.keep:
            if not original_clean and not edited_clean:
                raise Stop("When using --keep, pass --original TEXT (or set 'original' in the beat JSON).")
            outcome = "keep"
            chosen = original_clean or edited_clean
            rejected = [c["text"] for c in candidates]
            pick_val = None
        elif args.pick is not None:
            if args.pick < 1 or args.pick > len(candidates):
                raise Stop(f"--pick must be between 1 and {len(candidates)}.")
            outcome = "pick"
            chosen = candidates[args.pick - 1]["text"]
            pick_val = args.pick
            if sources_list is not None:
                if pick_val not in sources_list:
                    sources_list = sorted(sources_list + [pick_val])
                excluded = set(sources_list)
            elif edited_clean:
                detected = _detect_contributing_sources(candidates, edited_clean)
                if len(detected) > 1 and pick_val in detected:
                    sources_list = detected
                    excluded = set(sources_list)
                else:
                    excluded = {pick_val}
            else:
                excluded = {pick_val}
            rejected = [c["text"] for idx, c in enumerate(candidates, 1) if idx not in excluded]
        else:
            if not edited_clean:
                raise Stop("When recording a remix with --sources, pass --edited TEXT (or - with stdin).")
            outcome = "mix"
            chosen = edited_clean
            pick_val = sources_list[0] if len(sources_list) == 1 else None
            excluded = set(sources_list)
            rejected = [c["text"] for idx, c in enumerate(candidates, 1) if idx not in excluded]

        decision_sig = {
            "context": context,
            "outcome": outcome,
            "pick": pick_val,
            "edited": edited_clean,
            "original": original_clean,
            "note": note_clean,
        }
        if sources_list:
            decision_sig["sources"] = sources_list
        if prior_entry is not None:
            prior_sig = _decision_signature_from_entry(prior_entry)
            if prior_sig == decision_sig:
                preview_src = edited_clean or chosen
                return {
                    "recorded": True,
                    "idempotent": True,
                    "reroll_id": rid,
                    "context": context,
                    "outcome": outcome,
                    "chosen_preview": preview_src[:100],
                    "preference_count": len(active_list),
                    "profile_dir": str(profile_dir()),
                    "action": "ready",
                }
            if not args.replace:
                raise Stop(
                    f"Reroll '{rid}' was already recorded (outcome={prior_entry.get('outcome')}, "
                    f"pick={prior_entry.get('pick')}). Pass --replace to supersede or --undo to revert."
                )

        supersedes = prior_entry.get("ts") if prior_entry is not None else None
        entry = _record_preference_entry_locked(
            rec_id=rec_id,
            context=context,
            outcome=outcome,
            chosen=chosen,
            rejected=rejected,
            pick=pick_val,
            edited=edited_clean,
            original=original_clean,
            note=note_clean,
            source=f"reroll:{rid}",
            sources=sources_list,
            supersedes=supersedes,
        )
        snap["recorded"] = {**decision_sig, "recorded_utc": entry["ts"]}
        snap_warning = None
        try:
            _write_private_text(snap_path, json.dumps(snap, ensure_ascii=False, indent=2))
        except OSError as exc:
            snap_warning = f"Preference recorded in ledger, but snapshot cache update failed ({type(exc).__name__})."
        total = len(_load_preferences())
        ctx_total = len(_load_preferences(context=context))
        preview_src = edited_clean or chosen
        out = {
            "recorded": True,
            "reroll_id": rid,
            "context": context,
            "outcome": outcome,
            "chosen_preview": preview_src[:100],
            "preference_count": total,
            "context_preference_count": ctx_total,
            "profile_dir": str(profile_dir()),
            "action": "ready",
        }
        if snap_warning:
            out["warning"] = snap_warning
        if prior_entry is not None:
            out["replaced"] = True
        elif ctx_total > 0 and ctx_total % DISTILL_EVERY_N == 0:
            out["action"] = "distill_notes"
            out["hint"] = (
                f"{ctx_total} '{context}' preferences recorded; inspect "
                f"'profile show --context {context} --prefs 10' and update notes via "
                f"'profile set-notes --context {context} - <<'EOF'' if clear patterns emerged."
            )
        return out


def cmd_profile(args):
    sub = args.profile_op
    pdir = profile_dir()

    if sub == "status":
        refs = _load_references()
        prefs = _load_preferences()
        by_ctx = {}
        for item in refs:
            c = item["context"]
            by_ctx[c] = by_ctx.get(c, 0) + 1
        ctx = getattr(args, "context", None)
        notes = _load_voice_notes_for_context(ctx or "general")
        if ctx:
            eligible = by_ctx.get(ctx, 0) + (0 if ctx == "general" else by_ctx.get("general", 0))
            initialized = eligible >= MIN_REF_SLOTS
        else:
            eligible = len(refs)
            initialized = len(refs) >= MIN_REF_SLOTS
        out = {
            "initialized": initialized,
            "home": str(pdir),
            "reference_count": len(refs),
            "min_references": MIN_REF_SLOTS,
            "preference_count": len(prefs),
            "has_voice_profile": bool(notes),
            "references_by_context": by_ctx,
            "action": "ready" if initialized else "onboard_ask_references",
        }
        if ctx:
            out["context"] = ctx
            out["context_reference_count"] = eligible
            out["context_has_notes"] = bool(notes)
        return out

    if sub == "add-ref":
        text = (sys.stdin.read() if args.text == "-" else args.text).strip()
        if not text:
            raise Stop("Reference text cannot be empty.")
        if len(text) > MAX_REF_CHARS:
            raise Stop(f"Reference text exceeds {MAX_REF_CHARS} characters. Store a shorter excerpt.")
        if args.context not in VALID_CONTEXTS:
            raise Stop(f"Invalid context '{args.context}'. Must be one of: {', '.join(VALID_CONTEXTS)}.")
        with _profile_lock() as locked_dir:
            refs = _load_references()
            ref_id = f"ref_{secrets.token_hex(3)}"
            refs.append(
                {
                    "id": ref_id,
                    "context": args.context,
                    "text": text,
                    "source": (args.source or "").strip() or None,
                    "added_utc": _utc_now(),
                }
            )
            _write_private_text(locked_dir / "references.json", json.dumps(refs, ensure_ascii=False, indent=2))
            return {
                "added": True,
                "id": ref_id,
                "context": args.context,
                "reference_count": len(refs),
                "home": str(locked_dir),
            }

    if sub == "rm-ref":
        target = args.ref.strip()
        if not target:
            raise Stop("Specify a reference ID (from 'profile show') or 1-based global index to remove.")
        with _profile_lock() as locked_dir:
            refs = _load_references()
            if not refs:
                raise Stop("No stored references to remove.")
            remove_idx = None
            for i, item in enumerate(refs):
                if item.get("id") == target:
                    remove_idx = i
                    break
            if remove_idx is None and target.isdigit():
                idx = int(target)
                if 1 <= idx <= len(refs):
                    remove_idx = idx - 1
            if remove_idx is None:
                raise Stop(f"Reference '{target}' not found. Run 'profile show' to inspect reference IDs.")
            removed = refs.pop(remove_idx)
            _write_private_text(locked_dir / "references.json", json.dumps(refs, ensure_ascii=False, indent=2))
            return {
                "removed": True,
                "id": removed.get("id"),
                "context": removed.get("context"),
                "reference_count": len(refs),
            }

    if sub == "set-notes":
        text = (sys.stdin.read() if args.text == "-" else args.text).strip()
        if not text:
            raise Stop("Voice profile notes cannot be empty.")
        if len(text) > MAX_NOTES_CHARS:
            raise Stop(f"Voice profile notes exceed {MAX_NOTES_CHARS} characters. Keep notes concise.")
        ctx = args.context
        if ctx not in VALID_CONTEXTS:
            raise Stop(f"Invalid context '{ctx}'. Must be one of: {', '.join(VALID_CONTEXTS)}.")
        line_count = len(text.splitlines())
        with _profile_lock() as locked_dir:
            notes_path = _notes_path(locked_dir, ctx)
            replaced_lines = 0
            backup_path = None
            if notes_path.is_file():
                backup_path = notes_path.with_name(notes_path.name + ".bak")
                try:
                    prev = notes_path.read_text(encoding="utf-8")
                    replaced_lines = len(prev.splitlines())
                    _write_private_text(backup_path, prev)
                except UnicodeDecodeError:
                    raw_prev = notes_path.read_bytes()
                    replaced_lines = len(raw_prev.splitlines())
                    fd, tmp_bak = tempfile.mkstemp(dir=locked_dir, prefix=f".{backup_path.name}.", suffix=".tmp")
                    try:
                        _chmod_private(tmp_bak, 0o600)
                        with os.fdopen(fd, "wb") as fh:
                            fh.write(raw_prev)
                            fh.flush()
                            os.fsync(fh.fileno())
                        os.replace(tmp_bak, backup_path)
                        _chmod_private(backup_path, 0o600)
                    except Exception:
                        Path(tmp_bak).unlink(missing_ok=True)
                        raise
            _write_private_text(notes_path, text + "\n")
            res = {
                "saved": True,
                "context": ctx,
                "lines": line_count,
                "replaced_lines": replaced_lines,
                "path": str(notes_path),
            }
            if backup_path is not None:
                res["backup_path"] = str(backup_path)
            if line_count > 25:
                res["warning"] = "Voice profile exceeds 25 lines; consider keeping it concise for higher signal."
            return res

    if sub == "show":
        refs = _load_references()
        ctx = getattr(args, "context", None)
        indexed_refs = [{**r, "index": i} for i, r in enumerate(refs, 1)]
        if ctx:
            filtered_refs = [r for r in indexed_refs if r["context"] in (ctx, "general")]
            notes = _load_voice_notes_for_context(ctx)
            scoped_prefs = _load_preferences(context=ctx)
        else:
            filtered_refs = indexed_refs
            notes = _load_voice_notes_for_context("general")
            scoped_prefs = _load_preferences()
        limit = max(0, int(args.limit))
        shown_refs = filtered_refs[-limit:] if limit and len(filtered_refs) > limit else filtered_refs
        out = {
            "home": str(pdir),
            "voice_profile": notes,
            "total_references": len(filtered_refs),
            "references": shown_refs,
            "truncated_references": len(filtered_refs) > len(shown_refs),
            "preference_count": len(scoped_prefs),
        }
        if ctx:
            out["context"] = ctx
        if args.prefs > 0:
            cap_prefs = min(args.prefs, 50)
            out["recent_preferences"] = scoped_prefs[-cap_prefs:]
        return out

    raise Stop(f"Unknown profile command: {sub}")


def _grounded_texts_for_read(db, meta, state):
    texts = []
    if meta.get("title"):
        texts.append(meta["title"])
    if meta.get("deck"):
        texts.append(meta["deck"])
    seen_beats = set()
    for turn in state["accepted_turns"]:
        if turn.get("text"):
            texts.append(turn["text"])
        b_idx = turn.get("beat_index")
        if b_idx and b_idx not in seen_beats:
            seen_beats.add(b_idx)
            beat = _get_beat(db, b_idx)
            if beat:
                texts.extend(beat.get("facts", []))
                if beat.get("heading"):
                    texts.append(beat["heading"])
    cur = _get_beat(db, state["beat_index"])
    if cur:
        texts.extend(cur.get("facts", []))
        if cur.get("heading"):
            texts.append(cur["heading"])
        if cur.get("direction"):
            texts.append(cur["direction"])
    return texts


def _active_draft_is_busy(state):
    active = state.get("active_draft")
    if not isinstance(active, dict) or not active.get("token"):
        return False
    started = float(active.get("started_at", 0))
    return (time.time() - started) < DRAFT_LOCK_STALE_SECONDS


def _flush_pending_session_preferences(db):
    """Idempotently flush any durable pending_preferences from SQLite to the originating profile home."""
    meta, state = _read_db_snapshot(db)
    pending = list(state.get("pending_preferences") or [])
    if not pending:
        return 0, None
    origin_home = meta.get("profile_home")
    if not isinstance(origin_home, str) or not origin_home.strip():
        return (
            0,
            "Session metadata is missing originating profile_home; refusing automatic flush to prevent cross-profile leakage.",
        )
    current_home = str(profile_dir().resolve())
    if origin_home != current_home:
        return (
            0,
            f"Profile home mismatch: session belongs to '{origin_home}', not '{current_home}'.",
        )
    flushed_ids = []
    try:
        with _profile_lock():
            _, active_by_id = _resolve_active_preferences_map(_load_preferences_raw())
            for item in pending:
                rec_id = item["rec_id"]
                if rec_id not in active_by_id:
                    _record_preference_entry_locked(**item)
                    active_by_id[rec_id] = item
                flushed_ids.append(rec_id)
    except (Stop, OSError) as exc:
        return len(flushed_ids), str(exc)
    if flushed_ids:
        flushed_set = set(flushed_ids)
        with db:
            db.execute("BEGIN IMMEDIATE")
            _, fresh = _read_db_snapshot(db)
            fresh["pending_preferences"] = [
                p for p in (fresh.get("pending_preferences") or []) if p.get("rec_id") not in flushed_set
            ]
            db.execute("UPDATE run SET state=?", (json.dumps(fresh, ensure_ascii=False),))
    return len(flushed_ids), None


def cmd_draft(args, client_factory=PersimmonClient):
    if args.n < 1 or args.n > 10:
        raise Stop("--n must be between 1 and 10.")
    if args.max_tokens < 1:
        raise Stop("--max-tokens must be positive.")
    stop_usd_dec, stop_micro = _parse_stop_usd_micro(args.stop_usd)
    path = session_path(args.session)
    db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)
    draft_token = None
    try:
        _flush_pending_session_preferences(db)
        meta, state = _read_db_snapshot(db)
        if state["phase"] == "done":
            raise Stop("Session is complete. Use export to retrieve the finished post.")
        beat_index = state["beat_index"]
        beat = _get_beat(db, beat_index)
        if beat is None:
            raise Stop("Current beat not found.")
        is_cont = bool(state.get("beat_header_emitted", False))
        canonical_prompt = build_editor_prompt(meta, beat, beat_index, is_continuation=is_cont, note=None)
        live_prompt = build_editor_prompt(meta, beat, beat_index, is_continuation=is_cont, note=args.note)
        setup_payload = build_setup_payload(meta)
        history = build_turns_history(meta, state["accepted_turns"], live_prompt)
        turn_request = {
            "tier": args.tier,
            "speaker": meta["author"],
            "max_tokens": args.max_tokens,
            "turns": history,
        }
        if args.dry_run:
            return {
                "dry_run": True,
                "beat_index": beat_index,
                "n": args.n,
                "setup": setup_payload,
                "turn_request": turn_request,
                "usage": usage_summary(state["usage"]),
            }

        key = load_api_key(args.key_file)
        client = client_factory(key)
        rate_in, rate_out = RATES_MICRODOLLARS[args.tier]

        # Reserve one active generation slot atomically
        with db:
            db.execute("BEGIN IMMEDIATE")
            meta, state = _read_db_snapshot(db)
            if state["phase"] == "done":
                raise Stop("Session is complete. Use export to retrieve the finished post.")
            if _active_draft_is_busy(state) and not getattr(args, "force_unlock", False):
                raise Stop(
                    "Another draft is already in progress for this session. "
                    "Wait for it to finish, or pass --force-unlock if a previous process crashed."
                )
            beat_index = state["beat_index"]
            beat = _get_beat(db, beat_index)
            if beat is None:
                raise Stop("Current beat not found.")
            is_cont = bool(state.get("beat_header_emitted", False))
            canonical_prompt = build_editor_prompt(meta, beat, beat_index, is_continuation=is_cont, note=None)
            live_prompt = build_editor_prompt(meta, beat, beat_index, is_continuation=is_cont, note=args.note)
            setup_payload = build_setup_payload(meta)
            history = build_turns_history(meta, state["accepted_turns"], live_prompt)
            grounded = _grounded_texts_for_read(db, meta, state)
            draft_token = secrets.token_hex(6)
            expected_rev = int(state.get("rev", 0)) + 1
            expected_turns = len(state["accepted_turns"])
            state["rev"] = expected_rev
            state["active_draft"] = {"token": draft_token, "started_at": time.time()}
            db.execute("UPDATE run SET state=?", (json.dumps(state, ensure_ascii=False),))

        def check_lease_and_budget():
            """Verify ownership, renew lease, and return current microdollars atomically before each API call."""
            with db:
                db.execute("BEGIN IMMEDIATE")
                fresh = json.loads(db.execute("SELECT state FROM run").fetchone()[0])
                active = fresh.get("active_draft") or {}
                if (
                    fresh["phase"] == "done"
                    or int(fresh.get("rev", 0)) != expected_rev
                    or active.get("token") != draft_token
                    or fresh["beat_index"] != beat_index
                    or len(fresh["accepted_turns"]) != expected_turns
                    or bool(fresh.get("beat_header_emitted", False)) != is_cont
                ):
                    raise Stop(
                        "Draft lease was superseded by another operation. Stopped before making further API calls."
                    )
                fresh["active_draft"]["started_at"] = time.time()
                db.execute("UPDATE run SET state=?", (json.dumps(fresh, ensure_ascii=False),))
                return int(fresh["usage"].get("microdollars", 0))

        def before_paid_turn():
            cur_micro = check_lease_and_budget()
            if Decimal(cur_micro) >= stop_micro:
                raise Stop(
                    f"Budget cap reached (${cur_micro / 1e6:.6f} >= --stop-usd ${stop_usd_dec})."
                )

        supports_before_turn = "before_turn" in inspect.signature(client.generate).parameters

        def add_usage_delta(pt, ct, delta_micro):
            with db:
                db.execute("BEGIN IMMEDIATE")
                fresh = json.loads(db.execute("SELECT state FROM run").fetchone()[0])
                u = fresh["usage"]
                u["calls"] = int(u.get("calls", 0)) + 1
                u["prompt_tokens"] = int(u.get("prompt_tokens", 0)) + pt
                u["completion_tokens"] = int(u.get("completion_tokens", 0)) + ct
                u["microdollars"] = int(u.get("microdollars", 0)) + delta_micro
                if (fresh.get("active_draft") or {}).get("token") == draft_token:
                    fresh["active_draft"]["started_at"] = time.time()
                db.execute("UPDATE run SET state=?", (json.dumps(fresh, ensure_ascii=False),))
                return dict(u)

        candidates = []
        cleanup_warnings = []
        stopped_reason = None
        latest_usage = dict(state["usage"])

        for choice in range(1, args.n + 1):
            cur_micro = check_lease_and_budget()
            if Decimal(cur_micro) >= stop_micro:
                msg = f"Budget cap reached (${cur_micro / 1e6:.6f} >= --stop-usd ${stop_usd_dec})."
                if candidates:
                    stopped_reason = msg
                    break
                raise Stop(msg)
            try:
                gen_kwargs = {"before_turn": before_paid_turn} if supports_before_turn else {}
                res = client.generate(
                    setup_payload,
                    args.tier,
                    meta["author"],
                    args.max_tokens,
                    history,
                    **gen_kwargs,
                )
                pt, ct = _extract_valid_usage(res)
            except (Stop, KeyError, TypeError, ValueError) as exc:
                msg = str(exc) if isinstance(exc, Stop) else f"Malformed Persimmon response ({type(exc).__name__})."
                if candidates:
                    stopped_reason = msg
                    break
                raise Stop(msg) from None
            if res.get("cleanup_warning"):
                cleanup_warnings.append(res["cleanup_warning"])
            delta_micro = rate_in * pt + rate_out * ct
            latest_usage = add_usage_delta(pt, ct, delta_micro)
            raw_content = res.get("content")
            if raw_content is not None and not isinstance(raw_content, str):
                msg = "Persimmon returned non-string content. Stopped without retry."
                if candidates:
                    stopped_reason = msg
                    break
                extra = f" (est_usd=${latest_usage['microdollars'] / 1e6:.6f}"
                if cleanup_warnings:
                    extra += f"; {cleanup_warnings[-1]}"
                extra += ")"
                raise Stop(msg + extra)
            text = (raw_content or "").strip()
            if not text:
                msg = "Persimmon returned empty content. Stopped without retry."
                if candidates:
                    stopped_reason = msg
                    break
                extra = f" (est_usd=${latest_usage['microdollars'] / 1e6:.6f}"
                if cleanup_warnings:
                    extra += f"; {cleanup_warnings[-1]}"
                extra += ")"
                raise Stop(msg + extra)
            finish_reason = res.get("finish_reason")
            candidates.append(
                {
                    "choice": choice,
                    "text": text,
                    "finish_reason": finish_reason,
                    "truncated": finish_reason == "length",
                    "checks": check_hygiene(text, grounded),
                }
            )

        with db:
            db.execute("BEGIN IMMEDIATE")
            fresh = json.loads(db.execute("SELECT state FROM run").fetchone()[0])
            active = fresh.get("active_draft") or {}
            if (
                fresh["phase"] == "done"
                or int(fresh.get("rev", 0)) != expected_rev
                or active.get("token") != draft_token
                or fresh["beat_index"] != beat_index
                or len(fresh["accepted_turns"]) != expected_turns
                or bool(fresh.get("beat_header_emitted", False)) != is_cont
            ):
                if active.get("token") == draft_token:
                    fresh["active_draft"] = None
                    db.execute("UPDATE run SET state=?", (json.dumps(fresh, ensure_ascii=False),))
                draft_token = None
                raise Stop("Session state changed during draft. Run show to inspect.")
            fresh["active_draft"] = None
            fresh["rev"] = expected_rev + 1
            fresh["candidate_batch_id"] = secrets.token_hex(4)
            fresh["patched"] = False
            fresh["candidates"] = candidates
            fresh["pending_editor_prompt"] = canonical_prompt
            fresh["ticket"] = None
            if len(candidates) == 1:
                fresh["pending"] = candidates[0]["text"]
                fresh["selected_choice"] = 1
                fresh["phase"] = "read"
            else:
                fresh["pending"] = None
                fresh["selected_choice"] = None
                fresh["phase"] = "select"
            db.execute("UPDATE run SET state=?", (json.dumps(fresh, ensure_ascii=False),))
            draft_token = None
            latest_usage = dict(fresh["usage"])
            result = {
                "phase": fresh["phase"],
                "beat_index": beat_index,
                "candidate_batch_id": fresh["candidate_batch_id"],
                "candidates": candidates,
                "usage": usage_summary(latest_usage),
                "action": _next_action(fresh["phase"]),
            }
            if fresh["pending"] is not None:
                result["pending"] = fresh["pending"]
            if stopped_reason:
                result["partial"] = True
                result["stopped_reason"] = stopped_reason
            if cleanup_warnings:
                result["cleanup_warnings"] = cleanup_warnings
            return result
    finally:
        if draft_token is not None:
            try:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    fresh = json.loads(db.execute("SELECT state FROM run").fetchone()[0])
                    if (fresh.get("active_draft") or {}).get("token") == draft_token:
                        fresh["active_draft"] = None
                        db.execute("UPDATE run SET state=?", (json.dumps(fresh, ensure_ascii=False),))
            except Exception:
                pass
        db.close()


def _apply_session_op(db, meta, state, args):
    op = args.op
    if op == "show":
        return _show_payload(db, meta, state), False

    if op == "status":
        return (
            {
                "session": args.session,
                "phase": state["phase"],
                "beat_index": state["beat_index"],
                "total_beats": meta["total_beats"],
                "accepted_turns": len(state["accepted_turns"]),
                "beat_header_emitted": bool(state.get("beat_header_emitted", False)),
                "has_pending": state.get("pending") is not None,
                "candidate_count": len(state.get("candidates") or []),
                "candidate_batch_id": state.get("candidate_batch_id"),
                "draft_in_progress": _active_draft_is_busy(state),
                "pending_preference_count": len(state.get("pending_preferences") or []),
                "usage": usage_summary(state["usage"]),
                "action": _next_action(state["phase"]),
            },
            False,
        )

    if op == "export":
        md = assemble_markdown(meta, state["accepted_turns"])
        if md and not md.endswith("\n"):
            md += "\n"
        if args.out:
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(md, encoding="utf-8")
            return (
                {
                    "exported": str(out_path),
                    "phase": state["phase"],
                    "accepted_turns": len(state["accepted_turns"]),
                    "bytes": len(md.encode("utf-8")),
                },
                False,
            )
        return {"_raw_markdown": md}, False

    if state["phase"] == "done":
        raise Stop("Session is complete. Use show or export.")

    if _active_draft_is_busy(state):
        raise Stop(
            "A draft is currently in progress for this session. "
            "Wait for it to complete, or run 'draft ID --force-unlock' if a previous process crashed."
        )

    if op == "select":
        reselect = bool(getattr(args, "reselect", False))
        if state["phase"] != "select":
            if not (reselect and state["phase"] in ("read", "decide") and not state.get("patched")):
                raise Stop(
                    f"Cannot run select in phase '{state['phase']}'"
                    + (" after patch." if state.get("patched") else ". Pass --reselect before patching, or run draft first.")
                )
        batch_id = getattr(args, "batch_id", None)
        if batch_id and batch_id != state.get("candidate_batch_id"):
            raise Stop(
                f"Stale candidate batch '{batch_id}' (current batch is '{state.get('candidate_batch_id')}'). "
                "Run show to inspect current candidates."
            )
        candidates = state.get("candidates") or []
        if not candidates:
            raise Stop("No candidates to select. Run draft first.")
        if args.choice < 1 or args.choice > len(candidates):
            raise Stop(f"Choice must be between 1 and {len(candidates)}.")
        chosen = candidates[args.choice - 1]
        state["pending"] = chosen["text"]
        state["selected_choice"] = args.choice
        state["phase"] = "read"
        state["ticket"] = None
        state["rev"] = int(state.get("rev", 0)) + 1
        return (
            {
                "phase": "read",
                "beat_index": state["beat_index"],
                "candidate_batch_id": state.get("candidate_batch_id"),
                "choice": args.choice,
                "pending": state["pending"],
                "action": "read",
            },
            True,
        )

    if op == "read":
        if state["phase"] == "draft":
            raise Stop("Nothing pending yet. Run draft first.")
        if state["phase"] == "select":
            raise Stop("Multiple candidates waiting. Run select ID CHOICE first.")
        changed = False
        if state["phase"] == "read":
            state["phase"] = "decide"
            state["ticket"] = secrets.token_hex(6)
            state["rev"] = int(state.get("rev", 0)) + 1
            changed = True
        cur_beat = _get_beat(db, state["beat_index"])
        full_draft = assemble_markdown(
            meta,
            state["accepted_turns"],
            pending=state["pending"],
            pending_beat=cur_beat,
            beat_header_emitted=bool(state.get("beat_header_emitted", False)),
        )
        checks = check_hygiene(state["pending"], _grounded_texts_for_read(db, meta, state))
        return (
            {
                "draft": full_draft,
                "pending": state["pending"],
                "checks": checks,
                "ticket": state["ticket"],
            },
            changed,
        )

    if state["phase"] != "decide" or not state.get("ticket") or args.ticket != state["ticket"]:
        raise Stop("Missing or stale ticket. Run read ID on the current pending draft first.")

    if op == "patch":
        new_text = sys.stdin.read() if args.text == "-" else args.text
        new_text = new_text.strip()
        if not new_text:
            raise Stop("Patched text cannot be empty.")
        state["pending"] = new_text
        state["patched"] = True
        state["phase"] = "read"
        state["ticket"] = None
        state["rev"] = int(state.get("rev", 0)) + 1
        return (
            {
                "phase": "read",
                "beat_index": state["beat_index"],
                "pending": new_text,
                "action": "read",
            },
            True,
        )

    if op in ("next", "more"):
        cur_idx = state["beat_index"]
        cur_beat = _get_beat(db, cur_idx)
        already_emitted = bool(state.get("beat_header_emitted", False))
        editor_prompt = state.get("pending_editor_prompt") or build_editor_prompt(
            meta, cur_beat, cur_idx, is_continuation=already_emitted, note=None
        )
        turn_no = int(state.get("turn_counter", len(state["accepted_turns"]))) + 1
        cands = state.get("candidates") or []
        sel = state.get("selected_choice")
        approved = bool(getattr(args, "approved", False))
        note_arg = getattr(args, "note", None)
        turn_record = {
            "turn_no": turn_no,
            "beat_index": cur_idx,
            "editor_prompt": editor_prompt,
            "text": state["pending"],
            "is_continuation": already_emitted,
            "approved": approved,
            "selected_choice": sel,
            "emit_heading": (cur_beat.get("heading") if not already_emitted else None),
            "emit_widget_before": (cur_beat.get("widget_before") if not already_emitted else None),
            "emit_widget_after": (cur_beat.get("widget_after") if op == "next" else None),
        }
        pref_meta = {}
        if approved:
            if not meta.get("use_profile", True):
                pref_meta = {
                    "preference_recorded": False,
                    "preference_skipped_reason": "Session was started with --no-profile.",
                }
            elif len(cands) <= 1 or not (sel and 1 <= sel <= len(cands)):
                pref_meta = {
                    "preference_recorded": False,
                    "preference_skipped_reason": "Preference logging requires a multi-candidate draft (n >= 2).",
                }
            else:
                chosen_raw = cands[sel - 1]["text"]
                rejected = [c["text"] for idx, c in enumerate(cands, 1) if idx != sel]
                final_text = (state["pending"] or "").strip()
                edited = final_text if final_text != chosen_raw.strip() else None
                pending_entry = {
                    "rec_id": f"session:{args.session}:beat{cur_idx}:turn{turn_no}",
                    "context": meta.get("context") or "blog",
                    "outcome": "pick",
                    "pick": sel,
                    "chosen": chosen_raw,
                    "rejected": rejected,
                    "edited": edited,
                    "note": note_arg,
                    "source": f"session:{args.session}:beat{cur_idx}:turn{turn_no}",
                }
                state.setdefault("pending_preferences", []).append(pending_entry)
                pref_meta = {"_pending_pref_id": pending_entry["rec_id"]}
        elif note_arg:
            pref_meta = {
                "preference_recorded": False,
                "preference_skipped_reason": "--note was ignored because --approved was not passed.",
            }

        state["turn_counter"] = turn_no
        state["accepted_turns"].append(turn_record)
        state["candidates"] = []
        state["candidate_batch_id"] = None
        state["patched"] = False
        state["pending"] = None
        state["selected_choice"] = None
        state["pending_editor_prompt"] = None
        state["ticket"] = None
        state["rev"] = int(state.get("rev", 0)) + 1
        if op == "more":
            state["beat_header_emitted"] = True
            state["phase"] = "draft"
            res = _show_payload(db, meta, state)
            res.update(pref_meta)
            return res, True
        state["beat_header_emitted"] = False
        next_idx = cur_idx + 1
        if next_idx > meta["total_beats"]:
            state["phase"] = "done"
            res = {
                "phase": "done",
                "total_beats": meta["total_beats"],
                "draft": assemble_markdown(meta, state["accepted_turns"]),
                "usage": usage_summary(state["usage"]),
                "action": "export",
            }
            res.update(pref_meta)
            return res, True
        state["beat_index"] = next_idx
        state["phase"] = "draft"
        res = _show_payload(db, meta, state)
        res.update(pref_meta)
        return res, True

    raise Stop(f"Unknown command: {op}")


def run(args, client_factory=PersimmonClient):
    if args.op == "start":
        return cmd_start(args)
    if args.op == "draft":
        return cmd_draft(args, client_factory=client_factory)
    if args.op == "reroll":
        return cmd_reroll(args, client_factory=client_factory)
    if args.op == "remix":
        return cmd_remix(args)
    if args.op == "record":
        return cmd_record(args)
    if args.op == "profile":
        return cmd_profile(args)
    path = session_path(args.session)
    db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)
    try:
        # Flush any previously queued session preferences before clean/other operations
        if args.op == "clean":
            _, flush_err = _flush_pending_session_preferences(db)
            if flush_err and not args.force:
                raise Stop(
                    f"Session has unrecorded approved preferences that failed to flush ({flush_err}). "
                    "Fix preferences.jsonl or pass --force to delete anyway."
                )
        with db:
            if args.op not in ("show", "status", "export"):
                db.execute("BEGIN IMMEDIATE")
            meta, state = _read_db_snapshot(db)
            if args.op == "clean":
                if state["phase"] != "done" and not args.force:
                    raise Stop("Session still in progress. Pass --force to remove it anyway.")
                if state.get("pending_preferences") and not args.force:
                    raise Stop(
                        "Session still has unrecorded approved preferences queued. "
                        "Run status with the originating PERSIMMON_WRITE_HOME to flush, or pass --force to delete anyway."
                    )
                path.unlink()
                return {"removed": True}
            result, dirty = _apply_session_op(db, meta, state, args)
            if dirty:
                db.execute("UPDATE run SET state=?", (json.dumps(state, ensure_ascii=False),))

        pending_pref_id = result.pop("_pending_pref_id", None) if isinstance(result, dict) else None
        if args.op != "export":
            flushed, flush_err = _flush_pending_session_preferences(db)
            if pending_pref_id is not None:
                if flush_err is None:
                    result["preference_recorded"] = True
                    result.pop("pending_preference_count", None)
                else:
                    _, latest_state = _read_db_snapshot(db)
                    result["preference_recorded"] = False
                    result["pending_preference_count"] = len(latest_state.get("pending_preferences") or [])
                    if "missing originating profile_home" in flush_err:
                        retry_hint = "Legacy session lacks profile_home; inspect or clean --force after backing up if needed."
                    elif "Profile home mismatch" in flush_err:
                        retry_hint = "Restore the originating PERSIMMON_WRITE_HOME and run status to flush."
                    else:
                        retry_hint = "It will retry automatically on the next session command once the ledger is readable."
                    result["preference_warning"] = f"Turn committed, but preference flush deferred ({flush_err}). {retry_hint}"
            elif flushed > 0 and isinstance(result, dict):
                result["flushed_pending_preferences"] = flushed
                result.pop("pending_preference_count", None)
            elif flush_err is not None and args.op == "status" and isinstance(result, dict):
                result["preference_warning"] = flush_err
        return result
    finally:
        db.close()


def build_parser():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = cli.add_subparsers(dest="op", required=True)

    p_start = sub.add_parser("start", help="Stage ordered beats JSON privately; returns session ID and metadata.")
    p_start.add_argument("beats", help="Path to beats JSON file, or - for stdin")
    p_start.add_argument("--context", choices=VALID_CONTEXTS, default=None, help="Writing context (default: blog)")
    p_start.add_argument("--no-profile", action="store_true", help="Do not inject stored voice profile or record preferences")

    p_show = sub.add_parser("show", help="Show accepted draft so far and ONLY the current beat.")
    p_show.add_argument("session")

    p_draft = sub.add_parser("draft", help="Generate 1..N prose candidates for the current beat via Persimmon (default: 3).")
    p_draft.add_argument("session")
    p_draft.add_argument("--n", type=int, default=DEFAULT_N, help=f"Number of fresh candidate takes (default: {DEFAULT_N})")
    p_draft.add_argument("--tier", choices=["standard", "ultra"], default=DEFAULT_TIER)
    p_draft.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    p_draft.add_argument("--note", default=None, help="One-off editorial nudge for this take only")
    p_draft.add_argument("--key-file", default=None, help="Path to private file containing Persimmon API key")
    p_draft.add_argument(
        "--stop-usd",
        type=str,
        default=f"{DEFAULT_STOP_USD:.2f}",
        help="Stop before making a call once estimated session spend reaches this USD cap",
    )
    p_draft.add_argument("--force-unlock", action="store_true", help="Clear a stale in-progress draft lock after a crash")
    p_draft.add_argument(
        "--dry-run",
        action="store_true",
        help="Print exact setup and turns payload without calling the API",
    )

    p_reroll = sub.add_parser("reroll", help="Stateless 1-beat passage reroll (default: 3 takes) using stored voice profile.")
    p_reroll.add_argument("beats", help="Path to 1-beat JSON file, or - for stdin")
    p_reroll.add_argument("--context", choices=VALID_CONTEXTS, default=None, help="Context tag: blog, x, dm, bio, general")
    p_reroll.add_argument("--original", default=None, help="Optional current text being revised (metadata for --keep; never sent during this reroll)")
    p_reroll.add_argument("--n", type=int, default=DEFAULT_N, help=f"Number of fresh candidate takes (default: {DEFAULT_N})")
    p_reroll.add_argument("--tier", choices=["standard", "ultra"], default=DEFAULT_TIER)
    p_reroll.add_argument("--max-tokens", type=int, default=DEFAULT_REROLL_MAX_TOKENS)
    p_reroll.add_argument("--note", default=None, help="One-off editorial nudge for this reroll")
    p_reroll.add_argument("--key-file", default=None, help="Path to private file containing Persimmon API key")
    p_reroll.add_argument("--stop-usd", type=str, default=f"{DEFAULT_REROLL_STOP_USD:.2f}")
    p_reroll.add_argument("--no-profile", action="store_true", help="Suppress profile injection and do not save reroll snapshot")
    p_reroll.add_argument("--dry-run", action="store_true", help="Print exact setup and request payload without calling the API")

    p_remix = sub.add_parser("remix", help="Build an interactive HTML picker or compact Markdown diff card from a reroll snapshot.")
    p_remix.add_argument("reroll_id_pos", nargs="?", default=None, metavar="reroll_id", help="Reroll ID returned by reroll (optional only when one unrecorded reroll exists)")
    p_remix.add_argument("--reroll-id", dest="reroll_id_flag", default=None, help="Alternative flag form for reroll ID")
    p_remix.add_argument("--start", type=int, default=None, help="Initial take number shown in the picker (default: first candidate)")
    p_remix.add_argument("--html", default=None, help="Write self-contained interactive HTML picker to this path")

    p_record = sub.add_parser("record", help="Record the author's choice for a reroll snapshot into local voice preferences.")
    p_record.add_argument("reroll_id_pos", nargs="?", default=None, metavar="reroll_id", help="Reroll ID returned by reroll (optional only when exactly one unrecorded reroll exists)")
    p_record.add_argument("--reroll-id", dest="reroll_id_flag", default=None, help="Alternative flag form for reroll ID")
    p_record.add_argument("--pick", type=int, default=None, help="Chosen candidate number (1..N)")
    p_record.add_argument("--sources", default=None, help="Comma-separated contributing take numbers for a remix (e.g. 2,3), preventing contributing takes from being logged as rejected")
    p_record.add_argument("--keep", action="store_true", help="Record that the author kept their original text over all candidates")
    p_record.add_argument("--undo", action="store_true", help="Revert a previously recorded decision for this reroll ID")
    p_record.add_argument("--replace", action="store_true", help="Supersede an existing recorded decision for this reroll ID")
    p_record.add_argument("--edited", default=None, help="Final text if the author tweaked the chosen take (use - with stdin)")
    p_record.add_argument("--original", default=None, help="Original text (required with --keep if not passed to reroll)")
    p_record.add_argument("--note", default=None, help="Short reason or taste note from the author")

    p_prof = sub.add_parser("profile", help="Manage private local voice references, taste notes, and preference history.")
    prof_sub = p_prof.add_subparsers(dest="profile_op", required=True)
    p_pstatus = prof_sub.add_parser("status", help="Check whether voice profile has at least 2 eligible references (onboarding gate).")
    p_pstatus.add_argument("--context", choices=VALID_CONTEXTS, default=None, help="Context to check eligible reference/note coverage")
    p_addref = prof_sub.add_parser("add-ref", help="Store a reference writing sample for voice calibration.")
    p_addref.add_argument("--context", choices=VALID_CONTEXTS, default="general")
    p_addref.add_argument("--source", default=None, help="Optional label (e.g., 'DistractionBench post', 'X reply')")
    p_addref.add_argument("text", help="Reference excerpt text, or - for stdin")
    p_rmref = prof_sub.add_parser("rm-ref", help="Remove a stored reference by ID (preferred) or 1-based global index.")
    p_rmref.add_argument("ref", help="Reference ID (e.g., ref_a1b2c3) or 1-based global index from profile show")
    p_setnotes = prof_sub.add_parser("set-notes", help="Replace voice notes for a context (creates a .bak backup first).")
    p_setnotes.add_argument("--context", choices=VALID_CONTEXTS, default="general", help="Context scope for these notes (default: general)")
    p_setnotes.add_argument("text", help="Markdown notes text, or - for stdin")
    p_showprof = prof_sub.add_parser("show", help="Show stored voice notes, bounded references, and optional recent preferences.")
    p_showprof.add_argument("--context", choices=VALID_CONTEXTS, default=None, help="Filter references (+ general), notes, and preferences strictly to this context")
    p_showprof.add_argument("--limit", type=int, default=10, help="Max references to display (default: 10, 0 for all)")
    p_showprof.add_argument("--prefs", type=int, default=0, help="Include the last N active preference pairs (max 50)")

    p_select = sub.add_parser("select", help="Choose candidate 1..N as pending and move to read phase.")
    p_select.add_argument("session")
    p_select.add_argument("choice", type=int)
    p_select.add_argument("--batch-id", default=None, help="Optional candidate_batch_id guard against stale selections")
    p_select.add_argument("--reselect", action="store_true", help="Switch to another candidate from the current unpatched batch")

    p_read = sub.add_parser("read", help="Reread draft through pending text, run hygiene checks, mint ticket.")
    p_read.add_argument("session")

    p_patch = sub.add_parser("patch", help="Surgical edit on pending text; invalidates ticket (must reread).")
    p_patch.add_argument("session")
    p_patch.add_argument("ticket")
    p_patch.add_argument("text", help="Replacement text, or - for stdin")

    p_next = sub.add_parser("next", help="Commit pending beat and advance to next beat (or done).")
    p_next.add_argument("session")
    p_next.add_argument("ticket")
    p_next.add_argument("--approved", action="store_true", help="Confirm the human author explicitly approved a multi-candidate choice before logging it to preferences")
    p_next.add_argument("--note", default=None, help="Optional taste note recorded when --approved is set")

    p_more = sub.add_parser("more", help="Commit pending paragraph and stay on the same beat.")
    p_more.add_argument("session")
    p_more.add_argument("ticket")
    p_more.add_argument("--approved", action="store_true", help="Confirm the human author explicitly approved a multi-candidate choice before logging it to preferences")
    p_more.add_argument("--note", default=None, help="Optional taste note recorded when --approved is set")

    p_status = sub.add_parser("status", help="Show progress, phase, and cost estimate without beat contents.")
    p_status.add_argument("session")

    p_export = sub.add_parser("export", help="Print or write the complete assembled Markdown.")
    p_export.add_argument("session")
    p_export.add_argument("--out", default=None, help="Optional output Markdown path")

    p_clean = sub.add_parser("clean", help="Delete the SQLite session file once done (or with --force).")
    p_clean.add_argument("session")
    p_clean.add_argument("--force", action="store_true")

    return cli


def main():
    parser = build_parser()
    args = parser.parse_args()
    try:
        res = run(args)
        if isinstance(res, dict) and "_raw_markdown" in res:
            sys.stdout.write(res["_raw_markdown"])
        else:
            print(json.dumps(res, ensure_ascii=False))
    except Stop as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        sys.exit(2)
    except (OSError, UnicodeError, sqlite3.Error) as exc:
        print(
            json.dumps(
                {"error": f"{type(exc).__name__}. Check the input, session ID, and temporary storage."},
                ensure_ascii=False,
            )
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
