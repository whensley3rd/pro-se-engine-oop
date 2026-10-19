# First-Session Bootstrap

Paste this into Claude Code on your very first session in this repo. It primes Claude on the structure and surfaces anything you should fix before drafting starts.

---

## If you have NOT yet added a case

1. Copy the template:
   ```bash
   cp -r cases/_TEMPLATE cases/<YOUR_CASE_NO>
   ```
2. In Claude Code, run:
   ```
   /case-init
   ```
   It will walk you through filling in `CLAUDE.md`, `LESSONS_LEARNED.md`, `ledger.xlsx`, and `exhibit-index.docx` from the templates.

---

## Bootstrap prompt (after at least one case exists)

> Read `CLAUDE.md` and `LESSONS_LEARNED.md` at the repo root. Then list every case under `cases/` (excluding `_TEMPLATE`). Ask me which case is active. Once I tell you, read that case's `CLAUDE.md`, the column structure of its `ledger.xlsx`, and any case-specific `LESSONS_LEARNED.md`. Then list every `.claude/skills/*/SKILL.md` and confirm each loads cleanly (frontmatter present, no parse errors). Finally:
>
> 1. Run `/audit quick` on the active case.
> 2. List any **BLOCK** or **WARN** findings.
> 3. Confirm the file-naming convention is being applied to existing files in the active case folder. Flag any that don't conform.
> 4. Tell me what's in the ledger (row count, latest entry date, NEEDS VERIFIED count).
> 5. Surface the next 3 deadlines, if any are tracked.
>
> Do NOT draft anything yet. This is orientation only.

---

## After the audit

Based on what comes back, you'll usually do one of three things:

1. **Fix audit findings** — most often language drift or NEEDS VERIFIED items.
2. **Run `/intake` on uncategorized documents** — anything in the case folders not yet in the ledger.
3. **Run `/case-status`** for a one-screen view, then proceed to whatever motion / hearing / discovery matter is next.

Re-run this bootstrap whenever you add a new case or import a batch of records.
