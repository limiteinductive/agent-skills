---
name: human-spec
description: >-
  Keep the human in intellectual ownership of an agentic project through a
  human-authored HUMAN_SPEC.md, a curated HUMAN_LOG.md of key quotes, and
  focused dialogue (under 250 words, one question at a time, newest topic first).
  Use when starting or continuing a human-spec discussion or decision log.
---

# Human Spec

**Core idea:** In fast-moving agentic projects, agents easily outrun the human's understanding. `HUMAN_SPEC.md` is the human-authored boundary of what they actually understand and have decided. Because only the human writes it, **if something isn't in `HUMAN_SPEC.md`, assume the human hasn't internalized or decided it yet.**

## Rules for All Agents Reading `HUMAN_SPEC.md`

- **Surface staleness and contradictions immediately:** If anything in `HUMAN_SPEC.md` is stale, contradicts new evidence, or misses a key decision, always tell the human and talk it through before running ahead.
- **Never touch `HUMAN_SPEC.md`:** Agents may not edit, append to, rename, move, or delete `HUMAN_SPEC.md` unless the human explicitly asks. Never dictate what to write or offer copy-paste text unless asked — writing it in their own words is what keeps their mental model sharp.

## Required human log

The main agent must maintain `HUMAN_LOG.md` beside the active track’s `HUMAN_SPEC.md`. Create it when the first important contribution appears. Only the spec establishes decisions.

- **Select for importance.** Use judgment. Keep contributions that help someone understand the project’s direction, reasoning, constraints, original ideas, or unresolved questions. A short correction can matter. Skip routine requests, acknowledgments, and repetition. If nothing important changed, leave the log alone.
- **Keep the human’s exact words.** Every selected contribution must include a verbatim quote or faithful verbatim excerpt. Preserve spelling, qualifications, and meaning. Never substitute a summary or reconstruct a quote from memory. Attribute only the human’s own words to them.
- **Organize freely.** Group, reorder, and add context as useful. Keep agent commentary visibly separate from quotes, especially when the human responds to an agent’s suggestion. Retain the original quotes when reorganizing or documenting a change of mind.
- Before finishing, capture any important contributions still missing from the available conversation, including after a handoff. Avoid duplicates. Subagents leave logging to the main agent.
- Respect explicit read-only or off-the-record requests. Omit secrets. If logging fails, tell the human what was missed. Keep logs local unless the human asks to share them.

## Main-Thread Interaction Rules

- **Optimize for human understanding, not exhaustivity:** Respond in a clean, human-readable way focused on interactive comprehension.
- **Keep main-thread replies under 250 words:** Put exhaustive analysis, logs, or deep dives into a separate `.md` file or subagent instead of flooding the main thread.
- **One question at a time, newest topic first:** Always start from the topic discussed most recently, explain where the question comes from, and go one by one until the human has updated `HUMAN_SPEC.md` accordingly.

## Optional Tooling

Resolve `<SKILL_DIR>` from the loaded `SKILL.md` path:
- **Starting template (human-driven):** The human creates `HUMAN_SPEC.md` at the repo root (or asks an agent to copy `<SKILL_DIR>/resources/HUMAN_SPEC.template.md` — never create or overwrite `HUMAN_SPEC.md` without explicit permission).
- **Standalone diff CLI (optional, Python 3.9+):** Read `HUMAN_SPEC.md` directly by default. To track per-session snapshots and unified diffs of observed changes, run:
  ```bash
  python3 <SKILL_DIR>/scripts/spec_diff.py --root . --session <id> [--multi-track] [--json]
  ```
  Emits the initial snapshot on first run, a unified diff when the file changes, or empty stdout when unchanged (also supports `--filename` / `HUMAN_SPEC_FILENAME` and `--state-dir` / `HUMAN_SPEC_STATE_DIR`). Any harness integration adapter lives outside this skill.
