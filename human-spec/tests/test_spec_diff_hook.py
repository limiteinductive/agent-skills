import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest


SKILL = Path(__file__).resolve().parents[1]
HOOK = SKILL / "scripts" / "spec_diff_hook.py"
FILENAME = "project-notes.md"


class SpecHookTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=SKILL)
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        self.state = self.base / "snapshots"
        self.env = dict(os.environ, HUMAN_SPEC_FILENAME=FILENAME,
                        HUMAN_SPEC_STATE_DIR=str(self.state), TMPDIR=str(self.base))

    def invoke(self, **payload):
        result = subprocess.run(
            [sys.executable, "-B", str(HOOK)], cwd=self.base, env=self.env,
            input=json.dumps(payload), capture_output=True, text=True, check=True, timeout=5,
        )
        return json.loads(result.stdout)

    def write_spec(self, directory, content):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / FILENAME).write_text(content, encoding="utf-8")

    def message(self, **payload):
        return self.invoke(**payload)["injectSteps"][0]["systemMessage"]["systemMessage"]

    def test_external_cwd_uses_only_first_root(self):
        first, second, external = (self.base / name for name in ("first", "second", "external"))
        self.write_spec(first, "primary workspace")
        self.write_spec(second, "secondary workspace")
        self.write_spec(external, "external spec")
        self.write_spec(self.base, "external ancestor")
        payload = dict(conversationId="session", cwd=str(external),
                       workspacePaths=[str(first), str(second)])
        self.assertIn("primary workspace", self.message(**payload))
        (first / FILENAME).unlink()
        self.assertEqual(self.invoke(**payload), {})

    def test_deepest_root_precedes_cwd_and_bounds_ancestor_search(self):
        outer = self.base / "outer"
        inner = outer / "inner"
        child = inner / "child"
        cwd = child / "leaf"
        cwd.mkdir(parents=True)
        for path in (outer, inner, child):
            self.write_spec(path, path.name + " spec")
        payload = dict(conversationId="session", cwd=str(cwd),
                       workspacePaths=[str(outer), str(inner)])
        self.assertIn("inner spec", self.message(**payload))
        (inner / FILENAME).unlink()
        self.assertIn("child spec", self.message(**payload))
        (child / FILENAME).unlink()
        self.assertEqual(self.invoke(**payload), {})

    def test_cwd_without_declared_roots(self):
        cwd = self.base / "project"
        self.write_spec(cwd, "cwd spec")
        self.write_spec(self.base, "ancestor spec")
        self.assertIn("cwd spec", self.message(conversationId="session", cwd=str(cwd)))
        (cwd / FILENAME).unlink()
        self.assertEqual(self.invoke(conversationId="session", cwd=str(cwd)), {})

    def test_symlink_escapes_are_ignored(self):
        root = self.base / "workspace"
        external = self.base / "external"
        self.write_spec(root, "root spec")
        self.write_spec(external, "external spec")
        link = root / "link"
        link.symlink_to(external, target_is_directory=True)
        session = dict(conversationId="session", workspacePaths=[str(root)])
        self.assertEqual(self.invoke(**session, cwd=str(link)), {})
        (root / FILENAME).unlink()
        (root / FILENAME).symlink_to(external / FILENAME)
        self.assertEqual(self.invoke(**session, cwd=str(root)), {})
        self.assertFalse(self.state.exists())

    def test_missing_and_empty_ids_skip_state(self):
        self.write_spec(self.base, "original")
        self.assertEqual(self.invoke(), {})
        self.assertEqual(self.invoke(conversationId=""), {})
        self.assertFalse(self.state.exists())
        self.message(conversationId="active")
        self.write_spec(self.base, "edit")
        self.assertEqual(self.invoke(), {})
        self.assertEqual([p.read_text() for p in self.state.iterdir()], ["original"])

    @unittest.skipUnless(os.name == "posix", "requires POSIX permissions and symlinks")
    def test_unsafe_state_directory_skips_existing_and_new_snapshots(self):
        self.write_spec(self.base, "baseline")
        self.message(conversationId="existing")
        snapshot, = self.state.iterdir()
        self.write_spec(self.base, "updated")
        link = self.base / "state-link"
        link.symlink_to(self.state, target_is_directory=True)
        for directory in (link, self.state):
            with self.subTest(directory=directory):
                if directory == self.state:
                    directory.chmod(0o755)
                self.env["HUMAN_SPEC_STATE_DIR"] = str(directory)
                self.assertEqual(self.invoke(conversationId="existing"), {})
                self.assertEqual(self.invoke(conversationId="new"), {})
                self.assertEqual(list(self.state.iterdir()), [snapshot])
                self.assertEqual(snapshot.read_text(encoding="utf-8"), "baseline")

    def test_exact_conversation_ids_get_independent_snapshots(self):
        self.write_spec(self.base, "baseline")
        ids = ["team/one", "team:one", "team_one", "  ", "é" * 300]
        for cid in ids:
            self.assertIn("initial snapshot", self.message(conversationId=cid))
        spec = self.base / FILENAME
        repo_hash = hashlib.sha256(str(spec.resolve()).encode()).hexdigest()[:12]
        expected = {
            f"{repo_hash}_{hashlib.sha256(cid.encode('utf-8')).hexdigest()[:32]}.md"
            for cid in ids
        }
        self.assertEqual({p.name for p in self.state.iterdir()}, expected)
        self.write_spec(self.base, "updated")
        for cid in ids:
            self.assertIn("-baseline\n+updated", self.message(conversationId=cid))
            self.assertEqual(self.invoke(conversationId=cid), {})

    def test_empty_baseline_and_default_snapshot_directory(self):
        del self.env["HUMAN_SPEC_STATE_DIR"]
        session = dict(conversationId="session")
        self.write_spec(self.base, "")
        self.assertEqual(self.invoke(**session), {})
        dirname = f"human-spec-hook-{os.getuid()}" if hasattr(os, "getuid") else "human-spec-hook"
        directory = self.base / dirname
        self.assertEqual([p.read_text() for p in directory.iterdir()], [""])
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)
        self.write_spec(self.base, "first saved line\n")
        message = self.message(**session)
        self.assertIn("@@ -0,0 +1 @@", message)
        self.assertIn("+first saved line", message)
        self.assertEqual(self.invoke(**session), {})

    def test_multi_track_discovers_siblings_and_isolates_read_errors(self):
        self.env["HUMAN_SPEC_MULTI_TRACK"] = "1"
        track_a = self.base / "track-a"
        track_b = self.base / "track-b"
        self.write_spec(track_a, "alpha v1\n")
        self.write_spec(track_b, "beta v1\n")
        payload = dict(conversationId="multi", cwd=str(track_a),
                       workspacePaths=[str(self.base)])
        msg = self.message(**payload)
        self.assertIn("alpha v1", msg)
        self.assertIn("beta v1", msg)

        # Corrupt track-b with invalid UTF-8 while updating track-a.
        self.write_spec(track_a, "alpha v2\n")
        (track_b / FILENAME).write_bytes(b"\xff\xfe\x00\x80")
        msg2 = self.message(**payload)
        self.assertIn("+alpha v2", msg2)

        # Recover track-b; its update is now delivered cleanly.
        self.write_spec(track_b, "beta v2\n")
        msg3 = self.message(**payload)
        self.assertIn("+beta v2", msg3)


if __name__ == "__main__":
    unittest.main()
