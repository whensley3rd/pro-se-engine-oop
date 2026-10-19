# /hearing-prep — Build hearing materials

Loads the hearing-prep skill and runs the workflow for phase scripts, bench summary, and proposed orders.

## On invocation, ask:

1. Hearing date
2. Hearing type (motion hearing, evidentiary hearing, contempt, etc.)
3. Phases / motions on the calendar (and the order)
4. Time allotted total (and per phase if known)

## Workflow

### Step 1 — Load the hearing-prep skill

Read `.claude/skills/hearing-prep/SKILL.md`. This is the master skill governing language rules, classification markers, exhibit scheme, phase structure, and timing.

### Step 2 — Verify anchors

Read case `CLAUDE.md`. Confirm:
- Frozen exhibit scheme (or status if not yet frozen)
- Suspension dates / dollar amounts / interrogatory numbers — all current
- Language discipline rules

### Step 3 — Read the ledger

Load all rows tagged or relevant to each motion on the calendar. Build a fact pool.

### Step 4 — Per-phase deliverables

For each phase, produce:
1. **Phase script** (.docx) — opening, beats, exhibit calls, expected pushback responses, close
2. **Exhibit cue card** — letter | one-line content | "what this proves"
3. **Anticipated objections** — for each, a one-sentence response

### Step 5 — Bench Summary

A standalone document for the judge (and clerk). Different from the script:
- One-page summary of relief sought
- Key authorities (cite-checked)
- Pin-cites to the record (paragraph and exhibit references)
- Math walked out clearly (judges appreciate arithmetic that doesn't require redoing)

### Step 6 — Proposed orders

One per relief variant. Common pattern: "Full relief," "Narrow relief," "Referral-only." Each is a complete signable order.

### Step 7 — Day-of materials

Generate as a final step:
- Podium folder index
- Time budget per phase
- Three "if asked" cards: most likely judge questions, with one-sentence answers
- Walk-back lines: if a phase runs long, what to cut without losing the core ask

## Hard rules

- **The skill governs everything.** Phase exhibit ceilings, language discipline, classification markers — all in the skill, not in this command.
- **Read the ledger live.** Numbers change. Counts are wrong by next week if hardcoded.
- **Pair every exhibit letter with content** at the podium (LESSONS_LEARNED L10).
- **Dual-record exhibits** get explicit dual-record language (LESSONS_LEARNED L11).
- **Adversarial mode** — for every phase, draft the strongest version of OC's response. If your phase doesn't survive that, rebuild before the operator walks in.
