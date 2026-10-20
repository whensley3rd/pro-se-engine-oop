"""Top workspace name -> attorney bar search -> multiple case downloads."""
from contextlib import nullcontext

from src.features import BackgroundDocketWorker
from src.testing.mocks import _simple_pdf
from tests.test_ui import harness, _login, _new_case
from tests.test_ui_docket_worker import pump


def _docket(window):
    window._tabs.select(window._docket_screen)
    window.root.update()
    return window._docket_screen


def test_named_workspace_attorney_search_and_downloads_multiple_cases(harness, monkeypatch):
    win = harness.window; _login(win)
    screen = _docket(win)
    assert win.case_id is None
    assert win._scope_label.cget('text') == 'Workspace'
    assert win._new_case_button.cget('text') == 'New workspace'
    win._new_case.insert(0, 'Bannon'); win._new_case_button.invoke()
    workspace = harness.cases.get_case(win.session, win.case_id)
    assert workspace.workspace_name == win._case_box.get() == 'Bannon'
    assert workspace.case_number == ''
    params = []
    search = harness.portal.search
    def record(p):
        params.append(p); return search(p)
    monkeypatch.setattr(harness.portal, 'search', record)
    for number, doc in [('21CVS002048-910','one'),('21CVS016535-910','two')]:
        harness.portal.publish(number)
        harness.portal.publish_document(number, doc, 'Original.pdf', _simple_pdf([doc]))
    screen._label.set('Bannon attorney search'); screen._bar_number.set('12345'); screen._on_save()
    assert screen._searches.first_selected().params.case_number == ''
    worker = BackgroundDocketWorker(lambda: nullcontext(screen._docket))
    win._docket_worker = screen._worker = worker
    try:
        screen._on_run(); pump(win, lambda: not screen.busy)
        assert len(screen._cases.rows()) == 2
        screen._dest.insert(0, str(harness.tmp)); screen._on_print()
        pump(win, lambda: not screen.busy)
        assert 'Filings: 2 discovered, 2 saved' in win._status.get()
        assert len(list(harness.tmp.glob('Case No. */Case Events/*.pdf'))) == 2
        assert params and all(p.bar_number == '12345' and p.case_number == '' for p in params)
        assert win._case_box.get() == 'Bannon'
        assert screen._state.get() == 'North Carolina'
    finally:
        worker.close(wait=True)


def test_existing_case_search_remains_selectable_and_separate_from_named_workspace(harness):
    win = harness.window; _login(win); _new_case(win)
    old_id = win.case_id
    screen = _docket(win)
    screen._label.set('existing'); screen._bar_number.set('12345'); screen._on_save()
    old_search = screen._searches.first_selected()
    win._new_case.insert(0, 'Bannon'); win._new_case_button.invoke()
    assert win.case_id != old_id and screen._searches.first_selected() is None
    win._case_box.current(win._case_ids.index(old_id)); win._on_case_selected()
    assert win._case_box.get() == '20CVD006144-590'
    assert screen._docket.searches(win.session, old_id) == [old_search]
    win._tabs.select(win._intake_screen); win.root.update()
    assert win._new_case_button.cget('text') == 'New case'
    assert win._scope_label.cget('text') == 'Case'


def test_docket_missing_workspace_requests_name_instead_of_case_number(harness):
    win = harness.window; _login(win)
    screen = _docket(win)
    screen._on_save()
    assert 'Create or select a workspace' in win._status.get()
    win._new_case_button.invoke()
    assert 'Enter a workspace name' in win._status.get()


def test_print_summary_names_each_failed_docket_and_its_reason():
    from datetime import datetime, timezone
    from contracts import DocketPrintFailure, DocketPrintResult
    from src.ui.screens.docket import DocketScreen
    result = DocketPrintResult(1, "D:/out", 0, 2, datetime.now(timezone.utc),
                               failures=(DocketPrintFailure("20CR218872-910", "waf_challenge"),
                                         DocketPrintFailure("24SP001304-000", "print_timeout")),
                               cases_found=212)
    text = DocketScreen._print_summary(result)
    assert "2 failed [20CR218872-910: waf_challenge] [24SP001304-000: print_timeout]." in text
    assert "212 cases found." in text
