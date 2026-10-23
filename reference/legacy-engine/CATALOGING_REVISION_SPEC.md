# Cataloging Program Revision — Specification

**Purpose:** Specify the file-cataloging program for a pro-se litigation engine. The program intakes thousands of mixed-medium files and produces a structured file inventory feeding `0__Chronological_Ledger.xlsx`. This document is the master architectural contract; `CATALOGING_RULES_DESIGN.md` and `SCANNER_OPERATING_RULES.md` elaborate the classifier engine and runtime workflow respectively.

**Read this whole document before writing code.** Several sections are interdependent; partial implementation reintroduces the bugs being fixed (Lesson L14).

---

## 1. Existing state and explicit assumptions

- The ledger lives in `0__Chronological_Ledger.xlsx` (the working-copy name used throughout these documents; the original on disk is named `0. Chronological_Ledger.xlsx` and is never modified), organized as *event chronologies* across multiple sheets (Misconduct, NC Bar Correspondence, Law Enforcement, Active Cases, Cases During Suspension, Clerk Verifications, Counsel Verifications, Master Violation Count). **Preserve these sheets unchanged.**
- The Setup tab identifies where the original ledger lives. The cataloging program **does not modify the original ledger**; it operates on a working copy in the destination folder, accessible from the repo root.
- The original program did identification, categorization, and naming in one pass per file. This is the root cause of first-exemplar bias (Lesson L14) and has been refactored into discrete phases (§3).
- Originals are stored elsewhere; the program operates on copies. **Originals are immutable.** No code path writes to the originals tree.
- PDFs have been OCR'd. OCR text quality is variable and untrusted by default (§5.7).

If any of these assumptions are wrong, **stop and surface the discrepancy** before refactoring.

---

## 2. Architectural principles (binding)

These are the principles every implementation decision must satisfy. If a design choice violates one of these, redesign — don't patch.

1. **Medium ≠ content.** The pipeline routes by *medium* (PDF, text/docx, image, video, audio, native export). Categorization happens *within* a medium-specific stage, never across.
2. **The unit of analysis is the logical document, not the file.** A 40-page PDF can be 1 logical document or 13. The schema must support `parent_file_id` + `page_range` so logical documents can point to their physical container.
3. **The xlsx ledger is the source of truth. Filenames are a projection of the ledger, generated last.** No identification logic reads from filenames or folder paths.
4. **Tags in multiple dimensions; folders are output, not input.** Folder structure is regenerated from ledger queries on demand.
5. **Stable IDs at intake, never reused.** Every physical file gets a permanent `file_id`; every logical document gets a permanent `doc_id`; every classifier proposal gets a permanent `proposal_id`. IDs survive renames, moves, splits, merges, and re-runs.
6. **Append-only history.** Reclassifications, splits, merges, and rule edits are logged with timestamp and reason. Never silently overwrite a prior decision.
7. **Pre-commit dimensions, not values.** Controlled vocabularies for `doc_type`, `document_family`, `medium`, `source_context`, `custodian`, `issue_tag`, `privilege_class`, `event_date_basis`, `anchor_class`, `match_mode` are defined in the `Vocabulary` sheet and validated on every write. Free-text into category fields is a bug.
8. **`UNKNOWN_PENDING_REVIEW` is a valid value.** A wrong guess is worse than a deferred decision. Confidence below threshold or no rule match → unknown, never a guess. The vocabulary and doc_type value is the lowercase `unknown_pending_review`; uppercase forms in prose and status fields refer to that same value.
9. **Relevance is a deep-pass decision, not an intake decision.** Phase 1 captures descriptively, never argumentatively. No `is_relevant` field is populated before Phase 3.
10. **Reversibility.** Any classification decision must be reversible by a single bulk update against the ledger.
11. **Three-layer classification architecture.** Vocabulary → Doc-Type Registry → Rule Library. Each layer is human-authored. The classifier validates rules against the registry at load time. See `CATALOGING_RULES_DESIGN.md` §2.
12. **Proposals/promotion split.** The classifier writes only to `Doc_Proposals`. Promotion to `Doc_Inventory` is a separate, human-gated action. This is the structural defense against the L14 failure mode (auto-classification without pause).
13. **Anchor classes are required.** Each doc_type declares the minimum anchor classes a rule must satisfy. Prevents structurally weak rules from binding. See `CATALOGING_RULES_DESIGN.md` §5.7.

---

## 3. Pipeline phases

The program is refactored into discrete phases. Each phase is independently runnable, idempotent, and resumable. State lives in the ledger, not in process memory.

### Phase 0 — Vocabulary lock

- Read `Vocabulary` sheet (create if missing). Contains controlled values for all dimensions in §2.7.
- Validate every controlled-vocab field on every write. Reject unknown values rather than silently coerce.
- Adding a new value requires an explicit edit to `Vocabulary` (logged with date). The program does not auto-create vocabulary values from observed data.

### Phase 1 — Intake (every file, fast, shallow)

- One row per *physical file* in the `File_Inventory` sheet.
- Compute and store: `file_id`, `sha256`, `intake_date`, `original_path`, `original_filename`, `medium` (auto-detected by extension + magic bytes), `mime_type`, `byte_size`, `pages` (PDFs only), `ocr_quality_status`, `ocr_char_count_first5pages`, `source_context` (controlled vocab, supplied at run time per batch).
- **No identification, no doc_type guess, no event_date.** Phase 1 is content-blind.
- Idempotent: re-running Phase 1 on the same tree updates `last_seen` but does not create duplicate rows.

### Phase 2 — Routing

- Each file in `File_Inventory` is assigned to a medium-specific queue.
- Queues: `pdf_text`, `pdf_scanned`, `text_doc` (.txt, .docx, .md, .rtf), `image`, `video`, `audio`, `native_export` (.csv, .vcf, .ics, chat .txt, .eml, .msg).
- **The first revision implements `pdf_text`, `pdf_scanned`, and `text_doc` only.** Other media route to deferred queue with `phase2_status=deferred`.

### Phase 3 — Identification (per medium)

For PDF/text-doc queues, governed by:
- `CATALOGING_RULES_DESIGN.md` (engine design)
- `SCANNER_OPERATING_RULES.md` (runtime contract — pause-on-unknown, what gets written, etc.)

Summary of behavior:
- The classifier loads the doc-type registry from `app/doc_types/` and the case-specific rule library from `cases/<case>/rules/`. Validation rejects rules whose `fields` shape doesn't match the registered doc_type, whose anchor classes don't satisfy minimum requirements, or whose templates don't resolve.
- For each physical file, OCR quality is gated first (§5.7). Files with `EMPTY_TEXT` or `OCR_ERROR` route to a problem queue.
- For files with adequate OCR, the classifier applies rules deterministically. **Exactly one rule must match** for an auto-classification proposal. Zero matches → UNKNOWN. Multiple matches → CONFLICT. One match but extractor failure for required fields → INCOMPLETE.
- The engine pauses on UNKNOWN, on CONFLICT for high-risk doc_types, and on OCR_PROBLEM. The user authors a new rule (or new doc-type registry entry, or skips), the system runs a dry-run validation, and the classifier resumes.
- **The classifier writes only to `Doc_Proposals`, never to `Doc_Inventory`.** Promotion is a separate human step.
- **Never read the filename or folder path to derive any field.**
- Multi-doc PDFs are detected (heuristic flags `possible_combined_pdf=true`) but **splitting itself is out of scope for this revision.** When implemented, splits will be proposed, not auto-committed.

### Phase 4 — Deduplication and family linking

- Compute `content_hash` per logical document on normalized text (whitespace collapsed, OCR confidence-weighted).
- Group rows with identical or near-identical content into a `document_family_id`. Near-identical = same content with different provenance (your download vs. discovery production with Bates).
- Mark one row per family as `canonical=true`; siblings retain their own provenance.
- Out of scope for the first revision; schema must accommodate.

### Phase 5 — Privilege / sensitivity flagging

- Pattern-match for: attorney-client communication markers, medical record markers, financial PII (full PAN, SSN, DOB of minors, etc.).
- Set `privilege_class` (controlled vocab: `none|attorney_client|work_product|medical|financial_pii|minor_pii|other`).
- Doc-type registry entries declare a `default_privilege_class`; rules may override.
- A document with `privilege_class != none` requires explicit confirmation before Phase 6 will include it in any non-privileged projection.
- Phase 5 runs at identification, not later. A document never reaches downstream output without a privilege class set.
- Never log privileged content itself in `Decision_Log` — log the doc_id and the class, not the matched text.

### Phase 6 — Renaming and folder projection

- Generate filenames from ledger fields per a documented template. Template lives in config, not code.
- Generate folder structure as a projection of ledger queries. Multiple projections allowed (by-issue, by-custodian, by-date, by-document_family) — produced as symlinks or copies into separate output trees, never by moving canonical files.
- This phase is the **only** phase that touches filenames or folder structure.
- Out of scope for the first revision.

### Phase 7 — Audit pull

- Random-sample N rows from each completed phase per run; emit a review report.
- Catches solo-reviewer fatigue drift — the user reviews their own earlier work.

---

## 4. Ledger schema additions

Add the following sheets to the working copy of `0__Chronological_Ledger.xlsx`. Existing sheets are not modified.

### `File_Inventory` (Phase 1 output)

`file_id, sha256, intake_date, original_path, original_filename, medium, mime_type, byte_size, pages, ocr_quality_status, ocr_char_count_first5pages, ocr_chars_per_page_avg, needs_reocr, source_context, batch_id, last_seen, phase2_status, notes`

### `Doc_Proposals` (Phase 3 output — staging, not truth)

See `SCANNER_OPERATING_RULES.md` §10 for the full schema. Key columns: `proposal_id, file_id, proposal_run_id, proposal_timestamp, match_status, proposed_rule_id, rule_version, rule_status, conflicting_rule_ids, proposed_doc_type, document_family, proposed_fields_json, extracted_fields_json, extractor_success_json, proposed_event_date, proposed_event_date_basis, proposed_privilege_class, ocr_quality_status, source_context, matched_anchors_json, possible_combined_pdf, review_warnings_json, proposal_cluster_id, proposal_subgroup_key, review_status, reviewed_by, reviewed_at, review_notes, promoted_to_doc_id`.

### `Doc_Inventory` (post-promotion truth)

`doc_id, parent_file_id, parent_doc_id, page_range, split_status, doc_type, document_family, event_date, event_date_basis, secondary_dates_json, custodian, fields_json, content_hash, document_family_id, canonical, privilege_class, evidence_readiness_json, issue_tags, excerpt_of_doc_id, status, last_modified, modified_by, promoted_from_proposal_id`.

`fields_json` is a JSON map whose keys/types are determined by the row's `doc_type` per the registry. This avoids forcing every doc_type into a single fixed shape.

### `Vocabulary`

One row per allowed value. Columns: `field_name, value, definition, added_date, deprecated, deprecated_date, deprecated_reason`.

Field-name dimensions: `doc_type, document_family, party, custodian, source_context, issue_tag, privilege_class, event_date_basis, anchor_class, match_mode, medium`.

Deprecated values remain readable for old rows but are rejected on new writes.

### `Decision_Log` (append-only)

`log_id, timestamp, doc_id_or_file_id_or_proposal_id, action, from_value, to_value, reason, actor, rule_id, rule_version`.

Actions: `classify | reclassify | promote | demote | split | merge | relevance_change | privilege_change | rule_authored | rule_modified | rule_retired | docttype_authored | doctype_modified`.

### `Excerpt_Map`

`excerpt_doc_id, source_doc_id, page_range_in_source, purpose`.

### `Settings`

Eight template-variable fields plus configuration:
`{plaintiff_name}, {defendant_name}, {plaintiff_counsel}, {plaintiff_firm}, {defendant_counsel}, {defendant_firm}, {judge_name}, {case_no}`, plus `original_ledger_path`, `working_ledger_path`, `confidence_threshold` (default 0.85; this is the single authoritative default), `ocr_low_text_threshold`, `ocr_empty_text_threshold`.

---

## 5. Failure-mode hardening

### 5.1 Multi-doc PDFs / splitting (deferred but designed)

- Phase 3 detects multi-doc signals (cover sheets, blank-page separators, header/footer changes, Bates-stamp jumps, "Page 1 of N" resets, multiple captions, multiple statement periods, multiple case numbers).
- These flags surface on the proposal row (`possible_combined_pdf`, `repeated_caption_detected`, etc.) for human review.
- Splitting itself is **deferred to a later revision.** When implemented, splits will be proposed (not auto-committed) with `split_status=proposed` until human confirmation.
- Schema supports `parent_file_id` + `page_range` so logical documents can point to their physical container.

### 5.2 Near-duplicates across sources (Phase 4 — deferred)

- `content_hash` computed on normalized text, not raw bytes.
- Family grouping uses fuzzy match (MinHash or cosine similarity on shingles) above a threshold.
- Each family member retains its own `source_context` and Bates range.
- Schema must accommodate now; implementation deferred.

### 5.3 Date ambiguity

- A logical document has exactly one `event_date` and one `event_date_basis`.
- Allowed bases (controlled vocab): `statement_period_end, drafted, executed, signed, filed, served, sent, received, depicted, captured, scanned, pdf_created, entered, scheduled_for, proceeding_date, unknown`.
- All other detected dates go in `secondary_dates_json` as `{basis: date}` pairs.
- Per `doc_type`, the canonical basis is fixed in the registry's `canonical_event_date.basis`. Rules may override per-rule.

### 5.4 Taxonomy drift / vocab lock

- All controlled-vocab fields validated against `Vocabulary` on every write.
- Adding a new value requires explicit edit. The program does not auto-create.
- Renaming a value triggers a guided bulk update: deprecate old, add new, write `Decision_Log` entries for affected rows, then update.

### 5.5 Reversibility / bulk re-tagging

- CLI: `recatalog --where "<query>" --set "<field>=<value>" --reason "<text>"`.
- Writes new values, writes `Decision_Log` rows, never deletes prior state.
- Mandatory `--dry-run` flag shows affected rows before committing.
- Undo: `recatalog --undo <log_id_range>` reverses prior bulk action.

### 5.6 Privilege flagging at intake

- See Phase 5 above. Runs before any output stage.
- Detectors: regex + heuristic for SSN, full account numbers, DOB patterns near minors, attorney-client headers, medical record indicators.
- Privileged content itself is never logged to `Decision_Log`.

### 5.7 OCR quality (new — Lesson L14 followup)

- Per Phase 1, every file gets `ocr_quality_status`: `OK | LOW_TEXT | EMPTY_TEXT | OCR_ERROR | NEEDS_REVIEW`.
- Phase 3 will not classify a file with `EMPTY_TEXT` or `OCR_ERROR`. Such files route to a separate queue.
- `LOW_TEXT` files are processed but flagged for extra skepticism in review.

### 5.8 First-exemplar bias / auto-classification (new — Lesson L14)

This is the failure mode that drove the runtime contract. Hardening is structural:

- **The classifier never proposes a doc_type without a matching rule.** No "best guess." No confidence-score fallback for taxonomy decisions.
- **The classifier writes to `Doc_Proposals` only.** Code-level enforcement: there is no code path from the classifier to `Doc_Inventory`. Promotion is a separate, human-gated subroutine.
- **The classifier pauses on UNKNOWN.** The runtime contract (`SCANNER_OPERATING_RULES.md`) makes this binding.
- **Rules and registry entries are read-only to the classifier.** Editing them is a separate human action.
- **The first-response acknowledgment** (per `CLAUDE.md`) forces the agent to confirm it has read the contracts before any action.

---

## 6. Out of scope for this revision (but design must accommodate)

- Image / video / audio identification pipelines.
- Automated relevance scoring. Relevance is human-decided in deep pass.
- External DMS export. Ledger remains the canonical store.
- OCR re-runs. The program trusts existing OCR output but flags quality.
- Multi-doc PDF splitting (detection only, splitting deferred).
- Phase 4 (deduplication) and Phase 6 (renaming/projection) implementation.
- A GUI for authoring doc-types or rules. CLI first.
- Cross-document temporal layer (deadline tracking, hearing calendar).
- Evidence-readiness automation.

---

## 7. Acceptance criteria

The revision is complete when all of the following are true:

1. Running the full pipeline on a fresh copy of the existing file tree produces a populated `File_Inventory` and `Doc_Proposals` (not `Doc_Inventory`) with no rows containing free-text vocabulary violations.
2. A deliberately-introduced multi-document PDF produces a proposal with `possible_combined_pdf=true` and per-page detection markers, but is not split.
3. Two copies of the same statement (one native, one Bates-stamped) end up in the same `document_family_id` once Phase 4 ships; in this revision, they each get their own `Doc_Proposals` row with distinct `source_context`.
4. A bank statement and a filed motion in the same batch have different `event_date_basis` values, both pulled from their doc_type's `canonical_event_date.basis`.
5. `recatalog --dry-run` shows a planned change without writing; without `--dry-run` writes both the change and a `Decision_Log` entry; `--undo` reverses it.
6. A document containing a full SSN is flagged `privilege_class=financial_pii` before Phase 6 runs and is excluded from non-privileged projections by default.
7. Re-running any phase on already-processed rows is a no-op (idempotency).
8. Deleting the entire output folder tree and re-running Phase 6 reproduces the same projections from the ledger alone.
9. **The classifier cannot write to `Doc_Inventory`.** Confirmed by code review: no code path exists.
10. **A rule whose `fields` shape doesn't match its `doc_type`'s declared shape fails to load** with a clear error.
11. **A rule whose `required_terms` don't satisfy the doc_type's `minimum_anchor_classes` fails to load** with a clear error.
12. **The classifier pauses on the first UNKNOWN** when run on a corpus with no matching rules. Confirmed by integration test.

---

## 8. Implementation notes

- Language and libraries: Python 3.11+, `openpyxl`, `PyYAML`. Justify any addition against §2.
- Ledger I/O: do not hold the file open across long phases. Each phase reads, processes, writes, closes.
- Concurrency: Phase 1 can parallelize across files. Phases 3+ serialize per logical document to keep `Decision_Log` ordering meaningful and to honor pause-on-unknown.
- Logging: separate from `Decision_Log`. Operational logs (errors, timings) go to a normal log file under `/old/logs/` or a `.gitignore`d log path; `Decision_Log` is data-level provenance only.
- Configuration: no magic numbers in code. All thresholds, paths, and templates in config.
- File naming: project root files have no `_v2`/`_v3` suffixes (Lesson L13). Within `cases/<case>/rules/` and `/old/`, dated/versioned names are intentional.

---

## 9. First deliverable

Before writing migration code, produce:

1. A diff of the current program against this spec — what already conforms, what conflicts, what's missing.
2. A migration plan that brings existing rows under the new schema without losing data, including a one-time script to backfill `file_id` and `sha256` for already-cataloged files.
3. A populated `Vocabulary` sheet draft based on the doc_types observed in existing event sheets — for human review before lock.
4. A starter doc-type registry draft for the user to review and edit (NOT auto-applied — this is the human-authored layer).

Stop and present these four artifacts before refactoring code.

---

## 10. Related documents

- `CATALOGING_RULES_DESIGN.md` — Phase 3 classifier engine design (registry, rules, classifier, proposals).
- `SCANNER_OPERATING_RULES.md` — runtime contract for the classifier (pause-on-unknown, what to record, what not to do).
- `LESSONS_LEARNED.md` — failure modes from prior work, including L14 (auto-classification without pause).
- `CLAUDE.md` — Claude Code session-start instructions and load order.

These four documents are jointly binding. A change to one that contradicts another is itself a bug.
