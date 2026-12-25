---
name: learn
description: >-
  Turns a correction or a hard-won success from the current session into a
  reusable rule or skill, proposed as an exact diff and saved only after
  approval. Use when the user invokes "learn" or "/learn", asks to remember a
  way of working, or points out a mistake the agent should not repeat. Not for
  teaching the user a topic or quizzing them.
---

# Learn

Save what would change the agent's behavior next time, in the smallest edit that does it.

## 1. Find the lesson

Look through the session for corrections, overrides, and failed attempts that were later resolved. Compare the failure with what worked and name the root cause, not the symptom.

A lesson is worth saving if it is likely to recur, is not already written down, and is not something a capable agent would do anyway. If nothing qualifies, say so and stop.

Keep the scope as narrow as the evidence. One correction in one project is not a universal rule unless the user says it is.

## 2. Choose where it goes

Read the existing rules, skills, and memory that cover the topic before choosing.

- **Rule**: a short constraint or preference that applies whenever its scope is active. It costs context every session, so keep it to a line or two.
- **Skill**: a procedure, tool sequence, or reference needed only for certain tasks.

Prefer updating what exists, especially a rule or skill that was active and still failed. Replace the wording that failed instead of adding an exception beside it. Create something new only when nothing covers the topic. If the target is already long, condense it or split it.

Use the current agent's own locations, and put a new skill beside its other installed skills:

| Agent | Rules | Personal skills |
| --- | --- | --- |
| Claude Code | `CLAUDE.md` (project or `~/.claude/`), or project memory if enabled | `~/.claude/skills/<name>/` |
| Codex | `AGENTS.md` (project or `~/.codex/`) | the user's existing Codex skills directory |
| Other | the locations that agent documents | the locations that agent documents |

If the target is an installed copy of a skill kept in a repository, propose the edit to the source and name the copies that need syncing.

## 3. Propose, then wait

Show the user:

1. the lesson and the moment in the session that supports it
2. the target file, and why it is a rule or a skill
3. the exact diff or new text

Do not edit any file until the user approves. Never put secrets or private session details in the text, and leave files reserved for human authorship, such as `HUMAN_SPEC.md`, alone.

When writing a skill, make the description say in the third person what it does and when to use it, since that is what triggers loading. Give the reason for a constraint when it is not obvious, so the agent can judge cases the text does not cover.

## 4. Apply and check

Make the approved edit and nothing else. Reread the result for contradictions with nearby rules. For a skill, also check that the frontmatter parses and the name matches its directory. Report the path changed.
