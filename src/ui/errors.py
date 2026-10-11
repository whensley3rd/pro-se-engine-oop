"""The one place where raw exceptions become human-readable text.

Feature modules raise ``contracts`` exceptions; this module decides what the
user sees. Keep it a flat table so the translation boundary is reviewable.
An entry is either a fixed string or a callable that renders the exception's
machine data (a tool name, a list of problems) into the message.
"""

from __future__ import annotations

from typing import Callable

from contracts import (
    AppError,
    BrowserUnavailableError,
    CaptchaUnsolvedError,
    CaseAlreadyExistsError,
    CaseNotFoundError,
    CredentialsNotFoundError,
    DeliveryError,
    FormsAbortedError,
    FormsSiteError,
    ImportAbortedError,
    IntakeAbortedError,
    InvalidScheduleError,
    InvalidCaseNumberError,
    InvalidCredentialsError,
    InvalidRecipientError,
    InvalidRuleError,
    InvalidSearchError,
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


def _missing_variables(exc: BaseException) -> str:
    missing = ", ".join(getattr(exc, "missing", ()))
    return f"Fill in the case settings before classifying. Empty: {missing}."


def _tool(exc: BaseException) -> str:
    return f"A required tool is not installed: {getattr(exc, 'tool', '?')}. Install it and try again; nothing was written."


# Most specific type first; ``describe_error`` walks this in order.
_MESSAGES: list[tuple[type[BaseException], Message]] = [
    # auth
    (InvalidCredentialsError, "Username or password is incorrect."),
    (UserAlreadyExistsError, "That username is already taken."),
    (WeakPasswordError, "Password is too weak. Use at least 8 characters."),
    (SessionExpiredError, "Your session has expired. Please log in again."),
    # cases
    (InvalidCaseNumberError, "That is not an NC case number. Try the form 20-CVD-6144 or 20CVD006144-590."),
    (CaseAlreadyExistsError, "A case with that number already exists. Select it from the list."),
    (CaseNotFoundError, "That case no longer exists. Refresh the case list."),
    (InvalidSettingsError, "A setting is out of range. Confidence is 0 to 1; thresholds cannot be negative."),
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
    # docket
    (
        InvalidSearchError,
        "The search needs a label and the fields its mode requires: a party search needs both names, "
        "dates must be in order, and the case status must be one from the portal's list.",
    ),
    (SearchNotFoundError, "That saved search no longer exists. Refresh the list."),
    (RunNotFoundError, "That search run no longer exists."),
    (BrowserUnavailableError, "The browser could not be reached. Launch it and try again."),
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
    (StorageError, "Could not reach storage. Try again in a moment."),
    (AppError, "Something went wrong."),
]


def describe_error(exc: BaseException) -> str:
    """Map an exception to a short message suitable for a status bar."""
    for exc_type, message in _MESSAGES:
        if isinstance(exc, exc_type):
            return message if isinstance(message, str) else message(exc)
    return "Unexpected error."
