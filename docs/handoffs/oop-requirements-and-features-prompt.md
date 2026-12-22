# Handoff prompt: reconcile requirements history, then work on OOP features

You are continuing a Python/Tk application built around contracts and dependency
injection. Work surgically: establish what the user actually required, determine
what the production app fulfills, and deliver one usable outcome per session.

## Repositories and starting rules

- OOP application: `C:\Users\hensl\Documents\GitHub\pro-se-engine-oop`
- Legacy application/specifications:
  `C:\Users\hensl\Documents\GitHub\pro-se-litigation-engine`
- Read the current applicable `AGENTS.md`, `CLAUDE.md`, `PROMPTS.md` and updated
  workflow instructions at session start. The user is revising their workflow
  in another chat; discover the latest version rather than copying old rules
  from a handoff. Keep project requirements distinct from engineering rules.
- Inspect Git status and existing diffs before editing. Both repositories may
  have uncommitted work from other sessions. Preserve it, including pagination,
  DocketWorker integration, UI changes, named workspaces and the State control.
- Do not close, restart, navigate or otherwise interfere with the user's
  running application/browser. Do not reset, stash, clean or overwrite another
  session's changes. Do not auto-commit or push.
- Do not modify the shared workflow/template as part of this application task.

## First deliverable: one requirements document built from BOTH Git histories

Create `REQUIREMENTS.md` at the OOP repository root. The user explicitly means
requirements added, removed or altered in requirement-bearing documents in
**every relevant commit since each repository was created**, not merely the
current versions of those documents.

1. Establish history coverage: repository roots, branches, remote-tracking
   refs, tags and shallow/missing history. Inspect all reachable relevant
   commits, including merged and branch-only histories; do not use only
   first-parent logs or an arbitrary recent date cutoff. Record the audited
   refs/tip SHAs and any inaccessible history. Commit topology governs lineage;
   timestamps alone do not establish which change supersedes another.
2. Discover requirement-bearing documents across history, following renames,
   deletions and moves. Include the architectural/cataloging specifications,
   operating rules, relevant README/PROMPTS/CLAUDE/design documents and committed
   templates when they contain product requirements. Distinguish user-facing
   requirements from coding-process instructions, examples and implementation
   descriptions. Inspect merge resolutions where requirements differ between
   parents. Branch-only proposals must not silently become adopted requirements.
3. Assign stable requirement IDs. For each requirement, reconstruct introduction,
   amendments, replacements, splits/merges, reversals and explicit retirement.
   Include repository, commit SHA, document path and a concise description of
   the substantive change. Cite commits with repository-specific links where
   possible. Preserve prior meanings in the same document's history section.
4. Reconcile the current baseline. Disappearing text alone does not prove an
   intentional retirement. Flag unexplained omissions, contradictions and
   unclear cross-repository precedence as unresolved; do not invent resolutions
   or assume a newer implementation supersedes an earlier user requirement.
5. Include later user requirements from the session handoffs and GitHub issues,
   clearly attributed as later/uncommitted evidence rather than fabricated Git
   history. Read current issue bodies and states rather than relying on titles.
6. Audit the current OOP working tree, including uncommitted production code,
   composition, UI wiring, contracts, mocks and relevant verification. A
   contract, mock, unused implementation or passing unit test alone does not
   establish working end-to-end behavior. Keep the requirements baseline
   independent of what the implementation happens to do today.

Keep everything in this single document, using a compact checklist plus
per-requirement change history and source references. Suggested columns:

`ID | Current requirement | Lifecycle | OOP completion | Evidence / limitations | Related issue`

- Lifecycle: active, superseded, explicitly retired, or unresolved.
- Check `[x]` only for an active requirement whose production integration and
  applicable acceptance checks are supported by evidence.
- Leave `[ ]` for partial, missing, or unverified requirements; name the exact
  remaining behavior. Distinguish implemented locally from live acceptance
  pending. Retired/superseded requirements are not completed features.
- Label historical test reports and their source revision. Do not present them
  as freshly executed verification or attribute a run to a different revision.
- Cite production/test locations for each completion claim. State unknowns
  honestly. Do not infer historical product intent from code alone.
- Include a short summary of the largest gaps and a ranked next-session queue,
  tied to requirement IDs and actual user priorities. Reuse existing issues.

The initial session using this prompt should complete this audit document.
If no specific implementation task is supplied, finish with the document and
the next bounded feature recommendation. Do not implement an arbitrarily chosen
feature merely because it appears in the backlog. A subsequent explicit feature
request uses the reconciled baseline and the execution rules below.

## Maintain the completed baseline efficiently

The initial full audit is recorded in [REQUIREMENTS.md](../../REQUIREMENTS.md),
including its exact audited refs, revisions, source evidence and limitations.
Use it as the starting point for subsequent sessions. These are engineering
workflow rules, separate from the product requirements and their stable IDs.

- Perform the full historical audit once. Future sessions inspect changes since
  the recorded revisions, including newly discovered branches. Check ancestry
  and compare document changes against each relevant parent; rewritten or
  newly discovered history may require a targeted expansion of coverage.
- Collect evidence once; read unique document changes instead of repeatedly
  reading whole files. Preserve source repository, SHA, path and working-tree
  status so the same evidence can be reused without losing its provenance.
- Define one deliverable and its acceptance criteria before starting.
- Reuse verification tied to unchanged source. Rerun checks only when changes,
  failures or unresolved concerns justify them. Keep historical results labelled
  with their actual tested revision and limits.
- For documentation changes, validate sources, links, consistency and
  preservation. For features, test affected behavior and integration seams.
  Follow the focused boundary/diff checks below when implementation changes.
- Keep unresolved questions explicit instead of expanding the investigation
  indefinitely. Reopen a question when new evidence or the selected deliverable
  requires it; do not invent a resolution to finish a checklist.
- Stop when the agreed deliverable meets its acceptance criteria.

The initial audit session ends with the completed requirements document and a
bounded feature recommendation. A later session selects one usable feature;
the populated Excel master ledger in issue #16 is the leading recommendation.
This recommendation does not authorize implementation during audit closeout.

## Known starting evidence to revalidate

The main legacy sources include `CATALOGING_REVISION_SPEC.md`,
`CATALOGING_RULES_DESIGN.md`, `SCANNER_OPERATING_RULES.md`, and the legacy
`CLAUDE.md`. Their historical versions matter, not just their current text.

The supplied original Excel workbook was found at:

`D:\case_backup_2026-08-15\1. WESLEY WHITE\0. Chronological_Ledger.xlsx`

Its eight observed event sheets were Misconduct, Master Violation Count,
NC Bar Correspondence, Law Enforcement & Agencies, Active Cases,
Cases During Suspension, Clerk Verifications and Counsel Verifications.
Preserve the original. The specification calls for an accessible working copy
named `0__Chronological_Ledger.xlsx` in the destination, retaining protected event
sheets and adding the defined catalog sheets. Verify the actual current template
path; old notes reference an unavailable H: drive. Do not publish workbook rows.

At the previous inspection, the OOP app stored catalog data in SQLite and had
ledger-path settings, but no Excel master-ledger generation. The download JSON
manifests are operational tracking, not the user's requested master workbook.
This missing functionality is tracked in
https://github.com/whensley3rd/pro-se-engine-oop/issues/16.

Existing docket handoffs in `docs/` cover pagination, worker integration,
original filing downloads, named workspaces and browser recovery. Treat them
as leads to verify against code. Current open issue references include #9
(complete workflow), #12 (original filings), #13 (pagination), #14 (worker/UI),
and #15 (a previously missed original Consent Order).

Important observed limitations:

- Attorney searches use bar numbers and can return many cases. They must not
  require a manually entered individual case number to obtain documents.
- Docket printouts and original filing documents are different deliverables.
  Existing docket PDFs must not suppress filing discovery/downloads.
- Downloads belong under `<destination>/Cases/CaseNo<case number>/CaseFiles/`,
  with durable per-case manifests, validation, resume and truthful partial reports.
- The latest recorded disk snapshot held 17 original filings and 21 docket PDFs
  across 22 case folders. That was a time-specific partial snapshot, not a
  verified total or evidence that empty folders have no accessible documents.
- Repeated `#case-events` discovery timeouts, WAF failures and browser lifecycle
  errors left collection incomplete. Narrow browser recovery changes were made
  and tested, but were not loaded into the already running application.
- Browser tools exposed no apps/tabs, so live portal selectors and complete
  collection were not verified. Recheck authorized tool availability; if still
  blocked, state it and do not invent selectors or bypass the restriction.
- Downloaded filenames currently use the portal basename plus an identity hash.
  Descriptive naming and ledger-driven folder projection are not integrated.
  The specifications place naming/projection after ledger records and review;
  do not classify from filenames or guess document categories to make names nicer.

## How to implement one requested feature after reconciliation

1. State the selected requirement IDs, concrete user-visible outcome, current
   failure and acceptance criteria. Inspect the relevant code and ownership
   before changing it. Resolve discoverable facts yourself; ask only about
   consequential ambiguities that evidence cannot settle.
2. Choose the smallest complete usable slice. Change contracts first when the
   public behavior/types require it, update production and mocks consistently,
   and wire the existing UI action through composition. Do not stop at another
   foundation-only abstraction while the requested behavior remains unusable.
3. Preserve the contract boundaries: UI renders and delegates; features return
   typed results/errors; container composes dependencies. Public feature classes
   implement their ABCs. Keep timestamps timezone-aware UTC.
4. Reuse DocketWorker for docket jobs. SQLite and Playwright resources remain
   worker-owned; Tk updates and human CAPTCHA prompts stay on the GUI thread.
   Preserve pacing, progress, cancellation, partial success and the current layout.
5. Keep originals immutable and never overwrite user files. Preserve successful
   work and durable records on failure/cancellation. Use atomic writes where
   needed and avoid a second competing ledger/job system.
6. Respect master-ledger semantics: template fidelity, controlled vocabulary,
   stable IDs, append-only history, proposals versus human-approved inventory,
   and unchanged protected event sheets. Resolve the Excel/SQLite source-of-truth
   discrepancy explicitly rather than silently treating an export as equivalent.
7. Run only tests connected to changed behavior and the necessary integration
   seams, plus boundary validation and `git diff --check`. Broaden testing only
   for a concrete affected dependency or failure. Do not repeatedly rerun
   unrelated suites or previously passing tests without a reason.
8. Verify the requested workflow at the strongest available level. Report
   automated, on-disk and live/UI results separately. State what remains
   incomplete; do not claim all files downloaded from partial discovery.
9. Update the same requirement IDs/checklist and relevant handoff/issue evidence.
   Finish with what changed, usable output location, verification and remaining
   limitations. Preserve unrelated changes and stop at the agreed session scope.
