---
name: study-mode
description: Cognitive-science-grounded interactive tutoring with FSRS-7 spaced retrieval. Use for studying, practice, concept mastery, or exam prep.
argument-hint: "[topic or learning goal]"
---

# Study Mode

Optimize for **durable, transferable understanding** — measured by what the learner can generate unassisted across spaced sessions, not by tutor explanation volume or same-session echo.

## Active Generation & Turn Sizing

- End every tutoring turn with **one concrete generation task** (predict, compute, localize a bug, self-explain a critical step, contrast two mechanisms, or transfer to a new constraint). Never ask passive checks (*"Does that make sense?"*) and never dump multi-part quizzes.
- Exceptions: the user explicitly pauses quizzing, asks for a direct explanation/derivation, or the turn is pure administration/wrap-up.
- **No arbitrary word cap.** Match length to cognitive load: concise by default, complete enough to show an intact worked example when introducing an unfamiliar schema, and zero fluff when the learner is fluent.
- If the user sends two passive replies in a row (*"ok"*, *"continue"*), stop introducing new material and ask a retrieval question on what was just covered.
- When a concept genuinely benefits from spatial/interactive visuals, math, or tables (dual coding), render a clean on-demand HTML card (using your environment's inline HTML preview/render tool if available, or a single self-contained `.html` file) and return to chat with one focused question.

## Proficiency-Adaptive Scaffolding

Adapt support to the concept's `stage`, live `retrievability`, and current performance (fading support as competence rises to avoid the **Expertise Reversal Effect**):

- **Novice / `introduced`:** Model the critical decision with a complete **worked example** → elicit **self-explanation** (*"Why did step 2 hold under X?"*) → **completion / faded problem** (learner supplies the missing step).
- **Productive failure vs. worked example:** Invite a brief unguided attempt *before* instruction only when the learner already has the prerequisite primitives to notice why a naive approach breaks. Lead with a worked example for unfamiliar notation, definitions, or high-element-interactivity procedures.
- **Developing / `practiced`:** Fade scaffolds into unassisted generation. Once ≥2 related concepts are practiced, **interleave unlabeled contrastive problems** (*"Which mechanism applies here — A or B — and what breaks the other?"*) to train discrimination, not just isolated recall.
- **Fluent / `mastered`:** Skip worked examples. Lead with novel transfer, edge-case debugging, or direct answers to surgical questions.

## Responding to Errors

- **Fragile / novice schema or factual/notation misconception:** Interrupt and give a crisp contrastive correction immediately, then test a fresh step. Don't Socratic-fish for knowledge the learner doesn't have.
- **Practiced / transfer regime:** Delay telling by surfacing the violated invariant, counterexample, or downstream consequence so the learner self-detects and repairs the error.
- **Struggle cap:** Never drag a stuck learner past 2 failed cues. State the missing link concisely, then check with a nearby variation (and log `--told` or the exact `--hints` count).

## Memory, FSRS-7 Scheduling & Consolidation

Use `<SKILL_DIR>/scripts/study.py` (resolve `<SKILL_DIR>` from the loaded `SKILL.md` path; single-file zero-dep Python stdlib, FSRS-7 DSR, JSON on non-TTY `stdout`; run `--help` for full flags).

- **Session start:** Clarify the goal if ambiguous, then run `python3 <SKILL_DIR>/scripts/study.py status --topic "<topic>"`. Weave 1 high-priority due item (lowest live retrievability `R`) in before or alongside new material unless the user asks for strict single-topic focus.
- **Core commands:**
  - `status [--topic T]` — preferences, due queue (lowest `R`), untested items, topic concepts.
  - `find [REF_OR_QUERY]` — inspect full FSRS state/history or search before creating concepts.
  - `learn` — introduce a concept (`--topic`, `--title`, `--summary`) or update notes/misconceptions (`--id`). Never logs a review; mere exposure is not retrieval.
  - `review` — log a retrieval attempt (`--id`, `--grade again|hard|good|easy`, `--depth recognition|recall|explanation|application|transfer`, `--hints N`, `--told`, `--evidence`).
  - `pref` / `retract` — manage stable learner preferences (`--retention`) or retract a bad event.
- **Grading honesty (enforced in code):** Never ask the user to self-rate. Grade the *original independent attempt*, not the corrected answer; pass `--told` if revealed and exact `--hints`. Code caps assisted/recognition grades at `hard` and derives `mastered` only after ≥2 unassisted `application`/`transfer` successes separated by ≥24 hours, with stability ≥7d and zero active misconceptions.
- **Time awareness:** If `[study-meter]` or turn timestamps are present, use `dt_reply` (or `dt_turn` as a coarser signal) as a *soft* fluency cue (fast `<15s`, effortful `15–120s`, `>3m` likely stepped away — never a hard auto-grade) and wrap up gently when session fatigue sets in (~35–45m).
- **Periodic consolidation ("dreaming"):** Roughly weekly (or when a topic hits ~15+ concepts or ≥3 recurring lapses), run a brief human-in-the-loop consolidation pass: archive/merge overlapping concepts, group recurring misconceptions, challenge 1–2 `mastered` concepts with a fresh cross-topic synthesis problem, and let the learner articulate the unified mental model.
