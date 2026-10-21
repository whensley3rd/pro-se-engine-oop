"""Human-selected PDF text to editable, versioned rule drafts."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from typing import Callable
from uuid import uuid4

import fitz

from contracts import (
    MAX_REQUIRED_TERMS,
    MIN_REQUIRED_TERMS,
    CaseRegistry,
    Classifier,
    DocType,
    DocTypeRegistry,
    DryRunReport,
    FileIntake,
    InvalidRuleError,
    MatchMode,
    Medium,
    PauseReason,
    Rule,
    RuleDefinition,
    RuleLibrary,
    RuleStatus,
    RuleTerm,
    RunStateError,
    RunStatus,
    Session,
    StorageError,
    UnknownRunError,
    UserAuthenticator,
    Vocabulary,
)
from contracts.rule_authoring import (
    ClickRuleDraft,
    ClickTarget,
    ExtractorSelfTest,
    PdfRulePage,
    RuleAuthoring,
    RuleAuthoringError,
)
from src.features.catalog_engine import (
    allowed_check,
    compile_extractor,
    default_extractors_of,
    normalize_pages,
    validate_rule,
)


@dataclass
class _Draft:
    value: ClickRuleDraft
    owner: str
    case_id: int
    run_id: str
    expected: dict[str, str] = field(default_factory=dict)
    dry_version: int | None = None


def _literal(text: str) -> str:
    # Hex braces cannot be interpreted as case-template variables.
    return re.escape(text).replace(r"\{", r"\x7b").replace(r"\}", r"\x7d")


def _selected_term(text: str, anchor_class: str = "") -> RuleTerm:
    if re.search(r"\{\w+\}", text):
        return RuleTerm(_literal(text), anchor_class, MatchMode.REGEX)
    return RuleTerm(text, anchor_class)


class ProductionRuleAuthoring(RuleAuthoring):
    """Transient editor state; the injected library owns persisted versions.

    ``on_authored(session, case_id, file_id, rule, actor)`` may supply the shared
    decision-log callback. The production and mock libraries supply it privately
    when no callback is passed.
    """

    def __init__(
        self,
        authenticator: UserAuthenticator,
        cases: CaseRegistry,
        intake: FileIntake,
        registry: DocTypeRegistry,
        vocabulary: Vocabulary,
        rules: RuleLibrary,
        classifier: Classifier,
        on_authored: Callable[[Session, int, str, Rule, str], None] | None = None,
    ) -> None:
        self._auth = authenticator
        self._cases = cases
        self._intake = intake
        self._registry = registry
        self._vocabulary = vocabulary
        self._rules = rules
        self._classifier = classifier
        self._on_authored = on_authored
        self._drafts: dict[str, _Draft] = {}

    def doc_types(self, session: Session) -> list[DocType]:
        self._auth.current_user(session)
        return self._registry.doc_types(session)

    def begin(
        self, session: Session, case_id: int, run_id: str, rule_id: str, doc_type: str
    ) -> ClickRuleDraft:
        self._auth.current_user(session)
        self._cases.get_case(session, case_id)
        if not isinstance(rule_id, str) or not rule_id.strip():
            raise RuleAuthoringError("rule_id")
        declared = self._registry.get(session, doc_type)
        file_id = self._paused_file(session, case_id, run_id)
        value = ClickRuleDraft(
            uuid4().hex, file_id, declared, RuleDefinition(rule_id, doc_type, ())
        )
        draft = _Draft(value, session.token, case_id, run_id)
        with self._pdf(session, draft):
            pass
        self._drafts[value.draft_id] = draft
        return value

    def page(self, session: Session, draft_id: str, page: int) -> PdfRulePage:
        draft = self._draft(session, draft_id)
        with self._pdf(session, draft) as document:
            pdf_page = self._page(document, page)
            try:
                pixmap = pdf_page.get_pixmap(matrix=fitz.Matrix(1, 1), alpha=False)
                return PdfRulePage(page, len(document), pixmap.width, pixmap.height, pixmap.tobytes("png"))
            except Exception as exc:
                raise StorageError(str(exc)) from exc

    def select(
        self, session: Session, draft_id: str, page: int,
        box: tuple[float, float, float, float], target: ClickTarget, name: str = "",
    ) -> ClickRuleDraft:
        draft = self._draft(session, draft_id)
        if not isinstance(target, ClickTarget):
            raise RuleAuthoringError("target")
        definition = draft.value.definition
        expected = dict(draft.expected)
        with self._pdf(session, draft) as document:
            pdf_page = self._page(document, page)
            text, start, end, normalized = self._selection(pdf_page, box)
            if target is ClickTarget.REQUIRED:
                if not self._vocabulary.is_allowed(session, draft.case_id, "anchor_class", name):
                    raise RuleAuthoringError("anchor_class")
                term = _selected_term(text, name)
                definition = replace(definition, required=definition.required + (term,))
            elif target is ClickTarget.FORBIDDEN:
                term = _selected_term(text)
                definition = replace(definition, forbidden=definition.forbidden + (term,))
            else:
                fields = {spec.name: spec for spec in draft.value.doc_type.fields}
                if name not in fields:
                    raise RuleAuthoringError("field")
                window = self._cases.settings(session, draft.case_id).first_pages_ocr_window
                if page > window:
                    raise RuleAuthoringError("extractor_outside_window")
                pattern = self._contextual(normalized, start, end, text)
                extractors = dict(definition.extractors)
                extractors[name] = pattern
                definition = replace(
                    definition,
                    extractors=tuple(extractors.items()),
                    fields=tuple((key, value) for key, value in definition.fields if key != name),
                )
                expected[name] = text
        tests = self._self_tests(session, draft, definition, expected)
        if any(not test.passed for test in tests):
            raise RuleAuthoringError("extractor_self_test")
        return self._update(draft, definition, expected, tests)

    def edit(self, session: Session, draft_id: str, definition: RuleDefinition) -> ClickRuleDraft:
        draft = self._draft(session, draft_id)
        if (
            not isinstance(definition, RuleDefinition)
            or definition.rule_id != draft.value.definition.rule_id
            or definition.doc_type != draft.value.doc_type.name
        ):
            raise RuleAuthoringError("draft_identity")
        tests = self._self_tests(session, draft, definition, draft.expected)
        return self._update(draft, definition, dict(draft.expected), tests)

    def confirm(self, session: Session, draft_id: str, actor: str) -> Rule:
        draft = self._draft(session, draft_id)
        self._validate(session, draft)
        callback = self._on_authored or getattr(self._rules, "_record_click_authored", None)
        if callback is None:
            raise RuleAuthoringError("audit_unavailable")
        self._invalidate(draft)
        rule = self._rules.author(session, draft.case_id, draft.value.definition, actor)
        register = getattr(self._rules, "_register_click_version", None)
        if register is not None:
            register(draft.case_id, rule.rule_id, rule.version)
        callback(session, draft.case_id, draft.value.file_id, rule, actor)
        draft.value = replace(draft.value, confirmed_version=rule.version)
        return rule

    def dry_run(self, session: Session, draft_id: str) -> DryRunReport:
        draft = self._draft(session, draft_id)
        self._invalidate(draft)
        current = self._confirmed(session, draft)
        self._validate(session, draft)
        report = self._rules.dry_run(session, draft.case_id, current.rule_id)
        if report.rule_id != current.rule_id or report.version != current.version:
            raise RuleAuthoringError("stale_dry_run")
        self._confirmed(session, draft)
        fixed = dict(current.definition.fields)
        needed = {name for name, _ in current.definition.extractors if name not in fixed}
        needed.update(spec.name for spec in draft.value.doc_type.fields if spec.required and spec.name not in fixed)
        if (
            report.new_conflicts
            or any(match.false_positive_risk for match in report.matches)
            or any(not dict(match.extractor_success).get(name, False) for match in report.matches for name in needed)
            or not any(match.file_id == draft.value.file_id for match in report.matches)
        ):
            raise RuleAuthoringError("dry_run_failed")
        draft.dry_version = current.version
        return report

    def activate(self, session: Session, draft_id: str, actor: str) -> Rule:
        draft = self._draft(session, draft_id)
        current = self._confirmed(session, draft)
        if draft.dry_version != current.version:
            raise RuleAuthoringError("dry_run_required")
        # Re-read the files, registry and vocabulary rather than trusting old data.
        self.dry_run(session, draft_id)
        ready = getattr(self._rules, "_set_click_ready", None)
        if ready is not None:
            ready(draft.case_id, current.rule_id, current.version, True)
        try:
            return self._rules.activate(session, draft.case_id, current.rule_id, actor)
        finally:
            self._invalidate(draft)

    def _paused_file(self, session: Session, case_id: int, run_id: str) -> str:
        run = next((r for r in self._classifier.runs(session, case_id) if r.run_id == run_id), None)
        if run is None or run.status is not RunStatus.PAUSED:
            raise RuleAuthoringError("paused_run")
        try:
            pause = self._classifier.pause(session, run_id)
        except (RunStateError, UnknownRunError) as exc:
            raise RuleAuthoringError("paused_run") from exc
        if (
            pause.reason not in (PauseReason.NO_RULE_MATCHED, PauseReason.INCOMPLETE)
            or pause.file_id != run.paused_at_file_id
            or pause.medium not in (Medium.PDF_TEXT, Medium.PDF_SCANNED)
        ):
            raise RuleAuthoringError("pause_target")
        record = self._intake.get_file(session, case_id, pause.file_id)
        if record.medium not in (Medium.PDF_TEXT, Medium.PDF_SCANNED):
            raise RuleAuthoringError("pdf_required")
        return pause.file_id

    def _draft(self, session: Session, draft_id: str) -> _Draft:
        self._auth.current_user(session)
        draft = self._drafts.get(draft_id)
        if draft is None or draft.owner != session.token:
            raise RuleAuthoringError("draft_owner")
        self._cases.get_case(session, draft.case_id)
        if self._paused_file(session, draft.case_id, draft.run_id) != draft.value.file_id:
            raise RuleAuthoringError("stale_pause")
        if self._registry.get(session, draft.value.doc_type.name) != draft.value.doc_type:
            raise RuleAuthoringError("stale_doc_type")
        return draft

    def _pdf(self, session: Session, draft: _Draft):
        record = self._intake.get_file(session, draft.case_id, draft.value.file_id)
        try:
            document = fitz.open(record.original_path)
        except Exception as exc:
            raise StorageError(str(exc)) from exc
        if not document.is_pdf or document.needs_pass or not len(document):
            document.close()
            raise RuleAuthoringError("readable_pdf_required")
        return document

    @staticmethod
    def _page(document, page: int):
        if type(page) is not int or not 1 <= page <= len(document):
            raise RuleAuthoringError("page")
        return document[page - 1]

    @staticmethod
    def _selection(pdf_page, box) -> tuple[str, int, int, str]:
        try:
            if len(box) != 4 or any(not math.isfinite(value) for value in box):
                raise ValueError
            x0, y0, x1, y1 = box
        except (TypeError, ValueError):
            raise RuleAuthoringError("box") from None
        width, height = pdf_page.rect.width, pdf_page.rect.height
        if not (0 <= x0 <= width and 0 <= x1 <= width and 0 <= y0 <= height and 0 <= y1 <= height):
            raise RuleAuthoringError("box_bounds")
        rect = fitz.Rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        rect = rect * pdf_page.derotation_matrix
        location = fitz.Point(x0, y0) * pdf_page.derotation_matrix
        try:
            words = sorted(pdf_page.get_text("words"), key=lambda word: word[5:8])
            raw = pdf_page.get_text("text")
        except Exception as exc:
            raise StorageError(str(exc)) from exc
        point = x0 == x1 and y0 == y1
        indices = [
            i for i, word in enumerate(words)
            if (location in fitz.Rect(word[:4]) if point else rect.intersects(fitz.Rect(word[:4])))
        ]
        if not indices or (point and len(indices) != 1) or indices != list(range(indices[0], indices[-1] + 1)):
            raise RuleAuthoringError("text_selection")
        normalized = normalize_pages((raw,))[0].text
        # Locate the selected occurrence by reading-order word offset, not a
        # search for the first equal value (which may occur repeatedly).
        cursor = raw_start = raw_end = 0
        for index, word in enumerate(words[:indices[-1] + 1]):
            found = raw.find(word[4], cursor)
            if found < 0:
                raise RuleAuthoringError("text_order")
            if index == indices[0]:
                raw_start = found
            cursor = raw_end = found + len(word[4])
        selected = normalize_pages((raw[raw_start:raw_end],))[0].text
        marker = "\uffff"
        prefix = normalize_pages((raw[:raw_start] + marker,))[0].text
        start = len(prefix) - 1
        end = start + len(selected)
        if not selected or normalized[start:end] != selected:
            raise RuleAuthoringError("text_order")
        return selected, start, end, normalized

    @staticmethod
    def _contextual(text: str, start: int, end: int, selected: str) -> str:
        left = text[:start].strip().split()[-6:]
        right = text[end:].strip().split()[:4]
        if not left and not right:
            raise RuleAuthoringError("field_context")
        count = len(selected.split())
        capture = r"(\S+" + (rf"(?:\s+\S+){{{count - 1}}}" if count > 1 else "") + ")"
        before = r"(?<!\S)" + _literal(" ".join(left)) + r"\s+" if left else r"(?<!\S)"
        after = r"(?=\s+" + _literal(" ".join(right)) + r"(?!\S))" if right else r"(?!\S)"
        return before + capture + after

    def _self_tests(self, session, draft, definition, expected) -> tuple[ExtractorSelfTest, ...]:
        if not expected:
            return ()
        window = self._cases.settings(session, draft.case_id).first_pages_ocr_window
        with self._pdf(session, draft) as document:
            try:
                pages = normalize_pages(tuple(
                    document[number].get_text("text") for number in range(min(len(document), window))
                ))
            except Exception as exc:
                raise StorageError(str(exc)) from exc
        extractors = dict(definition.extractors)
        fixed = dict(definition.fields)
        tests = []
        for name, value in expected.items():
            rx = compile_extractor(extractors.get(name, "(?!)"))
            matches = []
            if rx is not None:
                for page in pages:
                    offset = 0
                    while offset <= len(page.text):
                        match = rx.search(page.text, offset)
                        if match is None:
                            break
                        matches.append(match)
                        if len(matches) > 1:
                            break
                        offset = match.start() + 1
                    if len(matches) > 1:
                        break
            actual = None
            if matches:
                actual = matches[0].group(1) if rx.groups else matches[0].group(0)
            passed = (
                len(matches) == 1 and actual == value and name not in fixed
                and sum(key == name for key, _ in definition.extractors) == 1
            )
            tests.append(ExtractorSelfTest(name, value, actual, passed))
        return tuple(tests)

    def _validate(self, session: Session, draft: _Draft) -> None:
        tests = self._self_tests(session, draft, draft.value.definition, draft.expected)
        draft.value = replace(draft.value, self_tests=tests)
        if any(not test.passed for test in tests):
            raise RuleAuthoringError("extractor_self_test")
        values: dict[str, set[str]] = {}
        for entry in self._vocabulary.entries(session, draft.case_id):
            if not entry.deprecated:
                values.setdefault(entry.field_name, set()).add(entry.value)
        _, problems = validate_rule(
            draft.value.definition, draft.value.doc_type,
            default_extractors_of(self._registry, draft.value.doc_type.name),
            self._cases.settings(session, draft.case_id).template_variables(),
            allowed_check(values), MIN_REQUIRED_TERMS, MAX_REQUIRED_TERMS,
        )
        if problems:
            raise InvalidRuleError(problems)

    def _confirmed(self, session: Session, draft: _Draft) -> Rule:
        version = draft.value.confirmed_version
        if version is None:
            raise RuleAuthoringError("confirmation_required")
        current = self._rules.get_rule(session, draft.case_id, draft.value.definition.rule_id)
        if current.version != version or current.definition != draft.value.definition or current.status is not RuleStatus.DRAFT:
            self._invalidate(draft)
            raise RuleAuthoringError("stale_version")
        return current

    def _invalidate(self, draft: _Draft) -> None:
        draft.dry_version = None
        setter = getattr(self._rules, "_set_click_ready", None)
        if setter is not None and draft.value.confirmed_version is not None:
            setter(draft.case_id, draft.value.definition.rule_id, draft.value.confirmed_version, False)

    def _update(self, draft, definition, expected, tests) -> ClickRuleDraft:
        self._invalidate(draft)
        draft.expected = expected
        draft.value = replace(draft.value, definition=definition, self_tests=tests, confirmed_version=None)
        return draft.value
