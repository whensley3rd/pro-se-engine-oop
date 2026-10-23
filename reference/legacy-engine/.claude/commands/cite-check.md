# /cite-check — Verify legal citations

Run before any draft is finalized. Run on existing drafts that haven't been audited.

## Workflow

### Step 1 — Extract every citation

Scan the target document for:
- Case citations (party v. party, volume reporter page (court year))
- Statutes (N.C. Gen. Stat. §, U.S.C. §)
- Rules (NCRCP, F.R.C.P., NCRAP, F.R.E., NCRE)
- Administrative code (e.g., 27 N.C. Admin. Code 1B .0128)
- Bar opinions (e.g., 2019 NC Formal Ethics Opinion 3)
- Constitutional provisions

### Step 2 — Verify each one

For each citation:
1. Check `reference/` first for an authoritative copy.
2. If not present, web-search for the official source (court website, ncleg.gov, North Carolina State Bar).
3. Pull the actual text. Do NOT rely on commentary, law-firm summaries, or AI summaries.
4. Confirm:
   - Citation format is correct (Bluebook for caselaw, jurisdiction-appropriate for rules/statutes)
   - The case/rule/statute exists and is good law
   - The proposition cited actually appears in the source (or is fairly inferable)
   - Subsequent history (overruled, amended, superseded) — current as of today

### Step 3 — Output

A check report (`.md` in `cases/<case>/notes/`):

```markdown
# Cite Check: <document name>
**Date:** YYYY-MM-DD

| Citation | Verified | Source path | Notes |
|---|---|---|---|
| Shields v. Shields, 185 N.C. App. 403 (2007) | ✅ | reference/caselaw/... | Good law as of today |
| N.C.G.S. § 14-209 | ✅ | reference/statutes/... | Current text confirmed |
| 2019 NC FEO 3 | ⚠️ | (not in reference/) | Pull and store before filing |
| Made-up Case v. Imaginary, 999 N.C. 999 (2099) | ❌ | n/a | DOES NOT EXIST — flag for removal |
```

### Step 4 — Update reference library

For any verified citation not yet in `reference/`, save the source PDF or text. This makes future cite-checks faster.

## Hard rules

- **Hallucinated citations are unacceptable.** This is the single biggest failure mode of LLMs in legal drafting. If you cannot find a primary source, the cite is presumed invalid.
- **Pin-cites required for caselaw.** "Shields, 185 N.C. App. 403" is incomplete; "Shields, 185 N.C. App. at 408" is what you give the judge.
- **Subsequent history must be checked.** A case overruled in 2015 cannot support a 2026 filing.
- **Bar opinions and rules can be amended.** Always confirm "current as of [date]."
- **Never quote >15 words.** Even from statutes and rules. Paraphrase the substance; cite the source for the language.
