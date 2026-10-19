# /intake — Process a new document

You are processing a new document into the litigation engine. Workflow:

## Step 1 — Identify the document

Ask the operator (if not stated):
- Source: court filing / OC email / discovery production / public record / clerk response / transcript / other
- Original filename or path
- Anything special about provenance (Bates range, served vs filed, certified copy, etc.)

If a file path was given, view it directly. If a PDF, use the `pdf-reading` skill. If `.docx`, `.xlsx`, `.vtt`, read appropriately.

## Step 2 — Extract core metadata

From the document itself, extract:
- **Date** — signature date for affidavits/motions; sent date for emails; filed date for court records; served date for discovery
- **Author / originator** — Plaintiff, Defendant, OC, Court, third party (specify)
- **Document type** — Motion, Order, Brief, Notice, Affidavit, Discovery (Rog/RFP/RFA/Dep), Correspondence, Exhibit, Transcript, Public Record
- **Subject / descriptor** — short kebab-case
- **Case number(s) referenced**
- **Bates / pagination** if present
- **Privilege markings** if any

## Step 3 — Apply file-naming convention

Load `.claude/skills/file-naming/SKILL.md`. Generate the proposed new filename.

Show the operator: original name → proposed name. Wait for approval.

## Step 4 — File the document

After approval, copy (do not move; keep original) into the correct case subfolder:
- `pleadings/` — motions, complaints, answers, briefs
- `discovery/` — interrogatories, RFPs, RFAs, depositions, responses
- `correspondence/` — emails, letters
- `exhibits/` — documents tagged with an exhibit letter
- `orders/` — signed orders, judgments
- `transcripts/` — hearing/deposition transcripts
- `public-records/` — clerk responses, docket pulls, FOIA responses
- `notes/` — strategy memos, internal work product

## Step 5 — Append to ledger

Load `.claude/skills/chronological-ledger/SKILL.md`. Build the row:
- Date | Source | Parties | Doc Type | Filed/Served | Key Facts (1–2 sentences) | Exhibit # (if any) | Bates | Privilege | New filename | Original source

Show the operator the proposed row. Wait for approval before writing.

## Step 6 — Flag downstream impact

Identify any of the following and surface them:
- **Deadlines created** (e.g., 30-day response under NCRCP 33/34/36)
- **Admissions / damaging statements** by OC or third party
- **Contradictions** with ledger or other documents (ALWAYS flag — never silently reconcile)
- **Rule 11 / candor / RPC** issues
- **Exhibit candidate** — would this be useful at a hearing?

For each, give the operator a one-line action recommendation. Do not act without approval.

## Step 7 — Confirm

End with: "Document filed. Ledger row appended. [N] downstream items flagged. Anything else to do with this document?"
