# Technical Blog Craft Exemplars

User-endorsed references for structure, pacing, visuals, and voice. Treat these as structural patterns to compare against during Stage 1 (architecture) and Stage 6 (post-draft comparison) — never copy their tone or topic mechanically.

## 1. Engineering / Systems Note — Thinking Machines, "Zero Train-Inference Mismatch on Tinker" (Dec 2026)

URL: https://thinkingmachines.ai/news/zero-train-inference-mismatch/ (~1,240 prose words, ~5 min read)

**Why it works:**
- **News first, then thesis pivot:** States the shipped invariant and scope in sentence 1; pivots in paragraph 4 from a narrow RL stability fix to a universal systems thesis (*when trainer and sampler match bit-for-bit, any divergence becomes a bug oracle*).
- **Outsources prerequisites:** Links once to prior mechanism work instead of re-deriving it, keeping the post focused on *why exactness matters in practice*.
- **Proof by layered bug postmortems (no SOTA tables):** ~40% of the post walks through 4 concrete bugs across distinct stack layers (overlap scheduler race, FlashAttention `window_size = W` off-by-one, `torch.mm` `out_dtype` truncation, BF16/FP32 checkpoint mismatch), each linked directly to upstream PRs/issues/maintainer comments.
- **Self-implication builds trust:** Admits *"our own internal stack had this bug until we'd implemented KL0"* and notes team members worked on the affected OSS stacks.
- **Visuals replace code and math dumps:** 0 tables, 0 display equations, 0 code blocks (only 4 inline symbols). Three tight visuals carry the intuition: (1) interactive Galton board for bitwise-identical paths vs. 1 flipped decision, (2) paired real-run KL plots with exact run metadata (`LoRA rank 32, DeepMath, 100 steps, 256 rollouts`), (3) draggable bug-in-noise vs. bug-on-zero comparator.
- **Honest boundaries + 3-sentence close:** Dedicated *"Non-zero KL cases"* section spells out where KL0 breaks or is *"no longer a 'free lunch'"* (async policy lag, rolling updates, MLA/SWA replay), followed by a 48-word conclusion with zero hype.
- **Paragraph rhythm:** 2–4 sentences (~40–80 words) per paragraph, alternating concrete operational detail with crisp takeaways.

## 2. Structural Opening Rule — Gwern, "First, Make Me Care" (Jan 2026)

URL: https://gwern.net/blog/2026/make-me-care

**Why it works:**
- **Structural defect, not copyediting:** Opening with Wikipedia chronology, dictionary definitions, or dutiful preamble (*"fatal background"*) loses the reader before the good material; better prose or citations cannot fix a background-first order.
- **Create an itch on the first screen:** Lead with an anomaly, paradox, or unsolved knowledge gap (*"Venice built a maritime empire from a city that couldn't feed itself; so who fed it—and why didn't its enemies simply starve it out?"*).
- **Hook-extraction questions (Stage 0/1):** *"What do you find yourself ranting about repeatedly? What does the Wikipedia entry miss that frustrates you? How would the world differ if this were not true? If you were telling a friend in a rush why you were excited to write this down, what would you say?"*
- **Payoff contract:** Once attention is earned, backfill definitions, mechanics, and honest caveats rigorously to resolve the exact question raised — raising curiosity without paying it off destroys reader trust.
