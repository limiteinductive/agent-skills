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
CLI = SKILL / "scripts" / "spec_diff.py"
FILENAME = "project-notes.md"


class SpecDiffTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=SKILL)
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        self.state = self.base / "snapshots"
        self.env = dict(
            os.environ,
            HUMAN_SPEC_FILENAME=FILENAME,
            HUMAN_SPEC_STATE_DIR=str(self.state),
            TMPDIR=str(self.base),
        )

    def invoke(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-B", str(CLI), *args],
            cwd=self.base,
            env=self.env,
            capture_output=True,
            text=True,
            check=check,
            timeout=5,
        )

    def write_spec(self, directory: Path, content: str) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / FILENAME).write_text(content, encoding="utf-8")

    def test_initial_snapshot_diff_and_neutral_attribution(self):
        self.write_spec(self.base, "goal v1\n")
        r1 = self.invoke("--root", str(self.base), "--session", "s1")
        self.assertIn("initial snapshot", r1.stdout)
        self.assertIn("goal v1", r1.stdout)
        self.assertEqual(self.invoke("--root", str(self.base), "--session", "s1").stdout, "")

        self.write_spec(self.base, "goal v2\n")
        r2 = self.invoke("--root", str(self.base), "--session", "s1")
        self.assertIn(f"[{FILENAME} updated]", r2.stdout)
        self.assertNotIn("by human", r2.stdout)
        self.assertIn("-goal v1\n+goal v2", r2.stdout)
        self.assertEqual(self.invoke("--root", str(self.base), "--session", "s1").stdout, "")

    def test_cwd_fallback_bounded_to_root(self):
        root = self.base / "repo"
        child = root / "child"
        leaf = child / "leaf"
        leaf.mkdir(parents=True)
        self.write_spec(self.base, "outside ancestor")
        self.write_spec(child, "child spec")

        r1 = self.invoke("--root", str(root), "--cwd", str(leaf), "--session", "s1")
        self.assertIn("child spec", r1.stdout)
        (child / FILENAME).unlink()
        r2 = self.invoke("--root", str(root), "--cwd", str(leaf), "--session", "s1")
        self.assertEqual(r2.stdout, "")

    def test_symlink_escapes_are_ignored(self):
        root = self.base / "workspace"
        external = self.base / "external"
        self.write_spec(root, "root spec")
        self.write_spec(external, "external spec")
        link = root / "link"
        link.symlink_to(external, target_is_directory=True)
        self.assertEqual(
            self.invoke("--root", str(root), "--cwd", str(link), "--session", "s1").stdout, ""
        )
        (root / FILENAME).unlink()
        (root / FILENAME).symlink_to(external / FILENAME)
        self.assertEqual(
            self.invoke("--root", str(root), "--cwd", str(root), "--session", "s1").stdout, ""
        )
        self.assertFalse(self.state.exists())

    def test_empty_session_rejected(self):
        self.write_spec(self.base, "original")
        r = self.invoke("--root", str(self.base), "--session", "", "--json", check=False)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stdout)["error"]["code"], "INVALID_SESSION")
        self.assertFalse(self.state.exists())

    @unittest.skipUnless(os.name == "posix", "requires POSIX permissions and symlinks")
    def test_unsafe_state_directory_skips_existing_and_new_snapshots(self):
        self.write_spec(self.base, "baseline")
        self.invoke("--root", str(self.base), "--session", "existing")
        (snapshot,) = self.state.iterdir()
        self.write_spec(self.base, "updated")
        link = self.base / "state-link"
        link.symlink_to(self.state, target_is_directory=True)
        for directory in (link, self.state):
            with self.subTest(directory=directory):
                if directory == self.state:
                    directory.chmod(0o755)
                self.assertEqual(
                    self.invoke("--root", str(self.base), "--session", "existing", "--state-dir", str(directory)).stdout,
                    "",
                )
                self.assertEqual(
                    self.invoke("--root", str(self.base), "--session", "new", "--state-dir", str(directory)).stdout,
                    "",
                )
                self.assertEqual(list(self.state.iterdir()), [snapshot])
                self.assertEqual(snapshot.read_text(encoding="utf-8"), "baseline")

    def test_exact_session_ids_get_independent_snapshots(self):
        self.write_spec(self.base, "baseline")
        ids = ["team/one", "team:one", "team_one", "  ", "é" * 300]
        for sid in ids:
            self.assertIn("initial snapshot", self.invoke("--root", str(self.base), "--session", sid).stdout)
        spec = self.base / FILENAME
        repo_hash = hashlib.sha256(str(spec.resolve()).encode()).hexdigest()[:12]
        expected = {
            f"{repo_hash}_{hashlib.sha256(sid.encode('utf-8')).hexdigest()[:32]}.md"
            for sid in ids
        }
        self.assertEqual({p.name for p in self.state.iterdir()}, expected)
        self.write_spec(self.base, "updated")
        for sid in ids:
            self.assertIn("-baseline\n+updated", self.invoke("--root", str(self.base), "--session", sid).stdout)
            self.assertEqual(self.invoke("--root", str(self.base), "--session", sid).stdout, "")

    def test_empty_baseline_and_default_snapshot_directory(self):
        del self.env["HUMAN_SPEC_STATE_DIR"]
        self.write_spec(self.base, "")
        self.assertEqual(self.invoke("--root", str(self.base), "--session", "s1").stdout, "")
        dirname = f"human-spec-{os.getuid()}" if hasattr(os, "getuid") else "human-spec"
        directory = self.base / dirname
        self.assertEqual([p.read_text() for p in directory.iterdir()], [""])
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)
        self.write_spec(self.base, "first saved line\n")
        out = self.invoke("--root", str(self.base), "--session", "s1").stdout
        self.assertIn("@@ -0,0 +1 @@", out)
        self.assertIn("+first saved line", out)
        self.assertEqual(self.invoke("--root", str(self.base), "--session", "s1").stdout, "")

    def test_multi_track_discovers_siblings_and_isolates_read_errors(self):
        track_a = self.base / "track-a"
        track_b = self.base / "track-b"
        self.write_spec(track_a, "alpha v1\n")
        self.write_spec(track_b, "beta v1\n")
        r1 = self.invoke("--root", str(self.base), "--cwd", str(track_a), "--session", "multi", "--multi-track", "--json")
        data1 = json.loads(r1.stdout)
        self.assertTrue(data1["ok"] and data1["changed"])
        self.assertIn("alpha v1", data1["text"])
        self.assertIn("beta v1", data1["text"])

        self.write_spec(track_a, "alpha v2\n")
        (track_b / FILENAME).write_bytes(b"\xff\xfe\x00\x80")
        r2 = self.invoke("--root", str(self.base), "--cwd", str(track_a), "--session", "multi", "--multi-track")
        self.assertIn("+alpha v2", r2.stdout)

        self.write_spec(track_b, "beta v2\n")
        r3 = self.invoke("--root", str(self.base), "--cwd", str(track_a), "--session", "multi", "--multi-track")
        self.assertIn("+beta v2", r3.stdout)


if __name__ == "__main__":
    unittest.main()
