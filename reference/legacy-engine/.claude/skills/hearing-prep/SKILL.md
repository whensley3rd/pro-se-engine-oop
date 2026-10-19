---
name: hearing-prep
description: |
  Engine-level hearing-prep router. Loads the case-specific hearing skill if
  one exists at cases/<case>/skills/<hearing>/SKILL.md, otherwise scaffolds
  one from templates/hearing-skill-template.md.
---

# Hearing Prep Skill (engine-level router)

This skill is generic. The actual hearing prep happens in a **case-specific** master skill at:

```
cases/<CASE_NO>/skills/<hearing-shortname>/SKILL.md
```

## When `/hearing-prep` runs

1. **Detect active case.**
2. **Look for a hearing skill** under `cases/<active>/skills/`.
   - If exactly one exists and a hearing is upcoming, load it.
   - If multiple, ask which hearing.
   - If none, offer to scaffold one from `templates/hearing-skill-template.md`.
3. **Confirm load** of the case-specific skill, the case CLAUDE.md, and the ledger.
4. Hand off to the case-specific phase structure.

## Universal hearing-prep checklist (applies to every NC hearing)

### Two weeks out
- [ ] Confirm hearing date, time, courtroom, judge with TCC.
- [ ] Check local rules for bench-summary deadlines and proposed-order requirements.
- [ ] Lock the exhibit scheme. No new letters after this point without filing a Notice of Supplemental Exhibits.

### One week out
- [ ] Bench summary draft locked.
- [ ] Proposed orders drafted (full + alternative if applicable).
- [ ] Q&A prep document complete: every weak point in our position has a pre-written response.
- [ ] `/cite-check` clean on every authority cited in any document going to the Court.
- [ ] `/audit` shows zero HIGH and zero MEDIUM findings.

### One day out
- [ ] Final exhibit binder assembled: court copy + OC copy + our copy.
- [ ] Outline reviewed; no ad libs at podium.
- [ ] Tech check if virtual (WebEx, Zoom, etc. per local rule).
- [ ] Verify check-in procedure with TCC.

### Day of
- [ ] Arrive 30 min early.
- [ ] Phases run in scripted order from case-specific skill.
- [ ] Order of witnesses (if any) per scripted order.
- [ ] Bench summary delivered to chambers per local rule.

## Universal oral-argument discipline

- **(P)/(A)/(I) markers** on every factual claim (pleading-of-record / admission-by-OC / independent-evidence).
- **Paraphrase first.** Direct quotes <15 words, one quote per source.
- **Anchor framing.** "Frozen anchors" from case CLAUDE.md govern; never re-litigate them at podium.
- **No strategic ad-libs.** If a question is outside the script, ask the Court for a moment to consult notes.
- **Time discipline.** Each phase has a budget; do not exceed without judge prompt.

## Scaffolding a new hearing skill

```
cp templates/hearing-skill-template.md cases/<CASE_NO>/skills/<hearing>/SKILL.md
```

Then fill in the phase structure, exhibits, authorities, and timing from the case ledger and pleadings.
