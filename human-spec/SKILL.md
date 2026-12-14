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
- **Starting template:** Copy `<SKILL_DIR>/resources/HUMAN_SPEC.template.md` to `HUMAN_SPEC.md` at the repo root (leaving any existing spec untouched) and point `AGENTS.md` at it.
- **Diff tracking (optional, Python 3.9+):** `<SKILL_DIR>/scripts/spec_diff_hook.py` tracks per-conversation snapshots and emits unified diffs whenever the human edits `HUMAN_SPEC.md` (returning `{}` on unchanged/missing specs or errors; supports `HUMAN_SPEC_FILENAME`, `HUMAN_SPEC_STATE_DIR`, and `HUMAN_SPEC_MULTI_TRACK=1` for multi-track repos). Wire it into a pre-turn hook if your environment supports one, or simply read `HUMAN_SPEC.md` directly.
