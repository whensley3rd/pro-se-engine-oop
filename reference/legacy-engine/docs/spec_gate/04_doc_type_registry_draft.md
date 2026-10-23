# Spec-Gate Artifact 4 — Doc-Type Registry Draft

**Deliverable:** `CATALOGING_REVISION_SPEC.md` §9.4 — "A starter doc-type registry draft for the user to review and edit (**NOT auto-applied** — this is the human-authored layer)."

**Status:** DRAFT for human review. **Nothing has been written to `app/doc_types/`.** These entries live only in this document.

---

## 1. What I am and am not allowed to do here

This is the layer the guardrails are strictest about, so the boundary is worth stating precisely.

**Forbidden** — CLAUDE.md hard rule 7, RULES_DESIGN §1.2: *"Doc-type shapes are user-authored. …The program never invents a doc_type or auto-extends a doc_type's field set."*

**Permitted** — SCANNER §14, which lists among things I *may* do on request: *"Draft a registry YAML or rule YAML for my review."*

So: I draft, you author. Concretely, that means

- nothing here is written to `app/doc_types/` — authoring the real files is issue #5, and is your action;
- entries transcribed from the specs' own worked examples are marked **[SPEC]** and are the specs' design, not mine;
- entries I composed are marked **[DRAFT]** and every field shape in them is a proposal to be edited or discarded;
- for the remaining types I give a **skeleton table**, not invented field shapes. Inventing 30 document schemas and presenting them as a starting point would be the same failure as inventing rules, one layer up.

### The corpus was unavailable — RESOLVED 2026-08-15 (historical text, see the update below)

RULES_DESIGN §4.9: *"The starter set is **not** prescribed by this design; it's authored by the user against the actual case corpus."* SCANNER §7 likewise says to confirm the set against what is actually there.

`Settings.base_folder` = `F:/Discovery Test` does not exist, and the ledger is not reachable (artifact 1 §2). **So no one — me or you — can currently confirm that these 37 types match the real documents.** Everything below is derived from the specs alone. Treat it as a scaffold to check against the corpus, not as a finished registry.

> **UPDATE 2026-08-15 (later same day):** the corpus is reachable again (`H:` remount; see artifact 1 §2 for both trees). A first sufficiency signal from the organized tree's media mix (2,845 pdf, 581 docx, 308 png, 210 jpg, **98 .msg**, 21 .eml, 16 mp4, 6 heic…):
> - The PDF-first scope of this revision covers the bulk (≈66% pdf, plus docx in the `text_doc` queue).
> - 518 images and 18 av files will land in the deferred queues — real volume, so the Tier C media skeletons are not hypothetical.
> - **98 Outlook `.msg` files have no routing home**: REVISION_SPEC §3 Phase 2's `native_export` enumerates `.csv, .vcf, .ics, chat .txt, .eml` — no `.msg`. Spec edit needed (also raised in artifact 3 §7).
> - Content-level sufficiency of the 37 types (e.g., does the corpus hold W-2s, wage garnishments, or medical records the set lacks?) still requires the Phase-1-then-pause workflow — the first classifier run's UNKNOWNs are the designed mechanism for discovering missing types, per SCANNER §4(c).

---

## 2. Coverage summary

| Tier | Types | What this document provides |
|---|---:|---|
| A — transcribed from spec worked examples **[SPEC]** | 4 | Complete YAML, verbatim from the specs |
| B — drafted for high-frequency types **[DRAFT]** | 4 | Complete YAML, my proposal |
| C — skeletons | 29 | One table row each: family, canonical date basis, proposed anchor classes, privilege default |
| **Total** | **37** | matches artifact 3's `doc_type` vocabulary |

Tier B was chosen by what the legacy data says is actually common: `intake_patterns` shows 45 of 66 learned patterns were bank statements and the rest cluster in financial and discovery (artifact 2 §1.2). That is a signal about *this* corpus, and the only empirical signal available while the drive is missing.

---

## 3. Tier A — transcribed from the specs **[SPEC]**

These four are reproduced from `CATALOGING_RULES_DESIGN.md` §4.3, §4.4, §4.5, and §4.10. They are the specs' own worked examples. I have changed nothing except noting where the spec text is itself a placeholder.

### 3.1 `bank_statement` — RULES_DESIGN §4.3

```yaml
doc_type: bank_statement
document_family: financial
version: 1
description: |
  Periodic statement issued by a financial institution for a deposit,
  credit, loan, or investment account.

fields:
  institution:   {kind: string, required: true}
  holder:        {kind: party_ref, required: true}
  holder_names:  {kind: string, required: false}
  account_type:
    kind: enum
    enum_values: [checking, savings, credit_card, loan, investment, money_market, other]
    required: false
  account_last4: {kind: string, required: false, privacy: financial_pii}
  period_start:  {kind: date, required: false}
  period_end:    {kind: date, required: true}

minimum_anchor_classes: [institution_anchor, period_anchor, holder_anchor]

canonical_event_date: {field: period_end, basis: statement_period_end}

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

default_privilege_class: financial_pii
subgroup_axes: [holder, account_last4]
```

### 3.2 `motion_filed` — RULES_DESIGN §4.4

```yaml
doc_type: motion_filed
document_family: court_record
version: 1
description: |
  A motion that has been filed with a court of record. Has file-stamp
  markers, case caption, and filed_date. Distinct from motion_draft.

fields:
  court:      {kind: string, required: true}
  case_no:    {kind: string, required: true}
  filer:      {kind: party_ref, required: true}
  motion_type:
    kind: enum
    enum_values: [motion_to_strike, motion_for_sanctions, motion_for_disqualification,
                  motion_for_contempt, rule_11_motion, motion_to_compel,
                  motion_for_summary_judgment, motion_in_limine, motion_for_continuance,
                  motion_for_modification, other]
    required: true
  filed_date:  {kind: date, required: true}
  served_date: {kind: date, required: false}
  judge:       {kind: string, required: false}
  opposing_counsel: {kind: string, required: false}

minimum_anchor_classes: [court_caption, case_anchor, filing_kind_anchor]

canonical_event_date: {field: filed_date, basis: filed}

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
subgroup_axes: [filer, motion_type]
```

> **Note for your review:** `minimum_anchor_classes` here omits `filed_stamp_anchor`, yet the type is defined by having a file stamp and its `filed_date` extractor keys on `FILED`. The §5.3 worked *rule* does include a `filed_stamp_anchor` term. As written, a rule could bind `motion_filed` with no file-stamp anchor at all — the exact filed-vs-draft confusion SCANNER §6.7 warns about. **Recommend adding `filed_stamp_anchor` to the minimum set.** **DECIDED 2026-10-04 (R1): added**, in RULES_DESIGN §4.4. The minimum is `[court_caption, case_anchor, filing_kind_anchor, filed_stamp_anchor]`.

### 3.3 `motion_draft` — RULES_DESIGN §4.5

```yaml
doc_type: motion_draft
document_family: court_record_draft
version: 1
description: |
  A motion in draft form. NO court markers (no file stamp, no entered
  date, no case caption necessarily). May have track-changes, redlines,
  or "DRAFT" watermarks. Distinct from motion_filed.

fields:
  author:           {kind: string, required: true}
  date_drafted:     {kind: date, required: false}
  intended_court:   {kind: string, required: false}
  intended_filer:   {kind: party_ref, required: false}
  motion_type:      {kind: enum, enum_values: SEE_NOTE, required: false}
  case_no_intended: {kind: string, required: false}

minimum_anchor_classes: [draft_marker]

canonical_event_date: {field: date_drafted, basis: drafted}

default_extractors:
  date_drafted:
    pattern: 'Drafted on:?\s*(\d{1,2}/\d{1,2}/\d{2,4})'
    flags: IGNORECASE

default_privilege_class: work_product
```

> **Two things to resolve before this can load** (DECIDED 2026-10-04: R2 shared-enum reference `enum_ref: motion_filed.motion_type`, specified in RULES_DESIGN §4.6/§5.5; R3 `author` becomes `required: false`; R4 no negative anchors — a draft needs a real `draft_marker` or goes to UNKNOWN):
> 1. The spec writes `enum_values: [same as motion_filed.motion_type]` — prose, not YAML. Either duplicate the 11 values or introduce a shared-enum reference mechanism (which the schema does not currently have). **Recommend duplicating** for now; a reference mechanism is a design change.
> 2. `author` is `required: true` but the only extractor is for `date_drafted`, and a draft frequently carries no author string in its text. Every rule binding this type would then have to bind `author` statically, or every match returns INCOMPLETE. **Recommend `required: false`**, or add an extractor.
>
> §4.5's comment also contemplates satisfying `draft_marker` via *"absence of file-stamp markers (negative anchor)"* — but §5.7 validates minimum anchor classes against `required_terms` only, and absence is expressed via `forbidden_terms`. As specified, a draft with no "DRAFT" watermark cannot satisfy the minimum. Worth a decision.

### 3.4 `unknown_pending_review` — RULES_DESIGN §4.10

```yaml
doc_type: unknown_pending_review
document_family: unknown
version: 1
description: "Sentinel for files no rule has identified. Not a real classification."
fields: {}
minimum_anchor_classes: []
canonical_event_date: {field: null, basis: unknown}
default_privilege_class: none
```

This one should be authored **first**: RULES_DESIGN §4.10 notes it is what lets the engine emit a structurally valid `Doc_Proposals` row when nothing matches — i.e. it is a precondition for pause-on-unknown working at all.

---

## 4. Tier B — drafted **[DRAFT]**

My proposals. Every field is a suggestion; edit freely.

### 4.1 `order_filed` **[DRAFT]**

```yaml
doc_type: order_filed
document_family: court_record
version: 1
description: |
  An order signed by a judicial officer and entered by the court. Has a
  judge signature line OR an entered stamp. Distinct from order_draft
  (a proposed order submitted by a party, unsigned).

fields:
  court:        {kind: string, required: true}
  case_no:      {kind: string, required: true}
  judge:        {kind: string, required: true}
  order_type:
    kind: enum
    enum_values: [consent_order, temporary_order, permanent_order, sanctions_order,
                  contempt_order, scheduling_order, protective_order,
                  order_on_motion, other]
    required: true
  entered_date: {kind: date, required: true}
  signed_date:  {kind: date, required: false}
  movant:       {kind: party_ref, required: false}

minimum_anchor_classes: [court_caption, case_anchor, judge_signature_anchor]

canonical_event_date: {field: entered_date, basis: entered}

default_extractors:
  entered_date:
    pattern: 'ENTERED[\s\S]{0,40}?(\d{1,2}/\d{1,2}/\d{2,4})'
    flags: IGNORECASE

default_privilege_class: none
subgroup_axes: [order_type, judge]
```

`order_filed` is a **high-risk type** under SCANNER §8 — a CONFLICT on it pauses the run immediately.

### 4.2 `notice_of_hearing` **[DRAFT]**

```yaml
doc_type: notice_of_hearing
document_family: court_record
version: 1
description: |
  Notice setting a matter for hearing on a date certain. High-risk:
  a misread hearing date is a missed appearance.

fields:
  court:         {kind: string, required: true}
  case_no:       {kind: string, required: true}
  hearing_date:  {kind: date, required: true}
  hearing_time:  {kind: string, required: false}
  courtroom:     {kind: string, required: false}
  matters_noticed: {kind: string, required: false}
  noticing_party:  {kind: party_ref, required: false}

minimum_anchor_classes: [court_caption, case_anchor, hearing_anchor]

canonical_event_date: {field: hearing_date, basis: scheduled_for}

default_privilege_class: none
subgroup_axes: [hearing_date, noticing_party]
```

> **DECIDED 2026-10-04 (R5): `scheduled_for` added to `event_date_basis`; the YAML above uses it.** Original note: **⚠ Gap I could not resolve.** A notice's canonical date is the *future hearing date*, and `event_date_basis` (REVISION_SPEC §5.3) has no value for that — the closest, `filed`, describes the notice's filing, not the hearing. I have used `unknown` rather than mislabel it. **This probably needs a new basis value such as `scheduled_for`,** which is a spec edit and therefore yours. Also note SCANNER §14: deadline calculations are *"always `needs_review` until I confirm."*

### 4.3 `pay_stub` **[DRAFT]**

```yaml
doc_type: pay_stub
document_family: financial
version: 1
description: |
  Earnings statement for a single pay period showing gross pay,
  deductions, and net pay.

fields:
  employer:      {kind: string, required: true}
  employee:      {kind: party_ref, required: true}
  period_start:  {kind: date, required: false}
  period_end:    {kind: date, required: true}
  pay_date:      {kind: date, required: false}
  gross_pay:     {kind: string, required: false}
  net_pay:       {kind: string, required: false}
  ytd_gross:     {kind: string, required: false}

minimum_anchor_classes: [pay_anchor, period_anchor, holder_anchor]

canonical_event_date: {field: period_end, basis: statement_period_end}

default_privilege_class: financial_pii
subgroup_axes: [employee, employer]
```

> Amounts are `string`, not a numeric kind — §4.6 defines no currency kind and says *"Add new kinds only when needed; don't pre-build."* If you want arithmetic on income later, a `currency` kind is the cleaner answer. Flagging rather than deciding.

### 4.4 `correspondence_email` **[DRAFT]**

```yaml
doc_type: correspondence_email
document_family: correspondence
version: 1
description: |
  An email message including headers, whether captured as PDF, .eml,
  or native export.

fields:
  sender:        {kind: string, required: true}
  recipients:    {kind: string, required: true}
  subject:       {kind: string, required: false}
  sent_datetime: {kind: date, required: true}
  direction:     {kind: enum, enum_values: [inbound, outbound, internal], required: false}
  has_attachments: {kind: integer, required: false}

minimum_anchor_classes: [correspondence_anchor]

canonical_event_date: {field: sent_datetime, basis: sent}

default_privilege_class: none
subgroup_axes: [sender, direction]
```

> **This entry embodies migration-plan Q3.** The legacy scheme had `email_inbound`/`email_outbound` as separate doc_types; the new set has one. I put direction in a per-type `direction` field, but the alternative — a `Vocabulary` dimension shared across correspondence and discovery — may be better since discovery has the same served/received split. **Decide once, before authoring the correspondence and discovery entries.**
>
> Also: SCANNER §5 (email-ingest reasoning) treats the cover message and its attachments as separate evidence. So an email with attachments should produce one `correspondence_email` document plus separate documents per attachment, linked. The linking field is not in the §4 schema — worth confirming how you want that represented.

---

## 5. Tier C — skeletons for the remaining 29

Proposals for the four registry decisions each type needs. **No field shapes** — those are yours to author against real documents.

`HR` = high-risk under SCANNER §8 (immediate pause on conflict).

| doc_type | family | canonical date basis | proposed min. anchor classes | privilege | |
|---|---|---|---|---|:-:|
| `affidavit_filed` | court_record | signed | court_caption, case_anchor, affidavit_anchor | none | |
| `subpoena` | court_record | served | court_caption, case_anchor, filing_kind_anchor, service_anchor | none | HR |
| `discovery_request` | discovery | served | case_anchor, discovery_anchor | none | HR |
| `discovery_response` | discovery | served | case_anchor, discovery_anchor | none | HR |
| `court_docket_or_roa` | court_record | unknown | court_caption, case_anchor | none | |
| `pleading_complaint` | court_record | filed | court_caption, case_anchor, filing_kind_anchor | none | |
| `pleading_answer` | court_record | filed | court_caption, case_anchor, filing_kind_anchor | none | |
| `judgment` | court_record | entered | court_caption, case_anchor, judge_signature_anchor | none | |
| `order_draft` | court_record_draft | drafted | draft_marker, filing_kind_anchor | work_product | HR |
| `affidavit_draft` | court_record_draft | drafted | draft_marker, affidavit_anchor | work_product | |
| `internal_work_product` | court_record_draft | drafted | draft_marker | work_product | |
| `tax_return` | financial | filed | tax_anchor, party_anchor | financial_pii | HR |
| `receipt_invoice` | financial | executed | institution_anchor | none | |
| `financial_affidavit` | financial | signed | court_caption, case_anchor, affidavit_anchor | financial_pii | |
| `correspondence_letter` | correspondence | sent | correspondence_anchor | none | |
| `correspondence_fax` | correspondence | sent | correspondence_anchor | none | |
| `text_message_screenshot` | screenshot | captured | *(see note)* | none | |
| `social_media_screenshot` | screenshot | captured | *(see note)* | none | |
| `bar_correspondence` | bar_disciplinary | sent | bar_anchor, correspondence_anchor | none | HR |
| `agency_correspondence` | agency | sent | correspondence_anchor | none | HR |
| `law_enforcement_correspondence` | agency | sent | correspondence_anchor | none | HR |
| `photo_personal` | media | captured | *(deferred medium)* | none | |
| `photo_evidence` | media | depicted | *(deferred medium)* | none | |
| `video_recording` | media | captured | *(deferred medium)* | none | |
| `audio_recording` | media | captured | *(deferred medium)* | none | |
| `transcript_hearing` | transcript | depicted | transcript_anchor, case_anchor | none | |
| `transcript_deposition` | transcript | depicted | transcript_anchor, case_anchor | none | |
| `transcript_recorded_call` | transcript | depicted | transcript_anchor | none | |
| `exhibit_compilation` | compilation | unknown | *(see note)* | none | |

**Notes on the awkward ones:**

- **Screenshots** route to `needs_screenshot_ocr` under SCANNER §6.2, and §6.2 says to *ask before classifying any screenshot* because screenshot rules have a different shape than PDF rules. Anchor classes for them should be designed after that conversation, not now.
- **Media types** are deferred at Phase 2 in this revision (REVISION_SPEC §3). Author minimal entries so the vocabulary validates; leave the shapes until the media pipeline is in scope.
- **`exhibit_compilation`** is a container, not a document. Its "date" is ill-defined and splitting is deferred (§5.1). Likely wants only `possible_combined_pdf` and a page count until the splitter exists.
- **Transcripts** use `depicted` as the closest available basis for "date of the proceeding transcribed." Like `notice_of_hearing`, this is a gap in `event_date_basis` — a `proceeding_date` value may be warranted. **DECIDED 2026-10-04 (R5): `proceeding_date` added; transcripts use it instead of `depicted`.**

---

## 6. Types with no home (migration-plan Q4)

These legacy values map to nothing in SCANNER §7. Each needs a decision — new registry entry, fold into an existing type, or exclude from cataloging.

> **DECIDED (owner, 2026-10-04, adopting the advisor's recommendation):**
> - **Blank forms** (`form_aoc`, `form_local_rule`, `form_federal`, `form_other`): excluded from cataloging; reference material (`reference/`).
> - **`public_record`**: folded. Typed by content; provenance recorded in `source_context`.
> - **`case_event`**: dropped as a doc_type. It is a ledger event row, not a document.
> - **`discovery_production`**: folded. The response is `discovery_response`; produced documents are typed by content and linked as a family in Phase 4. (The draft note below suggested `exhibit_compilation`; the owner chose this instead.)
> - **`financial_*_w2`**: deferred. No entry now; `tax_form_w2` is authored at the pause if a W-2 hits UNKNOWN in the first run. (The draft below recommended adding it now; the owner chose to defer.)
> - Nothing is pre-authored in `app/doc_types/`; new types follow SCANNER §4(c).

Original draft notes:

| Legacy | Note |
|---|---|
| `form_aoc`, `form_local_rule`, `form_federal`, `form_other` | **Blank forms**, not case documents. They are reference material — `reference/` already exists for this. Recommend excluding from the ledger entirely. |
| `public_record` | Overlaps `agency_correspondence` and `court_docket_or_roa` depending on content. Probably not its own type. |
| `financial_*_w2` | A W-2 is neither `pay_stub` nor `tax_return`. Recommend a new `tax_form_w2` type — 2 learned patterns exist, so real documents are involved. |
| `discovery_production` | A production is a *compilation* of documents. Probably `exhibit_compilation` plus per-document children once the splitter exists. |
| `case_event` | Likely a docket row rather than a document. May not belong in `Doc_Inventory` at all. |

---

## 7. Recommended authoring order for issue #5

1. `unknown_pending_review` — required for pause-on-unknown to emit valid rows.
2. `bank_statement` — highest volume in this corpus.
3. `motion_filed`, `order_filed` — high-risk; get the filed/draft boundary right early.
4. `motion_draft`, `order_draft` — author immediately after their filed counterparts, so the distinction is drawn once with both in view.
5. `notice_of_hearing` — high consequence, and forces the `event_date_basis` gap (§4.2).
6. `discovery_request`, `discovery_response` — high-risk; forces the direction decision (Q3).
7. Everything else, as the corpus demands it.

Author only what the first run will actually encounter (§4.9). An unused registry entry is a guess that will be wrong in a way nobody notices.

---

## 8. Open questions

| # | Question | Blocks |
|---|---|---|
| R1 | Add `filed_stamp_anchor` to `motion_filed`'s minimum anchor classes? (§3.2) | **DECIDED 2026-10-04: add `filed_stamp_anchor`.** |
| R2 | `motion_draft.motion_type` — duplicate the enum or add a shared-enum mechanism? (§3.3) | **DECIDED 2026-10-04: shared-enum reference (`enum_ref`).** |
| R3 | `motion_draft.author` — relax to `required: false`? (§3.3) | **DECIDED 2026-10-04: `required: false`.** |
| R4 | Can a `draft_marker` minimum be satisfied by a negative anchor? (§3.3) | **DECIDED 2026-10-04: no — a real marker is required.** |
| R5 | New `event_date_basis` values for hearing dates and proceeding dates? (§4.2, §5) | **DECIDED 2026-10-04: add `scheduled_for` and `proceeding_date`.** |
| R6 | Direction as a per-type field or a shared `Vocabulary` dimension? (§4.4 / artifact 2 Q3) | **DECIDED 2026-10-04: per-type `direction` enum field.** |
| R7 | How are email attachments linked to their cover message? (§4.4) | **DECIDED 2026-10-04: `parent_doc_id` on `Doc_Inventory`** (REVISION_SPEC §4); attachments are their own documents. |
| R8 | A `currency` field kind, or keep amounts as strings? (§4.3) | **DECIDED 2026-10-04: keep strings.** |
| R9 | Disposition of the six homeless types (§6) | **DECIDED 2026-10-04** — see §6. |

R1–R4 and R8 are local to registry authoring. R5, R6, and R9 change the `Vocabulary` sheet and should be settled **before** it is locked, since renaming after rows exist requires a §5.4 guided bulk update.
