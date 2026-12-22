# causal-read

By the time you ask an LLM to review your draft, it has already read the ending. It can list what is wrong, but not what a first-time reader was thinking before the explanation arrived.

`causal-read` is a minimalist agent skill that hands your draft to a fresh, read-only agent one chunk at a time. After each chunk, the reader notes what it understood, what it expects next and what slowed it down, without ever editing earlier notes.

## What you get

A short report built around the reader's chronological turning points: what they understood, where their guess changed, where they would stop, and the few fixes worth making.

![Causal-read progressive chunk reveal example](assets/example.png)

Sample excerpt from a Claude Opus 5.6 run on [evals/files/draft-a.md](evals/files/draft-a.md), a test-cache post that delays key definitions until the end (`fresh reader · software engineer · 11/11 chunks`):

| Chunk | What the reader saw | What they thought at that moment |
|---|---|---|
| **1** | `"brought the number down from 41% to 12%"` | Guessed needless test reruns (the only prior number was `38 minutes`). |
| **4** | `## Pinning` (toolchain hash rule, no problem yet) | Guessed a mismatched compiler had produced wrong cached results. **Would stop here.** |
| **6** | `"The hit rate settled at 88%"` | **Changed guess** to cache miss rate (`88% + 12% = 100%`). |
| **10** | `12%` defined as share of runs repeating unchanged tests | **First guess was right; chunk 6 revision was wrong.** |

The draft does explain the 12% figure, nine chunks too late.

## Install

```bash
npx skills add limiteinductive/causal-read
```

Without Node, copy this folder into `~/.claude/skills/causal-read` for Claude Code or `~/.agents/skills/causal-read` for Codex and other [Agent Skills](https://agentskills.io) tools.

Requires Python 3.9+, plus [Poppler](https://poppler.freedesktop.org) (`pdftotext`) for PDFs.

## Use

Name the draft and the intended reader:

```text
/causal-read draft.md for an ML engineer who has never seen this project
```

In Codex, use `$causal-read` instead of `/causal-read`. It supports Markdown, MDX, LaTeX, PDF, diffs and plain text.

You can also use it for visual cold reads of figures, diagrams and social cards ([references/visuals.md](references/visuals.md)), call it as a read-only step from other writing skills, or run [scripts/causal_chunker.py](scripts/causal_chunker.py) from your own scripts on files with a Markdown heading before each post or turn.

## How it works

1. Your agent states the assumed reader and starts a fresh, read-only subagent with no conversation history (falling back to a labeled self-check on hosts without subagents).
2. The `next` command in [scripts/causal_chunker.py](scripts/causal_chunker.py) returns one chunk and the token needed for the next, so a reader stepping through `next` cannot jump ahead or fetch chunks in parallel.
3. The reader records notes after each chunk, flags the first point where it would quit, and never rewrites earlier notes.

The script strips text readers don't see (frontmatter, HTML/MDX/LaTeX comments) and runs locally; your agent still sends the chunk text to whatever model you use. Full instructions are in [SKILL.md](SKILL.md).

## Test results

On the four frontier models tested both ways on [evals/files/draft-a.md](evals/files/draft-a.md), plain reviews and `causal-read` caught the same number of planted ordering bugs (7 or 8 of 8).

The difference is visibility into the reading path: all 5 `causal-read` runs mistook the 12% for the cache miss rate at chunk 6 before chunk 10 corrected it, and 4 of 5 said they would have stopped midway (plain reviews already saw chunk 10 and were not asked for a running belief log or stop point). Full cross-model table in [evals/RESULTS.md](evals/RESULTS.md).

## Limits

- A model could still bypass the script and open the file directly. The handoff prompt puts the rule first (5 of 5 frontier models obeyed it with 0 direct reads), and any direct read must be labeled a self-check.
- This is a simulated reader, not a person. Use it to catch ordering and clarity blind spots before asking real readers for feedback.

## License

[MIT](LICENSE)
