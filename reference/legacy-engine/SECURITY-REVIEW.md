# Security Review — Pre-Public-Release

**Date:** 2026-10-06
**Scope:** Full repository review (working tree + git history) ahead of making `whensley3rd/pro-se-litigation-engine` public.

## Remediation Status

- **Alert 1 (debug.log in history): FIXED.** History was rewritten with `git-filter-repo --path debug.log --invert-paths` on an isolated mirror clone, then force-pushed to `origin/main` and `origin/dev/review`. Verified clean via a completely fresh clone — `git log --all --oneline -- debug.log` returns zero results on the remote. Old SHAs: `main` was `c97fa18`, now `2aa3780`; `dev/review` was `6cef4da`, now `ff0a3a8`. **Anyone with an existing local clone or fork must re-clone or run `git fetch origin && git reset --hard origin/<branch>`** — the old history is no longer the canonical remote history.
- **Alert 2 (.gitignore guardrail): FIXED.** Added explicit ignore rules for `*.xlsx`, `cases/*/correspondence/**`, `cases/*/discovery/**`, `cases/*/exhibits/**`, and raw portal-capture artifacts, allow-listing only `.gitkeep`, `README.md`, and `CLAUDE.md` under `cases/`.

## Summary

| # | Severity | File | Lines | Vulnerability | Confidence |
|---|----------|------|-------|---------------|------------|
| 1 | 🟠 HIGH | `debug.log` (git history only — commits `9a2f365`, `e815de3`, `92315e4`, `4a34da3`) | ~20k–33k lines/commit | Full debug log exposing real case filenames: opposing party's full legal name, background-check findings, tax/W-2/paystub details, a related out-of-state child-support case number, interrogatory/affidavit titles — all for an active custody/contempt case. The file was later untracked (commit `e47ac76`, which also added `*.log` to `.gitignore`), but it remains fully retrievable from git history via `git show <sha>:debug.log`. | 9/10 |
| 2 | 🟡 MEDIUM | `.gitignore` | n/a | No ignore rules for `*.xlsx`, `cases/*/correspondence/**`, `cases/*/discovery/**`, `cases/*/exhibits/**`, or raw NC eCourts portal captures. Nothing sensitive is currently tracked in `cases/` (only `.gitkeep`/README/CLAUDE.md template files), but there is no enforced guardrail against an accidental future commit of real case data. The portal reference README itself notes a prior captured page "listed a private person's cases" and was deliberately kept out of the repo — this has nearly happened once already. | 6/10 |

## What was checked and found clean

- **Hardcoded secrets/credentials:** None found in the working tree or full commit history. `sample.credentials.json` contains only placeholder values.
- **Password/token handling:** `app/notify.py` uses PBKDF2-HMAC-SHA256 (480k iterations) + Fernet with an environment-sourced master key — sound design.
- **OAuth:** `app/gmail_intake.py` uses standard `InstalledAppFlow`; tokens are cached locally, outside the repo tree.
- **YAML parsing:** Uses `yaml.safe_load` throughout (no unsafe `yaml.load`).
- **SQL:** Parameterized throughout; a handful of f-string-built `ALTER TABLE`/`UPDATE`/`DELETE...IN(...)` statements in `app/db.py` interpolate only hardcoded migration lists or internal allow-listed keys, not external/untrusted input — not exploitable.
- **No** insecure deserialization, SSRF, unsafe `eval`/`exec`, or pickle usage identified.

## Remaining recommended step

- Re-run a git-history secret/PII scan (e.g. `git log --all --source -- '*.xlsx'`, `trufflehog`, or similar) to confirm no other case-derived artifacts remain reachable via any commit or ref beyond what this review covered.
- If this repository has ever been forked, mirrored, or cloned by anyone else, treat the previously-exposed filenames as compromised regardless of the history rewrite, and have those clones re-synced from the rewritten remote.

Both findings above are now remediated. The repository's current state (working tree and history) is clean of the issues identified in this review.
