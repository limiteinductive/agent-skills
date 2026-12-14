#!/usr/bin/env python3
"""Unit tests for idea-basins/scripts/basin.py."""

from __future__ import annotations

import contextlib
import json
import tempfile
import unittest
from io import StringIO
from pathlib import Path

import basin


class TestBasin(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / "basin.json"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(self, *args: str) -> tuple[int, dict]:
        buf = StringIO()
        with contextlib.redirect_stdout(buf):
            rc = basin.main(list(args))
        return rc, json.loads(buf.getvalue())

    def test_lifecycle_validation_and_last_good_render(self) -> None:
        rc, res = self.run_cli(
            "init", str(self.file),
            "--title", "Router Basin",
            "--objective", "Beat baseline by >= 1.03x compute.",
            "--criterion", "C1:Compute:>=1.03x",
        )
        self.assertEqual(rc, 0)

        rc, _ = self.run_cli(
            "add", str(self.file),
            "--id", "B01", "--name", "Dual Rail", "--origin", "human",
            "--status", "active", "--thesis", "Separate routing and value rails.",
        )
        self.assertEqual(rc, 0)

        # Killed without rejection-reason must fail validation (exit 2).
        rc, err = self.run_cli(
            "add", str(self.file),
            "--id", "B02", "--name", "Dead End", "--origin", "agent",
            "--status", "killed", "--thesis", "Naive shift", "--parent", "B01",
        )
        self.assertEqual(rc, 2)
        self.assertEqual(err["error"]["code"], "VALIDATION_FAILED")

        # Killed with rejection-reason succeeds.
        rc, _ = self.run_cli(
            "add", str(self.file),
            "--id", "B02", "--name", "Dead End", "--origin", "agent",
            "--status", "killed", "--thesis", "Naive shift", "--parent", "B01",
            "--rejection-reason", "Diverged at step 200.",
        )
        self.assertEqual(rc, 0)

        # Dangling parent fails validation.
        rc, err2 = self.run_cli(
            "add", str(self.file),
            "--id", "B03", "--name", "Orphan", "--origin", "hybrid",
            "--status", "testing", "--thesis", "Test", "--parent", "NOPE",
        )
        self.assertEqual(rc, 2)

        # Render creates valid Markdown + HTML.
        rc, rnd = self.run_cli("render", str(self.file))
        self.assertEqual(rc, 0)
        md_path, html_path = Path(rnd["md"]), Path(rnd["html"])
        self.assertTrue(md_path.is_file() and html_path.is_file())
        good_html = html_path.read_text(encoding="utf-8")
        self.assertIn("Dual Rail", good_html)
        self.assertIn("C1", good_html)
        self.assertIn("Diverged at step 200.", md_path.read_text(encoding="utf-8"))

        # Overlapping output path must be rejected without clobbering canonical JSON.
        raw_before = self.file.read_text(encoding="utf-8")
        rc, ov = self.run_cli("render", str(self.file), "--md", str(self.file))
        self.assertEqual(rc, 2)
        self.assertEqual(ov["error"]["code"], "INVALID_ARG")
        self.assertEqual(self.file.read_text(encoding="utf-8"), raw_before)

        # Corrupting JSON fails render WITHOUT clobbering last-good HTML.
        self.file.write_text("{bad json", encoding="utf-8")
        rc, bad = self.run_cli("render", str(self.file))
        self.assertEqual(rc, 2)
        self.assertEqual(html_path.read_text(encoding="utf-8"), good_html)

    def test_validation_rejects_missing_criteria_cycles_and_bad_types(self) -> None:
        # Missing criteria when candidates exist must fail validation.
        f2 = Path(self.tmp.name) / "nocrit.json"
        rc, _ = self.run_cli("init", str(f2), "--title", "NoCrit", "--objective", "Obj")
        self.assertEqual(rc, 0)
        rc, err = self.run_cli(
            "add", str(f2),
            "--id", "B01", "--name", "Cand", "--origin", "human",
            "--status", "active", "--thesis", "T",
        )
        self.assertEqual(rc, 2)
        self.assertEqual(err["error"]["code"], "VALIDATION_FAILED")

        # Cyclic parentage and non-string title must fail cleanly (exit 2, no traceback).
        f3 = Path(self.tmp.name) / "cycle.json"
        f3.write_text(json.dumps({
            "schema_version": 1,
            "title": 123,
            "objective": {
                "statement": "Obj",
                "criteria": [{"id": "C1", "label": "Speed", "target": ">=1x"}],
            },
            "basins": [
                {"id": "A", "name": "A", "origin": "human", "status": "active", "thesis": "t", "parents": ["B"]},
                {"id": "B", "name": "B", "origin": "human", "status": "active", "thesis": "t", "parents": ["A"]},
            ],
        }), encoding="utf-8")
        rc, verr = self.run_cli("validate", str(f3))
        self.assertEqual(rc, 2)
        msg = verr["error"]["message"]
        self.assertIn("title", msg)
        self.assertIn("Cyclic", msg)


if __name__ == "__main__":
    unittest.main()
