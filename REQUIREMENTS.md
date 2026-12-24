# Requirements and implementation audit

Audit date: 2026-10-15 EDT / 2026-10-16 UTC. GitHub issue bodies and states were
read at approximately 03:19 UTC; remote refs, source, and disk evidence were
checked during this audit. This is the initial consolidated baseline requested
by [the handoff](docs/handoffs/oop-requirements-and-features-prompt.md).
R021 and directly related catalog notes have a local implementation follow-up
dated 2026-10-21 below; other rows retain their original audit scope.

Incremental refresh: 2026-10-21 UTC, requested by
[O#57](https://github.com/whensley3rd/pro-se-engine-oop/issues/57). This update
compares the recorded O main revision with the current main tip and does not
repeat the original cross-repository history audit.

The product exists to turn discovery documents, correspondence, and court
records into a traceable chronological ledger and governed document catalog.
Downloading files, recording SQLite rows, and displaying tabs are intermediate
capabilities; none establishes completion of that whole workflow.

## Scope, authority, and completion notation

- **L** means `whensley3rd/pro-se-litigation-engine`, the legacy repository.
  **O** means `whensley3rd/pro-se-engine-oop`, the OOP repository. Source labels
  below identify a repository, commit, and document path. The history register
  at the end preserves duplicate-lineage SHAs and all document-change groups.
- Requirements come from requirement-bearing prose, approved specification
  decisions, committed templates, later user handoffs, and current issue bodies.
  Code and tests are implementation evidence, not a substitute for intent.
  Examples do not authorize automatic classifications, invented case facts,
  fixed exhibit letters, or copying example rules into the user's library.
- The later cataloging specifications explicitly replace parts of the original
  all-in-one intake design. O's `PROMPTS.md` explicitly carries the litigation
  rules forward. No reviewed requirement document authorizes replacing the
  authoritative Excel ledger with SQLite. Conflicts without an explicit
  resolution remain unresolved below.
- `[x]` means the **narrow local behavior described in that row** has production
  wiring and relevant acceptance evidence. `[ ]` means partial, missing, or
  unverified. Local completion does not assert live court, Gmail, SMTP, Excel,
  installer, or whole-workflow acceptance. Retired/superseded designs are never
  checked as completed features.
- Deferred work remains active with a deferred delivery scope unless explicitly
  retired. An old issue being closed does not establish that its OOP port works.
  Deleting prose, changing storage in code, or a later commit timestamp alone
  does not retire a requirement.

At the initial audit, this document was the only application deliverable. That
session changed no feature, database, workbook, browser, shared workflow/template,
Git ref, issue, or running application. Existing uncommitted pagination, worker,
workspace, download, UI, and State-control work was part of that audit snapshot.

## History coverage

Repository roots:

- O working checkout: `C:/Users/hensl/Documents/GitHub/pro-se-engine-oop`,
  `main` at `9473c09311099a7e4397176b7777d17c4d25cf85`.
- L: `C:/Users/hensl/Documents/GitHub/pro-se-litigation-engine`, `main` at
  `c1b336b6c62817299ba78cedf982075ea48e7e01`. Its only observed working-tree
  modification was `.claude/settings.local.json`; it was preserved and its
  contents were not used as product requirements.
- O preservation/preparation clone:
  `C:/Users/hensl/Documents/GitHub/pro-se-engine-oop-template-dev-20261015-225944`.
  It supplies the remote backup checkpoint `172967881fad167d5da9121bc325ff6b74866e0b`
  missing from the working checkout's remote-tracking refs, and local preparation
  tip `8c51fb662eab49e3b0806e50bf126a8dbcc9e846`.

Both application histories are non-shallow. All local branches, remote-tracking
refs, tags, and current advertised remote refs were enumerated. There were no
local or advertised tags. All eight O pull-request heads and all three L
pull-request heads are already ancestors of the audited histories. No object
was reported missing by `rev-list --all --missing=print --objects` in the two
working repositories; the extra O checkpoint/preparation objects were read
successfully in the independent clone.

The audit traversed **217 L commits** from root
`cab6d42ac4b53a02d9ad1ab83b744d783999a6bb` and **60 O commits** from root
`6c7fa6cff9d9d142ec16b8285ace028570a12d80`: the working checkout's 58 commits,
the backup checkpoint, and the preparation commit. No date cutoff or
first-parent-only traversal was used. Every commit's documentation tree was
compared with **each parent**, including 50 L merges and 20 O merges. None
introduced a documentation blob different from all parents; divergent parent
documents were resolved by taking an existing parent version or absence.

Candidate discovery covered every historical path, including Markdown, CSV,
YAML, text, workbook paths, templates, `.claude/commands/`, `.claude/skills/`,
case scaffolds, archived designs, reference notes, and dependency/legal notices.
The documentation snapshot inventory contained 81 L paths / 138 unique blobs
and 23 O paths / 36 unique blobs. Those counts include non-product material
screened out below. Renames/moves were traced by blob identity and per-parent
path changes, rather than by the current filenames alone.

Coverage limits: unreachable/deleted refs, unadvertised remote objects, prior
history removed by credential/log purges, and private unrecorded conversations
cannot be reconstructed from these refs. L's `SECURITY-REVIEW.md` documents a
history rewrite: old and rewritten lineages are both reachable locally and
were compared without reproducing sensitive log/credential contents. Their
identical document transitions are aliases, not later reversals. The parked
event-tagger PoC is branch-only; the offline template-preparation branch is
also separate from the working application's main lineage. Neither silently
adds an adopted production feature.

The shared engineering template was also located read-only at
`C:/Users/hensl/Documents/GitHub/ai-template/ai-template-oop`, local `main` tip
`8b32bd31c5e7c3c8bf3621230e7947fb1d388953` (ahead of its cached origin by five
commits, with an existing staged plan deletion preserved). Its current README,
CLAUDE/PROMPTS and Windows quickstart describe separate bounded operator/pilot
work. The application-preparation clone deliberately pins its eight offline
packet files to template revision `63b9e5f34d9c1a9e6726014de57607754147123e`.
Neither the donor's pilot receipt/budgets nor an old donor handoff activates
this application. The preparation clone's AGENTS/VERIFICATION guidance calls
for affected tests and documentation-only instruction/link review. No shared
template edit, migration, paid execution, integration or relaunch was performed.

### Incremental O main coverage (2026-10-21)

The recorded O baseline `9473c09311099a7e4397176b7777d17c4d25cf85` is an
ancestor of the fetched `origin/main` tip
`dcdc01d3191cfb711aab5858cc8438fa801e9ce3`. The task checkout began shallow;
main's reachable history was fetched before comparing the post-baseline changes.
This targeted refresh uses merged O mainline changes and the current issue
bodies as evidence; it does not redo the legacy-repository audit or treat
unmerged issue/PR proposals as implemented requirements.

## Source register

Each label below refers to the named files **at that commit**, not their current
working-tree text. The final history register also records equivalent SHAs on
the parallel legacy lineage.

| Source | Commit and requirement-bearing paths | Substantive meaning |
|---|---|---|
| L00 | [cab6d42](https://github.com/whensley3rd/pro-se-litigation-engine/commit/cab6d42ac4b53a02d9ad1ab83b744d783999a6bb), `README.md` | Original mission: maintain a chronological ledger from documents, email/text, and public court records. |
| L01 | [1198589](https://github.com/whensley3rd/pro-se-litigation-engine/commit/1198589568c5f4426899e16d6cc369132609899d), `CLAUDE.md`, `BOOTSTRAP.md`, `.claude/commands/*.md`, `.claude/skills/*/SKILL.md`, `templates/**/*.md`, `cases/_TEMPLATE/README.md`, `reference/README.md` | Original operator workflows, per-case event workbook, provenance, drafting/research/review controls, correspondence, deadlines, exhibits, and case scaffolding. |
| L02 | [bb687a6](https://github.com/whensley3rd/pro-se-litigation-engine/commit/bb687a62635256e32b555d77f88b235106e332a3), `CATALOGING_REVISION_SPEC.md`, `CLAUDE.md` | Introduces master-ledger phases, content-blind intake, stable IDs, vocabulary, privilege, reversible cataloging, and ledger-derived projection. Initially permits direct Phase-3 inventory and proposed splits, with a 0.7 confidence default. Explicitly distinguishes catalog master and per-case litigation ledgers pending reconciliation. |
| L03 | [4a34da3](https://github.com/whensley3rd/pro-se-litigation-engine/commit/4a34da3f1211512311de88b8aab0f91592bc4a75), `CATALOGING_RULES_DESIGN.md`, `CATALOGING_RULES_DESIGN_v2.md`, `SCANNER_OPERATING_RULES.md` | Coexisting design variants: the unsuffixed design has case-scoped registry and substring defaults; the suffixed design moves toward a global typed registry. Both are historical evidence, not interchangeable current specifications. |
| L04 | [e47ac76](https://github.com/whensley3rd/pro-se-litigation-engine/commit/e47ac76ac604748dbebc4008ec916376b3448657), `CATALOGING_REVISION_SPEC.md`, `CATALOGING_RULES_DESIGN.md`, `SCANNER_OPERATING_RULES.md`, `CLAUDE.md`, `LESSONS_LEARNED.md`, `CLAUDE_CODE_REVISION_SPEC.md`, `LESSON_L14_auto_classification.md`, `REPO_MIGRATION_NOTES.md` | Canonical rewrite: human-authored vocabulary/registry/rules; anchor classes; word-boundary defaults; proposals versus promotion; pause/OCR contract; immutable originals/protected sheets; global registry; versioned case rules; deferred splits/dedup/projection. Superseded design filename disappears; intent is explained by the rewrite and migration notes. |
| L05 | [a4a02cb](https://github.com/whensley3rd/pro-se-litigation-engine/commit/a4a02cb15dbfa4b50c84dabf3ceaba7365ed5533), `README.md`, `old/migrations/REPO_MIGRATION_NOTES_2026-05-04.md`, `old/superseded_designs/CLAUDE_CODE_REVISION_SPEC_2026-05-04.md`, `old/superseded_designs/LESSON_L14_auto_classification_2026-05-04.md` | Archives/moves migration and duplicate operating documents; does not retire the catalog requirements. README remains sparse. |
| L06 | [4e3fb5b](https://github.com/whensley3rd/pro-se-litigation-engine/commit/4e3fb5ba87110963f281f9dc6824455040dc1218), `docs/spec_gate/{01_conformance_diff,02_migration_plan,03_vocabulary_draft,04_doc_type_registry_draft,README}.md`, vocabulary CSV | Four review artifacts; migrate files rather than trusting old classifications; dry-run backfill, backups, legacy-label mapping, and explicit open decisions. |
| L07 | [c30bafc](https://github.com/whensley3rd/pro-se-litigation-engine/commit/c30bafc493ef9f8e1d383968969ca4d5b0221986), `docs/spec_gate/*` | Records recovered H: ledger/corpora and ledger-derived issue/custodian vocabulary. Historical availability is not a current path guarantee. |
| L08 | [f3096e4](https://github.com/whensley3rd/pro-se-litigation-engine/commit/f3096e42799ed65483e0215c510ab9d7e7103197), `docs/spec_gate/02_migration_plan.md`, `docs/spec_gate/README.md` | Owner chooses the 730-file tree first, 4,284-file organized tree later as a separate batch. The former actually includes 728 PDFs and 2 CSVs. |
| L09 | [0a41874](https://github.com/whensley3rd/pro-se-litigation-engine/commit/0a4187495c1b5a11926f2ca204abf1eea767efc1), `reference/portal/README.md`, root `CLAUDE.md`, `reference/README.md` | Saved portal evidence and prohibition on guessing selectors/behavior. |
| L10 | [6bb5faa](https://github.com/whensley3rd/pro-se-litigation-engine/commit/6bb5faa1891ae0afcd48f39944b6bc4df65ecb79), `README.md` | Windows packaging, first-run/setup/Chrome and frozen-build release instructions; implementation descriptions require separate acceptance. |
| L11 | [e8930b5](https://github.com/whensley3rd/pro-se-litigation-engine/commit/e8930b5526508825bc7055fcc623fc7f953363cc), `cases/_TEMPLATE/{README,rules/README}.md`, `cases/20-CVD-6144/{CLAUDE,rules/README}.md` | Template-based workspace/rule scaffolding; case facts are context, not global defaults. |
| L12 | [6fe9760](https://github.com/whensley3rd/pro-se-litigation-engine/commit/6fe9760ed8de19ddc9a8676d814f0be01a579dc1), `reference/portal/README.md` | Owner-reported successful party/case birth-date searches and bar searches after clearing stale fields; date-only birth-date mode untested. Evidence, not fresh OOP acceptance. |
| L13 | [e39714e](https://github.com/whensley3rd/pro-se-litigation-engine/commit/e39714e6516d265d3a8ad4134b290d9f74fc2b17), `README.md` | Gmail OAuth setup instructions; placeholder credential sample is not permission to publish secrets. |
| L14 | [8308b2d](https://github.com/whensley3rd/pro-se-litigation-engine/commit/8308b2db1562037dce3f10d2acd1bc34407145c1), `reference/portal/README.md` | Every person's nested case pager must be traversed; outer-party paging and global cap remain unknown in saved source. |
| L15 | [9ca5d3f](https://github.com/whensley3rd/pro-se-litigation-engine/commit/9ca5d3fb2a61245634f8e88de6baae04429fe80c), master/scanner specs, `CLAUDE.md`, `docs/spec_gate/*` | `text_doc`; display-order names; original versus working ledger filename; direction as per-type enum; blank forms excluded, `public_record`/production folded by content, `case_event` dropped, W-2 entry deferred to a pause. |
| L16 | [5a45381](https://github.com/whensley3rd/pro-se-litigation-engine/commit/5a4538198f5addbfc0bbb4796ed4fe61f6bde18c), `CATALOGING_RULES_DESIGN.md`, `CLAUDE.md`, spec-gate plan/README | Canonical NC case number with aliases; different county code remains a different case. |
| L17 | [840b1ca](https://github.com/whensley3rd/pro-se-litigation-engine/commit/840b1cafe7df026ed52b557f92aca29e3e8fe2da), master/design specs, spec-gate documents/CSV | Filed-stamp anchor; shared enum references; optional draft author; positive draft marker; scheduled/proceeding date bases; `parent_doc_id`; amounts remain strings; lower_snake_case parties/sentinel; 0.85 default; `.msg` routing; original-path-only migration hint; committed schema baseline. |
| L18 | [0493762](https://github.com/whensley3rd/pro-se-litigation-engine/commit/04937623f273070e708d421211df0b3db9612df2), `docs/spec_gate/README.md`, `registry_review/*` | Records owner approval of the four-artifact gate and four initial registry drafts. Approval of the gate is distinct from approval of each registry shape. |
| L19 | [fe6ce7a](https://github.com/whensley3rd/pro-se-litigation-engine/commit/fe6ce7a6cf1ce731c47d02ef4fa2b55b2976d8bd), `app/doc_types/*.yaml`, `docs/spec_gate/registry_review/*` | Moves four owner-approved registry entries into the program; does not adopt the entire illustrative starter list. |
| L20 | [ce67bcc](https://github.com/whensley3rd/pro-se-litigation-engine/commit/ce67bcc71e5bc66c915116e09bd1eb7b63385634), `README.md` | Documents classifier CLI/proposals-only flow; implementation status rather than relaxation of the governing specs. |
| L21 | [465290d](https://github.com/whensley3rd/pro-se-litigation-engine/commit/465290da96b77531373ee850f10a46f7d24368dc), `README.md`; [fbf5386](https://github.com/whensley3rd/pro-se-litigation-engine/commit/fbf5386a73aec2faa6e54275aa9a4230eb69755d), `README.md`, `packaging/THIRD-PARTY-NOTICES.txt` | First-build fixes; bundled Tesseract/Ghostscript replace earlier winget-only description. Clean-machine and release acceptance remain separate. |
| L22 | [850ba38](https://github.com/whensley3rd/pro-se-litigation-engine/commit/850ba3807b09c09bdf0e6125bdc247eb3a64adbc), `README.md`, third-party/font notices | Describes legacy theme/font overhaul. No explicit requirement to reproduce those exact visual choices in Tk was found. |
| L23 | [ec6a32c](https://github.com/whensley3rd/pro-se-litigation-engine/commit/ec6a32ccc444b9da11604167a9a748de06fc7f17) and [d78a96f](https://github.com/whensley3rd/pro-se-litigation-engine/commit/d78a96f985934221c953239467986c22da9db2d5), `SECURITY-REVIEW.md` | Historical case-data/log exposure findings, rewrite provenance, secret/data exclusion, and remaining history-scan recommendation. Not a current OOP security certification. |
| L24 | [5704e01](https://github.com/whensley3rd/pro-se-litigation-engine/commit/5704e01436ff057dff940a2a3e431bff671677c7), design/scanner specs, `CLAUDE.md`, `LESSONS_LEARNED.md`, `docs/assistant_instructions/*.md`, migration plan | Explicitly re-admits click-to-identify solely as human draft-rule input, self-tested, dry-run, then activated; fingerprint learning/automatic reuse stays retired. Old anchor sets are archived, not converted into rules. |
| L25 | [d553a6b](https://github.com/whensley3rd/pro-se-litigation-engine/commit/d553a6b9fd752eb4b45cc3b2eba167a0d7b67f5b), `CLAUDE.md`, `docs/assistant_instructions/*.md` | Corrects a case-specific defendant name. No permission to use that value as a global application default. |
| O00 | [6c7fa6c](https://github.com/whensley3rd/pro-se-engine-oop/commit/6c7fa6cff9d9d142ec16b8285ace028570a12d80), `README.md`, `CLAUDE.md`, `PROMPTS.md` | Contract-first application template, login shell, DI and session-role engineering instructions; demonstration features are examples. |
| O01 | [ce44434](https://github.com/whensley3rd/pro-se-engine-oop/commit/ce44434470db21dc6b4c3639b8181b3d138e4743), `README.md` | Catalog, docket, mail, notification contract surface described. Contracts alone are not fulfilled workflows. |
| O02 | [890f78b](https://github.com/whensley3rd/pro-se-engine-oop/commit/890f78bccc57a4c9c2d1091735b59becebfd5db4), `PROMPTS.md` | Explicit port scope and carry-forward of immutable originals, content-blind intake, no filename classification, human rules/promotion; no mail-time classification. |
| O03 | [f8f39e8](https://github.com/whensley3rd/pro-se-engine-oop/commit/f8f39e8e1dd7fec0ba02d57f4c4881639ea30cf6), [02438dd](https://github.com/whensley3rd/pro-se-engine-oop/commit/02438ddaabf3648ac6041520251ef82e455535a2), `README.md` | Adds screens and ordered pause dialog; later preserves pause payloads per run. Initially described mocks, not complete production integration. |
| O04 | [16c0ad6](https://github.com/whensley3rd/pro-se-engine-oop/commit/16c0ad6432b2dbdee42e676245ae51dd1a8d54c6), `README.md`; [78472cc](https://github.com/whensley3rd/pro-se-engine-oop/commit/78472cc8d621af3cfc6f89c34f3adce6fbf021ff), `PROMPTS.md` | Forms, schedule, setup and SMTP-settings-screen scopes. Scheduler needs a caller to poll; notifier configuration UI is explicitly requested as session K. |
| O05 | [75e3662](https://github.com/whensley3rd/pro-se-engine-oop/commit/75e36629752be47bf45737c88070b3b8af115191), `README.md`, `CLAUDE.md` | Initial production wiring, CLI paths and notification decorator; temporary absent services described, not permanently waived. |
| O06 | [2876671](https://github.com/whensley3rd/pro-se-engine-oop/commit/287667163d136b00e15dae4d266c8a1c5658b701), `data/doc_types/*.yaml`, `data/vocabulary.csv` | OOP starter registry/vocabulary data; SQLite implementation choice does not amend Excel/YAML source requirements. |
| O07 | [e840197](https://github.com/whensley3rd/pro-se-engine-oop/commit/e840197b056cf2ad9ca633d12d5c474ce858ab7e), `README.md`, merged by [9473c09](https://github.com/whensley3rd/pro-se-engine-oop/commit/9473c09311099a7e4397176b7777d17c4d25cf85) | All nine subsystem tabs now have production services; full document workflow still requires #9 acceptance. |
| O08 | [1729678](https://github.com/whensley3rd/pro-se-engine-oop/commit/172967881fad167d5da9121bc325ff6b74866e0b), `README.md`, `docs/docket-*.md`, `docs/issues/*.md`, `docs/prompts/claude-pacer-assessment.txt` | Preservation commit captures work still uncommitted in this checkout: filings, pagination, worker, recovery, named workspaces, ledger issue and federal assessment prompt. Not merged into working `main`. Individual earlier handoffs lack their own precise commit/run revision. |
| O09 | `8c51fb662eab49e3b0806e50bf126a8dbcc9e846`, independent preparation clone: `AGENTS.md`, `docs/template-adoption/{README,VERIFICATION}.md` | Offline template preparation only. Its records do not activate a workflow or establish deployment/live acceptance. Latest focused-test instructions are relevant guidance; no app feature requirements are inferred from packet tooling. |
| O10 | O main from [9473c09](https://github.com/whensley3rd/pro-se-engine-oop/commit/9473c09311099a7e4397176b7777d17c4d25cf85) through [dcdc01d](https://github.com/whensley3rd/pro-se-engine-oop/commit/dcdc01d3191cfb711aab5858cc8438fa801e9ce3); merged [PR #18](https://github.com/whensley3rd/pro-se-engine-oop/pull/18), [PR #24](https://github.com/whensley3rd/pro-se-engine-oop/pull/24), [PR #34](https://github.com/whensley3rd/pro-se-engine-oop/pull/34), [PR #40](https://github.com/whensley3rd/pro-se-engine-oop/pull/40), [PR #42](https://github.com/whensley3rd/pro-se-engine-oop/pull/42), [4f663f2](https://github.com/whensley3rd/pro-se-engine-oop/commit/4f663f289fcd35d9b2b2284c6fbdc058a6bf6713), [d6beba3](https://github.com/whensley3rd/pro-se-engine-oop/commit/d6beba3dcc00accad9d4bc61b834d77e1fbaea07), [736da61](https://github.com/whensley3rd/pro-se-engine-oop/commit/736da610081d5255fdb7a2c39f77ca183736db8e), [01e973a](https://github.com/whensley3rd/pro-se-engine-oop/commit/01e973add725d144ff149f5f05d94e2a7afe8a5a), [b46c812](https://github.com/whensley3rd/pro-se-engine-oop/commit/b46c8124e286b078554efcc04d5329b2379b2a8c), [dcdc01d](https://github.com/whensley3rd/pro-se-engine-oop/commit/dcdc01d3191cfb711aab5858cc8438fa801e9ce3), `src/features/`, `src/ui/`, `src/container/`, `docs/docket-case-files.md` | Incremental production/evidence changes: docket worker, pagination, filings and corrected case-tree layout; later polling for due schedules; normalizer, notifier and mail fixes. The linked PR reports and O#57's live counts are attributed below by scope and date; they do not establish whole-workflow or current live acceptance. |
| U01 | [current handoff](docs/handoffs/oop-requirements-and-features-prompt.md), uncommitted here and absent from O08 | Directly requested audit scope, preservation rules, original workbook location, source-of-truth discrepancy, focused feature/test workflow, and stop after audit when no implementation task is supplied. |

Contract docstrings were also inspected as interface/acceptance evolution,
including changes in commits without Markdown edits. They clarify the ported
behavior; they are not independent proof of historical owner approval or of
working production integration.

| Interface source | Relevant evolution |
|---|---|
| [3acc296](https://github.com/whensley3rd/pro-se-engine-oop/commit/3acc2969f2237da41c16f38240535a42ae8e436e), `contracts/cases.py`, `contracts/normalize.py` | Adds configured workspace path, unsupported-file counts as a separate bucket, and extracted archive-member path provenance (R005/R013). |
| [1b0f9a5](https://github.com/whensley3rd/pro-se-engine-oop/commit/1b0f9a598d3a9d34ca9b769b10bffe1268a2c6db), `contracts/forms.py`; [9c83c3d](https://github.com/whensley3rd/pro-se-engine-oop/commit/9c83c3d614199e355d999aac39eefd60992480bf), same path | Introduces forms/reference-only downloads, no overwrite and per-item failure behavior; clarifies exact county-name validation applies to both listings while a valid county is ignored for statewide AOC forms (R045). |
| [11faf24](https://github.com/whensley3rd/pro-se-engine-oop/commit/11faf247704c233a6413fdec016557a0d3f618f1), `contracts/schedule.py` | Introduces caller-polled, per-case, randomized due-time policy, creation-order searches and partial batch history; notification stays outside the scheduler (R042/R043). |
| [406d67b](https://github.com/whensley3rd/pro-se-engine-oop/commit/406d67b7cbc0a1aa746c64394cd501318c45bd50), `contracts/diagnostics.py` | Introduces sessionless machine-status checks; ordinary probe/database failures are results rather than exceptions (R046). |
| [ee9360a](https://github.com/whensley3rd/pro-se-engine-oop/commit/ee9360a36e9c2858c9b99330985c70a4a399b5ac), `contracts/docket.py` | Changes optional first name to both party names; validates portal status label/code case-insensitively; fixes raw change/event JSON/ISO-date semantics; replaces byte-equality/changed-docket version detection with skipping any existing docket PDF and explicit non-overwrite paths (R032/R033/R036). O08 later makes filing dates optional outside date mode, permits one-sided bounds and adds independent filing downloads. |

## Current checklist

Evidence codes E01-E12 are expanded below with production/UI/test locations and
verification limits. Issue states are dated in the initial-audit and later-issue
sections; links do not imply an open issue is implemented. Stable IDs R001-R059
should be retained in later sessions.

| ID | Current requirement | Lifecycle | OOP completion | Evidence / exact remaining behavior | Related issue |
|---|---|---|---|---|---|
| R001 | Produce a governed, traceable chronological-ledger document workflow. | active | [ ] Partial | E01-E12 cover pieces; no complete production operator run through workbook/review/history. | [O#9](https://github.com/whensley3rd/pro-se-engine-oop/issues/9), [O#16](https://github.com/whensley3rd/pro-se-engine-oop/issues/16) |
| R002 | Register/login/logout and validate sessions across case services. | active | [x] Local | E01: production builder, auth UI and contract/wiring evidence; no external identity service implied. | O#9 |
| R003 | Create/select NC cases with canonical case identity and documented alias matching. | active | [ ] Partial | E01: case UI/parser/matching work locally; parser preserves a missing county and create_case has no alias-to-existing-case lookup. Reconciliation of short versus county-qualified registry identities remains unverified; additional jurisdictions excluded. | [O#10](https://github.com/whensley3rd/pro-se-engine-oop/issues/10) |
| R004 | Create named attorney-search workspaces without an individual case number; preserve existing case records/paths. | active | [x] Local | E02: UI and transactional old-schema migration tested, including worker reopen. Live portal collection belongs to R034-R038. | [O#12](https://github.com/whensley3rd/pro-se-engine-oop/issues/12) |
| R005 | Expose/persist eight template variables, thresholds, workspace and original/working-ledger paths. | active | [ ] Partial | Tk Case settings now edits the eight variables, confidence/OCR thresholds, first-pages window and ledger paths through CaseRegistry; saves preserve the workspace path. Tests in `tests/test_ui.py` and `tests/test_wiring.py` cover validation, case switching, production restart persistence and classifier gating. O#46 requested the editor; workspace-path editing and the filename-projection-template setting remain absent. | O#9, O#16, [O#46](https://github.com/whensley3rd/pro-se-engine-oop/issues/46), [L#3](https://github.com/whensley3rd/pro-se-litigation-engine/issues/3) |
| R006 | Preserve source originals, protected user files, successful work and provenance on failure/cancellation. | active | [ ] Partial | E03/E07 verify specific local paths; whole workflow, workbook saves and all original-format import semantics remain unaccepted. | O#9, O#12, O#16 |
| R007 | Create accessible `<destination>/0__Chronological_Ledger.xlsx` from the supplied original; preserve its eight event sheets, formatting, formulas and data. | active | [ ] Missing | E08: original located; no production workbook service or output in current destination. | O#16 |
| R008 | Populate catalog sheets and explicitly retain Excel's authoritative relationship to SQLite. | active | [ ] Missing | E04/E08: catalog is SQLite, vocabulary starts in CSV, path settings are inert for workbook I/O. Excel authority is required; implementation reconciliation remains unresolved and an export cannot silently be called equivalent. | O#16, [L#8](https://github.com/whensley3rd/pro-se-litigation-engine/issues/8), [L#29](https://github.com/whensley3rd/pro-se-litigation-engine/issues/29) |
| R009 | Atomic, idempotent, resumable workbook updates with stable IDs, preserved user edits, truthful partial reporting and a returned workbook path. | active | [ ] Missing | E08: no workbook implementation, locked/invalid-template handling, interruption recovery or download-to-ledger reconciliation. | O#16 |
| R010 | Content-blind intake records physical-file provenance/hash/medium/OCR metadata, without type/date/relevance guesses. | active | [x] Local | E03: production Intake screen/service and synthetic acceptance evidence; authoritative workbook output is separately missing in R008. O#44 is exploration only and does not change the content-blind requirement or retire H004. | O#9, [O#44](https://github.com/whensley3rd/pro-se-engine-oop/issues/44), [L#27](https://github.com/whensley3rd/pro-se-litigation-engine/issues/27) |
| R011 | File/document/proposal IDs survive reruns, moves, renames and future split/merge operations; preserve distinct provenance. | active | [ ] Partial | E03/E04: same-path intake reruns retain IDs; uniqueness uses `(case_id, sha256, original_path)`, so moving a file creates another identity. No complete move/split/merge reconciliation. | O#9, [L#28](https://github.com/whensley3rd/pro-se-litigation-engine/issues/28) |
| R012 | Route media independently; defer unsupported media and support the agreed first-release text/PDF scope. | active | [x] Local | 2026-12-24: owner set the first release to text documents and PDFs; intake queues both and the classifier reads them, other media are deferred. Earlier audit: E03/E04: PDF/text queued, images/audio/video/native exports deferred; master spec includes text docs while design scope says PDFs only. Screenshot/photo/audio-specific review/pairing is incomplete. | O#9, L#27 |
| R013 | Normalize copies through flattening/archive extraction/conversion/OCR with a durable manifest, progress, cancellation and explicit tool/unsupported-file errors. | active | [ ] Partial | E03: production flow and focused tests exist; merged #65/#66 add parallel image conversion, tool-path discovery, SQLite worker pragmas and abort-placeholder cleanup. Full normalize-to-intake-to-classify identity, office-file text extraction, byte-based progress and real tool acceptance remain open. | O#9, [O#51](https://github.com/whensley3rd/pro-se-engine-oop/issues/51) |
| R014 | Controlled vocabulary validates every governed write; deprecated values stay readable but are rejected for new writes; edits are human-controlled/logged. | active | [ ] Partial | E04: CSV seed plus SQLite validation services exist; no workbook authority, vocabulary UI, or guided logged bulk rename. O#47 records owner decisions still requiring confirmation against current seed data. | O#16, [O#47](https://github.com/whensley3rd/pro-se-engine-oop/issues/47), [L#9](https://github.com/whensley3rd/pro-se-litigation-engine/issues/9) |
| R015 | Global human-authored typed registry; validate field shapes, anchor minima, enums and defaults; add types only by reviewed authoring. | active | [ ] Partial | E04: four approved starter types load; missing authoring surface and complete operator path. Illustrative starter list is not 38 automatically approved schemas. O#47 requests confirmation of owner-approved registry fields and defaults; O#45 requests a separate click-authoring workflow. | O#9, [O#45](https://github.com/whensley3rd/pro-se-engine-oop/issues/45), [O#47](https://github.com/whensley3rd/pro-se-engine-oop/issues/47), [L#5](https://github.com/whensley3rd/pro-se-litigation-engine/issues/5) |
| R016 | Case-specific versioned human rules, draft/dry-run/activate/retire, prior versions retained, no learning. | active | [x] Local | 2026-12-24: owner chose YAML; one file per version per case, hand-added versions are read, the `Rules` sheet is a listing. Earlier audit: E04: backend uses SQLite rule versions instead of required YAML library. 2026-10-21: R021 adds pause-time click authoring with enforced exact-version dry-run/activation; the separate manual-authoring API still does not enforce dry-run. Storage divergence remains unresolved. | O#9, [O#45](https://github.com/whensley3rd/pro-se-engine-oop/issues/45), L#29 |
| R017 | Deterministic exactly-one-rule matching; 1-6 AND anchors, forbidden terms, first-page window, word boundaries, template/case variants and typed extraction. | active | [ ] Partial | E04: backend/contract tests cover matching; governed operator rule setup is inaccessible. Numerical confidence default persists but has no demonstrated effect in matching. O#47's 0.85 and registry decisions remain confirmation items, not newly verified behavior. | O#9, [O#47](https://github.com/whensley3rd/pro-se-engine-oop/issues/47) |
| R018 | OCR quality gate distinguishes OCR problems from unknowns; apply configured thresholds before matching. | active | [x] Local | 2026-12-24: owner chose to queue OCR problems; the run records an `ocr_problem` proposal for review and goes on. Earlier audit: E03/E04: gate metadata and explicit-file pause exist; normal Start run selects only QUEUED rows, excluding OCR_PROBLEM rows. No complete operator OCR queue; pause/continue contradiction remains. | [L#31](https://github.com/whensley3rd/pro-se-litigation-engine/issues/31), O#9 |
| R019 | Pause visibly on unknown/high-risk conflict; show ordered text/diagnostics; wait for human Skip/Reload/Abort. | active | [ ] Partial | E04/E05: production dialog/wiring and tests exist. New-case settings/rule workflow and real corpus acceptance still block a usable complete cycle. | O#9 |
| R020 | Reload backfills prior unknowns; cancellation preserves proposals; resume rechecks the unresolved file, including after restart. | active | [ ] Partial | E04/E05: aborted-run resume/backfill backend tested. `Classifier.pending_pause` reconstructs a PAUSED run's payload from SQLite-backed run state; reopened Tk screens fetch it for Skip/Reload/Abort. Restart-service and reopened-screen regressions cover all three choices; real corpus acceptance remains unverified. O#55 requested the persisted payload and restart UI. | O#9, [O#55](https://github.com/whensley3rd/pro-se-engine-oop/issues/55) |
| R021 | Click-assisted authoring captures only human-selected text/field/anchor class into a self-tested draft, then dry-run and human activation. | active | [x] Local | 2026-10-21 follow-up: `RuleAuthoring`, production/mock services and the pause-time PDF editor implement selection, extractor self-tests, editable drafts, exact-version dry-run/activation and `rule_authored_click`. `tests/test_contract_rule_authoring.py`, `tests/test_rule_authoring_feature.py` and `tests/test_ui_rule_authoring.py` cover the local flow, including real modal UI tests. No fingerprint storage or learning; O#44's exploration does not restore auto-learning. Real-corpus acceptance and R016's storage decision remain separate. | O#9, [O#44](https://github.com/whensley3rd/pro-se-engine-oop/issues/44), [O#45](https://github.com/whensley3rd/pro-se-engine-oop/issues/45), L#29 |
| R022 | Classifier writes complete, append-only proposal provenance and never directly writes confirmed inventory. | active | [ ] Partial | E04: separate SQL proposal/inventory writers and typed metadata exist; full workbook schema, archived-run semantics and operator acceptance remain open. O#47 asks to confirm `parent_doc_id` and related seeded decisions. | O#9, O#16, [O#47](https://github.com/whensley3rd/pro-se-engine-oop/issues/47) |
| R023 | Human cluster/subgroup review with representative excerpts, extractor rates, approve/edit/reject/subset decisions and confirmed promotion. | active | [ ] Partial | E05: per-proposal promotion/rejection UI works in local evidence; no cluster/subgroup actions, samples/rates tree or complete validation of all overridden required fields. O#56 holds grouped review; O#44 exploration may inform but does not decide that workflow. | O#9, [O#44](https://github.com/whensley3rd/pro-se-engine-oop/issues/44), [O#56](https://github.com/whensley3rd/pro-se-engine-oop/issues/56), L#8 |
| R024 | Append-only auditable decisions with actor/time/reason, prior meanings retained and reversible classifications. | active | [ ] Partial | E04/E05: SQLite log/listing exists; no workbook log, complete demotion/reclassification history, or crash-atomic promotion-plus-log acceptance. | O#9, O#16 |
| R025 | Bulk recatalog dry-run, reasoned writes and undo by decision-log range. | active | [x] Local | 2026-12-24: `InventoryEditor` previews, commits (reason required) and undoes by log range; Recatalog tab; `tests/test_contract_recatalog.py` on mock and production. | O#9, O#16, [O#56](https://github.com/whensley3rd/pro-se-engine-oop/issues/56) |
| R026 | Model logical documents with parent/page ranges; detect combined PDFs and surface review markers; actual splitting remains deferred. | active | [ ] Partial | E04: aggregate combined-PDF flag and placeholder ancestry fields; per-page markers, proposed split/merge workflow and Excerpt_Map absent. Splitting is deferred, not retired. | O#9, O#16 |
| R027 | Future normalized-text dedup/family linking retains all provenance, canonical selection and distinct logical document identities. | active | [ ] Deferred/missing | E04: promoted `content_hash` is raw file SHA-256; `document_family_id` is a proposal cluster, not near-duplicate grouping. | O#9 |
| R028 | Privilege/sensitivity flags before downstream output, explicit confirmation for non-private projections, no privileged text in decision logs. | unresolved | [ ] Partial | E04: type/rule defaults and overrides only; no broad SSN/minor/medical detector or projection gate. Master requires detection while design defers detection beyond defaults. | O#9, L#27 |
| R029 | Descriptive filenames and regenerable multiple folder projections derive from reviewed ledger fields/config; canonical files are not moved. | active | [ ] Deferred/missing | E07/E08: portal basename plus identity hash is safe download naming, not ledger-driven semantic naming/projection. | O#16, O#9 |
| R030 | Per-phase/run random audit samples produce a human review report. | active | [x] Local | 2026-12-24: `AuditSampler` draws seeded random records per phase and writes a CSV report; Audit tab; `tests/test_contract_grouped_audit.py`. | O#9, [O#56](https://github.com/whensley3rd/pro-se-engine-oop/issues/56) |
| R031 | Dry-run-default backfill/migration preserves old records, backs up data/settings, re-intakes files without trusting old classifications. | active | [ ] Partial | A dry-run-first CLI now validates an operator-selected all-PDF tree (730 files by default), exports pre-run database/settings backups, and performs content-blind intake only. Runtime acceptance against the confirmed 730-file corpus remains pending; O#47 records the 730-file first batch and 4,284-file second batch. See `docs/legacy-corpus-backfill.md`. | [O#47](https://github.com/whensley3rd/pro-se-engine-oop/issues/47), [O#48](https://github.com/whensley3rd/pro-se-engine-oop/issues/48), [L#28](https://github.com/whensley3rd/pro-se-litigation-engine/issues/28), L#7, O#9 |
| R032 | Save/run supported attorney-bar, case-number, both-party-name and date searches; retain run history and change detection. | active | [ ] Local implementation, live pending | E06/E07: services/screens wired; O#57 records live Bannon/Lee counts for scoped queries, not acceptance of every search mode, history/change detection or the whole workflow. Party role is a tracking label, not a portal filter. | O#9, [L#23](https://github.com/whensley3rd/pro-se-litigation-engine/issues/23) |
| R033 | Validated optional filing-date bounds; supported birth-date filters only; clear stale form state and report portal validation accurately. | active | [ ] Local implementation, live pending | E06: DOB is limited to party/case modes; date-only DOB remains unverified and attorney DOB is rejected. OOP clears managed search fields and distinguishes portal validation errors, explicit zero matches and result timeouts; PR #82 adds validation-summary logging and screenshots. Tests cover these local behaviors, not live portal acceptance. Historical owner results are separately attributed. | [O#49](https://github.com/whensley3rd/pro-se-engine-oop/issues/49), [L#21](https://github.com/whensley3rd/pro-se-litigation-engine/issues/21), L#23 |
| R034 | Traverse every outer party/inner case page; scope counts correctly, deduplicate cases and preserve partial results without a false baseline. | active | [ ] Local implementation, live pending | E06/E07: merged pager/count fixes and collector tests cover the reported cases. O#57 records live Bannon 65/65 and Lee 142/142 identities; these scoped results do not establish full live filing collection. O#13 still records the unresolved DeAngelus short-result/completeness question. | [O#13](https://github.com/whensley3rd/pro-se-engine-oop/issues/13), O#12, [O#49](https://github.com/whensley3rd/pro-se-engine-oop/issues/49) |
| R035 | Confirm portal result caps and assess date-window splitting/style filters before promising exhaustive wide attorney searches. | unresolved | [ ] Unverified/deferred | E06: L#13 calls the earlier design reverted and cap unconfirmed. The later live counts do not establish a global cap or authorize exhaustive-search claims. | [O#49](https://github.com/whensley3rd/pro-se-engine-oop/issues/49), [L#13](https://github.com/whensley3rd/pro-se-litigation-engine/issues/13) |
| R036 | Print missing docket PDFs for discovered cases with independent skip/reprint and truthful partial counts. | active | [ ] Partial | E07/E09: independent docket printing and skip/reprint behavior are integrated. The 21-PDF count is from the initial 2026-10-15 disk snapshot, before PR #24 changed the destination tree; no current-layout expected total or complete run is verified. | O#12 |
| R037 | Attorney searches obtain actual original filings/attachments for matching cases without entering each case number. | active | [ ] Partial | E07/E09: original filings and attachments now save under `<destination>/Case No. <case>/Case Events/` or `Hearings/Notices & Orders/`; the 17-file count belongs to the initial pre-#24 snapshot and is not current-layout evidence. Full live discovery remains incomplete; a docket/viewer print is not an original. | O#12, [O#15](https://github.com/whensley3rd/pro-se-engine-oop/issues/15) |
| R038 | Durable per-case filing identities/manifests, validation, atomic non-overwrite saves, fresh discovery and independent docket/filing resume. | active | [ ] Local implementation, live pending | E07: code/tests use the per-case `.prose-case-files.json` manifest with relative paths, size/hash validation, atomic non-overwrite saves and independent retry. The initial audit's old-tree disk checks were not repeated after PR #24; full live discovery/rerun acceptance remains incomplete. | O#12, O#15 |
| R039 | Use existing DocketWorker: worker-owned SQLite/Playwright, Tk-owned events/CAPTCHA, captured context, cancel/logout/shutdown and portal exclusion. | active | [ ] Local implementation, live pending | E07: implemented through composition/UI and synthetic heartbeat/thread tests. Running application not relaunched; issue explicitly awaits live/user acceptance. | [O#14](https://github.com/whensley3rd/pro-se-engine-oop/issues/14) |
| R040 | Bounded browser recovery, human WAF/CAPTCHA handling, pacing and actionable lifecycle failures; no guessed endpoints or challenges bypassed. | active | [ ] Partial | E06/E07: bounded navigation/document retries, direct-fetch fallback and detailed pager failures are tested; recurring section readiness/WAF failures remain unresolved. OOP also recovers interrupted runs and launches Chrome with a dedicated profile; PR #82 adds per-case/run/document traceback logging and search diagnostics. These safeguards have local code/test coverage, but live portal behavior and acceptance remain unverified. | O#12, O#13, O#15, [O#49](https://github.com/whensley3rd/pro-se-engine-oop/issues/49), L#23 |
| R041 | Keep current Docket layout/State/workspace controls and visible actions, with accurate errors, progress, partial/cancel counts. | active | [ ] Local implementation, live pending | E07: UI code and synthetic checks preserve layout. Other long-running tabs still call services synchronously; DocketWorker does not prove global responsiveness. | O#14, [L#26](https://github.com/whensley3rd/pro-se-litigation-engine/issues/26) |
| R042 | Automatic persisted randomized scheduled checks, cancellation/partial history and due-time rearming. | active | [ ] Partial | E10: the Schedule tab now arms a 60-second Tk poll and calls `run_due` for every case; an automatic production caller exists. The poll still runs the scheduler synchronously on Tk without a stop callback, so responsiveness/cancellation and live due-run acceptance remain open. | O#9 |
| R043 | Configure SMTP securely, test delivery, and notify scheduled changes without failing completed search batches. | active | [ ] Partial | E10: encrypted-password notifier/decorator exist and scheduled polling is wired; no SMTP settings/test UI or live delivery acceptance. MainWindow still does not receive a notifier. O#54 also tracks the salt-split regression and missing UI. | O#9, [O#54](https://github.com/whensley3rd/pro-se-engine-oop/issues/54) |
| R044 | Import Gmail messages and attachments without classification; preserve source fidelity/provenance, dedup, progress/cancel, and future governed cataloging. | unresolved | [ ] Partial | E11: Gmail/PDF/attachment flow exists. Full original-message/header fidelity and attachment-to-logical-document linkage from L01 are not established; no live Gmail acceptance. Dead-token recovery is already in production and now regression-tested; re-import and saved-search persistence remain unimplemented. | O#9, [O#50](https://github.com/whensley3rd/pro-se-engine-oop/issues/50), L#29 |
| R045 | Download AOC forms/local rules by supported county with listing/detail pagination, no overwrites, individual failures and cancellation. | active | [ ] Local implementation, live pending | E11: production service/screen/fakes exist; current nccourts site acceptance not performed. Blank forms remain reference material, not automatically cataloged case documents. | O#9 |
| R046 | Display machine setup checks and selected log diagnostics without requiring login; distinguish missing/unconfigured/unreachable/error states. | active | [x] Local | E12: production Setup screen/service and builder/log checks covered; does not certify this machine's external tools or network. | O#9 |
| R047 | Layperson installation/first-run/setup/uninstall/data preservation and release verification for Windows. | unresolved | [ ] Missing in OOP | E12: legacy packaging exists; O has source entrypoint only. Port scope for installer is not explicitly settled. | [L#22](https://github.com/whensley3rd/pro-se-litigation-engine/issues/22), L#26 |
| R048 | Accurate operator/setup documentation, dependencies, config paths, authoring/review controls, limitations and reproducible complete workflow. | active | [ ] Partial | E01/E04/E12: README describes many wired tabs but omits settings/rule/SMTP control gaps and full prerequisites; #9 documentation tasks remain open. | O#9 |
| R049 | Historical event-ledger query/append/update/export with source rows, verification status and append-only edit log. | unresolved | [ ] Missing in OOP | E08: old per-case workbook/command model not reconciled to master catalog; no native event-ledger editor/query/export service. O#52 points to an unmerged reference-branch event-tagger PoC; its behavior must be inspected and explicitly adopted before it changes this requirement. | [O#52](https://github.com/whensley3rd/pro-se-engine-oop/issues/52), L#29, O#16 |
| R050 | Historical drafting/research/strategy support uses verified primary authorities, source-linked facts, human decisions/finalization and no autonomous filing. | unresolved | [ ] No OOP implementation | E12: original commands/templates retained in L; root instruction rewrite did not explicitly retire these downstream goals or adopt them as new Tk screens. | L#29 |
| R051 | Historical discovery/contradiction tracking and human-reviewed deadline/calendar computations from verified triggers/rules. | unresolved | [ ] Deferred/unimplemented | E12: cross-document temporal layer explicitly deferred from catalog release; no OOP discovery/deadline service. | L#29 |
| R052 | Historical exhibit/hearing materials and cross-document audits preserve filed labels, dual-record provenance and human approval. | unresolved | [ ] No OOP implementation | E12: templates/commands exist only in L; old hearing dates/fixed exhibit examples are not active session deliverables. | L#29 |
| R053 | Historical correspondence/public-records workflows preserve parent/attachment records, source formats, privilege/settlement review and human sending decisions. | unresolved | [ ] Partial through mail only | E11/E12: Gmail import is a subset; no governed correspondence/action-item/public-records workflow. | L#29 |
| R054 | Preserve the North Carolina-only State placeholder and communicate that additional states are future work. | active | [x] Local | 2026-12-24: the State control now reads "More states planned."; NC stays the only option. | O#10 |
| R055 | Future state providers own jurisdiction/court identity, validation/filter capabilities and routing; migrate old records to NC. | active | [ ] Deferred/missing | E06: NC-specific implementation only. Preserve unsupported-state rejection and NC behavior when this work is requested. | O#10 |
| R056 | Assess least-cost federal CourtListener/RECAP scopes with verified costs/coverage/MFA/publication implications; paid retrieval only by explicit opt-in/budget. | active | [ ] Deferred assessment pending | E12: issue/prompt exist; no assessment or provider implementation. This audit does not authorize purchases, accounts or live federal searches. | [O#11](https://github.com/whensley3rd/pro-se-engine-oop/issues/11) |
| R057 | Protect credentials/case data and operational logs; use secure secret handling and distinguish historical hardening from current acceptance. | active | [ ] Partially audited | E10/E11: notifier encryption, fixed-offset salt parsing/regression test, OAuth read-only scope and private diagnostics reviewed; no comprehensive current OOP security/history audit or release certification. O#53 requests that audit. | [O#53](https://github.com/whensley3rd/pro-se-engine-oop/issues/53), [O#54](https://github.com/whensley3rd/pro-se-engine-oop/issues/54), L#1, L#11, L#25; O#9 |
| R058 | Verify the whole production document workflow with isolated inputs, source preservation, pauses/review, persisted inventory/history and separately reported external acceptance. | active | [ ] Open | E01-E12: isolated integration smoke exists; full matched-rule/normalize/settings/operator/workbook workflow remains unverified. | O#9, O#16 |
| R059 | Preserve one canonical event date/basis per logical document, registry defaults and explicit rule overrides, plus all other detected dates with their bases. | active | [ ] Partial | E04/E05: canonical extraction/defaults/overrides exist; promotion initializes secondary dates empty. Full date preservation, image date precedence and workbook reporting remain unimplemented or deferred. O#52 proposes a multi-span tagger as groundwork; its branch-only code is not yet an adopted or integrated solution. | [O#52](https://github.com/whensley3rd/pro-se-engine-oop/issues/52), O#9, O#16 |

## Per-requirement change history

These entries preserve the prior meaning when a requirement changed. Source
register labels supply the repository, exact revision and paths; equivalent
lineage SHAs are listed at the end. No amendment is inferred from code alone.

- **R001:** L00 introduces the chronological-ledger mission. L01 adds operator
  litigation artifacts; L02 makes the catalog an upstream phased system. L04
  strengthens governed proposals/review. O02 explicitly ports the core rules;
  O07 records production wiring. Later O#9 and O#16 require proof of the whole
  workflow and populated Excel output, rather than equating wiring with done.
- **R002:** O00 introduces the authenticated application shell; O01 describes
  session-scoped services. O05/O07 wire production. This is an OOP application
  requirement, not a claim that L's original assistant workflows used login.
- **R003:** L01 requires consistent case identity but originally describes a
  compact no-hyphen filename form. L16 expressly settles canonical stored NC
  form and alias matching with county separation. O01/O02 carry the case
  contract forward. O08 adds named collections without relaxing real-case parsing.
- **R004:** O08's `docs/docket-workspaces.md` records later user requirements:
  named collections, empty case-number settings, stable internal workspace ID,
  preserved old cases/searches and independent normalization folders. It is a
  later addition, not a requirement fabricated at O's initial commit.
- **R005:** L03 defines eight rule-template variables; L04 requires populated
  settings and configurable OCR/confidence/paths. L15 chooses display-order
  names. L16 settles canonical case form; L17 pins 0.85, `.msg` and related
  decisions. L25 corrects a case-specific value only. O02 carries these fields;
  O08/O#16 explicitly require usable original/working-ledger path settings.
- **R006:** L01 protects source originals and records renamed copies. L02/L04
  separate intake, classification and output and protect event sheets. O02
  explicitly preserves originals and prohibits mail import classification.
  O08 and later O#12/O#16 add atomic downloads/workbook saves, non-overwrite and
  completed-work retention on errors or cancellation.
- **R007:** L02 introduces the master workbook and unchanged existing sheets.
  L04 specifies original-path Setup and an accessible destination working copy.
  L15 expressly distinguishes `0. Chronological_Ledger.xlsx` from
  `0__Chronological_Ledger.xlsx`. U01/O#16 require locating the actual supplied
  template and preserving formulas/formatting/data, not inventing a new workbook.
- **R008:** L01 uses per-case event ledgers; L02 explicitly says the catalog
  master is distinct until reconciled. L04 defines catalog/master authority and
  expanded sheets. L17 adds parent-document ancestry and vocabulary decisions.
  O06 uses CSV/SQLite without a requirements amendment. O#16 reasserts Excel
  authority. L#29 still leaves per-case versus master command reconciliation open.
- **R009:** L02 requires independently resumable/idempotent ledger phases. L04
  adds append-only proposal/review history. O#16 later specifies atomic workbook
  saves, locked/invalid templates, preserving user edits, stable links to actual
  downloads and a user-visible populated workbook path. These are later issue
  requirements, not retroactively attributed to an old commit.
- **R010:** L01's `/intake` identifies, renames and appends event data together.
  L02 explicitly replaces that cataloging path with shallow physical-file
  intake; L04 adds richer OCR/source metadata and bans filename classification.
  O02 expressly carries content-blind intake forward. Downstream event analysis
  is not thereby authorized during physical-file intake.
- **R011:** L02 creates permanent file/document IDs; L04 adds proposal IDs and
  preservation through reruns/splits/merges. L06 requires backfilling missing
  file IDs/SHA-256 without migrating unreliable labels. O08 adds independent
  stable portal-document identity; it does not solve physical-file rename identity.
- **R012:** L02 supports PDF/text_doc in the first revision and defers other
  media. L03/L04 design says PDF-only, while scanner transcripts use text; no
  explicit reconciliation was found. L15 resolves only the token `text_export`
  to `text_doc`; L17 adds `.msg` to native exports. It does not settle the scope
  contradiction. Scanner medium-specific photo/screenshot/audio treatment remains.
- **R013:** O02 explicitly requests the legacy normalizer port: flatten, unzip,
  convert, OCR, manifest, workspace-only derived files and tool failure handling.
  O05 wires it. Legacy dependency-only commits describing conversion changes
  are implementation evidence, not new authority to change classification
  semantics. O#9 requires representative conversions and cross-service identity
  verification through the production builder. Interface revision `3acc296`
  additionally specifies workspace selection, unsupported counts and archive
  source-path semantics; it does not make unsupported inputs successful PDFs.
- **R014:** L02 introduces vocabulary locks and guided deprecated-value updates.
  L03/L04 expand dimensions to families, source_context, anchor classes and
  matching modes. L07 drafts ledger-derived issue/custodian values; L15/L17
  record owner decisions on casing/direction/sentinel. O06 seeds those values
  from CSV; it does not retire the authoritative workbook registry requirement.
- **R015:** L03's unsuffixed draft makes registry entries case-specific; its
  coexisting v2 makes them global and typed. L04 selects the global typed design
  with required anchor classes/defaults. L17 adds filed-stamp validation,
  enum-reference resolution/cycle rejection and optional draft author. L18/L19
  approve four starters, with other types authored at pauses; the earlier
  illustrative broad list was not blanket approval. O06 ports those four.
- **R016:** L03 requires human YAML case rules, never learned patterns. L04
  adds active/draft/retired lifecycle, new version files, load-time validation,
  dry-run and separate activation. L17 rejects negative-only draft anchors.
  L24 re-admits clicks only as an input to this same governed process. O's
  database-only rule storage is an unresolved divergence, not a documented repeal.
- **R017:** L03's early design defaults to substrings and permits silent rule
  skip for missing templates; L04 replaces these with word boundaries,
  required anchor classes and hard startup validation of the full active set.
  L16 adds case-number aliases; L17 adds enum resolution and lowercase parties.
  L02's 0.7 confidence-based identification is superseded by L04's deterministic
  rule-only proposal architecture; L17 still retains a 0.85 configuration
  default. Its intended operational effect needs clarification, not guessed scoring.
- **R018:** L03/L04 introduce OCR count/status thresholds and a distinct problem
  queue. Scanner sections 1-2 say pause; design section 7.4 queues OCR problems
  and continues and logs INCOMPLETE for later review. L#31 expressly identifies
  the unresolved contradiction and the legacy stricter implementation. No
  subsequent source resolution was found; O's implementation choice is evidence only.
- **R019:** L03 introduces interactive unknown pauses and ordered diagnostics;
  L04 adds high-risk conflicts, OCR/problem language and complete payload.
  Scanner section 8 allows low-risk conflict batching despite its blanket
  opening language. O02/O03 explicitly require a dialog that cannot auto-continue
  and offers Skip/Reload/Abort. L24 adds a possible authoring input method,
  not authority to suggest a classification.
- **R020:** L03 requires rule reload/backfill of current and earlier unknowns,
  preserved proposals on abort and explicit full reruns. L04 adds version/run
  history. O02 specifically calls out the legacy resume fix `e29e3a6` so the
  aborted-at file is rechecked. O03 preserves in-process pause payloads per run;
  that amendment does not waive restart/resume requirements.
- **R021:** Earlier L04 migration retires fingerprint-pattern learning and
  auto-application. L24 explicitly reverses a blanket exclusion of the viewer
  input method: only at the paused file, human chooses doc type/class/field,
  captured text remains editable, extractor self-test, draft save, dry-run,
  then activation. No automatic reuse of old fingerprint anchors is re-admitted.
- **R022:** L02 initially writes identification/split proposals directly to
  Doc_Inventory. L03 introduces staging; L04 expressly replaces direct writes
  with Doc_Proposals-only classification, complete anchors/OCR/run/rule snapshots
  and separate human promotion. O01/O02 retain that structural separation;
  O#16 requires it in the workbook as well as the current database services.
- **R023:** L03 defines per-rule clusters/subgroups and human approve/edit/reject;
  L04 ties subgroup axes to registry shapes, representative excerpts and
  extractor success rates, and separates conflict review. O03/O07 add a review
  screen/service but do not explicitly amend cluster review into single-row-only
  review. Manual type override must not silently invent required field values.
- **R024:** L01 requires historical row edit logs; L02 requires timestamp/reason
  history and reversibility. L04 expands rule/registry/proposal/promotion history
  and preserves prior proposal runs. O01/O02 carry those semantics forward;
  O#16 explicitly reiterates append-only decision history and preserved user edits.
- **R025:** L02 specifies `recatalog --where ... --set ... --reason ...`, dry-run
  and undo ranges; L04 retains that acceptance requirement. The wording calls
  dry-run mandatory but also describes a later write invocation without that
  flag: use an explicit preview/commit design when implemented; do not silently
  remove either behavior because the prose is awkward.
- **R026:** L02 initially requires proposed splits/merges in the first revision.
  L03/L04 explicitly defer actual splitting, retain detection and ancestry/page
  schema, and require per-page markers at acceptance. L17 adds `parent_doc_id`
  for attachments. This is a scope deferral, not deletion of the future capability.
- **R027:** L02 requires normalized-text near-duplicate families and canonical
  selection. L04 explicitly defers implementation while retaining schema/provenance
  and future acceptance. Neither byte dedup nor a per-rule review cluster fulfills it.
- **R028:** L02 requires sensitivity detection before output and consent for
  non-private projections; L04 master keeps it and adds registry/rule defaults.
  L04 design says detection beyond defaults is out of scope. L#27 calls full-SSN
  flagging a high-consequence gap. These scope statements remain unresolved;
  defaults cannot honestly be described as completed detection.
- **R029:** L01 renames copies on intake using a fixed multi-field filename
  convention; its case template also has a different date-first convention.
  L02/L04 explicitly replace catalog intake-time naming with ledger-derived,
  configurable Phase-6 projection generated last; implementation is deferred.
  U01/O#16 reaffirm descriptive naming must follow records/review, never guesses.
- **R030:** L02 introduces Phase-7 random per-phase samples and review report;
  L04 retains it. No later source retires it. Ordinary unit tests or manual
  browsing of inventory are not this runtime audit pull.
- **R031:** L06 specifies dry-run-default file backfill, backups/settings export,
  source/event-sheet preservation, legacy hints excluded from classification,
  and archiving then retiring learned-pattern paths. L07 locates corpora; L08
  selects the smaller first batch. L15/L17 settle direction/types/original-path
  hints and the committed schema baseline. L24 says old click anchors are
  archived, not converted. L#28 still says the actual script is unwritten.
- **R032:** L00 names public court records; L09/L12/L14 provide documented portal
  behavior and owner-run evidence. O02 explicitly requests saved searches,
  runs, changes and printing. O08/later handoffs amend parameters and named
  workspaces. Older contract semantics limiting documents to a case number
  cannot override later attorney-search collection requirements. The
  `ee9360a` contract amendment also pins validated portal status codes/labels
  and raw change/event JSON with ISO dates; these are not UI display strings.
- **R033:** L09 records actual controls and rejected attorney+DOB behavior;
  L12 records party/case+DOB success and date-only uncertainty. O08's README
  records optional single-sided filing dates, required date-mode bound and
  supported DOB modes. L#21's older unverified-case wording does not erase
  the later attributed owner evidence, and neither proves current OOP live behavior.
- **R034:** L14 introduces nested per-person pager evidence, leaving outer
  paging unknown. O08's pagination handoffs add outer/inner traversal, raw-listing
  versus unique-case counts, scoped rendered pager precedence over stale widget
  totals, durable partial results and no false complete baseline. O#13 explicitly
  retains count checks and requires current live confirmation.
- **R035:** L#13 records a reverted date-splitting/style-filter design and asks
  for live cap confirmation first. L14's example of a 200-item group is not
  evidence of a global cap. No adopted requirement source settles a cap value
  or authorizes describing every wide search as exhaustive.
- **R036:** O02 requires docket printing. Contract revision `ee9360a` replaces
  byte-identical/changed-version printing semantics with skipping any existing
  docket PDF, preserving the path and reprinting after removal. O08/README
  preserves that change. Later O#12 explicitly
  limits skipping to printing; an existing docket must not suppress filing discovery.
- **R037:** O08/`docs/issues/case-file-downloads.md` and O#12 add the user's
  explicit original-filings/attachments requirement for every discovered case
  from the saved attorney search. O#15 adds a concrete missed available filing.
  The later recovery handoff reports its successful local save while retaining
  incomplete collection and unresolved live cause; the issue body is older.
- **R038:** O08/later O#12 specify stable identity, original/saved names,
  size/hash/status, authenticated direct/popup/viewer/redirect capture, atomic
  saves, no overwrites, fresh expiring-link discovery and independent resume.
  The #15 follow-up adds manifests before discovery and durable incomplete/empty
  outcomes. These manifests are operational evidence, not the Excel master.
- **R039:** O08's foundation handoff first leaves UI integration outstanding;
  its later case-file handoff and O#14 record integration of that same worker,
  worker-owned resources and Tk polling/human prompts. This is documented
  progression, not a reason to repeat the obsolete claim that no worker is wired.
- **R040:** L09 requires observed selectors and human WAF handling; L10/L12
  describe browser launch/lifecycle behavior. O08 recovery adds bounded retries
  only for observed navigation/response-lifecycle failures. U01 and O#12-O#15
  prohibit disturbing the running session, guessed selectors and false completeness.
- **R041:** O03/O04 introduce screen behavior; O08/later O#14 preserve current
  Docket layout/State controls while adding background operations, truthful
  summaries and nonblocking cancel/logout/shutdown. This does not imply every
  long-running application screen has been made asynchronous.
- **R042:** O04/PROMPTS session I explicitly ports the legacy timer policy,
  persistent random intervals, per-search partial batches, rearming and a
  caller-polled `run_due`. The service must not create its own timer; the
  product's automatic schedule still needs a production caller. O07 wiring
  does not itself supply one.
- **R043:** O02 ports encrypted SMTP alerts; O04/session K explicitly requests
  SMTP host/port/user/recipients/password/test controls. O05's temporary
  integration instructions omit UI and wrap the scheduler; O07 wires that
  decorator. No explicit source retires session K. Backend delivery tests are
  separate from usable settings and live SMTP acceptance.
- **R044:** L01's email-ingest/correspondence workflows preserve original
  formats/full headers and separate linked attachments. L13 documents Gmail
  setup. O02 explicitly ports Gmail search/message-to-PDF/import while banning
  classification cache seeding. O05 wires it. There is no explicit retirement
  of original-message fidelity or proof that PDF rendering satisfies it.
- **R045:** O04/PROMPTS session H specifies county validation, AOC/local-rule
  listings, detail/PDF discovery, paging, skip-existing, per-item failures and
  cancellation. O07 wires it. L15 explicitly excludes blank forms from the
  case-document catalog; downloading reference forms is still a separate feature.
- **R046:** L10 introduces setup/first-run operational instructions; O04/session
  J specifies unauthenticated checks, machine-status results, log-tail diagnostics,
  tool/browser/database/documents-folder probes. O07 wires setup and correct
  default/custom log selection. It does not certify an actual installed environment.
- **R047:** L10 adds installer/release instructions; L21 changes build fixes and
  dependency distribution. L#22 still requires clean-profile, frozen build,
  install/uninstall and preserved data acceptance. O's Python/Tk source port
  has no explicit installer parity decision; absence is not an intentional retirement.
- **R048:** L01 provides orientation/templates; L10/L13 add install/OAuth steps.
  O03-O07 repeatedly revise README as services land; those transient missing-tab
  statements are superseded by actual wiring descriptions. O#9 now expressly
  requires comprehensive accurate operator documentation and disclosure of
  missing controls. U01 requires evidence-backed completion reporting.
- **R049:** L01 defines event workbook tabs, verification/source fields, queries,
  filtered export and logged non-deleting updates. L02 distinguishes master
  and per-case ledgers; L04 removes the original operator manual from root
  instructions but does not explicitly retire downstream event-ledger features.
  L#29 requires an owner decision/reconciliation. No new event-sheet writes are
  authorized by the catalog-only working-copy requirement.
- **R050:** L01 defines filing templates, cite-check reports, primary-source
  verification, source-linked facts, strategy options and human finalization.
  L04 focuses root instructions on cataloging and calls the old hearing work
  historical. L24 rewrites assistant instructions to make cataloging upstream
  and litigation downstream; it does not prove these become native Tk features.
  Their eventual OOP scope remains unresolved under L#29.
- **R051:** L01 commands/skills introduce discovery sets, sworn-contradiction
  matrices and rule/trigger/holiday-based deadline calculations with human
  review. L04 explicitly defers temporal/calendar/evidence-readiness automation
  from the catalog revision. That deferral is preserved rather than marked done
  by the unrelated docket schedule timer.
- **R052:** L01 defines exhibit indices, frozen filed schemes, dual-record
  descriptions, hearing scripts/bench summaries/orders and read-only audits.
  L04 identifies the old hearing date as historical. L#29 flags stale examples,
  hardcoded labels and command/template drift; no current hearing-preparation
  deliverable or automatic relabeling is inferred.
- **R053:** L01 defines original email/letter/public-record preservation,
  parent/attachment ledger rows, action-item/privilege/settlement review and
  human-controlled correspondence. O02 ports only the mail-import subset.
  L24's assistant instructions preserve downstream litigation context, without
  resolving old template inconsistencies or authorizing automated sending.
- **R054:** Later O#10 and O08 evidence require a small NC-only State placeholder
  and future-support message. Current source retains the dropdown but lacks
  the issue's described planned-state text. Preserve the control and flag the
  discrepancy rather than fabricate a provider implementation or silently edit it.
- **R055:** O#10 explicitly defers provider objects/routing/jurisdiction migration
  and requires NC preservation/unsupported-state clarity. A dropdown alone is
  not multistate support. No provider is added by this audit or placeholder request.
- **R056:** O#11 and O08's prepared assessment prompt distinguish free archive,
  optional membership and opt-in paid fetch scopes. Current costs/quotas/coverage
  must be researched during that future assessment; none is assumed here.
  The initial deliverable is assessment, not an instruction to implement/pay now.
- **R057:** L01 protects sources/confidentiality; L04 separates operational logs
  and provenance. L23 records historical sensitive-log cleanup and exclusions;
  current L#1/L#11 are closed but bodies describe earlier secret work. O02/O04
  prohibit credential logging and require encrypted notification secrets.
  The audit neither reads secret values nor treats old reports as current certification.
- **R058:** L02/L04 define acceptance across phases and a no-rules-first-unknown
  test; L06/L18 record approval of the design gate, not pipeline acceptance.
  O07 supplies an isolated production smoke. Current O#9 explicitly enumerates
  the missing complete production-builder/operator checks; O#16 adds workbook
  acceptance. U01 restricts future work to a bounded requested feature and
  affected tests, with automated/disk/live results reported separately.
- **R059:** L02 defines a single canonical date with a basis, preserves other
  dates, and requires depicted/captured/unknown precedence for future image
  pipelines. L03 moves canonical basis from vocabulary to the registry; its
  early unsuffixed rule design forbids per-rule basis overrides, while the
  coexisting typed design and L04 allow explicit overrides. L17 adds
  `scheduled_for` and `proceeding_date`. No amendment authorizes discarding
  secondary dates merely because the current promotion path initializes none.

### Incremental O main and issue history (2026-10-15/16–2026-10-21)

These additions are relative to O's recorded `9473c093` baseline; source O10
identifies the fetched main tip and merged changes. Open issue bodies are later
user evidence or work requests, not proof of implementation or automatic
amendments to the requirements.

- **R004:** O#18 restores production workspaces alongside docket operations.
  O#24 adopts the original engine's `<destination>/Case No. <case>/` tree; the
  earlier `Cases/CaseNo…/CaseFiles/` path is historical, not the current writer
  layout.
- **R005:** O#46 (open) requests a production settings editor for template
  variables, thresholds and ledger paths. It documents the gap; no editor is
  counted as delivered.
- **R010:** O#44 (open, exploration only) asks whether content-reading intake
  could return. It has not changed the content-blind rule or retired H004.
- **R013:** Merged commits [b46c812](https://github.com/whensley3rd/pro-se-engine-oop/commit/b46c8124e286b078554efcc04d5329b2379b2a8c) and [dcdc01d](https://github.com/whensley3rd/pro-se-engine-oop/commit/dcdc01d3191cfb711aab5858cc8438fa801e9ce3) add parallel conversion, tool-path discovery, SQLite worker pragmas and cleanup of aborted placeholders. O#51 (open) identifies office-file text extraction and byte-based progress among remaining checks.
- **R014/R015/R017/R022:** O#47 (open) records owner decisions to confirm against the current vocabulary/registry, including casing, field shapes, the 0.85 default and `parent_doc_id`. This refresh links the check to those requirements; it does not assert that each seed value was verified.
- **R016/R021:** O#45 (open) requests click-to-identify only as a human-selected, self-tested draft that proceeds through dry-run and activation. It does not revive fingerprint-keyed learning; the editor and operator path remain missing.
- **R020:** O#55 (open) specifies fetching a persisted pause payload and resolving a PAUSED run after restart. The current contract/UI gap remains.
- **R023/R025/R030:** O#56 (open) holds grouped review, bulk recatalog/undo and audit sampling for later prioritization; these remain incomplete.
- **R031:** O#47 reiterates the separate 730-file and 4,284-file batches. O#48 (open) describes the dry-run-first legacy backfill and confirms that the migration script/corpus acceptance remain missing.
- **R032:** Merged O#18–#42 work restores saved searches, workspaces, result summaries and the production Docket path. Search screens and offline tests are not full live-portal acceptance.
- **R033:** O#49 was completed by [PR #82](https://github.com/whensley3rd/pro-se-engine-oop/pull/82). Managed-field clearing, validation-versus-zero-match/timeout handling, validation-summary logging and screenshots are implemented and tested locally; date-only DOB and live portal acceptance remain unverified.
- **R034:** O#33/#34 implement inner event paging and portal event-total checks; O#38 exposes cases found; O#40 collects all event pages before downloads and records pager timeouts. O#57 reports Bannon 65/65 and Lee 142/142 identities. Separately, the current `_docket_api.py` comment records a CaseEvents read of Bannon 65 events/65 documents and Lee 147 events/150 documents. These are scoped observations with different reported measures, not a single completeness total. O#13 remains open on the DeAngelus short-result and collection-completeness question.
- **R035:** No reviewed post-baseline evidence establishes a global result cap. The later counts do not resolve the saved cap/date-window question.
- **R036:** O#18 wires docket printing; O#24 changes output to the original case-tree layout and documents independent skip/reprint. The old on-disk counts in E09 predate that layout and are not current acceptance.
- **R037/R038:** O#18–#24 and later #33–#42 add original filings, manifests, independent retries, validated saves and worker/UI integration. O#24's production/test layout is `<destination>/Case No. <case>/` with `Docket/`, `Case Events/`, `Hearings/Notices & Orders/`, and a root `.prose-case-files.json`; the pre-#24 E09 snapshot is retained only as historical evidence. Live discovery remains incomplete.
- **R039/R041:** O#18 and O#24–#42 integrate worker-owned portal operations, Tk event polling, prompts, cancellation and visible result counts. Their automated evidence does not establish responsiveness of unrelated screens or current live/user acceptance.
- **R040:** O#25–#40 add observed readiness waits, bounded retries, direct-fetch fallback and detailed partial diagnostics. O#49/PR #82 add tested interrupted-run recovery, dedicated Chrome profile, search diagnostics and error tracebacks; unknown portal behavior and incomplete discovery must still be reported, and live acceptance remains unverified.
- **R042:** [4f663f2](https://github.com/whensley3rd/pro-se-engine-oop/commit/4f663f289fcd35d9b2b2284c6fbdc058a6bf6713) adds a 60-second Schedule-tab poll; [d6beba3](https://github.com/whensley3rd/pro-se-engine-oop/commit/d6beba3dcc00accad9d4bc61b834d77e1fbaea07) extends it across case IDs and guards against overlapping docket work. This supplies the production `run_due` caller missing at baseline, but the poll is synchronous on Tk and does not pass a stop callback.
- **R043/R057:** `ProductionNotifier._decrypt` already uses a fixed salt offset; [736da61](https://github.com/whensley3rd/pro-se-engine-oop/commit/736da610081d5255fdb7a2c39f77ca183736db8e) pins normal, all-colons-salt and malformed-blob behavior with tests. O#54 remains open for the SMTP settings/test screen; O#53's current OOP security review is separate.
- **R044:** [01e973a](https://github.com/whensley3rd/pro-se-engine-oop/commit/01e973add725d144ff149f5f05d94e2a7afe8a5a) confirms dead-token recovery is already implemented and adds its regression test. O#50 records that re-import and saved-search persistence need contract changes; original-message fidelity and live Gmail acceptance remain unresolved.
- **R049/R059:** O#52 (open) points to a reference-branch multi-span date-tagging PoC. The issue itself says to inspect it first; branch-only code is not adopted or integrated.

### Build update (2026-12-24, `feature/requirements`)

Written and passing locally, but the rows stay open because acceptance needs
your data, live access or a decision: R003, R005, R007-R009, R011, R014, R022-R024,
R026, R029, R048, R059. The per-row state, what is blocked and what is needed is
in [docs/requirements-checklist.md](docs/requirements-checklist.md).

## Explicitly superseded or retired designs

These are preserved meanings, not completed backlog items.

| ID | Historical requirement/design | Lifecycle and replacement |
|---|---|---|
| H001 | L02 Phase 3 directly populates Doc_Inventory and proposed split rows. | **superseded** by L03/L04 staging-only classification and separate human promotion (R022/R023); actual splitting deferred (R026). |
| H002 | L03 unsuffixed design: per-case doc-type registry, generic court_filing and substring matching defaults. | **superseded** by L04 global granular registry, anchor classes, word boundaries and hard rule-load errors (R015/R017). |
| H003 | L02 confidence-based identification with 0.7 default and broad fixed document-field shape. | **superseded** by L04 exactly-one-rule typed proposals; L17 pins the surviving config default to 0.85. The numerical default's remaining effect is unresolved (R005/R017). |
| H004 | One-pass identification/naming, auto-learned intake patterns and fingerprint-keyed click anchors. | **explicitly retired** for catalog classification by L04 migration/design and L06; L24 re-admits only human click-to-draft-rule input (R021/R031). O#44's exploration does not reverse that decision. Historical code existence does not make auto-learning a user requirement. |
| H005 | Legacy taxonomy encodes party/direction in type; `public_record`, production, `case_event` and blank-form categories are treated as ordinary document types. | **superseded/explicitly retired in part** by L15/L17 owner decisions: type by content, per-type direction, `case_event` dropped, forms reference-only, W-2 type authored at a future pause (R014/R015/R031). |
| H006 | Duplicate root suffixed design/operating documents are alternative current instructions. | **explicitly superseded** by L04 canonical rewrite and L05 archival moves. Historical requirements remain recoverable from Git and moved archives. |

The O template's Numbers/DataProcessor demonstration was removed at
`07e97cdd3a5ccc52dadeab27bf5f674d4a2ab67d`. It was an example, not a litigation
product requirement, and receives no feature-completion credit. Dependency-only
changes, coding-session ownership/worktree rules, font licenses, pre-commit
instructions and offline packet tooling are likewise engineering/implementation
evidence, not new user-facing requirements.

## Unresolved decisions and unexplained omissions

1. **Excel versus SQLite and per-case versus master truth (R007-R009/R049).**
   L02 explicitly distinguishes the two ledgers; L04 requires the master Excel
   catalog, while L's old commands still use per-case event workbooks. O stores
   catalog/vocabulary/rules in SQLite/CSV. O#16 reasserts Excel authority; that
   requirement is active, not an optional storage preference. Resolve
   synchronization, authoritative edits and recovery explicitly before calling
   an export a solution. Catalog code must not edit protected event sheets.
2. **Rule storage and usable authoring (R016/R021).** L04 requires case YAML
   version files. O's rule service uses SQL versions; editing a YAML file at the
   path in README does not load it into that service. `Services`/`MainWindow`
   now expose pause-time click authoring (2026-10-21, R021), but not a vocabulary
   editor or application rule CLI. Keep the existing service/history rather than
   silently creating a competing rule store.
3. **Pause policy (R018-R020).** Scanner opening rules versus design queue/continue
   pseudocode conflict for OCR_PROBLEM/INCOMPLETE. L#31 remains open. Current O
   code takes a stricter pause when such a file is explicitly classified, but
   default queued-file selection excludes existing OCR-problem rows. Backend
   behavior does not settle policy or provide the missing operator queue.
4. **Media scope (R012).** `text_doc` is the resolved vocabulary value, but first
   release text-document support versus PDF-only design is not resolved by that
   rename. Screenshot/photo/audio-specific routing and pairing also exceed the
   present generic deferred flag.
5. **Privilege scope (R028).** The master requires pattern detectors before
   output; classifier design defers detection beyond type defaults. Defaults
   cannot establish that an otherwise unknown SSN-bearing file is protected.
6. **Confidence setting (R005/R017).** A 0.85 default is explicitly approved;
   current deterministic matching does not consume `confidence_threshold`.
   Decide whether it describes extraction/review quality or is obsolete; do not
   add probabilistic taxonomy guesses to make a dormant setting appear useful.
7. **Original-message fidelity and downstream legal workflows (R044/R049-R053).**
   Original templates/commands retain unreconciled requirements; disappearing
   root-manual prose is not explicit retirement. L#29 already tracks this.
   There are also conflicting P/A/I definitions: the original operator manual
   and hearing skill use pleading/admission/independent-evidence, while ledger
   and pleading skills use proof/allegation/inference. Do not normalize those
   meanings or adopt case-specific dates/exhibit letters without a decision.
8. **Live status and stale prose (R034-R041/R054).** Early foundation handoffs
   describe synchronous Docket calls; later source wires the worker. O#15's
   body and the initial disk snapshot refer to earlier download state; PR #24
   subsequently changed the output tree. O#57 reports later scoped portal counts,
   while O#13 still records an unresolved DeAngelus short result. O#10 describes
   planned-state text absent from current source. Preserve each source's date,
   scope and limitation rather than treating one as current acceptance.

## Production integration and evidence

### Source/test evidence map

Tests listed here were inspected. Their historical execution is attributed in
the next subsection; the initial audit did not rerun them as an application
suite. Mocks are separately identified and are not counted as production
implementations. Validation for the 2026-10-21 documentation refresh is recorded
in its closeout subsection below.

| Evidence | Production path and operator/composition seam | Applicable verification and limits |
|---|---|---|
| E01 | `main.py`; `src/container/wiring.py:build_production`; `src/features/auth.py`, `cases.py`; `src/ui/main_window.py`; `contracts/auth.py`, `cases.py` | `tests/test_wiring.py` production builder/shared DB/auth/tab checks; auth/case contract tests; `tests/test_ui.py`. Builder constructs all nine subsystem services. Tk Case settings edits template values, thresholds and ledger paths; workspace-path editing and a complete fresh-user catalog flow remain absent. |
| E02 | `CaseRegistry.create_workspace`; `src/features/cases.py:_migrate_workspaces`; `Case.folder_name`; MainWindow Docket context; normalizer default folder | `tests/test_case_workspaces.py`, `test_ui_docket_workspaces.py`, affected normalize/docket/worker tests. Real temporary old-schema migration preserves IDs/settings/search/run history and rolls back on failure. No user's DB migration was run in this audit. |
| E03 | `src/features/intake.py`, `normalize.py`; corresponding contracts/screens; builder injects both | `tests/test_contract_intake.py`, `test_contract_normalize.py`, `test_normalize_production.py`, `test_normalize_fixes.py`. Intake rows contain no classification/date fields; normalizer manifests are SQLite plus operational CSV, not the requested Excel master. Mainline #65/#66 add parallel image work, tool-path discovery, SQLite pragmas and abort cleanup. Identical content at distinct source paths remains distinct; move identity, native office-file normalization and full tool acceptance remain open. |
| E04 | `src/features/{vocabulary,registry,rules,classifier,catalog_engine}.py`; `data/vocabulary.csv`, four `data/doc_types/*.yaml`; `contracts/{registry,rules,classifier,proposals,vocab}.py` | Catalog contract tests and production smoke in `tests/test_wiring.py`. Read-only registry plus persisted SQL rule/vocabulary/proposal/log stores; deterministic matcher and separate inventory writer. O#47 lists seed/schema decisions to confirm. No workbook/recatalog/Phase-7 implementation found; the separate R031 backfill CLI does not implement catalog backfill. `DocRecord` reserves ancestry/family fields but promotion initializes several as empty/placeholders. |
| E05 | `src/features/proposals.py`; `src/ui/screens/{classify,review}.py`; `src/ui/pause_dialog.py`; `src/features/rule_authoring.py`; `src/ui/rule_authoring_dialog.py` | Classifier/proposals contract tests; UI pause/review tests; production unknown-pause/skip/manual-promotion/persisted-inventory smoke. 2026-10-21: click-rule editor and mock/production contract plus modal UI tests added for R021. Review still promotes one proposal at a time; no cluster/subgroup workflow. `Classifier.pending_pause` retrieves a PAUSED run's payload after restart without advancing it; `tests/test_wiring.py` and `tests/test_ui.py` cover fresh production services and reopened screens with Skip/Reload/Abort. |
| E06 | `src/features/docket.py`, `_docket_pagination.py`, `_docket_api.py`; `contracts/docket.py`; saved portal evidence | `tests/test_contract_docket.py`, `test_docket_production.py`, `test_docket_pagination.py`, `test_docket_playwright_parsing.py`. Synthetic outer/inner pages, scoped counts/stale totals, partial salvage, validation and cancellation. O#57 reports live Bannon 65/65 and Lee 142/142 identities; the source also records a separate CaseEvents read (Bannon 65 events/65 documents; Lee 147 events/150 documents). These scopes differ; neither verifies complete live filing collection. Portal cap/readiness and the still-open O#13 DeAngelus result remain unresolved. |
| E07 | `src/features/{docket_worker,_docket_documents,_docket_files,_docket_store}.py`; `src/container/docket_worker.py`, builder/main injection; `src/ui/screens/docket.py`, schedule exclusion, MainWindow lifecycle. Current writer layout: `<destination>/Case No. <case>/Docket/`, `Case Events/`, `Hearings/Notices & Orders/`, and root `.prose-case-files.json` (O#24). | Filing/worker contracts; `tests/test_docket_documents.py`, `test_docket_file_store.py`, `test_docket_worker_production.py`, `test_ui_docket_worker.py`; UI rendering checks. The shared versioned file store provides atomic saves. Production worker creates/closes auth/case/docket/Playwright resources on its thread; Tk polls tagged events and handles prompts. Tests use disposable DBs, loopback server and fresh headless contexts, not the authenticated user browser. The pre-#24 `Cases/CaseNo…/CaseFiles/` evidence in E09 is historical only. |
| E08 | No workbook service/contract/dependency found; `CaseSettings` merely stores `original_ledger_path`/`working_ledger_path`; O#16 defines required behavior | Source/dependency search plus read-only template/destination inspection below. JSON download manifests and normalization CSV are operational ledgers with different semantics. They do not populate `File_Inventory`, `Doc_Inventory`, `Doc_Proposals`, `Vocabulary`, `Decision_Log`, `Settings` or `Excerpt_Map` in Excel. |
| E09 | Initial-audit read-only snapshot, 2026-10-15: `D:/TestDant/Cases/CaseNo*/CaseFiles/.prose-case-files.json` and saved files (pre-#24 layout) | The recorded aggregate size/hash and PDF readability checks establish only the files present in that dated snapshot. PR #24 changed the writer to `<destination>/Case No. <case>/...`; no post-migration disk count or new-layout live collection was performed here. Do not treat the historical 17 originals/21 dockets as current totals. |
| E10 | `src/features/{schedule,notify}.py`; `src/container/notifying.py`; `src/ui/screens/schedule.py`; `MainWindow` scheduler wiring | Schedule/notify contract and production tests; notifying-decorator tests in `test_wiring.py`. Since [4f663f2](https://github.com/whensley3rd/pro-se-engine-oop/commit/4f663f289fcd35d9b2b2284c6fbdc058a6bf6713) and [d6beba3](https://github.com/whensley3rd/pro-se-engine-oop/commit/d6beba3dcc00accad9d4bc61b834d77e1fbaea07), Schedule arms a 60-second poll and calls `run_due` across cases. This is a Tk-thread synchronous call with no stop callback. Notifier encryption/decorator exist, but no SMTP settings/test UI or live email acceptance; MainWindow does not receive a notifier. |
| E11 | `src/features/{mail,forms}.py`; corresponding contracts/screens; production builder | Mail/forms contract and production tests use fake mailbox/site transports. Gmail read-only OAuth scope, message-PDF and attachment import, forms listing/detail fetches are implemented. Dead-token recovery is regression-tested; re-import and saved-search persistence still need contract work. No current external-service behavior or old full-original-email/header/event-linkage requirements are proven. |
| E12 | `src/features/diagnostics.py`; Setup screen; selected log path through main/builder; README/pyproject | Diagnostics contracts, `test_diagnostics_production.py`, default/custom-log builder checks. L-only commands/templates/packaging have no native OOP equivalents merely because they are present nearby. O's inherited tooling has pytest plus its AST boundary checker, with no configured Ruff/ty/basedpyright gates. No toolchain migration is part of this audit. |

`src/ui/mocks.py` and the implementation tables in `tests/conftest.py` cover the
same contracts using fakes. They support offline UI/tests. They are not evidence
of authenticated portal/mail/SMTP operation. Likewise, fields reserved for a
future phase, unused service methods, or contract tests that can skip when no
implementation is registered do not prove that a user can complete that phase.

### Historical automated verification, with provenance

| Report | Source revision/state | What it establishes |
|---|---|---|
| 533 passed, 1 skipped, 2 warnings | O#9 attributes this to wiring merge `9473c09311099a7e4397176b7777d17c4d25cf85` | Production wiring/smoke coverage, not complete document workflow. Historical report; not a fresh run here. |
| 668 passed / 1 Tk skip; later 742 / 1; 753 / 2; focused 57, 100 and other counts | Incremental `docs/docket-*.md` reports captured together by O08 | Earlier working-tree increments with different scopes. Original exact intermediate tree/test-log revisions are not fully specified; do not attribute them to HEAD, add them together, or use them as a fresh count. |
| **790 passed, 1 skipped, 2 warnings**; 791 collected | Independent clone `docs/template-adoption/VERIFICATION.md`, checkpoint `172967881fad167d5da9121bc325ff6b74866e0b`; retained `D:/Backups/pro-se-engine-oop/20261015-225944/app-baseline.xml` | XML inspected: zero failures/errors, one skip, start `2026-10-15T23:04:02.972257-04:00`, suite time 426.097 seconds. Report says overall 426.18 seconds. Skip: `test_selecting_a_tab_refreshes_it_once`, missing installed Tcl `init.tcl`; two OCRmyPDF deprecation warnings. Offline acceptance only. |
| 42 work-packet tests and preparation checks | Independent preparation branch, reported by its VERIFICATION document | Offline packet tooling only; does not establish app behavior or activated workflow/provider execution. |

Fresh source comparison found **109/109 application source, contracts, tests,
data, entrypoint, dependency metadata and boundary-tool files equal to O08 after
normalizing CRLF to LF**. Raw bytes differ for many Windows checkout files;
this is not a claim of raw-byte identity with Git blobs. The retained baseline
therefore describes the same application text reviewed here, with its stated
skip/warnings and synthetic/live limits. The audit adds documentation only;
it does not claim to have executed those 790 tests itself.

### On-disk and tool observations at initial audit (2026-10-15/16)

- Original template exists at
  `D:/case_backup_2026-08-15/1. WESLEY WHITE/0. Chronological_Ledger.xlsx`:
  365,476 bytes; SHA-256
  `c7fc3a9efe9df63931242341743db4be3ed40d6f37def27cd07319353b955914`.
  Only workbook package metadata/sheet names were read; no workbook rows are
  reproduced. Sheet names: Misconduct; Master Violation Count; NC Bar
  Correspondence; Law Enforcement & Agencies; Active Cases; Cases During
  Suspension; Clerk Verifications; Counsel Verifications.
- The exact historical H: template path recorded in L's migration plan is
  unavailable now. The accessible D: backup is a verified candidate source,
  not an invented replacement. Selection/configuration and the authoritative
  working-copy relationship still belong to R005/R007-R009.
- At the initial audit, `D:/TestDant` contained **zero `.xlsx` outputs**, **22 case folders**,
  **21 docket PDFs**, **17 original PDFs**, and **22 per-case manifests** at this
  inspection. All 17 saved originals match manifest byte sizes and SHA-256;
  two document records report failure. All 22 discovery statuses are
  **incomplete**: 19 section timeouts, two discovery/navigation errors, one
  missing section. These are snapshot totals, not expected totals or evidence
  that other folders have no accessible filings.
- The original PDF in the previously missed `21CVS002048-910` CaseFiles folder
  is present, readable and four pages (105,934 bytes), consistent with the later
  recovery handoff. This verifies the local file, not its live rediscovery,
  exact original failure cause, a successful rerun, or complete collection.
  O#15 remains open and its older body is not treated as current disk truth.
- A fresh authorized Computer Use inventory returned `apps: []`, `browsers: []`.
  No app/browser was selected, attached to, navigated, relaunched or closed;
  no current portal DOM/selector or live download was verified. No restriction
  was bypassed and no alternative authenticated browser access was attempted.

### Issue states at the initial audit (2026-10-15/16)

At the initial audit, all eight application issues returned by the GitHub issue
query were OPEN: O#9 complete workflow/docs; O#10 additional states; O#11 federal
assessment; O#12 originals; O#13 counts/paging; O#14 worker/user acceptance;
O#15 missed Consent Order/live cause/rerun; O#16 populated Excel master.
Their bodies were read, including implementation-status amendments. Their
statuses below are historical and are not presented as current.

All 31 legacy issue bodies returned by that query were also read. OPEN at that
time: L#3 settings; #4 scaffold; #7 retire old classification paths; #8 ledger
and first gated run; #9 vocabulary unification; #10 parked event-tagger decision;
#13 cap/date splitting; #21 DOB modes; #22 installer acceptance; #23 live portal
checks; #25 local permission configuration; #26 operator errors/docs; #27
content-blind intake/sensitivity; #28 backfill; #29 template/command reconciliation;
#31 pause contradiction. Their scope is mapped above; legacy-only cleanup does
not authorize modifying L from this application audit.

Legacy issues CLOSED at that initial query: L#1 credential cleanup; #2 design gate; #5 initial registry;
#6 classifier; #11 API-secret handling; #12 nested paging; #14 search readiness;
#15 logs; #16 validation messages; #17 closed browser/orphan runs; #18 Chrome
profile; #19 duplicate saved-search cleanup; #20 duplicate submit button; #24
installer decisions; #30 earlier spec contradictions. Closure is attributed to
L only. Several bodies retain earlier problem statements or approval conditions.

The only L branch-only commit is the parked event-tagger PoC
`2478dd4d36d4467856d987ebe0c7727323c8d301`. L#10 requires a decision whether to
promote or archive it. It is not adopted chronological-event extraction.

### Later O issue evidence (queried 2026-10-21)

GitHub returned every issue #44–#57 as OPEN. These links attach the 2026-10-20
owner issues to the stable requirement IDs; an open issue records requested or
proposed work, not delivered behavior. O#57 is this document-maintenance request,
not a new product requirement.

| Issue | Requirement IDs / historical design | Scope/status at query |
|---|---|---|
| [O#44](https://github.com/whensley3rd/pro-se-engine-oop/issues/44) | R010, R021, R023, H004 | Explore content-reading intake; no code change and no reversal of retired auto-learning. |
| [O#45](https://github.com/whensley3rd/pro-se-engine-oop/issues/45) | R016, R021 | Human click-to-draft rule authoring; missing operator workflow. |
| [O#46](https://github.com/whensley3rd/pro-se-engine-oop/issues/46) | R005 | Case settings editor; backend fields exist, production UI missing. |
| [O#47](https://github.com/whensley3rd/pro-se-engine-oop/issues/47) | R014, R015, R017, R022, R031 | Confirm owner-approved catalog seeds/schema and batch decisions against current data. |
| [O#48](https://github.com/whensley3rd/pro-se-engine-oop/issues/48) | R031 | Dry-run-first legacy corpus backfill; script and corpus acceptance missing. |
| [O#49](https://github.com/whensley3rd/pro-se-engine-oop/issues/49) | R033, R034, R040 | Closed by [PR #82](https://github.com/whensley3rd/pro-se-engine-oop/pull/82): local search clearing, validation/zero-result/timeout handling, interrupted-run recovery, dedicated Chrome profile, diagnostics and traceback logging are implemented/tested; live portal acceptance remains unverified. |
| [O#50](https://github.com/whensley3rd/pro-se-engine-oop/issues/50) | R044 | Dead-token recovery is implemented/tested; re-import and saved-search persistence remain unimplemented and need contract changes. |
| [O#51](https://github.com/whensley3rd/pro-se-engine-oop/issues/51) | R013 | Remaining normalizer portability/progress checks; several fixes already merged separately. |
| [O#52](https://github.com/whensley3rd/pro-se-engine-oop/issues/52) | R049, R059 | Inspect branch-only multi-span event-tagger PoC before adoption. |
| [O#53](https://github.com/whensley3rd/pro-se-engine-oop/issues/53) | R057 | Current OOP security review requested; review/fixes remain separate work. |
| [O#54](https://github.com/whensley3rd/pro-se-engine-oop/issues/54) | R043, R057 | Fixed-offset decrypt is already present and covered by merged regression tests; SMTP screen remains missing. |
| [O#55](https://github.com/whensley3rd/pro-se-engine-oop/issues/55) | R020 | Persisted pause payload and restart resolution path missing. |
| [O#56](https://github.com/whensley3rd/pro-se-engine-oop/issues/56) | R023, R025, R030 | Deferred grouped review, recatalog/undo and audit sampling. |
| [O#57](https://github.com/whensley3rd/pro-se-engine-oop/issues/57) | Document-wide maintenance | Refresh this baseline only; no new product requirement. |

## Largest gaps and ranked next-session queue

The most consequential omissions are the populated authoritative Excel master,
usable case/settings and rule-authoring controls, current live discovery
completeness, cluster review/reversibility, and usable notification settings.
Schedule polling now exists, but its synchronous UI path and cancellation remain
limitations. Backend contracts and passing offline tests do not close them.

| Rank | Bounded next outcome | Requirement IDs / existing issue | Acceptance boundary |
|---|---|---|---|
| 1 | Deliver the supplied-template master-ledger workflow as a usable slice, beginning with an explicit Excel/SQLite authority decision and existing settings/service seams. | R005-R009, R010/R022/R024; O#16 (parent O#9) | A populated destination workbook reconciles real inventory/download records and visibly reports incomplete collection; original hash/event sheets preserved; repeat/cancel/locked-save behavior tested. No empty-copy-only milestone claimed as completion. |
| 2 | Resolve actual portal section-readiness/discovery failures using authorized live evidence, then demonstrate the attorney download/rerun. | R032-R040; O#12/#13/#15, O#14 user acceptance | Preserve existing files/browser; inspect only when an authorized surface is available. Verify advertised originals, partial diagnostics and resume; do not weaken completeness checks or reprint dockets as substitutes. |
| 3 | Make a fresh user's governed catalog loop usable through case settings and existing rule service controls. | R005/R016-R023/R058; O#9 | Populate eight variables, author a human draft, preview/dry-run, activate, reload/backfill, review a matched proposal and reopen durable state. Resolve YAML/SQL policy; preserve the current history. Click-input feature can follow as its own requested slice. |
| 4 | Complete cluster/subgroup review and reversible decision history with workbook semantics. | R023-R025; O#9/#16, L#8 | Representative excerpts/rates, subset decisions, logged updates and preview/undo; no automatic classifications or event-sheet edits. |
| 5 | Complete nonblocking automatic scheduling and SMTP configuration through existing services and safe portal ownership. | R039/R042/R043; O#9, O#54 | Preserve the 60-second all-case due poll and active-job exclusion while making long runs cancellable/nonblocking; add secure settings/test delivery and retain partial history. External portal/email acceptance is reported separately. |
| 6 | Decide deferred scope: legacy command/templates and migration, installer, additional states, federal assessment. | R031/R047/R049-R056; L#28/#29/#22, O#10/#11 | Separate bounded requests; retain source authority and NC behavior. Federal assessment verifies current primary-source facts before provider work or spending. |

This ranking follows the explicit ledger and complete-document priorities in
U01/O#16/O#12. It is a recommendation, not authorization to implement an arbitrary
backlog feature. At the initial audit, no specific implementation task accompanied
the audit request.

For a later requested feature: name the selected IDs and observable acceptance;
inspect ownership; change contracts first only when public behavior requires it;
update production/mocks/composition/UI together; preserve worker ownership,
human gates, UTC timestamps and completed work; run affected behavior/seam tests,
boundary validation and `git diff --check`; report automated, disk and live
evidence separately. Use synthetic inputs/temporary databases. Documentation-only
edits need instruction/link review, not another whole application suite.

## Audit verification

### Baseline maintenance after the initial audit

The user's later workflow direction is recorded in the handoff's
[baseline-maintenance rules](docs/handoffs/oop-requirements-and-features-prompt.md#maintain-the-completed-baseline-efficiently).
The full historical audit is established here once. Future sessions compare
new evidence with the recorded refs/revisions, including newly discovered
branches, and reuse verification only when its tested source remains unchanged.
These engineering rules do not change R001-R059 or resolve the open product
questions. At the initial audit closeout, the agreed stopping point was this
requirements document and a feature recommendation led by the Excel master
ledger. O#57 subsequently requested the targeted mainline refresh recorded here.

The initial audit checks included full reachable-document history inventory and
per-parent comparison, issue-body/state retrieval,
production/UI/composition/test-source inspection, checkpoint-text comparison,
template metadata/hash inspection, aggregate destination/manifest checks, and
read-only Computer Use inventory. Its original validation results are preserved
below; the current refresh has a separate closeout record.

## Audited refs and complete document-change register

The following machine-derived tables are part of this same requirements
document. They make the exact coverage reproducible without a separate audit
file. Repeated aliases with identical before/after document blobs represent one
substantive document change; their separate commit lineage is retained.

### Exact ref tips

Local refs were read from the two working repositories and the independent O clone.
Remote branch/PR refs below are those advertised during the audit, not inferred from commit dates.

| Repository / surface | Refs (grouped only when tip is identical) | Full tip SHA |
|---|---|---|
| O working | `refs/heads/architect/extra-contracts`; `refs/remotes/origin/architect/extra-contracts` | `65bd8de5106ba99afd267abee082d73840c91bff` |
| O working | `refs/heads/feature/catalog` | `5fbe9ec0790429353b7801659e7ba4b4e841786d` |
| O working | `refs/heads/feature/diagnostics`; `refs/remotes/origin/feature/diagnostics` | `1cb416f63bec3ab8edb76ed9a218f54109806568` |
| O working | `refs/heads/feature/forms`; `refs/remotes/origin/feature/forms` | `0cd092fb93ecc75d712ceddc90e8a8589a8503ff` |
| O working | `refs/heads/feature/normalize`; `refs/remotes/origin/feature/normalize` | `3acc2969f2237da41c16f38240535a42ae8e436e` |
| O working | `refs/heads/feature/schedule`; `refs/remotes/origin/feature/schedule` | `ee826ddf6c45f553f25a5b94ca10f09bf4dea4f0` |
| O working | `refs/heads/integration/merged-production-features`; `refs/remotes/origin/integration/merged-production-features` | `e840197b056cf2ad9ca633d12d5c474ce858ab7e` |
| O working | `refs/heads/integration/production-wiring`; `refs/remotes/origin/integration/production-wiring` | `75e36629752be47bf45737c88070b3b8af115191` |
| O working | `refs/heads/main`; `refs/remotes/origin/HEAD`; `refs/remotes/origin/main` | `9473c09311099a7e4397176b7777d17c4d25cf85` |
| O working | `refs/heads/ui/screens` | `59e41a19a2539a8815e1724a47eaf2aadfd19580` |
| O working | `refs/remotes/origin/architect/contracts` | `ce44434470db21dc6b4c3639b8181b3d138e4743` |
| O working | `refs/remotes/origin/chore/remove-demo` | `07e97cdd3a5ccc52dadeab27bf5f674d4a2ab67d` |
| O working | `refs/remotes/origin/docs/parallel-sessions` | `890f78bccc57a4c9c2d1091735b59becebfd5db4` |
| O working | `refs/remotes/origin/feature/cases` | `efb0d401a6566188a4216e3293d5f6969e646644` |
| O working | `refs/remotes/origin/feature/catalog` | `5f2133c909bb61ac03d8da56b5014030b33946d8` |
| O working | `refs/remotes/origin/feature/docket` | `91586100f65b4c0468fa22660bbbf29c33748a11` |
| O working | `refs/remotes/origin/feature/intake` | `c1dcaddb95333486346b392685ee008f2fdb8db4` |
| O working | `refs/remotes/origin/feature/mail` | `2ef4022b2ccbe0d0d65c90f0ac06e979993c4ce1` |
| O working | `refs/remotes/origin/feature/notify` | `5447f9552be0f90e8dc50d1d2e502e426934eb17` |
| O working | `refs/remotes/origin/ui/screens` | `e8b642dcc3fadf2bb39741a601b459de777b923d` |
| L working | `refs/heads/fix/classifier-resume`; `refs/remotes/origin/fix/classifier-resume` | `e29e3a655a239cbae5747b3865536af3e5fe532c` |
| L working | `refs/heads/main`; `refs/remotes/origin/HEAD`; `refs/remotes/origin/main` | `c1b336b6c62817299ba78cedf982075ea48e7e01` |
| L working | `refs/heads/refactor/step-contract`; `refs/remotes/origin/refactor/step-contract` | `efede1c4e8b09e5c8164deae1b6f7322cefc1fa0` |
| L working | `refs/remotes/origin/click-to-identify-rule-authoring` | `5704e01436ff057dff940a2a3e431bff671677c7` |
| L working | `refs/remotes/origin/dev/review` | `ff0a3a820e38cdc16dc526f9da40d72f4d9bf57f` |
| L working | `refs/remotes/origin/poc/event-tagger` | `2478dd4d36d4467856d987ebe0c7727323c8d301` |
| O independent clone | `refs/heads/adoption/template-preparation-20261015-225944` | `8c51fb662eab49e3b0806e50bf126a8dbcc9e846` |
| O independent clone | `refs/heads/backup/pre-template-20261015-225944`; `refs/remotes/origin/backup/pre-template-20261015-225944` | `172967881fad167d5da9121bc325ff6b74866e0b` |
| O advertised | `refs/heads/architect/contracts` | `ce44434470db21dc6b4c3639b8181b3d138e4743` |
| O advertised | `refs/heads/architect/extra-contracts` | `65bd8de5106ba99afd267abee082d73840c91bff` |
| O advertised | `refs/heads/chore/remove-demo` | `07e97cdd3a5ccc52dadeab27bf5f674d4a2ab67d` |
| O advertised | `refs/heads/docs/parallel-sessions` | `890f78bccc57a4c9c2d1091735b59becebfd5db4` |
| O advertised | `refs/heads/feature/cases` | `efb0d401a6566188a4216e3293d5f6969e646644` |
| O advertised | `refs/heads/feature/catalog` | `5f2133c909bb61ac03d8da56b5014030b33946d8` |
| O advertised | `refs/heads/feature/diagnostics` | `1cb416f63bec3ab8edb76ed9a218f54109806568` |
| O advertised | `refs/heads/feature/docket` | `91586100f65b4c0468fa22660bbbf29c33748a11` |
| O advertised | `refs/heads/feature/forms` | `0cd092fb93ecc75d712ceddc90e8a8589a8503ff` |
| O advertised | `refs/heads/feature/intake` | `c1dcaddb95333486346b392685ee008f2fdb8db4` |
| O advertised | `refs/heads/feature/mail` | `2ef4022b2ccbe0d0d65c90f0ac06e979993c4ce1` |
| O advertised | `refs/heads/feature/normalize` | `3acc2969f2237da41c16f38240535a42ae8e436e` |
| O advertised | `refs/heads/feature/notify` | `5447f9552be0f90e8dc50d1d2e502e426934eb17` |
| O advertised | `refs/heads/feature/schedule` | `ee826ddf6c45f553f25a5b94ca10f09bf4dea4f0` |
| O advertised | `refs/heads/integration/merged-production-features` | `e840197b056cf2ad9ca633d12d5c474ce858ab7e` |
| O advertised | `refs/heads/integration/production-wiring` | `75e36629752be47bf45737c88070b3b8af115191` |
| O advertised | `refs/heads/main` | `9473c09311099a7e4397176b7777d17c4d25cf85` |
| O advertised | `refs/heads/ui/screens` | `e8b642dcc3fadf2bb39741a601b459de777b923d` |
| L advertised | `refs/heads/click-to-identify-rule-authoring` | `5704e01436ff057dff940a2a3e431bff671677c7` |
| L advertised | `refs/heads/dev/review` | `ff0a3a820e38cdc16dc526f9da40d72f4d9bf57f` |
| L advertised | `refs/heads/fix/classifier-resume` | `e29e3a655a239cbae5747b3865536af3e5fe532c` |
| L advertised | `refs/heads/main` | `c1b336b6c62817299ba78cedf982075ea48e7e01` |
| L advertised | `refs/heads/poc/event-tagger` | `2478dd4d36d4467856d987ebe0c7727323c8d301` |
| L advertised | `refs/heads/refactor/step-contract` | `efede1c4e8b09e5c8164deae1b6f7322cefc1fa0` |
| O advertised | `refs/heads/backup/pre-template-20261015-225944` | `172967881fad167d5da9121bc325ff6b74866e0b` |
| O advertised | `refs/pull/1/head` | `79b5faedad9078a0720f8a4551bec3fe497118fe` |
| O advertised | `refs/pull/2/head` | `91586100f65b4c0468fa22660bbbf29c33748a11` |
| O advertised | `refs/pull/3/head` | `75e36629752be47bf45737c88070b3b8af115191` |
| O advertised | `refs/pull/4/head` | `ee826ddf6c45f553f25a5b94ca10f09bf4dea4f0` |
| O advertised | `refs/pull/5/head` | `1cb416f63bec3ab8edb76ed9a218f54109806568` |
| O advertised | `refs/pull/6/head` | `0cd092fb93ecc75d712ceddc90e8a8589a8503ff` |
| O advertised | `refs/pull/7/head` | `5f2133c909bb61ac03d8da56b5014030b33946d8` |
| O advertised | `refs/pull/8/head` | `e840197b056cf2ad9ca633d12d5c474ce858ab7e` |
| L advertised | `refs/pull/32/head` | `d78a96f985934221c953239467986c22da9db2d5` |
| L advertised | `refs/pull/33/head` | `251b6051e0c60e100c43b60a135c4c03f112abfa` |
| L advertised | `refs/pull/34/head` | `5704e01436ff057dff940a2a3e431bff671677c7` |

### Historical document transitions

All non-merge documentation transitions are listed, including screened-out engineering changes.
Every merge was separately compared against each parent; no novel document resolution was found.
The source register explains substantive changes; matching aliases below have identical before/after document blobs.


**L** — 217 commits; 50 merges; 96 doc-touching commit trees; 37 distinct non-merge transitions; 81 historical paths; 138 unique blobs.

| Commit(s), including equivalent lineage | Changed paths | Classification |
|---|---|---|
| [cab6d42](https://github.com/whensley3rd/pro-se-litigation-engine/commit/cab6d42ac4b53a02d9ad1ab83b744d783999a6bb) | `README.md` | L00 |
| [1198589](https://github.com/whensley3rd/pro-se-litigation-engine/commit/1198589568c5f4426899e16d6cc369132609899d) | `.claude/commands/audit.md`; `.claude/commands/case-init.md`; `.claude/commands/case-status.md`; `.claude/commands/cite-check.md`; `.claude/commands/correspondence.md`; `.claude/commands/deadline.md`; `.claude/commands/discovery.md`; `.claude/commands/exhibit-index.md`; `.claude/commands/filing.md`; `.claude/commands/hearing-prep.md`; `.claude/commands/intake.md`; `.claude/commands/ledger.md`; `.claude/commands/menu.md`; `.claude/commands/strategy.md`; `.claude/skills/audit/SKILL.md`; `.claude/skills/chronological-ledger/SKILL.md`; `.claude/skills/citation-check/SKILL.md`; `.claude/skills/deadline-calculator/SKILL.md`; `.claude/skills/discovery/SKILL.md`; `.claude/skills/email-ingest/SKILL.md`; `.claude/skills/exhibit-index/SKILL.md`; `.claude/skills/file-naming/SKILL.md`; `.claude/skills/hearing-prep/SKILL.md`; `.claude/skills/mecklenburg-local/SKILL.md`; `.claude/skills/nc-rcp/SKILL.md`; `.claude/skills/nc-rpc/SKILL.md`; `.claude/skills/pleading-drafting/SKILL.md`; `BOOTSTRAP.md`; `CLAUDE.md`; `LESSONS_LEARNED.md`; `cases/README.md`; `cases/_TEMPLATE/README.md`; `reference/README.md`; `requirements.txt`; `templates/case-claude-template.md`; `templates/case-lessons-learned-template.md`; `templates/correspondence/email-to-oc-template.md`; `templates/correspondence/public-records-request-template.md`; `templates/exhibits/exhibit-cover-template.md`; `templates/hearing-skill-template.md`; `templates/motions/motion-template.md`; `templates/motions/response-template.md`; `templates/notices/notice-of-hearing.md`; `templates/proposed-orders/proposed-order-template.md` | L01 |
| [1e5de44](https://github.com/whensley3rd/pro-se-litigation-engine/commit/1e5de44fcda30426ef792f1e052742390dce8b89) | `requirements.txt` | Dependency/implementation description; no new product requirement |
| [5d4d8ec](https://github.com/whensley3rd/pro-se-litigation-engine/commit/5d4d8ec9e88f6ad38e1625f52c57f8f4148a08ed); [438c9bc](https://github.com/whensley3rd/pro-se-litigation-engine/commit/438c9bc7bbbf9531f372935c77efb3d97f015a83) | `requirements.txt` | Dependency-only office extraction change; implementation evidence |
| [994967a](https://github.com/whensley3rd/pro-se-litigation-engine/commit/994967a5c84806c5b9f8ed36ffac2e4673fa9679); [dec4c84](https://github.com/whensley3rd/pro-se-litigation-engine/commit/dec4c84b104248455ebdcf2fe709b3933c824027) | `requirements.txt` | OCR dependencies; implementation evidence |
| [bb687a6](https://github.com/whensley3rd/pro-se-litigation-engine/commit/bb687a62635256e32b555d77f88b235106e332a3); [5a7bcb4](https://github.com/whensley3rd/pro-se-litigation-engine/commit/5a7bcb41a1a795e689e1920588749ea0fb3fcf28) | `CATALOGING_REVISION_SPEC.md`; `CLAUDE.md` | L02 |
| [4a34da3](https://github.com/whensley3rd/pro-se-litigation-engine/commit/4a34da3f1211512311de88b8aab0f91592bc4a75); [5519509](https://github.com/whensley3rd/pro-se-litigation-engine/commit/55195094cc92b3ff63721e1fb2ce38d34c4209a8) | `CATALOGING_RULES_DESIGN.md`; `CATALOGING_RULES_DESIGN_v2.md`; `SCANNER_OPERATING_RULES.md` | L03 |
| [e47ac76](https://github.com/whensley3rd/pro-se-litigation-engine/commit/e47ac76ac604748dbebc4008ec916376b3448657); [26237d4](https://github.com/whensley3rd/pro-se-litigation-engine/commit/26237d453776403e834a0b5cbbb9da1dc1cd2de4) | `CATALOGING_REVISION_SPEC.md`; `CATALOGING_RULES_DESIGN.md`; `CATALOGING_RULES_DESIGN_v2.md` (deleted/moved); `CLAUDE.md`; `CLAUDE_CODE_REVISION_SPEC.md`; `LESSONS_LEARNED.md`; `LESSON_L14_auto_classification.md`; `REPO_MIGRATION_NOTES.md`; `SCANNER_OPERATING_RULES.md` | L04 |
| [96a64d0](https://github.com/whensley3rd/pro-se-litigation-engine/commit/96a64d0c284b94d2d9fbced232e20aa67f903454); [92f4870](https://github.com/whensley3rd/pro-se-litigation-engine/commit/92f4870c79b35ca22cfed495a0527696cd45cf22) | `CLAUDE.md` | Engineering pre-commit rule |
| [6cef4da](https://github.com/whensley3rd/pro-se-litigation-engine/commit/6cef4da9210b7fcc693b9d66d715ef2ad26fce47); [ff0a3a8](https://github.com/whensley3rd/pro-se-litigation-engine/commit/ff0a3a820e38cdc16dc526f9da40d72f4d9bf57f) | `CODEBASE_REVIEW_2026-05-06.md` | Historical code audit; implementation/gap evidence |
| [a4a02cb](https://github.com/whensley3rd/pro-se-litigation-engine/commit/a4a02cb15dbfa4b50c84dabf3ceaba7365ed5533); [2068915](https://github.com/whensley3rd/pro-se-litigation-engine/commit/20689152f68e95765225e789f2f743cdcd67eb33) | `CLAUDE_CODE_REVISION_SPEC.md` (deleted/moved); `LESSON_L14_auto_classification.md` (deleted/moved); `README.md`; `REPO_MIGRATION_NOTES.md` (deleted/moved); `old/migrations/REPO_MIGRATION_NOTES_2026-05-04.md`; `old/superseded_designs/CLAUDE_CODE_REVISION_SPEC_2026-05-04.md`; `old/superseded_designs/LESSON_L14_auto_classification_2026-05-04.md` | L05 |
| [229ed7d](https://github.com/whensley3rd/pro-se-litigation-engine/commit/229ed7d0d44b042ba781f73ed9a35a2b8eae4bd5); [90adff1](https://github.com/whensley3rd/pro-se-litigation-engine/commit/90adff1b6ae87e664f65b1b3664c9d44577e5dfd) | `requirements.txt` | Dependency/hook maintenance |
| [d997e95](https://github.com/whensley3rd/pro-se-litigation-engine/commit/d997e95ad0314652a78ab2154fc627c481bef023); [ccb94db](https://github.com/whensley3rd/pro-se-litigation-engine/commit/ccb94db066254b49ec4b903ed1e76704d7f09a25) | `requirements.txt` | Dependency/runtime fix description |
| [ed2ed5d](https://github.com/whensley3rd/pro-se-litigation-engine/commit/ed2ed5da009c96fe80c0fbd04c911b4bf7efd6fd); [8132dc9](https://github.com/whensley3rd/pro-se-litigation-engine/commit/8132dc94cf71c85c2b960dd765d4e485db89a634) | `README.md` | Historical test-harness description |
| [4e3fb5b](https://github.com/whensley3rd/pro-se-litigation-engine/commit/4e3fb5ba87110963f281f9dc6824455040dc1218); [6dca44f](https://github.com/whensley3rd/pro-se-litigation-engine/commit/6dca44f656d3116288cd0613b31753cd9fe06d88) | `docs/spec_gate/01_conformance_diff.md`; `docs/spec_gate/02_migration_plan.md`; `docs/spec_gate/03_vocabulary_draft.csv`; `docs/spec_gate/03_vocabulary_draft.md`; `docs/spec_gate/04_doc_type_registry_draft.md`; `docs/spec_gate/README.md` | L06 |
| [c30bafc](https://github.com/whensley3rd/pro-se-litigation-engine/commit/c30bafc493ef9f8e1d383968969ca4d5b0221986); [0457be6](https://github.com/whensley3rd/pro-se-litigation-engine/commit/0457be64661fabf21abe549174ce4d8b6ef05cf4) | `docs/spec_gate/01_conformance_diff.md`; `docs/spec_gate/02_migration_plan.md`; `docs/spec_gate/03_vocabulary_draft.csv`; `docs/spec_gate/03_vocabulary_draft.md`; `docs/spec_gate/04_doc_type_registry_draft.md`; `docs/spec_gate/README.md` | L07 |
| [f3096e4](https://github.com/whensley3rd/pro-se-litigation-engine/commit/f3096e42799ed65483e0215c510ab9d7e7103197); [decb51e](https://github.com/whensley3rd/pro-se-litigation-engine/commit/decb51edc9cc1d5eb5d27f324c2e744e318deed7) | `docs/spec_gate/02_migration_plan.md`; `docs/spec_gate/README.md` | L08 |
| [0a41874](https://github.com/whensley3rd/pro-se-litigation-engine/commit/0a4187495c1b5a11926f2ca204abf1eea767efc1); [56d7d2a](https://github.com/whensley3rd/pro-se-litigation-engine/commit/56d7d2a658af2969e53e10d8c94b2333df7a01a8) | `CLAUDE.md`; `reference/README.md`; `reference/portal/README.md` | L09 |
| [6bb5faa](https://github.com/whensley3rd/pro-se-litigation-engine/commit/6bb5faa1891ae0afcd48f39944b6bc4df65ecb79); [a076a13](https://github.com/whensley3rd/pro-se-litigation-engine/commit/a076a13ad89c7d25a4d59504674b1cb563c8b15e) | `README.md` | L10 |
| [e8930b5](https://github.com/whensley3rd/pro-se-litigation-engine/commit/e8930b5526508825bc7055fcc623fc7f953363cc); [ac6a2e1](https://github.com/whensley3rd/pro-se-litigation-engine/commit/ac6a2e1caed86438e26d3ed8a9119f5faa42619e) | `cases/20-CVD-6144/CLAUDE.md`; `cases/20-CVD-6144/rules/README.md`; `cases/_TEMPLATE/README.md`; `cases/_TEMPLATE/rules/README.md` | L11 |
| [6fe9760](https://github.com/whensley3rd/pro-se-litigation-engine/commit/6fe9760ed8de19ddc9a8676d814f0be01a579dc1); [5acfef2](https://github.com/whensley3rd/pro-se-litigation-engine/commit/5acfef2a3edef60644d6f33d34381a3f811a0bd9) | `reference/portal/README.md` | L12 |
| [e39714e](https://github.com/whensley3rd/pro-se-litigation-engine/commit/e39714e6516d265d3a8ad4134b290d9f74fc2b17); [1e8b497](https://github.com/whensley3rd/pro-se-litigation-engine/commit/1e8b49746426507debb701cec1a53b9134130442) | `README.md` | L13 |
| [8308b2d](https://github.com/whensley3rd/pro-se-litigation-engine/commit/8308b2db1562037dce3f10d2acd1bc34407145c1); [c9efa56](https://github.com/whensley3rd/pro-se-litigation-engine/commit/c9efa56408b3415af57d2f2c00fe095f7ad5aac8) | `reference/portal/README.md` | L14 |
| [9ca5d3f](https://github.com/whensley3rd/pro-se-litigation-engine/commit/9ca5d3fb2a61245634f8e88de6baae04429fe80c); [895c643](https://github.com/whensley3rd/pro-se-litigation-engine/commit/895c64378d1cfd473caf608ed2960a70233825e4) | `CATALOGING_REVISION_SPEC.md`; `CLAUDE.md`; `SCANNER_OPERATING_RULES.md`; `docs/spec_gate/01_conformance_diff.md`; `docs/spec_gate/02_migration_plan.md`; `docs/spec_gate/03_vocabulary_draft.md`; `docs/spec_gate/04_doc_type_registry_draft.md`; `docs/spec_gate/README.md` | L15 |
| [5a45381](https://github.com/whensley3rd/pro-se-litigation-engine/commit/5a4538198f5addbfc0bbb4796ed4fe61f6bde18c); [8c2dd17](https://github.com/whensley3rd/pro-se-litigation-engine/commit/8c2dd17a23542f66150a67174941b2b7de53f7ff) | `CATALOGING_RULES_DESIGN.md`; `CLAUDE.md`; `docs/spec_gate/02_migration_plan.md`; `docs/spec_gate/README.md` | L16 |
| [840b1ca](https://github.com/whensley3rd/pro-se-litigation-engine/commit/840b1cafe7df026ed52b557f92aca29e3e8fe2da); [cac0ef6](https://github.com/whensley3rd/pro-se-litigation-engine/commit/cac0ef6b018bd53c3dabb96aa9e4cd7742fbc24a) | `CATALOGING_REVISION_SPEC.md`; `CATALOGING_RULES_DESIGN.md`; `docs/spec_gate/02_migration_plan.md`; `docs/spec_gate/03_vocabulary_draft.csv`; `docs/spec_gate/03_vocabulary_draft.md`; `docs/spec_gate/04_doc_type_registry_draft.md`; `docs/spec_gate/README.md` | L17 |
| [0493762](https://github.com/whensley3rd/pro-se-litigation-engine/commit/04937623f273070e708d421211df0b3db9612df2); [41eb83e](https://github.com/whensley3rd/pro-se-litigation-engine/commit/41eb83e3e4111b251b7e629ae8fe8223d2ec767f) | `docs/spec_gate/README.md`; `docs/spec_gate/registry_review/README.md`; `docs/spec_gate/registry_review/bank_statement.yaml`; `docs/spec_gate/registry_review/motion_draft.yaml`; `docs/spec_gate/registry_review/motion_filed.yaml`; `docs/spec_gate/registry_review/unknown_pending_review.yaml` | L18 |
| [fe6ce7a](https://github.com/whensley3rd/pro-se-litigation-engine/commit/fe6ce7a6cf1ce731c47d02ef4fa2b55b2976d8bd); [05ef415](https://github.com/whensley3rd/pro-se-litigation-engine/commit/05ef415f00d6a68570414740c8112a6c94058f4f) | `app/doc_types/bank_statement.yaml`; `app/doc_types/motion_draft.yaml`; `app/doc_types/motion_filed.yaml`; `app/doc_types/unknown_pending_review.yaml`; `docs/spec_gate/registry_review/README.md`; `docs/spec_gate/registry_review/bank_statement.yaml` (deleted/moved); `docs/spec_gate/registry_review/motion_draft.yaml` (deleted/moved); `docs/spec_gate/registry_review/motion_filed.yaml` (deleted/moved); `docs/spec_gate/registry_review/unknown_pending_review.yaml` (deleted/moved) | L19 |
| [27d91ee](https://github.com/whensley3rd/pro-se-litigation-engine/commit/27d91ee2815f202f2dee1fcd2131f86ac5886d0c); [131e4dd](https://github.com/whensley3rd/pro-se-litigation-engine/commit/131e4dd8f6a4acbcffef9e00f042b9b59b588913) | `requirements.txt` | Classifier dependency addition; implementation evidence |
| [ce67bcc](https://github.com/whensley3rd/pro-se-litigation-engine/commit/ce67bcc71e5bc66c915116e09bd1eb7b63385634); [d4995af](https://github.com/whensley3rd/pro-se-litigation-engine/commit/d4995af97109368a78ff26fe7540c2a1deb17f60) | `README.md` | L20 |
| [465290d](https://github.com/whensley3rd/pro-se-litigation-engine/commit/465290da96b77531373ee850f10a46f7d24368dc); [a49ee71](https://github.com/whensley3rd/pro-se-litigation-engine/commit/a49ee7179ba388bcecc9f32b64ac74ed7e6fee7e) | `README.md` | L21 |
| [fbf5386](https://github.com/whensley3rd/pro-se-litigation-engine/commit/fbf5386a73aec2faa6e54275aa9a4230eb69755d); [94c0751](https://github.com/whensley3rd/pro-se-litigation-engine/commit/94c075164a0f9fb310062bbdff12f86a482aeb95) | `README.md`; `packaging/THIRD-PARTY-NOTICES.txt`; `packaging/licenses/Tesseract-LICENSE-Apache-2.0.txt` | L21 |
| [850ba38](https://github.com/whensley3rd/pro-se-litigation-engine/commit/850ba3807b09c09bdf0e6125bdc247eb3a64adbc) | `README.md`; `app/assets/fonts/OFL.txt`; `packaging/THIRD-PARTY-NOTICES.txt` | L22 |
| [ec6a32c](https://github.com/whensley3rd/pro-se-litigation-engine/commit/ec6a32ccc444b9da11604167a9a748de06fc7f17) | `SECURITY-REVIEW.md` | L23 |
| [d78a96f](https://github.com/whensley3rd/pro-se-litigation-engine/commit/d78a96f985934221c953239467986c22da9db2d5) | `SECURITY-REVIEW.md` | L23 |
| [5704e01](https://github.com/whensley3rd/pro-se-litigation-engine/commit/5704e01436ff057dff940a2a3e431bff671677c7) | `CATALOGING_RULES_DESIGN.md`; `CLAUDE.md`; `LESSONS_LEARNED.md`; `SCANNER_OPERATING_RULES.md`; `docs/assistant_instructions/chatgpt_project_instructions.md`; `docs/assistant_instructions/claude_project_description.md`; `docs/spec_gate/02_migration_plan.md` | L24 |
| [d553a6b](https://github.com/whensley3rd/pro-se-litigation-engine/commit/d553a6b9fd752eb4b45cc3b2eba167a0d7b67f5b) | `CLAUDE.md`; `docs/assistant_instructions/chatgpt_project_instructions.md`; `docs/assistant_instructions/claude_project_description.md` | L25 |

**O** — 60 commits; 20 merges; 28 doc-touching commit trees; 15 distinct non-merge transitions; 23 historical paths; 36 unique blobs.

| Commit(s), including equivalent lineage | Changed paths | Classification |
|---|---|---|
| [6c7fa6c](https://github.com/whensley3rd/pro-se-engine-oop/commit/6c7fa6cff9d9d142ec16b8285ace028570a12d80) | `CLAUDE.md`; `PROMPTS.md`; `README.md` | O00 |
| [ce44434](https://github.com/whensley3rd/pro-se-engine-oop/commit/ce44434470db21dc6b4c3639b8181b3d138e4743) | `README.md` | O01 |
| [c1dcadd](https://github.com/whensley3rd/pro-se-engine-oop/commit/c1dcaddb95333486346b392685ee008f2fdb8db4) | `README.md` | Intake dependency instructions |
| [07e97cd](https://github.com/whensley3rd/pro-se-engine-oop/commit/07e97cdd3a5ccc52dadeab27bf5f674d4a2ab67d) | `README.md` | Template demonstration explicitly removed; not product backlog |
| [890f78b](https://github.com/whensley3rd/pro-se-engine-oop/commit/890f78bccc57a4c9c2d1091735b59becebfd5db4) | `PROMPTS.md` | O02 |
| [f8f39e8](https://github.com/whensley3rd/pro-se-engine-oop/commit/f8f39e8e1dd7fec0ba02d57f4c4881639ea30cf6) | `README.md` | O03 |
| [02438dd](https://github.com/whensley3rd/pro-se-engine-oop/commit/02438ddaabf3648ac6041520251ef82e455535a2) | `README.md` | O03 |
| [16c0ad6](https://github.com/whensley3rd/pro-se-engine-oop/commit/16c0ad6432b2dbdee42e676245ae51dd1a8d54c6) | `README.md` | O04 |
| [e8b642d](https://github.com/whensley3rd/pro-se-engine-oop/commit/e8b642dcc3fadf2bb39741a601b459de777b923d) | `README.md` | Mock/testing description; not production acceptance |
| [78472cc](https://github.com/whensley3rd/pro-se-engine-oop/commit/78472cc8d621af3cfc6f89c34f3adce6fbf021ff) | `PROMPTS.md` | O04 |
| [75e3662](https://github.com/whensley3rd/pro-se-engine-oop/commit/75e36629752be47bf45737c88070b3b8af115191) | `CLAUDE.md`; `README.md` | O05 |
| [2876671](https://github.com/whensley3rd/pro-se-engine-oop/commit/287667163d136b00e15dae4d266c8a1c5658b701) | `data/doc_types/bank_statement.yaml`; `data/doc_types/motion_draft.yaml`; `data/doc_types/motion_filed.yaml`; `data/doc_types/unknown_pending_review.yaml`; `data/vocabulary.csv` | O06 |
| [e840197](https://github.com/whensley3rd/pro-se-engine-oop/commit/e840197b056cf2ad9ca633d12d5c474ce858ab7e) | `README.md` | O07 |
| [1729678](https://github.com/whensley3rd/pro-se-engine-oop/commit/172967881fad167d5da9121bc325ff6b74866e0b) | `README.md`; `docs/docket-case-files.md`; `docs/docket-download-recovery.md`; `docs/docket-pagination.md`; `docs/docket-worker-foundation.md`; `docs/docket-workspaces.md`; `docs/issues/case-file-downloads.md`; `docs/issues/human-readable-master-ledger.md`; `docs/issues/missed-consent-order-21CVS002048-910.md`; `docs/issues/pagination-counts.md`; `docs/issues/worker-integration.md`; `docs/prompts/claude-pacer-assessment.txt` | O08 |
| `8c51fb662eab49e3b0806e50bf126a8dbcc9e846` (local branch) | `AGENTS.md`; `docs/template-adoption/README.md`; `docs/template-adoption/VERIFICATION.md`; `workflow/requirements-work-packets.txt` | O09 |
| [dcdc01d](https://github.com/whensley3rd/pro-se-engine-oop/commit/dcdc01d3191cfb711aab5858cc8438fa801e9ce3) and requirement-relevant post-baseline mainline changes | `src/features/docket.py`; `src/features/_docket_{api,documents,files,pagination}.py`; `src/features/normalize.py`; `src/features/notify.py`; `src/ui/screens/schedule.py`; `docs/docket-case-files.md` | O10 |

### Initial audit verification results

- Application boundary validation: `python -B tools/validate_boundaries.py`
  returned **Boundaries OK**, exit 0. No runtime application was started.
- `git diff --check` passed, exit 0, for tracked working-tree changes.
  Because this new document is untracked, it was also checked independently
  for trailing whitespace, checklist/history IDs, lifecycle/table consistency,
  relative links and source-commit references. All 59 IDs have history entries;
  150 Markdown links were reviewed and all 87 distinct linked source commits
  resolve locally. No document-review errors were found. The no-index comparison
  against NUL reports a new-file difference (exit 1), with no whitespace-error
  diagnostics; it is not an application-test result.
- SHA-256 comparison before/after the audit confirmed **109/109 application,
  contract, test, data and tool files unchanged in raw bytes**. The original
  workbook's SHA-256 remains the value recorded above. Existing working-tree
  changes, branches, databases and running app/browser were preserved.
- The only new application-workspace deliverable is `REQUIREMENTS.md`. No
  application suite was rerun for this documentation-only audit; the 790-test
  baseline remains explicitly historical. No commit, push, issue update,
  template activation, migration or deployment was performed.

### Documentation closeout

The later workflow update changes only this document and the local handoff.
The historical audit, source/test provenance, unresolved decisions and stable
requirement IDs are retained. Closeout checks cover document links/anchors,
checklist/history consistency, whitespace and preservation of other workspace
files. The existing boundary result is reused because application code is
unchanged; no application suite or full historical audit is repeated.

Closeout validation passed: both documents have clean whitespace and valid
local links/anchors; all 59 checklist IDs match their history entries;
`git diff --check` passed. SHA-256 comparison confirmed the other 124 tracked
and non-ignored workspace files remained unchanged during this update.

### Subsequent documentation delivery

The user subsequently requested commit, merge and push of the completed work.
That delivery covers this requirements baseline and the local handoff only;
the earlier application changes remain preserved in the working tree and at
checkpoint O08. The audit refs, working-tree observations and verification
statements above describe their recorded snapshots before this separate Git
delivery. Publication does not complete the missing product features or their
live acceptance.

### Incremental refresh verification (2026-10-21)

This refresh changes only `REQUIREMENTS.md`. The recorded main baseline is an
ancestor of the fetched `origin/main` tip in O10; the relevant merged changes,
later issue states, stable requirement links, current case-tree path and distinct
live-result scopes were checked against GitHub and repository source. The older
on-disk counts remain dated initial-audit evidence; no current disk or live
portal/email acceptance is claimed.

- `python tools/validate_boundaries.py`: **Boundaries OK**.
- `python -m pytest`: collection stopped with six environment errors because
  `playwright` and `tkinter` are unavailable in this runner. `pytest` itself was
  installed from the existing `pytest>=8` dev requirement; no project dependency
  files changed, and no test assertions ran.
- `git diff --check` passed. A document consistency check confirmed all 59
  checklist IDs have history entries, issues #44–#57 are mapped, local links and
  anchors resolve, and post-baseline commit citations resolve. The earlier O08
  backup commit link was separately verified through GitHub because it is not
  reachable in this checkout.
