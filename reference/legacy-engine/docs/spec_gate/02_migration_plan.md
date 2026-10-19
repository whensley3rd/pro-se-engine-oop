# Spec-Gate Artifact 2 — Migration Plan

**Deliverable:** `CATALOGING_REVISION_SPEC.md` §9.2 — "A migration plan that brings existing rows under the new schema without losing data, including a one-time script to backfill `file_id` and `sha256` for already-cataloged files."

**Status:** DRAFT for human review. No code written, no data changed.
**Snapshot:** repo `ed2ed5d`; live database `~/.pro-se-litigation-engine/records.db` inspected read-only 2026-08-15.

---

## 0. Scope note on this artifact

§9.2 asks for a plan *"including a one-time script."* §9 also closes with *"Stop and present these four artifacts before refactoring code."* Those pull in opposite directions, so I have **specified** the backfill script in §5 below in enough detail to implement mechanically, but have **not written it**. Say the word and it's a short task; I did not want to slip code past a gate whose entire purpose is to stop code.

---

## 1. What actually exists to migrate

### 1.1 Live database — `~/.pro-se-litigation-engine/records.db` (9.6 MB)

| Table | Rows | Disposition |
|---|---:|---|
| `gmail_imports` | 1,212 | **Preserve.** Dedup ledger for mail ingestion; still needed. |
| `intake_patterns` | 66 | **Archive then drop.** Auto-learned classification patterns — the persisted L14 failure mode. |
| `recent_inputs` | 15 | Preserve (UI convenience). |
| `pdf_field_patterns` | 9 | **Archive then drop.** Learned field-extraction anchors — L14-shaped. |
| `runs` | 7 | Preserve (scraper history). |
| `settings` | 23 | **Migrate** — see §4. |
| `saved_searches` | 2 | Preserve. |
| `cases` | 1 | Preserve. |
| `changes` | 0 | Preserve (empty). |
| `intake_rules` | 0 | **Drop.** Never used; see §1.3. |
| `scan_cache` | 0 | **Drop or rebuild.** Empty; superseded by `File_Inventory`. |

**Good news for sequencing:** `scan_cache` is empty, so there are no cached classifications to migrate and no risk of carrying stale doc_type guesses forward.

### 1.2 The 66 learned patterns are visible evidence of first-exemplar bias

| Learned `doc_type` | Patterns |
|---|---:|
| `financial_defendant_bank` | 45 |
| `unknown` | 7 |
| `financial_defendant_tax` | 5 |
| `financial_defendant_paystub` | 4 |
| `financial_defendant_w2` | 2 |
| `financial_plaintiff_bank` | 1 |
| `discovery_served` | 1 |
| `discovery_received` | 1 |

68% of learned patterns are one doc type. This is exactly the shape L14 describes: the corpus that happened to be processed first defined the criteria. **These must not be used to seed the new rule library** — they are the artifact the rule library exists to replace. Archive for the record, then drop.

### 1.3 ⚠ Schema drift — the live database is ahead of the committed code

Two tables and five columns exist in `records.db` that **no code in the repository creates or reads**:

| Orphan | Detail |
|---|---|
| table `intake_rules` | `rule_id, created_from_file, rule_scope, conditions, action, confidence_bump, use_count, created_at, updated_at` — 0 rows |
| table `pdf_field_patterns` | `pattern_key, doc_type, party, date_anchor, date_value, name_anchor, name_value, account_anchor, account_value, use_count, …` — 9 rows |
| `scan_cache` columns | `event_date_basis`, `artifact_class`, `matched_rule_ids`, `sha256`, `text_hash` — present live, absent from `app/db.py` |

Verified: `app/db.py` creates exactly nine tables and its `scan_cache` DDL has fifteen columns, not twenty. So a **newer version of `db.py` than the one committed** wrote this database — code that is either uncommitted locally or was removed without a migration.

Two things follow, and both need your input:

1. **`intake_rules` is auto-rule-learning infrastructure.** `created_from_file` + `confidence_bump` + `use_count` describe rules derived from documents and weighted by how often they fire. That is a more advanced form of the exact thing RULES_DESIGN §1.1 forbids: *"The program never invents a rule from observed data."* It was staged and never used (0 rows). **Recommend dropping it rather than migrating it** — the spec's rule library is human-authored YAML under `cases/<case>/rules/`, not a database table.

2. **Was there a newer `db.py`?** If uncommitted work exists on another machine or in an editor buffer, it should be recovered or consciously abandoned before we build on this schema. If it is gone, the orphan columns are harmless but should be dropped so the schema matches the code.

**This is a question for you, not something I should decide.**

### 1.4 The already-cataloged file tree — was unreachable (RESOLVED 2026-08-15, see the addendum below)

`Settings.base_folder` = `F:/Discovery Test`. The `F:` volume is mounted but **that folder does not exist**, and no `.xlsx` or `*Chronological*` file exists on `F:` within three levels.

So the population §9.2 calls "already-cataloged files" cannot be enumerated right now, and the master ledger cannot be read. The backfill script in §5 is specified against that tree; it cannot be *run* until the drive or a copy of the corpus is available.

**Needed from you:** the current location of (a) the organized case tree and (b) `0__Chronological_Ledger.xlsx`.

> **RESOLVED 2026-08-15 (later same day):** drive remounted as `H:`. Ledger:
> `H:/pro-se-ligiation-engine-test/Case No. 20CVD006144-590/_Intake/01_Originals/0. Chronological_Ledger.xlsx`
> (eight event sheets verified, read from a scratchpad copy). Two candidate corpora found — the 4,284-file organized tree beside the ledger, and the 730-file all-PDF `H:/Discovery Test` tree. **Q7 is replaced by Q7′: which tree does the backfill target first?** The organized tree is the natural §9.2 target ("already-cataloged files"); the 730-PDF tree matches this revision's `pdf_text`/`pdf_scanned` scope and would make a cleaner first classifier corpus. Note also `Settings.base_folder` still carries the stale `F:` letter, and two superseded ledger versions (incl. a `_2` suffix) sit beside the master in `01_Originals/` — immutable tree, so they stay, but the working copy must reference the master by exact name.
>
> **Q7′ DECIDED (owner, 2026-08-15): the 730-file all-PDF tree** — `H:/Discovery Test/Case No. 20CVD006144-590` — **is the first-run target.** Consequences:
> - The §5 backfill script and the first Phase-1/Phase-3 runs point at this tree. Its 728 PDFs + 2 CSVs sit entirely inside this revision's implemented queues (`pdf_text`/`pdf_scanned`; the CSVs route `native_export` → deferred).
> - The 4,284-file organized tree becomes a **second, later batch** under its own `batch_id` — same script, same idempotency rules, run after the loop is proven on the small corpus. The §2.1 legacy-value mapping and the `legacy_folder_hint` question (Q5) apply to that batch, not the first run, since the 730-tree is only partially organized (`Discovery`, `Docket`, `Financials`, `_Intake`, `_Review`).
> - `Settings.base_folder` updated `F:/Discovery Test` → `H:/Discovery Test` (stale drive letter; settings snapshot taken first).

---

## 2. The core vocabulary problem: legacy conflates dimensions the spec separates

This is the substantive migration finding, and it drives everything in §3.

The legacy scheme encodes **party** and **direction** *inside* the doc_type string. The new scheme makes doc_type a pure document-shape and moves party/direction into fields on the registry entry.

```
LEGACY:  financial_defendant_bank     ← one string, three dimensions
NEW:     doc_type: bank_statement     ← shape
         holder:   Defendant          ← party_ref field
```

```
LEGACY:  discovery_served / discovery_received      ← direction in the type
NEW:     doc_type: discovery_request                ← shape
         + a direction/party field                  ← see open question Q3
```

Consequence: the mapping is **not** one-to-one, and a mechanical rename would destroy information. Each legacy value maps to (new doc_type + one or more field values).

A second, subtler conflict: **legacy `motion_filed` and new `motion_filed` mean different things.** Legacy `motion_filed` = "a motion *we* filed" (as opposed to `motion_received`, from the other side) — an axis of *direction*. New `motion_filed` = "a motion bearing court file-stamp markers" (as opposed to `motion_draft`) — an axis of *status*. Same token, different semantics. Any migration that treats these as equal will mis-map.

### 2.1 Mapping table — 42 legacy values

`M` = mechanical (safe to automate). `H` = **needs human decision per document** — do not automate.

| Legacy | New `doc_type` | Collapsed dimension → field | |
|---|---|---|:-:|
| `docket` | `court_docket_or_roa` | — | M |
| `case_event` | `court_docket_or_roa` *(or its own type)* | — | H |
| `hearing_notice` | `notice_of_hearing` | — | M |
| `hearing_audio` | `audio_recording` | — | M |
| `hearing_transcript` | `transcript_hearing` | — | M |
| `motion_filed` | `motion_filed` **or** `motion_draft` | direction → `filer` | **H** |
| `motion_received` | `motion_filed` | direction → `filer` = opposing | **H** |
| `order` | `order_filed` **or** `order_draft` | — | **H** |
| `discovery_served` | `discovery_request` | direction → field (Q3) | H |
| `discovery_received` | `discovery_request` | direction → field (Q3) | H |
| `discovery_response` | `discovery_response` | — | M |
| `discovery_production` | *no target in SCANNER §7* | — | **H** |
| `exhibit` | `exhibit_compilation` **or** underlying type | — | **H** |
| `email_inbound` / `email_outbound` | `correspondence_email` | direction → field (Q3) | M |
| `letter_inbound` / `letter_outbound` | `correspondence_letter` | direction → field (Q3) | M |
| `financial_{party}_bank` | `bank_statement` | party → `holder` | M |
| `financial_{party}_tax` | `tax_return` | party → `holder`/filer field | M |
| `financial_{party}_w2` | *no target in §7* — see Q4 | party → field | **H** |
| `financial_{party}_paystub` | `pay_stub` | party → `holder` | M |
| `financial_{party}_other` | **unresolvable** → `unknown_pending_review` | party → field | **H** |
| `screenshot_messages` | `text_message_screenshot` | — | M |
| `screenshot` | `text_message_screenshot` / `social_media_screenshot` / `photo_evidence` | — | **H** |
| `public_record` | *no target in §7* — see Q4 | — | **H** |
| `form_aoc` / `form_local_rule` / `form_federal` / `form_other` | *no target in §7* — see Q4 | — | **H** |
| `draft` | `motion_draft` / `order_draft` / `affidavit_draft` / `internal_work_product` | — | **H** |
| `note` | `internal_work_product` | — | M |
| `unknown` | `unknown_pending_review` | — | M |

`{party}` ∈ {`plaintiff`, `defendant`, `unknown`}; maps to the party field, with `unknown` → leave unset and let Phase 3 fill it.

**Roughly half the legacy values require per-document human judgment.** `order` → filed-vs-draft is explicitly a pause condition under SCANNER §6.7: *"When you encounter one and aren't sure which, **pause**. The distinction matters for evidence purposes and you cannot guess."*

### 2.2 Therefore: do not migrate classifications at all

Given (a) half the mapping needs per-document judgment, (b) L14 established that many legacy classifications are simply wrong, and (c) the spec requires human-gated promotion anyway —

**Recommendation: migrate *files*, not *classifications*.** Every already-cataloged file gets a `File_Inventory` row and is re-run through Phase 3 from scratch. The legacy classification is carried as a **review hint only**, in a column the classifier is structurally forbidden to read, and shown to you during cluster review.

This is more work than a rename script and it is the only version that satisfies §2.3, §2.12, and L14. It also means the mapping table above is a *review aid*, not an automation spec.

---

## 3. Target ledger schema — creation, not migration

Per §4 and CLAUDE.md hard rule 3, the eight existing event sheets are **never touched**. The cataloging program adds sheets to a **working copy**:

| New sheet | Source |
|---|---|
| `File_Inventory` | §4; populated by the backfill script (§5), then by Phase 1 |
| `Doc_Proposals` | SCANNER §10 full schema |
| `Doc_Inventory` | §4; written **only** by human promotion |
| `Vocabulary` | artifact 3 |
| `Decision_Log` | §4, append-only |
| `Excerpt_Map` | §4 |
| `Settings` | §4, eight template vars + config |

Reserve now, populate later (§5.2 "schema must accommodate"): `content_hash`, `document_family_id`, `canonical`, `parent_file_id`, `page_range`, `split_status`.

**Working-copy rule (§1):** the program never opens the original ledger. First step of any ledger operation is copy-to-working-path, recorded in `Settings.original_ledger_path` / `working_ledger_path`.

---

## 4. Settings migration

Live `settings` holds 23 key/value rows. Six of the eight template variables are missing (issue #3), and the two that exist need a format decision:

| Live key | Live value | Target |
|---|---|---|
| `plaintiff_name` | `Hensley, Winston` | `{plaintiff_name}` |
| `defendant_name` | `Cione, Erika` | `{defendant_name}` |
| `primary_case_no` | `20CVD006144-590` | `{case_no}` |
| — | — | `{plaintiff_counsel}` = *(self / pro se)* |
| — | — | `{plaintiff_firm}` = *(n/a)* |
| — | — | `{defendant_counsel}` = `Wesley Steven White` |
| — | — | `{defendant_firm}` = *(sole practitioner)* |
| — | — | `{judge_name}` = `Jena Culler` |

**⚠ Format conflict — needs your decision (Q1).** Stored values are `Last, First` (`Hensley, Winston`). Template variables are substituted into rule anchor terms and matched against OCR text (RULES_DESIGN §5.6). Documents render names as `Winston Hensley`, `WINSTON HENSLEY`, or `Hensley` — almost never `Hensley, Winston`. Substituting the stored value verbatim would produce anchors that match nothing.

Options: (a) store display order `Winston Hensley` and let rules use `{plaintiff_name}` for the full form plus a separate last-name anchor; (b) add derived `{plaintiff_last}` / `{defendant_last}` variables — but the eight variables are fixed by RULES_DESIGN §10.5, so this is a spec change; (c) keep `Last, First` and require rules to spell out literal name variants, forfeiting the generalization templates exist for.

**Recommend (a).** It is the only option that needs no spec change and produces anchors that match real documents. Note that CLAUDE.md §CASE CONTEXT already lists these as `Hensley` and `Cione` — bare surnames — which is a *third* format, so this needs settling once, explicitly.

**⚠ Case-number format (Q2).** Live value is `20CVD006144-590`. CLAUDE.md records the case as `20-CVD-6144`, *"also appears as 20-CVD-006144-590."* Three renderings, and `intake.py:82` `_NC_CASE_RE` matches the unhyphenated form only. Since `{case_no}` becomes a `case_anchor` in every court-record rule, the canonical form and its accepted variants must be fixed before rules are authored.

Also migrate into `Settings`: `confidence_threshold` = 0.85, `ocr_empty_text_threshold` = 50, `ocr_low_text_threshold` = 500, `first_pages_ocr_window` = 5, `original_ledger_path`, `working_ledger_path`, filename projection template.

---

## 5. Specification — one-time backfill script

Delivers §9.2's *"one-time script to backfill `file_id` and `sha256` for already-cataloged files."* **Specified, not written.**

**Name:** `scripts/backfill_file_inventory.py` · **CLI:** `python -m scripts.backfill_file_inventory --root <path> --ledger <working.xlsx> --batch-id <id> --source-context <vocab> [--dry-run]`

### 5.1 Contract

**MUST:**
- Walk `--root` recursively, reusing `intake.py:598` skip logic (no re-implementation).
- Per file compute: `sha256` (`filestore.py:213`), `byte_size`, `mime_type`, `medium` (extension **and** magic bytes per §3 Phase 1), `pages` for PDFs.
- Allocate a permanent `file_id` from a persisted monotonic counter stored in `Settings`. Format `F%06d`. **Never reused**, even if a row is later deleted (§2.5).
- Record `original_path` and `original_filename` verbatim.
- Take `source_context` from the CLI argument, validated against `Vocabulary` — never inferred.
- Compute the OCR quality gate fields (`ocr_char_count_first5pages`, `ocr_chars_per_page_avg`, `ocr_quality_status`, `needs_reocr`) per §5.7 thresholds read from `Settings`.
- Set `phase2_status` = `pending`.
- Be **idempotent**: identity is `sha256` + `original_path`. Re-running updates `last_seen` only; it never creates a second row or reallocates a `file_id`.
- Support `--dry-run` printing a full row-level plan and writing nothing. **Default to dry-run**; require an explicit `--commit`.
- Write one `Decision_Log` row per batch (not per file) with action `backfill`, the root, the count, and the batch id.

**MUST NOT:**
- Derive `doc_type`, `event_date`, `party`, `case_no`, or any classification field. This script is **content-blind** (§3 Phase 1).
- Read the filename or folder path for anything but `original_path` / `original_filename` (§2.3).
- Move, rename, or modify any file. Read-only against the corpus.
- Write to `Doc_Inventory` or `Doc_Proposals`.
- Create `Vocabulary` values it encounters.

### 5.2 The legacy-classification question (Q5)

Already-cataloged files sit in folders whose *path encodes the legacy classification* (`Financials/Defendant/Bank Statements/…`). That information is worth keeping — and reading it as classification input is exactly what §2.3 forbids.

Proposed resolution: record the path-derived legacy label in a column named to make its status unmistakable — `legacy_folder_hint_DO_NOT_CLASSIFY` — populated by this script only, displayed to you during cluster review, and **never** read by `classifier.py`. Enforce with a test asserting the classifier never references that column.

If you would rather not carry it at all, say so; `original_path` alone preserves the information implicitly.

### 5.3 Edge cases

| Case | Behavior |
|---|---|
| Two files, identical `sha256`, different paths | Two rows, two `file_id`s, distinct `original_path`. Linked in Phase 4. Not an error. |
| Same path, changed content | New `sha256` → new row, new `file_id`; prior row keeps its `file_id` and gets `superseded_by`. Never mutate a hash in place (§2.6). |
| Zero-byte / unreadable | Row created, `ocr_quality_status` = `OCR_ERROR`, `phase2_status` = `deferred`. Never skipped silently. |
| Path exceeds Windows limits | Log and report at end; do not abort the batch. (Hit during this session's purge — real risk on this corpus.) |
| `--root` unreachable | Exit non-zero before writing anything. |

### 5.4 Verification

Dry-run row count equals the file count from an independent `find`; re-running after commit produces zero new rows and N `last_seen` updates; every `file_id` unique; every `sha256` matches an independent `sha256sum` on a 20-file sample; no row carries a `doc_type`.

---

## 6. Retirement plan for L14 artifacts (feeds issue #7)

1. Export `intake_patterns` (66) and `pdf_field_patterns` (9) to `old/runs/2026-08-15_learned_patterns/*.csv` — the record survives, the mechanism does not. **Owner decision 2026-10-09:** the 9 anchor sets are archived only, not converted to rules; they are redone by clicking at a pause under RULES_DESIGN §9.6, which reuses the click-to-identify viewer UI but not its fingerprint storage.
2. Remove `make_pattern_key` / `check_pattern` / `save_pattern` (`intake.py:41,66,73`), `db.save_pattern` / `db.match_pattern` (`db.py:467,486`), and the auto-apply branch (`intake.py:636-644`); archive removed source to `old/superseded_designs/`.
3. Drop tables `intake_patterns`, `pdf_field_patterns`, `intake_rules`; drop the five orphan `scan_cache` columns (or drop the table).
4. Remove `_detect_type_from_name` (`intake.py:800`) and the `detect_type_from_text` keyword table (`intake.py:502`).
5. Add a regression test asserting no module references the removed symbols.

Order matters: **do not retire before `classifier.py` exists** (issue #6), or the app loses intake with nothing replacing it.

---

## 7. Rollback

| Step | Reversal |
|---|---|
| Ledger sheets added | Working copy is a copy; delete and re-copy. Original never touched. |
| Backfill | Additive; delete the `File_Inventory` rows for that `batch_id`. |
| Settings | Snapshot the 23 key/value rows to CSV first. |
| Table drops | Full `records.db` file copy before any DDL. |
| Code retirement | Git history plus `old/` archive. |

Take a `records.db` copy and a `settings` CSV export before the first destructive step. The database is 9.6 MB — cost is nothing.

---

## 8. Open questions for you

| # | Question | Blocks |
|---|---|---|
| Q1 | Name format for template variables — `Winston Hensley`, `Hensley, Winston`, or `Hensley`? (Recommend display order.) | **DECIDED (owner, 2026-10-04): display order** (`Winston Hensley`, `Amanda Cione`). CLAUDE.md and the Settings placeholders updated; re-enter the stored names in Settings. |
| Q2 | Canonical `{case_no}` form and accepted variants | **DECIDED (owner, 2026-10-04): canonical `20CVD006144-590`; searches and rule anchors match every variant** (`20-CVD-6144`, `20-CVD-006144-590`, spacing/padding forms). Implemented in `app/caseno.py`; documented in RULES_DESIGN §5.6. |
| Q3 | Where does direction (inbound/outbound, served/received) live now that it is out of `doc_type` — a registry field per type, or a `Vocabulary` dimension? | **DECIDED (owner, 2026-10-04): a per-type registry `direction` enum field**; no new Vocabulary dimension, no spec edit. |
| Q4 | Doc types with no target in SCANNER §7: blank AOC/local-rule/federal forms, `public_record`, `w2`, `discovery_production`. Author new registry entries, fold into existing, or exclude from cataloging? | **DECIDED (owner, 2026-10-04)** — see artifact 4 §6. No registry entries are pre-authored. |
| Q5 | Carry `legacy_folder_hint_DO_NOT_CLASSIFY`, or rely on `original_path` alone? | **DECIDED 2026-10-04: rely on `original_path` alone**; no hint column. |
| Q6 | Was there a newer uncommitted `db.py` (§1.3)? Recover or abandon? | **DECIDED 2026-10-04: abandon**; the committed `db.py` is the baseline. Orphan tables/columns are dropped when issue #7 retires the old intake code. |
| ~~Q7~~ | ~~Where are the organized case tree and ledger now?~~ **RESOLVED** — found on `H:`; Q7′ (which corpus first) **DECIDED**: the 730-file all-PDF tree. See §1.4 addendum. | — |

Q1–Q3 block rule authoring but not issues #3 or #4. No hard blockers remain.
