"""Use real temporary Git repositories to cover the fork workflow boundary."""
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SPEC = importlib.util.spec_from_file_location(
    "sync_upstream", Path(__file__).resolve().parents[1] / ".github/scripts/sync_upstream.py"
)
SYNC = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SYNC)


class SyncUpstream(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.git("init", "-b", "master")
        self.git("config", "user.name", "Sync test")
        self.git("config", "user.email", "sync-test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.write(".github/workflows/ci.yml", "original workflow\n")
        self.write(".github/workflows/retained.yml", "retained workflow\n")
        self.write("AGENTS.md", "fork instructions\n")
        self.write(".claude/settings.json", "{}\n")
        self.write("engine.py", "original engine\n")
        self.commit("base")
        self.git("branch", "upstream")

    def git(self, *args):
        # A CI checkout may export repository-specific Git settings. Test repos
        # must be isolated, and on Windows cleanup must close all file handles.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        return subprocess.run(["git", *args], cwd=self.repo, env=env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def commit(self, message):
        self.git("add", ".")
        self.git("commit", "-m", message)

    def test_workflow_add_modify_delete_are_excluded_but_engine_and_ancestry_merge(self):
        self.git("checkout", "upstream")
        self.write(".github/workflows/ci.yml", "upstream workflow\n")
        self.write(".github/workflows/added.yml", "new workflow\n")
        self.write("AGENTS.md", "Requires .github/workflows/added.yml\n")
        self.write(".claude/settings.json", '{"hooks": "upstream"}\n')
        self.write(".claude/hooks/auto-push.mjs", "upstream hook\n")
        self.git("rm", ".github/workflows/retained.yml")
        self.write("engine.py", "updated engine\n")
        self.commit("upstream")
        self.git("checkout", "master")
        base = self.git("rev-parse", "HEAD")
        SYNC.merge_upstream(self.repo, "upstream")
        self.assertEqual(self.git("diff", base, "--", ".github/workflows"), "")
        self.assertEqual(self.git("diff", base, "--", "AGENTS.md", ".claude"), "")
        self.assertEqual((self.repo / "engine.py").read_text(), "updated engine\n")
        self.git("merge-base", "--is-ancestor", "upstream", "HEAD")
        merged = self.git("rev-parse", "HEAD")
        SYNC.merge_upstream(self.repo, "upstream")
        self.assertEqual(self.git("rev-parse", "HEAD"), merged)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_workflow_conflict_keeps_fork_version(self):
        self.git("checkout", "upstream")
        self.write(".github/workflows/ci.yml", "upstream workflow\n")
        self.write("engine.py", "updated engine\n")
        self.commit("upstream")
        self.git("checkout", "master")
        self.write(".github/workflows/ci.yml", "fork workflow\n")
        self.commit("fork")
        SYNC.merge_upstream(self.repo, "upstream")
        self.assertEqual((self.repo / ".github/workflows/ci.yml").read_text(), "fork workflow\n")
        self.assertEqual((self.repo / "engine.py").read_text(), "updated engine\n")

    def test_content_conflict_aborts_without_advancing_head(self):
        self.git("checkout", "upstream")
        self.write("engine.py", "upstream engine\n")
        self.commit("upstream")
        self.git("checkout", "master")
        self.write("engine.py", "fork engine\n")
        self.commit("fork")
        base = self.git("rev-parse", "HEAD")
        with self.assertRaisesRegex(RuntimeError, "conflicts"):
            SYNC.merge_upstream(self.repo, "upstream")
        self.assertEqual(self.git("rev-parse", "HEAD"), base)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_dirty_checkout_is_rejected_without_losing_changes(self):
        self.write("engine.py", "unsaved local work\n")
        with self.assertRaisesRegex(RuntimeError, "clean working tree"):
            SYNC.merge_upstream(self.repo, "upstream")
        self.assertEqual((self.repo / "engine.py").read_text(), "unsaved local work\n")


if __name__ == "__main__":
    unittest.main()
