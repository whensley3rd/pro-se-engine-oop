# Attorney searches without an initial court case number

The Docket tab's top context now accepts a named workspace, such as Bannon.
Select Docket, enter the workspace name above, click New workspace, then save
an Attorney bar number search. The search collects all matching case numbers.
Neither creating the workspace nor saving/running that search requires an
individual court case number. Existing case workspaces/searches remain
selectable and are not moved between workspaces.

Contracts changed first: CaseRegistry.create_workspace(session, name) creates
a named collection. Case appends a backward-compatible workspace_name field,
display_name and path-safe folder_name properties. A named workspace has an
empty case_number and initial settings.case_no; no placeholder number is used.
Canonical case-number parsing and create_case stay strict for individual cases.
Both mock and production registries implement the new contract.

Production SQLite permits either a case_number or workspace_name in the cases
table. An old database is migrated transactionally at service construction.
The table rebuild disables FK cascades, preserves ids/settings/searches/runs
and the autoincrement sequence, checks FK integrity, then restores enforcement.
Failure rolls back. Subsequent worker-owned connections read the same workspace.
All migration verification used temporary databases; the running app and user's
database/browser were not opened or restarted for this change.

On Docket, the top row says Workspace/New workspace and routes creation to the
new contract. Other tabs retain Case/New case. Saved searches still carry the
workspace's stable internal id; attorney queries use only their bar number.
New workspaces use a stable Workspace<id> default normalization folder so empty
case_number values cannot merge outputs. Existing court-case paths and docket
download paths remain unchanged.

Focused verification: 100 passed, 1 intermittent Tk startup skip; the skipped
intake case-selection check passed alone in a fresh process. Checks cover the
new workspace contracts, real old-schema migration/rollback and preserved
history, the top-row UI and existing case workflow, an attorney workspace
search/download spanning two cases, worker-owned SQLite/browser resources,
and directly affected default normalization paths. No unrelated full-suite,
OCR or portal-adapter rerun was performed. Boundaries and git diff --check pass.

The existing open missing-Consent-Order issue #15 and its pending download-error
question remain separate. This change does not claim to recover that live PDF.
