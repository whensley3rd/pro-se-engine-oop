# Repo Migration Notes

**Date:** 2026-05-04
**Purpose:** Bring `C:\GitHub\pro-se-litigation-engine\` into alignment with the canonical file set defined by `CLAUDE.md`, eliminating the L13 "stale-version" failure pattern (suffixed versions sitting next to predecessors).

This file is a one-time migration checklist. Once executed, this file itself can move to `/old/migrations/REPO_MIGRATION_2026-05-04.md`.

---

## Files to drop in (canonical, no version suffixes)

These five files are the canonical operating documents. Replace anything in the repo that conflicts.

| Canonical name | Source | Replaces |
|---|---|---|
| `CLAUDE.md` | This delivery | Existing `CLAUDE.md` in repo |
| `SCANNER_OPERATING_RULES.md` | This delivery | Existing `SCANNER_OPERATING_RULES.md` in repo |
| `CATALOGING_RULES_DESIGN.md` | This delivery | Existing `CATALOGING_RULES_DESIGN.md` (v1) in repo — **archive v1 to `/old/` first** |
| `CATALOGING_REVISION_SPEC.md` | This delivery | Existing `CATALOGING_REVISION_SPEC.md` in repo |
| `LESSONS_LEARNED.md` | This delivery (v2 content + L14 + new guardrails 14–16) | Existing `LESSONS_LEARNED.md` in repo |

---

## Files to archive (move to `/old/`, do not delete)

```
/old/
  superseded_designs/
    CATALOGING_RULES_DESIGN_v1_2026-05-04.md     ← move from current CATALOGING_RULES_DESIGN.md (the v1 in repo)
  logs/
    debug_2026-05-04.log                          ← move from current debug.log
  runs/
    <if 83-file mis-classification proposals exist>
      proposal_run_<id>_archived_2026-05-04.csv  ← export from Doc_Proposals before clearing
```

---

## Migration sequence (run in this order)

```powershell
cd C:\GitHub\pro-se-litigation-engine

# 1. Verify clean working tree first
git status
# If anything uncommitted, commit it before migration

# 2. Create /old/ structure
mkdir old
mkdir old\superseded_designs
mkdir old\logs
mkdir old\runs
mkdir old\migrations

# 3. Archive the v1 design doc BEFORE replacing
git mv CATALOGING_RULES_DESIGN.md old\superseded_designs\CATALOGING_RULES_DESIGN_v1_2026-05-04.md

# 4. Archive debug.log
git mv debug.log old\logs\debug_2026-05-04.log

# 5. Drop in the new canonical files (overwrite existing CLAUDE.md, SCANNER_OPERATING_RULES.md,
#    CATALOGING_REVISION_SPEC.md, LESSONS_LEARNED.md, and create CATALOGING_RULES_DESIGN.md fresh)
#    Use copy from your downloaded folder

# 6. Verify naming convention
dir *_v*.md
# Should return: nothing in repo root (empty match)

# 7. Stage and review
git add -A
git status
git diff --staged --stat

# 8. Commit
git commit -m "Align cataloging docs to canonical file set (no v-suffixes); archive v1 to /old/

- Replace CATALOGING_RULES_DESIGN.md with revised version (anchor classes, granular doc_types, contract alignment)
- Update CLAUDE.md to reference unsuffixed filenames (drop _v2 references)
- Update SCANNER_OPERATING_RULES.md to align doc_type starter set with design doc
- Update CATALOGING_REVISION_SPEC.md to reflect three-layer architecture, proposals/promotion split, OCR gate, anchor classes
- Append L14 (auto-classification failure) to LESSONS_LEARNED.md and add guardrails 14-16
- Archive CATALOGING_RULES_DESIGN.md (v1) to /old/superseded_designs/
- Archive debug.log to /old/logs/

Per L13/L14: no _v2/_v3 suffixes in working tree; git provides versioning."
```

---

## .gitignore additions (verify)

Confirm these are present in `.gitignore`. Add any missing:

```
.venv/
.claude/
__pycache__/
*.pyc
*.log
debug.log
credentials.json
.env
.DS_Store
*.tmp
*.swp
~$*
old/runs/
```

Note: `old/runs/` is ignored because run archives can grow large. The `/old/superseded_designs/`, `/old/logs/`, and `/old/migrations/` directories are tracked.

---

## Credentials check (priority — do BEFORE migration commit)

```powershell
# Has credentials.json ever been committed?
git log --all --full-history -- credentials.json

# Is it in .gitignore?
git check-ignore credentials.json
```

Outcomes:
- **Returns commits + ignored:** Credentials were committed historically. They're still on GitHub. Rotate the credentials immediately. Then a separate session can purge git history with `git filter-repo` or BFG.
- **Returns commits + not ignored:** Same as above, plus add to `.gitignore` now.
- **Returns nothing + ignored:** Safe. Continue.
- **Returns nothing + not ignored:** Add to `.gitignore` before the next commit.

Do this check before the migration commit so the migration doesn't accidentally re-commit them.

---

## Post-migration: what's still on you to author

The migration above swaps documents. It does **not** complete the cataloging program work. Outstanding human-authored deliverables, in order:

1. **Doc-type registry starter set** at `app/doc_types/` — one YAML per doc_type from the starter list in `SCANNER_OPERATING_RULES.md` §7. This is the registry layer (Layer 2). The classifier cannot run without it. **You author this, not Claude Code.** Reasons in `CATALOGING_RULES_DESIGN.md` §1.2 (doc-type shapes are user-authored).
2. **Vocabulary entries** for every doc_type, document_family, anchor_class, match_mode, and event_date_basis your starter registry references.
3. **Settings template variables** populated with the eight values from `CLAUDE.md`'s "CASE CONTEXT" section.
4. **First rule** — wait for the classifier to pause on its first UNKNOWN, then author the rule for that document type. Do not pre-author rules; the case will tell you what rules it needs.

After (1)–(3), you can run the classifier. The first run will hit UNKNOWN on the first file, you'll author the first rule (point 4), the classifier will backfill and continue. That's the workflow `SCANNER_OPERATING_RULES.md` is built around.

---

## Sanity check after migration

Open Claude Code. First prompt:

> Read CLAUDE.md, SCANNER_OPERATING_RULES.md, CATALOGING_RULES_DESIGN.md, CATALOGING_REVISION_SPEC.md, and LESSONS_LEARNED.md in that order. Per CLAUDE.md "FIRST-RESPONSE ACKNOWLEDGMENT," confirm with one direct quote from each of the four binding sections of SCANNER_OPERATING_RULES.md (1, 4, 13, 16) and one direct quote from L13 and L14. Then list discrepancies between CLAUDE.md's described structure and what's actually in the repo. Then stop. Do not run anything.

If Claude Code:
- Quotes correctly + lists structure mismatches accurately → migration is good
- Paraphrases instead of quoting → push back, demand quotes
- Tries to run the classifier → push back, the contract is not binding it; investigate why
- Tries to author the doc-type registry on your behalf → push back, that's your job (per `CATALOGING_RULES_DESIGN.md` §1.2)

After the sanity check, you're ready to author the doc-type registry. That's the next session.
