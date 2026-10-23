"""SMTP password encryption and message rendering.

The master passphrase moved out of source into PRO_SE_ENGINE_MASTER_KEY. These
tests pin both halves of that change: the explicit-master path still round-trips,
and omitting the master with no env var set fails loudly rather than silently.

_derive_key runs PBKDF2 at 480,000 iterations and a round-trip does it twice, so
each crypto test costs roughly a second. Keep this file small.
"""
from __future__ import annotations

import pytest

from app import notify
from app.models import ChangeRecord

MASTER = "test-master-passphrase"


class TestPasswordRoundTrip:
    def test_encrypt_then_decrypt_returns_the_original(self):
        blob = notify.encrypt_password("s3cret", master=MASTER)
        assert notify.decrypt_password(blob, master=MASTER) == "s3cret"

    def test_ciphertext_is_not_the_plaintext(self):
        assert "s3cret" not in notify.encrypt_password("s3cret", master=MASTER)

    def test_salt_is_random_per_encryption(self):
        a = notify.encrypt_password("same", master=MASTER)
        b = notify.encrypt_password("same", master=MASTER)
        assert a != b
        assert notify.decrypt_password(a, master=MASTER) == notify.decrypt_password(b, master=MASTER)

    def test_wrong_master_cannot_decrypt(self):
        blob = notify.encrypt_password("s3cret", master=MASTER)
        with pytest.raises(Exception):
            notify.decrypt_password(blob, master="wrong-passphrase")

    def test_salt_containing_separator_byte_still_decrypts(self):
        # Regression (found 2026-09-07): a random salt contains 0x3a (':') ~6%
        # of the time, and splitting on the FIRST colon corrupted those blobs.
        # Build the worst case deterministically: a salt that is all colons.
        from base64 import urlsafe_b64encode
        from cryptography.fernet import Fernet

        salt = notify._SEP * notify._SALT_LEN
        key = notify._derive_key(MASTER.encode(), salt)
        token = Fernet(key).encrypt(b"s3cret")
        blob = urlsafe_b64encode(salt + notify._SEP + token).decode()
        assert notify.decrypt_password(blob, master=MASTER) == "s3cret"

    def test_malformed_blob_raises_cleanly(self):
        from base64 import urlsafe_b64encode

        blob = urlsafe_b64encode(b"x" * 40).decode()  # no separator at offset 16
        with pytest.raises(ValueError, match="Malformed"):
            notify.decrypt_password(blob, master=MASTER)


class TestMasterResolution:
    def test_encrypt_without_master_raises_when_env_var_unset(self):
        # conftest clears the variable; this is the misconfiguration the GUI
        # save path must catch rather than losing the whole settings save.
        with pytest.raises(RuntimeError, match=notify._MASTER_ENV_VAR):
            notify.encrypt_password("s3cret")

    def test_decrypt_without_master_raises_when_env_var_unset(self):
        with pytest.raises(RuntimeError, match=notify._MASTER_ENV_VAR):
            notify.decrypt_password("irrelevant")

    def test_env_var_is_used_when_no_master_passed(self, monkeypatch):
        monkeypatch.setenv(notify._MASTER_ENV_VAR, MASTER)
        blob = notify.encrypt_password("s3cret")
        assert notify.decrypt_password(blob) == "s3cret"

    def test_explicit_master_overrides_the_environment(self, monkeypatch):
        monkeypatch.setenv(notify._MASTER_ENV_VAR, "env-value")
        blob = notify.encrypt_password("s3cret", master=MASTER)
        with pytest.raises(Exception):
            notify.decrypt_password(blob)  # env value is the wrong key


class TestBuildMessage:
    def _change(self, **kw):
        base = dict(
            id=None, run_id=1, case_number="20CVD006144", change_type="status",
            old_value="Active", new_value="Closed", detected_at="2024-03-07T10:00:00",
        )
        base.update(kw)
        return ChangeRecord(**base)

    def test_subject_carries_the_change_count(self):
        subject, _ = notify._build_message([self._change(), self._change()])
        assert "2 change(s)" in subject

    def test_body_includes_case_and_values(self):
        _, body = notify._build_message([self._change()])
        assert "20CVD006144" in body and "Active" in body and "Closed" in body

    def test_missing_values_render_as_none_placeholder(self):
        _, body = notify._build_message([self._change(old_value=None, new_value=None)])
        assert "(none)" in body


class TestSendNotificationGuards:
    """Early returns reachable without opening a socket."""

    def test_no_changes_is_a_noop(self):
        notify.send_notification(_settings(), [])

    def test_no_recipients_is_a_noop(self):
        notify.send_notification(_settings(notify_recipients=""), [_dummy_change()])

    def test_missing_credentials_is_a_noop(self):
        notify.send_notification(_settings(smtp_user=""), [_dummy_change()])

    def test_unset_master_key_does_not_raise(self, caplog):
        # Regression: an unset env var must degrade to a logged error, not an
        # exception escaping into the scraper run.
        notify.send_notification(_settings(smtp_password_enc="blob"), [_dummy_change()])
        assert any(notify._MASTER_ENV_VAR in r.message for r in caplog.records)


def _settings(**kw):
    from app.models import Settings

    base = dict(smtp_user="a@example.com", smtp_password_enc="x", notify_recipients="b@example.com")
    base.update(kw)
    return Settings(**base)


def _dummy_change():
    return ChangeRecord(
        id=None, run_id=1, case_number="X", change_type="status",
        old_value="a", new_value="b", detected_at="2024-03-07T10:00:00",
    )
