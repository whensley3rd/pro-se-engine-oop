# Spec-Gate Artifacts — CATALOGING_REVISION_SPEC §9

The four pre-code deliverables the master spec requires before any refactoring:
*"Stop and present these four artifacts before refactoring code."*

| # | Artifact | File | Status |
|---|---|---|---|
| 1 | Current-vs-spec conformance diff | [01_conformance_diff.md](01_conformance_diff.md) | awaiting review |
| 2 | Migration plan (+ backfill script spec) | [02_migration_plan.md](02_migration_plan.md) | awaiting review |
| 3 | Vocabulary sheet draft | [03_vocabulary_draft.md](03_vocabulary_draft.md) + [.csv](03_vocabulary_draft.csv) | awaiting review — **complete**, 142 rows, all 11 dimensions drafted |
| 4 | Doc-type registry draft | [04_doc_type_registry_draft.md](04_doc_type_registry_draft.md) | awaiting review — nothing written to app/doc_types/ |

**GATE PASSED 2026-10-04: the owner approved all four artifacts (issue #2).** The registry starts small: four drafts for review in `registry_review/`; every other type is added at a pause.
Until then: no classifier code, no rules, no registry files, no ledger writes.

## Decisions the artifacts are waiting on

Consolidated from the four documents; details at the citation.

**~~Hard blocker~~ — RESOLVED 2026-08-15:** drive remounted as `H:`. Master ledger found with all eight event sheets intact; `issue_tag` (15) and `custodian` (10) now drafted from it.
- **Q7′ DECIDED (owner): the 730-file all-PDF tree** (`H:/Discovery Test/Case No. 20CVD006144-590`) is the first-run target; the 4,284-file organized tree follows as a second batch after the loop is proven. *(artifact 2 §1.4)*
- `Settings.base_folder` updated `F:` → `H:` (settings snapshot taken first).

**Spec edits (both binding docs must change together — L14 cascade rule)**
- ~~`medium`: `text_doc` vs `text_export` contradiction between the two specs.~~ **DECIDED 2026-10-04: `text_doc`**; applied to SCANNER §3.
- ~~New `event_date_basis` values~~ **DECIDED 2026-10-04: `scheduled_for` and `proceeding_date` added.** *(artifact 4 R5)*
- ~~`.msg` routing~~ **DECIDED 2026-10-04: added to `native_export`** (REVISION_SPEC §3). *(artifact 3 §7, artifact 4 §1)*
- ~~Ledger filename~~ **RESOLVED 2026-10-04:** `0__Chronological_Ledger.xlsx` is the working-copy name; the original is `0. Chronological_Ledger.xlsx` (stated in REVISION_SPEC §1).

**Design decisions**
- ~~Name format for template variables~~ **DECIDED 2026-10-04: display order** (`Winston Hensley`). *(artifact 2 Q1)*
- ~~Canonical `{case_no}` form and variants.~~ **DECIDED 2026-10-04: `20CVD006144-590`, matching all variants.** *(artifact 2 Q2)*
- ~~Where direction lives~~ **DECIDED 2026-10-04: per-type registry `direction` enum field.** *(artifact 2 Q3, artifact 4 R6)*
- ~~Disposition of legacy types with no SCANNER §7 home~~ **DECIDED 2026-10-04:** forms excluded; `public_record` and `discovery_production` folded; `case_event` dropped; W-2 deferred to the pause. *(artifact 4 §6)*
- ~~`party` vocabulary values and capitalization~~ **DECIDED 2026-10-04: lower_snake_case** (`plaintiff`, `defendant`, `joint`, `third_party`, `court`, `unknown`). *(artifact 3 §5)*
- ~~Review the ledger-derived `issue_tag` and `custodian` sets~~ **DECIDED 2026-10-04: accepted as drafted.** *(artifact 3 §2)*
- ~~Newer uncommitted `db.py`?~~ **DECIDED 2026-10-04: abandon; committed `db.py` is the baseline.** *(artifact 2 §1.3, Q6)*
- ~~Registry details R1–R4, R7, R8~~ **DECIDED 2026-10-04:** R1 add `filed_stamp_anchor`; R2 shared-enum `enum_ref`; R3 `author` optional; R4 no negative anchors; R7 `parent_doc_id`; R8 keep strings. *(artifact 4 §8)*
- ~~Q5 legacy folder hint~~ **DECIDED: rely on `original_path` only.** *(artifact 2 Q5)*
- ~~Pin the 0.85 confidence threshold~~ **DECIDED: REVISION_SPEC §4 Settings is the single authoritative default.**
- ~~`unknown_pending_review` casing~~ **DECIDED: lowercase value**; stated in REVISION_SPEC §2.8.

**All listed decisions are now made. What remains is your approval of the four artifacts themselves (issue #2).**
