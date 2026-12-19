---
name: ax
description: Audit or design LLM-facing interfaces — CLIs, tools/MCP schemas, AGENTS.md/skills, and LLM-to-LLM context/data views — using modern context engineering and Bitter Lesson principles (high signal, low constraint, code-enforced invariants). Use when agents misuse a tool/CLI, get confused by docs/context, or when designing an interface for other LLMs. For runtime agent loops, state integrity, budgets, and de-scaffolding, use agent-harness.
---

# AX — Agent Experience & Context-Interface Design/Audit

Audit or design interfaces that LLMs consume — **CLIs & tool/MCP schemas**, **agent docs & skills**, **LLM-to-LLM context/data views**, and **static prompt layers** — so they are high-signal, machine-ergonomic, and free of over-constraining boilerplate.

Guiding principle (*Freehand* / *Bitter Lesson* + Anthropic & OpenAI context/interface engineering): **give models clean ground truth, sharp tools, and hard code invariants — not walls of prose rules.** Scaffolds that act as crutches for weak models become cages for frontier ones.

## Start From the Consumer's Task

Clarify (from the request or codebase) who the consumer LLM is, what task it is trying to accomplish, what context it already has, and what mistakes are costly. Then pick the matching mode:

- **Audit mode (existing interface):** Inspect ground truth first — CI workflows, build/test configs (`Makefile`, `pyproject.toml`, `package.json`), tool schemas, prompt/context builders, and `--help` (only after verifying in source that a script safely parses `--help` without executing side effects). Resolve discrepancies between docs and runtime against *intended* behavior (runtime shows what happens, not always what should happen).
- **Design mode (new interface):** Use the principles below to design a minimal contract up front: operations & schemas/flags, output & error shapes, side-effect/authority boundaries, and context budget. Validate once a prototype exists.

## The 7 Modern AX Principles

Apply only the principles relevant to the surface in scope:

1. **Right altitude (don't over-constrain).**
   - *Avoid:* Brittle if-else prompt scripts, micromanaging workflows, or bloated `AGENTS.md` encyclopedias that fight frontier model judgment.
   - *Aim for:* `AGENTS.md` as a short map / table of contents (~100 lines) with progressive disclosure to deeper docs. Prompts state goals, environment facts, and sharp heuristics — not step-by-step choreography.
2. **Subtractive clarity (cut rot, keep non-derivable truth).**
   - *Avoid:* Duplicating commands or facts the model can read directly from `Makefile`, CI, code, or `--help`; stale rules competing with task context.
   - *Aim for:* Cut redundant prose first, **but preserve what cannot be derived from code**: decision rationale, rare failure traps, external/safety boundaries, and invariants. Never strip honest motivation/intent when cutting hype or bloat (replace overclaims with accurately scoped rationale rather than a bloodless shell), and never delete a prose guardrail before the code check that replaces it exists.
3. **Machine-ergonomic CLI, tool & schema contracts.**
   - *Avoid:* Interactive `[y/N]` prompts that hang; ANSI colors/spinners in `stdout`; missing `--json` / non-TTY structured output; unbounded output dumps; 40+ preloaded endpoint-mirror tools eating context every turn; opaque UUID-only parameters, free-string enums, ambiguous units/defaults, or mutually incompatible optional flags; unguarded mutations that duplicate side effects on retry/timeout.
   - *Aim for:* Minimal, workflow-grouped tools (defer/search rarely used tools); prefer general composable tools (shell / read-only SQL / editor) for sandboxed exploration when underlying schemas are clean, and reserve narrow typed tools for authority, mutation, or UI/state-machine boundaries; schemas that make invalid combinations hard to express (enums, unambiguous names like `user_id`, explicit defaults/units/paths, human-readable identifiers alongside IDs, and schema-level `input_examples` only for non-obvious serialization syntax — never behavioral trajectory scripts in system prompts); non-TTY structured output, chrome to `stderr`, bounded output with file/cursor pointers, batch inputs; clear read-only vs. mutating/destructive boundaries (`readOnlyHint`/`destructiveHint`/`idempotentHint` or explicit naming), authorization distinct from confirmation (`--dry-run`/`--yes`), and retry/idempotency safety (idempotency keys, stale-target checks, recovery from uncertain outcomes).
4. **Actionable errors & explicit state.**
   - *Avoid:* Cryptic errors, silent drops/stale state, or missing health/freshness signals (causing blind retry loops or acting on stale data).
   - *Aim for:* Distinct exit codes, structured error payloads with next-step recovery hints, and explicit freshness/staleness markers on async or cached state.
5. **Evidence-preserving context engineering (LLM-to-LLM views & judges).**
   - *Avoid:* Naive head/tail truncation that drops key evidence; verbose CoT or repeated polls/logs drowning out tool outputs; synthetic redaction tokens (`<REDACTED>`) that leak which harness or cohort produced a trace; feeding untrusted evaluated content without data boundaries (prompt injection); letting judges grade an actor's self-reported claims (`THOUGHT`/prose) as proof instead of tool output; uncalibrated verdict schemas.
   - *Aim for:* Deduplicate repetitive noise, cap low-signal chatter, lock in high-signal anchors (goal, start/end, latest edits, verification outputs) with pointers to full payloads; use neutral normalization; mark untrusted content explicitly; separate self-reports from verified tool evidence; require verifiable citations and check calibration against representative labeled cases.
6. **Code guardrails over prose rules.**
   - *Avoid:* Writing *"never do X"* in a prompt when X succeeds silently (unverified claims, schema drift, stale artifacts, hidden-field leaks).
   - *Aim for:* Enforce invariants deterministically at boundaries (schema validation, linters, CI/hook checks, citation/freshness verifiers, single choke-point types). At runtime execution boundaries, deterministic code may block/veto only on soundly decided formal properties or explicit fail-closed safety/authority policy — never use lossy heuristics (OCR/pixel/identifier regex) to silently veto semantic model verdicts (see `agent-harness`). Guard against Goodharting form gates: when automated checks measure only surface properties (length, density, lint, formatting), pair them with an operational substance check (e.g., blind reconstruction or downstream task verification) so models cannot pass every gate by stripping substance.
7. **Ground-truth parity.**
   - *Avoid:* Docs, schemas, or examples drifting from CI, current flags, or actual runtime behavior; silent deprecations.
   - *Aim for:* Single source of truth and automated CI doc-gardening / schema-parity linters; surface deprecated commands/flags with their replacement in `--help` and schemas.

## Validation (When Warranted)

Pick the cheapest check that resolves the material uncertainty — don't run expensive trials for obvious or trivial fixes, and **always distinguish static reasoning from measured results**:

- **Always test on the actual model(s) used for that task** (never use a weaker proxy model — optimizing for a weaker model rewards crutches that hurt frontier models, and vice versa).
- **Sandbox & read-only discipline:** Run behavioral or A/B trials in a scratch copy or sandbox with non-destructive tasks; never edit repo files or touch shared state during a read-only audit. Ask before costly or side-effecting runs.
- **CLIs / tools / schemas:** Run a cold target-model agent on a realistic task (no hints) and observe where it hesitates, mis-flags, loops, or wastes tokens.
- **Doc/prompt ablations:** Test removal/shortening on tasks that *actually exercise the content being tested* across multiple trials. Treat ablations as evidence, not automatic deletion authority for rare-failure warnings.
- **LLM-to-LLM views / judges:** Check both payload mechanics (evidence retention, budget split, leakage) *and* downstream task outcomes on representative labeled cases.

## Output

Lead with a plain-English verdict (the highest-leverage issues and what to change or cut first), then include only the sections that apply:
- **Audit mode:** Material findings only (skip padded PASS grids) — deletions/simplifications, interface/code/guardrail fixes, context/view fixes, minimal doc diffs, and validation results (measured vs. static).
- **Design mode:** Proposed contract (operations/schemas/flags, output & error shapes, side-effect/idempotency boundaries, context budget) and how to validate the prototype.

## Constraints

- **Read-only by default:** Audit and propose unless the user asks to apply changes.
- **Model- and harness-agnostic:** Do not hardcode specific models, CLIs, or proprietary subagent APIs into audited repos unless the repo itself targets them.
