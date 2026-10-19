# Cataloging Program Revision — Specification

**Purpose:** Revise the existing file-cataloging program to eliminate first-exemplar bias and harden against six prioritized failure modes. The program intakes thousands of mixed-medium files and produces a structured file inventory that feeds the existing `0__Chronological_Ledger.xlsx` event sheets. There needs to be a place in Setup tab that identifies where the original ledger lives...but instead of modifiying that ledger, create a new copy to update in the destination folder somewhere it's easily accessible like in the root folder.

**Read this whole document before writing code.** Several sections are interdependent; partial implementation will reintroduce the bugs being fixed.

---

## 1. Existing state and explicit assumptions

- The ledger lives in `0__Chronological_Ledger.xlsx`, organized as *event chronologies* across multiple sheets (Misconduct, NC Bar Correspondence, Law Enforcement, etc.). **Preserve these sheets unchanged.**
- Current program does identification, categorization, renaming, and analysis in one pass per file. This is the root cause of first-exemplar bias and must be split (see §3).
- Originals are stored elsewhere; the program operates on copies. **Reaffirm: originals are immutable.** No code path writes to the originals tree.
- PDFs have been OCR'd. OCR text quality is variable and untrusted by default.

If any of these assumptions are wrong, **stop and surface the discrepancy** before refactoring.

---

## 2. Architectural principles (binding)

These are the principles every implementation decision must satisfy. If a design choice violates one of these, redesign — don't patch.

1. **Medium ≠ content.** The pipeline routes by *medium* (PDF, text/docx, image, video, audio, native export). Categorization happens *within* a medium-specific stage, never across.
2. **The unit of analysis is the logical document, not the file.** A 40-page PDF can be 1 logical document or 13. The schema must support `parent_file_id` + `page_range` so logical documents can point to their physical container.
3. **The xlsx ledger is the source of truth. Filenames are a projection of the ledger, generated last.** No identification logic reads from filenames.
4. **Tags in multiple dimensions; folders are output, not input.** Folder structure is regenerated from ledger queries on demand. The program must not depend on folder location for any classification logic.
5. **Stable IDs at intake, never reused.** Every physical file gets a permanent `file_id` (e.g., `F00001`) on first ingestion. Every logical document gets a permanent `doc_id` (e.g., `D00001`). IDs survive renames, moves, splits, and merges.
6. **Append-only history.** Reclassifications, splits, and merges are logged with timestamp and reason. Never silently overwrite a prior classification.
7. **Pre-commit dimensions, not values.** Controlled vocabularies for `doc_type`, `medium`, `source`, `custodian`, and `issue_tag` are defined in a separate vocabulary sheet and validated on write. Free-text into category fields is a bug.
8. **`UNKNOWN_PENDING_REVIEW` is a valid value.** A wrong guess is worse than a deferred decision. Confidence below threshold → unknown, never a guess.
9. **Relevance is a deep-pass decision, not an intake decision.** Phase 1 captures descriptively, never argumentatively. No `is_relevant` field is populated before Phase 3.
10. **Reversibility.** Any classification decision must be reversible by a single bulk update against the ledger, not by re-running the pipeline.

---

## 3. Pipeline phases

The program must be refactored into discrete phases. Each phase is independently runnable, idempotent, and resumable. State lives in the ledger, not in process memory.

### Phase 0 — Vocabulary lock
- Read `Vocabulary` sheet (create if missing). Contains controlled values for `medium`, `doc_type`, `source`, `custodian`, `issue_tag`, `privilege_class`.
- Validate: every controlled-vocab field on every write. Reject unknown values rather than silently coerce.

### Phase 1 — Intake (every file, fast, shallow)
- One row per *physical file* in the `File_Inventory` sheet.
- Compute and store: `file_id` (permanent), `sha256`, `intake_date`, `original_path`, `original_filename`, `medium` (auto-detected by extension + magic bytes), `mime_type`, `byte_size`, `pages` (PDFs only), `ocr_quality_flag` (`good|poor|none|n/a`), `source` (controlled vocab, supplied at run time per batch).
- **No identification, no doc_type guess, no event_date.** Phase 1 is content-blind.
- Idempotent: re-running Phase 1 on the same tree updates `last_seen` but does not create duplicate rows.

### Phase 2 — Routing
- Each file in `File_Inventory` is assigned to a medium-specific queue.
- Queues this revision must support: `pdf_text`, `pdf_scanned`, `text_doc` (.txt, .docx, .md, .rtf), `image`, `video`, `audio`, `native_export` (.csv, .vcf, .ics, chat .txt, .eml).
- **This revision implements `pdf_text`, `pdf_scanned`, and `text_doc` only.** `image` and others are stubbed (rows go to a deferred queue with `phase2_status=deferred`).

### Phase 3 — Identification (per medium)
For PDF/text-doc queues:
- For each physical file, decide whether it is a single logical document or a composite. If composite, propose splits (page ranges) and write candidate logical-document rows to `Doc_Inventory` with `split_status=proposed` for human confirmation.
- For each logical document, populate: `doc_type` (controlled vocab or `UNKNOWN_PENDING_REVIEW`), `event_date`, `event_date_basis` (which date this is — see §5.3), `custodian`, `author`, `signer`, `sender`, `subject_party`, `institution` (if applicable), `account_identifier_last4` (if applicable), `description_neutral` (one descriptive sentence, no argumentation).
- Write a `confidence` score per identified field. If overall confidence < threshold (configurable, default 0.7), force `doc_type=UNKNOWN_PENDING_REVIEW` regardless of best guess.
- **Never read the filename to derive any of these fields.**

### Phase 4 — Deduplication and family linking
- Compute `content_hash` per logical document (post-split).
- Group rows with identical or near-identical content into a `document_family_id`. Near-identical = same content with different provenance (e.g., your download vs. discovery production with Bates).
- Mark one row per family as `canonical=true`; siblings retain their own provenance.

### Phase 5 — Privilege / sensitivity flagging
- Pattern-match for: attorney-client communication markers, medical record markers, financial account numbers (full PAN, SSN, DOB of minors, etc.).
- Set `privilege_class` (controlled vocab: `none|attorney_client|work_product|medical|financial_pii|minor_pii|other`).
- Phase 5 runs at intake of identification, not later. A document never reaches downstream output without a privilege class set.

### Phase 6 — Renaming and folder projection
- Generate filenames from ledger fields per a documented template. Template lives in config, not code.
- Generate folder structure as a projection of ledger queries. Multiple projections allowed (by-issue, by-custodian, by-date) — produced as symlinks or copies into separate output trees, never by moving canonical files.
- This phase is the **only** phase that touches filenames or folder structure.

### Phase 7 — Audit pull
- Random-sample N rows from each completed phase per run; emit a review report. Catches solo-reviewer fatigue drift (the user reviews their own earlier work).

---

## 4. Ledger schema additions

Add the following sheets to `0__Chronological_Ledger.xlsx`. Existing sheets are not modified.

### `File_Inventory` (Phase 1 output)
`file_id, sha256, intake_date, original_path, original_filename, medium, mime_type, byte_size, pages, ocr_quality_flag, source, batch_id, last_seen, phase2_status, notes`

### `Doc_Inventory` (Phase 3 output, the file-inventory ledger)
`doc_id, parent_file_id, page_range, split_status, doc_type, doc_type_confidence, event_date, event_date_basis, secondary_dates_json, custodian, author, signer, sender, subject_party, institution, account_identifier_last4, description_neutral, content_hash, document_family_id, canonical, privilege_class, issue_tags, excerpt_of_doc_id, status, last_modified, modified_by`

### `Vocabulary`
One row per allowed value. Columns: `field_name, value, definition, added_date, deprecated`. Deprecated values remain readable for old rows but are rejected on new writes.

### `Decision_Log` (append-only)
`log_id, timestamp, doc_id_or_file_id, action (classify|reclassify|split|merge|relevance_change|privilege_change), from_value, to_value, reason, actor`

### `Excerpt_Map`
`excerpt_doc_id, source_doc_id, page_range_in_source, purpose`

---

## 5. Failure-mode hardening (the prioritized six)

### 5.1 Multi-doc PDFs / splitting
- Phase 3 includes a heuristic split detector: page-level signals (cover sheets, blank-page separators, header/footer changes, Bates-stamp jumps, repeated "Page 1 of N" reset).
- Splits are *proposed*, not auto-committed. Logical doc rows are written with `split_status=proposed` until human confirmation flips them to `confirmed`.
- A logical document split from a parent retains `parent_file_id` and `page_range` so siblings are queryable as a group.
- A merge operation is supported (two proposed splits judged to be one document) and logged in `Decision_Log`.

### 5.2 Near-duplicates across sources
- `content_hash` computed on normalized text (whitespace collapsed, OCR confidence-weighted), not on raw bytes — bytes differ across re-scans of identical content.
- Family grouping uses fuzzy match (e.g., MinHash or cosine similarity on shingles) above a threshold; below threshold are independent.
- Each family member retains its own `source`, `provenance`, and Bates range. Canonical selection is configurable (prefer native > printed > scanned, prefer earliest intake within tier).
- Querying for "all copies of this statement" is a single query against `document_family_id`.

### 5.3 Date ambiguity
- A logical document has exactly one `event_date` and one `event_date_basis`. Allowed bases (controlled vocab): `statement_period_end, drafted, executed, signed, filed, served, sent, received, depicted, captured, scanned, pdf_created, unknown`.
- All other detected dates go in `secondary_dates_json` as `{basis: date}` pairs. Nothing is discarded.
- Selection rule: per `doc_type`, the canonical basis is fixed in the Vocabulary sheet (e.g., `bank_statement` → `statement_period_end`; `court_filing` → `filed`; `screenshot_of_message` → `depicted`).
- For images (when implemented later): `event_date` is `depicted` if a visible timestamp exists in the image, else `captured` from EXIF, else `unknown`. Never `pdf_created` or filesystem mtime.

### 5.4 Taxonomy drift / vocab lock
- `doc_type`, `medium`, `source`, `custodian`, `issue_tag`, `privilege_class`, `event_date_basis` are validated against `Vocabulary` on every write.
- Adding a new value requires an explicit edit to `Vocabulary` (logged with date). The program will not auto-create vocabulary values from observed data.
- Renaming a vocabulary value triggers a guided bulk update: deprecate old value, add new, write `Decision_Log` entries for each affected row, then update.

### 5.5 Reversibility / bulk re-tagging
- Provide a CLI command: `recatalog --where "<query>" --set "<field>=<value>" --reason "<text>"`.
- Implementation: writes new values, writes corresponding `Decision_Log` rows, never deletes prior state. A `--dry-run` flag is mandatory and shows affected rows before committing.
- Undo: `recatalog --undo <log_id_range>` reverses a previous bulk action by replaying inverse from `Decision_Log`.

### 5.6 Privilege flagging at intake
- Phase 5 runs before any document is exported, renamed, copied to a projection tree, or otherwise leaves the intake area.
- Detectors: regex + heuristic for SSN, full account numbers, DOB patterns near minors' names, attorney-client header markers, medical record indicators (CPT/ICD codes, medical letterhead lists).
- A document with `privilege_class != none` requires explicit confirmation before Phase 6 will include it in any non-privileged projection.
- Never log the privileged content itself in `Decision_Log` — log the doc_id and the class, not the matched text.

---

## 6. Out of scope for this revision (do not implement, but design must accommodate)

- Image / video / audio identification pipelines (Phase 2 must route to deferred queue, schema must already support them).
- Automated relevance scoring. Relevance is human-decided in deep pass.
- External DMS export. Ledger remains the canonical store.
- OCR re-runs. The program trusts existing OCR output but flags quality.

---

## 7. Acceptance criteria

The revision is complete when all of the following are true:

1. Running the full pipeline on a fresh copy of the existing file tree produces a populated `File_Inventory` and `Doc_Inventory` with no rows containing free-text vocabulary violations.
2. A deliberately-introduced multi-document PDF produces multiple proposed-split rows, each with a distinct `doc_id` and a shared `parent_file_id`.
3. Two copies of the same statement (one native download, one Bates-stamped discovery production) end up in the same `document_family_id`, both flagged with their distinct provenance.
4. A bank statement and a court filing in the same batch have different `event_date_basis` values, both pulled from the Vocabulary canonical-basis rule for their `doc_type`.
5. `recatalog --dry-run` shows a planned change without writing; the same command without `--dry-run` writes both the change and a `Decision_Log` entry; `--undo` reverses it.
6. A document containing a full SSN is flagged `privilege_class=financial_pii` before Phase 6 runs and is excluded from non-privileged projections by default.
7. Re-running any phase on already-processed rows is a no-op (idempotency).
8. Deleting the entire output folder tree and re-running Phase 6 reproduces the same projections from the ledger alone.

---

## 8. Implementation notes

- Language and libraries: continue with the existing stack unless it cannot satisfy the principles above. If a switch is proposed, justify against §2 first.
- Ledger I/O: prefer `openpyxl` for read/write; do not hold the file open across long phases. Each phase reads, processes, writes, closes.
- Concurrency: Phase 1 can parallelize across files. Phases 3+ should serialize per logical document to keep `Decision_Log` ordering meaningful.
- Logging: separate from `Decision_Log`. Operational logs (errors, timings) go to a normal log file; `Decision_Log` is data-level provenance only.
- Configuration: no magic numbers in code. Confidence thresholds, vocabulary path, ledger path, projection templates all live in a config file.

---

## 9. First deliverable

Before writing migration code, produce:

1. A diff of the current program against this spec — what already conforms, what conflicts, what's missing.
2. A migration plan that brings existing rows under the new schema without losing data, including a one-time script to backfill `file_id` and `sha256` for already-cataloged files.
3. A populated `Vocabulary` sheet draft based on the doc_types observed in the existing event sheets — for human review before lock.

Stop and present these three artifacts before refactoring code.
