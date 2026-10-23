# /filing — Draft a motion, notice, brief, or response

Use when operator says "draft X," "write the motion for Y," "respond to OC's Z."

## Workflow

### Step 1 — Identify the filing type

Confirm:
- Motion (and what kind — to compel, to strike, for sanctions, etc.)
- Brief (in support of, in opposition to)
- Notice (of hearing, of supplemental exhibits, of filing)
- Response / Reply
- Proposed Order
- Affidavit / Declaration
- Certificate of Service

### Step 2 — Load the template

Look in `templates/<category>/` for a matching skeleton. If none, propose creating one and ask operator for guidance on caption/format.

### Step 3 — Verify the procedural posture

Run `/deadline` to confirm the filing is timely. If late, surface the issue and propose options (motion for extension, leave to file, etc.) before drafting.

### Step 4 — Pull the facts

From ledger only. Build a fact list with classification markers (P/A/I) and `[NEEDS VERIFIED]` flags. If too many facts are unverified, stop and tell the operator the brief isn't ready.

### Step 5 — Pull the law

Use `/cite-check` for every authority. Do not draft with unverified cites.

### Step 6 — Draft

Output `DRAFT_<filename>.docx` in the appropriate case folder. Use the file-naming convention.

Section structure (typical motion):
1. Caption (mirror an existing filed motion in this case for format)
2. Introduction (1 paragraph — what's asked, why)
3. Statement of Facts (numbered ¶s, each tied to a ledger row + classification marker)
4. Standard / Rule (brief; cite governing authority)
5. Argument (organized by issue, not by exhibit)
6. Conclusion / Prayer for Relief (specific asks)
7. Certificate of Service
8. Signature block (pro se: name, address, phone, email; signed pro se)

### Step 7 — Self-audit before delivery

- [ ] Every factual claim has a P/A/I marker
- [ ] Every authority is verified
- [ ] Exhibit letters match the current scheme (or marked SUBJECT TO REORGANIZATION)
- [ ] Language discipline rules followed (per case `CLAUDE.md`)
- [ ] No quotes >15 words; one quote per source max
- [ ] Page length appropriate for forum's local rules
- [ ] Caption matches court records exactly
- [ ] Certificate of service includes all required parties

### Step 8 — Deliver

Show operator a summary:
- Filename
- Length (pages, words)
- Authorities cited (count)
- Exhibits referenced
- Open issues / NEEDS VERIFIED items remaining

Wait for operator's edits. Iterate.

## Hard rules

- **Do not file anything yourself.** You produce drafts. The operator files.
- **Do not finalize without operator's explicit "finalize" command.** Strip `DRAFT_` only after that.
- **Cascade** — when a draft is finalized, update the ledger (proposed filing entry → filed entry), update the exhibit index if applicable, update case `CLAUDE.md` if the filing changes a frozen anchor.
- **Adversarial check** — for every motion, explicitly draft 2–3 sentences of what OC's response will be. If you can't, the brief isn't ready.
