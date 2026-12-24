"""In-memory stand-ins so the UI can be run and tested before any feature
session has delivered a real implementation.

These are *contract-complete*: they pass the same ``tests/test_contract_*``
suite as the production classes, so swapping one for the other is safe.

Pre-seeded account: username ``demo`` / password ``demo1234``.

Documented exceptions to "no file I/O in src/ui", all confined to the private
helpers in the "disk access" section and never touching a source tree:

* ``MockFileIntake`` reads the directory it is pointed at (hash + magic bytes),
  because the intake contract's *input* is a tree of originals on disk.
* ``MockRuleLibrary`` / ``MockClassifier`` read the text of inventoried files,
  because matching rules against text is the contract.
* ``MockNormalizer`` writes PDFs under the workspace it was constructed with,
  ``MockMailImporter`` writes under the destination folder it is given and
  ``MockDocketSearcher.print_dockets`` and ``MockFormsDownloader`` under the
  destination folder they are given, because those contracts' *outputs* are
  files. Nothing else is written anywhere.
* ``MockSetupChecker`` creates the documents folder it is asked about and
  writes and removes a probe file there, because that check *is* a
  file-system probe by contract.

The catalog stand-ins (registry, vocabulary, rules, classifier, review) share
one private store so that proposals, inventory and the decision log behave
like a single backing database, which is what the contract tests require.
"""

from __future__ import annotations

import csv
import dataclasses
import json
import hashlib
import itertools
import mimetypes
import random
import re
import secrets
import os
import sys
import uuid
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Sequence

from contracts import (
    LEDGER_FILENAME,
    CaseLedger,
    LedgerNotConfiguredError,
    LedgerReport,
    LedgerStatus,
    LedgerTemplateError,
    ClassListLoadError,
    UnknownDocError,
    ClassAssignment,
    DocClass,
    DocClassRegistry,
    DocFiling,
    FolderTreeError,
    FolderTreeReport,
    InvalidAssignmentError,
    UnknownClassError,
    DEFAULT_DEBUG_BROWSER_URL,
    DEFAULT_LOG_TAIL_LINES,
    DOCKET_PHASE_CASE,
    DOCKET_PHASE_DOWNLOAD,
    DOCKET_PHASE_DOCUMENT,
    DOCKET_PHASE_SEARCH,
    INTAKE_PHASE_HASH,
    INTAKE_PHASE_OCR_GATE,
    INTAKE_PHASE_WALK,
    MAIL_PHASE_FETCH,
    MAIL_PHASE_WRITE,
    PASS_THROUGH_EXTENSIONS,
    MAIL_ORIGINALS_FOLDER,
    FORMS_PHASE_DOCUMENT,
    FORMS_PHASE_LISTING,
    MAX_REQUIRED_TERMS,
    MIN_REQUIRED_TERMS,
    MIN_SCHEDULE_INTERVAL_MINUTES,
    NC_COUNTIES,
    OPTIONAL_CHECKS,
    SCHEDULE_PHASE_SEARCH,
    TEMPLATE_VARIABLES,
    UNKNOWN_PENDING_REVIEW,
    VOCABULARY_FIELDS,
    AnchorHit,
    CaptchaCallback,
    CaptchaUnsolvedError,
    Case,
    CaseAlreadyExistsError,
    CaseNotFoundError,
    CaseRecord,
    CaseRegistry,
    CaseSettings,
    ChangeRecord,
    CheckId,
    CheckResult,
    CheckStatus,
    ChangeType,
    Classifier,
    ClassifierRun,
    CredentialsNotFoundError,
    DecisionLogEntry,
    DeliveryError,
    Diagnostics,
    Direction,
    DocketError,
    DocketEvent,
    DocketPrintFailure,
    DocketPrintResult,
    FilingDocumentResult, FilingDownloadReport, FilingDownloadStatus, FilingDiscoveryIssue,
    DocketScheduler,
    DocketSearcher,
    DocRecord,
    DocType,
    DocTypeRegistry,
    DryRunMatch,
    DryRunReport,
    EventDateBasis,
    FieldSpec,
    FileIntake,
    FileRecord,
    FormsAbortedError,
    FormsDownloader,
    FormsDownloadReport,
    FormsListing,
    FormsSiteError,
    ImportAbortedError,
    ImportedMessage,
    ImportReport,
    IntakeAbortedError,
    IntakeBatch,
    InvalidRecipientError,
    InvalidCaseNumberError,
    InvalidWorkspaceNameError,
    WorkspaceAlreadyExistsError,
    InvalidCredentialsError,
    InvalidRuleError,
    InvalidScheduleError,
    InvalidSearchError,
    IncompleteCollectionError,
    PortalError,
    InvalidSettingsError,
    LastMailSearch,
    LogAction,
    MailAccount,
    MailImporter,
    MailQuery,
    MailSummary,
    MasterKeyMissingError,
    ManifestEntry,
    MatchMode,
    MatchStatus,
    Medium,
    MissingTemplateVariablesError,
    NormalizeAbortedError,
    NormalizeReport,
    Normalizer,
    NoChangesError,
    NormalizeStep,
    NotConfiguredError,
    NotConnectedError,
    NotificationReceipt,
    NotificationSettings,
    Notifier,
    OcrQualityStatus,
    Party,
    PartyRole,
    PausePayload,
    PauseReason,
    Phase2Status,
    PrivilegeClass,
    Progress,
    ProgressCallback,
    PromotionOverrides,
    Proposal,
    ProposalReview,
    ProposalStateError,
    ScheduleAbortedError,
    ScheduledRun,
    ScheduledRunStatus,
    ScheduleSettings,
    ScheduleState,
    SetupChecker,
    SetupReport,
    RegistryLoadError,
    Resolution,
    ReviewStatus,
    RootNotFoundError,
    Rule,
    RuleDefinition,
    RuleDiagnostic,
    RuleLibrary,
    RuleStateError,
    RuleStatus,
    RunNotFoundError,
    RunStartError,
    RunStateError,
    RunStatus,
    SavedSearch,
    SearchAbortedError,
    SearchMode,
    SearchNotFoundError,
    SearchParams,
    SearchRun,
    SearchRunStatus,
    Session,
    SessionExpiredError,
    SourceContext,
    SourceNotFoundError,
    StepResult,
    StopCheck,
    StorageError,
    TextHint,
    UnknownCountyError,
    UnknownDocTypeError,
    UnknownFileError,
    UnknownProposalError,
    UnknownRuleError,
    UnknownRunError,
    User,
    UserAlreadyExistsError,
    UserAuthenticator,
    Vocabulary,
    VocabularyEntry,
    VocabularyError,
    WeakPasswordError,
)

MIN_PASSWORD_LENGTH = 8
DEMO_USERNAME = "demo"
DEMO_PASSWORD = "demo1234"


def _now() -> datetime:
    return datetime.now(timezone.utc)


class MockAuthenticator(UserAuthenticator):
    def __init__(self, session_ttl: timedelta = timedelta(hours=1), seed_demo: bool = True) -> None:
        self._ttl = session_ttl
        self._ids = itertools.count(1)
        self._users: dict[str, tuple[User, str]] = {}  # username -> (user, password)
        self._sessions: dict[str, Session] = {}
        if seed_demo:
            self.register(DEMO_USERNAME, DEMO_PASSWORD)

    def register(self, username: str, password: str) -> User:
        if username in self._users:
            raise UserAlreadyExistsError(username)
        if len(password) < MIN_PASSWORD_LENGTH:
            raise WeakPasswordError()
        user = User(id=next(self._ids), username=username, created_at=_now())
        self._users[username] = (user, password)
        return user

    def login(self, username: str, password: str) -> Session:
        entry = self._users.get(username)
        if entry is None or entry[1] != password:
            raise InvalidCredentialsError()
        session = Session(token=secrets.token_hex(16), user=entry[0], expires_at=_now() + self._ttl)
        self._sessions[session.token] = session
        return session

    def logout(self, session: Session) -> None:
        self._sessions.pop(session.token, None)

    def current_user(self, session: Session) -> User:
        live = self._sessions.get(session.token)
        if live is None or live.expires_at <= _now():
            self._sessions.pop(session.token, None)
            raise SessionExpiredError()
        return live.user


# --------------------------------------------------------------------------- #
# Cases
# --------------------------------------------------------------------------- #

# year, type letters, sequence, optional 3-digit county code; space/hyphen between parts
from core.case_no import CASE_NO_RE as _CASE_NO_RE
from src.features.catalog_engine import compile_extractor as _compile_extractor, normalize_pages as _normalize_pages, other_dates, validate_field_value
from src.features.rule_authoring import ProductionRuleAuthoring
from src.features.recatalog import ProductionInventoryEditor


class MockCaseRegistry(CaseRegistry):
    def __init__(self, authenticator: UserAuthenticator) -> None:
        self._auth = authenticator
        self._ids = itertools.count(1)
        self._cases: dict[int, Case] = {}
        self._settings: dict[int, CaseSettings] = {}

    def canonical_case_number(self, text: str) -> str:
        m = _CASE_NO_RE.match(text or "")
        if not m:
            raise InvalidCaseNumberError(text)
        year, kind, seq, county = m.groups()
        canonical = f"{year}{kind.upper()}{int(seq):06d}"
        return f"{canonical}-{county}" if county else canonical

    def create_case(self, session: Session, case_number: str) -> Case:
        self._auth.current_user(session)
        canonical = self.canonical_case_number(case_number)
        short, qualified = canonical.partition("-")[0], "-" in canonical
        for existing in self._cases.values():
            number = existing.case_number
            if number in (canonical, short) or (not qualified and number.startswith(f"{short}-")):
                raise CaseAlreadyExistsError(number)
        case = Case(id=next(self._ids), case_number=canonical, created_at=_now())
        self._cases[case.id] = case
        self._settings[case.id] = CaseSettings(case_no=canonical)
        return case

    def create_workspace(self, session: Session, name: str) -> Case:
        self._auth.current_user(session)
        label = name.strip()
        if not label or any(ord(char) < 32 or ord(char) == 127 for char in label):
            raise InvalidWorkspaceNameError(name)
        if any(case.workspace_name == label for case in self._cases.values()):
            raise WorkspaceAlreadyExistsError(label)
        workspace = Case(next(self._ids), "", _now(), label)
        self._cases[workspace.id] = workspace
        self._settings[workspace.id] = CaseSettings()
        return workspace

    def cases(self, session: Session) -> list[Case]:
        self._auth.current_user(session)
        return list(self._cases.values())

    def get_case(self, session: Session, case_id: int) -> Case:
        self._auth.current_user(session)
        try:
            return self._cases[case_id]
        except KeyError:
            raise CaseNotFoundError(case_id) from None

    def settings(self, session: Session, case_id: int) -> CaseSettings:
        self.get_case(session, case_id)
        return self._settings[case_id]

    def update_settings(self, session: Session, case_id: int, settings: CaseSettings) -> CaseSettings:
        self.get_case(session, case_id)
        _validate_settings(settings)
        stored = dataclasses.replace(
            settings, **{name: getattr(settings, name).strip() for name in TEMPLATE_VARIABLES}
        )
        self._settings[case_id] = stored
        return stored


def _validate_settings(s: CaseSettings) -> None:
    if not 0.0 <= s.confidence_threshold <= 1.0:
        raise InvalidSettingsError("confidence_threshold")
    for name in ("ocr_empty_text_threshold", "ocr_low_text_threshold", "ocr_low_text_per_page_threshold"):
        if getattr(s, name) < 0:
            raise InvalidSettingsError(name)
    if s.first_pages_ocr_window < 1:
        raise InvalidSettingsError("first_pages_ocr_window")


# --------------------------------------------------------------------------- #
# File intake
# --------------------------------------------------------------------------- #

_QUEUED_MEDIA = (Medium.PDF_TEXT, Medium.PDF_SCANNED, Medium.TEXT_DOC)


class MockFileIntake(FileIntake):
    """Phase 1 stand-in. Hashes real files; cannot read text, so every
    queued file gets ``ocr_quality_status = NEEDS_REVIEW`` and ``pages = None``.
    """

    def __init__(self, authenticator: UserAuthenticator, cases: CaseRegistry) -> None:
        self._auth = authenticator
        self._cases = cases
        self._file_ids = itertools.count(1)
        self._batch_ids = itertools.count(1)
        # case_id -> (sha256, original_path) -> record
        self._files: dict[int, dict[tuple[str, str], FileRecord]] = {}
        self._batches: dict[int, list[IntakeBatch]] = {}

    def intake(
        self,
        session: Session,
        case_id: int,
        root: str,
        source_context: SourceContext,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
    ) -> IntakeBatch:
        self._cases.get_case(session, case_id)  # SessionExpiredError, CaseNotFoundError
        root_path = Path(root)
        if not root_path.is_dir():
            raise RootNotFoundError(root)
        started = _now()
        batch_id = f"B{next(self._batch_ids):04d}"
        paths = _walk(root_path)
        total = len(paths)
        if on_progress:
            on_progress(Progress(INTAKE_PHASE_WALK, total, total))

        known = self._files.setdefault(case_id, {})
        new = updated = deferred = ocr_problem = 0
        for i, path in enumerate(paths):
            if stop and stop():
                raise IntakeAbortedError()
            if on_progress:
                on_progress(Progress(INTAKE_PHASE_HASH, i, total, str(path)))
            sha = _sha256(path)
            key = (sha, str(path))
            record = known.get(key)
            if record is None:
                gone = next((k for k in known if k[0] == sha and not Path(k[1]).exists()), None)
                if gone is not None:
                    old = known.pop(gone)
                    record = dataclasses.replace(
                        old, original_path=str(path), original_filename=path.name,
                        notes=f"{old.notes}\nmoved from {gone[1]}".strip(),
                    )
            if record is not None:
                record = dataclasses.replace(record, last_seen=_now())
                updated += 1
            else:
                if on_progress:
                    on_progress(Progress(INTAKE_PHASE_OCR_GATE, i, total, str(path)))
                medium, mime = _detect_medium(path)
                queued = medium in _QUEUED_MEDIA and path.parent.name != MAIL_ORIGINALS_FOLDER
                record = FileRecord(
                    file_id=f"F{next(self._file_ids):06d}",
                    case_id=case_id,
                    sha256=sha,
                    intake_date=_now(),
                    last_seen=_now(),
                    original_path=str(path),
                    original_filename=path.name,
                    medium=medium,
                    mime_type=mime,
                    byte_size=_size(path),
                    pages=None,
                    ocr_quality_status=OcrQualityStatus.NEEDS_REVIEW,
                    ocr_char_count_first5pages=None,
                    ocr_chars_per_page_avg=None,
                    needs_reocr=False,
                    source_context=source_context,
                    batch_id=batch_id,
                    phase2_status=Phase2Status.QUEUED if queued else Phase2Status.DEFERRED,
                )
                new += 1
            known[key] = record
            if record.phase2_status is Phase2Status.DEFERRED:
                deferred += 1
            elif record.phase2_status is Phase2Status.OCR_PROBLEM:
                ocr_problem += 1

        batch = IntakeBatch(
            batch_id=batch_id,
            case_id=case_id,
            root=str(root_path.resolve()),
            source_context=source_context,
            started_at=started,
            finished_at=_now(),
            files_seen=total,
            files_new=new,
            files_updated=updated,
            files_deferred=deferred,
            files_ocr_problem=ocr_problem,
        )
        self._batches.setdefault(case_id, []).insert(0, batch)
        return batch

    def files(
        self,
        session: Session,
        case_id: int,
        batch_id: str | None = None,
        limit: int = 100,
    ) -> list[FileRecord]:
        self._cases.get_case(session, case_id)
        rows = sorted(self._files.get(case_id, {}).values(), key=lambda r: r.file_id)
        if batch_id is not None:
            rows = [r for r in rows if r.batch_id == batch_id]
        return rows[:limit]

    def get_file(self, session: Session, case_id: int, file_id: str) -> FileRecord:
        self._cases.get_case(session, case_id)
        for record in self._files.get(case_id, {}).values():
            if record.file_id == file_id:
                return record
        raise UnknownFileError(file_id)

    def batches(self, session: Session, case_id: int) -> list[IntakeBatch]:
        self._cases.get_case(session, case_id)
        return list(self._batches.get(case_id, []))


# --- the only disk reads in src/ui/ ------------------------------------------ #

_EXTENSION_MEDIA: dict[str, Medium] = {
    **dict.fromkeys((".txt", ".md", ".rtf", ".doc", *PASS_THROUGH_EXTENSIONS), Medium.TEXT_DOC),
    **dict.fromkeys((".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp", ".heic"), Medium.IMAGE),
    **dict.fromkeys((".mp4", ".mov", ".avi", ".mkv", ".m4v", ".wmv"), Medium.VIDEO),
    **dict.fromkeys((".mp3", ".m4a", ".wav", ".aac", ".ogg", ".amr", ".flac"), Medium.AUDIO),
    **dict.fromkeys((".csv", ".vcf", ".ics", ".msg", ".json"), Medium.NATIVE_EXPORT),
}
_PDF_MAGIC = b"%PDF"
_PDF_TEXT_MARKER = b"/Font"
_PDF_SNIFF_BYTES = 1 << 20


def _walk(root: Path) -> list[Path]:
    try:
        return sorted(p.resolve() for p in root.rglob("*") if p.is_file() and not p.is_symlink())
    except OSError as exc:
        raise StorageError(str(exc)) from exc


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    try:
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
    except OSError as exc:
        raise StorageError(str(exc)) from exc
    return h.hexdigest()


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError as exc:
        raise StorageError(str(exc)) from exc


def _detect_medium(path: Path) -> tuple[Medium, str]:
    """Extension plus magic bytes. A ``.pdf`` that does not start with ``%PDF``
    is ``UNKNOWN``; a PDF is ``PDF_TEXT`` when a font object appears early."""
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    ext = path.suffix.lower()
    if ext == ".pdf":
        try:
            with path.open("rb") as f:
                head = f.read(_PDF_SNIFF_BYTES)
        except OSError as exc:
            raise StorageError(str(exc)) from exc
        if not head.startswith(_PDF_MAGIC):
            return Medium.UNKNOWN, mime
        return (Medium.PDF_TEXT if _PDF_TEXT_MARKER in head else Medium.PDF_SCANNED), mime
    return _EXTENSION_MEDIA.get(ext, Medium.UNKNOWN), mime


# --------------------------------------------------------------------------- #
# Normalize (Phase 0)
# --------------------------------------------------------------------------- #

_CONVERTIBLE = (".txt", ".md", ".csv", ".log", ".rtf", ".doc", ".json", ".html", ".htm")


class MockNormalizer(Normalizer):
    """Phase 0 stand-in. PDFs and ``PASS_THROUGH_EXTENSIONS`` files are copied
    unchanged (``FLATTEN``); other text-like
    files are wrapped in a one-page PDF (``CONVERT``); nothing is OCRed and no
    archive is extracted (archives are recorded as failed sources, other
    types as unsupported). Output goes under the case's ``workspace_path``
    setting when set, else ``workspace/case_<id>``; the manifest is in memory.
    """

    def __init__(self, authenticator: UserAuthenticator, cases: CaseRegistry, workspace: Path | str) -> None:
        self._auth = authenticator
        self._cases = cases
        self._workspace = Path(workspace)
        self._manifests: dict[int, list[ManifestEntry]] = {}

    def normalize(
        self,
        session: Session,
        case_id: int,
        source_root: str,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
    ) -> NormalizeReport:
        self._cases.get_case(session, case_id)  # SessionExpiredError, CaseNotFoundError
        chosen = self._cases.settings(session, case_id).workspace_path.strip()
        source = Path(source_root)
        if not source.is_dir():
            raise SourceNotFoundError(source_root)
        started = _now()
        case_root = Path(chosen) if chosen else self._workspace / f"case_{case_id}"
        out_root = case_root / "normalized"
        try:
            out_root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StorageError(str(exc)) from exc
        paths = [p for p in _walk(source) if p.parent.name != MAIL_ORIGINALS_FOLDER]
        total = len(paths)
        sizes = [p.stat().st_size for p in paths]
        total_bytes = sum(sizes)
        manifest = self._manifests.setdefault(case_id, [])
        known = {m.source_sha256 for m in manifest}
        copied = converted = skipped = unsupported = passed = 0
        failed: list[str] = []
        for i, path in enumerate(paths):
            if stop and stop():
                raise NormalizeAbortedError()
            done_bytes = sum(sizes[:i])
            if on_progress:
                on_progress(Progress(NormalizeStep.FLATTEN.value, i, total, str(path), done_bytes, total_bytes))
            sha = _sha256(path)
            if sha in known:
                skipped += 1
                continue
            ext = path.suffix.lower()
            if ext == ".pdf":
                data, step = _read_bytes(path), NormalizeStep.FLATTEN
                copied += 1
            elif ext in PASS_THROUGH_EXTENSIONS:
                data, step = _read_bytes(path), NormalizeStep.FLATTEN
                passed += 1
            elif ext in _CONVERTIBLE:
                if on_progress:
                    on_progress(Progress(NormalizeStep.CONVERT.value, i, total, str(path), done_bytes, total_bytes))
                text = _read_bytes(path).decode("utf-8", "replace")
                data, step = _simple_pdf(text.splitlines() or [""]), NormalizeStep.CONVERT
                converted += 1
            else:
                if ext == ".zip":
                    note = "archive not extracted by the mock"
                    failed.append(str(path))
                else:
                    note = f"unsupported type {ext or '(no extension)'}; no normalized output"
                    unsupported += 1
                manifest.append(ManifestEntry(str(path), sha, "", "", NormalizeStep.FLATTEN, _now(), note))
                known.add(sha)
                continue
            suffix = ext if ext in PASS_THROUGH_EXTENSIONS else ".pdf"
            out_path = (out_root / f"{sha[:12]}_{path.stem}{suffix}").resolve()
            _write_bytes(out_path, data)
            manifest.append(ManifestEntry(str(path), sha, str(out_path), _digest(data), step, _now()))
            known.add(sha)
            if on_progress:
                on_progress(Progress(NormalizeStep.MANIFEST.value, i + 1, total, str(path), done_bytes + sizes[i], total_bytes))
        return NormalizeReport(
            case_id=case_id,
            source_root=str(source.resolve()),
            normalized_root=str(out_root.resolve()),
            started_at=started,
            finished_at=_now(),
            files_copied=copied,
            archives_extracted=0,
            files_converted=converted,
            files_ocred=0,
            files_skipped=skipped,
            files_unsupported=unsupported,
            failed_sources=tuple(failed),
            files_passed_through=passed,
        )

    def manifest(self, session: Session, case_id: int) -> list[ManifestEntry]:
        self._cases.get_case(session, case_id)
        return list(self._manifests.get(case_id, []))


# --------------------------------------------------------------------------- #
# Catalog: seeds (human-authored layers 1 and 2, as constants)
# --------------------------------------------------------------------------- #

_BANK_STATEMENT = DocType(
    name="bank_statement",
    family="financial",
    fields=(
        FieldSpec("institution", "string", required=True),
        FieldSpec("holder", "party_ref", required=True),
        FieldSpec("holder_names", "string"),
        FieldSpec(
            "account_type",
            "enum",
            enum_values=("checking", "savings", "credit_card", "loan", "investment", "money_market", "other"),
        ),
        FieldSpec("account_last4", "string", privacy="financial_pii"),
        FieldSpec("period_start", "date"),
        FieldSpec("period_end", "date", required=True),
    ),
    minimum_anchor_classes=("institution_anchor", "period_anchor", "holder_anchor"),
    event_date_field="period_end",
    event_date_basis=EventDateBasis.STATEMENT_PERIOD_END,
    default_privilege_class=PrivilegeClass.FINANCIAL_PII,
    subgroup_axes=("institution", "account_type"),
    high_risk=True,
)
_MOTION_FILED = DocType(
    name="motion_filed",
    family="court_record",
    fields=(
        FieldSpec("filer", "party_ref", required=True),
        FieldSpec("motion_type", "string", required=True),
        FieldSpec("filed_date", "date", required=True),
        FieldSpec("hearing_date", "date"),
    ),
    minimum_anchor_classes=("court_caption", "case_anchor", "filing_kind_anchor", "filed_stamp_anchor"),
    event_date_field="filed_date",
    event_date_basis=EventDateBasis.FILED,
    default_privilege_class=PrivilegeClass.NONE,
    subgroup_axes=("filer", "motion_type"),
    high_risk=False,
)
_MOTION_DRAFT = DocType(
    name="motion_draft",
    family="court_record_draft",
    fields=(FieldSpec("motion_type", "string"), FieldSpec("date_drafted", "date"), FieldSpec("author", "string")),
    minimum_anchor_classes=("draft_marker",),
    event_date_field="date_drafted",
    event_date_basis=EventDateBasis.DRAFTED,
    default_privilege_class=PrivilegeClass.WORK_PRODUCT,
    subgroup_axes=("motion_type",),
    high_risk=False,
)
_UNKNOWN_TYPE = DocType(
    name=UNKNOWN_PENDING_REVIEW,
    family="unknown",
    fields=(),
    minimum_anchor_classes=(),
    event_date_field=None,
    event_date_basis=EventDateBasis.UNKNOWN,
    default_privilege_class=PrivilegeClass.NONE,
    subgroup_axes=(),
    high_risk=False,
)

#: The registry ``python main.py --mock`` and the contract tests load.
DEFAULT_DOC_TYPES: tuple[DocType, ...] = (_BANK_STATEMENT, _MOTION_DRAFT, _MOTION_FILED, _UNKNOWN_TYPE)

#: The registry entry the catalog contract tests author rules against: has
#: minimum anchor classes and no required fields.
HARNESS_DOC_TYPE = _MOTION_DRAFT

_SEED_DATE = date(2026, 8, 15)

#: ``field_name -> (value, definition)`` rows, mirroring the spec-gate vocabulary draft.
DEFAULT_VOCABULARY: dict[str, tuple[tuple[str, str], ...]] = {
    "doc_type": tuple((t.name, f"Registry entry {t.name}.") for t in DEFAULT_DOC_TYPES)
    + (
        ("order_filed", "Order with judge signature line or entered stamp."),
        ("notice_of_hearing", "Notice setting a matter for hearing on a date certain."),
        ("affidavit_filed", "Sworn affidavit filed with a court of record."),
        ("email", "Email correspondence."),
        ("pay_stub", "Earnings statement."),
    ),
    "document_family": (
        ("court_record", "Filed court records."),
        ("court_record_draft", "Unfiled court-shaped documents and work product."),
        ("discovery", "Discovery requests and responses."),
        ("financial", "Financial records."),
        ("correspondence", "Email, letter and fax correspondence."),
        ("screenshot", "Screen captures of messages and social media."),
        ("bar_disciplinary", "State bar grievance and disciplinary correspondence."),
        ("agency", "Government agency and law enforcement correspondence."),
        ("media", "Photographs, video and audio."),
        ("transcript", "Hearing, deposition and recorded-call transcripts."),
        ("compilation", "Multi-document containers such as exhibit compilations."),
        ("unknown", "Family for the unknown_pending_review sentinel."),
    ),
    "party": tuple((p.value, f"Party: {p.value}.") for p in Party),
    "custodian": (
        ("plaintiff", "Held by the plaintiff."),
        ("defendant", "Held by the defendant."),
        ("court", "Held by the court."),
        ("opposing_counsel", "Held by opposing counsel."),
        ("third_party", "Held by a third party."),
        ("bank", "Held by a financial institution."),
        ("agency", "Held by a government agency."),
    ),
    "source_context": tuple((s.value, f"Source: {s.value}.") for s in SourceContext),
    "issue_tag": (
        ("custody", "Child custody."),
        ("child_support", "Child support."),
        ("contempt", "Contempt of court."),
        ("discovery", "Discovery dispute."),
        ("attorney_fees", "Attorney fees."),
        ("visitation", "Visitation schedule."),
        ("domestic_violence", "Domestic violence."),
        ("property", "Property division."),
    ),
    "privilege_class": tuple((p.value, f"Privilege class: {p.value}.") for p in PrivilegeClass),
    "event_date_basis": tuple((b.value, f"Event date basis: {b.value}.") for b in EventDateBasis),
    "anchor_class": (
        ("institution_anchor", "Names a financial institution."),
        ("period_anchor", "Marks a statement or pay period."),
        ("holder_anchor", "Identifies the account holder."),
        ("court_caption", "Court caption block."),
        ("case_anchor", "Case number or case-number label."),
        ("filing_kind_anchor", "Names the kind of filing."),
        ("filed_stamp_anchor", "File-stamp marker or stamp date pattern."),
        ("judge_signature_anchor", "Judge signature block."),
        ("draft_marker", "Marks a document as a draft."),
        ("hearing_anchor", "Language setting a matter for hearing."),
        ("service_anchor", "Service of process or certificate of service."),
        ("discovery_anchor", "Discovery device language."),
        ("affidavit_anchor", "Oath or jurat language."),
        ("bar_anchor", "State bar identifiers and grievance file numbers."),
        ("transcript_anchor", "Transcript structure markers."),
        ("correspondence_anchor", "Letter or email structure."),
        ("pay_anchor", "Earnings statement markers."),
        ("tax_anchor", "Tax form identifiers."),
        ("party_anchor", "A case party name."),
    ),
    "match_mode": tuple((m.value, f"Match mode: {m.value}.") for m in MatchMode),
    "medium": tuple((m.value, f"Medium: {m.value}.") for m in Medium),
}


class MockDocTypeRegistry(DocTypeRegistry):
    """Read-only registry seeded from constants; it never fails validation."""

    def __init__(self, authenticator: UserAuthenticator, doc_types: Sequence[DocType] = DEFAULT_DOC_TYPES) -> None:
        self._auth = authenticator
        self._types = {t.name: t for t in doc_types}

    def doc_types(self, session: Session) -> list[DocType]:
        self._auth.current_user(session)
        return [self._types[name] for name in sorted(self._types)]

    def get(self, session: Session, name: str) -> DocType:
        self._auth.current_user(session)
        try:
            return self._types[name]
        except KeyError:
            raise UnknownDocTypeError(name) from None


class MockVocabulary(Vocabulary):
    """Per-case vocabulary, copied from the seed on first use."""

    def __init__(
        self,
        authenticator: UserAuthenticator,
        cases: CaseRegistry,
        seed: dict[str, tuple[tuple[str, str], ...]] = DEFAULT_VOCABULARY,
    ) -> None:
        self._auth = authenticator
        self._cases = cases
        self._seed = seed
        self._entries: dict[int, dict[str, dict[str, VocabularyEntry]]] = {}

    def _sheet(self, session: Session, case_id: int) -> dict[str, dict[str, VocabularyEntry]]:
        self._cases.get_case(session, case_id)
        sheet = self._entries.get(case_id)
        if sheet is None:
            sheet = {
                field: {value: VocabularyEntry(field, value, definition, _SEED_DATE) for value, definition in rows}
                for field, rows in self._seed.items()
            }
            for field in VOCABULARY_FIELDS:
                sheet.setdefault(field, {})
            self._entries[case_id] = sheet
        return sheet

    @staticmethod
    def _check_field(field_name: str) -> None:
        if field_name not in VOCABULARY_FIELDS:
            raise VocabularyError(field_name)

    def entries(self, session: Session, case_id: int, field_name: str | None = None) -> list[VocabularyEntry]:
        sheet = self._sheet(session, case_id)
        if field_name is None:
            return [e for field in VOCABULARY_FIELDS for e in sheet[field].values()]
        self._check_field(field_name)
        return list(sheet[field_name].values())

    def is_allowed(self, session: Session, case_id: int, field_name: str, value: str) -> bool:
        sheet = self._sheet(session, case_id)
        self._check_field(field_name)
        entry = sheet[field_name].get(value)
        return entry is not None and not entry.deprecated

    def add_value(
        self, session: Session, case_id: int, field_name: str, value: str, definition: str, actor: str
    ) -> VocabularyEntry:
        sheet = self._sheet(session, case_id)
        self._check_field(field_name)
        value = value.strip()
        if not value or value in sheet[field_name]:
            raise VocabularyError(value)
        entry = VocabularyEntry(field_name, value, definition, _now().date())
        sheet[field_name][value] = entry
        return entry

    def deprecate(
        self, session: Session, case_id: int, field_name: str, value: str, reason: str, actor: str
    ) -> VocabularyEntry:
        sheet = self._sheet(session, case_id)
        self._check_field(field_name)
        entry = sheet[field_name].get(value)
        if entry is None or entry.deprecated:
            raise VocabularyError(value)
        entry = dataclasses.replace(entry, deprecated=True, deprecated_date=_now().date(), deprecated_reason=reason)
        sheet[field_name][value] = entry
        return entry


# --------------------------------------------------------------------------- #
# Catalog: shared store and the rule engine (private)
# --------------------------------------------------------------------------- #


class _CatalogStore:
    """Proposals, inventory and the append-only decision log, per case."""

    def __init__(self) -> None:
        self.proposals: dict[int, list[Proposal]] = {}
        self.inventory: dict[int, list[DocRecord]] = {}
        self.log: dict[int, list[DecisionLogEntry]] = {}
        self._proposal_ids = itertools.count(1)
        self._doc_ids = itertools.count(1)
        self._log_ids = itertools.count(1)

    def next_proposal_id(self) -> str:
        return f"P{next(self._proposal_ids):06d}"

    def next_doc_id(self) -> str:
        return f"D{next(self._doc_ids):06d}"

    def record(
        self,
        case_id: int,
        subject_id: str,
        action: LogAction,
        from_value: str,
        to_value: str,
        reason: str,
        actor: str,
        rule_id: str = "",
        rule_version: int | None = None,
    ) -> DecisionLogEntry:
        entry = DecisionLogEntry(
            log_id=f"L{next(self._log_ids):06d}",
            logged_at=_now(),
            subject_id=subject_id,
            action=action,
            from_value=from_value,
            to_value=to_value,
            reason=reason,
            actor=actor,
            rule_id=rule_id,
            rule_version=rule_version,
        )
        self.log.setdefault(case_id, []).append(entry)
        return entry

    def replace_proposal(self, case_id: int, proposal: Proposal) -> None:
        rows = self.proposals[case_id]
        index = next(i for i, p in enumerate(rows) if p.proposal_id == proposal.proposal_id)
        rows[index] = proposal


@dataclasses.dataclass(frozen=True)
class _Evaluation:
    """One rule applied to one file's text."""

    matched: bool
    anchors: tuple[AnchorHit, ...]
    matched_terms: int
    total_terms: int
    missing_terms: tuple[str, ...]
    forbidden_hit: str | None
    extracted: tuple[tuple[str, str], ...]
    extractor_success: tuple[tuple[str, bool], ...]


_TEMPLATE_RE = re.compile(r"\{(\w+)\}")


def _template_names(text: str) -> list[str]:
    return _TEMPLATE_RE.findall(text)


def _resolve_template(text: str, variables: dict[str, str]) -> str:
    return _TEMPLATE_RE.sub(lambda m: variables.get(m.group(1), m.group(0)), text)


def _term_pattern(text: str, mode: MatchMode) -> re.Pattern[str]:
    if mode is MatchMode.REGEX:
        return re.compile(text)
    if mode is MatchMode.LITERAL_SUBSTRING:
        return re.compile(re.escape(text), re.IGNORECASE)
    return re.compile(r"(?<!\w)" + re.escape(text) + r"(?!\w)", re.IGNORECASE)


def _find_term(term_text: str, mode: MatchMode, pages: tuple[str, ...]) -> tuple[int, int, int, int] | None:
    """``(page, line, char_start, char_end)`` of the first hit, 1-based page and line."""
    pattern = _term_pattern(term_text, mode)
    for page_no, page in enumerate(pages, start=1):
        for line_no, line in enumerate(page.splitlines() or [""], start=1):
            m = pattern.search(line)
            if m:
                return page_no, line_no, m.start(), m.end()
    return None


def _evaluate(definition: RuleDefinition, pages: tuple[str, ...], variables: dict[str, str]) -> _Evaluation:
    anchors: list[AnchorHit] = []
    missing: list[str] = []
    for term in definition.required:
        resolved = _resolve_template(term.text, variables)
        hit = _find_term(resolved, term.match_mode, pages)
        if hit is None:
            missing.append(term.text)
            continue
        page, line, start, end = hit
        anchors.append(
            AnchorHit(
                term=term.text,
                normalized_term=" ".join(resolved.lower().split()),
                page=page,
                line=line,
                char_start=start,
                char_end=end,
                match_mode=term.match_mode,
                anchor_class=term.anchor_class,
            )
        )
    forbidden_hit = None
    for term in definition.forbidden:
        if _find_term(_resolve_template(term.text, variables), term.match_mode, pages) is not None:
            forbidden_hit = term.text
            break
    normalized = _normalize_pages(pages)
    extracted: list[tuple[str, str]] = []
    success: list[tuple[str, bool]] = []
    for field, spec in definition.extractors:
        rx = _compile_extractor(spec)
        m = next((hit for page in normalized if (hit := rx.search(page.text))), None) if rx else None
        if m:
            extracted.append((field, (m.group(1) if m.groups() else m.group(0)).strip()))
        success.append((field, m is not None))
    return _Evaluation(
        matched=not missing and forbidden_hit is None and bool(definition.required),
        anchors=tuple(anchors),
        matched_terms=len(anchors),
        total_terms=len(definition.required),
        missing_terms=tuple(missing),
        forbidden_hit=forbidden_hit,
        extracted=tuple(extracted),
        extractor_success=tuple(success),
    )


def _parse_date(text: str) -> date | None:
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%B %d, %Y"):
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            continue
    return None


# --------------------------------------------------------------------------- #
# Catalog: rule library (layer 3)
# --------------------------------------------------------------------------- #


class MockRuleLibrary(RuleLibrary):
    def __init__(
        self,
        authenticator: UserAuthenticator,
        cases: CaseRegistry,
        intake: FileIntake,
        registry: DocTypeRegistry,
        vocabulary: Vocabulary,
        store: _CatalogStore | None = None,
    ) -> None:
        self._auth = authenticator
        self._cases = cases
        self._intake = intake
        self._registry = registry
        self._vocabulary = vocabulary
        self._store = store or _CatalogStore()
        self._versions: dict[int, dict[str, list[Rule]]] = {}  # case -> rule_id -> versions
        self._click_versions: dict[tuple[int, str, int], bool] = {}

    # --- helpers shared with the classifier -------------------------------- #

    def _author_click(
        self, session: Session, case_id: int, definition: RuleDefinition, actor: str, file_id: str
    ) -> Rule:
        library = self._library(session, case_id)
        problems = self._problems(session, case_id, definition)
        if problems:
            raise InvalidRuleError(problems)
        versions = library.get(definition.rule_id, [])
        rule = Rule(definition, len(versions) + 1, RuleStatus.DRAFT, _now(), actor)
        previous_markers = dict(self._click_versions)
        had_log = case_id in self._store.log
        previous_log = list(self._store.log.get(case_id, []))
        try:
            self._register_click_version(case_id, rule.rule_id, rule.version)
            action = LogAction.RULE_AUTHORED if rule.version == 1 else LogAction.RULE_MODIFIED
            self._store.record(
                case_id, rule.rule_id, action, "", RuleStatus.DRAFT.value, "", actor, rule.rule_id, rule.version,
            )
            self._record_click_authored(session, case_id, file_id, rule, actor)
        except BaseException:
            self._click_versions = previous_markers
            if had_log:
                self._store.log[case_id] = previous_log
            else:
                self._store.log.pop(case_id, None)
            raise
        library[rule.rule_id] = [*versions, rule]
        return rule

    def _register_click_version(self, case_id: int, rule_id: str, version: int) -> None:
        self._click_versions[case_id, rule_id, version] = False

    def _set_click_ready(self, case_id: int, rule_id: str, version: int, ready: bool) -> None:
        key = case_id, rule_id, version
        if key in self._click_versions:
            self._click_versions[key] = ready

    def _record_click_authored(self, session: Session, case_id: int, file_id: str, rule: Rule, actor: str) -> None:
        self._auth.current_user(session)
        self._store.record(
            case_id, file_id, LogAction.RULE_AUTHORED_CLICK, "", RuleStatus.DRAFT.value,
            "", actor, rule.rule_id, rule.version,
        )

    def _library(self, session: Session, case_id: int) -> dict[str, list[Rule]]:
        self._cases.get_case(session, case_id)
        return self._versions.setdefault(case_id, {})

    def _current(self, session: Session, case_id: int, rule_id: str) -> Rule:
        versions = self._library(session, case_id).get(rule_id)
        if not versions:
            raise UnknownRuleError(rule_id)
        return versions[-1]

    def _problems(self, session: Session, case_id: int, d: RuleDefinition) -> tuple[str, ...]:
        """Validation per CATALOGING_RULES_DESIGN section 5; machine text."""
        problems: list[str] = []
        doc_type: DocType | None
        try:
            doc_type = self._registry.get(session, d.doc_type)
        except UnknownDocTypeError:
            doc_type = None
            problems.append(f"{d.rule_id}: unknown doc_type {d.doc_type}")
        n = len(d.required)
        if not MIN_REQUIRED_TERMS <= n <= MAX_REQUIRED_TERMS:
            problems.append(f"{d.rule_id}: {n} required terms; allowed {MIN_REQUIRED_TERMS}..{MAX_REQUIRED_TERMS}")
        classes = {t.anchor_class for t in d.required if t.anchor_class}
        if doc_type is not None:
            for ac in doc_type.minimum_anchor_classes:
                if ac not in classes:
                    problems.append(f"{d.rule_id}: no required term of anchor class {ac}")
            declared = {f.name for f in doc_type.fields}
            for name, _ in d.fields + d.extractors:
                if name not in declared:
                    problems.append(f"{d.rule_id}: field {name} not declared by {d.doc_type}")
        for ac in sorted(classes):
            if not self._vocabulary.is_allowed(session, case_id, "anchor_class", ac):
                problems.append(f"{d.rule_id}: anchor class {ac} not in vocabulary")
        variables = self._cases.settings(session, case_id).template_variables()
        for term in d.required + d.forbidden:
            for name in _template_names(term.text):
                if name not in variables:
                    problems.append(f"{d.rule_id}: unknown template variable {name} in {term.text!r}")
                elif not variables[name].strip():
                    problems.append(f"{d.rule_id}: template variable empty: {name}")
            if term.match_mode is MatchMode.REGEX:
                try:
                    re.compile(term.text)
                except re.error as exc:
                    problems.append(f"{d.rule_id}: bad regex {term.text!r}: {exc}")
        return tuple(problems)

    def _active_rules(self, session: Session, case_id: int) -> list[Rule]:
        """The active version of every rule that has one (a newer draft does
        not displace it until activated)."""
        return self.rules(session, case_id, status=RuleStatus.ACTIVE)

    # --- interface ---------------------------------------------------------- #

    def rules(self, session: Session, case_id: int, status: RuleStatus | None = None) -> list[Rule]:
        out: list[Rule] = []
        for _, versions in sorted(self._library(session, case_id).items()):
            matching = versions if status is None else [v for v in versions if v.status is status]
            if matching:
                out.append(matching[-1])
        return out

    def get_rule(self, session: Session, case_id: int, rule_id: str) -> Rule:
        return self._current(session, case_id, rule_id)

    def history(self, session: Session, case_id: int, rule_id: str) -> list[Rule]:
        versions = self._library(session, case_id).get(rule_id)
        if not versions:
            raise UnknownRuleError(rule_id)
        return list(versions)

    def author(self, session: Session, case_id: int, definition: RuleDefinition, actor: str) -> Rule:
        library = self._library(session, case_id)
        problems = self._problems(session, case_id, definition)
        if problems:
            raise InvalidRuleError(problems)
        versions = library.setdefault(definition.rule_id, [])
        rule = Rule(definition, len(versions) + 1, RuleStatus.DRAFT, _now(), actor)
        versions.append(rule)
        action = LogAction.RULE_AUTHORED if rule.version == 1 else LogAction.RULE_MODIFIED
        self._store.record(
            case_id, definition.rule_id, action, "", RuleStatus.DRAFT.value, "", actor, definition.rule_id, rule.version
        )
        return rule

    def dry_run(
        self, session: Session, case_id: int, rule_id: str, file_ids: Sequence[str] | None = None
    ) -> DryRunReport:
        rule = self._current(session, case_id, rule_id)
        if file_ids is None:
            records = [
                r
                for r in self._intake.files(session, case_id, limit=1_000_000)
                if r.phase2_status is Phase2Status.QUEUED
            ]
        else:
            records = [self._intake.get_file(session, case_id, fid) for fid in file_ids]
        variables = self._cases.settings(session, case_id).template_variables()
        others = [r for r in self._active_rules(session, case_id) if r.rule_id != rule_id]
        matches: list[DryRunMatch] = []
        successes = total_extractors = 0
        window = self._cases.settings(session, case_id).first_pages_ocr_window
        for record in records:
            pages = _read_pages(record)[:window]
            ev = _evaluate(rule.definition, pages, variables)
            if not ev.matched:
                continue
            also = tuple(o.rule_id for o in others if _evaluate(o.definition, pages, variables).matched)
            successes += sum(1 for _, ok in ev.extractor_success if ok)
            total_extractors += len(ev.extractor_success)
            matches.append(
                DryRunMatch(
                    file_id=record.file_id,
                    anchors=ev.anchors,
                    already_matched_by=also,
                    extractor_success=ev.extractor_success,
                    false_positive_risk=record.file_id in rule.definition.known_non_matches,
                )
            )
        return DryRunReport(
            rule_id=rule_id,
            version=rule.version,
            files_checked=len(records),
            matches=tuple(matches),
            new_conflicts=sum(1 for m in matches if m.already_matched_by),
            extractor_success_rate=None if total_extractors == 0 else successes / total_extractors,
        )

    def activate(self, session: Session, case_id: int, rule_id: str, actor: str) -> Rule:
        versions = self._library(session, case_id).get(rule_id)
        if not versions:
            raise UnknownRuleError(rule_id)
        current = versions[-1]
        if current.status is not RuleStatus.DRAFT:
            raise RuleStateError(rule_id)
        if self._click_versions.get((case_id, rule_id, current.version)) is False:
            raise RuleStateError(rule_id)
        now = _now()
        for i, old in enumerate(versions[:-1]):
            if old.status is RuleStatus.ACTIVE:
                versions[i] = dataclasses.replace(
                    old, status=RuleStatus.RETIRED, retired_at=now, retired_reason=f"superseded by version {current.version}"
                )
        active = dataclasses.replace(current, status=RuleStatus.ACTIVE, modified_at=now, modified_by=actor)
        versions[-1] = active
        self._store.record(
            case_id, rule_id, LogAction.RULE_MODIFIED, RuleStatus.DRAFT.value, RuleStatus.ACTIVE.value, "", actor,
            rule_id, active.version,
        )
        return active

    def retire(self, session: Session, case_id: int, rule_id: str, actor: str, reason: str) -> Rule:
        versions = self._library(session, case_id).get(rule_id)
        if not versions:
            raise UnknownRuleError(rule_id)
        current = versions[-1]
        if current.status is not RuleStatus.ACTIVE:
            raise RuleStateError(rule_id)
        retired = dataclasses.replace(current, status=RuleStatus.RETIRED, retired_at=_now(), retired_reason=reason)
        versions[-1] = retired
        self._store.record(
            case_id, rule_id, LogAction.RULE_RETIRED, RuleStatus.ACTIVE.value, RuleStatus.RETIRED.value, reason, actor,
            rule_id, retired.version,
        )
        return retired


# --------------------------------------------------------------------------- #
# Catalog: classifier (Phase 3)
# --------------------------------------------------------------------------- #


@dataclasses.dataclass(frozen=True)
class _Outcome:
    """What applying the active rules to one file produced. ``reason`` is set
    exactly when the classifier must pause."""

    status: MatchStatus
    reason: PauseReason | None
    doc_type: DocType
    rule: Rule | None
    ev: _Evaluation | None
    conflicting: tuple[str, ...]
    missing_fields: tuple[str, ...]
    diagnostics: tuple[RuleDiagnostic, ...]
    hints: tuple[TextHint, ...]
    pages: tuple[str, ...]


@dataclasses.dataclass
class _RunState:
    run: ClassifierRun
    file_ids: list[str]
    cursor: int = 0
    pause: PausePayload | None = None
    outcome: _Outcome | None = None
    skipped: list[str] = dataclasses.field(default_factory=list)


class MockClassifier(Classifier):
    def __init__(
        self,
        authenticator: UserAuthenticator,
        cases: CaseRegistry,
        intake: FileIntake,
        registry: DocTypeRegistry,
        rules: MockRuleLibrary,
        store: _CatalogStore,
    ) -> None:
        self._auth = authenticator
        self._cases = cases
        self._intake = intake
        self._registry = registry
        self._rules = rules
        self._store = store
        self._run_ids = itertools.count(1)
        self._runs: dict[str, _RunState] = {}
        self._by_case: dict[int, list[str]] = {}

    # --- checklist (SCANNER section 15) ------------------------------------ #

    def _checklist(self, session: Session, case_id: int) -> tuple[CaseSettings, list[Rule], dict[str, DocType]]:
        settings = self._cases.settings(session, case_id)
        missing = settings.missing_template_variables()
        if missing:
            raise MissingTemplateVariablesError(missing)
        try:
            types = {t.name: t for t in self._registry.doc_types(session)}
        except RegistryLoadError as exc:
            raise RunStartError(exc.problems) from exc
        active = self._rules._active_rules(session, case_id)
        problems: list[str] = []
        for rule in active:
            problems.extend(self._rules._problems(session, case_id, rule.definition))
        if problems:
            raise RunStartError(tuple(problems))
        return settings, active, types

    # --- classification of one file ---------------------------------------- #

    def _classify(
        self, record: FileRecord, settings: CaseSettings, active: list[Rule], types: dict[str, DocType]
    ) -> _Outcome:
        unknown = types.get(UNKNOWN_PENDING_REVIEW, _UNKNOWN_TYPE)
        pages = _read_pages(record)
        shown = pages[: max(1, settings.first_pages_ocr_window)]
        if record.phase2_status is Phase2Status.OCR_PROBLEM or record.ocr_quality_status in (
            OcrQualityStatus.EMPTY_TEXT,
            OcrQualityStatus.OCR_ERROR,
        ) or (record.medium in (Medium.PDF_TEXT, Medium.PDF_SCANNED) and not any(page.strip() for page in shown)):
            return _Outcome(MatchStatus.OCR_PROBLEM, PauseReason.OCR_PROBLEM, unknown, None, None, (), (), (), (), shown)
        variables = settings.template_variables()
        evaluations = [(rule, _evaluate(rule.definition, shown, variables)) for rule in active]
        diagnostics = tuple(
            RuleDiagnostic(rule.rule_id, ev.matched_terms, ev.total_terms, ev.missing_terms, ev.forbidden_hit)
            for rule, ev in evaluations
        )
        hints = tuple(
            TextHint(feature=anchor.term, doc_types=(rule.definition.doc_type,))
            for rule, ev in evaluations
            if not ev.matched
            for anchor in ev.anchors[:1]
        )
        hits = [(rule, ev) for rule, ev in evaluations if ev.matched]
        if not hits:
            return _Outcome(
                MatchStatus.UNKNOWN, PauseReason.NO_RULE_MATCHED, unknown, None, None, (), (), diagnostics, hints, shown
            )
        if len(hits) > 1:
            ids = tuple(rule.rule_id for rule, _ in hits)
            high_risk = any(types.get(rule.definition.doc_type, unknown).high_risk for rule, _ in hits)
            reason = PauseReason.CONFLICT if high_risk else None
            return _Outcome(MatchStatus.CONFLICT, reason, unknown, None, None, ids, (), diagnostics, hints, shown)
        rule, ev = hits[0]
        doc_type = types.get(rule.definition.doc_type, unknown)
        failed = tuple(name for name, ok in ev.extractor_success if not ok)
        if failed:
            return _Outcome(
                MatchStatus.INCOMPLETE, PauseReason.INCOMPLETE, unknown, rule, ev, (), failed, diagnostics, hints, shown
            )
        return _Outcome(MatchStatus.MATCHED, None, doc_type, rule, ev, (), (), diagnostics, hints, shown)

    def _write(self, case_id: int, record: FileRecord, run_id: str, o: _Outcome) -> Proposal:
        rule, ev = o.rule, o.ev
        definition = rule.definition if rule else None
        basis = o.doc_type.event_date_basis
        privilege = o.doc_type.default_privilege_class
        if definition is not None and o.status is MatchStatus.MATCHED:
            basis = definition.event_date_basis_override or basis
            privilege = definition.privilege_class_override or privilege
        event_date = None
        if ev is not None and o.doc_type.event_date_field:
            value = dict(ev.extracted).get(o.doc_type.event_date_field)
            event_date = _parse_date(value) if value else None
        matched = o.status is MatchStatus.MATCHED
        proposal = Proposal(
            proposal_id=self._store.next_proposal_id(),
            file_id=record.file_id,
            run_id=run_id,
            proposed_at=_now(),
            match_status=o.status,
            rule_id=rule.rule_id if rule else None,
            rule_version=rule.version if rule else None,
            rule_status=rule.status if rule else None,
            conflicting_rule_ids=o.conflicting,
            doc_type=o.doc_type.name if matched else UNKNOWN_PENDING_REVIEW,
            document_family=o.doc_type.family if matched else "unknown",
            proposed_fields=definition.fields if definition else (),
            extracted_fields=ev.extracted if ev else (),
            extractor_success=ev.extractor_success if ev else (),
            event_date=event_date,
            event_date_basis=basis,
            privilege_class=privilege,
            ocr_quality_status=record.ocr_quality_status,
            needs_reocr=record.needs_reocr,
            source_context=record.source_context,
            matched_anchors=ev.anchors if ev else (),
            possible_combined_pdf=False,
            review_warnings=(),
            cluster_id=f"{run_id}-{rule.rule_id}" if matched and rule else record.sha256[:16],
            subgroup_key=json.dumps(
                {axis: dict((*(definition.fields if definition else ()), *(ev.extracted if ev else ()))).get(axis)
                 for axis in o.doc_type.subgroup_axes}
            ) if matched else "",
            review_status=ReviewStatus.PENDING,
        )
        self._store.proposals.setdefault(case_id, []).append(proposal)
        return proposal

    # --- run bookkeeping --------------------------------------------------- #

    def _state(self, session: Session, run_id: str) -> _RunState:
        self._auth.current_user(session)
        state = self._runs.get(run_id)
        if state is None:
            raise UnknownRunError(run_id)
        return state

    def _counts(self, case_id: int, run_id: str) -> tuple[tuple[MatchStatus, int], ...]:
        latest: dict[str, MatchStatus] = {}
        for p in self._store.proposals.get(case_id, []):
            if p.run_id == run_id:
                latest[p.file_id] = p.match_status
        tally = Counter(latest.values())
        return tuple((status, tally[status]) for status in MatchStatus if tally[status])

    def _update(self, state: _RunState, **changes: object) -> ClassifierRun:
        counts = self._counts(state.run.case_id, state.run.run_id)
        state.run = dataclasses.replace(state.run, counts=counts, **changes)  # type: ignore[arg-type]
        return state.run

    def _payload(self, record: FileRecord, o: _Outcome, state: _RunState, active_count: int) -> PausePayload:
        text = "\n".join(_read_pages(record))
        return PausePayload(
            file_id=record.file_id,
            original_filename=record.original_filename,
            medium=record.medium,
            ocr_char_count=len(text),
            pages=record.pages,
            ocr_quality_status=record.ocr_quality_status,
            text_pages=o.pages,
            diagnostics=o.diagnostics,
            hints=o.hints,
            reason=o.reason or PauseReason.NO_RULE_MATCHED,
            conflicting_rule_ids=o.conflicting,
            missing_fields=o.missing_fields,
            position=state.cursor + 1,
            total=len(state.file_ids),
            active_rule_count=active_count,
        )

    def _pause(self, state: _RunState, record: FileRecord, outcome: _Outcome, active_count: int) -> StepResult:
        state.outcome = outcome
        state.pause = self._payload(record, outcome, state, active_count)
        self._update(state, status=RunStatus.PAUSED, paused_at_file_id=record.file_id)
        return StepResult(state.run, state.pause)

    def _advance(self, session: Session, state: _RunState) -> StepResult:
        """Process from the cursor until the next pause or the end."""
        case_id = state.run.case_id
        settings, active, types = self._checklist(session, case_id)
        while state.cursor < len(state.file_ids):
            record = self._intake.get_file(session, case_id, state.file_ids[state.cursor])
            outcome = self._classify(record, settings, active, types)
            if outcome.reason is not None and outcome.status is not MatchStatus.OCR_PROBLEM:
                return self._pause(state, record, outcome, len(active))
            self._write(case_id, record, state.run.run_id, outcome)
            state.cursor += 1
            self._update(state, processed=state.cursor, status=RunStatus.RUNNING, paused_at_file_id=None)
        state.pause = state.outcome = None
        self._update(state, status=RunStatus.COMPLETE, finished_at=_now(), paused_at_file_id=None, processed=state.cursor)
        return StepResult(state.run, None)

    # --- interface ---------------------------------------------------------- #

    def pause(self, session: Session, run_id: str) -> PausePayload:
        return self.pending_pause(session, run_id)

    def pending_pause(self, session: Session, run_id: str) -> PausePayload:
        state = self._state(session, run_id)
        if state.run.status is not RunStatus.PAUSED or state.pause is None:
            raise RunStateError(run_id)
        return state.pause

    def start(self, session: Session, case_id: int, file_ids: Sequence[str] | None = None) -> ClassifierRun:
        self._cases.get_case(session, case_id)
        self._checklist(session, case_id)
        if file_ids is None:
            ids = [
                r.file_id
                for r in self._intake.files(session, case_id, limit=1_000_000)
                if r.phase2_status in (Phase2Status.QUEUED, Phase2Status.OCR_PROBLEM)
            ]
        else:
            ids = [self._intake.get_file(session, case_id, fid).file_id for fid in file_ids]
        run = ClassifierRun(
            run_id=f"R{next(self._run_ids):04d}",
            case_id=case_id,
            started_at=_now(),
            finished_at=None,
            status=RunStatus.RUNNING,
            processed=0,
            total=len(ids),
            paused_at_file_id=None,
            counts=(),
        )
        self._runs[run.run_id] = _RunState(run, ids)
        self._by_case.setdefault(case_id, []).insert(0, run.run_id)
        return run

    def step(self, session: Session, run_id: str) -> StepResult:
        state = self._state(session, run_id)
        if state.run.status is not RunStatus.RUNNING:
            raise RunStateError(run_id)
        return self._advance(session, state)

    def resolve(self, session: Session, run_id: str, resolution: Resolution) -> StepResult:
        state = self._state(session, run_id)
        if state.run.status is not RunStatus.PAUSED or state.pause is None or state.outcome is None:
            raise RunStateError(run_id)
        case_id = state.run.case_id
        record = self._intake.get_file(session, case_id, state.pause.file_id)
        if resolution is Resolution.ABORT:
            self._update(state, status=RunStatus.ABORTED, finished_at=_now())
            return StepResult(state.run, None)
        if resolution is Resolution.SKIP:
            if state.outcome.status is not MatchStatus.OCR_PROBLEM:
                self._write(case_id, record, run_id, state.outcome)
            state.skipped.append(record.file_id)
            state.cursor += 1
            state.pause = state.outcome = None
            self._update(state, status=RunStatus.RUNNING, paused_at_file_id=None, processed=state.cursor)
            return self._advance(session, state)
        # RELOAD: re-run the checklist; on failure the run is untouched.
        settings, active, types = self._checklist(session, case_id)
        still_skipped: list[str] = []
        for file_id in state.skipped:  # backfill, append-only
            earlier = self._intake.get_file(session, case_id, file_id)
            outcome = self._classify(earlier, settings, active, types)
            if outcome.reason is None:
                proposal = self._write(case_id, earlier, run_id, outcome)
                self._store.record(
                    case_id, file_id, LogAction.RECLASSIFY, UNKNOWN_PENDING_REVIEW, proposal.doc_type,
                    "backfill after reload", "", proposal.rule_id or "", proposal.rule_version,
                )
            else:
                still_skipped.append(file_id)
        state.skipped = still_skipped
        outcome = self._classify(record, settings, active, types)
        if outcome.reason is not None and outcome.status is not MatchStatus.OCR_PROBLEM:
            return self._pause(state, record, outcome, len(active))
        self._write(case_id, record, run_id, outcome)
        state.cursor += 1
        state.pause = state.outcome = None
        self._update(state, status=RunStatus.RUNNING, paused_at_file_id=None, processed=state.cursor)
        return self._advance(session, state)

    def resume(self, session: Session, run_id: str) -> StepResult:
        state = self._state(session, run_id)
        if state.run.status is not RunStatus.ABORTED:
            raise RunStateError(run_id)
        self._checklist(session, state.run.case_id)
        state.pause = state.outcome = None
        self._update(state, status=RunStatus.RUNNING, finished_at=None, paused_at_file_id=None)
        return self._advance(session, state)

    def runs(self, session: Session, case_id: int) -> list[ClassifierRun]:
        self._cases.get_case(session, case_id)
        return [self._runs[rid].run for rid in self._by_case.get(case_id, [])]


# --------------------------------------------------------------------------- #
# Catalog: proposal review (the only writer of the inventory)
# --------------------------------------------------------------------------- #


class MockProposalReview(ProposalReview):
    def __init__(
        self,
        authenticator: UserAuthenticator,
        cases: CaseRegistry,
        intake: FileIntake,
        registry: DocTypeRegistry,
        vocabulary: Vocabulary,
        store: _CatalogStore,
    ) -> None:
        self._auth = authenticator
        self._cases = cases
        self._intake = intake
        self._registry = registry
        self._vocabulary = vocabulary
        self._store = store

    def _find(self, session: Session, case_id: int, proposal_id: str) -> Proposal:
        self._cases.get_case(session, case_id)
        for p in self._store.proposals.get(case_id, []):
            if p.proposal_id == proposal_id:
                return p
        raise UnknownProposalError(proposal_id)

    def proposals(
        self,
        session: Session,
        case_id: int,
        status: ReviewStatus | None = ReviewStatus.PENDING,
        run_id: str | None = None,
        limit: int = 200,
    ) -> list[Proposal]:
        self._cases.get_case(session, case_id)
        rows = [
            p
            for p in self._store.proposals.get(case_id, [])
            if (status is None or p.review_status is status) and (run_id is None or p.run_id == run_id)
        ]
        return rows[:limit]

    def get_proposal(self, session: Session, case_id: int, proposal_id: str) -> Proposal:
        return self._find(session, case_id, proposal_id)

    def _apply_changes(self, case_id: int, changes, reviewer: str, reason: str) -> None:
        rows = self._store.inventory.get(case_id, [])
        for c in changes:
            index = next(i for i, d in enumerate(rows) if d.doc_id == c.doc_id)
            value = c.new
            if c.column == "issue_tags":
                value = tuple(json.loads(c.new))
            elif c.column == "privilege_class":
                value = PrivilegeClass(c.new)
            rows[index] = dataclasses.replace(rows[index], **{c.column: value, "last_modified": _now(), "modified_by": reviewer})
            action = {"privilege_class": LogAction.PRIVILEGE_CHANGE, "issue_tags": LogAction.RELEVANCE_CHANGE,
                      "status": LogAction.RELEVANCE_CHANGE}.get(c.column, LogAction.RECLASSIFY)
            self._store.record(
                case_id, c.doc_id, action, f"{c.column}={c.old}", f"{c.column}={c.new}", reason, reviewer
            )

    def promote(
        self,
        session: Session,
        case_id: int,
        proposal_id: str,
        reviewer: str,
        notes: str = "",
        overrides: PromotionOverrides | None = None,
    ) -> DocRecord:
        p = self._find(session, case_id, proposal_id)
        if p.review_status is not ReviewStatus.PENDING:
            raise ProposalStateError(proposal_id)
        ov = overrides or PromotionOverrides()
        doc_type = ov.doc_type or (p.doc_type if p.match_status is MatchStatus.MATCHED else None)
        if doc_type is None:
            raise ProposalStateError(proposal_id)
        if not self._vocabulary.is_allowed(session, case_id, "doc_type", doc_type):
            raise VocabularyError(doc_type)
        if ov.custodian and not self._vocabulary.is_allowed(session, case_id, "custodian", ov.custodian):
            raise VocabularyError(ov.custodian)
        for tag in ov.issue_tags:
            if not self._vocabulary.is_allowed(session, case_id, "issue_tag", tag):
                raise VocabularyError(tag)
        try:
            entry = self._registry.get(session, doc_type)
            family, event_field = entry.family, entry.event_date_field
            specs = {f.name: f for f in entry.fields}
        except UnknownDocTypeError:
            family, event_field, specs = p.document_family, None, {}
        fields = {**dict(p.proposed_fields), **dict(p.extracted_fields)}
        allowed = lambda field_name, value: self._vocabulary.is_allowed(session, case_id, field_name, value)
        for name, value in ov.fields:
            spec = specs.get(name)
            if spec is not None:
                if not value.strip() and spec.required:
                    raise VocabularyError(f"{name}=")
                ok, value, _ = validate_field_value(spec, value, allowed) if value.strip() else (True, "", "")
                if not ok:
                    raise VocabularyError(name)
            fields[name] = value
        now = _now()
        doc = DocRecord(
            doc_id=self._store.next_doc_id(),
            parent_file_id=p.file_id,
            parent_doc_id=None,
            page_range="",
            split_status="not_split",
            doc_type=doc_type,
            document_family=family,
            event_date=p.event_date,
            event_date_basis=p.event_date_basis,
            secondary_dates=other_dates(specs, event_field, fields),
            custodian=ov.custodian,
            fields=tuple(fields.items()),
            content_hash=self._intake.get_file(session, case_id, p.file_id).sha256,
            document_family_id=p.cluster_id,
            canonical=True,
            privilege_class=ov.privilege_class or p.privilege_class,
            issue_tags=ov.issue_tags,
            excerpt_of_doc_id=None,
            status="active",
            last_modified=now,
            modified_by=reviewer,
            promoted_from_proposal_id=p.proposal_id,
        )
        self._store.inventory.setdefault(case_id, []).append(doc)
        self._store.replace_proposal(
            case_id,
            dataclasses.replace(
                p,
                review_status=ReviewStatus.PROMOTED,
                reviewed_by=reviewer,
                reviewed_at=now,
                review_notes=notes,
                promoted_to_doc_id=doc.doc_id,
            ),
        )
        self._store.record(
            case_id, p.proposal_id, LogAction.PROMOTE, p.doc_type, doc_type, notes, reviewer, p.rule_id or "", p.rule_version
        )
        return doc

    def reject(self, session: Session, case_id: int, proposal_id: str, reviewer: str, reason: str) -> Proposal:
        p = self._find(session, case_id, proposal_id)
        if p.review_status is not ReviewStatus.PENDING:
            raise ProposalStateError(proposal_id)
        rejected = dataclasses.replace(
            p, review_status=ReviewStatus.REJECTED, reviewed_by=reviewer, reviewed_at=_now(), review_notes=reason
        )
        self._store.replace_proposal(case_id, rejected)
        self._store.record(
            case_id, p.proposal_id, LogAction.DEMOTE, p.doc_type, "", reason, reviewer, p.rule_id or "", p.rule_version
        )
        return rejected

    def inventory(self, session: Session, case_id: int, limit: int = 200) -> list[DocRecord]:
        self._cases.get_case(session, case_id)
        return list(self._store.inventory.get(case_id, []))[:limit]

    def decision_log(self, session: Session, case_id: int, subject_id: str | None = None) -> list[DecisionLogEntry]:
        self._cases.get_case(session, case_id)
        return [e for e in self._store.log.get(case_id, []) if subject_id is None or e.subject_id == subject_id]


class MockRuleAuthoring(ProductionRuleAuthoring):
    """The same PDF editor semantics over the in-memory catalog services."""


def build_mock_catalog(
    authenticator: UserAuthenticator, cases: CaseRegistry, intake: FileIntake
) -> tuple[MockDocTypeRegistry, MockVocabulary, MockRuleLibrary, MockClassifier, MockProposalReview]:
    """The five catalog stand-ins wired to one shared store."""
    store = _CatalogStore()
    registry = MockDocTypeRegistry(authenticator)
    vocabulary = MockVocabulary(authenticator, cases)
    rules = MockRuleLibrary(authenticator, cases, intake, registry, vocabulary, store)
    classifier = MockClassifier(authenticator, cases, intake, registry, rules, store)
    review = MockProposalReview(authenticator, cases, intake, registry, vocabulary, store)
    return registry, vocabulary, rules, classifier, review


# --------------------------------------------------------------------------- #
# Document classes and filing
# --------------------------------------------------------------------------- #


class MockDocClassRegistry(DocClassRegistry):
    """The shipped class table, read once on first use."""

    def __init__(self, authenticator: UserAuthenticator, classes_csv: str | Path) -> None:
        self._auth = authenticator
        self._csv = Path(classes_csv)
        self._rows: list[DocClass] | None = None

    def classes(self, session: Session) -> list[DocClass]:
        self._auth.current_user(session)
        if self._rows is None:
            self._rows = self._read()
        return list(self._rows)

    def _read(self) -> list[DocClass]:
        """All or nothing, so ``create_tree`` never sees a path that leaves its folder."""
        try:
            with self._csv.open(encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                header = reader.fieldnames or ()
                rows = list(reader)
        except OSError as exc:
            raise StorageError(str(exc)) from exc
        except (UnicodeDecodeError, csv.Error) as exc:
            raise ClassListLoadError((f"{self._csv.name}: {exc}",)) from exc
        # Checked apart from the rows: there may be none, and a repeated column hides a value.
        if sorted(header) != ["class_id", "relative_path", "scope"]:
            raise ClassListLoadError((f"{self._csv.name}: columns must be class_id, relative_path, scope",))
        problems: list[str] = []
        seen: set[tuple[str, str]] = set()
        for line, row in enumerate(rows, start=2):
            if set(row) != {"class_id", "relative_path", "scope"} or not all((v or "").strip() for v in row.values()):
                problems.append(f"line {line}: needs class_id, relative_path and scope")
                continue
            path = row["relative_path"]
            if "\\" in path or ":" in path or not all(p and p == p.strip().rstrip(".") for p in path.split("/")):
                problems.append(f"line {line}: not a plain relative path {path}")
            for name in ("class_id", "relative_path"):
                if (name, row[name].lower()) in seen:
                    problems.append(f"line {line}: repeated {name} {row[name]}")
                seen.add((name, row[name].lower()))
        if problems:
            raise ClassListLoadError(tuple(problems))
        return sorted((DocClass(**row) for row in rows), key=lambda c: c.class_id)

    def get(self, session: Session, class_id: str) -> DocClass:
        for row in self.classes(session):
            if row.class_id == class_id:
                return row
        raise UnknownClassError(class_id)


class MockDocFiling(DocFiling):
    """In-memory class history. ``create_tree`` makes real folders, like the
    mock normalizer writes real files."""

    def __init__(
        self,
        authenticator: UserAuthenticator,
        cases: CaseRegistry,
        registry: DocClassRegistry,
        review: ProposalReview,
    ) -> None:
        self._auth = authenticator
        self._cases = cases
        self._registry = registry
        self._review = review
        self._history: dict[int, list[ClassAssignment]] = {}

    def create_tree(self, session: Session, dest_folder: str) -> FolderTreeReport:
        self._auth.current_user(session)
        paths = [c.relative_path for c in self._registry.classes(session)]
        root = Path(dest_folder)
        if not dest_folder.strip() or not root.is_dir():
            raise RootNotFoundError(dest_folder)
        needed = {root.joinpath(*p.split("/")[:n]) for p in paths for n in range(1, p.count("/") + 2)}
        try:
            blocked = sorted(f.relative_to(root).as_posix() for f in needed if os.path.lexists(f) and not f.is_dir())
            if blocked:
                raise FolderTreeError(tuple(blocked))
            existing = tuple(p for p in paths if (root / p).is_dir())
            created = tuple(p for p in paths if p not in existing)
            for path in created:
                (root / path).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StorageError(str(exc)) from exc
        return FolderTreeReport(dest_folder, created, existing)

    def assign(
        self, session: Session, case_id: int, doc_id: str, class_id: str, reviewer: str, reason: str
    ) -> ClassAssignment:
        docs = self._review.inventory(session, case_id, limit=sys.maxsize)
        reviewer, reason = reviewer.strip(), reason.strip()
        if not reviewer or not reason:
            raise InvalidAssignmentError(doc_id)
        if doc_id not in {d.doc_id for d in docs}:
            raise UnknownDocError(doc_id)
        self._registry.get(session, class_id)
        history = self.history(session, case_id, doc_id)
        previous = history[-1].class_id if history else ""
        if previous == class_id:
            raise InvalidAssignmentError(doc_id)
        entry = ClassAssignment(doc_id, class_id, previous, reviewer, reason, datetime.now(timezone.utc))
        self._history.setdefault(case_id, []).append(entry)
        return entry

    def assignments(self, session: Session, case_id: int) -> list[ClassAssignment]:
        current = {e.doc_id: e for e in self.history(session, case_id)}
        return [current[doc_id] for doc_id in sorted(current, key=lambda d: (len(d), d))]

    def history(self, session: Session, case_id: int, doc_id: str | None = None) -> list[ClassAssignment]:
        self._cases.get_case(session, case_id)
        return [e for e in self._history.get(case_id, []) if doc_id is None or e.doc_id == doc_id]


# --------------------------------------------------------------------------- #
# Docket search (eCourts portal stand-in)
# --------------------------------------------------------------------------- #

_PORTAL_FIELDS = ("style", "case_type", "status", "filed_date", "location", "judge", "events")

#: The portal's Case Status list as (label, code); ``SearchParams.status``
#: must be one of either, matched case-insensitively.
_CASE_STATUSES = (
    ("Pending", "PEND"),
    ("Disposed", "DISP"),
    ("Closed", "CLSD"),
    ("Reopened", "REOP"),
    ("Inactive", "INAC"),
)


def _status_label(text: str) -> str | None:
    """The canonical label for a Case Status label or code, or ``None``."""
    wanted = text.strip().lower()
    for label, code in _CASE_STATUSES:
        if wanted in (label.lower(), code.lower()):
            return label
    return None


class MockPortal:
    """What ``MockDocketSearcher`` fetches from. Tests and the demo publish
    cases here; every published case matches any search except a
    ``CASE_NUMBER`` search, which matches by number. Set ``captcha`` to make
    the next run ask for a human; add a case number to ``failing`` to make
    fetching it raise ``PortalError``."""

    def __init__(self) -> None:
        self._cases: dict[str, dict[str, object]] = {}
        self.captcha = False
        self.incomplete: tuple[str, int, str] | None = None
        self.failing: set[str] = set()
        self.documents = {}
        self.document_calls = []
        self.document_failures = set()
        self.discovery_failures = set()

    def publish_document(self, case_number, identity, filename, data, *, content_type="application/pdf", unavailable=""):
        self.documents.setdefault(case_number, []).append((identity, filename, data, content_type, unavailable))

    def publish(
        self,
        case_number: str,
        *,
        style: str = "",
        case_type: str = "",
        status: str = "",
        filed_date: date | None = None,
        location: str = "",
        judge: str = "",
        events: Sequence[tuple] = (),
    ) -> None:
        self._cases[case_number] = {
            "style": style,
            "case_type": case_type,
            "status": status,
            "filed_date": filed_date,
            "location": location,
            "judge": judge,
            "events": tuple(events),
        }

    def update(self, case_number: str, **fields: object) -> None:
        unknown = set(fields) - set(_PORTAL_FIELDS)
        if unknown:
            raise ValueError(f"unknown portal fields: {sorted(unknown)}")
        if "events" in fields:
            fields["events"] = tuple(fields["events"])  # type: ignore[arg-type]
        self._cases[case_number].update(fields)

    def search(self, params: SearchParams) -> list[str]:
        numbers = sorted(self._cases)
        if params.mode is SearchMode.CASE_NUMBER:
            wanted = _squash(params.case_number)
            numbers = [n for n in numbers if _squash(n) == wanted or _squash(n).startswith(wanted + "-")]
        if params.status:
            label = _status_label(params.status)
            numbers = [n for n in numbers if _status_label(str(self._cases[n]["status"])) == label]
        return numbers

    def fetch(self, case_number: str) -> dict[str, object]:
        if case_number in self.failing:
            raise PortalError(case_number)
        return dict(self._cases[case_number])


def _squash(number: str) -> str:
    return re.sub(r"\s", "", number).upper()


def _event(e: tuple) -> DocketEvent:
    index, event_date, description, filing_party, officer, created = (tuple(e) + ("",) * 6)[:6]
    return DocketEvent(
        str(index),
        event_date if isinstance(event_date, date) else None,
        str(description),
        str(filing_party),
        str(officer),
        str(created),
    )


def _events_json(events: Sequence[DocketEvent]) -> str:
    """The ``ChangeRecord`` value for ``EVENTS``: a JSON array of event objects."""
    return json.dumps(
        [
            {
                "index": e.index,
                "event_date": e.event_date.isoformat() if e.event_date else "",
                "description": e.description,
                "filing_party": e.filing_party,
                "judicial_officer": e.judicial_officer,
                "created_text": e.created_text,
            }
            for e in events
        ]
    )


def _validate_params(label: str, p: SearchParams) -> None:
    if not label.strip():
        raise InvalidSearchError("label")
    try:
        mode = SearchMode(p.mode)
    except ValueError as exc:
        raise InvalidSearchError("mode") from exc
    if mode is SearchMode.ATTORNEY and not p.bar_number.strip():
        raise InvalidSearchError("bar_number")
    if mode is SearchMode.CASE_NUMBER and not p.case_number.strip():
        raise InvalidSearchError("case_number")
    if mode is SearchMode.PARTY and not p.last_name.strip():
        raise InvalidSearchError("last_name")
    if mode is SearchMode.PARTY and not p.first_name.strip():
        raise InvalidSearchError("first_name")
    if mode is SearchMode.DATE_RANGE and p.start_date is None and p.end_date is None:
        raise InvalidSearchError("filing_dates")
    if p.start_date and p.end_date and p.start_date > p.end_date:
        raise InvalidSearchError("filing_date_order")
    if p.dob_from and p.dob_to and p.dob_from > p.dob_to:
        raise InvalidSearchError("dob_order")
    if (p.dob_from or p.dob_to) and mode not in (SearchMode.PARTY, SearchMode.CASE_NUMBER):
        raise InvalidSearchError("dob_mode")
    if p.status and _status_label(p.status) is None:
        raise InvalidSearchError("status")


class MockDocketSearcher(DocketSearcher):
    def __init__(self, authenticator: UserAuthenticator, cases: CaseRegistry, portal: MockPortal) -> None:
        self._auth = authenticator
        self._cases = cases
        self._portal = portal
        self._search_ids = itertools.count(1)
        self._run_ids = itertools.count(1)
        self._record_ids = itertools.count(1)
        self._change_ids = itertools.count(1)
        self._searches: dict[int, SavedSearch] = {}
        self._runs: dict[int, list[SearchRun]] = {}  # search_id -> newest first
        self._records: dict[int, dict[str, CaseRecord]] = {}  # search_id -> case_number -> record
        self._changes: dict[int, list[ChangeRecord]] = {}  # run_id -> changes
        self.debug_browser_opened = False

    def open_debug_browser(self, session: Session) -> None:
        self._auth.current_user(session)
        self.debug_browser_opened = True

    def _search(self, session: Session, case_id: int, search_id: int) -> SavedSearch:
        self._cases.get_case(session, case_id)
        s = self._searches.get(search_id)
        if s is None or s.case_id != case_id:
            raise SearchNotFoundError(search_id)
        return s

    def _finish(self, search: SavedSearch, run: SearchRun, changes: list[ChangeRecord]) -> None:
        self._runs.setdefault(search.id, []).insert(0, run)
        self._changes[run.id] = changes
        if run.status is SearchRunStatus.COMPLETE:
            self._searches[search.id] = dataclasses.replace(search, last_run_at=run.finished_at)

    def save_search(
        self,
        session: Session,
        case_id: int,
        label: str,
        params: SearchParams,
        tracked_party: str = "",
        tracked_party_role: PartyRole = PartyRole.NONE,
    ) -> SavedSearch:
        self._cases.get_case(session, case_id)
        _validate_params(label, params)
        s = SavedSearch(
            next(self._search_ids), case_id, label, params, tracked_party, tracked_party_role, _now(), None
        )
        self._searches[s.id] = s
        return s

    def searches(self, session: Session, case_id: int) -> list[SavedSearch]:
        self._cases.get_case(session, case_id)
        return [s for s in self._searches.values() if s.case_id == case_id]

    def update_search(
        self,
        session: Session,
        case_id: int,
        search_id: int,
        label: str,
        params: SearchParams,
        tracked_party: str = "",
        tracked_party_role: PartyRole = PartyRole.NONE,
    ) -> SavedSearch:
        s = self._search(session, case_id, search_id)
        _validate_params(label, params)
        s = dataclasses.replace(s, label=label, params=params, tracked_party=tracked_party,
                                tracked_party_role=tracked_party_role)
        self._searches[search_id] = s
        return s

    def delete_search(self, session: Session, case_id: int, search_id: int) -> None:
        self._search(session, case_id, search_id)
        del self._searches[search_id]
        for run in self._runs.pop(search_id, []):
            self._changes.pop(run.id, None)
        self._records.pop(search_id, None)

    def _fetch(
        self,
        search: SavedSearch,
        phase: str,
        on_progress: ProgressCallback | None,
        stop: StopCheck | None,
        on_captcha: CaptchaCallback | None,
    ):
        """Yield ``(case_number, portal data)`` for every case the search hits."""
        if on_progress:
            on_progress(Progress(DOCKET_PHASE_SEARCH, 0, 0, search.label))
        if self._portal.captcha:
            if on_captcha is None:
                raise CaptchaUnsolvedError()
            on_captcha()
        numbers = self._portal.search(search.params)
        failures: list[str] = []
        for i, number in enumerate(numbers):
            if stop and stop():
                raise SearchAbortedError()
            if on_progress:
                on_progress(Progress(phase, i, len(numbers), number))
            try:
                data = self._portal.fetch(number)
            except PortalError:
                if not self._portal.incomplete:
                    raise
                failures.append(number)
                data = None
            yield number, data
        if stop and stop():
            raise SearchAbortedError()
        if self._portal.incomplete:
            scope, page, reason = self._portal.incomplete
            if failures:
                reason += ";case_fetch_failed=" + ",".join(failures)
            raise IncompleteCollectionError(scope, page, reason)

    def run(
        self,
        session: Session,
        case_id: int,
        search_id: int,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
        on_captcha: CaptchaCallback | None = None,
    ) -> SearchRun:
        search = self._search(session, case_id, search_id)
        started = _now()
        run_id = next(self._run_ids)
        if stop and stop():
            self._finish(search, SearchRun(run_id, search_id, started, _now(), SearchRunStatus.ABORTED, 0, 0), [])
            raise SearchAbortedError()
        stored = self._records.setdefault(search_id, {})
        baseline = not any(r.status is SearchRunStatus.COMPLETE for r in self._runs.get(search_id, []))
        changes: list[ChangeRecord] = []
        seen = 0
        try:
            for number, data in self._fetch(search, DOCKET_PHASE_CASE, on_progress, stop, on_captcha):
                if data is None:
                    continue
                now = _now()
                old = stored.get(number)
                filed = data["filed_date"]
                new = CaseRecord(
                    id=old.id if old else next(self._record_ids),
                    search_id=search_id,
                    case_number=number,
                    style=str(data["style"]),
                    case_type=str(data["case_type"]),
                    status=str(data["status"]),
                    filed_date=filed if isinstance(filed, date) else None,
                    location=str(data["location"]),
                    judge=str(data["judge"]),
                    events=tuple(_event(e) for e in data["events"]),  # type: ignore[union-attr]
                    first_seen_at=old.first_seen_at if old else now,
                    last_seen_at=now,
                )
                if not baseline:
                    changes.extend(self._diff(run_id, old, new))
                stored[number] = new
                seen += 1
        except SearchAbortedError:
            self._finish(search, SearchRun(run_id, search_id, started, _now(), SearchRunStatus.ABORTED, seen, len(changes)), changes)
            raise
        except CaptchaUnsolvedError:
            failed = SearchRun(run_id, search_id, started, _now(), SearchRunStatus.FAILED, seen, 0, "captcha unsolved")
            self._finish(search, failed, [])
            raise
        except IncompleteCollectionError as exc:
            failed = SearchRun(run_id, search_id, started, _now(), SearchRunStatus.FAILED, seen, len(changes), str(exc))
            self._finish(search, failed, changes)
            raise IncompleteCollectionError(exc.scope, exc.page, exc.reason, run=failed) from exc
        except PortalError as exc:
            failed = SearchRun(run_id, search_id, started, _now(), SearchRunStatus.FAILED, seen, 0, f"portal: {exc}")
            self._finish(search, failed, [])
            raise
        run = SearchRun(run_id, search_id, started, _now(), SearchRunStatus.COMPLETE, seen, len(changes))
        self._finish(search, run, changes)
        return run

    def _diff(self, run_id: int, old: CaseRecord | None, new: CaseRecord) -> list[ChangeRecord]:
        def change(kind: ChangeType, before: str, after: str) -> ChangeRecord:
            return ChangeRecord(next(self._change_ids), run_id, new.case_number, kind, before, after, _now())

        if old is None:
            return [change(ChangeType.NEW_CASE, "", new.style or new.case_number)]
        out: list[ChangeRecord] = []
        for kind, field in (
            (ChangeType.STYLE, "style"),
            (ChangeType.CASE_TYPE, "case_type"),
            (ChangeType.STATUS, "status"),
            (ChangeType.LOCATION, "location"),
            (ChangeType.JUDGE, "judge"),
        ):
            if getattr(old, field) != getattr(new, field):
                out.append(change(kind, getattr(old, field), getattr(new, field)))
        if old.filed_date != new.filed_date:
            before = old.filed_date.isoformat() if old.filed_date else ""
            after = new.filed_date.isoformat() if new.filed_date else ""
            out.append(change(ChangeType.FILED_DATE, before, after))
        if old.events != new.events:
            out.append(change(ChangeType.EVENTS, _events_json(old.events), _events_json(new.events)))
        return out

    def cases(self, session: Session, case_id: int, search_id: int) -> list[CaseRecord]:
        self._search(session, case_id, search_id)
        return [r for _, r in sorted(self._records.get(search_id, {}).items())]

    def runs(self, session: Session, case_id: int, search_id: int) -> list[SearchRun]:
        self._search(session, case_id, search_id)
        return list(self._runs.get(search_id, []))

    def changes(self, session: Session, case_id: int, run_id: int) -> list[ChangeRecord]:
        self._cases.get_case(session, case_id)
        for search_id, runs in self._runs.items():
            search = self._searches.get(search_id)
            if search is not None and search.case_id == case_id and any(r.id == run_id for r in runs):
                return list(self._changes.get(run_id, []))
        raise RunNotFoundError(run_id)

    def print_dockets(
        self,
        session: Session,
        case_id: int,
        search_id: int,
        dest_folder: str,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
        on_captcha: CaptchaCallback | None = None,
    ) -> DocketPrintResult:
        search = self._search(session, case_id, search_id)
        dest = Path(dest_folder)
        if not dest.is_dir():
            raise RootNotFoundError(dest_folder)
        saved = failed = present = 0
        documents = []
        discovery = []
        failures: list[DocketPrintFailure] = []
        found = 0
        issue = None
        try:
            for number, data in self._fetch(search, DOCKET_PHASE_DOWNLOAD, on_progress, stop, on_captcha):
                found += 1
                if data is None:
                    failed += 1
                    failures.append(DocketPrintFailure(number, "case_unavailable"))
                    continue
                events = [_event(e) for e in data["events"]]  # type: ignore[union-attr]
                lines = [
                    f"Register of Actions: {number}",
                    f"Style: {data['style']}",
                    f"Status: {data['status']}",
                    f"Judge: {data['judge']}",
                    "",
                ] + [f"{e.index}  {e.event_date or ''}  {e.description}  {e.filing_party}" for e in events]
                pdf = _simple_pdf(lines)
                clean = re.sub(r'[<>:"/\\|?*]', " ", number).strip()
                folder = dest / f"Case No. {clean}"
                dockets = folder / "Docket"
                case = (data.get("location", ""), data["style"])
                try:
                    if dockets.is_dir() and any(dockets.glob("*.pdf")):
                        present += 1
                    else:
                        dockets.mkdir(parents=True, exist_ok=True)
                        target = dockets / f"{_now().date().isoformat()} Case No. {clean} Docket.pdf"
                        _write_bytes(target, pdf)
                        saved += 1
                        _mock_index(dest, number, case, "Docket", "Register of Actions", target, pdf)
                except (OSError, StorageError) as exc:
                    failed += 1
                    failures.append(DocketPrintFailure(number, str(exc) or type(exc).__name__))
                documents.extend(_mock_filings(self._portal, number, folder, on_progress, stop, dest, case))
                if number in self._portal.discovery_failures:
                    discovery.append(FilingDiscoveryIssue(number, "navigation_timeout", "documents", 2))
        except IncompleteCollectionError as exc:
            issue = exc
        except SearchAbortedError as exc:
            documents.extend(getattr(exc, "documents", ()))
            exc.print_result = DocketPrintResult(search_id, str(dest.resolve()), saved, failed, _now(),
                                               _mock_filing_report(documents, discovery, False), present,
                                               tuple(failures), found)
            raise
        report = _mock_filing_report(documents, discovery, not issue)
        result = DocketPrintResult(search_id, str(dest.resolve()), saved, failed, _now(), report, present,
                                    tuple(failures), found)
        if issue:
            raise IncompleteCollectionError(issue.scope, issue.page, issue.reason, print_result=result) from issue
        if discovery:
            raise IncompleteCollectionError("documents", 2, "navigation_timeout", print_result=result)
        return result


def _mock_filing_report(documents, issues, complete):
    counts = Counter(d.status for d in documents)
    return FilingDownloadReport(len(documents), counts[FilingDownloadStatus.SAVED],
        counts[FilingDownloadStatus.PRESENT], counts[FilingDownloadStatus.UNAVAILABLE],
        counts[FilingDownloadStatus.FAILED], complete and not issues and not counts[FilingDownloadStatus.FAILED],
        tuple(documents), tuple(issues))


_MOCK_INDEX_FIELDS = (
    "CaseNumber", "County", "Caption", "Category", "EventDate", "EventIndex",
    "Description", "CreatedDateTime", "JudicialOfficer", "FilingParty",
    "DownloadedDateTime", "SourceUrl", "LocalPath", "SHA256",
)


def _mock_index(dest, number, case, category, description, path, data):
    """One ``Case File Index.csv`` row, header written once (see the contract)."""
    import csv
    index = dest / "Case File Index.csv"
    new = not index.exists() or index.stat().st_size == 0
    with index.open("a", newline="", encoding="utf-8-sig") as output:
        writer = csv.DictWriter(output, fieldnames=_MOCK_INDEX_FIELDS)
        if new:
            writer.writeheader()
        writer.writerow(dict.fromkeys(_MOCK_INDEX_FIELDS, "") | {
            "CaseNumber": number, "County": case[0], "Caption": case[1], "Category": category,
            "Description": description, "DownloadedDateTime": _now().isoformat(timespec="seconds"),
            "LocalPath": str(path), "SHA256": hashlib.sha256(data).hexdigest()})


def _mock_filings(portal, number, folder, progress, stop, dest, case):
    _mock_discovery(folder, number, "running")
    try:
        out = _mock_download_entries(portal, number, folder, progress, stop, dest, case)
    except (SearchAbortedError, CaptchaUnsolvedError) as exc:
        _mock_discovery(folder, number, "cancelled" if isinstance(exc, SearchAbortedError) else "incomplete",
                        [{"reason":"cancelled" if isinstance(exc, SearchAbortedError) else "captcha_unsolved"}])
        raise
    except Exception as exc:
        _mock_discovery(folder, number, "incomplete", [{"reason":str(exc)}])
        raise
    issues = [{"reason":"navigation_timeout", "scope":"documents", "page":2}] if number in portal.discovery_failures else []
    _mock_discovery(folder, number, "incomplete" if issues or any(d.status is FilingDownloadStatus.FAILED for d in out) else "complete", issues, len(out))
    return out


def _mock_discovery(folder, number, status, issues=(), observed=0):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ".prose-case-files.json"
    try:
        manifest = json.loads(path.read_text()) if path.exists() else {"schema":"prose.case-files/1", "case_number":number, "documents":{}}
    except (OSError, ValueError) as exc:
        raise StorageError("foreign_or_invalid_manifest") from exc
    if (not isinstance(manifest, dict) or manifest.get("schema") != "prose.case-files/1" or
            manifest.get("case_number") != number or not isinstance(manifest.get("documents"), dict)):
        raise StorageError("foreign_or_invalid_manifest")
    now = _now().isoformat()
    previous = manifest.get("discovery", {})
    manifest["discovery"] = dict(status=status, started_at=now if status == "running" else previous.get("started_at",now),
                                  finished_at=None if status == "running" else now, issues=list(issues), documents_observed=observed)
    temp = folder / f".prose-{uuid.uuid4().hex}.part"
    try:
        temp.write_text(json.dumps(manifest), encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _mock_download_entries(portal, number, folder, progress, stop, dest, case):
    """Disk outputs for the mock contract; no portal/browser or feature imports."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ".prose-case-files.json"
    manifest = json.loads(path.read_text()) if path.exists() else {"schema":"prose.case-files/1", "case_number":number, "documents":{}}
    if (not isinstance(manifest, dict) or manifest.get("schema") != "prose.case-files/1" or
            manifest.get("case_number") != number or not isinstance(manifest.get("documents"), dict)):
        raise StorageError("foreign_or_invalid_manifest")
    out, seen = [], set()
    for identity, original, data, content_type, unavailable in portal.documents.get(number, []):
        if identity in seen:
            continue
        seen.add(identity)
        if progress:
            progress(Progress(DOCKET_PHASE_DOCUMENT, len(out), 0, original))
        if stop and stop():
            exc = SearchAbortedError()
            exc.documents = tuple(out)
            raise exc
        entry = manifest["documents"].get(identity, {})
        target = folder.joinpath(*entry.get("saved_filename", "absent").split("/"))
        if (entry.get("status") == "saved" and target.is_file() and target.stat().st_size == entry.get("size")
                and hashlib.sha256(target.read_bytes()).hexdigest() == entry.get("sha256")):
            status, error = FilingDownloadStatus.PRESENT, ""
        elif unavailable:
            status, error = FilingDownloadStatus.UNAVAILABLE, unavailable
        else:
            portal.document_calls.append(identity)
            error = "expired_link" if identity in portal.document_failures else ""
            if "html" in content_type or b"<html" in data[:8192].lower() or not data:
                error = "document_response_html_or_empty"
            if error:
                status = FilingDownloadStatus.FAILED
            else:
                # Mock documents carry no event row, so the portal's own name is kept.
                name = re.sub(r'[^\w. -]', '_', original.replace('\\', '/').split('/')[-1]) or "Document"
                events = folder / "Case Events"
                events.mkdir(parents=True, exist_ok=True)
                target = events / name
                version = 1
                while target.exists():
                    version += 1
                    target = events / f"{Path(name).stem} v{version:02d}{Path(name).suffix}"
                staging = events / f".prose-{uuid.uuid4().hex}.part"
                try:
                    with staging.open("xb") as output:
                        output.write(data)
                        output.flush()
                        os.fsync(output.fileno())
                    if os.name == "nt":
                        os.rename(staging, target)
                    else:
                        os.link(staging, target)
                finally:
                    staging.unlink(missing_ok=True)
                entry = dict(status="saved", original_filename=original, saved_filename=f"Case Events/{target.name}",
                             size=len(data), sha256=hashlib.sha256(data).hexdigest())
                status = FilingDownloadStatus.SAVED
                _mock_index(dest, number, case, "Case Event", original, target, data)
        if status in (FilingDownloadStatus.FAILED, FilingDownloadStatus.UNAVAILABLE):
            entry = dict(status=status.value, original_filename=original, saved_filename="", size=0, sha256="", error=error)
        manifest["documents"][identity] = entry
        temp = folder / f".prose-{uuid.uuid4().hex}.part"
        try:
            temp.write_text(json.dumps(manifest), encoding="utf-8")
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
        out.append(FilingDocumentResult(number, identity, original, status,
                   str(folder / entry["saved_filename"]) if entry.get("saved_filename") else "",
                   entry.get("size",0), entry.get("sha256",""), error))
    return out


# --------------------------------------------------------------------------- #
# Mail import (mailbox stand-in)
# --------------------------------------------------------------------------- #

_CASE_NO_IN_TEXT = re.compile(r"\b(\d{2})[\s-]*([A-Za-z]{1,4})[\s-]*(\d{1,6})(?:-(\d{3}))?\b")


@dataclasses.dataclass(frozen=True)
class _Message:
    message_id: str
    thread_id: str
    subject: str
    from_addr: str
    to_addr: str
    sent_at: datetime | None
    body: str
    attachments: tuple[tuple[str, bytes], ...]


class MockMailbox:
    """What ``MockMailImporter`` connects to. ``connect`` accepts
    ``credentials_path`` verbatim or any path that exists on disk."""

    def __init__(self, user_email: str = "demo@example.com", credentials_path: str = "mock-credentials.json") -> None:
        self.user_email = user_email
        self.credentials_path = credentials_path
        self._messages: dict[str, _Message] = {}

    def add(
        self,
        message_id: str,
        *,
        subject: str,
        from_addr: str,
        to_addr: str,
        sent_at: datetime | None,
        body: str = "",
        attachments: dict[str, bytes] | None = None,
        thread_id: str | None = None,
    ) -> None:
        self._messages[message_id] = _Message(
            message_id,
            thread_id or f"t-{message_id}",
            subject,
            from_addr,
            to_addr,
            sent_at,
            body,
            tuple((attachments or {}).items()),
        )

    def messages(self) -> list[_Message]:
        return list(self._messages.values())

    def get(self, message_id: str) -> _Message | None:
        return self._messages.get(message_id)


def _complete_ids(ledger: list[ImportedMessage]) -> set[str]:
    """Messages whose imported files are all still on disk (partial ones show as new)."""
    return {m.message_id for m in ledger if all(Path(f).is_file() for f in m.files)}


class MockMailImporter(MailImporter):
    def __init__(self, authenticator: UserAuthenticator, cases: CaseRegistry, mailbox: MockMailbox) -> None:
        self._auth = authenticator
        self._cases = cases
        self._mailbox = mailbox
        self._account: MailAccount | None = None
        self._imported: dict[int, list[ImportedMessage]] = {}
        self._last_search: dict[int, LastMailSearch] = {}

    def _connected(self, session: Session) -> MailAccount:
        self._auth.current_user(session)
        if self._account is None:
            raise NotConnectedError()
        return self._account

    def connect(self, session: Session, credentials_path: str) -> MailAccount:
        self._auth.current_user(session)
        if credentials_path != self._mailbox.credentials_path and not Path(credentials_path).is_file():
            raise CredentialsNotFoundError(credentials_path)
        self._account = MailAccount(self._mailbox.user_email, _now())
        return self._account

    def disconnect(self, session: Session) -> None:
        self._auth.current_user(session)
        self._account = None

    def account(self, session: Session) -> MailAccount:
        return self._connected(session)

    def _direction(self, m: _Message) -> Direction:
        return Direction.OUTBOUND if m.from_addr.lower() == self._mailbox.user_email.lower() else Direction.INBOUND

    def _case_number_matches(self, query: str, text: str) -> bool:
        try:
            wanted = self._cases.canonical_case_number(query)
        except InvalidCaseNumberError:
            return query.lower() in text.lower()
        base, _, county = wanted.partition("-")
        for m in _CASE_NO_IN_TEXT.finditer(text):
            try:
                found = self._cases.canonical_case_number(m.group(0))
            except InvalidCaseNumberError:
                continue
            found_base, _, found_county = found.partition("-")
            if found_base == base and (not county or not found_county or county == found_county):
                return True
        return False

    def _matches(self, q: MailQuery, m: _Message) -> bool:
        haystack = f"{m.subject}\n{m.body}"
        if q.case_number and not self._case_number_matches(q.case_number, haystack):
            return False
        if q.keywords and not any(k.lower() in haystack.lower() for k in q.keywords if k):
            return False
        if q.correspondent and q.correspondent.lower() not in f"{m.from_addr} {m.to_addr}".lower():
            return False
        if q.after and (m.sent_at is None or m.sent_at.date() < q.after):
            return False
        if q.before and (m.sent_at is None or m.sent_at.date() > q.before):
            return False
        return True

    def search(self, session: Session, case_id: int, query: MailQuery) -> list[MailSummary]:
        self._connected(session)
        self._cases.get_case(session, case_id)
        done = _complete_ids(self._imported.get(case_id, []))
        rows = [m for m in self._mailbox.messages() if self._matches(query, m)]
        rows.sort(key=lambda m: (m.sent_at is None, -m.sent_at.timestamp() if m.sent_at else 0.0))
        cap = query.max_results or 100
        self._last_search[case_id] = LastMailSearch(query, _now())
        return [
            MailSummary(
                m.message_id,
                m.thread_id,
                m.subject,
                m.from_addr,
                m.to_addr,
                m.sent_at,
                self._direction(m),
                len(m.attachments),
                m.message_id in done,
            )
            for m in rows[:cap]
        ]

    def import_messages(
        self,
        session: Session,
        case_id: int,
        message_ids: Sequence[str],
        dest_folder: str,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
    ) -> ImportReport:
        self._connected(session)
        self._cases.get_case(session, case_id)
        dest = Path(dest_folder)
        if not dest.is_dir():
            raise RootNotFoundError(dest_folder)
        started = _now()
        ledger = self._imported.setdefault(case_id, [])
        done = _complete_ids(ledger)
        imported = skipped = 0
        failed: list[str] = []
        total = len(message_ids)
        for i, message_id in enumerate(message_ids):
            if stop and stop():
                raise ImportAbortedError()
            if on_progress:
                on_progress(Progress(MAIL_PHASE_FETCH, i, total, message_id))
            if message_id in done:
                skipped += 1
                continue
            m = self._mailbox.get(message_id)
            if m is None:
                failed.append(message_id)
                continue
            if on_progress:
                on_progress(Progress(MAIL_PHASE_WRITE, i, total, message_id))
            folder = (dest / re.sub(r"[^\w.-]", "_", message_id)).resolve()
            body_lines = [
                f"Message-Id: {m.message_id}",
                f"From: {m.from_addr}",
                f"To: {m.to_addr}",
                f"Date: {m.sent_at.isoformat() if m.sent_at else ''}",
                f"Subject: {m.subject}",
                "",
            ] + m.body.splitlines()
            try:
                files = [folder / "message.pdf"]
                _write_bytes(files[0], _simple_pdf(body_lines))
                for name, data in m.attachments:
                    path = folder / re.sub(r"[^\w.-]", "_", name)
                    _write_bytes(path, data)
                    files.append(path)
                original = dest.resolve() / MAIL_ORIGINALS_FOLDER / f"{folder.name}.eml"
                _write_bytes(original, "\r\n".join(body_lines).encode("utf-8"))
                files.append(original)
            except StorageError:
                failed.append(message_id)
                continue
            for earlier in (e for e in ledger if e.message_id == message_id):
                for stale in earlier.files:
                    if stale not in {str(f) for f in files}:
                        try:
                            Path(stale).unlink(missing_ok=True)
                        except OSError:
                            pass  # best-effort leftover cleanup
            ledger[:] = [e for e in ledger if e.message_id != message_id]
            ledger.append(
                ImportedMessage(
                    m.message_id,
                    m.thread_id,
                    m.subject,
                    m.from_addr,
                    m.to_addr,
                    m.sent_at,
                    self._direction(m),
                    _now(),
                    tuple(str(f) for f in files),
                )
            )
            done.add(message_id)
            imported += 1
        return ImportReport(case_id, str(dest.resolve()), started, _now(), imported, skipped, tuple(failed))

    def imported(self, session: Session, case_id: int) -> list[ImportedMessage]:
        self._auth.current_user(session)
        self._cases.get_case(session, case_id)
        return list(self._imported.get(case_id, []))

    def prune_missing(self, session: Session, case_id: int) -> int:
        self._auth.current_user(session)
        self._cases.get_case(session, case_id)
        ledger = self._imported.get(case_id, [])
        kept = [
            m for m in ledger
            if any(Path(f).exists() for f in m.files if Path(f).parent.name != MAIL_ORIGINALS_FOLDER)
        ]
        self._imported[case_id] = kept
        return len(ledger) - len(kept)

    def last_search(self, session: Session, case_id: int) -> LastMailSearch | None:
        self._auth.current_user(session)
        self._cases.get_case(session, case_id)
        return self._last_search.get(case_id)


# --------------------------------------------------------------------------- #
# Change notifications (SMTP stand-in)
# --------------------------------------------------------------------------- #

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class MockOutbox:
    """What ``MockNotifier`` delivers through. ``sent`` records every message
    as ``(recipients, subject, body)``. ``master_key_present`` is the machine
    having a master key to encrypt the SMTP password with; ``offline`` makes
    delivery fail."""

    def __init__(self) -> None:
        self.sent: list[tuple[tuple[str, ...], str, str]] = []
        self.master_key_present = True
        self.offline = False

    def deliver(self, recipients: Sequence[str], subject: str, body: str) -> None:
        if self.offline:
            raise OSError("smtp unreachable")
        self.sent.append((tuple(recipients), subject, body))


class MockNotifier(Notifier):
    """Settings in memory, one message per ``send``. The password is held
    only as "stored or not": it is never returned, never put in a message
    and never written anywhere."""

    def __init__(self, authenticator: UserAuthenticator, outbox: MockOutbox) -> None:
        self._auth = authenticator
        self._outbox = outbox
        self._settings = NotificationSettings()
        self._password: str | None = None

    def _view(self) -> NotificationSettings:
        return dataclasses.replace(self._settings, has_password=self._password is not None)

    def settings(self, session: Session) -> NotificationSettings:
        self._auth.current_user(session)
        return self._view()

    def configure(
        self, session: Session, settings: NotificationSettings, password: str | None = None
    ) -> NotificationSettings:
        self._auth.current_user(session)
        if not 1 <= settings.smtp_port <= 65535:
            raise InvalidRecipientError(str(settings.smtp_port))
        for recipient in settings.recipients:
            if not _EMAIL_RE.match(recipient):
                raise InvalidRecipientError(recipient)
        self._settings = dataclasses.replace(
            settings,
            smtp_host=settings.smtp_host.strip(),
            smtp_user=settings.smtp_user.strip(),
            recipients=tuple(r.strip() for r in settings.recipients),
            has_password=False,
        )
        if password is None:
            return self._view()
        if password == "":
            self._password = None
            return self._view()
        if not self._outbox.master_key_present:
            raise MasterKeyMissingError()
        self._password = password
        return self._view()

    def _ready(self) -> NotificationSettings:
        s = self._settings
        if not s.smtp_user or self._password is None or not s.recipients:
            raise NotConfiguredError()
        if not self._outbox.master_key_present:
            raise MasterKeyMissingError()
        return s

    def _deliver(self, subject: str, body: str, change_count: int) -> NotificationReceipt:
        s = self._ready()
        try:
            self._outbox.deliver(s.recipients, subject, body)
        except OSError as exc:
            raise DeliveryError(str(exc)) from exc
        return NotificationReceipt(_now(), s.recipients, change_count)

    def send(self, session: Session, changes: Sequence[ChangeRecord]) -> NotificationReceipt:
        self._auth.current_user(session)
        if not changes:
            raise NoChangesError()
        lines = [f"{c.case_number}: {c.change_type.value} {c.old_value!r} -> {c.new_value!r}" for c in changes]
        cases = sorted({c.case_number for c in changes})
        subject = f"Docket changes: {len(changes)} change(s) in {', '.join(cases)}"
        return self._deliver(subject, "\n".join(lines), len(changes))

    def send_test(self, session: Session) -> NotificationReceipt:
        self._auth.current_user(session)
        return self._deliver("Test notification", "Notifications are configured correctly.", 0)


# --------------------------------------------------------------------------- #
# Disk access (the only place src/ui touches files; see the module docstring)
# --------------------------------------------------------------------------- #

_PDF_STRING_RE = re.compile(rb"\(((?:\\.|[^\\)])*)\)\s*Tj")


def _read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        raise StorageError(str(exc)) from exc


def _write_bytes(path: Path, data: bytes) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    except OSError as exc:
        raise StorageError(str(exc)) from exc


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_pages(record: FileRecord) -> tuple[str, ...]:
    """Text of an inventoried file, one entry per page."""
    path = Path(record.original_path)
    if record.medium is Medium.TEXT_DOC:
        text = _read_bytes(path).decode("utf-8", "replace")
    elif record.medium in (Medium.PDF_TEXT, Medium.PDF_SCANNED):
        import fitz

        try:
            with fitz.open(path) as document:
                return tuple(page.get_text("text") for page in document)
        except Exception as exc:
            raise StorageError(str(exc)) from exc
    else:
        return ()
    return tuple(text.split("\f"))


def _pdf_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _pdf_text(data: bytes) -> str:
    """Recover the text strings of an uncompressed PDF content stream."""
    out = []
    for raw in _PDF_STRING_RE.findall(data):
        s = raw.decode("latin-1")
        out.append(s.replace("\\(", "(").replace("\\)", ")").replace("\\\\", "\\"))
    return "\n".join(out)


def _simple_pdf(lines: Sequence[str]) -> bytes:
    """A valid one-page PDF with one Helvetica line of text per entry."""
    content_lines = ["BT", "/F1 10 Tf", "12 TL", "40 800 Td"]
    for line in list(lines)[:60]:
        content_lines.append(f"({_pdf_escape(line[:110])}) Tj T*")
    content_lines.append("ET")
    content = "\n".join(content_lines).encode("latin-1", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


# --------------------------------------------------------------------------- #
# Scheduled docket checks (clock stand-in)
# --------------------------------------------------------------------------- #


class MockClock:
    """The scheduler's only source of time. Tests move it with ``advance``."""

    def __init__(self, start: datetime | None = None) -> None:
        self._now = start if start is not None else datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)

    def now(self) -> datetime:
        return self._now

    def advance(self, minutes: float) -> None:
        self._now = self._now + timedelta(minutes=minutes)


def _validate_schedule(settings: ScheduleSettings) -> None:
    if settings.min_interval_minutes < MIN_SCHEDULE_INTERVAL_MINUTES:
        raise InvalidScheduleError("min_interval_minutes")
    if settings.max_interval_minutes < settings.min_interval_minutes:
        raise InvalidScheduleError("max_interval_minutes")


class MockDocketScheduler(DocketScheduler):
    """Per-case schedule over the saved searches of the ``DocketSearcher`` it
    is built with. Every timestamp comes from ``clock``; the random wait is
    a whole number of minutes drawn uniformly from the configured range."""

    def __init__(
        self,
        authenticator: UserAuthenticator,
        cases: CaseRegistry,
        searcher: DocketSearcher,
        clock: MockClock,
        rng: random.Random | None = None,
    ) -> None:
        self._auth = authenticator
        self._cases = cases
        self._searcher = searcher
        self._clock = clock
        self._rng = rng if rng is not None else random.Random()
        self._ids = itertools.count(1)
        self._settings: dict[int, ScheduleSettings] = {}
        self._next: dict[int, datetime | None] = {}
        self._history: dict[int, list[ScheduledRun]] = {}  # case_id -> newest first

    def _arm(self, case_id: int) -> None:
        settings = self._settings.get(case_id, ScheduleSettings())
        if not settings.enabled:
            self._next[case_id] = None
            return
        wait = self._rng.randint(settings.min_interval_minutes, settings.max_interval_minutes)
        self._next[case_id] = self._clock.now() + timedelta(minutes=wait)

    def _last(self, case_id: int) -> ScheduledRun | None:
        history = self._history.get(case_id)
        return history[0] if history else None

    def state(self, session: Session, case_id: int) -> ScheduleState:
        self._cases.get_case(session, case_id)
        return ScheduleState(
            case_id,
            self._settings.get(case_id, ScheduleSettings()),
            self._next.get(case_id),
            self._last(case_id),
        )

    def configure(self, session: Session, case_id: int, settings: ScheduleSettings) -> ScheduleState:
        self._cases.get_case(session, case_id)
        _validate_schedule(settings)
        self._settings[case_id] = settings
        self._arm(case_id)
        return self.state(session, case_id)

    def run_due(
        self,
        session: Session,
        case_id: int,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
        on_captcha: CaptchaCallback | None = None,
    ) -> ScheduledRun | None:
        self._cases.get_case(session, case_id)
        due_at = self._next.get(case_id)
        if not self._settings.get(case_id, ScheduleSettings()).enabled or due_at is None or self._clock.now() < due_at:
            return None
        searches = self._searcher.searches(session, case_id)
        if not searches:
            self._arm(case_id)
            return None
        return self._batch(session, case_id, searches, on_progress, stop, on_captcha)

    def run_now(
        self,
        session: Session,
        case_id: int,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
        on_captcha: CaptchaCallback | None = None,
    ) -> ScheduledRun:
        self._cases.get_case(session, case_id)
        searches = self._searcher.searches(session, case_id)
        return self._batch(session, case_id, searches, on_progress, stop, on_captcha)

    def history(self, session: Session, case_id: int) -> list[ScheduledRun]:
        self._cases.get_case(session, case_id)
        return list(self._history.get(case_id, []))

    def _batch(
        self,
        session: Session,
        case_id: int,
        searches: Sequence[SavedSearch],
        on_progress: ProgressCallback | None,
        stop: StopCheck | None,
        on_captcha: CaptchaCallback | None,
    ) -> ScheduledRun:
        """Run every search in order; one failure never stops the rest."""
        started = self._clock.now()
        batch_id = next(self._ids)
        run_ids: list[int] = []
        attempted = failed = changes = 0

        def record(status: ScheduledRunStatus) -> ScheduledRun:
            run = ScheduledRun(
                batch_id, case_id, started, self._clock.now(), status, attempted, failed, changes, tuple(run_ids)
            )
            self._history.setdefault(case_id, []).insert(0, run)
            self._arm(case_id)
            return run

        try:
            for i, search in enumerate(searches):
                if stop and stop():
                    raise ScheduleAbortedError()
                if on_progress:
                    on_progress(Progress(SCHEDULE_PHASE_SEARCH, i, len(searches), search.label))
                attempted += 1
                try:
                    result = self._searcher.run(session, case_id, search.id, on_progress, stop, on_captcha)
                except SearchAbortedError as exc:
                    raise ScheduleAbortedError() from exc
                except DocketError:
                    failed += 1
                    continue
                run_ids.append(result.id)
                changes += result.changes_found
        except ScheduleAbortedError:
            record(ScheduledRunStatus.ABORTED)
            raise
        return record(ScheduledRunStatus.PARTIAL if failed else ScheduledRunStatus.COMPLETE)


# --------------------------------------------------------------------------- #
# Court forms (nccourts.gov stand-in)
# --------------------------------------------------------------------------- #


@dataclasses.dataclass(frozen=True)
class _FormItem:
    listing: FormsListing
    title: str
    pdf: bytes
    county: str
    broken: bool


class MockFormsSite:
    """What ``MockFormsDownloader`` walks. ``publish`` adds one listing item;
    a ``broken`` item has a detail page without a PDF. Set ``online`` to
    ``False`` to make every listing fetch fail."""

    def __init__(self) -> None:
        self._items: list[_FormItem] = []
        self.online = True

    def publish(
        self,
        listing: FormsListing,
        title: str,
        *,
        pdf: bytes = b"%PDF-1.4\n%%EOF\n",
        county: str = "",
        broken: bool = False,
    ) -> None:
        self._items.append(_FormItem(listing, title, pdf, county, broken))

    def items(self, listing: FormsListing, county: str = "") -> list[_FormItem]:
        if not self.online:
            raise FormsSiteError(listing.value)
        return [i for i in self._items if i.listing is listing and (not county or i.county == county)]


def _form_filename(title: str) -> str:
    stem = re.sub(r'[\\/:*?"<>|]+', "_", title).strip().rstrip(".") or "form"
    return stem + ".pdf"


class MockFormsDownloader(FormsDownloader):
    def __init__(self, authenticator: UserAuthenticator, cases: CaseRegistry, site: MockFormsSite) -> None:
        self._auth = authenticator
        self._cases = cases
        self._site = site

    def download(
        self,
        session: Session,
        case_id: int,
        listing: FormsListing,
        dest_folder: str,
        county: str = "",
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
    ) -> FormsDownloadReport:
        self._cases.get_case(session, case_id)
        if county and county not in NC_COUNTIES:
            raise UnknownCountyError(county)
        dest = Path(dest_folder)
        if not dest.is_dir():
            raise RootNotFoundError(dest_folder)
        started = _now()
        if on_progress:
            on_progress(Progress(FORMS_PHASE_LISTING, 0, 0, listing.value))
        wanted = county if listing is FormsListing.LOCAL_RULES else ""
        items = self._site.items(listing, wanted)
        downloaded = skipped = 0
        failed: list[str] = []
        for i, item in enumerate(items):
            if stop and stop():
                raise FormsAbortedError()
            if on_progress:
                on_progress(Progress(FORMS_PHASE_DOCUMENT, i, len(items), item.title))
            if item.broken:
                failed.append(item.title)
                continue
            target = dest / _form_filename(item.title)
            if target.exists():
                skipped += 1
                continue
            try:
                _write_bytes(target, item.pdf)
            except (OSError, StorageError):
                failed.append(item.title)
                continue
            downloaded += 1
        return FormsDownloadReport(
            case_id, listing, wanted, dest_folder, started, _now(), len(items), downloaded, skipped, tuple(failed)
        )


# --------------------------------------------------------------------------- #
# Setup checks (machine stand-in)
# --------------------------------------------------------------------------- #


_PROBED_BY_ENV = (CheckId.CHROME, CheckId.TESSERACT, CheckId.GHOSTSCRIPT, CheckId.DATABASE)


class MockEnv:
    """The machine ``MockSetupChecker`` probes: which tools are installed and
    where, whether a browser answers, and the debug log. A fresh env has the
    database and nothing else, and no log yet."""

    def __init__(self, log_path: str = "debug.log", database_path: str = "app.db") -> None:
        self.log_path = log_path
        self.browser_up = False
        self._found: dict[CheckId, tuple[CheckStatus, str, str]] = {
            check: (CheckStatus.MISSING, "", "") for check in _PROBED_BY_ENV
        }
        self._found[CheckId.DATABASE] = (CheckStatus.OK, database_path, "")
        self._log: list[str] | None = None
        self._log_error = ""

    def install(self, check_id: CheckId, location: str) -> None:
        self._found[check_id] = (CheckStatus.OK, location, "")

    def remove(self, check_id: CheckId) -> None:
        self._found[check_id] = (CheckStatus.MISSING, "", "")

    def fail(self, check_id: CheckId, error: str) -> None:
        _, location, _ = self._found.get(check_id, (CheckStatus.MISSING, "", ""))
        self._found[check_id] = (CheckStatus.ERROR, location, error)

    def append_log(self, line: str) -> None:
        if self._log is None:
            self._log = []
        self._log.append(line)

    def break_log(self, error: str) -> None:
        self._log_error = error

    # -- what the checker sees ----------------------------------------------- #

    def probe(self, check_id: CheckId) -> tuple[CheckStatus, str, str]:
        return self._found[check_id]

    def read_log(self) -> list[str]:
        """The log lines, or ``OSError`` with the configured text."""
        if self._log_error:
            raise OSError(self._log_error)
        return list(self._log or [])


class MockSetupChecker(SetupChecker):
    """Reads tools, browser, database and log from a ``MockEnv``; the
    documents-folder check really probes the path it is given, because that
    check *is* a file-system probe."""

    def __init__(self, env: MockEnv, app_version: str = "0.0.0-mock", frozen_build: bool = False) -> None:
        self._env = env
        self._app_version = app_version
        self._frozen = frozen_build

    def run_checks(
        self,
        documents_folder: str = "",
        debug_browser_url: str = DEFAULT_DEBUG_BROWSER_URL,
    ) -> SetupReport:
        results = []
        for check in CheckId:
            required = check not in OPTIONAL_CHECKS
            if check is CheckId.DEBUG_BROWSER:
                status = CheckStatus.OK if self._env.browser_up else CheckStatus.UNREACHABLE
                results.append(CheckResult(check, status, required, debug_browser_url))
            elif check is CheckId.DOCUMENTS_FOLDER:
                results.append(_probe_folder(documents_folder, required))
            else:
                status, location, error = self._env.probe(check)
                results.append(CheckResult(check, status, required, location, error))
        return SetupReport(_now(), tuple(results))

    def diagnostics(self, max_lines: int = DEFAULT_LOG_TAIL_LINES) -> Diagnostics:
        try:
            lines = self._env.read_log()
            error = ""
        except OSError as exc:
            lines, error = [], str(exc)
        tail = tuple(lines[-max_lines:]) if max_lines > 0 else ()
        return Diagnostics(_now(), self._app_version, self._frozen, self._env.log_path, tail, error)


def _probe_folder(documents_folder: str, required: bool) -> CheckResult:
    """Create the folder if missing, write and remove a probe file."""
    if not documents_folder.strip():
        return CheckResult(CheckId.DOCUMENTS_FOLDER, CheckStatus.NOT_CONFIGURED, required)
    folder = Path(documents_folder)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / f".write-probe-{secrets.token_hex(4)}"
        probe.write_bytes(b"")
        probe.unlink()
    except OSError as exc:
        return CheckResult(CheckId.DOCUMENTS_FOLDER, CheckStatus.ERROR, required, str(folder), str(exc))
    return CheckResult(CheckId.DOCUMENTS_FOLDER, CheckStatus.OK, required, str(folder))


class MockCaseLedger(CaseLedger):
    """Remembers which inventory rows each case's ledger holds; writes no file."""

    def __init__(self, auth: UserAuthenticator, cases: CaseRegistry, review: ProposalReview) -> None:
        self._auth = auth
        self._cases = cases
        self._review = review
        self._books: dict[int, set[str]] = {}

    def sync(self, session: Session, case_id: int) -> LedgerReport:
        path, pending = self._open(session, case_id)
        created = case_id not in self._books
        self._books.setdefault(case_id, set()).update(pending)
        return LedgerReport(path, created, len(pending), 0, ())

    def status(self, session: Session, case_id: int) -> LedgerStatus:
        path, pending = self._open(session, case_id)
        return LedgerStatus(path, case_id in self._books, len(pending))

    def _open(self, session: Session, case_id: int) -> tuple[str, set[str]]:
        self._cases.get_case(session, case_id)
        settings = self._cases.settings(session, case_id)
        working = settings.working_ledger_path.strip()
        if not working:
            raise LedgerNotConfiguredError("working_ledger_path")
        path = Path(working)
        if path.suffix.lower() != ".xlsx":
            path = path / LEDGER_FILENAME
        if case_id not in self._books:
            original = settings.original_ledger_path.strip()
            if not original:
                raise LedgerNotConfiguredError("original_ledger_path")
            if not Path(original).is_file():
                raise LedgerTemplateError(original)
        docs = {d.doc_id for d in self._review.inventory(session, case_id)}
        return str(path), docs - self._books.get(case_id, set())


class MockInventoryEditor(ProductionInventoryEditor):
    """The production rules over ``MockProposalReview``'s in-memory rows."""

    def __init__(
        self, cases: CaseRegistry, review: "MockProposalReview", registry: DocTypeRegistry, vocabulary: Vocabulary
    ) -> None:
        self._cases = cases
        self._review = review
        self._registry = registry
        self._vocabulary = vocabulary

    def _write(self, case_id, changes, reviewer: str, reason: str) -> None:
        self._review._apply_changes(case_id, changes, reviewer, reason)
