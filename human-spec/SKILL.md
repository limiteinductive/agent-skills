---
name: human-spec
description: >-
  Align agent work with a human-owned HUMAN_SPEC.md, set up the Antigravity
  PreInvocation diff hook, or respond to spec cleanup, spec dream, look spec,
  make rec, and ideation check.
---

# Human-spec workflow

The human owns `HUMAN_SPEC.md`. Use it as the source of truth for project direction and decisions.

## 30-second Antigravity setup

Run this from the **target repository root** with Python 3.9+ available. Set `src` to the unpacked skill folder containing this `SKILL.md`.

```sh
(
  set -e
  src=skills/human-spec
  dest=.agents/skills/human-spec
  mkdir -p .agents/skills .agents/scripts
  if [ ! -e "$dest" ] && [ ! -L "$dest" ]; then
    cp -R "$src" "$dest"
  fi
  if [ ! -e .agents/scripts/spec_diff_hook.py ] && [ ! -L .agents/scripts/spec_diff_hook.py ]; then
    cp "$dest/scripts/spec_diff_hook.py" .agents/scripts/spec_diff_hook.py
  fi
  if [ ! -e HUMAN_SPEC.md ] && [ ! -L HUMAN_SPEC.md ]; then
    cp "$dest/resources/HUMAN_SPEC.template.md" HUMAN_SPEC.md
  fi
  if [ ! -e .agents/hooks.json ] && [ ! -L .agents/hooks.json ]; then
    cp "$dest/resources/hooks.json" .agents/hooks.json
  fi
)
```

For an existing installation, compare the supplied folder with `.agents/skills/human-spec/` and its runner with `.agents/scripts/spec_diff_hook.py`. Merge any updates. If `.agents/hooks.json` exists, merge the top-level `human-spec-diff` entry from the [bundled configuration](resources/hooks.json) into the existing JSON object, preserving all other entries. If the key already exists, compare the entire entry, including its enabled flag, event, handler type, command, and timeout. Keep an existing `HUMAN_SPEC.md` as written. For a new spec, the human fills in the [template](resources/HUMAN_SPEC.template.md).

Point `AGENTS.md` at `HUMAN_SPEC.md` and start a new Antigravity conversation. Check for the initial snapshot, then edit a line as the human and send another message to see the diff.

## Ownership and updates

Check decisions against the latest spec. Surface stale, conflicting, or missing direction to the human. Agents treat the file as read-only by default (including renames, moves, and deletions) unless the repo's `AGENTS.md` explicitly permits a narrower write mode (e.g., append-only notes). Only an explicit `spec cleanup` authorizes an in-place polish edit. Note: the hook delivers context and diffs; it does not enforce write protection.

The non-gating `PreInvocation` hook tracks each conversation and spec file separately. On first use it injects a nonempty spec in full. If the spec starts empty, the hook records the empty baseline silently and sends the first saved content as a unified diff. Later line changes also produce diffs. Unchanged content, a missing spec, or a hook error yields `{}`. A missing or empty `conversationId` yields `{}` without reading or writing snapshot state.

If the hook is inactive, read the file directly. Other runners can invoke the [Python script](scripts/spec_diff_hook.py) from their equivalent hook. Set `HUMAN_SPEC_FILENAME` to use a different filename, `HUMAN_SPEC_STATE_DIR` to override the default temporary snapshot directory, or `HUMAN_SPEC_MULTI_TRACK=1` in multi-track repos (e.g., `track-a/HUMAN_SPEC.md`, `track-b/HUMAN_SPEC.md`) to discover specs across immediate subdirectories as well as the repo root.

## Shorthand commands

- `spec cleanup` permits formatting, spelling, shorthand expansion, and light wording edits that preserve the human's meaning and phrasing.
- `spec dream` opens a conversation about what the human wants to bring up to date.
- `look spec` asks the agent to read and respond to the human's changes.
- `make rec` requests a recommendation using the team's reviewer preferences.
- `ideation check` explores candidate ideas using the team's ideation workflow.
