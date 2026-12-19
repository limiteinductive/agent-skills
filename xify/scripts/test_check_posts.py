# /// script
# requires-python = ">=3.9"
# dependencies = ["twitter-text-parser==3.0.0", "setuptools<81"]
# ///
"""Run with uv run --script test_check_posts.py or unittest discovery."""

import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from check_posts import split_posts


def run_cli(data: bytes, *args: str) -> subprocess.CompletedProcess:
    script = Path(__file__).with_name("check_posts.py")
    return subprocess.run(
        [sys.executable, "-B", str(script), *args],
        input=data,
        capture_output=True,
    )


class TestInput(unittest.TestCase):
    def test_only_exact_separator_lines_split_posts(self):
        text = " a---b\r\n ---\r\n--- \r\n\r\n---\r\n c \r\n"
        self.assertEqual(list(split_posts(text)), [" a---b\n ---\n--- \n", " c "])

    def test_empty_sections_are_preserved(self):
        self.assertEqual(list(split_posts("")), [""])
        self.assertEqual(list(split_posts("---\na\n---\n---\n")), ["", "a", "", ""])

    def test_bad_input_is_private(self):
        for result in (run_cli(b"private\xff"), run_cli(b"", "private/missing.txt")):
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, b"")
            self.assertNotIn(b"private", result.stderr)


@unittest.skipUnless(
    find_spec("twitter_text") and find_spec("pkg_resources"),
    "run with uv run --script test_check_posts.py for weighted lengths",
)
class TestWeightedLength(unittest.TestCase):
    def test_boundary_and_mixed_thread(self):
        result = run_cli(b"a" * 280 + b"\n---\n" + b"b" * 281 + b"\n---\nprivate\n")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(
            result.stdout,
            b"Post 1  280/280  OK\nPost 2  281/280  OVER\nPost 3  7/280  OK\n",
        )

    def test_file_url_emoji_cjk_and_newlines(self):
        url = "https://example.com/a/private/very/long/path?query=abcd"
        text = "\ufeff" + "界" * 139 + "👩🏽‍💻\r\n---\r\n" + url + "\r\nhi\r\n"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "posts.txt"
            path.write_bytes(text.encode("utf-8"))
            result = run_cli(b"", str(path))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(result.stdout, b"Post 1  280/280  OK\nPost 2  26/280  OK\n")

    def test_empty_or_invalid_post_fails(self):
        for data in (b"", b" \t", b"---\na", b"a\n---", b"a\n---\n---\nb", b"a\n---\n \t\n---\nb"):
            with self.subTest(data=data):
                result = run_cli(data)
                self.assertEqual(result.returncode, 1)
                self.assertIn(b"EMPTY", result.stdout)
        result = run_cli("a\ufeffb".encode("utf-8"))
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"INVALID", result.stdout)


if __name__ == "__main__":
    unittest.main()
