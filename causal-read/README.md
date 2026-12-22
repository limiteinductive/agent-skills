# causal-read

By the time you ask an LLM to review your draft, it has already read the ending. It can list what is wrong, but not what a first-time reader was thinking before the explanation arrived.

`causal-read` is an agent skill that hands your draft to a fresh, read-only agent one chunk at a time. After each chunk, the reader notes what it understood, what it expects next and what confused it, without ever editing earlier notes.

## What you get

A short report built around the reader's chronological turning points: what they understood, where their guess changed, where they would have stopped, and the few fixes worth making.

Here are the actual reading notes from a Claude Opus 5.6 run on [evals/files/draft-a.md](evals/files/draft-a.md) (a draft about a test-result cache):

> **Reader:** fresh reader · software engineer who has never heard of this project · 11/11 chunks in order
>
> - **Chunk 1:** "brought the number down from 41% to 12%": the only number so far was 38 minutes. I guessed it meant tests rerun needlessly.
> - **Chunk 4:** Pinning the toolchain hash arrived as a rule with no problem behind it. I guessed a mismatched compiler had once produced wrong cached results.
> - **Chunk 6:** "The hit rate settled at 88%" made me change my chunk 1 guess to miss rate, since 88% and 12% add up to 100%.
> - **Chunk 7:** The failed attempts finally explained "the naive version" (chunk 2) and pinning (chunk 4). The actual problem was inconsistent hashes within one run, not the wrong results I had guessed.
> - **Chunk 10:** The headline figure was defined as repeated tests with unchanged inputs. My first guess was right and my chunk 6 revision was wrong.
>
> **Where I would stop:** chunk 4, "Pinning". It is a rule with no stated reason, and the promised three-attempt story hadn't begun.

The draft does explain the number, nine chunks too late.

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

In Codex, use `$causal-read` instead of `/causal-read`.

Supports Markdown, MDX, LaTeX, PDF, diffs and plain text. For a figure, diagram or social card, it runs a separate zero-context visual check ([references/visuals.md](references/visuals.md)).

## How it works

1. Your agent announces the assumed reader and starts a fresh, read-only subagent with no conversation history (falling back to a labeled self-check on hosts without subagents).
2. The `next` command in [scripts/causal_chunker.py](scripts/causal_chunker.py) returns one chunk and the token needed for the following chunk, so a reader stepping through `next` cannot jump ahead or fetch chunks in parallel.
3. The reader records notes after each chunk, flags the first point where it would quit, and never rewrites earlier notes.

The script strips text readers don't see (frontmatter, HTML/MDX/LaTeX comments). Everything runs locally; your agent's normal model and data settings apply. Full instructions are in [SKILL.md](SKILL.md).

## What it doesn't do

- **In our tests, it didn't catch more planted problems than a plain review.** Across Gemini 4 Neon, Claude Opus 5.6, Claude Sonnet 5.6, GPT-6.3 Astra and GPT-6.2 Sol, plain reviews and `causal-read` caught the same number of obvious ordering bugs (7 to 8 of 8), while all 5 `causal-read` runs surfaced the chunk 6 to chunk 10 misreading and 4 of 5 flagged a mid-draft stop point ([results](evals/RESULTS.md)).
- **It can't technically stop an agent from bypassing the script.** A model could still open the file directly. The handoff prompt puts the rule first (5 of 5 frontier models obeyed it with zero direct reads), and any direct read must be labeled a self-check.
- **It isn't a real human reader.** Use it to catch obvious structural friction before asking people for feedback.

## License

[MIT](LICENSE)
