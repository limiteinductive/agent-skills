# Agent skills

Skills for writing, research and working with coding agents. They follow the open [Agent Skills](https://agentskills.io) format for Claude Code, Codex and other compatible tools (skills that delegate to fresh subagents or run scripts depend on host support, with a labeled self-check fallback).

## causal-read

A review tells you what is wrong with your draft. [causal-read](causal-read/README.md) shows you what a first-time reader was thinking when they got there.

It gives the draft to a fresh agent one chunk at a time. The report says what the reader got wrong along the way, where they would have stopped, and the few fixes that matter most.

```bash
npx skills add limiteinductive/causal-read
```

See the [causal-read page](causal-read/README.md) (or the standalone [limiteinductive/causal-read](https://github.com/limiteinductive/causal-read) repo) for an example, how to use it, and what it doesn't do.

## Other skills

| Skill | Use it to |
|---|---|
| [additive](additive/SKILL.md) | Build writing or graphs only from what you ask for, with nothing added |
| [ui-fundamentals](ui-fundamentals/SKILL.md) | Review, fix or build a screen so it is clear, minimal and well arranged |
| [2027](2027/SKILL.md) | Add `/2027` to any request so it uses what is new or still good in 2027 |
| [adhd-focus](adhd-focus/SKILL.md) | Get unstuck and work in short, single-task sprints |
| [agent-harness](agent-harness/SKILL.md) | Design or debug the runtime around an LLM agent |
| [ax](ax/SKILL.md) | Improve tools, CLIs and docs that agents use |
| [blog-post](blog-post/SKILL.md) | Write or edit a technical post in your own voice |
| [causal-write](causal-write/SKILL.md) | Draft one sentence at a time without seeing later notes |
| [extrapolate](extrapolate/SKILL.md) | Generalize a concrete win into sibling sites, consolidation wins, next-step directions, and boundary cases |
| [human-spec](human-spec/SKILL.md) | Keep a human-written spec and decision log for an agent project |
| [idea-basins](idea-basins/SKILL.md) | Track competing research directions and why some were dropped |
| [illustrate](illustrate/SKILL.md) | Make clear HTML and SVG diagrams |
| [interactive](interactive/SKILL.md) | Discuss an idea in short, checked replies with the details parked in a log |
| [learn](learn/SKILL.md) | Turn corrections and successes into reusable rules or skills |
| [llm-evals](llm-evals/SKILL.md) | Audit benchmarks and build evals or LLM judges |
| [objectify](objectify/SKILL.md) | Turn a vague goal into clear criteria |
| [persimmon-write](persimmon-write/SKILL.md) | Draft prose with humans& Persimmon (needs an API key) |
| [research-paper](research-paper/SKILL.md) | Turn experiments into a LaTeX paper |
| [study-mode](study-mode/SKILL.md) | Learn through practice and spaced review |
| [theorize](theorize/SKILL.md) | Look for the principle behind a family of problems |
| [x-reader](x-reader/SKILL.md) | Test an X post on simulated readers (needs causal-read; live runs need Persimmon API access) |
| [xify](xify/SKILL.md) | Write or edit X posts |

## License

`causal-read` is [MIT licensed](causal-read/LICENSE). The other skills don't have a license yet.
