## Problem

The engine does not generate the human-readable Excel master ledger required
by the user's previously supplied workbook/templates. Per-case
`CaseFiles/.prose-case-files.json` files are operational download manifests;
they do not satisfy the master-ledger requirement.

Read-only verification found no `.xlsx` or `.csv` master output beneath the
current download destination, `D:\TestDant`. The OOP app has
`CaseSettings.original_ledger_path` and `working_ledger_path` fields, but their
values are empty in the inspected settings and no production workbook
generation/update integration exists. Catalog data is currently in SQLite.

## Template and specification evidence

The supplied original workbook is named `0. Chronological_Ledger.xlsx`.
A backup was located and its workbook sheet names checked without modification.
It contains the eight protected event sheets:

- Misconduct
- Master Violation Count
- NC Bar Correspondence
- Law Enforcement & Agencies
- Active Cases
- Cases During Suspension
- Clerk Verifications
- Counsel Verifications

The sibling legacy repository contains the binding source requirements:

- `../pro-se-litigation-engine/CATALOGING_REVISION_SPEC.md`, sections 1, 2,
  3, 4 and 7.
- `../pro-se-litigation-engine/CLAUDE.md`, hard rules and ledger structure.
- `CATALOGING_RULES_DESIGN.md` and `SCANNER_OPERATING_RULES.md` for the
  associated inventory/proposal/vocabulary contracts.

The required working-copy filename is `0__Chronological_Ledger.xlsx`, placed
accessibly in the destination root. Use the user's supplied workbook/template
and documented schemas; do not invent a replacement spreadsheet or substitute
JSON/CSV for the requested Excel master. Do not publish workbook contents.

## Required behavior

1. Expose/persist the original-template and working-ledger paths through the
   existing settings architecture. Resolve the actual current template path;
   do not hardcode the stale H: drive path from historical notes.
2. Create the working workbook from the supplied template in the selected
   destination, preserving its existing event sheets, formatting, formulas and
   user data. Never modify the original workbook.
3. Populate/update the spec-defined catalog sheets, including
   `File_Inventory`, `Doc_Proposals`, `Doc_Inventory`, `Vocabulary`,
   `Decision_Log`, and applicable `Settings`/`Excerpt_Map` schema, following
   the actual templates and phase semantics. Do not produce merely an empty
   template copy and report the feature complete.
4. Connect actual downloaded case files and existing intake/catalog records
   to the master through stable identifiers, paths, original/saved filenames,
   sizes and checksums. Reconcile saved, verified, unavailable and failed
   downloads and incomplete discovery in the human-readable reporting without
   inventing classifications or legal findings. Do not confuse docket counts,
   case counts and filing-document counts.
5. Preserve the human review gate: classification produces proposals;
   promotion to `Doc_Inventory` remains a separate approved action. Preserve
   append-only decision history and controlled vocabularies. No automatic
   writing into protected case-event sheets.
6. Honor the specified source-of-truth relationship explicitly. The legacy
   specification identifies the Excel ledger as authoritative; do not silently
   replace it with SQLite or a one-off export while calling that equivalent.
7. Make updates resumable/idempotent, retain stable IDs, avoid duplicate rows
   on reruns, preserve user edits, and report missing/invalid templates,
   locked/unwritable workbooks and partial runs clearly. Use atomic working-copy
   saves; interruption must preserve the last valid workbook and completed work.
8. Update contracts first, then production implementation, mocks and affected
   tests. Keep workbook I/O out of Tk, reuse existing worker/service boundaries
   (including DocketWorker when invoked by a docket job), and preserve progress
   and cancellation. Do not introduce a competing docket job system.
9. Give the user a clear generated-workbook path in completion reporting.
   Ledger generation failures must not be reported as a fully successful
   end-to-end document workflow.

## Acceptance / focused verification

- Starting from the configured supplied template and actual saved case files,
  the workflow produces a populated, human-readable
  `<destination>/0__Chronological_Ledger.xlsx` that opens successfully in Excel
  or an equivalent reader, with the expected schema/formatting.
- The original's hash and protected event-sheet contents remain unchanged.
- Workbook rows reconcile to real files and durable inventory/download IDs;
  recorded paths, sizes and checksums are accurate. Missing files, individual
  failures and incomplete collection remain visible rather than implied absent.
- Reruns update the same working ledger without duplicate inventory rows,
  lost decisions or overwritten user data. Reviewed/unreviewed records retain
  the correct proposal/inventory separation.
- Cancellation, interrupted saves, a locked workbook, invalid template and
  failed output writes preserve prior valid output and surface actionable errors.
- Add focused contract, workbook round-trip, worker and UI reporting tests;
  run boundary validation and `git diff --check`. Do not rerun unrelated tests.
- Report automated verification separately from real workbook/UI validation.

Related: #9 (complete document workflow), #12 (original filing downloads).

## Handoff constraint

This request is to file the issue only. Implementation is deferred until the
user starts a new session after updating the workflow/template elsewhere.
Preserve all uncommitted work and do not restart or interfere with the running
app/browser.
