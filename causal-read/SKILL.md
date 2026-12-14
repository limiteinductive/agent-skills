---
name: causal-read
description: Review a paper, blog post, spec, or diff strictly left-to-right, chunk by chunk, without seeing future sections — exposing undefined forward references, abrupt jumps, missing intuition, and drop-off points that bidirectional full-file reads mask. Use when checking writing flow, readability, or human first-pass comprehension.
---

# Causal Read

**Optimize for human readability** by simulating a real human's first pass: read **strictly left-to-right, one chunk at a time, with zero lookahead**. Because an LLM normally ingests a whole file in one attention window, later definitions and conclusions leak backward and hide the exact friction a human reader feels — undefined forward references, missing motivation, mental backtracking, and pacing drop-offs.

## Hard Rule

**Never read the full target file directly** (no `read_file` / `cat` on the target) before finishing the causal pass. Access the document **only** through `<SKILL_DIR>/scripts/causal_chunker.py` (resolve `<SKILL_DIR>` from the loaded `SKILL.md` path), requesting chunks strictly in ascending order `1 .. total_chunks` (the script hides future text and headings; sequential index order is caller-enforced).

If this conversation already drafted or knows the document well, delegate the causal read to a **fresh, zero-history read-only reviewer** so prior context cannot leak either.

## Workflow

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
   - **Engagement & clarity:** note where a busy human reader would lean forward vs. glaze over, skim, or lose the thread.
3. **Synthesize only after the final chunk:**
   - **Blind reconstruction (before checking any author notes):** In 2–4 crisp bullets from the text alone, state the stakes/problem motivating the piece, the core takeaway/mechanism, and (when applicable) what is distinct from the status quo or simpler alternative. Any gap here is a primary failure even if the prose reads smoothly.
   - **Plain-English readability verdict:** Does the piece carry a cold human reader effortlessly from start to finish, or where does comprehension, motivation, or attention break?
   - **Causal friction log:** List only chunks with real friction (chunk index/label, exact confusion or drag at that moment, and whether a later chunk resolved it too late).
   - **Top 3–5 concrete readability fixes:** Highest-leverage edits to make the human read smoother (move a definition earlier, add a 1-sentence bridge, replace jargon with plain English, cut a tangent, split a dense paragraph).
