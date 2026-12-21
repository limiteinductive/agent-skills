"""Question identity in the review CLI and event replay."""

import contextlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path

import study


class TestPrompts(unittest.TestCase):
    def test_cli_preserves_question_and_separates_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Path(directory) / "events.jsonl"

            def cli(*args, expected=0):
                buf = StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = study.main(["--store", str(store), "--json", *args])
                self.assertEqual(rc, expected, buf.getvalue())
                return json.loads(buf.getvalue())

            cid = cli("learn", "--legacy-create", "--topic", "Math", "--title", "Addition")["concept"]["id"]
            review = ("review", "--id", cid, "--grade", "good", "--depth", "application")
            cli(*review, "--prompt", "  ", "--evidence", "unused", expected=2)
            cli(*review, "--evidence", "unknown question")
            question = "Compute ２ + 3"
            cli(*review, "--prompt", question, "--evidence", "counted up")
            repeated = cli(*review, "--prompt", "  COMPUTE 2\t+  3 ", "--evidence", "immediate")
            self.assertEqual(repeated["concept"]["review_count"], 3)
            self.assertEqual(repeated["concept"]["band"], "working")
            self.assertEqual(repeated["concept"]["post_lapse_unassisted_passes"], 1)
            other = cli(*review, "--prompt", "Compute 2 + 4", "--evidence", "immediate")
            self.assertEqual(other["concept"]["band"], "solid")
            history = cli("find", cid, "--history", "4")["concept"]["history"]
            self.assertEqual(history[1]["prompt"], question)
            self.assertEqual(history[1]["evidence"], "counted up")

    def setUp(self):
        self.start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.events = [dict(eid="learn", ts=study.fmt_ts(self.start), op="concept.learn",
                            cid="c", topic="Math", title="Addition")]

    def review(self, hours, prompt=None, **kwargs):
        ts = study.fmt_ts(self.start + timedelta(hours=hours))
        event = dict(eid=str(len(self.events)), ts=ts, op="concept.review", cid="c",
                     grade="easy", depth="transfer", evidence=f"response at {hours}")
        if prompt is not None:
            event["prompt"] = prompt
        event.update(kwargs)
        self.events.append(event)
        return study.fold_events(self.events).concepts["c"]

    def test_missing_prompts_schedule_without_distinct_credit(self):
        self.review(0)
        self.review(24, "  ")
        legacy = self.review(48)
        self.assertIsNotNone(legacy.due_at)
        self.assertEqual(legacy.post_lapse_high_depth_passes, 0)
        self.assertEqual(self.review(72, "A").band, "working")
        self.assertEqual(self.review(96, "a").band, "working")

    def test_spacing_must_belong_to_distinct_high_depth_questions(self):
        self.review(0, "A")
        self.review(12, "B")
        same = self.review(24, "A")
        self.assertGreaterEqual(same.stability_days, 7)
        self.assertEqual(same.post_lapse_high_depth_passes, 2)
        self.assertEqual(same.band, "solid")
        self.assertEqual(self.review(36, "A").band, "mastered")

    def test_lapse_resets_both_sets_and_depth_can_improve(self):
        self.review(0, "A")
        self.review(48, "B")
        self.review(49, grade="again")
        self.review(50, "A", depth="recall")
        self.assertEqual(self.review(75, "A").band, "working")
        self.assertEqual(self.review(76, "B", depth="recall").band, "solid")
        self.assertEqual(self.review(99, "B").band, "mastered")


if __name__ == "__main__":
    unittest.main()
