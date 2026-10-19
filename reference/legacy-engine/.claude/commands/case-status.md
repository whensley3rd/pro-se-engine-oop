# /case-status — One-screen case summary

Use at the start of a session, or whenever the operator wants to orient.

## Output

A single screen in this format:

```
═══════════════════════════════════════════════════════
CASE STATUS: <Case Name> · <Case No.>
Court: <Court> · Judge: <Judge> · Updated: <YYYY-MM-DD>
═══════════════════════════════════════════════════════

🗓️  UPCOMING DEADLINES (next 30 days)
  • <Date> — <What's due> [<rule cite>]
  • <Date> — <What's due>

📋 PENDING MOTIONS
  Operator's:
    • <Motion> — filed <date>, hearing <date or "not yet calendared">
  Defendant's:
    • <Motion> — filed <date>, status

📨 OPEN OC ACTION ITEMS
  • <description> — flagged from <date>

⚖️  RECENT RULINGS (last 90 days)
  • <Date> — <ruling>

🔍 OPEN NEEDS VERIFIED
  • <ledger row reference> — <issue>

📊 LEDGER STATS
  Total rows: <N>
  Rows added (last 7 days): <N>
  Last entry: <date>

⚠️  AUDIT FLAGS (from last /audit run)
  BLOCK: <count>
  WARN: <count>

═══════════════════════════════════════════════════════
```

## Workflow

1. Read case `CLAUDE.md` for caption + judge
2. Read ledger; filter for upcoming deadlines, pending motions, recent rulings, open NEEDS VERIFIED rows
3. Re-run `/audit quick` if last audit > 7 days old
4. Render the summary

## Hard rules

- **Read-only.** No writes from this command.
- **Honest about gaps.** If a section has no data, say "(none on file)" rather than skip.
- **Recommend next action** at the end if a deadline is < 7 days out.
