# Extrapolate Skill Evals

Trigger and behavioral evaluation fixtures for [extrapolate/SKILL.md](../../extrapolate/SKILL.md).

## 1. Trigger Accuracy (`triggers.json`)

Test natural prompts and hard near-misses in fresh sessions with all repository skills installed.

- Run across three host conditions and record actual host, model, version, and description visibility: (a) descriptions visible, (b) Codex CLI default (`omit_skill_descriptions = true`), and (c) explicit `$extrapolate` control.
- On Codex default (`omit_skill_descriptions = true`), score initial activation and first-line bailout separately: verify that even if `extrapolate` loads on a numeric-projection, named-file-only edit, unseeded audit, or `learn` prompt, the agent exits immediately instead of running a sweep.
- Report false-negative rate on `should_trigger: true` and false-positive rate on `should_trigger: false` separately. Repeat disputed prompts across multiple runs and report counts.

## 2. Behavioral Evaluation (`scenarios.json`)

Compare **no skill** against **extrapolate** on identical inputs and budgets in fresh isolated sessions. Claims that any instruction improves frontier model behavior are hypotheses until measured here.

- **On-disk discovery fixtures (`fixture/`, `fixture-local/`):** Keep answer keys in `scenarios.json`, outside the fixtures. Score separately: renamed siblings found, mixed-verdict `(site, move)` splits handled accurately, decoys wrongly promoted to *Do now*, unsupported claims, and unauthorized file edits.
- **Paired-variant verdict check (`paired-offline-writer`):** Flip only whether the offline writer emits a replay event before the deadline. The *trigger shift* verdict should flip while *share work* stays valid in both variants.
- **Cold reconstruction check:** Hand a fresh reader only the cited `file:line` excerpts and the report's top recommendation and exclusion (without expected answers) and check whether the citations actually support the verdict.
- **Ablation hygiene:** If no-skill matches a specific instruction across relevant trials, treat that as a cue for targeted ablation rather than automatic deletion of rare-failure or untrusted-data guardrails (see [ax/SKILL.md](../../ax/SKILL.md)).
