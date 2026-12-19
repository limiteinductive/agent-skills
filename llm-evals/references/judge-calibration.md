# LLM Judge Design, Thresholding & Calibration

Reference for Mode 3 of `llm-evals`. Covers atomic judge prompts, judge security, split provenance, prevalence-aware threshold tuning, probability calibration, pairwise bias controls, and cascades. *(See [stats.md](./stats.md) for `PPI++`, Rogan-Gladen, abstention accounting, Wilson bounds, Neyman allocation, and CIs.)*

## 1. Atomic Judge Prompt & Schema Hygiene

- **One failure mode per judge** (never bundle unrelated checks into one holistic pass/fail prompt). When using an `objectify` ordinal rubric (`L0–L5`), ensure every level has observable anchors and validate the judge as a binary decision at the acceptance cut line; for `objectify` multi-axis vectors, assign one atomic judge per orthogonal axis and combine verdicts via the deterministic acceptance predicate in code (`ax`).
- **Critique-before-Verdict schema:** Enforce JSON output where `"critique"` precedes `"result": "Pass" | "Fail" | "INSUFFICIENT_EVIDENCE"`:
  - Require detailed reasoning for *passes* too (justifying why the primary requirement passed while noting minor issues).
  - Include verbose expert critiques in `Train` few-shot examples (2–8 examples, including borderline cases).
  - Handle `INSUFFICIENT_EVIDENCE` per [stats.md](./stats.md) §1: score actor-caused missing evidence as `Fail`, never drop judge abstentions from human-gradable denominators, cap the judge abstention rate in the Judge Card gate, and report human-judge abstention agreement when humans also mark `INSUFFICIENT_EVIDENCE`.
- **Minimal sufficient context:** Feed only the trace slice needed to judge that failure mode (ablate context fields against human `Dev` labels to prevent context rot).
- **Judge security & anti-leakage (`ax` evidence-preserving context hygiene):**
  - Grade **verified tool outputs, diffs, and environment state** — never treat the evaluated model's self-reported prose/CoT as proof.
  - Wrap untrusted candidate outputs in explicit data delimiters and instruct the judge to treat evaluated text strictly as data (prevents indirect prompt injection onto the judge).
  - Normalize harness/formatting tells (redaction markers, wrapper headers) in blind evaluations.
- **Pin dated model snapshots:** Always specify exact dated model IDs (`<model>-YYYY-MM-DD`, never floating aliases) so silent provider updates cannot shift judge calibration.
- **Avoid self-preference:** When comparing distinct model families, use an independent cross-family judge or a multi-family judge panel rather than judging Model X vs. Model Y solely with Model X's family.

## 2. Split Hygiene & Target-Distribution Provenance

Keep three **strictly disjoint** splits (grouped by prompt/task/session so related traces never cross splits):
- **`Train` (10–20%):** Clear Pass/Fail + borderline examples with detailed expert critiques used as few-shot prompt anchors. May include discovery/hard-mined cases.
- **`Dev` (40–45%):** Never placed in the prompt. Used for manual disagreement inspection, prompt iteration (always inspect disagreements manually before running any automated prompt optimizer), model selection, calibration fitting, and threshold selection.
- **`Test` (40–45%):** Frozen and evaluated **exactly once** after prompt, model, calibrator, and threshold are locked.

**Provenance & sizing rules:**
- **Feasible, unbiased `Test` construction (avoiding verification bias):** Never build `Test` from unweighted cluster-centroid discovery or hard-mined pools — that breaks Rogan-Gladen's `P_target(Z | Y) = P_test(Z | Y)` invariance.
  - *When ground-truth `Y` is known a priori* (deterministic oracles or resolved historical outcomes): draw unweighted IID random samples within each class.
  - *When human raters label unlabeled production traffic* (`Y` unknown before labeling): either label a uniform random target sample (enabling `PPI++`), or — to save labeling cost under class skew — stratify across **all** proxy/judge score strata with known positive sampling probabilities `p_s > 0` and apply **mandatory `1 / p_s` inverse-propensity weighting (IPW)** when estimating `(TPR, TNR)` (unweighted pre-label downsampling causes severe Begg-Greenes verification bias).
- **Size by Wilson floor + Neyman allocation:** Give **every gated class** enough `Test` labels for its 95% Wilson (or IPW/cluster bootstrap) lower bound to clear its floor (at least `~65–70` in that class to certify `> 0.80` at observed `0.90`, with `~100` as a recommended margin), then allocate surplus `Test` labels by Neyman allocation (see [stats.md](./stats.md) §1).
- **Scope of symmetric `> 90%` targets:** Symmetric `TPR, TNR > 90%` (minimum `> 80%`) applies to **standalone prevalence-estimation judges**. Inline guardrails and recall-first triage filters intentionally run asymmetric operating points (e.g., ultra-low FPR for blocking, or high recall for triage).
- **Post-change smoke test & recalibration:** Run a quick spot smoke test (`>= 30/class`) after any generator model swap, RL/post-training run, prompt overhaul, or drift alert. Do **not** plug a 30/class smoke test directly into Rogan-Gladen; if it flags degradation, collect a fresh full `Test` split before updating `(TPR, TNR)`.

## 3. Decision Models & Continuous Scorers (Thresholding & Calibration)

Never accept a default `0.50` cutoff blindly (a failure scorer outputting `0.40` for failures and `0.10` for passes has `0%` failure recall at `0.50` and `100%` separation at `0.30`).

### Polarity Convention for Defect / Guardrail / Triage Detectors
While prevalence estimation and Judge Cards lock `Y = 1 <=> Pass` (`theta = P(Pass)`), **defect/guardrail/triage detectors** operate on the **flagged failure event** (`Y_fail = 1 <=> Fail`, failure prevalence `pi_fail = 1 - theta`, score `s_fail = P(Fail | x)`):
- Compute `Recall_fail = P(flag | Fail)`, `FPR_fail = P(flag | Pass)`, and `PPV_fail` strictly in `Fail`-positive polarity.
- **Always map back** via `TPR_pass = 1 - FPR_fail`, `TNR_pass = Recall_fail` (under `flag <=> judge != Pass`, so any detector abstention counts as a flag) before reporting a Judge Card or running Rogan-Gladen prevalence inversion.

### Prevalence-Aware Constrained Thresholding (On `Dev` Only)
`PPV_fail`, F1/F-beta, optimal thresholds, calibrator intercepts, and Brier scores are **not prevalence-invariant** (`Recall_fail = 0.90, FPR_fail = 0.10` gives `PPV_fail = 90%` on a 50/50 split vs. `32.1%` at `pi_fail = 5%`).
1. Use **natural-prevalence IID splits**, OR weight **outcome-stratified (class-balanced)** splits by prior-importance weights `w_fail = pi_fail / pi_sample`, `w_pass = (1 - pi_fail) / (1 - pi_sample)` (if `Dev` is *proxy-stratified* with sampling rates `p_s`, weighting by `1 / p_s` already restores `P_prod(X, Y)` directly without an extra prior shift) and recompute production precision:
   ```text
   PPV_fail_prod = Recall_fail * pi_fail / (Recall_fail * pi_fail + FPR_fail * (1 - pi_fail))
   ```
2. Optimize **one well-posed objective**:
   - *Constrained floor:* maximize `Recall_fail` subject to `PPV_fail_prod >= precision_floor` (or vice versa), OR
   - *Expected cost:* minimize `C_FP * FPR_fail * (1 - pi_fail) + C_FN * (1 - Recall_fail) * pi_fail`.
3. Tune the threshold via **grouped 5-fold CV** (grouped by task/session) on saved `Dev` scores to compare candidate models on the cost-performance Pareto frontier; then refit the winning threshold on all of `Dev` and report final metrics **once** on frozen `Test` (never report CV-selection folds as final test performance).

### Probability Calibration: When, Which Method, and Ordering
- **When to skip:** Strictly monotone calibration (`a > 0`) preserves score ranking and **cannot improve ROC/PR curves or achievable binary thresholds**. Skip it if downstream logic uses only a tuned binary cutoff.
- **When required:** Calibrate whenever downstream logic consumes numerical probabilities directly (analytic expected-cost thresholds `tau = C_FP / (C_FP + C_FN)`, confidence-based routing/cascades, or abstention).
- **Strict ordering:** **Calibrate first (on `Dev`), then select the threshold** — never calibrate after thresholding.
- **Method by sample size:** Use parametric **Platt scaling** (logistic regression on clipped log-odds) or **beta calibration** below `~1,000` labeled items (temperature scaling only when `pi_sample == pi_prod`, since intercept-free `z / T` cannot adjust prior odds); use nonparametric **isotonic regression** only with `>= 1,000` items to avoid overfitting.
- **Prior-shift correction (apply one method, NOT both):** When `Dev` is outcome-stratified (`pi_sample != pi_fail`; not needed if `Dev` is proxy-stratified and weighted by `1 / p_s`), either fit the calibrator with `(w_fail, w_pass)` importance weights **OR** fit unweighted on `pi_sample` and shift calibrated probabilities (clipped away from exact `0` / `1`, e.g., `[1e-6, 1 - 1e-6]`, before `logit` when isotonic outputs boundary probabilities) to production prevalence via:
  ```text
  p_prod = sigmoid(logit(p_sample) + logit(pi_fail) - logit(pi_sample))
  ```
  *(For Platt scaling, this simplifies to `b_prod = b_sample + logit(pi_fail) - logit(pi_sample)`.)*
- **Verify under production prevalence:** Evaluate out-of-fold on `Dev` (and finally once on `Test`) using **log loss**, **Brier score**, and a **~5-bin reliability diagram with bootstrap bands** (10 bins on 200 items is mostly noise). When `pi_sample != pi_fail`, **weight log loss, Brier score, and reliability-bin empirical means by `(w_fail, w_pass)`** so valid prior-shifted calibrators are scored against `P_prod`, not `P_sample`. Keep raw scores if calibration worsens weighted log loss/Brier.

## 4. Pairwise Comparisons & Model Cascades

- **Pairwise bias controls:**
  - Evaluate **both orderings** `(A, B)` and `(B, A)` for every item `i`. Collapse the pair into **one item-level outcome** `y_i in {-1, 0, +1}` (count a win only when both orderings agree; inconsistent swaps become `0` tie). Always treat `N` items — never `2N` calls — as the sample size.
  - Control for **length bias** via length-matched stratification or a Bradley-Terry / logistic GLM including a length-delta covariate `tanh((len_A - len_B) / scale)`.
- **Proxy cascades (cost reduction):** To offload easy items from an expensive oracle judge to a small proxy scorer, label a calibration slice (~500 items) with the oracle, verify proxy score correlation, and sweep proxy confidence thresholds to hit a target **oracle-agreement rate**. Always remember: cascade threshold calibration measures agreement with the *oracle model*, not human ground truth — end-to-end human `TPR`/`TNR` still governs real error.
