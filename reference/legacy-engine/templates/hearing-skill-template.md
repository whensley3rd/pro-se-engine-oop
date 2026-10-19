# {{HEARING NAME}} — Master Skill

**Case:** {{CASE_NO}} — {{CAPTION}}
**Hearing date:** {{DATE}} at {{TIME}}, Courtroom {{ROOM}}
**Judge:** {{JUDGE}}
**Skill version:** v0.1 ({{DATE}})

> Copy this file to `cases/{{CASE_NO}}/skills/{{hearing-shortname}}/SKILL.md` and fill in. This skill **augments** the case CLAUDE.md for the duration of the hearing prep window. When the hearing is over, archive it to `skills/_archive/`.

---

## SCOPE

Motions / matters being heard:
1. {{Motion 1, filed {{date}}, by {{movant}}}}
2. {{Motion 2}}

Estimated time: {{e.g., 90 minutes}}.

---

## PHASE STRUCTURE

### Phase 1 — {{Topic, e.g., "Motion to Strike"}}
- **Movant:** {{us / them}}
- **Standard:** {{rule cite, paraphrased}}
- **Our position (if movant):** {{1-sentence theory}}
- **Our position (if respondent):** {{1-sentence theory}}
- **Key exhibits:** {{letters}}
- **Key authorities:** {{2-3 cites with pin}}
- **Anticipated OC argument:** {{1-2 sentences}}
- **Our response:** {{1-2 sentences}}
- **Time budget:** {{minutes}}

### Phase 2 — {{Topic}}
{{...same shape...}}

### Phase 3 — {{Topic}}
{{...same shape...}}

---

## FACT CLASSIFICATION (mandatory in every factual claim)

Every factual statement made in oral argument or bench summary must carry one of these markers:

- **(P)** = pleading-of-record — appears in a filed pleading by a party of record
- **(A)** = admission-by-OC — opposing counsel admitted, in writing or sworn testimony
- **(I)** = independent-evidence — established by a document, public record, or sworn statement not from a party

If a fact has no marker, it cannot be argued. Period.

---

## EXHIBITS — FROZEN SCHEME

> Pull from case CLAUDE.md "Frozen Anchors → Exhibit Scheme." Do not redraft here. Reference only.

| Letter | Description | Used in phase | Filed status |
|---|---|---|---|
| {{A}} | {{...}} | {{1}} | {{Filed [date] / Notice of Supplemental [date]}} |

---

## ORAL ARGUMENT — SCRIPT DISCIPLINE

- **No ad libs.** Every paragraph spoken at the podium has a draft in `cases/{{CASE_NO}}/drafts/`.
- **Bench summary** delivered to chambers {{N}} business days before hearing per local rule.
- **Proposed orders** filed with each motion (full + alternative).
- **Q&A prep:** for every weak point in our position, pre-write the response. See `cases/{{CASE_NO}}/notes/qa-prep_{{hearing}}.md`.

---

## TIMING

| Time | Action |
|---|---|
| {{T-7 days}} | Bench summary draft locked, sent for proofread |
| {{T-3 days}} | Notice of supplemental exhibits filed (if any) |
| {{T-1 day}} | Final exhibit binder assembled; copies for court, OC, and us |
| {{T-0, AM}} | Arrive {{30}} min early; check in with TCC |
| {{T-0, hearing}} | Phases run in scripted order |

---

## DO NOT

- Do not introduce a fact at hearing not in the ledger and exhibit index.
- Do not cite an authority not verified this session.
- Do not respond to an OC characterization without anchoring to a (P)/(A)/(I) source.
- Do not exceed phase time budgets without judge prompt.
