# Codebase Review — 2026-05-06

**Reviewer:** Claude Code (Opus 4.7), invoked by user via `/loop`-style "review this codebase" prompt.
**Scope:** Full sweep, prioritized — spec ↔ tree reconciliation, Python `app/` modules, doc-set audit.
**Snapshot of:** repo state at commit `1798fb0` on `main`.

The single most important finding cascades into every other one: **the repo contains two incompatible systems plus a leaked credential, while the canonical session-start contract (`CLAUDE.md`) describes a third system that hasn't been built yet.** L12/L13/L14 in motion.

---

## P0 — Security (do these today)

### 1. `credentials.json` is committed to GitHub

- File exists at `credentials.json`, contains a real Google OAuth client (`client_id` = `602061320068-q4bk06us88s110a2i2ct641e37q11nu7…`).
- `git log --all --full-history -- credentials.json` returns commit `357a058 "dd"` — pushed to `https://github.com/whensley3rd/pro-se-litigation-engine`.
- It is **not** in `.gitignore` (lines 17-21 list `*.priv`, `*.secret`, `.env`, `.env.*` only).
- The pre-commit denylist in `scripts/pre-commit.ps1:57-68` does not block `credentials.json` either — so the next commit will silently include it again.
- `REPO_MIGRATION_NOTES.md:114-130` flagged exactly this on 2026-05-04 with the action *"Rotate the credentials immediately. Then a separate session can purge git history with `git filter-repo` or BFG."* — never executed.

**Action:** rotate the OAuth client in Google Cloud Console now. Then add `credentials.json` to both `.gitignore` and the pre-commit denylist. History purge is a separate step.

### 2. Hardcoded master passphrase in `app/notify.py:29,37`

- `encrypt_password` / `decrypt_password` derive their Fernet key from the literal string `"publicrecordchecker"` in source. The salt rotates; the key doesn't. Anyone who reads the file (i.e. anyone with the repo) can decrypt `smtp_password_enc` from the SQLite settings table.
- This is obfuscation, not encryption. Either move the master to an env var / OS keyring, or be honest about it and stop calling it "encrypted."

---

## P1 — L13/L14 contract violations (the architectural core)

### 3. Two competing systems coexist; no document acknowledges the other

- **Model A** (`BOOTSTRAP.md`, `cases/_TEMPLATE/README.md`, `.claude/skills/`, `.claude/commands/`): per-case `CLAUDE.md`/`LESSONS_LEARNED.md`/`ledger.xlsx`/`exhibit-index.docx`, `/case-init` `/audit` `/intake` `/exhibit-index` slash commands, skill-driven legal-practice workflow.
- **Model B** (`CLAUDE.md`, `CATALOGING_REVISION_SPEC.md`, `SCANNER_OPERATING_RULES.md`): root-level `0__Chronological_Ledger.xlsx`, `app/doc_types/` global registry, `cases/<case>/rules/` rule library, `app/classifier.py` with pause-on-unknown, proposals/promotion split.
- They share `cases/` but diverge on what's *in* a case folder, what the source of truth is, and which workflow Claude Code should be in.
- This is the L12 cascade pattern verbatim: a contract update lived in one document set and didn't propagate to the other. Until you collapse them into one model, every fresh session will load *whichever doc it reads first* and act accordingly.

### 4. `CLAUDE_CODE_REVISION_SPEC.md` is the v1 of `CATALOGING_REVISION_SPEC.md` sitting unsuffixed at the root

- L13 trap: stale-version sibling next to canonical, presents itself as authoritative, not referenced in `CLAUDE.md`'s load order. `REPO_MIGRATION_NOTES.md:13-21` said to archive it to `/old/superseded_designs/` on 2026-05-04. Not done.

### 5. `LESSON_L14_auto_classification.md` duplicates L14 inside `LESSONS_LEARNED.md:179-200`

- Same L13 trap. Two stand-alone copies of the same lesson; edits to one will silently diverge.

### 6. The structure CLAUDE.md describes does not exist on disk

| Documented in CLAUDE.md | On disk |
|---|---|
| `app/doc_types/` (global YAML registry) | absent |
| `app/classifier.py` (Phase 3 classifier) | absent |
| `cases/<case>/rules/` (case rule library) | absent (only `_TEMPLATE/`) |
| `cases/<case>/doc_proposals.xlsx` | absent |
| `cases/20-CVD-6144/` (current working case) | absent |
| `0__Chronological_Ledger.xlsx` (single source of truth) | absent |
| `/old/` archive tree | absent |

The session-start acknowledgment requirement makes Claude Code quote the contract for a system that hasn't been built. Per **L14**, that is precisely the failure shape — a contract that lives in prose without structural enforcement gets eroded by the next agent.

### 7. `app/intake.py` is L14's smoking gun and is still active

`CATALOGING_RULES_DESIGN.md:864-866` literally says: *"The pattern-library helpers in `intake.py:make_pattern_key` are retired — they encode first-exemplar bias and are replaced by the rule library. Old code archived to `/old/`."* They aren't retired, they're the production codepath.

Specific violations of the HARD RULES in `CLAUDE.md:23-35`:

| Violation | Where | Rule violated |
|---|---|---|
| Classifies on filename | `intake.py:800` (`_detect_type_from_name`) called from `intake.py:728-731` | "Do not classify based on the filename or folder path. Ever." (HARD RULE 1, L14, §13.1) |
| Classifies on folder name | `intake.py:484-498` (`detect_party_from_text` folder-hint branch) | same |
| Folder hint in pattern fingerprint | `intake.py:60` (`make_pattern_key`) | same |
| Auto-creates rules from observed answers | `intake.py:73-78`, `db.py:467-483` (`save_pattern`) — DB table `intake_patterns` exists | "The classifier never invents a rule, never auto-extends a rule, never 'learns' from observed patterns" (HARD RULE 6) |
| Auto-applies learned patterns silently, no pause | `intake.py:636-654` | "Pause on UNKNOWN" (HARD RULE 8); "UNKNOWN is the workflow" (§13.2) |
| Hard-coded keyword classifier with no registry | `intake.py:100-155` (`_TEXT_TYPE_RULES`) | "Three-layer classification architecture" (§2.11), "doc-type entries are human-authored" (HARD RULE 7) |
| Confidence as classification proof | `intake.py:764-766` | "Use a confidence score as a substitute for a rule match" — forbidden in §14 |
| Writes directly to filesystem (no proposals/promotion split) | `intake.py:879-972` (`execute_intake` moves/copies based on classifier output) | "The classifier writes to `Doc_Proposals` only" (HARD RULE 5); the structural defense from §5.8 |
| Single-pass identification + naming + filing | entire `_analyze` → `execute_intake` flow | "Phases must be discrete… categorization happens within a medium-specific stage" (§3) |
| `screenshot` auto-routed when image has no text | `intake.py:510-511` | per §6.3 photos must route to deferred queue, not auto-classify as `screenshot` |

This is not a partial drift — this module *is* the L14 architecture, intact. Nothing else in `app/` matters until this is dealt with.

---

## P2 — Schema and configuration drift

### 8. `Settings` is missing six of the eight required template variables

(`app/models.py:108`)
- Has: `plaintiff_name`, `defendant_name`.
- Missing: `plaintiff_counsel`, `plaintiff_firm`, `defendant_counsel`, `defendant_firm`, `judge_name`, `case_no` (also missing config: `working_ledger_path`, `confidence_threshold`, `ocr_low_text_threshold`, `ocr_empty_text_threshold`).
- `SCANNER_OPERATING_RULES.md §15.4` says empty template variables are a hard stop. Any classifier built on this Settings class would refuse to start.

### 9. `requirements.txt` and `pyproject.toml` are out of sync

- `requirements.txt` has `ocrmypdf`, `pillow-heif`, `python-docx`, `python-pptx`, `py7zr`; `pyproject.toml` does not.
- `pyproject.toml` has `pytesseract`; `requirements.txt` does not.
- **Neither lists `PyYAML`,** which both `CATALOGING_REVISION_SPEC.md §8` and `CATALOGING_RULES_DESIGN.md §13.1` require.

### 10. Pre-commit denylist gaps in `scripts/pre-commit.ps1:57-68`

- Doesn't deny `credentials.json` or `.env`. Given finding #1, this should.

### 11. `.gitignore` is missing entries called out in `REPO_MIGRATION_NOTES.md:90-110`

- `credentials.json`, `*.tmp`, `old/runs/` — none present.

---

## P3 — Smaller things

- `README.md` is a one-line description that matches neither model.
- `intake.py:_GROUP_LABELS` and `filestore.py:FOLDER_MAP`/`_CASE_TREE` hard-code a doc_type vocabulary that the spec says belongs only in the `Vocabulary` sheet.
- `filestore.py:228` creates `<name> v02.<ext>` filenames on collision. That's for data files (case documents) so it doesn't violate the L13 rule (which is about project-tree files), but it does mean every renamed file accumulates `v02`/`v03` siblings forever — worth eyeballing whether that's still desired vs. a hash-suffix convention.
- `intake.py:1` and a few other modules have hyphen typos in docstrings (e.g. `"Phase 1 -scan_folder"` should be `"Phase 1 — scan_folder"`). Minor.
- I did not deep-read `app/gui.py` (4,171 lines), `app/scraper.py`, `app/forms_scraper.py`, or `app/normalize.py`. Of those, `gui.py` is most likely to surface additional issues. Flag if you want a focused pass.

---

## What I recommend, in this order

1. **Today:** rotate the leaked OAuth client; add `credentials.json` to `.gitignore` and the pre-commit denylist; replace the hard-coded `notify.py` master with an env var or OS keyring.
2. **Pick one model.** Either Model A (legal-practice assistant, BOOTSTRAP-driven, per-case ledger) or Model B (cataloging engine, root ledger, classifier with proposals/promotion split). Whichever survives, the other's docs go to `/old/` with date stamps. Until that decision is made, every fresh Claude session is a coin flip.
3. **Quarantine `intake.py` and `db.py:intake_patterns/scan_cache` before another scan run.** Per L14 the classifier should physically not be able to write classifications to filesystem. Right now it does. Even if Model A wins, the auto-pattern-learning behavior contradicts both contracts.
4. **Execute the migration** that `REPO_MIGRATION_NOTES.md` describes (steps 1–8). Archive `CLAUDE_CODE_REVISION_SPEC.md` and `LESSON_L14_auto_classification.md` to `/old/superseded_designs/`. Then delete `REPO_MIGRATION_NOTES.md` itself per its own §"Once executed, this file itself can move to `/old/migrations/`."
5. **Then,** if Model B is the winner, build the first three artifacts §9 of `CATALOGING_REVISION_SPEC.md` asks for (current-vs-spec diff, migration plan, Vocabulary draft) — *before* writing classifier code. As of right now there is no `app/doc_types/`, `app/classifier.py`, root ledger, or rules library to even point an acknowledged session at.

The thread that ties it all together: every guardrail in `LESSONS_LEARNED.md` — load-order acknowledgment, structural enforcement, cascade rule — was written specifically to prevent the state this repo is currently in. The fix is not more documentation. It's reconciling the docs you already have with the code that already exists.
