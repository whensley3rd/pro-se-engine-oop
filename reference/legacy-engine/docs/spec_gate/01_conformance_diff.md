# Spec-Gate Artifact 1 — Conformance Diff

**Deliverable:** `CATALOGING_REVISION_SPEC.md` §9.1 — "A diff of the current program against this spec — what already conforms, what conflicts, what's missing."

**Status:** DRAFT for human review. No code changed to produce this.
**Snapshot:** repo at `ed2ed5d` (branch `main`), 2026-08-15.
**Method:** direct reading of `app/*.py`. Every claim below carries a `file:line` citation.

---

## Executive summary

Of the eight pipeline phases, **zero conform as specified**. One (Phase 1) is partially reusable, one (Phase 6) is implemented *inverted* — it does the thing the spec defers, in the direction the spec forbids — and the remaining six do not exist.

Of the thirteen binding architectural principles in §2, **two are satisfied, ten are violated or unimplemented, one is not yet applicable**.

Of the twelve acceptance criteria in §7, **zero are currently satisfiable**.

This is expected and is not a criticism of the existing code. `app/` is a complete, working application built to an earlier design; the specs describe its replacement. The purpose of this diff is to state precisely which parts survive the transition, which are retired, and which have to be built.

**The single most important finding for sequencing:** the entire cataloging program is greenfield except for four reusable utilities. There is no partially-built classifier to finish — nothing to salvage, nothing half-migrated. That makes the work cleanly chunkable and means no migration step has to preserve classifier behavior, only *data*.

---

## 1. Phase-by-phase

Legend: **CONFORMS** · **PARTIAL** (usable, needs change) · **CONFLICTS** (actively does the forbidden thing) · **MISSING**

### Phase 0 — Vocabulary lock — MISSING

| Spec requirement | Current state |
|---|---|
| `Vocabulary` sheet, controlled values for 11 dimensions (§4) | No sheet. No workbook at all. |
| Validate every controlled-vocab field on every write (§3 Phase 0) | No validation anywhere. |
| No auto-creation of vocabulary values | Not applicable — but see the auto-learning finding under Phase 3. |

The doc-type vocabulary that *does* exist is hardcoded in three unsynchronized places:
- `app/intake.py:158-160` (extension sets) and the keyword rule table feeding `detect_type_from_text` (`app/intake.py:502`)
- `app/filestore.py:22` — `FOLDER_MAP`, 44 doc_type keys
- `app/gui.py:66,79,113` — `DOC_TYPE_OPTIONS`, `DOC_TYPE_LABELS`, `DOC_TYPE_FROM_LABEL`

Adding one doc type today requires three coordinated edits with no validation that they agree. This is the concrete argument for Layer 1 and is tracked separately as issue #9.

### Phase 1 — Intake — PARTIAL, with two conflicts

**Conforms / reusable:**
- Recursive file walk with skip lists — `app/intake.py:598-604`
- Parallel workers across files (spec §8 explicitly allows this for Phase 1) — `app/intake.py:611`
- SHA-256 file hashing, chunked — `app/filestore.py:213`
- A form of idempotency: `scan_cache` keyed on path + mtime + size — `app/intake.py:614`
- Text extraction across PDF/DOCX/XLSX/PPTX/EML/image — `app/intake.py:207`

**CONFLICTS:**

1. **Phase 1 is not content-blind.** Spec §3 Phase 1: *"No identification, no doc_type guess, no event_date. Phase 1 is content-blind."* `_analyze` (`app/intake.py:704`) computes `date` (`:711`), `case_no` (`:721`), `doc_type` (`:727`), `party` (`:734`), and `account_name` (`:739`) in the same pass as the walk. This single-pass identification is named in spec §1 as *"the root cause of first-exemplar bias (Lesson L14)."*

2. **Filename and folder path are read as classification input.** Spec §2.3 and §3 Phase 3: *"Never read the filename or folder path to derive any field."*
   - Date falls back to the filename — `app/intake.py:714`
   - Case number falls back to the filename — `app/intake.py:721`
   - Doc type falls back to the filename — `app/intake.py:731` calling `_detect_type_from_name` (`:800`)
   - Party falls back to the folder path — `app/intake.py:734` passing `str(src)` into `detect_party_from_text` (`:457`, path-hint branch at `:485-497`)

**MISSING:** `File_Inventory` sheet; permanent `file_id`; `medium` detection by extension **and magic bytes**; `mime_type`; `pages`; `ocr_quality_status`; `ocr_char_count_first5pages`; `ocr_chars_per_page_avg`; `needs_reocr`; `source_context`; `batch_id`; `last_seen`; `phase2_status`.

**Design note worth a decision:** `scan_cache` identity is `(path, mtime, size)`; the spec's identity is `sha256` (§3 Phase 1, §2.5). Mtime+size is cheaper but not stable across copies, restores, or sync tools — the exact conditions this corpus lives under. Recommend `sha256` becomes the identity of record and mtime+size is kept only as a fast-path cache key.

### Phase 2 — Routing — MISSING

Spec requires assignment to medium queues (`pdf_text`, `pdf_scanned`, `text_doc`, `image`, `video`, `audio`, `native_export`) with `phase2_status`, and that **only the first three are implemented in this revision**.

`group_items` (`app/intake.py:830`) clusters by `(doc_type, party, account_hint)` for batch UI review. That is a different concept entirely — it groups by *proposed classification*, which is precisely the ordering the spec inverts. There is no medium queue and no `phase2_status`.

### Phase 3 — Identification — CONFLICTS (this is the L14 architecture, intact)

Nothing specified here exists: no `app/classifier.py`, no `app/doc_types/`, no `cases/<case>/rules/`, no `Doc_Proposals`, no anchor classes, no pause semantics, no dry-run.

What exists instead, and how each piece conflicts:

| Current behavior | Citation | Violates |
|---|---|---|
| Keyword table → doc_type, no registry | `intake.py:502` | §2.11 three-layer architecture; RULES_DESIGN §1.2 |
| Filename fallback → doc_type | `intake.py:731`, `:800` | §2.3; RULES_DESIGN §1.9; SCANNER §13.1 |
| Auto-learned patterns applied silently | `intake.py:636-644` via `check_pattern` (`:66`) | RULES_DESIGN §1.1 *"The program never invents a rule"*; SCANNER §13.3 |
| Learned patterns persisted | `db.py:467` `save_pattern`, table `intake_patterns` | same |
| Confidence string (`high`/`medium`/`low`) as decision proof | `intake.py:764-766` | SCANNER §14 *"Use a confidence score as a substitute for a rule match"* — forbidden. Spec threshold is numeric 0.85 (CLAUDE.md §CONVENTIONS) and appears nowhere in code. |
| No pause on unknown — run completes | `intake.py:584` loop | SCANNER §1; §13.2 |
| Result committed to filesystem | `intake.py:879` `execute_intake` | §2.12 proposals/promotion split |
| No OCR quality gate before matching | — | §5.7; RULES_DESIGN §7.2 |
| No CONFLICT concept (first match wins) | `intake.py:822-825` | §3 Phase 3; SCANNER §8 |

**Live-data note:** `intake_patterns` currently holds **66 rows** of auto-learned classification patterns in `~/.pro-se-litigation-engine/records.db`. These are the persisted form of the L14 failure mode. Their disposition is addressed in artifact 2.

### Phase 4 — Deduplication / family linking — MISSING (deferred by spec; schema must accommodate)

`normalize.py` performs exact SHA-256 duplicate skipping against a manifest (`app/normalize.py:445`). That is byte-identity dedup, not the spec's normalized-text `content_hash` with fuzzy family grouping (§5.2). No `document_family_id`, no `canonical` flag. Correctly out of scope for this revision; the schema addition in artifact 2 reserves the columns.

### Phase 5 — Privilege / sensitivity flagging — MISSING

No `privilege_class` field, no detectors, nothing. Spec §3 Phase 5 requires this to run **at identification**, before any downstream output: *"A document never reaches downstream output without a privilege class set."*

This is the highest-consequence gap in the list. The current pipeline will happily file a document containing an SSN or a privileged communication into an output folder with no marking. Given the corpus (discovery productions, financial records, minor's information), this should be weighted above the convenience items when sequencing.

### Phase 6 — Renaming and folder projection — CONFLICTS (inverted)

Spec §3 Phase 6 says this phase is **out of scope for this revision**, and when built must generate filenames and folders *as a projection of ledger queries*, never by moving canonical files.

Current code does the opposite, today, as the primary record:
- `build_filename` (`filestore.py:177`) — filename is the record
- `get_dest_folder` (`filestore.py:162`) — folder encodes the classification
- `execute_intake` (`intake.py:879`) — copies/moves files into the classification folder

Because the classification lives in the filename and the path, and there is no ledger, **spec §2.10 (reversibility by a single bulk update) is currently unachievable** — changing a classification means moving files.

### Phase 7 — Audit pull — MISSING

No random-sample review report. Nothing to note beyond its absence.

---

## 2. Ledger schema (§4)

| Sheet | State |
|---|---|
| `File_Inventory` | MISSING |
| `Doc_Proposals` | MISSING |
| `Doc_Inventory` | MISSING |
| `Vocabulary` | MISSING |
| `Decision_Log` | MISSING |
| `Excerpt_Map` | MISSING |
| `Settings` (8 template vars + config) | MISSING as a sheet; `Settings` dataclass (`app/models.py:109`) carries `plaintiff_name` and `defendant_name` only |

**`openpyxl` is declared in both dependency manifests and imported at `app/intake.py:270` solely to read `.xlsx` files as *input documents*.** No code reads or writes a ledger workbook.

### ⚠ Blocking discrepancy — the ledger does not exist anywhere reachable

Spec §1 states as an explicit assumption: *"The ledger lives in `0__Chronological_Ledger.xlsx`"* and instructs: *"If any of these assumptions are wrong, **stop and surface the discrepancy** before refactoring."*

Verified 2026-08-15:
- No `.xlsx` anywhere in the repository.
- `Settings.base_folder` in the live database is `F:/Discovery Test`. The `F:` volume is mounted, but **`F:/Discovery Test` does not exist**, and no file matching `*Chronological*` or `*.xlsx` exists on `F:` within three directory levels.

Consequences, both surfaced rather than worked around:
1. Artifact 3 (Vocabulary draft) cannot derive values from "doc_types observed in existing event sheets" as §9.3 directs. See artifact 3 for exactly which dimensions this affects and which are unaffected.
2. Artifact 4 (registry draft) cannot be authored "against the actual case corpus" as RULES_DESIGN §4.9 directs.
3. Acceptance criteria §7.1–7.8 cannot be exercised without a corpus.

**This needs your input before issues #5–#8 can proceed.** Issues #3 and #4 are unaffected.

> **RESOLVED 2026-08-15 (later same day):** the drive remounted as `H:`. The master ledger is at
> `H:/pro-se-ligiation-engine-test/Case No. 20CVD006144-590/_Intake/01_Originals/0. Chronological_Ledger.xlsx`
> with all eight protected event sheets intact, and two corpora exist:
> - `H:/Discovery Test/Case No. 20CVD006144-590` — 730 files (728 PDF + 2 CSV), partially organized (`Discovery`, `Docket`, `Financials`, `_Intake`, `_Review`), intake report dated 2026-05-18.
> - `H:/pro-se-ligiation-engine-test/Case No. 20CVD006144-590` — 4,284 files in the full legacy `_CASE_TREE` layout; this is the "already-cataloged" tree the §9.2 backfill targets. Media mix: 2,845 pdf, 581 docx, 308 png, 210 jpg, 98 msg, 33 xlsx, 30 txt, 21 eml/json/html each, 19 jpeg, 16 mp4, 10 doc, 9 zip, 6 heic, 2 wav.
>
> Residual items: `Settings.base_folder` still says `F:/Discovery Test` (stale drive letter — and note drive letters have now changed once already, an argument for a config value the GUI can re-point rather than anything baked into rows); **which of the two trees is the backfill target (or both)** is a new open question; and the ledger's actual filename (`0. Chronological_Ledger.xlsx`) differs from the `0__Chronological_Ledger.xlsx` the docs cite.
>
> **Resolved 2026-10-04:** `Settings.base_folder` now points at `H:`; the backfill target is the 730-file tree (Q7′); and `CATALOGING_REVISION_SPEC.md` §1 now states that `0__Chronological_Ledger.xlsx` is the working-copy name and `0. Chronological_Ledger.xlsx` the untouched original.

---

## 3. Binding principles (§2)

| # | Principle | State | Note |
|---|---|---|---|
| 1 | Medium ≠ content; categorize within a medium stage | **VIOLATED** | Single pass over all extensions, `intake.py:704` |
| 2 | Unit of analysis is the logical document | **MISSING** | One row per physical file; no `parent_file_id`/`page_range` |
| 3 | Ledger is truth; filenames are a projection | **INVERTED** | Filename/folder *is* the record |
| 4 | Folders are output, not input | **VIOLATED** | `get_dest_folder` at `filestore.py:162` is input to filing |
| 5 | Stable IDs at intake, never reused | **MISSING** | No `file_id`, `doc_id`, or `proposal_id` |
| 6 | Append-only history | **MISSING** | No `Decision_Log`; re-scan overwrites cache rows |
| 7 | Controlled vocabularies, validated on write | **MISSING** | Three hardcoded tables, no validation |
| 8 | `UNKNOWN_PENDING_REVIEW` is a valid value | **PARTIAL** | `doc_type='unknown'` + `needs_review` exist (`intake.py:757`) but do **not** halt the run — the spec's point |
| 9 | Relevance is a deep-pass decision | **CONFORMS** | No `is_relevant` field exists; conforms by absence |
| 10 | Reversibility by single bulk update | **VIOLATED** | Decisions baked into filenames and folder structure |
| 11 | Three-layer classification architecture | **MISSING** | — |
| 12 | Proposals/promotion split | **MISSING** | `GroupedReviewDialog` (`gui.py:995`) is human-gated in spirit, but it gates a *file move*, not a ledger promotion, and is not reversible by ledger update |
| 13 | Anchor classes required | **MISSING** | — |

Conforming: #9 (by absence). Partial: #8. All others violated or unimplemented.

---

## 4. What survives the transition

Per RULES_DESIGN §12, plus what this review confirms:

| Asset | Citation | Disposition |
|---|---|---|
| File walking + skip lists | `intake.py:598` | **Reuse** in Phase 1, stripped of `_analyze` |
| SHA-256 hashing | `filestore.py:213` | **Reuse** unchanged — now covered by tests |
| OCR/text extraction | `intake.py:207` | **Reuse**, re-windowed to first 5 pages (RULES_DESIGN §7.1) |
| Folder normalization (unzip→convert→OCR→manifest) | `normalize.py:50` | **Reuse** as a pre-Phase-1 stage; already idempotent via SHA-256 |
| Database seam `set_db_path` | `db.py:22` | **Reuse** — already the test seam |
| `make_pattern_key` / `check_pattern` / `save_pattern` | `intake.py:41,66,73`; `db.py:467,486` | **Retire** — RULES_DESIGN §12: *"they encode first-exemplar bias… Old code archived to `/old/`"* |
| `_detect_type_from_name` | `intake.py:800` | **Retire** — filename classification |
| `detect_type_from_text` keyword table | `intake.py:502` | **Retire** — replaced by registry + rules |
| `build_filename` / `get_dest_folder` / `execute_intake` | `filestore.py:177,162`; `intake.py:879` | **Defer** — becomes Phase 6 projection, out of scope this revision. Do not delete; re-point at the ledger later. |
| `FOLDER_MAP` / `DOC_TYPE_LABELS` / keyword tables | `filestore.py:22`; `gui.py:79` | **Replace** with registry reads (issue #9) |

Everything in the "reuse" column is now covered by the test suite added in `1ebefdc`, which is what makes retiring the adjacent code safe.

---

## 5. Acceptance criteria (§7) — current standing

| # | Criterion | Now |
|---|---|---|
| 1 | Full pipeline populates `File_Inventory` + `Doc_Proposals`, no vocab violations | ✗ no sheets |
| 2 | Multi-doc PDF flagged `possible_combined_pdf`, not split | ✗ no detection |
| 3 | Native + Bates copies get distinct `source_context` | ✗ no field |
| 4 | Bank statement and motion get different `event_date_basis` | ✗ no field |
| 5 | `recatalog --dry-run` / `--undo` | ✗ no CLI |
| 6 | SSN → `privilege_class=financial_pii` before Phase 6 | ✗ no Phase 5 |
| 7 | Re-running any phase is a no-op | ~ partial (scan cache only) |
| 8 | Delete output tree, re-run Phase 6, same projections | ✗ no ledger to project from |
| 9 | Classifier **cannot** write `Doc_Inventory` | ✗ vacuous — neither exists |
| 10 | Rule with wrong `fields` shape fails to load | ✗ no loader |
| 11 | Rule failing `minimum_anchor_classes` fails to load | ✗ no loader |
| 12 | Classifier pauses on first UNKNOWN | ✗ no classifier |

Criteria 9–12 are the L14 structural defenses and should be written as integration tests **before** the classifier body, against the harness added in `1ebefdc`.

---

## 6. Recommended sequencing

Derived from the dependency structure above, reconciled with the open issues:

1. **#3 Settings** — unblocked today. SCANNER §15.4 makes empty template variables a hard stop, so no classifier can start without this. Six of eight variables are missing.
2. **#4 Case scaffold** — unblocked today.
3. **Ledger question** — blocked on you (see §2 above). Needed before #5.
4. **#5 Registry** — needs the corpus to author against.
5. **Phase 1 rebuild** — split `_analyze` out of `scan_folder`; add `File_Inventory` + `file_id` + OCR quality gate. *Not currently an issue; recommend filing.*
6. **#6 Classifier** — write acceptance criteria 9–12 as tests first.
7. **#7 Quarantine `intake.py`** — after #6 exists as the replacement.
8. **#8 Ledger sheets + first gated run.**

Item 5 is a gap in the current issue list: rebuilding Phase 1 as content-blind is a prerequisite for the classifier and is not covered by any existing issue. Recommend filing it between #5 and #6.
