"""Contract: controlled vocabularies shared by the cataloging features.

Only the *structural* dimensions live here as enums: values fixed by the
governing specs (``CATALOGING_REVISION_SPEC`` sections 2.7 and 4,
``SCANNER_OPERATING_RULES`` sections 3, 9, 10, 11). Dimensions a human extends
by editing the ``Vocabulary`` sheet at runtime (``doc_type``,
``document_family``, ``custodian``, ``issue_tag``, ``anchor_class``) stay plain
``str`` in the dataclasses and are validated by implementations against the
loaded vocabulary. Free text into a category field is a bug: an unknown value
raises ``VocabularyError``; it is never coerced.

Every enum mixes in ``str`` so a value compares equal to, and serialises as,
the exact vocabulary spelling.
"""

from __future__ import annotations

from enum import Enum

from contracts.errors import AppError

#: The one ``doc_type`` value every implementation must accept without a
#: registry entry. A wrong guess is worse than a deferred decision.
UNKNOWN_PENDING_REVIEW = "unknown_pending_review"


class VocabularyError(AppError):
    """A category field was given a value the controlled vocabulary does not allow."""


class Medium(str, Enum):
    """How a file is routed in Phase 2. Medium is never content."""

    PDF_TEXT = "pdf_text"
    PDF_SCANNED = "pdf_scanned"
    TEXT_DOC = "text_doc"
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"
    NATIVE_EXPORT = "native_export"
    #: Contract addition: the medium could not be detected from extension or
    #: magic bytes. Such files are always ``Phase2Status.DEFERRED``.
    UNKNOWN = "unknown"


class SourceContext(str, Enum):
    """Where a file came from. Supplied per batch at intake time."""

    LOCAL_DISK = "local_disk"
    GOOGLE_DRIVE = "google_drive"
    GMAIL_RECEIVED = "gmail_received"
    GMAIL_SENT = "gmail_sent"
    ECOURTS_PORTAL = "ecourts_portal"
    PHONE_EXPORT = "phone_export"
    SCANNER = "scanner"
    MANUAL_IMPORT = "manual_import"
    UNKNOWN = "unknown"


class OcrQualityStatus(str, Enum):
    """Result of the OCR quality gate (SCANNER section 9)."""

    OK = "OK"
    LOW_TEXT = "LOW_TEXT"
    EMPTY_TEXT = "EMPTY_TEXT"
    OCR_ERROR = "OCR_ERROR"
    #: Also the value an implementation records when it cannot read text at all.
    NEEDS_REVIEW = "NEEDS_REVIEW"


class Phase2Status(str, Enum):
    """Which queue a file sits in after routing."""

    QUEUED = "queued"
    DEFERRED = "deferred"
    OCR_PROBLEM = "ocr_problem"


class MatchStatus(str, Enum):
    """Outcome of applying the rule library to one file (SCANNER section 10)."""

    MATCHED = "MATCHED"
    UNKNOWN = "UNKNOWN"
    CONFLICT = "CONFLICT"
    INCOMPLETE = "INCOMPLETE"
    OCR_PROBLEM = "OCR_PROBLEM"


class RuleStatus(str, Enum):
    """Rule lifecycle (SCANNER section 11). Only ``ACTIVE`` rules classify."""

    DRAFT = "draft"
    ACTIVE = "active"
    RETIRED = "retired"


class ReviewStatus(str, Enum):
    """Human review state of a proposal."""

    PENDING = "PENDING"
    PROMOTED = "PROMOTED"
    REJECTED = "REJECTED"


class PrivilegeClass(str, Enum):
    NONE = "none"
    ATTORNEY_CLIENT = "attorney_client"
    WORK_PRODUCT = "work_product"
    MEDICAL = "medical"
    FINANCIAL_PII = "financial_pii"
    MINOR_PII = "minor_pii"
    OTHER = "other"


class EventDateBasis(str, Enum):
    STATEMENT_PERIOD_END = "statement_period_end"
    DRAFTED = "drafted"
    EXECUTED = "executed"
    SIGNED = "signed"
    FILED = "filed"
    SERVED = "served"
    SENT = "sent"
    RECEIVED = "received"
    DEPICTED = "depicted"
    CAPTURED = "captured"
    SCANNED = "scanned"
    PDF_CREATED = "pdf_created"
    ENTERED = "entered"
    SCHEDULED_FOR = "scheduled_for"
    PROCEEDING_DATE = "proceeding_date"
    UNKNOWN = "unknown"


class Party(str, Enum):
    PLAINTIFF = "plaintiff"
    DEFENDANT = "defendant"
    JOINT = "joint"
    THIRD_PARTY = "third_party"
    COURT = "court"
    UNKNOWN = "unknown"


class MatchMode(str, Enum):
    """How a rule term is matched. Word boundary is the default; substring is opt-in."""

    LITERAL_WORD_BOUNDARY = "literal_word_boundary"
    LITERAL_SUBSTRING = "literal_substring"
    REGEX = "regex"


class Direction(str, Enum):
    """Correspondence direction relative to the user."""

    INBOUND = "inbound"
    OUTBOUND = "outbound"


class LogAction(str, Enum):
    """Actions recorded in the append-only ``Decision_Log``."""

    CLASSIFY = "classify"
    RECLASSIFY = "reclassify"
    PROMOTE = "promote"
    DEMOTE = "demote"
    SPLIT = "split"
    MERGE = "merge"
    RELEVANCE_CHANGE = "relevance_change"
    PRIVILEGE_CHANGE = "privilege_change"
    RULE_AUTHORED = "rule_authored"
    RULE_AUTHORED_CLICK = "rule_authored_click"
    RULE_MODIFIED = "rule_modified"
    RULE_RETIRED = "rule_retired"
    DOCTYPE_AUTHORED = "doctype_authored"
    DOCTYPE_MODIFIED = "doctype_modified"
