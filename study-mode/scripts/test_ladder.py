"""Exercise the global score and local coaching cues in a disposable lesson home."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import ladder
from lesson import columns


class LadderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "home"
        self.revisions = {}

    def cli(self, *args):
        return json.loads(subprocess.check_output(
            [sys.executable, "-B", str(Path(__file__).with_name("lesson.py")), *args],
            env=dict(os.environ, STUDY_MODE_HOME=str(self.home))))

    def save(self, level, *, topic="Private", check=None, phase="practice", focus="Apply"):
        args = ["save", "--topic", topic, "--invitations", "off"]
        if topic in self.revisions:
            args.extend(["--revision", self.revisions[topic]])
        snapshot = dict(skills={"Apply": level, "More": None}, current=focus,
                        gaps=[], next_exercise="Write a sentence", phase=phase)
        if check:
            snapshot["checks"] = {"Apply": check}
            args.extend(["--attempt", "Apply"])
        data = self.cli(*args, "--snapshot", json.dumps(snapshot))
        self.revisions[topic] = data["lesson"]["revision"]
        self.assertEqual(data["level_ups"], [])
        return data

    def score(self, four, five):
        before = {p: p.stat().st_mtime_ns for p in self.home.rglob("*")}
        out = self.cli("score")["score"]
        self.assertTrue(out["complete"])
        self.assertNotIn("Private", json.dumps(out))
        self.assertEqual((out["independent"]["count"], out["mastered"]["count"]), (four, five))
        self.assertTrue(all(columns(s) <= 36 for s in out["display"].splitlines()))
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.home.rglob("*")})
        return out

    def test_two_nested_ladders_and_regain(self):
        self.score(0, 0)
        self.assertFalse(self.home.exists())
        self.assertNotIn("wins", self.save(5))
        self.assertNotIn("wins", self.save(None, topic="B"))
        self.assertNotIn("wins", self.save(4, topic="B"))
        self.assertEqual(self.score(2, 1)["independent"]["remaining"], 1)
        self.save(3, topic="C")
        result = self.save(4, topic="C", check="Two independent solutions")
        self.assertEqual(result["wins"], [dict(skill="Apply", level=4, kind="earned")])
        self.assertEqual(result["score"], self.score(3, 1))
        self.assertEqual(result["score"]["footer"], "All topics · 3 at 4+ · 1 at 5")
        self.assertEqual(result["score"]["independent"]["milestone"], 3)
        result = self.save(5, topic="C", check="Explanation and transfer")
        self.assertEqual(result["score"], self.score(3, 2))
        self.assertNotIn("wins", self.save(5, topic="C"))
        self.assertNotIn("wins", self.save(3, topic="C"))
        self.score(2, 1)
        self.assertEqual(self.save(5, topic="C")["wins"][0]["kind"], "regained")
        self.score(3, 2)
        self.cli("delete", "--topic", "C", "--revision", self.revisions["C"])
        self.score(2, 1)

    def test_targets_follow_work_and_skip_stops(self):
        first = self.save(3)
        self.assertEqual(first["target"], dict(skill="Apply", level=3, next_level=4, cue="new_target"))
        self.assertEqual(self.cli("lookup", "--topic", "Private")["target"]["cue"], "resume")
        for i in range(1, 7):
            data = self.save(3, check=f"Used a cue {i}")
            self.assertEqual(data["target"]["cue"], "checkpoint" if i % 3 == 0 else None)
            self.assertIsNone(self.save(3)["target"]["cue"])
        self.assertNotIn("target", self.save(3, phase="paused"))
        self.assertEqual(self.save(3)["target"]["cue"], "new_target")
        self.assertNotIn("target", self.save(3, phase="assessment", check="Exam"))
        self.assertNotIn("target", self.save(3, focus="More"))
        self.assertEqual(self.save(4)["target"]["next_level"], 5)
        self.assertNotIn("target", self.save(5))

    def test_score_ignores_separate_cards_and_warns_on_partial_data(self):
        self.save(3)
        # A legacy tutor may have copied the same skill into the event log.
        event = dict(op="concept.learn", topic="Private", title="Apply", slug="apply",
                     cid="c_old", ts="2026-01-01T00:00:00Z", eid="old")
        (self.home / "events.jsonl").write_text(json.dumps(event) + "\n")
        self.assertEqual(self.save(5)["score"], self.score(1, 1))
        (self.home / "lessons/broken.json").write_text("{")
        self.save(3)
        win = self.save(4)
        self.assertEqual(win["wins"][0]["kind"], "regained")
        self.assertFalse(win["score"]["complete"])
        self.assertNotIn("display", self.cli("score")["score"])
        self.assertEqual(self.cli("lookup", "--topic", "Private")["lesson"]["skills"]["Apply"], 4)

    def test_ladder_keeps_growing(self):
        for count, target in [(0, 1), (1, 3), (3, 5), (5, 10), (10, 25), (25, 50),
                              (99, 100), (100, 250), (250, 500), (1000, 2500)]:
            self.assertEqual(ladder.track(count)["next"], target)


if __name__ == "__main__":
    unittest.main()
