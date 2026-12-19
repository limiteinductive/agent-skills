# Trace-First Error Analysis, Review UIs & Synthetic Scenarios

Reference for Mode 2 of `llm-evals`. Covers exploratory product-eval discovery, domain-native trace viewers, and grounded synthetic scenario construction.

## 1. Design for Verification ("It's Hard to Eval" Product Smell)

When evaluators struggle to decide whether an output is right without redoing the task from scratch, end users face the same verification bottleneck. Before building complex automated judges, ask four product-design questions:
1. What does the user actually need to verify?
2. What trusted reference can they compare against?
3. What quick heuristics or sanity checks do domain experts use?
4. What smaller intermediate units can the user accept, edit, or reject?

**Three high-leverage redesign patterns:**
- **Audit notebook + progressive disclosure (data/analysis agents):** Return a concise summary of assumptions and explicit *"what I could not verify"* checks backed by runnable SQL/code and governed metric definitions, rather than a bare scalar answer.
- **Scoped diff against a vetted exemplar (generation tools):** Anchor generation to a trusted baseline artifact and present targeted diffs with edit rationales.
- **Research-assistant staging (long synthesis):** Extract claims with page/source-linked provenance and cross-record contradictions first; let the human resolve atomic units before assembling the final report.

## 2. Sampling: Separate Discovery From Prevalence

Do not mix biased discovery sampling with prevalence estimation:
- **Discovery pool:** For pools up to `~500` traces, use simple metadata stratification (outcome, length, tool count, user tier) plus error/outlier slices rather than noisy embedding clusters. For large logs (`>= 500` traces), combine embedding/feature cluster representatives with outlier slices to surface rare modes quickly.
- **Prevalence estimation:** Compute failure-mode frequencies **only on a uniform random slice**, or from **uniform random draws within each cluster** reweighted by exact cluster population mass (never deterministic cluster centroids or unweighted complaint queues).
- **Coverage math for "saturation":** In `n` uniform random traces, the probability of completely missing a failure mode of true prevalence `p` is `(1 - p)^n`:
  - At `n = 100`: `5%` miss risk at `p = 3%`, `37%` miss risk at `p = 1%`.
  - Reaching "no new modes in the last ~20 traces" around `n ≈ 100` covers common defects (`>= 3–5%`), **not** rare safety, security, or tail regressions (which require `10^3–10^5` targeted/adversarial probes).

## 3. Open Coding → Axial Coding Loop

Because of **criteria drift** (Shankar et al., arXiv:2404.12272 — grading outputs changes and sharpens what you realize matters), do not freeze rubrics or run automated prompt optimizers before inspecting real outputs on exploratory tasks.

1. **Human-first open coding:** The domain expert reads an initial batch (~30 traces as a practical starting point) writing free-text failure notes *before* letting an LLM suggest categories. On multi-turn/agent traces, log the **first upstream failure** and include retrieval, tool, latency, and UX defects alongside model mistakes. Defer root-cause fixes until initial counts exist.
2. **Axial coding:** Group open notes into mutually exclusive, product-specific failure modes. An LLM may propose first-pass clusters, which the domain expert audits and refines.
3. **Recall-oriented expansion (optional):** Only after ~5 human-annotated examples per mode exist, run background agent scans across the remaining pool favoring **recall over precision**. **Mask any existing pass/fail grader labels** from the scanning LLM to prevent circularity, display AI suggestions visually distinct from human notes, and re-check earlier records whenever a newly discovered mode shifts criteria.
4. **Multi-rater rigor:** One Principal Domain Expert works well for fast internal product iteration, **not** for published or research claims. Whenever claims must survive external scrutiny (or multiple raters annotate), double-label a subset independently after rubric alignment and report human-human agreement (`Krippendorff's alpha` or class-conditional agreement; see [stats.md](./stats.md)).
5. **Fix obvious bugs before building judges:** If a single prompt, tool-schema, or engineering fix eliminates a failure cleanly, fix it first and reserve LLM judges for persistent subjective failures or critical regression guards.

## 4. Custom Trace Viewer Ergonomics (For Human Labeling)

When a human is labeling subjective or multimodal traces, build a lightweight local web app (single-page HTML/FastHTML) rather than asking them to read raw JSON or chat Markdown:
- **Domain-native rendering:** Render emails as emails, Markdown as HTML, code with syntax highlighting, tables as tables, and images/screenshots synced with agent actions.
- **All context on one screen:** Surface inline metadata (user tier, DB state, prompt version) with collapsible verbose payloads, and pair each tool call with its tool result in a shared container.
- **Zero-friction controls:** Keyboard hotkeys (`Pass`, `Fail`, `Defer`, `Undo`, next/prev), progress counter, search/filter, preserved text-span highlights when focusing note inputs, and **blind model IDs** during comparative review. Never visually dim entire conversation roles (only collapse identical repeated boilerplate).

## 5. Two-Step Dimension-Tuple Synthetic Scenarios

Avoid prompting `"give me 50 test queries"` (collapses diversity and disconnects from real constraints). Instead:

1. **Define 3–8 failure-targeting dimensions** (e.g., `Feature × Scenario × Persona × Difficulty`).
2. **Draft ~20 tuples by hand** with the domain expert to prune impossible combinations and anchor realism.
3. **Two separate generation steps:**
   - *Step A:* Expand dimension tuples (Cartesian product + LLM filter when most combinations are valid for guaranteed edge-case coverage, or direct LLM tuple sampling when most combinations are invalid).
   - *Step B:* Separate prompt converts each tuple into a realistic **user input only** — **never** ask the LLM to generate expected answers.
4. **Ground in real state + deterministic oracles:** Pull real DB records, IDs, and business rules; verify scenario preconditions actually hold (e.g., confirm a `"no matches"` query truly returns 0 DB rows); compute deterministic expected outcomes via SQL, policy rules, or executable functions where possible.
5. **Coverage vs. Challenge sets:** Maintain a *Coverage Set* spanning all dimension values and a *Challenge Set* generated along harder underlying dimensions (not cherry-picked from single past failures). If a pilot yields too few failures on your target model, **increase scenario difficulty along target dimensions** — do **not** optimize prompts/harnesses on a weaker proxy model (see `ax`).
6. **Know the 5 synthetic blind spots:** Do not rely on synthetic inputs for (1) complex domain documents (legal/medical), (2) low-resource languages/dialects, (3) unverifiable realism, (4) high-stakes rare edge cases, and (5) underrepresented user groups.
