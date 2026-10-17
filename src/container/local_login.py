"""Sign in a local user at startup, for ``main.py --no-login``.

Uses only the ``UserAuthenticator`` contract: the first run registers a
``local`` account with a random password and saves the credentials beside
the database; later runs log in with them. With no credential file (the mock
environment) the account lives only as long as the in-memory services.
"""

from __future__ import annotations

import json
import secrets
from pathlib import Path

from contracts import Session, UserAuthenticator

LOCAL_USERNAME = "local"


def local_session(auth: UserAuthenticator, credentials: Path | None) -> Session:
    """Return a session for the local user, registering it on first use.

    Raises:
        UserAlreadyExistsError: A ``local`` account exists but its saved
            credentials are missing.
        InvalidCredentialsError: The saved credentials no longer match.
        StorageError: The account store could not be read or written.
        OSError, ValueError: The credential file could not be read or written.
    """
    if credentials is not None and credentials.exists():
        saved = json.loads(credentials.read_text(encoding="utf-8"))
        return auth.login(saved["username"], saved["password"])
    password = secrets.token_urlsafe(24)
    auth.register(LOCAL_USERNAME, password)
    if credentials is not None:
        credentials.write_text(json.dumps({"username": LOCAL_USERNAME, "password": password}), encoding="utf-8")
    return auth.login(LOCAL_USERNAME, password)
