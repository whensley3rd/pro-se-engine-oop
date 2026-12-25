# Validation checklist

Operator runs that need your data or a live service. Mark each step PASS or
FAIL. **This repository is public:** never paste case numbers, names, file
contents, passwords or screenshots of case data into an issue or commit. Report
step numbers, counts and error messages with personal details removed.

Before any section: close the application and copy its database
(`Documents/ProSe Engine/app.db` unless you use `--db`) somewhere safe.

## Before you start

1. Run the application from a checkout of the branch under test:
   `python main.py`.
2. Install Tesseract (default folder `C:\Program Files\Tesseract-OCR`), or
   scanned PDFs cannot be read.
3. Create the case: fill all eight template variables in **Case settings**,
   **Save settings**. Sections A and B use it.

## A. Excel ledger, on a copy of your real template (R007-R009)

| # | Action | Expected | Result |
|---|---|---|---|
| A1 | Copy your template to a trial folder. In **Case settings**, set **Original ledger** to the copy and **Working ledger** to an empty trial folder, then **Save settings**. | Saved without error. | |
| A2 | **Ledger** tab, **Sync ledger**. | `0__Chronological_Ledger.xlsx` appears in the trial folder. A template with drawings, charts, pivot tables, macros or sheet extensions is refused with a message instead. | |
| A3 | Open the working copy in Excel. | Your own sheets, formulas and formatting are unchanged; catalog sheets are filled. | |
| A4 | Compare your template copy with the original you copied it from. | Unchanged. | |
| A5 | Edit one value in `Doc_Inventory` (after section B has records), save, close Excel, **Sync ledger**. | The app shows the new value. | |
| A6 | With the workbook open in Excel, **Sync ledger**. | A "locked" message; nothing lost. | |

Report: which steps failed, the message shown, and for A2 which Excel features
your template uses.

## B. 730-file corpus run (R031, R019-R022, R026, R058)

Full instructions for the command are in `docs/legacy-corpus-backfill.md`.

| # | Action | Expected | Result |
|---|---|---|---|
| B1 | `python -m scripts.legacy_corpus_backfill --source-root "<730-file folder>"` | `pdf_count` 730, `non_pdf_count` 0, `invalid_pdf_count` 0, `accepted` true. Nothing changed. | |
| B2 | Start the app and select the case from **Before you start**. | Its settings are there. | |
| B3 | Find the case id: `python -c "import sqlite3,sys; print(sqlite3.connect(sys.argv[1]).execute('select id, case_number from cases').fetchall())" "<app.db>"` | Your case with its id. | |
| B4 | Close the app. Run B1's command again, adding `--apply --db "<app.db>" --case-id <id> --backup-dir "<new folder>"`. | Backup files are written; the batch reports `files_seen` 730. | |
| B5 | Run the same command again with a different new backup folder. | No new files are added. | |
| B6 | **Classify** tab: **Start run**, **Step**. At each pause, author a rule or Skip. | It never continues past a pause by itself. | |
| B7 | Close the app during a pause, reopen, **Resolve pause...** | The same pause returns. | |
| B8 | After authoring a rule, choose Reload at the pause. | Earlier unknown files it matches are picked up. | |
| B9 | **Review** tab: **Promote to inventory** for a few proposals, **Reject** one. | Inventory and **Decision log** show each decision. | |
| B10 | **Audit** tab: **Draw sample**; open each sampled file. | Recorded type and date match the document. | |
| B11 | **Ledger** tab: **Sync ledger**, open the workbook. | Row counts match the app. | |
| B12 | Spot-check the originals folder. | No file renamed, moved or changed. | |

Report: the B4 counts, how many files paused and why (counts by reason), audit
errors out of the number sampled, and any file that was misclassified (describe
the kind of document, not its contents).

## C. Live portal session (R032-R041)

| # | Action | Expected | Result |
|---|---|---|---|
| C1 | **Docket** tab: **Open debug Chrome**. | Chrome opens on the portal. | |
| C2 | Save and **Run selected search** once per **Mode**: Attorney bar number, Case number, Party name, Filing date range. | Each finishes; its count matches what the portal page shows. | |
| C3 | Repeat one search with **Filed from** / **Filed to**, then the same search with both blank. | The blank run is not narrowed by the earlier dates. | |
| C4 | Solve the image CAPTCHA if asked. | The run continues. | |
| C5 | **Download dockets + case files** for a search whose case count you know. | A docket for every case; original filings saved under each case folder. | |
| C6 | Run C5 again. | Existing files are skipped, none overwritten. | |
| C7 | Start C5 and click **Cancel** partway. | It stops and reports a partial result, not success. | |
| C8 | Result limit (R035): run the widest attorney search you have, no date filter. Note the count the portal states and the count the app lists. Then run it split into two date ranges. | The two halves add up to the unfiltered count. If the unfiltered count is lower, or is a round number such as 100 or 200, the portal is capping results. | |

Report: for C2, C5 and C8 the portal's count and the app's count; for any
failure, the message and the last lines of `debug.log` with case details removed.

## D. Gmail, SMTP and nccourts.gov (R043-R045)

| # | Action | Expected | Result |
|---|---|---|---|
| D1 | **Mail** tab: choose your OAuth client file, **Connect** (setup is in the README). | Browser consent, then your address is shown. | |
| D2 | **Search**, pick two messages with attachments, choose a **Destination folder**, **Import selected**. | A PDF of each message, its attachments, and the original `.eml` under `_Original_Messages`. | |
| D3 | Open the files and compare with Gmail. | Sender, recipients, date, subject and body match; attachments open. | |
| D4 | Import the same messages again. | Counted as skipped. | |
| D5 | Set the environment variable `PRO_SE_ENGINE_MASTER_KEY` to a passphrase of your choosing, start the app, **Notifications** tab: fill in SMTP, **Save settings**, **Send test**. | The test email arrives. | |
| D6 | **Schedule** tab: tick **Re-run the saved searches automatically**, short waits, **Save schedule**; leave the app open past the due time. | A batch appears. The window may not respond while it runs (R042). | |
| D7 | **Forms** tab: download each **Listing** to an empty folder. | PDFs arrive; the count is comparable with nccourts.gov. | |
| D8 | Download the same listing again. | Nothing is overwritten. | |

Report: which steps failed with the message shown, and for D7 the app's count
against the site's.
