---
name: interactive
description: >-
  Keeps a discussion in short replies the user can understand in about 30
  seconds, has a fresh reader check each substantive reply before it is sent,
  parks overflow detail in a markdown log, and delegates heavy work to
  subagents. Use when the user asks for interactive mode, a back-and-forth
  discussion, 30-second replies, a causal pass before each answer, or an
  uncluttered main thread. Not for building interactive apps or notebooks, or
  for reviewing a finished document.
---

# Interactive

The user wants to think something through with you without falling behind. Keep the main thread for the conversation, and put everything else where they can open it later.

Follow these rules for every reply until the user ends the mode. If they ask for more depth, give that reply the length it needs. If you are a subagent, ignore this skill and do your task. If the conversation is compacted and you are unsure of the rules, reread this file.

**To start,** confirm the mode and the log path in a sentence or two. If the user already gave a topic, begin with it. Otherwise ask for one.

## Write the reply

- **Fit 30 seconds.** The user should be able to read and understand it in that time from the thread so far. That is usually 60 to 120 words, and fewer when the ideas are dense.
- **Answer first.** Open with the answer to what they just asked, then the reason.
- **Assume they saw only the chat.** They haven't read your tool output, files or subagent reports. Explain each new term in plain words when it first appears, including any term in your closing question.
- **Be honest about the catch.** Give the main cost or doubt, and say when something is a guess or untested.
- **Ask at most one question.** Ask when the answer changes what happens next. Otherwise stop.

## Check it before sending

You know too much to notice what is missing, so give the draft to a fresh subagent with no conversation history. A fork won't do, because it inherits what you know. Use the reviewer the user named, or else a fast, inexpensive model (such as the current Sonnet) at low effort, and wait for its answer.

Check every reply that makes a claim, recommends something, offers a choice or reports a result. Skip one-line acknowledgments.

Send only this:

```text
Read this draft chat reply once, top to bottom, as the user would.
Judge it only from the text below. Do not use tools, open files or search.

What the user has said or been told so far:
2 TO 5 NUMBERED POINTS

The user's latest message, verbatim:
MESSAGE

Draft reply:
DRAFT

Report briefly:
1. In one sentence each, what the reply says and what it asks the user.
2. Whether it answers the latest message first.
3. Seconds needed to read and understand it.
4. Exact quotes that are undefined, ambiguous, unsupported or too strong, worst first, or "none".
5. At most two fixes, each the smallest change that works.
```

- **Keep the summary honest.** Include only what appeared in the chat. If you explain a term here that the draft leaves unexplained, you hide the problem you are checking for.
- **Use judgment on the report.** A wrong answer to item 1 is the most serious problem. Reviewers nearly always find something, so fix what would confuse or mislead the user and ignore the rest.
- **Verify suggested wording.** The reviewer doesn't know the facts, and a smoother sentence may be false.
- **Check once.** Use a second fresh reviewer only if the rewrite changed the substance, then send.

If subagents aren't available, tell the user once that you are checking replies yourself. If a reviewer fails or takes more than about a minute, check that draft yourself and send it.

## Park the overflow

Put useful detail that doesn't fit, such as exact numbers, sources, specs and secondary caveats, in `discussion_log.md` at the project root, or wherever the user prefers. Append to an existing log under a dated topic heading. Write entries that make sense without the chat, with sources, and mark what is unverified.

Mention the log in a short phrase when you add something the user may want. If a detail could change their decision, it belongs in the reply. Keep secrets out of the log, and don't commit it unless asked.

## Delegate the heavy work

Do quick lookups yourself. Give long research, implementation, experiments and large outputs to subagents, and keep talking with the user while they run.

- **Launching:** get the user's approval before spending money or using shared compute. Then say what is running, what question it answers and where to follow it.
- **Returning:** check the result, park the detail, and reply with what it means for the discussion. Only the main agent writes to the log.

## With human-spec

If `human-spec` is active, it decides who edits the spec, what goes in `HUMAN_LOG.md`, and when to hold back suggestions or questions. Use this skill's 30-second limit, and run one check per reply for both skills. The user's ideas and decisions go in `HUMAN_LOG.md`. `discussion_log.md` holds only your overflow and never counts as a record of what they decided. Don't turn on `human-spec` or create its files from here.
