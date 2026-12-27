#!/usr/bin/env python3
"""Unit tests for idea-basins/scripts/basin.py."""

from __future__ import annotations

import contextlib
import json
import re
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

    @staticmethod
    def _basin(*basins: dict, title: str = "T", statement: str = "S") -> dict:
        return {
            "title": title,
            "objective": {"statement": statement, "criteria": [{"id": "C1", "label": "Speed", "detail": "Fast"}, {"id": "C2", "label": "Cost"}]},
            "basins": list(basins),
        }

    @staticmethod
    def _cand(bid: str, **extra: object) -> dict:
        return {"id": bid, "name": f"Name {bid}", "origin": "agent", "status": "active", "thesis": "t", **extra}

    def _payload(self, page: str) -> list[dict]:
        line = next(ln for ln in page.splitlines() if ln.startswith("const BASINS = "))
        return json.loads(line.removeprefix("const BASINS = ").removesuffix(";"))

    def test_html_escapes_untrusted_data(self) -> None:
        evil = "</script><!--<script><img src=x onerror=alert(1)> @@TITLE@@"
        page = basin.render_html(self._basin(self._cand("A", name=evil, notes=[evil]), title=evil, statement=evil))
        self.assertEqual(page.count("</script>"), 2)
        self.assertNotIn("<!--", page)
        self.assertNotIn("<img", page.split("const BASINS = ")[0])
        self.assertNotIn("innerHTML", page)
        self.assertEqual(self._payload(page)[0]["name"], evil)
        self.assertEqual(self._payload(page)[0]["notes"], [evil])

    def test_html_links_are_resolvable(self) -> None:
        page = basin.render_html(self._basin(
            self._cand(" A "),
            self._cand("B", parents=["A", "A"], relations=[{"type": "extends", "target": "A"}]),
        ))
        a, b = self._payload(page)
        self.assertEqual((a["id"], b["parents"]), ("A", ["A"]))
        self.assertEqual(b["relations"], [{"type": "extends", "target": "A"}])

    def test_html_empty_basin(self) -> None:
        page = basin.render_html(self._basin())
        self.assertIn("No candidates yet", page)
        self.assertNotIn('id="toolbar"', page)

    def test_html_host_contract(self) -> None:
        page = basin.render_html(self._basin(self._cand("A")))
        css = page.split("<style>")[1].split("</style>")[0]
        # Host theme tokens are read, never redefined, and only --ib-* names are declared.
        declared = set(re.findall(r"(?m)(?:^|[{;])\s*(--[a-z-]+)\s*:", css))
        self.assertTrue(declared)
        self.assertEqual({d for d in declared if not d.startswith("--ib-")}, {"--l", "--r"})
        # Viewport-height units loop inside an auto-height frame.
        self.assertIsNone(re.search(r"\d(?:[sdl]?v(?:h|b|max))\b", page))
        self.assertIsNone(re.search(r"(?:src|href)=\"https?:|@import|url\(", page))
        self.assertNotIn("\u2014", page)
        self.assertNotIn("\u00b7", page)
        self.assertNotIn("@@", page)

    def test_html_long_identifiers_get_safe_break_points(self) -> None:
        self.assertEqual(basin._breakable_html("Drop m_new"), "Drop m_new")
        self.assertEqual(basin._breakable_html("cache/router_v2.final-cut"), "cache/<wbr>router_<wbr>v2.<wbr>final-<wbr>cut")
        self.assertEqual(basin._breakable_html("<script>/alert_now"), "&lt;script&gt;/<wbr>alert_<wbr>now")
        self.assertEqual(basin._breakable_html("___...///---____"), "___...///---____")
        page = basin.render_html(self._basin(self._cand("A"), title="cache/router_v2.final"))
        self.assertIn("<title>cache/router_v2.final</title>", page)
        self.assertIn("<h1>cache/<wbr>router_<wbr>v2.<wbr>final</h1>", page)

    def test_html_criteria_pair_up_only_when_short(self) -> None:
        def criteria(*labels: str) -> str:
            return basin._criteria_html([{"id": f"C{i}", "label": x} for i, x in enumerate(labels)])
        self.assertIn('class="criteria short"', criteria("Speed", "Zero Competing Syntax"))
        self.assertIn('class="criteria"', criteria("Speed", "an_unbroken_identifier_label"))
        self.assertIn('class="criteria"', criteria("Speed", "A label that runs on well past two short lines"))
        self.assertIn('class="criteria"', criteria("Speed"))

    def test_html_visual_contract(self) -> None:
        page = basin.render_html(self._basin(self._cand("A")))
        css = page.split("<style>")[1].split("</style>")[0]
        # Hue belongs to status: selection, focus and lit edges use ink.
        self.assertNotIn("--primary", css)
        self.assertRegex(css, r"\.node\.selected \{ border-color: var\(--ib-fg\)")
        self.assertRegex(css, r"\.edge\.lit [^{]*\{ stroke: var\(--ib-fg\)")
        # Highlights and focus rings stay inside the host's 8px gutter.
        self.assertLess(int(re.search(r"\.ib-hosted \{ --ib-bleed: (\d+)px", css)[1]), 8)
        self.assertRegex(css, r"\.row:focus-visible, \.criterion summary:focus-visible \{ outline-offset: -2px")
        self.assertGreaterEqual(float(re.search(r"\.node\.dim \.icon \{ opacity: ([\d.]+)", css)[1]), 0.82)
        # Unselected edges clear 3:1 on the standalone background in both themes.
        share = int(re.search(r"--ib-edge: color-mix\(in srgb, var\(--ib-fg\) (\d+)%", css)[1]) / 100
        backgrounds = re.findall(r"--ib-bg: var\(--background, #(\w{6})\)", css)
        inks = re.findall(r"--ib-fg: var\(--foreground, #(\w{6})\)", css)
        self.assertEqual((len(backgrounds), len(inks)), (2, 2))

        def luminance(rgb: list[float]) -> float:
            r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb)
            return 0.2126 * r + 0.7152 * g + 0.0722 * b
        for bg, ink in zip(backgrounds, inks):
            under, over = ([int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)] for h in (bg, ink))
            edge = [o * share + u * (1 - share) for o, u in zip(over, under)]
            low, high = sorted((luminance(under), luminance(edge)))
            self.assertGreaterEqual((high + 0.05) / (low + 0.05), 3.1)


if __name__ == "__main__":
    unittest.main()
