# State Integrity, Outcome Accounting & Budgets

Reference for Invariants 2–5 of `agent-harness`. Many production agent failures are mechanical runtime bugs — silent drops, leaked error strings, unbounded re-arms, missing TTLs, split feeds, and non-atomic UI writes — that survive any model upgrade unless fixed in code.

## 1. Closed Outcome Accounting (Zero Silent Drops)

Separate **pre-trigger ingestion filtering** from **admitted triggers** so nothing disappears silently and offline replay can ablate ingestion filters:
- **Pre-trigger filter events:** Log raw arrivals and ingestion filter drops (`{ kind: "filtered", reason: Echo | PipNoise | UnchangedWake }`) to the Session log.
- **Admitted trigger terminal `Outcome` union:** Every trigger admitted past the change gate must terminate in **exactly one** member of this exhaustive union, logged with `(trigger_seq, stage, reason, latency_ms, cost_usd)`:

```text
Outcome =
  | { kind: "committed",  newRev: int, opsApplied: int, opsDropped: [{op, reason}] }
  | { kind: "noop",       reason: NoopReason }
  | { kind: "merged",     intoSeq: int }
  | { kind: "rejected",   reason: SchemaError | StaleRev | CapacityCap | CapExhausted | PolicyDeny | RateOrSpendLimit }
  | { kind: "superseded", bySeq: int, inQueue: bool }
  | { kind: "expired",    ttlMs: int, elapsedMs: int }
  | { kind: "uncertain",  state: "maybe_posted", idempotencyKey: string }
  | { kind: "failed",     errorClass: ToolError | TransportError | HarnessBug }
```

*(Use `merged{intoSeq}` when a waiting trigger's delta is folded into a coalesced queued carrier so utterances are never lost and drop audits stay distinct from `superseded`. Use `CapExhausted` when `maxAttempts` or no-progress caps terminate a loop. Internal retries or single-turn schema repairs log as non-terminal **attempt** spans under the parent `trigger_seq` — or mint a new counted child `trigger_seq` — so terminal outcome counts never drift. For batched commits, either reject all-or-nothing on invariant violation or log every clamped/coalesced op explicitly in `opsDropped` so silent drops cannot hide at op level.)*

**Enforcement invariants:**
- **Ingestion, live & replay conservation law:**
  - At ingestion: assert `raw_arrivals == filtered + triggers_admitted` (harness-minted triggers — child retry seqs, `StaleRev` re-triggers, restart reconciles, timer ticks — are appended to the Session log as raw arrivals with `origin: harness` and pass ingestion like any other).
  - In live `/healthz`: assert `triggers_admitted == Σ outcomes_terminal + |in_flight| + |queued|` (where `|queued|` counts admitted triggers currently waiting — 1 for the existing admitted trigger serving as the coalesced carrier once subsequent absorbed triggers log `merged{intoSeq}`), with zero bounded-TTL `in_flight`/`queued` items older than `ttlMs + graceMs` (exempting durable `ttlMs: null` reconcile commands, which are bounded by `maxAttempts`), and `|in_flight| <= 1` in single-flight mode.
  - At drained CI replay / shutdown quiescence: assert `triggers_admitted == Σ outcomes_terminal`.
- **Ban bare early returns:** Lint/review ingestion/filter, dispatch, and commit paths so no branch can `return` or `return null` without recording `filtered` or a terminal `Outcome` and advancing/backing off the trigger cursor.
- **Same-input alarm:** Alert (or trip circuit breaker) if the same `(inputHash, stateRev)` is evaluated more than twice with zero state progress.

## 2. Two-Lane Error Separation & Error Taxonomy

- **Control channel (provider/transport faults):** LLM-provider and network errors (`429`, `5xx`, stream aborts, outer timeouts) stay strictly on a typed control channel (`TransportError`, logged to the Session ledger) — **never** yielded as assistant tokens, rendered as normal content, or persisted to user history.
- **Agent tool channel (domain/tool faults):** Tool-side failures (`InvalidArguments`, `UnknownId`, `StaleRev`, `UnexpectedEnvironment`) remaining after Hands' bounded retry budget return to the model as typed tool results (`ToolError`) so the model can recover — never routed directly into user-facing content.
- **Harness-bug alerting:** Any unknown/uncaught exception (`HarnessBug`) triggers an immediate alert; track expected `ToolError`/`TransportError` rates against per-tool, per-model baselines.

## 3. Single Source of Truth (Config, Event Stream, Replay & Liveness)

- **One boot-validated provider/model registry:** Every lane (primary agent, wake classifier, verifier, compactor, background auditor) reads from one schema-validated registry that fails fast at startup on unknown provider prefixes or missing credentials. Never scatter per-lane defaults or unchecked type casts (`as Provider`).
- **Delete shadow lanes, don't flag-gate them:** Retired or legacy speculative pipelines must be deleted or hard-disabled at startup in standalone modes; never leave an unguarded listener active in the background.
- **Single sequence-numbered Session log for live & deterministic replay:** Record raw ingestion events, filter-drop decisions (`filtered`), `origin: external | user | agent | harness`, ingest timestamps, and active config version in one durable append-only log. Live inference, deterministic per-consumer projections, persistence, UI, and offline replay all read from that single log (banning independent pipelines). Drive offline replay with a **virtual clock** (advancing by logged ingest timestamps plus recorded or simulated call latency) so `ttlMs`, supersede, and dwell rules reproduce deterministically and ingestion filters can be ablated.
- **True heartbeat liveness:** Derive `/healthz` and client connection indicators from **time since last successful event per independent lane** — never from an unrelated sensor flag (e.g., video `streamEnabled` masking live audio coaching) and never suppressed by an early return when stale content is on screen.

## 4. Central Budget, Bound & TTL Policy

Replace scattered constants with one central policy object enforced at dispatch and commit boundaries:
- **Explicit `ttlMs` on every queued command:** Require `ttlMs` as a constructor/enqueue parameter on all queued commands (including `reset` and `refresh`) so buffered stale commands expire after reconnects. While a stale buffered `reset` expires via `ttlMs`, a fresh `reset` preempts in-flight and queued pre-reset work immediately. Allow explicit `ttlMs: null` (unbounded) **only** for durable reconcile commands (still bounded by `maxAttempts`).
- **Bounded loops & no-progress cap:** Every retry, reconcile, or re-arm path carries `(maxAttempts, baseBackoffMs, maxBackoffMs)` plus a **no-progress cap** (default: max 2 iterations changing neither `stateRev` nor `inputHash`).
- **Rate, spend & cross-type output limits:** Enforce a token-bucket trigger limiter, a session spend circuit breaker, and unified output caps spanning *all* item classes (e.g., `code + spoken <= viewportCapacity`, derived from viewport dimensions rather than a hardcoded pixel breakpoint).

## 5. Transactional State & Two-Phase External Writes

- **Single writer + CAS on `rev`:** Route all mutations to a user-visible state object through one deterministic reducer. Every agent batch carries `basedOnRev`; if `basedOnRev != currentRev`, either apply an explicit per-op rebase rule producing a single **all-or-nothing** commit, or reject cleanly (`StaleRev`), return the current snapshot, and re-trigger once.
- **Atomic commits (zero intermediate flicker):** Apply removes, updates, and inserts from one inference as a single revision increment — never stream `remove` before its replacement is ready.
- **Reducer-assigned IDs:** Never let the model invent primary keys; assign stable opaque IDs in the reducer and return typed `UnknownId` errors on invalid references.
- **Canonical two-phase external writes:** For non-transactional external APIs (Slack, GitHub, email):
  1. **Verify live target & dedup marker:** Re-check live target state and check destination for an existing marker/idempotency key (where APIs lack native idempotency keys, embed a deterministic marker at the destination).
  2. **Persist `pending(idempotencyKey)`** locally before calling out.
  3. **Execute** the external mutation.
  4. **Require explicit `ok + remoteId` ack** before committing the ledger/bookmark. On timeout or uncertain response, record `{ kind: "uncertain", state: "maybe_posted", idempotencyKey }`, halt bookmark advancement, and **reconcile on restart** as a new counted reconcile trigger (or non-terminal reconciliation audit record) via destination check — never emitting a second terminal `Outcome` for the original `trigger_seq`.
