"""Write-through to the Excel ledger.

The workbook is the main record, so every service call that changes case facts
is bracketed by a sync: Excel edits are read in before the change and the
change is written out after it. A ledger that cannot be written (not set up,
open in Excel) never fails the call; the rows stay pending, the Ledger tab
shows how many, and the next sync writes them.
"""

from __future__ import annotations

import functools
import logging

from contracts import CaseLedger, CaseRegistry, Classifier, LedgerError, LedgerNotConfiguredError, RuleLibrary, Session, StorageError

_log = logging.getLogger(__name__)


def _mirror(ledger: CaseLedger, service: object, *methods: str) -> None:
    """Bracket ``methods`` of ``service``, whose first two arguments are
    ``(session, case_id)``, with ledger syncs. The object keeps its type."""
    for name in methods:
        setattr(service, name, _bracketed(ledger, getattr(service, name)))


def _mirror_runs(ledger: CaseLedger, cases: CaseRegistry, classifier: Classifier, *methods: str) -> None:
    """The same for classifier methods that take ``(session, run_id)``: Excel
    edits made while a run is paused must be in before it goes on."""
    for name in methods:
        setattr(classifier, name, _bracketed_run(ledger, cases, classifier, getattr(classifier, name)))


def _reading_rules(ledger: CaseLedger, rules: RuleLibrary) -> None:
    """Rules live in YAML files; re-read them before the workbook lists them."""
    sync = ledger.sync

    @functools.wraps(sync)
    def wrapper(session: Session, case_id: int):
        try:
            rules.rules(session, case_id)
        except StorageError as exc:  # a broken rule file must not stop the ledger
            _log.warning("rule files not read: %s", type(exc).__name__)
        return sync(session, case_id)

    ledger.sync = wrapper


def _bracketed(ledger: CaseLedger, call):
    @functools.wraps(call)
    def wrapper(session: Session, case_id: int, *args, **kwargs):
        _sync(ledger, session, case_id)
        try:
            return call(session, case_id, *args, **kwargs)
        finally:
            _sync(ledger, session, case_id)

    return wrapper


def _bracketed_run(ledger: CaseLedger, cases: CaseRegistry, classifier: Classifier, call):
    @functools.wraps(call)
    def wrapper(session: Session, run_id: str, *args, **kwargs):
        case_id = next(
            (c.id for c in cases.cases(session) if any(r.run_id == run_id for r in classifier.runs(session, c.id))),
            None,
        )
        if case_id is None:  # no such run: the call raises the contract's error
            return call(session, run_id, *args, **kwargs)
        _sync(ledger, session, case_id)
        try:
            return call(session, run_id, *args, **kwargs)
        finally:
            _sync(ledger, session, case_id)

    return wrapper


def _sync(ledger: CaseLedger, session: Session, case_id: int) -> None:
    try:
        ledger.sync(session, case_id)
    except LedgerNotConfiguredError:
        pass
    except LedgerError as exc:
        _log.warning("ledger not written: %s", type(exc).__name__)
