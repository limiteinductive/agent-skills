#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["twitter-text-parser==3.0.0", "setuptools<81"]
# ///
"""Check standard X post lengths locally without printing draft text."""

import argparse
import sys
import warnings
from collections.abc import Iterator
from pathlib import Path


def split_posts(text: str) -> Iterator[str]:
    """Keep empty sections and whitespace, excluding one final line ending."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = []
    for line in text.removesuffix("\n").split("\n"):
        if line == "---":
            yield "\n".join(lines)
            lines.clear()
        else:
            lines.append(line)
    yield "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "file",
        nargs="?",
        default="-",
        help="UTF-8 file (default stdin). Separate posts with a line containing exactly ---.",
    )
    args, extra = parser.parse_known_args()
    if extra:
        parser.error("expected at most one input file")

    try:
        data = sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes()
        text = data.decode("utf-8-sig")
    except (OSError, UnicodeDecodeError):
        print("Cannot read input as UTF-8.", file=sys.stderr)
        return 2

    try:
        with warnings.catch_warnings():
            # The parser imports pkg_resources to load its bundled emoji data.
            warnings.filterwarnings("ignore", message="pkg_resources is deprecated as an API")
            from twitter_text import parse_tweet
    except ImportError:
        print("Missing dependencies. Use uv run --script check_posts.py.", file=sys.stderr)
        return 2

    failed = False
    for number, post in enumerate(split_posts(text), 1):
        result = parse_tweet(post)
        if not post.strip():
            status = "EMPTY"
        elif result.weightedLength > 280:
            status = "OVER"
        else:
            status = "OK" if result.valid else "INVALID"
        print(f"Post {number}  {result.weightedLength}/280  {status}")
        failed |= status != "OK"
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
