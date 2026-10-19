"""The step contract and the first wrapped steps (normalize, forms)."""
from __future__ import annotations

import pytest

from app.steps import CANCELLED, COMPLETE, Step, StepContext, StepResult
from app.steps import forms_step, normalize_step
from app.steps.forms_step import FormsStep
from app.steps.normalize_step import NormalizeStep


def test_step_is_abstract():
    with pytest.raises(TypeError):
        Step()


def test_default_context_is_inert():
    ctx = StepContext()
    ctx.progress("x", 1, 2)
    ctx.log("x")
    assert ctx.should_stop() is False


def test_normalize_step_forwards_callbacks(tmp_path, monkeypatch):
    seen = {}

    def fake(source, case_root, progress_cb=None, stop_check=None):
        seen.update(source=source, case_root=case_root)
        progress_cb("working", 1, 2)
        return case_root / "02_Normalized"

    monkeypatch.setattr(normalize_step, "normalize_folder", fake)
    ticks = []
    result = NormalizeStep("src", str(tmp_path)).run(StepContext(progress=lambda *a: ticks.append(a)))
    assert result.status == COMPLETE and result.data["normalized_path"] == str(tmp_path / "02_Normalized")
    assert seen == {"source": "src", "case_root": tmp_path} and ticks == [("working", 1, 2)]


def test_normalize_step_reports_cancel(tmp_path, monkeypatch):
    monkeypatch.setattr(normalize_step, "normalize_folder", lambda *a, **k: tmp_path)
    result = NormalizeStep("src", str(tmp_path)).run(StepContext(should_stop=lambda: True))
    assert result.status == CANCELLED


@pytest.mark.parametrize("mode,fn", [("aoc", "download_aoc_forms"), ("local_rules", "download_local_rules")])
def test_forms_step_dispatches_and_creates_dest(tmp_path, monkeypatch, mode, fn):
    called = []
    monkeypatch.setattr(forms_step.forms_scraper, fn, lambda dest, **k: called.append((dest, k.get("county"))) or (3, 4))
    dest = tmp_path / "Forms" / "AOC"
    result = FormsStep(str(dest), mode=mode, county="Mecklenburg").run(StepContext())
    assert dest.is_dir() and result.data == {"downloaded": 3, "skipped": 4} and len(called) == 1


def test_forms_step_rejects_unknown_mode(tmp_path):
    with pytest.raises(ValueError):
        FormsStep(str(tmp_path), mode="bogus")


def test_steps_never_import_qt():
    import ast
    from pathlib import Path
    for path in Path(forms_step.__file__).parent.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        assert not any(m.startswith("PySide") for m in mods), path.name
