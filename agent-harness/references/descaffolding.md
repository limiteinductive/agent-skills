# Harness Unhobbling & De-Scaffolding Audit Protocol

Reference for De-scaffold mode of `agent-harness`. Scaffolding built as a crutch for weaker models becomes a latency, cost, and capability ceiling as frontier models improve. Treat every non-model constraint as a depreciating asset that must re-earn its keep on every model upgrade (*"build to delete"*).

## Stage 1 — Inventory & Apply the Scaling Test

Enumerate every pre-gate, boolean suppression flag, regex/OCR filter, prompt prohibition, tool wrapper, reviewer pass, speculative pipeline, and retry loop in the harness. Ask **The Scaling Test**:
> *If the underlying model became 100× smarter and 5× cheaper tomorrow, would we still need this code for safety, state physics, or physical UX bounds?*

Classify every layer into one of three buckets:

1. **Bucket A — Hard Invariants (Do Not Delete; Enforce Deterministically in Code):**
   - Paired OS + network-proxy sandboxes (`.git/hooks`, `.git/config`, and harness/IDE/CI configs read-only), out-of-sandbox credential vaults, and inert UI rendering.
   - Typed error-vs-content channels and closed `Outcome` accounting (`raw_arrivals == filtered + triggers_admitted`; `triggers_admitted == Σ outcomes_terminal + |in_flight| + |queued|`).
   - Single boot-validated model/provider registry and single Session log for live + virtual-clock replay.
   - Atomic CAS state commits (`basedOnRev`), two-phase external writes, and explicit command TTLs (`ttlMs` including `reset`).
   - Retry/reconcile/review attempt caps, backoff, no-progress caps, rate/spend breakers, and cross-type viewport capacity caps.
   - KV-cache prefix stability and non-derivable domain/hazard warnings (`ax`).
2. **Bucket B — Semantic Authority Trapped in Code (Migrate to Model via Clean Tools):**
   - Heuristic pre-gates vetoing model verdicts (e.g., pixel-motion suppression flags clearing obsolescence decisions).
   - Literal-string/identifier verifiers grading semantic equivalence (e.g., demanding exact variable names when equivalent code is valid).
   - Hardcoded prompt rules that contradict live user intent (e.g., practice-mode hint bans left active during live debugging).
3. **Bucket C — Suspect Model Crutches (Default Verdict: Ablate & Delete):**
   - Inline blocking 2nd-pass reviewers / reflexion calls lacking a different oracle.
   - Prompt verification rituals (*"double-check your work"*), prompt shouting (`CRITICAL`/`MUST`), and fake countdowns.
   - External cognitive prosthetics once native in base weights (dedicated `<think>` tools, constant `todo.md` rewriting, forced specialist org-charts, rigid failure-only memory heuristics).
   - Shadow speculative pipelines duplicating the primary lane.

*(Treat published deletion numbers from coding-agent blogs strictly as **hypotheses to ablate on your actual target model and regime**, never as unverified laws.)*

## Stage 2 — Pre-Ablation Instrumentation & Context Cure

Do not run deletion ablations on an uninstrumented or starved harness:
1. **Verify drop & spend accounting:** Confirm live/quiescent outcome conservation, pre-trigger `filtered` logging, and single-stream live-vs-replay parity. Audit any pre-gate dropping a large share of upstream positive detections (e.g., `> 20%` as a starting triage threshold) or burning a high share of session spend on idle/no-op states (e.g., `> 10%`).
2. **Cure context starvation first:** Before keeping any crutch, verify the primary model receives clean, speaker-separated, unstarved context with its own prior outputs kept distinct from user inputs.

## Stage 3 — Falsifiable 3-Slice Knockout Ablation

Evaluate `Current Stack` vs. `Stack − Crutch_X` (and a clean bottom-up `Single-Call + Hard Invariants` baseline) on the **actual production model** (`ax`, `llm-evals`) across **three virtual-clock replay slices**:

1. **Unbiased Production Slice:** Representative real sessions sized for paired MDE per `llm-evals` against a **pre-registered non-inferiority margin `δ`**, measuring task quality, time-to-commit p50 & p95, total session cost (including wasted gates and cache misses), and user-visible state churn.
2. **Historical Trap / Edge Slice:** Targeted regression suite of the exact failure cases the crutch claimed to guard (e.g., webcam PiP motion over static code, valid variable renaming, IDE toolbar OCR noise, live bugs during practice cues) — graded as **must-pass `k/k` (all `k` trap cases passing, `0` regressions)**, never pooled into an underpowered CI.
3. **Idle / No-Op Slice:** Static screens, silence, and non-task windows measuring false-trigger spend and output sprawl.

**Decision Matrix:**
- **DELETE** if `Stack − X` causes `0` hard-invariant violations, achieves **paired CI lower bound `>= -δ`** on Slice 1 (powered for MDE — never passing merely on `p > 0.05` at tiny `N`), passes **`k/k` (`0` regressions)** on Slice 2 traps, and holds Slice 3 idle spend within budget while cutting latency, cost, or complexity. *(Never delete a prose guardrail before its replacing code check exists, and never delete `100%` CI regression guards — per `llm-evals`, `100%` pass is their steady state.)*
- **COLLECT MORE DATA** if Slice 1 is underpowered / inconclusive (e.g., paired CI lower bound `< -δ` while the point estimate is non-inferior, or sample below MDE): do not delete until Slice 1 is expanded to power.
- **CONVERT TO CODE INVARIANT** if removing `X` exposes a real physics/state/UX bug (e.g., card overflow -> deterministic viewport cap; transport 429 leak -> typed error channel).
- **KEEP WITH EXPIRY TAG** *only* if removing `X` causes a reproducible semantic regression that clean context + a 1-line plain-*why* rationale cannot fix. Tag in code:
  ```text
  CRUTCH(model="<pinned-snapshot>", added="<YYYY-MM>", repro_trace="<trace-id>")
  ```

## Stage 4 — Model-Upgrade Sweep

On every frontier model upgrade, re-run the 3-slice knockout suite **bottom-up from the zero-crutch invariant core**. Every `CRUTCH(...)` tag must re-earn its keep against the new model or be deleted.

---

## Worked Example: Migrating a Live Coding Coach (Mew `ScreenProblemWatcher` → Agent + Deck Reducer)

*Context: Mew is a ~2–3s real-time desktop + phone-mirror interview coach whose 4,000-line heuristic pipeline dropped 25 consecutive valid bug detections while burning 64% of spend on idle gates and leaking 429 errors into answer history.*

- **Delete / Demote:** Remove the multi-flag veto lattice, delete literal-variable-name verifiers, delete the shadow speculative auto-answer pipeline in standalone mode, and skip blocking 2nd reviewers on the hot path. Demote local frame/transcript diffing strictly to a **PiP- and overlay-masked wake trigger** (logged as `filtered`, never a semantic veto).
- **Hand Semantics to the Model:** One hot-path inference on pre-injected state (clean speaker-labeled transcript separate from active deck + current frame) emitting one atomic batch of typed deck ops (`upsert`, `retire`, `mark_done`, `noop(reason)`) with `urgent: bool` and evidence citations.
- **Keep Hard Invariants in Code:** Single Session event log (`origin` + timestamps + filter drops); single boot-validated model registry; typed control-vs-content error channel; single-flight + coalescing depth-1 slot (`merged{intoSeq}`); `basedOnRev` CAS atomic commits + reducer-assigned IDs + inert phone rendering; conservation law (`raw_arrivals == filtered + admitted`; `admitted == terminal + in_flight + queued`); explicit `ttlMs` (including `reset` preemption); viewport-derived cross-type card cap + line-ending/trailing-whitespace exact-duplicate and cycle dwell guards + `noop` backoff + spend breaker; heartbeat `/healthz` + independent offline badge; cache keep-warm/prewarm.
- **Validate:** Shadow-run on recorded sessions across all 3 slices with a virtual clock before cutover (`llm-evals`).
