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
                     "--limit", "1000", "--json", "number,state"], root)
    return json.loads(out or "[]") if code == 0 else None


def protected_branches(sessions):
    """Branches of every registered session that is not closed; a stale one is protected too,
    because the coordinator keeps it open until `recover` proves the old process stopped."""
    return {s["branch"] for s in sessions if not s["closed"]}


def active_branches(root):
    """Branches owned by an unclosed registered session; None if the registry is unreadable."""
    code, out = run([sys.executable, "tools/session_coordination.py", "status"], root)
    if code != 0:
        return None
    try:
        return protected_branches(json.loads(out).get("sessions", []))
    except (ValueError, KeyError, TypeError):
        return None


def remote_head(branch, root):
    """SHA of origin's `branch`, "" when origin has no such branch, None when origin is unreachable."""
    code, out = run(["git", "ls-remote", "--heads", "origin", f"refs/heads/{branch}"], root)
    if code != 0:
        return None
    return out.split()[0] if out else ""


def verdict(branch, root, main_path, prs_of=pr_states, active_of=active_branches):
    """Return (ok, reason, remote_sha): whether `branch` may be removed, why, and the origin
    commit that was checked ("" when origin has no such branch). Deleting the remote branch
    must be leased on that exact commit."""
    prs = prs_of(branch, root)
    if prs is None:
        return False, "gh could not list PRs", ""
    if not prs:
        return False, "no PR", ""
    if any(p["state"] == "OPEN" for p in prs):
        return False, "open PR", ""
    if not any(p["state"] == "MERGED" for p in prs):
        return False, "PR closed unmerged", ""
    active = active_of(root)
    if active is None:
        return False, "session registry unreadable", ""
    if branch in active:
        return False, "owned by an active session", ""
    remote = remote_head(branch, root)
    if remote is None:
        return False, "origin unreachable", ""
    refs = [branch]
    if remote:
        code, _ = run(["git", "fetch", "origin",
                       f"+refs/heads/{branch}:refs/remotes/origin/{branch}"], root)
        _, fetched = run(["git", "rev-parse", f"origin/{branch}"], root)
        if code != 0 or fetched != remote:
            return False, "could not fetch the origin branch it was checked against", ""
        refs.append(remote)
    for ref in refs:
        code, out = run(["git", "cherry", "origin/main", ref], root)
        if code != 0 or any(line.startswith("+") for line in out.splitlines()):
            return False, "unique unmerged commits", ""
        # git cherry skips merge commits, so a conflict resolution could hide in one.
        code, merges = run(["git", "rev-list", "--merges", f"origin/main..{ref}"], root)
        if code != 0 or merges:
            return False, "merge commits not on main", ""
    wt = worktrees(root).get(branch)
    if wt and wt != main_path:
        code, dirty = run(["git", "status", "--porcelain", "--ignored"], wt)
        if code != 0:
            return False, "worktree status failed", ""
        if dirty:
            return False, "worktree not clean", ""
    elif wt:
        return False, "checked out in the main checkout", ""
    return True, "merged", remote


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true", help="delete; default is a dry run")
    ap.add_argument("--root", default=".", help="any checkout of the repository")
    args = ap.parse_args(argv)
    root = args.root
    code, _ = run(["git", "fetch", "origin"], root)
    if code != 0:
        print("refused: git fetch origin failed, remote state is unknown")
        return 1
    _, main_path = run(["git", "rev-parse", "--show-toplevel"], root)
    _, branches = run(["git", "for-each-ref", "--format=%(refname:short)",
                       f"refs/heads/{PREFIX}"], root)
    kept = 0
    for branch in branches.splitlines():
        ok, reason, inspected = verdict(branch, root, main_path)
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
        code, _ = run(["git", "branch", "-d", branch], root)
        if code != 0:
            kept += 1
            print(f"keep   {branch}: git branch -d refused")
            continue
        if inspected:
            code, _ = run(["git", "push", f"--force-with-lease=refs/heads/{branch}:{inspected}",
                           "origin", f":refs/heads/{branch}"], root)
            if code != 0:
                kept += 1
                print(f"keep   {branch}: origin branch changed or could not be deleted")
                continue
        print(f"removed {branch}")
    return 1 if kept else 0


if __name__ == "__main__":
    sys.exit(main())
