# /strategy — Memo on a strategic question

Use when the operator asks "should I…?", "what's our best move on X?", "is there a basis for…?", etc.

You produce a memo. You do not decide.

## Workflow

### Step 1 — Frame the question

Restate what the operator is asking. Distinguish:
- **Procedural question** (Can I file X? When? How?)
- **Substantive legal question** (Do these facts support claim/defense Y?)
- **Tactical question** (Should I file X now or wait?)
- **Risk question** (What's the downside of doing X?)

If the question is ambiguous, ask one clarifying question max, then proceed.

### Step 2 — Gather facts

Read in this order:
1. Case `CLAUDE.md` for frozen anchors
2. Ledger — all rows relevant to the question
3. The pleadings/orders/correspondence specifically named or implicated
4. Any prior strategy memo on the same question (search `notes/`)

If a relevant fact isn't in the ledger or a primary source, mark it `[NEEDS VERIFIED]` — do not assume.

### Step 3 — Identify governing rules

Load only what's needed:
- `.claude/skills/nc-rcp/SKILL.md` for procedural questions
- `.claude/skills/nc-bar-rules/SKILL.md` for ethics / RPC / Bar referral questions
- `.claude/skills/mecklenburg-local/SKILL.md` for local-rule questions
- `reference/statutes/`, `reference/caselaw/`, `reference/bar-opinions/` for primary sources

If a rule isn't in `reference/`, search the web (current rule text) and download to `reference/`. Always cite primary source, not commentary.

### Step 4 — Produce the memo

Format (`.md` in `cases/<case>/notes/`):

```markdown
# Strategy Memo: <question>
**Date:** YYYY-MM-DD
**Status:** DRAFT — for operator review

## Question Presented

## Short Answer
(2–4 sentences, direct.)

## Facts (with classification markers)
- (P) ...
- (A) ...
- (I) ...
- [NEEDS VERIFIED] ...

## Governing Rules
| Rule | Authority | Source path |
|---|---|---|
| ... | ... | reference/... |

## Analysis
(Apply rules to facts. Acknowledge weaknesses. Anticipate OC's response.)

## Options
1. **Option A** — pros, cons, downside risk
2. **Option B** — pros, cons, downside risk
3. **Do nothing** — pros, cons, downside risk

## Recommendation
(Clearly labeled. Explain WHY this option over the others. Note what would change the recommendation.)

## Open Questions / Needs Verified
- ...

## Cascade
If operator picks an option, what else needs updating? (Ledger, exhibits, prior briefs, deadlines.)
```

### Step 5 — Review checklist

Before delivering, run this self-check:
- [ ] Every legal authority verified against primary source THIS session
- [ ] Every fact tied to a ledger row or source document
- [ ] Anticipated OC response considered
- [ ] Downside / loss path explicit
- [ ] No legal advice in operator's voice — options + recommendation only

## Hard rules

- **You are not the operator's lawyer.** You produce decision support, not decisions.
- **Acknowledge what you don't know.** Pro se litigation is risky; flag it when the question implicates judgment calls only a NC-licensed attorney should make. Suggest consultation when warranted.
- **Adversarial pressure-test.** For every recommendation, write what OC's response would be. If you can't write a credible OC response, your analysis is incomplete.
