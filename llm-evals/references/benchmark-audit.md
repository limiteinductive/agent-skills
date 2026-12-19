# Benchmark & Leaderboard Auditing

Reference for Mode 1 of `llm-evals`. Focuses on finding construct-validity gaps, grader/harness defects, contamination, and reporting distortions before acting on a benchmark score.

## 1. High-Signal Trace Sampling (8 Slices)

Before trusting aggregate scores, inspect raw traces + grader code across these slices (build a lightweight task-specific trace viewer when traces are long or multimodal):

1. **Near-saturation failures (`> 75%` pass rate):** Failures at the top of a benchmark disproportionately expose grader bugs, ambiguous specs, or impossible tasks.
2. **High cross-run variance:** Tasks where the same model and scaffold swing wildly across repeats (e.g., scoring `0`, `1.0`, and `0.03` on 3 attempts) reveal brittle harnesses, flaky environments, or non-deterministic bugs hidden by mean scores.
3. **Cross-model divergence + setup parity:** Tasks where one model passes and another fails — check whether scaffolds, system prompts, tool schemas, turn caps, token limits, and reasoning-effort settings matched.
4. **Telemetry outliers:** Extremes in turn count, tool calls, tokens, or latency.
5. **Limit-hitting runs:** Inspect runs terminating near time, turn, or token caps; verify timeouts are not silently recorded as normal failures (`timedOut: false`).
6. **Harness & tool-spec bugs:** Check whether tools are defined with crisp schemas vs. ambiguous prose, whether environment state matches task assumptions (e.g., missing VM hardware or dependencies), and whether serving latency triggers wall-clock timeouts.
7. **Unstated grader assertions:** Diff the hidden test suite against the prompt to find requirements tested by the grader that were never requested (e.g., exact error substrings, unrequested helper imports, runtime floors assuming fast solutions cheated).
8. **Automated trajectory scan:** Run an agent over reasoning and tool traces to flag mentions of hidden tests, external web lookups, credential reads, git-history probing, or deliberately preserving bugs to match assumed hidden tests.

## 2. Synthetic Grader Fuzzing (When Answer Keys Are Gated)

When benchmark answer keys are private but grading code is public, write unit-test `(expected, candidate)` edge-case pairs to systematically probe for both false negatives and false positives:

- **Common False-Negative Classes:**
  - Equivalent numeric scales/units (`543,000,000` vs. `543 million`; `500 million` vs. `0.5 billion`; scientific notation `1.5e9` parsed as two numbers).
  - Punctuation/hyphen parsing (`2010-2014` or ISO dates `2020-03-15` tokenized with `-` as negative numbers; accounting parentheses `(500)` stripped to `+500`).
  - Extra grounded numbers or citations in the answer (`12.5% (Table 1, 1985)` failing exact number-count checks).
  - Verbose but valid phrasing (`The Department of the Treasury` vs. `Treasury`; `a decrease of 5.2` vs. `-5.2`).
  - Formatting wrappers (HTML/Markdown tags, multi-line answers, arbitrary character-length cutoffs).
  - Test-harness file collisions (grader overwriting one test file while leaving agent-written helper test files that fail to compile).
- **Common False-Positive Classes:**
  - Dropped unit/symbol checks (`$543` matching `543 billion`; `12.5 million` matching `12.5%` when `%` is stripped).
  - Set/partial-number matching (`5 and 9` passing for `5 and 5`).
  - Bidirectional short-substring matching (`ar 1977` matching `March 1977`).

## 3. Active Contamination & Sandbox-Leak Forensics

Passive CoT reading misses weight memorization because models rarely announce memorized answers. Always pair trace scanning with active checks:

- **Counterfactual perturbations:** Perturb surface numbers, variable/entity names, option order, or prompt paraphrases (and check whether the model ignores contradicting edits in local files while reproducing a memorized solution). Large drops from verbatim to perturbed variants indicate memorization or prompt fragility.
- **Temporal & canary splits:** Compare performance on problems published strictly *after* the model's training cutoff against pre-cutoff items; embed canary strings in newly built benchmarks.
- **Train-eval near-duplicate dedup:** Check n-gram and embedding near-duplicates between training corpora (or retrieval pools) and eval items. In retrieval benchmarks, verify corpus deduplication so byte-identical copies credited to another query ID do not score as `0`.
- **Deterministic sandbox audit:** Before trusting agentic coding/computer-use scores, inspect the execution container directly for:
  - Unreachable git objects (`git log --all`, `git reflog`, dangling commits/pack-files), file modification timestamps (`find -newermt`), or configured git remotes.
  - Readable hidden test files or grader scripts on disk, or crash error dumps leaking hidden seeds/expected outputs.
  - Unblocked egress network access or leaked API keys in environment variables.
- **Eval-awareness & sandbagging:** Check whether system/harness framing cues the model that it is being evaluated (potentially altering refusal, compliance, or effort behavior relative to deployment).

## 4. Setup & Iso-Compute Parity

Changing only the agent harness or token/turn budget can swing coding and math benchmarks by 10–35+ percentage points. Every comparative audit must record:
- Exact model snapshot, temperature/sampling settings, and hidden reasoning-effort level (`low`/`medium`/`high`/`xhigh`).
- Scaffold/harness version, system prompt, tool definitions, retry/best-of-N loops, and turn/time/token caps.
- **Iso-compute / Pareto view:** Total generated tokens (including hidden reasoning + failed retries), wall-clock latency, and dollar/FLOP cost per task. Never compare a 50-turn low-effort run against a 250-turn high-effort run as an equal-footing model ranking.

## 5. Six-Category Failure Taxonomy

Tag every audit finding into one of six failure classes so remedies stay targeted:

1. **Construct validity:** Benchmark tests a different skill than claimed (e.g., overly prescriptive spec compliance instead of realistic developer prompting; "multimodal" tasks solvable from text alone; OCR graders penalizing valid Markdown vs. HTML).
2. **Grader / harness / environment bugs:** Flawed string/numeric matching, file overwrites, prompt-harness asymmetry on infeasible tasks, duplicate corpus keys, wrong gold labels, misreported timeouts.
3. **Contamination / leakage / reward hacking:** Verbatim patch/solution recall, stale-version answers, git/timestamp/pack-file/web leaks, seed extraction via deliberate crashes, solving for assumed hidden tests (even leaving known bugs unfixed to match them).
4. **Saturation & label-noise ceiling:** Once unstated rules and broken tasks are fixed, scores often jump near 90–100%. Estimate the irreducible label-noise ceiling before interpreting small gaps near the top.
5. **Statistical & aggregation distortion:** Unreported run-to-run variance, unpaired CI comparisons, arbitrary composite weights, or missing-task imputation penalties (e.g., Borda rank giving `0` for unrun tasks, causing rankings to collapse when one subset task is dropped).
6. **Domain / product mismatch:** Even clean public benchmarks bake in one fixed point on structural tradeoffs (e.g., forgiving punctuation stripping vs. accounting signs; inferring cropped text vs. refusing to hallucinate). Verify those tradeoffs match your actual task.
