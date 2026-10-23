#!/usr/bin/env python3
"""Remove feature branches whose pull request is verified merged, locally and on origin.

Owner direction 2026-10-21: a branch is deleted after its PR merges. "Merged" comes from the PR
(`gh pr view`), never from `git branch --merged`, because rebase merges rewrite SHAs. A branch is
removed only when its PR is MERGED, no PR for it is open, `git cherry` shows no unique commits,
and its worktree (if any) prints nothing for `git status --porcelain --ignored`. Anything else is
kept and reported. Dry run unless `--apply` is given.

Exit codes: 0 nothing refused, 1 at least one branch kept.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys

PREFIX = "feature/"


def run(args, cwd=None):
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    return p.returncode, p.stdout.strip()


def worktrees(root):
    """Map branch name -> worktree path for every checked-out branch."""
    _, out = run(["git", "worktree", "list", "--porcelain"], root)
    found, path = {}, None
    for line in out.splitlines():
        if line.startswith("worktree "):
            path = line[9:]
        elif line.startswith("branch refs/heads/"):
            found[line[18:]] = path
    return found


def pr_states(branch, root):
    """PRs whose head is `branch` as [{"number", "state"}]; None when gh fails."""
    code, out = run(["gh", "pr", "list", "--head", branch, "--state", "all",
                     "--json", "number,state"], root)
    return json.loads(out or "[]") if code == 0 else None


def verdict(branch, root, main_path, prs_of=pr_states):
    """Return (ok, reason) for removing `branch`."""
    prs = prs_of(branch, root)
    if prs is None:
        return False, "gh could not list PRs"
    if not prs:
        return False, "no PR"
    if any(p["state"] == "OPEN" for p in prs):
        return False, "open PR"
    if not any(p["state"] == "MERGED" for p in prs):
        return False, "PR closed unmerged"
    code, out = run(["git", "cherry", "origin/main", branch], root)
    if code != 0 or any(line.startswith("+") for line in out.splitlines()):
        return False, "unique unmerged commits"
    wt = worktrees(root).get(branch)
    if wt and wt != main_path:
        _, dirty = run(["git", "status", "--porcelain", "--ignored"], wt)
        if dirty:
            return False, "worktree not clean"
    elif wt:
        return False, "checked out in the main checkout"
    return True, "merged"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true", help="delete; default is a dry run")
    ap.add_argument("--root", default=".", help="any checkout of the repository")
    args = ap.parse_args(argv)
    root = args.root
    run(["git", "fetch", "origin"], root)
    _, main_path = run(["git", "rev-parse", "--show-toplevel"], root)
    _, branches = run(["git", "for-each-ref", "--format=%(refname:short)",
                       f"refs/heads/{PREFIX}"], root)
    kept = 0
    for branch in branches.splitlines():
        ok, reason = verdict(branch, root, main_path)
        if not ok:
            kept += 1
            print(f"keep   {branch}: {reason}")
            continue
        if not args.apply:
            print(f"remove {branch}: {reason} (dry run)")
            continue
        wt = worktrees(root).get(branch)
        if wt:
            run(["git", "worktree", "remove", wt], root)
        run(["git", "branch", "-d", branch], root)
        run(["git", "push", "origin", "--delete", branch], root)
        print(f"removed {branch}")
    return 1 if kept else 0


if __name__ == "__main__":
    sys.exit(main())
