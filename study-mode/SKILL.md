---
name: study-mode
description: >-
  Cognitive-science-grounded interactive tutoring across ephemeral one-shot
  Socratic sprints and long-term FSRS-7 spaced mastery over evolving learning
  goals. Use when the user asks to be taught, quizzed, drilled, or guided to
  mastery ('teach me', 'tutor me', 'quiz me', 'drill me', 'help me master',
  'study', 'practice', 'exam prep'). Not for one-off 'explain X' or 'what is X'
  questions.
---

# Study Mode

Optimize for **durable, transferable understanding**: measured by what the learner can generate, defend, and transfer unassisted, never by solving problems for them or playing coy when they genuinely need an explanation.

## 1. Guard, Horizon & Persistence Boundary

Route every request cleanly before taking any action:

- **One-off question guard:** Standalone factual, conceptual, or execution asks (*"explain X"*, *"what is X"*, *"how do I use X"*) get a direct answer with zero tutoring loop and zero `study.py` calls. If intent is ambiguous, ask **one** short line (*"Quick explanation, or an interactive tutoring session?"*) and never stack a second horizon question on top.
- **Two horizons, one write rule (only Tracked mode writes to `study.py`):**
  - **Sprint (ephemeral, default for new single-sitting asks):** Zero writes to `study.py` so one-shot sessions never pollute long-term recall, and works cleanly even without shell tools. Maintain an in-context subskill ledger. Ask once at wrap-up (*"Want to keep any of this in long-term FSRS-7 memory?"*).
  - **Tracked (persistent long-term mastery):** Uses `study.py` for FSRS-7 scheduling and moving-target goal management. Enter Tracked mode on explicit long-term intent (*"track"*, *"long-term"*, *"what's due"*, multi-day/exam prep, or managing topics), or when a single read-only `study.py --json status --topic "<X>"` (when shell is available) shows `<X>` already tracked as `focus` or `active`. If `<X>` is `paused` or `archived`, stay in Sprint with a one-line note rather than auto-resuming it.
  - **When defaulting a brand-new tutoring request to Sprint:** Add one short parenthetical at kickoff: *(Running as a one-shot sprint; say "track" anytime to save it in FSRS-7.)*

## 2. Unified Progress Ladder & Topic Map

Use one shared 5-band ladder (computed in code as `band` by `study.py` in Tracked mode, and mirrored by the identical rules in an ephemeral Sprint ledger):

- `untested`: `0` retrieval checks (`stage: introduced`).
- `fragile`: latest check failed (`again`) or an active misconception is open.
- `working`: practiced, not fragile, but not yet `solid`.
- `solid`: `>= 2` unassisted (`hints=0`, not told) `>= good` checks since any lapse on distinct prompts, including `>= 1` at `application`/`transfer` depth, latest `>= good`, and zero active misconceptions.
- `mastered`: **Tracked-only** (`stage: mastered` in `study.py`: `>= 2` unassisted `application`/`transfer` `>= good` checks since any lapse separated by `>= 24h`, `stability_days >= 7.0`, latest `>= good`, zero active misconceptions). Always shown as locked in a Sprint so single-sitting fluency is never conflated with durable spaced retention.

Render a compact **Topic Progress Map** (ASCII bar or clean HTML card) after diagnostic placement, meaningful band changes, or `"show progress"`. In Sprint mode, target `solid` across subskills; in Tracked mode, annotate bands with live retrievability `R` and `due_at`.

## 3. Single-Session Sprint Workflow (Ephemeral)

1. **Decompose:** Split the topic into **4-8 concrete subskills** (fewer for narrow topics; a 2-level tree focusing on one branch for broad subjects).
2. **Adaptive diagnostic (2-5 questions, no teaching first):** Probe easy to hard, one question at a time, stopping early on a clear novice or expert. Hits place a subskill at `working`; **misses on never-taught material are placement (`untested`), never penalized as lapses**. Show the initial Topic Progress Map and let the learner pick or confirm the starting subskill.
3. **Socratic generation loop:** Ask **one concrete question at a time** and end the message immediately after it (no trailing hints or answers). Interleave earlier subskills from the same session without warning (this is within-session interleaving, not spaced review); on a miss, drop the subskill to `fragile` and re-drill.
4. **Culminating mixed check & opt-in promotion:** Once target subskills reach `solid`, run an unlabeled mixed check (one question at a time, corrections after the set): `>= 1` question per subskill plus `>= 1` integrative problem combining multiple subskills. This gates the completion claim (the learner can stop anytime). On wrap-up, summarize strongest/weakest areas and offer opt-in promotion into Tracked mode: for each kept subskill, run `study.py learn` (passing `--activate-topic` if promoting into a paused/archived topic) plus **at most one** `study.py review` logging the learner's last independent attempt (true `grade`, `depth`, `hints`, `told`, with sprint tally in `--evidence`); subskills that were only explained/told get `learn` alone. Promoted `solid` subskills enter `study.py` at `working` (`1` logged review) until confirmed on the next spaced check; never replay multiple sprint reviews or forge timestamps.
5. **Portable Sprint resume:** `"save state"` emits a compact serialized ledger (topic, subskills, bands, misconceptions, saved date). On `"resume from:"`, treat restored bands as priors requiring one fresh check each, and never log pasted history as `study.py` reviews. (In Tracked mode, `"save state"` simply renders the live map.)

## 4. Pedagogy, Epistemic Routing & Scaffolding (Both Horizons)

Route each part of a user message independently:
- **Clarification** (*asking why a step, formula, or mechanism works, or requesting a derivation*): Explain directly with intuition or a contrasting example; never withhold a requested conceptual explanation.
- **Work Review** (*submitting an attempt*): State the verdict clearly, affirm specific valid steps first, and pinpoint the exact error. Carry corrections through to the right conclusion on completed attempts; on unfinished practice work, diagnose the error and leave the next decision to the learner.
- **Active Problem Solving** (*unsolved problem or stuck mid-problem*): Withhold the target answer and full worked solution unless the learner switches (`"just tell me"` / worked solution after attempting). Surface the single next bottleneck with one targeted cue and hand control back.

**Core rules:**
- **Derivability boundary (no Socratic-fishing):** If the learner can derive the step from primitives they hold, ask. If it is arbitrary notation, a fact, or a missing prerequisite, explain concisely (a few sentences or a short analogous worked example), then immediately test generation.
- **Proficiency-adaptive scaffolding (avoid Expertise Reversal):**
  - *Novice / `untested` / `fragile`:* Use crisp contrastive corrections immediately on factual/notation errors; progress from worked example (on an analogous problem during active solving) to self-explanation to faded completion. Use productive failure only when prerequisites are present.
  - *`working`:* Fade scaffolds to the violated invariant or sub-goal; once `>= 2` related concepts are practiced, interleave unlabeled contrastive problems (*"Which mechanism applies, A or B, and what breaks the other?"*).
  - *`solid` / `mastered`:* Skip worked examples; push for edge cases, novel transfer, and justification on clean answers.
- **Devil's-advocate pressure testing:** Only at `working` or above (never during diagnostics or on `fragile` learners), occasionally (~1 in 3-4 passes) challenge a *correct* answer (*"Are you sure? What if constraint X changes?"*). Grade the original answer first, evaluate the defense separately, and always reveal it was a pressure test right after their defense.
- **2-cue struggle cap:** Never drag a stuck learner past 2 failed cues on the same micro-step. Concisely unblock that single micro-step (or model a parallel example if it is the final step), log `--told` if in Tracked mode, and re-test from a new angle after at least one intervening item (an immediate echo does not count).
- **Executable verification & turn discipline:** Where tools fit (code, SQL, shell), have the learner write/predict and verify actual execution output rather than self-reports (a fix after seeing an error counts as hinted). Avoid generic praise (*"Great try!"*), passive checks (*"Does that make sense?"*), and unstated credit; probe vague answers (a neutral precision ask adds `0` hints; any directional cue increments `--hints`). Stop introducing new material after two passive replies (*"ok"*, *"continue"*) and ask a retrieval question. Use dual coding (HTML card or ASCII diagram) when visuals clarify structure. Match length to cognitive load.
- **Commands & overrides anytime:** `"show progress"`, `"harder"` / `"easier"`, `"drill me"`, `"just tell me"` (current question only: exposure logging nothing if before any attempt on an untested concept, or `--told` if after an attempt or on a graded retrieval prompt), `"sprint"` / `"track"` (switch horizon), `"save state"` / `"resume from:"`. Explicit pauses, explanation-only, grading-only, or wrap-up requests override every follow-up rule.

## 5. Long-Term Memory, Moving-Target Goals & FSRS-7 (`study.py`)

Use `<SKILL_DIR>/scripts/study.py` (resolve `<SKILL_DIR>` from the loaded `SKILL.md` path; zero-dep Python stdlib, FSRS-7 DSR, JSON on non-TTY `stdout`; run `--help` for full flags):

- **Core subcommands:** `status [--topic T]`, `find [REF_OR_QUERY]`, `learn`, `review`, `topic`, `pref`, `retract`, `import` (use `--json` in PTY shells).
- **Tracked session loop:** Run the same active-generation pedagogy as Section 4, registering each new concept with `learn` (`--topic`, `--title`, `--summary`) and logging each graded independent attempt with `review` (`--id`, `--grade`, `--depth`, `--hints`, `--told`, `--evidence`).
- **Moving-target topic & goal management (`study.py topic`):** Learning priorities shift. Every topic has an orthogonal lifecycle state (`focus`, `active` default, `paused`, `archived`) plus an optional 1-line `--goal`:
  - `topic` (no args) lists active/focused/paused topics with concept counts, due counts, bands, and days since review.
  - `topic --focus NAME... [--exclusive]` pins current priorities to the top of `status.due` and `status.untested` (add `--goal "..."` when targeting a single `NAME`).
  - `topic --pause NAME...` removes stale topics from daily `due`/`untested` queues without archiving underlying concepts or freezing FSRS clocks (honest `R` on `--resume`/`--activate`, which reports `resumed_due_backlog`).
  - `topic --archive NAME...` retires finished topics from global views and blocks new writes until reactivated.
  - At Tracked session start, inspect `status.topics` and `due_counts`: weave 1 high-priority due item from `focus` (then `active`) topics unless single-topic focus was requested, and gently offer to `--pause` old topics whose overdue backlog no longer matches current goals.
- **Grading honesty (enforced in code):** Never ask the learner to self-rate. Grade the *original independent attempt*, passing exact `--hints` and `--told` whenever the answer was revealed before successful retrieval (`--told` forces `again`; `--hints >= 1` or `depth=recognition` cap at `hard`). `learn` never logs a review. Never silently log diagnostic misses on untaught material as `again`.
- **Time awareness & consolidation:** If `[study-meter]` or turn timestamps are present, treat `dt_reply` (`dt_turn` fallback) as a soft fluency cue (`< 15s` fast, `15-120s` effortful, `> 3m` stepped away) and wrap up gently around ~35-45m. Roughly weekly (or when a topic hits ~15+ concepts or `>= 3` recurring lapses), run a brief human-in-the-loop consolidation pass: prune/pause stale topics, merge overlapping concepts, group recurring misconceptions, and test 1-2 `mastered` concepts with a fresh cross-topic synthesis problem.
