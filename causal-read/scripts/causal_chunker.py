#!/usr/bin/env python3
"""Serve a document one chunk at a time, in order, without showing what comes later.

Python 3.9+, standard library only. PDFs also need pdftotext (Poppler).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

MIN_MAX_WORDS = 50
MAX_INCLUDES = 500  # files that include each other many times over would never finish
MAX_INCLUDE_DEPTH = 50  # avoid Python recursion errors on deeply nested include chains

OK, INVALID, NOT_FOUND, UNREADABLE = 0, 2, 3, 4

CONVERT_FIRST = {
    ".html", ".htm", ".xhtml", ".docx", ".doc", ".odt", ".rtf", ".epub", ".pptx", ".ipynb",
}


class ChunkerError(Exception):
    def __init__(self, exit_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.code = code


@dataclass
class Block:
    """A paragraph, list, table, code block, diff hunk or heading, with its original whitespace."""

    text: str
    label: str = ""  # set when the block starts a new section or page
    heading: bool = False  # headings travel with the block that follows them
    new_section: bool = False  # force a chunk boundary before this block
    by_line: bool = False  # cut tables, code and diffs between lines first


@dataclass
class Chunk:
    label: str
    text: str
    words: int
    continues: bool  # the chunk stops partway through a paragraph, list, table or hunk


# --- Counting and splitting ---------------------------------------------------------------

_CJK = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
# Chinese and Japanese characters count as one word each. Longer runs without spaces (Thai, URLs,
# minified code) count as one word per 16 characters, so no script can hide a whole text in one word.
_WORD = re.compile(rf"[{_CJK}]|[^\s{_CJK}]{{1,16}}")
_WORD_WITH_SPACE = re.compile(rf"\s*(?:[{_CJK}]|[^\s{_CJK}]{{1,16}})\s*")
_LINE = re.compile(r"[^\n]*\n|[^\n]+")
_LIST_ITEM = re.compile(r"(?m)^(?=[ \t]*(?:[-*+]|\d+[.)])[ \t])")
_SENTENCE_END = re.compile(r"[.!?…।؟۔][\"'”’»)\]*_`]*\s+|[。！？][」』”’）]*\s*")
_ABBREVIATION = re.compile(
    r"(?:^|[\s(\[~])(?:e\.g|i\.e|etc|cf|vs|al|approx|figs?|eqs?|secs?|refs?|tab|no|dr|mrs?|ms|prof|st|(?-i:[A-Z]))\.$",
    re.IGNORECASE,
)


def count_words(text: str) -> int:
    return len(_WORD.findall(text))


def default_max_words(total: int) -> int:
    """Short drafts get small chunks, so a term and its later definition rarely arrive together.
    Long documents get bigger ones, so a read stays near 20 to 30 calls."""
    return min(max(total // 20, 120), 700)


def _lines(text: str) -> list[str]:
    return _LINE.findall(text)


def _list_items(text: str) -> list[str]:
    return [part for part in _LIST_ITEM.split(text) if part]


def _sentences(text: str) -> list[str]:
    out, start = [], 0
    for match in _SENTENCE_END.finditer(text):
        following = text[match.end() : match.end() + 8].lstrip("\"'“‘([*_`$")
        if following[:1].islower():
            continue
        if _ABBREVIATION.search(text[max(0, match.start() - 8) : match.start() + 1]):
            continue
        out.append(text[start : match.end()])
        start = match.end()
    if text[start:]:
        out.append(text[start:])
    return out


def _words(text: str) -> list[str]:
    return _WORD_WITH_SPACE.findall(text)


def split_block(block: Block, limit: int) -> list[str]:
    """Cut a block at the most natural boundary that fits. The pieces always join back exactly."""
    levels: list[Callable[[str], list[str]]] = [_list_items, _sentences, _words]
    if block.by_line:
        levels = [_lines, _sentences, _words]
    pieces = [block.text]
    for level in levels:
        if all(count_words(piece) <= limit for piece in pieces):
            break
        pieces = [
            part
            for piece in pieces
            for part in (level(piece) if count_words(piece) > limit else [piece])
        ]
    return pieces


def pack(blocks: list[Block], max_words: int) -> list[Chunk]:
    chunks: list[Chunk] = []
    uses: Counter[str] = Counter()
    buffer, words = "", 0
    lead = ""  # headings waiting for the text they introduce
    lead_label = ""
    label = chunk_label = "Opening"

    def flush(continues: bool = False) -> None:
        nonlocal buffer, words
        if buffer.strip():
            uses[chunk_label] += 1
            part = uses[chunk_label]
            name = chunk_label if part == 1 else f"{chunk_label} (part {part})"
            chunks.append(Chunk(name, buffer.strip("\n"), words, continues))
        buffer, words = "", 0

    def add(piece: str, piece_label: str = "") -> None:
        nonlocal buffer, words, chunk_label
        if not buffer:
            chunk_label = piece_label or label
        buffer += piece
        words += count_words(piece)

    def flush_lead() -> None:
        nonlocal lead, lead_label
        if not lead:
            return
        if buffer and words + count_words(lead) > max_words:
            flush()
        for i, piece in enumerate(split_block(Block(lead, by_line=True), max_words)):
            if buffer and words + count_words(piece) > max_words:
                flush(continues=i > 0)
            add(piece, lead_label)
        flush()
        lead = ""
        lead_label = ""

    for block in blocks:
        if block.new_section:
            flush()
        label = block.label or label
        if block.heading:
            if lead and count_words(lead) + count_words(block.text) > max_words:
                flush_lead()
            if not lead:
                lead_label = label
            lead += block.text
            continue
        lead_words = count_words(lead)
        if lead and lead_words >= max_words:
            flush_lead()
            lead_words = 0
        if words + lead_words + count_words(block.text) <= max_words:
            pieces = [block.text]
        elif lead_words + count_words(block.text) <= max_words:
            flush()  # the paragraph fits whole in a chunk of its own
            pieces = [block.text]
        else:
            pieces = split_block(block, max(max_words - lead_words, max_words // 2))
        if lead and lead_words + count_words(pieces[0]) > max_words:
            flush_lead()
        pieces[0] = lead + pieces[0]
        lead = ""
        lead_label = ""
        for i, piece in enumerate(pieces):
            if buffer and words + count_words(piece) > max_words:
                flush(continues=i > 0)
            add(piece)
    flush_lead()
    flush()
    return chunks


# --- Formats ------------------------------------------------------------------------------


def _paragraphs(text: str, label: str = "") -> list[Block]:
    blocks = [Block(part) for part in re.findall(r"(?s).+?(?:\n[ \t]*(?:\n[ \t]*)+|\Z)", text) if part.strip()]
    if blocks:
        blocks[0].label = label
    return blocks


# Every line must look like metadata. Prose between two horizontal rules is part of the text.
_META_LINE = r"(?:\w[\w.-]*[ \t]*[:=].*|[ \t]+\S.*|- .*|#.*|\[.*|[\]}].*|[ \t]*)\n"
_FRONTMATTER = re.compile(
    rf"\A(---|\+\+\+)[ \t]*\n((?:(?:#.*|[ \t]*)\n)*\w[\w.-]*[ \t]*[:=].*\n(?:{_META_LINE})*?)(?:\1|\.\.\.)[ \t]*(?:\n|\Z)"
)
_MD_PROTECT = (
    r"(?P<fence>^[ \t]*(?:(?:[-*+]|\d+[.)])[ \t]+|>[ \t]*)*(?P<mark>`{3,}(?=[^`\n]*\n)|~{3,})[^\n]*\n.*?(?:^[ \t>]*(?P=mark)[`~]*[ \t]*$|\Z))"
    r"|(?P<indent>(?:\A|\n[ \t]*\n)(?:(?: {4}|\t)[^\n]*(?:\n|\Z))+)"
    r"|(?P<code>(?<!`)(?P<tick>`+)(?!`)(?:(?!\n[ \t]*\n).)+?(?<!`)(?P=tick)(?!`))"
)
_HIDDEN_MD = re.compile(
    _MD_PROTECT + r"|^[ \t]*<!--(?:(?!-->).)*-->[ \t]*\n|<!--.*?-->",
    re.DOTALL | re.MULTILINE,
)
_HIDDEN_MDX = re.compile(
    _MD_PROTECT
    + r"|^[ \t]*(?:<!--(?:(?!-->).)*-->|\{/\*(?:(?!\*/\}).)*\*/\})[ \t]*\n"
    r"|<!--.*?-->|\{/\*.*?\*/\}",
    re.DOTALL | re.MULTILINE,
)
_FENCE = re.compile(r"^[ \t]*(?:(?:[-*+]|\d+[.)])[ \t]+|>[ \t]*)*(`{3,}|~{3,})(.*)$")
_ATX = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_SETEXT = re.compile(r"\A {0,3}(?![ >]|[-*+][ \t]|\d+[.)][ \t])[^\n]+\n {0,3}(?:=+|-{3,})[ \t]*\n*\Z")


_TITLE = re.compile(r"(?m)^title[ \t]*[:=][ \t]*(.*\n(?:[ \t]+\S.*\n|[ \t]*\n)*)")
_QUOTED = re.compile(r"\"((?:[^\"\\]|\\.)*)\"|'((?:[^']|'')*)'")
_ESM = re.compile(
    r"import\s+(?:[\"'*{]|(?:type\s+)?[\w$]+\s*(?:,|\bfrom\b))"
    r"|export\s+(?:default\b|const\b|let\b|var\b|function\b|async\s+function\b|class\b|type\b|interface\b|enum\b|declare\b|\*|\{)"
)
_JS_TOKEN = re.compile(
    r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'"
    r"|(?:(?<=[=(,:?+{\[\w])|(?<=[=(,:?+{\[] )|(?<==>)|(?<==> ))`(?:[^`\\]|\\.)*`"  # a template string
    r"|`(?:(?!\n[ \t]*\n)(?:[^`\\]|\\.))*`"  # any other backtick pair must close in its own paragraph
    r"|//[^\n]*|/\*.*?\*/|[{(\[\])}]|\n(?=[ \t]*\n|\#{1,6}[ \t])",
    re.DOTALL,
)


def _frontmatter_title(meta: str) -> str:
    """Return the title on one line, without quotes or YAML comments."""
    found = _TITLE.search(meta)
    value = found.group(1).strip() if found else ""
    if re.match(r"[>|][-+\d]*[ \t]*(?:#.*)?(?:\n|\Z)", value):
        return " ".join(value.split("\n", 1)[1].split()) if "\n" in value else ""
    quoted = _QUOTED.match(value)
    if quoted:
        double, single = quoted.groups()
        value = re.sub(r"\\([\"\\])", r"\1", double) if double is not None else single.replace("''", "'")
    else:
        value = re.sub(r"(?m)(?:^|[ \t])#.*", "", value)
    return " ".join(value.split())


def _drop_mdx_code(blocks: list[Block], notes: list[str]) -> list[Block]:
    """Drop import and export statements, including ones with blank lines inside."""
    shown: list[Block] = []
    i = 0
    while i < len(blocks):
        if not _ESM.match(blocks[i].text):
            shown.append(blocks[i])
            i += 1
            continue
        rest = "".join(block.text for block in blocks[i:])
        depth, end = 0, len(rest)
        for token in _JS_TOKEN.finditer(rest):
            if token.group(0) in tuple("{(["):
                depth += 1
            elif token.group(0) in tuple("})]"):
                depth -= 1
            elif depth <= 0 and not token.group(0).strip():
                end = token.start()
                break
        if depth > 0:
            notes.append("Could not find the end of some export code, so part of it may show.")
            end = 1  # advance past only the first block so remaining document text is preserved
        position = 0
        while i < len(blocks) and position < end:
            position += len(blocks[i].text)
            i += 1
    if len(shown) < len(blocks):
        notes.append("Left out import and export code, which readers do not see.")
    return shown


def parse_markdown(text: str, notes: list[str], mdx: bool = False) -> list[Block]:
    front = _FRONTMATTER.match(text)
    title = ""
    if front:
        text = text[front.end() :]
        notes.append("Left out the frontmatter, which readers do not see.")
        title = _frontmatter_title(front.group(2))

    hidden = 0

    def drop_comment(match: re.Match[str]) -> str:
        nonlocal hidden
        if match.group("fence") or match.group("indent") or match.group("code"):
            return match.group(0)
        hidden += 1
        return ""

    pattern = _HIDDEN_MDX if mdx else _HIDDEN_MD
    text = pattern.sub(drop_comment, text)
    if hidden:
        notes.append(f"Left out {hidden} hidden comment(s), which readers do not see.")
    if title and not text.lstrip().startswith("# "):
        text = f"# {title}\n\n" + text.lstrip("\n")

    blocks: list[Block] = []
    current: Block | None = None
    closed = False  # current block has ended and is only collecting blank lines
    fence = ""
    for line in _lines(text):
        if fence and current:
            current.text += line
            if re.match(rf"^[ \t>]*{re.escape(fence)}[`~]*[ \t]*$", line):
                fence = ""
            continue
        if not line.strip():
            if current:
                current.text += line
                closed = True
            continue
        atx = _ATX.match(line)
        if current is None or closed or atx:
            current = Block("")
            blocks.append(current)
            closed = False
        current.text += line
        if atx:
            current.heading = closed = True
            current.new_section = len(atx.group(1)) <= 3
            current.label = atx.group(2)[:60] if current.new_section else ""
            continue
        opening = _FENCE.match(line)
        if opening and not (opening.group(1)[0] == "`" and "`" in opening.group(2)):
            fence = opening.group(1)
            current.by_line = True
        elif line.lstrip().startswith("|"):
            current.by_line = True
    for block in blocks:
        if not block.heading and not block.by_line and _SETEXT.match(block.text):
            block.heading = block.new_section = True
            block.label = block.text.splitlines()[0].strip()[:60]
    return _drop_mdx_code(blocks, notes) if mdx else blocks


def parse_literal(text: str) -> list[Block]:
    """Split at '#' to '###' lines and return everything else untouched."""
    parts = [part for part in re.split(r"(?m)^(?=#{1,3}[ \t]+\S)", text) if part.strip()]
    return [Block(part, part.splitlines()[0].lstrip("# ")[:60], new_section=True) for part in parts]


_TEX_SKIP = re.compile(
    r"(?P<literal>\\(?:verb\*?|lstinline(?:\[[^\]]*\])?)(?P<bar>[^\w\s*{\[]).*?(?P=bar)"  # inline \verb or \lstinline
    r"|\\begin\{(?P<env>(?:verbatim|lstlisting|minted)\*?)\}(?:.*?(?P<end>\\end\{(?P=env)\})|(?<=verbatim\}).*|(?<=verbatim\*\}).*|))"  # verbatim environments
    r"|(?P<comment>%.*|\\begin\{comment\}.*?\\end\{comment\})"  # line and single-line block comments
    r"|\\(?:url|href|path)\{[^}]*\}"  # keep % inside URLs/paths
    r"|\\."  # keep escaped \%
)
_TEX_IF = re.compile(r"\\(?:if(?!f\b)[a-zA-Z@]*|else|fi)(?![a-zA-Z@])")
_TEX_FI = re.compile(r"\\fi(?![a-zA-Z@])")
_TEX_INPUT = re.compile(r"\\(?:input|include|subfile)[ \t]*\{([^}]+)\}|\\(?:sub)?import\{([^}]*)\}\{([^}]+)\}")
_TEX_SECTION = re.compile(
    r"^[ \t]*\\(?:(?:part|chapter|section|subsection|subsubsection)\*?(?:\[[^\]]*\])?(?=\{)|begin\{abstract\})"
)


def _keep_match(match: re.Match[str]) -> str:
    return match.group(0)


def _strip_tex_iffalse(kept: str, if_depth: int, visible_fi: int) -> tuple[str, int, int, bool]:
    """Strip \\iffalse ... (\\else ...) \\fi regions from a line, returning updated state."""
    built, pos, saw_hidden = "", 0, False
    while pos < len(kept):
        if if_depth:
            saw_hidden = True
            switch = _TEX_IF.search(kept, pos)
            if not switch:
                break
            tok = switch.group(0)
            if tok == r"\fi":
                if_depth -= 1
            elif tok == r"\else":
                if if_depth == 1:
                    if_depth = 0
                    visible_fi += 1
            else:
                if_depth += 1
            pos = switch.end()
        else:
            next_false = kept.find(r"\iffalse", pos)
            fi_match = _TEX_FI.search(kept, pos) if visible_fi else None
            next_fi = fi_match.start() if fi_match else -1
            if next_false == -1 and next_fi == -1:
                built += kept[pos:]
                break
            if next_fi != -1 and (next_false == -1 or next_fi < next_false):
                built += kept[pos:next_fi]
                visible_fi -= 1
                pos = next_fi + 3
            else:
                built += kept[pos:next_false]
                saw_hidden = True
                if_depth = 1
                pos = next_false + len(r"\iffalse")
    return built, if_depth, visible_fi, saw_hidden


def _clean_tex(text: str, hidden: list[bool], include: Callable[[re.Match[str]], str]) -> str:
    """Drop comments and expand includes, leaving verbatim examples exactly as written."""
    out: list[str] = []
    literals: list[str] = []  # verbatim text, swapped for a \0number\0 mark while the rest is processed
    closing = ""  # the \\end{...} that finishes the current verbatim or comment environment
    commented = False
    if_depth = 0  # inside \\iffalse ... \\fi
    visible_fi = 0  # pending \\fi closing a visible \\iffalse ... \\else branch
    for line in _lines(text):
        whole_line = not closing
        if closing:
            inside, end, line = line.partition(closing)
            if not commented:
                literals.append(inside + end)
                out.append(f"\0{len(literals) - 1}\0")
            if not end:
                continue
            after_comment, closing, commented = commented, "", False
            if after_comment and not line.strip():
                continue
        opened = ("", "")  # the mark and the \\end{...} of a verbatim block that continues on the next line

        def mark(match: re.Match[str]) -> str:
            nonlocal opened
            if match.group("comment"):
                hidden.append(True)
                return ""
            if not match.group("literal"):
                return match.group(0)
            literals.append(match.group(0))
            name = f"\0{len(literals) - 1}\0"
            if match.group("env") and not match.group("end"):
                opened = (name, rf"\end{{{match.group('env')}}}")
            return name

        kept = _TEX_SKIP.sub(mark, line)
        if whole_line and line.strip() and not kept.strip():
            continue  # a comment-only line is not a paragraph break
        if if_depth or visible_fi or r"\iffalse" in kept:
            built, if_depth, visible_fi, saw_hidden = _strip_tex_iffalse(kept, if_depth, visible_fi)
            if saw_hidden:
                hidden.append(True)
            if not built.strip():
                continue
            kept = built
        if r"\begin{comment}" in kept:
            hidden.append(True)
            closing, commented = r"\end{comment}", True
            kept = kept.partition(r"\begin{comment}")[0]
            if not kept.strip():
                continue
            kept += "\n"
        if opened[0] and opened[0] in kept:
            closing = opened[1]
        out.append(_TEX_INPUT.sub(include, kept))
    return re.sub(r"\0(\d+)\0", lambda match: literals[int(match.group(1))], "".join(out))


def _braced(text: str, start: int) -> tuple[str, int]:
    """Return the contents of the {...} group opening at start, and the index just past it."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] in "{}":
            backslashes = 0
            j = i - 1
            while j >= start and text[j] == "\\":
                backslashes += 1
                j -= 1
            if backslashes % 2 == 0:
                depth += 1 if text[i] == "{" else -1
                if depth == 0:
                    return text[start + 1 : i], i + 1
    return text[start + 1 :], len(text)


def _join_section_titles(body: str) -> str:
    """Put a section title that is spread over several lines on one line."""
    out, position = [], 0
    for match in re.finditer(r"(?m)^[ \t]*\\(?:part|chapter|(?:sub)*section)\*?(?:\[[^\]]*\])?(?=\{)", body):
        title, end = _braced(body, match.end())
        if match.start() < position or "\n" not in title or re.search(r"\n[ \t]*\n", title):
            continue
        out += [body[position : match.end()], "{", " ".join(title.split()), "}"]
        position = end
    return "".join(out) + body[position:]


def _tex_body(text: str) -> str:
    start = re.search(r"(?m)^[^%\n]*\\begin\{document\}", text)
    body = text[start.end() :] if start else text
    ends = list(re.finditer(r"(?m)^[^%\n]*?(?=\\end\{document\})", body))
    return body[: ends[-1].end()] if ends else body  # the last one: an example may quote it earlier


def parse_latex(path: Path, text: str, notes: list[str]) -> list[Block]:
    root = path.resolve().parent
    hidden: list[bool] = []
    missing: list[str] = []
    expanded = 0

    def expand(text: str, folder: Path, open_files: tuple[Path, ...]) -> str:
        def include(match: re.Match[str]) -> str:
            nonlocal expanded
            name = match.group(1) or f"{match.group(2)}/{match.group(3)}"
            name = name.strip().strip('"')
            bases = (folder, root) if match.group(0).startswith(r"\subimport") else (root, folder)
            for base in bases:
                for candidate in (base / f"{name}.tex", base / name):
                    found = candidate.resolve()
                    # Stay inside the paper's folder: a downloaded paper must not pull in other files.
                    if root not in found.parents or found.suffix not in {".tex", ".ltx"}:
                        continue
                    if (
                        found.is_file()
                        and found not in open_files
                        and expanded < MAX_INCLUDES
                        and len(open_files) < MAX_INCLUDE_DEPTH
                    ):
                        expanded += 1
                        cleaned_sub = _clean_tex(read_text(found), hidden, _keep_match)
                        return expand(_tex_body(cleaned_sub), found.parent, open_files + (found,))
            missing.append(name)
            return "[text missing here: this included file could not be read]"

        return _clean_tex(text, hidden, include)

    cleaned = _clean_tex(text, hidden, _keep_match)
    has_doc = bool(re.search(r"(?m)^[^%\n]*\\begin\{document\}", cleaned))
    body = expand(_tex_body(cleaned), root, (path.resolve(),))
    if hidden:
        notes.append("Left out LaTeX comments, which readers do not see.")
    if missing:
        notes.append(f"{len(missing)} included file(s) could not be read. Prefer the compiled PDF.")

    blocks: list[Block] = []
    preamble = cleaned.split(r"\begin{document}", 1)[0] if has_doc else ""
    title = re.search(r"\\title(?:\[[^\]]*\])?(?=\{)", preamble)
    if title:
        name, _ = _braced(preamble, title.end())
        blocks.append(Block(f"\\title{{{name}}}\n\n", " ".join(name.split())[:60], heading=True, new_section=True))

    body = re.sub(r"(?m)^[ \t]*\\maketitle[ \t]*\n?", "", body)
    body = _join_section_titles(body)
    current: Block | None = None
    closed = False
    for line in _lines(body):
        if not line.strip():
            if current:
                current.text += line
                closed = True
            continue
        section = _TEX_SECTION.match(line)
        if current is None or closed or section:
            current = Block("")
            blocks.append(current)
            closed = False
        current.text += line
        if section:
            name, end = ("Abstract", section.end())
            if not section.group(0).endswith("{abstract}"):
                name, end = _braced(line, section.end())
            current.new_section = True
            current.label = name.strip()[:60]
            current.heading = closed = not re.sub(r"\\label\{[^}]*\}", "", line[end:]).strip()
        elif r"\begin{" in line and r"\begin{abstract}" not in line:
            current.by_line = True
    return blocks


_HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_diff(text: str) -> list[Block]:
    lines = _lines(text)
    blocks: list[Block] = []
    current = Block("", "Commit message", by_line=True)
    has_hunk = False
    rem_old = rem_new = 0
    is_git = any(line.startswith("diff --git ") for line in lines)
    for i, line in enumerate(lines):
        name = ""
        in_hunk = rem_old > 0 or rem_new > 0
        if is_git:
            header = re.match(r'diff --git "?a/(.+?)"? "?b/(.+?)"?\s*$', line)
            if header:
                name = header.group(2)
            elif line.startswith("diff --git "):
                name = line.split()[-1]
        elif (
            not in_hunk
            and line.startswith("--- ")
            and i + 2 < len(lines)
            and lines[i + 1].startswith("+++ ")
            and _HUNK_HEADER.match(lines[i + 2])
        ):
            old, new = (hdr[4:].split("\t")[0].strip() for hdr in lines[i : i + 2])
            name = re.sub(r"^[ab]/", "", old if new == "/dev/null" else new)
        hunk = None if (name or in_hunk) else _HUNK_HEADER.match(line)
        if name:
            blocks.append(current)
            current = Block("", name[:60], new_section=True, by_line=True)
            has_hunk = False
            rem_old = rem_new = 0
        elif hunk:
            if has_hunk:
                blocks.append(current)
                current = Block("", by_line=True)
            has_hunk = True
            rem_old = int(hunk.group(2)) if hunk.group(2) is not None else 1
            rem_new = int(hunk.group(4)) if hunk.group(4) is not None else 1
        elif in_hunk:
            if line.startswith("-"):
                rem_old = max(0, rem_old - 1)
            elif line.startswith("+"):
                rem_new = max(0, rem_new - 1)
            elif not line.startswith("\\"):
                rem_old = max(0, rem_old - 1)
                rem_new = max(0, rem_new - 1)
        current.text += line
    blocks.append(current)
    return [block for block in blocks if block.text.strip()]


def parse_pdf(path: Path, notes: list[str]) -> list[Block]:
    pdftotext = shutil.which("pdftotext")
    if not pdftotext:
        raise ChunkerError(
            UNREADABLE,
            "MISSING_TOOL",
            "PDFs need pdftotext. Install Poppler (brew install poppler, or apt install poppler-utils).",
        )
    run = subprocess.run(
        [pdftotext, "-enc", "UTF-8", str(path.resolve()), "-"], capture_output=True, check=False
    )
    if run.returncode:
        detail = run.stderr.decode("utf-8", "replace").strip()[:200]
        raise ChunkerError(UNREADABLE, "UNREADABLE", f"pdftotext could not read this PDF: {detail}")
    pages = run.stdout.decode("utf-8", "replace").split("\f")
    if pages and not pages[-1]:
        pages = pages[:-1]
    blank_pages = sum(1 for page in pages if not page.strip())
    if blank_pages and blank_pages < len(pages):
        notes.append(f"{blank_pages} PDF page(s) had no extractable text (possibly scanned or figure-only).")
    blocks = [
        block
        for number, page in enumerate(pages, 1)
        for block in _paragraphs(re.sub(rf"\n\s*{number}\s*\Z", "", page).rstrip() + "\n\n", f"Page {number}")
    ]
    # Extracted text has no heading markup. Keep short unpunctuated lines with the paragraph they precede.
    for i, block in enumerate(blocks):
        if count_words(block.text) < 20:
            continue
        for previous in reversed(blocks[max(0, i - 3) : i]):
            if count_words(previous.text) > 10 or previous.text.rstrip()[-1] in ".,;:!?":
                break
            previous.heading = True
    return blocks


def read_text(path: Path, *, shorten_data_urls: bool = True) -> str:
    raw = path.read_bytes()
    encoding = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    if encoding != "utf-16" and b"\0" in raw[:8192]:
        raise ChunkerError(UNREADABLE, "UNSUPPORTED", "This looks like a binary file, not text.")
    text = raw.decode(encoding, "replace").replace("\r\n", "\n").replace("\r", "\n")
    if shorten_data_urls:
        text = re.sub(r"(data:[\w/+.-]+;base64,)[A-Za-z0-9+/=]{100,}", r"\1[embedded data]", text)
    return text


def load_blocks(path: Path) -> tuple[str, list[Block], list[str]]:
    if not path.is_file():
        raise ChunkerError(NOT_FOUND, "NOT_FOUND", f"No file at {path}")
    suffix = path.suffix.lower()
    if suffix in CONVERT_FIRST:
        raise ChunkerError(
            UNREADABLE,
            "UNSUPPORTED",
            f"Convert {suffix} to Markdown first, without printing it: pandoc INPUT -t gfm -o OUTPUT.md",
        )
    notes: list[str] = []
    if suffix == ".pdf":
        return "pdf", parse_pdf(path, notes), notes
    text = read_text(path)
    is_commit = bool(re.match(r"(?:commit|From) [0-9a-f]{7,}", text)) and "\ndiff --git " in text
    if suffix in {".diff", ".patch"} or text.startswith("diff --git ") or is_commit:
        return "diff", parse_diff(text), notes
    if suffix in {".tex", ".ltx"}:
        return "latex", parse_latex(path, text, notes), notes
    if suffix in {".md", ".mdx", ".markdown"}:
        return "markdown", parse_markdown(text, notes, mdx=suffix == ".mdx"), notes
    return "text", _paragraphs(text, "Text"), notes


def load_chunks(path: Path, max_words: int | None = None) -> tuple[str, list[Chunk], list[str]]:
    kind, blocks, notes = load_blocks(path)
    chunks = pack(blocks, max_words or default_max_words(sum(count_words(block.text) for block in blocks)))
    if not chunks:
        hint = " It may be a scan that needs OCR." if kind == "pdf" else ""
        raise ChunkerError(UNREADABLE, "EMPTY", f"No readable text in {path.name}.{hint}")
    return kind, chunks, notes


# --- Command line -------------------------------------------------------------------------


def tokens(chunks: list[Chunk]) -> list[str]:
    """One token per chunk. Fetching chunk n + 1 requires the token printed with chunk n."""
    document = hashlib.sha256("\0".join(chunk.text for chunk in chunks).encode()).hexdigest()
    return [hashlib.sha256(f"{document}:{i}".encode()).hexdigest()[:10] for i in range(len(chunks))]


def cmd_next(args: argparse.Namespace) -> str:
    kind, chunks, notes = load_chunks(Path(args.file), args.max_words)
    issued = tokens(chunks)
    index = 0
    if args.after is not None:
        if args.after not in issued:
            raise ChunkerError(
                INVALID,
                "BAD_TOKEN",
                "This token does not match. Use the 'next' value from the previous chunk, with the same "
                "file and --max-words. If the file changed, start the read again without --after.",
            )
        index = issued.index(args.after) + 1
        if index == len(chunks):
            raise ChunkerError(INVALID, "END", "That was the last chunk.")
    chunk = chunks[index]
    header = {
        "ok": True,
        "chunk": index + 1,
        "of": len(chunks),
        "label": chunk.label,
        "words": chunk.words,
        "continues": chunk.continues,
        "next": issued[index] if index + 1 < len(chunks) else None,
    }
    if index == 0:
        header["format"] = kind
        if notes:
            header["notes"] = notes
    return json.dumps(header, ensure_ascii=False) + "\n\n" + chunk.text


def cmd_chunk(args: argparse.Namespace) -> str:
    path = Path(args.file)
    if not path.is_file():
        raise ChunkerError(NOT_FOUND, "NOT_FOUND", f"No file at {path}")
    chunks = pack(parse_literal(read_text(path, shorten_data_urls=False)), args.max_words or 350)
    if not chunks:
        raise ChunkerError(UNREADABLE, "EMPTY", f"No readable text in {path.name}.")
    if not 1 <= args.index <= len(chunks):
        raise ChunkerError(INVALID, "OUT_OF_RANGE", f"--index must be between 1 and {len(chunks)}.")
    chunk = chunks[args.index - 1]
    return json.dumps(
        {
            "ok": True,
            "op": "chunk",
            "index": args.index,
            "total_chunks": len(chunks),
            "label": chunk.label,
            "words": chunk.words,
            "has_next": args.index < len(chunks),
            "text": chunk.text,
        },
        ensure_ascii=False,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="causal_chunker.py",
        description="Serve a document one chunk at a time, in order, without showing what comes later.",
        epilog="Reads Markdown, LaTeX, PDF, diffs and plain text. "
        "Exit codes: 0 ok, 2 bad argument, 3 file not found, 4 file cannot be read.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, run, summary in (
        ("next", cmd_next, "print the first chunk, or the one after --after TOKEN (use this to read)"),
        ("chunk", cmd_chunk, "for scripts, not for reading: split at headings and print one part as JSON, unchanged"),
    ):
        command = commands.add_parser(name, help=summary, description=summary)
        command.add_argument("file")
        command.add_argument("--max-words", type=int, help="largest chunk (default: chosen from the length)")
        command.set_defaults(run=run)
        if name == "next":
            command.add_argument("--after", metavar="TOKEN", help="the 'next' value from the previous chunk")
        if name == "chunk":
            command.add_argument("--index", type=int, required=True, help="chunk number, starting at 1")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        if args.max_words is not None and args.max_words < MIN_MAX_WORDS:
            raise ChunkerError(INVALID, "INVALID_ARG", f"--max-words must be at least {MIN_MAX_WORDS}.")
        print(args.run(args))
    except (ChunkerError, OSError) as exc:
        code = exc.code if isinstance(exc, ChunkerError) else "UNREADABLE"
        print(json.dumps({"ok": False, "error": {"code": code, "message": str(exc)}}, ensure_ascii=False))
        return exc.exit_code if isinstance(exc, ChunkerError) else UNREADABLE
    return OK


if __name__ == "__main__":
    raise SystemExit(main())
