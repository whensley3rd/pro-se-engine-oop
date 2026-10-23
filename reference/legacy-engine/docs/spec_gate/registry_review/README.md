# Registry entries: APPROVED 2026-10-04 and moved to `app/doc_types/`

The four entries below were approved by the owner on 2026-10-04 and now live in `app/doc_types/`. This folder is kept only as the record of what was reviewed. Per CLAUDE.md hard rule 7 registry entries are human-authored; these were copied from the specs' own worked examples (`CATALOGING_RULES_DESIGN.md` §4.3, §4.4, §4.5, §4.10) with the 2026-10-04 spec-gate decisions applied. No new field was invented.

| File | Source | Changes from the spec text |
|---|---|---|
| `unknown_pending_review.yaml` | RULES_DESIGN §4.10 | none |
| `bank_statement.yaml` | RULES_DESIGN §4.3 | none |
| `motion_filed.yaml` | RULES_DESIGN §4.4 | `filed_stamp_anchor` added to the minimum anchor classes (R1) |
| `motion_draft.yaml` | RULES_DESIGN §4.5 | `author` optional (R3); `motion_type` uses `enum_ref: motion_filed.motion_type` (R2) |

To approve an entry, tell Claude which ones; they are then moved to `app/doc_types/` in a commit. To change one, say what to change. Every other document type is added later, one at a time, when a real file hits UNKNOWN (SCANNER_OPERATING_RULES §4(c)).

A pre-check was run: each file parses as YAML, its document family and anchor classes exist in the vocabulary draft, its canonical date basis exists, and `motion_draft`'s `enum_ref` resolves.
