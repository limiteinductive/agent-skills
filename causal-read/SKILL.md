---
name: causal-read
description: Review a paper, blog post, spec, or diff strictly left-to-right, chunk by chunk, without seeing future sections — exposing undefined forward references, abrupt jumps, missing intuition, and drop-off points that bidirectional full-file reads mask. Use when checking writing flow, readability, or human first-pass comprehension.
---

# Causal Read

Simulate a real human's first pass through a document by reading **strictly left-to-right, one chunk at a time, with zero lookahead**. When an LLM reads a whole file at once, later definitions and conclusions leak backward and hide forward references, missing motivation, and pacing breaks.

## Hard Rule

**Never read the full target file directly** (no `read_file` / `cat` on the target) before finishing the causal pass. Access the document **only** through `<SKILL_DIR>/scripts/causal_chunker.py`, which enforces the causal boundary in code.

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
   Before fetching chunk `i + 1`, record any **material** friction you feel *right now*:
   - **Forward reference / undefined term:** symbol, acronym, codename, or concept used before it is defined.
   - **Missing *Why* / abrupt jump:** new section, equation, or diff hunk arrives without motivation from what preceded it.
   - **Unanchored claim or cognitive overload:** dense numbers, tangled prose, or logic leap that forces rereading.
   - **Engagement:** note where a busy reader would skim or lose the thread (vs. lean forward).
3. **Synthesize only after the final chunk:**
   - **Plain-English verdict:** Does the piece carry a cold reader cleanly from start to finish, or where does the thread break?
   - **Causal friction log:** List only chunks with real friction (chunk index/label, exact confusion at that moment, and whether a later chunk resolved it too late).
   - **Top 3–5 concrete ordering/clarity fixes:** Highest-leverage edits (move definition earlier, add a 1-sentence bridge, cut a tangent, split a dense paragraph).
