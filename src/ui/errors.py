"""The one place where raw exceptions become human-readable text.

Feature modules raise ``contracts`` exceptions; this module decides what the
user sees. Keep it a flat table so the translation boundary is reviewable.
"""

from __future__ import annotations

from contracts import (
    AppError,
    CaseAlreadyExistsError,
    CaseNotFoundError,
    EmptyInputError,
    IntakeAbortedError,
    InvalidCaseNumberError,
    InvalidCredentialsError,
    InvalidSettingsError,
    RootNotFoundError,
    SessionExpiredError,
    StorageError,
    UnknownFileError,
    UserAlreadyExistsError,
    VocabularyError,
    WeakPasswordError,
)

# Most specific type first; ``describe_error`` walks this in order.
_MESSAGES: list[tuple[type[BaseException], str]] = [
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
    (RootNotFoundError, "That folder does not exist. Choose the folder of originals."),
    (UnknownFileError, "That file is not in this case's inventory."),
    (IntakeAbortedError, "Intake was stopped. Files already recorded are kept; run again to finish."),
    # cataloging
    (VocabularyError, "That value is not in the controlled vocabulary."),
    # demo
    (EmptyInputError, "Enter at least one number to process."),
    # generic
    (StorageError, "Could not reach storage. Try again in a moment."),
    (AppError, "Something went wrong."),
    # Raised by the UI's own input parsing, not by a feature module.
    (ValueError, "Enter numbers separated by commas, e.g. 1, 2.5, 3"),
]


def describe_error(exc: BaseException) -> str:
    """Map an exception to a short message suitable for a status bar."""
    for exc_type, message in _MESSAGES:
        if isinstance(exc, exc_type):
            return message
    return "Unexpected error."
