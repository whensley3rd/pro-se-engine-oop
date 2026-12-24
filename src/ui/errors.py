"""The one place where raw exceptions become human-readable text.

Feature modules raise ``contracts`` exceptions; this module decides what the
user sees. Keep it a flat table so the translation boundary is reviewable.
An entry is either a fixed string or a callable that renders the exception's
machine data (a tool name, a list of problems) into the message.
"""

from __future__ import annotations

from typing import Callable
from tkinter import TclError
from contracts.rule_authoring import RuleAuthoringError

from contracts import (
    InvalidTemplateError,
    ProjectionFolderError,
    ProjectionError,
    InvalidAuditError,
    AuditError,
    EmptyRecatalogError,
    RecatalogError,
    UndoConflictError,
    LedgerError,
    LedgerLockedError,
    LedgerNotConfiguredError,
    LedgerSheetError,
    LedgerTemplateError,
    AppError,
    BrowserUnavailableError,
    CaptchaUnsolvedError,
    CaseAlreadyExistsError,
    CaseNotFoundError,
    ClassListLoadError,
    DocClassError,
    FolderTreeError,
    InvalidAssignmentError,
    UnknownClassError,
    CredentialsNotFoundError,
    DeliveryError,
    FormsAbortedError,
    FormsSiteError,
    ImportAbortedError,
    IntakeAbortedError,
    InvalidScheduleError,
    InvalidCaseNumberError,
    InvalidWorkspaceNameError,
    WorkspaceAlreadyExistsError,
    InvalidCredentialsError,
    InvalidRecipientError,
    InvalidRuleError,
    InvalidSearchError,
    IncompleteCollectionError,
    InvalidSettingsError,
    MailAuthError,
    MailTransportError,
    MasterKeyMissingError,
    MissingTemplateVariablesError,
    NoChangesError,
    NormalizeAbortedError,
    NotConfiguredError,
    NotConnectedError,
    PortalError,
    ProposalStateError,
    RegistryLoadError,
    RootNotFoundError,
    RuleStateError,
    RunNotFoundError,
    RunStartError,
    RunStateError,
    ScheduleAbortedError,
    SearchAbortedError,
    SearchNotFoundError,
    SessionExpiredError,
    SourceNotFoundError,
    StorageError,
    ToolUnavailableError,
    UnknownCountyError,
    UnknownDocError,
    UnknownDocTypeError,
    UnknownFileError,
    UnknownProposalError,
    UnknownRuleError,
    UnknownRunError,
    UserAlreadyExistsError,
    VocabularyError,
    WeakPasswordError,
)

Message = str | Callable[[BaseException], str]


def _problems(prefix: str) -> Callable[[BaseException], str]:
    def render(exc: BaseException) -> str:
        problems = getattr(exc, "problems", ())
        return f"{prefix} {'; '.join(problems)}" if problems else prefix

    return render


def _blocked_folders(exc: BaseException) -> str:
    blocked = ", ".join(getattr(exc, "blocked", ()))
    return f"No folders were created. A file is in the way of: {blocked}."


def _missing_variables(exc: BaseException) -> str:
    missing = ", ".join(getattr(exc, "missing", ()))
    return f"Fill in the case settings before classifying. Empty: {missing}."


def _tool(exc: BaseException) -> str:
    return f"A required tool is not installed: {getattr(exc, 'tool', '?')}. Install it and try again; nothing was written."


def _invalid_search(exc: BaseException) -> str:
    messages = {
        "label": "Enter a label for the saved search.",
        "mode": "Choose a search mode.",
        "bar_number": "Attorney bar number mode needs a bar number, or choose Party name. Dates are optional.",
        "case_number": "Case number mode needs a case number. Dates are optional.",
        "last_name": "Party name mode needs a last name and a first name. Dates are optional.",
        "first_name": "Party name mode needs a first name as well as a last name. Dates are optional.",
        "filing_dates": "Filing date range mode needs a filed-from or filed-to date. For no dates, choose a name/number mode.",
        "filing_date_order": "Filed-from must be on or before filed-to. Either date can be left blank.",
        "dob_order": "Birth-date-from must be on or before birth-date-to. Either date can be left blank.",
        "dob_mode": "Birth-date filters apply to Party name or Case number searches. Switch modes or leave birth dates blank.",
        "status": "Case status must match the portal's list (for example Pending or PEND), or be left blank.",
    }
    return messages.get(getattr(exc, "field", ""), "Check the required fields for the selected mode. Dates are optional for name and number searches.")


def _incomplete_collection(exc: BaseException) -> str:
    message = f"Collection incomplete: pagination failed at {getattr(exc, 'scope', 'results')}, page {getattr(exc, 'page', '?')}."
    run = getattr(exc, "run", None)
    result = getattr(exc, "print_result", None)
    if run is not None:
        message += f" Run {run.id} failed; {run.cases_seen} case(s) stored, {run.changes_found} change(s)."
    if result is not None:
        message += f" Docket PDFs: {result.saved} saved, {result.failed} failed, under {result.dest_folder}."
        f = result.filings
        message += (f" Filings: {f.discovered} discovered, {f.saved} saved, {f.already_present} already present, "
                    f"{f.unavailable} unavailable, {f.failed} failed.")
    diagnostic = getattr(exc, "diagnostics", None)
    if diagnostic:
        message += (f" {diagnostic.listing_kind}: expected {diagnostic.expected}, actual {diagnostic.actual}; "
                    f"{diagnostic.unique_cases} unique cases (pager total {diagnostic.pager_total}, widget total {diagnostic.widget_total}).")
    message += f" Reason: {getattr(exc, 'reason', 'unknown')}."
    return message + " Results already saved are kept. Retry to collect the remaining cases."


def _rule_authoring_error(exc: BaseException) -> str:
    messages = {
        "rule_id": "Enter a rule ID before beginning the draft.",
        "target": "Choose Required, Forbidden or Field before selecting PDF text.",
        "anchor_class": "Choose an anchor class from the document type's list for this required term.",
        "field": "Choose a field declared by the selected document type.",
        "extractor_outside_window": "Choose a field value within the document's classification text window.",
        "extractor_self_test": "The extractor did not reproduce the selected value. Review its pattern and expected value, then save edits to test again.",
        "draft_identity": "The rule ID and document type cannot change within a draft. Close this editor and begin a new draft.",
        "audit_unavailable": "The rule action could not be recorded. Check storage and retry before continuing.",
        "stale_dry_run": "The tested rule version is no longer current. Confirm the current draft and run Dry-run again.",
        "dry_run_failed": "Dry-run did not pass. Review conflicts, extractor results and false-positive risks, correct the draft, then save, confirm and test again.",
        "dry_run_required": "Run a successful Dry-run on the confirmed draft before choosing Activate.",
        "confirmation_required": "Save any edits and choose Confirm draft before running Dry-run.",
        "paused_run": "The classifier must be paused on this file. Close the editor and open it from the current classifier pause.",
        "pause_target": "Rule authoring is available only for an unknown or incomplete classification.",
        "pdf_required": "Choose a paused PDF file to create a rule from its text.",
        "draft_owner": "This draft belongs to another session. Sign in again and begin your own draft.",
        "stale_pause": "The classifier pause has changed. Close the editor and reopen it from the current pause.",
        "stale_doc_type": "The document type changed in the registry. Close this editor and begin a new draft.",
        "readable_pdf_required": "The PDF could not be read. Check the source file before trying again.",
        "page": "Choose an existing page number from this PDF.",
        "page_number": "Enter a whole page number.",
        "box": "Click a word or drag a rectangle within the displayed PDF page.",
        "box_bounds": "Keep the entire selection within the displayed PDF page.",
        "text_selection": "No usable text was selected. Click a printed word or drag across a text value.",
        "text_order": "Select one word or a continuous text range in reading order.",
        "field_context": "The selected value needs distinctive nearby text. Select the value beside its field label, or edit the extractor pattern.",
        "stale_version": "The saved rule version changed. Save edits, confirm the draft and run Dry-run again before activation.",
    }
    return messages.get(str(exc), "Could not complete the rule draft action. Review the draft and try again.")


# Most specific type first; ``describe_error`` walks this in order.
_MESSAGES: list[tuple[type[BaseException], Message]] = [
    # auth
    (InvalidCredentialsError, "Username or password is incorrect."),
    (UserAlreadyExistsError, "That username is already taken."),
    (WeakPasswordError, "Password is too weak. Use at least 8 characters."),
    (SessionExpiredError, "Your session has expired. Please log in again."),
    # cases
    (InvalidCaseNumberError, "That is not an NC case number. Try the form 20-CVD-6144 or 20CVD006144-590."),
    (InvalidWorkspaceNameError, "Enter a workspace name without control characters, such as Bannon. No case number is needed."),
    (WorkspaceAlreadyExistsError, "That workspace already exists. Select it from the workspace list."),
    (CaseAlreadyExistsError, "A case with that number already exists. Select it from the list."),
    (CaseNotFoundError, "That case no longer exists. Refresh the case list."),
    (InvalidSettingsError, "A setting is out of range. Confidence is 0 to 1; thresholds cannot be negative; the first pages OCR window must be at least 1."),
    # ledger
    (LedgerNotConfiguredError, "Set both ledger paths in Case settings first."),
    (LedgerTemplateError, "The original ledger is missing, unreadable, or holds drawings, charts or other content that saving would lose."),
    (LedgerLockedError, "The working ledger is open in Excel or just changed. Close it and sync again."),
    (LedgerSheetError, "The working ledger cannot be used: it belongs to another case, is damaged, or a catalog sheet header was changed."),
    (LedgerError, "The ledger could not be synced."),
    # recatalog
    (EmptyRecatalogError, "Say which documents to change, what to set, and why."),
    (UndoConflictError, "Those log entries cannot be undone: there is no change in that range, or a value changed again since."),
    (RecatalogError, "The change could not be made."),
    # audit
    (InvalidAuditError, "Records per phase must be at least 1, and the report folder must exist."),
    (AuditError, "The audit sample could not be drawn."),
    # projection
    (InvalidTemplateError, "The filename template in Case settings must use {doc_id} and only {event_date}, {doc_type}, {custodian}, {doc_id} or {original_stem}."),
    (ProjectionFolderError, "Choose an existing folder for the copies."),
    (ProjectionError, "The copies could not be made."),
    # intake
    (RootNotFoundError, "That folder does not exist. Choose an existing folder."),
    (UnknownFileError, "That file is not in this case's inventory."),
    (IntakeAbortedError, "Intake was stopped. Files already recorded are kept; run again to finish."),
    # normalize
    (SourceNotFoundError, "That source folder does not exist. Choose the folder to normalize."),
    (ToolUnavailableError, _tool),
    (NormalizeAbortedError, "Normalization was stopped. Files already normalized are kept; run again to finish."),
    # registry and vocabulary
    (RegistryLoadError, _problems("The doc-type registry failed to load; fix the registry files first.")),
    (UnknownDocTypeError, "That doc-type is not in the registry."),
    (VocabularyError, "That value is not in the controlled vocabulary."),
    # rules
    (RuleAuthoringError, _rule_authoring_error),
    (InvalidRuleError, _problems("The rule was not saved:")),
    (UnknownRuleError, "No rule has that id in this case."),
    (RuleStateError, "That rule cannot make that transition from its current status."),
    # classifier
    (MissingTemplateVariablesError, _missing_variables),
    (RunStartError, _problems("The run cannot start:")),
    (UnknownRunError, "That run no longer exists. Refresh the run list."),
    (RunStateError, "That action does not fit the run's current state. Check whether it is paused, complete or aborted."),
    # proposals
    (UnknownProposalError, "That proposal is not in this case. Refresh the list."),
    (ProposalStateError, "That proposal is not pending, or it needs a doc-type override before it can be promoted."),
    (UnknownDocError, "That inventory row is not in this case."),
    # filing classes
    (ClassListLoadError, _problems("The class table failed to load; fix data/classes.csv first.")),
    (UnknownClassError, "That class is not in the table. Refresh the list."),
    (InvalidAssignmentError, "Enter a reviewer and a reason, and pick a class the document does not already have."),
    (FolderTreeError, _blocked_folders),
    (DocClassError, "Could not complete the filing action."),
    # docket
    (InvalidSearchError, _invalid_search),
    (SearchNotFoundError, "That saved search no longer exists. Refresh the list."),
    (RunNotFoundError, "That search run no longer exists."),
    (BrowserUnavailableError, "Debug Chrome could not be reached. Use Open debug Chrome on the Docket tab; check that Chrome is installed and the configured debug URL is available."),
    (IncompleteCollectionError, _incomplete_collection),
    (PortalError, "The eCourts portal returned something unexpected. Try again later."),
    (CaptchaUnsolvedError, "The CAPTCHA was not solved. Run the search again and solve it in the browser."),
    (SearchAbortedError, "The search was stopped. Cases already fetched are kept."),
    # mail
    (CredentialsNotFoundError, "That credentials file does not exist or is not an OAuth client file."),
    (MailAuthError, "The mailbox refused the credentials, or consent was declined."),
    (NotConnectedError, "Connect to the mailbox first."),
    (MailTransportError, "The mailbox could not be reached. Check the connection and try again."),
    (ImportAbortedError, "Import was stopped. Messages already imported are kept."),
    # notify
    (NotConfiguredError, "Notification settings are incomplete. Set the SMTP server, sender and password first."),
    (MasterKeyMissingError, "The master key is missing, so the stored password cannot be read."),
    (InvalidRecipientError, "A recipient address is not valid."),
    (NoChangesError, "That run found no changes, so there is nothing to send."),
    (DeliveryError, "The email could not be delivered. Check the SMTP settings."),
    # schedule
    (InvalidScheduleError, "Intervals must be whole minutes, at least 5, with the maximum no less than the minimum."),
    (ScheduleAbortedError, "The scheduled batch was stopped. Searches already run are kept."),
    # forms
    (UnknownCountyError, lambda exc: f"{getattr(exc, 'county', '')!r} is not a North Carolina county. Pick one from the list."),
    (FormsSiteError, "The NC Courts site could not be reached or read. Try again later."),
    (FormsAbortedError, "The download was stopped. Files already saved are kept."),
    # generic
    (TclError, "Could not display the PDF page image. Try Show page again; if it still fails, close the editor and check the PDF."),
    (StorageError, "Could not reach storage. Try again in a moment."),
    (AppError, "Something went wrong."),
]


def describe_error(exc: BaseException) -> str:
    """Map an exception to a short message suitable for a status bar."""
    for exc_type, message in _MESSAGES:
        if isinstance(exc, exc_type):
            return message if isinstance(message, str) else message(exc)
    return "Unexpected error."
