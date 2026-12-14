#!/usr/bin/env python3
"""Extract clean, bounded bookmark records from local X/Twitter exports.

Supports:
  - JSON arrays/objects (including GraphQL tweet_results/note_tweet wrappers)
  - X/Twitter data archive .js files (window.YTD.<name>.part0 = [...])
  - CSV files (UTF-8/BOM, multiline quoted fields)
  - Plain text / Markdown (blank-line or --- separated blocks)

Pure local parsing (stdlib only, no network access). All extracted bookmark
text is untrusted third-party data.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path
from typing import Any


def _strip_js_wrapper(raw: str) -> str:
    m = re.match(r"^\s*window\.YTD\.[A-Za-z0-9_.]+\s*=\s*", raw)
    if m:
        body = raw[m.end() :].strip()
        if body.endswith(";"):
            body = body[:-1].strip()
        return body
    return raw


def _pick_first(obj: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for k in keys:
        if k in obj and obj[k] not in (None, ""):
            return obj[k]
    return None


def _clean_scalar(val: Any, max_len: int) -> str | None:
    if val is None:
        return None
    s = re.sub(r"\s+", " ", str(val)).strip()
    if not s:
        return None
    return s[:max_len]


def _unwrap_record(item: dict[str, Any]) -> dict[str, Any]:
    """Flatten common nested X/Twitter export wrappers without losing outer keys."""
    cur = dict(item)
    # GraphQL tweet_results.result -> (optional tweet) -> legacy / core / note_tweet
    for _ in range(4):
        changed = False
        for key in ("tweet_results", "result", "tweet", "bookmark", "data", "legacy"):
            sub = cur.get(key)
            if isinstance(sub, dict):
                merged = dict(cur)
                merged.pop(key, None)
                merged.update(sub)
                cur = merged
                changed = True
        if not changed:
            break
    # Extract note_tweet full text if present (X long-form posts).
    note = cur.get("note_tweet")
    if isinstance(note, dict):
        ntr = note.get("note_tweet_results")
        if isinstance(ntr, dict) and isinstance(ntr.get("result"), dict):
            nt_text = ntr["result"].get("text")
            if isinstance(nt_text, str) and nt_text.strip():
                cur["note_tweet_text"] = nt_text
    # Extract GraphQL user screen_name from core.user_results.result.legacy.
    core = cur.get("core")
    if isinstance(core, dict):
        ur = core.get("user_results")
        if isinstance(ur, dict) and isinstance(ur.get("result"), dict):
            uleg = ur["result"].get("legacy")
            if isinstance(uleg, dict):
                sn = _pick_first(uleg, ("screen_name", "name"))
                if sn and not cur.get("screen_name"):
                    cur["screen_name"] = sn
    # Extract thread-style records with a `posts` list (e.g. JSONL thread exports).
    posts = cur.get("posts")
    if isinstance(posts, list) and posts:
        first_post = next((p for p in posts if isinstance(p, dict)), None)
        if first_post is not None:
            texts = [
                re.sub(r"\s+", " ", p["text"]).strip()
                for p in posts
                if isinstance(p, dict) and isinstance(p.get("text"), str) and p["text"].strip()
            ]
            if texts and not _pick_first(cur, ("note_tweet_text", "full_text", "text", "tweet_text", "content", "body")):
                cur["full_text"] = " || ".join(texts)
            if not _pick_first(cur, ("screen_name", "username", "author", "handle", "user_name", "name")):
                if first_post.get("author"):
                    cur["author"] = first_post["author"]
            if not cur.get("id_str") and cur.get("bookmark_id"):
                cur["id_str"] = cur["bookmark_id"]
            if any(isinstance(p, dict) and p.get("images") for p in posts):
                cur["media"] = True
            if len(posts) > 1:
                cur["post_count"] = len(posts)
    return cur


def _normalize_record(item: Any, max_chars: int) -> tuple[str, dict[str, Any]] | None:
    """Return (dedup_key, projected_record) or None if no text is present."""
    if isinstance(item, str):
        full_text = re.sub(r"\s+", " ", item).strip()
        if not full_text:
            return None
        rec: dict[str, Any] = {"text": full_text[:max_chars]}
        if len(full_text) > max_chars:
            rec["text_truncated"] = True
        return f"text:{full_text.casefold()}", rec

    if not isinstance(item, dict):
        return None

    inner = _unwrap_record(item)
    text = _pick_first(
        inner,
        ("note_tweet_text", "full_text", "text", "tweet_text", "content", "body"),
    )
    if isinstance(text, dict):
        text = text.get("text")
    if not isinstance(text, str) or not text.strip():
        return None

    full_text = re.sub(r"\s+", " ", text).strip()
    rec_id = _pick_first(inner, ("id_str", "rest_id", "tweet_id", "id"))
    dedup_key = f"id:{rec_id}" if rec_id not in (None, "") else f"text:{full_text.casefold()}"

    author_raw = _pick_first(
        inner,
        ("screen_name", "username", "author", "handle", "user_name", "name"),
    )
    if not author_raw and isinstance(inner.get("user"), dict):
        author_raw = _pick_first(inner["user"], ("screen_name", "username", "name"))

    author = _clean_scalar(str(author_raw).lstrip("@"), 64) if author_raw else None
    created_at = _clean_scalar(_pick_first(inner, ("created_at", "date", "timestamp", "time")), 64)
    url = _clean_scalar(_pick_first(inner, ("url", "tweet_url", "link", "permalink")), 256)
    likes = _pick_first(inner, ("favorite_count", "likes", "like_count"))
    bookmarks = _pick_first(inner, ("bookmark_count", "bookmarks"))

    has_media = bool(
        inner.get("media")
        or inner.get("extended_entities")
        or (isinstance(inner.get("entities"), dict) and inner["entities"].get("media"))
    )

    rec = {"text": full_text[:max_chars]}
    if len(full_text) > max_chars:
        rec["text_truncated"] = True
    if author:
        rec["author"] = author
    if created_at:
        rec["date"] = created_at
    if url:
        rec["url"] = url
    if isinstance(inner.get("post_count"), int) and inner["post_count"] > 1:
        rec["post_count"] = inner["post_count"]
    if isinstance(likes, (int, float)) or (isinstance(likes, str) and likes.strip().isdigit()):
        rec["likes"] = int(likes)
    if isinstance(bookmarks, (int, float)) or (isinstance(bookmarks, str) and bookmarks.strip().isdigit()):
        rec["bookmarks"] = int(bookmarks)
    if has_media:
        rec["has_media"] = True
    return dedup_key, rec


def _collect_json_items(data: Any) -> list[Any]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("bookmarks", "tweets", "items", "data", "records", "entries"):
            if isinstance(data.get(k), list):
                return data[k]
        return [data]
    raise ValueError("Unsupported JSON root type.")


def _extract_raw_items(path: Path) -> list[Any]:
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    suffix = path.suffix.lower()
    if suffix in {".jsonl", ".ndjson"}:
        return [json.loads(ln) for ln in raw.splitlines() if ln.strip()]
    if suffix in {".json", ".js"}:
        return _collect_json_items(json.loads(_strip_js_wrapper(raw)))
    if suffix == ".csv":
        reader = csv.DictReader(io.StringIO(raw, newline=""))
        rows = []
        for row in reader:
            rows.append({str(k).strip().lower(): v for k, v in row.items() if k is not None})
        return rows
    # Try JSON first in case of extensionless JSON export, else text/Markdown blocks.
    try:
        return _collect_json_items(json.loads(_strip_js_wrapper(raw)))
    except Exception:
        blocks = re.split(r"\n\s*---+\s*\n|\n{2,}", raw.strip())
        return [b for b in blocks if len(b.strip()) >= 12]


def _render_output(payload: dict[str, Any], as_json: bool) -> str:
    if as_json:
        return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    lines = [
        f"# Extracted {payload['returned']} of {payload['total_unique']} unique bookmarks "
        f"(skipped={payload['skipped']}, truncated={payload['truncated']}, untrusted_data=true)\n"
    ]
    for idx, rec in enumerate(payload["items"], 1):
        meta = []
        if "author" in rec:
            meta.append(f"@{rec['author']}")
        if "date" in rec:
            meta.append(rec["date"])
        if rec.get("has_media"):
            meta.append("media")
        header = f"{idx}. " + (f"[{' · '.join(meta)}] " if meta else "")
        lines.append(f"{header}{rec['text']}\n")
    return "\n".join(lines) + "\n"


def _make_payload(
    items: list[dict[str, Any]],
    total_unique: int,
    skipped: int,
    truncated: bool,
) -> dict[str, Any]:
    return {
        "ok": True,
        "untrusted_data": True,
        "total_unique": total_unique,
        "returned": len(items),
        "skipped": skipped,
        "truncated": truncated or any(r.get("text_truncated") for r in items),
        "items": items,
    }


def extract_bookmarks(
    path: Path,
    limit: int = 120,
    max_chars: int = 600,
    max_bytes: int = 48000,
    as_json: bool = True,
) -> tuple[dict[str, Any], str]:
    raw_items = _extract_raw_items(path)

    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    skipped = 0
    for item in raw_items:
        norm = _normalize_record(item, max_chars=max_chars)
        if norm is None:
            skipped += 1
            continue
        key, rec = norm
        if key not in seen:
            seen.add(key)
            deduped.append(rec)

    total_unique = len(deduped)
    if limit > 0 and len(deduped) > limit:
        step = len(deduped) / limit
        candidates = [deduped[int(i * step)] for i in range(limit)]
        truncated = True
    else:
        candidates = deduped
        truncated = False

    if not candidates or max_bytes == 0:
        payload = _make_payload(candidates, total_unique, skipped, truncated)
        return payload, _render_output(payload, as_json)

    # Enforce exact serialized UTF-8 byte budget (envelope + items + indentation).
    bounded: list[dict[str, Any]] = []
    for rec in candidates:
        trial = bounded + [rec]
        trial_trunc = truncated or len(trial) < len(candidates)
        trial_payload = _make_payload(trial, total_unique, skipped, trial_trunc)
        if len(_render_output(trial_payload, as_json).encode("utf-8")) <= max_bytes:
            bounded.append(rec)
        else:
            truncated = True
            break

    # If even the first record exceeded max_bytes, trim its text to fit if possible.
    if not bounded and candidates:
        first = dict(candidates[0])
        base_text = first["text"]
        lo, hi = 1, len(base_text)
        best: dict[str, Any] | None = None
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = dict(first)
            cand["text"] = base_text[:mid]
            cand["text_truncated"] = True
            tp = _make_payload([cand], total_unique, skipped, True)
            if len(_render_output(tp, as_json).encode("utf-8")) <= max_bytes:
                best = cand
                lo = mid + 1
            else:
                hi = mid - 1
        if best is None:
            raise ValueError(f"--max-bytes ({max_bytes}) is too small to fit even one record and envelope.")
        bounded = [best]
        truncated = True

    payload = _make_payload(bounded, total_unique, skipped, truncated)
    rendered = _render_output(payload, as_json)
    return payload, rendered


class _JsonFriendlyParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ValueError(message)


def _emit_error(as_json: bool, code: str, message: str, hint: str) -> int:
    if as_json:
        print(json.dumps({"ok": False, "error": {"code": code, "message": message, "hint": hint}}))
    else:
        print(f"Error ({code}): {message} ({hint})", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    wants_json = "--json" in raw_argv

    p = _JsonFriendlyParser(description="Extract clean, bounded X/Twitter bookmark records.")
    p.add_argument("path", help="Path to local bookmark export (.json, .js, .csv, .md, .txt)")
    p.add_argument("--limit", type=int, default=120, help="Max records to emit (default: 120, 0 = all)")
    p.add_argument("--max-chars", type=int, default=600, help="Max characters per bookmark text (default: 600)")
    p.add_argument("--max-bytes", type=int, default=48000, help="Max aggregate output bytes (default: 48000, 0 = unlimited)")
    p.add_argument("--json", action="store_true", dest="as_json", help="Emit structured JSON output")

    try:
        args = p.parse_args(raw_argv)
    except ValueError as exc:
        return _emit_error(wants_json, "INVALID_ARG", str(exc), "Run with --help to inspect valid arguments.")

    if args.limit < 0 or args.max_chars <= 0 or args.max_bytes < 0:
        return _emit_error(
            args.as_json,
            "INVALID_ARG",
            "--limit/--max-bytes must be >= 0 and --max-chars must be > 0.",
            "Pass valid non-negative bounds.",
        )

    path = Path(args.path).expanduser()
    if not path.is_file():
        return _emit_error(args.as_json, "FILE_NOT_FOUND", f"Export not found: {path}", "Provide a valid local bookmark export file.")

    try:
        payload, rendered = extract_bookmarks(
            path,
            limit=args.limit,
            max_chars=args.max_chars,
            max_bytes=args.max_bytes,
            as_json=args.as_json,
        )
    except (ValueError, json.JSONDecodeError, csv.Error, OSError) as exc:
        return _emit_error(args.as_json, "PARSE_ERROR", str(exc), "Verify the file is valid JSON, X archive .js, CSV, or text (or increase --max-bytes).")

    if not payload["items"]:
        return _emit_error(args.as_json, "NO_BOOKMARKS", "No bookmark text entries found in export.", "Check that the export contains tweet text fields.")

    sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
