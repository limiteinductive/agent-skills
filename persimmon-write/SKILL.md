---
name: persimmon-write
description: Draft or revise prose in a natural human voice using humans& Persimmon (persimmon-v0.1) via 3-take passage rerolls, interactive structure-to-paragraph collaborative drafting, left-to-right causal sessions, and a local preference-backed voice profile. Use when writing or polishing blog posts, bios, X posts, or DMs.
---

# Persimmon Write

Separate structure from voice. The frontier orchestrator plans verified facts and checks reader comprehension. humans& Persimmon (`persimmon-v0.1`) drafts prose in the author's voice, defaulting to 3 fresh takes per call.

Run every command via `python3 <SKILL_DIR>/scripts/persimmon_write.py` (resolve `<SKILL_DIR>` from this file). For complete schemas, flags, and recovery commands, read [references/cli-and-schemas.md](references/cli-and-schemas.md).

## Stage 0: Voice profile onboarding and privacy

Check the local voice profile (`$PERSIMMON_WRITE_HOME`, default `~/.persimmon-write`, keep outside git repos) for the active context:

```bash
python3 <SKILL_DIR>/scripts/persimmon_write.py profile status --context blog
```

If `action` is `"onboard_ask_references"` (fewer than 2 eligible references for that context + `general`), ask the user for 2 to 3 real excerpts showing how they write, then save each via a single-quoted heredoc so shell characters are never executed:

```bash
python3 <SKILL_DIR>/scripts/persimmon_write.py profile add-ref --context blog --source "past post" - <<'EOF'
Real excerpt from the author here.
EOF
```

Optionally store concise taste notes (replaces existing notes for that context after saving a `.bak`):

```bash
python3 <SKILL_DIR>/scripts/persimmon_write.py profile set-notes --context general - <<'EOF'
- No em dashes.
- Keep technical claims concrete and understated.
EOF
```

Selected same-context references, author-approved prose, and notes are sent to the Persimmon API and can be inspected free with `--dry-run`. Contexts stay strictly isolated (`dm` samples and notes never enter `blog` or `x` prompts, and `record` binds permanently to the reroll's context). Pass `--no-profile` to skip both injection and snapshot recording.

## Mode A: Interactive end-to-end drafting (recommended for new pieces)

Use this workflow whenever writing a full post, essay, or substantial piece together with the user:

1. **Lock the structure first:** agree on the organizing question, target reader, and ordered section-by-section outline before writing prose.
2. **Capture the user's verbatim ideas:** ask the user for their raw thoughts, anecdotes, and phrasing on the outline points. Explicitly offer two low-friction ways to answer: **speech-to-text / voice dictation** (great for natural cadence) or a **quick point-by-point interview**. Keep their exact wording and convictions intact.
3. **Build a verified first draft:** turn the captured ideas and primary evidence into a complete first draft so ordering, claims, and numbers are approved before prose polishing.
4. **Walk paragraph by paragraph with 3 Persimmon options (live learning loop):**
   - For each paragraph, write a 1-beat JSON with `"preceding"` (already-accepted paragraphs for left-to-right continuity), `"original"` (the current first-draft paragraph, metadata only for `--keep` and never sent during that reroll), and atomic bullet `"facts"` (never pre-written prose sentences, which Persimmon tends to echo).
   - Call `reroll` (default 3 takes), inspect each candidate's `checks` and `truncated` flags, and present choices cleanly via `remix`:
     - In **T3 Code**, run `persimmon_write.py remix <reroll_id> --html /tmp/persimmon-remix-<reroll_id>.html`, check it with `html_preview`, and show it inline with `html_render` (one clean editable draft with `Version 1 / 2 / 3` switches beside each varying paragraph, highlighting changed words on swap, and a `Copy text` / `Copy post` button).
     - In **CLI hosts without HTML rendering**, show the compact `markdown` card returned by `remix <reroll_id>` (shared wording shown once, varying parts labeled `a1..a3`, `b1..b3`), plus any hygiene or truncation warnings.
   - Immediately log the user's choice with `record <reroll_id> --pick N` (or `--keep`, `--sources 2,3 --edited - <<'EOF'` when they mixed takes or pasted an edited post from the picker, optional `--note "..."`) so contributing takes are never logged as rejected and the approved prose enters same-context retrieval (capped at 2 slots while preserving authentic references). If `reroll_id` is `null` with `snapshot_warning`, present the takes without calling `record`.
   - Repeat until the whole piece is done. When `record` returns `action: "distill_notes"`, inspect `profile show --context <ctx> --prefs 10` and update context notes via `profile set-notes --context <ctx>`.

## Mode B: Quick passage reroll (single paragraph, bio, X post, or DM)

For a single passage, bio, X post, or DM, skip the outline/first-draft stages: lock the angle first for hooks, write a 1-beat JSON with short atomic bullet `facts` (never full pre-written sentences) and optional `"original"`, run `reroll`, present via `remix` (interactive `html_render` picker in T3 Code, compact `markdown` card elsewhere), surface any `checks`/`truncated` flags, and record the user's pick or pasted mix:

```json
{
  "author": "Benji",
  "context": "blog",
  "original": "Current paragraph being revised.",
  "beats": [{ "facts": ["Atomic verified fact 1.", "Atomic verified fact 2."], "direction": "Direct and casual." }]
}
```

```bash
python3 <SKILL_DIR>/scripts/persimmon_write.py reroll beat.json
# Present in T3 Code (interactive picker) or CLI (compact diff card):
python3 <SKILL_DIR>/scripts/persimmon_write.py remix <reroll_id> --html /tmp/remix.html
# Record a clean pick:
python3 <SKILL_DIR>/scripts/persimmon_write.py record <reroll_id> --pick 2
# Record a remix or tweaked winner (prevents contributing takes from being marked rejected):
python3 <SKILL_DIR>/scripts/persimmon_write.py record <reroll_id> --sources 2,3 --edited - <<'EOF'
Final mixed or edited text.
EOF
# Or if the user kept their original:
python3 <SKILL_DIR>/scripts/persimmon_write.py record <reroll_id> --keep --note "original was tighter"
```

## Mode C: Blind SQLite session (autonomous or strict left-to-right drafting)

Use `start -> show -> draft -> select -> read -> next | more | patch -> export -> clean` when you need strict SQLite reader blindness across beats. Pass only `<id>` and key path to a fresh orchestrator with no access to `beats.json`. Note that a session freezes its injected voice profile at `start`; pass `--approved` on `next`/`more` only when the human author explicitly approved a multi-candidate choice (`n >= 2`) so autonomous picks never enter `preferences.jsonl`.

## Pairing with blind `$causal-read`

Keep structural critique and voice separate:
1. **Diagnose read-only:** delegate a fresh blind `$causal-read` reviewer to flag ordering gaps, missing premises, or unclear transitions. Never ask the reviewer to rewrite prose.
2. **Rewrite author-confirmed passages:** run `persimmon_write.py reroll` from atomic bullet facts on only the passages the author agrees need work, then record each pick.

## Voice rule

Once drafting in Persimmon's voice, never ghostwrite whole sentences or paragraphs with a frontier model. Route rewrites through `reroll` or `draft --note`, or keep the author's own wording verbatim. Reserve `patch` strictly for tiny typo, digit, or punctuation fixes, and keep zero em dashes in final prose.

## Secrets and pricing

Pass `--key-file PATH` (private file) or set `USER_MODEL_API_KEY`. Never log, print, or store keys in prompts, profile files, or repos. Check current rates and data-use terms at `https://persimmon.humansand.ai/pricing`; `--stop-usd` is checked before each call (per `reroll` invocation and cumulatively across a session), so a single in-flight call can exceed the cap.
