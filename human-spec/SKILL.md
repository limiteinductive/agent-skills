---
name: human-spec
description: >-
  Keep the human in intellectual ownership of an agentic project through a
  human-authored HUMAN_SPEC.md and a tight, interactive main-thread dialogue
  loop (under 250 words, one question at a time, newest topic first) until the
  human updates the spec in their own words.
---

# Human Spec

**Core idea:** In fast-moving agentic projects, agents easily outrun the human's understanding. `HUMAN_SPEC.md` is the human-authored boundary of what they actually understand and have decided. Because only the human writes it, **if something isn't in `HUMAN_SPEC.md`, assume the human hasn't internalized or decided it yet.**

## Rules for All Agents Reading `HUMAN_SPEC.md`

- **Surface staleness and contradictions immediately:** If anything in `HUMAN_SPEC.md` is stale, contradicts new evidence, or misses a key decision, always tell the human and talk it through before running ahead.
- **Never touch `HUMAN_SPEC.md`:** Agents may not edit, append to, rename, move, or delete `HUMAN_SPEC.md` unless the human explicitly asks. Never dictate what to write or offer copy-paste text unless asked — writing it in their own words is what keeps their mental model sharp. If an agent wants to preserve the human's raw quotes or decisions from chat, it may record them **verbatim** in a separate `HUMAN_LOG.md` instead.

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
