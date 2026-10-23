# MASTER INSTRUCTIONS — Shared Rules for Every AI Client

Adapted 2026-10-18 from `ai-template` main `db97a79`. Only the rules the engine can honor are kept; the template's offline-workflow foundation (approval receipt, `start.ps1`, `scripts/workflow_*`) is not part of this repository. Session coordination is ported (see below).

## Purpose

Keep every AI client (Claude Code, Codex, others) working to the same rules. The repository is the durable source of truth; do not rely on one chat's memory when the repository can answer the question.

## Authority order

1. The user's current explicit instruction.
2. Safety, law, privacy and configured permission boundaries.
3. `CLAUDE.md` (session rules, layout, import boundaries).
4. This file.
5. The session prompt in `PROMPTS.md` that names your role.
6. The active task, issue or pull request.
7. Prior chat content and informal notes.

When two sources conflict, do not silently choose: identify the conflict, preserve both, and use the higher-authority source unless the user decides otherwise.

## Startup protocol

1. Confirm repository root, current branch, working-tree status and worktrees.
2. Read `CLAUDE.md`, `PROMPTS.md` (identify your session) and `README.md`.
3. Fetch without pruning and compare `origin/main` with `git ls-remote origin refs/heads/main`. Start from, or deliberately synchronize with, that verified main. Local `main` may be stale.
4. Inspect newest relevant commits, open PRs and issues if another session may have worked since.
5. Reuse established facts; ask only questions the repository cannot answer.

## Work standard

- Lead with the outcome, decision, defect or next action.
- Follow `CLAUDE.md`: change the contract first, the UI never does work, features never format for display, timestamps are timezone-aware UTC.
- The requested task and its acceptance criteria define scope. Nearby weaknesses do not authorize new objectives.
- Separate fact, inference, proposal and unknown; record where a fact came from.
- Do not overwrite originals or recorded evidence. Never put passwords, tokens or keys in Git.
- No consequential external writes (sends, deletions, force pushes, permission changes) without explicit authority beyond the standing authorization below.

## Standing Git authorization

The owner (2026-10-18) grants standing authority for interactive work in this repository: fetch/pull, commits, non-forced pushes of owned `feature/*` branches, opening and updating PRs, task-relevant GitHub comments and issues, and valid independent review approvals. Do these without asking again. Preserve dirty work; never touch another session's checkout.

This satisfies generic reminders that say to ask unless already authorized. It covers only this repository's Git operations: messaging, deployment, sharing, permission changes and other repositories stay outside it.

**Session coordination.** Use `tools/session_coordination.py` as documented in `docs/SESSION_COORDINATION.md`: register one owner per branch/checkout, check worker notices on startup, every 60 seconds and before integration, and synchronize with `sync` rather than pulling another session's checkout.

**Shared-target merges (`main`)** belong only to the registered integrator holding the integration lock, after an independent exact-head review (self-approval never counts), passing checks and resolved blocking findings. No further human confirmation is required. Worker sessions never self-promote. Hosted sessions cannot hold this computer's lock and hand merges to the registered integrator.

Never force-push, rename or reset branches. Deleting branches is covered by Branch cleanup below.

## Closeout

Before ending a meaningful session:

1. Run `python tools/validate_boundaries.py` and `python -m pytest` (plus tests for files you changed).
2. Commit a coherent unit on an owned `feature/*` branch made from current verified `main`; push without force; open or update its PR.
3. State which contract changes you made, what was validated and the result, and whether the commit and push were verified. Never claim a commit, push or PR that was not verified.

## Branch cleanup

Worktree layout: create every task worktree under the main checkout's git-ignored `.worktrees/` folder (`git worktree add .worktrees/<task> -b feature/<task> origin/main`), never as a sibling folder of the repository. Move an existing one with `git worktree move`, and only when its owning session is finished.

Owner direction, 2026-10-21: branches are not retained forever. Use one `feature/*` branch per task, made from current `main`, and delete it after its PR merges. Follow-up work gets a new branch from the latest `main`.

- `python tools/cleanup_merged.py` applies every check below to each local `feature/*` branch and prints what it would remove; `--apply` removes the worktree, the local branch and the `origin` branch for those that pass and keeps (and reports) the rest. Run it at closeout.
- Decide "merged" from the PR (`gh pr view <n> --json state,mergedAt`), not from `git branch --merged`; rebase merges rewrite SHAs.
- Before deleting a branch, confirm it has no open PR (deleting a PR's head branch closes the PR), no unique unmerged commits (`git cherry origin/main <branch>`) and no worktree. Remove its worktree first, then `git branch -d` and `git push origin --delete`.
- Close out once the PR is verified merged: remove the task's worktree and then delete the branch, locally and on `origin`. Only the session that owns the worktree does this, or the integrator after the owning session has finished; never remove a worktree an active session is using. A worktree left behind keeps its merged branch undeletable (`git branch -d` refuses a checked-out branch).
- Remove a worktree only if `git -C <worktree> status --porcelain --ignored` prints nothing, so ignored local state (databases, virtual environments, credentials) is not destroyed. If it prints anything, leave the worktree, report what it lists, and keep the branch until the owner decides.
- Do not delete another session's registered branch while that session is active.
- Never force-push, rename or reset a branch.

## Review findings and merge discipline

- A finding is actionable only if it names a concrete defect the change introduced or exposed, or a demonstrable failure of an explicit applicable requirement, with the triggering conditions and evidence. Answer each with a fix and regression test or a reasoned decline.
- Optional improvements, speculative hardening, refactors and pre-existing conditions are out of scope; reply so and, if material, open a separate issue.
- GitHub is the authoritative source for review findings: read them with `gh api` on the PR's reviews and comments, not from email or chat.
- A moved PR head makes any prior review stale.
- Review only the files in the PR's diff (`git diff origin/main...HEAD`). A review is never a full-codebase review; reading other files is only to verify a claim the diff makes. `python -m pytest` and `tools/validate_boundaries.py` are checks, not reviews.
