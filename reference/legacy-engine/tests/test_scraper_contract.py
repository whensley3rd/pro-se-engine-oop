"""Cross-module contract tests for the scraper.

The 2026-09-07 finding: scraper.py called filestore.ensure_case_dirs and
filestore.save_pdf — functions renamed out from under it — and the resulting
AttributeError was swallowed as a warning, so every document download failed
while runs reported success. The AST test here makes that class of rename
loudly fail CI-side instead of silently failing portal-side.
"""
from __future__ import annotations

import ast
import pathlib

import pytest

from app import db, filestore, models, scraper
from app.scraper import CASE_STATUSES, docket_print_dest, resolve_case_status

SCRAPER_PATH = pathlib.Path(scraper.__file__)


def _attribute_refs(module_alias: str) -> set[str]:
    """Every `<alias>.<attr>` reference in scraper.py's source."""
    tree = ast.parse(SCRAPER_PATH.read_text(encoding="utf-8", errors="replace"))
    return {
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == module_alias
    }


class TestModuleReferencesResolve:
    @pytest.mark.parametrize(
        "alias,module",
        [("filestore", filestore), ("db", db), ("models", models)],
    )
    def test_every_referenced_attribute_exists(self, alias, module):
        missing = sorted(a for a in _attribute_refs(alias) if not hasattr(module, a))
        assert missing == [], (
            f"scraper.py references {alias}.<attr> that {module.__name__} does not "
            f"define: {missing}. A silent AttributeError here disables document "
            f"downloads (see 2026-09-07 finding)."
        )

    def test_the_original_offenders_are_referenced_and_exist(self):
        # The two calls that were broken; pin that they stay both used and defined.
        refs = _attribute_refs("filestore")
        assert "ensure_case_dirs" in refs and "save_pdf_bytes" in refs
        assert hasattr(filestore, "ensure_case_dirs")
        assert hasattr(filestore, "save_pdf_bytes")
        assert not hasattr(filestore, "save_pdf"), (
            "save_pdf reappeared — either restore its call sites intentionally "
            "or remove it; don't keep both spellings."
        )


class TestEnsureCaseDirs:
    def test_returns_three_created_dirs_in_the_case_tree(self, tmp_path):
        docket, events, hearings = filestore.ensure_case_dirs(str(tmp_path), "20CVD006144-590")
        root = tmp_path / "Case No. 20CVD006144-590"
        assert docket == root / "Docket"
        assert events == root / "Case Events"
        assert hearings == root / "Hearings" / "Notices & Orders"
        assert docket.is_dir() and events.is_dir() and hearings.is_dir()

    def test_case_number_is_sanitized_for_windows(self, tmp_path):
        docket, _, _ = filestore.ensure_case_dirs(str(tmp_path), "20CVD006144-590 ")
        assert docket.is_dir()

    def test_idempotent(self, tmp_path):
        first = filestore.ensure_case_dirs(str(tmp_path), "X")
        second = filestore.ensure_case_dirs(str(tmp_path), "X")
        assert first == second


class TestDocketPrintDest:
    def test_default_is_documents_legal_white(self):
        dest = pathlib.Path(docket_print_dest(models.Settings()))
        assert dest.parts[-3:] == ("Documents", "Legal", "White")
        assert dest.is_absolute()

    def test_packaged_build_uses_neutral_default(self, monkeypatch):
        from app import paths
        monkeypatch.setattr(paths, "is_frozen", lambda: True)
        dest = pathlib.Path(docket_print_dest(models.Settings()))
        assert dest.parts[-3:] == ("Documents", "ProSe Engine", "Dockets")

    def test_configured_folder_wins(self):
        s = models.Settings(docket_print_folder=r"D:\somewhere\else")
        assert docket_print_dest(s) == r"D:\somewhere\else"

    def test_setting_round_trips_through_the_database(self, temp_db):
        s = db.load_settings()
        s.docket_print_folder = r"C:\Users\x\Documents\Legal\White"
        db.save_settings(s)
        assert db.load_settings().docket_print_folder == r"C:\Users\x\Documents\Legal\White"


class TestDocketRunNaming:
    def test_docket_filename_shape(self):
        got = filestore.docket_run_filename("2026-09-07", "Docket", "20CVD006144-590")
        assert got == "2026-09-07-Docket-CaseNo20CVD006144-590.pdf"

    def test_document_filename_uses_entry_date_and_description(self):
        got = filestore.docket_run_filename("4/22/2021", "Motion to Modify", "20CVD006144-590")
        assert got == "2021-04-22-Motion to Modify-CaseNo20CVD006144-590.pdf"

    def test_missing_date_becomes_undated(self):
        assert filestore.docket_run_filename("", "Order", "X").startswith("Undated-Order-")

    def test_description_is_sanitized_and_truncated(self):
        got = filestore.docket_run_filename("2026-09-07", 'Order: Show/Cause' + "x" * 100, "X")
        assert "/" not in got and ":" not in got.replace("CaseNo", "")
        assert len(got) < 120

    def test_case_dir_layout(self, tmp_path):
        d = filestore.docket_run_case_dir(tmp_path, "20CVD006144-590")
        assert d == tmp_path / "Cases" / "CaseNo20CVD006144-590"
        assert d.is_dir()


class TestResolveCaseStatus:
    def test_label_maps_to_code(self):
        assert resolve_case_status("Pending") == "PEND"

    def test_label_is_case_insensitive(self):
        assert resolve_case_status("pending") == "PEND"

    def test_code_passes_through_case_insensitively(self):
        assert resolve_case_status("pend") == "PEND"
        assert resolve_case_status("DVOLD") == "DVOLD"

    def test_empty_means_no_filter(self):
        assert resolve_case_status("") == ""

    def test_unknown_status_raises_instead_of_searching_unfiltered(self):
        with pytest.raises(ValueError, match="Unknown case status"):
            resolve_case_status("Pendingg")

    def test_codes_are_unique(self):
        codes = [code for _, code in CASE_STATUSES]
        assert len(codes) == len(set(codes))
