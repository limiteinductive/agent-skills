# Operating Regimes & Real-Time Migration Playbook

Reference for Step 0 of `agent-harness`. Patterns that excel in multi-hour autonomous coding runs frequently break ~2–3s interactive agents (and vice versa). Match every architectural choice to the regime.

## 1. Real-Time Interactive Agents (~2–3s Time-to-Commit, Live UI)

Examples: live coding/interview coaches, streaming pair assistants, real-time copilot overlays.

### What Does NOT Transfer From Coding Agents
- **Multi-turn exploratory tool loops (`read -> think -> write -> read`):** Each round-trip costs at least one full TTFT, blowing a ~2–3s budget. Do not expose live read tools on the hot path; **pre-inject current state** (active UI state + recent sanitized events) and return one batch of typed mutation ops.
- **Blocking generator/evaluator loops or multi-round reviewers:** Zero blocking LLM review rounds fit the latency budget. Move verification to millisecond pre-commit code invariants, an async background auditor emitting corrections as new events, and offline replay.
- **Post-merge rollback mentality:** Once a wrong update hits the user's screen, it already hijacked their attention. Keep optimistic concurrency (`basedOnRev` CAS, no locks), but enforce schema/capacity/dwell invariants synchronously before render.
- **Mid-session hard context resets:** Cold-cache resets spike latency mid-conversation. Compact in **block epochs at quiet moments** and prewarm the new prefix before the next hot turn.
- **Isolated VMs & credential vaults (when no arbitrary code executes):** When the agent only emits typed UI/state ops, the deterministic reducer *is* the sandbox — **provided rendered outputs are strictly inert** (plain text or sanitized AST; no auto-fetched URLs, Markdown images, or executable HTML that injected OCR/speech could abuse to exfiltrate transcripts). Always treat raw OCR, screen text, and external speech as untrusted data (`ax`).

### Mandatory Real-Time Invariants (And 5 Naive-Agent Migration Traps)
When replacing a brittle heuristic pipeline with a frontier model + typed state tools, enforce these invariants on day one:

1. **Prevent KV-cache thrash and cold-start spikes:** A per-turn sliding window or mutable state near the top shifts the prefix every call; idle backoff exceeding the provider cache TTL or an un-prewarmed compaction epoch causes the same cold-start spike on the next hot turn.
   - *Code invariant:* Keep static prompt + tool declarations + block-compacted history at the top and put mutable live snapshots in **one uncached trailing slot**; trim history in block epochs (not line-by-line); add **TTL-aware keep-warm** (bounded by an idle horizon and governed by the session spend breaker) and **post-compaction prewarm**; assert shared-prefix hash equality `hash(tokens_{t+1}[:prefix_len_t]) == hash(tokens_t[:prefix_len_t])` at the Block 1–3 cache breakpoint outside explicit compaction epochs or user-initiated rebuilds and alert on cached-token ratio drops (verify actual provider cache semantics empirically).
2. **Prevent hot-path latency blowups:**
   - *Code invariant:* Single inference on the hot path with pre-injected state (no read tools), constrained decoding (`strict` / `response_schema`) to avoid syntactic repair, batched ops applied atomically (if a semantic repair turn runs, it must share the remaining outer trigger `ttlMs`), and a hard `AbortController` deadline logging `expired`.
3. **Prevent runaway polling & self-trigger feedback loops:** Polling static frames or letting the agent's own state mutation re-trigger the watcher burns budget endlessly.
   - *Code invariant:* Demote local diffing from semantic veto to wake trigger: trigger only when `(maskedFrameHash, transcriptSeq, userActionSeq)` changes — masking PiP thumbnails, cursors, animations, and **the agent's own rendered overlay**. Track user-origin state via `userActionSeq` instead of raw `stateRev` — or, if tracking `stateRev`, synchronously advance the gate watermark to `committed.newRev` on every agent commit — and exclude `origin: "agent"` state-mutation events from re-triggering inference. Enforce a token-bucket rate limiter, session spend breaker, and exponential backoff on periodic reconcile timers or unmasked perceptual-jitter `noop`s.
4. **Prevent overlapping-inference races AND abort livelock:** Running concurrent inferences causes out-of-order commits that resurrect deleted items, while unconditionally aborting the in-flight call on every newer speech/typing delta causes **starvation/livelock** whenever input arrives faster than latency (zero commits, constant prefill burn).
   - *Code invariant:* Use **single-flight execution + a depth-1 coalescing waiting slot** that **merges** incoming event deltas (logging each absorbed trigger as `merged{intoSeq}` so utterances are never lost and conservation holds while the single coalesced carrier remains `queued`) and lets the 1 in-flight call finish, reconciling on commit via `basedOnRev` CAS. Reserve `AbortController.abort()` on the in-flight call strictly for `ttlMs` expiry, epoch-invalidating control commands (`reset`, session/mode switch), or explicit material invalidation bounded by a **mandatory** starvation cap (max `K` consecutive aborts, then let the call finish — optionally also restricting aborts to pre-first-token). Assign entity IDs in the reducer and return typed errors on unknown IDs.
5. **Prevent UI churn or `noop` collapse (for live-deck / overlay UIs):** Unconstrained models either spam items per turn and jitter-rewrite text, or collapse into safe `noop`s.
   - *Code invariant:* One global new-item cap across *all* output classes (e.g., code + spoken), viewport-derived capacity (not hardcoded pixel breakpoints), minimum dwell time before non-urgent replacement (gated on a model-supplied `urgent: bool` field, never code-inferred urgency), coalescing restricted strictly to **exact duplicates after line-ending / trailing-whitespace normalization only** (never collapsing leading or internal whitespace, which is semantic in Python/YAML/Makefiles, and never fuzzy edit-distance heuristics that swallow `<` vs `<=` fixes) and exact `A -> B -> A` state-hash cycles within a dwell window — logging every coalesced op in `opsDropped` — plus a required `noop_reason` enum with `noop` rate monitored.

**Shadow-mode cutover rule:** When replacing a deterministic verifier with model-judged completion (where the model grades its own prior output), run the new agent loop in **shadow mode on recorded sessions** first and validate via `llm-evals` before cutover.

---

## 2. Long-Running Coding & Cloud Agents

Examples: autonomous repo builders, multi-hour debugging/refactoring runs, background PR agents.

- **Decouple Brain, Hands, and Session:** Keep the durable append-only event log (**Session**) separate from the stateless harness/model loop (**Brain**) and disposable execution sandboxes (**Hands**: `execute(name, input) -> string`). Crashes reconstruct Brain from Session without losing work; lazy container provisioning cuts startup latency.
- **Tool hierarchy & context efficiency:** Follow `ax` Principle 3 for general vs. narrow tool selection. Load specialized tools via deferred discovery into trailing tool results (never mutating Block 1 `tools`), and use Programmatic Tool Calling (PTC) for multi-step loops, filtering, and out-of-context PII tokenization.
- **Sandboxing & credentials (code-enforced):** Pair OS-level filesystem isolation (**writes confined to CWD, with `.git/hooks`, `.git/config`, and harness/IDE/CI config paths mounted read-only inside the OS sandbox**) with an external network-proxy egress allowlist — either without the other leaks or permits unsandboxed host execution. Keep **zero credentials inside the sandbox**; inject auth strictly in the external egress proxy/vault after verifying host/branch. Backstop repo-local rules with CI, `CODEOWNERS`, and branch protection (cloud sessions may ignore repo hooks).
- **State & context continuity:** Persist machine-mutated progress/feature checklists in structured **JSON** (models corrupt Markdown checklists more often than JSON). Compact at discrete thresholds (fork unmutated cached prefix first if summarizing, then replace history with `[summary + pointers + raw tail]`). Attach truthful elapsed time / SLA bounds as trailing event metadata — never fake countdowns that induce premature stopping.

---

## 3. Scheduled & Unattended Automations

Examples: daily digests, triage bots, incident monitors, recurring repo maintenance.

- **Cursor safety for late arrivals:** Use a **server sync token** when available, or a **high-water mark + bounded overlap window + ID deduplication** (never a bare un-overlapped timestamp cursor that drops late arrivals, and never a fixed lookback without persistent state).
- **Explicit read failures & run liveness:** Treat API/MCP read errors as explicit `source_unavailable` alerts — never silently report "no new items." Maintain a **missed-run heartbeat** (so silent scheduler outages alert) and an **overlapping-run lease** (preventing concurrent duplicate cron runs).
- **Two-phase idempotent external writes:** Follow the canonical sequence in [state-and-outcomes.md](./state-and-outcomes.md) §5 (`verify -> pending -> execute -> ack -> commit`, else `uncertain: maybe_posted` + halt cursor + reconcile on restart).
- **Outcome-calibrated approvals:** Tune human-approval classifiers against empirical outcomes (incidents, reverts, fix-forwards), not subjective review-comment counts.

---

## 4. Multi-Agent Teams

- **Economic bar:** Multi-agent topologies burn roughly **~4× single-agent** (**~15× chat**) tokens and add coordination overhead. Justify with clear breadth-first parallelism, context-isolation payoff, or hard wall-clock deadlines.
- **Four-rung escalation ladder (climb only as needed):**
  1. Single-threaded agent with clean tools and context (default).
  2. **`Agent-as-a-Tool` (MapReduce)** fan-out with strict output schemas: workers are read-only over repo/shared state, writing bulky outputs only to **isolated per-worker scratch paths** (or harness-captured blobs) and returning compact pointers.
  3. Bounded stateful worker pool (isolated worktrees/VMs, transactional shared state, single-owner memory pages).
  4. Peer-to-peer teams (requires frontier capability on every node plus deadlock/conflict/shutdown infrastructure).
- **Avoid shared-state writer divergence:** Parallel code writers without shared trajectories make conflicting implicit assumptions. Give concurrent writers isolated branches/worktrees/VMs with deterministic conflict detection (merge queue or transactional DB tables), and ensure code — never unconstrained agent-to-agent approval chains — owns merge/policy gates.
