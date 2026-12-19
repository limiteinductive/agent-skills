---
name: research-paper
description: >-
  Write or refactor a crisp, human-sounding LaTeX research paper from raw
  experiments, code, or a messy draft using a 7-stage pipeline: cold theory and
  tension audit, parallel blueprint and mathematical spine, programmatic
  data-to-LaTeX numbers/figures, single-author blank-sheet write, automated
  quantitative PDF gates, page-by-page raster QA, and dual cold audits. Use when
  turning experiments or an overcrowded draft into a rigorous publication-grade
  paper.
---

# Research Paper

Turn raw experimental logs, code, or an overcrowded draft into a restrained, publication-grade LaTeX paper that reads like a human researcher wrote it — never a chronological lab changelog.

## Core Principles

1. **Critique with a diverse cold panel; write with ONE author.** Independent cold reviewers from different model families catch overclaims, math bugs, and AI slop; one cohesive author writes the prose so voice stays unified.
2. **Blank-sheet rewrite over incremental patching.** If refactoring an existing draft, archive it intact (e.g., `archive/v1/`) and write from empty files so bad structure cannot anchor the rewrite.
3. **Zero hand-typed numbers.** One deterministic script (`build_figures.py`) reads immutable raw JSONs/ledgers/code directly and emits `figures/numbers.tex` macros, vector figures, and `booktabs` tables. Prose cites only macros.
4. **Cut hype and noise, never honest motivation or mechanism.** Lock ONE unifying thesis and problem tension. Cut chronological lab logs, redundant sweeps, and table-echoing number walls so the main body (6–8 pages) breathes — but *keep* the concrete failure case, why simpler alternatives fail, and any known mechanism behind the results. Say when it remains open. When narrowing a claim, preserve the real motivation and verify how the closest prior work bears on it.
5. **Trace every claim, equation, and citation to primary artifacts.** Never transcribe numbers, method details, or BibTeX entries from conversational memory. Label evidence status explicitly when mixing **measured/matched** runs, **published/non-matched** baselines, and **pending** experiments.

**For a full paper, read [Reader checks](references/reader-checks.md) before outlining.** Use its figure, reference and revision checks at the stages below. For a focused edit, apply only the relevant check and keep the author's voice.

## The 7-Stage Pipeline

### Stage 0 — Ruthless Scope, Tension & Theory Audit (Read-Only, Before Writing)
- Locate primary evidence paths (raw result JSONs/CSVs, experiment scripts, problem notes, existing draft if any).
- Run **2 independent cold reviewers** (different model families when available) read-only to audit the underlying theory/claims for overclaims, symmetries, confounded controls, and fatal flaws.
- Verify every catch against code/data, cut tangential sprawl, and lock with the user:
  - **Problem tension:** What concretely breaks in the status quo, and why the obvious simpler fix fails.
  - **One unifying thesis & core mechanism:** The single insight or invariant that resolves the tension.
  - **Novelty delta ("What is distinct here"):** What closest prior work explains vs. the exact 2–3 things this paper shows that prior work does not.
  - **Rival explanations to rule out:** What a skeptical reader would assume explains the result instead, and which control/ablation kills it (flagging any 1–2 missing controls to run before writing).

### Stage 1 — Parallel Cold Blueprint + Mathematical Spine (Read-Only, Non-Overlapping)
Run two cold read-only roles in parallel:
- **Paper Architect:** Working title, ≤170-word domino-arc abstract, ruthless `MAIN / APPENDIX / CUT` triage targeting a tight 6–8 page main body, section-by-section argument map (every Method component states *what breaks if you remove or simplify it*; every Experiment subsection maps `Hypothesis → Result → Mechanism` and links each Stage 0 rival explanation to the specific control/ablation that rules it out), a plan for the figures and tables (one distinct job per exhibit, with the count set by the argument), and publisher/Crossref-verified prior-art citations.
- **Mathematical Spine & Taste Critic:** Locks only the formal Propositions/Theorems that resolve a substantive question or establish a meaningful boundary (**zero is valid** — never dress trivial observations as theorems), with explicit **overstatement & boundary guards** (checked numerically against code), builds a naming-cleanup table killing all lab-internal codenames/slugs in the main text, surfaces buried gems from raw data, and pins a restrained vector aesthetic.

Before drafting, state the contribution in two plain sentences. For each key exhibit, name the question it answers, the comparison a reader must see, and the condition that limits the claim. Keep the strongest counterexample or failure case visible. Choose comparable examples of good writing now, before judging the draft.

### Stage 2 — Programmatic Data-to-LaTeX Pipeline (`build_figures.py`)
- Write one deterministic script (`paper/build_figures.py`) that reads raw results directly, asserts cross-file consistency, and generates:
  - `figures/numbers.tex` (`\newcommand{\...}{...}` macros for every cited empirical/theoretical number).
  - Pure-vector TikZ/`pgfplots` `.tex` figures (or clean vector PDFs) using a restrained palette (`templates/main.tex`: `ink`, `muted`, `softfill`, `emerald`, `slate`, `terra`), showing individual seeds/runs alongside medians/CIs and separating distinct experimental regimes cleanly.
  - Clean `booktabs` `.tex` tables.
- Draw the actual comparison. If the claim concerns a difference between two gaps, show those gaps directly. Align the panels, keep the symbols consistent, and use a concrete example of what changed. Keep the units, reference condition and uncertainty with the marks they explain.
- Verify deterministic byte-identical regeneration across two runs and clean compilation (`tectonic --keep-logs` or `pdflatex`, zero warnings) **before** prose writing begins.

### Stage 3 — Single-Author Blank-Sheet LaTeX Write
Start from `<SKILL_DIR>/templates/main.tex` (or the target venue template) and write `main.tex`, `refs.bib`, and `sections/*.tex` in one cohesive voice:
- **Abstract (Why on Sentence 1):** ≤170 words, 1–2 short paragraphs, plain English first, near-zero opaque decimals. **Sentence 1 MUST state Why / live field stakes** (what assumption or debate is at issue) before introducing the setup/method as the instrument that tests it, then the result/reversal, ending with an explicit 1-sentence conclusion. Never bury motivation at the end.
- **Introduction (Why before What):** Never skip the Introduction (even in technical reports), open with generic filler ("X has received growing attention"), bury motivation under "fatal background" (Wikipedia definitions or chronological setup — a structural defect line-editing cannot fix), or open cold on a toy setup/parable. **Paragraph 1 MUST establish Why before What** — anchor in the concrete live research question and closest recent literature in the first 3–4 sentences, *then* introduce the concrete example/setup in Paragraph 2 ("To isolate that question..."), with Figure 1 on Page 1–2. Include a crisp, zero-hype **"What is distinct here"** paragraph contrasting what prior work explains against this paper's exact 2–3 contributions. Before introducing any equation, algorithm, or theorem, make the reader feel the exact question it resolves.
- **One point per paragraph.** Read each paragraph in order and restate its point in one short sentence. If that requires two independent claims, split them. If a short sentence merely repeats the heading, cut it. Keep the qualification that makes the claim true. Give the conclusion an implication or a remaining decision beyond the abstract.
- **Justify design choices:** State *why* each non-obvious method component exists over the simpler alternative (what fails without it); avoid spec-sheet declarations.
- **Interpret, never read aloud:** Prose explains *why* the result happened (the mechanism behind the numbers, or honestly flags when the mechanism remains open) — never reads table rows aloud, walks away from a surprising finding uninterpreted, or echoes the same decimals across abstract, body, table, and caption.
- **Captions & caveats.** Start with the finding or mechanism. Add only the setup, units, denominator, uncertainty or scope needed to interpret it without the body. A key figure can earn several sentences. A simple illustration may need only one.
- **Anti-slop hygiene:** Zero em-dash spam, zero LLM cliché adverbs (`crucially`, `notably`, `remarkably`, `underscore`, `delve`), zero lab codenames or `snake_case` identifiers in main prose, zero orphan bibliography entries.

### Stage 4 — Automated Quantitative Quality Gates
Compile cleanly with logs preserved (`tectonic --keep-logs paper/main.tex` or `pdflatex`; zero warnings, zero undefined refs/citations, zero overfull `\hbox` > 2pt), then run the bundled gate script (requires `pdftotext` from poppler; visual ink check also requires `pillow`, `numpy`, and `pdftoppm` — pass `--skip-visual` only when intentionally opting out; exits `0` pass, `1` gate fail, `2+` usage/tool error):
```bash
python3 <SKILL_DIR>/scripts/check_paper_quality_gates.py paper/main.pdf --tex-dir paper [--ban-pattern "<internal-codename-regex>"]
```
Resolve the five required checks (G1–G3, G5, G6) and inspect the four advisories. G4 flags long captions for review. Keep details needed to read a figure on its own. The optional `--strict` mode makes all advisories blocking. For reference PDFs use `--compare-corpus DIR` in text mode as a diagnostic. Never meet a threshold by removing evidence or padding prose.

### Stage 5 — Page-by-Page Visual PDF Raster QA
- Test the key figures and tables in reading order with the surrounding text hidden. Record what is clear before showing captions and what still needs the body afterward. Use a separate fresh reader or isolated review for this check so the full-paper reader stays blind. Fix any wrong comparison or unsupported inference before polishing layout.
- Rasterize every page into a fresh temporary directory: `QA_DIR=$(mktemp -d) && pdftoppm -png -r 140 paper/main.pdf "$QA_DIR/p"`.
- Visually inspect **every page PNG** with an image reader for overlapping labels/ticks/legends, clipped math, crowded floats, or unbalanced whitespace.
- Fix any visual defects, recompile, and re-inspect touched pages; remove only that run's temp directory (`rm -rf "$QA_DIR"`) afterward.

### Stage 6 — Dual Independent Cold Audits → Final Polish
Run two fresh, zero-history, read-only reviewers from different model families in parallel:
- **Cold Fact & Math Auditor:** Verifies every equation, proof, `numbers.tex` macro, figure-plotting predicate, axis bound, table value, and BibTeX entry against raw JSONs and source code.
- **Cold Human Peer & Substance Reader (Causal Read):** Reads **only the text extracted from the compiled PDF** via `causal-read` with zero lab context, **strictly chunk by chunk left-to-right without looking ahead** (never multi-file `.tex` source, where `\input` breaks causal chunking; this preserves the first encounter with forward references, abrupt jumps or terminology drift). Must first freeze an independent reconstruction from the PDF alone — (1) the central failure/tension, (2) why the simpler alternative fails, (3) the core mechanism, and (4) which evidence rules out rival explanations — and *only then* compare that frozen reconstruction against the Stage 0 lock. Verify visual claims separately using the actual exhibits from Stage 5. Flags as P1 blockers:
  - **Why-Should-I-Care? failures:** Abstract Sentence 1 opens on *What* instead of *Why*, Section 1 Paragraph 1 opens on *What* before *Why*, or Section 1 lacks an explicit **"What is distinct here"** contrast against prior work.
  - **Scope & reconstruction failures:** Missing/unsupported reconstruction links, false equivalence, unqualified minority outcomes (must use "can"/"some"), or omitted capacity/budget controls.
  - **Causal-read & substance failures:** Forward references, missing intuition before math/spec, terminology drift, unexplained surprising findings, or void summary paragraphs that add no new information.

Before revision, compare presentation with the chosen reference papers. Judge scientific validity separately. A fresh reader should repeat the check after a material revision without the previous verdict. Label a solo check as such.

Apply confirmed P0/P1 fixes in one single-author pass, then re-run LaTeX compile, `check_paper_quality_gates.py`, raster QA on touched pages, and a fresh cold re-check confirming every substance P1 is closed before delivery. Close each paper with a short private review of what the guide or checker missed, following [Reader checks](references/reader-checks.md#after-review).

## Notes on Multi-Model Routing (Optional)
- When multiple model families are available, prefer diverse families across Stage 0, Stage 1, and Stage 6 (e.g., one strong reasoning/architect model + one math/taste verifier + one cold peer reader), and delegate `build_figures.py` to a strong coding model. Never hardcode unavailable models; check capabilities first or run sequentially in one model if only one is available.
- Always resolve `<SKILL_DIR>` from the loaded `SKILL.md` path.
