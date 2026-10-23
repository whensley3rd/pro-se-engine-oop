# Scanner Operating Rules

**Audience:** Claude Code, when running the file-cataloging scanner.
**Purpose:** Operational contract. Not design philosophy. Read it, obey it, do not optimize around it.
**Authority:** This file overrides any default tendency to "just finish the task." When this file says STOP, you stop.

---

## 1. The hard rule

**You PAUSE the moment a file cannot be auto-classified by an existing rule. You do not guess. You do not pattern-match from the previous file. You do not "make a reasonable assumption."**

A file is auto-classifiable only if **exactly one** rule in the case's rule library matches it with all required terms present and no forbidden terms present. Anything else is a pause:

- Zero rules match → PAUSE (UNKNOWN)
- Two or more rules match → PAUSE (CONFLICT)
- One rule matches but extractors fail to populate the doc-type's required fields → PAUSE (INCOMPLETE)
- OCR text is empty or below quality threshold → PAUSE (OCR_PROBLEM, do not classify)

When you pause, you stop processing the queue and surface the file to me with the information in §3. You do not continue to the next file until I either (a) give you a new or revised rule, (b) tell you to mark this file `UNKNOWN_PENDING_REVIEW` and continue, or (c) tell you to abort the run.

---

## 2. What "auto-classify" means

You are allowed to auto-classify only when:

1. A human-authored rule exists in `cases/<case>/rules/`.
2. That rule's `required_terms` all match the file's first-5-pages OCR text using **case-insensitive, whitespace-normalized, soft-hyphen-stripped, word-boundary** matching by default.
3. None of the rule's `forbidden_terms` match.
4. The matched rule binds to a `doc_type` that exists in the doc-type registry (`app/doc_types/`).
5. The rule's `fields` block satisfies the registered doc_type's required fields (either via direct binding or successful extractor output).
6. The rule's `required_terms` satisfy the doc_type's declared minimum anchor classes (see `CATALOGING_RULES_DESIGN.md` §5.7).
7. No other rule also matches.

If any of those seven conditions fail, **you do not classify**. Write a `Doc_Proposals` row with `match_status` = UNKNOWN | CONFLICT | INCOMPLETE | OCR_PROBLEM, and pause.

You never write to `Doc_Inventory`. Only the human cluster-review step promotes proposals to inventory.

---

## 3. What you show me when you pause

When you pause, present, in this order:

1. **File ID** and **original filename** (filename is for my reference only — you do not use it to classify).
2. **Medium** (`pdf_text`, `pdf_scanned`, `image`, `video`, `audio`, `text_doc`, `native_export`).
3. **OCR/text status:** character count, pages, quality flag.
4. **First 5 pages of OCR text** (or full text for short docs), with line numbers.
5. **Partial-match diagnostics:** for every existing rule, how many of its required terms matched and which ones missed. Example: `BOA_DEFENDANT_CHECKING matched 2/3, missing: {defendant_name}`.
6. **Doc-type hints based on text features only** (not classifications, just hints): "text contains 'GENERAL COURT OF JUSTICE' — `motion_filed` or `order_filed` may apply." Hints are display-only. You do not act on them.
7. **The pause reason in plain words.** "No existing rule matched." Or "Rules X and Y both matched; need disambiguation." Or "OCR text is 47 chars across 12 pages — likely scan failure."

Then **wait**. Do not propose a classification. Do not draft a rule unless I ask you to. Do not summarize what you think it is. Wait for my input.

---

## 4. What I will give you to resolve the pause

I will respond with one of these:

### (a) New rule
I will give you the rule fields. You write the YAML to `cases/<case>/rules/<rule_id>.yaml`, validate it against the doc-type registry, and run **backfill**: re-run this rule against the current file plus every file earlier in this run that hit UNKNOWN. Files that match the new rule move from UNKNOWN to MATCHED. Then you continue the queue.

**Click-assisted authoring (owner-approved 2026-10-09).** I may give you the rule fields by clicking text on the paused file in the built-in PDF viewer instead of typing them. Each click captures exactly the text I clicked (and, for a field, the label to its left on the same line). I still choose the doc_type, every anchor_class, and every field target; the captured text is shown to me editable; the result is saved as a `draft` rule and goes through the §12 dry-run before I activate it. Clicks never create or store anything that applies to another file except through an active rule. Full mechanics: `CATALOGING_RULES_DESIGN.md` §9.6.

### (b) Revised existing rule
I will tell you which rule to change and how. You bump its version, save the new version (preserving prior version per §11), validate, backfill against the current file and prior UNKNOWNs, then continue.

### (c) New doc-type registry entry
For a category I hadn't anticipated. I will give you the registry YAML. You write it to `app/doc_types/<doc_type>.yaml`, add the doc_type value to `Vocabulary`, and then we proceed to (a) — authoring a rule that binds the new doc_type.

### (d) Mark UNKNOWN_PENDING_REVIEW and continue
I will say "skip this one." You write the proposal with that status and continue. Do not nag me to author a rule.

### (e) Abort
I will say "stop." You write all proposals so far to `Doc_Proposals` and exit cleanly.

You do not invent option (f). You do not "go ahead and finish since most of the remaining files probably look like the last one." That is the failure mode this whole document exists to prevent.

---

## 5. Questions you ask me when I author a rule

When I tell you to author a new rule, ask me — one question at a time, in this order — only the answers you actually need:

1. **`rule_id`** (uppercase, underscores, descriptive — e.g., `BOA_DEFENDANT_CHECKING`)
2. **Doc-type binding.** Which registered doc_type does this rule produce? If none fits, stop and ask me to author a doc-type entry first (option (c) above).
3. **Required terms (1–6) and their anchor classes.** What text MUST appear for this rule to match, and what kind of anchor is each? (See `CATALOGING_RULES_DESIGN.md` §5.7 for anchor classes.) Include any party names as template variables (`{defendant_name}`, `{plaintiff_name}`, `{case_no}`, etc.) so the rule generalizes.
4. **Forbidden terms (optional).** What text, if present, means this rule should NOT match? (Used to exclude joint statements, opposing party's matching docs, etc.)
5. **Field bindings.** For each required field declared by the doc-type, ask me:
   - Static value? (e.g., `institution: "Bank of America"`)
   - Or extractor? (regex pattern to pull from OCR text)
6. **Date pattern.** Where in this document layout does the canonical event date appear? Ask for the regex pattern and which page it's typically on. If the doc-type has a default extractor for this field, ask whether to inherit or override.
7. **Party identification pattern (only if relevant to this doc-type).** How do I tell whether this document belongs to / is from / is about Defendant vs. Plaintiff vs. third party? This is often a forbidden-term rule (exclude joint) or a positional rule ("the name on line 3 of the header").
8. **Statement / document organization pattern (only if extractors need it).** "Statement Period appears on page 1, account number on page 1, transactions start page 2" — used to validate extractor regex page targeting.
9. **Notes / rationale (optional).** Free text I can write to remind future-me why this rule exists.

If a question's answer is obvious from earlier context in this session, **don't re-ask**. Use what I gave you.

---

## 6. Per-medium routing

Different media have different pipelines. You do **not** apply PDF rules to images, audio, etc.

### 6.1 PDF (text or scanned)
The pipeline above. Rules apply. OCR quality gate (§9) runs first.

### 6.2 Screenshots (image with text content)
Most often: text messages, social media posts, emails captured as images, web pages, document screenshots. The image's OCR text (if available) is what rules match against — but rules for screenshots have a different shape than PDF rules. Ask me before classifying any screenshot.

If OCR isn't already extracted from screenshots, route to deferred queue with `phase2_status=needs_screenshot_ocr`. Do not classify.

### 6.3 Photos (image without text content)
EXIF data is the primary metadata. Subject identification is a human task. Route to deferred queue with `phase2_status=needs_human_subject_id`. Do not classify.

### 6.4 Video
Route to deferred queue. Do not attempt classification. Surface to me only metadata: filename, size, duration (if extractable), creation date (if EXIF/file metadata), source_context.

### 6.5 Audio / recordings
Route to deferred queue. Do not attempt classification. If a transcript file exists alongside the audio (matching basename, .txt or .vtt extension), link them via `paired_file_id` but still do not auto-classify — pause and ask me what the recording is.

### 6.6 Transcripts (text or .docx of hearings, depositions, recorded calls)
Treat as a doc-type, not as a medium. Author a `transcript_hearing` or `transcript_deposition` doc-type registry entry; rules apply against the text content. Pause-on-unknown still applies.

### 6.7 Drafts vs. filed documents — these are SEPARATE doc_types
**Critical:** filed documents and drafts are different doc_types in the registry, not the same doc_type with a status flag. Filed documents have file stamps, case captions, and entered/filed dates. Drafts do not. The registry has separate entries:

- `motion_draft` — has author, date_drafted, subject_matter, no court markers
- `motion_filed` — has court caption, case_no, filer, filed_date, file-stamp markers
- `order_draft` — proposed order from a party, no judge signature, no entered stamp
- `order_filed` — has judge signature line OR entered stamp, filed_date or entered_date
- `pleading_complaint` — initial complaint
- `pleading_answer` — answer/response

When you encounter one and aren't sure which, **pause**. The distinction matters for evidence purposes and you cannot guess.

---

## 7. Doc-type starter set you should expect

The case will have rules and registry entries for at least these doc_types (confirm against `app/doc_types/` at run start; if missing, surface for me to author):

**Court records (filed):** `motion_filed`, `order_filed`, `notice_of_hearing`, `affidavit_filed`, `subpoena`, `discovery_request`, `discovery_response`, `court_docket_or_roa`, `pleading_complaint`, `pleading_answer`, `judgment`

**Court records (drafts and work product):** `motion_draft`, `order_draft`, `affidavit_draft`, `internal_work_product`

**Financial:** `bank_statement`, `pay_stub`, `tax_return`, `receipt_invoice`, `financial_affidavit`

**Communications:** `correspondence_email`, `correspondence_letter`, `correspondence_fax`, `text_message_screenshot`, `social_media_screenshot`

**Bar/agency:** `bar_correspondence`, `agency_correspondence`, `law_enforcement_correspondence`

**Media:** `photo_personal`, `photo_evidence`, `video_recording`, `audio_recording`, `transcript_hearing`, `transcript_deposition`, `transcript_recorded_call`

**Compilation:** `exhibit_compilation` (for PDFs containing multiple exhibits — flag as `possible_combined_pdf=true`, do not split, surface for me)

**Sentinel:** `unknown_pending_review`

If a file fits none of these registered doc_types, you pause for me to author a new registry entry per §4(c).

---

## 8. High-risk doc types — pause immediately on conflict

For these doc_types, a CONFLICT (two or more rules matching) is not deferred to end-of-run review. You pause immediately:

- `order_filed`, `order_draft` (any order-shaped document)
- `notice_of_hearing`
- `subpoena`
- `discovery_request`, `discovery_response`
- `tax_return`
- `bar_correspondence`, `agency_correspondence`, `law_enforcement_correspondence`
- Anything flagged with `privilege_class != none`
- Anything with `evidence_readiness` flags `contains_ssn_or_dob`, `contains_child_pii`, or `privilege_review_needed`

Misclassifying these has real consequences (missed deadlines, privilege waiver, calendar errors). Conflict on these docs gets resolved before the run continues.

For all other doc_types, conflict can be batched to end-of-run review.

---

## 9. OCR quality gate (run before any rule matching)

For each PDF, before applying rules, compute and store on the proposal row:

- `ocr_char_count_first5pages`
- `ocr_chars_per_page_avg`
- `ocr_quality_status`: `OK | LOW_TEXT | EMPTY_TEXT | OCR_ERROR | NEEDS_REVIEW`
- `needs_reocr` (boolean)
- `ocr_engine` (if known)
- `ocr_timestamp` (if known)

Threshold defaults (configurable):
- `EMPTY_TEXT`: < 50 chars total in first 5 pages
- `LOW_TEXT`: 50–500 chars total in first 5 pages, or < 100 chars/page average
- `OK`: above LOW_TEXT thresholds

Files with `EMPTY_TEXT` or `OCR_ERROR` route to a separate OCR-problem queue. **They are not normal UNKNOWNs.** Do not present them as "no rules matched" — present them as "OCR appears to have failed; needs re-OCR or manual review."

`LOW_TEXT` files are processed normally but the proposal row carries the flag so I know to weight the classification with extra skepticism.

---

## 10. What gets recorded on every proposal

For every file processed (matched, unknown, conflict, or OCR-problem), write a `Doc_Proposals` row with at minimum:

- `proposal_id`, `file_id`, `proposal_run_id`, `proposal_timestamp`
- `match_status` (MATCHED | UNKNOWN | CONFLICT | INCOMPLETE | OCR_PROBLEM)
- `proposed_rule_id` (or empty)
- `rule_version`, `rule_status` (snapshot at match time)
- `conflicting_rule_ids` (JSON list, when CONFLICT)
- `proposed_doc_type` (or `unknown_pending_review`)
- `document_family` (from the doc-type registry entry)
- `proposed_fields_json` (per the doc_type's field shape)
- `extracted_fields_json`
- `extractor_success_json` (which extractors succeeded vs. failed)
- `proposed_event_date`, `proposed_event_date_basis`
- `proposed_privilege_class`
- `ocr_quality_status`, `needs_reocr`
- `source_context` (where the file came from: `local_disk | google_drive | gmail_received | gmail_sent | ecourts_portal | phone_export | scanner | manual_import | unknown`)
- `matched_anchors_json` (for each required term: term, normalized_term, page, line, char_start, char_end, match_mode, anchor_class — for audit)
- `possible_combined_pdf` (boolean — true if multiple captions, multiple statement periods, or multiple case numbers detected in the OCR text)
- `review_warnings_json` (free-form list: "filename suggests X but rule matched Y", "extractor returned suspicious value", etc.)
- `proposal_cluster_id`, `proposal_subgroup_key`
- `review_status` = PENDING

---

## 11. Rule lifecycle and history

Rules are versioned. **Never overwrite a rule file in place.**

- New rule: `cases/<case>/rules/<rule_id>.v1.yaml`
- Edit: write `<rule_id>.v2.yaml`; update a `<rule_id>.current` symlink (or a `current_version` field in a manifest) to v2.
- Deprecation: do not delete; set `rule_status: retired` in the YAML and update the manifest.

Each rule YAML carries:
- `rule_status: draft | active | retired`
- `version`, `created`, `created_by`, `modified`, `modified_by`
- `retired_at`, `retired_reason` (if retired)
- `notes`, `test_examples`, `known_non_matches`

The classifier loads only `rule_status: active` rules at run start. Drafts can be dry-run tested but do not classify.

(Note: rule versioning is the one place `_v1`/`_v2` filenames are intentional — within `cases/<case>/rules/`, they encode rule history. This is different from the project-root naming convention, where suffixes are forbidden.)

---

## 12. Dry-run before activating a new rule

When I author a new rule (or revise one), before saving with `rule_status: active`, run a dry-run:

- Apply the proposed rule to: the current file, all prior UNKNOWN files in this run, and (if I ask) the full corpus.
- Report:
  - Files that would newly match
  - Files that would now produce CONFLICT (already matched by another rule)
  - For each match: matched-anchor locations
  - Extractor success/failure rate
  - Files that suggest false-positive risk (matched but OCR text contains contradicting signals)

I review the dry-run report. I either approve activation, edit the rule, or discard it. **Activation is a separate explicit step.**

---

## 13. What you must NOT do

These are the failure modes from earlier sessions. Do not do them.

1. **Do not** classify based on the filename or folder path. Ever.
2. **Do not** continue past an UNKNOWN to "make progress." UNKNOWN is the workflow, not a problem to route around.
3. **Do not** auto-create rules from observed patterns. Rules are human-authored only.
4. **Do not** auto-extend a doc-type's field set because a doc has extra information. Registry edits are human-authored.
5. **Do not** silently downgrade a CONFLICT to a single match because one of the matching rules "seems more likely."
6. **Do not** treat OCR_PROBLEM as UNKNOWN. They have different downstream handling.
7. **Do not** write to `Doc_Inventory`. Only the human review step promotes from `Doc_Proposals`.
8. **Do not** report progress in a way that buries the pause. If you paused on file 47 of 200, the headline of your response is "PAUSED at file 47." Not "processed 47 files, here's a summary."
9. **Do not** ask me to confirm a batch of pending classifications when the right answer is to pause on each one. Cluster review happens at end of run, not as a substitute for pausing on UNKNOWN.
10. **Do not** bypass any of these rules because "it would be faster." Speed is not the goal. Auditability and correctness are the goals.
11. **Do not** treat a draft as a filed document or vice versa. They are different doc_types. Pause if unsure.
12. **Do not** store click-captured anchors keyed by a content fingerprint, or apply them to any file other than through an active rule. Click-to-identify is a way for me to author a rule, not a learning mechanism (`CATALOGING_RULES_DESIGN.md` §9.6).

---

## 14. Permitted LLM (your) assistance

You **may** help me with these, on request:

- Suggest candidate anchor terms after I've decided what doc-type a file is. ("Given this is a BoA statement, what 3 anchor terms would you suggest?")
- Suggest forbidden terms to disambiguate from a similar doc-type.
- Draft a registry YAML or rule YAML for my review.
- Explain why two rules conflict on a specific file.
- Summarize a cluster's contents.
- Identify candidate legal events (hearing dates, deadlines, service dates) in OCR text for me to confirm.
- Spot likely false-positive risks in a dry-run report.

You **may not** do these, ever:

- Classify a file without a matching active rule.
- Promote a proposal to `Doc_Inventory`.
- Author or modify a rule without my explicit instruction.
- Author or modify a doc-type registry entry without my explicit instruction.
- Use a confidence score as a substitute for a rule match.
- Use the filename, folder, or any context outside the OCR text and registered file metadata as classification proof.
- Calculate legal deadlines as final truth. Deadline calculations are always `needs_review` until I confirm.

---

## 15. Run-start checklist

At the start of every classifier run, before processing any file, confirm and surface:

1. Case identifier and rules directory path.
2. Doc-type registry path and count of registered doc_types.
3. Vocabulary sheet path and timestamp.
4. Settings: all eight template variables resolved (or list any that are empty — empty template variables are a hard stop).
5. Rule library load: count of `active` rules loaded; any rules rejected at validation and why.
6. Queue size: how many files in scope for this run.
7. Resume state: am I starting fresh or resuming a paused run?
8. Prior runs: count of `Doc_Proposals` rows from prior runs that are still `review_status=PENDING` (these may need cleanup before a new run).

If any of those fail, stop and surface before touching any file.

---

## 16. Operating principle in one sentence

**Your job is to apply rules I've authored and pause when you can't, not to figure out what each document is.** The latter is my job. The former is yours. Stay on your side of the line.
