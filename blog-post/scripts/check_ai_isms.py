#!/usr/bin/env python3
"""Deterministic AI-ism linter for technical prose (stdlib only).

    python3 check_ai_isms.py post.md essay.html sections/*.tex
    pbpaste | python3 check_ai_isms.py - --format txt

Exit 1 on any `error` (or any `warn` with --strict), 2 on usage error, else 0.
Never linted: code, URLs, math, <style>/<script>/<pre>/<svg>, frontmatter, LaTeX commands
and comments, quotes, HTML elements with an ignored class (cz-txt, ai-lint-ignore, verbatim),
and text from `<!-- ai-lint-ignore -->` to `<!-- /ai-lint-ignore -->` (`%` in LaTeX) or EOF.
"""
import argparse
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

PARA = "\u00b6"  # block-boundary sentinel: sentence rules never span unrelated blocks
A = "['\u2019]"  # straight or curly apostrophe

DASH = re.compile(
    r"[\u2014\u2015]|&(?:mdash|#8212|#x2014);|(?<=\w)---(?=\w)"
    r"|(?<=[\w.,;:!?)\]\"'\u2019\u201d*_])[ \t]+-{2,3}\s+(?=[\w(\[\"'\u201c\u2018*_])"
)
SLOP = re.compile(r"\b(?:" + "|".join(f"(?:{p})" for p in rf"""
delv(?:e|es|ed|ing)\s+(?:into|deeper)
tapestry
testament\s+to
paradigm\s+shift
game[- ]chang(?:er|ers|ing)
groundbreaking|seamlessly|effortlessly|meticulous(?:ly)?|paramount|multifaceted
pivotal(?!\s+(?:quantit|statistic))
(?:crucially|notably|remarkably)\b
underscor(?:e|es|ed|ing)\s+(?:the|that|how|why|its|our|a|an|this|these)\b
(?:unlock|unleash|harness)(?:es|s|ed|ing)?\s+(?:(?:the|its|their|your|full|true)\s+){{0,2}}(?:potential|power)\b
ever-(?:evolving|changing)|rapidly\s+evolving\s+(?:landscape|world|field)
in\s+today{A}s\s+(?:[\w-]+\s+){{0,3}}(?:world|era|age|landscape)
in\s+the\s+(?:realm|world)\s+of
navigat(?:e|es|ed|ing)\s+the\s+(?:complexit\w+|landscape|world|nuances)
(?:intricate|rich|delicate)\s+(?:interplay|tapestry|dance)\b
it(?:{A}s|\s+is)\s+(?:worth|important\s+to)\s+(?:noting|note|mention(?:ing)?|remember(?:ing)?)\b
let{A}s\s+(?:dive|delve|unpack|break\s+(?:it|this|that)\s+down)\b
in\s+this\s+(?:blog\s+)?(?:post|article|essay|piece),?\s+(?:we|i)(?:{A}ll|\s+will)\s+(?:explore|dive|delve|unpack)
here{A}s\s+the\s+(?:thing|kicker|twist)\b
let\s+that\s+sink\s+in|read\s+that\s+again
without\s+further\s+ado|buckle\s+up|look\s+no\s+further
tak(?:e|es|ing)\s+[\w ]{{1,30}}?\s+to\s+the\s+next\s+level|supercharg(?:e|es|ed|ing)\b|revolutioniz(?:e|es|ed|ing)\b
imagine\s+a\s+world\s+where
whether\s+you{A}re\s+an?\s+[\w -]{{1,40}}\s+or\s+an?\s
stark\s+reminder|serves?\s+as\s+a\s+(?:reminder|testament)
as\s+an\s+ai\s+(?:language\s+)?model|i\s+hope\s+this\s+helps|great\s+question!|i{A}d\s+be\s+happy\s+to\s+help
""".split("\n")[1:-1]) + ")", re.I)

NEG = rf"(?:is|was|are|were|does|do|did)(?:n{A}t|\s+not)|{A}s\s+not"
# (level, id, regex, min hits before reporting, message): errors fail the run, warns advise.
RULES = [
    ("error", "em-dash", DASH, 1, "em dash is banned: use a period, colon, comma, or parentheses"),
    ("error", "slop", SLOP, 1, "LLM cliche: cut it or say the specific thing"),
    ("warn", "antithesis", re.compile(
        rf"\b(?:{NEG})\b[^.!?{PARA}]{{1,90}}[.!?][\s{PARA}]+"
        rf"(?:It|That|This|They)(?:{A}s|{A}re|\s+is|\s+was|\s+are|\s+were)\b"
        rf"|\bnot\s+(?:just\s+|merely\s+|only\s+|about\s+)?[^.,;:!?{PARA}]{{1,60}}[,;]\s+"
        rf"(?:it|that|this)(?:{A}s|\s+is|\s+was)\b",
        re.I), 2, "'not X, it's Y' cadence repeated: state Y directly"),
    ("warn", "self-answer", re.compile(
        rf"\?\s+(?:Because|Simple\b|Not\s+quite|Not\s+exactly|The\s+answer)\b"
        rf"|(?<=[.!?:{PARA}]\s)(?:The|And|So|But)\s+(?:[\w'\u2019-]+\s+){{0,2}}[\w'\u2019-]+\?\s+(?=[A-Z])"),
        1, "self-answered rhetorical question: make the claim"),
    ("warn", "filler", re.compile(
        rf"(?:(?<=[.!?:{PARA}]\s)|^\s*)(?:Moreover|Furthermore|Additionally|Ultimately|Overall|Naturally|Conversely"
        rf"|In\s+(?:conclusion|summary|essence|short|other\s+words)|That\s+said|Simply\s+put|At\s+its\s+core"
        rf"|At\s+the\s+end\s+of\s+the\s+day|Needless\s+to\s+say|When\s+it\s+comes\s+to|Importantly|Interestingly),?\s",
        re.M), 3, "filler transition overused: delete it or name the actual link"),
    ("warn", "stock-frame", re.compile(
        rf"\b(?:why\s+(?:it|this|that)\s+matters|key\s+takeaways?|the\s+bottom\s+line"
        rf"|the\s+real\s+(?:\w+\s+)?(?:question|problem|story|issue|split|lesson|answer)"
        rf"|plays?\s+a\s+(?:crucial|pivotal|vital)\s+role|shed(?:s|ding)?\s+light\s+on)\b", re.I),
        1, "stock frame: replace with the specific claim"),
    ("warn", "spaced-en-dash", re.compile(r"(?<=[A-Za-z,.)\"\u201d])[ \t]+\u2013\s+(?=[A-Za-z(\"\u201c])"),
        1, "spaced en dash used as an em dash: restructure the sentence"),
]
PET = re.compile(r"\b(actually|genuinely|truly|really|literally|honestly|incredibly|simply|cleanly|deeply"
                 r"|fundamentally|essentially|ultimately|completely)\b", re.I)
PET_MIN, PET_PER_1K = 4, 1.0      # one adverb this often, and denser than this per 1k words
BOLD_MIN, BOLD_SHARE = 4, 0.6     # bold-lead-in bullets: count, and share of all bullets

SKIP_TAGS = set("style script pre code svg math blockquote kbd samp var textarea template".split())
INLINE = set("a b i em strong span sup sub u s small mark abbr cite q time del ins wbr".split())
VOID = set("br img hr input meta link source area base col embed track".split())


def blank(m):
    """Replace a match with whitespace, keeping newlines so line numbers survive."""
    return re.sub(r"[^\n]", " ", m.group(0) if hasattr(m, "group") else m)


class HtmlProse(HTMLParser):
    """Collect prose into `out`, padded with newlines so it keeps the source's line numbers."""
    def __init__(self, ignore_classes):
        super().__init__(convert_charrefs=True)
        self.doc, self.out, self.nl = SimpleNamespace(headers=[], bold_bullets=[], bullets=0), [], 0
        self.ignore, self.skip, self.depth = ignore_classes, None, 0
        self.header, self.li_fresh = None, False

    def emit(self, s):
        gap = self.getpos()[0] - 1 - self.nl
        self.out.append("\n" * max(gap, 0) + s)
        self.nl += max(gap, 0) + s.count("\n")

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self.skip:
            self.depth += tag == self.skip
            return
        if tag in SKIP_TAGS or self.ignore & set((attrs.get("class") or "").split()):
            if tag not in VOID:
                self.skip, self.depth = tag, 1
            return self.emit(" ")
        if tag not in INLINE:
            self.emit(f" {PARA} ")
        if re.fullmatch(r"h[1-6]", tag):
            self.header = [self.getpos()[0], ""]
        if tag == "li":
            self.doc.bullets, self.li_fresh = self.doc.bullets + 1, True
        elif tag in ("strong", "b") and self.li_fresh:
            self.doc.bold_bullets.append(self.getpos()[0])
            self.li_fresh = False
        described = tag == "meta" and "description" in (attrs.get("name") or attrs.get("property") or "")
        if tag == "img" or described:
            self.emit((attrs.get("content" if described else "alt") or "").replace("\n", " "))

    def handle_endtag(self, tag):
        if self.skip:
            self.depth -= tag == self.skip
            if self.depth <= 0:
                self.skip = None
            return
        if self.header and re.fullmatch(r"h[1-6]", tag):
            self.doc.headers.append(tuple(self.header))
            self.header = None
        if tag not in INLINE:
            self.emit(f" {PARA} ")

    def handle_data(self, data):
        if not self.skip:
            self.li_fresh = self.li_fresh and not data.strip()
            if self.header:
                self.header[1] += data
            self.emit(data)


def strip_markup(src, fmt):
    """Markdown, plain text, and LaTeX: blank non-prose in place with regexes."""
    doc, S, M = SimpleNamespace(headers=[], bold_bullets=[], bullets=0), re.S, re.M
    if fmt == "tex":
        src = src.replace("\\textemdash", "\u2014").replace("\\%", "  ")
        envs = (r"verbatim\*?|lstlisting|minted|equation\*?|align\*?|gather\*?|multline\*?|eqnarray\*?"
                r"|displaymath|math|tikzpicture|quote|quotation|thebibliography")
        args = (r"cite\w*|[cC]?ref|eqref|autoref|label|input|include\w*|url|href|texttt|bibliography\w*"
                r"|usepackage|documentclass|begin|end|newcommand|def")
        subs = [(r"%.*", 0), (rf"\\begin\{{({envs})\}}.*?\\end\{{\1\}}", S),
                (r"\$\$.*?\$\$|\\\[.*?\\\]|\\\(.*?\\\)|(?<!\\)\$[^$\n]+\$", S), (r"\\verb\*?(\W).*?\1", 0),
                (rf"\\(?:{args})\*?(?:\[[^\]]*\])*\{{[^{{}}]*\}}", 0)]
        head, bullet = r"\\(?:sub)*section\*?\{([^{}]*)\}", r"\\item\s+(\\textbf\{)?"
    else:
        subs = [(r"\A---\n.*?\n---[ \t]*\n", S)] if fmt == "md" else []
        subs += [(r"^[ \t]*(```|~~~)[^\n]*\n.*?^[ \t]*\1[^\n]*$", S | M), (r"<!--.*?-->", S),
                 (r"<(style|script|pre|code|svg|blockquote)\b.*?</\1\s*>", S | re.I), (r"^[ \t]*>.*", M),
                 (r"`[^`\n]+`", 0), (r"\$\$.*?\$\$|\\\[.*?\\\]|\\\(.*?\\\)", S),
                 (r"(?<![\\\w$])\$(?=\S)[^$\n]+(?<=\S)\$(?!\w)", 0),
                 (r"\]\([^)\s]*\)|(?:https?://|www\.)\S+", 0), (r"</?[a-zA-Z][^<>]*>", 0)]
        head, bullet = r"^#{1,6}[ \t]+(.*)", r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+(\*\*|__)?"
    for pattern, flags in subs:
        src = re.sub(pattern, blank, src, flags=flags)
    for m in re.finditer(head, src, M):
        doc.headers.append((src.count("\n", 0, m.start()) + 1, m.group(1)))
    for m in re.finditer(bullet, src, M):
        doc.bullets += 1
        if m.group(1):
            doc.bold_bullets.append(src.count("\n", 0, m.start()) + 1)
    if fmt == "tex":
        src = re.sub(r"\\[a-zA-Z@]+\*?", blank, src)
    src = re.sub(r"^(#{1,6}[ \t].*)$", rf"\1 {PARA}", src, flags=M)
    return doc, re.sub(r"\n[ \t]*\n", f"\n{PARA}\n", src)


def lint(src, fmt, ignore_classes):
    """Yield (line, level, rule, message, excerpt)."""
    src = src.replace("\r\n", "\n")
    src = re.sub(r"((?:<!--|%)[ \t]*)(ai-lint-ignore\b.*?(?:/ai-lint-ignore\b|\Z))",
                 lambda m: m.group(1) + blank(m.group(2)), src, flags=re.S)
    if fmt == "html":
        parser = HtmlProse(ignore_classes)
        parser.feed(src)
        parser.close()
        doc, text = parser.doc, "".join(parser.out)
    else:
        doc, text = strip_markup(src, fmt)
    for level, rule, regex, min_hits, message in RULES:
        found = list(regex.finditer(text))
        for m in found if len(found) >= min_hits else []:
            lo, hi = max(0, m.start() - 25), min(len(text), m.end() + 25)
            excerpt = " ".join(text[lo:hi].replace(PARA, " ").split())
            yield text.count("\n", 0, m.start()) + 1, level, rule, message, excerpt
    for line, title in doc.headers:
        if title.strip().endswith("?"):
            yield line, "warn", "question-header", "rhetorical question header: state the finding", " ".join(title.split())
    words = max(1, len(re.findall(r"\b\w+\b", text)))
    pets = {}
    for m in PET.finditer(text):
        pets.setdefault(m.group(1).lower(), []).append(text.count("\n", 0, m.start()) + 1)
    for word, lines in pets.items():
        if len(lines) >= PET_MIN and len(lines) * 1000 / words > PET_PER_1K:
            message = f"'{word}' x{len(lines)} on lines {lines}: keep the one that earns it"
            yield lines[0], "warn", "pet-adverb", message, ""
    bold = doc.bold_bullets
    if len(bold) >= BOLD_MIN and len(bold) >= BOLD_SHARE * doc.bullets:
        message = f"{len(bold)}/{doc.bullets} bullets open with a bold lead-in: vary or drop the bold"
        yield bold[0], "warn", "bold-bullets", message, ""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="files to lint, or - for stdin")
    ap.add_argument("--format", choices=["auto", "md", "html", "tex", "txt"], default="auto")
    ap.add_argument("--ignore-class", action="append", default=[], help="extra HTML class holding verbatim text")
    ap.add_argument("--strict", action="store_true", help="warnings also fail")
    args = ap.parse_args()
    classes = {"cz-txt", "ai-lint-ignore", "verbatim", *args.ignore_class}
    by_ext = {".html": "html", ".htm": "html", ".tex": "tex", ".md": "md", ".mdx": "md", ".markdown": "md"}
    counts = {"error": 0, "warn": 0}
    for name in args.files:
        try:
            src = sys.stdin.read() if name == "-" else Path(name).read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            ap.error(str(exc))
        fmt = args.format if args.format != "auto" else by_ext.get(Path(name).suffix.lower(), "txt")
        for line, level, rule, message, excerpt in sorted(lint(src, fmt, classes)):
            counts[level] += 1
            where = "<stdin>" if name == "-" else name
            print(f"{where}:{line}: {level}[{rule}]: {message}" + (f" | {excerpt}" if excerpt else ""))
    print(f"{counts['error']} error(s), {counts['warn']} warning(s)", file=sys.stderr)
    return int(bool(counts["error"] or (args.strict and counts["warn"])))


if __name__ == "__main__":
    sys.exit(main())
