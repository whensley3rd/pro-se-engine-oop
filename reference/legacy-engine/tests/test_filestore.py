"""Filename construction, hashing, and folder routing."""
from __future__ import annotations

import hashlib

import pytest

from app import filestore

EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


class TestSanitize:
    def test_strips_windows_illegal_characters(self):
        assert filestore.sanitize('a<b>c:d"e/f\\g|h?i*j') == "a b c d e f g h i j"

    def test_collapses_runs_of_spaces(self):
        assert filestore.sanitize("a    b") == "a b"

    def test_trims_outer_whitespace(self):
        assert filestore.sanitize("  padded  ") == "padded"

    def test_truncate_does_not_leave_trailing_space(self):
        assert filestore.truncate("abcd efgh", 5) == "abcd"


class TestToIso:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("2024-03-07", "2024-03-07"),
            ("2024-03-07T12:00:00", "2024-03-07"),
            ("3/7/2024", "2024-03-07"),
            ("12/31/2024", "2024-12-31"),
            ("", ""),
            ("not a date", "not a date"),
        ],
    )
    def test_normalizes(self, raw, expected):
        assert filestore._to_iso(raw) == expected


class TestBuildFilename:
    def test_canonical_shape(self):
        assert (
            filestore.build_filename("2024-03-07", "20-CVD-6144", "Motion to Compel", "pdf")
            == "2024-03-07 Case No. 20-CVD-6144 Motion to Compel.pdf"
        )

    def test_empty_date_becomes_undated(self):
        assert filestore.build_filename("", "20-CVD-6144", "Notes", "pdf").startswith("Undated ")

    def test_ocr_suffix_lands_before_the_extension(self):
        name = filestore.build_filename("2024-03-07", "X", "Scan", "pdf", ocr=True)
        assert name.endswith("_OCR.pdf")

    @pytest.mark.parametrize("ext", ["pdf", ".pdf"])
    def test_extension_normalized_with_or_without_dot(self, ext):
        assert filestore.build_filename("2024-03-07", "X", "D", ext).endswith(".pdf")
        assert ".." not in filestore.build_filename("2024-03-07", "X", "D", ext)

    def test_case_number_truncated_to_40_chars(self):
        name = filestore.build_filename("2024-03-07", "C" * 100, "D", "pdf")
        assert "C" * 40 in name and "C" * 41 not in name

    def test_description_truncated_to_80_chars(self):
        name = filestore.build_filename("2024-03-07", "X", "D" * 200, "pdf")
        assert "D" * 80 in name and "D" * 81 not in name

    def test_illegal_characters_never_reach_the_filename(self):
        name = filestore.build_filename("2024-03-07", 'a/b', 'c:d', "pdf")
        assert "/" not in name and ":" not in name


class TestEventAndHearingFilenames:
    def test_missing_index_defaults_to_unknown(self):
        name = filestore.event_filename("20-CVD-6144", "2024-03-07", "", "Filing", "unknown")
        assert "Event Index Unknown" in name

    def test_created_tag_parses_known_format(self):
        name = filestore.hearing_filename("X", "2024-03-07", "Hearing", "03/07/2024 09:30 AM")
        assert "Created 2024-03-07 0930" in name

    def test_created_tag_falls_back_for_unparseable_input(self):
        assert filestore._created_tag("garbage") == "Created garbage"
        assert filestore._created_tag("") == "Created Unknown"


class TestSha256File:
    def test_empty_file_matches_known_digest(self, tmp_path):
        p = tmp_path / "empty.bin"
        p.write_bytes(b"")
        assert filestore.sha256_file(p) == EMPTY_SHA256

    def test_large_file_matches_oneshot_digest(self, tmp_path):
        # Exercises the 65536-byte chunk loop with a deliberately non-aligned size.
        data = bytes(range(256)) * 900  # ~230KB
        p = tmp_path / "big.bin"
        p.write_bytes(data)
        assert filestore.sha256_file(p) == hashlib.sha256(data).hexdigest()


class TestFolderRouting:
    def test_unknown_doc_type_routes_to_review(self, tmp_path):
        dest = filestore.get_dest_folder(tmp_path, "no-such-type")
        assert dest == tmp_path / "_Review"

    def test_account_subfolder_only_applies_under_bank_statements(self, tmp_path):
        bank = filestore.get_dest_folder(tmp_path, "financial_plaintiff_bank", "BoA 1234")
        assert bank.name == "BoA 1234"
        orders = filestore.get_dest_folder(tmp_path, "order", "BoA 1234")
        assert orders.name == "Orders"

    def test_every_folder_map_target_exists_in_the_case_tree(self):
        # get_dest_folder mkdir's its own path, so drift between these two tables
        # would silently create folders outside the scaffolded tree.
        tree = {tuple(parts) for parts in filestore._CASE_TREE}
        missing = {k: v for k, v in filestore.FOLDER_MAP.items() if tuple(v) not in tree}
        assert missing == {}


class TestSaveFile:
    def test_identical_content_is_not_duplicated(self, tmp_path):
        src = tmp_path / "src.txt"
        src.write_text("same")
        dest = tmp_path / "out" / "dest.txt"
        first, _ = filestore.save_file(dest, src)
        second, _ = filestore.save_file(dest, src)
        assert first == second == dest
        assert list((tmp_path / "out").iterdir()) == [dest]

    def test_changed_content_versions_instead_of_overwriting(self, tmp_path):
        dest = tmp_path / "out" / "dest.txt"
        first_src = tmp_path / "a.txt"
        first_src.write_text("original")
        filestore.save_file(dest, first_src)

        second_src = tmp_path / "b.txt"
        second_src.write_text("revised")
        versioned, _ = filestore.save_file(dest, second_src)

        assert versioned.name == "dest v02.txt"
        assert dest.read_text() == "original"
        assert versioned.read_text() == "revised"

    def test_save_pdf_bytes_versions_the_same_way(self, tmp_path):
        dest = tmp_path / "doc.pdf"
        filestore.save_pdf_bytes(dest, b"one")
        versioned, digest = filestore.save_pdf_bytes(dest, b"two")
        assert versioned.name == "doc v02.pdf"
        assert digest == hashlib.sha256(b"two").hexdigest()
