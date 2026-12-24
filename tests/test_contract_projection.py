"""Contract tests for ``Projector``."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from contracts import (
    DEFAULT_FILENAME_TEMPLATE,
    InvalidTemplateError,
    ProjectionFolderError,
    ProjectionState,
    SourceContext,
)
from tests.catalog_helpers import FILLED, activate


def test_copies_are_previewed_made_once_and_never_overwritten(projection_services, tmp_path: Path):
    catalog, projector = projection_services
    catalog.auth.register("alice", "correct horse")
    session = catalog.auth.login("alice", "correct horse")
    case = catalog.cases.create_case(session, "20-CVD-6144-590")
    catalog.cases.update_settings(session, case.id, FILLED)
    root = tmp_path / "originals"
    root.mkdir()
    original = root / "match.txt"
    original.write_text("alpha beta\n", encoding="utf-8")
    catalog.intake.intake(session, case.id, str(root), SourceContext.LOCAL_DISK)
    activate(catalog, session, case.id)
    run = catalog.classifier.start(session, case.id)
    catalog.classifier.step(session, run.run_id)
    doc = catalog.review.promote(session, case.id, catalog.review.proposals(session, case.id)[0].proposal_id, "alice")
    dest = tmp_path / "named"
    dest.mkdir()
    assert FILLED.filename_template == DEFAULT_FILENAME_TEMPLATE

    preview = projector.project(session, case.id, str(dest))
    assert [f.state for f in preview.files] == [ProjectionState.NEW] * 3 and not list(dest.iterdir())
    made = projector.project(session, case.id, str(dest), commit=True)
    assert all(doc.doc_id in f.target and (dest / f.target).read_bytes() == original.read_bytes() for f in made.files)
    assert {f.state for f in projector.project(session, case.id, str(dest)).files} == {ProjectionState.PRESENT}

    (dest / made.files[0].target).write_text("mine", encoding="utf-8")
    again = projector.project(session, case.id, str(dest), commit=True)
    assert again.files[0].state is ProjectionState.CONFLICT
    assert (dest / made.files[0].target).read_text(encoding="utf-8") == "mine"
    assert original.read_text(encoding="utf-8") == "alpha beta\n"

    original.write_text("changed", encoding="utf-8")
    assert {f.state for f in projector.project(session, case.id, str(dest)).files} == {ProjectionState.MISSING}
    with pytest.raises(ProjectionFolderError):
        projector.project(session, case.id, str(tmp_path / "nowhere"))
    for bad in ("{doc_type}", "{doc_id}_{secret}", "{doc_id"):
        catalog.cases.update_settings(session, case.id, dataclasses.replace(FILLED, filename_template=bad))
        with pytest.raises(InvalidTemplateError):
            projector.project(session, case.id, str(dest))
