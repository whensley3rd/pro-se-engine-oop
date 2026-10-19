# /audit — Cross-document consistency check

Run periodically and before any major filing. Catches the failure modes in `LESSONS_LEARNED.md`.

## Sub-commands

### `quick` — fast pass on the active case
1. Ledger NEEDS VERIFIED rows — list them
2. Date format inconsistencies
3. Party name inconsistencies
4. Open deadlines (Pending status, due date < today + 14)
5. Exhibit letter collisions in the current scheme

### `full` — comprehensive audit
Adds to `quick`:
6. **Cite-check rerun** on every draft in `cases/<case>/pleadings/` and `cases/<case>/notes/` that's been touched in the last 30 days
7. **Cross-reference** — every exhibit letter referenced in a draft exists in the exhibit index
8. **Cross-reference** — every dollar amount, count, and date in a draft matches the ledger
9. **Language discipline** — scan drafts for prohibited terms per case `CLAUDE.md` (e.g., "perjury," "warning," "romance")
10. **Date-window correctness** — any factual claim that depends on a regulatory or factual window (e.g., a license-suspension period, a discovery period, a statute-of-limitations period) must be tied to the documented start/end dates in the case CLAUDE.md frozen anchors. Cross-check against any lessons in LESSONS_LEARNED that flag window-drift failures.
11. **Project-instruction drift** — does case `CLAUDE.md` still match the latest skills and recent rulings? (L12)
12. **File-naming compliance** — do all files in case folders match the convention?

### `pre-filing` — run before any filing leaves
The full audit, but blocking:
- If ANY check fails, STOP and report.
- Operator must explicitly override before the draft can be finalized.

## Output

A numbered findings list with severity (BLOCK / WARN / INFO) and action recommendation.

```markdown
# Audit Report: <case>
**Date:** YYYY-MM-DD
**Mode:** quick / full / pre-filing

## BLOCK (must fix before filing)
1. ...

## WARN (should fix soon)
1. ...

## INFO (FYI)
1. ...

## Open NEEDS VERIFIED
- ...
```

## Hard rules

- **Audits do not auto-fix.** Findings are surfaced to the operator. Operator chooses what to address.
- **Audits do not edit ledgers, exhibits, or drafts.** Read-only operation.
- **Pre-filing audit is binding.** Operator can override, but the override is logged in the ledger.
