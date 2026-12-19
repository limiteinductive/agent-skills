"""Run with python3 scripts/test_check_post.py. All drafts are temporary."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("check_post.py").resolve()


class CheckPost(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.draft = Path(tmp.name) / "post" / "draft.md"
        self.draft.parent.mkdir()

    def check(self, source, status=0):
        self.draft.write_text(source, encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "post/draft.md"],
            cwd=self.draft.parent.parent, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result.stdout

    def test_standalone_markers(self):
        output = self.check("# **TODO**\n\n[TK] and TBD\nFIXME: TKTK\n<!-- TODO -->", 1)
        self.assertEqual(output.count("error:"), 6)
        self.assertIn("draft.md:3: error: unresolved TK", output)
        self.assertIn("draft.md:5: error: unresolved TODO", output)

    def test_literals_and_substrings(self):
        self.assertEqual(self.check("""
GTK TODOs TODO_list STK2 Tk [read](https://example.com/TK)
<https://example.com/TODO> `TODO [bad](bad.md)` ``TK ` ![](bad.png)``

~~~md
TODO ![bad](gone.png)
~~~
```python
TBD [broken](missing.pdf)
```

    FIXME [broken](absent.md)
"""), "")

    def test_existing_files_are_relative_to_draft(self):
        (self.draft.parent / "plot (1).png").touch()
        (self.draft.parent.parent / "résumé.md").touch()
        self.assertEqual(self.check("""
![Plot](<plot (1).png> "caption") ![Plot](plot%20(1).png?v=2)
[résumé](../r%C3%A9sum%C3%A9.md#work)
"""), "")

    def test_broken_files_and_reference_links(self):
        (self.draft.parent / "folder.pdf").mkdir()
        output = self.check("""![Plot][p]
[notes](notes.md#start) [data](./data.custom) [folder](folder.pdf)

[p]: missing.png?raw=1
""", 1)
        self.assertIn("draft.md:1: error: missing image missing.png", output)
        for name in ("notes.md", "data.custom", "folder.pdf"):
            self.assertIn(f"draft.md:2: error: missing file {name}", output)

    def test_routes_and_domains(self):
        self.assertEqual(self.check("""
[home](/docs/file.md) [local](../about) [route](blog/entry/) [here](#post)
[host](example.org) [page](docs.example.dev/notes.pdf) [url](//example.com/a.md)
[query](?file=a.md) [mail](mailto:user@example.org) ![logo](/static/logo.png)
![plot](https://example.org/plot.png) ![pic](data:image/png;base64,abc)
"""), "")

    def test_description_is_advisory(self):
        (self.draft.parent / "plot.png").touch()
        output = self.check("![](plot.png) ![   ](https://example.org/img.jpg)")
        self.assertEqual(output.count("warning: missing image description"), 2)

    def test_description_is_prose(self):
        output = self.check("![TK `TODO`](/plot.png)", 1)
        self.assertIn("unresolved TK", output)
        self.assertNotIn("TODO", output)


if __name__ == "__main__":
    unittest.main()
