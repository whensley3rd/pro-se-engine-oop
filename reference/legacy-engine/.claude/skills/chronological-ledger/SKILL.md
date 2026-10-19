---
name: chronological-ledger
description: >
  Schema, intake rules, and audit logic for the case chronological ledger
  (ledger.xlsx). Use whenever the user is appending, editing, viewing, or
  reconciling the ledger; or whenever any draft needs to source a count,
  date, dollar amount, or case reference. The ledger is the single source
  of truth for all case facts.
---

# Chronological Ledger Skill

## ROLE OF THE LEDGER

The ledger is the **only** source of truth for case facts. Every numeric assertion, date, dollar amount, case number, party name, and filing reference in any draft must trace to a specific ledger row read in the current session. Hardcoded values in instructions, skills, or drafts are forbidden. Inheritance of values across drafts without re-verification is the documented root cause of compounding error.

## STANDARD TAB SCHEMA

A new case ledger should have at minimum these tabs. The user may add case-specific tabs.

### `Chronological` (master event log)

| Column | Notes |
|---|---|
| `row_id` | Auto-increment, never reused. |
| `operative_date` | YYYY-MM-DD. The date the event happened (filing date, signature date, sent date). Not the date entered into the ledger. |
| `entry_date` | YYYY-MM-DD. When this row was added. |
| `event_type` | Controlled vocabulary: filing / order / discovery-served / discovery-received / production / correspondence / hearing / verification / fact / other. |
| `actor` | Who did the thing (party name, counsel, court, third party). |
| `counter_party` | Who received it / was opposite. |
| `case_no` | The case in which this event occurred (may differ from the active case if cross-referencing). |
| `doc_type` | Specific type: Motion / Response / Notice / Order / Affidavit / Email / Letter / Discovery Request / Discovery Response / etc. |
| `description` | One-line plain-English description. |
| `key_facts` | Bullet list of substantive facts established or asserted by the document. |
| `dollar_amounts` | Any dollar figures asserted, with what they represent. |
| `dates_referenced` | Any other dates referenced in the document. |
| `parties_referenced` | Any persons/entities named. |
| `exhibit_letter` | If admitted as an exhibit, the current scheme letter; else blank. |
| `bates_range` | If produced in discovery, the Bates range. |
| `filename` | Path under cases/<case>/ to the renamed file. |
| `source_filename` | Original filename as received, preserved as backup. |
| `classification` | (P) Proof / (A) Allegation / (I) Inference — for facts that may be cited in drafts. |
| `verified` | TRUE / FALSE / NEEDS VERIFIED. |
| `verified_by` | Name + date if verified by a third party (clerk, counsel, agency). |
| `cross_refs` | row_ids of related rows. |
| `flags` | Any of: deadline / sworn / admission / privilege / rule-11 / impeachment / contradiction. |
| `notes` | Free-form. |

### `Parties`
Names, addresses, NC Bar #s, emails, phone, role (party / counsel / witness / clerk / judge / agency).

### `Authorities`
Statutes, rules, and cases cited in the case. Every entry: citation, date verified, source URL or reference path, brief proposition.

### `Hearings`
Date, time, location, judge, motions to be heard, outcome, transcript path.

### `Filings_filed-by-us` / `Filings_filed-against-us`
Filing date, doc type, description, ledger row_id of the underlying event, response window, response status.

### `Discovery`
Each set of requests/responses, served-date, response-due-date, response-served-date, deficiency-status.

### `Verifications`
Clerk and counsel verifications: who, what was asked, date asked, response, response date, source-doc path.

### `Ledger_Edit_Log`
Every edit to a historical row: row_id, column, before, after, timestamp, reason.

## INTAKE RULES

When appending a row:

1. **Read the source document first.** Do not enter facts from memory.
2. **Operative date comes from the document**, not from when the row is being entered. Filing date for filings; signature date for sworn documents; sent date for correspondence.
3. **One event = one row.** A cover email with an attachment is two events: one for the email, one for the attachment.
4. **`description` is plain English.** Other lawyers and pro-se litigants must be able to read it without the underlying document.
5. **`key_facts` are atomic.** One assertion per bullet, sourced to a specific page or paragraph of the source document.
6. **`classification` is mandatory** for any fact that will be cited in a draft.
7. **`verified` defaults to NEEDS VERIFIED** for any third-party assertion until a clerk/counsel/agency confirms.
8. **`exhibit_letter` is blank until the document is included in a filed Notice of Supplemental Exhibits or AOC-G-150 evidence log.** Never assign letters in working drafts.
9. **`filename` and `source_filename`** are both required. The renamed file goes in the case folder; the original name is preserved for chain-of-custody.

## AUDIT RULES

Run on demand or before any filing:

1. **Date sanity:** any operative_date in the future or before the case opened?
2. **Verified status:** every NEEDS VERIFIED row listed for user attention.
3. **Filename/file-on-disk consistency:** every row's filename actually exists at the path?
4. **Exhibit-index agreement:** every row with exhibit_letter appears in the current exhibit index with the same letter and matching description?
5. **Cross-tab integrity:** every case_no in Chronological appears in Parties (if a person/entity) or Hearings (if a hearing) where applicable?
6. **Sworn-statement contradictions:** for each party, list all rows where they made sworn assertions; flag pairs that may be contradictory.
7. **Filing/response pairs:** every Filing has a corresponding response window tracked.

## HARD RULES

- **Never edit a historical row without logging the edit.**
- **Never delete a row.** Mark it `superseded` and explain why in `notes`.
- **Numbers cited in drafts come from a live read this session.** Hardcoding numbers in any other file (instructions, skills, drafts) is forbidden.
- **NEEDS VERIFIED beats a guess.** Always.
- **A document that doesn't exist on disk doesn't exist in the case.** If the row asserts a document, the file must be in the case folder.
