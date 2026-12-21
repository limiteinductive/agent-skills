---
name: blog-post
description: >-
  Plan, write, edit or critique a personal technical blog post, ML research
  essay, notebook or interactive explainer from raw notes, a transcript, a
  paper or a draft. Preserve the author's voice, test the argument against
  primary evidence and check the reader's first pass. Use when asked for a
  blog post or an editorial pass on technical writing for the web.
---

# Blog Post

Write for one curious, technically capable person. Leave them with something they can notice, test, decide or argue with. A good research note can end with a better question.

## Scope

- Respect the requested mode. For exploration, surface the strongest material and the unresolved choice. For a critique, show where you lost the thread. For a line edit, leave good lines alone. Write a full piece only when asked. No publishing, outreach, distribution copy or changes to source notes unless requested.
- Read the local author instructions and relevant human-authored spec first. If the evidence or the latest conversation pulls against a stated thesis, surface the precise discrepancy. Keep the author's intellectual decision open. Never silently make them endorse your proposal.
- For a full draft, use the seven stages below. Scale review to the stakes. For a narrow edit, apply only relevant checks. Keep working notes out of the public piece. Resolve `<SKILL_DIR>` from this file.

## 0. Read before outlining

Read the author's own draft, notes, prior public writing on this subject and, when supplied, transcripts. Distinguish author, interviewer, model and quoted source. Privately identify three things.

- One line too particular to have come from the abstract, plus its context. Keep the exact words nearby.
- The question or belief that survived contact with the work. Look for an abandoned explanation, an embarrassing counterexample, something the author still does despite their advice, or a step they can now perform.
- What a specific reader already knows, what costs them time or trips them up, and what the piece promises them. Check whether the author has already published the point.

No personal material? Start from the most surprising verified detail in the work. Never invent a scene, chronology, emotion, failed attempt, quotation, belief or personal cost. Ask one focused question only if a missing author decision blocks the job.

## 1. Separate the argument from the prose

For a substantial piece, have two independent readers work in parallel when available. One proposes the shortest path from the reader's problem to the payoff. The other finds the strongest counterexample and checks which claim survives it. Neither writes paragraphs. In solo mode do these passes separately.

Choose one organizing question. Put subsidiary explanations where the reader first needs them. Split a second piece only if it has a different payoff that stands alone. Try removing the introduction and starting at the first claim or scene that would still be interesting over lunch. Keep the original if it works better. Treat background-first or Wikipedia-chronology openings ("fatal background") as a structural ordering defect that line-editing or extra citations cannot fix: provoke the anomaly or knowledge gap on the first screen, then backfill definitions and caveats to pay off that exact promise rigorously.

Let the material determine the shape of the piece.

- A field note can show the wrong prediction and the one observation that forced a revision.
- An essay can let two of the author's convictions collide in one concrete decision. Give the strongest rival a fair case.
- An explainer can let the reader predict an outcome, expose a failure, then change one condition to see what carries over. A renamed example with the same solution proves very little.
- A systems or engineering note can ship the concrete invariant up front, outsource prerequisite mechanics to a link, prove value through layered failure postmortems with direct PR/issue receipts and self-implicating fixes, replace code/equation dumps with 1–3 focused visuals, and close right after an explicit "where it stops being free" section.

## 2. Make the crucial example hold up

For each central claim keep a private pointer to the original passage, code, run, or author's statement. Recompute derived numbers. Check denominators, dates, units, comparators, and the condition under which the result fails. Open the original source even if a previous agent cited it. Link the exact target in the prose. Place limitations next to the inference they constrain.

When a study matters, reconstruct one trial from the participant's point of view. What did they see, for how long, what changed, and how was success scored? For an engineering example, trace a concrete input through the relevant code and verify the output if feasible. Report the observable result separately from its possible explanations. Label hypothetical examples. Never pass off an unrun experiment as evidence.

## 3. One writer, one pass from the material

For a structural rewrite, preserve the original and try a fresh draft from the evidence and the saved lines. For an edit, stay in the author's text. Treat a dictated line as a lead, checking ambiguous words and speaker before quoting. When the author cuts or restores a line, preserve that choice on subsequent passes.

- Choose a title the piece earns. Put a live question, result, incident or puzzle on the first screen. Give the answer when you have it. Let the first paragraph sound like someone who was there.
- Keep the author's shifts of register, funny specifics, doubts and pointed opinions where supported. A joke can be a whole sentence. Resist explaining it. Preserve an unusual good line even if another sentence must change to make it work. Don't manufacture eccentricity with lowercase, typos or profanity.
- Separate dead filler (`in order to`, `it is worth noting`) from timing and attitude words (`immediately`, `right away`, `still`, `even then`) that carry comedic pacing or emotional momentum. When the author is a non-native English speaker (e.g., French calques like *"texted directly my friends"*), translate the phrasing into idiomatic English (*"immediately texted my friends"*) rather than stripping the emphasis.
- Translate one abstraction into an action a reader can take. Motivate a term or equation before introducing it. Keep the detail needed to check the reasoning. Move optional derivations, alternative cases and logs behind clear links or disclosures.
- State the problem, doubt, or bottleneck before presenting the fix, tool, or follow-up experiment. Never jump straight to the solution and force the reader to infer why it was needed.
- Stop when the reader has the payoff. A concrete unresolved bet can carry the ending. Delete the recap if it merely congratulates the argument.

## 4. Check for lost substance

Compare the draft to the source lines side by side. Which edit made it sound more interchangeable? Restore the sharper original unless it is wrong, private or misleading. Replace a generic opening with the actual incident. Delete any paragraph that could introduce five unrelated posts. Read the transitions aloud. Remove invented drama, repeated rhetorical contrasts, signposting and the reflex to end each section with a maxim.

Try saying each paragraph's point in one short sentence. If two claims need separate evidence, split them. If a term does no work, use the author's ordinary words. Keep a pause or a joke that earns its place. Do not optimize a prose score.

For Markdown files run `uv run --script <SKILL_DIR>/scripts/check_post.py path/to/post.md`. Inspect flagged placeholders, local links and image descriptions. Check external destinations and site routes separately. For other formats use the native build or preview. Re-run relevant checks after edits.

Run `python3 <SKILL_DIR>/scripts/check_ai_isms.py path/to/post.md` (also accepts `.html`, `.tex`, `.txt`). Fix every `error` (including all em dashes and curated LLM cliches); treat each `warn` as a prompt to re-read that sentence rather than a score to drive to zero. Wrap verbatim transcripts or quoted prompts in `class="verbatim"`, pass `--ignore-class NAME`, or use `<!-- ai-lint-ignore --> ... <!-- /ai-lint-ignore -->`; never rewrite a real quote to pass. Re-run after Stage 6 edits.

## 5. Check the actual reading surface

For web output inspect narrow and wide renders where available. Check first screen, code wrapping, labels, math, color contrast, captions, image credit and alt text. If interactive, try a wrong answer, a right answer and a reset. Ensure the example works without seeing the author's explanation first. Give a static fallback for the essential insight. Flag anything material that couldn't be verified.

For a central figure, hide the walkthrough and caption. What can a reader tell from the image at reading size? If the story is a change in a gap, show the gaps side by side on a common scale. Then reveal the caption. It should supply the conditions, sample and limits needed to read the result independently. Keep this check separate from the first reading below.

## 6. Two independent readings

Before delivering a substantial piece use fresh read-only reviewers when available. Otherwise make separate passes and be honest about the limitation.

- **Reader.** Give only the draft to a fresh reader. Use `$causal-read` when available, moving left to right with no lookahead. Record the first point of confusion or boredom. Before revealing the brief, ask for the claim they would repeat to a colleague, the detail that earned it, the line they remember and what they can do now.
- **Skeptic.** Compare the draft against the primary evidence and author material. Flag changed beliefs, invented experience, missing credit, numerical or causal leaps, accidental disclosure and the best counterexample.

After recording the first reactions to a long essay, compare one difficult passage with a strong piece of the same kind for the same audience (see `<SKILL_DIR>/references/exemplars.md` when available). Identify the specific example, transition or figure that makes the other piece easier to follow. Keep the author's own rhythm.

One writer resolves confirmed issues. Reviewers point to problems, and the writer can reject a fix that erases the author's voice. When revising a personal essay in the author's voice, pair a read-only blind `$causal-read` reviewer (diagnosis only) with `$persimmon-write` passage rerolls from atomic facts rather than letting a critic or frontier model ghostwrite paragraphs. Recheck changed passages and disputed claims. A memorable claim unsupported by the evidence is a failure. So is a perfectly accurate draft that discarded the author's reason for writing.

For a major revision, retest with a fresh reader who hasn't seen the brief or earlier feedback. If a check missed a real misunderstanding or raised a false alarm, note the passage and the smallest useful correction privately. Change reusable guidance only on request.

Deliver the requested artifact and only consequential open points. Offer no unrequested marketing package.
