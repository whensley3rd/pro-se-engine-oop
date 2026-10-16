"""Construct isolated docket services inside a background job, never on Tk."""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Iterator

from contracts import DocketSearcher, DocketWorker
from src.features import (
    BackgroundDocketWorker,
    ProductionAuthenticator,
    ProductionCaseRegistry,
    ProductionDocketSearcher,
)


class _DocketServiceFactory:
    def __init__(self, db_path: Path, cdp_url: str, delay_range: tuple[float, float]):
        self._db_path = db_path
        self._cdp_url = cdp_url
        self._delay_range = delay_range

    @contextmanager
    def __call__(self) -> Iterator[DocketSearcher]:
        # The runner enters this context on its worker thread. ExitStack also
        # closes earlier services when a later constructor fails.
        with ExitStack() as resources:
            auth = ProductionAuthenticator(self._db_path)
            resources.callback(auth._close)
            cases = ProductionCaseRegistry(self._db_path, auth)
            resources.callback(cases._close)
            docket = ProductionDocketSearcher(
                self._db_path, auth, cases, cdp_url=self._cdp_url,
                delay_range=self._delay_range, recover_interrupted_runs=False,
            )
            resources.callback(docket._close)
            yield docket


def build_docket_worker(
    db_path: str | Path, *, cdp_url: str,
    delay_range: tuple[float, float] = (5.0, 10.0),
) -> DocketWorker:
    """Build an idle runner without opening the database, Chrome, or a thread.

    Uses the app's existing on-disk database/session records via fresh
    connections. In-memory databases cannot be shared this way. This builder
    is injected into the Docket screen by the normal application builder.
    """
    if str(db_path) == ":memory:":
        raise ValueError("background docket work requires an on-disk database")
    return BackgroundDocketWorker(_DocketServiceFactory(Path(db_path).absolute(), cdp_url, delay_range))
