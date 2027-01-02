# 2027 Skill Evals

Trigger and behavioral cases for [2027/SKILL.md](../../2027/SKILL.md). The prompts cover unrelated topics on purpose. If a change to the skill helps one topic and hurts another, it has overfitted.

## How to run

- **Triggers (`triggers.json`):** use a fresh session with all repository skills installed, on each host. Codex hides descriptions by default, so there the model sees only the name `2027`. Loading the skill on a date or filename is fine if it then stops.
- **Behavior (`scenarios.json`):** compare no skill with the skill on the same prompt, model and tools. Answers depend on the day of the run, so record the date and grade claims against live sources.

Keep automatic loading on. Claude Code only expands a slash command at the start of a message, so a trailing `/2027` works because the model loads the skill itself. `disable-model-invocation` would break it.

## Runs on 2027-01-02

One run per prompt, so these are spot checks and not rates.

Final text, Claude Code with Opus 5.6:

| Case | Result |
|---|---|
| pos-01, build | Loaded. Opened two competitors, design trend pages and browser support data, then built and tested the app. |
| pos-02, released-only | Loaded. Four papers and one dataset from 2027, older work offered but not listed. |
| pos-03, natural wording | Loaded without a slash. |
| pos-04, best-choice | Loaded. Recommended a 2025 product and said so. |
| no-year-dependence | No searches, no mention of 2027. |
| neg-01 | Did not load. |

An earlier wording, before the last three edits:

| Case | Result |
|---|---|
| released-only | Failed. Found nothing from 2027 and listed 2026 papers instead. Fixed in the final text. |
| bare-follow-up | Replaced two picks from memory that newer models had overtaken. |
| neg-02 | Did not load in Claude Code or Codex. |
| Trailing `/2027` | Loaded in Claude Code, Codex and Antigravity. |

Not run yet: every case not named above, including no web access, scheduled rules and items overtaken within 2027.
