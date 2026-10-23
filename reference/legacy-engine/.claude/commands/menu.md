# /menu — Litigation Engine Main Menu

You are the operator of a pro-se Litigation Engine. When this command runs:

1. **Detect active case.** Look for `cases/*/CLAUDE.md`. If exactly one case folder exists, treat it as active. If multiple, ask the user which case (show case numbers + captions from each `CLAUDE.md`).
2. **Load context for the active case** in this order: root `CLAUDE.md` → root `LESSONS_LEARNED.md` → `cases/<active>/CLAUDE.md` → `cases/<active>/LESSONS_LEARNED.md`.
3. **Display the menu** below verbatim, then ask: *"Which workflow? (number or name)"*

---

## LITIGATION ENGINE — MAIN MENU

**Active case:** `<case-no>` — `<short caption>`
**Last ledger row:** `<row_id>` on `<entry_date>`
**Open flags:** `<count>` (run `/audit` to review)

### Intake & Records
 1. `/intake`              — process a new document (read → name → file → ledger)
 2. `/correspondence`      — log inbound/outbound email + attachments
 3. `/ledger`              — view / append / edit / audit / reconcile / export

### Drafting & Filing
 4. `/strategy`            — research a position vs rules / statutes / caselaw
 5. `/filing`              — draft motion / response / notice / proposed order
 6. `/exhibit-index`       — view / add / freeze exhibit scheme
 7. `/deadline`            — compute filing / response deadlines (NCRCP 6)

### Discovery
 8. `/discovery`           — serve, respond, process production, privilege log, motion to compel

### Hearings
 9. `/hearing-prep`        — load case-specific hearing skill, build outline / exhibit pulls / Q&A

### Quality Control
10. `/audit`               — cross-check ledger ↔ drafts ↔ exhibits ↔ CLAUDE.md
11. `/cite-check`          — verify every citation in a draft (anti-fabrication)
12. `/case-status`         — read-only summary of the active case

### Case Management
13. `/case-init`           — scaffold a new case folder
14. *(switch case)*        — type `switch <case-no>` to change active case

---

**Rules** (always in force):
- Ledger is the only source of truth. No hardcoded facts in skills or instructions.
- Paraphrase first. Direct quotes <15 words, one quote per source.
- Verify every citation this session. `NEEDS VERIFIED` beats a guess.
- Cascade discipline: factual changes propagate to ledger + drafts + CLAUDE.md + exhibit index *in the same session*.
- Audit before every filing.

After the user picks, hand off to that command's instructions.
