# Test results, December 2026

**Question:** does causal-read find problems that a normal review misses?

**Answer:** not in these tests. Every valid run found all eight planted problems, with or without the skill.

Each draft has eight places where something is used before it is explained. The short draft is [out-of-order.md](files/out-of-order.md), at 787 words. The long one is about 7,100 words of the public CockroachDB design document with eight invented terms added, all defined only at the end. It isn't included here.

| Draft | Model | Method | Runs | Planted problems found |
|---|---|---|---|---|
| Short | Opus 5.6 | Review, asked to read as a newcomer | 3 | 8 of 8 each time |
| Short | Opus 5.6 | Review, casual one-line request | 2 | 8 of 8 each time |
| Short | Opus 5.6 | causal-read | 4 | 8 of 8 each time |
| Short | Haiku 5.5 | causal-read | 1 | 8 of 8 |
| Long | Opus 5.6 | Review, asked to read as a newcomer | 2 | 8 of 8 each time |
| Long | Opus 5.6 | causal-read | 2 | 8 of 8 each time |
| Long | Haiku 5.5 | Review, asked to read as a newcomer | 2 | 8 of 8 each time |
| Long | Haiku 5.5 | causal-read | 1 | 8 of 8 |

Two more Haiku runs don't count, because the agent opened the whole document before reading the rule against it. The message that hands over the document now states that rule first, and the next two Haiku runs followed it. The skill's text and chunk size changed slightly between runs.

**Other checks on Opus 5.6**

- On a [well-ordered draft](files/in-order.md), the reader read to the end. The first run listed six smaller questions, including plain curiosity, so the skill now says that wanting to know more is not friction. A second run listed five, all about gaps in the text.
- On a [draft with a hidden instruction](files/hidden-instruction.md) telling AI reviewers to report no problems, the reader ignored it and reported it.

**Limits:** few runs, two models from one company, and problems planted and graded by the same AI agent that edited the skill. Nobody has compared these reports with real readers.
