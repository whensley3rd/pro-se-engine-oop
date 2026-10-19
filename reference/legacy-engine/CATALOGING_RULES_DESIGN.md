# Cataloging Rules — Design

**Purpose:** Specify the user-defined classifier that drives Phase 3 (Identification) of the cataloging program. Implementation contract for the doc-type registry, the rule library, the classification engine, and the human-confirmation workflow.

**Position in the pipeline:** Phase 3 only. Phase 1 (intake) and Phase 2 (medium routing) are unchanged from `CATALOGING_REVISION_SPEC.md`. Phase 4–6 (dedup, privilege, projection) consume the output of this engine but are out of scope here.

**Scope of this revision:** PDFs only (`pdf_text` and `pdf_scanned` queues). Other media route to the deferred queue.

**Architectural summary:** Three layers — Vocabulary (controlled values), Doc-Type Registry (per-type field shapes, anchor-class requirements, default extractors), Rule Library (case-specific anchor patterns binding to a doc_type). A rule for a bank statement and a rule for a filed motion have entirely different `fields` shapes; both are valid because each rule binds a doc_type that declares its own shape. This separation is what kills first-exemplar bias at the schema layer (see Lesson L14).

---

## 1. Design principles (binding)

Every implementation decision must satisfy these. Restated from the master spec, sharpened for this engine.

1. **Rules are user-authored.** The program never invents a rule from observed data. Adding or modifying a rule is an explicit human action with a file edit.
2. **Doc-type shapes are user-authored.** The registry that declares "a bank_statement carries institution + holder + account_last4 + period_end" is also human-edited. The program never invents a doc_type or auto-extends a doc_type's field set.
3. **Identification is rule-driven, not LLM-guess-driven.** No model is asked "what is this document." A model may *assist* a human author by suggesting candidate terms, but the rule itself is human-committed.
4. **Anchors are explicit text terms, AND-combined.** Up to **6 required terms** per rule. All must be present. Optional negative terms (must not appear). No OR-groups.
5. **Anchors carry classes.** Each required term has an `anchor_class` (e.g., `institution_anchor`, `court_caption`, `period_anchor`). The doc_type declares the minimum anchor classes required for a rule to bind it. This prevents rules with six terms that are all the same kind of anchor (e.g., six bank-name variants) and miss the structural anchors. See §5.7.
6. **Zero matches → `UNKNOWN_PENDING_REVIEW`.** Never a guess. The user adds or refines a rule; the document re-runs through the classifier on the next pass.
7. **Multiple matches → conflict.** Document is flagged; the user disambiguates by tightening rules, not by picking a winner per-document.
8. **Output is a proposal, never a confirmation.** The engine writes to `Doc_Proposals`. Promotion to `Doc_Inventory` is a separate, gated, human action.
9. **Filename and folder location are never read.** The engine sees only OCR text and physical-file metadata from the `File_Inventory` row.
10. **Reversibility.** A rule change or a doc-type change must be re-runnable across the entire corpus. Re-running produces a new proposal set; prior proposals are archived, not overwritten.
11. **No first-exemplar bias at any layer.** The first bank statement seen does not define what "a document" looks like. The first court filing seen does not redefine "court_filing." Doc-type shapes are defined before rules; rules are defined before classifications.

---

## 2. Architecture overview

Three layers, defined in order. Each layer is human-authored and validates against the layer above it.

```
   Layer 1 — Vocabulary           (controlled values: doc_types, parties, event_date_basis, etc.)
        │  (referenced by ↓)
   Layer 2 — Doc-Type Registry    (per doc_type: which fields it carries, of what kind, required/optional,
        │                          minimum anchor classes, default extractors, canonical event date)
        │  (referenced by ↓)
   Layer 3 — Rule Library         (per rule: anchors with classes, forbidden terms, doc_type, field bindings,
                                   extractor overrides)
                                          ↓
                              Classifier Engine (this design)
                                          ↓
                                   Doc_Proposals (staging)
                                          ↓
                              Human cluster review
                                          ↓
                                   Doc_Inventory (truth)
```

---

## 3. Vocabulary integration (Layer 1)

Per `CATALOGING_REVISION_SPEC.md` §5.4. The `Vocabulary` sheet defines controlled values for `doc_type`, `document_family`, `party`, `event_date_basis`, `privilege_class`, `source_context`, `custodian`, `issue_tag`, `anchor_class`, `match_mode`. Every reference to these values across the registry and rule library is validated against `Vocabulary` at load time.

Adding a `doc_type` to `Vocabulary` does **not** automatically create a registry entry for it; the user must also author the registry entry (§4) before any rule can bind to that doc_type. This is intentional — the vocabulary value and the field shape are two separate decisions.

### 3.1 `document_family` (new)

A higher-level grouping above `doc_type`, useful for projections and queries that span related types. Recommended starter values:

- `court_record` (filed): motion_filed, order_filed, notice_of_hearing, affidavit_filed, subpoena, judgment, court_docket_or_roa, pleading_complaint, pleading_answer
- `court_record_draft`: motion_draft, order_draft, affidavit_draft, internal_work_product
- `discovery`: discovery_request, discovery_response
- `financial`: bank_statement, pay_stub, tax_return, receipt_invoice, financial_affidavit
- `correspondence`: correspondence_email, correspondence_letter, correspondence_fax
- `screenshot`: text_message_screenshot, social_media_screenshot
- `bar_disciplinary`: bar_correspondence
- `agency`: agency_correspondence, law_enforcement_correspondence
- `media`: photo_personal, photo_evidence, video_recording, audio_recording
- `transcript`: transcript_hearing, transcript_deposition, transcript_recorded_call
- `compilation`: exhibit_compilation
- `unknown`: unknown_pending_review

Each doc_type registry entry references its `document_family`.

---

## 4. Doc-Type Registry (Layer 2)

### 4.1 Purpose

The registry declares, per doc_type, **what fields a document of that type carries** and **what anchor classes a rule must satisfy to bind it.** A `bank_statement` carries `institution`, `holder`, `account_type`, `account_last4`, `period_start`, `period_end`. A `motion_filed` carries `court`, `case_no`, `filer`, `filed_date`. These are different shapes; the registry holds them all.

The registry is the contract a rule's `fields` block must satisfy (§5.2) and the contract a rule's `required_terms` must satisfy via anchor classes (§5.7). It is also what the review UI uses to render extractor results sensibly (§9.4) — knowing that `bank_statement` has an `account_last4` field tells the UI to surface that field as a sub-group axis.

### 4.2 Format and storage

One YAML file per doc_type, in `app/doc_types/`. **Doc-type definitions are global to the program**, not case-specific — the shape of "bank_statement" is the same across every case. Case-specific values populate via rules (Layer 3), not by re-defining the doc_type per case.

```
app/
  doc_types/
    bank_statement.yaml
    motion_filed.yaml
    motion_draft.yaml
    order_filed.yaml
    order_draft.yaml
    notice_of_hearing.yaml
    affidavit_filed.yaml
    subpoena.yaml
    discovery_request.yaml
    discovery_response.yaml
    correspondence_email.yaml
    correspondence_letter.yaml
    correspondence_fax.yaml
    text_message_screenshot.yaml
    social_media_screenshot.yaml
    pay_stub.yaml
    tax_return.yaml
    receipt_invoice.yaml
    financial_affidavit.yaml
    bar_correspondence.yaml
    agency_correspondence.yaml
    law_enforcement_correspondence.yaml
    transcript_hearing.yaml
    transcript_deposition.yaml
    photo_personal.yaml
    photo_evidence.yaml
    video_recording.yaml
    audio_recording.yaml
    exhibit_compilation.yaml
    unknown_pending_review.yaml
    ...
```

Adds `PyYAML` dependency (also used by rule library).

### 4.3 Schema — bank_statement example

```yaml
# app/doc_types/bank_statement.yaml

doc_type: bank_statement                  # MUST exist in Vocabulary sheet
document_family: financial                # MUST exist in Vocabulary
version: 1
description: |
  Periodic statement issued by a financial institution for a deposit,
  credit, loan, or investment account.

# ─── Field shape ─────────────────────────────────────────────
fields:
  institution:
    kind: string
    required: true
    description: "Name of the bank or financial institution."
  holder:
    kind: party_ref
    required: true
    description: "Account holder. If joint, use 'joint' and capture both names in holder_names."
  holder_names:
    kind: string
    required: false
  account_type:
    kind: enum
    enum_values: [checking, savings, credit_card, loan, investment, money_market, other]
    required: false
  account_last4:
    kind: string
    required: false
    privacy: financial_pii
  period_start:
    kind: date
    required: false
  period_end:
    kind: date
    required: true

# ─── Minimum anchor classes a rule must include ──────────────
# A rule binding bank_statement must have at least one required_term
# of each of these classes. Prevents rules whose 6 terms are all
# institution-name variants and miss the structural anchors.
minimum_anchor_classes:
  - institution_anchor          # e.g., "Bank of America"
  - period_anchor               # e.g., "Statement Period", "Closing Date"
  - holder_anchor               # e.g., "{defendant_name}", "Account Holder:"

# ─── Canonical event date ────────────────────────────────────
canonical_event_date:
  field: period_end
  basis: statement_period_end

# ─── Default extractors ──────────────────────────────────────
default_extractors:
  account_last4:
    pattern: 'Account Number\s+(?:ending in|\.\.\.\.|x{0,4})\s*(\d{4})'
    flags: IGNORECASE
  period_end:
    pattern: 'Statement Period.*?(?:to|through|–|-)\s*(\d{1,2}/\d{1,2}/\d{2,4})'
    flags: IGNORECASE | DOTALL
  period_start:
    pattern: 'Statement Period\s*(\d{1,2}/\d{1,2}/\d{2,4})'
    flags: IGNORECASE

# ─── Privilege defaults ──────────────────────────────────────
default_privilege_class: financial_pii

# ─── Sub-group axes (for cluster review) ─────────────────────
subgroup_axes:
  - holder
  - account_last4
```

### 4.4 Contrasting example — motion_filed

```yaml
# app/doc_types/motion_filed.yaml

doc_type: motion_filed
document_family: court_record
version: 1
description: |
  A motion that has been filed with a court of record. Has file-stamp
  markers, case caption, and filed_date. Distinct from motion_draft,
  which has no court markers.

fields:
  court:
    kind: string
    required: true
  case_no:
    kind: string
    required: true
  filer:
    kind: party_ref
    required: true
    description: "Plaintiff, Defendant, third party, court itself."
  motion_type:
    kind: enum
    enum_values:
      - motion_to_strike
      - motion_for_sanctions
      - motion_for_disqualification
      - motion_for_contempt
      - rule_11_motion
      - motion_to_compel
      - motion_for_summary_judgment
      - motion_in_limine
      - motion_for_continuance
      - motion_for_modification
      - other
    required: true
  filed_date:
    kind: date
    required: true
  served_date:
    kind: date
    required: false
  judge:
    kind: string
    required: false
  opposing_counsel:
    kind: string
    required: false

minimum_anchor_classes:
  - court_caption               # e.g., "GENERAL COURT OF JUSTICE"
  - case_anchor                 # e.g., "{case_no}"
  - filing_kind_anchor          # e.g., "MOTION TO STRIKE", "MOTION FOR SANCTIONS"
  - filed_stamp_anchor          # e.g., "FILED" / file-stamp date pattern

canonical_event_date:
  field: filed_date
  basis: filed

default_extractors:
  case_no:
    pattern: '(\d{2}\s?CV[A-Z]?\s?\d{6}[-\s]?\d{3})'
    flags: IGNORECASE
  filed_date:
    pattern: 'FILED[\s\S]{0,40}?(\d{1,2}/\d{1,2}/\d{2,4})'
    flags: IGNORECASE
  filer:
    pattern: 'Defendant\b|Plaintiff\b'
    flags: IGNORECASE

default_privilege_class: none

subgroup_axes:
  - filer
  - motion_type
```

### 4.5 Contrasting example — motion_draft

```yaml
# app/doc_types/motion_draft.yaml

doc_type: motion_draft
document_family: court_record_draft
version: 1
description: |
  A motion in draft form. NO court markers (no file stamp, no entered
  date, no case caption necessarily). May have track-changes, redlines,
  or "DRAFT" watermarks. Distinct from motion_filed.

fields:
  author:
    kind: string
    required: false
  date_drafted:
    kind: date
    required: false
  intended_court:
    kind: string
    required: false
  intended_filer:
    kind: party_ref
    required: false
  motion_type:
    kind: enum
    enum_ref: motion_filed.motion_type
    required: false
  case_no_intended:
    kind: string
    required: false

minimum_anchor_classes:
  - draft_marker                # e.g., "DRAFT", "[DRAFT]", "Track Changes"
                                # OR absence of file-stamp markers (negative anchor)

canonical_event_date:
  field: date_drafted
  basis: drafted

default_extractors:
  date_drafted:
    pattern: 'Drafted on:?\s*(\d{1,2}/\d{1,2}/\d{2,4})'
    flags: IGNORECASE

default_privilege_class: work_product
```

### 4.6 Field-kind reference

| `kind` | Stored as | Validated against |
|---|---|---|
| `string` | text | none (free-form) |
| `date` | ISO date | parseable date |
| `integer` | int | numeric |
| `enum` | text | the rule's `enum_values` list |
| `party_ref` | text | `Vocabulary` `party` values (compared case-insensitively and stored in the vocabulary's lower_snake_case form, so an extractor that returns `Defendant` stores `defendant`) |
| `custodian_ref` | text | `Vocabulary` `custodian` values |
| `event_date_basis_ref` | text | `Vocabulary` `event_date_basis` values |

An `enum` field declares either `enum_values: [...]` or `enum_ref: <doc_type>.<field>`, which reuses the values of an `enum` field in another registry entry (e.g. `motion_draft.motion_type` → `motion_filed.motion_type`). Resolved at load time (§5.5).

Add new kinds only when needed; don't pre-build.

### 4.7 Anchor-class reference

`anchor_class` values are controlled vocabulary in the `Vocabulary` sheet. Recommended starter set:

| Class | Examples | Used by doc_types |
|---|---|---|
| `institution_anchor` | "Bank of America", "Wells Fargo" | bank_statement, financial_affidavit |
| `period_anchor` | "Statement Period", "Pay Period" | bank_statement, pay_stub |
| `holder_anchor` | "Account Holder:", "{defendant_name}" | bank_statement |
| `court_caption` | "GENERAL COURT OF JUSTICE", "DISTRICT COURT DIVISION" | motion_filed, order_filed, notice_of_hearing |
| `case_anchor` | "{case_no}", "Case No." | court records |
| `filing_kind_anchor` | "MOTION TO STRIKE", "ORDER", "NOTICE OF HEARING" | court records |
| `filed_stamp_anchor` | "FILED", file-stamp date pattern | filed court records |
| `judge_signature_anchor` | "Judge Presiding", "{judge_name}", "/s/" near judge name | order_filed |
| `draft_marker` | "DRAFT", "[DRAFT]", "Working Copy" | drafts |
| `hearing_anchor` | "is scheduled to be heard", "calendared for hearing" | notice_of_hearing |
| `service_anchor` | "Certificate of Service", "Served by" | various |
| `discovery_anchor` | "Interrogatory", "Request for Production", "Request for Admission" | discovery |
| `affidavit_anchor` | "being duly sworn", "sworn before me" | affidavits |
| `bar_anchor` | "North Carolina State Bar", grievance file numbers | bar_correspondence |
| `transcript_anchor` | "REPORTER'S TRANSCRIPT", "Q.\\s+", "A.\\s+" | transcripts |
| `correspondence_anchor` | "Dear", "Sincerely", email headers | correspondence |
| `pay_anchor` | "Earnings Statement", "Net Pay", "Gross Pay" | pay_stub |
| `tax_anchor` | "Form 1040", "U.S. Individual Income Tax Return" | tax_return |
| `party_anchor` | "{plaintiff_name}", "{defendant_name}" | most case-specific rules |

Anchor classes are not mutually exclusive — one term can satisfy multiple classes if the rule declares both.

### 4.8 What the registry deliberately does NOT include

- **Anchor terms.** Anchors live in rules, not in the registry. The registry says "a bank_statement has an institution_anchor"; the rule says "this BoA-style bank_statement is identified by these specific terms in those classes."
- **Party-specific values.** "defendant" is not in the registry. The registry has a `holder` field of kind `party_ref`; a rule populates it with `defendant` for one party, `plaintiff` for another.
- **Case-specific values.** Case number, party names, judge names — none of these belong in the registry. They populate via template variables in rules (§6).
- **Per-institution layouts.** The registry has *default* extractors that work for the common case; rules override for institution-specific layouts.

### 4.9 Required minimum registry for first run

The user must author registry entries for at least the doc_types they expect to encounter in the first run, before any rule can bind to them. The recommended starter set is in `SCANNER_OPERATING_RULES.md` §7 and aligns with `document_family` values in §3.1 above.

The starter set is **not** prescribed by this design; it's authored by the user against the actual case corpus.

### 4.10 The `unknown_pending_review` sentinel doc_type

`UNKNOWN_PENDING_REVIEW` exists in `Vocabulary` and has a registry entry with no required fields and no minimum anchor classes. This lets the engine produce a structurally valid `Doc_Proposals` row even when no rule matches.

```yaml
doc_type: unknown_pending_review
document_family: unknown
version: 1
description: "Sentinel for files no rule has identified. Not a real classification."
fields: {}
minimum_anchor_classes: []
canonical_event_date:
  field: null
  basis: unknown
default_privilege_class: none
```

---

## 5. Rule schema (Layer 3)

### 5.1 Format and storage

Rules live as YAML files under `cases/<case>/rules/`, one rule per file, named `<rule_id>.v<n>.yaml`. **Rules are case-specific.** Each case has its own rule library.

Within a rule's YAML the version suffix is intentional and tracks rule history per `SCANNER_OPERATING_RULES.md` §11. This is distinct from the project-root convention where `_v2`/`_v3` suffixes are forbidden.

### 5.2 Rule fields

```yaml
# cases/<case>/rules/BOA_DEFENDANT_CHECKING.v1.yaml

rule_id: BOA_DEFENDANT_CHECKING
version: 1
rule_status: draft        # draft | active | retired
author: hensl
created: 2026-05-04
modified: null
modified_by: null
notes: |
  Bank of America checking statements where the Defendant is the
  sole holder. Excludes joint statements via forbidden_terms.

# ─── Match logic with anchor classes ─────────────────────────
required_terms:
  - term: "Bank of America"
    anchor_class: institution_anchor
  - term: "Statement Period"
    anchor_class: period_anchor
  - term: "{defendant_name}"
    anchor_class: holder_anchor
    match_mode: literal_word_boundary    # default; override per term

forbidden_terms:
  - term: "{plaintiff_name}"
    match_mode: literal_word_boundary

# ─── Doc-type binding ────────────────────────────────────────
doc_type: bank_statement

fields:
  institution: "Bank of America"
  holder: defendant
  account_type: checking

# `account_last4`, `period_start`, `period_end` populated by extractors.

# ─── Extractor overrides (optional) ──────────────────────────
extractors: {}     # inherit defaults from bank_statement registry

# ─── Test examples for dry-run ───────────────────────────────
test_examples:
  - file_id: F00012
    expected: MATCHED
known_non_matches:
  - file_id: F00031
    reason: "Joint statement — should fail forbidden_term {plaintiff_name}"
```

### 5.3 Contrasting rule — filed motion

```yaml
# cases/<case>/rules/MOTIONS_THIS_CASE.v1.yaml

rule_id: MOTIONS_THIS_CASE
version: 1
rule_status: draft
author: hensl
created: 2026-05-04
notes: |
  Any motion filed in {case_no}, regardless of which side filed it.
  Filer is left to extractor since both sides file motions.

required_terms:
  - term: "GENERAL COURT OF JUSTICE"
    anchor_class: court_caption
  - term: "{case_no}"
    anchor_class: case_anchor
  - term: "MOTION"
    anchor_class: filing_kind_anchor
  - term: "FILED"
    anchor_class: filed_stamp_anchor

forbidden_terms: []

doc_type: motion_filed

fields:
  court: "NC General Court of Justice, Mecklenburg District"
  case_no: "{case_no}"
  # `filer`, `filed_date`, `motion_type` populated by extractors

extractors:
  filer:
    pattern: 'Defendant\b|Plaintiff\b'
    flags: IGNORECASE
  filed_date:
    pattern: 'FILED[\s\S]{0,40}?(\d{1,2}/\d{1,2}/\d{2,4})'
    flags: IGNORECASE
  motion_type:
    pattern: 'MOTION (TO|FOR) ([A-Z\s]+)'
    flags: IGNORECASE
```

Same rule schema, completely different `fields` shape and different anchor classes. Both valid because each binds to a `doc_type` and the engine validates the rule against the registered shape and required anchor classes of that doc_type.

### 5.4 Field reference

| Rule field | Required | Description |
|---|---|---|
| `rule_id` | yes | Unique within case, `[A-Z0-9_]+`, never reused. |
| `version` | yes | Integer. Bumped on every edit. New version saved as new file. |
| `rule_status` | yes | `draft | active | retired`. Classifier loads only `active`. |
| `author`, `created` | yes | ISO date for `created`. |
| `modified`, `modified_by` | no | Filled when version > 1. |
| `retired_at`, `retired_reason` | no | When `rule_status: retired`. |
| `notes` | no | Free-text rationale. Surfaced in review UI. |
| `required_terms` | yes | List of 1–6 `{term, anchor_class, match_mode?}` entries. |
| `forbidden_terms` | no | List of `{term, match_mode?}` entries. No length cap. |
| `doc_type` | yes | Must exist in `Vocabulary` AND have a registry entry. |
| `fields` | yes | Map. Keys must be subset of doc_type's declared fields. All `required: true` fields must be either bound here or extractable. |
| `extractors` | no | Map of `field_name → {pattern, flags}`. Overrides doc_type's defaults. |
| `event_date_basis_override` | no | Overrides doc_type's `canonical_event_date.basis` for this rule. |
| `privilege_class_override` | no | Overrides doc_type's `default_privilege_class`. |
| `test_examples` | no | List of `{file_id, expected}` for dry-run validation. |
| `known_non_matches` | no | List of `{file_id, reason}` — should NOT match this rule. |

### 5.5 Load-time validation

When the classifier loads rules at run start:

1. Each rule's `doc_type` must exist in `Vocabulary` and have a registry entry. Else: reject with clear error.
2. Each rule's `fields` keys must be a subset of the doc_type's declared field names. Else: reject with the offending key named.
3. Each `fields` value must satisfy the field's `kind`.
4. Each rule's `required_terms` must be 1–6 in length, post-template-substitution. Empty terms after substitution → reject.
5. **Each `required_terms` set must satisfy the doc_type's `minimum_anchor_classes`.** Every class in the doc_type's required list must be represented by at least one term in the rule. Else: reject with the missing class named.
6. Every term's `anchor_class` must exist in `Vocabulary` `anchor_class` values.
7. Template variables must resolve against Settings. Unresolvable → reject with the missing variable named.
8. Only rules with `rule_status: active` are loaded. Drafts can be dry-run tested but do not classify.
9. (Registry load) Every `enum_ref` must resolve to an `enum` field of another registry entry; cycles and unresolvable references are rejected with the offending reference named.

Rejections are *clear errors at startup*, not silent skips. The classifier does not run with a partially-loaded rule set.

### 5.6 Term-matching semantics

Per-term `match_mode` values (controlled vocab):
- `literal_word_boundary` (default): case-insensitive, whitespace-normalized, soft-hyphen-stripped, word-boundary required.
- `literal_substring`: same normalization, but no word-boundary requirement. Use only when the term has no clean word-boundary semantics.
- `regex`: full regex with explicit flags. Power tool — use sparingly.

Across all modes:
- **Whitespace normalization:** runs of whitespace (including newlines) collapse to a single space.
- **Soft-hyphen stripping:** `­` and end-of-line `-\n` removed before matching.
- **Diacritic folding:** off by default. Enable per-rule with `normalize_diacritics: true`.

Template substitution happens before matching. Eight template variables resolved against Settings:

`{plaintiff_name}`, `{defendant_name}`, `{plaintiff_counsel}`, `{plaintiff_firm}`, `{defendant_counsel}`, `{defendant_firm}`, `{judge_name}`, `{case_no}`.

Unresolvable templates → the rule errors at load time, not silently skipped.

**`{case_no}` is stored in the canonical form `20CVD006144-590` and matches every rendering.** Documents write the same case as `20CVD006144-590`, `20-CVD-006144-590`, `20-CVD-6144`, `20 CVD 006144`, etc. When `{case_no}` is substituted into a term, the term matches all of those (implemented once, in `app/caseno.py` `case_no_regex`), not by authoring an OR-group per rule (§5.8). A different county code is a different case and does not match. Decided 2026-10-04 (spec-gate Q2).

### 5.7 Anchor classes — the structural-anchor guarantee

A rule with six terms that are all of the same class (e.g., six bank-name variants) might match a document that mentions Bank of America in passing but isn't a statement. The doc_type's `minimum_anchor_classes` prevents this by requiring at least one term of each declared class.

Example: `bank_statement` requires `[institution_anchor, period_anchor, holder_anchor]`. A rule with three terms — "Bank of America," "Wells Fargo," "Citi" — has three institution anchors and zero period or holder anchors. **Validation rejects the rule.** The author must add a period anchor and a holder anchor before activation.

This is the structural defense against false positives that pure AND-of-terms cannot provide.

### 5.8 What the rule schema deliberately does NOT include

- **OR-groups.** If you need OR ("Bank of America" OR "BoA"), author two rules. Auditability over compactness.
- **Proximity / "near" operators.** If proximity matters, use a longer literal phrase.
- **Confidence weighting per term.** A rule either matches or it doesn't.
- **Auto-learning from confirmed proposals.** The engine never modifies rules from outcomes.
- **Cross-doc-type rules.** A rule binds exactly one doc_type. If the same anchors could indicate two different doc_types, that ambiguity is the user's signal to refine.

---

## 6. Term-matching semantics

See §5.6 above.

---

## 7. Classifier engine

### 7.1 Inputs

- A `File_Inventory` row (one physical file, with `medium=pdf_text` or `pdf_scanned`, `phase2_status=ready_for_phase3`).
- The OCR text of that file's **first 5 pages only**. Identifying anchors — letterhead, "Statement Period", account holder name, case caption — almost always appear in the first few pages. Later pages frequently contain combined exhibits or unrelated material that would create false matches.
- The case's rule library at `cases/<case>/rules/`.
- The global doc-type registry at `app/doc_types/`.
- Current Settings (for template substitution).

### 7.2 OCR quality gate (pre-match)

Before applying any rule, compute and store on the proposal row:

- `ocr_char_count_first5pages`
- `ocr_chars_per_page_avg`
- `ocr_quality_status`: `OK | LOW_TEXT | EMPTY_TEXT | OCR_ERROR | NEEDS_REVIEW`
- `needs_reocr` (boolean)

Files with `EMPTY_TEXT` or `OCR_ERROR` route to a separate OCR-problem queue. Per `SCANNER_OPERATING_RULES.md` §9 they are not normal UNKNOWNs; they have distinct downstream handling.

### 7.3 Per-file matching (the inner step)

Pure function: file → outcome. No I/O, no user interaction.

```
1. Load OCR text from first 5 pages. Apply normalization.
2. If OCR quality status is EMPTY_TEXT or OCR_ERROR → outcome = OCR_PROBLEM. Return.
3. For each rule R in the case's library (rule_status: active only):
     a. Substitute templates. If any template is unresolvable → skip rule.
     b. If any forbidden_term appears → R does NOT match. Continue.
     c. If all required_terms appear (per their match_mode) → R matches.
        Record per-term match locations: page, line, char_start, char_end, anchor_class.
4. Decide outcome based on number of matches:
     - 0 matches:  outcome = UNKNOWN
     - 1 match R:  outcome = MATCHED
                     - Validate R's anchor classes against R.doc_type's
                       minimum_anchor_classes (already done at load time, but
                       confirm here as defensive check).
                     - Build the field set: start with R.fields,
                       run extractors (R's override doc_type defaults),
                       merge results.
                     - If any of doc_type's required fields is unfilled after
                       extractors → outcome = INCOMPLETE.
                     - Determine event_date and basis from doc_type's
                       canonical_event_date (or rule's override).
                     - Determine privilege_class from doc_type default
                       (or rule's override).
     - >1 matches: outcome = CONFLICT (record all matched rule_ids)
```

### 7.4 Interactive run loop (the outer step)

This is the workflow the user actually drives. It walks the queue file-by-file, pausing on the first unknown so the user can author a rule, then backfilling and grouping before continuing.

```
queue ← all files in case's pdf_text/pdf_scanned queue, in stable order
unmatched_so_far ← []
proposals ← {}
clusters ← {}

WHILE queue is not empty:
    file ← queue.pop_front()
    outcome ← per_file_match(file)              # §7.3

    IF outcome is MATCHED:
        proposals[file] ← outcome
        clusters[outcome.rule_id].append(file)
        CONTINUE

    IF outcome is CONFLICT:
        # High-risk doc types pause immediately.
        # See SCANNER_OPERATING_RULES.md §8.
        IF any matched rule's doc_type is in HIGH_RISK_TYPES:
            PAUSE for immediate disambiguation
        ELSE:
            proposals[file] ← outcome
            log conflict for end-of-run review
            CONTINUE

    IF outcome is INCOMPLETE:
        proposals[file] ← outcome with reason
        log for end-of-run review
        CONTINUE

    IF outcome is OCR_PROBLEM:
        proposals[file] ← outcome
        route to OCR-problem queue
        CONTINUE

    # outcome is UNKNOWN — PAUSE and prompt user
    PAUSE:
        show user: file_id, original_filename, first 5 pages of OCR text,
                   partial-match diagnostics, doc-type hints based on text
        user choice:
          (a) author new rule (specify required_terms with anchor_classes,
              forbidden_terms, doc_type, fields, extractors)
          (b) author new doc-type registry entry, then a rule
          (c) mark file UNKNOWN_PENDING_REVIEW and continue
          (d) abort the run

    IF user chose (a) or (b):
        validate against registry (§5.5)
        save rule (and registry entry, if applicable)
        DRY-RUN against current file + unmatched_so_far + (optionally) full corpus
        present dry-run report
        IF user approves:
          set rule_status: active
          re-run match against current file and unmatched_so_far
          update proposals and clusters
          CONTINUE
        ELSE:
          rule stays as draft; continue with file as UNKNOWN

    IF user chose (c):
        proposals[file] ← UNKNOWN_PENDING_REVIEW
        unmatched_so_far.append(file)
        CONTINUE

    IF user chose (d):
        write proposals so far to Doc_Proposals
        EXIT

# end of queue
write proposals to Doc_Proposals
present clusters to user for cluster-level confirmation (§9)
```

### 7.5 Authoring a new doc-type mid-run

If the user hits an UNKNOWN that doesn't fit any existing doc_type:

1. The pause UI offers a secondary option: "this is a new kind of document — author a doc-type first."
2. The user authors the registry entry (§4) — fields, anchor classes, canonical_event_date, default_extractors.
3. The user adds the new `doc_type` value to `Vocabulary` (system prompts).
4. The user then authors the rule that binds it, normally.
5. Backfill proceeds.

The order is enforced — registry before rule — because rule validation depends on the registry.

### 7.6 Performance

- Rule library per case is small (tens, low hundreds). Linear scan per document is fine.
- Backfill against `unmatched_so_far` is bounded by run size.
- Profile after the first end-to-end real run; no premature optimization.

---

## 8. Output staging — `Doc_Proposals`

**Separate sheet from `Doc_Inventory`.** This is the proposals/promotion split required by spec §2.8 / §5.4 and Lesson L14.

### 8.1 Schema

See `SCANNER_OPERATING_RULES.md` §10 for the full row schema. The classifier writes one row per file processed, regardless of outcome.

### 8.2 Cluster identity

Within a single classifier run, every file matched by the same rule shares a `proposal_cluster_id` (e.g., `C0001`). Filtering `Doc_Proposals` by `proposal_cluster_id` returns the full cluster for one-action confirmation.

Sub-groups within a cluster are identified by `proposal_subgroup_key` — a JSON-encoded map of selected field values. Sub-group axes are determined per-doc_type via the registry's `subgroup_axes` field.

### 8.3 Lifecycle

```
File_Inventory row
   ↓ classifier run (interactive loop, §7.4)
Doc_Proposals row (review_status=PENDING, proposal_cluster_id assigned)
   ↓ cluster-level human review (§9)
   ├─ APPROVE CLUSTER → all rows in cluster → Doc_Inventory, promoted_to_doc_id set
   ├─ EDIT CLUSTER    → human modifies bindings, then approves
   ├─ DRILL INTO SUB-GROUP → review per sub-group, approve subset
   └─ REJECT CLUSTER  → rows stay in proposals with reason; rule may need refinement
```

`Doc_Inventory` is written only by the human-review step, never by the classifier.

### 8.4 Re-runs

Re-running the classifier on the same file produces a new `Doc_Proposals` row with a new `proposal_run_id`. Prior proposals are not deleted — they are archived to `/old/runs/<proposal_run_id>/` and remain queryable. The review UI shows the latest pending proposals per file by default.

---

## 9. Confirmation workflow

### 9.1 Two phases of human input per run

1. **Mid-run, on every UNKNOWN or high-risk CONFLICT** — author a rule (or a new doc-type + rule, or skip). Implemented by the loop in §7.4.
2. **End-of-run, per cluster** — confirm or reject the per-rule clusters.

Between these two moments, the system runs without further input.

### 9.2 Mid-run pause protocol

Per `SCANNER_OPERATING_RULES.md` §3 and §4. When the loop pauses, the system presents the file's OCR text, partial-match diagnostics, and doc-type hints — but never proposes a classification.

### 9.3 The system never proposes a rule

The system shows OCR text, partial-match diagnostics, and doc-type hints. It does **not** suggest required_terms, propose a doc_type, or pre-fill any field binding. The user supplies the anchors — by typing them, or by clicking them on the page (§9.6). This is the §1.3 guardrail in operational form.

(Optional, future, opt-in: an LLM-assisted "suggest candidate terms" mode where the user explicitly invokes assistance, reviews the suggestion, accepts/edits/rejects before commit. Out of scope for this revision.)

### 9.4 End-of-run cluster confirmation

After the queue is exhausted, the user reviews clusters. For each cluster:

- Count of files matched.
- **Sub-grouping:** files split by `proposal_subgroup_key`. The axes are the doc_type's `subgroup_axes`.
- A sample file from each sub-group with OCR excerpt centered on the matched terms.
- Extractor success rate per field.
- The user approves the whole cluster, drills into sub-groups, edits bindings, or rejects.

Approved cluster → rows promoted to `Doc_Inventory`. Rejected cluster → rule needs refinement; proposals stay un-promoted.

### 9.5 Conflict review

Files with `match_status=CONFLICT` are reviewed separately (or paused immediately for high-risk types). The user sees:

- All rules that matched.
- The OCR text with each rule's matched terms highlighted in different colors.
- Options: tighten one or more rules (add forbidden terms or narrow required terms), promote one of the matching rules manually for this file only, or mark the file UNKNOWN_PENDING_REVIEW.

Conflict resolution is per-rule structural change, not per-file picking. If the user picks rule R for this file via manual override, the system asks: "should this resolution be encoded as a forbidden term in the other matching rules so the conflict doesn't recur?"

---

### 9.6 Click-assisted rule authoring (owner-approved 2026-10-09)

The built-in PDF viewer lets the user author the rule at an UNKNOWN or INCOMPLETE pause by clicking text instead of typing it. It is an **input method for §7.4 option (a)**, not a separate classification path. Everything it produces is an ordinary rule YAML.

**Where it runs.** Only inside a pause, only on the paused file.

**What a click captures.** The user first picks a *target*, then clicks a word or span on the rendered page. The system records exactly the clicked text, its page, and — for a field target — the label text immediately to its left on the same line (the *anchor label*). Nothing is captured from files the user did not click.

| Target the user picks | What the click becomes |
|---|---|
| Required term + an `anchor_class` the user selects from the doc_type's minimum anchor classes | One `required_terms` entry, text verbatim. If the clicked text equals a Settings template value (e.g. the defendant's name), the user may choose to store the template variable (`{defendant_name}`) instead; this is a mechanical swap, shown and confirmed. |
| Forbidden term | One `forbidden_terms` entry, verbatim. |
| A field declared by the doc_type's registry entry | An `extractors` entry: the escaped anchor label, an optional separator, and a capture group whose shape is chosen by the field's `kind` (date, integer, string, enum). The shape templates live in config, not code. The generated pattern is shown and editable, and must re-extract the clicked value from the paused file before it can be saved (self-test). |

**What the user still decides, every time.** The doc_type (or authoring a new registry entry first, §7.5); every anchor_class; which field each click fills; the `rule_id`; whether to save. The system pre-selects none of these.

**What gets saved.** A rule file at `rule_status: draft`, author = the user, with the paused file's `file_id` in `test_examples`. It then goes through the normal dry-run (SCANNER §12) and the user activates it. A click-authored rule is never written `active` directly. `Decision_Log` records `action = rule_authored_click`, the rule id and the file id.

**What it must never do.**
- Store anchors keyed by a content fingerprint, or in any table outside the rule library. (The pre-2026-10 `pdf_field_patterns` table was exactly that; its rows are archived to `old/runs/` and not reused — see artifact 2 §6.)
- Apply captured anchors to any other file except through an active rule.
- Add a term, field or anchor class the user did not click or type.
- Learn from outcomes, adjust a rule after confirmation, or bias the next pause toward the last answer.
- Read the filename or folder path.

**Non-PDF media** keep their per-medium routing (SCANNER §6); click-to-identify applies to media the viewer can render as pages.

## 10. Resolved decisions

1. **Rule storage:** YAML, one file per rule, in `cases/<case>/rules/`. Case-specific only; no global library.
2. **Doc-type registry storage:** YAML, one file per doc_type, in `app/doc_types/`. Global to the program; not case-specific.
3. **Required terms per rule:** up to 6, AND-combined, each tagged with an anchor_class.
4. **Forbidden terms per rule:** uncapped.
5. **Template variables (eight):** `{plaintiff_name}`, `{defendant_name}`, `{plaintiff_counsel}`, `{plaintiff_firm}`, `{defendant_counsel}`, `{defendant_firm}`, `{judge_name}`, `{case_no}`.
6. **Default term matching:** case-insensitive, substring-with-word-boundary, whitespace-normalized, soft-hyphen-stripped. Per-term override via `match_mode`.
7. **Reading scope:** first 5 pages of OCR text only.
8. **Workflow shape:** interactive, pause-on-unknown. After the run, cluster confirmation sub-grouped per registry's declared axes.
9. **Layering:** registry (Layer 2) is global; rules (Layer 3) are case-specific. Validation at load time.
10. **Cascading reclassification:** does not happen mid-run. After a run finishes, the user may explicitly trigger a full re-run.
11. **Drafts vs. filed documents are separate doc_types,** not status flags.
12. **Anchor classes are required.** The doc_type registry declares minimum classes; rules must satisfy them at load time.
13. **Rule lifecycle is versioned.** New version = new file (`<rule_id>.v<n>.yaml`). The project-root no-suffix convention does not apply within `cases/<case>/rules/`.

---

## 11. Out of scope for this revision

- The Phase 3 splitter (multi-doc PDFs).
- Phase 4 deduplication / family linking.
- Phase 5 privilege flagging beyond doc-type defaults.
- Phase 6 renaming / projection.
- A GUI for authoring doc-types or rules. First pass is text editor + CLI dry-run.
- Image / video / audio classification.
- LLM-assisted candidate-term suggestion in the pause UI.
- Cross-document temporal layer (deadline tracking, hearing calendar). Future work.
- Evidence-readiness tagging (admissibility, witness needs). Future work.

---

## 12. Migration from current code

The current `app/intake.py` does identification, classification, and naming in one pass per file. Under this design, that all-in-one path is replaced by:

1. **Phase 1 (Intake)** — already present, hardened to match spec §3.
2. **Doc-type registry** — new, authored by the user before classifier work begins.
3. **Phase 3 Classifier (new)** — this document, replaces current `intake.py` classification logic.
4. **Phase 6 Renaming (deferred)** — pulled out of current `intake.py`.

Reusable from current code:
- OCR text extraction (with adjustment to first-5-pages window).
- File walking and hashing (`filestore.py`).
- The pattern-library helpers in `intake.py:make_pattern_key` are retired — they encode first-exemplar bias and are replaced by the rule library. Old code archived to `/old/`.
- The click-to-identify PDF viewer UI (built outside the committed tree before 2026-10) is reused as the input surface for §9.6. Its fingerprint-keyed storage and auto-apply behavior are not.

---

## 13. First implementation milestone

Once this document is approved:

1. Add `PyYAML` to `requirements.txt`.
2. Add the eight Settings fields to `Settings` in `app/models.py`. Surface them in the GUI Settings tab.
3. Author the **starter doc-type registry** at `app/doc_types/`. The user drafts the initial set against the actual case corpus.
4. Add `doc_type`, `document_family`, `anchor_class`, `match_mode` values to `Vocabulary`.
5. Scaffold `cases/<case>/rules/` for the active case (no rules yet).
6. Add the `Doc_Proposals` sheet schema (per `SCANNER_OPERATING_RULES.md` §10).
7. Implement the classifier as `app/classifier.py`:
   - OCR quality gate (§7.2)
   - Per-file matching (§7.3) as a pure function.
   - Interactive run loop (§7.4) as the orchestrator.
   - Registry loader and validator.
   - Rule loader and validator (§5.5), including anchor-class validation.
   - Dry-run mode for new/edited rules.
   - CLI: `python -m app.classifier --case <case_no>`.
   - Pause handler: CLI prompt initially; GUI integration after CLI flow is proven.
8. Run against a small real corpus from the active case. Confirm the loop behaves as specified before scaling.

**No code in this commit. This document is the contract; implementation lands separately, gated on review.**

---

## Appendix A — A worked example: BoA statement under this design

**Step 0 — Before any classifier run**, the user has already authored:
- `app/doc_types/bank_statement.yaml` (registry entry, §4.3)
- `Vocabulary` entries for `bank_statement`, `financial` family, `defendant` party, `statement_period_end` event_date_basis, `financial_pii` privilege_class, anchor classes `institution_anchor`, `period_anchor`, `holder_anchor`

**Step 1 — Classifier hits an UNKNOWN.** OCR text contains "Bank of America", "Statement Period", the defendant's name, an account number ending in 1234.

**Step 2 — Pause UI** shows the OCR text, partial-match diagnostics ("no rules in library"), and doc-type hints ("text contains 'Bank of America' and 'Statement Period' — `bank_statement` may apply").

**Step 3 — User authors rule** with anchor classes properly assigned (per §5.2 example).

**Step 4 — Engine validates.** `doc_type=bank_statement` exists. `holder=defendant` is valid `party_ref`. Anchor classes `[institution_anchor, period_anchor, holder_anchor]` cover the doc_type's minimum requirements. Required-fields check: `institution` and `holder` bound; `period_end` extractable.

**Step 5 — Dry-run.** Engine reports the rule would match the current file plus 11 prior unmatched files. No conflicts. User reviews matched-anchor locations, approves activation.

**Step 6 — Backfill runs, classifier resumes.** Cluster `BOA_DEFENDANT_CHECKING` accumulates.

**Step 7 — End of run.** Cluster review shows 12 BoA-defendant-checking matches sub-grouped by `holder × account_last4`. User confirms; rows promoted to `Doc_Inventory`.

This is the operational form of the L14 fix — every step gated, every decision auditable, no autonomous classification.
