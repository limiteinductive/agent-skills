---
name: illustrate
description: Fast, high-clarity interactive HTML/SVG technical diagrams and visual explainers in T3 Code. Use whenever the user asks to illustrate, visualize, diagram, or "help me see" a system, protocol, collective, algorithm, architecture, or comparison.
---

# Illustrate

Create crisp, single-viewport interactive HTML/SVG diagrams for T3 Code (`html_preview` + `html_render`) optimized for live chat speed and immediate visual intuition.

## 1. Execution & Fast Routing (T3 Code)

- **Scratch output path:** Write temporary `.html` diagrams to a scratch/temp path (never dirty the user's git workspace unless they asked to save the file in the repo).
- **Top-level routing only** (subagents/children always build directly and never delegate again):
  - If you are a top-level agent in T3 Code and NOT already `claude-opus-5-5`:
    1. Check `orchestrator_capabilities` (if not already called in this thread) and use the exact provider and option IDs it reports.
    2. If `claudeAgent` with `claude-opus-5-5` is available, delegate via `delegate_task` with `target: { providerInstanceId: "claudeAgent", model: "claude-opus-5-5", options: { fastMode: true, effort: "low" } }`, `role: "design"`, `mode: "async"`. Pass the concept, concrete small numbers/examples, scratch `.html` path, and the Design Grammar + Visual QA rules below. Instruct the child to write the file, run `html_preview` on the **final** revision in both dark and light themes, and return ONLY the file path and verified `contentHeight` (no `html_render`).
    3. If the child cannot run `html_preview`, have it return the file path only; the parent then runs Visual QA (`html_preview` in both themes) and fixes any issue before calling `html_render`.
    4. Once you have a verified file path and `contentHeight` from the final revision, call `html_render` with that path, `height: contentHeight`, and a concise `title`.
    5. If `claude-opus-5-5` is unavailable: if the user explicitly requested that model, report it unavailable; otherwise (or outside T3 Code) build the standalone `.html` directly.
  - If you ARE already `claude-opus-5-5` (or a delegated child): build directly, run Visual QA, and call `html_render` (parent only; children never call `html_render`).
- Note: `html_preview` and `html_render` may be deferred T3 tools (discover via `tool_search` if not declared directly).

## 2. Design Grammar

Design so the core intuition lands in <2 seconds:

- **Document & Theme:**
  - Complete standalone `<!doctype html>` file (never use fragment-only skills).
  - Readable, unminified CSS/JS. No outer background, card, border, title banner, or side padding (matching `html_render`).
  - Use T3 Code's `:root` theme variables with sensible fallbacks: `--foreground`, `--muted-foreground`, `--border`, `--card`, `--secondary`, `--primary`, `--primary-foreground`, `--chart-1`..`--chart-6`, `--font-sans`, `--font-mono`.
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

1. Call `html_preview` on the `.html` file with both `appearance: "dark"` and `appearance: "light"`.
2. Inspect both rendered PNGs for text overlap, clipping, low contrast (especially SVG `<text>` in dark mode), or cramped spacing.
3. If anything is broken or unclear, fix and re-preview the **final** revision in both themes until clean; then ship via `html_render` with the exact `contentHeight` from that final preview.
