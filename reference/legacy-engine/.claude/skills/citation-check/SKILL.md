---
name: citation-check
description: >
  Verify every legal citation in a draft. Use before any filing leaves
  drafts/, before any brief or memo is finalized, and any time training-
  data recall might masquerade as primary research. Fabricated AI
  citations are a Rule 11 problem — this skill prevents them.
---

# Citation Check Skill

## WHY THIS EXISTS

Generative AI fabricates plausible-looking legal citations. The fabrications cite real-sounding case names, real-sounding reporters, real-sounding pages — and the proposition asserted is plausible. The case does not exist, or the case exists but does not say what was claimed, or the case has been overruled. Pro-se litigants who file fabricated citations face Rule 11 sanctions, contempt, and loss of credibility for any subsequent filings in the case.

This skill is a forcing function: every citation gets verified against primary source.

## EXTRACTION

For a draft (or pasted text), extract every citation:

- **Statutes:** N.C.G.S. § __, U.S.C. § __, NCAC, federal regs, state agency regs.
- **Rules:** NCRCP, NC RPC, FRCP, FRE, local rules, administrative-tribunal rules.
- **Cases:** with reporter and page (and pin cite if asserted).
- **Bar opinions:** NC Formal Ethics Opinions, RPC commentary.
- **Constitutional provisions.**
- **Treatises** (rare in practice but cite-checked the same way).

## VERIFICATION

For each citation:

### 1. Existence
- Does this rule/statute/case exist?
- Pull the text. Cache to `reference/` if not already present.
- Note the date pulled — currency check follows.

### 2. Currency
- Has the rule/statute been amended since the version cited?
- Is the case still good law? Check Shepard's / KeyCite equivalents — for free verification, check more recent appellate decisions citing it.
- Has it been overruled, distinguished into uselessness, or superseded by statute?

### 3. Accuracy of the proposition cited
- Does the source actually support what the draft asserts?
- This is the single most common citation error — even citations that exist are often cited for propositions they don't support.
- Read the source paragraph; compare to the draft's characterization.

### 4. Pin cite
- If a page is cited, does the proposition appear on that page?
- If a paragraph or section is cited, does the proposition appear there?

### 5. Quotation accuracy
- If the draft quotes the source, is the quote verbatim?
- Is the quote within the 15-word limit?

## OUTPUT

For each citation, status:

- **VERIFIED** — exists, current, accurately cited, pin-cite confirmed, quote (if any) accurate.
- **WRONG** — citation is incorrect (case name typo, wrong volume/page).
- **OUTDATED** — citation exists but is no longer good law.
- **OVERREACHED** — citation exists and is good law, but does not support the proposition asserted.
- **FABRICATED** — citation cannot be located in any verifiable source. **Highest severity.**

For each non-VERIFIED finding:
- The citation as drafted.
- The status.
- The corrected citation (if WRONG).
- The current authority replacing it (if OUTDATED).
- The precise re-statement of what the source actually supports (if OVERREACHED).
- Removal recommendation (if FABRICATED) — do not auto-replace fabricated citations.

## OUTPUT THE LOG

Save the verification log to `cases/<case>/notes/cite-checks/YYYY-MM-DD_<draft-name>_cite-check.md`.

The log itself is a defense if Rule 11 is ever raised: "I verified every citation against the source, here is the log" is a real answer.

## VERIFICATION SOURCES

- **Statutes:** ncleg.gov for NC General Statutes; uscode.house.gov for U.S. Code.
- **Rules:** NC Judicial Branch site for NCRCP; NC State Bar site for NC RPC; uscourts.gov for FRCP / FRE.
- **Cases:** publicly-available case databases for NC appellate cases. CourtListener, Justia, Google Scholar (case law search) for free access. NC Court of Appeals and NC Supreme Court publish opinions.
- **Local rules:** the relevant judicial district's published local rules.
- **Bar opinions:** NC State Bar's published FEOs.

## HARD RULES

- **Never confirm a citation from training-data recall.** Pull the text. Web search if not in `reference/`.
- **AI-fabricated citations are a Rule 11 problem.** If a citation cannot be located in any verifiable source, flag as FABRICATED. Do not "find a similar case" to substitute — the user must affirmatively authorize replacement.
- **Pin cites matter.** A correct case cited for the wrong proposition is still wrong.
- **Outdated case law is dangerous.** A case overruled or distinguished into uselessness can be worse than no citation at all.
- **Save the log.** The verification log is itself part of the case file.
