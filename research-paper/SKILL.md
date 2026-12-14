---
name: research-paper
description: Write or refactor a crisp, human-sounding LaTeX research paper from raw experiments, code, or a messy draft using a 7-stage pipeline: cold theory audit, parallel blueprint + mathematical spine, programmatic data-to-LaTeX numbers/figures, single-author blank-sheet write, automated quantitative PDF gates, page-by-page raster QA, and dual cold audits. Use when turning experiments or an overcrowded draft into a rigorous publication-grade paper.
---

# Research Paper

Turn raw experimental logs, code, or an overcrowded draft into a restrained, publication-grade LaTeX paper that reads like a human researcher wrote it — never a chronological lab changelog.

## Core Principles

1. **Critique with a diverse cold panel; write with ONE author.** Independent cold reviewers from different model families catch overclaims, math bugs, and AI slop; one cohesive author writes the prose so voice stays unified.
2. **Blank-sheet rewrite over incremental patching.** If refactoring an existing draft, archive it intact (e.g., `archive/v1/`) and write from empty files so bad structure cannot anchor the rewrite.
3. **Zero hand-typed numbers.** One deterministic script (`build_figures.py`) reads immutable raw JSONs/ledgers/code directly and emits `figures/numbers.tex` macros, vector figures, and `booktabs` tables. Prose cites only macros.
4. **Cut 70–80% instead of compressing.** Lock ONE unifying thesis or sharp reversal; delete failed sweeps, secondary side-quests, and dense parenthetical number walls so the remaining main body (6–8 pages) breathes.
5. **Trace every claim, equation, and citation to primary artifacts.** Never transcribe numbers, method details, or BibTeX entries from conversational memory. Label evidence status explicitly when mixing **measured/matched** runs, **published/non-matched** baselines, and **pending** experiments.

## The 7-Stage Pipeline

### Stage 0 — Ruthless Scope & Theory Audit (Read-Only, Before Writing)
- Locate primary evidence paths (raw result JSONs/CSVs, experiment scripts, problem notes, existing draft if any).
- Run **2 independent cold reviewers** (different model families when available) read-only to audit the underlying theory/claims for overclaims, symmetries, confounded controls, and fatal flaws.
- Verify every catch against code/data, cut tangential sprawl, and align with the user on the **one unifying thesis** (and whether any 1–2 missing controls must run before writing).

### Stage 1 — Parallel Cold Blueprint + Mathematical Spine (Read-Only, Non-Overlapping)
Run two cold read-only roles in parallel:
- **Paper Architect:** Working title, ≤170-word domino-arc abstract, ruthless `MAIN / APPENDIX / CUT` triage targeting a tight 6–8 page main body, section-by-section causal chain (`Why → Intuition → Result → Implication`), a 3–5 figure + 1–2 table job map (one distinct job per exhibit), and publisher/Crossref-verified prior-art citations.
- **Mathematical Spine & Taste Critic:** Locks 2–4 formal Propositions/Theorems with explicit **overstatement & boundary guards** (checked numerically against code), builds a naming-cleanup table killing all lab-internal codenames/slugs in the main text, surfaces buried gems from raw data, and pins a restrained vector aesthetic.

### Stage 2 — Programmatic Data-to-LaTeX Pipeline (`build_figures.py`)
- Write one deterministic script (`paper/build_figures.py`) that reads raw results directly, asserts cross-file consistency, and generates:
  - `figures/numbers.tex` (`\newcommand{\...}{...}` macros for every cited empirical/theoretical number).
  - Pure-vector TikZ/`pgfplots` `.tex` figures (or clean vector PDFs) using a restrained palette (`templates/main.tex`: `ink`, `muted`, `softfill`, `emerald`, `slate`, `terra`), showing individual seeds/runs alongside medians/CIs and separating distinct experimental regimes cleanly.
  - Clean `booktabs` `.tex` tables.
- Verify deterministic byte-identical regeneration across two runs and clean compilation (`tectonic --keep-logs` or `pdflatex`, zero warnings) **before** prose writing begins.

### Stage 3 — Single-Author Blank-Sheet LaTeX Write
Start from `<SKILL_DIR>/templates/main.tex` (or the target venue template) and write `main.tex`, `refs.bib`, and `sections/*.tex` in one cohesive voice:
- **Abstract:** ≤170 words, 1–2 short paragraphs, plain English first, near-zero opaque decimals, ending with an explicit 1-sentence conclusion.
- **Opening & flow:** Concrete intuition first; Figure 1 on Page 1–2; every section opens with *Why* before *What*.
- **Interpret, never read aloud:** Prose explains what figures/tables *mean* — never reads rows aloud or echoes the same decimals across abstract, body, table, and caption.
- **Captions & caveats:** Short 1–2 sentence captions (≤35 words). Place caveats (seed count, cost, scope limits) directly beside the claim they qualify.
- **Anti-slop hygiene:** Zero em-dash spam, zero LLM cliché adverbs (`crucially`, `notably`, `remarkably`, `underscore`, `delve`), zero lab codenames or `snake_case` identifiers in main prose, zero orphan bibliography entries.

### Stage 4 — Automated Quantitative Quality Gates
Compile cleanly with logs preserved (`tectonic --keep-logs paper/main.tex` or `pdflatex`; zero warnings, zero undefined refs/citations, zero overfull `\hbox` > 2pt), then run the bundled gate script (requires `pdftotext` from poppler; visual ink check also requires `pillow`, `numpy`, and `pdftoppm` — pass `--skip-visual` only when intentionally opting out; exits `0` pass, `1` gate fail, `2+` usage/tool error):
```bash
python3 <SKILL_DIR>/scripts/check_paper_quality_gates.py paper/main.pdf --tex-dir paper [--ban-pattern "<internal-codename-regex>"]
```
Iterate until all **6 MUST-PASS** gates pass (dense numbers ≤1.25/100w, max dense/paragraph ≤8, visual echo ≤0.50/100w, caption median ≤45w / max ≤95w, strict slop ≤0.50/1kw & zero banned codenames, margin-cropped page ink 14–25% mean / ≤29% max / ≥20% white rows / 0 `??` errors) and review the **3 ADVISORY** rhythm/layout diagnostics.

### Stage 5 — Page-by-Page Visual PDF Raster QA
- Rasterize every page to a temp directory: `pdftoppm -png -r 140 paper/main.pdf /tmp/paper_qa/p`.
- Visually inspect **every page PNG** with an image reader for overlapping labels/ticks/legends, clipped math, crowded floats, or unbalanced whitespace.
- Fix any visual defects, recompile, and re-inspect touched pages; delete `/tmp/paper_qa/` afterward.

### Stage 6 — Dual Independent Cold Audits → Final Polish
Run two fresh, zero-history, read-only reviewers from different model families in parallel:
- **Cold Fact & Math Auditor:** Verifies every equation, proof, `numbers.tex` macro, figure axis, table value, and BibTeX entry against raw JSONs and source code.
- **Cold Human Peer & Anti-Slop Reader (Causal Read):** Reads **ONLY** the compiled PDF/source with zero lab context, **strictly chunk by chunk left-to-right without looking ahead** (a *causal read* prevents bidirectional attention from masking undefined forward references, abrupt jumps, missing intuition, or terminology drift across figures/tables — catching semantic omissions that automated gates miss).

Apply confirmed P0/P1 fixes in one single-author pass, then re-run LaTeX compile, `check_paper_quality_gates.py`, and raster QA on touched pages before delivery.

## Notes on Multi-Model Routing (Optional)
- In multi-model harnesses (e.g., T3 Code), prefer diverse model families across Stage 0, Stage 1, and Stage 6 (e.g., one strong reasoning/architect model + one math/taste verifier + one cold peer reader), and delegate `build_figures.py` to a strong coding model. Never hardcode unavailable models; check capabilities first or run sequentially in one model if only one is available.
- Always resolve `<SKILL_DIR>` from the loaded `SKILL.md` path.
