#!/usr/bin/env python3
"""Unit tests for xify/scripts/extract_bookmarks.py."""

from __future__ import annotations

import contextlib
import json
import tempfile
import unittest
from io import StringIO
from pathlib import Path

import extract_bookmarks


class TestExtractBookmarks(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(self, *args: str) -> tuple[int, dict]:
        buf = StringIO()
        with contextlib.redirect_stdout(buf):
            rc = extract_bookmarks.main(list(args))
        return rc, json.loads(buf.getvalue())

    def test_json_graphql_and_x_archive_js(self) -> None:
        js = Path(self.tmp.name) / "bookmarks.js"
        js.write_text(
            'window.YTD.bookmarks.part0 = ['
            '{"tweet": {"id_str": "1", "full_text": "Sharp result: X beats Y by 2x.", "user": {"screen_name": "alice"}}},'
            '{"tweet": {"id_str": "1", "full_text": "Sharp result: X beats Y by 2x.", "user": {"screen_name": "alice"}}},'
            '{"tweet_results": {"result": {"rest_id": "2", "core": {"user_results": {"result": {"legacy": {"screen_name": "bob"}}}}, "note_tweet": {"note_tweet_results": {"result": {"text": "Long note tweet explaining why capacity factors break causality."}}}, "legacy": {"full_text": "Short truncated", "entities": {"media": [{}]}}}}},'
            '{"empty_garbage": true}'
            '];',
            encoding="utf-8",
        )
        rc, res = self.run_cli(str(js), "--json")
        self.assertEqual(rc, 0)
        self.assertTrue(res["ok"])
        self.assertTrue(res["untrusted_data"])
        self.assertEqual(res["total_unique"], 2)
        self.assertEqual(res["skipped"], 1)
        self.assertEqual(res["items"][0]["author"], "alice")
        self.assertEqual(res["items"][1]["author"], "bob")
        self.assertIn("Long note tweet", res["items"][1]["text"])
        self.assertTrue(res["items"][1]["has_media"])

    def test_bom_multiline_csv_and_limit_stride(self) -> None:
        csv_p = Path(self.tmp.name) / "bm.csv"
        rows = ["\ufeffauthor,text"] + [
            f'u{i},"Insight number {i}\nacross two lines about systems design."' for i in range(20)
        ]
        csv_p.write_text("\n".join(rows), encoding="utf-8")
        rc, res = self.run_cli(str(csv_p), "--limit", "5", "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(res["total_unique"], 20)
        self.assertEqual(res["returned"], 5)
        self.assertTrue(res["truncated"])
        self.assertIn("across two lines", res["items"][0]["text"])

    def test_markdown_and_aggregate_byte_budget_and_dedup_before_truncation(self) -> None:
        md = Path(self.tmp.name) / "huge.md"
        big = "A" * 100000
        md.write_text(f"{big} ONE\n\n{big} TWO\n", encoding="utf-8")
        buf = StringIO()
        with contextlib.redirect_stdout(buf):
            rc = extract_bookmarks.main([str(md), "--limit", "10", "--max-chars", "100", "--max-bytes", "300", "--json"])
        raw_out = buf.getvalue()
        self.assertEqual(rc, 0)
        self.assertLessEqual(len(raw_out.encode("utf-8")), 300)
        res = json.loads(raw_out)
        # Distinct full texts must NOT collide on their shared 100-char prefix.
        self.assertEqual(res["total_unique"], 2)
        self.assertEqual(res["returned"], 1)
        self.assertTrue(res["truncated"])
        self.assertTrue(res["items"][0]["text_truncated"])

        # Oversized single first record with large --max-chars must still obey --max-bytes.
        buf2 = StringIO()
        with contextlib.redirect_stdout(buf2):
            rc2 = extract_bookmarks.main([str(md), "--limit", "1", "--max-chars", "200000", "--max-bytes", "300", "--json"])
        raw_out2 = buf2.getvalue()
        self.assertEqual(rc2, 0)
        self.assertLessEqual(len(raw_out2.encode("utf-8")), 300)
        res2 = json.loads(raw_out2)
        self.assertTrue(res2["truncated"])
        self.assertTrue(res2["items"][0]["text_truncated"])

    def test_errors_route_through_json_contract(self) -> None:
        rc, err = self.run_cli(str(Path(self.tmp.name) / "missing.json"), "--json")
        self.assertEqual(rc, 2)
        self.assertEqual(err["error"]["code"], "FILE_NOT_FOUND")

        empty = Path(self.tmp.name) / "empty.json"
        empty.write_text("[]", encoding="utf-8")
        rc2, err2 = self.run_cli(str(empty), "--json")
        self.assertEqual(rc2, 2)
        self.assertEqual(err2["error"]["code"], "NO_BOOKMARKS")

        rc3, err3 = self.run_cli(str(empty), "--limit", "notanint", "--json")
        self.assertEqual(rc3, 2)
        self.assertEqual(err3["error"]["code"], "INVALID_ARG")

    def test_jsonl_thread_posts_export(self) -> None:
        jl = Path(self.tmp.name) / "x-bookmarks.jsonl"
        jl.write_text(
            json.dumps({
                "bookmark_id": "99",
                "url": "https://x.com/alice/status/99",
                "posts": [
                    {"author": "alice", "text": "Post one hook.", "images": [{"photo": "p1"}]},
                    {"author": "alice", "text": "Post two mechanism.", "images": []},
                ],
            }) + "\n",
            encoding="utf-8",
        )
        rc, res = self.run_cli(str(jl), "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(res["returned"], 1)
        item = res["items"][0]
        self.assertEqual(item["author"], "alice")
        self.assertEqual(item["post_count"], 2)
        self.assertTrue(item["has_media"])
        self.assertIn("Post one hook.", item["text"])
        self.assertIn("Post two mechanism.", item["text"])


if __name__ == "__main__":
    unittest.main()
