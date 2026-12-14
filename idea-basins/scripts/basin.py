#!/usr/bin/env python3
"""Zero-dependency canonical Idea Basin CLI: validate, update, and render Markdown + interactive HTML/SVG."""

from __future__ import annotations

import argparse
import fcntl
import html as html_lib
import json
import os
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

ORIGINS = ("human", "agent", "hybrid")
STATUSES = ("active", "testing", "explored", "killed", "converged")
STATUS_COLORS = {
    "converged": "#0f766e",
    "active": "#1d4ed8",
    "testing": "#2563eb",
    "explored": "#b45309",
    "killed": "#dc2626",
}


class BasinError(Exception):
    def __init__(self, code: str, message: str, exit_code: int = 2) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_basin(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise BasinError("NOT_FOUND", f"Basin file not found: {path}", 3)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise BasinError("INVALID_JSON", f"Failed to parse {path}: {exc}", 2) from exc
    if not isinstance(data, dict):
        raise BasinError("INVALID_SCHEMA", "Basin root must be a JSON object.", 2)
    return data


@contextmanager
def basin_lock(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_suffix(path.suffix + ".lock")
    with lock_path.open("a+b") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


def _is_non_empty_str(val: Any) -> bool:
    return isinstance(val, str) and bool(val.strip())


def validate_basin(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not _is_non_empty_str(data.get("title")):
        errors.append("Missing non-empty string 'title'.")
    obj = data.get("objective")
    criteria: list[Any] = []
    if not isinstance(obj, dict) or not _is_non_empty_str(obj.get("statement")):
        errors.append("Missing non-empty string 'objective.statement'.")
    else:
        raw_crit = obj.get("criteria", [])
        if not isinstance(raw_crit, list):
            errors.append("'objective.criteria' must be a list.")
        else:
            criteria = raw_crit
            seen_cids: set[str] = set()
            for ci, c in enumerate(criteria):
                if not isinstance(c, dict) or not _is_non_empty_str(c.get("id")) or not _is_non_empty_str(c.get("label")):
                    errors.append(f"objective.criteria[{ci}] must be an object with non-empty string 'id' and 'label'.")
                else:
                    cid = c["id"].strip()
                    if cid in seen_cids:
                        errors.append(f"Duplicate criterion id '{cid}'.")
                    seen_cids.add(cid)
                    if "detail" in c and c["detail"] is not None and not isinstance(c["detail"], str):
                        errors.append(f"Criterion '{cid}' detail must be a string.")

    basins = data.get("basins")
    if not isinstance(basins, list):
        errors.append("'basins' must be a list.")
        return errors

    if basins and not criteria:
        errors.append("Define at least one evaluation criterion in 'objective.criteria' before adding candidates.")

    ids: set[str] = set()
    parents_map: dict[str, list[str]] = {}
    for i, b in enumerate(basins):
        if not isinstance(b, dict):
            errors.append(f"basins[{i}] must be an object.")
            continue
        if not _is_non_empty_str(b.get("id")):
            errors.append(f"basins[{i}] missing non-empty string 'id'.")
            continue
        bid = b["id"].strip()
        if bid in ids:
            errors.append(f"Duplicate candidate id '{bid}'.")
        ids.add(bid)
        if not _is_non_empty_str(b.get("name")):
            errors.append(f"Candidate '{bid}' missing non-empty string 'name'.")
        if b.get("origin") not in ORIGINS:
            errors.append(f"Candidate '{bid}' has invalid origin {b.get('origin')!r}.")
        if b.get("status") not in STATUSES:
            errors.append(f"Candidate '{bid}' has invalid status {b.get('status')!r}.")
        if not _is_non_empty_str(b.get("thesis")):
            errors.append(f"Candidate '{bid}' missing non-empty string 'thesis'.")
        if b.get("status") == "killed" and not _is_non_empty_str(b.get("rejection_reason")):
            errors.append(f"Killed candidate '{bid}' must include a non-empty string 'rejection_reason'.")
        for opt_str in ("evidence", "rejection_reason"):
            if opt_str in b and b[opt_str] is not None and not isinstance(b[opt_str], str):
                errors.append(f"Candidate '{bid}' field '{opt_str}' must be a string.")
        if "notes" in b and (not isinstance(b["notes"], list) or not all(isinstance(n, str) for n in b["notes"])):
            errors.append(f"Candidate '{bid}' field 'notes' must be a list of strings.")

    for b in basins:
        if not isinstance(b, dict) or not _is_non_empty_str(b.get("id")):
            continue
        bid = b["id"].strip()
        raw_parents = b.get("parents") or []
        if not isinstance(raw_parents, list) or not all(isinstance(p, str) for p in raw_parents):
            errors.append(f"Candidate '{bid}' field 'parents' must be a list of strings.")
            raw_parents = []
        parents_map[bid] = raw_parents
        for parent in raw_parents:
            if parent not in ids:
                errors.append(f"Candidate '{bid}' references unknown parent '{parent}'.")
            if parent == bid:
                errors.append(f"Candidate '{bid}' cannot be its own parent.")
        raw_rels = b.get("relations") or []
        if not isinstance(raw_rels, list):
            errors.append(f"Candidate '{bid}' field 'relations' must be a list.")
            raw_rels = []
        for rel in raw_rels:
            if not isinstance(rel, dict) or not _is_non_empty_str(rel.get("type")) or not _is_non_empty_str(rel.get("target")):
                errors.append(f"Candidate '{bid}' has malformed relation {rel!r}.")
            elif rel["target"] not in ids:
                errors.append(f"Candidate '{bid}' relation targets unknown id '{rel['target']}'.")
            elif rel["target"] == bid:
                errors.append(f"Candidate '{bid}' cannot relate to itself.")

    # Detect cycles in parent lineage (3-color DFS: 0=unvisited, 1=visiting, 2=done).
    color: dict[str, int] = {}

    def has_cycle(node: str) -> bool:
        color[node] = 1
        for p in parents_map.get(node, []):
            if p not in ids:
                continue
            st = color.get(p, 0)
            if st == 1 or (st == 0 and has_cycle(p)):
                return True
        color[node] = 2
        return False

    for bid in sorted(ids):
        if color.get(bid, 0) == 0 and has_cycle(bid):
            errors.append(f"Cyclic parent lineage detected involving '{bid}'.")
            break
    return errors


def parse_criterion(raw: str) -> dict[str, str]:
    parts = [p.strip() for p in raw.split(":", 2)]
    if len(parts) < 2 or not parts[0] or not parts[1]:
        raise BasinError("INVALID_ARG", f"Criterion must be 'ID:Label[:Detail]', got {raw!r}.", 2)
    return {"id": parts[0], "label": parts[1], "detail": parts[2] if len(parts) == 3 else ""}


def parse_relation(raw: str) -> dict[str, str]:
    parts = [p.strip() for p in raw.split(":", 1)]
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise BasinError("INVALID_ARG", f"Relation must be 'TYPE:TARGET_ID', got {raw!r}.", 2)
    return {"type": parts[0], "target": parts[1]}


def render_markdown(data: dict[str, Any]) -> str:
    lines = [f"# {data['title']}", "", f"_Updated: {data.get('updated_at', '')}_", "", "## Objective", "", data["objective"]["statement"], ""]
    criteria = data["objective"].get("criteria") or []
    if criteria:
        for c in criteria:
            detail = f" — {c['detail']}" if c.get("detail") else ""
            lines.append(f"- **{c['id']} ({c['label']})**{detail}")
        lines.append("")

    basins = data.get("basins") or []
    if basins:
        lines.extend(["## Lineage", "", "```mermaid", "flowchart LR"])
        for b in basins:
            label = f"{b['id']}: {b['name']} [{b['status']}]".replace('"', "'")
            lines.append(f'  {b["id"]}["{label}"]')
        for b in basins:
            for p in b.get("parents") or []:
                lines.append(f"  {p} --> {b['id']}")
            for r in b.get("relations") or []:
                rtype = r["type"].replace('"', "'")
                lines.append(f'  {b["id"]} -. "{rtype}" .-> {r["target"]}')
        lines.extend(["```", "", "## Candidates", ""])
        for b in basins:
            lines.append(f"### {b['id']} — {b['name']} (`{b['status']}`, origin: `{b['origin']}`)")
            lines.append(f"- **Thesis:** {b['thesis']}")
            if b.get("evidence"):
                lines.append(f"- **Evidence:** {b['evidence']}")
            if b.get("rejection_reason"):
                lines.append(f"- **Rejection reason:** {b['rejection_reason']}")
            for n in b.get("notes") or []:
                lines.append(f"- **Note:** {n}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_html(data: dict[str, Any]) -> str:
    title = html_lib.escape(data["title"])
    obj = html_lib.escape(data["objective"]["statement"])
    basins = data.get("basins") or []
    n = max(1, len(basins))
    width, height = 720, max(320, 140 + ((n + 2) // 3) * 110)

    # Simple deterministic layered layout by lineage depth.
    by_id = {b["id"]: b for b in basins}
    depth_cache: dict[str, int] = {}

    def depth(bid: str, seen: set[str] | None = None) -> int:
        if bid in depth_cache:
            return depth_cache[bid]
        seen = seen or set()
        if bid in seen:
            return 0
        seen.add(bid)
        parents = [p for p in (by_id.get(bid, {}).get("parents") or []) if p in by_id]
        d = 0 if not parents else 1 + max(depth(p, seen) for p in parents)
        depth_cache[bid] = d
        return d

    cols: dict[int, list[dict[str, Any]]] = {}
    for b in basins:
        cols.setdefault(depth(b["id"]), []).append(b)

    max_col = max(cols.keys(), default=0)
    positions: dict[str, tuple[float, float]] = {}
    for col, items in sorted(cols.items()):
        x = 100.0 if max_col == 0 else 95.0 + col * ((width - 190.0) / max_col)
        step_y = (height - 80.0) / max(1, len(items))
        for idx, b in enumerate(items):
            y = 50.0 + step_y * (idx + 0.5)
            positions[b["id"]] = (round(x, 1), round(y, 1))

    edges_svg: list[str] = []
    for b in basins:
        x2, y2 = positions[b["id"]]
        for p in b.get("parents") or []:
            if p in positions:
                x1, y1 = positions[p]
                edges_svg.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="var(--border,#94a3b8)" stroke-width="1.5" marker-end="url(#arr)"/>')
        for r in b.get("relations") or []:
            if r["target"] in positions:
                x1, y1 = positions[b["id"]]
                tx, ty = positions[r["target"]]
                edges_svg.append(f'<line x1="{x1}" y1="{y1}" x2="{tx}" y2="{ty}" stroke="var(--muted-foreground,#64748b)" stroke-width="1.2" stroke-dasharray="4 3" marker-end="url(#arr)"/>')

    nodes_svg: list[str] = []
    for b in basins:
        x, y = positions[b["id"]]
        color = STATUS_COLORS.get(b["status"], "#475569")
        bid_esc = html_lib.escape(b["id"])
        name_short = html_lib.escape(b["name"][:22] + ("…" if len(b["name"]) > 22 else ""))
        dash = ' stroke-dasharray="4 3"' if b["status"] == "killed" else ""
        nodes_svg.append(
            f'<g class="node" data-id="{bid_esc}" style="cursor:pointer">'
            f'<rect x="{x-68}" y="{y-24}" width="136" height="48" rx="8" fill="var(--card,#fff)" stroke="{color}" stroke-width="1.8"{dash}/>'
            f'<text x="{x}" y="{y-4}" text-anchor="middle" font-size="11" font-weight="600" fill="{color}">{bid_esc} · {html_lib.escape(b["status"])}</text>'
            f'<text x="{x}" y="{y+13}" text-anchor="middle" font-size="11" fill="var(--foreground,#111827)">{name_short}</text>'
            f'</g>'
        )

    criteria_html = ""
    crits = data["objective"].get("criteria") or []
    if crits:
        pills = "".join(
            f'<span class="crit"><b>{html_lib.escape(c["id"])}:</b> {html_lib.escape(c["label"])}</span>'
            for c in crits
        )
        criteria_html = f'<div class="crits">{pills}</div>'

    payload_json = json.dumps(basins, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>{title}</title>
<style>
:root {{ color-scheme: light dark; font-family: var(--font-sans, system-ui, sans-serif); }}
body {{ margin: 0; color: var(--foreground, #111827); background: transparent; }}
.wrap {{ max-width: 728px; margin: 0 auto; }}
.obj {{ font-size: 13px; color: var(--muted-foreground, #475569); margin: 0 0 8px; line-height: 1.4; }}
.crits {{ display: flex; flex-wrap: wrap; gap: 6px; margin: 0 0 10px; }}
.crit {{ font-size: 11px; padding: 2px 8px; border: 1px solid var(--border, #e2e8f0); border-radius: 999px; background: var(--card, #f8fafc); color: var(--foreground, #111827); }}
svg {{ width: 100%; height: auto; display: block; border: 1px solid var(--border, #e2e8f0); border-radius: 10px; }}
.detail {{ margin-top: 10px; padding: 10px 12px; border: 1px solid var(--border, #e2e8f0); border-radius: 10px; background: var(--card, #f8fafc); font-size: 13px; line-height: 1.45; }}
.detail div {{ margin: 2px 0; }}
</style>
</head>
<body>
<div class="wrap">
  <p class="obj"><strong>{title}</strong> — {obj}</p>
  {criteria_html}
  <svg viewBox="0 0 {width} {height}" role="img" aria-label="{title}">
    <defs><marker id="arr" viewBox="0 0 10 10" refX="18" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0,1 L10,5 L0,9 z" fill="var(--muted-foreground,#64748b)"/></marker></defs>
    {"".join(edges_svg)}
    {"".join(nodes_svg)}
  </svg>
  <div id="detail" class="detail">Click any candidate node to inspect thesis, relations, evidence, notes, and rejection reason.</div>
</div>
<script>
const BASINS = {payload_json};
const byId = Object.fromEntries(BASINS.map(b => [b.id, b]));
const box = document.getElementById("detail");
function addRow(label, text) {{
  const row = document.createElement("div");
  const b = document.createElement("strong");
  b.textContent = label;
  row.appendChild(b);
  row.appendChild(document.createTextNode(" " + text));
  box.appendChild(row);
}}
function show(id) {{
  const b = byId[id]; if (!b) return;
  box.textContent = "";
  addRow(b.id + " — " + b.name, "(" + b.status + ", origin: " + b.origin + ")");
  addRow("Thesis:", b.thesis);
  if (b.parents && b.parents.length) addRow("Parents:", b.parents.join(", "));
  if (b.relations && b.relations.length) addRow("Relations:", b.relations.map(r => r.type + " → " + r.target).join("; "));
  if (b.evidence) addRow("Evidence:", b.evidence);
  if (b.rejection_reason) addRow("Rejected:", b.rejection_reason);
  if (b.notes && b.notes.length) addRow("Notes:", b.notes.join(" | "));
}}
document.querySelectorAll(".node").forEach(el => el.addEventListener("click", () => show(el.dataset.id)));
if (BASINS.length) show(BASINS[0].id);
</script>
</body>
</html>
"""


def cmd_init(args: argparse.Namespace) -> dict[str, Any]:
    path = Path(args.file)
    with basin_lock(path):
        if path.exists() and not args.force:
            raise BasinError("EXISTS", f"{path} already exists (pass --force to overwrite).", 3)
        data = {
            "title": args.title.strip(),
            "updated_at": utc_now(),
            "objective": {
                "statement": args.objective.strip(),
                "criteria": [parse_criterion(c) for c in args.criterion],
            },
            "basins": [],
        }
        errs = validate_basin(data)
        if errs:
            raise BasinError("VALIDATION_FAILED", "; ".join(errs), 2)
        atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return {"ok": True, "op": "init", "file": str(path)}


def cmd_add(args: argparse.Namespace) -> dict[str, Any]:
    path = Path(args.file)
    with basin_lock(path):
        data = load_basin(path)
        if any(b.get("id") == args.id for b in data.get("basins", [])):
            raise BasinError("EXISTS", f"Candidate '{args.id}' already exists.", 3)
        cand: dict[str, Any] = {
            "id": args.id.strip(),
            "name": args.name.strip(),
            "origin": args.origin,
            "status": args.status,
            "thesis": args.thesis.strip(),
            "parents": list(args.parent),
            "relations": [parse_relation(r) for r in args.relation],
        }
        if args.evidence:
            cand["evidence"] = args.evidence.strip()
        if args.rejection_reason:
            cand["rejection_reason"] = args.rejection_reason.strip()
        if args.note:
            cand["notes"] = [n.strip() for n in args.note if n.strip()]
        data.setdefault("basins", []).append(cand)
        data["updated_at"] = utc_now()
        errs = validate_basin(data)
        if errs:
            raise BasinError("VALIDATION_FAILED", "; ".join(errs), 2)
        atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        count = len(data["basins"])
    return {"ok": True, "op": "add", "id": cand["id"], "count": count}


def cmd_update(args: argparse.Namespace) -> dict[str, Any]:
    path = Path(args.file)
    with basin_lock(path):
        data = load_basin(path)
        target = next((b for b in data.get("basins", []) if b.get("id") == args.id), None)
        if target is None:
            raise BasinError("NOT_FOUND", f"Candidate '{args.id}' not found.", 3)
        if args.status:
            target["status"] = args.status
        if args.thesis:
            target["thesis"] = args.thesis.strip()
        if args.evidence:
            target["evidence"] = args.evidence.strip()
        if args.rejection_reason:
            target["rejection_reason"] = args.rejection_reason.strip()
        for p in args.parent:
            if p not in target.setdefault("parents", []):
                target["parents"].append(p)
        for r in args.relation:
            rel = parse_relation(r)
            if rel not in target.setdefault("relations", []):
                target["relations"].append(rel)
        for n in args.note:
            if n.strip():
                target.setdefault("notes", []).append(n.strip())
        data["updated_at"] = utc_now()
        errs = validate_basin(data)
        if errs:
            raise BasinError("VALIDATION_FAILED", "; ".join(errs), 2)
        atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        status = target["status"]
    return {"ok": True, "op": "update", "id": target["id"], "status": status}


def cmd_validate(args: argparse.Namespace) -> dict[str, Any]:
    data = load_basin(Path(args.file))
    errs = validate_basin(data)
    if errs:
        raise BasinError("VALIDATION_FAILED", "; ".join(errs), 2)
    return {"ok": True, "op": "validate", "candidates": len(data.get("basins", []))}


def cmd_render(args: argparse.Namespace) -> dict[str, Any]:
    path = Path(args.file)
    md_path = Path(args.md) if args.md else path.with_suffix(".md")
    html_path = Path(args.html) if args.html else path.with_suffix(".html")
    rp, rmd, rhtml = path.resolve(), md_path.resolve(), html_path.resolve()
    if rmd == rp or rhtml == rp or rmd == rhtml:
        raise BasinError("INVALID_ARG", "Render output paths (--md, --html) must be distinct from the canonical basin file and from each other.", 2)
    with basin_lock(path):
        data = load_basin(path)
        errs = validate_basin(data)
        if errs:
            # Retain any last-good rendered artifacts untouched when validation fails.
            raise BasinError("VALIDATION_FAILED", "; ".join(errs), 2)
        atomic_write(md_path, render_markdown(data))
        atomic_write(html_path, render_html(data))
        count = len(data["basins"])
    return {"ok": True, "op": "render", "md": str(md_path), "html": str(html_path), "candidates": count}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="basin.py", description="Canonical Idea Basin CLI.")
    sub = p.add_subparsers(dest="cmd", required=True)

    i = sub.add_parser("init")
    i.add_argument("file")
    i.add_argument("--title", required=True)
    i.add_argument("--objective", required=True)
    i.add_argument("--criterion", action="append", default=[])
    i.add_argument("--force", action="store_true")

    a = sub.add_parser("add")
    a.add_argument("file")
    a.add_argument("--id", required=True)
    a.add_argument("--name", required=True)
    a.add_argument("--origin", required=True, choices=ORIGINS)
    a.add_argument("--status", required=True, choices=STATUSES)
    a.add_argument("--thesis", required=True)
    a.add_argument("--parent", action="append", default=[])
    a.add_argument("--relation", action="append", default=[])
    a.add_argument("--evidence")
    a.add_argument("--rejection-reason")
    a.add_argument("--note", action="append", default=[])

    u = sub.add_parser("update")
    u.add_argument("file")
    u.add_argument("--id", required=True)
    u.add_argument("--status", choices=STATUSES)
    u.add_argument("--thesis")
    u.add_argument("--evidence")
    u.add_argument("--rejection-reason")
    u.add_argument("--parent", action="append", default=[])
    u.add_argument("--relation", action="append", default=[])
    u.add_argument("--note", action="append", default=[])

    v = sub.add_parser("validate")
    v.add_argument("file")

    r = sub.add_parser("render")
    r.add_argument("file")
    r.add_argument("--md")
    r.add_argument("--html")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    dispatch = {"init": cmd_init, "add": cmd_add, "update": cmd_update, "validate": cmd_validate, "render": cmd_render}
    try:
        res = dispatch[args.cmd](args)
        print(json.dumps(res, ensure_ascii=False))
        return 0
    except BasinError as err:
        print(json.dumps({"ok": False, "error": {"code": err.code, "message": err.message}}, ensure_ascii=False))
        return err.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
