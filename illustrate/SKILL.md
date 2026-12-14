---
name: illustrate
description: Fast, high-clarity interactive HTML/SVG technical diagrams and visual explainers. Use whenever the user asks to illustrate, visualize, diagram, or "help me see" a system, protocol, collective, algorithm, architecture, or comparison.
---

# Illustrate

Create crisp, single-viewport interactive HTML/SVG diagrams optimized for immediate visual intuition.

## 1. Output & Workflow

- **Scratch output path:** Write temporary `.html` diagrams to a scratch/temp path (never dirty the user's git workspace unless they asked to save the file in the repo).
- **Preview before shipping:** If your environment provides an inline HTML preview/render tool, inspect the rendered final revision in both dark and light themes before rendering it inline; otherwise open or deliver the standalone `.html` file cleanly.

## 2. Design Grammar

Design so the core intuition lands in <2 seconds:

- **Document & Theme:**
  - Complete standalone `<!doctype html>` file (readable, unminified CSS/JS).
  - No outer background, card, border, title banner, or side padding so it embeds cleanly in any host frame.
  - Use semantic `:root` theme variables with sensible standalone fallbacks: `--foreground`, `--muted-foreground`, `--border`, `--card`, `--secondary`, `--primary`, `--primary-foreground`, `--chart-1`..`--chart-6`, `--font-sans`, `--font-mono`.
  - Explicitly set `fill: var(--foreground)` / `var(--muted-foreground)` on SVG `<text>` (un-styled SVG text defaults to black and disappears in dark mode).
  - Never combine `border-left` / single-side inset shadow with `border-radius` on cards; use uniform full-perimeter 1px borders.
- **Responsive Layout & Footprint:**
  - Fluid sizing (`viewBox`, `width: 100%`) — legible from ~360px mobile to ~728px desktop with no horizontal clipping.
  - Content drives height (keep compact, ~420–580px so it fits cleanly without scrolling). Never set `vh` or `height: 100%` on `html` or `body`.
  - **One clean stage**, never stacked static snapshots or cramped side-by-side multi-step grids.
  - Add controls only when interaction reveals the mechanism (e.g., mode toggles or step pills in one compact top bar); omit controls for static comparisons.
- **Real SVG Diagrams (Not Box Walls):**
  - Draw actual SVG nodes, directional arrows with arrowheads, and clear spatial flow (top-to-bottom or left-to-right).
  - Use consistent color coding (`--chart-1`, `--chart-2`, `--chart-3`) to track identities (tokens, packets, requests, shards) across stages.
  - When contrasting active vs. wasted/masked/skipped paths, separate them visually (e.g., solid colored arrows + tinted bordered boxes vs. dashed muted arrows + struck-through dashed boxes).
  - Keep labels short and legible (`12–14px`, monospace for values/equations, generous spacing so arrow labels never collide with boxes).
- **Concrete Numbers & Takeaway:**
  - Prefer tiny, concrete worked numbers (e.g., 3 nodes, values `10 / 20 / 30`) over abstract symbols alone so the reader can verify every arrow by eye.
  - When a quantitative trade-off matters, add one compact bottom metric strip and a single concise caption line.

## 3. Visual QA

1. Preview the `.html` file in both dark and light appearances (when a visual preview tool is available).
2. Inspect both renders for text overlap, clipping, low contrast (especially SVG `<text>` in dark mode), or cramped spacing.
3. If anything is broken or unclear, fix and re-preview the **final** revision in both themes before rendering or delivering.
