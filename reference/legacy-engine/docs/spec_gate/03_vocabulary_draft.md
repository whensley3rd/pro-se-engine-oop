# Spec-Gate Artifact 3 — Vocabulary Draft

**Deliverable:** `CATALOGING_REVISION_SPEC.md` §9.3 — "A populated `Vocabulary` sheet draft based on the doc_types observed in existing event sheets — for human review before lock."

**Status:** DRAFT — **not locked**, not written to any workbook, not loaded by any code.
**Companion file:** `03_vocabulary_draft.csv` — 142 rows in the §4 column order (`field_name, value, definition, added_date, deprecated, deprecated_date, deprecated_reason`), ready to paste into the `Vocabulary` sheet once you approve it.

> **Revision 2026-08-15 (later same day):** the ledger became reachable (`H:` remount) and the two BLOCKED dimensions are now drafted from it — see §2. Every ledger-derived value is marked PROPOSED and carries its derivation source in the definition.

---

## 1. Provenance of every value — read this before approving

Each value carries one of three provenances. **Only the first is safe to approve without further checking.**

| Provenance | Meaning | Dimensions |
|---|---|---|
| **SPEC** | Transcribed verbatim from a binding document. No judgment applied. | `doc_type`, `document_family`, `privilege_class`, `event_date_basis`, `anchor_class`, `match_mode`, `source_context`, `medium` |
| **PROPOSED** | Not transcribed from a spec; drafted for your decision. | `party` (from case context), `custodian` and `issue_tag` (derived from the ledger event sheets — see §2) |

So: 8 dimensions transcribed, 3 proposed for your decision. None blocked.

---

## 2. Ledger-derived dimensions — drafted from the event sheets

*(This section originally documented that §9.3 could not be satisfied because the ledger was unreachable. The `H:` remount resolved that; what follows replaces it.)*

The master ledger was located at
`H:/pro-se-ligiation-engine-test/Case No. 20CVD006144-590/_Intake/01_Originals/0. Chronological_Ledger.xlsx`
and read **from a scratchpad copy, read-only** — the original was never opened for writing. It carries exactly the eight event sheets CLAUDE.md hard rule 3 protects (Misconduct 121r, Master Violation Count 64r, NC Bar Correspondence 69r, Law Enforcement & Agencies 12r, Active Cases 30r, Cases During Suspension 11r, Clerk Verifications 14r, Counsel Verifications 8r).

**`issue_tag` — 15 PROPOSED values**, each with its derivation cited in the CSV definition. Sources: distinct values of Misconduct.`Event Type` (31 values, dominated by Continuance 27 / Filing 22 / FTA 16), Misconduct.`Status Period` (the suspension-window taxonomy), Master Violation Count.`Rule / Statute` (RPC and NCGS citations), and NC Bar Correspondence.`Event Type` (54 values, mostly one-offs). The 15 tags are a **clustering** of those raw values into issue-level groups — e.g. `upl_unauthorized_practice` covers RPC 5.5, NCGS 84-4/84-5, and the Misconduct UPL rows. Raw event strings do not become tags one-for-one; 54 one-off bar-correspondence event names would make a useless controlled vocabulary. **Review the clustering, not just the list** — deciding what counts as one issue is exactly the case-specific judgment the specs reserve to you.

**`custodian` — 10 PROPOSED values**, from the sheets' recipient/agency columns plus the corpus's provenance reality (self, defendant via discovery, clerk/eCourts, NC Bar, law enforcement, financial institutions, employer, third party, unknown).

Two Misconduct values deliberately **not** tag-ified: `Fact` and `Email` are event kinds, not issues.

**Observations from reading the sheets** (flagged only — cataloging code never modifies event sheets):
- Misconduct.`Status Period` contains both `Suspended (wind-down)` and `Suspended(wind-down)` — a spacing inconsistency that will bite exact-match queries. Also `Post Suspension` (1 row) alongside `Conditional Stay` (28) — possibly the same window under two names (L5/L12 territory).
- Master Violation Count row 1 is a full-width `NEEDS REVIEWED` banner, consistent with L7. Its Classification column mixes markers: 23 `(P) Proof`, 7 `(A) Allegation`, 2 `(I) Inference`, 2 hybrid strings.
- Two superseded ledgers sit beside the master in the originals tree: `Chronological_Event_Ledger.xlsx` and `Chronological_Event_Ledger_2.xlsx` — the latter a `_2` suffix, the L13 shape. They live in `01_Originals/`, which is immutable, so they stay; but the working-copy setup must point at `0. Chronological_Ledger.xlsx` explicitly so no session loads a stale one.
- The master's filename is `0. Chronological_Ledger.xlsx` (zero-dot-space), not the `0__Chronological_Ledger.xlsx` (double underscore) that CLAUDE.md and both specs cite. Fix one side: either name the working copy to match the docs, or correct the docs. Cascade rule applies.

---

## 3. ⚠ Spec contradiction — one `medium` value

`CATALOGING_REVISION_SPEC.md` §10 states the four documents are *"jointly binding. A change to one that contradicts another is itself a bug."* There is one such contradiction:

| Source | Value |
|---|---|
| `SCANNER_OPERATING_RULES.md:47` (§3) | `pdf_text, pdf_scanned, image, video, audio, `**`text_export`**`, native_export` |
| `CATALOGING_REVISION_SPEC.md:61` (§3 Phase 2) | `pdf_text, pdf_scanned, `**`text_doc`**` (.txt, .docx, .md, .rtf), image, video, audio, native_export` |

`text_doc` vs `text_export` for the same slot. This matters because `medium` is a controlled vocabulary validated on every write (§2.7) and drives Phase 2 routing — a mismatch means one spec's routing code rejects the other spec's value.

**Recommendation: `text_doc`.** REVISION_SPEC is the master architectural contract (§Purpose), it enumerates the extensions, and `native_export` already covers the "exported from an app" sense that `text_export` would otherwise duplicate. The CSV uses `text_doc` and carries `text_export` as a `deprecated` row so the alternative is not silently lost.

> **DECIDED (owner, 2026-10-04, adopting the advisor's recommendation):** `text_doc`. `SCANNER_OPERATING_RULES.md` §3 now reads `text_doc`; `text_export` stays a deprecated row in the CSV.

**This is a spec edit and therefore yours to make.** Whichever you choose, per L14's cascade rule the correction has to land in both documents in the same session.

---

## 4. What is in the CSV

| `field_name` | Values | Provenance | Source |
|---|---:|---|---|
| `doc_type` | 37 | SPEC | SCANNER §7 |
| `document_family` | 12 | SPEC | RULES_DESIGN §3.1 |
| `anchor_class` | 19 | SPEC | RULES_DESIGN §4.7 |
| `event_date_basis` | 16 (14 + `scheduled_for`, `proceeding_date`, R5) | SPEC | REVISION_SPEC §5.3 |
| `source_context` | 9 | SPEC | SCANNER §10 |
| `privilege_class` | 7 | SPEC | REVISION_SPEC §3 Phase 5 |
| `medium` | 7 + 1 deprecated | SPEC | REVISION_SPEC §3 Phase 2 (see §3 above) |
| `match_mode` | 3 | SPEC | RULES_DESIGN §5.6 |
| `party` | 6 | **PROPOSED** | see §5 |
| `custodian` | 10 | **PROPOSED** | ledger event sheets, see §2 |
| `issue_tag` | 15 | **PROPOSED** | ledger event sheets, see §2 |
| | **142 rows** | | |

`added_date` is `2026-08-15` throughout; `deprecated` is `FALSE` except the one `medium` row.

---

## 5. `party` — proposed, needs your decision

No binding document enumerates `party`. RULES_DESIGN uses `Defendant` and `Plaintiff` in examples (§5.2, §4.3) and §4.8 notes *"a rule populates it with `Defendant` for one party, `Plaintiff` for another."* The `bank_statement` registry entry (§4.3) additionally implies `Joint`: *"If joint, use 'Joint' and capture both names in holder_names."*

Proposed: `Plaintiff`, `Defendant`, `Joint`, `Third_Party`, `Court`, `Unknown`.

> **DECIDED 2026-10-04: lower_snake_case** — `plaintiff`, `defendant`, `joint`, `third_party`, `court`, `unknown`. RULES_DESIGN examples updated; `party_ref` values are compared case-insensitively and stored lowercase.

Two things to settle:

1. **Capitalization.** Every other controlled vocabulary in these specs is lower_snake_case (`bank_statement`, `financial_pii`, `literal_word_boundary`), but the worked rule example binds `holder: Defendant` — capitalized. The CSV follows the worked example so the spec's own rules validate against it, but the inconsistency is real and worth fixing in one direction now rather than after rules exist.

2. **Direction (migration plan Q3).** **DECIDED (owner, 2026-10-04, adopting the advisor's recommendation):** a per-type registry `direction` enum field, not a new `Vocabulary` dimension. No spec edit required; it is authored per type under issue #5.

   Original note: The legacy scheme encodes direction in `doc_type` (`email_inbound`/`email_outbound`, `discovery_served`/`discovery_received`); the new `doc_type` set does not. That dimension has to land somewhere: a per-type registry field (e.g. `direction` on `correspondence_email`), or its own `Vocabulary` dimension. **I have not added a `direction` dimension** — inventing a vocabulary dimension is a spec-level decision, not mine. It is listed in artifact 4's open questions.

---

## 6. Notes on specific SPEC values

- **`doc_type` = 37 values, not 38.** SCANNER §7 lists 11 filed court records, 4 drafts/work product, 5 financial, 5 communications, 3 bar/agency, 7 media, 1 compilation, 1 sentinel. Counted twice from the source text.
- **`unknown_pending_review`** appears in `doc_type` as the §7 sentinel. Note the casing split in the specs: the value is written `unknown_pending_review` in RULES_DESIGN §4.10's registry entry, but `UNKNOWN_PENDING_REVIEW` in prose (REVISION_SPEC §2.8, RULES_DESIGN §1.6). The CSV uses the lowercase form, matching the registry entry, since that is the form code will compare against. Worth confirming.
- **`document_family` covers all 37 doc_types.** I checked every doc_type in §7 against the family groupings in §3.1: all are assigned. `court_docket_or_roa`, `pleading_complaint`, `pleading_answer`, and `judgment` fall under `court_record`; `receipt_invoice` and `financial_affidavit` under `financial`.
- **`event_date_basis` includes `unknown`**, required by the `unknown_pending_review` registry entry (§4.10: `basis: unknown`).
- **`anchor_class` values are not mutually exclusive** (§4.7): one term may satisfy several classes if the rule declares them.
- **Deprecation semantics** (§5.4): deprecated values stay readable for existing rows and are rejected on new writes. Renaming triggers a guided bulk update with `Decision_Log` entries — never an in-place edit.

---

## 7. Before you lock this

Locking means Phase 0 starts rejecting anything not on the list, so:

1. Resolve the `medium` contradiction (§3) — spec edit, both files.
2. Decide `party` values and capitalization (§5).
3. Decide where direction lives (§5.2 / artifact 2 Q3).
4. Review the ledger-derived `issue_tag` clustering and `custodian` set (§2). **DECIDED 2026-10-04: accepted as drafted.** Any later change is an explicit, logged vocabulary edit (REVISION_SPEC §5.4).
5. Confirm `unknown_pending_review` casing (§6).
6. Decide whether `.msg` (Outlook) joins `native_export`'s extension list — the organized corpus holds 98 `.msg` files, and REVISION_SPEC §3 Phase 2 enumerates `.csv, .vcf, .ics, chat .txt, .eml` only. Spec edit.

All six are answerable now; nothing is blocked.

**Adding a value later is cheap** (one `Vocabulary` row, dated, logged). **Renaming one after rows exist is not** — it requires the §5.4 guided bulk update. So under-specify rather than over-specify: leave a value out if you are unsure, and add it when a real document demands it.
