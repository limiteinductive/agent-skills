#!/usr/bin/env python3
"""Strict left-to-right chunk streamer for causal reading (prevents lookahead leakage)."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class Chunk:
    index: int
    label: str
    text: str

    @property
    def words(self) -> int:
        return len(self.text.split())


def _split_oversized_text(text: str, max_words: int) -> list[str]:
    words = text.split()
    if len(words) <= max_words:
        return [text]
    return [" ".join(words[i : i + max_words]) for i in range(0, len(words), max_words)]


def _pack_paragraphs(label_prefix: str, text: str, max_words: int) -> list[tuple[str, str]]:
    raw_paras = [p.strip() for p in re.split(r"\n\s*\n+", text.strip()) if p.strip()]
    if not raw_paras:
        return []
    paras: list[str] = []
    for p in raw_paras:
        paras.extend(_split_oversized_text(p, max_words))
    out: list[tuple[str, str]] = []
    buf: list[str] = []
    wcount = 0
    part = 1
    for p in paras:
        pw = len(p.split())
        if buf and wcount + pw > max_words:
            lbl = label_prefix if part == 1 and len(out) == 0 else f"{label_prefix} (part {part})"
            out.append((lbl, "\n\n".join(buf)))
            buf = [p]
            wcount = pw
            part += 1
        else:
            buf.append(p)
            wcount += pw
    if buf:
        lbl = label_prefix if part == 1 else f"{label_prefix} (part {part})"
        out.append((lbl, "\n\n".join(buf)))
    return out


def chunk_markdown(text: str, max_words: int) -> list[Chunk]:
    sections: list[tuple[str, list[str]]] = []
    cur_label = "Opening"
    cur_lines: list[str] = []
    for line in text.splitlines():
        m = re.match(r"^(#{1,3})\s+(.+?)\s*$", line)
        if m:
            if any(l.strip() for l in cur_lines):
                sections.append((cur_label, cur_lines))
            cur_label = m.group(2).strip()[:60]
            cur_lines = [line]
        else:
            cur_lines.append(line)
    if any(l.strip() for l in cur_lines):
        sections.append((cur_label, cur_lines))

    chunks: list[Chunk] = []
    for label, lines in sections:
        for lbl, body in _pack_paragraphs(label, "\n".join(lines), max_words):
            chunks.append(Chunk(len(chunks) + 1, lbl, body))
    return chunks


def chunk_latex(text: str, max_words: int) -> list[Chunk]:
    body = text
    if r"\begin{document}" in text:
        body = text.split(r"\begin{document}", 1)[1]
    if r"\end{document}" in body:
        body = body.split(r"\end{document}", 1)[0]

    sections: list[tuple[str, list[str]]] = []
    cur_label = "Preamble / Opening"
    cur_lines: list[str] = []
    sec_re = re.compile(r"\\(?:section|subsection|subsubsection)\*?\{([^}]*)\}|\\begin\{abstract\}")
    for line in body.splitlines():
        m = sec_re.search(line)
        if m:
            if any(l.strip() for l in cur_lines):
                sections.append((cur_label, cur_lines))
            cur_label = (m.group(1) or "Abstract").strip()[:60]
            cur_lines = [line]
        else:
            cur_lines.append(line)
    if any(l.strip() for l in cur_lines):
        sections.append((cur_label, cur_lines))

    chunks: list[Chunk] = []
    for label, lines in sections:
        for lbl, sec_text in _pack_paragraphs(label, "\n".join(lines), max_words):
            chunks.append(Chunk(len(chunks) + 1, lbl, sec_text))
    return chunks


def chunk_diff(text: str, max_words: int) -> list[Chunk]:
    hunks: list[tuple[str, list[str]]] = []
    cur_file = "diff"
    cur_label = "diff"
    cur_lines: list[str] = []
    for line in text.splitlines():
        if line.startswith("diff --git "):
            if cur_lines:
                hunks.append((cur_label, cur_lines))
            parts = line.split()
            cur_file = parts[-1].removeprefix("b/") if len(parts) >= 4 else "diff"
            cur_label = cur_file
            cur_lines = [line]
        elif line.startswith("@@ "):
            if cur_lines and any(l.startswith("@@ ") for l in cur_lines):
                hunks.append((cur_label, cur_lines))
                cur_lines = [line]
            else:
                cur_lines.append(line)
            hdr = line.split("@@", 2)[-1].strip()
            cur_label = f"{cur_file} {hdr[:40]}".strip()
        else:
            cur_lines.append(line)
    if cur_lines:
        hunks.append((cur_label, cur_lines))

    chunks: list[Chunk] = []
    for label, lines in hunks:
        body = "\n".join(lines).strip()
        if not body:
            continue
        for lbl, part_body in _pack_paragraphs(label[:60], body, max_words):
            chunks.append(Chunk(len(chunks) + 1, lbl, part_body))
    return chunks


def chunk_pdf(path: Path, max_words: int) -> list[Chunk]:
    pdftotext = shutil.which("pdftotext")
    if not pdftotext:
        raise RuntimeError("pdftotext is required to causally chunk PDFs (install poppler).")
    raw = subprocess.check_output([pdftotext, str(path), "-"], text=True, stderr=subprocess.PIPE)
    pages = [p.strip() for p in raw.split("\x0c") if p.strip()]
    chunks: list[Chunk] = []
    for i, p in enumerate(pages):
        for lbl, part_body in _pack_paragraphs(f"Page {i + 1}", p, max_words):
            chunks.append(Chunk(len(chunks) + 1, lbl, part_body))
    return chunks


def load_chunks(path: Path, max_words: int) -> tuple[str, list[Chunk]]:
    if not path.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return "pdf", chunk_pdf(path, max_words)
    text = path.read_text(encoding="utf-8", errors="replace")
    if suffix in {".diff", ".patch"} or text.startswith("diff --git "):
        return "diff", chunk_diff(text, max_words)
    if suffix == ".tex":
        return "latex", chunk_latex(text, max_words)
    if suffix in {".md", ".mdx", ".markdown"}:
        return "markdown", chunk_markdown(text, max_words)
    chunks = [Chunk(i + 1, lbl, body) for i, (lbl, body) in enumerate(_pack_paragraphs("Section", text, max_words))]
    return "text", chunks


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="causal_chunker.py", description="Causal left-to-right document chunker.")
    sub = p.add_subparsers(dest="cmd", required=True)

    pl = sub.add_parser("plan", help="Return chunk count and labels without leaking chunk text")
    pl.add_argument("file")
    pl.add_argument("--max-words", type=int, default=350)

    ch = sub.add_parser("chunk", help="Return exactly one chunk by 1-based index")
    ch.add_argument("file")
    ch.add_argument("--index", type=int, required=True)
    ch.add_argument("--max-words", type=int, default=350)

    args = p.parse_args(argv)
    if args.max_words < 50:
        print(json.dumps({"ok": False, "error": {"code": "INVALID_ARG", "message": "--max-words must be >= 50"}}))
        return 2

    try:
        fmt, chunks = load_chunks(Path(args.file), args.max_words)
    except FileNotFoundError as exc:
        print(json.dumps({"ok": False, "error": {"code": "NOT_FOUND", "message": str(exc)}}))
        return 3
    except Exception as exc:
        print(json.dumps({"ok": False, "error": {"code": "READ_ERROR", "message": str(exc)}}))
        return 2

    if args.cmd == "plan":
        out: dict[str, Any] = {
            "ok": True,
            "op": "plan",
            "file": args.file,
            "format": fmt,
            "total_chunks": len(chunks),
            "max_words": args.max_words,
        }
        print(json.dumps(out, ensure_ascii=False))
        return 0

    if args.index < 1 or args.index > len(chunks):
        print(json.dumps({
            "ok": False,
            "error": {"code": "OUT_OF_RANGE", "message": f"--index must be between 1 and {len(chunks)}."},
        }))
        return 2

    c = chunks[args.index - 1]
    print(json.dumps({
        "ok": True,
        "op": "chunk",
        "index": c.index,
        "total_chunks": len(chunks),
        "label": c.label,
        "words": c.words,
        "has_next": c.index < len(chunks),
        "text": c.text,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
