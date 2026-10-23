# /ledger — Chronological ledger operations

The ledger is the case's source of truth. Every count, date, dollar amount, exhibit reference, and filing must reconcile to it.

## Sub-commands

Ask the operator which (or infer from context):

### `view` — query the ledger
- "Show all rows from <date> to <date>"
- "Show all rows tagged <type>"
- "Show all rows referencing <party> or <case>"
- "Show all rows flagged NEEDS VERIFIED"

Read `cases/<case>/ledger.xlsx` using openpyxl/pandas. Output as a clean table. Limit to 30 rows; offer to drill down.

### `append` — add a new row
Always run from `/intake` — never freehand. If operator wants to add a row directly, route them through `/intake` workflow Steps 5–7 only.

### `update` — modify a row
- Operator must specify row by date + descriptor (no row-number-only edits)
- Show before/after diff
- Append a comment column entry: `UPDATED YYYY-MM-DD: <reason>`
- Wait for approval before writing

### `audit` — consistency check
Load `.claude/skills/audit/SKILL.md` (if not present, see below).

Run these checks against the ledger:
1. Date format consistency (YYYY-MM-DD)
2. Party name consistency (e.g., do not mix "J. Smith" / "John Smith" / "Defendant" without an alias mapping in the Parties tab)
3. Exhibit letters: do any letters appear twice?
4. Dollar amounts: are they self-consistent across rows that should match?
5. Case numbers: standardized format?
6. NEEDS VERIFIED rows: list them all
7. Orphan rows: any document referenced in scripts/briefs but missing from ledger?

Output as a numbered findings list. Do not auto-fix — flag for operator decision.

### `export` — generate filtered export
- "Export Phase 3 source documents as a clean exhibit-prep table"
- "Export all OC correspondence chronologically"
- "Export all NEEDS VERIFIED items"

Output as `.xlsx` or `.md` to `cases/<case>/notes/`.

## Hard rules

- **Never edit the ledger silently.** Always show before/after.
- **Never trust prior-session counts.** Re-read the ledger this session.
- **Never delete rows.** Mark deprecated with a status column entry.
- **Always preserve the original source path** for every row.
