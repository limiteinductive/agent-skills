"""CLI migration regressions using only disposable stores."""
import json
import os
import shlex
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import study


class MigrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = patch.dict(os.environ, {"HOME": tmp.name}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.store = self.home / ".study-mode" / "events.jsonl"
        self.sibling = self.store.with_name("study.db")
        self.old = self.home / ".codex" / "study-mode" / "study.db"

    def database(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE concepts (id, topic, name, suspended, created_at);
                CREATE TABLE events (id, concept_id, event_type, created_at, summary, evidence, next_step, payload_json);
                CREATE TABLE preferences (id, topic_norm, value, created_at);
                CREATE TABLE misconceptions (id, concept_id, text, active, created_at);
                INSERT INTO concepts VALUES ('old1', 'Math', 'Limits', 0, '2025-02-01T00:00:00Z');
                INSERT INTO preferences VALUES ('p1', '', 'Short questions', '2025-02-01T00:00:00Z');
            """)

    def cli(self, *args, rc=0):
        buf = StringIO()
        with redirect_stdout(buf):
            actual = study.main(list(args))
        self.assertEqual(actual, rc, buf.getvalue())
        return buf.getvalue() if "--human" in args else json.loads(buf.getvalue())

    def snapshot(self):
        return {p: (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                for p in self.home.rglob("*")}

    def test_reads_never_create_store_directory_or_lock(self):
        for source in (self.old, self.sibling):
            self.database(source)
            before = self.snapshot()
            with patch.object(sqlite3, "connect", side_effect=AssertionError("opened SQLite")):
                self.assertEqual(self.cli("status")["total_concepts"], 0)
                self.cli("find", "Limits")
                self.cli("topic")
                self.cli("pref")
            self.assertEqual(self.snapshot(), before)

    def test_old_default_and_ambiguous_sources(self):
        self.database(self.old)
        self.assertEqual(self.cli("status")["legacy_sources"][0]["source"], str(self.old))
        self.database(self.sibling)
        self.assertEqual([s["source"] for s in self.cli("status")["legacy_sources"]],
                         [str(self.sibling), str(self.old)])
        self.assertEqual(self.cli("import", rc=2)["error"]["code"], "AMBIGUOUS_SOURCE")
        self.assertFalse(self.store.exists())
        self.assertEqual(self.cli("import", "--from", str(self.old))["imported_events"], 2)

    def test_codex_override_quoted_commands_and_repeated_import(self):
        self.database(self.old)
        root = self.home / "Codex's #1 ?"
        os.environ["CODEX_HOME"] = str(root)
        self.assertNotIn("legacy_sources", self.cli("status"))
        db = root / "study-mode" / "study.db"
        self.database(db)
        hint, = self.cli("status")["legacy_sources"]
        self.assertEqual(hint["source"], str(db))
        self.assertIn(hint["dry_run_command"], self.cli("--human", "status"))
        before = self.snapshot()
        self.assertEqual(self.cli(*shlex.split(hint["dry_run_command"])[2:])["imported_events"], 2)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.cli(*shlex.split(hint["import_command"])[2:])["imported_events"], 2)
        saved = self.store.read_bytes()
        for flags in (["--dry-run"], []):
            result = self.cli("import", *flags)
            self.assertEqual((result["imported_events"], result["skipped_existing"]), (0, 2))
            self.assertEqual(saved, self.store.read_bytes())
        self.assertNotIn("legacy_sources", self.cli("status"))
        self.assertEqual(self.cli("status")["total_concepts"], 1)
        self.assertEqual(before[db], self.snapshot()[db])

    def test_custom_store_and_home_do_not_discover_global_database(self):
        self.database(self.old)
        for key in ("STUDY_MODE_HOME", "XDG_DATA_HOME", "--store"):
            custom = self.home / key
            args = ["--store", str(custom / "log.jsonl")] if key == "--store" else []
            with patch.dict(os.environ, {} if args else {key: str(custom)}):
                self.assertNotIn("legacy_sources", self.cli(*args, "status"))
                self.assertEqual(self.cli(*args, "import", rc=3)["error"]["code"], "SOURCE_NOT_FOUND")
                sibling = (custom / "study-mode" if key == "XDG_DATA_HOME" else custom) / "study.db"
                self.database(sibling)
                source, = self.cli(*args, "status")["legacy_sources"]
                self.assertEqual(source["source"], str(sibling))

    def test_conflicting_source_cannot_append_even_unrelated_rows(self):
        self.database(self.old)
        self.database(self.sibling)
        self.cli("import", "--from", str(self.old))
        saved = self.store.read_bytes()
        with closing(sqlite3.connect(self.sibling)) as db:
            db.executescript("""
                UPDATE concepts SET name = 'Derivatives';
                INSERT INTO preferences VALUES ('p2', '', 'Other', '2024-02-01T00:00:00Z');
            """)
        for flags in (["--dry-run"], []):
            result = self.cli("import", "--from", str(self.sibling), *flags, rc=3)
            self.assertEqual(result["error"]["code"], "IMPORT_ERROR")
            self.assertEqual(saved, self.store.read_bytes())

    def add_review(self, db, eid, cid, payload):
        db.execute("""
            INSERT INTO events VALUES (?, ?, 'review', '2025-02-02T00:00:00Z', '', '', '', ?)
        """, (eid, cid, json.dumps(payload)))

    def test_import_respects_revealed_answers(self):
        self.database(self.sibling)
        with closing(sqlite3.connect(self.sibling)) as db, db:
            self.add_review(db, "help", "old1", {"recall_result": "easy", "told": True})
        self.cli("import")
        self.assertEqual(self.cli("find", "old1")["concept"]["band"], "fragile")

    def test_review_before_creation_is_not_silently_lost(self):
        self.database(self.sibling)
        with closing(sqlite3.connect(self.sibling)) as db, db:
            self.add_review(db, "early", "old1", {"recall_result": "good"})
            db.execute("UPDATE events SET created_at='2020-01-01T00:00:00Z'")
        for flags in (["--dry-run"], []):
            self.assertIn("predates", self.cli("import", *flags, rc=3)["error"]["message"])
            self.assertFalse(self.store.exists())

    def test_invalid_reviews_abort_before_writing(self):
        self.database(self.sibling)
        cases = [
            (None, {"recall_result": "easy"}, "unknown concept"),
            ("missing", {"answerQuality": 0.5}, "unknown concept"),
            ("old1", {}, "recall_result"),
            ("old1", {"recall_result": "good", "hints_used": -1}, "hints_used"),
            ("old1", {"recallResult": "unknown"}, "recall_result"),
            ("old1", [], "recall_result"),
            *(("old1", {"answer_quality": aq}, "answer_quality")
              for aq in (True, "0.7", -0.1, 1.1, float("nan"))),
        ]
        for cid, payload, reason in cases:
            with self.subTest(cid=cid, payload=payload):
                with closing(sqlite3.connect(self.sibling)) as db, db:
                    db.execute("DELETE FROM events")
                    self.add_review(db, "bad1", cid, payload)
                for flags in (["--dry-run"], []):
                    error = self.cli("import", *flags, rc=3)["error"]
                    self.assertEqual(error["code"], "IMPORT_ERROR")
                    self.assertIn("bad1", error["message"])
                    self.assertIn(reason, error["message"])
                    self.assertFalse(self.store.exists())

    def test_legacy_review_grades_and_quality_are_repeatable(self):
        self.database(self.sibling)
        with closing(sqlite3.connect(self.sibling)) as db, db:
            for index, payload in enumerate((
                {"recall_result": "Hard", "answer_quality": 1},
                {"recallResult": "easy"},
                {"answer_quality": 0},
                {"answerQuality": 0.75},
            )):
                self.add_review(db, str(index), "old1", payload)
        self.assertEqual(self.cli("import")["imported_events"], 6)
        saved = self.store.read_bytes()
        reviews = [json.loads(line) for line in saved.splitlines()]
        self.assertEqual([e["grade"] for e in reviews if e["op"] == "concept.review"],
                         ["hard", "easy", "again", "good"])
        self.assertEqual(self.cli("import")["skipped_existing"], 6)
        self.assertEqual(self.store.read_bytes(), saved)

    def test_repeat_import_rejects_changed_concept_state(self):
        self.database(self.sibling)
        with closing(sqlite3.connect(self.sibling)) as db:
            db.executescript("""
                INSERT INTO misconceptions VALUES ('m1', 'old1', 'Original', 1, '2025-02-01T00:00:00Z');
            """)
        self.cli("import")
        saved = self.store.read_bytes()
        self.assertEqual(self.cli("import")["skipped_existing"], 2)
        for change in ("UPDATE concepts SET suspended = 1",
                       "UPDATE misconceptions SET text = 'Changed'",
                       "UPDATE misconceptions SET active = 0"):
            with self.subTest(change=change):
                with closing(sqlite3.connect(self.sibling)) as db, db:
                    db.execute("UPDATE concepts SET suspended = 0")
                    db.execute("UPDATE misconceptions SET text = 'Original', active = 1")
                    db.execute(change)
                    db.execute("DELETE FROM preferences WHERE id = 'p2'")
                    db.execute("INSERT INTO preferences VALUES ('p2', '', 'New', '2024-01-01T00:00:00Z')")
                for flags in (["--dry-run"], []):
                    error = self.cli("import", *flags, rc=3)["error"]
                    self.assertEqual(error["code"], "IMPORT_ERROR")
                    self.assertIn("imp_concept_old1", error["message"])
                    self.assertEqual(self.store.read_bytes(), saved)

    def test_repeat_import_after_title_disambiguation(self):
        self.database(self.sibling)
        self.cli("learn", "--legacy-create", "--topic", "Math", "--title", "Limits")
        self.assertEqual(self.cli("import")["imported_events"], 2)
        self.assertEqual(self.cli("import")["skipped_existing"], 2)

    def test_writes_do_not_migrate(self):
        self.database(self.sibling)
        self.cli("learn", "--legacy-create", "--topic", "Music", "--title", "Tempo")
        self.assertEqual(self.cli("status")["total_concepts"], 1)
        self.assertNotIn("imp_", self.store.read_text())

    def test_broken_database_is_discoverable_and_import_errors_are_structured(self):
        self.database(self.sibling)
        with closing(sqlite3.connect(self.sibling)) as db:
            db.execute("ALTER TABLE concepts RENAME COLUMN name TO wrong")
        for broken_schema in (True, False):
            if not broken_schema:
                self.sibling.write_bytes(b"not sqlite")
            self.assertIn("legacy_sources", self.cli("status"))
            for flags in (["--dry-run"], []):
                self.assertEqual(self.cli("import", *flags, rc=3)["error"]["code"], "IMPORT_ERROR")
                self.assertFalse(self.store.exists())


if __name__ == "__main__":
    unittest.main()
