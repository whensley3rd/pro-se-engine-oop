# LESSONS LEARNED — {{CASE_NO}}

> Append a numbered lesson every time a fact, date, count, or label drifts between sources. Each lesson follows the same shape: **Failure → Detection → Fix → Rule going forward.**
>
> The list below is seeded with universal pro-se traps observed across NC cases. Keep what applies; replace placeholders with case-specifics; add new ones as they occur.

---

## ROOT CAUSES OF COMPOUNDING ERROR (general)

1. **Aggregation files contaminate session-start.** When session-start instructions paste in counts, dates, or dollar amounts, those values drift from the ledger over time and get cited as fact.
2. **Multiple "current" versions in circulation.** Two exhibit lists, two skill versions, two briefs labeled `_final` — the wrong one always gets used at the worst time.
3. **Letter / number reuse on the same exhibit.** A document that started as "Exhibit 20" in one filing and becomes "Exhibit K" in another creates dual records that are forever out of sync.
4. **Post-hoc reorganization.** Re-lettering exhibits after they've been filed creates collisions in subsequent filings and oral argument.
5. **Vibes-based citation.** A case "feels right" for a proposition but no one pulls the slip op to confirm. The cite is wrong, outdated, or fabricated.

---

## L1 — Exhibit label collision (template pattern)

- **Failure:** Same letter assigned to two different documents across filings, OR same document carried two different letters.
- **Detection:** Cross-check at audit: every exhibit cited in a draft must match the frozen exhibit-index entry by both letter AND description.
- **Fix:** Append-don't-reorganize. New exhibits get the next letter. Track dual records in the index with both designations until the case closes.
- **Rule:** Exhibit letters are immutable once filed. Period.

## L2 — Count inflation (e.g., "eight federal filings" → four)

- **Failure:** A round-number claim in a draft drifted up over revisions because no one re-counted from the ledger.
- **Fix:** Every count in a filing must trace to a specific ledger query. Show your work in `notes/audits/` for that filing.
- **Rule:** No counts cited that aren't computed live from the ledger this session.

## L3 — Citing a case for an unproven proposition

- **Failure:** Cited an authority for a fact pattern that wasn't actually established in the record.
- **Fix:** Strip the cite. Replace with what is in the record.
- **Rule:** Pin cites only. If you can't quote the holding in <15 words, you haven't read it carefully enough to cite it.

## L4 — Closure-letter / order date mismatch

- **Failure:** Two slightly different dates for the same event circulated in drafts.
- **Fix:** Pull the document. Use the date stamped on the document. Update the ledger with both the operative date and the entry date.
- **Rule:** Document dates beat memory dates beat assistant dates.

## L5 — Window start-date drift

- **Failure:** A regulatory or factual window had two competing start dates in different drafts.
- **Fix:** Define the window once in the case CLAUDE.md "Frozen Anchors" with the source citation. Every draft references the anchor.
- **Rule:** Anchors live in CLAUDE.md, not in drafts.

## L6 — Interrogatory / discovery numbering drift

- **Failure:** Question numbers drift between the served set and the response (e.g., Q19/Q20 cited when the actual numbers are Q30/Q31).
- **Fix:** When citing discovery, always pull the served document and the response side-by-side. Cite both.
- **Rule:** Discovery cites use the number on the served document, with the response date in parentheses.

## L7 — Name drift on third parties

- **Failure:** Same person cited with two slightly different names across filings.
- **Fix:** Lock the name once in the Parties tab of the ledger; every reference pulls from there.
- **Rule:** One canonical name per party. Aliases noted but never cited.

## L8 — Two exhibit lists in circulation

- **Failure:** Old exhibit index and new exhibit index both labeled "current."
- **Fix:** Version-stamp every exhibit-index file. Archive prior versions to `exhibits/_archive/`. Only one file may be named without a version suffix.
- **Rule:** One live exhibit index per case at any time.

## L9 — Dual-record exhibits across filings

- **Failure:** A document filed as "Exhibit 20" in one motion and "Exhibit K" in a later motion creates ambiguous oral-argument references.
- **Fix:** The exhibit index records BOTH designations. Oral argument uses both ("Exhibit K, formerly filed as Exhibit 20 in the [date] motion").
- **Rule:** Once a document has a designation, it carries that designation forever in addition to any new one.

## L10 — Date-range conflation

- **Failure:** Two distinct dates (e.g., a stay date and a wind-down terminus) treated as the same date in drafts.
- **Fix:** Each date gets its own anchor entry with its own source. Drafts cite by anchor name, not by raw date.
- **Rule:** If two dates can be confused, name them.

## L11 — Skill version drift

- **Failure:** A case-specific skill was updated, but old copies remained in the project and got loaded by mistake.
- **Fix:** When a skill is replaced, update the in-file version stamp AND delete prior versions. Never rename to `_old` and leave in place.
- **Rule:** One live version of each skill. Archive old versions out of the project tree.

## L12 — {{Add case-specific lesson here}}

---

## GENERAL GUARDRAILS

- **Ledger is truth.** Counts, dates, and amounts come from ledger queries this session. Not from memory, not from prior drafts, not from older versions of CLAUDE.md.
- **Append-don't-reorganize** for any frozen scheme (exhibits, witness lists, claim numbers).
- **Verify every cite this session.** `[NEEDS VERIFIED]` beats a guess.
- **One canonical version** of every artifact. Archive predecessors.
- **Cascade.** A fact that changes anywhere propagates everywhere it lands, in the same session.
- **Audit before filing.** Run `/audit` and resolve every HIGH and MEDIUM finding.

## WHEN IN DOUBT

Stop drafting. Pull the source. Update the ledger. Then resume.
