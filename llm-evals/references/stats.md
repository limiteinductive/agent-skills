# Statistical Inference for LLM Evals & Benchmarks

Reference for Modes 1, 3, and 4 of `llm-evals`. Covers positive-class polarity, abstention accounting, `PPI++` vs. Rogan-Gladen estimation with full uncertainty, Neyman & Wilson test sizing, paired & clustered inference, `pass@k` vs. `pass^k`, multi-seed RL, inter-annotator agreement, and drift testing.

## 1. Locked Polarity, Abstention Accounting & Prevalence Estimators

### Positive-Class Polarity (For Prevalence & Judge Cards)
Lock **`Y = 1 <=> Pass`** for prevalence estimation and Judge Cards (matching `judgy`):
- `theta = P(human = Pass)` (report failure rate as `1 - theta`; never mix `Fail = 1` metrics into the Pass-positive formula).
- `k_obs` = judged-Pass count out of `N_eval` unlabeled target traces; `p_obs = k_obs / N_eval = P(judge = Pass)`.
- `TPR = P(judge = Pass | human = Pass)` on `n_pass` labeled passes (`tp` judged Pass, `fn` judged not-Pass).
- `TNR = P(judge != Pass | human = Fail) = 1 - FPR` on `n_fail` labeled fails (`tn` judged not-Pass, `fp` judged Pass).
- `J = TPR + TNR - 1` (Youden's J; judge must beat random, `J > 0`).

### Handling `INSUFFICIENT_EVIDENCE` Without Asymptotic Bias
Never drop judge abstentions from `p_obs`, `TPR`, or `TNR` — conditioning on `judge != INSUFFICIENT_EVIDENCE` estimates `P(Pass | non-abstained)`, which is asymptotically biased whenever abstention differs across classes (and rewards agents that hide evidence on failures). Instead separate three cases:
1. **Actor-caused missing evidence** (unverified claims or omitted required citations per `objectify`): score as **`Fail` (`0`)**, never excluded.
2. **Judge abstentions on human-gradable traces** (`Y in {0, 1}` exists): keep all rows in denominators.
   - In **`PPI++`**: encode `Pass -> 1`, `Fail -> 0`, `INSUFFICIENT_EVIDENCE -> 0.5` (or prior `p_0`), preserving exact unbiasedness for `theta`.
   - In **Rogan-Gladen**: fold judge verdicts into `Z = 1[judge == "Pass"]` over all human-gradable items (`p_obs = P(Z=1)`, `TPR = P(Z=1 | Y=1)`, `TNR = P(Z=0 | Y=0)`). This recovers exact `theta` under arbitrary differential abstention. Still report the judge abstention rate `a_judge` (and cap it in the Judge Card gate) plus human-judge abstention agreement when humans also use `INSUFFICIENT_EVIDENCE`.
3. **Traces ungradable even by humans** (`Y` unobserved, fraction `r`): distinguish deterministic vs. latent ungradability so estimators never condition labeled and unlabeled splits differently or double-discount by `(1 - r)^2`:
   - *Deterministic ungradability* (missing/corrupted log payloads detectable in code): filter those `r` rows from both the labeled `Test` rows and `N_eval`, estimate `theta_cond = P(Pass | gradable)` on the `1 - r` gradable subset, and report full-population Manski bounds `[theta_cond * (1 - r), theta_cond * (1 - r) + r]`.
   - *Human-judged ungradability* (`human == INSUFFICIENT_EVIDENCE`, latent on `N_eval`): keep **all** rows in both splits. In **`PPI++`**, run `PPI++` twice over all `n` labeled and `N_eval` unlabeled rows — once coding `human == INSUFFICIENT_EVIDENCE -> 0` (`theta_low`) and once `-> 1` (`theta_high`) — directly yielding unbiased Manski bounds `[theta_low, theta_high]` (do not multiply again by `1 - r`; for an uncertainty interval on the bounds, report sorted `[CI_low(theta_low), CI_high(theta_high)]`). In **Rogan-Gladen**, de-mix `p_obs` first via `p_obs_grad = clip((p_obs - P(Z=1, ungradable)) / (1 - r), 0, 1)` (estimating `r` and `P(Z=1, ungradable)` on the uniform or `1/p_s`-IPW labeled sample, or estimating `r` and bounding `P(Z=1 | ungradable) in [0, 1]`), invert `(p_obs_grad + TNR - 1) / J` for `theta_cond`, and then report `[theta_cond * (1 - r), theta_cond * (1 - r) + r]` (propagate uncertainty in `r` and `P(Z=1, ungradable)` jointly via Dirichlet/bootstrap draws on the labeled sample when `r > 0`).

### Option A — Power-Tuned `PPI++` (Preferred When Available)
Whenever you have a **uniform random labeled sample** `(y_lab, y_hat_lab)` of size `n` drawn from the **same target distribution** and **strictly disjoint** from judge `Train`/`Dev` (and unlabeled traces `y_hat_unlab` of size `N_eval`), use power-tuned **`PPI++`** rather than unweighted PPI (`lambda = 1` inflates variance above human-only estimation at high `theta` like `0.90–0.95` whenever the judge is noisy):
```text
lambda_hat = 0 if Var_pooled(y_hat) == 0 else clip(Cov(y_lab, y_hat_lab) / [(1 + n / N_eval) * Var_pooled(y_hat)], 0, 1)
theta_PPI  = clip(mean(y_lab) + lambda_hat * (mean(y_hat_unlab) - mean(y_hat_lab)), 0, 1)
Var(theta_PPI) = Var(y_lab - lambda_hat * y_hat_lab) / n + lambda_hat^2 * Var(y_hat_unlab) / N_eval
```
*(When comparing models A vs. B on shared items, apply `PPI++` to paired differences `y_A - y_B` and `y_hat_A - y_hat_B`, clipping the paired difference to `[-1, 1]` rather than `[0, 1]`. When traces are clustered by task/session, compute both variance terms via cluster bootstrap over primary cluster units.)*

### Option B — Rogan-Gladen Bias Correction + Two-Source Uncertainty
When `Test` labels are stratified rather than natural prevalence, Rogan-Gladen inverts judge bias **only if pure label shift holds** (`P_target(Z | Y) = P_test(Z | Y)`):
```text
theta_hat = clip((p_obs + TNR - 1) / (TPR + TNR - 1), 0, 1)
```
**Two-source variance decomposition:**
```text
Var(theta_hat) ≈ (1 / J^2) * [ p_obs*(1 - p_obs)/N_eval
                             + theta^2 * TPR*(1 - TPR)/n_pass
                             + (1 - theta)^2 * TNR*(1 - TNR)/n_fail ]
```
- **Unified test-set sizing rule (Wilson floor + Neyman allocation):**
  1. First give **every gated class** enough `Test` labels for its **95% Wilson lower bound** to clear its floor (`45/50` has Wilson CI `[0.79, 0.96]` and cannot certify `> 0.80`; certifying `> 0.80` at observed `0.90` requires at least `~65–70` in that class — `63/70` gives LB `0.808` — with `~100` as a recommended margin, LB `0.826`).
  2. Allocate any **surplus `Test` budget** by Neyman allocation to minimize Rogan-Gladen CI width: `n_pass : n_fail ∝ theta * sqrt(TPR * (1 - TPR)) : (1 - theta) * sqrt(TNR * (1 - TNR))` (on a high-pass system, surplus labels go predominantly to `Pass`).
- **Full uncertainty interval (seeded two-source Jeffreys Beta Monte Carlo):** Resampling only `(test_labels, test_preds)` omits `N_eval` variance, collapses to zero width at `0/n` or `n/n`, and truncating `J_b <= 0` narrows weak-judge CIs. (`judgy`'s default bootstrap is a lower bound on width, adequate only when `N_eval` is in the thousands and both classes show errors.) Use:
```python
rng = np.random.default_rng(seed)
p_obs_b = rng.beta(k_obs + 0.5, n_eval - k_obs + 0.5, size=20_000)
tpr_b   = rng.beta(tp + 0.5, fn + 0.5, size=20_000)
tnr_b   = rng.beta(tn + 0.5, fp + 0.5, size=20_000)
j_b     = tpr_b + tnr_b - 1.0
degen_frac = float((j_b <= 0.05).mean())
if degen_frac > 0.01:
    raise ValueError(f"Judge/test split not identifiable (P(J <= 0.05) = {degen_frac:.3f}); CI spans [0, 1].")
num_b   = p_obs_b + tnr_b - 1.0
theta_b = np.where(j_b > 0.0, np.clip(num_b / j_b, 0.0, 1.0), np.where(num_b >= 0.0, 1.0, 0.0))
ci_95   = np.quantile(theta_b, [0.025, 0.975])
```
*(When unlabeled or `Test` traces are clustered by prompt, repo, or session, cluster-bootstrap over primary cluster units — or sample 1 trace per cluster into `Test` — rather than drawing IID Beta counts. Similarly, when `Test` is proxy-stratified with `1/p_s` IPW weights, draw `(tpr_b, tnr_b)` via stratified IPW bootstrap for both Judge Card CIs and `theta_b` rather than using unweighted Wilson or Beta counts.)*

## 2. Paired Comparisons, Clustering & Minimum Detectable Effect

- **Always compare models/prompts on shared items (paired):** Unpaired marginal CIs discard positive item covariance (`Var(X_bar - Y_bar) = Var(X_i - Y_i) / N`, tighter whenever items correlate positively across arms).
  - Binary paired outcomes: **McNemar's test** on discordant pairs `(b, c)` (use exact binomial when `b + c < 25`) plus paired difference CI.
  - Rogan-Gladen paired delta `theta_A - theta_B`: use an **item-paired bootstrap** sharing the same `(tpr_b, tnr_b)` draws **only** if judge error rates match across arms (otherwise estimate separate `(TPR, TNR)` per model/family to avoid self-preference bias).
- **Cluster-robust SEs:** Resample or compute SEs over **independent top-level units** (task, repo, passage, session) — never treat `M prompts × K rollouts` or `2N` order-swapped pairwise calls as IID observations.
- **Variance decomposition:** Separate **between-item variance** (task difficulty) from **within-item variance** (sampling randomness across seeds/rollouts) to decide whether to add tasks or rollouts per task.
- **MDE & multiplicity:** Report MDE up front: at `n = 500, p = 0.5`, a single score's 95% margin is `±4.4 pts`; an unpaired difference needs `~6.2 pts` for `p < 0.05` (50% power) and `~8.9 pts` for 80% power. Apply multiple-comparison correction (Holm-Bonferroni or Benjamini-Hochberg) across model/slice sweeps, and flag checkpoint/prompt selection on `Test` as **adaptive overfitting**.

## 3. `pass@k` vs. `pass^k` & Multi-Seed RL Reporting

- **Unbiased `pass@k` (capability / search ceiling):** Draw `n >= 2k` IID rollouts per task at fixed temperature (`k = n` degenerates to high-variance single Bernoulli indicators) and compute Chen et al.'s unbiased hypergeometric estimator:
  ```text
  pass@k = 1 - C(n - c, k) / C(n, k)    # never use the biased plug-in 1 - (1 - c/n)^k
  ```
- **`pass^k` (deployment reliability — all `k` attempts succeed):** `pass^k = C(c, k) / C(n, k)` (unbiased when `n >= k`). Never conflate high `pass@k` with deployment reliability.
- **Task-clustered SEs & seed hygiene:** Bootstrap SEs over **tasks** (not `tasks × rollouts`). Never report best-of-seeds as headline performance.
- **Method claims & RL runs:** Training-method claims require **multiple training seeds** (not only eval resamples) at matched compute/tokens. For RL suites with skewed/outlier runs, report **interquartile mean (IQM)** with stratified bootstrap CIs over runs.

## 4. Inter-Annotator Agreement (IAA) Under Class Skew

- Cohen's `kappa` suffers from the **prevalence paradox**: at `95%` marginal Pass prevalence and `95%` raw agreement, `p_e = 0.905`, so `kappa ≈ 0.47` despite `95%` agreement, and `kappa -> 0` as both-Fail agreements vanish (e.g., at `97.5%` marginal Pass with zero both-Fail agreements).
- Report **class-conditional positive and negative agreement** (`P_pos`, `P_neg`) alongside `kappa` on a balanced subset, or use **Krippendorff's `alpha`** for `> 2` raters or missing labels.
- For published/research claims, report **human-human agreement** alongside **judge-human agreement** and estimate the **label-noise ceiling** before interpreting narrow gaps near the top.

## 5. Out-of-Fold Adversarial Validation for Drift

Never use a fixed global `AUC >= 0.60` rule blindly: at `n = 30–50/side`, null variance (`SD ≈ 0.058–0.075`) triggers `AUC >= 0.60` by chance `~4–9%` of the time; at `n = 50k/side`, a 100%-broken `5%` slice yields only global `AUC = 0.525`. And in-sample AUC on embeddings is trivially `~1.0`.

**Valid drift test protocol:**
1. Label Reference Dataset A = `0`, Target Dataset B = `1`. **Strip trivially separating artifacts first** (timestamps, IDs, model/version strings, synthetic formatting headers).
2. Train an interpretable classifier (logistic regression / tree model on metadata + text/embedding features) using **strictly out-of-fold CV** (grouped by user/session).
3. Flag drift only when **both** hold:
   - **Cluster-level statistical significance (`p < 0.01`, multiplicity-adjusted when scanning multiple `k`):** Run a **cluster-level** (user/session) label permutation test refitting OOF CV (using a max-statistic permutation across `k` or Bonferroni `p < 0.01 / 3` when scanning three slice sizes), or a cluster-level enrichment test on the top-`k%` slice (never trace-level Mann-Whitney U under session clustering).
   - **Sample-size-invariant practical shift:** Either global OOF `AUC >= 0.55` **OR**, scanning the top-`k%` predicted-propensity slice over `k in {1%, 2.5%, 5%}`, the **B:A odds enrichment** `(n_{B,slice} / n_B) / (n_{A,slice} / n_A) >= 2.0` (treating `n_{A,slice} = 0` as `+inf`, with its 95% CI lower bound `> 1`; unlike raw propensity lift `P(B | slice) / P(B)`, which is capped at `1/P(B)` and fails whenever `n_B > n_A` or on the 50k/50k broken-5% case where odds enrichment is `2.9x` while raw lift is `1.49x`).
4. Inspect top separating features to diagnose *what* shifted, and treat a positive trigger as a signal to **re-measure judge `(TPR, TNR)` and task metrics on the shifted slice** — not as a failure finding by itself. Low AUC from a weak feature set does not prove absence of drift.
