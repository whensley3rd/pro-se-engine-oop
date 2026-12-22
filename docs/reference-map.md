# What to read in the reference repo

`whensley3rd/pro-se-litigation-engine` is the working legacy engine that OOP
ports from. It is read-only: port behavior, never edit or push to it. Most of
it is not worth a session's time. This map says which parts carry proven
behavior OOP still needs and which to skip. Checked against reference `main`
at c1b336b (2026-10-10).

The reference repo holds the owner's own case data, including its root
`CLAUDE.md`, `cases/` and some commit messages. Never copy party names, case
numbers or filings from it into OOP code, docs, issues or commits.

## Read

| Path | Why |
| ---- | --- |
| `app/intake.py`, `app/filestore.py` | Content-reading intake, grouping, rename and organize (issue #44) |
| `app/proposals.py` | Working openpyxl code for the staging workbook (ledger, issue #16) |
| `.claude/skills/chronological-ledger/` | Full ledger schema: Chronological tab columns, other tabs, edit log |
| `.claude/commands/ledger.md`, `.claude/commands/intake.md` | How the ledger and intake were run in practice |
| `.claude/skills/file-naming/`, `.claude/skills/email-ingest/` | Naming convention and cover-message/attachment split |
| `SCANNER_OPERATING_RULES.md`, `CATALOGING_RULES_DESIGN.md`, `CATALOGING_REVISION_SPEC.md`, `LESSONS_LEARNED.md` | Catalog rules OOP follows (pause on unknown, L14, click-to-identify) |
| `reference/portal/` | Saved NC eCourts page source; never guess selectors |
| `packaging/`, `SECURITY-REVIEW.md` | Installer and pre-release security notes, for when those are in scope |
| branch `poc/event-tagger` | Multi-date event extraction with provenance hashes (issue #52) |

## Skip

| Path | Why |
| ---- | --- |
| `app/gui.py`, `app/theme.py` | Qt UI; OOP uses Tk |
| `old/`, `docs/spec_gate/`, `CODEBASE_REVIEW_2026-05-06.md` | Superseded designs and snapshots |
| `cases/` | Private case data |
| `templates/` | Drafting templates, outside the OOP plan |
