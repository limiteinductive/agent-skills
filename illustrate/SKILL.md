---
name: illustrate
description: Fast, high-clarity interactive HTML/SVG technical diagrams and visual explainers in T3 Code. Use whenever the user asks to illustrate, visualize, diagram, or "help me see" a system, protocol, collective, algorithm, architecture, or comparison.
---

# Illustrate

Create crisp, single-viewport interactive HTML/SVG diagrams for T3 Code (`html_preview` + `html_render`) optimized for live chat speed and immediate visual intuition.

## 1. Execution & Fast Routing (T3 Code)

- **Scratch output path:** Write temporary `.html` diagrams to a scratch/temp path (never dirty the user's git workspace unless they asked to save the file in the repo).
- **In T3 Code, if you are NOT already `claude-opus-5-5`:**
  1. Check `orchestrator_capabilities` (if not already called in this thread).
  2. If `claudeAgent` with `claude-opus-5-5` is available, delegate via `delegate_task` (`providerInstanceId: "claudeAgent"`, `model: "claude-opus-5-5"`, `options: { "fastMode": true, "effort": "low" }`, `role: "design"`, `mode: "async"`). Pass the concept, concrete small numbers/examples, scratch `.html` path, and the Design Grammar below. Instruct the child to write the file, run `html_preview` once to verify, fix any visual bug, and return ONLY the file path and `contentHeight` (no `html_render`).
  3. When the child completes, immediately call `html_render` with that path, `height: contentHeight`, and a concise `title`.
  4. If `claude-opus-5-5` is unavailable (or outside T3 Code), build the standalone `.html` directly instead of blocking.
- **If you ARE already `claude-opus-5-5`:** Build directly (no delegation hop), run `html_preview`, fix any visual bug, and call `html_render`.
- Note: `html_preview` and `html_render` may be deferred T3 tools (discover via `tool_search` if not declared directly).

## 2. Design Grammar

Design so the core intuition lands in <2 seconds:

- **Document & Theme:**
  - Complete standalone `<!doctype html>` file (never use fragment-only skills).
  - Readable, unminified CSS/JS. No background color on `html`, `body`, or the outer wrapper.
  - Use T3 Code's `:root` theme variables with sensible fallbacks: `--foreground`, `--muted-foreground`, `--border`, `--card`, `--secondary`, `--primary`, `--primary-foreground`, `--chart-1`..`--chart-6`, `--font-sans`, `--font-mono`.
  - Explicitly set `fill: var(--foreground)` / `var(--muted-foreground)` on SVG `<text>` (un-styled SVG text defaults to black and disappears in dark mode).
  - Never combine `border-left` / single-side inset shadow with `border-radius` on cards; use uniform full-perimeter 1px borders.
- **Layout & Footprint:**
  - Design for `728px` reply width and keep total height compact (**~420–580px**) so it fits in one viewport without scrolling.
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

## 3. Fast Visual QA

1. Call `html_preview` on the `.html` file.
2. Inspect the rendered PNG for text overlap, clipping, low contrast (especially dark-mode SVG text), or cramped spacing.
3. If anything is broken or unclear, fix and re-preview once; otherwise ship via `html_render` with the exact `contentHeight`.
