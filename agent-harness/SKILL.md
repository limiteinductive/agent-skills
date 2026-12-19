---
name: agent-harness
description: >-
  Design, audit, or de-scaffold the runtime harness around an LLM agent —
  event/wake loops, code-vs-model authority boundaries, outcome accounting,
  budgets and TTLs, transactional CAS state, KV-cache prefix stability,
  verification topology, sandboxing, and multi-agent flows. Use when an agent
  silently drops verdicts, burns idle budget, flickers or corrupts state,
  migrates from a heuristic pipeline to model-with-tools, or upgrades to a
  stronger frontier model.
---

# Agent Harness & Runtime Flows

**Core invariant (the layer swap):** **Code owns physics, authority, state transitions, bounds, and observability; the model owns semantics, salience, planning, and recovery.** Every raw arrival is either logged as a pre-trigger filter drop or admitted (`raw_arrivals == filtered + triggers_admitted`), and every admitted trigger must end in exactly one logged terminal outcome (`triggers_admitted == Σ outcomes_terminal + |in_flight| + |queued|`, counting every trigger still waiting in the queue).

## Cross-Skill Boundaries
- **`ax`** (*"What does the model read and write at a boundary?"*): static tool/MCP/CLI schemas, general-vs-narrow tool selection, docs, and LLM-to-LLM context views.
- **`agent-harness`** (*"How does the system around the model run, decide, and spend?"*): runtime loops, wake/concurrency control, authority split, typed error channels, budgets/TTLs, transactional state, KV-cache stability over time, sandboxing, verification placement, and de-scaffolding.
- **`llm-evals`** (*"Does it work, and how do we know?"*): trace error analysis, benchmark audits, replay ablations, calibrated judges, and statistical inference.

## Step 0 — Classify the Operating Regime First
*(Full regime playbooks & real-time migration traps: [references/regimes.md](./references/regimes.md))*

Do not transplant long-running coding-agent patterns onto low-latency interactive agents (or vice versa):

| Regime | Latency & Loop Shape | State & Verification Placement | Key Failure Trap |
|---|---|---|---|
| **Real-time interactive** (e.g., live coach / UI copilot) | ~2–3s time-to-commit; single hot-path call with **pre-injected state** (no read-tool round-trips); single-flight + coalescing depth-1 slot; cheap change-gate wakes only. | Atomic CAS reducer commits with inert UI rendering; millisecond code checks inline; async auditor + virtual-clock replay; block-epoch compaction + cache keep-warm/prewarm. | Heuristic vetoes dropping valid verdicts; abort livelock on continuous input; idle re-arm or self-trigger loops; blocking LLM reviewers on hot path. |
| **Long-running coding / cloud** | Multi-turn autonomous loop; decouple Brain (harness), Hands (`execute`), and durable append-only Session log. | Discrete-epoch compaction before lossy summaries; JSON progress state; paired OS + network-proxy sandbox (`.git/hooks`, `.git/config`, and harness/IDE/CI configs read-only; zero in-sandbox credentials); protected acceptance oracles. | Context rot; oracle/test tampering; unguarded hook retries; stale prompt crutches kept across model upgrades. |
| **Scheduled automations** | Unattended periodic/event runs; server sync tokens or high-water mark + overlap + ID dedup; missed-run heartbeat + run lease. | Explicit `source_unavailable` (never silent empty); two-phase external writes (`verify -> pending -> execute -> ack -> commit`, else `maybe_posted`); outcome-calibrated approval gates. | Duplicate writes on timeout; dropped late arrivals; silent skipped runs. |
| **Multi-agent teams** | Justify ~4× single-agent (~15× chat) token overhead first; start with single-threaded or isolated-scratch `Agent-as-a-Tool` MapReduce before pools or peer teams. | Isolated VMs/worktrees + transactional shared state + single-owner memory pages; code-owned gates and call/round budgets. | Conflicting implicit assumptions across parallel writers; **agent bureaucracy** (agent-to-agent approval gates with no external oracle). |

---

## The Seven Runtime Harness Invariants
*(Full mechanics: [references/state-and-outcomes.md](./references/state-and-outcomes.md), [references/context-and-cache.md](./references/context-and-cache.md), [references/verification-and-topology.md](./references/verification-and-topology.md))*

1. **Authority split (sound invariants & policy vs. semantic judgment):** Deterministic code may block or veto only on (a) properties it decides soundly (schema, CAS `rev`, viewport/budget caps, lexical format checks when the defect itself is lexical), or (b) explicit fail-closed safety/authority policy (egress allowlists, secret/PII scanners — logged as `PolicyDeny` and escalable). Cheap detectors/OCR/motion filters may decide when to *wake* the model, never use lossy proxies to silently veto *semantic* verdicts.
2. **Closed outcome accounting & typed error channel:** Log pre-trigger ingestion filter drops (`filtered`) and resolve every admitted trigger to one terminal state (`committed | noop | merged | rejected | superseded | expired | uncertain | failed`), banning bare early returns on ingestion, dispatch, and commit paths. Keep provider/transport faults (`429`, timeouts, aborts) strictly on a typed control channel (logged to the ledger, never emitted as assistant content or persisted to user history); return exhausted tool-domain errors to the agent as typed tool results.
3. **Centralized budget, TTL & config policy:** One boot-validated provider/model registry across all lanes (no per-lane default drift or unvalidated casts). One policy object owns attempt caps, backoff, no-progress caps, rate/spend breakers, cross-type output limiters, and explicit `ttlMs` on queued commands (including `reset`; explicit `ttlMs: null` only for durable reconcile commands bounded by attempt caps).
4. **Single source of truth & true liveness:** One sequence-numbered Session event log (with `origin: external | user | agent | harness`, ingest timestamps, config version, and filter-drop records) feeds live inference, deterministic projections, persistence, UI, and virtual-clock offline replay — zero independent pipelines or shadow legacy lanes. Derive `/healthz` and connection badges from per-lane heartbeats independent of content/video flags.
5. **Transactional state & atomic commits:** Single writer per user-visible state object; apply each inference batch atomically via compare-and-swap (`basedOnRev`), with reducer-assigned IDs, explicit all-or-nothing or `opsDropped`-logged clamping, and two-phase external writes.
6. **KV-cache stability & context-before-effort:** Keep a monotonic prefix (`static system + tool declarations -> static rules -> append-only turns`); inject dynamic state and truthful wall-clock/SLA metadata via trailing events; avoid unbudgeted per-turn prefix/tool-list mutations or mid-transcript model swaps (load discovered schemas into trailing tool results; budget compaction epochs; handle user-initiated model switches by rebuilding a fresh loop from the durable Session log; keep-warm/prewarm in real-time regimes). Cure context starvation before raising effort or adding passes.
7. **Proportional, tamper-proof verification:** Escalate in order: `context -> deterministic check -> effort -> async auditor -> blocking reviewer`. Add a blocking LLM reviewer only on async high-stakes tasks when it has a **different oracle** AND replay ablation proves net catch value over false edits; cap cyclic loops (`<= 3` default rounds, diff-only re-review); protect pre-existing/held-out oracles and base-branch configs without blocking new test additions; pair OS + network-proxy sandboxing with capability-separated untrusted reading, out-of-sandbox credentials, and reasoning-blind permission checks.

---

## Modes

- **Audit mode:** Classify regime; trace one trigger end-to-end across every lane and list every exit path, shadow pipeline, unlogged drop, missing TTL, and split stream. Check `raw_arrivals == filtered + triggers_admitted`, `triggers_admitted == Σ outcomes_terminal + |in_flight| + |queued|`, and idle-spend share.
- **Design mode:** Lock the regime, authority map, closed `Outcome` union, central budget/TTL policy, single event log, CAS state schema, and KV-prefix layout *before* writing loop code. Hand tool schemas/hierarchy to `ax` and replay harness design to `llm-evals`.
- **De-scaffold (Unhobbling) mode:** *(Full 4-stage protocol & worked example: [references/descaffolding.md](./references/descaffolding.md))*
  1. Classify every non-model layer via the **Scaling Test** (if the model were 100× smarter tomorrow, would code still be needed for safety, state physics, or UX bounds?) → `Hard Invariant`, `Semantic Authority` (move to model via tools), or `Suspect Crutch` (ablate).
  2. Fix telemetry/stream parity and cure context starvation first.
  3. Run a **3-slice knockout ablation** (`Production` sized for MDE with pre-registered margin `δ`, `Historical Trap` requiring `k/k` — all `k` trap cases passing, `Idle/No-Op`) on the **actual target model** (`ax`, `llm-evals`). Delete passing knockouts, convert real physics failures into code invariants, and tag surviving crutches `CRUTCH(model, added, repro_trace)` for bottom-up re-ablation on model upgrades.

## Hard Stops (Reject on Sight)
- Any ingestion/filter, dispatch, or commit exit path without a logged `filtered` event or terminal `Outcome`.
- Any provider/transport error serialized as assistant content or persisted to user history.
- Any lossy semantic heuristic (OCR/regex/pixel-diff/fuzzy-diff) silently vetoing a model verdict.
- Any blocking LLM reviewer on a low-latency interactive hot path, or any blocking reviewer missing either a different oracle or replay-ablation proof.
- Any unbudgeted per-turn tool-list mutation or mid-transcript model swap on a shared KV-cached prefix (reconstruct a fresh loop from the Session log on user-initiated model switches).
- Any queued command lacking an explicit `ttlMs` (or explicit durable `ttlMs: null` + attempt cap), or any cyclic loop/re-arm lacking an attempt cap and backoff.

## Output Contracts
- **Audit / De-scaffold mode:** Regime verdict + top ranked anti-patterns (`P0/P1/P2`) with trace/file evidence (`measured` vs. `inferred`); **Authority Map** (`Model` / `Code Invariant` / `Delete`); **Outcome Ledger** (every trigger → terminal states + silent paths found); **Budget/TTL Policy** diff; **3-Slice Replay Validation Plan** (time-to-commit p50/p95, session cost, idle-spend share, silent-drop count = 0 at quiescence, user-visible churn; handoff to `llm-evals`).
- **Design mode:** Regime classification, Authority Map, typed `Outcome` + error-channel contract, single-stream & CAS state schema, KV-prefix layout, Budget/TTL Policy, and `ax`/`llm-evals` handoffs.
