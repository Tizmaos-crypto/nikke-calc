"""Merge engine updates while keeping this fork's repository automation.

GITHUB_TOKEN can push contents but cannot add/change workflow files. Keep the
entire workflow tree at the pre-merge HEAD, including upstream additions and
deletions. Keep its coupled agent instructions/settings/hooks as well: upstream
AGENTS.md can refer to workflows that this fork deliberately does not import.
Keep merge ancestry so the next sync sees only newer upstream work.
Engine conflicts remain failures; callers must run all gates before pushing.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


FORK_PATHS = (".github/workflows", "AGENTS.md", ".claude/settings.json", ".claude/hooks")


def merge_upstream(repo: Path, ref: str) -> None:
    def git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", *args], cwd=repo, check=check,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )

    if git("status", "--porcelain").stdout.strip():
        raise RuntimeError("Sync requires a clean working tree; no files were changed.")
    base = git("rev-parse", "HEAD").stdout.strip()
    upstream = git("rev-parse", "--verify", f"{ref}^{{commit}}").stdout.strip()
    result = git("merge", "--no-ff", "--no-commit", upstream, check=False)
    merging = git("rev-parse", "-q", "--verify", "MERGE_HEAD", check=False).returncode == 0
    if not merging:
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or "Upstream merge failed.")
        print("Upstream is already merged; no changes.")
        return

    try:
        paths = git("diff", "--name-only", base, "--", *FORK_PATHS).stdout.strip()
        # Include both base and index entries to cover deleted files and additions.
        # Avoid absent pathspecs (e.g. a fork with no Claude hooks at either ref).
        entries = set(git("ls-tree", "-r", "--name-only", "-z", base, "--", *FORK_PATHS).stdout.split("\0"))
        entries.update(git("ls-files", "-z", "--", *FORK_PATHS).stdout.split("\0"))
        entries.discard("")
        if entries:
            git("restore", f"--source={base}", "--staged", "--worktree", "--", *sorted(entries))
        conflicts = git("diff", "--name-only", "--diff-filter=U").stdout.strip()
        if conflicts:
            raise RuntimeError(f"Engine/content merge conflicts require review:\n{conflicts}")
        git("diff", "--cached", "--exit-code", base, "--", *FORK_PATHS)
        git("commit", "-m", f"Merge {ref} (preserve fork automation)")
        if paths:
            print("Kept fork automation; upstream automation changes need manual review:\n" + paths)
        print("Upstream merged. Run doclint, snapshots and unit tests before pushing.")
    except Exception:
        git("merge", "--abort", check=False)
        raise


if __name__ == "__main__":
    try:
        merge_upstream(Path.cwd(), sys.argv[1] if len(sys.argv) > 1 else "upstream/master")
    except (RuntimeError, subprocess.CalledProcessError) as error:
        print(f"Sync stopped: {error}", file=sys.stderr)
        sys.exit(1)
