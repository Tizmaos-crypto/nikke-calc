"""Merge engine updates while keeping this fork's GitHub Actions workflows.

GITHUB_TOKEN can push contents but cannot add/change workflow files. Keep the
entire workflow tree at the pre-merge HEAD, including upstream additions and
deletions. Keep merge ancestry so the next sync sees only newer upstream work.
Engine conflicts remain failures; callers must run all gates before pushing.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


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
        paths = git("diff", "--name-only", base, "--", ".github/workflows").stdout.strip()
        # Restore all workflow entries, not just conflicts. This also removes new
        # upstream workflows and restores deleted ones before creating the commit.
        git("restore", f"--source={base}", "--staged", "--worktree", "--", ".github/workflows")
        conflicts = git("diff", "--name-only", "--diff-filter=U").stdout.strip()
        if conflicts:
            raise RuntimeError(f"Engine/content merge conflicts require review:\n{conflicts}")
        git("diff", "--cached", "--exit-code", base, "--", ".github/workflows")
        git("commit", "-m", f"Merge {ref} (preserve fork workflows)")
        if paths:
            print("Kept fork workflows; upstream workflow changes need manual review:\n" + paths)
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
