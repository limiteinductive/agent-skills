# Verification Placement, Security Guards & Multi-Agent Topology

Reference for Invariant 7 of `agent-harness`. Governs where verification sits, how to stop agents from gaming checks or looping infinitely, and when multi-agent coordination actually pays.

## 1. Escalation Ladder & Asymmetric-Oracle Rule

Do not add a second LLM pass by reflex. Climb this escalation ladder strictly in order:
1. **Fix context first:** Cure starvation, noise, or missing speaker/source separation.
2. **Add a deterministic code check:** Schema, invariant, compilation, or test execution (milliseconds, zero token cost).
3. **Adjust reasoning effort / budget:** Within the regime's latency SLA (accounting for cache-key effects if changing effort mid-session).
4. **Add an async background auditor:** Emits corrections/alerts out-of-band without blocking the user hot path.
5. **Add a blocking LLM reviewer (last resort):** Justified **only** on async, high-stakes tasks near the solo capability ceiling when **both** hold:
   - The reviewer has a **different oracle** (an executable test/browser result, a live diff, or a fresh unpolluted context when the author's context is polluted — same model on the same context yields correlated errors plus a nonzero false-edit rate).
   - Paired replay ablation proves net catch value strictly exceeds false-edit injection (`llm-evals`).

## 2. Tamper-Proof Oracles & Bounded Loops

- **Prefer behavioral / executable oracles over literal checks:** Invest in E2E checks, property-based tests (round-trip, invariants, idempotency — free of generator bias), and differential oracles (comparing against a reference implementation) rather than brittle literal-string matching.
- **Protect acceptance oracles without blocking TDD:** Hard-deny writes to CI/linter/review configs and **pre-existing / held-out grading oracles and locked acceptance suites**; always read review/approval configs from the immutable base/default branch rather than the PR branch. In normal SWE tasks where agents author tests, allow **adding** new unit/regression tests while gating edits or deletions of *existing* tests via diff audit, `CODEOWNERS`, or base-branch oracle runs.
- **Verify middleware & hook contracts in source:** Check exact exit-code and retry semantics of your runtime hooks (e.g., whether a non-zero exit is treated as hook-failure pass-through vs. a blocking failure requiring a specific exit code and stderr payload), and cap hook retries with a counter so unfixable failures escalate cleanly.
- **Cap cyclic author-reviewer loops:** Uncapped agent-author + agent-reviewer loops can run dozens of rounds overnight flagging pre-existing code. Enforce:
  - Hard round cap (e.g., `<= 3` rounds as a starting default) + no-progress cap.
  - Diff-only re-review after the initial pass.
  - Flag each bug class once, never re-open closed findings, and cap low-severity nits.
- **Tune approval gates on empirical outcomes:** Calibrate risk/approval classifiers against real downstream failures (reverts, incidents, canary blocks), not subjective review-comment volume.

## 3. Code-Enforced Sandboxing, Capability Separation & Reasoning-Blind Guards

- **Paired OS + network isolation:** Confine filesystem writes to CWD — with **`.git/hooks`, `.git/config`, and harness/IDE/CI config paths mounted read-only inside the OS sandbox** — and pair with an external outbound network proxy allowlist. Filesystem access without network restriction leaks data; network restriction without filesystem isolation (or writable `.git/hooks`) permits unsandboxed host execution.
- **Zero in-sandbox credentials:** Store API/git/MCP secrets in an external vault/proxy that injects auth only on egress to validated hosts/branches.
- **Capability separation for untrusted inputs (delimiters are hygiene, not a security boundary):** Prompt delimiters alone do **not** stop prompt injections from invoking write tools. When ingesting hostile external content (web pages, untrusted PRs, OCR/speech), enforce capability separation: either (a) isolate reading in a **zero-privilege reader** that returns schema-constrained data (and render UI outputs strictly as inert text/AST with no auto-fetched URLs/images), or (b) require code-gated approval (reasoning-blind classifier or human) on every write or external-egress tool invoked after untrusted ingestion.
- **Reasoning-blind permission classifiers:** Automated action-approval guards must inspect **only** the user request + bare executable payload `(tool, args, policy)` — strip assistant CoT prose and untrusted tool outputs so the agent cannot rationalize a bypass. Escalate to a human after bounded consecutive or total denials.

## 4. Multi-Agent Coordination Limits & Anti-Bureaucracy

- **Default to single-threaded execution:** Only introduce multiple agents when breadth-first exploration, independent parallel workstreams, or strict context isolation pays for ~4× single-agent (~15× chat) token overhead.
- **Prefer `Agent-as-a-Tool` (MapReduce) over org-charts:** Stateless subcalls with strict output schemas avoid duplicate lookups and role-play overhead. Keep MapReduce workers read-only over repo/shared state, writing bulky outputs only to **isolated per-worker scratch paths** (or harness-captured blobs) and returning compact pointers.
- **Isolate concurrent writers:** Parallel writers sharing a working directory or mutable summary file corrupt each other's assumptions and overwrite facts. Give concurrent writers isolated branches/worktrees/VMs, transactional shared state (e.g., SQL tables or merge queues), and single-owner memory pages.
- **Prevent Agent Bureaucracy (code owns every gate):** Ban unconstrained agent-to-agent approval chains that lack an external/code oracle and ban spawning process/paperwork agents. Agents emit typed artifacts into code-owned state; code enforces budgets, concurrency, and merge/approval gates; every distinct LLM lane must justify its existence via replay ablation.
