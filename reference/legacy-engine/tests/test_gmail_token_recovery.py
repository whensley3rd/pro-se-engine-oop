"""A cached Gmail token from a deleted OAuth client must not block sign-in."""
from __future__ import annotations

from app import gmail_intake


class _DeadCreds:
    valid = False
    expired = True
    refresh_token = "stale"

    def refresh(self, _request):
        from google.auth.exceptions import RefreshError
        raise RefreshError("deleted_client: The OAuth client was deleted.")


class _FreshCreds:
    valid = True

    def to_json(self):
        return '{"fresh": true}'


def test_dead_token_is_dropped_and_signin_runs_again(tmp_path, monkeypatch):
    token = tmp_path / "gmail_token.json"
    token.write_text('{"old": true}')
    creds_file = tmp_path / "credentials.json"
    creds_file.write_text("{}")
    monkeypatch.setattr(gmail_intake, "TOKEN_PATH", token)

    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    import googleapiclient.discovery as discovery

    monkeypatch.setattr(Credentials, "from_authorized_user_file",
                        classmethod(lambda cls, *a, **k: _DeadCreds()))

    class _Flow:
        def run_local_server(self, **_kw):
            return _FreshCreds()

    monkeypatch.setattr(InstalledAppFlow, "from_client_secrets_file",
                        classmethod(lambda cls, *a, **k: _Flow()))
    built = {}
    monkeypatch.setattr(discovery, "build", lambda *a, **k: built.setdefault("svc", object()))

    svc = gmail_intake.get_service(str(creds_file))

    assert svc is built["svc"]
    assert token.read_text() == '{"fresh": true}'   # stale token replaced by the new one
