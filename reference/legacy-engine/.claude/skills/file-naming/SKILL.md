---
name: file-naming
description: >
  Canonical file-naming convention for case documents. Use whenever a file
  is being added, renamed, or referenced in the ledger. A predictable scheme
  is what lets glob patterns and audits work — the convention is binding,
  not aesthetic.
---

# File Naming Skill

## CORE PATTERN

```
<CASENO>_<YYYY-MM-DD>_<TYPE>_<DESCRIPTOR>_<PARTY>_v<N>.<ext>
```

Hyphens inside fields, underscores between fields. Lowercase except `CASENO`, `TYPE`, and `PARTY`.

## FIELD DEFINITIONS

| Field | Format | Notes |
|---|---|---|
| `CASENO` | uppercase, no spaces or dashes | match court's official format (e.g., `25CVD001234`, `25CV012345`, `25CR000789`) |
| `YYYY-MM-DD` | ISO date | Document date (signed/filed/sent). Use `-rcvd` suffix if undated |
| `TYPE` | TitleCase | See type table below |
| `DESCRIPTOR` | kebab-case, ≤6 words | `motion-to-strike`, `verified-interrogs-q30-q31` |
| `PARTY` | TitleCase, single token | `Plaintiff`, `Defendant`, `Court`, `OC`, `Clerk`, `ThirdParty-<name>` |
| `vN` | `v0` for filed/final | Working drafts: most recent is `v1`, then `v2` (reverse chron) |
| `ext` | lowercase | `pdf`, `docx`, `xlsx`, `vtt`, `eml`, `png` |

## CANONICAL TYPE VALUES

| TYPE | For |
|---|---|
| `Motion` | Motion of any kind |
| `Brief` | Brief or memorandum in support / opposition |
| `Notice` | Notice of hearing, supplemental exhibits, filing |
| `Order` | Court order, judgment, decree |
| `Affidavit` | Sworn affidavit, declaration, verification |
| `Discovery` | Interrogatories, RFPs, RFAs, depositions, responses |
| `Response` | Response to motion or discovery |
| `Reply` | Reply brief |
| `Correspondence` | Email, letter, fax, text |
| `Exhibit-<Letter>` | Document tagged with a specific exhibit letter |
| `Transcript` | Hearing or deposition transcript |
| `PublicRecord` | Clerk response, FOIA, docket pull |
| `Notes` | Internal work product, strategy memos |
| `Cert` | Certificate of service or certification |
| `Subpoena` | Subpoena |
| `Filing` | Generic filing if none above fits |

## EXAMPLES

| Source | New filename |
|---|---|
| OC's Rule 11 motion, served 7/29/2025 | `25CVD001234_2025-07-29_Motion_rule-11_Defendant_v0.pdf` |
| Our motion to compel, filed 6/15/2025 | `25CVD001234_2025-06-15_Motion_motion-to-compel_Plaintiff_v0.pdf` |
| Email from OC re: settlement, 8/12/2025 | `25CVD001234_2025-08-12_Correspondence_settlement-overture_OC_v0.pdf` |
| Text screenshots admitted as Ex. C | `25CVD001234_2025-08-17_Exhibit-C_text-messages_Plaintiff_v0.pdf` |
| Hearing transcript | `25CVD001234_2025-09-10_Transcript_motion-hearing_Court_v0.vtt` |
| Clerk records response | `25CVD001234_2025-05-20_PublicRecord_clerk-records-response_Clerk_v0.pdf` |

## SUB-RULES

### Correspondence
- `DESCRIPTOR` captures the topic, not "email-from-white"
- Multiple emails on same date: append `-1`, `-2`
- Attachments are filed separately via `/intake`; ledger row references parent

### Discovery
- Served: `..._Discovery_served-rfps-set-1_Plaintiff_v0.pdf`
- Responses: `..._Discovery_responses-rfps-set-1_Defendant_v0.pdf`
- Verified: include `verified-` in descriptor (changes evidentiary value)

### Orders
- Multiple versions: distinguish in descriptor — `original`, `amended-<reason>`, `revised-no-<element>`

### Exhibits
- Underlying doc keeps its normal name in its phase folder
- Copy/hardlink in `exhibits/` named with `Exhibit-<Letter>` TYPE

## EDGE CASES

- **Multiple case numbers** — lead with active case, reference others in descriptor
- **No date available** — use date received with `-rcvd` suffix; ledger notes "date received, document undated"
- **Multi-part documents** — suffix `-part-1`, `-part-2`; each gets own ledger row
- **Versioning** — `v0` is final/filed/served; drafts count up but most recent stays closest to v0

## ANTI-PATTERNS

- ❌ Spaces in filenames
- ❌ Special characters (`&`, `'`, `,`, `(`, `)`)
- ❌ Original messy filenames preserved (rename on intake; ledger preserves original name)
- ❌ Generic descriptors (`motion`, `email`, `doc1`)
- ❌ Year-only dates
- ❌ Inconsistent case-number variants

## HARD RULES

1. Originals are read-only; always work from a renamed copy
2. Every renamed file gets a ledger row showing both names
3. Never invent a date — use `-rcvd` if unknown
4. Never invent a party — `ThirdParty-<name>` or `Unknown` are fine
5. Never use a letter not in the current exhibit scheme — run `/exhibit-index propose` first
