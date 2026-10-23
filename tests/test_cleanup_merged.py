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
                            lambda b, r: [{"number": 1, "state": "MERGED"}], lambda r: set())
    assert ok, reason


def test_open_closed_or_missing_pr_keeps_branch(tmp_path):
    work = make_repo(tmp_path)
    git(work, "branch", "feature/x")
    for prs, why in (([{"number": 1, "state": "OPEN"}], "open PR"),
                     ([{"number": 1, "state": "CLOSED"}], "PR closed unmerged"),
                     ([], "no PR"), (None, "gh could not list PRs")):
        ok, reason = cm.verdict("feature/x", str(work), str(work), lambda b, r, p=prs: p, lambda r: set())
        assert (ok, reason) == (False, why)


def test_unique_commit_keeps_merged_branch(tmp_path):
    work = make_repo(tmp_path)
    git(work, "checkout", "-b", "feature/y")
    (work / "b.txt").write_text("b")
    git(work, "add", ".")
    git(work, "commit", "-m", "unique")
    git(work, "checkout", "main")
    ok, reason = cm.verdict("feature/y", str(work), str(work),
                            lambda b, r: [{"number": 2, "state": "MERGED"}], lambda r: set())
    assert (ok, reason) == (False, "unique unmerged commits")


def test_active_session_or_unreadable_registry_keeps_branch(tmp_path):
    work = make_repo(tmp_path)
    git(work, "branch", "feature/z")
    merged = lambda b, r: [{"number": 3, "state": "MERGED"}]  # noqa: E731
    assert cm.verdict("feature/z", str(work), str(work), merged,
                      lambda r: {"feature/z"}) == (False, "owned by an active session")
    assert cm.verdict("feature/z", str(work), str(work), merged,
                      lambda r: None) == (False, "session registry unreadable")


def test_remote_only_commit_keeps_branch(tmp_path):
    work = make_repo(tmp_path)
    git(work, "checkout", "-b", "feature/w")
    git(work, "push", "origin", "feature/w")
    (work / "c.txt").write_text("c")
    git(work, "add", ".")
    git(work, "commit", "-m", "remote only")
    git(work, "push", "origin", "feature/w")
    git(work, "reset", "--hard", "HEAD~1")  # local branch is behind the remote
    git(work, "checkout", "main")
    ok, reason = cm.verdict("feature/w", str(work), str(work),
                            lambda b, r: [{"number": 4, "state": "MERGED"}], lambda r: set())
    assert (ok, reason) == (False, "unique unmerged commits")


def test_stale_unclosed_session_still_protects_its_branch():
    sessions = [{"branch": "feature/a", "closed": 0, "stale": True},
                {"branch": "feature/b", "closed": 1, "stale": True},
                {"branch": "feature/c", "closed": 0, "stale": False}]
    assert cm.protected_branches(sessions) == {"feature/a", "feature/c"}


def test_remote_head_reports_sha_absence_and_unreachable_origin(tmp_path):
    work = make_repo(tmp_path)
    git(work, "checkout", "-b", "feature/r")
    git(work, "push", "origin", "feature/r")
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=work, capture_output=True,
                         text=True, check=True).stdout.strip()
    assert cm.remote_head("feature/r", str(work)) == sha
    assert cm.remote_head("feature/none", str(work)) == ""
    git(work, "remote", "set-url", "origin", str(tmp_path / "missing.git"))
    assert cm.remote_head("feature/r", str(work)) is None
    ok, reason = cm.verdict("feature/r", str(work), str(work),
                            lambda b, r: [{"number": 5, "state": "MERGED"}], lambda r: set())
    assert (ok, reason) == (False, "origin unreachable")


def test_failed_fetch_refuses_the_whole_run(tmp_path, capsys):
    work = make_repo(tmp_path)
    git(work, "remote", "set-url", "origin", str(tmp_path / "missing.git"))
    assert cm.main(["--root", str(work), "--apply"]) == 1
    assert "refused" in capsys.readouterr().out
