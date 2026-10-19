"""Configuration for the cataloging classifier: lists and paths that must not live in logic.

Nothing here is a classification rule. These are the structural lists the runtime
contract names (SCANNER_OPERATING_RULES.md) plus default locations.
"""
from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

DOC_TYPES_DIR = REPO_ROOT / "app" / "doc_types"
CASES_DIR = REPO_ROOT / "cases"

# Interim Vocabulary source until the master-ledger Vocabulary sheet exists (issue #8).
# Seeded into the per-case workbook's Vocabulary sheet on first run, then read from there.
DEFAULT_VOCABULARY_CSV = REPO_ROOT / "docs" / "spec_gate" / "03_vocabulary_draft.csv"

# SCANNER_OPERATING_RULES section 8: a CONFLICT on these pauses immediately
# instead of waiting for end-of-run review. Anything with privilege_class != "none"
# or the evidence-readiness flags in that section is also high risk.
HIGH_RISK_DOC_TYPES = frozenset({
    "order_filed", "order_draft",
    "notice_of_hearing",
    "subpoena",
    "discovery_request", "discovery_response",
    "tax_return",
    "bar_correspondence", "agency_correspondence", "law_enforcement_correspondence",
})
NO_PRIVILEGE = "none"

# Proposals and per-case staging workbook (CLAUDE.md: interim until master-ledger migration).
PROPOSALS_WORKBOOK_NAME = "doc_proposals.xlsx"
RULES_SUBDIR = "rules"

# Term-matching modes (RULES_DESIGN section 5.6) and the default.
MATCH_MODES = ("literal_word_boundary", "literal_substring", "regex")
DEFAULT_MATCH_MODE = "literal_word_boundary"
MAX_REQUIRED_TERMS = 6
MIN_REQUIRED_TERMS = 1

# Medium values assigned here (REVISION_SPEC section 3 Phase 2); only PDFs are classified.
PDF_EXTENSIONS = (".pdf",)
