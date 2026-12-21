"""Check the narrow read path used before a user chooses to save anything."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class LookupTests(unittest.TestCase):
    def test_exact_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "data" / "events.jsonl"

            def run(*args):
                return json.loads(subprocess.check_output([
                    sys.executable, str(Path(__file__).with_name("study.py")),
                    "--json", "--store", str(store), *args
                ]))

            def lookup(topic):
                result = run("lookup", "--topic", topic)
                self.assertEqual(set(result), {"ok", "op", "state", "incomplete"})
                return result["state"]

            self.assertIsNone(lookup("Algebra"))
            self.assertFalse(store.parent.exists())
            run("learn", "--legacy-create", "--topic", "Linear Algebra", "--title", "Private example")
            self.assertIsNone(lookup("Algebra"))
            self.assertEqual(lookup(" LINEAR  algebra "), "active")
            for action, state in [("focus", "focus"), ("pause", "paused"), ("archive", "archived")]:
                run("topic", "--" + action, "Linear Algebra")
                self.assertEqual(lookup("Linear Algebra"), state)
            run("topic", "--focus", "C++")
            self.assertIsNone(lookup("C"))
            self.assertEqual(lookup("C++"), "focus")
            with store.open("ab") as fh:
                fh.write(b'{"op":')
            self.assertIsNone(lookup("C++"))
            self.assertTrue(run("lookup", "--topic", "C++")["incomplete"])
