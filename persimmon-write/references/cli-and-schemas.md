# Persimmon Write CLI and Schema Reference

All commands run via `python3 <SKILL_DIR>/scripts/persimmon_write.py <command>`.

## Contexts and Prompt Scoping

Supported `--context` values: `blog`, `x`, `dm`, `bio`, `general`.

- Default `voice`, `setting`, `editor_description`, and closing prompt instructions adapt automatically to the resolved context (explicit values in beats JSON override defaults).
- Voice retrieval stays strictly scoped to the active context plus explicit `general` references and notes. Private `dm` or `bio` samples, preferences, and notes never leak into `blog` or `x` prompts, and `record` binds permanently to the reroll's context.
- Only explicit `references.json` entries (and inline `voice_samples`) are labeled as authentic `"Real writing excerpts"`. At least 2 of 4 automatic sample slots are reserved for them.
- All author-approved preference winners (`--pick`, `--edited`, and `--keep`) are placed in a separate `"Previously author-approved prose"` bucket (max 2 slots, prioritizing edited/kept winners over raw picks).

## Beat JSON Schemas

Unknown top-level or per-beat keys (including `original` or `preceding` passed to `start`) are surfaced in `"ignored_keys"` rather than dropped silently.

### 1-beat JSON (`reroll`)

```json
{
  "author": "Benji",
  "context": "blog",
  "preceding": [
    "Optional already-accepted paragraph 1 (replayed as prior Author turns for continuity)."
  ],
  "original": "Optional current text (metadata for --keep; never sent during this reroll; if kept via --keep it may appear in future same-context prompts as previously author-approved prose).",
  "beats": [
    {
      "facts": [
        "Atomic verified fact 1.",
        "Atomic verified fact 2."
      ],
      "length": "1 short paragraph (50-80 words)",
      "direction": "Open directly with the failure, no throat-clearing."
    }
  ]
}
```

`"original"` may appear at top level or inside `beats[0]`, or via `--original`. `"preceding"` may be a list of accepted paragraph strings or a blank-line-separated string; its numbers also ground the hygiene checker for the current paragraph, and top-level `title`/`deck` remain preserved in the prompt.

### Multi-beat JSON (`start`)

```json
{
  "title": "Post title",
  "deck": "Optional one-sentence deck",
  "author": "Benji",
  "context": "blog",
  "voice": "Optional override for tone and rhythm.",
  "voice_samples": ["Optional extra inline reference excerpt."],
  "setting": "Optional override for conversation setting.",
  "editor_description": "Optional override for Editor participant.",
  "beats": [
    {
      "id": "optional-slug",
      "heading": "## Section heading (optional)",
      "widget_before": "<!-- widget:fig1 -->",
      "facts": ["Atomic verified fact 1.", "Atomic verified fact 2."],
      "length": "1 short paragraph (60-90 words)",
      "direction": "Keep it concrete.",
      "widget_after": "<!-- widget:fig2 -->"
    }
  ]
}
```

## Safe Stdin Patterns

Always pass free-form prose (excerpts, notes, edited winners, patches) via `-` with a single-quoted heredoc so backticks, `$VARS`, and quotes are never expanded by the shell:

```bash
python3 <SKILL_DIR>/scripts/persimmon_write.py profile add-ref --context x --source "launch post" - <<'EOF'
Excerpt with `code`, $100, and "quotes".
EOF
```

## Subcommands and Key Flags

### `profile`
- `profile status [--context CTX]`: checks whether at least 2 eligible references exist (`context` + `general` when `--context` is passed; global count otherwise) and returns `action: "ready"` or `"onboard_ask_references"`.
- `profile add-ref [--context CTX] [--source LABEL] TEXT|-`: appends a locked, private reference excerpt (`0o600`, max 4,000 chars) and returns its `id`.
- `profile rm-ref ID_OR_INDEX`: removes a reference by `id` (preferred, e.g. `ref_a1b2c3`) or 1-based global `index` shown by `profile show`.
- `profile set-notes [--context CTX] TEXT|-`: replaces `voice_profile.md` (`general`) or `voice_profile.<ctx>.md`, saving a `.bak` copy first and returning `replaced_lines`.
- `profile show [--context CTX] [--limit 10] [--prefs 0]`: prints stored notes, bounded references (with `id` and global `index`), and up to 50 recent active preferences (filtered strictly to `CTX` before limiting when `--context` is passed).

### `reroll`, `remix`, and `record`
- `reroll BEATS|- [--context CTX] [--original TEXT] [--n 3] [--tier ultra|standard] [--max-tokens 240] [--note TEXT] [--key-file PATH] [--stop-usd 1.00] [--no-profile] [--dry-run]`
  - `--context` overrides `context` in the JSON file when passed; omit it to use the JSON's `context`.
  - Returns `reroll_id`, `candidates` (each with `checks` and `truncated`), `usage`, and optional `partial`/`stopped_reason`, `snapshot_warning`, or `cleanup_warnings`.
  - If saving the reroll snapshot fails after paid API calls, the paid candidates are still returned with `reroll_id: null`, `snapshot_warning`, and `action: "present_choices"`.
  - With `--no-profile`: skips profile injection, saves no snapshot, and returns `action: "present_choices"`.
- `remix [REROLL_ID] [--reroll-id ID] [--start N] [--html PATH]`
  - Reads a saved reroll snapshot, keeps shared paragraphs and shared sentence-boundary openings once, and groups varying paragraphs deterministically (falling back to a whole-post switcher when paragraph counts diverge).
  - Returns a compact `markdown` comparison card for CLI hosts, and with `--html PATH` writes a self-contained interactive picker (from `assets/remix.html`) ready for T3 Code `html_preview` / `html_render`.
- `record [REROLL_ID] [--reroll-id ID] (--pick N | --sources N,M | --keep | --undo) [--replace] [--edited TEXT|-] [--original TEXT] [--note TEXT]`
  - Bound permanently to the snapshot's context. `REROLL_ID` is optional only when exactly one unrecorded snapshot exists in `rerolls/`.
  - Pass `--sources 2,3 --edited -` when recording a multi-take remix so contributing takes are excluded from `rejected` (when `--pick N --edited` is passed without `--sources`, contributing takes are also auto-detected).
  - `preferences.jsonl` is authoritative for idempotency, conflicts, `--replace`, and `--undo`.

### Session commands (`start` .. `clean`)
- `start BEATS|- [--context CTX] [--no-profile]`: stages beats in `$PERSIMMON_WRITE_DIR` (default `/tmp`), freezes the injected voice profile for the session, pins deferred preference flushes to the originating `PERSIMMON_WRITE_HOME`, and returns `session` ID and metadata without beat contents.
- `show ID`: returns accepted draft so far and ONLY the current beat.
- `draft ID [--n 3] [--tier ultra|standard] [--max-tokens 260] [--note TEXT] [--key-file PATH] [--stop-usd 1.50] [--force-unlock] [--dry-run]`: reserves a single active draft lease (re-verified and renewed before every call), accumulates spend atomically, validates API usage counts, runs hygiene checks and `truncated` flag per candidate, and preserves completed takes on partial budget/API stops.
- `select ID CHOICE [--batch-id ID] [--reselect]`: selects candidate `1..N` in `phase == "select"` (or switches unpatched candidate when `--reselect` is passed), with optional `candidate_batch_id` guard.
- `read ID`: returns assembled draft through pending text, hygiene checks, and a single-use `ticket`.
- `patch ID TICKET TEXT|-`: surgical edit on pending text; invalidates ticket (must `read` again) and locks out `--reselect`.
- `next ID TICKET [--approved] [--note TEXT]` / `more ID TICKET [--approved] [--note TEXT]`: commits pending text. When `--approved` is set on a multi-candidate draft (`n >= 2`) with profile enabled, queues the preference durably in SQLite and flushes idempotently to `preferences.jsonl` (retrying automatically on later session commands if the ledger is temporarily unavailable). Single-candidate or `--no-profile` runs report `preference_recorded: false` with a reason.
- `status ID`: progress, phase, active draft flag, pending preference count, and cost estimate without beat contents.
- `export ID [--out PATH]`: prints or writes assembled Markdown.
- `clean ID [--force]`: flushes pending preferences and removes session SQLite file.
