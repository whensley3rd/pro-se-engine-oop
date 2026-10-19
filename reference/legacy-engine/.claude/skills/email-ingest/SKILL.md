---
name: email-ingest
description: >
  Process inbound and outbound emails with attachments. Use whenever
  correspondence is being intaken or drafted. Distinguishes the cover
  message from substantive attachments — they are separate evidence.
---

# Email Ingest Skill

## SUPPORTED INPUT FORMATS

- `.eml` (RFC 822) — preferred; full headers preserved.
- `.msg` (Outlook) — full headers preserved if extracted via msg-extractor.
- `.pdf` of email (printed or saved) — body and attachment-list visible; full headers usually present.
- Screenshot of email — last resort; attachments must be obtained separately; chain-of-custody weaker.
- Forwarded text in another email — flag and seek the original.

## EXTRACTION CHECKLIST

For each email being intaken, capture:

| Field | Source |
|---|---|
| Sent date / received date | Header |
| From (name + email address) | Header |
| To / cc / bcc | Header |
| Subject | Header |
| Body | Message body |
| Attachments | Listed in headers; each must be obtained separately |
| Thread context | Reply-to / In-Reply-To headers |
| Authentication | SPF/DKIM/DMARC headers — for inbound mail, useful for spoofing claims |

## SEPARATE TREATMENT OF MESSAGE vs. ATTACHMENTS

**An email and its attachments are separate documents.** A two-line cover email transmitting a 30-page sworn declaration produces **two ledger rows**:

1. The email itself (event_type=correspondence, doc_type=Email, brief description).
2. Each attachment (event_type=correspondence-attachment OR specific to the attachment's nature, e.g., Affidavit / Declaration / Discovery / Financial Statement / Notice).

The substantive evidence usually lives in the attachment, not the cover email. The cover email's significance is usually limited to: (a) when it was sent, (b) what was transmitted, (c) any cover-letter assertions about the attachment's contents.

## INTAKE STEPS

1. Save the email file (`.eml` preferred) to `cases/<case>/correspondence/inbound/` (or `outbound/`).
2. Save each attachment to `correspondence/inbound/attachments/` with the file-naming convention.
3. Append a ledger row for the email.
4. Append a ledger row for each attachment.
5. Cross-link: the email's row notes the attachment row IDs in `cross_refs`; each attachment notes the cover email's row ID.
6. Extract substantive content (see below).

## SUBSTANTIVE EXTRACTION

For both the email and each attachment, identify:

- **Factual assertions** — what the document says happened.
- **Sworn assertions** — anything signed under oath or "under penalty of perjury."
- **Admissions against interest** — statements adverse to the sender's position.
- **Demands / ultimatums / deadlines** — anything requiring action.
- **Settlement language** — Rule 408 implications.
- **Threatening / harassing content** — itself substantive evidence; mark for impeachment file.
- **Inconsistencies with prior correspondence or pleadings** — flag specifically.
- **References to other documents** — cross-link in the ledger.
- **Privilege concerns** — attorney-client, work product, joint defense.

## CHAIN OF CUSTODY

For correspondence that may be exhibits at hearing:

1. Preserve the original file format. Do not re-export or re-print unless required.
2. If only a screenshot is available, document the date/time of capture and the device/account used.
3. For inbound mail, preserve full headers — they authenticate sender and timestamp.
4. For outbound mail, save the as-sent copy from the Sent folder, not the Draft.
5. Note in the ledger any chain-of-custody gaps.

## OUTBOUND DRAFTING CHECKLIST

When drafting outbound correspondence:

1. Confirm recipient address (verify against the parties tab).
2. Identify the goal: response / demand / follow-up / service / meet-and-confer / settlement.
3. Draft per case writing rules (CLAUDE.md).
4. Pre-send checks:
   - Every factual assertion supported by a ledger row?
   - Every legal cite verified this session?
   - Tone matches strategic posture?
   - Certificate of service if required?
   - BCC archive if user prefers?
5. After sending, save the as-sent copy + ledger row + any auto-replies/bounces.

## HARD RULES

- **Email + attachments = separate ledger rows.** Always.
- **Threatening / harassing correspondence is evidence.** Treat the same as a filed exhibit candidate.
- **Settlement communications:** flag Rule 408 before quoting in any filing.
- **Spoliation discipline:** never delete email related to the case. If a deletion was inadvertent, document immediately.
- **Authentication anchors:** preserve full headers; they may be needed to authenticate at hearing.
