#!/usr/bin/env python3
"""Zero-dependency canonical Idea Basin CLI: validate, update, and render Markdown + interactive HTML/SVG."""

from __future__ import annotations

import argparse
import fcntl
import html as html_lib
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

ORIGINS = ("human", "agent", "hybrid")
STATUSES = ("active", "testing", "explored", "killed", "converged")
STATUS_COLORS = {
    "converged": "#0d9488",
    "active": "#2563eb",
    "testing": "#7c3aed",
    "explored": "#c2700a",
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


_HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>@@TITLE@@</title>
<script>
// A host such as T3 Code supplies theme tokens, the page background and the gutter. Standalone, the page brings its own.
(function () {
  var root = document.documentElement;
  var hosted = window.self !== window.top || getComputedStyle(root).getPropertyValue("--foreground").trim() !== "";
  root.classList.add(hosted ? "ib-hosted" : "ib-standalone");
})();
</script>
<style>
:root {
  --ib-bg: var(--background, #fafaf9);
  --ib-fg: var(--foreground, #1b1c1e);
  /* Nudged toward the foreground so host grays still clear 4.5:1 on hover and selected fills. */
  --ib-muted: color-mix(in srgb, var(--muted-foreground, #666a70) 78%, var(--ib-fg));
  --ib-border: var(--border, #e2e2df);
  --ib-card: var(--card, #ffffff);
  --ib-secondary: var(--secondary, #efefec);
  --ib-sans: var(--font-sans, ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  --ib-mono: var(--font-mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace);
  --ib-hover: color-mix(in srgb, var(--ib-fg) 5%, transparent);
  --ib-selected: color-mix(in srgb, var(--ib-fg) 10%, transparent);
  --ib-edge: color-mix(in srgb, var(--ib-fg) 52%, transparent);
  --ib-bleed: 10px;
@@STATUS_VARS@@
}
@media (prefers-color-scheme: dark) {
  :root {
    --ib-bg: var(--background, #131416);
    --ib-fg: var(--foreground, #ececea);
    --ib-muted: color-mix(in srgb, var(--muted-foreground, #94979c) 78%, var(--ib-fg));
    --ib-border: var(--border, #2d2f33);
    --ib-card: var(--card, #1b1d20);
    --ib-secondary: var(--secondary, #25272b);
  }
}
.ib-standalone { color-scheme: light dark; background: var(--ib-bg); }
/* Stays inside the host's 8px gutter, so highlights keep their rounded corners. */
.ib-hosted { --ib-bleed: 5px; }
*, *::before, *::after { box-sizing: border-box; }
body { margin: 0; color: var(--ib-fg); font: 14px/1.5 var(--ib-sans); -webkit-font-smoothing: antialiased; }
h1, h2, h3, p, ul { margin: 0; padding: 0; }
button, input { font: inherit; color: inherit; }
button { appearance: none; margin: 0; padding: 0; border: 0; background: none; text-align: left; cursor: pointer; }
[hidden] { display: none !important; }
/* Hue is reserved for candidate status, so focus and selection use ink. */
:focus-visible { outline: 2px solid var(--ib-fg); outline-offset: 1px; }
.row:focus-visible, .criterion summary:focus-visible { outline-offset: -2px; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.id { font-family: var(--ib-mono); font-size: 12.5px; font-variant-numeric: tabular-nums; color: var(--ib-muted); overflow-wrap: anywhere; }
.icon { flex: none; width: 12px; height: 12px; display: block; }
@@STATUS_RULES@@

.page { max-width: 1440px; margin: 0 auto; }
.ib-standalone .page { padding: 24px 32px 40px; }

/* Objective and criteria */
h1 { font-size: 17px; line-height: 1.35; font-weight: 650; letter-spacing: -0.006em; text-wrap: balance; overflow-wrap: anywhere; }
.objective { margin-top: 6px; max-width: 98ch; font-size: 15px; line-height: 1.5; text-wrap: pretty; overflow-wrap: anywhere; }
.criteria { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 240px), 1fr)); column-gap: 24px; margin-top: 10px; align-items: start; }
.criterion summary, .criterion.plain { display: flex; align-items: baseline; gap: 8px; padding-block: 5px; }
.criterion summary { list-style: none; cursor: pointer; margin-inline: calc(-1 * var(--ib-bleed)); padding-inline: var(--ib-bleed); border-radius: 6px; }
.criterion summary::-webkit-details-marker { display: none; }
.criterion summary:hover { background: var(--ib-hover); }
.criterion .label { overflow-wrap: anywhere; }
.chevron { flex: none; align-self: center; width: 10px; height: 10px; color: var(--ib-muted); transition: transform 140ms ease-out; }
.criterion[open] .chevron, .row[aria-expanded="true"] .chevron { transform: rotate(90deg); }
.criterion p { padding-block: 2px 8px; font-size: 13px; line-height: 1.5; color: var(--ib-muted); overflow-wrap: anywhere; max-width: 60ch; }

/* Controls */
.toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 24px; margin-top: 16px; }
.segmented { display: flex; gap: 2px; padding: 3px; border-radius: 9px; background: var(--ib-hover); }
.segmented button { padding: 3px 12px; border-radius: 6px; color: var(--ib-muted); }
.segmented button:hover { color: var(--ib-fg); }
.segmented button[aria-pressed="true"] { color: var(--ib-fg); background: var(--ib-selected); }
.filters { display: flex; flex-wrap: wrap; gap: 2px; }
.filters button { display: flex; align-items: center; gap: 7px; padding: 5px 10px; border-radius: 7px; color: var(--ib-muted); }
.filters .icon { position: relative; top: 1px; }
.filters button:hover { background: var(--ib-hover); color: var(--ib-fg); }
.filters button[aria-pressed="true"] { background: var(--ib-selected); color: var(--ib-fg); }
.toolbar button:active { transform: scale(0.97); }
.toolbar > .filters:first-child { margin-left: calc(-1 * var(--ib-bleed)); }
.search { position: relative; margin-left: auto; width: 240px; }
.search svg { position: absolute; left: 10px; top: 50%; width: 14px; height: 14px; margin-top: -7px; color: var(--ib-muted); pointer-events: none; }
.search input { display: block; width: 100%; height: 34px; padding: 0 10px 0 31px; border: 1px solid color-mix(in srgb, var(--ib-fg) 45%, transparent); border-radius: 8px; background: transparent; }
.search input::placeholder { color: var(--ib-muted); opacity: 1; }
.search input:focus-visible { outline-offset: -1px; }

/* Panes */
.panes { display: grid; grid-template-columns: minmax(0, 5fr) minmax(0, 7fr); gap: 32px; align-items: start; margin-top: 14px; }
.panes[data-view="lineage"] { grid-template-columns: minmax(0, 1fr) 400px; }
.list { display: grid; grid-template-columns: fit-content(13ch) minmax(0, 1fr) auto; column-gap: 14px; margin-inline: calc(-1 * var(--ib-bleed)); }
.list > * { grid-column: 1 / -1; }
.group { display: flex; align-items: center; gap: 8px; padding: 18px var(--ib-bleed) 5px; font-size: 13px; font-weight: 600; }
.group:first-child { padding-top: 7px; }
.group .count { font-weight: 400; color: var(--ib-muted); font-variant-numeric: tabular-nums; }
.row { display: grid; grid-template-columns: subgrid; align-items: baseline; padding: 5px var(--ib-bleed); border-radius: 7px; scroll-margin-block: 24px; }
.row:hover { background: var(--ib-hover); }
.row.selected { background: var(--ib-selected); }
.row .name { overflow-wrap: anywhere; }
.row.killed .name { color: var(--ib-muted); }
.row.killed.selected .name { color: var(--ib-fg); }
.row .origin { color: var(--ib-muted); font-size: 13px; }
.row .chevron { display: none; }
/* Long ids get their own line above the name instead of a squeezed column. */
.long-ids .list { grid-template-columns: minmax(0, 1fr) auto; }
.long-ids .row { align-content: center; }
.long-ids .row .id { grid-area: 1 / 1 / auto / span 2; line-height: 18px; }
.long-ids .row .name { grid-area: 2 / 1; }
.long-ids .row .origin { grid-area: 2 / 2; }

/* Candidate detail */
.detail { container-type: inline-size; background: var(--ib-card); border: 1px solid var(--ib-border); border-radius: 12px; }
.ib-standalone .slot { position: sticky; top: 24px; }
.ib-standalone .slot .detail { max-height: var(--ib-pane, none); overflow-y: auto; }
.inner { padding: 20px 24px 22px; }
.meta { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 18px; color: var(--ib-muted); font-size: 13px; }
.meta span { min-width: 0; }
.meta .state { display: flex; align-items: baseline; gap: 7px; color: var(--ib-fg); }
.meta .icon { align-self: center; }
.detail h2 { margin-top: 6px; font-size: 20px; line-height: 1.3; font-weight: 620; letter-spacing: -0.01em; text-wrap: balance; overflow-wrap: anywhere; }
.thesis { margin-top: 10px; max-width: 72ch; font-size: 15px; line-height: 1.6; overflow-wrap: anywhere; }
.sections { display: grid; margin-top: 20px; row-gap: 16px; }
.section h3 { font-size: 13px; line-height: 22px; font-weight: 600; }
.section p { max-width: 68ch; line-height: 22px; overflow-wrap: anywhere; }
.section p + p { margin-top: 8px; }
.links { display: grid; margin-inline: -8px; }
.links button { display: grid; grid-template-columns: 12px fit-content(13ch) minmax(0, 1fr); column-gap: 10px; align-items: baseline; padding: 3px 8px; border-radius: 6px; line-height: 22px; }
.links .icon { align-self: start; margin-top: 5px; }
.links button:hover { background: var(--ib-hover); }
.links .name { overflow-wrap: anywhere; text-decoration: underline; text-decoration-color: color-mix(in srgb, currentColor 35%, transparent); text-underline-offset: 3px; }
.long-ids .links button { grid-template-columns: 12px minmax(0, 1fr); align-content: center; }
.long-ids .links .icon { grid-area: 1 / 1; align-self: start; margin-top: 3px; }
.long-ids .links .id { grid-area: 1 / 2; line-height: 18px; }
.long-ids .links .name { grid-area: 2 / 2; }
@container (min-width: 520px) {
  .section { display: grid; grid-template-columns: 116px minmax(0, 1fr); column-gap: 20px; }
  .section.linked h3 { padding-top: 3px; }
}

/* Lineage */
.key { display: flex; flex-wrap: wrap; gap: 4px 18px; margin-bottom: 12px; font-size: 13px; color: var(--ib-muted); }
.key span { display: flex; align-items: center; gap: 8px; }
.key svg { width: 25px; height: 2px; }
.key line { stroke: var(--ib-edge); stroke-width: 1.5; }
.key .dashed { stroke-dasharray: 4 3; }
.scroller { --l: 0px; --r: 0px; overflow-x: auto; margin: -4px; padding: 4px; }
.scroller.faded { mask-image: linear-gradient(to right, transparent, #000 var(--l), #000 calc(100% - var(--r)), transparent); }
.canvas { position: relative; }
.canvas svg.edges { position: absolute; inset: 0; pointer-events: none; overflow: visible; }
.node { display: block; padding: 8px 11px 9px; border: 1px solid var(--ib-border); border-radius: 9px; background: var(--ib-card); scroll-margin: 24px; }
.canvas .node { position: absolute; left: 0; top: 0; }
.node .top { display: flex; align-items: flex-start; gap: 7px; }
.node .top .icon { width: 11px; height: 11px; margin-top: 2.5px; }
.node .id { font-size: 12px; line-height: 16px; min-width: 0; }
.node .name { display: block; margin-top: 3px; font-size: 13px; line-height: 17px; overflow-wrap: anywhere; }
.node:hover { border-color: color-mix(in srgb, var(--ib-fg) 45%, transparent); }
.node.dim { background: transparent; color: var(--ib-muted); }
.node.dim .icon { opacity: 0.85; }
.node.selected { border-color: var(--ib-fg); box-shadow: 0 0 0 1px var(--ib-fg); }
.node:focus-visible { outline-offset: 2px; }
.edge path { fill: none; stroke: var(--ib-edge); stroke-width: 1.5; stroke-linejoin: round; stroke-linecap: butt; }
.edge.dashed .line { stroke-dasharray: 4 3; }
.edge.lit path:not(.hit) { stroke: var(--ib-fg); stroke-width: 1.75; }
.edge .hit { stroke: transparent; stroke-width: 12; pointer-events: stroke; }
.unlinked h2 { margin: 28px 0 8px; font-size: 13px; font-weight: 600; }
.unlinked .grid { display: grid; row-gap: 12px; align-items: start; }

/* Empty states */
.empty { margin-top: 40px; max-width: 60ch; }
.empty h2 { font-size: 16px; font-weight: 600; }
.empty p { margin-top: 4px; color: var(--ib-muted); }
.empty code { font-family: var(--ib-mono); font-size: 13px; color: var(--ib-fg); }
.nomatch { padding: 7px var(--ib-bleed); color: var(--ib-muted); }
.nomatch button { margin-top: 8px; padding: 5px 12px; border-radius: 7px; background: var(--ib-secondary); color: var(--ib-fg); }

@media (max-width: 860px) {
  .ib-standalone .page { padding: 20px 16px 32px; }
  .panes, .panes[data-view="lineage"] { grid-template-columns: minmax(0, 1fr); gap: 24px; }
  .ib-standalone .slot { position: static; }
  .ib-standalone .slot .detail { max-height: none; }
  .row { padding-block: 8px; }
  .row .chevron { display: block; }
  /* A subgrid takes its row padding out of the last track, so that track carries both. */
  .list { grid-template-columns: fit-content(13ch) minmax(0, 1fr) auto calc(10px + var(--ib-bleed)); }
  .long-ids .list { grid-template-columns: minmax(0, 1fr) auto calc(10px + var(--ib-bleed)); }
  .long-ids .row .chevron { grid-area: 1 / 3 / span 2 / auto; }
  .criteria.short { --ib-bleed: 5px; grid-template-columns: repeat(2, minmax(0, 1fr)); column-gap: 12px; }
  .criteria.short .criterion summary, .criteria.short .criterion.plain { gap: 6px; font-size: 13px; }
  .criteria.short .id { flex: none; }
  .inner { padding: 16px 16px 18px; }
  .list .detail { margin: 6px var(--ib-bleed) 14px; }
}
@media (max-width: 560px) {
  .criteria:not(.short) { column-gap: 0; }
  .search { width: 100%; margin-left: 0; }
}
@media (pointer: coarse) {
  .row, .filters button, .segmented button, .links button, .criterion summary { min-height: 44px; align-items: center; }
  .links .icon { align-self: center; margin-top: 0; }
  .search input { height: 44px; font-size: 16px; }
}
@media (prefers-reduced-motion: reduce) { * { transition: none !important; } }
</style>
</head>
<body>
<svg width="0" height="0" style="position:absolute" aria-hidden="true">
  <symbol id="s-converged" viewBox="0 0 12 12"><path fill="currentColor" fill-rule="evenodd" d="M6 0a6 6 0 1 0 0 12A6 6 0 0 0 6 0Zm3.1 4.6L5.4 8.6a.7.7 0 0 1-1 0L2.8 7l1-1 1.1 1.1 3.2-3.5 1 1Z"/></symbol>
  <symbol id="s-active" viewBox="0 0 12 12"><circle cx="6" cy="6" r="4.5" fill="currentColor"/></symbol>
  <symbol id="s-testing" viewBox="0 0 12 12"><circle cx="6" cy="6" r="4.75" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M6 1.5a4.5 4.5 0 0 1 0 9Z" fill="currentColor"/></symbol>
  <symbol id="s-explored" viewBox="0 0 12 12"><circle cx="6" cy="6" r="4.5" fill="none" stroke="currentColor" stroke-width="2"/></symbol>
  <symbol id="s-killed" viewBox="0 0 12 12"><path d="M2.5 2.5l7 7m0-7l-7 7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></symbol>
  <symbol id="s-chevron" viewBox="0 0 10 10"><path d="M3.5 1.5 7 5 3.5 8.5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></symbol>
</svg>
<main class="page">
  <header>
    <h1>@@HEADING@@</h1>
    <p class="objective">@@OBJECTIVE@@</p>
    @@CRITERIA@@
  </header>
  @@BODY@@
</main>
<script>
const BASINS = @@PAYLOAD@@;
(function () {
  if (!BASINS.length) return;
  const STATUSES = ["converged", "active", "testing", "explored", "killed"];
  const byId = new Map(BASINS.map(b => [b.id, b]));
  const $ = id => document.getElementById(id);
  const narrow = window.matchMedia("(max-width: 860px)");
  const standalone = document.documentElement.classList.contains("ib-standalone");
  const cap = s => s.charAt(0).toUpperCase() + s.slice(1);

  // Untrusted strings only ever reach the page through textContent.
  function el(tag, cls, ...kids) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (tag === "button") node.type = "button";
    for (const kid of kids) if (kid != null) node.append(kid);
    return node;
  }
  function svg(tag, attrs, ...kids) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    node.append(...kids);
    return node;
  }
  // Offers line breaks inside long identifiers; shorter words always fit, so they stay whole.
  function breakable(text) {
    const out = document.createDocumentFragment();
    for (const word of text.split(/(\s+)/)) {
      if (word.length <= 13) { out.append(word); continue; }
      for (const part of word.match(/[^_\-\/.]*[_\-\/.]+|[^_\-\/.]+/g)) out.append(part, /[_\-\/.]$/.test(part) ? el("wbr") : "");
    }
    return out;
  }
  const icon = status => svg("svg", { class: "icon is-" + status, "aria-hidden": "true" }, svg("use", { href: "#s-" + status }));
  const chevron = () => svg("svg", { class: "chevron", viewBox: "0 0 10 10", "aria-hidden": "true" }, svg("use", { href: "#s-chevron" }));

  /* Links between candidates */
  const INVERSE = {
    superseded_by: "supersedes", supersedes: "superseded_by", extends: "extended_by", extended_by: "extends",
    depends_on: "needed_by", needed_by: "depends_on", conflicts: "conflicts", conflicts_with: "conflicts_with",
    replaces: "replaced_by", replaced_by: "replaces", refines: "refined_by", refined_by: "refines",
  };
  // For these types the target comes first, so the drawn arrow runs target to source.
  const TARGET_FIRST = new Set(["extends", "supersedes", "depends_on", "replaces", "refines"]);
  const words = type => cap(type.replace(/[_-]+/g, " ").trim());
  const linksOf = new Map(BASINS.map(b => [b.id, new Map()]));
  function addLink(from, label, to) {
    const groups = linksOf.get(from);
    if (!groups.has(label)) groups.set(label, new Set());
    groups.get(label).add(to);
  }
  for (const b of BASINS) for (const p of b.parents) addLink(b.id, "Parents", p);
  for (const b of BASINS) for (const p of b.parents) addLink(p, "Children", b.id);
  for (const b of BASINS) for (const r of b.relations) {
    const type = r.type.trim().toLowerCase().replace(/[\s-]+/g, "_");
    // "Extends" on a parent repeats what the Parents entry already says.
    if (type === "extends" && b.parents.includes(r.target)) continue;
    addLink(b.id, words(r.type), r.target);
    addLink(r.target, Object.hasOwn(INVERSE, type) ? words(INVERSE[type]) : words(r.type) + " (incoming)", b.id);
  }
  const neighbours = new Map(BASINS.map(b => [b.id, new Set([...linksOf.get(b.id).values()].flatMap(s => [...s]))]));
  const hasLinks = [...neighbours.values()].some(s => s.size);

  /* State, mirrored in the URL hash */
  const present = STATUSES.filter(s => BASINS.some(b => b.status === s));
  const ordered = present.flatMap(s => BASINS.filter(b => b.status === s));
  const showOrigin = new Set(BASINS.map(b => b.origin)).size > 1;
  const haystack = new Map(BASINS.map(b => [b.id,
    [b.id, b.name, b.origin, b.status, b.thesis, b.evidence, b.rejection_reason, ...b.notes].filter(Boolean).join("\n").toLowerCase()]));
  const state = { id: ordered[0].id, open: false, view: "list", status: "", q: "" };
  function readHash() {
    const p = new URLSearchParams(location.hash.slice(1));
    state.open = byId.has(p.get("id"));
    state.view = p.get("view") === "lineage" && hasLinks ? "lineage" : "list";
    state.status = present.includes(p.get("status")) ? p.get("status") : "";
    state.q = p.get("q") || "";
    if (state.open) state.id = p.get("id");
    else keepSelectionVisible();
  }
  function writeHash() {
    const p = new URLSearchParams();
    if (state.open) p.set("id", state.id);
    if (state.view !== "list") p.set("view", state.view);
    if (state.status) p.set("status", state.status);
    if (state.q) p.set("q", state.q);
    const hash = p.toString();
    // Some embedding frames refuse history changes. The view still works, it is just not shareable.
    try { history.replaceState(null, "", hash ? "#" + hash : location.pathname + location.search); } catch (e) {}
  }
  const matches = b => (!state.status || b.status === state.status)
    && state.q.toLowerCase().split(/\s+/).every(w => haystack.get(b.id).includes(w));
  const visible = () => ordered.filter(matches);
  function keepSelectionVisible() {
    const shown = visible();
    if (shown.length && !shown.some(b => b.id === state.id)) { state.id = shown[0].id; state.open = false; }
  }

  /* Controls */
  const toolbar = $("toolbar"), list = $("list"), graph = $("graph"), slot = $("slot"), panes = $("panes");
  panes.classList.toggle("long-ids", BASINS.some(b => b.id.length > 13));
  const detail = el("article", "detail");
  detail.setAttribute("aria-label", "Selected candidate");
  function toggles(cls, label, key, options) {
    const box = el("div", cls);
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", label);
    for (const [value, text, mark] of options) {
      const b = el("button", "", mark, text);
      b.dataset.value = value;
      b.onclick = () => {
        state[key] = value;
        if (key !== "view") keepSelectionVisible();
        render();
        if (key === "view") centreNode();
      };
      box.append(b);
    }
    toolbar.append(box);
    return () => { for (const b of box.children) b.setAttribute("aria-pressed", String(b.dataset.value === state[key])); };
  }
  const sync = [];
  if (hasLinks) sync.push(toggles("segmented", "View", "view", [["list", "List"], ["lineage", "Lineage"]]));
  if (present.length > 1) sync.push(toggles("filters", "Status", "status", [["", "All"], ...present.map(s => [s, cap(s), icon(s)])]));
  if (BASINS.length > 8) {
    const input = el("input");
    input.type = "search";
    input.placeholder = "Search candidates";
    input.setAttribute("aria-label", "Search candidates");
    input.oninput = () => { state.q = input.value.trim(); keepSelectionVisible(); render(); };
    toolbar.append(el("div", "search",
      svg("svg", { viewBox: "0 0 14 14", "aria-hidden": "true" },
        svg("path", { d: "M6 1.5a4.5 4.5 0 1 0 0 9 4.5 4.5 0 0 0 0-9ZM9.4 9.4l3.1 3.1", fill: "none", stroke: "currentColor", "stroke-width": "1.5", "stroke-linecap": "round" })),
      input));
    sync.push(() => { if (input.value.trim() !== state.q) input.value = state.q; });
  }
  toolbar.hidden = !toolbar.children.length;

  /* List */
  const rows = new Map(BASINS.map(b => {
    const row = el("button", "row " + b.status, el("span", "id", breakable(b.id)), el("span", "name", breakable(b.name)), el("span", "origin", showOrigin ? cap(b.origin) : null), chevron());
    row.onclick = () => select(b.id, { toggle: true });
    return [b.id, row];
  }));
  function clearFilters() { state.status = ""; state.q = ""; }
  function noMatch() {
    const clear = el("button", "", "Clear filters");
    clear.onclick = () => { clearFilters(); render(); };
    return el("div", "nomatch", el("p", "", "No matches"), clear);
  }
  function renderList() {
    const shown = visible();
    const kids = present.flatMap(s => {
      const items = shown.filter(b => b.status === s);
      return items.length ? [el("h2", "group", icon(s), cap(s), el("span", "count", String(items.length))), ...items.map(b => rows.get(b.id))] : [];
    });
    list.replaceChildren(...(kids.length ? kids : [noMatch()]));
  }

  /* Candidate detail */
  const paragraphs = text => text.split(/\n+/).filter(t => t.trim()).map(t => el("p", "", t));
  function section(label, cls, ...kids) { return el("section", "section" + cls, el("h3", "", label), el("div", "", ...kids)); }
  function linkButton(id) {
    const b = byId.get(id);
    const btn = el("button", "", icon(b.status), el("span", "id", breakable(b.id)), el("span", "name", breakable(b.name)), el("span", "sr", cap(b.status)));
    btn.onclick = () => select(id, { reveal: true });
    return btn;
  }
  function renderDetail() {
    const b = byId.get(state.id);
    const status = el("span", "state", icon(b.status), cap(b.status));
    const sections = el("div", "sections");
    if (b.rejection_reason) sections.append(section("Rejection reason", "", ...paragraphs(b.rejection_reason)));
    if (b.evidence) sections.append(section("Evidence", "", ...paragraphs(b.evidence)));
    for (const [label, ids] of linksOf.get(b.id)) sections.append(section(label, " linked", el("div", "links", ...[...ids].map(linkButton))));
    const notes = b.notes.filter(n => n.trim());
    if (notes.length) sections.append(section("Notes", "", ...notes.map(n => el("p", "", n))));
    detail.replaceChildren(el("div", "inner",
      el("div", "meta", el("span", "id", breakable(b.id)), status, el("span", "", cap(b.origin) + " idea")),
      el("h2", "", breakable(b.name)),
      el("div", "thesis", ...paragraphs(b.thesis)),
      sections.children.length ? sections : null));
    detail.scrollTop = 0;
  }

  /* Lineage graph: layered left to right, long edges get their own lane between cards */
  const EDGES = [];
  {
    const next = new Map(BASINS.map(b => [b.id, new Set()]));
    const reaches = (a, b) => {
      const stack = [a], seen = new Set();
      while (stack.length) {
        const n = stack.pop();
        if (n === b) return true;
        if (!seen.has(n)) { seen.add(n); stack.push(...next.get(n)); }
      }
      return false;
    };
    const joined = (a, b) => next.get(a).has(b) || next.get(b).has(a);
    const join = (a, b, extra) => { next.get(a).add(b); EDGES.push({ a, b, head: "end", ...extra }); };
    for (const b of BASINS) for (const p of b.parents) if (!joined(p, b.id)) join(p, b.id, {});
    for (const b of BASINS) for (const r of b.relations) {
      const type = r.type.trim().toLowerCase().replace(/[\s-]+/g, "_");
      let from = b.id, to = r.target;
      if (TARGET_FIRST.has(type)) [from, to] = [to, from];
      if (joined(from, to)) continue;
      const title = b.id + " " + r.type.replace(/_/g, " ") + " " + r.target;
      let head = type.startsWith("conflict") ? "none" : "end";
      if (reaches(to, from)) { [from, to] = [to, from]; if (head === "end") head = "start"; }
      join(from, to, { head, title, dashed: true });
    }
  }
  const linked = BASINS.filter(b => EDGES.some(e => e.a === b.id || e.b === b.id));
  const unlinked = ordered.filter(b => !linked.includes(b));

  const COMPONENTS = (() => {
    const layer = new Map();
    const preds = new Map(linked.map(b => [b.id, EDGES.filter(e => e.b === b.id).map(e => e.a)]));
    const succs = new Map(linked.map(b => [b.id, EDGES.filter(e => e.a === b.id).map(e => e.b)]));
    const depth = id => {
      if (!layer.has(id)) layer.set(id, preds.get(id).length ? 1 + Math.max(...preds.get(id).map(depth)) : 0);
      return layer.get(id);
    };
    linked.forEach(b => depth(b.id));
    // Sit each root right before its first successor so its edges stay short.
    for (const b of linked) if (!preds.get(b.id).length) layer.set(b.id, Math.min(...succs.get(b.id).map(s => layer.get(s))) - 1);
    const seen = new Set(), comps = [];
    for (const b of linked) {
      if (seen.has(b.id)) continue;
      const ids = [], stack = [b.id];
      seen.add(b.id);
      while (stack.length) {
        const id = stack.pop();
        ids.push(id);
        for (const n of [...preds.get(id), ...succs.get(id)]) if (!seen.has(n)) { seen.add(n); stack.push(n); }
      }
      comps.push(ids);
    }
    return comps.map(ids => orderComponent(ids, layer)).sort((x, y) => y.layers.length - x.layers.length || y.size - x.size);
  })();

  // Unlinked candidates are each a family of one.
  const familyOf = new Map(BASINS.map(b => [b.id, b.id]));
  for (const c of COMPONENTS) for (const it of c.layers.flat()) if (it.id) familyOf.set(it.id, c);

  function orderComponent(ids, layer) {
    const inside = new Set(ids);
    const base = Math.min(...ids.map(id => layer.get(id)));
    const layers = Array.from({ length: Math.max(...ids.map(id => layer.get(id))) - base + 1 }, () => []);
    const items = new Map();
    const make = (key, at, id) => { const it = { key, id, at, up: [], down: [] }; items.set(key, it); layers[at].push(it); return it; };
    for (const b of BASINS) if (inside.has(b.id)) make("n:" + b.id, layer.get(b.id) - base, b.id);
    const tie = (x, y) => { x.down.push(y); y.up.push(x); };
    const edges = EDGES.filter(e => inside.has(e.a)).map((e, i) => {
      const chain = [items.get("n:" + e.a)], end = items.get("n:" + e.b);
      for (let at = chain[0].at + 1; at < end.at; at++) chain.push(make("d:" + i + ":" + at, at, null));
      chain.push(end);
      for (let k = 1; k < chain.length; k++) tie(chain[k - 1], chain[k]);
      return { e, chain };
    });
    const index = () => layers.forEach(l => l.forEach((it, i) => { it.pos = i; }));
    const crossings = () => {
      let n = 0;
      for (const l of layers) {
        const pairs = l.flatMap(it => it.down.map(d => [it.pos, d.pos]));
        for (let i = 0; i < pairs.length; i++) for (let j = i + 1; j < pairs.length; j++)
          if ((pairs[i][0] - pairs[j][0]) * (pairs[i][1] - pairs[j][1]) < 0) n++;
      }
      return n;
    };
    index();
    let best = crossings(), keep = layers.map(l => l.slice());
    for (let round = 0; round < 24 && best > 0; round++) {
      const downward = round % 2 === 0;
      for (const l of downward ? layers.slice(1) : layers.slice(0, -1).reverse()) {
        for (const it of l) {
          const near = downward ? it.up : it.down;
          it.bary = near.length ? near.reduce((s, n) => s + n.pos, 0) / near.length : it.pos;
        }
        l.sort((x, y) => x.bary - y.bary || x.pos - y.pos);
        l.forEach((it, i) => { it.pos = i; });
      }
      const now = crossings();
      if (now < best) { best = now; keep = layers.map(l => l.slice()); }
    }
    keep.forEach((l, i) => { layers[i] = l; });
    index();
    return { layers, edges, size: ids.length };
  }

  // Closest tops to the wanted ones that keep the order and never overlap (weighted isotonic fit).
  function settle(items, want, gap) {
    const blocks = [];
    let offset = 0;
    items.forEach((it, i) => {
      it.offset = offset;
      offset += it.h + gap;
      const w = it.id ? 1 : 3;
      blocks.push({ sum: (want[i] - it.offset) * w, w, items: [it] });
      while (blocks.length > 1) {
        const b = blocks[blocks.length - 1], a = blocks[blocks.length - 2];
        if (a.sum / a.w <= b.sum / b.w) break;
        a.sum += b.sum; a.w += b.w; a.items.push(...b.items);
        blocks.pop();
      }
    });
    for (const b of blocks) for (const it of b.items) it.y = b.sum / b.w + it.offset;
  }
  function placeComponent(comp, gap) {
    for (const l of comp.layers) { let y = 0; for (const it of l) { it.y = y; y += it.h + gap; } }
    const mid = it => it.y + it.h / 2;
    const fit = (l, sides) => settle(l, l.map(it => {
      const near = sides.flatMap(s => it[s]);
      return near.length ? near.reduce((s, n) => s + mid(n), 0) / near.length - it.h / 2 : it.y;
    }), gap);
    for (let i = 0; i < 12; i++) {
      comp.layers.slice(1).forEach(l => fit(l, ["up"]));
      comp.layers.slice(0, -1).reverse().forEach(l => fit(l, ["down"]));
    }
    comp.layers.forEach(l => fit(l, ["up", "down"]));
    const all = comp.layers.flat(), top = Math.min(...all.map(it => it.y));
    for (const it of all) it.y = Math.round(it.y - top);
    return Math.max(...all.map(it => it.y + it.h));
  }

  const nodes = new Map(BASINS.map(b => {
    const node = el("button", "node", el("span", "top", icon(b.status), el("span", "id", breakable(b.id))), el("span", "name", breakable(b.name)), el("span", "sr", cap(b.status)));
    node.onclick = () => select(b.id, {});
    return [b.id, node];
  }));
  const edgeLayer = svg("svg", { class: "edges", "aria-hidden": "true" });
  const canvas = el("div", "canvas", edgeLayer, ...linked.map(b => nodes.get(b.id)));
  const spare = el("div", "grid", ...unlinked.map(b => nodes.get(b.id)));
  const scroller = el("div", "scroller", canvas);
  if (EDGES.some(e => e.dashed)) {
    const entry = (cls, label) => el("span", "", svg("svg", { viewBox: "0 0 25 2", "aria-hidden": "true" }, svg("line", { class: cls, x1: 0, y1: 1, x2: 25, y2: 1 })), label);
    graph.append(el("div", "key", entry("solid", "Parent"), entry("dashed", "Relation")));
  }
  graph.append(scroller);
  // Fade whichever edge still hides part of a wide graph.
  function fadeEdges() {
    const left = scroller.scrollLeft, rest = scroller.scrollWidth - scroller.clientWidth - left;
    scroller.style.setProperty("--l", left > 4 ? "32px" : "0px");
    scroller.style.setProperty("--r", rest > 4 ? "32px" : "0px");
    scroller.classList.toggle("faded", left > 4 || rest > 4);
  }
  scroller.addEventListener("scroll", fadeEdges, { passive: true });
  if (unlinked.length) graph.append(el("div", "unlinked", el("h2", "", "Unlinked"), spare));

  let drawnWidth = 0;
  function layoutGraph() {
    const width = graph.clientWidth;
    if (!width || width === drawnWidth) return;
    drawnWidth = width;
    const gapX = narrow.matches ? 36 : 56, gapY = 12, minW = narrow.matches ? 132 : 148;
    const deepest = Math.max(1, ...COMPONENTS.map(c => c.layers.length));
    const fitting = Math.max(1, Math.floor((width + gapX) / (minW + gapX)));
    const columns = Math.max(deepest, fitting);
    const nodeW = Math.max(minW, Math.floor((width - (columns - 1) * gapX) / columns));
    const pitch = nodeW + gapX;
    spare.style.gridTemplateColumns = "repeat(" + fitting + ", " + Math.min(nodeW, width) + "px)";
    spare.style.columnGap = gapX + "px";
    for (const b of linked) nodes.get(b.id).style.width = nodeW + "px";
    for (const c of COMPONENTS) for (const it of c.layers.flat()) it.h = it.id ? nodes.get(it.id).offsetHeight : 6;

    // One shelf per family: side by side, two families read as one chain with a missing arrow.
    let top = 0, right = 0;
    edgeLayer.replaceChildren();
    for (const comp of COMPONENTS) {
      const height = placeComponent(comp, gapY);
      if (top) top += 28;
      const x = it => it.at * pitch, y = it => top + it.y + it.h / 2;
      for (const it of comp.layers.flat()) if (it.id) nodes.get(it.id).style.transform = "translate(" + x(it) + "px," + (top + it.y) + "px)";
      for (const { e, chain } of comp.edges) edgeLayer.append(drawEdge(e, chain, x, y, nodeW, gapX));
      top += height;
      right = Math.max(right, comp.layers.length * pitch - gapX);
    }
    canvas.style.width = right + "px";
    canvas.style.height = top + "px";
    fadeEdges();
  }
  function drawEdge(e, chain, x, y, nodeW, gapX) {
    const a = chain[0], b = chain[chain.length - 1];
    let d = "M" + (x(a) + nodeW) + " " + y(a);
    for (let i = 1; i < chain.length; i++) {
      const x1 = x(chain[i - 1]) + nodeW, y1 = y(chain[i - 1]), x2 = x(chain[i]), y2 = y(chain[i]);
      // A curve over a pixel or two of drift reads as a kink.
      if (Math.abs(y2 - y1) < 3) d += " L" + x2 + " " + y2;
      else d += " H" + (x1 + 6) + " C" + (x1 + gapX * 0.6) + " " + y1 + " " + (x2 - gapX * 0.6) + " " + y2 + " " + (x2 - 7) + " " + y2 + " H" + x2;
      if (i < chain.length - 1) d += " H" + (x2 + nodeW);
    }
    const g = svg("g", { class: "edge" + (e.dashed ? " dashed" : ""), "data-a": e.a, "data-b": e.b }, svg("path", { class: "line", d }));
    if (e.head === "end") g.append(svg("path", { d: "M" + (x(b) - 6) + " " + (y(b) - 4) + " L" + (x(b) - 1) + " " + y(b) + " L" + (x(b) - 6) + " " + (y(b) + 4) }));
    if (e.head === "start") { const s = x(a) + nodeW; g.append(svg("path", { d: "M" + (s + 6) + " " + (y(a) - 4) + " L" + (s + 1) + " " + y(a) + " L" + (s + 6) + " " + (y(a) + 4) })); }
    if (e.title) { const t = svg("title", {}); t.textContent = e.title; g.append(svg("path", { class: "hit", d }, t)); }
    return g;
  }
  function paintGraph() {
    // A filter or search decides what stands out; otherwise the selection and its direct links do, within their own family.
    const filtering = state.status || state.q, near = neighbours.get(state.id), family = familyOf.get(state.id);
    for (const b of BASINS) {
      const on = b.id === state.id;
      nodes.get(b.id).classList.toggle("dim", !on && (filtering ? !matches(b) : familyOf.get(b.id) === family && !near.has(b.id)));
    }
    for (const g of [...edgeLayer.children]) {
      const lit = g.dataset.a === state.id || g.dataset.b === state.id;
      g.classList.toggle("lit", lit);
      if (lit) edgeLayer.append(g);
    }
  }

  /* Rendering and selection */
  function render() {
    for (const f of sync) f();
    const lineage = state.view === "lineage";
    panes.dataset.view = state.view;
    list.hidden = lineage;
    graph.hidden = !lineage;
    const inline = narrow.matches && !lineage;
    if (!lineage) renderList();
    for (const set of [rows, nodes]) for (const [id, node] of set) {
      const on = id === state.id && (!inline || state.open);
      node.classList.toggle("selected", on);
      if (on) node.setAttribute("aria-current", "true"); else node.removeAttribute("aria-current");
    }
    for (const [id, row] of rows) if (inline) row.setAttribute("aria-expanded", String(id === state.id && state.open)); else row.removeAttribute("aria-expanded");
    renderDetail();
    const none = !visible().length;
    if (inline) {
      // One column: the detail opens right under its row.
      if (state.open && !none) rows.get(state.id).after(detail); else detail.remove();
    } else if (none && !lineage) detail.remove();
    else slot.replaceChildren(detail);
    slot.hidden = !slot.contains(detail);
    if (lineage) { layoutGraph(); paintGraph(); }
    writeHash();
  }
  const current = () => (state.view === "lineage" ? nodes : rows).get(state.id);
  // Inside an auto-height frame only an observer knows what the reader can actually see.
  let sight = null;
  function centreNode() {
    if (sight) sight.disconnect();
    if (state.view !== "lineage") return;
    const node = nodes.get(state.id);
    sight = new IntersectionObserver(([entry], self) => {
      self.disconnect();
      if (entry.intersectionRatio < 0.99) node.scrollIntoView({ block: "center", inline: "nearest" });
    });
    sight.observe(node);
  }
  function select(id, { toggle, reveal, focus }) {
    const inline = narrow.matches && state.view === "list";
    const anchor = (state.view === "lineage" ? nodes : rows).get(id);
    const before = anchor.isConnected ? anchor.getBoundingClientRect().top : null;
    const close = toggle && inline && state.open && state.id === id;
    state.id = id;
    state.open = !close;
    if (reveal && !matches(byId.get(id))) clearFilters();
    render();
    if (inline && before !== null) window.scrollBy(0, anchor.getBoundingClientRect().top - before);
    if (focus || reveal) current().focus({ preventScroll: true });
    if (focus || reveal) current().scrollIntoView({ block: "nearest", inline: "nearest" });
    else if (narrow.matches && !inline) detail.querySelector("h2").scrollIntoView({ block: "nearest" });
  }
  function neighbourInGraph(key) {
    const here = nodes.get(state.id).getBoundingClientRect();
    const vertical = key === "ArrowUp" || key === "ArrowDown", sign = key === "ArrowDown" || key === "ArrowRight" ? 1 : -1;
    let best = null, cost = Infinity;
    for (const [id, node] of nodes) {
      if (id === state.id) continue;
      const r = node.getBoundingClientRect();
      const dx = r.left - here.left, dy = (r.top + r.bottom - here.top - here.bottom) / 2;
      const along = sign * (vertical ? dy : dx), across = Math.abs(vertical ? dx : dy);
      if (along > 4 && along + across * 3 < cost) { cost = along + across * 3; best = id; }
    }
    return best;
  }
  document.addEventListener("keydown", ev => {
    if (ev.altKey || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.defaultPrevented) return;
    if (ev.target.closest && ev.target.closest("input, textarea, select, [contenteditable]")) return;
    let id = null;
    if (state.view === "lineage" && /^Arrow/.test(ev.key)) id = neighbourInGraph(ev.key);
    else if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
      const shown = visible(), at = shown.findIndex(b => b.id === state.id);
      const fresh = narrow.matches && !state.open;
      const to = shown[fresh ? 0 : at + (ev.key === "ArrowDown" ? 1 : -1)];
      id = to ? to.id : null;
    }
    if (id === null) return;
    ev.preventDefault();
    select(id, { focus: true });
  });

  const fitPane = () => { if (standalone) panes.style.setProperty("--ib-pane", Math.max(240, window.innerHeight - 48) + "px"); };
  window.addEventListener("resize", fitPane);
  narrow.addEventListener("change", render);
  window.addEventListener("hashchange", () => { readHash(); render(); centreNode(); });
  new ResizeObserver(() => { if (state.view === "lineage" && graph.clientWidth !== drawnWidth) { layoutGraph(); paintGraph(); } }).observe(graph);
  fitPane();
  readHash();
  render();
  if (state.open && standalone) {
    if (state.view === "lineage") centreNode();
    else current().scrollIntoView({ block: "nearest", inline: "nearest" });
  }
})();
</script>
</body>
</html>
"""


def _normalized_candidates(basins: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Trim ids and drop links that cannot be drawn, so the viewer script needs no defensive lookups."""
    ids = {b["id"].strip() for b in basins}
    out: list[dict[str, Any]] = []
    for b in basins:
        bid = b["id"].strip()
        out.append({
            "id": bid,
            "name": b["name"].strip(),
            "origin": b["origin"],
            "status": b["status"],
            "thesis": b["thesis"],
            "parents": [p for p in dict.fromkeys(b.get("parents") or []) if p in ids and p != bid],
            "relations": [
                {"type": r["type"], "target": r["target"]}
                for r in b.get("relations") or []
                if r["target"] in ids and r["target"] != bid
            ],
            "evidence": b.get("evidence") or "",
            "rejection_reason": b.get("rejection_reason") or "",
            "notes": b.get("notes") or [],
        })
    return out


def _breakable_html(text: str) -> str:
    """Escape text, offering line breaks inside identifiers too long to fit a narrow column whole."""
    def pieces(word: str) -> list[str]:
        return re.findall(r"[^_\-/.]*[_\-/.]+|[^_\-/.]+", word) if len(word) > 13 else [word]
    return "".join("<wbr>".join(map(html_lib.escape, pieces(w))) for w in re.split(r"(\s+)", text))


def _criteria_html(criteria: list[dict[str, Any]]) -> str:
    if not criteria:
        return ""
    items: list[str] = []
    for c in criteria:
        head = f'<span class="id">{_breakable_html(c["id"])}</span><span class="label">{_breakable_html(c["label"])}</span>'
        detail = (c.get("detail") or "").strip()
        if detail:
            chevron = '<svg class="chevron" viewBox="0 0 10 10" aria-hidden="true"><use href="#s-chevron"/></svg>'
            items.append(f'<details class="criterion"><summary>{head}{chevron}</summary><p>{html_lib.escape(detail)}</p></details>')
        else:
            items.append(f'<div class="criterion plain">{head}</div>')
    # Two columns fit a phone only when no label needs more than two short lines.
    short = len(items) > 1 and all(
        len(c["id"]) <= 4 and len(c["label"]) <= 28 and max(map(len, c["label"].split()), default=0) <= 14 for c in criteria
    )
    # Cap the row so one or two criteria do not drift across a wide page.
    return f'<section class="criteria{" short" if short else ""}" style="max-width:{len(items) * 420}px" aria-label="Criteria">{"".join(items)}</section>'


def render_html(data: dict[str, Any]) -> str:
    """Self-contained viewer: a status-grouped list or a lineage graph beside the selected candidate."""
    candidates = _normalized_candidates(data.get("basins") or [])
    if candidates:
        body = (
            '<div id="toolbar" class="toolbar"></div>'
            '<div id="panes" class="panes" data-view="list">'
            '<nav id="list" class="list" aria-label="Candidates"></nav>'
            '<div id="graph" class="graph" hidden></div>'
            '<div id="slot" class="slot"></div></div>'
        )
    else:
        body = (
            '<section class="empty"><h2>No candidates yet</h2>'
            "<p>Add one with <code>basin.py add</code> to see its thesis, evidence and lineage here.</p></section>"
        )
    # Keep data from closing the script element or opening an HTML comment inside it.
    payload = json.dumps(candidates, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "\\u003c!--")
    parts = {
        "TITLE": html_lib.escape(data["title"]),
        "HEADING": _breakable_html(data["title"]),
        "OBJECTIVE": html_lib.escape(data["objective"]["statement"]),
        "CRITERIA": _criteria_html(data["objective"].get("criteria") or []),
        "BODY": body,
        "PAYLOAD": payload,
        # Mixing with the foreground keeps each status readable on light and dark surfaces alike.
        "STATUS_VARS": "\n".join(f"  --ib-{s}: color-mix(in oklab, {c} 72%, var(--ib-fg));" for s, c in STATUS_COLORS.items()),
        "STATUS_RULES": "\n".join(f".is-{s} {{ color: var(--ib-{s}); }}" for s in STATUS_COLORS),
    }
    # One pass, so placeholder-like text inside basin data is never expanded.
    return re.sub(r"@@([A-Z_]+)@@", lambda m: parts[m.group(1)], _HTML_TEMPLATE)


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
