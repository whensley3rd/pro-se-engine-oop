# Legacy catalog/scanner reconciliation (2026-12-24)

Closes the "not done" section of `document-workflow-2026-12-22.md` (issue #124, follow-up to #9 item 7).

## Sources checked

- Sibling repo `pro-se-litigation-engine`, `main` at `c1b336b` (2026-10-10), read from the local checkout:
  `CATALOGING_REVISION_SPEC.md` (the master spec, "REV" below), `SCANNER_OPERATING_RULES.md` ("SCAN") and the
  section list of `CATALOGING_RULES_DESIGN.md` ("DESIGN").
- All three files are byte-identical to the snapshot in `reference/legacy-engine/` (`diff` printed nothing).
- OOP code at `c88cea2`: `src/features/{catalog_engine,classifier,intake,proposals,rules}.py`,
  `contracts/{classifier,proposals,registry,vocab,cases,intake,rules}.py`, `data/`, `pyproject.toml`.
- Existing audit: `REQUIREMENTS.md` (rows R001-R031, 2026-10-21 refresh). Where a status below rests only on that
  file, it is marked *per REQUIREMENTS*, not re-verified.

Scope limit: `DESIGN` was reviewed by section list only (948 lines); its per-field matching semantics (section 5.6/6), extractor
kinds and cluster-review details were **not** compared line by line and are marked unverified.

## Status by spec item

| Spec | Requirement | OOP evidence | Status |
|---|---|---|---|
| REV §2.3, §4 | Excel `0__Chronological_Ledger.xlsx` is the source of truth; catalog sheets live in it | No `openpyxl`/`Chronological_Ledger` anywhere in `src/`, `contracts/`, `main.py`, `pyproject.toml` (grep). Catalog tables are SQLite: `catalog_vocabulary/rules/runs/proposals/inventory/decision_log` (`src/features/catalog_engine.py:888-1000`) | **Missing** (R007-R009) |
| REV §4 | Sheets `File_Inventory`, `Doc_Proposals`, `Doc_Inventory`, `Vocabulary`, `Decision_Log`, `Settings` | Equivalents as SQLite tables: `intake_files` (`intake.py:74`), `catalog_proposals`, `catalog_inventory`, `catalog_vocabulary`, `catalog_decision_log`, `case_settings` (`cases.py:48`). `Excerpt_Map` absent (grep) | **Partial**: columns match; storage differs |
| REV §2.5 | Stable IDs for files, docs, proposals | `format_id`/`parse_id` (`catalog_engine.py:1004`); R011 notes identity is `(case_id, sha256, original_path)` | Partial (per REQUIREMENTS) |
| REV §2.7, §3 Ph0 | Controlled vocabulary on every write | `data/vocabulary.csv` has all spec dimensions: doc_type, document_family, medium, source_context, custodian, issue_tag, privilege_class, event_date_basis, anchor_class, match_mode, party. Validation via `allowed_check` in the run-start checklist (`classifier.py:300`) | **Met** locally; no vocab edit UI, no logged bulk rename (R014) |
| REV §3 Ph1 | Content-blind intake: hash, medium, OCR status, source_context | `intake_files`, columns incl. `ocr_chars_per_page_avg` (`intake.py:88`); `source_context` on `contracts/intake.py:80` | **Met** (R010) |
| REV §3 Ph2, SCAN §6 | Route by medium; only pdf_text/pdf_scanned/text_doc first; others deferred | `contracts/intake.py:19`: every other medium is `DEFERRED`. Screenshot-OCR / photo / audio-pairing sub-statuses (`needs_screenshot_ocr`, `needs_human_subject_id`, `paired_file_id`) not found in `contracts/intake.py` | **Partial** (R012) |
| REV §5.7, SCAN §9 | OCR gate: EMPTY<50, LOW 50-500 or <100/page | Defaults 50/500/100 and window 5 in `contracts/cases.py:90-93`; applied `intake.py:456-459`; `OCR_PROBLEM` kept distinct from UNKNOWN (`contracts/classifier.py:12`) | **Met** |
| SCAN §1-2 | Exactly one rule matches; UNKNOWN / CONFLICT / INCOMPLETE / OCR_PROBLEM; pause | `contracts/classifier.py:10-14,54-56`; `classifier.py:366-368` | **Met** at contract/code level; term-matching details unverified |
| SCAN §8 | High-risk doc types pause immediately on CONFLICT | `HIGH_RISK_DOC_TYPES` = spec §8 list (`catalog_engine.py:55-62`); privilege-override trigger `classifier.py:607-610`. The spec's `evidence_readiness` flags trigger: not checked | **Met** except evidence-readiness flags (unverified) |
| SCAN §15 | Run-start checklist (settings, registry, rules, vocabulary) | `Classifier._checklist` (`classifier.py:300-330`): blocks on missing template variables, registry load errors, invalid active rules. Items 1, 6-8 (case/path display, queue size, resume state, prior pending proposals) not shown by it | **Partial** |
| REV §2.12, §5.8, SCAN §2 | Classifier writes only proposals; only human step writes inventory | `proposals.py:1-4`: `ProductionProposalReview` is the only inventory writer; separate `catalog_proposals`/`catalog_inventory` tables | **Met** (R022) |
| SCAN §10 | Proposal row fields | `catalog_proposals` (`catalog_engine.py:928-960`) carries every listed field, including `matched_anchors`, `possible_combined_pdf`, `review_warnings`, cluster/subgroup | **Met**; stored as SQLite columns, not workbook |
| SCAN §11, §12 | Rules versioned, never overwritten, draft/active/retired, dry-run before activation | `catalog_rules` has `UNIQUE(case_id, rule_id, version)`, status, retired_at/reason (`catalog_engine.py:902-915`); `dry_run`/`activate`/`retire` (`rules.py:196,255,292`) | **Intentional divergence**: SQLite rows instead of `<rule_id>.vN.yaml` + manifest. Spec requires YAML under `cases/<case>/rules/`; the manual-authoring API does not enforce dry-run (per REQUIREMENTS R016) |
| DESIGN §4, SCAN §7 | Doc-type registry from `app/doc_types/*.yaml`; starter set of ~38 types | `data/doc_types/` holds 4 files (`bank_statement`, `motion_draft`, `motion_filed`, `unknown_pending_review`); vocabulary lists 37 doc_type values | **Partial**: by design human-authored (R015); drafts/filed split is present for motions only |
| SCAN §4(a), DESIGN §9.6 | Click-assisted rule authoring, saved as draft, dry-run, then activation | `RuleAuthoring` and `catalog_click_authoring` (`rules.py:123`); R021 | **Met** locally (per REQUIREMENTS) |
| REV §3 Ph3, §5.1 | Combined-PDF detection flag; no splitting | `detect_combined_pdf` (`classifier.py:341`); `possible_combined_pdf` column. Per-page markers and `Excerpt_Map` absent | **Partial**; splitting deferred as the spec says |
| REV §5.3 | One event_date + basis; other dates in `secondary_dates` | `secondary_dates` column; promotion initializes it empty (R059) | **Partial** |
| REV §3 Ph4, §5.2 | Dedup/family linking | `content_hash` is the file SHA-256, `document_family_id` is a proposal cluster (R027) | Deferred, as the spec permits |
| REV §3 Ph5, §5.6 | Privilege/PII detectors (SSN, account numbers, minors, medical) | Only doc-type default and rule override of `privilege_class` (`catalog_engine.py:737-741,525`, `proposals.py:269`); no detector found. REV §7 criterion 6 (full SSN flagged `financial_pii`) therefore not met | **Missing** (R028). The two specs disagree on whether detection is in this revision |
| SCAN §10 / REV §4 | Decision log append-only; privileged text never logged | `catalog_decision_log` (`catalog_engine.py:988`); no-privileged-content rule documented at `catalog_engine.py:1032`. `LogAction` (`contracts/vocab.py:158-173`) has every REV §4 action (classify, reclassify, promote, demote, split, merge, relevance_change, privilege_change, rule_authored, rule_modified, rule_retired, doctype_authored, doctype_modified) plus `rule_authored_click` | **Met** (R024: no workbook log, demotion/reclassification history incomplete) |
| REV §5.5 | `recatalog` with `--dry-run` and `--undo` | No `recatalog` anywhere in `src/`, `contracts/`, `main.py` (grep) | **Missing** (R025; held by #56) |
| REV §3 Ph6 | Ledger-driven renaming and folder projections | Not implemented; spec marks it out of scope for the first revision | Deferred (R029) |
| REV §3 Ph7 | Random audit sampling and report | Not found | **Missing** (R030; held by #56) |
| REV §8 | Backfill of existing corpus, dry-run first | `docs/legacy-corpus-backfill.md`; R031 | **Partial**: content-blind intake only; acceptance run pending |

## Gaps that matter

1. **Excel authority (REV §2.3).** Not implemented. Owner decision on #16 (2026-10-20, Excel is the main record) is not
   reflected in code; #16 is closed and no open issue tracks it. This is the largest divergence and blocks R001, R007-R009,
   R029, R049.
2. **Rule storage.** SQLite instead of the spec's YAML library; accepted so far but never recorded as an owner decision.
3. **Privilege/PII detection** absent, so REV §7 criterion 6 fails.
4. **`recatalog` and Phase 7 audit** absent (held by #56).
5. **Run-start checklist** shows only part of SCAN §15.
6. **Registry** holds 4 of the ~38 spec doc types (human-authored by design).

## Not verified

- DESIGN §5.6/§6 term-matching semantics and extractor kinds; §9.4-9.5 cluster/conflict review behaviour.
- Behaviour against a real corpus (acceptance run still pending, see #9 and `legacy-corpus-backfill.md`).

## Follow-up

The Excel-authority gap has no open tracking issue. Opening one needs the owner's decision.
