"""Behavioral tests for the staged writing interface. Run with python3 -m unittest."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

SCRIPT = Path(__file__).with_name("causal_write.py")


class WritingTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.env = dict(os.environ, TMPDIR=str(self.root))

    def call(self, *args, stdin="", ok=True):
        p = subprocess.run([sys.executable, SCRIPT, *args], env=self.env, text=True,
                           input=stdin, capture_output=True)
        self.assertEqual(p.returncode == 0, ok, (args, p.stdout, p.stderr))
        self.assertEqual(p.stderr, "")
        return json.loads(p.stdout)

    def test_prefix_independent_of_suffix(self):
        def first_step(suffix):
            init = self.call("start", "-", stdin="One fact. " + suffix)
            sid = init.pop("session")
            shown = self.call("show", sid)
            written = self.call("write", sid, "First.")
            pending = self.call("show", sid)
            read = self.call("read", sid)
            read.pop("ticket")
            return init, shown, written, pending, read
        a = first_step("Secret. A third sentence.\n# End")
        b = first_step("Different.")
        self.assertEqual(a, b)
        self.assertEqual(a[1]["source"], "One fact.")
        self.assertEqual(a[-1], {"draft": "First."})
        self.assertNotIn("Secret", str(a))

    def test_reread_and_revision(self):
        sid = self.call("start", "-", stdin="Today. Tomorrow.")["session"]
        self.call("next", sid, "invented", ok=False)
        self.call("read", sid, ok=False)
        for invalid in ("", "One. Then two.", "First\nSecond", "Who? me.", "甲。乙。"):
            self.call("write", sid, invalid, ok=False)
        self.call("write", sid, "He was late.")
        self.call("next", sid, "invented", ok=False)
        self.call("write", sid, "Another.", ok=False)
        first = self.call("read", sid)
        self.assertEqual(self.call("read", sid), first)
        self.call("revise", sid, first["ticket"], "The bus was late.")
        self.call("next", sid, first["ticket"], ok=False)
        check = self.call("read", sid)
        self.assertEqual(check["draft"], "The bus was late.")
        self.call("next", sid, first["ticket"], ok=False)
        self.call("finish", sid, check["ticket"], ok=False)
        self.assertEqual(self.call("next", sid, check["ticket"])["source"], "Tomorrow.")
        self.call("next", sid, check["ticket"], ok=False)
        self.call("write", sid, "--paragraph", "Try again.")
        self.call("clean", sid, ok=False)
        last = self.call("read", sid)
        self.assertEqual(last["draft"], "The bus was late.\n\nTry again.")
        done = self.call("next", sid, last["ticket"])
        self.assertEqual(done, {"phase": "done", "draft": last["draft"]})
        self.assertEqual(self.call("show", sid), done)
        self.call("write", sid, "No.", ok=False)
        self.call("clean", sid)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_snapshot_more_and_format(self):
        src = self.root / "hidden-heading.md"
        src.write_text("Dr. Rao measured 1.8 seconds. “Try again!”\n\n# Hidden", encoding="utf8")
        sid = self.call("start", src)["session"]
        src.write_text("Edited after staging.")
        self.assertEqual(self.call("show", sid)["source"], "Dr. Rao measured 1.8 seconds.")
        self.call("write", sid, "-", stdin="Dr. Rao timed it.\n")
        ticket = self.call("read", sid)["ticket"]
        self.assertEqual(self.call("more", sid, ticket)["source"], "Dr. Rao measured 1.8 seconds.")
        self.call("write", sid, "--line", "It took 1.8 seconds.")
        read = self.call("read", sid)
        self.assertEqual(read["draft"], "Dr. Rao timed it.\nIt took 1.8 seconds.")
        self.assertEqual(self.call("next", sid, read["ticket"])["source"], "“Try again!”")

    def test_free_writing(self):
        sid = self.call("start", "--blank")["session"]
        self.assertNotIn("source", self.call("show", sid))
        self.call("write", sid, "A.")
        self.call("next", sid, self.call("read", sid)["ticket"])
        self.call("write", sid, "B.")
        self.call("finish", sid, "missing", ok=False)
        done = self.call("finish", sid, self.call("read", sid)["ticket"])
        self.assertEqual(done["draft"], "A. B.")

    def test_line_mode_and_errors(self):
        sid = self.call("start", "--lines", "-", stdin="In the U.K. today.\nSecret")["session"]
        self.assertEqual(self.call("show", sid)["source"], "In the U.K. today.")
        self.call("start", "-", stdin="\n", ok=False)
        self.assertNotIn("spoiler", str(self.call("start", self.root / "spoiler", ok=False)))

    def test_concurrent_accept_only_advances_once(self):
        sid = self.call("start", "-", stdin="One. Two. Three.")["session"]
        self.call("write", sid, "One.")
        ticket = self.call("read", sid)["ticket"]
        cmd = [sys.executable, SCRIPT, "next", sid, ticket]
        calls = [subprocess.Popen(cmd, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                 for _ in range(2)]
        result = [p.communicate() for p in calls]
        self.assertEqual(sorted(p.returncode for p in calls), [0, 2], result)
        self.assertEqual(self.call("show", sid)["source"], "Two.")
