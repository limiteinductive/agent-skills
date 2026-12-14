#!/usr/bin/env python3
"""Standalone CLI that tracks per-session snapshots and diffs of HUMAN_SPEC.md.

First invocation for a (session, spec) pair emits the full spec (or records an
empty baseline silently). Later invocations emit only a unified diff when the
spec changes, or empty stdout when unchanged.

Examples:
  python3 spec_diff.py --root . --session s1
  python3 spec_diff.py --root . --session s1 --multi-track --json
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import stat
import sys
import tempfile
from pathlib import Path


def _env_truthy(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes"}


def resolve_root(root_arg: str, cwd_arg: str | None) -> tuple[Path, Path | None] | None:
    """Resolve root and optional cwd, rejecting symlink escapes outside root."""
    declared_root = Path(root_arg).absolute()
    resolved_root = declared_root.resolve()
    if not resolved_root.is_dir():
        return None
    if cwd_arg is None:
        return resolved_root, None
    declared_cwd = Path(cwd_arg).absolute()
    resolved_cwd = declared_cwd.resolve()
    inside = declared_cwd.is_relative_to(declared_root) or declared_cwd.is_relative_to(resolved_root)
    if inside and not resolved_cwd.is_relative_to(resolved_root):
        return None
    return resolved_root, resolved_cwd if resolved_cwd.is_relative_to(resolved_root) else None


def find_spec_paths(
    root: Path,
    cwd: Path | None,
    filename: str,
    multi_track: bool,
) -> list[Path]:
    """Find spec file(s) inside root without following symlinks outside root."""
    def spec_in(directory: Path) -> Path | None:
        path = (directory / filename).resolve()
        return path if path.is_relative_to(root) and path.is_file() else None

    found: list[Path] = []
    seen: set[Path] = set()

    def add(p: Path | None) -> None:
        if p is not None and p not in seen:
            seen.add(p)
            found.append(p)

    # Prefer root spec; otherwise walk upward from cwd within root.
    root_spec = spec_in(root)
    if root_spec:
        add(root_spec)
    elif cwd is not None:
        cur = cwd
        while cur != root and cur.is_relative_to(root):
            cand = spec_in(cur)
            if cand:
                add(cand)
                break
            cur = cur.parent

    if multi_track:
        for child in sorted(root.iterdir()):
            if child.name.startswith(".") or not child.is_dir() or child.is_symlink():
                continue
            add(spec_in(child))

    return found


def snapshot_path(session_id: str, spec_path: Path, state_dir: str | None) -> Path:
    if state_dir:
        directory = Path(state_dir)
    else:
        name = f"human-spec-{os.getuid()}" if hasattr(os, "getuid") else "human-spec"
        directory = Path(tempfile.gettempdir()) / name
    try:
        directory.mkdir(mode=0o700, parents=True)
    except FileExistsError:
        pass
    info = os.lstat(directory)
    if not stat.S_ISDIR(info.st_mode) or (
        os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077)
    ):
        raise PermissionError("Unsafe snapshot directory")
    sess_hash = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:32]
    repo_hash = hashlib.sha256(str(spec_path.resolve()).encode("utf-8")).hexdigest()[:12]
    return directory / f"{repo_hash}_{sess_hash}.md"


def atomic_write(path: Path, text: str) -> None:
    tmp = path.with_suffix(f".tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Track per-session snapshots and unified diffs of HUMAN_SPEC.md.",
    )
    p.add_argument("--root", default=".", help="Workspace root directory (default: .)")
    p.add_argument("--cwd", default=None, help="Optional current working directory inside --root")
    p.add_argument("--session", required=True, help="Non-empty session identifier")
    p.add_argument(
        "--filename",
        default=os.environ.get("HUMAN_SPEC_FILENAME", "HUMAN_SPEC.md"),
        help="Spec filename (default: env HUMAN_SPEC_FILENAME or HUMAN_SPEC.md)",
    )
    p.add_argument(
        "--state-dir",
        default=os.environ.get("HUMAN_SPEC_STATE_DIR") or None,
        help="Snapshot directory (default: env HUMAN_SPEC_STATE_DIR or user temp dir)",
    )
    p.add_argument(
        "--multi-track",
        action="store_true",
        default=_env_truthy("HUMAN_SPEC_MULTI_TRACK"),
        help="Also discover specs in immediate non-hidden subdirectories of --root",
    )
    p.add_argument("--json", action="store_true", dest="as_json", help="Emit structured JSON output")
    return p


def _emit_error(as_json: bool, code: str, message: str) -> int:
    if as_json:
        sys.stdout.write(json.dumps({"ok": False, "error": {"code": code, "message": message}}) + "\n")
    else:
        sys.stderr.write(f"Error ({code}): {message}\n")
    return 2


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.session:
        return _emit_error(args.as_json, "INVALID_SESSION", "--session must be non-empty.")

    resolved = resolve_root(args.root, args.cwd)
    if resolved is None:
        if args.as_json:
            sys.stdout.write(json.dumps({"ok": True, "changed": False, "text": "", "specs": []}) + "\n")
        return 0

    root, cwd = resolved
    spec_paths = find_spec_paths(root, cwd, args.filename, args.multi_track)
    if not spec_paths:
        if args.as_json:
            sys.stdout.write(json.dumps({"ok": True, "changed": False, "text": "", "specs": []}) + "\n")
        return 0

    messages: list[str] = []
    processed: list[str] = []
    for spec_path in spec_paths:
        try:
            label = args.filename if len(spec_paths) == 1 else f"{spec_path.parent.name}/{args.filename}"
            current = spec_path.read_text(encoding="utf-8")
            snap = snapshot_path(args.session, spec_path, args.state_dir)

            if not snap.exists():
                atomic_write(snap, current)
                if not current.strip():
                    continue
                messages.append(
                    f"[{label} — initial snapshot]\n"
                    "This is the specification reference (read-only for agents unless explicitly asked).\n\n"
                    f"```markdown\n{current.rstrip()}\n```"
                )
                processed.append(label)
                continue

            previous = snap.read_text(encoding="utf-8")
            if current == previous:
                continue

            diff_lines = difflib.unified_diff(
                previous.splitlines(),
                current.splitlines(),
                fromfile=f"{label} (previous)",
                tofile=f"{label} (current)",
                n=2,
                lineterm="",
            )
            atomic_write(snap, current)

            diff_text = "\n".join(diff_lines)
            if diff_text:
                messages.append(f"[{label} updated]\n```diff\n{diff_text}\n```")
                processed.append(label)
        except Exception:
            # Isolate per-spec errors so already-processed track diffs are never lost.
            continue

    combined = "\n\n".join(messages)
    if args.as_json:
        sys.stdout.write(
            json.dumps({"ok": True, "changed": bool(combined), "text": combined, "specs": processed}) + "\n"
        )
    elif combined:
        sys.stdout.write(combined + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
