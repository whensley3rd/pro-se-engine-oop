---
name: audit
description: >
  Cross-check facts and authorities across the ledger, case CLAUDE.md,
  exhibit index, and any drafts. Use whenever the user is preparing to
  file, ahead of a hearing, or has updated source documents and needs to
  cascade. The single most important guardrail against compounding error.
---

# Audit Skill

## ROOT CAUSE THIS SKILL ADDRESSES

From the project's documented failure modes:

1. Facts inherited by copy-paste, not re-verified against source documents.
2. Counts cited numerically when the underlying ledger fluctuates week-to-week.
3. Exhibit letters hardcoded in instructions, skills, and scripts — so a label change in one place doesn't cascade.
4. Aggregation files carrying forward errors from the sessions that generated them without re-auditing against primary sources.
5. The ledger and the scripts drifting apart.

This skill exists to surface those failure modes before they reach a filing or a podium.

## INPUTS

- **Scope:** entire case / specific filing / specific date range / pre-hearing comprehensive.
- **Target draft(s)** if auditing against specific drafts.
- **Reference scheme** — current Notice of Supplemental Exhibits / AOC-G-150 / exhibit index — if exhibits are at issue.

## STAGES

### 1. Load
- Case CLAUDE.md (frozen anchors)
- Ledger.xlsx — all relevant tabs
- Exhibit index (current scheme)
- LESSONS_LEARNED (root + case)
- Target drafts

### 2. Internal ledger checks
- Date sanity: any operative_date in the future or before the case opened?
- NEEDS VERIFIED: list every cell flagged.
- Source-document presence: every row asserting a filed/served/received document — does the file exist at the recorded path?
- Filename consistency: row's `filename` field matches actual file on disk?
- Cross-tab integrity: case numbers, party names consistent across tabs?
- Sworn-statement contradictions: list pairs of sworn assertions by the same party that may conflict.

### 3. Ledger ↔ exhibit-index
- Every exhibit in the index has a ledger row?
- Every ledger row marked as exhibit appears in the index with same letter and matching description?
- Letter scheme matches the most recent filed Notice of Supplemental Exhibits?
- Pre-existing-record dual-status documents (e.g., already admitted at a prior hearing) noted in both index and ledger?

### 4. Ledger ↔ case CLAUDE.md
- Every "frozen anchor" fact in CLAUDE.md (parties, judge, dates, scheme, key amounts) traces to a ledger row?
- Any number in CLAUDE.md that's hardcoded — flag it (numbers belong in the ledger, not in instructions).
- Any date in CLAUDE.md that conflicts with the underlying source document the ledger references?

### 5. Draft ↔ ledger
- Every numeric assertion in the draft has a supporting ledger row?
- Every date in the draft matches the source document via the ledger?
- Every dollar amount matches?
- Every case number matches?
- Every exhibit letter matches the current scheme?
- Every legal cite verified this session?

### 6. Draft ↔ writing rules (case CLAUDE.md)
- Forbidden words / phrasing present?
- Required language present?
- Classification markers (P)/(A)/(I) on every factual statement (if case requires)?
- Exhibit ceilings respected (per phase / per motion)?

### 7. Cross-draft consistency
- The same fact stated differently in two different drafts? Flag.
- The same exhibit referenced by different letters in two different drafts? Critical flag.
- The same date stated differently? Flag.

### 8. Cascade integrity
- Has any recent ledger update cascaded to all relevant drafts?
- Has any recent CLAUDE.md update cascaded to all relevant drafts?
- Any "ghost" reference — a document, witness, or claim referenced in a draft but no longer in the ledger?

## OUTPUT FORMAT

A findings report with three severity tiers:

### HIGH
Findings that, if uncorrected, would compromise a filing or hearing:
- Factual or citation errors.
- Exhibit-letter collisions.
- Hardcoded counts that drift from ledger.
- Missing source documents for asserted facts.
- Outdated / overruled case law cited as good.

### MEDIUM
Findings that should be corrected but are unlikely to be fatal:
- Language-rule deviations.
- Missing classification markers.
- Missing source paths in ledger rows.
- Page-limit risk.
- Service-method ambiguity.

### LOW
Findings that are stylistic or organizational:
- Naming-convention deviations.
- Cross-reference inefficiencies.
- Optional flags.

For each finding:
- **Location** — file + line/section.
- **Description** — what's wrong.
- **Recommended fix** — but do not silently fix.
- **Cascade** — if this finding requires changes elsewhere, list every cascade target.

## HARD RULES

- **Surface every finding for the user.** Do not silently fix anything.
- **The ledger wins ties.** If a draft and the ledger disagree, the draft is wrong by default — unless the user explicitly updates the ledger.
- **Audit before every filing.** Make this a non-negotiable step in the pre-file checklist.
- **Document the audit.** Save the findings report to `cases/<case>/notes/audits/YYYY-MM-DD_audit_<scope>.md` so prior audits are accessible.
