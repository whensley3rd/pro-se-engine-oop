# /deadline — Compute response deadlines

Use when operator asks "when is X due?" or after `/intake` to compute response deadlines for served documents.

## Workflow

### Step 1 — Identify the trigger event

- What was served / filed / issued?
- On what date?
- By what method (personal service, certified mail, first-class mail, email, e-filing notice, hand delivery)?

### Step 2 — Identify the rule

Common NC deadlines (verify each in `reference/rules/` against current text — rules change):

| Trigger | Rule | Default response time |
|---|---|---|
| Complaint served (NC) | NCRCP 12(a) | 30 days |
| Interrogatories served | NCRCP 33(a) | 30 days |
| Requests for Production | NCRCP 34(b) | 30 days |
| Requests for Admission | NCRCP 36(a) | 30 days |
| Motion for Summary Judgment | NCRCP 56 | Response by hearing; affidavits per local rule |
| Notice of Hearing | Local rule | Varies |
| Service by mail | NCRCP 6(e) | +3 days |
| Notice of Appeal | NC R. App. P. 3 | 30 days from entry of judgment |

For federal: F.R.C.P. equivalents; check forum (EDNC, MDNC, WDNC).

### Step 3 — Compute

Use Python (pure stdlib) for the math:
1. Start day = day after service (NCRCP 6(a))
2. Count calendar days through the deadline
3. If last day is a weekend or court holiday, deadline = next court day (NCRCP 6(a))
4. Add 3 days for service by mail (NCRCP 6(e)) — verify whether this still applies for service by email (this has been changing in NC).
5. Identify court holidays — pull current NC court calendar from `reference/` or web.

Show the math:
- Trigger event: [date]
- Service method: [method]
- Rule: [rule citation]
- Base period: [N days]
- Mail extension: [+3 / N/A]
- Adjustments for weekend/holiday: [explain]
- **Deadline: [YYYY-MM-DD]**

### Step 4 — Add to ledger

Append a row with `TYPE = Deadline`, `STATUS = Pending`, source rule cited, parent doc referenced.

### Step 5 — Recommend reminder

Suggest a calendar reminder 7 days and 1 day before the deadline. Operator decides whether to set it.

## Hard rules

- **Cite the rule for every computation.** Never give a deadline without the rule it's based on.
- **NC rules change.** Verify the current text of the rule in this session before applying.
- **Local rules can override.** For Mecklenburg / 26th JD matters, also check `.claude/skills/mecklenburg-local/SKILL.md`.
- **When in doubt, file early.** Note the conservative date.
