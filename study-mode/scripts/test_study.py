#!/usr/bin/env python3
"""Unit tests for study.py (FSRS-7 math, guardrails, identity, idempotency, SQLite import) and study_meter.py."""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path

import study


class TestStudyMode(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name) / "events.jsonl"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(self, *args: str) -> tuple[int, dict]:
        buf = StringIO()
        with contextlib.redirect_stdout(buf):
            rc = study.main(["--store", str(self.store), "--json", *args])
        return rc, json.loads(buf.getvalue())

    def test_fsrs7_same_day_and_spaced_progression(self) -> None:
        t0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
        s, sf, d, last = None, None, None, None
        for i in range(6):
            now = t0 + timedelta(minutes=10 * i)
            s, sf, d, _, _, _ = study.fsrs7_step(s, sf, d, last, now, grade=3)
            last = now
        # 6 same-session Good reviews must NOT manufacture months of retention.
        self.assertLess(s, 10.0)
        self.assertGreater(s, 3.0)

        # Spaced review 4 days later grows stability; lapse 10 days later reduces it and raises difficulty.
        t1 = last + timedelta(days=4)
        s2, sf2, d2, r1, elapsed, _ = study.fsrs7_step(s, sf, d, last, t1, grade=3)
        self.assertAlmostEqual(elapsed, 4.0, places=3)
        self.assertLess(r1, 0.95)
        self.assertGreater(s2, s)

        t2 = t1 + timedelta(days=10)
        s3, sf3, d3, _, _, _ = study.fsrs7_step(s2, sf2, d2, t1, t2, grade=1)
        self.assertLess(s3, s2)
        self.assertLessEqual(sf3, s3 * 0.8 + 1e-4)
        self.assertGreater(d3, d2)

    def test_fsrs7_high_retention_95_graduates_cleanly(self) -> None:
        t = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
        s, sf, d, last = None, None, None, None
        for _ in range(10):
            s, sf, d, _, _, due = study.fsrs7_step(s, sf, d, last, t, grade=3, retention=0.95)
            self.assertGreaterEqual((due - t).total_seconds(), 86400.0 - 1.0)
            last = t
            t = due
        self.assertGreater(s, 50.0)

    def test_same_second_learn_then_review_preserves_causal_order(self) -> None:
        # Force identical timestamps with review eid sorting lexicographically before learn eid.
        ts = "2026-12-13T10:00:00.000Z"
        lines = [
            json.dumps({"eid": "z_learn", "ts": ts, "op": "concept.learn", "cid": "c_1", "topic": "ML", "title": "RoPE"}),
            json.dumps({"eid": "a_review", "ts": ts, "op": "concept.review", "cid": "c_1", "grade": "good", "depth": "recall", "hints": 0, "told": False, "evidence": "ok"}),
        ]
        self.store.write_text("\n".join(lines) + "\n", encoding="utf-8")
        rc, found = self.run_cli("find", "c_1")
        self.assertEqual(rc, 0)
        self.assertEqual(found["concept"]["review_count"], 1)

    def test_torn_trailing_record_does_not_swallow_next_write(self) -> None:
        self.store.write_bytes(b'{"eid":"broken","ts":"2026-12-13T10:00:00Z"')  # No trailing newline, malformed
        rc, res = self.run_cli("learn", "--legacy-create", "--topic", "ML", "--title", "FlashAttention", "--summary", "IO-aware attention")
        self.assertEqual(rc, 0)
        cid = res["concept"]["id"]
        rc, found = self.run_cli("find", cid)
        self.assertEqual(rc, 0)
        self.assertEqual(found["concept"]["title"], "FlashAttention")

    def test_idempotency_conflicts_retract_and_review_retry(self) -> None:
        rc, res = self.run_cli("learn", "--legacy-create", "--topic", "ML", "--title", "Softmax temperature", "--summary", "Scaling logits", "--eid", "k1")
        self.assertEqual(rc, 0)
        cid = res["concept"]["id"]

        # Exact retry with same eid -> deduplicated=True.
        rc, res2 = self.run_cli("learn", "--legacy-create", "--topic", "ML", "--title", "Softmax temperature", "--summary", "Scaling logits", "--eid", "k1")
        self.assertEqual(rc, 0)
        self.assertTrue(res2["deduplicated"])

        # Reusing same eid with different payload -> EID_CONFLICT (exit 3).
        rc, conflict = self.run_cli("learn", "--legacy-create", "--topic", "History", "--title", "Rome", "--summary", "Other", "--eid", "k1")
        self.assertEqual(rc, 3)
        self.assertEqual(conflict["error"]["code"], "EID_CONFLICT")

        # Distinct explicit eids with identical payload must NOT collapse within 60s.
        rc, r1 = self.run_cli("review", "--id", cid, "--grade", "good", "--depth", "application", "--evidence", "ok", "--eid", "rev1")
        self.assertEqual(rc, 0)
        rc, r2 = self.run_cli("review", "--id", cid, "--grade", "good", "--depth", "application", "--evidence", "ok", "--eid", "rev2")
        self.assertEqual(rc, 0)
        self.assertFalse(r2["deduplicated"])
        self.assertEqual(r2["concept"]["review_count"], 2)

        # Update note via learn, then retry review rev1 -> must NOT KeyError on history[-1].
        rc, _ = self.run_cli("learn", "--id", cid, "--summary", "Updated summary")
        self.assertEqual(rc, 0)
        rc, r1_retry = self.run_cli("review", "--id", cid, "--grade", "good", "--depth", "application", "--evidence", "ok", "--eid", "rev1")
        self.assertEqual(rc, 0)
        self.assertTrue(r1_retry["deduplicated"])
        self.assertEqual(r1_retry["grading"]["raw_grade"], "good")

        # Retract rev2 (with unique payload), then re-review with auto-eid within 60s -> must NOT collide with retracted rev2.
        rc, r_uniq = self.run_cli("review", "--id", cid, "--grade", "good", "--depth", "application", "--evidence", "retract-me", "--eid", "rev_u")
        self.assertEqual(rc, 0)
        rc, rt = self.run_cli("retract", "--event-id", "rev_u", "--reason", "mistake", "--yes")
        self.assertEqual(rc, 0)
        rc, r3 = self.run_cli("review", "--id", cid, "--grade", "good", "--depth", "application", "--evidence", "retract-me")
        self.assertEqual(rc, 0)
        self.assertFalse(r3["deduplicated"])
        self.assertEqual(r3["concept"]["review_count"], 3)

        # Retracting a retraction restores rev_u.
        rc, _ = self.run_cli("retract", "--event-id", rt["eid"], "--reason", "undo", "--yes")
        self.assertEqual(rc, 0)
        rc, found = self.run_cli("find", cid)
        self.assertEqual(found["concept"]["review_count"], 4)

    def test_guardrails_misconceptions_prefix_slug_and_retention(self) -> None:
        rc, res = self.run_cli("learn", "--legacy-create", "--topic", "ML", "--title", "KV Cache", "--misconception", "caches gradients")
        self.assertEqual(rc, 0)
        cid = res["concept"]["id"]

        # Empty or 1-char resolve_misconception must NOT wipe active misconceptions.
        rc, res2 = self.run_cli("learn", "--id", cid, "--resolve-misconception", "", "--resolve-misconception", "a")
        self.assertEqual(rc, 0)
        self.assertEqual(res2["concept"]["active_misconceptions"], ["caches gradients"])

        # Empty or 'c_' --id must NOT match a concept.
        rc, err1 = self.run_cli("review", "--id", "", "--grade", "good", "--depth", "recall", "--evidence", "x")
        self.assertEqual(rc, 2)
        rc, err2 = self.run_cli("review", "--id", "c_", "--grade", "good", "--depth", "recall", "--evidence", "x")
        self.assertEqual(rc, 3)

        # Updating --slug to collide with another active concept must fail with CONCEPT_EXISTS.
        rc, res_b = self.run_cli("learn", "--legacy-create", "--topic", "ML", "--title", "Flash Decoding")
        self.assertEqual(rc, 0)
        cid_b = res_b["concept"]["id"]
        rc, dup_slug = self.run_cli("learn", "--id", cid_b, "--slug", res["concept"]["slug"])
        self.assertEqual(rc, 3)
        self.assertEqual(dup_slug["error"]["code"], "CONCEPT_EXISTS")

        # Lowering --retention reschedules existing reviewed concepts further out.
        rc, rev = self.run_cli("review", "--id", cid, "--grade", "good", "--depth", "recall", "--evidence", "ok")
        self.assertEqual(rc, 0)
        due_90 = study.parse_ts(rev["fsrs"]["due_at"])
        rc, _ = self.run_cli("pref", "--retention", "0.80")
        self.assertEqual(rc, 0)
        rc, found = self.run_cli("find", cid)
        due_80 = study.parse_ts(found["concept"]["due_at"])
        self.assertGreater(due_80, due_90)

    def test_mastery_blocks_utc_midnight_2_second_loophole(self) -> None:
        t1 = datetime(2026, 12, 1, 23, 59, 59, tzinfo=timezone.utc)
        t2 = datetime(2026, 12, 2, 0, 0, 1, tzinfo=timezone.utc)
        events = [
            {"eid": "e1", "ts": study.fmt_ts(t1 - timedelta(minutes=5)), "op": "concept.learn", "cid": "c1", "topic": "ML", "title": "Attention"},
            {"eid": "e2", "ts": study.fmt_ts(t1), "op": "concept.review", "cid": "c1", "grade": "easy", "depth": "transfer", "hints": 0, "told": False, "prompt": "What changes under masking?"},
            {"eid": "e3", "ts": study.fmt_ts(t2), "op": "concept.review", "cid": "c1", "grade": "good", "depth": "application", "hints": 0, "told": False, "prompt": "What if all scores tie?"},
        ]
        s_short = study.fold_events(events)
        self.assertEqual(s_short.concepts["c1"].stage, "practiced")

        # Adding a qualifying unassisted high-depth review >= 24h later achieves mastered.
        events.append({
            "eid": "e4",
            "ts": study.fmt_ts(t1 + timedelta(hours=25)),
            "op": "concept.review",
            "cid": "c1",
            "grade": "good",
            "depth": "application",
            "hints": 0,
            "told": False,
            "prompt": "How does scaling affect weights?",
        })
        s_ok = study.fold_events(events)
        self.assertEqual(s_ok.concepts["c1"].stage, "mastered")

    def test_unicode_and_symbol_slugs(self) -> None:
        self.assertNotEqual(study.slugify("C"), study.slugify("C++"))
        self.assertNotEqual(study.slugify("C++"), study.slugify("C#"))
        self.assertEqual(study.slugify("C++"), "c-plus-plus")
        self.assertEqual(study.slugify("C#"), "c-sharp")
        self.assertIn("λ", study.slugify("λ-calculus"))
        self.assertEqual(study.slugify("日本語"), "日本語")

    def test_study_meter_resilience_and_dt_labels(self) -> None:
        meter_script = Path(__file__).parent / "study_meter.py"
        env = dict(os.environ, STUDY_MODE_HOME=self.tmp.name)
        meter_file = Path(self.tmp.name) / "meter.json"
        # Corrupt non-dict JSON must not crash.
        meter_file.write_text("null", encoding="utf-8")
        out1 = subprocess.check_output([sys.executable, str(meter_script)], env=env, text=True)
        self.assertIn("[study-meter]", out1)
        # Without --mark-assistant, second prompt emits dt_turn=.
        out2 = subprocess.check_output([sys.executable, str(meter_script)], env=env, text=True)
        self.assertIn("dt_turn=", out2)
        # After --mark-assistant, next prompt emits dt_reply=.
        subprocess.check_call([sys.executable, str(meter_script), "--mark-assistant"], env=env)
        out3 = subprocess.check_output([sys.executable, str(meter_script)], env=env, text=True)
        self.assertIn("dt_reply=", out3)

    def test_r3_edge_cases_fsrs7_reversals_retract_find_and_topic_update(self) -> None:
        # 1. FSRS-7 initial Again interval matches upstream ~3.31s (not clamped to 86.4s).
        t0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
        s, sf, d, _, _, due = study.fsrs7_step(None, None, None, None, t0, grade=1, retention=0.90)
        ivl_secs = (due - t0).total_seconds()
        self.assertLess(ivl_secs, 10.0)
        self.assertGreater(ivl_secs, 1.0)

        # 2. Auto-dedup allows reversals within 60s (0.80 -> 0.95 -> 0.80).
        self.assertEqual(self.run_cli("pref", "--retention", "0.80")[0], 0)
        self.assertEqual(self.run_cli("pref", "--retention", "0.95")[0], 0)
        rc, pref_back = self.run_cli("pref", "--retention", "0.80")
        self.assertEqual(rc, 0)
        self.assertAlmostEqual(pref_back["desired_retention"], 0.80, places=2)

        # 3. Updating --topic on existing concept succeeds, and cross-concept --eid is rejected.
        rc, ca = self.run_cli("learn", "--legacy-create", "--topic", "ML", "--title", "Attention", "--eid", "c_a")
        self.assertEqual(rc, 0)
        rc, cb = self.run_cli("learn", "--legacy-create", "--topic", "CogSci", "--title", "Attention", "--eid", "c_b")
        self.assertEqual(rc, 0)
        cid_a, cid_b = ca["concept"]["id"], cb["concept"]["id"]

        # Multi-topic `find "Attention"` falls through to search instead of exit 3.
        rc, found_multi = self.run_cli("find", "Attention")
        self.assertEqual(rc, 0)
        self.assertFalse(found_multi["exact"])
        self.assertEqual(found_multi["count"], 2)

        # Updating topic on cid_a works.
        rc, upd = self.run_cli("learn", "--id", cid_a, "--topic", "Deep Learning", "--eid", "u1")
        self.assertEqual(rc, 0)
        self.assertEqual(upd["concept"]["topic"], "Deep Learning")

        # Reusing u1 on cid_b fails with EID_CONFLICT.
        rc, bad = self.run_cli("learn", "--id", cid_b, "--topic", "Deep Learning", "--eid", "u1")
        self.assertEqual(rc, 3)
        self.assertEqual(bad["error"]["code"], "EID_CONFLICT")

        # 4. Retracting creation event when dependent update exists is rejected with RETRACT_CONFLICT.
        rc, bad_rt = self.run_cli("retract", "--event-id", "c_a", "--reason", "try orphan", "--yes")
        self.assertEqual(rc, 3)
        self.assertEqual(bad_rt["error"]["code"], "RETRACT_CONFLICT")

        # 5. A complete JSON record survives a missing final newline.
        self.store.write_bytes(b'{"eid":"ghost","ts":"2026-12-13T10:00:00Z","op":"concept.learn","cid":"c_g","topic":"T","title":"Ghost"}')
        rc, fresh = self.run_cli("learn", "--legacy-create", "--topic", "T", "--title", "Real")
        self.assertEqual(rc, 0)
        rc, st = self.run_cli("status")
        self.assertEqual(rc, 0)
        titles = [c["title"] for c in st["untested"]]
        self.assertIn("Real", titles)
        self.assertIn("Ghost", titles)

    def test_r4_sqlite_protection_retract_rename_stacking_and_archive_replace(self) -> None:
        # 1. Refusing SQLite samefile and SQLite header protection.
        db_path = Path(self.tmp.name) / "protect.db"
        conn = sqlite3.connect(str(db_path))
        conn.execute("CREATE TABLE concepts (id TEXT, topic TEXT, name TEXT, suspended INT, created_at TEXT)")
        conn.execute("CREATE TABLE events (id TEXT, concept_id TEXT, event_type TEXT, created_at TEXT, summary TEXT, evidence TEXT, next_step TEXT, payload_json TEXT)")
        conn.execute("CREATE TABLE preferences (id TEXT, topic_norm TEXT, value TEXT, created_at TEXT)")
        conn.execute("CREATE TABLE misconceptions (id TEXT, concept_id TEXT, text TEXT, active INT, created_at TEXT)")
        conn.commit()
        conn.close()
        orig_size = db_path.stat().st_size

        buf = StringIO()
        with contextlib.redirect_stdout(buf):
            rc = study.main(["--store", str(db_path), "--json", "import", "--from", str(db_path)])
        self.assertEqual(rc, 2)
        self.assertEqual(db_path.stat().st_size, orig_size)

        buf = StringIO()
        with contextlib.redirect_stdout(buf):
            rc = study.main(["--store", str(db_path), "--json", "learn", "--legacy-create", "--topic", "T", "--title", "X"])
        self.assertEqual(rc, 4)
        self.assertEqual(db_path.stat().st_size, orig_size)

        # 2. Create -> review -> rename -> retract creation must fail with RETRACT_CONFLICT.
        rc, c1 = self.run_cli("learn", "--legacy-create", "--topic", "ML", "--title", "LayerNorm", "--eid", "ln_create")
        self.assertEqual(rc, 0)
        cid = c1["concept"]["id"]
        rc, rev = self.run_cli("review", "--id", cid, "--grade", "good", "--depth", "recall", "--evidence", "ok", "--eid", "ln_rev")
        self.assertEqual(rc, 0)
        rc, _ = self.run_cli("learn", "--id", cid, "--title", "RMSNorm")
        self.assertEqual(rc, 0)
        rc, bad_rt = self.run_cli("retract", "--event-id", "ln_create", "--reason", "oops", "--yes")
        self.assertEqual(rc, 3)
        self.assertEqual(bad_rt["error"]["code"], "RETRACT_CONFLICT")

        # 3. Stacking a second retraction on an already-retracted event fails with RETRACT_CONFLICT.
        rc, rt1 = self.run_cli("retract", "--event-id", "ln_rev", "--reason", "first", "--yes", "--eid", "rt_1")
        self.assertEqual(rc, 0)
        rc, rt2 = self.run_cli("retract", "--event-id", "ln_rev", "--reason", "second", "--yes", "--eid", "rt_2")
        self.assertEqual(rc, 3)
        self.assertEqual(rt2["error"]["code"], "RETRACT_CONFLICT")

        # 4. Archive-and-replace allows updating the active replacement by slug without AMBIGUOUS_CONCEPT.
        rc, old = self.run_cli("learn", "--legacy-create", "--topic", "Systems", "--title", "WAL")
        self.assertEqual(rc, 0)
        slug = old["concept"]["slug"]
        self.assertEqual(self.run_cli("learn", "--id", old["concept"]["id"], "--archive")[0], 0)
        rc, new = self.run_cli("learn", "--legacy-create", "--topic", "Systems", "--title", "WAL")
        self.assertEqual(rc, 0)
        rc, upd = self.run_cli("learn", "--id", slug, "--summary", "Write-ahead logging")
        self.assertEqual(rc, 0)
        self.assertEqual(upd["concept"]["id"], new["concept"]["id"])

    def test_r5_import_slug_disambiguation_nested_undo_and_due_review_dedup(self) -> None:
        # 1. Imported concepts with colliding generated slugs (A/B vs A-B) are disambiguated.
        db_path = Path(self.tmp.name) / "collide.db"
        conn = sqlite3.connect(str(db_path))
        conn.execute("CREATE TABLE concepts (id TEXT, topic TEXT, name TEXT, suspended INT, created_at TEXT)")
        conn.execute("CREATE TABLE events (id TEXT, concept_id TEXT, event_type TEXT, created_at TEXT, summary TEXT, evidence TEXT, next_step TEXT, payload_json TEXT)")
        conn.execute("CREATE TABLE preferences (id TEXT, topic_norm TEXT, value TEXT, created_at TEXT)")
        conn.execute("CREATE TABLE misconceptions (id TEXT, concept_id TEXT, text TEXT, active INT, created_at TEXT)")
        conn.execute("INSERT INTO concepts VALUES ('id111111', 'Math', 'A/B', 0, '2026-12-01T10:00:00Z')")
        conn.execute("INSERT INTO concepts VALUES ('id111122', 'Math', 'A-B', 0, '2026-12-01T10:00:01Z')")
        conn.execute("INSERT INTO concepts VALUES ('id111133', 'Math', 'A B', 0, '2026-12-01T10:00:02Z')")
        conn.commit()
        conn.close()
        # Pre-seed an existing store with Math/A/B before importing!
        self.assertEqual(self.run_cli("learn", "--legacy-create", "--topic", "Math", "--title", "A/B")[0], 0)
        rc, _ = self.run_cli("import", "--from", str(db_path))
        self.assertEqual(rc, 0)
        rc, st = self.run_cli("status", "--due-limit", "10")
        slugs = [c["slug"] for c in st["untested"]]
        self.assertEqual(len(set(slugs)), 4)

        # 2. Nested undo that would leave duplicate active retractions targeting the same event is rejected.
        rc, c = self.run_cli("learn", "--legacy-create", "--topic", "ML", "--title", "NestedUndo")
        cid = c["concept"]["id"]
        rc, rev = self.run_cli("review", "--id", cid, "--grade", "good", "--depth", "recall", "--evidence", "ok", "--eid", "rv0")
        rc, r1 = self.run_cli("retract", "--event-id", "rv0", "--reason", "r1", "--yes", "--eid", "r1")
        rc, r2 = self.run_cli("retract", "--event-id", "r1", "--reason", "r2", "--yes", "--eid", "r2")
        rc, r3 = self.run_cli("retract", "--event-id", "rv0", "--reason", "r3", "--yes", "--eid", "r3")
        self.assertEqual((r1["ok"], r2["ok"], r3["ok"]), (True, True, True))
        rc, r4 = self.run_cli("retract", "--event-id", "r2", "--reason", "r4", "--yes", "--eid", "r4")
        self.assertEqual(rc, 3)
        self.assertEqual(r4["error"]["code"], "RETRACT_CONFLICT")

        # 3. Newly due review (e.g. 30s after initial ~3.3s 'again') is NOT swallowed by 60s auto-dedup.
        t0 = datetime.now(timezone.utc) - timedelta(seconds=30)
        self.store.write_text(
            "\n".join([
                json.dumps({"eid": "c_due", "ts": study.fmt_ts(t0 - timedelta(seconds=5)), "op": "concept.learn", "cid": "c_d1", "topic": "ML", "title": "AgainDue"}),
                json.dumps({"eid": "rev_a1", "ts": study.fmt_ts(t0), "op": "concept.review", "cid": "c_d1", "grade": "again", "depth": "recall", "hints": 0, "told": False, "evidence": "forgot"}),
            ]) + "\n",
            encoding="utf-8",
        )
        rc, rev2 = self.run_cli("review", "--id", "c_d1", "--grade", "again", "--depth", "recall", "--evidence", "forgot")
        self.assertEqual(rc, 0)
        self.assertFalse(rev2["deduplicated"])
        self.assertEqual(rev2["concept"]["review_count"], 2)

    def test_readonly_sqlite_import_on_scratch_copy(self) -> None:
        live_db = Path.home() / ".codex" / "study-mode" / "study.db"
        if not live_db.exists():
            self.skipTest("No live study.db on this machine")
        scratch_db = Path(self.tmp.name) / "study.db"
        src_conn = sqlite3.connect(f"file:{live_db}?mode=ro", uri=True)
        dst_conn = sqlite3.connect(str(scratch_db))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

        rc, imp = self.run_cli("import", "--from", str(scratch_db))
        self.assertEqual(rc, 0)
        self.assertGreater(imp["imported_events"], 0)
        # Second import is a strict no-op.
        rc, imp2 = self.run_cli("import", "--from", str(scratch_db))
        self.assertEqual(rc, 0)
        self.assertEqual(imp2["imported_events"], 0)

        rc, st = self.run_cli("status")
        self.assertEqual(rc, 0)
        titles = [c["title"].lower() for c in st["due"] + st["untested"]]
        self.assertNotIn("study preference", titles)

    def test_bands_and_post_lapse_mastery_resurrection_blocked(self) -> None:
        t0 = datetime(2026, 10, 1, 10, 0, tzinfo=timezone.utc)
        events = [
            {"eid": "e0", "ts": study.fmt_ts(t0), "op": "concept.learn", "cid": "c1", "topic": "ML", "title": "RoPE"},
        ]
        self.assertEqual(study.fold_events(events).concepts["c1"].band, "untested")

        # One unassisted application pass -> working (needs >=2 passes for solid).
        events.append({"eid": "e1", "ts": study.fmt_ts(t0 + timedelta(minutes=5)), "op": "concept.review", "cid": "c1", "grade": "good", "depth": "application", "hints": 0, "told": False, "prompt": "Rotate this query."})
        self.assertEqual(study.fold_events(events).concepts["c1"].band, "working")

        # Second unassisted pass (same day, explanation) -> solid (not yet mastered, <24h).
        events.append({"eid": "e2", "ts": study.fmt_ts(t0 + timedelta(minutes=20)), "op": "concept.review", "cid": "c1", "grade": "good", "depth": "explanation", "hints": 0, "told": False, "prompt": "Why use rotations?"})
        st_solid = study.fold_events(events).concepts["c1"]
        self.assertEqual(st_solid.band, "solid")
        self.assertEqual(st_solid.stage, "practiced")

        # Build high stability across spaced days -> mastered (high enough that post-lapse S stays >= 7d).
        for idx, days in enumerate((2, 10, 35, 90), start=3):
            events.append({"eid": f"e{idx}", "ts": study.fmt_ts(t0 + timedelta(days=days)), "op": "concept.review", "cid": "c1", "grade": "easy", "depth": "transfer", "hints": 0, "told": False, "prompt": f"Predict the score at offset {days}."})
        c_mast = study.fold_events(events).concepts["c1"]
        self.assertEqual(c_mast.stage, "mastered")
        self.assertEqual(c_mast.band, "mastered")
        self.assertGreater(c_mast.stability_days or 0.0, 70.0)

        # Lapse on high-stability concept: even when post-lapse stability stays >=7d, stage drops to practiced & band to fragile.
        events.append({"eid": "e_lapse", "ts": study.fmt_ts(t0 + timedelta(days=150)), "op": "concept.review", "cid": "c1", "grade": "again", "depth": "transfer", "hints": 0, "told": False})
        c_lapsed = study.fold_events(events).concepts["c1"]
        self.assertGreaterEqual(c_lapsed.stability_days or 0.0, 7.0)
        self.assertEqual(c_lapsed.stage, "practiced")
        self.assertEqual(c_lapsed.band, "fragile")

        # One hinted recognition pass (capped to hard=2) must NOT resurrect mastered!
        events.append({"eid": "e_hint", "ts": study.fmt_ts(t0 + timedelta(days=151)), "op": "concept.review", "cid": "c1", "grade": "good", "depth": "recognition", "hints": 1, "told": False})
        c_hint = study.fold_events(events).concepts["c1"]
        self.assertGreaterEqual(c_hint.stability_days or 0.0, 7.0)
        self.assertEqual(c_hint.stage, "practiced")
        self.assertEqual(c_hint.band, "working")

        # Same-session unassisted high-depth retest (5 min after lapse/hint) must NOT jump straight to mastered!
        events.append({"eid": "e_recov1", "ts": study.fmt_ts(t0 + timedelta(days=151, minutes=5)), "op": "concept.review", "cid": "c1", "grade": "good", "depth": "application", "hints": 0, "told": False, "prompt": "Rotate this query."})
        c_recov1 = study.fold_events(events).concepts["c1"]
        self.assertEqual(c_recov1.stage, "practiced")
        self.assertEqual(c_recov1.band, "working")
        self.assertEqual(c_recov1.post_lapse_high_depth_passes, 1)

        # Second unassisted high-depth pass >= 24h after first post-lapse pass restores mastered.
        events.append({"eid": "e_recov2", "ts": study.fmt_ts(t0 + timedelta(days=152, hours=2)), "op": "concept.review", "cid": "c1", "grade": "good", "depth": "transfer", "hints": 0, "told": False, "prompt": "Predict the score at offset 3."})
        c_recov2 = study.fold_events(events).concepts["c1"]
        self.assertEqual(c_recov2.stage, "mastered")
        self.assertEqual(c_recov2.band, "mastered")
        self.assertEqual(c_recov2.post_lapse_high_depth_passes, 2)

    def test_topic_lifecycle_focus_pause_archive_retract_and_dedup(self) -> None:
        # Seed due concepts across three topics: HTML (old low-R due), ML (newer due), Rust (focus candidate).
        old_ts = datetime.now(timezone.utc) - timedelta(days=40)
        mid_ts = datetime.now(timezone.utc) - timedelta(days=5)
        self.store.write_text(
            "\n".join([
                json.dumps({"eid": "l_html", "ts": study.fmt_ts(old_ts - timedelta(minutes=1)), "op": "concept.learn", "cid": "c_html", "topic": "HTML", "title": "Aria"}),
                json.dumps({"eid": "r_html", "ts": study.fmt_ts(old_ts), "op": "concept.review", "cid": "c_html", "grade": "good", "depth": "recall", "hints": 0, "told": False, "evidence": "ok"}),
                json.dumps({"eid": "l_ml", "ts": study.fmt_ts(mid_ts - timedelta(minutes=1)), "op": "concept.learn", "cid": "c_ml", "topic": "ML", "title": "FlashAttention"}),
                json.dumps({"eid": "r_ml", "ts": study.fmt_ts(mid_ts), "op": "concept.review", "cid": "c_ml", "grade": "good", "depth": "recall", "hints": 0, "told": False, "evidence": "ok"}),
                json.dumps({"eid": "l_rust", "ts": study.fmt_ts(mid_ts - timedelta(minutes=2)), "op": "concept.learn", "cid": "c_rust", "topic": "Rust", "title": "Lifetimes"}),
                json.dumps({"eid": "r_rust", "ts": study.fmt_ts(mid_ts), "op": "concept.review", "cid": "c_rust", "grade": "good", "depth": "recall", "hints": 0, "told": False, "evidence": "ok"}),
            ]) + "\n",
            encoding="utf-8",
        )

        # Without focus, lowest-R (HTML) surfaces first.
        rc, st0 = self.run_cli("status")
        self.assertEqual(rc, 0)
        self.assertEqual(st0["due"][0]["id"], "c_html")

        # Focus Rust with a goal -> Rust jumps ahead of lower-R HTML!
        rc, tf = self.run_cli("topic", "Rust", "--focus", "--goal", "Borrow checker mastery")
        self.assertEqual(rc, 0)
        rc, st1 = self.run_cli("status")
        self.assertEqual(st1["due"][0]["id"], "c_rust")
        self.assertEqual(st1["due"][0]["topic_state"], "focus")

        # Exclusive focus switch ML -> Rust -> ML within 60s must NOT be swallowed by auto-dedup.
        rc, f_ml = self.run_cli("topic", "ML", "--focus", "--exclusive")
        self.assertEqual(rc, 0)
        self.assertIn("Rust", f_ml.get("demoted_focus", []))
        rc, _ = self.run_cli("topic", "Rust", "--focus", "--exclusive")
        self.assertEqual(rc, 0)
        rc, f_ml2 = self.run_cli("topic", "ML", "--focus", "--exclusive")
        self.assertEqual(rc, 0)
        self.assertFalse(f_ml2.get("deduplicated"))
        rc, st_ex = self.run_cli("status")
        self.assertEqual(st_ex["due"][0]["id"], "c_ml")

        # Retracting exclusive focus restores Rust as focus.
        rc, _ = self.run_cli("retract", "--event-id", f_ml2["eid"], "--reason", "undo switch", "--yes")
        self.assertEqual(rc, 0)
        rc, st_undo = self.run_cli("status")
        self.assertEqual(st_undo["due"][0]["id"], "c_rust")

        # Bulk pause HTML and ML in one event; both disappear from global due, while due_counts tracks paused due.
        rc, tp = self.run_cli("topic", "HTML", "ML", "--pause")
        self.assertEqual(rc, 0)
        rc, st_p = self.run_cli("status")
        self.assertEqual([c["id"] for c in st_p["due"]], ["c_rust"])
        self.assertEqual(st_p["due_counts"]["paused"], 2)

        # No-op pause returns noop=True without writing a new event.
        rc, tp_noop = self.run_cli("topic", "HTML", "--pause")
        self.assertEqual(rc, 0)
        self.assertTrue(tp_noop.get("noop"))

        # Exact match typo protection: pausing 'M' fails with TOPIC_NOT_FOUND instead of hitting 'ML'.
        rc, tp_err = self.run_cli("topic", "M", "--pause")
        self.assertEqual(rc, 3)
        self.assertEqual(tp_err["error"]["code"], "TOPIC_NOT_FOUND")

        # Creating a new concept in paused topic fails closed with TOPIC_PAUSED; --activate-topic activates and creates.
        rc, bad_learn = self.run_cli("learn", "--legacy-create", "--topic", "HTML", "--title", "Roles")
        self.assertEqual(rc, 3)
        self.assertEqual(bad_learn["error"]["code"], "TOPIC_PAUSED")

        # Reviewing an existing concept in a paused topic succeeds WITHOUT auto-resuming and emits notice.
        rc, rev_p = self.run_cli("review", "--id", "c_html", "--grade", "good", "--depth", "recall", "--evidence", "recalled")
        self.assertEqual(rc, 0)
        self.assertEqual(rev_p["concept"]["topic_state"], "paused")
        self.assertIn("paused", rev_p.get("notice", "").lower())

        # Archiving ML blocks reviews until reactivated; reactivating reports resumed_due_backlog.
        rc, _ = self.run_cli("topic", "ML", "--archive")
        self.assertEqual(rc, 0)
        rc, rev_arch = self.run_cli("review", "--id", "c_ml", "--grade", "good", "--depth", "recall", "--evidence", "x")
        self.assertEqual(rc, 3)
        self.assertEqual(rev_arch["error"]["code"], "TOPIC_ARCHIVED")
        rc, res_ml = self.run_cli("topic", "ML", "--resume")
        self.assertEqual(rc, 0)
        self.assertEqual(res_ml["resumed_due_backlog"]["ML"], 1)

        # --activate-topic on learn reactivates paused HTML atomically, preserves casing, and retracts cleanly!
        rc, ok_learn = self.run_cli("learn", "--legacy-create", "--topic", "html", "--title", "Roles", "--activate-topic", "--eid", "act_html_1")
        self.assertEqual(rc, 0)
        self.assertEqual(ok_learn["concept"]["topic_state"], "active")
        # Retracting that single learn event restores HTML back to paused!
        rc, _ = self.run_cli("retract", "--event-id", "act_html_1", "--reason", "undo atomic activate", "--yes")
        self.assertEqual(rc, 0)
        rc, st_after_rt = self.run_cli("status", "--topic", "HTML")
        self.assertEqual(st_after_rt["matched_topics"][0]["state"], "paused")
        self.assertEqual(st_after_rt["matched_topics"][0]["topic"], "HTML")

    def test_r2_fixes_archived_learn_id_resolve_human_and_empty_topic_status(self) -> None:
        # 1. Archived topic blocks in-place learn --id updates, honors --activate-topic, and does not collide in resolve/find.
        rc, c_old = self.run_cli("learn", "--legacy-create", "--topic", "OldML", "--title", "Attention")
        self.assertEqual(rc, 0)
        cid_old = c_old["concept"]["id"]
        rc, c_uniq = self.run_cli("learn", "--legacy-create", "--topic", "OldML", "--title", "UniqueLegacy")
        self.assertEqual(rc, 0)
        rc, c_new = self.run_cli("learn", "--legacy-create", "--topic", "Transformers", "--title", "Attention")
        self.assertEqual(rc, 0)
        self.assertEqual(self.run_cli("topic", "OldML", "--archive")[0], 0)

        # In-place update on archived topic fails closed with TOPIC_ARCHIVED.
        rc, err_upd = self.run_cli("learn", "--id", cid_old, "--summary", "edited")
        self.assertEqual(rc, 3)
        self.assertEqual(err_upd["error"]["code"], "TOPIC_ARCHIVED")

        # Archiving the concept itself is exempt even inside an archived topic; unarchiving without --activate-topic fails closed.
        self.assertEqual(self.run_cli("learn", "--id", cid_old, "--archive")[0], 0)
        rc, err_unarch = self.run_cli("learn", "--id", cid_old, "--unarchive")
        self.assertEqual(rc, 3)
        self.assertEqual(err_unarch["error"]["code"], "TOPIC_ARCHIVED")

        # Passing --activate-topic on learn --id --unarchive activates OldML atomically.
        rc, ok_unarch = self.run_cli("learn", "--id", cid_old, "--unarchive", "--activate-topic", "--eid", "unarch_act")
        self.assertEqual(rc, 0)
        self.assertEqual(ok_unarch["concept"]["topic_state"], "active")
        self.assertEqual(self.run_cli("topic", "OldML", "--archive")[0], 0)

        # Active review/find by title "Attention" resolves cleanly to Transformers without AMBIGUOUS_CONCEPT!
        rc, f_att = self.run_cli("find", "Attention")
        self.assertEqual(rc, 0)
        self.assertTrue(f_att["exact"])
        self.assertEqual(f_att["concept"]["id"], c_new["concept"]["id"])

        # Archived-topic-only concept does NOT leak into find without --include-archived.
        rc, f_uniq = self.run_cli("find", "UniqueLegacy")
        self.assertEqual(rc, 0)
        self.assertFalse(f_uniq["exact"])
        self.assertEqual(f_uniq["count"], 0)

        # 2. Empty exact topic 'Rust' does NOT leak concepts from 'Rust Async' in status --topic.
        self.assertEqual(self.run_cli("topic", "Rust", "--focus")[0], 0)
        self.assertEqual(self.run_cli("learn", "--legacy-create", "--topic", "Rust Async", "--title", "Pin")[0], 0)
        rc, st_rust = self.run_cli("status", "--topic", "Rust")
        self.assertEqual(rc, 0)
        self.assertEqual([t["topic"] for t in st_rust["matched_topics"]], ["Rust"])
        self.assertEqual(st_rust["topic_concepts"], [])

        # 3. --human mode handles TOPIC_NOT_FOUND candidates AND status --topic without crashing or hiding archived topics!
        buf_err = StringIO()
        with contextlib.redirect_stdout(buf_err):
            rc = study.main(["--store", str(self.store), "--human", "topic", "Old", "--pause"])
        self.assertEqual(rc, 3)
        self.assertIn("OldML", buf_err.getvalue())

        buf_st = StringIO()
        with contextlib.redirect_stdout(buf_st):
            rc = study.main(["--store", str(self.store), "--human", "status", "--topic", "OldML"])
        self.assertEqual(rc, 0)
        self.assertIn("[MATCHED ARCHIVED] OldML", buf_st.getvalue())

        # 4. Out-of-order topic --eid retry returns deduplicated=True with empty changed=[].
        rc, _ = self.run_cli("topic", "Rust", "--pause", "--eid", "tp_a")
        self.assertEqual(rc, 0)
        rc, _ = self.run_cli("topic", "Rust", "--activate", "--eid", "tp_b")
        self.assertEqual(rc, 0)
        rc, retry_a = self.run_cli("topic", "Rust", "--pause", "--eid", "tp_a")
        self.assertEqual(rc, 0)
        self.assertTrue(retry_a["deduplicated"])
        self.assertEqual(retry_a["changed"], [])

        # 5. Symmetric dedup barrier: learn --activate-topic -> topic --archive -> same learn --activate-topic within 60s re-activates cleanly!
        rc, act1 = self.run_cli("learn", "--id", cid_old, "--summary", "s1", "--activate-topic")
        self.assertEqual(rc, 0)
        self.assertFalse(act1["deduplicated"])
        self.assertEqual(act1["concept"]["topic_state"], "active")
        self.assertEqual(self.run_cli("topic", "OldML", "--archive")[0], 0)
        rc, act2 = self.run_cli("learn", "--id", cid_old, "--summary", "s1", "--activate-topic")
        self.assertEqual(rc, 0)
        self.assertFalse(act2["deduplicated"])
        self.assertEqual(act2["concept"]["topic_state"], "active")
        rc, rev_ok = self.run_cli("review", "--id", cid_old, "--grade", "good", "--depth", "recall", "--evidence", "works")
        self.assertEqual(rc, 0)

        # 6. pref --remove combined with --retention fails closed with INVALID_ARG instead of silently dropping --remove.
        rc, bad_pref = self.run_cli("pref", "--remove", "foo", "--retention", "0.85")
        self.assertEqual(rc, 2)
        self.assertEqual(bad_pref["error"]["code"], "INVALID_ARG")

    def test_exact_topic_filter_and_custom_store_no_auto_import(self) -> None:
        self.assertEqual(self.run_cli("learn", "--legacy-create", "--topic", "C", "--title", "Pointers")[0], 0)
        self.assertEqual(self.run_cli("learn", "--legacy-create", "--topic", "C++", "--title", "Templates")[0], 0)
        self.assertEqual(self.run_cli("learn", "--legacy-create", "--topic", "CogSci", "--title", "Chunking")[0], 0)

        rc, st_c = self.run_cli("status", "--topic", "C")
        self.assertEqual(rc, 0)
        self.assertEqual([c["topic"] for c in st_c["topic_concepts"]], ["C"])

        # Similar slug warning on fragmented topic name ('C-Plus-Plus' vs 'C++').
        rc, frag = self.run_cli("learn", "--legacy-create", "--topic", "c-plus-plus", "--title", "RAII")
        self.assertEqual(rc, 0)
        self.assertIn("Similar existing topic", frag.get("notice", ""))

        # Custom --store must NOT auto-import a sibling study.db on read-only status.
        custom_dir = Path(self.tmp.name) / "custom"
        custom_dir.mkdir()
        fake_db = custom_dir / "study.db"
        conn = sqlite3.connect(str(fake_db))
        conn.execute("CREATE TABLE concepts (id TEXT, topic TEXT, name TEXT, suspended INT, created_at TEXT)")
        conn.execute("CREATE TABLE events (id TEXT, concept_id TEXT, event_type TEXT, created_at TEXT, summary TEXT, evidence TEXT, next_step TEXT, payload_json TEXT)")
        conn.execute("CREATE TABLE preferences (id TEXT, topic_norm TEXT, value TEXT, created_at TEXT)")
        conn.execute("CREATE TABLE misconceptions (id TEXT, concept_id TEXT, text TEXT, active INT, created_at TEXT)")
        conn.execute("INSERT INTO concepts VALUES ('x1', 'Legacy', 'Old', 0, '2026-12-01T10:00:00Z')")
        conn.commit()
        conn.close()
        custom_store = custom_dir / "events.jsonl"
        buf = StringIO()
        with contextlib.redirect_stdout(buf):
            rc = study.main(["--store", str(custom_store), "--json", "status"])
        self.assertEqual(rc, 0)
        self.assertFalse(custom_store.exists())

    def test_doc_code_alignment_and_zero_em_dashes(self) -> None:
        skill_root = Path(__file__).resolve().parent.parent
        skill_md = (skill_root / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("](references/recall.md)", skill_md)
        recall_md = (skill_root / "references/recall.md").read_text(encoding="utf-8")
        self.assertNotIn("\u2014", recall_md)
        openai_yaml = (skill_root / "agents" / "openai.yaml").read_text(encoding="utf-8")

        self.assertNotIn("\u2014", skill_md)
        self.assertNotIn("\u2014", openai_yaml)

        # Codex openai.yaml constraint: 25 <= len(short_description) <= 64.
        m = study.re.search(r'short_description:\s*"([^"]+)"', openai_yaml)
        self.assertIsNotNone(m)
        self.assertGreaterEqual(len(m.group(1)), 25)
        self.assertLessEqual(len(m.group(1)), 64)

        parser = study.build_parser()
        subparsers_action = next(a for a in parser._actions if isinstance(a, study.argparse._SubParsersAction))
        valid_cmds = set(subparsers_action.choices.keys())
        for expected_cmd in ("status", "find", "learn", "enroll", "ask", "review", "topic", "pref", "retract", "import"):
            self.assertIn(expected_cmd, valid_cmds)
            self.assertIn(f"`{expected_cmd}", recall_md)

        # Parse the examples as printed, replacing symbolic enum and number values only.
        examples = study.re.findall(r"`((?:status|find|learn|enroll|ask|review|topic|pref|retract|import)(?: [^`]+)?)`", recall_md)
        values = {"G": "good", "D": "application", "N": "1"}
        for example in examples:
            with self.subTest(example=example):
                parser.parse_args([values.get(token, token) for token in study.shlex.split(example)])

        for band in study.BANDS:
            self.assertIn(f"`{band}`", recall_md)

        # Human formatter emits zero em dashes.
        self.assertEqual(self.run_cli("learn", "--legacy-create", "--topic", "ML", "--title", "Softmax")[0], 0)
        buf = StringIO()
        with contextlib.redirect_stdout(buf):
            rc = study.main(["--store", str(self.store), "--human", "status"])
        self.assertEqual(rc, 0)
        self.assertNotIn("\u2014", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
