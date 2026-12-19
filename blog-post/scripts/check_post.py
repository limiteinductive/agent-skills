#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["markdown-it-py==4.3.0", "mdurl==0.1.2"]
# ///
"""Check a Markdown draft locally. Exit 1 for errors, 0 for warnings or a clean draft.

    python3 scripts/check_post.py path/to/draft.md
    uv run --offline --script scripts/check_post.py path/to/draft.md

Python uses an installed markdown-it-py or falls back to the offline uv cache.
To provision an empty cache separately, run `uv run --script scripts/check_post.py --help`.
"""

import argparse
import os
from pathlib import Path
import re
import sys
from urllib.parse import unquote


MARKER = re.compile(r"\b(?:TODO|FIXME|TBD|TK|TKTK)\b")
# Bare names such as example.org and notes.md are ambiguous. Only assume a
# file for familiar extensions. An explicit ./ prefix removes the ambiguity.
FILE_TYPES = set("""
    md mdx markdown txt rst html htm pdf doc docx ppt pptx xls xlsx epub
    csv tsv json jsonl yaml yml xml parquet zip gz tar tgz py js ts ipynb
    png jpg jpeg gif svg webp avif tif tiff ico bmp heic mp3 wav mp4 webm mov
""".split())


def local_file(target, image):
    if re.match(r"^(?:[a-z][\w.+-]*:|/)", target, re.I):
        return None
    path = unquote(re.split(r"[?#]", target, 1)[0])
    if not path or path.startswith("/") or path.endswith("/"):
        return None
    first, slash, _ = path.partition("/")
    if re.fullmatch(r"(?:[\w-]+\.)+[a-z]{2,}", first, re.I):
        if slash or first.rsplit(".", 1)[1].lower() not in FILE_TYPES:
            return None
    if image or Path(path).suffix:
        return Path(path)
    return None


def inspect_tokens(tokens, line, root):
    for token in tokens:
        kind = token.type
        if kind == "text" or (kind.startswith("html_") and token.content.startswith("<!--")):
            prose = re.sub(r"(?:https?://|www\.)\S+", "", token.content)
            for match in MARKER.finditer(prose):
                yield line + prose.count("\n", 0, match.start()), "error", f"unresolved {match[0]}"
        elif kind in ("image", "link_open"):
            image = kind == "image"
            target = token.attrs["src" if image else "href"]
            if image and not token.content.strip():
                yield line, "warning", f"missing image description for {target}"
            path = local_file(target, image)
            if path and not (root / path).is_file():
                label = "image" if image else "file"
                yield line, "error", f"missing {label} {path}"
            if token.children:
                yield from inspect_tokens(token.children, line, root)
        line += token.content.count("\n") + (kind in ("softbreak", "hardbreak"))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("draft", type=Path)
    draft = parser.parse_args().draft
    try:
        source = draft.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        parser.error(str(exc))

    try:
        from markdown_it import MarkdownIt
    except ModuleNotFoundError:
        try:
            os.execvp("uv", ["uv", "run", "--offline", "--script", __file__, *sys.argv[1:]])
        except FileNotFoundError:
            parser.error("install markdown-it-py or use uv (see --help)")

    failed = False
    for block in MarkdownIt("commonmark").parse(source):
        if block.type in ("inline", "html_block"):
            for line, level, message in inspect_tokens(block.children or [block], block.map[0] + 1, draft.parent):
                print(f"{draft}:{line}: {level}: {message}")
                failed |= level == "error"
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
