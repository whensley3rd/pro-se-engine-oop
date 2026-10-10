"""Helpers shared by the cataloging contract tests (rules, classifier, proposals).

Not a test module: no ``test_`` prefix, so pytest does not collect it.
"""

from __future__ import annotations

from contracts import CaseSettings, RuleDefinition, RuleTerm

#: Every template variable filled, so rules resolve and runs can start.
FILLED = CaseSettings(
    plaintiff_name="Winston Hensley",
    defendant_name="Erika Cione",
    plaintiff_counsel="self",
    plaintiff_firm="n/a",
    defendant_counsel="Wesley Steven White",
    defendant_firm="sole practitioner",
    judge_name="Jena Culler",
    case_no="20CVD006144-590",
)


def definition(catalog, rule_id: str = "TEST_RULE", words: tuple[str, ...] = ("alpha", "beta")) -> RuleDefinition:
    """A definition that satisfies the harness doc-type's minimum anchor
    classes: one required term per anchor class (at least one per word),
    so a file containing every word matches."""
    anchors = catalog.doc_type.minimum_anchor_classes
    count = max(len(anchors), len(words))
    required = tuple(
        RuleTerm(text=words[i] if i < len(words) else words[0], anchor_class=anchors[i % len(anchors)])
        for i in range(count)
    )
    return RuleDefinition(rule_id=rule_id, doc_type=catalog.doc_type.name, required=required)


def activate(catalog, session, case_id: int, rule_id: str = "ALPHA_BETA") -> None:
    """Author and activate the standard alpha/beta rule."""
    catalog.rules.author(session, case_id, definition(catalog, rule_id), "alice")
    catalog.rules.activate(session, case_id, rule_id, "alice")
