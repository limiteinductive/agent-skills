"""Exercise the bookmark CLI exclusively under temporary study homes."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("lesson.py")
SNAPSHOT = {"skills": {"Trace": 0, "Predict": 5}, "next_exercise": "trace",
            "gaps": ["Check the sign"]}


class LessonTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "study"
        self.folder = self.home / "lessons"

    def invoke(self, op, topic="Linear Algebra", snapshot=SNAPSHOT, revision=None, invitations=None,
               focus=None):
        cmd = [sys.executable, str(SCRIPT), "--json", op]
        if op != "list":
            cmd.extend(["--topic", topic])
        if op == "save":
            cmd.extend(["--snapshot", snapshot if isinstance(snapshot, str) else json.dumps(snapshot)])
        if invitations:
            cmd.extend(["--invitations", invitations])
        if focus is not None:
            cmd.extend(["--focus", focus])
        if revision is not None:
            cmd.extend(["--revision", revision])
        result = subprocess.run(cmd, env=dict(os.environ, STUDY_MODE_HOME=str(self.home)),
                                text=True, capture_output=True)
        self.assertEqual(result.stderr, "")
        data = json.loads(result.stdout)
        self.assertEqual(result.returncode == 0, data["ok"])
        if data["ok"]:
            self.assertEqual(data["op"], op)
        return data

    def success(self, *args, **kwargs):
        result = self.invoke(*args, **kwargs)
        self.assertTrue(result["ok"], result)
        return result["lesson"]

    def test_lookup_is_exact_private_and_separate(self):
        self.assertIsNone(self.success("lookup"))
        self.assertFalse(self.home.exists())
        self.home.mkdir()
        events = self.home / "events.jsonl"
        events.write_bytes(b"unrelated")
        saved = self.success("save")
        self.assertEqual(saved, dict(SNAPSHOT, topic="Linear Algebra", revision=saved["revision"],
                                     updated_at=saved["updated_at"], invitations="on",
                                     peaks={"trace": 0, "predict": 5}))
        self.assertEqual(saved, self.success("lookup", " LINEAR  algebra "))
        self.assertIsNone(self.success("lookup", "Algebra"))
        self.success("save", "C++")
        self.assertIsNone(self.success("lookup", "C"))
        self.assertEqual(events.read_bytes(), b"unrelated")
        self.assertEqual(set(self.home.iterdir()), {events, self.folder})
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual(len(list(self.folder.glob("*.json"))), 2)
        for path in self.folder.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_placement_and_level_ups_do_not_enroll(self):
        self.assertEqual(self.invoke("list")["topics"], [])
        self.assertFalse(self.home.exists())
        result = self.invoke("save")
        self.assertEqual(result["level_ups"], [])
        for old, new in [(0, 1), (1, 1), (1, 2), (2, 3), (3, 4), (4, 5), (5, 4)]:
            snapshot = dict(SNAPSHOT, skills={"Trace": new, "Predict": 5})
            result = self.invoke("save", snapshot=snapshot, revision=result["lesson"]["revision"])
            expected = [{"skill": "Trace", "from": old, "to": new}] if new > old else []
            self.assertEqual(result["level_ups"], expected)
        self.assertEqual(self.invoke("list")["topics"], ["Linear Algebra"])
        self.assertEqual(set(self.home.iterdir()), {self.folder})

    def test_lookup_advertises_the_actual_save_limits(self):
        limits = self.invoke("lookup")["max_chars"]
        self.assertFalse(self.home.exists())
        self.assertEqual(limits, dict(skill=120, next_exercise=120, check=240,
                                      goal=240, gap=240, topic=240))
        help_text = subprocess.check_output([sys.executable, "-B", str(SCRIPT), "save", "--help"],
                                            text=True)
        self.assertIn("check 240", " ".join(help_text.split()))
        check = "a" * limits["check"]
        snapshot = dict(SNAPSHOT, checks={"Trace": check}, next_exercise="b" * limits["next_exercise"])
        saved = self.success("save", snapshot=snapshot)
        for field in (dict(checks={"Trace": check + "a"}),
                      dict(next_exercise=snapshot["next_exercise"] + "b")):
            result = self.invoke("save", snapshot=dict(snapshot, **field), revision=saved["revision"])
            self.assertEqual(result["error"]["code"], "INVALID_INPUT")
        lookup = self.invoke("lookup")
        self.assertEqual(lookup["max_chars"], limits)
        self.assertEqual(lookup["lesson"], saved)

    def test_list_paginates_names_only(self):
        for name in ["Algebra", "Biology", "Calculus"]:
            self.success("save", name)
        def page(offset):
            data = subprocess.check_output([sys.executable, "-B", str(SCRIPT), "list",
                                            "--limit", "2", "--offset", str(offset)],
                                           env=dict(os.environ, STUDY_MODE_HOME=str(self.home)))
            self.assertNotIn(b"skills", data)
            return json.loads(data)
        first = page(0)
        self.assertEqual((first["topics"], first["total"]), (["Calculus", "Biology"], 3))
        last = page(first["next_offset"])
        self.assertEqual((last["topics"], last["next_offset"]), (["Algebra"], None))

    def test_unchecked_recovery_and_opt_out(self):
        rev = None
        for level, invitations, count in [(None, None, 0), (1, None, 0), (2, None, 1),
                                          (1, None, 0), (2, None, 0), (3, "off", 0),
                                          (4, None, 0), (5, "on", 1)]:
            snapshot = dict(SNAPSHOT, skills={"Trace": level}, current="Trace")
            result = self.invoke("save", snapshot=snapshot, revision=rev, invitations=invitations)
            self.assertEqual(len(result["level_ups"]), count)
            rev = result["lesson"]["revision"]
            self.assertEqual(self.success("lookup")["current"], "Trace")

    def test_map_distinguishes_progress_focus_and_card_permission(self):
        original = dict(SNAPSHOT, skills={"Trace": 3, "Predict": None, "Recall": 0}, current="Trace")
        first = self.invoke("save", snapshot=original, focus="Recall")
        self.assertEqual(first["map"].splitlines(), [
            "Linear Algebra · 0 of 3 independent",
            "  Trace   ███░░ 3/5",
            "  Predict ····· unchecked",
            "→ Recall  ░░░░░ 0/5",
        ])
        changed = dict(original, skills={"Trace": 4, "Predict": 3, "Recall": 1})
        promoted = self.invoke("save", snapshot=changed, revision=first["lesson"]["revision"],
                               focus="Predict", invitations="off")
        self.assertEqual(promoted["level_ups"], [])
        self.assertIn("1 of 3 independent", promoted["map"])
        self.assertIn("Trace   ████░ 3→4/5", promoted["map"])
        self.assertIn("→ Predict ███░░ 3/5", promoted["map"])
        self.assertIn("Recall  █░░░░ 0→1/5", promoted["map"])
        self.assertEqual(promoted["lesson"]["current"], "Trace")
        loaded = self.invoke("lookup", focus="Recall")
        self.assertNotIn("3→4", loaded["map"])
        self.assertEqual(loaded["lesson"], promoted["lesson"])
        revision = loaded["lesson"]["revision"]
        fail = self.invoke("save", snapshot=original, revision=revision, focus="missing")
        self.assertEqual(fail["error"]["code"], "INVALID_INPUT")
        self.assertEqual(self.success("lookup"), promoted["lesson"])
        demoted = self.invoke("save", snapshot=original, revision=revision)
        self.assertIn("Trace   ███░░ 4→3/5", demoted["map"])

    def test_map_size_and_completion(self):
        from lesson import columns
        topic = "Conditional probability for interviews"
        skills = {"界" * 20: None, "A weight used in several branches": 5}
        result = self.invoke("save", topic, dict(skills=skills, next_exercise="Complete", gaps=[]),
                             focus=next(iter(skills)))
        self.assertEqual(result["lesson"]["skills"], skills)
        self.assertTrue(all(columns(line) <= 36 for line in result["map"].splitlines()))
        self.assertNotIn("→", result["map"])
        self.assertIn("█████ 5/5", result["map"])

    def test_finish_without_new_credit_or_next_drill(self):
        initial = self.success("save", snapshot=dict(SNAPSHOT, current="Predict"))
        done = dict(SNAPSHOT, gaps=[], next_exercise="Complete")
        result = self.invoke("save", snapshot=done, revision=initial["revision"])
        self.assertEqual(result["level_ups"], [])
        restored = self.success("lookup")
        self.assertEqual(restored["next_exercise"], "Complete")
        self.assertNotIn("current", restored)
        self.assertEqual(restored["skills"], initial["skills"])
        self.assertEqual(restored["peaks"], initial["peaks"])
        self.assertFalse((self.home / "events.jsonl").exists())

    def test_resume_across_projects_and_keep_recall_independent(self):
        """Separate processes share the default home, never the project directory."""
        scripts = SCRIPT.resolve().parent
        home = self.home.parent
        first, second = home / "project-A", home / "project-B"
        first.mkdir()
        second.mkdir()
        env = dict(os.environ, HOME=str(home), CODEX_HOME=str(home / ".codex"))
        for key in ("XDG_DATA_HOME", "STUDY_MODE_HOME"):
            env.pop(key, None)

        def run(cwd, script, *args):
            raw = subprocess.check_output([sys.executable, "-B", str(scripts / script), "--json", *args],
                                          cwd=cwd, env=env, text=True)
            return json.loads(raw)

        topic = ("--topic", "Backprop")
        snapshot = dict(skills={"Branches": 3, "Weights": None}, current="Branches",
                        gaps=["opposing paths"], next_exercise="change one sign")
        placed = run(first, "lesson.py", "save", *topic, "--snapshot", json.dumps(snapshot))
        self.assertEqual(placed["level_ups"], [])
        snapshot["skills"]["Branches"] = 4
        promoted = run(first, "lesson.py", "save", *topic, "--snapshot", json.dumps(snapshot),
                       "--revision", placed["lesson"]["revision"])
        self.assertEqual(promoted["level_ups"], [{"skill": "Branches", "from": 3, "to": 4}])
        self.assertEqual(run(second, "lesson.py", "list")["topics"], ["Backprop"])
        self.assertEqual(run(second, "lesson.py", "lookup", *topic)["lesson"], promoted["lesson"])
        self.assertEqual(run(second, "study.py", "status")["total_concepts"], 0)
        log = home / ".study-mode" / "events.jsonl"
        self.assertFalse(log.exists())

        resources = scripts.parent / "examples" / "resources.json"
        enrollment = run(second, "study.py", "enroll", *topic, "--title", "Cancellation",
                         "--level", "4", "--understanding", "Opposing effects can cancel.",
                         "--recall", "When is the total zero?", "--confirmed", "--eid", "new",
                         "--metadata-json", "@" + str(resources))
        cid = enrollment["concept"]["id"]
        card = run(first, "study.py", "find", cid)["concept"]
        self.assertEqual(card["review_count"], 0)
        self.assertEqual(card["metadata"], json.loads(resources.read_text()))
        self.assertEqual(card["metadata"]["resources"][0]["html"],
                         (resources.parent / "branches.html").read_text())
        self.assertEqual(run(first, "study.py", "status")["due"], [])
        run(first, "study.py", "review", "--id", cid, "--grade", "again", "--depth", "application",
            "--prompt", "What if the two effects are equal and opposite?", "--evidence", "Missed one path",
            "--eid", "retry")
        self.assertEqual(run(second, "lesson.py", "lookup", *topic)["lesson"], promoted["lesson"])
        self.assertEqual([json.loads(line)["op"] for line in log.read_text().splitlines()],
                         ["concept.learn", "concept.review"])
        self.assertEqual([*first.iterdir(), *second.iterdir()], [])

    def test_revisions_and_recreation(self):
        first = self.success("save")["revision"]
        self.assertEqual(self.invoke("save")["error"]["code"], "REVISION_CONFLICT")
        second = self.success("save", revision=first, snapshot=dict(SNAPSHOT, gaps=[]))
        self.assertNotEqual(first, second["revision"])
        self.assertEqual(second["gaps"], [])
        self.assertEqual(len(list(self.folder.glob("*.json"))), 1)
        self.assertFalse(self.invoke("delete")["ok"])
        for op in ("save", "delete"):
            self.assertEqual(self.invoke(op, revision=first)["error"]["code"], "REVISION_CONFLICT")
        self.assertEqual(self.success("lookup"), second)
        self.assertIsNone(self.success("delete", revision=second["revision"]))
        self.assertIsNone(self.success("lookup"))
        self.assertFalse(self.invoke("save", revision=second["revision"])["ok"])
        self.assertNotEqual(first, self.success("save")["revision"])
        self.assertFalse(self.invoke("delete", revision=first)["ok"])

    def test_concurrent_updates(self):
        revision = self.success("save")["revision"]
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda gap: self.invoke(
                "save", revision=revision, snapshot=dict(SNAPSHOT, gaps=[gap])), ["A", "B"]))
        self.assertCountEqual([r["ok"] for r in results], [True, False])
        self.assertEqual(self.success("lookup"), next(r["lesson"] for r in results if r["ok"]))

    def test_invalid_input_creates_nothing(self):
        for bad in ["{", '{"skills":{},"skills":{}}', {}, dict(SNAPSHOT, notes="extra"),
                    dict(SNAPSHOT, goal=" "), dict(SNAPSHOT, checks={"No such skill":"note"}),
                    dict(SNAPSHOT, checks={"Trace":"x"*241}),
                    dict(SNAPSHOT, skills={"Trace":None}, checks={"Trace":"passed"}),
                    dict(SNAPSHOT, next_exercise=" "), dict(SNAPSHOT, offered=["unknown"]),
                    dict(SNAPSHOT, gaps=["x" * 241]), dict(SNAPSHOT, gaps="text"),
                    dict(SNAPSHOT, skills={"Predict": 1, "predict": 2}),
                    *(dict(SNAPSHOT, skills={"Predict": v}) for v in [-1, 6, True, 2.0, "2"])]:
            with self.subTest(snapshot=bad):
                self.assertEqual(self.invoke("save", snapshot=bad)["error"]["code"], "INVALID_INPUT")
        self.assertFalse(self.invoke("save", topic="  ")["ok"])
        self.assertFalse(self.home.exists())

    def test_failed_replace_cleans_up_and_preserves_previous_record(self):
        saved = self.success("save")
        before = set(self.folder.iterdir())
        # Inject a filesystem failure in a separate interpreter with an isolated home.
        code = """
from unittest.mock import patch
import lesson
with patch("lesson.os.replace", side_effect=OSError("write failed")):
    raise SystemExit(lesson.main())
"""
        result = subprocess.run(
            [sys.executable, "-c", code, "save", "--topic", saved["topic"],
             "--snapshot", json.dumps(SNAPSHOT), "--revision", saved["revision"]],
            cwd=SCRIPT.parent, env=dict(os.environ, STUDY_MODE_HOME=str(self.home)),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertEqual(set(self.folder.iterdir()), before)
        self.assertEqual(self.success("lookup"), saved)

    def test_corrupt_record_is_never_replaced(self):
        revision = self.success("save")["revision"]
        path, = self.folder.glob("*.json")
        path.write_bytes(b"{")
        for op, rev in [("lookup", None), ("save", None), ("delete", revision)]:
            self.assertEqual(self.invoke(op, revision=rev)["error"]["code"], "STORAGE_ERROR")
        self.assertEqual(path.read_bytes(), b"{")


if __name__ == "__main__":
    unittest.main()
