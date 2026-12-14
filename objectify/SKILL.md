---
name: objectify
description: >-
  Interactively objectify a fuzzy goal into a crisp classification system
  (L0-L5 scale or multi-axis vector, core trilemma/trade-off axes, vetoes,
  acceptance rule, and calibrated boundary examples) to prevent LLM goal drift.
  Use when scoping a research objective, defining acceptance criteria, building
  an eval rubric, or nailing down what is in vs. out of scope.
---

# Objectify

**Core idea:** LLMs drift when given vague prose goals (*"make it novel and high quality"*), because prose is elastic. LLMs are far more reliable at **classification** when given mutually exclusive levels (`L0–L5`), orthogonal trade-off axes, and concrete boundary examples. Turning an objective into a crisp taxonomy locks down what you care about — and what you reject — so neither humans nor agents drift.

## Interactive Workflow

Keep the dialogue crisp: ask **one focused question at a time** and wait for the user's answer before moving on.

### 1. Anchor on Concrete Hits, Ambition & False-Positive Traps
- Ask what artifact, idea, or outcome is being judged.
- Elicit concrete examples across three buckets: (a) **ambitious hits** the user would be genuinely excited by, (b) **safe-but-under-ambitious** examples (valid yet too incremental for the user's bar), and (c) **false-positive traps** (impressive-looking items that fail the real objective). Together these expose both the floor and the ambition ceiling faster than abstract goals.

### 2. Surface the Core Tension (Trilemma or 2–3 Orthogonal Axes)
- Distill the competing properties that cannot trivially be satisfied together (often a **trilemma** of 3 axes, or 2 orthogonal dimensions).
- Map existing/naive approaches onto those axes to show *which corner each naive solution sacrifices*. Check that the axes are truly independent (merge redundant ones).

### 3. Draft the Classification Scheme (`L0–L5` Scale or Multi-Axis Vector)
- **Disqualifiers first:** List hard **vetoes / `L0` disqualifiers** that automatically reject an item regardless of polish, plus explicit **missing-evidence handling** (e.g., `UNVERIFIED` / `INSUFFICIENT_EVIDENCE`, never silently guessed).
- **Single scale vs. multi-axis vector:**
  - Use a single ordered `L0–L5` scale **only** when outcomes admit a meaningful common ordering, with an explicit cut line (e.g., `≥ L3`).
  - When axes are genuinely incomparable (e.g., novel-but-invalid vs. valid-but-incremental), define mutually exclusive observable bands **per axis**, return the **classification vector**, and specify the explicit **acceptance predicate** (do not collapse into a scalar without an explicit preference rule).
- **Calibrate both floor and ambition:** Make the top levels (`L4–L5` or top axis bands) capture **genuine ambition / non-trivial upside** (what separates a safe incremental win from something worth pursuing), not just "passes every check."
- **Observable criteria only:** Every level or band must be defined by checkable properties or failure modes — ban elastic adjectives (*"good"*, *"strong"*, *"clean"*, *"rigorous"*) unless paired with an observable test.

### 4. Calibrate on Borderline Cases (Crucial)
- Propose **3–5 tricky edge cases** sitting right on the boundaries — especially around the accept/reject cut line, shiny `L0` decoys, and (for multi-axis schemes) **crossed-axis cases** (high on one axis, failing another).
- Ask the user to label them, compare against the draft taxonomy (applying disqualifiers first), and tighten any rule where two readers could disagree. Stop only when the rules cleanly separate every calibration case.

## Output Artifact

Produce a compact, self-contained Markdown specification (~1–2 pages) ready to drop into a spec, rubric, or classifier prompt:
1. **Objective, Vetoes & Acceptance Rule:** 1–2 sentences + hard disqualifiers + acceptance cut line (`≥ Lx`) or multi-axis acceptance predicate + missing-evidence rule.
2. **Core Tension / Trilemma:** Compact table (or ASCII triangle) showing the axes and where naive baselines fall short.
3. **Classification Table:** Either the ordered `L0–L5` scale (observable criteria + boundary from the level below) or the per-axis observable bands + vector format.
4. **Boundary Anchors:** Concrete `IN`, `OUT`, borderline, and crossed-axis calibration examples with their exact assigned label/vector and a 1-line rationale.
