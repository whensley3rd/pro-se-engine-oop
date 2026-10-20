"""Named attorney workspaces and migration, using only temporary data."""
import sqlite3
from datetime import datetime, timezone

import pytest

from contracts import (Case, InvalidCaseNumberError, InvalidWorkspaceNameError,
                       WorkspaceAlreadyExistsError, SearchMode, SearchParams,
                       SessionExpiredError, StorageError)
from src.features import ProductionAuthenticator, ProductionCaseRegistry, ProductionDocketSearcher
from src.testing.mocks import MockCaseRegistry
from tests.docket_fake import FakePortal


@pytest.fixture
def logged_in(case_services):
    auth, cases = case_services
    auth.register('alice', 'correct horse')
    return auth, cases, auth.login('alice', 'correct horse')


def test_named_workspace_needs_no_case_number_and_keeps_case_settings_empty(logged_in):
    _, cases, session = logged_in
    bannon = cases.create_workspace(session, '  Bannon  ')
    godwin = cases.create_workspace(session, 'Godwin')
    assert bannon.workspace_name == bannon.display_name == 'Bannon'
    assert bannon.case_number == cases.settings(session, bannon.id).case_no == ''
    assert cases.get_case(session, bannon.id) == bannon
    assert cases.cases(session) == [bannon, godwin]
    assert bannon.id != godwin.id and bannon.folder_name != godwin.folder_name
    with pytest.raises(InvalidCaseNumberError):
        cases.canonical_case_number('Bannon')
    with pytest.raises(WorkspaceAlreadyExistsError):
        cases.create_workspace(session, ' Bannon ')


@pytest.mark.parametrize('name', ['', '   ', 'Bannon\nGodwin', 'Bannon\x00', 'Bannon\x7f'])
def test_named_workspace_rejects_empty_or_control_character_names(logged_in, name):
    _, cases, session = logged_in
    with pytest.raises(InvalidWorkspaceNameError):
        cases.create_workspace(session, name)
    assert cases.cases(session) == []


def test_named_workspace_validation_requires_live_session_first(logged_in):
    auth, cases, session = logged_in
    auth.logout(session)
    with pytest.raises(SessionExpiredError):
        cases.create_workspace(session, '')


def test_existing_positional_case_records_and_paths_are_unchanged():
    case = Case(1, '21CVS002048-910', datetime.now(timezone.utc))
    assert case.display_name == case.folder_name == case.case_number
    assert case.workspace_name == ''


def _legacy_database(db):
    with sqlite3.connect(db) as con:
        con.executescript('''
            CREATE TABLE cases(id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_number TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL);
            CREATE TABLE case_settings(case_id INTEGER PRIMARY KEY REFERENCES cases(id) ON DELETE CASCADE,
                settings_json TEXT NOT NULL);
            INSERT INTO cases VALUES(1,'21CVS002048-910','2026-01-01T00:00:00+00:00');
            INSERT INTO cases VALUES(99,'21CVS016535-910','2026-01-01T00:00:00+00:00');
            DELETE FROM cases WHERE id=99;
            INSERT INTO case_settings VALUES(1,'{"case_no":"21CVS002048-910","plaintiff_name":"existing"}');
        ''')


def test_sqlite_migration_preserves_old_searches_runs_settings_ids_and_worker_reopen(tmp_path):
    db = tmp_path / 'legacy.db'
    _legacy_database(db)
    auth = ProductionAuthenticator(db, pbkdf2_iterations=1000)
    auth.register('alice', 'correct horse'); session = auth.login('alice', 'correct horse')
    old_cases = MockCaseRegistry(auth)
    old_case = old_cases.create_case(session, '21CVS002048-910')
    portal = FakePortal(); portal.publish('21CVS002048-910')
    docket = ProductionDocketSearcher(db, auth, old_cases, portal=portal)
    search = docket.save_search(session, old_case.id, 'existing attorney search', SearchParams(SearchMode.ATTORNEY, bar_number='12345'))
    run = docket.run(session, old_case.id, search.id)
    before_searches = docket.searches(session, old_case.id)
    docket._close()
    cases = ProductionCaseRegistry(db, auth)
    reopened = ProductionDocketSearcher(db, auth, cases, portal=portal)
    try:
        assert cases.get_case(session, 1).case_number == '21CVS002048-910'
        assert cases.settings(session, 1).plaintiff_name == 'existing'
        assert reopened.searches(session, 1) == before_searches
        assert reopened.runs(session, 1, search.id) == [run]
        assert len(reopened.cases(session, 1, search.id)) == 1
        workspace = cases.create_workspace(session, 'Bannon')
        assert workspace.id == 100
        assert cases._db.execute('PRAGMA foreign_key_check').fetchall() == []
        assert cases._db.execute('PRAGMA foreign_keys').fetchone() == (1,)
        worker_cases = ProductionCaseRegistry(db, auth)
        try:
            assert worker_cases.get_case(session, workspace.id) == workspace
            assert worker_cases.get_case(session, 1).case_number == '21CVS002048-910'
        finally:
            worker_cases._close()
    finally:
        reopened._close(); cases._close(); auth._close()


def test_sqlite_workspace_migration_rolls_back_on_failure(tmp_path, monkeypatch):
    db = tmp_path / 'legacy.db'; _legacy_database(db)
    auth = ProductionAuthenticator(db, pbkdf2_iterations=1000)
    connect = sqlite3.connect
    class FailingConnection(sqlite3.Connection):
        def execute(self, sql, *args, **kwargs):
            if sql == 'PRAGMA foreign_key_check':
                raise sqlite3.OperationalError('migration verification failed')
            return super().execute(sql, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, 'connect', lambda *args, **kwargs: connect(*args, factory=FailingConnection, **kwargs))
        with pytest.raises(StorageError):
            ProductionCaseRegistry(db, auth)
    with connect(db) as con:
        assert 'workspace_name' not in {row[1] for row in con.execute('PRAGMA table_info(cases)')}
        assert con.execute('SELECT id,case_number FROM cases').fetchall() == [(1,'21CVS002048-910')]
        assert con.execute('SELECT case_id FROM case_settings').fetchall() == [(1,)]
        assert con.execute("SELECT name FROM sqlite_master WHERE name='cases_workspace_migration'").fetchall() == []
    auth._close()
