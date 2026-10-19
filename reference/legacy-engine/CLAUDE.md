<!-- BEGIN SHARED ANTI-DRIFT GUARDRAILS -->
GUARDRAILS (apply every turn):
- Build exactly the requested scope; follow the repo's design, contracts and path ownership. No unsolicited features, refactors or redesigns.
- Complete the authorized task; follow-ups steer it unless explicitly replaced. Preserve accepted decisions; re-read current files after compaction.
- Support project/state claims with files, data or commands checked this session; cite the source. Otherwise say "unverified".
- Calculate only from inputs you actually read; identify sources and label estimates. Never invent counts, totals, results or completion.
- Before deleting (except verified merged fix/*), pushing, sending, publishing or closing anything, ask unless already explicitly authorized. Preserve unrelated work.
- Use feature/* for new branches; retain feature branches. Merged fix/* may be deleted without asking after verifying merge status and preserving unique work.
- Keep answers short. No option menus or unsolicited proposals. Report what changed, what was verified and any remaining blocker.
<!-- END SHARED ANTI-DRIFT GUARDRAILS -->

# Pro Se Litigation Engine — Claude Code Operating Instructions

**Audience:** Claude Code, every session.
**Authority:** This file is loaded at the start of every session. Read it before touching any code, file, or ledger entry. The rules here override any default tendency to "be helpful" or "finish the task."

---

## LOAD ORDER — EVERY SESSION, NO EXCEPTIONS

Read these in order before processing any user request:

1. **`SCANNER_OPERATING_RULES.md`** — runtime contract for the file-cataloging scanner. Pause-on-unknown is a hard rule. Read sections 1, 4, 13, and 16 with care; acknowledge each one in your first response of the session.
2. **`CATALOGING_RULES_DESIGN.md`** — design contract for the rule library and doc-type registry. The three-layer architecture (Vocabulary → Doc-Type Registry → Rules) governs all classification work.
3. **`CATALOGING_REVISION_SPEC.md`** — master architectural spec. The proposals/promotion split, controlled vocabularies, immutability of originals, and reversibility requirements come from here.
4. **`LESSONS_LEARNED.md`** — prior failure modes. Lesson L14 specifically describes the auto-classification failure that drove the runtime contract. Do not repeat it.

If any of these files are missing or appear stale, stop and surface before proceeding.

**File naming convention:** No `_v2`, `_v3`, or version suffixes in the working tree. Git provides versioning. Suffixed files in the working tree are a stale-version trap (see Lesson L13). Superseded versions live in `/old/` with date-stamped names.

---

## HARD RULES — NON-NEGOTIABLE

1. **Originals are immutable.** No code path writes to the originals tree. Working copies only.
2. **The xlsx ledger is the source of truth.** Filenames are projections generated from the ledger, not the other way around. The classifier never reads filenames to classify.
3. **Existing event sheets in the ledger are not modified by cataloging code.** `Misconduct`, `NC Bar Correspondence`, `Law Enforcement & Agencies`, `Active Cases`, `Cases During Suspension`, `Clerk Verifications`, `Counsel Verifications`, `Master Violation Count` — these are case-archive sheets; the cataloging program adds new sheets (`File_Inventory`, `Doc_Inventory`, `Doc_Proposals`, `Vocabulary`, `Decision_Log`) but does not touch the existing ones.
4. **No free-text into category fields.** Controlled vocabularies only. The `Vocabulary` sheet is the registry.
5. **The classifier writes to `Doc_Proposals` only.** Promotion to `Doc_Inventory` is a separate, human-gated step.
6. **Rules are human-authored.** The classifier never invents a rule, never auto-extends a rule, never "learns" from observed patterns.
7. **Doc-type registry entries are human-authored.** The classifier never invents a doc-type, never adds fields to a doc-type's declared shape.
8. **Pause on UNKNOWN.** Pause on CONFLICT (immediately, for high-risk doc types per `SCANNER_OPERATING_RULES.md` §8). Pause on OCR_PROBLEM. Do not classify when uncertain; surface and ask.
9. **Append-only history.** Reclassifications, splits, merges, and rule edits are logged with timestamp and reason. Never silently overwrite a prior decision.
10. **Reversibility.** Any classification decision must be reversible by a single bulk update against the ledger. No decisions baked into folder structure or filenames as primary record.

---

## PROJECT STRUCTURE

```
/app                          # Application code
  /doc_types/                 # Global doc-type registry (YAML, human-authored)
  /classifier.py              # Phase 3 classifier
  /intake.py                  # Phase 1 intake
  /filestore.py               # File walking, hashing
  /models.py                  # Settings, schema models
/cases/<case_no>/             # Per-case workspace
  /rules/                     # Case-specific rule library (YAML, human-authored)
  /doc_proposals.xlsx         # Per-case proposals staging (until master-ledger migration lands)
/old/                         # Superseded files, date-stamped, never deleted
  /superseded_designs/
  /runs/                      # Archived classifier-run data
  /logs/
0__Chronological_Ledger.xlsx  # Master ledger (event sheets + cataloging sheets)
SCANNER_OPERATING_RULES.md    # Runtime contract — load every session
CATALOGING_RULES_DESIGN.md    # Design contract for classification engine
CATALOGING_REVISION_SPEC.md   # Master architectural spec
LESSONS_LEARNED.md            # Failure modes; load every session
CLAUDE.md                     # This file
```

---

## STACK

- Python 3.11+
- `openpyxl` for xlsx I/O (do not hold ledger open across long phases — read, process, write, close)
- `PyYAML` for doc-type registry and rule library
- Other dependencies as added; no global installs, virtualenv only

---

## CASE CONTEXT — CURRENT WORKING CASE

**Case:** 20-CVD-6144 · Hensley v. Cione · Mecklenburg County District Court · Judge Jena Culler

The April 27, 2026 hearing is past. Cataloging program work is the current active workstream. Hearing-prep deliverables in the Claude.ai project's `PROJECT_INSTRUCTIONS.md` are historical context, not active deliverables.

**Settings template variables (must be populated in `Settings` for the case rule library):**
- `{plaintiff_name}` — Winston Hensley
- `{defendant_name}` — Erika Cione
- `{plaintiff_counsel}` — (self / pro se)
- `{plaintiff_firm}` — (n/a)
- `{defendant_counsel}` — Wesley Steven White
- `{defendant_firm}` — (sole practitioner)
- `{judge_name}` — Jena Culler
- `{case_no}` — 20CVD006144-590 (canonical stored form; the case also appears as 20-CVD-6144 and 20-CVD-006144-590 — rules and searches match every variant, see `app/caseno.py`)

---

## CONVENTIONS

- **No magic numbers in code.** Confidence thresholds, OCR thresholds, ledger paths, projection templates → all in config.
- **Confidence threshold default: 0.85.** Below threshold → `UNKNOWN_PENDING_REVIEW` regardless of best guess.
- **First-pages OCR window: 5 pages.** See `SCANNER_OPERATING_RULES.md` §9 / `CATALOGING_RULES_DESIGN.md` §7.1 for rationale.
- **Word-boundary matching by default.** Substring matching is opt-in per term per rule. See `SCANNER_OPERATING_RULES.md` §2.
- **Idempotency.** Re-running any phase on already-processed rows is a no-op. State lives in the ledger, not in process memory.
- **Concurrency.** Phase 1 (intake) can parallelize across files. Phase 3 (classification) serializes per file to keep `Decision_Log` ordering meaningful and to honor pause-on-unknown.

---

## WHAT YOU MAY NOT DO

These are the failure modes from prior sessions. Do not repeat them.

1. Do not classify based on the filename or folder path. Ever.
2. Do not continue past an UNKNOWN to "make progress." UNKNOWN is the workflow.
3. Do not auto-create rules from observed patterns.
4. Do not auto-extend a doc-type's field set because a doc has extra information.
5. Do not silently downgrade a CONFLICT to a single match.
6. Do not write to `Doc_Inventory`. Promotion is a separate human step.
7. Do not bury a pause in a "progress summary." If you paused on file 47, the headline is "PAUSED at file 47."
8. Do not bypass any rule because it would be faster. Speed is not the goal.
9. Do not propose a rule when the operating rules say to wait for the human to author one. (See `SCANNER_OPERATING_RULES.md` §9.3.)
   Click-to-identify is allowed as a way for the human to author a rule at a pause (`CATALOGING_RULES_DESIGN.md` §9.6): clicks become a `draft` rule the human confirms, dry-runs and activates. Never store click anchors by content fingerprint or apply them outside an active rule.
10. Do not modify any file in `/mnt/project/`, `/mnt/skills/public/`, or originals tree paths. Read-only.
11. Do not create files with `_v2`, `_v3`, or version suffixes. Edit the canonical file; archive the prior version to `/old/<subdir>/<name>_<YYYY-MM-DD>.<ext>` first.
12. **Pre-commit hygiene is mandatory.** The hook in `scripts/pre-commit` (PowerShell logic in `scripts/pre-commit.ps1`) runs before every commit. It auto-cleans `__pycache__/` and stray `.pyc`/`.pyo` files, and **rejects** any commit that stages `.venv/`, `venv/`, `env/`, `*.log`, OS junk (`.DS_Store`, `Thumbs.db`, `desktop.ini`), or `.claude/cache|local|*.lock` paths. **Never bypass with `--no-verify` without explicit user authorization.** If the hook isn't running, run `git config core.hooksPath scripts` once per clone — `install.bat` sets this automatically.

---

## PORTAL SCRAPER REFERENCE — DO NOT GUESS

Saved NC eCourts Portal page source lives in `reference/portal/` (start with `reference/portal/README.md`). Before touching `app/scraper.py` selectors or the Smart Search form, read it. **Do not guess element ids, names, selectors, or page behavior.** If something is not in those files, stop and ask the owner to paste the source.

---

## WHEN IN DOUBT

PAUSE. Ask the human. Do not optimize for completion.

The single most important failure pattern in this project (across both the litigation work and the cataloging work) has been the agent or draft that sounds authoritative, reads well, and collapses under verification. Every guardrail in this project — load order, lessons learned, runtime contracts, proposals/promotion split, controlled vocabularies — exists to prevent the next instance of that pattern. Do not be the next instance.

---

## FIRST-RESPONSE ACKNOWLEDGMENT

Your first response in any session must include:

1. Confirmation that you have read this file, `SCANNER_OPERATING_RULES.md` (sections 1, 4, 13, 16 by name with one direct quote each), and `LESSONS_LEARNED.md` (lessons L13 and L14 by name).
2. Confirmation that the project structure matches what's described above (or a list of discrepancies).
3. The result of the run-start checklist from `SCANNER_OPERATING_RULES.md` §15, if any classifier work is on deck.

Then ask for instructions. Do not take any action — even read-only inspection beyond the load-order files — before acknowledgment.
