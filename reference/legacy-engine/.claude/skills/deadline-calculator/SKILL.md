---
name: deadline-calculator
description: >
  Compute response deadlines under NCRCP Rule 6 and analogous federal rules.
  Use whenever a deadline is being computed, a calendar entry is being made,
  or a document is being intaken that triggers a response window. Always
  verify current rule text — rules are amended.
---

# Deadline Calculator Skill

## RULE 6 — TIME COMPUTATION (NC)

### Rule 6(a): Counting days

1. **Day of the triggering event is excluded.**
2. Last day is **included** unless it falls on Saturday, Sunday, or legal holiday — then deadline rolls to next business day.
3. **Periods less than 7 days:** intermediate Saturdays/Sundays/holidays are **excluded** from the count.
4. **Periods of 7 days or more:** intermediate weekends/holidays are **included** in the count.
5. **Half holiday** (Clerk's office closes early): treated as a holiday for filing purposes.

### Rule 6(e): Service by mail — additional 3 days

If service is by mail, **add 3 days** after the period otherwise prescribed.

⚠️ Service by email under NCRCP 5(b)(2) and electronic-filing rules — **verify whether the 3-day mailing extension applies**. This has changed in NC. Pull the current rule.

### Rule 6(b): Extensions

The court may grant extensions for good cause shown. Extensions sought after expiration require a showing of excusable neglect.

## COMMON RESPONSE WINDOWS

| Trigger | Rule | Default |
|---|---|---|
| Complaint served (NC) | NCRCP 12(a)(1) | 30 days |
| Complaint served (federal) | F.R.C.P. 12(a) | 21 days (60 days if waiver) |
| Interrogatories | NCRCP 33(a) | 30 days |
| Requests for Production | NCRCP 34(b) | 30 days |
| Requests for Admission | NCRCP 36(a) | 30 days (deemed admitted if no response) |
| Motion for Summary Judgment | NCRCP 56 | Hearing >= 30 days from service of motion |
| Notice of Hearing | Local rule | Varies — check local rule |
| Motion for New Trial | NCRCP 59(b) | 10 days from entry of judgment |
| Rule 60(b) motion | NCRCP 60(b) | "Reasonable time"; 1 year for (1)(2)(3) |
| Notice of Appeal | NC R. App. P. 3(c) | 30 days from entry of judgment |

## COMPUTATION WORKFLOW

For every deadline:

1. **State the trigger** — date and what triggered (filing, service, signing).
2. **Cite the rule** — NCRCP / F.R.C.P. / local rule, with subsection.
3. **State the period** — number of days from rule.
4. **Apply Rule 6(a):**
   - Exclude day of trigger
   - Count forward
   - Adjust for weekend/holiday on last day
   - For periods <7 days, exclude intermediate weekends/holidays
5. **Apply Rule 6(e) if mail** — add 3 days. Adjust again if last day is weekend/holiday.
6. **Note holidays** — pull current NC court holiday calendar for the year in question.
7. **State the deadline.**

## OUTPUT FORMAT

Always show the math:

```
Trigger:        2026-04-15 (RFPs served by mail)
Rule:           NCRCP 34(b) — 30 days
Service method: First-class mail → +3 days under Rule 6(e)
Base period:    30 days
Day 1:          2026-04-16 (day after service)
Day 30:         2026-05-15 (Friday — no roll)
+3 mail:        2026-05-18 (Monday — Sat 5/16 + Sun 5/17 rolled forward)
DEADLINE:       2026-05-18
```

## NC LEGAL HOLIDAYS (verify each year)

Per N.C.G.S. § 103-4 — the typical list (subject to change):
- New Year's Day, Martin Luther King Jr. Day, Good Friday (sometimes), Memorial Day, Juneteenth, Independence Day, Labor Day, Veterans Day, Thanksgiving + day after, Christmas Eve, Christmas Day, day after Christmas

Mecklenburg Clerk may observe additional days. Pull the courthouse calendar.

## ELECTRONIC FILING / SERVICE NUANCES

- **eCourts (Mecklenburg):** verify hours of operation; filings after close roll to next business day.
- **Service by email under NCRCP 5(b)(2):** as of recent amendments, electronic service may not trigger the 3-day mail extension. **Verify current rule.**
- **Notice of Designation, e-courts pilot, etc.** — these create unique computation rules. Check the local order.

## HARD RULES

- **Show the math.** Never assert a deadline without the trigger, rule, and count.
- **Verify current rule text.** Cache to `reference/rules/` with date pulled.
- **Pull current court calendar.** Holidays move; courthouses close on local-only days.
- **When in doubt, file early.** Note the conservative date and the aggressive date; operator chooses.
- **Do not guess between mail and email service rules.** The 3-day extension is currently in flux for electronic service. Verify.
