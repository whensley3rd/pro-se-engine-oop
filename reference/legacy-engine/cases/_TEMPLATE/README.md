# Case Folder Template

Copy this entire folder to start a new case:

```bash
cp -r cases/_TEMPLATE cases/<YOUR_CASE_NO>
```

Then in Claude Code, run `/case-init` and it will walk you through populating:
- `CLAUDE.md` (from `templates/case-claude-template.md`)
- `LESSONS_LEARNED.md` (from `templates/case-lessons-learned-template.md`)
- `ledger.xlsx` (canonical schema in `.claude/skills/chronological-ledger/SKILL.md`)
- `exhibit-index.docx` (start empty; populate when first filing requires exhibits)

## Folder purposes

| Folder | Holds |
|---|---|
| `pleadings/` | Filed motions, complaints, answers, briefs (yours and OC's) |
| `orders/` | Court orders entered |
| `drafts/` | Working drafts (pre-filing) |
| `transcripts/` | Hearing transcripts (.vtt, .txt, .pdf) |
| `exhibits/` | Exhibit binder masters; cover sheets |
| `public-records/` | Records received from public-records requests |
| `discovery/served/` | Discovery YOU served on OC |
| `discovery/received/` | Discovery OC served on you |
| `discovery/productions/` | Document productions (yours + theirs), with bates |
| `correspondence/inbound/` | Email + letters received (one ledger row per email; attachments separately logged in `attachments/`) |
| `correspondence/outbound/` | Email + letters sent |
| `notes/audits/` | `/audit` reports per filing |
| `notes/cite-checks/` | `/cite-check` reports per filing |
| `skills/` | Case-specific skills (e.g., a hearing master skill) |
| `rules/` | Human-authored classifier rule library, `<rule_id>.v<n>.yaml` (see `rules/README.md`) |
