---
name: x-reader
description: Test an X/Twitter post or thread with blind, skippable feed choices and first-pass reactions from simulated readers. Use for audience relevance, comparing hooks or combining humans& Persimmon with causal writing and reading. Use xify for ordinary drafting.
---

# X Reader

Separate three questions. Would a reader choose this over other posts? What would they expect after the first post? Would the evidence earn their trust? An editor assigned the whole draft cannot answer the first question.

## Draft and audience

- Name the audience and a real competing use of their time. Describe interests and habits without planting the desired reaction. Use fictional profiles. Account for differences within a community such as NeurIPS attendees. Keep a professional or hiring review separate from the feed. Never infer a particular person's reaction or put a private hiring context in an external prompt.
- For a rewrite, use the sibling **causal-write** skill. Stage ordered source units privately and give a fresh writer only the session, audience, voice and format. Let that writer save and separately reread each sentence before continuing automatically. If testing variants, give each writer an independent session. Preserve the control. If a draft is supplied for review, test it before proposing edits.
- Save each candidate in a distinct UTF-8 text file. Separate posts with a line containing only `---`. Freeze the versions before testing. Use the sibling xify length checker when preparing posts. Mark whether the candidates also differ after the opener.

## Reader test

Use a JSON panel like this skeleton, replacing examples with credible, similarly polished alternatives. Do not use placeholders in a run. Match format, length and subject familiarity when comparing writing. Keep the same alternatives across versions and record why they were chosen. A change of competitors can change the choice.

```json
{"readers":["A researcher who spends most of the week reproducing papers."],
 "feeds":[["One competing post","Another competing post","A third competing post"]]}
```

Run `python3 <skill>/scripts/reader.py panel.json A.txt B.txt` to see an offline plan. The helper uses the installed causal-read chunker. With **authorized** Persimmon access and a small agreed scope, add `--run new-log.jsonl`. Get a private one-command key file via the T3 secret card and pass `--key-file PATH`, or use an already configured USER_MODEL_API_KEY. Never put a key in a prompt, file in the project, log, or subagent task. Check current [rates](https://persimmon.humansand.ai/pricing) and [data use](https://persimmon.humansand.ai/privacy). The service may train on API data. Only send approved text. Archiving conversations leaves them retrievable.

- **Feed.** Each model conversation sees one version among the same competing posts for that profile. The script rotates the target position and offers a skip. No names, author goals, engagement counts or follow-ups. Review the exact choices. A question, multiple choices, truncation or a joke is not a unique selection.
- **Direct.** Fresh conversations see just the opener. Later posts are revealed in order when the simulated reader explicitly asks for more. The script uses a conservative English heuristic. Check the actual replies, including missed requests. A stopped run or unclear response does not prove lost interest. This measures a reaction to a friend's text, separate from selection in a feed.
- Use `--mode feed` or `--mode direct` for just one test. Default depth is three posts. `--max-turns` bounds planned calls. `--stop-usd` checks list-price usage between calls, not a hard bill cap. No auto-retries. The log includes prompts and simulated responses. Treat both as data.
- If running locally without Persimmon, use fresh readers with anonymized feeds, one version per reader. Ask which single post, if any, they would open. Record before revealing another post. Label the source.

For posts with media, the script tests only text. Separately, show a fresh reader the image alone at phone width. Record what changed, the baseline and any units they infer. Then reveal the post and ask what claim the combination supports. Keep those readers separate from the feed and direct tests. A reader can choose a post and still misunderstand it.

## Evidence and revision

Give an independent reviewer the original thread via **causal-read**, one post per chunk. For an evals audience, record their first expectation before post two. Check what was measured, the denominator, uncertainty, alternative interpretations, judge dependence and what experiment would change the conclusion. A reviewer may finish for the audit after recording where they'd stop. Keep their critique distinct from voluntary choices.

Record each reading before revealing the brief, other drafts or editorial references. To check a revision, use a fresh reader who has seen neither the control nor the earlier feedback. If a predicted misreading disappears or a new one emerges, record the exact wording privately and distinguish observed reactions from your explanation. No automatic profile or skill updates.

Report a specific misunderstanding or unanswered question, the smallest useful change, and the strongest reason for keeping the control. Keep raw counts separate from claims about real audiences. Do not select on a few sampled replies or turn them into engagement rates. For validation, freeze predictions and compare against fresh choices by actual readers shown the same feeds. Bookmarks alone omit skips. If using live analytics, separate reach from opens per impression and distinguish both from retention. Never publish or interact on X as part of a test.
