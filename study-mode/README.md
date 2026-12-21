# Study Mode

Pick up a lesson in a new chat, even in a different project. The tutor keeps track of what you can do, where you got stuck and what to practice next. **Each skill has one flashcard. Practice takes it to 5, then spaced review helps you keep it there.**

Try `$study-mode teach me backprop`. After a few short questions you'll see a skill map. Work through one problem at a time. Say “just tell me” when you want the explanation, “harder” for a challenge or “show progress” to see the map.

## What am I aiming for?

When practice resumes, you get a specific target. “Branches · 3 → 4. Combine the effects of two paths without a hint.” The tutor points out what you can now do and what still needs work, at least every three assessed attempts on that skill. You earn the level through two different checks, including one away from the explanation.

Ask “How's my ladder?” for your personal score across saved lessons. **Independent** counts skills at 4 or 5. **Mastered** counts the ones at 5. Moving from 4 to 5 keeps your independent total and adds one mastery. Each has milestones at 1, 3, 5, 10, 25, 50, 100 and beyond. **Held in review** shows how many of your current 5s you have defended on a scheduled check since earning them.

The score follows your current evidence. Miss a review and you can earn that place back. Taking a break costs nothing. There is no separate points history. Standalone notes, old event entries and temporary lessons do not contribute. To inspect the same counts locally run `python3 -B scripts/lesson.py score` from this directory.

Each row on the map describes one thing you can learn to do. Its scope freezes when you first do it independently at 4. At 5 you can teach it and handle an unfamiliar case on your own. More advanced work gets a separate linked row. Reaching 5 on one row never requires mastering the whole subject.

The first check comes due 24 hours after reaching 5. FSRS-7 schedules subsequent checks from your answers. A missed or assisted check returns that skill to practice with the same definition. When you regain 5, the same card comes due the following day. Adding your own wording or resources is optional and requires your approval.

Say “continue where I left off” to resume or “review what's due” to practice cards. During lessons the tutor can fit a due skill into a natural break. “No review” skips that. There are no automatic messages. See the [worked conversation and behavior spec](SPEC.md).

## When you come back weeks later

Try “I have two minutes. Continue backprop.” The tutor picks up the next exercise and checks any relevant gap with a fresh example. An old level is a record of what you demonstrated then. Time away alone never changes it. A lesson can be finished while an approved card is still due.

“Just one Backprop review” limits practice to that topic and that many items. If you leave before answering, the question stays open. In another chat on the same device you can say “Here’s my answer to yesterday’s review” and give your answer. The tutor checks the saved question and records one attempt. When several questions could match, it asks which one you meant. “What’s due?” only reads the queue.

## Install the standalone skill

Use macOS or Linux with Python 3.10+ and a shell-enabled agent. The scripts use the standard library, including Unix file locking. No database server, API key or plugin is required. On Windows use a Linux environment such as WSL. Without shell access, tutoring works in chat with a copyable handoff.

From the root of a checkout containing this version, install a new copy for Codex.

```sh
dest="${CODEX_HOME:-$HOME/.codex}/skills/study-mode"
mkdir -p "$(dirname "$dest")"
mkdir "$dest" && cp -R study-mode/. "$dest/"
```

If the destination exists, compare and back up your copy before replacing it. Start a fresh session and select the standalone Study Mode skill. If an older plugin offers the same name, check which skill path loaded. The plugin and standalone skill have different storage formats.

## What stays on this device

All projects using the same user and storage configuration share a local directory. Study Mode picks the first available location from `$STUDY_MODE_HOME`, `$XDG_DATA_HOME/study-mode`, then `~/.study-mode`. Use absolute paths for overrides. There is no cross-device sync. These files are plain text. Chat history is managed separately by your host.

- `lessons/` holds a topic's map and cards in one revision. Each record contains the goal, phase, current skill, brief evidence, gaps, next exercise, levels and optional note preference. Each card holds its scope, links, last assessed time, optional approved note, pending question, latest review and compact FSRS state. Deleting a lesson removes its rubric cards and schedules too. Say “don't save today” to work without local memory.
- `events.jsonl` holds separately requested standalone cards, imported history, preferences and topic controls. Deleting a lesson leaves these records intact. A standalone card can still be scheduled at a lower level. A matching lesson topic and title adds the approved note to the rubric instead. A custom `--store` addresses only that event file.
- Older bookmarks expose one card per row on read. The first save can supply an existing row's missing criterion. No old review grades or attempt times are inferred. An existing level 5 uses the saved update time for its initial one-day interval. A record missing that date is eligible immediately.
- The optional time meter writes `meter.json` only when invoked separately. The [session reminder](scripts/reminder.py) reads an explicit session marker. Installing this skill registers no hooks.

## Optional session reminder

A tutor can spend several turns explaining something and lose track of the last time you practiced it. A host supporting Codex `UserPromptSubmit` can pass elapsed wall time, phase, position on the map, level, time since the last assessed attempt and review cues to the tutor on each message. The reminder includes breaks and cannot measure attention. It never changes a grade or interrupts the lesson.

To opt in, first verify that the host uses the same ID for `CODEX_THREAD_ID` and the hook's `session_id`. Set an absolute `STUDY_MODE_HOME` pointing to the same lesson home for both processes. Register `python3 -B /absolute/path/to/study-mode/scripts/reminder.py` for that event in the host. Only after saving a lesson, use `python3 -B scripts/reminder.py --start "Topic"` from this directory. Include `--minutes 20` only for an actual twenty-minute budget. End with `python3 -B scripts/reminder.py --stop` before changing activities. One session can own the marker at a time. It expires after two hours or fifteen minutes past a specified deadline. Unrelated prompts in the same marked session can still receive the reminder until stopped. Other sessions receive nothing.

## Existing cards and migration

Back up the directory before migrating. To inspect the old Codex plugin database from this skill directory, run the first two commands. The last command imports after you choose to proceed.

```sh
python3 -B scripts/study.py --json status
python3 -B scripts/study.py import --from "$HOME/.codex/study-mode/study.db" --dry-run
python3 -B scripts/study.py import --from "$HOME/.codex/study-mode/study.db"
```

Use the actual path from status if different. A custom data home checks only its sibling database. A nonempty store requires specifying the old path if it lives elsewhere. Import reads SQLite without updating it. A repeat of the same source skips known events. A conflict or invalid grade requires checking the source. Old reviews lacking a question still affect scheduling but cannot establish distinct-question mastery. The old `learn` creation command now requires an explicit `--legacy-create` compatibility flag. Use `enroll` for new cards.

## Verify

From this directory run `python3 -B -m unittest discover -s scripts`. The optional real-data integration test uses a temporary copy of an existing old Codex database. Use a disposable HOME for synthetic fixtures only. The [FSRS-7 comparison](scripts/test_fsrs_parity.py) includes the pinned Rust fixture generator. It checks 32 transitions within floating-point tolerances. Study Mode applies a one-day minimum after Good or Easy separately from the raw interval calculation.

## Give a card a visual or a source

After writing your own note, try “Add a picture of the two paths cancelling, and link the PyTorch explanation on the back.” The tutor proposes the extra material for your approval. Answer the recall question first, then see the supporting material.

[Sample card back](examples/branches.html) · [Editable metadata](examples/resources.json)

Pass JSON inline or as `--metadata-json @file.json` during enrollment or a confirmed edit. The object can contain tags, source details and arbitrary nested fields. Each item in `resources` needs a `type` and `author` (learner or tutor). The optional `side` defaults to back. Content can include HTML, SVG, a URL, a file reference, code or a custom payload. Stored resources are data. The CLI does not execute, fetch or render them. A file reference does not copy the file. Keep the full object under 64 KiB. Only an exact card ID lookup returns it. To append one resource, pass just that resource to `learn --id ID --add-resource JSON --confirmed --eid EVENT`. A metadata replacement updates the full object. Neither changes the review schedule. Use the `metadata_revision` from `find ID` with `learn --id ID --revision REV --metadata-json @file.json --confirmed --eid EVENT`. A stale replacement is rejected. Reopen the card and approve the merged result before retrying.

## For agents

Load the [teaching guide](SKILL.md) for lessons and the [recall guide](references/recall.md) when working on cards. For a scoped review, `study.py --json status --brief --only-topic T` returns open questions and the next available target with recent questions, without loading card backs. Open questions count toward the total due but never appear again as new targets. Omit the topic for the global queue. Add `--due-limit 0` for counts and lesson gaps without question text. `find ID --front` reads only the approved front resources of one active card. Full status and exact-ID detail remain available for inspection.

`lesson.py list` returns up to 20 names, newest first. Use `--offset` with `next_offset` to continue. Both tools return structured errors in JSON mode. Exit 2 indicates invalid input, 3 a conflict or invalid operation, and 4 a storage failure. Check the error code and recovery hint before retrying.
