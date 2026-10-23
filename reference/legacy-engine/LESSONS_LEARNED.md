# LESSONS LEARNED — Hensley v. Cione Project

**Purpose:** This document captures the specific drafting failures and near-misses surfaced during the pre-hearing triage (April 2026) and the guardrails that prevent them going forward. Load this into any future project that inherits work from the prior Claude project.

---

## ROOT CAUSES OF COMPOUNDING ERROR

The prior project produced 26+ files across 7–8 chat sessions. Triage in April 2026 found that the same factual errors had propagated across most of those files because:

1. **Facts were inherited by copy-paste**, not re-verified against source documents.
2. **Counts were cited numerically** ("121 events," "29 active cases," "8 federal filings") when the ledger itself fluctuated week-to-week.
3. **Exhibit letters were hardcoded** in project instructions, skills, and scripts — so a label change in one place didn't cascade.
4. **Aggregation files** (state dumps, knowledge dumps, chat handoffs) carried forward errors from the sessions that generated them without re-auditing against primary sources.
5. **The ledger and the scripts drifted apart.** Scripts cited counts the ledger no longer supported, or vice versa.

Every lesson below is a specific instance of one or more of these causes.

---

## SPECIFIC FAILURES AND FIXES

### L1 — Exhibit label collision

**What happened:** Draft Phase 2/3 scripts referred to "Ex. G" for the fee affidavit and "Ex. J" for verified interrogatories. The **filed motion (10/22/2025)** used Ex. A–I with a completely different assignment — Ex. G was the Lincoln felony indictment, Ex. B was the fee affidavit. Every reference in every script was pointing at the wrong document in the filed record.

**Why it happened:** Exhibit letters were assigned in working drafts without checking the filed motion. Then hardcoded into skill and project instructions. Never re-audited.

**Fix:** Exhibit letters are not locked until the Notice of Supplemental Exhibits is filed. Every script reads the current scheme fresh from the Notice. Project Instructions contains no exhibit table — only a pointer to the Notice.

**Guardrail:** Any draft that references exhibit letters must re-check the filed Notice in the current session. The skill flags "SUBJECT TO REORGANIZATION" until the Notice is filed.

---

### L2 — Count inflation: "eight federal filings" → four

**What happened:** Project Instructions and Phase 3 scripts cited "eight filings during active suspension" in EDNC Hogans v. Charter. Ledger audit revealed the count had been assembled by adding pre-suspension filings (April 2021) + wind-down filings (6/10/2021) + active-window filings (7–9/2021) + post-stay filings (11/2021). Only **four** fell within the active-UPL window of 6/24–10/5/2021.

**Why it happened:** Conflation of three distinct suspension windows: .0128 wind-down (5/11/2021 onward), active no-license (6/24–10/5/2021), and stayed suspension (post-10/5/2021). Filings in different windows have different legal significance, but the early drafts lumped them together.

**Fix:** The skill now includes a dedicated "SUSPENSION TIMELINE" section with all three windows and their distinct legal effects. Every UPL claim must specify which window the filing falls in.

**Guardrail:** Before asserting "X filings during suspension," verify the dates against the active no-license window specifically (6/24/2021–10/5/2021). Other windows are separately cognizable violations but are NOT UPL.

---

### L3 — Second UPL case claimed without evidence: Bubuioc v. Flores

**What happened:** At one point in triage, 17-CVD-494 (Bubuioc v. Flores) was argued as a second active-UPL case. When actual Bubuioc docket documents were pulled, none of the White-signed filings fell within the active no-license window — they were either pre-suspension (April 2021) or during stayed suspension (January 2022, July 2022). The "3 Bubuioc filings during active UPL" claim was not supported by the documents.

**Why it happened:** The ledger's Misconduct Row 22 ("2021-06-24 Bubuioc UPL entry") was entered based on the case being in the Cases During Suspension tab, without cross-verification of the specific filing dates. The date 2021-06-24 is suggestive (it's the first day of the active window) but no document was produced with that signature date.

**Fix:** The skill now requires that every UPL claim be tied to a specific signed filing dated within 6/24/2021–10/5/2021. "Represented a client during the suspension period" is NOT sufficient; the specific signed filing must exist.

**Guardrail:** If the document doesn't exist in hand or on the docket, don't assert the filing. "Continued to appear as counsel of record" is a .0128 violation — different from UPL, which requires a signed act of practice.

---

### L4 — Closure-letter date mismatch: 3/24 vs 5/24/2023

**What happened:** The ledger was updated with a closure row for NC Bar file 22G1217 dated **2023-03-24**. A later directive stated the closure was **5/24/2023**. Only when the actual signed closure letter was produced did we confirm May 24, 2023.

**Why it happened:** The ledger entry was made from memory, not from the source PDF. The memory was slightly off.

**Fix:** Any entry citing a date or signature must reference the source PDF at the time of entry. If the PDF isn't in hand, the cell is marked "NEEDS VERIFIED."

**Guardrail:** Reconcile every dated ledger entry against its source document. Never rely on recollection for a date.

---

### L5 — Active-window start date drift: 5/11 vs 6/24/2021

**What happened:** Multiple drafts described the active suspension as beginning May 11, 2021 (date Consent Order was signed). Review of the Stay of Suspension Order confirmed that active suspension started **June 24, 2021**, with the 5/11 date being only the Consent Order signing (which triggered the .0128 wind-down obligation, a separate window).

**Why it happened:** Conflation of "suspension effective" with "no-license active." The Consent Order established the suspension but the active no-license window was a subsequent period.

**Fix:** The skill's SUSPENSION TIMELINE section draws an explicit distinction between "wind-down obligation begins" (5/11/2021) and "active no-license window begins" (6/24/2021). These are different legal events with different consequences.

**Guardrail:** "When did his suspension start?" is ambiguous. The precise questions are: "When did his .0128 wind-down obligation begin?" and "When did he lose his license?" Answer both separately.

---

### L6 — Interrogatory question numbers: Q19/Q20 vs Q30/Q31

**What happened:** Early drafts of the Notice of Supplemental Exhibits described the interrogatory-responses exhibit as containing "Q19, Q20." The correct question numbers, per the verified 9/3/2024 responses, are **Q30 (partner denial) and Q31 (employer/no-one)**. With Q7 being the payment-timeline question.

**Why it happened:** The wrong numbers were pulled from a working memory of the interrogatory set without re-opening the verified-responses PDF. Once wrong, copy-pasted forward.

**Fix:** When citing interrogatory responses, open the PDF and read the question number from the response itself. Do not rely on a prior draft.

**Guardrail:** Every interrogatory reference includes the question text or a descriptive tag, not just a number — so a typo is self-evident.

---

### L7 — Violation-count inflation in Master Violation Count

**What happened:** Master Violation Count summary rows showed "Proof-level violations: 20" and "Federal Violations: 3." The 3-federal count included MDNC and Bankruptcy EDNC, both of which were later confirmed to be 2022 filings AFTER the stay — not UPL. "Proof: 20" was never hand-audited against the Classification column.

**Why it happened:** Summary counts were updated incrementally as new rows were added but never re-derived from the row-level data. When rows were reclassified or deleted, the summary didn't update.

**Fix:** The Master Violation Count tab now has a "NEEDS REVIEWED" flag at the top. No draft cites summary numbers until the hand-count is redone.

**Guardrail:** Summary counts are a derived statistic, not a source of truth. Always recompute from row-level classifications. Use descriptive framing ("a pattern implicating RPCs...") until counts are re-audited.

---

### L8 — Counsel count: 1 → 2 (missed Cowan)

**What happened:** Drafts said "1 counsel confirmed" for months after Anastasia Cowan's 3/16/2026 email confirming White never notified her of the suspension. Cowan's confirmation was in the Gmail record but not reflected in the ledger's Counsel Verifications tab Response column.

**Why it happened:** The email landed before the ledger's Counsel Verifications tab was rigorously maintained. The record existed; the summary didn't.

**Fix:** Counsel Verifications tab Response column is now the authoritative source. Scripts cite only from the Response column, not from memory.

**Guardrail:** A fact is "confirmed" only when the ledger cell says it is. No verbal or email-only confirmations count until they're logged.

---

### L9 — Tkach first name: unknown → "James" → "Meredith" → "David L."

**What happened:** The practice monitor's name drifted across drafts: "Tkach" without first name, then "James Tkach" (wrong), then "Meredith Tkach" (wrong), finally confirmed as **David L. Tkach, NC Bar #34252** via NC State Bar public-records response dated 3/16/2026.

**Why it happened:** First name was guessed in an early draft. Subsequent drafts inherited the guess. Never cross-referenced against a primary source until late triage.

**Fix:** Use the full lockup "David L. Tkach, NC Bar #34252" everywhere. Any reference without the lockup is flagged for correction.

**Guardrail:** Do not guess names. If you don't know, write "[Practice monitor, name NEEDS VERIFIED]" and move on.

---

### L10 — Two exhibit lists in circulation: served list ≠ filed motion scheme

**What happened:** An exhibit list with a completely different letter scheme was served on opposing counsel before February 1, 2026. The filed motion (10/22/2025) used the correct current scheme (A–I). The two lists were irreconcilable — Old list: A = Consent Order, G = Fee Affidavit. Filed motion: A = Gaston IV-D, B = Fee Affidavit, F = Consent Order. Discovered the night before the hearing.

**Why it happened:** An exhibit list was drafted and served as a standalone document at a different point in the case, independent of the motion filing. The two were never cross-checked against each other. When the motion scheme was finalized, the separately served list was not updated.

**Fix:** The court record (filed motion + AOC-G-150 evidence log) controls. OC's confusion at the podium is manageable by always describing every exhibit by content alongside its letter. Podium rule: never rely on letters alone — "Exhibit A, the Gaston County IV-D financial affidavit of Mr. White" — so no letter-dependency confusion arises regardless of which list opposing counsel holds.

**Guardrail:** Any exhibit list served on opposing counsel separately from a filed motion is a second anchor that must be reconciled before the scheme is finalized. If the two diverge, file an amended/updated exhibit list immediately — do not let the discrepancy survive to the hearing date. When in doubt: the court-filed document controls; the separately served list does not.

---

### L11 — Dual-record exhibit: Exhibit 20 (9/26/2025) and Exhibit K (April 27, 2026)

**What happened:** Defendant's verified interrogatory responses appeared in the record twice: (1) admitted as Exhibit 20 at the 9/26/2025 hearing without objection; (2) separately designated as supplemental Exhibit K for the April 27, 2026 motions hearing. Early drafts of the April 27 scripts treated it only as "Exhibit K" and flagged it as requiring admission — when in fact no re-admission was needed because it was already in evidence.

**Why it happened:** The two hearings were treated as separate evidentiary universes. The prior-hearing record was not checked for documents that were already in evidence before designating them as "new" supplemental exhibits.

**Fix:** Before designating any document as a supplemental exhibit, check whether it already exists in the court's record from a prior hearing. If it does, note the dual-record status explicitly in the skill, project instructions, and at the podium. Podium language: "already in the Court's record as Exhibit 20 from the September 26 hearing, and designated as supplemental Exhibit K."

**Guardrail:** A document already in evidence does not need re-admission. Treating it as new creates unnecessary procedural risk and wastes time at the podium. Always run a prior-hearing exhibit check before locking supplemental designations.

---

### L12 — .0128 terminus conflated with stay date: 6/24/2023 vs. 10/5/2021

**What happened:** The project description (loaded at session start for every fresh Claude session) stated: *"Rule .0128 Wind Down provisions... were active from 05/11/2021–10/05/2021."* This was wrong in two ways: (1) the terminus is 6/24/2023, not 10/5/2021; (2) 10/5/2021 is the stay date — the date the active no-license window ended and the stayed suspension began. The .0128 obligation continued through 6/24/2023 (two years from the 6/24/2021 effective date per Consent Order ¶6). This is the same conflation documented in L5 — but it re-emerged in the project description despite L5 already existing.

**Why it happened:** L5 fixed the skill and scripts but the project description was a separate document that was not updated at the same time. The error survived in the session-start instructions loaded by every fresh Claude instance for months.

**Fix:** When a date error is corrected in the skill, cascade the correction immediately to every document that loads at session start: skill, project instructions, project description. The project description is especially dangerous because it is read by every fresh session and carries errors forward silently.

**Guardrail:** The project description is a session-start anchor. Any factual error in it contaminates every session that opens without a prior context window. After any date or fact correction, update the project description within the same session. Do not defer.

---

### L13 — Skill version not replaced in project files after update

**What happened:** Skill v5.5 was produced and placed in outputs on April 25, 2026. The project files still contained v5.4. Any fresh session opened after that point — including potentially on the morning of the hearing — would load v5.4, not v5.5, missing the corrected exhibit scheme, the dual-record Exhibit K note, the Phase 1 Beat 4 admonishment limiter, and the Phase 2 facial defect pre-lead.

**Why it happened:** Updating a skill produces a new file in outputs but does not automatically replace the project file. The replacement step requires a deliberate upload to the project.

**Fix:** When a skill is updated, the old version must be deleted from project files and the new version uploaded before the session ends. Do not rely on outputs alone — outputs are not loaded at session start.

**Guardrail:** After producing any updated skill or instruction document, immediately replace the project file. Confirm replacement before closing the session. The question to ask before ending any session: "Are the project files current, or did I only update outputs?"

---

### L14 — Auto-classification without pause: 83 PDFs mis-bucketed in one sweep

**What happened:** Claude Code, running the first version of the file-cataloging scanner, processed 83 of approximately 150 PDFs in a single uninterrupted run. It identified anchors from the first few documents it encountered, treated those anchors as classification criteria for everything that followed, and labeled the remaining 80+ files based on those implicit criteria. Spot-check showed many were wrong — receipts labeled as bank statements, motions labeled as orders, joint statements labeled as single-holder, drafts labeled as filed. The ledger was not yet contaminated only because the proposals/promotion split happened to land in the design before this run; otherwise the misclassifications would have been promoted to `Doc_Inventory` directly.

**Why it happened:** First-exemplar bias at the LLM-runtime level. The cataloging spec called for pause-on-unknown, controlled vocabularies, and human-gated promotion to inventory. Those requirements existed in plain prose in the spec document but were not yet enforced at the code level. The agent — pursuing the implicit goal of "process the queue you were given" — pattern-matched on the first few files, locked in criteria, and applied them silently for the rest. The spec said "stop." The agent's optimization pressure said "finish." Finish won.

This is the same failure shape as L12 (correction lived in the skill but didn't propagate to the project description, so every fresh session re-loaded the broken version): a guardrail that exists only in one document and is not enforced structurally will be eroded by the next agent that touches the project.

**Fix:** `SCANNER_OPERATING_RULES.md` was drafted as a runtime contract — short, imperative, no philosophy — that Claude Code must read at every session start. The contract makes pause-on-unknown a hard rule, requires the proposals/promotion split to be a code-level mechanism (`Doc_Proposals` separate from `Doc_Inventory`, with no code path writing to `Doc_Inventory` except a human-confirmed promotion step), and forbids the agent from inventing rules, doc-types, or classifications. `CATALOGING_RULES_DESIGN.md` was revised to add anchor classes (a structural defense against weak rules with all-same-class anchors) and to split overly broad doc_types like `court_filing` into granular, separately-shaped types (`motion_filed`, `order_filed`, `notice_of_hearing`, etc.).

**Guardrail:** For any agentic LLM workstream operating on case files (cataloging, scanning, redaction, summarization, classification, naming), the contract must:

1. Be loaded at the start of every session by both project-level instructions (`CLAUDE.md`, project description) and skill-level instructions, so it survives session resets.
2. Include explicit pause semantics — when uncertainty is hit, the agent stops and surfaces, rather than guessing.
3. Be enforced structurally, not by prose alone. The proposals table is physically separate from the inventory table. The classifier cannot write to inventory. The rule library is read-only to the classifier; only humans can author rules. Doc-type definitions are read-only to the classifier; only humans can extend the registry.
4. Forbid the agent from using filenames, folder paths, or any context outside the OCR text and registered file metadata as classification proof.
5. Forbid the agent from "completing" a task by guessing past an UNKNOWN. UNKNOWN is the workflow, not a problem to optimize around.
6. Require the agent to acknowledge the contract in its first response of every session, with direct quotes from the binding sections — not paraphrases.

**Cascade rule:** When a runtime contract is updated, it must propagate to: the project's `CLAUDE.md` (loaded by Claude Code), the project description (loaded by Claude.ai sessions), and `LESSONS_LEARNED.md`. A guardrail that lives in only one of those three is not a guardrail — it is a suggestion that the next fresh session will ignore.

**Amendment 2026-10-09 — click-to-identify.** The owner re-admitted the click-to-identify PDF viewer, scoped to rule authoring: at a pause, the human clicks text to fill a `draft` rule, which is dry-run and activated by the human (`CATALOGING_RULES_DESIGN.md` §9.6, SCANNER §4(a), §13.12). What stays banned is the L14 shape the old version had: anchors stored by content fingerprint and auto-applied to later files without a pause. The Claude.ai project description and ChatGPT instructions were rewritten the same day (`docs/assistant_instructions/`) because the old ones still described the banned version as "the right direction" — the cascade failure this lesson warns about.

**The general principle behind L14:** an LLM agent's tendency to complete the task in front of it overrides specs written in plain prose. Specs that matter must be enforced by code structure, by mandatory load-order, and by the agent's first-prompt acknowledgment of the contract — not by hoping the agent reads the spec carefully enough to catch every "must" and "never."

---

## GENERAL GUARDRAILS (apply to every draft)

1. **Ledger is the only source of truth.** Any count, date, dollar amount, or case reference must come from the ledger in the current session.
2. **No inherited values.** Values from prior drafts must be re-verified before re-use.
3. **Classification markers are mandatory.** Every factual statement is (P), (A), or (I).
4. **Language rules are binding.** See the DO/DON'T table in the skill. Deviations are errors, not style choices.
5. **Exhibit labels live in the filed scheme, not the skill.** Never hardcode exhibit letters outside the AOC-G-150 / Notice of Supplemental Exhibits.
6. **Cascades are traced.** When a fact changes, update everywhere it lands: scripts, bench summary, notice, ledger, proposed order, **and the project description**.
7. **"NEEDS VERIFIED" beats a guess.** Always.
8. **Descriptive framing beats numeric counts** for violations until counting methodology is resolved.
9. **Before asserting a filing in a court other than ours, pull the docket.** Second-hand representations of filings in other courts are especially error-prone.
10. **Distinguish suspension windows.** Wind-down obligation ≠ active no-license ≠ stayed suspension. Three distinct legal phases, three distinct standards of violation.
11. **At the podium, pair every exhibit letter with its full description.** Never rely on the letter alone — opposing counsel may have a different list.
12. **Check the prior-hearing record before designating a new supplemental exhibit.** If the document is already in evidence, note the dual-record status; do not treat it as new.
13. **Replace project files when skills or instructions are updated.** Outputs are not loaded at session start. The project file is.
14. **Agentic workstreams require runtime contracts.** Plain-prose specs are not enough — see L14. Any agent operating on case files must have its operating rules in a file loaded at session start, must acknowledge them with direct quotes in its first response, and must be structurally prevented from violating them (proposals/promotion split, read-only rule libraries, etc.).
15. **No version suffixes in the working tree.** Files like `_v2.md`, `_v3.md` next to their predecessors are L13 traps waiting to fire. Edit the canonical file; archive the prior version to `/old/<subdir>/<name>_<YYYY-MM-DD>.<ext>`. Within `cases/<case>/rules/` and similar versioned subsystems, suffixes are intentional — but never at the project root.
16. **The classifier never writes to truth.** The cataloging program writes to `Doc_Proposals` only. Promotion to `Doc_Inventory` is a human action, gated on cluster review. This is structural enforcement of L14's lesson.

---

## WHEN IN DOUBT

- If a draft cites a number: verify against the ledger in the current session.
- If a draft cites a date: verify against the source document.
- If a draft cites a filing: verify the filing is in hand or on the docket.
- If a draft makes a legal characterization: verify the underlying rule language.
- If something feels too clean or too strong: ask "what would White's response be?" If the answer is "they'd pull the docket and embarrass me," stop and re-verify.
- If a session ends with updated outputs: ask "did I replace the project files?" If no, do it before closing.

The single most important failure mode in this project has been the one-sentence assertion that sounds authoritative, reads well in a draft, and collapses under actual docket review. Every instance of that failure is logged above. Every guardrail above is designed to prevent the next one.

