# Reader checks for a research paper

Use the intended audience and venue. Keep review notes private. A full-paper reader, a figure reviewer and the writer need different information. If separate reviewers are unavailable, run distinct self-checks and say which independent checks remain untested.

## Before drafting

Pick one or two strong papers with the same job as this one. For a methods paper, inspect how [MoCo](https://arxiv.org/abs/1911.05722) or [Wanda](https://arxiv.org/abs/2306.11695) makes a mechanism concrete. For empirical work, consider [Massive Activations](https://arxiv.org/abs/2402.17762) or [A Decade’s Battle on Dataset Bias: Are We There Yet?](https://arxiv.org/abs/2403.08632). For a benchmark, choose a comparable evaluation with a clear sample and scoring rule. Prefer a closer field or venue match when available.

Open the actual references. Record a specific passage or exhibit that solves a communication problem the draft shares. If references are unavailable, skip the comparison and state the limitation. Never imply an unread paper was reviewed.

## Figures in isolation

Give a fresh reviewer only the key figures and tables at publication size, in order. Mask the surrounding prose and captions. Do not include the abstract, intended takeaway or revealing filenames. Use a separate context for the full sequential read.

1. Ask what changed, what stayed fixed, what the marks measure and which comparison stands out. Record the answer before revealing captions.
2. Reveal the captions. Ask for the main finding, its scope and a conclusion that would go too far. For a diagram, ask the reviewer to trace a concrete input and identify the changed step.
3. Compare the reconstruction to the evidence. If the direction is unclear, fix the marks, labels or arrangement. If the claim is too broad, supply the missing condition where readers need it. Check the revised exhibit at its actual size.

For example, suppose two methods score 80% and 60% on one test, then 75% and 65% on another. If the point is that the gap halves, show the 20 and 10 percentage point gaps on a common scale. Keep the original rates available so readers can see that both methods moved. Identify what changed between tests and how many samples each rate covers.

## Compare presentation

Record the independent reading of the target before revealing the references. Use the same questions for each work. What can they explain after the abstract? Which example makes the method reproducible? Which figure resolves the main question? Where did they need to backtrack? Require page-level evidence. Compare clarity separately from novelty, reputation and effect size. Borrow the useful move while keeping the author's voice.

Use the PDF checker's `--compare-corpus DIR` with a directory of reference PDFs only to diagnose differences in density or layout. Its percentiles cannot establish comprehension. After substantial edits, use a new reader without the old scores, author brief or edit history. The writer should never grade their own revision as independent evidence.

## After review

At the end of each paper, ask what the guide missed and which automated flags misled the writer. For a consequential miss, retain a minimal before/after example in the working review notes, the mistaken inference, the smallest effective repair and a future test. If a check produced a false alarm, say when to ignore it. Keep the review in the current session unless the user asks to save it. If nothing generalizes, add no rule. Update reusable guidance only when authorized and keep project-specific details out of shared skills.

Adapted from Zhuang Liu’s [writing](https://github.com/zlab-princeton-internal/writing-guide), [figure](https://github.com/zlab-princeton-internal/figure-guide), [peer review](https://github.com/zlab-princeton-internal/peer-review) and [writing self-review](https://github.com/zlab-princeton-internal/paper-rating) guides.
