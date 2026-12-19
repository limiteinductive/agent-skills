---
name: llm-evals
description: >-
  Audit public or internal LLM benchmarks, build trace-grounded product or
  research evals, validate and calibrate LLM judges or decision models, design
  synthetic/RAG/agent eval suites, and check eval readiness before RL or
  post-training. Use when vetting a benchmark or leaderboard, designing an eval
  pipeline, running error analysis on traces, calibrating an automated grader,
  or diagnosing eval drift and reward hacking.
---

# LLM Evals & Benchmark Auditing

**Core invariant:** Never trust a benchmark score, automated grader, or leaderboard without auditing raw traces, grader code, and setup parity.

## Cross-Skill Boundaries
- **`objectify`** defines *what counts* (turning fuzzy goals into observable `L0–L5` or multi-axis rubrics with anchored cuts and `INSUFFICIENT_EVIDENCE` handling). This skill validates and operates the *measurement instrument*.
- **`ax`** fixes tool/CLI/static prompt contracts and enforces evidence-preserving LLM-to-LLM context hygiene (grade verified tool/state outputs rather than self-reported prose, isolate untrusted outputs against prompt injection, normalize harness/cohort leaks, and enforce deterministic code guardrails).
- **`agent-harness`** owns runtime loop physics, outcome accounting, transactional state, and de-scaffolding; use `llm-evals` to run the 3-slice replay ablations (paired MDE + trap regressions) that gate harness deletions and shadow-mode cutovers.

## Exploratory Discovery vs. Confirmatory Research
Pick the epistemic regime before inspecting outputs:

| Dimension | Exploratory / Product Discovery | Confirmatory / Research & Falsification |
|---|---|---|
| **Criteria & metrics** | Trace-first open coding on pilot/dev traces; criteria may evolve as failures surface (*criteria drift*). | Pre-register primary metric, grader, knockout controls, and stopping rule *before* viewing held-out outcomes. |
| **Metric form** | Atomic binary checks for defect detection (or `objectify` anchored levels evaluated at the cut line). | Keep continuous estimands continuous (nats/BPB, log-loss, Brier, compute multipliers, multi-seed RL IQM) with paired CIs. |
| **Trace inspection** | Read traces directly to discover failure modes and fix obvious product/prompt bugs immediately. | On held-out splits, inspect traces only to audit grader/harness validity; apply any fix identically across *all* arms and re-run. Label post-hoc metrics *exploratory*. |
| **Sample sizing** | Size discovery pools for common defects (`>= 3–5%` prevalence); estimate rates only on unbiased random slices. | Size for paired MDE (often `10^3+` items for 1–2 pt gaps under low discordance), multi-seed training variance, or tail-risk bounds (`10^3–10^5`). |
| **Saturation** | Harden or graduate saturated *capability* evals; **never** retire `100%` CI regression guards or controls. | Estimate the label-noise ceiling before interpreting small gains near the top. |

## Agent vs. Human Role Boundary
- **Objective audits (harness, grader, code, benchmark traces):** The agent inspects JSONL/logs/diffs/code directly and cites concrete trace IDs and failure spans.
- **Subjective quality labeling:** The agent samples traces, builds a minimal domain-native HTML viewer (so humans do not skim raw JSON), and proposes draft failure clusters; **humans supply ground-truth labels**. If no human is available, mark agent labels `PROVISIONAL` — never report them as ground truth or use them to compute judge `TPR`/`TNR`.

---

## Mode 1 — Audit a Benchmark or Leaderboard
*(Full checklist, grader fuzzing, contamination forensics & failure taxonomy: [references/benchmark-audit.md](./references/benchmark-audit.md); inference math: [references/stats.md](./references/stats.md))*

1. **Inspect traces + grader code before reading scores:** Sample high-signal slices — failures near saturation (`> 75%` pass), high cross-run variance tasks, cross-model divergences, turn/latency outliers, limit-hitting/timeout runs, harness/tool-spec mismatches, and unstated grader assertions.
2. **Probe public graders with synthetic edge cases:** Feed unit-test `(expected, candidate)` pairs (units, scale factors, negation, punctuation, formatting, substring matches, extra context) to expose false negatives and false positives even when answer keys are gated.
3. **Run active contamination & sandbox checks:** Do not rely only on passive CoT scanning. Check counterfactual surface perturbations (perturbed numbers/identifiers/paraphrases vs. verbatim drop), temporal cutoff splits, near-duplicate overlap, eval-awareness/sandbagging, and deterministic container leaks (`git log --all`, `reflog`, mounted tests, live network).
4. **Verify setup & iso-compute parity:** Check scaffolds, system prompts, tool schemas, turn/token caps, reasoning-effort settings, and retries. Report total tokens (including hidden reasoning), latency, and cost alongside accuracy (Pareto view when budgets differ).
5. **Audit statistical inference & aggregation:** Require paired comparisons on shared items, task/repo-clustered SEs, unbiased `pass@k` vs. `pass^k` (`n >= 2k`), run-to-run variance (never hide bimodal `[0, 1, 0]` runs behind a bare mean), and check missing-task leaderboard penalties or corpus duplicates.

## Mode 2 — Build Evals From Scratch (Trace-First Error Analysis)
*(Viewer ergonomics, coding loop & synthetic generation: [references/error-analysis.md](./references/error-analysis.md))*

1. **Check for design-for-verification smell first:** If an expert cannot verify an output without redoing the task, redesign the surface before automating evals (provenance links, progressive disclosure, diff against a vetted exemplar, or smaller editable units).
2. **Sample for discovery vs. prevalence separately:** Use stratified or cluster-based sampling for *discovery*, and a uniform random slice (or random within-cluster draws weighted by cluster mass) for *prevalence counts*. Pre-traffic, use **two-step dimension-tuple synthetic generation** (human-vetted tuples → natural-language *inputs only* grounded in real state + deterministic oracles; never synthesize expected LLM outputs).
3. **Open coding → Axial coding:** Have the domain expert(s) annotate an initial batch manually before AI clustering proposes labels; log the first upstream failure on multi-turn traces and include retrieval/tool/UX bugs. For published/research claims, double-label a subset and report human-human agreement (`Krippendorff's alpha` or class-conditional agreement).
4. **Follow the evaluator cost hierarchy:** Fix obvious prompt/code/harness bugs first. Automate persistent failures with **deterministic code assertions** first (for formal, executable, or lexical invariants — schema, regex, DB/state checks, execution tests, reusable for CI and inference retries; never brittle literal-string verifiers for semantic equivalence), and add atomic LLM judges only where deterministic checks cannot cover the failure mode.

## Mode 3 — Validate & Calibrate Judges & Decision Models
*(Full protocol, threshold CV, calibration & pairwise math: [references/judge-calibration.md](./references/judge-calibration.md); estimators & CIs: [references/stats.md](./references/stats.md))*

1. **Design atomic, hardened judges:** One failure mode per judge (or an `objectify` anchored rubric validated as a binary cut, with multi-axis vectors combined via a deterministic code predicate). Require structured `"critique"` before `"result": "Pass" | "Fail" | "INSUFFICIENT_EVIDENCE"`. Apply `ax`'s evidence-preserving context hygiene: grade verified tool/state outputs (never self-reports), wrap untrusted outputs in data delimiters, and pin dated model snapshots (`model-YYYY-MM-DD`).
2. **Enforce disjoint splits, target provenance & sizing:** Keep `Train`, `Dev`, and frozen `Test` (run **once**) strictly disjoint and grouped by task/session. On unlabeled traffic, build `Test` from a uniform random target sample — or proxy-stratified sampling with mandatory `1/p_s` inverse-propensity weighting (never unweighted discovery pools or unweighted pre-label downsampling). Give every gated class enough `Test` labels for its **95% Wilson lower bound** to clear its floor, then allocate surplus labels by Neyman allocation.
3. **Lock prevalence polarity, handle abstentions without bias & quantify full uncertainty:** For prevalence estimation and Judge Cards, code **`Positive (1) = Pass`** (`TPR = P(judge Pass | human Pass)`, `TNR = P(judge != Pass | human Fail)`, `p_obs = P(judge Pass)`, `theta = P(human Pass)`; failure rate = `1 - theta`). Never drop judge `INSUFFICIENT_EVIDENCE` rows from human-gradable denominators (score actor-caused missing evidence as `Fail`, fold judge abstentions into `!= Pass` for Rogan-Gladen or `0.5` for `PPI++`, cap abstention rate, and report Manski bounds if traces are human-ungradable).
   - When a uniform random labeled sample (disjoint from `Train`/`Dev`) exists from the target distribution, prefer power-tuned **`PPI++`** (no conditional-invariance assumption).
   - When using **Rogan-Gladen** (`(p_obs + TNR - 1) / (TPR + TNR - 1)`), propagate **both** `Test` uncertainty and `N_eval` (seeded Jeffreys Beta MC or cluster bootstrap), abort if `P(TPR + TNR - 1 <= 0.05) > 1%`, smoke-test after any model/prompt/RL change, and use cross-family judge panels across model families.
4. **Decision models & pairwise judges:** For defect/guardrail detectors, compute operational Precision/Recall in **failure-positive polarity** (`pi_fail = 1 - theta`) on `Dev` (grouped CV) under production prevalence using a constrained or expected-cost objective, evaluate once on `Test`, and map back to `Pass`-positive `(TPR, TNR)` for Judge Cards. Apply monotone probability calibration only when numerical probabilities are consumed (calibrate with prior shift *before* thresholding, evaluating weighted proper scores under production prevalence). For pairwise comparisons, evaluate both orderings per item (inconsistent -> tie, collapsed to `N` items) and control for length.

## Mode 4 — RAG, Agentic Suites, Drift & Post-Training Gate
*(Full playbooks: [references/rag-agent-lifecycle.md](./references/rag-agent-lifecycle.md); drift inference: [references/stats.md](./references/stats.md))*

1. **RAG & search agents:** Diagnose retrieval, reranking, and generation separately (`Context Relevance × Faithfulness × Answer Relevance`), checking multi-fact coverage and adversarial distractors.
2. **Multi-turn & agentic flows:** Build transition failure matrices (last good state → first failure) and reduce multi-turn bugs to minimal `N-1` single-turn repros before building simulators.
3. **Drift & wrapper checks:** Run **out-of-fold** adversarial validation (stripping trivial IDs/timestamps) requiring cluster-level significance plus either global AUC shift or sample-size-invariant top-k% B:A odds enrichment as a trigger to re-measure `(TPR, TNR)`. Intercept raw HTTP prompts when wrappers obscure prompt changes.
4. **Post-training & RLVR pre-flight gate:** For all SFT/RL, exhaust trace-visible prompt, retrieval, tool-schema, timeout, and sandbox bugs first. For **RLVR**, additionally require (a) per-prompt rollout variance (`0 < c_i < G` across `G` rollouts on a large slice — not dataset mean), (b) adversarially fuzzed, tamper-proof verifiers (weight FP >> FN), (c) a strictly held-out orthogonal eval never used as reward, and (d) periodic human audits of top-reward trajectories.
5. **Lifecycle tiers:** Separate fast CI regression invariants (Level 1; stay at 100%), async production monitoring with CIs (Level 2; keep inline guardrails fast/deterministic), and online A/B tests (Level 3).

## Hard Stops (Never Do These)
- Treating public benchmark scores as product evals without auditing traces and domain tradeoffs.
- Using generic off-the-shelf generation metrics (helpfulness, coherence, generic hallucination, ROUGE/BERTScore/cosine) as primary eval targets (acceptable only as trace-sampling signals or IR retrieval checks).
- Optimizing prompts, harnesses, or judges on a weaker proxy model (see `ax` / `agent-harness`).
- Using unanchored 1–5 Likert ratings or arbitrary weighted composite scores for defect grading.

## Output Contracts
- **Audit mode:** Ranked findings (`P0/P1/P2`) with concrete trace IDs or grader edge cases, each tagged `measured` vs. `inferred`, plus a setup/compute parity summary and explicit scope limits.
- **Judge / Eval mode:** A **Judge Card** reporting positive class (`1 = Pass`), estimator used (`PPI++` or Rogan-Gladen), `n_pass` / `n_fail` and `N_eval`, `TPR` and `TNR` with 95% Wilson CIs (or stratified IPW / cluster bootstrap CIs when `Test` is proxy-stratified or clustered), `theta` with 95% CI (plus Manski bounds if human-ungradable rate `r > 0`), judge abstention rate vs. cap, test-set provenance, pinned model snapshot + date, split hygiene, and calibration/thresholding method (if continuous).
