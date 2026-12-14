---
name: idea-basins
description: Maintain a single living research decision map (basin.json -> Markdown + interactive HTML/SVG viewer) with a locked objective, stable candidate IDs, human ideas, lineage, evidence, and rejection reasons. Use when exploring competing research or architecture directions so dead ends stay pruned and trade-offs stay visible.
---

# Idea Basins

Maintain **one living basin map** per research decision (`basin.json` as canonical source of truth, rendered to Markdown + interactive HTML/SVG). Unlike ephemeral `illustrate` diagrams, an idea basin is **persistent research state** that tracks what was tried, what was killed and why, and how candidates relate.

## Core Rules

1. **Lock the objective first.** Never add candidates before writing `objective.statement` and concrete evaluation `criteria`. Without a locked objective, exploration drifts and never converges.
2. **Always include the human's ideas.** Tag every candidate's `--origin` (`human`, `agent`, or `hybrid`) and never silently drop or overwrite human-proposed directions.
3. **Preserve lineage and rejection reasons.** Record `--parent` / `--relation` links (e.g., `extends`, `supersedes`, `conflicts`, `depends_on`) and require a concrete `--rejection-reason` whenever marking a candidate `killed` — so future sessions never re-open dead ends.
4. **Update in place.** Maintain one map per decision; only spin off a separate basin file when the user explicitly branches a sub-question.
5. **Validate before rendering.** `basin.py render` validates the canonical JSON first (no dangling parent/relation IDs, no killed candidates without reasons) and preserves the last good HTML/Markdown output if validation fails.

## CLI (`<SKILL_DIR>/scripts/basin.py`)

Resolve `<SKILL_DIR>` from the loaded `SKILL.md` path. Zero-dependency Python 3 stdlib CLI (JSON on non-TTY `stdout`, exit `0` ok / `2` validation / `3` not-found-or-conflict; run `--help` for full flags):

- `init <basin.json> --title T --objective O [--criterion "C1:Label:Detail"...]` — initialize a new basin map.
- `add <basin.json> --id B01 --name N --origin human|agent|hybrid --status active|testing|explored|killed|converged --thesis T [--parent ID]... [--relation "TYPE:ID"]... [--evidence E] [--rejection-reason R]`
- `update <basin.json> --id B01 [--status ...] [--evidence ...] [--rejection-reason ...] [--note N]`
- `validate <basin.json>` — verify objective, unique IDs, zero dangling links, and rejection reasons on all `killed` candidates.
- `render <basin.json> [--md basin.md] [--html basin.html]` — validate and generate both a Mermaid-backed Markdown log and a self-contained light/dark interactive HTML/SVG viewer.
