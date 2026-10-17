"""``main.py --no-login``: the container signs in a local user through the
auth contract, against both the mock and the SQLite authenticator."""

from __future__ import annotations

import json

import pytest

from contracts import UserAlreadyExistsError
from src.container.local_login import LOCAL_USERNAME, local_session


def test_first_run_registers_and_saves_then_later_runs_log_in(make_services, tmp_path):
    auth = make_services()
    credentials = tmp_path / "local-login.json"
    first = local_session(auth, credentials)
    assert first.user.username == LOCAL_USERNAME
    assert auth.current_user(first).username == LOCAL_USERNAME
    saved = json.loads(credentials.read_text(encoding="utf-8"))
    assert saved["username"] == LOCAL_USERNAME and len(saved["password"]) >= 24
    second = local_session(auth, credentials)
    assert second.user.id == first.user.id


def test_without_a_credential_file_nothing_is_written(make_services, tmp_path):
    session = local_session(make_services(), None)
    assert session.user.username == LOCAL_USERNAME
    assert list(tmp_path.glob("*.json")) == []


def test_existing_local_account_without_saved_credentials_is_not_overwritten(make_services, tmp_path):
    auth = make_services()
    auth.register(LOCAL_USERNAME, "someone-else's-password")
    with pytest.raises(UserAlreadyExistsError):
        local_session(auth, tmp_path / "local-login.json")
    assert not (tmp_path / "local-login.json").exists()
