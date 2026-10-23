"""The GUI still builds after a refactor stage (offscreen; temp database; temp log)."""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture
def gui(temp_db, tmp_path, monkeypatch):
    from app import gui as gui_module
    monkeypatch.setattr(gui_module, "_LOG_PATH", tmp_path / "debug.log")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield gui_module, app


def test_main_window_builds_and_closes(gui):
    gui_module, app = gui
    win = gui_module.MainWindow()
    try:
        assert win.findChildren(QtWidgets.QTabWidget)
    finally:
        win.close()
        win.deleteLater()
        app.processEvents()


def test_step_worker_runs_a_step_off_the_ui_thread(gui):
    from app.steps import Step, StepResult
    gui_module, app = gui

    class Echo(Step):
        name = "echo"

        def run(self, ctx):
            ctx.progress("half", 1, 2)
            return StepResult(data={"ok": True})

    got = {}
    worker = gui_module.StepWorker(Echo())
    worker.finished.connect(lambda r: got.setdefault("result", r))
    worker.start()
    assert worker.wait(5000)
    app.processEvents()
    assert got["result"].data == {"ok": True}
