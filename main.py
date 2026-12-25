"""Entry point: the only place where the UI and the features meet.

    python main.py                       # SQLite-backed, data under ~/Documents/ProSe Engine
    python main.py --mock                # in-memory, pre-seeded demo/demo1234
    python main.py --db x.db             # SQLite-backed, custom database file
    python main.py --workspace D:\\cases  # where normalized case folders go
    python main.py --cdp-url http://127.0.0.1:9222   # the debug Chrome for docket searches
    python main.py --mail-token t.json   # where the Gmail OAuth token is cached
    python main.py --no-login            # skip the login screen; sign in a local user

Configuration is read here and nowhere else: features and the UI take
their paths through their constructors and never look at the environment or
the command line. The one exception is the notifier's master key, which the
notify feature reads from its own environment variable at send time.
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from src.container import build_mock, build_production, local_session
from src.ui import MainWindow

DATA_DIR_NAME = "ProSe Engine"
DEFAULT_CDP_URL = "http://127.0.0.1:9222"
#: Where the legacy app cached the Gmail token; keeping it means an existing
#: consent carries over.
TOKEN_RELATIVE = Path(".pro-se-litigation-engine") / "gmail_token.json"
#: ``--no-login`` keeps the local user's generated credentials here, beside the database.
LOCAL_CREDENTIALS = "local-login.json"


def _parse(argv: list[str] | None) -> argparse.Namespace:
    """Defaults are computed here, inside a call, so importing this module
    never reads the home directory."""
    data_dir = Path.home() / "Documents" / DATA_DIR_NAME
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mock", action="store_true", help="use in-memory mock services")
    parser.add_argument("--db", type=Path, default=data_dir / "app.db", help="SQLite file (default: %(default)s)")
    parser.add_argument(
        "--workspace", type=Path, default=data_dir / "workspace",
        help="root folder for normalized case workspaces (default: %(default)s)",
    )
    parser.add_argument("--cdp-url", default=DEFAULT_CDP_URL, help="debug Chrome CDP endpoint (default: %(default)s)")
    parser.add_argument(
        "--mail-token", type=Path, default=Path.home() / TOKEN_RELATIVE,
        help="Gmail OAuth token cache (default: %(default)s)",
    )
    parser.add_argument(
        "--log", type=Path, default=data_dir / "debug.log",
        help="application log (default: %(default)s; the mock environment logs to stderr)",
    )
    parser.add_argument(
        "--no-login", action="store_true",
        help=f"skip the login screen; sign in a local user whose credentials are kept in {LOCAL_CREDENTIALS} "
             "beside the database (created on first use)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse(argv)

    # 1. Instantiate the feature objects (The Workers)
    if args.mock:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        services = build_mock()
    else:
        args.db.parent.mkdir(parents=True, exist_ok=True)
        args.log.parent.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(
            filename=args.log, level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
        )
        services = build_production(
            args.db, workspace_root=args.workspace, cdp_url=args.cdp_url, token_path=args.mail_token,
            log_path=args.log,
        )

    session = None
    if args.no_login:
        session = local_session(services.authenticator, None if args.mock else args.db.parent / LOCAL_CREDENTIALS)

    # 2. Inject them into the UI (The Shell).
    app = MainWindow(
        authenticator=services.authenticator,
        cases=services.cases,
        intake=services.intake,
        normalizer=services.normalizer,
        classifier=services.classifier,
        rule_authoring=services.rule_authoring,
        review=services.review,
        docket=services.docket,
        docket_worker=services.docket_worker,
        mail=services.mail,
        scheduler=services.scheduler,
        forms=services.forms,
        setup=services.setup,
        notifier=services.notifier,
        classes=services.classes,
        filing=services.filing,
        ledger=services.ledger,
        vocabulary=services.vocabulary,
        rules=services.rules,
        projector=services.projector,
        audit=services.audit,
        grouped=services.grouped,
        editor=services.editor,
        session=session,
    )

    # 3. Run
    app.start()


if __name__ == "__main__":
    main()
