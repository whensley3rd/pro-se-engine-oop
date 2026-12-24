# Open-requirements build checklist

Branch `feature/requirements` from main `4b8d0fa`. Rows are from `REQUIREMENTS.md`
(audit 2026-10-21, so some of its evidence is stale). `[x]` = written on this
branch and covered by the passing local suite (1275 passed, 18 skipped:
Tesseract not installed, intermittent Tk startup, mock-only workbook cases).
`REQUIREMENTS.md` ticks only R025, R030 and R054; other rows have open
acceptance.

Limits of what was written:

- R003: a county-less number blocks its county forms and the reverse; no alias picker.
- R007: tested on synthetic workbooks only. An original with drawings, charts,
  pivots, macros or sheet extensions is refused.
- R008: the SQLite catalog tables remain as a cache the sync rebuilds. Removing
  them is your call (#126). Click-authoring drafts and pauses are not mirrored.
- R016: rules are listed, dry-run and retired; typed authoring is not added.
- R059: only date fields a rule extracted are kept, with basis `unknown`.

## Build, in dependency order

- [x] R003 short and county-qualified case numbers are one case
- [x] R054 "More states planned" text beside the State control
- [x] R011 a moved file keeps its file id
- [x] R024 reviewed changes to inventory rows, logged with prior values
- [x] R025 bulk recatalog: preview, commit, undo by log range
- [x] R059 secondary dates are kept at promotion
- [x] R023 cluster and subgroup review
- [x] R030 random audit sample report
- [x] R007, R008, R009, R022 the Excel ledger working copy (owner decision on #16)
- [x] R029 descriptive names and folder projections from reviewed records
- [x] R014 vocabulary screen
- [x] R016/R017 (operator controls only) list, dry-run and retire rules
- [x] R005 workspace path in Case settings
- [x] R026 per-page combined-PDF markers and the Excerpt_Map sheet
- [x] R048 README for the above

Not built: R015 (document types stay hand-written YAML; `DocTypeRegistry` is
read-only by contract, so an in-app editor needs your go-ahead).

## Already met on main

R002, R004, R010, R021, R046 (ticked in `REQUIREMENTS.md`). R043's SMTP screen
exists (the row's "no UI" note is stale); only live delivery is open.

## Blocked: needs your decision

| Row | What is needed |
|---|---|
| R008 (rest) | How the old per-case event ledger relates to the master workbook's eight event sheets. |
| R012 | First-release media scope: text documents too, or PDF only. |
| R016 | Rule storage: keep SQLite versions, or the spec's YAML files. |
| R017 (rest) | What `confidence_threshold` should do, or retire it. |
| R018 | OCR problems: pause on them, or queue and continue. |
| R028 | Whether SSN/minor/medical detectors are in this release. |
| R035 | Whether to assess portal result caps and date splitting. |
| R042 | Permission to change the frozen `_poll` path (responsiveness, cancel). |
| R044 | Whether original messages (.eml, full headers) must be kept. |
| R047 | Whether an installer is in scope. |
| R049-R053 | Which legacy drafting, ledger, discovery, exhibit and correspondence workflows to adopt. |
| R056 | Go-ahead for the federal assessment (deferred; needs current price research). |

## Blocked: needs live access or your data

| Row | What is needed |
|---|---|
| R031, R019-R022, R026, R058 | The 730-file corpus and your operator run. |
| R032-R034, R036-R041 | An authorized live portal session. R040 also sits beside the frozen CAPTCHA code. |
| R043, R044, R045 | Live SMTP, Gmail and nccourts.gov acceptance. |
| R007 | A run against your real ledger template (not committed: the repo is public). |

## Deferred by the spec, not built

R026 splitting, R027 near-duplicate families, R055 state providers.

## Umbrella rows

R001, R006, R057, R058 close only through their parts. R013 and R015 have no
remaining item that is buildable without real tools or a decision on new types.
