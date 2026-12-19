---
name: illustrate
description: Crisp, human-readable HTML/SVG diagrams and visuals with zero parasitic text. Use whenever the user asks to illustrate, visualize, diagram, show a dashboard, or "help me see" a system, result, or comparison.
---

# Illustrate

An illustration earns its space by reducing how much the user has to read. If the user has to study the visual to extract a sentence you already know, simplify and redesign it.

## 1. Editorial Budget (Anti-Slop)
- **5-second zero-context stranger test.** One visual, one question: someone with zero background on the project must grasp the takeaway in **≤ 5 seconds**.
- **Plain English & universal units only.** Never dump internal codes, job IDs, SHAs, hostnames, test counts, dataset split names (`Fold-6`), optimizer/ablation jargon (`Muon`, `Hybrid WD`, `EMA`, `PreciseBN`), or step counts (`1k`, `2.5k`) unless the user explicitly asks for them. Use universal labels anyone understands (`Standard training`, `Our method`, `GPU-hours`, `Validation error`).
- **Every fact appears once** across the visual and the chat reply. Never restate the visual in chat.
- **Hard ban on chart slop by default:** Zero subtitles, zero legend strips, zero footnote/caveat paragraphs, zero KPI strips, zero outer card borders/boxes, and zero tabs/toggles for static comparisons. Add an explanatory note *only* in formal multi-panel paper figures when explicitly requested — never on chat charts.
- **Strict text budget:** Heading ≤ 7 words; each direct data label ≤ 4 words; zero surrounding prose paragraphs inside the HTML.
- **Final deletion pass:** After drafting, delete every element whose removal leaves the answer intact. Preserve units and key experimental conditions (never hide confounds like budget or distillation).

## 2. Layout, Theme & Typography
- **Standalone HTML, clean embed:** Complete `<!doctype html>` in a scratch/temp path (never dirty the repo). No outer background, card, border, banner title, or side padding on `html`/`body`.
- **Never override host `:root` theme tokens.** Consume T3 Code's CSS variables directly (`--foreground`, `--muted-foreground`, `--border`, `--card`, `--secondary`, `--primary`, `--primary-foreground`, `--chart-1..6`, `--font-sans`, `--font-mono`); never redefine them in `:root`.
- **Host-UI clearance:** Reserve the top-right `40x40px` for T3 Code's expand button (`padding-right: 44px` on the top row, or place nothing at top-right).
- **Readable typography:** Proportional sans-serif for text, `font-variant-numeric: tabular-nums` for aligned numbers, monospace only for actual code. Headings `16-18px`, labels `13-14px`, hard floor **`12px` after SVG scaling**.
- **Calm spacing:** `16-24px` between sections; prefer whitespace over extra bordered containers. Never combine `border-left` / single-side inset highlights with `border-radius`.
- **Consistent color:** One accent color for the subject under test, neutral tones for baselines/context. Never reuse the same accent color for opposing things.

## 3. Chart & Diagram Selection
- **Direct-label values** instead of legends. Keep matched panels on the same scale with consistent positions, colors and labels. If the result is a change in a gap, plot both gaps directly. Show the baseline, units, denominators and relevant uncertainty. Mark changes in scale or population.
- **Prefer compact static SVG with one visual punchline.** Encode the key comparison directly on the canvas (e.g., a crisp horizontal arrow labeled `13× less compute` spanning two curves; solid filled marks for measured vs. dashed hollow marks + soft band for projected) instead of bloated JS dashboards or text callout boxes.
- **Avoid tabs** for static summaries or comparisons; use one clean scannable view. Only add tabs/controls when interaction reveals a mechanism that cannot be shown at once.
- **Honest scales:** Quantitative bar charts start at `0`. Use dot plots or clean aligned rows for narrow ranges (like BPB). Never encode key distinctions via translucent opacity.
- **Real SVG diagrams** with directional arrows and spatial flow for pipelines/architectures—never walls of nested CSS boxes.
- **Reflow on mobile (`360px`):** Never shrink a desktop diagram until text drops below `12px`.

## 4. Mandatory Visual QA (Before `html_render`)
1. Preview **every tab / interactive state** in **both dark and light** themes at `728px` (and `360px` when layout reflows).
2. Inspect rendered PNGs at actual size and verify: zero clipped or overlapping text (`overflow: visible` is NOT a fix), zero collision with top-right host controls, >= 4.5:1 text contrast (>= 3:1 marks), and >= 12px effective text size.
3. Hide the surrounding prose and caption. At the intended size, identify the comparison or trace one concrete input through the diagram. Then reveal the caption. A research figure should now stand on its own, with the scope of the claim clear. For a consequential figure, use a fresh reader when available. If they misread it, fix the mark or label that caused the error and repeat the check.
4. If the core takeaway takes > 3 seconds to grasp, remove distractions or clarify the comparison and re-preview before shipping.
