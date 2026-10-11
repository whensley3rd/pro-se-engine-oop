"""The Contract.

This package is the single source of truth shared by every parallel AI
session. The UI session codes *against* these interfaces; feature sessions
*implement* them; the container wires them together. Nobody edits their own
copy -- changes land here first, then propagate to the other sessions.

Rules encoded by this package:
  * Interfaces return raw data (frozen dataclasses) or raise the exceptions
    defined here. They never return display strings.
  * The UI parses user input into the typed arguments shown here and
    translates exceptions into something a human can read.
  * Feature implementations validate *domain* rules (e.g. password policy);
    the UI validates *syntax* (e.g. "is this text a number?").
  * One module per feature. Add ``contracts/<feature>.py`` and re-export it
    here when a new feature is born.

Feature map (the pro se litigation engine rebuilt contract-first):
  auth        UserAuthenticator          login / sessions
  cases       CaseRegistry               case workspaces, template variables, thresholds
  normalize   Normalizer                 Phase 0: flatten / unzip / convert / OCR + manifest
  intake      FileIntake                 Phase 1 file inventory + Phase 2 routing
  registry    DocTypeRegistry, Vocabulary   layers 1-2, human-authored, read-only to the classifier
  rules       RuleLibrary                layer 3: versioned rules, dry-run, activate, retire
  classifier  Classifier                 Phase 3: pause-on-unknown, proposals only
  proposals   ProposalReview             human-gated promotion, inventory, decision log
  docket      DocketSearcher             eCourts saved searches, runs, change detection
  mail        MailImporter               mailbox search and import
  notify      Notifier                   change notifications by email
  forms       FormsDownloader            AOC forms and county local rules from nccourts.gov
  schedule    DocketScheduler            timed re-runs of a case's saved searches
  diagnostics SetupChecker               is-this-computer-ready checks, log tail
  vocab       (enums)                    controlled vocabularies
  progress    Progress, callbacks        long-running method plumbing
"""

from contracts.auth import (
    AuthError,
    InvalidCredentialsError,
    Session,
    SessionExpiredError,
    User,
    UserAlreadyExistsError,
    UserAuthenticator,
    WeakPasswordError,
)
from contracts.cases import (
    DEFAULT_CONFIDENCE_THRESHOLD,
    TEMPLATE_VARIABLES,
    Case,
    CaseAlreadyExistsError,
    CaseError,
    CaseNotFoundError,
    CaseRegistry,
    CaseSettings,
    InvalidCaseNumberError,
    InvalidSettingsError,
)
from contracts.classifier import (
    Classifier,
    ClassifierError,
    ClassifierRun,
    MissingTemplateVariablesError,
    PausePayload,
    PauseReason,
    Resolution,
    RuleDiagnostic,
    RunStartError,
    RunStateError,
    RunStatus,
    StepResult,
    TextHint,
    UnknownRunError,
)
from contracts.diagnostics import (
    DEFAULT_DEBUG_BROWSER_URL,
    DEFAULT_LOG_TAIL_LINES,
    OPTIONAL_CHECKS,
    CheckId,
    CheckResult,
    CheckStatus,
    Diagnostics,
    SetupChecker,
    SetupReport,
)
from contracts.docket import (
    DOCKET_PHASE_CASE,
    DOCKET_PHASE_DOWNLOAD,
    DOCKET_PHASE_SEARCH,
    BrowserUnavailableError,
    CaptchaCallback,
    CaptchaUnsolvedError,
    CaseRecord,
    ChangeRecord,
    ChangeType,
    DocketError,
    DocketEvent,
    DocketPrintResult,
    DocketSearcher,
    InvalidSearchError,
    PartyRole,
    PortalError,
    RunNotFoundError,
    SavedSearch,
    SearchAbortedError,
    SearchMode,
    SearchNotFoundError,
    SearchParams,
    SearchRun,
    SearchRunStatus,
)
from contracts.errors import AppError, StorageError
from contracts.forms import (
    FORMS_PHASE_DOCUMENT,
    FORMS_PHASE_LISTING,
    NC_COUNTIES,
    FormsAbortedError,
    FormsDownloader,
    FormsDownloadReport,
    FormsError,
    FormsListing,
    FormsSiteError,
    UnknownCountyError,
)
from contracts.intake import (
    INTAKE_PHASE_HASH,
    INTAKE_PHASE_OCR_GATE,
    INTAKE_PHASE_WALK,
    FileIntake,
    FileRecord,
    IntakeAbortedError,
    IntakeBatch,
    IntakeError,
    RootNotFoundError,
    UnknownFileError,
)
from contracts.mail import (
    MAIL_PHASE_FETCH,
    MAIL_PHASE_WRITE,
    CredentialsNotFoundError,
    ImportAbortedError,
    ImportedMessage,
    ImportReport,
    MailAccount,
    MailAuthError,
    MailError,
    MailImporter,
    MailQuery,
    MailSummary,
    MailTransportError,
    NotConnectedError,
)
from contracts.normalize import (
    ManifestEntry,
    NormalizeAbortedError,
    NormalizeError,
    NormalizeReport,
    Normalizer,
    NormalizeStep,
    SourceNotFoundError,
    ToolUnavailableError,
)
from contracts.notify import (
    DeliveryError,
    InvalidRecipientError,
    MasterKeyMissingError,
    NoChangesError,
    NotConfiguredError,
    NotificationReceipt,
    NotificationSettings,
    Notifier,
    NotifyError,
)
from contracts.progress import Progress, ProgressCallback, StopCheck
from contracts.proposals import (
    DecisionLogEntry,
    DocRecord,
    PromotionOverrides,
    Proposal,
    ProposalError,
    ProposalReview,
    ProposalStateError,
    UnknownDocError,
    UnknownProposalError,
)
from contracts.registry import (
    VOCABULARY_FIELDS,
    DocType,
    DocTypeRegistry,
    FieldSpec,
    RegistryError,
    RegistryLoadError,
    UnknownDocTypeError,
    Vocabulary,
    VocabularyEntry,
)
from contracts.schedule import (
    MIN_SCHEDULE_INTERVAL_MINUTES,
    SCHEDULE_PHASE_SEARCH,
    DocketScheduler,
    InvalidScheduleError,
    ScheduleAbortedError,
    ScheduledRun,
    ScheduledRunStatus,
    ScheduleError,
    ScheduleSettings,
    ScheduleState,
)
from contracts.rules import (
    MAX_REQUIRED_TERMS,
    MIN_REQUIRED_TERMS,
    AnchorHit,
    DryRunMatch,
    DryRunReport,
    InvalidRuleError,
    Rule,
    RuleDefinition,
    RuleError,
    RuleLibrary,
    RuleStateError,
    RuleTerm,
    UnknownRuleError,
)
from contracts.vocab import (
    UNKNOWN_PENDING_REVIEW,
    Direction,
    EventDateBasis,
    LogAction,
    MatchMode,
    MatchStatus,
    Medium,
    OcrQualityStatus,
    Party,
    Phase2Status,
    PrivilegeClass,
    ReviewStatus,
    RuleStatus,
    SourceContext,
    VocabularyError,
)

__all__ = [
    # errors
    "AppError",
    "StorageError",
    # auth
    "User",
    "Session",
    "AuthError",
    "InvalidCredentialsError",
    "UserAlreadyExistsError",
    "WeakPasswordError",
    "SessionExpiredError",
    "UserAuthenticator",
    # progress
    "Progress",
    "ProgressCallback",
    "StopCheck",
    # vocab
    "UNKNOWN_PENDING_REVIEW",
    "VocabularyError",
    "Medium",
    "SourceContext",
    "OcrQualityStatus",
    "Phase2Status",
    "MatchStatus",
    "RuleStatus",
    "ReviewStatus",
    "PrivilegeClass",
    "EventDateBasis",
    "Party",
    "MatchMode",
    "Direction",
    "LogAction",
    # cases
    "TEMPLATE_VARIABLES",
    "DEFAULT_CONFIDENCE_THRESHOLD",
    "Case",
    "CaseSettings",
    "CaseError",
    "InvalidCaseNumberError",
    "CaseNotFoundError",
    "CaseAlreadyExistsError",
    "InvalidSettingsError",
    "CaseRegistry",
    # normalize
    "NormalizeStep",
    "ManifestEntry",
    "NormalizeReport",
    "NormalizeError",
    "SourceNotFoundError",
    "ToolUnavailableError",
    "NormalizeAbortedError",
    "Normalizer",
    # intake
    "INTAKE_PHASE_WALK",
    "INTAKE_PHASE_HASH",
    "INTAKE_PHASE_OCR_GATE",
    "FileRecord",
    "IntakeBatch",
    "IntakeError",
    "RootNotFoundError",
    "UnknownFileError",
    "IntakeAbortedError",
    "FileIntake",
    # registry
    "VOCABULARY_FIELDS",
    "FieldSpec",
    "DocType",
    "VocabularyEntry",
    "RegistryError",
    "RegistryLoadError",
    "UnknownDocTypeError",
    "DocTypeRegistry",
    "Vocabulary",
    # rules
    "MIN_REQUIRED_TERMS",
    "MAX_REQUIRED_TERMS",
    "RuleTerm",
    "RuleDefinition",
    "Rule",
    "AnchorHit",
    "DryRunMatch",
    "DryRunReport",
    "RuleError",
    "InvalidRuleError",
    "UnknownRuleError",
    "RuleStateError",
    "RuleLibrary",
    # classifier
    "RunStatus",
    "PauseReason",
    "Resolution",
    "RuleDiagnostic",
    "TextHint",
    "PausePayload",
    "ClassifierRun",
    "StepResult",
    "ClassifierError",
    "RunStartError",
    "MissingTemplateVariablesError",
    "UnknownRunError",
    "RunStateError",
    "Classifier",
    # proposals
    "Proposal",
    "DocRecord",
    "DecisionLogEntry",
    "PromotionOverrides",
    "ProposalError",
    "UnknownProposalError",
    "ProposalStateError",
    "UnknownDocError",
    "ProposalReview",
    # docket
    "CaptchaCallback",
    "DOCKET_PHASE_SEARCH",
    "DOCKET_PHASE_CASE",
    "DOCKET_PHASE_DOWNLOAD",
    "SearchMode",
    "PartyRole",
    "SearchRunStatus",
    "ChangeType",
    "SearchParams",
    "SavedSearch",
    "DocketEvent",
    "CaseRecord",
    "ChangeRecord",
    "SearchRun",
    "DocketPrintResult",
    "DocketError",
    "InvalidSearchError",
    "SearchNotFoundError",
    "RunNotFoundError",
    "BrowserUnavailableError",
    "PortalError",
    "CaptchaUnsolvedError",
    "SearchAbortedError",
    "DocketSearcher",
    # mail
    "MAIL_PHASE_FETCH",
    "MAIL_PHASE_WRITE",
    "MailAccount",
    "MailQuery",
    "MailSummary",
    "ImportedMessage",
    "ImportReport",
    "MailError",
    "CredentialsNotFoundError",
    "MailAuthError",
    "NotConnectedError",
    "MailTransportError",
    "ImportAbortedError",
    "MailImporter",
    # notify
    "NotificationSettings",
    "NotificationReceipt",
    "NotifyError",
    "NotConfiguredError",
    "MasterKeyMissingError",
    "InvalidRecipientError",
    "NoChangesError",
    "DeliveryError",
    "Notifier",
    # forms
    "FORMS_PHASE_LISTING",
    "FORMS_PHASE_DOCUMENT",
    "NC_COUNTIES",
    "FormsListing",
    "FormsDownloadReport",
    "FormsError",
    "UnknownCountyError",
    "FormsSiteError",
    "FormsAbortedError",
    "FormsDownloader",
    # schedule
    "MIN_SCHEDULE_INTERVAL_MINUTES",
    "SCHEDULE_PHASE_SEARCH",
    "ScheduledRunStatus",
    "ScheduleSettings",
    "ScheduledRun",
    "ScheduleState",
    "ScheduleError",
    "InvalidScheduleError",
    "ScheduleAbortedError",
    "DocketScheduler",
    # diagnostics
    "DEFAULT_DEBUG_BROWSER_URL",
    "DEFAULT_LOG_TAIL_LINES",
    "OPTIONAL_CHECKS",
    "CheckId",
    "CheckStatus",
    "CheckResult",
    "SetupReport",
    "Diagnostics",
    "SetupChecker",
]
