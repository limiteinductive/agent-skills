# Context Engineering, KV-Cache Physics & Memory Hygiene

Reference for Invariant 6 of `agent-harness`. Context layout is governed by hardware KV-cache economics and attention signal-to-noise, not prompt prose style. *(For static tool schemas, general-vs-narrow tool selection, and `input_examples` rules, see `ax` Principle 3.)*

## 1. KV-Cache Prefix Immutability & Cache-Key Hygiene

Prefix cache misses multiply input latency and cost by up to an order of magnitude. Treat the prefix layout as an architectural invariant:

```text
[1. Static system prompt + full tool declarations]  (immutable)
[2. Static project/domain rules & map]              (immutable)
[3. Append-only session turns / block epochs]       (monotonic until compaction epoch)
[4. Trailing dynamic state / new events / clock]    (uncached tail)
```

- **Avoid unbudgeted per-turn prefix mutations:** Do not inject ticking timestamps, mutable mode flags, changing live snapshots, or non-deterministic JSON key ordering into Blocks 1–2. Deliver dynamic updates (file changes, mode shifts, truthful elapsed wall-clock / SLA milestones) strictly in Block 4 trailing user/tool/event messages. Explicit compaction epochs and user-initiated MCP connects are budgeted rebuilds, and user-initiated model switches reconstruct a fresh loop from the durable Session log — none of these are silent per-turn thrash.
- **Keep Block 1 tool declarations static:** Never add or remove tool schemas in Block 1 mid-session outside explicit budgeted rebuilds such as user-initiated MCP connects (unbudgeted mutation invalidates the entire prefix cache and induces schema hallucinations when history references removed tools).
  - For deferred tool discovery (`ToolSearch` / `defer_loading`), ensure discovered schemas land in **trailing `tool_result` messages** (via native `tool_reference`, a fixed generic `tool_call(name, args)` dispatcher, or CLI `--help`) — never by mutating Block 1's `tools` array.
  - Model workflow mode transitions (e.g., plan vs. execute) as **explicit state-transition tools** rather than mutating tool lists or relying on assistant prefill (which newer models may reject).
- **Watch non-text cache keys:** On providers whose prompt cache keys include request parameters, changing `tool_choice`, thinking/effort settings, or disabling tools can invalidate cached message prefixes. Verify actual provider cache keys empirically, and preserve identical request parameters across cache-safe forks.
- **Prefix affinity vs. multi-model routing:** Pin **one model snapshot** across the lifetime of a single KV-cached transcript prefix (alternating models turn-by-turn rebuilds cache and exposes out-of-distribution tool/reasoning blocks). Route across models *only* across isolated context boundaries: stateless `Agent-as-a-Tool` subcalls with clean text handoffs, offline cross-family judges (`llm-evals`), or failover onto a fresh loop reconstructed from the durable Session log.
- **Verify cache behavior empirically:** Assert **shared-prefix hash equality up to the Block 1–3 cache breakpoint** — `hash(tokens_{t+1}[:prefix_len_t]) == hash(tokens_t[:prefix_len_t])`, where `prefix_len_t` is the token boundary immediately before uncached Block 4 — across consecutive turns (outside explicit compaction epochs or user-initiated rebuilds), and alert on drops in provider-reported cached-token ratio.

## 2. Programmatic Tool Calling & Out-of-Context Filtering

- When a workflow loops, joins, or filters large API/MCP payloads, let a sandboxed script execute the fan-out (Programmatic Tool Calling) and print only the distilled result into context.
- Where sensitive fields (PII/tokens) only pass between tools, tokenize/detokenize deterministically in the tool client outside model context.

## 3. Error Retention, Ordered Compaction & Memory GC

- **Bounded ingestion + immutable active history + epoch compaction:**
  - Bound verbose tool/error output *at ingestion* (keep concise actionable summary + pointer to full log file).
  - Absorb transient transport retries (`429`/`503`) inside Hands before context entry.
  - Keep unresolved domain/tool failures **immutable in the append-only session block (`Block 3`)** so the model sees the failure and adapts — strictly isolated from user-facing content channels.
  - Collapse *resolved* error loops only during an explicit compaction epoch.
- **Correct compaction order (never break the summarizer's cache):**
  - Do not strip pointers per-turn on a sliding window (mutating early turns in `Block 3` breaks the KV cache on every turn in *both* coding and real-time agents).
  - At a discrete compaction threshold: if running an LLM summary, **fork the unmutated parent prefix (`Blocks 1–3`) first** (keeping identical system prompt, tools, and cache-key parameters, appending the compaction instruction as a trailing message), and **only afterward** replace `Block 3` with `[summary + dereferenceable pointers to persisted files/logs + raw recent tail]`.
  - On real-time interactive agents, run compaction in block epochs at quiet moments and **prewarm** the compacted prefix (plus **TTL-aware keep-warm** bounded by an explicit idle horizon and governed by the session spend breaker) so the next hot call does not take a cold-cache latency spike.
- **Context separation & context-before-effort:** Keep speaker-labeled user/interviewer utterances strictly distinct from prior model outputs so the model never treats its own past suggestions as user claims. Cure context starvation and noise *before* raising reasoning effort or adding extra LLM passes.
- **Offline memory compaction & provenance GC:** Periodically replay ground-truth session logs offline to purge poisoned memories, repair broken references, and prune the injected top-level memory index to a tight cap. Assign **single-writer ownership per memory page** (quoting primary sources verbatim) to prevent parallel agents from overwriting shared summaries.
