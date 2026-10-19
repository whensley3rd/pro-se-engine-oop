# /case-init — Scaffold a New Case

Use this to create a new case folder under `cases/`.

## Inputs to gather
- **Case number** (e.g., `25CVD001234`) — used as folder name, no spaces or hyphens
- **Caption** (e.g., `Smith v. Jones`)
- **Court** (e.g., `Mecklenburg County District Court`)
- **Judge** (if known)
- **Our role** (Plaintiff / Defendant / Petitioner / Respondent — pro se)
- **Opposing counsel** (name + Bar #)
- **Key dates** (filed, answer due, scheduled hearings)

## Steps
1. Run `scripts/new-case.sh <case-no>` (creates folder skeleton + .gitkeep stubs).
2. Copy `templates/case-claude-template.md` → `cases/<case-no>/CLAUDE.md`.
3. Fill in the case header, parties, anchors, posture, and key authorities.
4. Create an empty `cases/<case-no>/ledger.xlsx` with the canonical schema (see `.claude/skills/chronological-ledger/SKILL.md`). Tabs: `Chronological`, `Parties`, `Authorities`, `Hearings`, `Filings`, `Discovery`, `Verifications`, `Ledger_Edit_Log`.
5. Create `cases/<case-no>/exhibit-index.docx` (empty; populate when first filing requires exhibits).
6. Create `cases/<case-no>/LESSONS_LEARNED.md` (start empty; append as failures occur).
7. Confirm directory tree to user. Set this case as active.

## Subfolders to create (with .gitkeep if empty)
```
cases/<case-no>/
├── CLAUDE.md
├── LESSONS_LEARNED.md
├── ledger.xlsx
├── exhibit-index.docx
├── pleadings/
├── orders/
├── drafts/
├── transcripts/
├── exhibits/
├── discovery/{served,received,productions}/
├── correspondence/{inbound/attachments,outbound}/
├── public-records/
├── notes/{audits,cite-checks}/
└── skills/                   # case-specific skill overrides
```

Do NOT pre-populate the ledger with guesses. First entries come from `/intake` of actual documents.
