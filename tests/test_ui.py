"""UI tests: input parsing, error translation, and window smoke tests.

The window tests drive handlers directly instead of running ``mainloop``.
They are skipped where no display is available (headless CI).
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path

import pytest

from contracts import (
    AppError,
    CaseAlreadyExistsError,
    EmptyInputError,
    InvalidCaseNumberError,
    InvalidCredentialsError,
    RootNotFoundError,
    SessionExpiredError,
)
from src.ui.errors import describe_error
from src.ui.main_window import MainWindow, parse_numbers
from src.ui.mocks import (
    DEMO_PASSWORD,
    DEMO_USERNAME,
    MockAuthenticator,
    MockCaseRegistry,
    MockDataProcessor,
    MockFileIntake,
)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("1, 2.5, 3", [1.0, 2.5, 3.0]),
        ("1 2 3", [1.0, 2.0, 3.0]),
        ("  4,,5 ", [4.0, 5.0]),
        ("", []),
        ("-1e3", [-1000.0]),
    ],
)
def test_parse_numbers(text, expected):
    assert parse_numbers(text) == expected


def test_parse_numbers_rejects_junk():
    with pytest.raises(ValueError):
        parse_numbers("1, two, 3")


@pytest.mark.parametrize(
    "exc,fragment",
    [
        (InvalidCredentialsError(), "incorrect"),
        (SessionExpiredError(), "expired"),
        (EmptyInputError(), "at least one"),
        (InvalidCaseNumberError(), "case number"),
        (CaseAlreadyExistsError(), "already exists"),
        (RootNotFoundError(), "folder"),
        (AppError(), "Something went wrong"),
        (ValueError("x"), "separated by commas"),
        (RuntimeError("x"), "Unexpected"),
    ],
)
def test_describe_error(exc, fragment):
    assert fragment in describe_error(exc)


@pytest.fixture
def window():
    auth = MockAuthenticator()
    cases = MockCaseRegistry(auth)
    try:
        win = MainWindow(
            authenticator=auth,
            processor=MockDataProcessor(auth),
            cases=cases,
            intake=MockFileIntake(auth, cases),
        )
    except tk.TclError as exc:  # no display
        pytest.skip(f"Tk unavailable: {exc}")
    win._root.withdraw()
    yield win
    win.destroy()


def _login(window: MainWindow) -> None:
    window._username.insert(0, DEMO_USERNAME)
    window._password.insert(0, DEMO_PASSWORD)
    window._on_login()
    assert window._session is not None


def test_login_process_logout_flow(window):
    _login(window)
    assert "Welcome" in window._status.get()

    window._numbers.insert(0, "1, 2, 3")
    window._on_process()
    assert "Processed 3" in window._status.get()
    assert window._history.size() == 1

    window._numbers.insert(0, "not a number")
    window._on_process()
    assert "separated by commas" in window._status.get()

    window._on_logout()
    assert window._session is None


def test_bad_login_stays_on_login_screen(window):
    window._username.insert(0, DEMO_USERNAME)
    window._password.insert(0, "wrong")
    window._on_login()
    assert window._session is None
    assert "incorrect" in window._status.get()


def test_intake_needs_a_case_and_a_folder(window, tmp_path: Path):
    _login(window)
    assert window._case_id is None
    window._on_intake()
    assert "Select or create a case" in window._status.get()

    window._new_case.insert(0, "junk")
    window._on_new_case()
    assert "case number" in window._status.get()
    assert window._case_id is None

    window._new_case.delete(0, "end")  # rejected text is left for the user to fix
    window._new_case.insert(0, "20-CVD-6144-590")
    window._on_new_case()
    assert window._case_id is not None
    assert window._case_box.get() == "20CVD006144-590"
    window._on_intake()
    assert "Choose the folder" in window._status.get()


def test_intake_flow_populates_inventory(window, tmp_path: Path):
    _login(window)
    window._new_case.insert(0, "20-CVD-6144-590")
    window._on_new_case()

    root = tmp_path / "originals"
    (root / "sub").mkdir(parents=True)
    (root / "a.txt").write_bytes(b"hello")
    (root / "sub" / "b.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    window._folder.insert(0, str(root))
    window._on_intake()
    assert "2 new" in window._status.get()
    assert "2 file(s) seen" in window._batch_summary.cget("text")
    rows = [window._files.item(i, "values") for i in window._files.get_children()]
    assert sorted(r[1] for r in rows) == ["a.txt", "b.png"]
    assert {r[3] for r in rows} == {"queued", "deferred"}

    window._on_intake()
    assert "0 new, 2 already known" in window._status.get()
    assert len(window._files.get_children()) == 2

    window._folder.delete(0, "end")
    window._folder.insert(0, str(tmp_path / "missing"))
    window._on_intake()
    assert "folder does not exist" in window._status.get()


def test_expired_session_returns_to_login(window, tmp_path: Path):
    _login(window)
    window._new_case.insert(0, "20-CVD-6144-590")
    window._on_new_case()
    window._auth.logout(window._session)  # expire behind the UI's back
    window._folder.insert(0, str(tmp_path))
    window._on_intake()
    assert window._session is None
    assert "expired" in window._status.get()
