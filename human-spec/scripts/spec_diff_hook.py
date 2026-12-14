#!/usr/bin/env python3
"""Non-gating PreInvocation hook that streams HUMAN_SPEC.md diffs per conversation.

First invocation in a conversation injects the full spec; later invocations inject
only a unified diff of what the human changed. Never blocks the agent loop.

Env overrides (optional):
  HUMAN_SPEC_FILENAME   spec file name to look for (default: HUMAN_SPEC.md)
  HUMAN_SPEC_STATE_DIR  where per-conversation snapshots live
                        (default: <system temp dir>/human-spec-hook-<uid>,
                        or human-spec-hook if the OS has no user IDs)
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import stat
import sys
import tempfile
from pathlib import Path

SPEC_FILENAME = os.environ.get("HUMAN_SPEC_FILENAME", "HUMAN_SPEC.md")
MULTI_TRACK = os.environ.get("HUMAN_SPEC_MULTI_TRACK", "").strip().lower() in {"1", "true", "yes"}


def resolve_workspace_root(payload: dict) -> Path | None:
    roots = [Path(ws).absolute() for ws in payload.get("workspacePaths") or [] if ws]
    cwd = Path(payload["cwd"]).absolute() if payload.get("cwd") else None
    start = cwd.resolve() if cwd else None
    if not roots:
        scripts = Path(__file__).resolve().parent
        installed_root = scripts.parent.parent
        if scripts.parent.name == ".agents" and (
            cwd is None or cwd.is_relative_to(installed_root) or start.is_relative_to(installed_root)
        ):
            roots = [installed_root]
        else:
            roots = [cwd or Path.cwd()]
    resolved_roots = [root.resolve() for root in roots]

    if start is not None:
        for declared, resolved in zip(roots, resolved_roots):
            inside = cwd.is_relative_to(declared) or cwd.is_relative_to(resolved)
            if inside and not start.is_relative_to(resolved):
                return None
        matches = [root for root in resolved_roots if start.is_relative_to(root)]
        return max(matches, key=lambda path: len(path.parts), default=resolved_roots[0])
    return resolved_roots[0]


def find_spec_path(payload: dict) -> Path | None:
    """Prefer the active workspace's spec and keep all fallback probes inside it."""
    root = resolve_workspace_root(payload)
    if root is None:
        return None
    cwd = Path(payload["cwd"]).absolute() if payload.get("cwd") else None
    start = cwd.resolve() if cwd else None

    def spec_in(directory: Path) -> Path | None:
        path = (directory / SPEC_FILENAME).resolve()
        return path if path.is_relative_to(root) and path.is_file() else None

    found = spec_in(root)
    if found:
        return found
    while start is not None and start != root and start.is_relative_to(root):
        found = spec_in(start)
        if found:
            return found
        start = start.parent
    return None


def snapshot_path(conversation_id: str, spec_path: Path) -> Path:
    state_dir = os.environ.get("HUMAN_SPEC_STATE_DIR")
    if state_dir:
        directory = Path(state_dir)
    else:
        name = f"human-spec-hook-{os.getuid()}" if hasattr(os, "getuid") else "human-spec-hook"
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
    conv_hash = hashlib.sha256(conversation_id.encode("utf-8")).hexdigest()[:32]
    repo_hash = hashlib.sha256(str(spec_path.resolve()).encode("utf-8")).hexdigest()[:12]
    return directory / f"{repo_hash}_{conv_hash}.md"


def atomic_write(path: Path, text: str) -> None:
    tmp = path.with_suffix(f".tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")


def inject(message: str) -> dict:
    return {
        "injectSteps": [{"systemMessage": {"systemMessage": message}}],
        "terminationBehavior": "",
    }


def find_spec_paths(payload: dict) -> list[Path]:
    single = find_spec_path(payload)
    if not MULTI_TRACK:
        return [single] if single else []
    root = resolve_workspace_root(payload)
    if root is None:
        return []
    found: list[Path] = []
    seen: set[Path] = set()
    if single:
        seen.add(single)
        found.append(single)
    if root.is_dir():
        root_spec = (root / SPEC_FILENAME).resolve()
        if root_spec.is_relative_to(root) and root_spec.is_file() and root_spec not in seen:
            seen.add(root_spec)
            found.append(root_spec)
        for child in sorted(root.iterdir()):
            if child.name.startswith(".") or not child.is_dir() or child.is_symlink():
                continue
            cand = (child / SPEC_FILENAME).resolve()
            if cand.is_relative_to(root) and cand.is_file() and cand not in seen:
                seen.add(cand)
                found.append(cand)
    return found


def main() -> None:
    raw = sys.stdin.read().strip()
    payload = json.loads(raw) if raw else {}
    conversation_id = payload.get("conversationId")
    if not isinstance(conversation_id, str) or not conversation_id:
        emit({})
        return

    spec_paths = find_spec_paths(payload)
    if not spec_paths:
        emit({})
        return

    messages: list[str] = []
    for spec_path in spec_paths:
        try:
            label = SPEC_FILENAME if len(spec_paths) == 1 else f"{spec_path.parent.name}/{SPEC_FILENAME}"
            current = spec_path.read_text(encoding="utf-8")
            snap = snapshot_path(conversation_id, spec_path)

            if not snap.exists():
                atomic_write(snap, current)
                if not current.strip():
                    continue
                messages.append(
                    f"[{label} — initial snapshot]\n"
                    "This is the human-authored specification reference (read-only for agents).\n\n"
                    f"```markdown\n{current.rstrip()}\n```"
                )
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
                messages.append(f"[{label} updated by human]\n```diff\n{diff_text}\n```")
        except Exception:
            # Isolate per-spec errors so already-processed track diffs are never lost.
            continue

    emit(inject("\n\n".join(messages)) if messages else {})


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Never block the agent loop on hook errors.
        emit({})
