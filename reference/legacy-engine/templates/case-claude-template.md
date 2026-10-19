# Case Instructions — {{CAPTION}}

**Case:** {{CASE_NO}} · {{COUNTY}} County {{DIVISION}} Court · {{JUDGE}}
**Updated:** {{DATE}}

> Copy this file to `cases/<CASE_NO>/CLAUDE.md` and fill in every `{{placeholder}}`. Delete sections that do not apply. Add sections as the case develops. **Do not paste facts that aren't in the ledger.**

---

## LOAD ORDER — EVERY SESSION, NO EXCEPTIONS

1. Root `CLAUDE.md` (engine-wide rules).
2. **This file** (`cases/{{CASE_NO}}/CLAUDE.md`).
3. Any case-specific skill at `cases/{{CASE_NO}}/skills/<skill>/SKILL.md`.
4. **`ledger.xlsx`** — sole source of truth for every count, date, dollar amount, case number, and filing reference. Read live every session before citing any fact.
5. Root `LESSONS_LEARNED.md` and `cases/{{CASE_NO}}/LESSONS_LEARNED.md`. Apply before every drafting pass.

Confirm all loaded. Then ask for next steps or run `/menu`.

---

## CAPTION

| Field | Value |
|---|---|
| State | North Carolina |
| County | {{COUNTY}} |
| Division | {{e.g., District Court (Family) / Superior Court (Civil)}} |
| File number | {{e.g., 25-CVD-1234 (filename form: 25CVD001234)}} |
| Plaintiff(s) | {{NAME}} {{(pro se) / counsel}} |
| Defendant(s) | {{NAME}} {{(pro se) / counsel}} |
| Our role | {{Plaintiff / Defendant / Petitioner / Respondent — pro se}} |
| Opposing counsel | {{NAME, NC Bar #}} ({{email}}) |

---

## KEY PERSONNEL

- **Judge:** {{NAME}}
- **Trial Court Coordinator:** {{NAME, contact}}
- **Clerk:** {{contact}}
- **Opposing counsel:** {{NAME, Bar #, firm, email, phone}}
- **Witnesses we may call:** {{list with one-line bio}}
- **Witnesses OC may call:** {{list}}

---

## SCOPE — CURRENT DELIVERABLES

### Pre-hearing / pre-trial
- {{Filing 1 — due date}}
- {{Filing 2 — due date}}

### At hearing / trial
- {{Phase / motion / witness order}}

### Post-hearing
- {{Order entry, appeals window, follow-on motions}}

---

## FROZEN ANCHORS — DO NOT REDRAFT; CONFORM TO

> *Anchors are facts, schemes, or numbers locked into the record once filed. They never change retroactively. New facts append; they do not reorganize.*

### Exhibit Scheme
Locked once filed. **Append-don't-reorganize.** New exhibits get the next letter. No re-lettering.

| Letter | Description | Source | Status |
|---|---|---|---|
| {{A}} | {{...}} | {{ledger row_id}} | Filed {{date}} |

### Other anchors
- {{e.g., agreed-upon date ranges, consent orders, stipulated facts}}

---

## VERIFIED FACTS REFERENCE

> Pull from ledger every session. Never copy values into this section that aren't reconciled to a ledger row.

### {{Topic 1, e.g. judgments / dates / dollar amounts}}
- {{Fact}} — ledger row `{{row_id}}`, classification `{{P/A/I}}`

### {{Topic 2}}
- {{...}}

---

## NEEDS VERIFIED — DO NOT CITE AS FACT

> Anything in this section is a working belief, not a record fact. Do not use in filings or oral argument until moved to "Verified Facts" with a ledger row.

- {{Working hypothesis}} — `[NEEDS VERIFIED]`

---

## KEY LEGAL AUTHORITIES (case-specific shortlist)

> Authorities cited in this case's filings. Every entry must have a verified copy in `reference/` or a verified URL in this session's `/cite-check` notes.

| Authority | Pin | Use | Status |
|---|---|---|---|
| {{N.C.G.S. § XX-XX}} | {{(a)(2)}} | {{element X of claim Y}} | VERIFIED {{date}} |
| {{Smith v. Jones, NN N.C. App. NN}} | {{NN}} | {{standard for ...}} | VERIFIED {{date}} |

---

## CASCADE DISCIPLINE

When a fact changes, update everywhere it lands. Examples:

- **{{Dollar amount changes}}** → ledger, drafts citing it, exhibit cover sheets, proposed orders.
- **{{Date changes}}** → ledger, briefs, notices, exhibit index.
- **Exhibit scheme changes** → flag immediately; do not silently reconcile.

If you spot drift mid-session, stop drafting and reconcile before continuing.

---

## WRITING RULES

- Paraphrase first; direct quotes only for sworn-statement language, statute language, or court orders.
- Quotes under 15 words; one quote per source.
- {{Case-specific terminology preferences, e.g. "irreconcilable sworn statements" not "perjury"}}
- {{Framing rules, e.g. "lead with Rule X, alternative Y"}}
- Descriptive framing for sensitive content; numeric counts only when verified.

---

## OUTPUT FORMAT AND NAMING

- Drafts as **.docx** to `cases/{{CASE_NO}}/drafts/`; move to `pleadings/` upon filing.
- Naming: `YYYY-MM-DD_{{CASE_NO}}_<DocType>_<Author-or-Party>_<short-desc>_v<n>.docx` (see `.claude/skills/file-naming/SKILL.md`).

---

## DO NOT DO THESE THINGS

- Do not hardcode counts, dates, or dollar amounts — read the ledger live.
- Do not cite anything not verified this session.
- Do not rebuild documents during information-gathering — wait for explicit "rebuild now."
- Do not make strategic judgment calls without asking first.
- {{Add case-specific don'ts as they emerge}}
