# /discovery — Discovery tracking and analysis

Workflow for served, received, and outstanding discovery.

## On invocation, ask:

1. Are we processing **served** discovery (we sent), **received** discovery (we got), or **analyzing** existing discovery already in the case?
2. Discovery type: Interrogatories (NCRCP 33), Requests for Production (NCRCP 34), Requests for Admission (NCRCP 36), Deposition (NCRCP 30), Subpoena (NCRCP 45)?

## Path A — Served (we sent it)

1. Run `/intake` for the served document.
2. Compute response deadline using `.claude/skills/deadline-calculator/SKILL.md`:
   - NCRCP 33/34/36 default: 30 days from service + 3 days mail under NCRCP 6(e)
   - Verify current local rule for service-by-email tolling
3. Add a calendar/deadline row to ledger with `TYPE = Deadline` and `STATUS = Pending`.
4. Output a tracker entry showing: served date, response due, what was requested.

## Path B — Received (OC sent us)

1. Run `/intake` for the received document.
2. Compute our response deadline (same rules).
3. Begin a draft response shell in `discovery/<type>/<descriptor>_DRAFT.docx`.
4. Flag any objectionable requests (overbreadth, undue burden, privilege, work product).

## Path C — Analyzing OC's responses

This is the high-value workflow. For OC's verified responses to our discovery:

1. Read the responses document; extract Q-by-Q.
2. For each answer, classify:
   - **Admission** — operator's facts confirmed
   - **Denial** — flagged for impeachment if contradicted by other evidence
   - **Evasion / non-answer** — candidate for motion to compel OR strategic non-compel use
   - **Sworn contradiction** — directly contradicted by another sworn statement, ledger entry, or exhibit. **Flag as high-priority.**
3. Build a contradiction matrix: each suspect answer × each contradicting source.
4. Output as `.docx` or `.md` memo in `notes/`.
5. Recommend (do NOT auto-execute):
   - Motion to compel? (Cite NCRCP 37; identify specific deficient answers.)
   - Sanctions motion? (Identify which RPCs / NCRCPs are implicated.)
   - Hold for cross-examination at hearing?
   - Subpoena third-party records to verify denials?

## Hard rules

- **Quote verbatim sworn answers** in the contradiction matrix (under 15 words each, attributed). Sworn statements are quoted exactly because exact wording matters legally.
- **Always identify the verifying party and date** of any verified discovery.
- **Distinguish the privilege log** from substantive responses; track separately.
- Do not advise on strategy unilaterally — surface options.
