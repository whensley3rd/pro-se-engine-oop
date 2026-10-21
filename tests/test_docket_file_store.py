"""Shared file-store regression tests; no browser or live portal required."""

import hashlib
import os
from types import SimpleNamespace

import pytest

from contracts import SearchAbortedError, StorageError
from src.features import _docket_store as store_module
from src.features._docket_files import _CaseFileStore, _DocumentPayload, _PortalDocument
from src.features._docket_store import _VersionedFileStore
from src.features.docket import _save_versioned


@pytest.fixture(params=["docket", "filing"])
def writer(request, tmp_path):
    with _CaseFileStore(tmp_path / "case", "C1") as case:
        folder = case.folder / "Case Events"

        def save(data):
            if request.param == "docket":
                return _save_versioned(folder, "Report.txt", "Report*.txt", data)
            entry = case.save(_PortalDocument("d1", "Report.txt", ""),
                              _DocumentPayload(data, "Report.txt", "text/plain"), None)
            return case.folder / entry["saved_filename"]

        yield folder, save


def test_both_paths_retry_atomic_name_claim_without_overwriting(writer, monkeypatch):
    folder, save = writer
    folder.mkdir()
    (folder / "Report v02.txt").write_bytes(b"older version")
    operation = "rename" if os.name == "nt" else "link"
    real_publish = getattr(store_module.os, operation)
    attempts = []

    def race(source, target):
        assert source.read_bytes() == b"new complete contents"
        attempts.append(target.name)
        if len(attempts) == 1:
            assert not target.exists()
            target.write_bytes(b"concurrent writer")
        return real_publish(source, target)

    monkeypatch.setattr(store_module.os, operation, race)
    target = save(b"new complete contents")
    assert attempts == ["Report.txt", "Report v02.txt", "Report v03.txt"]
    assert target.name == "Report v03.txt"
    assert target.read_bytes() == b"new complete contents"
    assert (folder / "Report.txt").read_bytes() == b"concurrent writer"
    assert (folder / "Report v02.txt").read_bytes() == b"older version"
    assert not list(folder.glob("*.part"))


def test_both_paths_wrap_publication_failure_and_clean_only_owned_staging(writer, monkeypatch):
    folder, save = writer
    folder.mkdir()
    foreign = folder / ".prose-user.part"
    foreign.write_bytes(b"keep")

    def fail(source, filename):
        assert source.read_bytes() == b"contents"
        raise OSError("publication failed")

    monkeypatch.setattr(_VersionedFileStore, "publish", lambda self, *args: fail(*args))
    with pytest.raises(StorageError, match="publication failed"):
        save(b"contents")
    assert list(folder.iterdir()) == [foreign]
    assert foreign.read_bytes() == b"keep"


def test_docket_hash_deduplication_preserves_pattern_scope(tmp_path):
    same = tmp_path / "Older Docket.pdf"
    same.write_bytes(b"same docket")
    assert _save_versioned(tmp_path, "New Docket.pdf", "* Docket*.pdf", b"same docket") is None
    assert list(tmp_path.iterdir()) == [same]
    target = _save_versioned(tmp_path, "Other.pdf", "Other*.pdf", b"same docket")
    assert target.name == "Other.pdf"
    assert target.read_bytes() == b"same docket"
    assert same.read_bytes() == b"same docket"


def test_staging_name_collision_never_removes_an_existing_file(writer, monkeypatch):
    folder, save = writer
    folder.mkdir()
    foreign = folder / ".prose-existing.part"
    foreign.write_bytes(b"keep")
    monkeypatch.setattr(store_module.uuid, "uuid4", lambda: SimpleNamespace(hex="existing"))
    with pytest.raises(StorageError):
        save(b"contents")
    assert list(folder.iterdir()) == [foreign]
    assert foreign.read_bytes() == b"keep"


@pytest.mark.parametrize("cancel_at", [1, 2, 4])
def test_cancel_during_staging_or_before_publish_leaves_no_partial_file(tmp_path, cancel_at):
    calls = 0
    foreign = tmp_path / ".prose-user.part"
    foreign.write_bytes(b"keep")

    def stop():
        nonlocal calls
        calls += 1
        assert not (tmp_path / "Report.txt").exists()
        return calls == cancel_at

    with pytest.raises(SearchAbortedError):
        _VersionedFileStore(tmp_path).save("Report.txt", b"x" * 131073, stop)
    assert calls == cancel_at
    assert list(tmp_path.iterdir()) == [foreign]
    assert foreign.read_bytes() == b"keep"


@pytest.mark.parametrize("corrupt", [b"other", b"shorter"])
def test_filing_verification_uses_size_and_sha256(tmp_path, corrupt):
    with _CaseFileStore(tmp_path, "C1") as store:
        document = _PortalDocument("d1", "Report.txt", "")
        entry = store.save(document, _DocumentPayload(b"first", "Report.txt", "text/plain"), None)
        assert entry["size"] == 5
        assert entry["sha256"] == hashlib.sha256(b"first").hexdigest()
        assert store.verified("d1") == entry
        (tmp_path / entry["saved_filename"]).write_bytes(corrupt)
        assert store.verified("d1") is None
