---
name: exhibit-index
description: >
  Maintain the case exhibit scheme. Use whenever an exhibit is added,
  letters need reorganization, or a draft references exhibits by letter.
  Exhibit-letter management is documented in LESSONS_LEARNED as one of
  the most error-prone areas in pro-se litigation.
---

# Exhibit Index Skill

## SCHEMES

NC state-court motions practice typically uses **lettered exhibits** (A, B, C, …) for motions and **numbered exhibits** (1, 2, 3, …) for trial. Verify the scheme used in your forum and matter.

For NC state-court hearings: **AOC-G-150 Evidence Log** is the standard form for identifying exhibits at hearing.

## CANONICAL INDEX FORMAT

```
| Ex. | Document | Source ledger row | Used in | Prior-record status |
|-----|----------|-------------------|---------|---------------------|
| A   | [description] | row_id | [motion/phase] | [if applicable] |
| B   | …  | … | … | … |
```

Maintain in `cases/<case>/exhibit-index.docx` or `.md`. The most recent filed Notice of Supplemental Exhibits or AOC-G-150 controls the official scheme; the in-repo index mirrors it.

## ADDING AN EXHIBIT

1. **Confirm the document is in the ledger.** If not, run `/intake` first.
2. **Confirm prior-record status:** has this document been admitted at a prior hearing? If yes, note dual-record status — re-admission may not be required.
3. **Determine letter assignment:**
   - **Append, don't reorganize.** If existing scheme is A–I and you're adding more, the new ones become J, K, L, … — never renumber A–I.
   - For pure-trial exhibits in numbered scheme, append as the next number.
4. **Update the index** with: letter, full description (matching the ledger), source ledger row, motion/phase, prior-record status.
5. **Cascade check:** does any draft reference exhibits by letter? Run `/audit` against affected drafts to ensure no draft asserts a letter not yet in the index.

## REORGANIZING (AVOID IF POSSIBLE)

Renumbering exhibits already cited in filed documents creates the highest-impact failure mode in this project's documented history (LESSONS_LEARNED L1 / L10). Avoid unless absolutely necessary.

If unavoidable:

1. Produce a mapping table: `old letter → new letter`, with descriptions.
2. Audit every filed and draft document. Identify every reference to an old letter.
3. Update each reference.
4. Update the ledger.
5. File an amended exhibit list / Notice of Supplemental Exhibits with explicit identification of the change.
6. Document the reorganization in case CLAUDE.md and LESSONS_LEARNED.

## FREEZING THE SCHEME

When a Notice of Supplemental Exhibits is filed:

1. Record the **freeze date** in case CLAUDE.md.
2. After freeze, no letter changes without filing an amended Notice.
3. Subsequent additions append (J, K, L, …) — never reassign frozen letters.

## DUAL-RECORD STATUS

Some documents exist twice in the case record:
- Admitted at a prior hearing under one designation (e.g., Exhibit 20 from a prior hearing).
- Designated as a supplemental exhibit (e.g., Exhibit K) for a current hearing.

When this happens:

1. Note the dual-record status in the index, in the ledger, and in the case CLAUDE.md.
2. At the podium, reference both: *"Defendant's verified interrogatory responses, already in the Court's record as Exhibit 20 from the September 26 hearing, and designated as supplemental Exhibit K."*
3. Do not re-move admission of a document already in evidence — wastes time and signals lack of preparation.

## TWO LISTS IN CIRCULATION

If an exhibit list was served on opposing counsel separately from a filed motion, and the two diverge:

1. The court-filed document controls.
2. File an amended/updated exhibit list immediately.
3. At the podium, **always pair every exhibit letter with its full description**, so opposing counsel's confusion (if they hold a different list) does not create podium confusion.

This is documented as failure mode L10 in the project's lessons learned. Do not let two lists survive to a hearing date.

## EXPORT FOR FILING

When exporting the exhibit index for filing:

- NC state court: AOC-G-150 Evidence Log format.
- Federal court: per local rule.
- Standalone Notice of Supplemental Exhibits: per local rule and NCRCP 5.

## HARD RULES

- **Exhibit letters live in the filed scheme, not in skills or CLAUDE.md.** Never hardcode exhibit letters in instruction files. Always read from the index or filed Notice.
- **Append, don't reorganize.** Reorganizing letters already cited in filed documents is a documented failure mode.
- **Pair every letter with a description at the podium.** Letter-only references fail when opposing counsel holds a different list.
- **Document dual-record status explicitly.** A document already in evidence does not need re-admission.
- **Freeze the scheme when the Notice is filed.** After freeze, scheme changes require an amended Notice.
