# RAG, Agentic Suites, Lifecycle & Post-Training Pre-Flight

Reference for Mode 4 of `llm-evals`. Covers RAG/search diagnostics, multi-turn agent reduction, wrapper prompt debugging, post-training/RLVR pre-flight gates, and production eval lifecycle.

## 1. RAG & Search-Agent Evaluation

Always separate retrieval, reranking, and generation instead of blaming the generator for missing context:
- **Stage metrics:**
  - *First-pass retrieval:* `Recall@k` (or two-hop `Recall@k`) and **atomic fact/nugget coverage** (`Coverage@k`, diversity-aware `alpha-nDCG@10`) — because RAG needs a minimal *spanning* document set, not just rank-1 precision.
  - *Reranking:* `Precision@k`, `MRR`, `NDCG@k`. Tune chunk size/overlap via grid search with document/section titles prepended.
- **Diagnostic Matrix (`Context Relevance × Faithfulness × Answer Relevance`):**
  - `Low Context Relevance` -> **Retrieval failure** (fix indexing/chunking/search before touching generation).
  - `High Context, Low Faithfulness` -> **Hallucination / misinterpretation** of retrieved evidence.
  - `High Context, High Faithfulness, Low Answer Relevance` -> Generator focused on the **wrong span** of the right document.
- **Hard query construction:**
  - *Adversarial distractors:* Embed-search distractor chunks `B, C` near target chunk `A`, then generate a query using `B, C` terminology that is answerable *only* by `A`.
  - *Multi-hop entity inversion:* Describe an entity by linked properties without naming it, verify every intermediate claim against source docs, and check that an independent judge can reconstruct the answer solely from retrieved docs.
- **Search-round & plan-rigidity diagnostics:** Plot search-round histograms split by pass vs. fail (successful trajectories typically finish in fewer rounds) to set sensible `max_search_rounds`. On multi-step data/SQL agents, explicitly audit whether failures stem from **plan rigidity** (sticking to an initial query plan after intermediate tool outputs contradict it) rather than initial schema selection.

## 2. Multi-Turn & Agentic Evals

- **Transition failure matrix:** Map each failed multi-turn trajectory as `(last_successful_state -> first_failure_state)` to pinpoint which handoff, tool call, or state transition causes the bulk of failures.
- **`N-1` single-turn reduction:** Before building expensive multi-turn user simulators, freeze turns `1 .. N-1` as deterministic context and test turn `N` as a fast, reproducible single-turn eval. Reserve full user simulators for policies that genuinely depend on multi-turn adaptation.
- **Opaque wrapper debugging:** When a framework or prompt optimizer obscures the exact prompt/tool payload reaching the model, intercept live HTTP requests with a local proxy (e.g., `mitmproxy` via `HTTPS_PROXY`) to verify ground-truth prompts before diagnosing regressions.

## 3. Post-Training & RLVR Pre-Flight Gate

### Applies to All Post-Training (SFT, Preference Tuning, & RL)
Never start training until trace audits have exhausted higher-leverage fixes:
- Prompt clarity, missing domain context, retrieval recall, and tool-schema clarity (`ax`).
- Sandbox provisioning, wall-clock timeouts (e.g., generous timeout multipliers prevent mislabeling slow valid runs as failures), turn/token caps, and temperature/sampling parity with training/serving defaults.

### Additional Gate for RLVR (Verifiable-Reward RL & Rejection-Sampled SFT)
Open-ended SFT does not require auto-verifiable rewards; **RLVR does**, and adds four strict requirements:
1. **Per-prompt rollout variance (not dataset mean):** Dataset-average `0 < mean_score < 100` is insufficient (50% always-pass + 50% always-fail gives `50%` mean with **zero** GRPO/RLOO group advantage on every prompt). For **RLVR**, verify a large fraction of prompts have **`0 < c_i < G`** across `G` rollouts (`pass@G > pass@1`); filter `0/G` and `G/G` prompts initially and re-check `0/G` prompts periodically as policy capability improves. *(Rejection-sampled SFT only requires `c_i > 0` to yield positive trajectories.)*
2. **Adversarially hardened verifiers:** Offline judge validation (`TPR, TNR > 90%`) still leaves up to `10%` FPR, which active RL policy optimization exploits rapidly. For RL reward graders:
   - Weight **FP >> FN**; prefer deterministic execution verifiers with read-only, tamper-proof test mounts over soft LLM judges.
   - Fuzz the reward grader for false positives and sandbox escapes *before* launching training.
3. **Held-out orthogonal transfer eval:** Never report the training reward as the final evaluation metric; maintain a strictly held-out orthogonal eval outside the RL loop.
4. **Periodic human audits of top-reward trajectories:** Sample and inspect high-reward rollouts throughout training to catch reward hacking early.

## 4. Production Eval Lifecycle & Tiers

- **Level 1 — CI Regression & Invariant Suite (inline / per-change):** Fast deterministic assertions covering core workflows, past incidents, and positive/negative controls. **Never retire Level-1 regression guards or controls for staying at `100%` pass** — `100%` is their steady state.
- **Level 2 — Async Production Monitoring & Error Analysis:** Run validated judges asynchronously on sampled production traces (never block user latency with slow LLM judges unless cascaded on borderline cases; keep inline guardrails fast, deterministic, and ultra-low FPR). Track bias-corrected pass rates with 95% CIs (investigate when the lower bound of the pass-rate CI crosses your SLO), feed newly discovered bugs back into Level 1, and refresh human error analysis periodically (plus weekly outlier review) as traffic and models evolve.
- **Level 3 — Online A/B Testing:** Run only after Level 1 and Level 2 pass for major product shifts; track long-horizon product metrics (retention, task completion, revenue) for continuity as offline eval sets evolve.
- **Capability eval retirement:** Only *capability discrimination* evals that saturate near `100%` should be hardened (harder dimensions/variants) or graduated down to cheaper CI regression checks.
