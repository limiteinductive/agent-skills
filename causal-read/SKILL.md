---
name: causal-read
description: Review a paper, blog post, spec, diff, figure, diagram, or visual card strictly in human first-pass order — chunk by chunk left-to-right for text (without seeing future sections) and a simulated first glance for visuals (without surrounding context) — exposing undefined forward references, abrupt jumps, mismatched metrics, missing intuition, and drop-off points. Use when checking writing flow, visual clarity, or human first-pass comprehension.
---

# Causal Read

**Optimize for human comprehension** by simulating a real human's cold first pass — with zero lookahead for text, and zero surrounding context for visuals. Because an LLM sees whole documents and author intent at once, later definitions and hidden context leak backward and mask the exact friction a cold human feels.

---

## Mode 1 — Text (Papers, Posts, Specs, Diffs)

### Hard Rule

**Never read the full target file directly** (no `read_file` / `cat` on the target) before finishing the causal pass. Access the document **only** through `<SKILL_DIR>/scripts/causal_chunker.py` (resolve `<SKILL_DIR>` from the loaded `SKILL.md` path), requesting chunks strictly in ascending order `1 .. total_chunks` (the script hides future text and headings; sequential index order is caller-enforced).

If this conversation already drafted or knows the document well, delegate the causal read to a **fresh, zero-history read-only reviewer** so prior context cannot leak either. Withhold the author brief, reference examples and previous reviews. If fresh eyes are unavailable, label the pass as a self-check. PDF chunks expose extracted text. Use a separate reviewer for images so later figures cannot give away the argument.

### Workflow

1. **Get the chunk count (no content leaked):**
   ```bash
   python3 <SKILL_DIR>/scripts/causal_chunker.py plan <path> [--max-words 350]
   ```
2. **Read strictly in order (`1 .. total_chunks`):**
   For each `i`, fetch ONLY chunk `i`:
   ```bash
   python3 <SKILL_DIR>/scripts/causal_chunker.py chunk <path> --index i [--max-words 350]
   ```
   Before fetching chunk `i + 1`, record any **material** human-readability friction you feel *right now*:
   - **What before Why (Chunk 1 & section openings):** on chunk 1 (and major section openings), check whether a busy human immediately knows *why* they are reading this before being dropped into setup, details, or a parable — buried stakes are the #1 reader drop-off point.
   - **Forward reference / undefined term:** symbol, acronym, codename, or concept used before it is introduced.
   - **Missing *Why* / abrupt jump:** new section, equation, or diff hunk arrives without motivation from what preceded it.
   - **Cognitive load / void prose:** tangled sentences, dense number walls, or logic leaps that force backtracking — *and* smooth, well-formatted paragraphs that add no new information or leave surprising claims unexplained.
   - **Per-sentence density & rhythm:** flag sentences packing >3–4 concepts or stacked parentheticals (cutting total words without cutting per-sentence concept density makes reading *harder*), robotic staccato sentences missing logical connectors (`because`, `whereas`, `so`), and hedged academic phrasing (*"collapses accuracy toward chance"*).
   - **One point per paragraph.** Try to state each completed paragraph's point in one short sentence from what you've seen so far. Flag two unrelated claims, a new name with no work to do, or an inference missing its evidence. If the chunk ends mid-paragraph, wait for the next chunk to finish that check.
   - **Engagement & clarity:** note where a busy human reader would lean forward vs. glaze over, skim, or lose the thread.
3. **Synthesize only after the final chunk:**
   - **Blind reconstruction (before checking any author notes):** In 2–4 crisp bullets from the text alone, state the stakes/problem motivating the piece, the core takeaway/mechanism, and (when applicable) what is distinct from the status quo or simpler alternative. Any gap here is a primary failure even if the prose reads smoothly.
   - **Plain-English readability verdict:** Does the piece carry a cold human reader effortlessly from start to finish, or where does comprehension, motivation, or attention break? For short notes/briefs, give an honest estimate of both *cold reading time* and *cold understanding time* (distinguishing domain readers vs. general ML readers), noting what causes backtracking.
   - **Causal friction log:** List only chunks with real friction (chunk index/label, exact confusion or drag at that moment, and whether a later chunk resolved it too late).
   - **Prioritized fixes.** Point to the few edits that would help most. Where would an earlier definition, bridge, example or paragraph break have changed the reading? Skip fixes when the passage works.

Freeze the first reading before seeing the intended argument. For a comparison, use a similar piece for the same audience and cite where the writing makes a difficult idea easier to follow. Keep scientific merit separate. Retest substantial revisions with a new reader who hasn't seen the earlier verdict.

---

## Mode 2 — Visuals (Figures, Diagrams, Social Cards)

### Hard Rules

- **Narrative-first when creating a new visual:** Draft the casual, plain-English visual narrative (headline + exact panel labels/numbers, <= ~40 words for a social card) and run **Mode 1** on that text *before* generating pixels. Resolve logic problems before laying out the chart.
- **Zero-context cold eye when auditing an image:** Always delegate image inspection to a **fresh, zero-history reviewer** given **only the image file** at the intended size (no paper, accompanying post, caption or author explanation). For a set, use neutral filenames and reading order. Keep this reviewer separate from the sequential reader.

### Workflow

1. **Simulate the first glance (0–3s).** Treat the path as a prediction unless actual eye tracking is available.
   Start with the most salient mark, number or headline. Which nearby label explains it? What must the reader search for next? Record any ambiguity before seeing the caption.
2. **Audit visual-specific failure modes:**
   - **3-second zero-context comprehension:** Does a cold viewer grasp what is happening in <= 3 seconds without surrounding text, or must they decode a riddle?
   - **Scroll-stopping intrigue (non-obviousness):** Does one look immediately signal *something surprising or new* — or does it read like an obvious platitude ("start early > start late") or a textbook diagram?
   - **Metric, denominator & polarity mismatches:** Comparing different denominators (`1/32` vs. `13/13`), flipping polarities (`low = good` vs. `high = good`), or switching metrics (`prevented` vs. `fixed`) across panels forces instant mental arithmetic and breaks comprehension.
   - **Unanchored jargon & numbers:** Insider labels (`prevention`, `remediation`, `traps`, `matched seeds`), numbers without ceilings (`67%` without saying whether `75%` is the max), or burying the actual surprise in small footers.
   - **Headline/panel clashes & spatial disconnects:** Contradictions between headline and panel copy, legends stranded far from the glyphs they decode, ambiguous arrows, awkward empty voids, text clipping, or mobile-scale illegibility.
3. **Freeze the image-only reconstruction.** For a diagram, trace an input. If a result depends on two gaps, check that the viewer can see both directly. Only then reveal captions or the post. Record what changed in the interpretation and what still needs the body. Check conditions and uncertainty before comparing with the author's intended claim.
4. **Output:**
   - **Blind reconstruction (from pixels alone):** What does the image claim, strictly without external context?
   - **Simulated first glance.** Predicted path and every *"wait, what?"* bounce-back.
   - **Visual causal friction log:** Only real comprehension, intrigue, or layout blockers.
   - **Strict verdict (`PASS` / `NEEDS_FIX`) + top 3 concrete fixes.**
