# causal-read

By the time you ask an LLM to review your draft, it has already read the ending. It can tell you what is wrong, but not what a first-time reader was thinking when they got there.

causal-read is an agent skill that hands the draft to a fresh agent one chunk at a time. After each chunk, the agent notes what it understood, what it expects next and what confused it. Only then does it get the next one.

## What you get

A short report on one reader's trip through your draft:

- what they thought it was about, and where that changed
- what they got wrong along the way
- where they would have stopped reading
- the few fixes that matter most

This is from a report on a [test draft](evals/files/out-of-order.md) about a cache for test results:

> **The 12%:** in chunk 1 I guessed that 41% to 12% was the share of needless re-runs. In chunk 6 "The hit rate settled at 88%" convinced me it was the miss rate, since 88 and 12 make 100. Chunk 10 showed my first guess was right.

The draft does explain the number, but nine chunks too late.

## Install

```bash
npx skills add limiteinductive/agent-skills --skill causal-read
```

Without Node, copy this folder into `~/.claude/skills/` for Claude Code or `~/.agents/skills/` for Codex and others.

It needs Python 3.9 or later, plus [Poppler](https://poppler.freedesktop.org) for PDFs.

## Use

Name the draft and the reader:

```text
/causal-read draft.md for an ML engineer who has never seen this project
```

In Codex, type `$causal-read` instead of `/causal-read`.

It reads Markdown, LaTeX, PDF, diffs and plain text. For a figure, diagram or social card, it runs a separate first-glance check.

## How it works

1. Your agent starts a new agent that knows nothing about your conversation, and tells it only who the reader is.
2. A [script](scripts/causal_chunker.py) gives that agent the first chunk and a token. The token is needed to get the next chunk, so it can't skip ahead through the script.
3. The agent writes its notes after each chunk and never edits earlier ones. That keeps the wrong guesses in the report.

The script also leaves out things your readers won't see, such as LaTeX comments and frontmatter. It runs on your machine and sends nothing anywhere. Your agent's usual data settings still apply.

The full instructions are in [SKILL.md](SKILL.md).

## What it doesn't do

- **It doesn't find more problems than a careful review.** We planted eight ordering problems in each of two drafts. In all 17 runs we counted, with and without the skill, Claude Opus 5.6 and Haiku 5.5 found all eight ([results](evals/RESULTS.md), including two runs we left out). Use it to see the reader's path through the draft.
- **It can't force an agent to follow the rules.** An agent could still open the file directly. The skill tells it not to, and asks for the report to be labeled a self-check if it did.
- **It isn't a person.** Show important drafts to a real one too.

## License

[MIT](LICENSE)
