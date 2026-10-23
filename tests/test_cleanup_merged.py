"""tools/cleanup_merged.py keeps a branch unless its PR is merged and nothing unique is left."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import cleanup_merged as cm  # noqa: E402


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def make_repo(tmp_path):
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "--bare", "-b", "main", str(origin))
    work = tmp_path / "work"
    git(tmp_path, "clone", str(origin), str(work))
    git(work, "config", "user.email", "t@example.com")
    git(work, "config", "user.name", "t")
    (work / "a.txt").write_text("a")
    git(work, "add", ".")
    git(work, "commit", "-m", "base")
    git(work, "push", "origin", "main")
    return work


def test_merged_branch_with_nothing_unique_is_removable(tmp_path):
    work = make_repo(tmp_path)
    git(work, "branch", "feature/done")
    ok, reason = cm.verdict("feature/done", str(work), str(work),
                            lambda b, r: [{"number": 1, "state": "MERGED"}])
    assert ok, reason


def test_open_closed_or_missing_pr_keeps_branch(tmp_path):
    work = make_repo(tmp_path)
    git(work, "branch", "feature/x")
    for prs, why in (([{"number": 1, "state": "OPEN"}], "open PR"),
                     ([{"number": 1, "state": "CLOSED"}], "PR closed unmerged"),
                     ([], "no PR"), (None, "gh could not list PRs")):
        ok, reason = cm.verdict("feature/x", str(work), str(work), lambda b, r, p=prs: p)
        assert (ok, reason) == (False, why)


def test_unique_commit_keeps_merged_branch(tmp_path):
    work = make_repo(tmp_path)
    git(work, "checkout", "-b", "feature/y")
    (work / "b.txt").write_text("b")
    git(work, "add", ".")
    git(work, "commit", "-m", "unique")
    git(work, "checkout", "main")
    ok, reason = cm.verdict("feature/y", str(work), str(work),
                            lambda b, r: [{"number": 2, "state": "MERGED"}])
    assert (ok, reason) == (False, "unique unmerged commits")
