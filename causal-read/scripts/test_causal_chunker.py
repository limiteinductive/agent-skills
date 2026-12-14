#!/usr/bin/env python3
"""Unit tests for causal-read/scripts/causal_chunker.py."""

from __future__ import annotations

import contextlib
import json
import tempfile
import unittest
from io import StringIO
from pathlib import Path

import causal_chunker


class TestCausalChunker(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(self, *args: str) -> tuple[int, dict]:
        buf = StringIO()
        with contextlib.redirect_stdout(buf):
            rc = causal_chunker.main(list(args))
        return rc, json.loads(buf.getvalue())

    def test_markdown_plan_does_not_leak_body_text(self) -> None:
        md = Path(self.tmp.name) / "post.md"
        md.write_text("# Intro\n\nSecret spoiler text here.\n\n## Method\n\nSecond section body.\n", encoding="utf-8")
        rc, plan = self.run_cli("plan", str(md))
        self.assertEqual(rc, 0)
        self.assertEqual(plan["format"], "markdown")
        self.assertEqual(plan["total_chunks"], 2)
        self.assertNotIn("chunks", plan)
        self.assertNotIn("Secret spoiler", json.dumps(plan))
        self.assertNotIn("Method", json.dumps(plan))

        rc, c1 = self.run_cli("chunk", str(md), "--index", "1")
        self.assertEqual(rc, 0)
        self.assertTrue(c1["has_next"])
        self.assertIn("Secret spoiler", c1["text"])
        self.assertNotIn("Second section", c1["text"])

        rc, bad = self.run_cli("chunk", str(md), "--index", "3")
        self.assertEqual(rc, 2)
        self.assertEqual(bad["error"]["code"], "OUT_OF_RANGE")

    def test_oversized_paragraph_splits_to_max_words(self) -> None:
        md = Path(self.tmp.name) / "long.md"
        long_para = " ".join(f"word{i}" for i in range(180))
        md.write_text(f"# Single\n\n{long_para}\n", encoding="utf-8")
        rc, plan = self.run_cli("plan", str(md), "--max-words", "50")
        self.assertEqual(rc, 0)
        self.assertGreaterEqual(plan["total_chunks"], 4)
        for idx in range(1, plan["total_chunks"] + 1):
            rc, chunk = self.run_cli("chunk", str(md), "--index", str(idx), "--max-words", "50")
            self.assertEqual(rc, 0)
            self.assertLessEqual(chunk["words"], 50)

    def test_latex_and_diff_chunking(self) -> None:
        tex = Path(self.tmp.name) / "paper.tex"
        tex.write_text("\\begin{document}\n\\begin{abstract}\nAbs.\n\\end{abstract}\n\\section{Intro}\nBody.\n\\end{document}\n", encoding="utf-8")
        rc, plan = self.run_cli("plan", str(tex))
        self.assertEqual(rc, 0)
        self.assertEqual(plan["format"], "latex")
        self.assertEqual(plan["total_chunks"], 2)

        diff = Path(self.tmp.name) / "pr.diff"
        diff.write_text("diff --git a/a.py b/a.py\n@@ -1,2 +1,2 @@\n-old\n+new\ndiff --git a/b.py b/b.py\n@@ -1,2 +1,2 @@\n-x\n+y\n", encoding="utf-8")
        rc, dplan = self.run_cli("plan", str(diff))
        self.assertEqual(rc, 0)
        self.assertEqual(dplan["format"], "diff")
        self.assertEqual(dplan["total_chunks"], 2)


if __name__ == "__main__":
    unittest.main()
