"""Exercise first recall separately from lesson achievement."""
import contextlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import study


class Enrollment(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "events.jsonl"
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        clock = patch.object(study, "utc_now", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.args = ["enroll", "--topic", "Backprop", "--title", "Shared weights",
                     "--level", "5", "--eid", "example",
                     "--understanding", "Both paths use the same weight, so both count.",
                     "--recall", "When do contributions cancel?",
                     "--summary", "Sum both paths' contributions."]

    def cli(self, *args, code=0):
        out = StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = study.main(["--json", "--store", str(self.path), *args])
        self.assertEqual(rc, code, out.getvalue())
        return json.loads(out.getvalue())

    def test_gate(self):
        self.cli("learn", "--topic", "T", "--title", "X", code=2)
        self.cli(*self.args, code=2)
        for flag in ("--understanding", "--recall", "--eid"):
            self.cli(*self.args, "--confirmed", flag, " ", code=2)
        invalid = self.cli(*self.args, "--level", "0", "--confirmed", code=2)
        self.assertEqual(invalid["error"]["code"], "INVALID_ARG")
        self.assertIn("enroll --help", invalid["error"]["hint"])
        self.cli(*self.args, "--conf", code=2)
        self.assertFalse(self.path.exists())

    def test_compact_context_and_bounds(self):
        for cmd in (["status", "--due-limit", "-1"], ["status", "--topic-limit", "-1"],
                    ["find", "--history", "-2"], ["find", "--limit", "-1"],
                    ["status", "--brief", "--topic", "Back"]):
            self.assertEqual(self.cli(*cmd, code=2)["error"]["code"], "INVALID_ARG")
        cid = self.cli(*self.args, "--confirmed")["concept"]["id"]
        self.assertEqual(self.cli("find", cid, "--history", "0")["concept"]["history"], [])
        self.now += timedelta(days=2)
        cmd = ["status", "--brief", "--only-topic"]
        self.assertEqual(self.cli("status", "--brief")["scope"], "all_topics")
        self.assertEqual(self.cli(*cmd, "Backprop")["scope"], "only_topic")
        self.assertIsNone(self.cli(*cmd, "Back")["state"])
        self.assertEqual(self.cli(*cmd, "Backprop")["next"]["recall"], self.args[12])
        self.cli("ask", "--id", cid, "--prompt", "Give an example", "--eid", "q", "--hints", "1")
        reading = self.cli(*cmd, "Backprop")
        self.assertEqual(reading["pending"][0]["ask_id"], "q")
        self.assertEqual(reading["pending"][0]["hints"], 1)
        counts = self.cli(*cmd, "Backprop", "--due-limit", "0")
        self.assertEqual((counts["pending_total"], counts["pending"], counts["next"]), (1, [], None))
        self.cli("review", "--id", cid, "--ask-id", "q", "--grade", "again", "--depth", "recall",
                 "--evidence", "missed", "--misconception", "forgot one path")
        self.now += timedelta(days=2)
        gap = self.cli(*cmd, "Backprop")
        self.assertEqual(gap["review_gaps"][0]["misconceptions"], ["forgot one path"])
        self.assertEqual(gap["next"]["recent_prompts"], ["Give an example"])
        self.cli("topic", "--pause", "Backprop")
        paused = self.cli(*cmd, "Backprop")
        self.assertEqual((paused["state"], paused["next"], paused["review_gaps"]), ("paused", None, []))
        self.assertEqual(paused["due_counts"]["paused"], 1)

    def test_open_questions_stay_due_but_are_not_fresh_targets(self):
        for title in ("Addition", "Division", "Remainders"):
            self.cli(*self.args, "--topic", "Math", "--title", title,
                     "--recall", f"Use {title}", "--confirmed", "--eid", title)
        self.now += timedelta(days=2)
        cards = self.cli("status")["due"]
        self.assertEqual(len(cards), 3)
        for n, card in enumerate(cards, 1):
            self.cli("ask", "--id", card["id"], "--prompt", f"Example {n}", "--eid", f"q{n}")
            self.now += timedelta(minutes=1)
            queue = self.cli("status", "--brief", "--only-topic", "Math", "--due-limit", "1")
            self.assertEqual((queue["due_total"], queue["pending_total"]), (3, n))
            self.assertEqual([q["ask_id"] for q in queue["pending"]], [f"q{n}"])
            if n < len(cards):
                self.assertEqual(queue["next"]["id"], cards[n]["id"])
            else:
                self.assertIsNone(queue["next"])

    def test_complete_unterminated_note_survives_retry_and_append(self):
        self.cli(*self.args, "--confirmed")
        self.path.write_bytes(self.path.read_bytes().rstrip(b"\n"))
        self.assertTrue(self.cli(*self.args, "--confirmed")["deduplicated"])
        self.cli(*self.args, "--confirmed", "--title", "Opposing paths", "--eid", "second")
        self.assertEqual(self.cli("status")["total_concepts"], 2)
        self.assertEqual([json.loads(row)["eid"] for row in self.path.read_bytes().splitlines()],
                         ["example", "second"])

    def test_damage_blocks_new_enrollments(self):
        for damaged in [b"invalid record\n", b'{"eid":"x"}\n', b"not my data"]:
            self.path.write_bytes(damaged)
            self.cli(*self.args, "--confirmed", code=4)
            self.assertEqual(self.path.read_bytes(), damaged)

    def test_invalid_review_cannot_invent_credit(self):
        cid = self.cli(*self.args, "--confirmed")["concept"]["id"]
        note = self.path.read_bytes()
        for invalid in [{}, {"grade": "unknown"}, {"grade": "easy", "hints": -1},
                        {"grade": "good", "cid": "missing"}, {"grade": "good", "told": "false"}]:
            event = {"op": "concept.review", "eid": "bad", "ts": study.fmt_ts(self.now),
                     "cid": cid, **invalid}
            self.path.write_bytes(note + json.dumps(event).encode() + b"\n")
            self.assertEqual(self.cli("status", code=4)["error"]["code"], "STORAGE_ERROR")

    def test_first_check_and_replay(self):
        args = [*self.args, "--confirmed"]
        concept = self.cli(*args)["concept"]
        self.assertTrue(self.cli(*args)["deduplicated"])
        self.assertEqual(len(self.path.read_text().splitlines()), 1)
        self.assertEqual(concept["review_count"], 0)
        self.assertIsNone(concept["stability_days"])
        cid = concept["id"]
        detail = self.cli("find", cid)["concept"]
        self.assertEqual(detail["learner_note"]["understanding"], self.args[10])
        self.assertEqual(detail["learner_note"]["recall"], self.args[12])
        self.assertEqual(detail["summary"], self.args[14])
        self.now += timedelta(hours=24) - timedelta(seconds=1)
        status = self.cli("status")
        self.assertEqual((status["due"], status["untested"]), ([], []))
        self.now += timedelta(seconds=1)
        status = self.cli("status")
        self.assertEqual(status["due"][0]["id"], cid)
        self.assertEqual(status["topics"][0]["due"], 1)
        self.assertNotIn("Both paths", json.dumps(status))
        self.cli("topic", "--pause", "Backprop")
        self.assertEqual(self.cli("status")["due"], [])
        self.cli("topic", "--resume", "Backprop")
        self.assertEqual(self.cli("status")["due_total"], 1)
        review = self.cli("review", "--id", cid, "--prompt", "Two paths contribute +3 and -3. Result?",
                          "--grade", "good", "--depth", "application", "--evidence", "Zero")
        self.assertEqual(review["concept"]["band"], "working")
        self.assertEqual(self.cli("status")["due"], [])
        self.cli("retract", "--event-id", review["eid"], "--reason", "wrong target", "--yes")
        self.assertEqual(self.cli("status")["due"][0]["review_count"], 0)

    def test_resume_pending_question_once(self):
        cid = self.cli(*self.args, "--confirmed")["concept"]["id"]
        ask = ["ask", "--id", cid, "--prompt", "How do opposed paths combine?", "--eid", "q1"]
        self.cli(*ask, code=3)
        self.now += timedelta(days=2)
        before = self.cli("find", cid)["concept"]
        self.assertFalse(self.cli(*ask)["deduplicated"])
        self.assertTrue(self.cli(*ask)["deduplicated"])
        self.assertEqual(self.cli("find", cid)["concept"], before)
        self.assertEqual(self.cli("status")["due_total"], 1)
        self.assertEqual(self.cli("status", "--only-topic", "Back")["pending"], [])
        self.assertEqual(self.cli("status", "--only-topic", "Backprop")["pending"][0]["prompt"], ask[4])
        self.now += timedelta(days=1)
        grade = ["review", "--id", cid, "--depth", "application", "--grade", "good",
                 "--eid", "grade", "--evidence", "Added both signs."]
        self.cli(*grade, code=3)
        self.cli(*grade, "--ask-id", "q1", "--prompt", "Unrelated question", code=3)
        self.cli(*ask, "--eid", "other", code=3)
        self.cli(*ask, "--eid", "q2", "--hints", "1", "--replace", "q1")
        self.cli(*ask, "--eid", "q3", "--replace", "q2", code=2)
        self.cli(*grade, "--ask-id", "q1", code=3)
        self.cli("topic", "--pause", "Backprop")
        self.assertEqual(self.cli("status")["pending"], [])
        self.cli(*grade, "--ask-id", "q2", code=3)
        self.cli("topic", "--resume", "Backprop")
        graded = self.cli(*grade, "--ask-id", "q2")
        self.assertEqual(graded["grading"]["effective_grade"], "hard")
        self.assertTrue(self.cli(*grade, "--ask-id", "q2")["deduplicated"])
        self.cli(*grade, "--eid", "duplicate", "--ask-id", "q2", code=3)
        self.assertEqual(self.cli("status")["pending"], [])
        detail = self.cli("find", cid)["concept"]
        self.assertEqual(detail["review_count"], 1)
        self.assertEqual(detail["history"][-1]["prompt"], ask[4])
        self.assertEqual(detail["history"][-1]["hints"], 1)
        retract = ["retract", "--reason", "wrong target", "--yes", "--event-id"]
        self.cli(*retract, "q2", code=3)
        self.cli(*retract, "grade")
        self.assertEqual(self.cli("status")["pending"][0]["ask_id"], "q2")
        self.cli(*retract, "example", code=3)

    def test_two_chats_answer_the_same_question_concurrently(self):
        cid = self.cli(*self.args, "--confirmed")["concept"]["id"]
        self.now += timedelta(days=2)
        self.cli("ask", "--id", cid, "--prompt", "When do the two paths cancel?", "--eid", "shared")

        def answer(name):
            cli = [sys.executable, "-B", str(Path(study.__file__).resolve()), "--json",
                   "--store", str(self.path), "review", "--id", cid, "--ask-id", "shared",
                   "--grade", "good", "--depth", "application", "--evidence", "Signed sum.",
                   "--eid", name]
            return json.loads(subprocess.run(cli, capture_output=True, text=True).stdout)

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(answer, ("phone", "desktop")))
        self.assertCountEqual([r["ok"] for r in results], [True, False])
        loser = next(r for r in results if not r["ok"])
        self.assertEqual(loser["error"]["code"], "QUESTION_CONFLICT")
        self.assertEqual(self.cli("find", cid)["concept"]["review_count"], 1)
