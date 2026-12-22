# Agent skills

Skills for writing, research and working with coding agents. They follow the open [Agent Skills](https://agentskills.io) format, so they work in Claude Code, Codex and other tools that support it.

## causal-read

A review tells you what is wrong with your draft. [causal-read](causal-read/SKILL.md) shows you what a first-time reader was thinking when they got there.

It gives the draft to a fresh agent one chunk at a time. After each chunk, the agent notes what it understood, what it expects next and what confused it, without seeing the rest. The report says what the reader got wrong along the way, where they would have stopped, and the few fixes that matter most.

This is from a report on a [test draft](causal-read/evals/files/out-of-order.md) about a cache for test results:

> **The 12%:** in chunk 1 I guessed that 41% to 12% was the share of needless re-runs. In chunk 6 "The hit rate settled at 88%" convinced me it was the miss rate, since 88 and 12 make 100. Chunk 10 showed my first guess was right.

### Install

```bash
npx skills add limiteinductive/agent-skills --skill causal-read
```

Without Node, copy the `causal-read` folder into `~/.claude/skills/` for Claude Code or `~/.agents/skills/` for Codex and others.

Then name the skill and the reader:

```text
/causal-read draft.md for an ML engineer who has never seen this project
```

In Codex, type `$causal-read` instead of `/causal-read`.

It reads Markdown, LaTeX, PDF, diffs and plain text, and has a separate check for figures and social cards. It needs Python 3.9 or later, plus [Poppler](https://poppler.freedesktop.org) for PDFs. The script runs on your machine and sends nothing anywhere. Your agent's usual data settings still apply.

### What it doesn't do

- **It doesn't find more problems than a careful review.** We planted eight ordering problems in each of two drafts. In all 17 runs we counted, with and without the skill, Claude Opus 5.6 and Haiku 5.5 found all eight ([results](causal-read/evals/RESULTS.md), including two runs we left out). Use it to see the reader's path through the draft.
- **It can't force an agent to follow the rules.** The script gives out chunks in order, but an agent could still open the file directly. The skill tells it not to and asks it to say so if it did.
- **It isn't a person.** Show important drafts to a real one too.

## Other skills

| Skill | Use it to |
|---|---|
| [adhd-focus](adhd-focus/SKILL.md) | Get unstuck and work in short, single-task sprints |
| [agent-harness](agent-harness/SKILL.md) | Design or debug the runtime around an LLM agent |
| [ax](ax/SKILL.md) | Improve tools, CLIs and docs that agents use |
| [blog-post](blog-post/SKILL.md) | Write or edit a technical post in your own voice |
| [causal-write](causal-write/SKILL.md) | Draft one sentence at a time without seeing later notes |
| [human-spec](human-spec/SKILL.md) | Keep a human-written spec and decision log for an agent project |
| [idea-basins](idea-basins/SKILL.md) | Track competing research directions and why some were dropped |
| [illustrate](illustrate/SKILL.md) | Make clear HTML and SVG diagrams |
| [llm-evals](llm-evals/SKILL.md) | Audit benchmarks and build evals or LLM judges |
| [objectify](objectify/SKILL.md) | Turn a vague goal into clear criteria |
| [persimmon-write](persimmon-write/SKILL.md) | Draft prose with humans& Persimmon (needs an API key) |
| [research-paper](research-paper/SKILL.md) | Turn experiments into a LaTeX paper |
| [study-mode](study-mode/SKILL.md) | Learn through practice and spaced review |
| [theorize](theorize/SKILL.md) | Look for the principle behind a family of problems |
| [x-reader](x-reader/SKILL.md) | Test an X post on simulated readers (needs causal-read) |
| [xify](xify/SKILL.md) | Write or edit X posts |

## License

`causal-read` is [MIT licensed](causal-read/LICENSE). The other skills don't have a license yet.
