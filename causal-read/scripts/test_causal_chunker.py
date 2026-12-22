#!/usr/bin/env python3
"""Tests for causal_chunker.py. Run: python3 -m unittest discover -s scripts"""

from __future__ import annotations

import contextlib
import json
import shutil
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest import mock

import causal_chunker as cc


class ChunkerTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, name: str, text: str) -> Path:
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def chunks(self, name: str, text: str, max_words: int = 350) -> list[cc.Chunk]:
        return cc.load_chunks(self.write(name, text), max_words)[1]

    def cli(self, *args: object) -> tuple[int, str]:
        out = StringIO()
        with contextlib.redirect_stdout(out):
            code = cc.main([str(arg) for arg in args])
        return code, out.getvalue()

    def read(self, *args: object) -> tuple[dict, str]:
        code, out = self.cli("next", *args)
        self.assertEqual(code, 0, out)
        header, _, text = out.partition("\n\n")
        return json.loads(header), text.rstrip("\n")

    def error(self, *args: object) -> tuple[int, str]:
        code, out = self.cli(*args)
        return code, json.loads(out)["error"]["code"]


class ReadingOrder(ChunkerTest):
    DOC = "# Intro\n\nFirst part.\n\n## Method\n\nSecret ending.\n"

    def test_reads_to_the_end_with_tokens(self) -> None:
        path = self.write("a.md", self.DOC)
        first, text = self.read(path)
        self.assertEqual((first["chunk"], first["of"], text), (1, 2, "# Intro\n\nFirst part."))
        last, text = self.read(path, "--after", first["next"])
        self.assertEqual(text, "## Method\n\nSecret ending.")
        self.assertIsNone(last["next"])

    def test_nothing_later_is_revealed(self) -> None:
        path = self.write("a.md", self.DOC)
        for command in (("next", path), ("chunk", path, "--index", 1)):
            _, out = self.cli(*command)
            self.assertNotIn("Method", out)
            self.assertNotIn("Secret", out)

    def test_cannot_skip_ahead_or_continue_after_an_edit(self) -> None:
        path = self.write("a.md", self.DOC)
        token = self.read(path)[0]["next"]
        self.assertEqual(self.error("next", path, "--after", "2"), (2, "BAD_TOKEN"))
        self.assertEqual(self.error("next", path, "--after", ""), (2, "BAD_TOKEN"))
        self.write("a.md", self.DOC + "\nNew text.\n")
        self.assertEqual(self.error("next", path, "--after", token), (2, "BAD_TOKEN"))


class Splitting(ChunkerTest):
    def test_long_blocks_keep_their_lines(self) -> None:
        table = "| a | b |\n|---|---|\n" + "".join(f"| row {i} | value {i} |\n" for i in range(200))
        code = "```python\n" + "".join(f"x{i} = f({i}, y)\n\n" for i in range(300)) + "```\n"
        items = "".join(f"- item {i} has a few words in it\n" for i in range(100))
        for name, body in (("table", table), ("code", code), ("list", items)):
            with self.subTest(name):
                chunks = self.chunks("a.md", f"# T\n\n{body}")
                self.assertGreater(len(chunks), 1)
                self.assertTrue(all(chunk.words <= 350 for chunk in chunks))
                got = [line for chunk in chunks for line in chunk.text.splitlines() if line.strip()]
                want = [line for line in f"# T\n\n{body}".splitlines() if line.strip()]
                self.assertEqual(got, want)
                self.assertEqual([c.continues for c in chunks], [True] * (len(chunks) - 1) + [False])

    def test_prose_is_cut_between_sentences(self) -> None:
        text = " ".join(f"Sentence {i} cites Fig. 3 and Smith et al. (2024) once." for i in range(100))
        for chunk in self.chunks("a.md", f"# T\n\n{text}\n"):
            self.assertTrue(chunk.text.rstrip().endswith("once."), chunk.text[-40:])

    def test_a_paragraph_that_fits_is_never_cut(self) -> None:
        para = "word " * 199 + "end."
        chunks = self.chunks("a.txt", "\n\n".join([para] * 3))
        self.assertEqual([chunk.text for chunk in chunks], [para] * 3)
        self.assertFalse(any(chunk.continues for chunk in chunks))

    def test_one_endless_sentence_still_respects_the_limit(self) -> None:
        chunks = self.chunks("a.md", "# T\n\n" + "word " * 180, max_words=50)
        self.assertTrue(all(chunk.words <= 50 for chunk in chunks))
        self.assertEqual(sum(chunk.words for chunk in chunks), 182)

    def test_consecutive_headings_respect_the_limit(self) -> None:
        text = "".join(f"## Heading {i}\n\n" for i in range(30)) + "Final sentence.\n"
        chunks = self.chunks("a.md", text, max_words=50)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(chunk.words <= 50 for chunk in chunks), [c.words for c in chunks])
        self.assertEqual(chunks[0].label, "Heading 0")

    def test_text_without_spaces_is_chunked(self) -> None:
        chunks = self.chunks("a.md", "これは長い文章です。" * 200)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(chunk.text.endswith("。") for chunk in chunks))
        for text in ("เราไปโรงเรียน" * 5000, "x" * 100_000):
            chunks = self.chunks("a.md", text)
            self.assertEqual("".join(chunk.text for chunk in chunks), text)
            self.assertLess(max(len(chunk.text) for chunk in chunks), 8000)

    def test_chunk_size_follows_length(self) -> None:
        self.assertEqual([cc.default_max_words(n) for n in (80, 800, 7000, 50_000)], [120, 120, 350, 700])
        sections = "".join(f"# Part {i}\n\n" + "One sentence here. " * 200 + "\n\n" for i in range(20))
        path = self.write("a.md", sections)
        self.assertLess(len(cc.load_chunks(path)[1]), 25)


class Markdown(ChunkerTest):
    def test_headings_stay_with_their_text(self) -> None:
        for body in ("Body.", "word " * 349 + "end."):
            with self.subTest(words=len(body.split())):
                chunks = self.chunks("a.md", f"# Title\n\n## Part\n\n#### Detail\n\n{body}\n")
                self.assertIn("#### Detail\n\n" + body[:4], chunks[0].text)
                self.assertEqual(chunks[0].label, "Part")

    def test_comment_in_code_is_not_a_heading(self) -> None:
        text = "# Setup\n\n```bash\n# build\nmake\n\n# run\nmake run\n```\n\nDone.\n"
        self.assertEqual([chunk.text for chunk in self.chunks("a.md", text)], [text.strip()])

    def test_underlined_headings_start_sections(self) -> None:
        chunks = self.chunks("a.md", "Title\n=====\n\nOne.\n\nMethod\n------\n\nTwo.\n")
        self.assertEqual([chunk.label for chunk in chunks], ["Title", "Method"])

    def test_text_readers_never_see_is_left_out(self) -> None:
        path = self.write(
            "a.md",
            "---\ntitle: My post\ndescription: SPOILER\n---\n\nHi. <!-- SPOILER\n\nmore -->\n\n"
            "`<!-- shown -->`\n\n```html\n<!-- also shown -->\n```\n",
        )
        header, text = self.read(path)
        self.assertNotIn("SPOILER", text)
        self.assertTrue(text.startswith("# My post\n\nHi."))
        self.assertIn("<!-- shown -->", text)
        self.assertIn("<!-- also shown -->", text)
        self.assertEqual(len(header["notes"]), 2)

    def test_an_opening_between_rules_is_kept(self) -> None:
        for opening in ("---\n\nWhy: the backups failed.\n\nWe lost a week.\n\n---\n", "---\nWhy: it broke.\nWe lost a week.\n---\n"):
            header, text = self.read(self.write("a.md", opening + "\nHow to restore them.\n"))
            self.assertIn("We lost a week.", text)
            self.assertNotIn("notes", header)

    def test_real_frontmatter_is_recognized(self) -> None:
        for meta in (
            "---\ntitle: A\ntags:\n  - x\n- y\n\n# note\nsummary: >\n  SPOILER\n---\n",
            "---\n# leading comment\n\ntitle: A\ndescription: SPOILER\n---\n",
            "---\n\ntitle: A\ndescription: SPOILER\n---\n",
            '+++\ntitle = "A"\n[extra]\nx = 1\n+++\n',
        ):
            _, text = self.read(self.write("a.md", meta + "Body.\n"))
            self.assertEqual(text, "# A\n\nBody.", meta)

    def test_mdx_code_is_left_out(self) -> None:
        text = (
            'import X from "x"\nexport const answer = "Butler"\n\n# Who?\n\n'
            "Guess. {/* Butler */}\n\nimports are fun\n\n"
            "export-only mode is faster.\n\nimport the backup into the new cluster.\n"
        )
        (chunk,) = self.chunks("a.mdx", text)
        self.assertNotIn("Butler", chunk.text)
        self.assertIn("imports are fun", chunk.text)
        self.assertIn("export-only mode is faster.", chunk.text)
        self.assertIn("import the backup into the new cluster.", chunk.text)

    def test_jsx_comment_and_indented_code_kept_in_plain_markdown(self) -> None:
        text = "# Intro\n\nJSX syntax: {/* kept in md */}\n\n    <!-- kept in indented code -->\n    x = 1\n"
        (chunk,) = self.chunks("a.md", text)
        self.assertIn("{/* kept in md */}", chunk.text)
        self.assertIn("<!-- kept in indented code -->", chunk.text)

    def test_frontmatter_title_not_duplicated_after_comment_and_empty_block_scalars_ignored(self) -> None:
        _, text = self.read(self.write("a.md", "---\ntitle: My Title\n---\n\n<!-- note -->\n\n# My Title\n\nBody.\n"))
        self.assertEqual(text, "# My Title\n\nBody.")
        for scalar in ("|", ">"):
            _, text = self.read(self.write("b.md", f"---\ntitle: {scalar}\nauthor: A\n---\n\nBody.\n"))
            self.assertEqual(text, "Body.", scalar)

    def test_mdx_code_with_blank_lines_is_left_out(self) -> None:
        cases = (
            'export const meta = {\n  title: "Who? }",\n\n  answer: "Butler"\n}\n\n',
            "export const a = `\n\nButler\n\n`\n\n",
            'import {\n  a,\n\n  Butler,\n} from "x"\n\n',
        )
        for code in cases:
            header, text = self.read(self.write("a.mdx", code + "Guess.\n\nMore.\n"))
            self.assertEqual((text, len(header["notes"])), ("Guess.\n\nMore.", 1), code)

    def test_unfinished_mdx_code_does_not_hide_the_text(self) -> None:
        header, text = self.read(self.write("a.mdx", "export const a = {\n\nGuess.\n"))
        self.assertEqual(text, "Guess.")
        self.assertIn("may show", header["notes"][0])

    def test_mdx_code_does_not_hide_what_follows(self) -> None:
        for code in ('import { A } from "./a"\n', "export const Key = () => <kbd>`</kbd>\n\n"):
            text = "# Start\nFirst.\n\nPress `esc` now."
            self.assertEqual(self.chunks("a.mdx", code + text)[0].text, text)

    def test_frontmatter_check_is_fast(self) -> None:
        text = "---\na: 1\n" + "- : x\n" * 60 + "Body.\n"
        self.assertIn("Body.", self.chunks("a.md", text)[0].text)

    def test_comment_after_inline_backticks_is_left_out(self) -> None:
        text = "Write it like\n```foo ` bar``` here.\n\n<!-- SPOILER -->\n\nNext.\n"
        self.assertNotIn("SPOILER", self.chunks("a.md", text)[0].text)

    def test_frontmatter_titles(self) -> None:
        cases = {
            ">-\n  Why Readers\n  Quit": "Why Readers Quit",
            "Who? # Butler": "Who?",
            "Who\n  did it?": "Who did it?",
            "C# tips": "C# tips",
            '"Issue #4: \\"Who?\\"" # Butler': 'Issue #4: "Who?"',
            "'It''s # fine'": "It's # fine",
        }
        for title, shown in cases.items():
            _, text = self.read(self.write("a.md", f"---\ntitle: {title}\ndate: 2026\n---\n\nHi.\n"))
            self.assertEqual(text, f"# {shown}\n\nHi.")

    def test_removing_a_comment_does_not_split_a_table(self) -> None:
        table = "| a | b |\n|---|---|\n| 1 | 2 |\n<!-- | 3 | 4 | -->\n| 5 | 6 |\n"
        (chunk,) = self.chunks("a.md", table)
        self.assertEqual(chunk.text, "| a | b |\n|---|---|\n| 1 | 2 |\n| 5 | 6 |")

    def test_comment_in_a_quoted_code_block_is_kept(self) -> None:
        for text in ("> ~~~html\n> <!-- keep me -->\n> ~~~", ">~~~\n> <!-- keep me -->\n>~~~"):
            self.assertEqual(self.chunks("a.md", text)[0].text, text)

    def test_lists_quotes_and_signoffs_are_not_headings(self) -> None:
        for text in ("- one bullet\n---", "> a quote\n---", "Shipping today.\n--"):
            chunks = self.chunks("a.md", f"Start.\n\n{text}\n\nEnd.\n")
            self.assertEqual(len(chunks), 1, text)


class Latex(ChunkerTest):
    def test_included_files_are_read_in_place(self) -> None:
        self.write("sections/intro.tex", "\\section{Intro}\nHello.\n\\input{sections/more}\n")
        self.write("sections/more.tex", "Nested.\n")
        path = self.write(
            "main.tex",
            "\\title{A {Nested} Title}\n\\begin{document}\n\\maketitle\n\\begin{abstract}\nAbs.\n"
            "\\end{abstract}\n\\input{sections/intro}\n\\end{document}\nIGNORED",
        )
        _, chunks, notes = cc.load_chunks(path)
        self.assertEqual([chunk.label for chunk in chunks], ["Abstract", "Intro"])
        self.assertIn("A {Nested} Title", chunks[0].text)
        self.assertIn("Hello.\nNested.", chunks[1].text)
        self.assertEqual(notes, [])

    def test_missing_circular_or_outside_files_are_reported(self) -> None:
        self.write("secret.tex", "SECRET")
        self.write("paper/loop.tex", "\\input{loop}")
        path = self.write("paper/main.tex", "Hi.\n\\input{gone}\n\\input{../secret}\n\\input{loop}\n")
        _, chunks, notes = cc.load_chunks(path)
        self.assertNotIn("SECRET", chunks[0].text)
        self.assertEqual(chunks[0].text.count("[text missing here"), 3)
        self.assertIn("3 included file(s)", notes[0])

    def test_author_comments_are_left_out(self) -> None:
        text = (
            "% SPOILER\nUp 5\\% today. % SPOILER\n% SPOILER\nSee \\url{http://a.b/%20c}.\n"
            "\\begin{comment}\nSPOILER\n\\end{comment}\n\\begin{verbatim}\n% shown\n\\end{verbatim}\n"
        )
        (chunk,) = self.chunks("a.tex", text)
        self.assertNotIn("SPOILER", chunk.text)
        self.assertIn("Up 5\\% today. \nSee \\url{http://a.b/%20c}.", chunk.text)
        self.assertIn("% shown", chunk.text)

    def test_verbatim_examples_are_not_expanded(self) -> None:
        self.write("solution.tex", "The butler did it.\n")
        text = "\\begin{verbatim}\n\\input{solution}\n% kept\n\\end{verbatim}\n\\section{Answer}\n\\input{solution}\n"
        first, last = self.chunks("a.tex", text)
        self.assertIn("\\input{solution}\n% kept", first.text)
        self.assertNotIn("butler", first.text)
        self.assertIn("butler", last.text)

    def test_inline_verbatim_is_literal(self) -> None:
        self.write("answer.tex", "Butler.\n")
        cases = {
            "\\begin{verbatim}100%\\end{verbatim}\n% Butler\nGuess.": "\\begin{verbatim}100%\\end{verbatim}\nGuess.",
            "\\begin{verbatim}\n5%\n\\end{verbatim} % Butler\nGuess.": "\\begin{verbatim}\n5%\n\\end{verbatim} \nGuess.",
            "\\verb|\\begin{verbatim}|\n% Butler\nGuess.": "\\verb|\\begin{verbatim}|\nGuess.",
            "\\verb|\\iffalse| \\verb+\\begin{comment}+\nGuess.": "\\verb|\\iffalse| \\verb+\\begin{comment}+\nGuess.",
            "\\verb|\\input{answer}|\nGuess.": "\\verb|\\input{answer}|\nGuess.",
        }
        for text, shown in cases.items():
            self.assertEqual(self.chunks("a.tex", text)[0].text, shown)

    def test_quoted_end_of_document_does_not_cut_the_paper(self) -> None:
        text = "\\begin{document}\nHi.\n\\begin{verbatim}\n\\end{document}\n\\end{verbatim}\nMore.\n\\end{document}\nNo.\n"
        (chunk,) = self.chunks("a.tex", text)
        self.assertTrue(chunk.text.endswith("More."))

    def test_repeated_includes_stop(self) -> None:
        for i in range(8):
            self.write(f"f{i}.tex", f"Text.\n\\input{{f{i + 1}}}\n" * 6)
        self.write("f8.tex", "End.\n")
        _, _, notes = cc.load_chunks(self.write("a.tex", "\\input{f0}\n"))
        self.assertIn("could not be read", notes[0])

    def test_title_over_several_lines(self) -> None:
        for title in ("Long Title", "Long \\emph{Title}"):
            text = "One.\n\\section{\n  " + title.replace(" ", "\n  ") + "\n}\nTwo.\n"
            self.assertEqual([chunk.label for chunk in self.chunks("a.tex", text)], ["Opening", title])

    def test_unclosed_section_title_keeps_the_text(self) -> None:
        self.assertIn("Two.", self.chunks("a.tex", "\\section{Oops\n\nOne.\n\nTwo.\n")[0].text)

    def test_prose_after_an_equation_is_cut_between_sentences(self) -> None:
        text = "The loss:\n\\begin{equation}\nL = x^2\n\\end{equation}\nwhere " + "we solve for x. In short, it works. " * 60
        chunks = self.chunks("a.tex", text, max_words=60)
        self.assertTrue(all(chunk.text.rstrip().endswith((".", "x.")) for chunk in chunks))

    def test_hidden_blocks_end_where_they_should(self) -> None:
        cases = {
            "% \\begin{verbatim}\n% SPOILER\nHi.\n": "Hi.",
            "% \\begin{document}\n% SPOILER\nHi.\n": "Hi.",
            "\\begin{comment} SPOILER \\end{comment}\nHi.\n": "Hi.",
            "Hi. \\begin{comment} SPOILER\nSPOILER\n\\end{comment}\nBye.\n": "Hi. \nBye.",
            "\\begin{lstlisting}[language=C] % SPOILER\nx\n\\end{lstlisting}\n": "\\begin{lstlisting}[language=C] \nx\n\\end{lstlisting}",
            "\\iffalse\nSPOILER\n\\ifx\\a\\b SPOILER \\fi\nSPOILER\n\\fi\nHi $a \\iff b$.\n": "Hi $a \\iff b$.",
            "\\iffalse SPOILER \\else Visible.\\fi\n": "Visible.",
            "\\iffalse SPOILER \\else Keep \\fi@foo ok.\\fi\n": "Keep \\fi@foo ok.",
            "\\iffalse A \\fi Show \\iffalse B \\fi End.\n": "Show  End.",
            "\\documentclass{article}\n\\iffalse\n\\begin{document}\nFAKE\n\\end{document}\n\\fi\n\\begin{document}\nREAL\n\\end{document}\n": "REAL",
            "\\documentclass{article}\n\\begin{comment}\n\\begin{document}\nFAKE\n\\end{document}\n\\end{comment}\n\\begin{document}\nREAL\n\\end{document}\n": "REAL",
        }
        for text, shown in cases.items():
            header, got = self.read(self.write("a.tex", text))
            self.assertEqual((got.strip(), len(header["notes"])), (shown, 1), text)

    def test_escaped_backslash_before_brace_and_nested_subimport(self) -> None:
        text = "\\begin{document}\n\\section{Line\\\\}\nBody.\n\\section[abstract]{Results}\nData.\n\\end{document}\n"
        first, second = self.chunks("a.tex", text)
        self.assertEqual(first.label, "Line\\\\")
        self.assertIn("\nBody.", first.text)
        self.assertEqual(second.label, "Results")

        self.write("sub/shared.tex", "ROOT_WRONG\n")
        self.write("chapters/sub/shared.tex", "LOCAL_RIGHT\n")
        self.write("chapters/ch1.tex", "\\subimport{sub}{shared}\n")
        main = self.write("main.tex", "\\begin{document}\n\\subimport{chapters}{ch1}\n\\end{document}\n")
        _, chunks, _ = cc.load_chunks(main)
        self.assertEqual(chunks[0].text.strip(), "LOCAL_RIGHT")

    def test_deep_include_chain_stops_without_recursion_error(self) -> None:
        for i in range(60):
            self.write(f"d{i}.tex", f"\\input{{d{i + 1}}}\n")
        self.write("d60.tex", "Bottom.\n")
        _, _, notes = cc.load_chunks(self.write("deep.tex", "\\input{d0}\n"))
        self.assertIn("could not be read", notes[0])


class Diffs(ChunkerTest):
    def test_long_new_file_keeps_its_lines(self) -> None:
        text = "diff --git a/n.py b/n.py\n--- /dev/null\n+++ b/n.py\n@@ -0,0 +1,300 @@\n"
        text += "".join(f"+    x{i} = f(a, b)\n \n" for i in range(150))
        chunks = self.chunks("a.diff", text)
        self.assertGreater(len(chunks), 1)
        self.assertEqual("\n".join(chunk.text for chunk in chunks), text.rstrip("\n"))

    def test_small_hunks_share_a_chunk_but_files_do_not(self) -> None:
        hunk = "@@ -1 +1 @@\n--- old\n+new\n"
        git = "".join(f"diff --git a/{f} b/{f}\n--- a/{f}\n+++ b/{f}\n{hunk * 3}" for f in ("a.py", "b.py"))
        plain = "".join(f"--- a/{f}\n+++ b/{f}\n{hunk * 3}" for f in ("a.py", "b.py"))
        for text in (git, plain):
            chunks = self.chunks("a.patch", text)
            self.assertEqual([chunk.label for chunk in chunks], ["a.py", "b.py"])


    def test_labels_for_deleted_and_quoted_files(self) -> None:
        plain = "--- a/old.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n"
        quoted = 'diff --git "a/my dir/f.py" "b/my dir/f.py"\n@@ -1 +1 @@\n--- sql comment\n+++ x\n@@ -9 +9 @@\n-a\n'
        renamed = "diff --git a/old.py b/new.py\nrename from old.py\nrename to new.py\n"
        hunk_like = "--- a/f.txt\n+++ b/f.txt\n@@ -1,3 +1,3 @@\n--- fake old\n+++ fake new\n@@ -1 +1 @@\n-real\n+next\n"
        self.assertEqual([chunk.label for chunk in self.chunks("a.diff", plain)], ["old.py"])
        self.assertEqual([chunk.label for chunk in self.chunks("a.diff", quoted)], ["my dir/f.py"])
        self.assertEqual([chunk.label for chunk in self.chunks("a.diff", renamed)], ["new.py"])
        self.assertEqual([chunk.label for chunk in self.chunks("a.diff", hunk_like)], ["f.txt"])
        kind, chunks, _ = cc.load_chunks(self.write("a.txt", "commit 0123abcd\n\n    Fix it\n\n" + quoted))
        self.assertEqual((kind, [chunk.label for chunk in chunks]), ("diff", ["Commit message", "my dir/f.py"]))


class OtherFiles(ChunkerTest):
    @unittest.skipUnless(shutil.which("pdftotext"), "needs Poppler")
    def test_unreadable_pdf_is_an_error(self) -> None:
        self.assertEqual(self.error("next", self.write("a.pdf", "not a pdf")), (4, "UNREADABLE"))

    def test_pdf_without_poppler_explains_the_fix(self) -> None:
        with mock.patch.object(cc.shutil, "which", return_value=None):
            self.assertEqual(self.error("next", self.write("a.pdf", "")), (4, "MISSING_TOOL"))

    def pdf_chunks(self, *pages: str) -> list[cc.Chunk]:
        result = mock.Mock(returncode=0, stdout="\f".join(pages).encode(), stderr=b"")
        with mock.patch.object(cc.shutil, "which", return_value="x"), mock.patch.object(
            cc.subprocess, "run", return_value=result
        ):
            return self.chunks("a.pdf", "")

    def test_pdf_pages_flow_together(self) -> None:
        (chunk,) = self.pdf_chunks("One.\n", "Two.\n", "")
        self.assertEqual((chunk.label, chunk.text), ("Page 1", "One.\n\nTwo."))

    def test_pdf_blank_middle_page_warns(self) -> None:
        result = mock.Mock(returncode=0, stdout="One.\n\f\fThree.\n\f".encode(), stderr=b"")
        with mock.patch.object(cc.shutil, "which", return_value="x"), mock.patch.object(
            cc.subprocess, "run", return_value=result
        ):
            _, _, notes = cc.load_chunks(self.write("a.pdf", ""))
        self.assertEqual(len(notes), 1)
        self.assertIn("1 PDF page(s)", notes[0])

    def test_pdf_headings_stay_with_their_text(self) -> None:
        para = "word " * 299 + "end."
        chunks = self.pdf_chunks(f"{para}\n\n2\n\nBackground\n\n1\n", para)
        self.assertEqual([chunk.text for chunk in chunks], [para, f"2\n\nBackground\n\n{para}"])

    def test_files_that_cannot_be_read_say_so(self) -> None:
        (self.dir / "a.bin").write_bytes(b"\0\1\2")
        self.assertEqual(self.error("next", self.dir / "a.bin"), (4, "UNSUPPORTED"))
        self.assertEqual(self.error("next", self.write("a.html", "<p>Hi")), (4, "UNSUPPORTED"))
        self.assertEqual(self.error("next", self.write("a.md", "\n\n")), (4, "EMPTY"))
        self.assertEqual(self.error("next", self.dir / "gone.md"), (3, "NOT_FOUND"))

    def test_utf16_is_read(self) -> None:
        path = self.dir / "a.txt"
        path.write_bytes("Héllo.".encode("utf-16"))
        self.assertEqual(self.read(path)[1], "Héllo.")

    def test_embedded_images_are_shortened(self) -> None:
        (chunk,) = self.chunks("a.md", f"![x](data:image/png;base64,{'A' * 5000})\n")
        self.assertEqual(chunk.text, "![x](data:image/png;base64,[embedded data])")


class ScriptInterface(ChunkerTest):
    """x-reader stages posts as '# Post' sections and expects each one back unchanged."""

    def test_chunk_returns_a_section_unchanged(self) -> None:
        posts = [
            "one\n\n\ntwo\n- a\n- b",
            "https://x.com/a 🙂\n#tag",
            "三つ目。最後。",
            "a literal <!-- comment --> tag",
            f"data:image/png;base64,{'A' * 200}",
            "```\nan open fence",
            "last",
        ]
        path = self.write("body.md", "".join(f"# Post\n{post}\n\n" for post in posts))
        for i, post in enumerate(posts, 1):
            _, out = self.cli("chunk", path, "--index", i, "--max-words", 2000)
            data = json.loads(out)
            self.assertEqual((data["total_chunks"], data["text"]), (len(posts), "# Post\n" + post))
        self.assertEqual(self.error("chunk", path, "--index", 9), (2, "OUT_OF_RANGE"))
        self.assertEqual(self.error("chunk", self.write("empty.md", "  \n"), "--index", 1), (4, "EMPTY"))


if __name__ == "__main__":
    unittest.main()
