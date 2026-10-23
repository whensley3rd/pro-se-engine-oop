# /correspondence — Process email and attachments

For email and letters with OC, court staff, third parties, and clerks.

## On invocation, ask (or infer):

1. Inbound or outbound?
2. Source: email export (.eml, .pdf print, .msg, screenshot text), letter PDF, text message screenshot?
3. Attachments? If yes, each attachment is a separate `/intake` after the parent email is logged.

## Workflow

### Step 1 — Log the parent message

Extract:
- From / To / CC / BCC
- Date / time (preserve timezone)
- Subject
- Plain-text body (full)
- Whether it's privileged (attorney-operator), settlement (FRE 408 / NCRE 408), or ordinary
- Attachment list

Build proposed filename: `<CASENO>_<YYYY-MM-DD>_Correspondence_<descriptor>_<from-party>_v0.<ext>`.

### Step 2 — Process each attachment

For each attachment, run `/intake`. The ledger row for the attachment should reference the parent email's ledger row in a `Parent Doc` column.

### Step 3 — Extract action items

Scan the body for:
- **Demands** ("Please provide X by Y") — log as deadlines
- **Concessions / admissions** by sender
- **Threats / improper conduct** (Rule 11, Rule 4.4, RPC 8.4 candidates)
- **Settlement offers** — segregate (NCRE 408 protected from the merits file; cross-reference only)
- **Misstatements of fact** — flag against ledger
- **Misstatements of law** — flag for `/cite-check`

### Step 4 — Recommend response posture

Surface options. Do not draft a response unless operator says "draft response":
- No response needed
- Acknowledge only
- Substantive response (route to `/filing` if it's a formal letter)
- Preserve and use later (cross-examination, exhibit, motion)

### Step 5 — Confirm

End with: "Email logged. [N] attachments processed. [N] action items flagged. Response posture: <recommendation>."

## Hard rules

- **Preserve the original.** Always keep the source `.eml` / screenshot / PDF in `correspondence/_originals/` (create on first use). Renamed copies are working files.
- **Settlement communications are firewalled.** Tag them `SETTLEMENT_DO_NOT_USE_ON_MERITS` in the ledger and do not pull them into merits drafts.
- **Threats from OC** to the operator (e.g., threatening emails) are NOT settlement; they are evidence. Flag and keep in correspondence/, but they're fair game.
- **Quote sparingly** — paraphrase even from emails unless the exact wording is the evidence.
