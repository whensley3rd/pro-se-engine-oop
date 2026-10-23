"""
PySide6 desktop GUI for NC Pro-Se Litigation Engine.
Tabs: Search | Results | Changes | Settings | Intake
Always-visible log pane at bottom.
Scrape runs in a QThread; CAPTCHA pauses with a dialog.
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import (
    Qt, QThread, Signal, QObject, QSortFilterProxyModel,
    QAbstractTableModel, QModelIndex, QTimer,
)
from PySide6.QtWidgets import (
    QWizard, QWizardPage,
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QTabWidget, QLabel, QPushButton, QLineEdit, QTextEdit, QPlainTextEdit,
    QTableView, QTableWidget, QTableWidgetItem, QComboBox, QHeaderView,
    QGroupBox, QFormLayout, QMessageBox, QDialog, QDialogButtonBox,
    QSplitter, QSpinBox, QStatusBar, QProgressBar, QCheckBox,
    QListWidget, QListWidgetItem, QAbstractItemView, QSizePolicy,
    QFileDialog, QDoubleSpinBox, QScrollArea, QFrame,
)

from app import db, models, notify, paths, setup_check, theme
from app.caseno import normalize_case_no
from app.steps import CANCELLED, Step, StepContext
from app.steps.forms_step import FormsStep, county_names
from app.steps.normalize_step import NormalizeStep
from app.scraper import (Scraper, ScraperAborted, CASE_STATUSES, docket_print_dest,
                         cdp_reachable, ensure_debug_browser,
                         RUN_LOGGER_NAME)

log = logging.getLogger(__name__)

# Confidence tiers: the word and glyph always travel with the colour (design system rule).
_CONF_LABEL = {'high': '\u2713 High', 'medium': '\u25d0 Medium', 'low': '\u26a0 Needs review'}
_CONF_TOKEN = {'high': 'success', 'medium': 'warning', 'low': 'danger'}

_file_log_handler: Optional[logging.FileHandler] = None

_LOG_PATH  = paths.log_path()   # %LOCALAPPDATA%\ProSeEngine\debug.log (works frozen or not)


def _apply_log_level(verbose: int) -> None:
    """Keep debug.log always on at INFO; the verbose setting adds DEBUG."""
    global _file_log_handler
    root_logger = logging.getLogger()
    if _file_log_handler:
        root_logger.removeHandler(_file_log_handler)
        _file_log_handler.close()
    level = logging.DEBUG if verbose else logging.INFO
    _file_log_handler = logging.FileHandler(_LOG_PATH, encoding='utf-8')
    _file_log_handler.setLevel(level)
    _file_log_handler.setFormatter(logging.Formatter(
        '%(asctime)s %(levelname)-8s %(name)s: %(message)s'))
    root_logger.addHandler(_file_log_handler)
    root_logger.setLevel(level)
    if verbose:
        log.info('Verbose logging enabled → %s', _LOG_PATH)

DOC_TYPE_OPTIONS = [
    'docket', 'case_event', 'hearing_notice', 'hearing_audio', 'hearing_transcript',
    'motion_filed', 'motion_received', 'discovery_served', 'discovery_received',
    'discovery_response', 'discovery_production', 'order', 'exhibit',
    'email_inbound', 'email_outbound', 'letter_inbound', 'letter_outbound',
    'financial_plaintiff_tax', 'financial_plaintiff_w2', 'financial_plaintiff_bank',
    'financial_plaintiff_paystub', 'financial_plaintiff_other',
    'financial_defendant_tax', 'financial_defendant_w2', 'financial_defendant_bank',
    'financial_defendant_paystub', 'financial_defendant_other',
    'public_record', 'draft', 'note', 'unknown',
]

# Plain-English labels for the "What is this?" dropdown
DOC_TYPE_LABELS = {
    'docket':                    'Court Docket / Register of Actions',
    'case_event':                'Case Event / Court Filing',
    'hearing_notice':            'Hearing Notice / Calendar Entry',
    'hearing_audio':             'Hearing Recording (Audio File)',
    'hearing_transcript':        'Hearing Transcript',
    'motion_filed':              'Motion Filed BY US',
    'motion_received':           'Motion Filed AGAINST US',
    'discovery_served':          'Discovery WE Sent',
    'discovery_received':        'Discovery WE Received',
    'discovery_response':        'Discovery Response',
    'discovery_production':      'Document Production (Bates)',
    'order':                     'Court Order / Judgment / Decree',
    'exhibit':                   'Exhibit / Affidavit / Sworn Statement',
    'email_inbound':             'Email - Received',
    'email_outbound':            'Email - Sent',
    'letter_inbound':            'Letter / Mail - Received',
    'letter_outbound':           'Letter / Mail - Sent',
    'financial_plaintiff_tax':   'Tax Return - Plaintiff',
    'financial_plaintiff_w2':    'W2 / Wages - Plaintiff',
    'financial_plaintiff_bank':  'Bank Statement - Plaintiff',
    'financial_plaintiff_paystub': 'Pay Stub - Plaintiff',
    'financial_plaintiff_other': 'Other Financial - Plaintiff',
    'financial_defendant_tax':   'Tax Return - Defendant',
    'financial_defendant_w2':    'W2 / Wages - Defendant',
    'financial_defendant_bank':  'Bank Statement - Defendant',
    'financial_defendant_paystub': 'Pay Stub - Defendant',
    'financial_defendant_other': 'Other Financial - Defendant',
    'public_record':             'Public Record / PACER',
    'draft':                     'Draft Document',
    'note':                      'Notes / Misc',
    'unknown':                   '-- Skip for Now --',
}
# Reverse map: label → key
DOC_TYPE_FROM_LABEL = {v: k for k, v in DOC_TYPE_LABELS.items()}


# ---------------------------------------------------------------------------
# Log handler that emits to the GUI log pane
# ---------------------------------------------------------------------------

class _QtLogHandler(logging.Handler, QObject):
    message = Signal(str)

    def __init__(self):
        logging.Handler.__init__(self)
        QObject.__init__(self)

    def emit(self, record: logging.LogRecord) -> None:
        self.message.emit(self.format(record))


# ---------------------------------------------------------------------------
# Scrape worker QThread
# ---------------------------------------------------------------------------

class ScrapeWorker(QThread):
    log_line   = Signal(str)
    progress   = Signal(int, int)        # done, total
    case_saved = Signal(object)          # CaseRecord
    captcha_needed = Signal()            # emitted to pause the thread
    finished_run   = Signal(int, int)    # run_id, changes_found
    error      = Signal(str)

    def __init__(self, search: models.SavedSearch, settings: models.Settings, parent=None,
                 mode: str = "scrape", dest_folder: str = ""):
        super().__init__(parent)
        self.search = search
        self.settings = settings
        self.mode = mode                  # "scrape" | "print" (docket PDFs only)
        self.dest_folder = dest_folder    # print mode: where the PDFs land
        self._captcha_event = threading.Event()
        self._captcha_event.set()   # not waiting initially
        self._stop_flag = False

    def captcha_resolved(self):
        self._captcha_event.set()

    def stop(self):
        self._stop_flag = True
        self._captcha_event.set()   # unblock if waiting

    def run(self):
        def _log(msg):
            self.log_line.emit(msg)

        def _captcha():
            self._captcha_event.clear()
            self.captcha_needed.emit()
            self._captcha_event.wait()  # blocks until captcha_resolved() called
            if self._stop_flag:
                raise ScraperAborted("Stopped while waiting for CAPTCHA.")

        def _progress(done, total):
            self.progress.emit(done, total)

        def _case(record):
            self.case_saved.emit(record)

        scraper = Scraper(
            settings=self.settings,
            log_cb=_log,
            captcha_cb=_captcha,
            progress_cb=_progress,
            case_cb=_case,
            stop_flag=lambda: self._stop_flag,
        )
        try:
            if self.mode == "print":
                scraper.run_docket_print(self.search, self.dest_folder)
                self.finished_run.emit(-1, 0)   # run_id < 0 = docket-print run
                return
            run_id = scraper.run_search(self.search)
            runs = db.get_runs(self.search.id)
            run = next((r for r in runs if r.id == run_id), None)
            changes = run.changes_found if run else 0
            self.finished_run.emit(run_id, changes)

            # Send notifications if there are changes and baseline exists
            if changes > 0 and db.has_baseline(self.search.id):
                change_records = db.get_changes(run_id=run_id)
                try:
                    notify.send_notification(self.settings, change_records)
                except Exception as exc:
                    self.log_line.emit(f"Notification error: {exc}")
        except ScraperAborted:
            self.error.emit("Run stopped by user.")
        except Exception as exc:
            logging.getLogger(RUN_LOGGER_NAME).exception("ScrapeWorker run failed")
            self.error.emit(str(exc))


# ---------------------------------------------------------------------------
# Thumbnail loader (background — avoids freezing main thread on large PDFs)
# ---------------------------------------------------------------------------

class _ThumbWorker(QThread):
    done = Signal(bytes)

    def __init__(self, source_path: str, parent=None):
        super().__init__(parent)
        self._path = source_path

    def run(self):
        try:
            from app.intake import get_thumbnail
            thumb = get_thumbnail(self._path)
        except Exception:
            thumb = b''
        self.done.emit(thumb)


# ---------------------------------------------------------------------------
# Intake worker QThread
# ---------------------------------------------------------------------------

class StepWorker(QThread):
    """Runs any app.steps.Step off the UI thread. The only worker new features need."""
    progress  = Signal(str, object, object)  # label, done, total (object avoids 32-bit int overflow)
    log_line  = Signal(str)
    finished  = Signal(object)               # StepResult
    cancelled = Signal()
    error     = Signal(str)

    def __init__(self, step: Step, parent=None):
        super().__init__(parent)
        self.step  = step
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def run(self):
        ctx = StepContext(progress=lambda lbl, d, t: self.progress.emit(lbl, d, t),
                          log=self.log_line.emit, should_stop=self._stop.is_set)
        try:
            result = self.step.run(ctx)
        except Exception as exc:
            log.exception("%s step failed", self.step.name)
            self.error.emit(str(exc))
            return
        if result.status == CANCELLED:
            self.cancelled.emit()
        else:
            self.finished.emit(result)


class ScanWorker(QThread):
    """Runs scan_folder in background, emitting each item as it's analyzed."""
    progress   = Signal(int, int)    # done, total
    item_ready = Signal(object)      # IntakeItem — emitted per file
    finished   = Signal(list)        # all IntakeItems when done
    cancelled  = Signal()
    error      = Signal(str)

    def __init__(self, folder: str, settings: models.Settings, parent=None):
        super().__init__(parent)
        self.folder    = folder
        self.settings  = settings
        self._stop     = threading.Event()

    def stop(self):
        self._stop.set()

    def run(self):
        from app.intake import scan_folder
        try:
            items = scan_folder(
                self.folder, self.settings,
                progress_cb=lambda d, t: self.progress.emit(d, t),
                item_cb=lambda item: self.item_ready.emit(item),
                stop_event=self._stop,
            )
            if self._stop.is_set():
                self.cancelled.emit()
            else:
                self.finished.emit(items)
        except Exception as exc:
            self.error.emit(str(exc))


class IntakeWorker(QThread):
    finished = Signal(list)
    error    = Signal(str)

    def __init__(self, items: list, settings: models.Settings,
                 review_fallback: str = '', parent=None):
        super().__init__(parent)
        self.items           = items
        self.settings        = settings
        self.review_fallback = review_fallback

    def run(self):
        from app.intake import execute_intake
        try:
            results = execute_intake(
                self.items, ocr=False,   # normalize already OCR'd everything
                review_fallback=self.review_fallback,
                settings=self.settings,
            )
            self.finished.emit(results)
        except Exception as exc:
            self.error.emit(str(exc))


# ---------------------------------------------------------------------------
# Gmail workers
# ---------------------------------------------------------------------------

class GmailAuthWorker(QThread):
    finished = Signal(str)
    error    = Signal(str)

    def __init__(self, credentials_path: str, parent=None):
        super().__init__(parent)
        self.credentials_path = credentials_path
        self._stop = threading.Event()

    def stop(self): self._stop.set()

    def run(self):
        try:
            from app.gmail_intake import get_service, get_user_email
            svc   = get_service(self.credentials_path)
            email = get_user_email(svc)
            self.finished.emit(email)
        except Exception as exc:
            self.error.emit(str(exc))


class GmailSearchWorker(QThread):
    progress     = Signal(int, int)
    result_ready = Signal(dict)
    finished     = Signal(int)
    cancelled    = Signal()
    error        = Signal(str)

    def __init__(self, credentials_path: str, query: str,
                 max_results: int = 0, parent=None):
        super().__init__(parent)
        self.credentials_path = credentials_path
        self.query            = query
        self.max_results      = max_results
        self._stop            = threading.Event()

    def stop(self): self._stop.set()

    def run(self):
        try:
            from app.gmail_intake import get_service, search_messages, fetch_message_meta
            svc   = get_service(self.credentials_path)
            msgs  = search_messages(svc, self.query, self.max_results)
            total = len(msgs)
            for i, m in enumerate(msgs):
                if self._stop.is_set():
                    self.cancelled.emit()
                    return
                meta = fetch_message_meta(svc, m['id'])
                self.result_ready.emit(meta)
                self.progress.emit(i + 1, total)
            self.finished.emit(total)
        except Exception as exc:
            self.error.emit(str(exc))


class GmailImportWorker(QThread):
    progress  = Signal(int, int, str)
    finished  = Signal(list)
    cancelled = Signal()
    error     = Signal(str)

    def __init__(self, credentials_path: str, msg_ids: list,
                 normalized_dir: str, user_email: str, parent=None):
        super().__init__(parent)
        self.credentials_path = credentials_path
        self.msg_ids          = msg_ids
        self.normalized_dir   = Path(normalized_dir)
        self.user_email       = user_email
        self._stop            = threading.Event()

    def stop(self): self._stop.set()

    def run(self):
        try:
            from app.gmail_intake import get_service, import_message
            svc     = get_service(self.credentials_path)
            results = []
            total   = len(self.msg_ids)
            for i, msg_id in enumerate(self.msg_ids):
                if self._stop.is_set():
                    self.cancelled.emit()
                    return
                def _cb(s, _i=i):
                    self.progress.emit(_i + 1, total, s)
                try:
                    saved, meta = import_message(
                        svc, msg_id, self.normalized_dir,
                        self.user_email, progress_cb=_cb)
                    db.save_gmail_import(meta)
                    results.append({'msg_id': msg_id, 'paths': [str(p) for p in saved],
                                    'meta': meta, 'ok': True})
                except Exception as exc:
                    log.error('Gmail import %s: %s', msg_id, exc)
                    results.append({'msg_id': msg_id, 'paths': [], 'ok': False,
                                    'error': str(exc)})
                self.progress.emit(i + 1, total, f'Imported {i+1}/{total}')
            self.finished.emit(results)
        except Exception as exc:
            self.error.emit(str(exc))


class GmailSearchAndImportWorker(QThread):
    """Pipelines search + import: imports each new message as IDs are found."""
    progress    = Signal(int, int, str)
    msg_found   = Signal(dict)
    finished    = Signal(int, int)
    cancelled   = Signal()
    error       = Signal(str)

    def __init__(self, credentials_path: str, query: str,
                 normalized_dir: str, user_email: str,
                 max_results: int = 0, parent=None):
        super().__init__(parent)
        self.credentials_path = credentials_path
        self.query            = query
        self.normalized_dir   = Path(normalized_dir)
        self.user_email       = user_email
        self.max_results      = max_results
        self._stop            = threading.Event()

    def stop(self): self._stop.set()

    def run(self):
        try:
            from app.gmail_intake import (get_service, import_message,
                                           fetch_message_meta, build_query)
            from googleapiclient.errors import HttpError
            svc       = get_service(self.credentials_path)
            imported  = 0
            skipped   = 0
            found     = 0
            page_token = None

            while True:
                kwargs: dict = {'userId': 'me', 'maxResults': 100}
                if self.query:
                    kwargs['q'] = self.query
                if page_token:
                    kwargs['pageToken'] = page_token
                resp  = svc.users().messages().list(**kwargs).execute()
                batch = resp.get('messages', [])
                found += len(batch)

                for msg_ref in batch:
                    if self._stop.is_set():
                        self.cancelled.emit()
                        return
                    msg_id = msg_ref['id']
                    if db.has_gmail_import(msg_id):
                        skipped += 1
                        # Still emit metadata so table shows it as Imported
                        try:
                            meta = fetch_message_meta(svc, msg_id)
                            meta['status'] = 'skipped'
                            self.msg_found.emit(meta)
                        except Exception:
                            pass
                        continue

                    self.progress.emit(imported, found,
                                       f'Importing… {imported} done, {found} found so far')
                    try:
                        saved, meta = import_message(
                            svc, msg_id, self.normalized_dir, self.user_email,
                            progress_cb=lambda s: self.progress.emit(
                                imported, found, s))
                        db.save_gmail_import(meta)
                        meta['status'] = 'imported'
                        self.msg_found.emit(meta)
                        imported += 1
                    except Exception as exc:
                        log.error('Search+import %s: %s', msg_id, exc)

                page_token = resp.get('nextPageToken')
                if not page_token or not batch:
                    break
                if self.max_results and found >= self.max_results:
                    break

            self.finished.emit(imported, skipped)
        except Exception as exc:
            self.error.emit(str(exc))


# ---------------------------------------------------------------------------
# Table models
# ---------------------------------------------------------------------------

class CaseTableModel(QAbstractTableModel):
    HEADERS = ["Case Number", "Style", "Type", "Status", "Filed", "Location", "Judge", "First Seen"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: List[models.CaseRecord] = []

    def load(self, records: List[models.CaseRecord]):
        self.beginResetModel()
        self._rows = records
        self.endResetModel()

    def append(self, record: models.CaseRecord):
        # Update existing or append
        for i, r in enumerate(self._rows):
            if r.case_number == record.case_number and r.search_id == record.search_id:
                self._rows[i] = record
                self.dataChanged.emit(self.index(i, 0), self.index(i, len(self.HEADERS) - 1))
                return
        self.beginInsertRows(QModelIndex(), len(self._rows), len(self._rows))
        self._rows.append(record)
        self.endInsertRows()

    def rowCount(self, parent=QModelIndex()):
        return len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.HEADERS[section]
        return None

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r = self._rows[index.row()]
        col = index.column()
        if role == Qt.DisplayRole:
            return [
                r.case_number, r.style, r.case_type, r.status,
                r.filed_date, r.location, r.judge, r.first_seen_at[:10],
            ][col]
        if role == Qt.UserRole:
            return r
        return None


class ChangesTableModel(QAbstractTableModel):
    HEADERS = ["Run", "Case Number", "Change Type", "Before", "After", "Detected At"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: List[models.ChangeRecord] = []

    def load(self, records: List[models.ChangeRecord]):
        self.beginResetModel()
        self._rows = records
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.HEADERS[section]
        return None

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r = self._rows[index.row()]
        col = index.column()
        if role == Qt.DisplayRole:
            return [
                str(r.run_id), r.case_number, r.change_type,
                r.old_value or "", r.new_value or "", r.detected_at,
            ][col]
        if role in (Qt.BackgroundRole, Qt.ForegroundRole) and col == 2:
            tier = {"new": "success", "removed": "danger"}.get(r.change_type, "warning")
            return theme.color(f"{tier}-surface" if role == Qt.BackgroundRole else tier)
        return None


# ---------------------------------------------------------------------------
# CAPTCHA dialog
# ---------------------------------------------------------------------------

class CaptchaDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("CAPTCHA Required")
        self.setModal(True)
        layout = QVBoxLayout(self)
        icon_label = QLabel("[CAPTCHA]")
        icon_label.setAlignment(Qt.AlignCenter)
        theme.role(icon_label, "title")
        layout.addWidget(icon_label)
        layout.addWidget(QLabel(
            "<b>CAPTCHA detected in the browser.</b><br><br>"
            "Please solve it in the Edge window, then click <b>Done</b> below.<br>"
            "The scraper will continue automatically after you confirm.",
            wordWrap=True,
        ))
        btns = QDialogButtonBox(QDialogButtonBox.Ok)
        btns.button(QDialogButtonBox.Ok).setText("Done - CAPTCHA Solved")
        btns.accepted.connect(self.accept)
        layout.addWidget(btns)
        self.setMinimumWidth(380)


# ---------------------------------------------------------------------------
# Review Queue Dialog
# ---------------------------------------------------------------------------

class ReviewQueueDialog(QDialog):
    """Shows all IntakeItems for user review before copying files."""

    # Column indices
    COL_FILE        = 0
    COL_DATE        = 1
    COL_CASE        = 2
    COL_DOC_TYPE    = 3
    COL_PARTY       = 4
    COL_ACCOUNT     = 5
    COL_DEST_NAME   = 6
    COL_DEST_FOLDER = 7
    COL_CONFIDENCE  = 8
    COL_NOTES       = 9
    COL_ACTION      = 10

    HEADERS = [
        "File", "Date", "Case #", "Doc Type", "Party",
        "Account", "Proposed Name", "Proposed Folder",
        "Confidence", "Notes", "Action",
    ]

    def __init__(self, items: list, settings: models.Settings, parent=None):
        super().__init__(parent)
        self.items = items
        self.settings = settings
        self._worker: Optional[IntakeWorker] = None

        self.setWindowTitle(f"Review Queue — {len(items)} files")
        self.setMinimumSize(1200, 600)
        self.resize(1400, 700)

        layout = QVBoxLayout(self)

        # Summary label
        high   = sum(1 for i in items if i.confidence == 'high')
        medium = sum(1 for i in items if i.confidence == 'medium')
        low    = sum(1 for i in items if i.confidence == 'low')
        self.lbl_summary = QLabel(
            f"{len(items)} files found.  "
            f"High confidence: {high}  Medium: {medium}  Low: {low}  "
            f"— Review and correct before confirming."
        )
        theme.role(self.lbl_summary, "section")
        layout.addWidget(self.lbl_summary)

        # Filter row
        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Show:"))
        self.cb_filter = QComboBox()
        self.cb_filter.addItems(["All", "Needs Review", "High Confidence"])
        self.cb_filter.currentIndexChanged.connect(self._apply_filter)
        filter_row.addWidget(self.cb_filter)
        filter_row.addStretch()
        layout.addLayout(filter_row)

        # Table
        self.table = QTableWidget(len(items), len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(False)  # keep row order stable during editing
        layout.addWidget(self.table)

        self._populate_table()

        # Color legend
        legend = QHBoxLayout()
        for tier in ('high', 'medium', 'low'):
            legend.addWidget(theme.role(QLabel(_CONF_LABEL[tier]), f"tag-{tier}"))
        legend.addStretch()
        layout.addLayout(legend)

        # Progress bar (hidden until filing starts)
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        self.lbl_status = QLabel("")
        layout.addWidget(self.lbl_status)

        # Buttons
        btn_row = QHBoxLayout()
        self.btn_confirm = QPushButton("Confirm Selected (Copy Files)")
        theme.variant(self.btn_confirm, "primary")
        self.btn_confirm.clicked.connect(self._confirm)

        self.btn_skip_all = QPushButton("Skip All")
        self.btn_skip_all.clicked.connect(self._skip_all)

        self.btn_select_all = QPushButton("Select All")
        self.btn_select_all.clicked.connect(self._select_all_accept)

        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)

        btn_row.addWidget(self.btn_select_all)
        btn_row.addWidget(self.btn_skip_all)
        btn_row.addStretch()
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(self.btn_confirm)
        layout.addLayout(btn_row)

    def _populate_table(self):
        """Fill the table from self.items."""
        self.table.setRowCount(len(self.items))
        for row_idx, item in enumerate(self.items):
            # File (read-only, show just the filename)
            src_name = Path(item.source_path).name
            file_cell = QTableWidgetItem(src_name)
            file_cell.setToolTip(item.source_path)
            file_cell.setFlags(file_cell.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(row_idx, self.COL_FILE, file_cell)

            # Date
            self.table.setItem(row_idx, self.COL_DATE, QTableWidgetItem(item.detected_date))

            # Case #
            self.table.setItem(row_idx, self.COL_CASE, QTableWidgetItem(item.detected_case_no))

            # Doc Type — dropdown
            combo = QComboBox()
            combo.addItems(DOC_TYPE_OPTIONS)
            idx = combo.findText(item.doc_type)
            if idx >= 0:
                combo.setCurrentIndex(idx)
            combo.currentTextChanged.connect(lambda val, r=row_idx: self._on_type_changed(r, val))
            self.table.setCellWidget(row_idx, self.COL_DOC_TYPE, combo)

            # Party
            self.table.setItem(row_idx, self.COL_PARTY, QTableWidgetItem(item.party))

            # Account
            self.table.setItem(row_idx, self.COL_ACCOUNT, QTableWidgetItem(item.account_name))

            # Proposed Name
            self.table.setItem(row_idx, self.COL_DEST_NAME, QTableWidgetItem(item.proposed_name))

            # Proposed Folder
            folder_item = QTableWidgetItem(item.proposed_folder)
            folder_item.setToolTip(item.proposed_folder)
            self.table.setItem(row_idx, self.COL_DEST_FOLDER, folder_item)

            # Confidence (read-only)
            tier = item.confidence if item.confidence in _CONF_LABEL else 'low'
            conf_item = QTableWidgetItem(_CONF_LABEL[tier])
            conf_item.setFlags(conf_item.flags() & ~Qt.ItemIsEditable)
            conf_item.setBackground(theme.color(_CONF_TOKEN[tier] + '-surface'))
            conf_item.setForeground(theme.color(_CONF_TOKEN[tier]))
            self.table.setItem(row_idx, self.COL_CONFIDENCE, conf_item)

            # Notes (read-only)
            notes_item = QTableWidgetItem(item.notes)
            notes_item.setFlags(notes_item.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(row_idx, self.COL_NOTES, notes_item)

            # Action — checkbox-style ComboBox
            action_combo = QComboBox()
            action_combo.addItems(['accept', 'skip'])
            action_combo.setCurrentText(item.action)
            self.table.setCellWidget(row_idx, self.COL_ACTION, action_combo)

    def _on_type_changed(self, row_idx: int, new_type: str) -> None:
        """When doc type changes, update the proposed folder."""
        item = self.items[row_idx]
        item.doc_type = new_type
        account = ''
        account_cell = self.table.item(row_idx, self.COL_ACCOUNT)
        if account_cell:
            account = account_cell.text()
        if self.settings.base_folder and self.settings.primary_case_no:
            from app import filestore
            case_root = filestore.get_case_root(
                self.settings.base_folder, self.settings.primary_case_no
            )
            dest_dir = filestore.get_dest_folder(case_root, new_type, account)
            folder_item = self.table.item(row_idx, self.COL_DEST_FOLDER)
            if folder_item:
                folder_item.setText(str(dest_dir))

    def _apply_filter(self, idx: int) -> None:
        mode = self.cb_filter.currentText()
        for row_idx, item in enumerate(self.items):
            hidden = False
            if mode == 'Needs Review' and not item.needs_review:
                hidden = True
            elif mode == 'High Confidence' and item.confidence != 'high':
                hidden = True
            self.table.setRowHidden(row_idx, hidden)

    def _skip_all(self) -> None:
        for row_idx in range(len(self.items)):
            combo = self.table.cellWidget(row_idx, self.COL_ACTION)
            if combo:
                combo.setCurrentText('skip')

    def _select_all_accept(self) -> None:
        for row_idx in range(len(self.items)):
            combo = self.table.cellWidget(row_idx, self.COL_ACTION)
            if combo:
                combo.setCurrentText('accept')

    def _read_table_back(self) -> None:
        """Sync table edits back into self.items before executing."""
        for row_idx, item in enumerate(self.items):
            def _text(col):
                cell = self.table.item(row_idx, col)
                return cell.text() if cell else ''

            item.detected_date  = _text(self.COL_DATE)
            item.detected_case_no = _text(self.COL_CASE)
            type_combo = self.table.cellWidget(row_idx, self.COL_DOC_TYPE)
            if type_combo:
                item.doc_type = type_combo.currentText()
            item.party          = _text(self.COL_PARTY)
            item.account_name   = _text(self.COL_ACCOUNT)
            item.proposed_name  = _text(self.COL_DEST_NAME)
            item.proposed_folder = _text(self.COL_DEST_FOLDER)
            action_combo = self.table.cellWidget(row_idx, self.COL_ACTION)
            if action_combo:
                item.action = action_combo.currentText()

            # Rebuild proposed_name if date or case changed
            if item.proposed_name and item.detected_date:
                from app import filestore
                src = Path(item.source_path)
                desc_cell = self.table.item(row_idx, self.COL_DEST_NAME)
                # Keep user's name if they typed one, otherwise rebuild
                if not desc_cell or not desc_cell.text():
                    item.proposed_name = filestore.build_filename(
                        item.detected_date,
                        item.detected_case_no or self.settings.primary_case_no,
                        Path(item.source_path).stem,
                        src.suffix.lstrip('.'),
                    )

            # Flag bank statements without account name
            if 'bank' in item.doc_type and not item.account_name:
                item.notes = (item.notes or '') + '; account name required'
                item.action = 'skip'  # force skip until account name filled

    def _confirm(self) -> None:
        self._read_table_back()

        # Check for bank statements without account names
        missing_account = [
            item for item in self.items
            if item.action == 'accept' and 'bank' in item.doc_type and not item.account_name
        ]
        if missing_account:
            QMessageBox.warning(
                self, "Account Name Required",
                f"{len(missing_account)} bank statement(s) have no account name.\n"
                "Fill in the Account column or set action to 'skip'."
            )
            return

        accepted = [i for i in self.items if i.action == 'accept']
        if not accepted:
            QMessageBox.information(self, "Nothing to do", "No files are set to 'accept'.")
            return

        reply = QMessageBox.question(
            self, "Confirm File Copy",
            f"Copy {len(accepted)} file(s) to their proposed destinations?\n\n"
            "Original files will NOT be moved or deleted.",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        self.btn_confirm.setEnabled(False)
        self.btn_skip_all.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, 0)  # indeterminate
        self.lbl_status.setText(f"Copying {len(accepted)} files...")

        self._worker = IntakeWorker(accepted, self.settings,
                                    review_fallback=self.settings.base_folder or '',
                                    parent=self)
        self._worker.finished.connect(self._on_copy_done)
        self._worker.error.connect(self._on_copy_error)
        self._worker.start()

    def _on_copy_done(self, results: list) -> None:
        self.progress_bar.setVisible(False)
        ok     = [r for r in results if len(r) > 2 and r[2] == 'ok']
        review = [r for r in results if len(r) > 2 and r[2] == 'review']
        errs   = [r for r in results if len(r) > 2 and r[2] == 'error']
        msg = (f'Done. {len(ok)} file(s) copied to folders.\n'
               f'{len(review)} sent to _Review/ (type unconfirmed).\n'
               f'{len(errs)} error(s).')
        if errs:
            msg += '\n' + '\n'.join(r[1] for r in errs[:5])
        self.lbl_status.setText(msg)
        QMessageBox.information(self, "Intake Complete", msg)
        self.accept()

    def _on_copy_error(self, err: str) -> None:
        self.progress_bar.setVisible(False)
        self.btn_confirm.setEnabled(True)
        self.btn_skip_all.setEnabled(True)
        QMessageBox.critical(self, "Intake Error", err)


# ---------------------------------------------------------------------------
# Grouped Review Dialog  (replaces flat-table ReviewQueueDialog)
# ---------------------------------------------------------------------------

class GroupedReviewDialog(QDialog):
    """
    Two-panel grouped review:
      Left  — list of document groups (type + count)
      Right — thumbnail + targeted questions + file checklist for selected group
    """

    PARTY_OPTIONS = ['', 'Plaintiff', 'Defendant', 'Court', 'OC', 'Unknown']

    def __init__(self, groups: list, settings: models.Settings, parent=None):
        super().__init__(parent)
        self.groups   = groups   # List[FileGroup]
        self.settings = settings
        self._worker: Optional[IntakeWorker] = None

        total = sum(len(g.items) for g in groups)
        self.setWindowTitle(f'Review & Organize — {len(groups)} groups, {total} files')
        self.setMinimumSize(1300, 700)
        self.resize(1500, 800)

        root = QVBoxLayout(self)

        # ── header ──────────────────────────────────────────────────────────
        hdr = QLabel(
            f'<b>{total} files found in {len(groups)} groups.</b>  '
            'Click a group on the left, confirm the fields, apply to group, then confirm all.'
        )
        root.addWidget(hdr)

        # ── main splitter ────────────────────────────────────────────────────
        splitter = QSplitter(Qt.Horizontal)
        root.addWidget(splitter, 1)

        # LEFT — group list
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 4, 0)
        left_layout.addWidget(QLabel('<b>Document Groups</b>'))
        self.group_list = QListWidget()
        self.group_list.setMinimumWidth(280)
        self.group_list.currentRowChanged.connect(self._on_group_selected)
        left_layout.addWidget(self.group_list)
        splitter.addWidget(left)

        # RIGHT — detail panel
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(4, 0, 0, 0)
        splitter.addWidget(right)
        splitter.setSizes([300, 1000])

        # Thumbnail (click to enlarge) + Open File button
        self._thumb_bytes: bytes = b''
        thumb_col = QVBoxLayout()
        self.lbl_thumb = QLabel()
        self.lbl_thumb.setFixedSize(300, 400)
        self.lbl_thumb.setAlignment(Qt.AlignCenter)
        theme.role(self.lbl_thumb, "thumb")
        self.lbl_thumb.setText('Select a group\nto see preview')
        self.lbl_thumb.setToolTip('Click to view full size')
        self.lbl_thumb.mousePressEvent = self._thumb_clicked
        thumb_col.addWidget(self.lbl_thumb)
        btn_open = QPushButton('Open File')
        btn_open.setToolTip('Open representative file in default application')
        btn_open.clicked.connect(self._open_rep_file)
        thumb_col.addWidget(btn_open)
        thumb_col.addStretch()
        thumb_and_form = QHBoxLayout()
        thumb_and_form.addLayout(thumb_col)

        # Group form
        form_widget = QWidget()
        form = QFormLayout(form_widget)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        self.lbl_group_name = QLabel('')
        theme.role(self.lbl_group_name, "section")
        form.addRow('Group:', self.lbl_group_name)

        self.lbl_file_count = QLabel('')
        form.addRow('Files:', self.lbl_file_count)

        self.cb_doc_type = QComboBox()
        self.cb_doc_type.addItems(list(DOC_TYPE_LABELS.values()))
        form.addRow('Document Type:', self.cb_doc_type)

        self.cb_party = QComboBox()
        self.cb_party.addItems(self.PARTY_OPTIONS)
        form.addRow('Whose document:', self.cb_party)

        self.le_account = QLineEdit(placeholderText='e.g. WellsFargo-Checking-1234 (bank stmts only)')
        form.addRow('Account Name:', self.le_account)

        self.le_date_override = QLineEdit(placeholderText='YYYY-MM-DD  (override date for whole group)')
        form.addRow('Date override:', self.le_date_override)

        self.le_notes = QLineEdit(placeholderText='Notes (optional)')
        form.addRow('Notes:', self.le_notes)

        # Page text preview
        self.lbl_page_text = QLabel('')
        self.lbl_page_text.setWordWrap(True)
        theme.role(self.lbl_page_text, "mono")
        self.lbl_page_text.setMaximumHeight(80)
        form.addRow('Page text:', self.lbl_page_text)

        apply_row = QHBoxLayout()
        self.btn_apply_group = QPushButton('Apply to Entire Group')
        theme.variant(self.btn_apply_group, "primary", "sm")
        self.btn_apply_group.clicked.connect(self._apply_to_group)
        self.btn_apply_checked = QPushButton('Apply to Checked Files')
        self.btn_apply_checked.clicked.connect(self._apply_to_checked)
        apply_row.addWidget(self.btn_apply_group)
        apply_row.addWidget(self.btn_apply_checked)
        apply_row.addStretch()
        form.addRow('', apply_row)

        thumb_and_form.addWidget(form_widget, 1)
        right_layout.addLayout(thumb_and_form)

        # File checklist
        right_layout.addWidget(QLabel('<b>Files in this group</b> (uncheck to skip individual files):'))
        self.file_table = QTableWidget(0, 5)
        self.file_table.setHorizontalHeaderLabels(['✓', 'Filename', 'Detected Date', 'Notes', 'Proposed Name'])
        self.file_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.file_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.file_table.setAlternatingRowColors(True)
        self.file_table.setMaximumHeight(220)
        right_layout.addWidget(self.file_table)

        # ── bottom bar ───────────────────────────────────────────────────────
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        root.addWidget(self.progress_bar)

        self.lbl_status = QLabel('')
        root.addWidget(self.lbl_status)

        btn_row = QHBoxLayout()
        self.btn_mark_all = QPushButton('Mark All Groups Done')
        self.btn_mark_all.clicked.connect(self._mark_all_done)
        btn_accept_all = QPushButton('Accept All Suggestions')
        btn_accept_all.setToolTip(
            'Apply each group\'s detected doc type, party, and folder to all its files\n'
            'and mark every group confirmed — skips manual review.')
        btn_accept_all.clicked.connect(self._accept_all_suggestions)
        self.btn_confirm = QPushButton('Confirm All && Organize Files')
        theme.variant(self.btn_confirm, "primary")
        self.btn_confirm.clicked.connect(self._confirm)
        btn_cancel = QPushButton('Cancel')
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_mark_all)
        btn_row.addWidget(btn_accept_all)
        btn_row.addStretch()
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(self.btn_confirm)
        root.addLayout(btn_row)

        self._populate_group_list()
        self._current_group_idx  = -1
        self._current_source_path: str = ''

    # ── Group list ──────────────────────────────────────────────────────────

    def _populate_group_list(self):
        self.group_list.clear()
        for g in self.groups:
            needs = sum(1 for i in g.items if i.needs_review)
            icon  = '✓' if g.confirmed else ('⚠' if needs else '○')
            label = f'{icon}  {g.label}  ({len(g.items)} files)'
            item  = QListWidgetItem(label)
            if not g.confirmed and needs:
                item.setForeground(theme.color('danger'))
            elif g.confirmed:
                item.setForeground(theme.color('success'))
            self.group_list.addItem(item)

    def _on_group_selected(self, idx: int):
        if idx < 0 or idx >= len(self.groups):
            return
        self._current_group_idx = idx
        group = self.groups[idx]

        self.lbl_group_name.setText(group.label)
        self.lbl_file_count.setText(str(len(group.items)))

        # Set form from group — convert raw key to plain-English label
        dt_label = DOC_TYPE_LABELS.get(group.doc_type, group.doc_type)
        dt_idx = self.cb_doc_type.findText(dt_label)
        self.cb_doc_type.setCurrentIndex(dt_idx if dt_idx >= 0 else 0)
        p_idx = self.cb_party.findText(group.party)
        self.cb_party.setCurrentIndex(p_idx if p_idx >= 0 else 0)
        self.le_account.setText(group.account_name)
        self.le_date_override.setText('')
        self.le_notes.setText('')

        # Show thumbnail + page text from representative file
        rep = group.items[0] if group.items else None
        if rep:
            self._current_source_path = rep.source_path
            # Generate thumbnail on demand
            if not rep.thumbnail:
                try:
                    from app.intake import get_thumbnail
                    rep.thumbnail = get_thumbnail(rep.source_path)
                except Exception:
                    pass
            self._show_thumbnail(rep.thumbnail)
            text_preview = (rep.page_text or '')[:300].strip()
            self.lbl_page_text.setText(text_preview or '(no text extracted)')
        else:
            self.lbl_thumb.setText('No preview')
            self.lbl_page_text.setText('')

        # Populate file checklist
        self._populate_file_table(group)

    def _show_thumbnail(self, png_bytes: bytes):
        self._thumb_bytes = png_bytes or b''
        if not png_bytes:
            self.lbl_thumb.setText('No preview\navailable')
            return
        try:
            from PySide6.QtGui import QPixmap
            pix = QPixmap()
            pix.loadFromData(png_bytes, 'PNG')
            self.lbl_thumb.setPixmap(
                pix.scaled(300, 400, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )
        except Exception:
            self.lbl_thumb.setText('Preview\nunavailable')

    def _thumb_clicked(self, event=None):
        if not self._thumb_bytes:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle('Document Preview')
        dlg.setModal(False)
        lay = QVBoxLayout(dlg)
        lbl = QLabel()
        lbl.setAlignment(Qt.AlignCenter)
        from PySide6.QtGui import QPixmap
        pix = QPixmap()
        pix.loadFromData(self._thumb_bytes, 'PNG')
        screen = self.screen().availableGeometry()
        max_h = int(screen.height() * 0.85)
        max_w = int(screen.width() * 0.85)
        lbl.setPixmap(pix.scaled(max_w, max_h, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        lay.addWidget(lbl)
        close_btn = QPushButton('Close')
        close_btn.clicked.connect(dlg.accept)
        lay.addWidget(close_btn)
        dlg.adjustSize()
        dlg.show()

    def _populate_file_table(self, group):
        from app.models import FileGroup
        self.file_table.setRowCount(len(group.items))
        for r, item in enumerate(group.items):
            # Checkbox
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            chk.setCheckState(Qt.Checked if item.action == 'accept' else Qt.Unchecked)
            self.file_table.setItem(r, 0, chk)
            # Filename
            fn = QTableWidgetItem(Path(item.source_path).name)
            fn.setToolTip(item.source_path)
            fn.setFlags(fn.flags() & ~Qt.ItemIsEditable)
            self.file_table.setItem(r, 1, fn)
            # Date (editable)
            self.file_table.setItem(r, 2, QTableWidgetItem(item.detected_date))
            # Notes (read-only)
            notes = QTableWidgetItem(item.notes)
            notes.setFlags(notes.flags() & ~Qt.ItemIsEditable)
            self.file_table.setItem(r, 3, notes)
            # Proposed name
            self.file_table.setItem(r, 4, QTableWidgetItem(item.proposed_name))

    def _open_rep_file(self):
        if self._current_source_path and Path(self._current_source_path).exists():
            import os
            os.startfile(str(self._current_source_path))

    # ── Apply logic ─────────────────────────────────────────────────────────

    def _apply_to_group(self):
        if self._current_group_idx < 0:
            return
        group = self.groups[self._current_group_idx]
        self._apply_form_to_items(group.items, check_all=True)
        group.confirmed = True
        self._populate_group_list()
        self.group_list.setCurrentRow(self._current_group_idx)
        self.lbl_status.setText(f'Applied to {len(group.items)} files in "{group.label}"')

    def _apply_to_checked(self):
        if self._current_group_idx < 0:
            return
        group = self.groups[self._current_group_idx]
        checked_items = [
            group.items[r]
            for r in range(self.file_table.rowCount())
            if self.file_table.item(r, 0) and
               self.file_table.item(r, 0).checkState() == Qt.Checked
        ]
        self._apply_form_to_items(checked_items, check_all=False)
        self.lbl_status.setText(f'Applied to {len(checked_items)} checked file(s)')

    def _apply_form_to_items(self, items: list, check_all: bool):
        from app import filestore as fs
        from app.intake import clean_desc
        dt_label     = self.cb_doc_type.currentText()
        doc_type     = DOC_TYPE_FROM_LABEL.get(dt_label, dt_label)
        party        = self.cb_party.currentText()
        account      = self.le_account.text().strip()
        date_override = self.le_date_override.text().strip()
        notes_extra  = self.le_notes.text().strip()

        for item in items:
            item.doc_type = doc_type
            item.party    = party
            if account:  # preserve auto-detected account when field is blank
                item.account_name = account
            if date_override:
                item.detected_date = date_override
            if notes_extra:
                item.notes = notes_extra
            if check_all:
                item.action = 'accept'

            # Flip financial party
            if party == 'Plaintiff' and item.doc_type.startswith('financial_defendant'):
                item.doc_type = item.doc_type.replace('financial_defendant', 'financial_plaintiff')
            elif party == 'Defendant' and item.doc_type.startswith('financial_plaintiff'):
                item.doc_type = item.doc_type.replace('financial_plaintiff', 'financial_defendant')

            # Rebuild proposed folder + name from original source stem (avoids double-formatting)
            if self.settings.base_folder and self.settings.primary_case_no:
                case_root = fs.get_case_root(
                    self.settings.base_folder, self.settings.primary_case_no
                )
                item.proposed_folder = str(fs.get_dest_folder(
                    case_root, item.doc_type, item.account_name))
                src = Path(item.source_path)
                item.proposed_name = fs.build_filename(
                    item.detected_date, item.detected_case_no or self.settings.primary_case_no,
                    clean_desc(src.stem),
                    src.suffix.lstrip('.'),
                )

        # Also update group metadata
        if self._current_group_idx >= 0:
            g = self.groups[self._current_group_idx]
            g.doc_type    = doc_type
            g.party       = party
            g.account_name = account

        # Refresh file table
        if self._current_group_idx >= 0:
            self._populate_file_table(self.groups[self._current_group_idx])

    def _mark_all_done(self):
        for g in self.groups:
            g.confirmed = True
        self._populate_group_list()

    def _accept_all_suggestions(self):
        """Apply each group's detected settings to all its items and mark confirmed."""
        from app import filestore as fs
        from app.intake import clean_desc
        total = 0
        for g in self.groups:
            case_root = (fs.get_case_root(self.settings.base_folder,
                                          self.settings.primary_case_no)
                         if self.settings.base_folder and self.settings.primary_case_no
                         else None)
            for item in g.items:
                item.doc_type     = g.doc_type
                item.party        = g.party
                item.account_name = item.account_name or g.account_name
                item.action       = 'accept'
                if case_root:
                    item.proposed_folder = str(fs.get_dest_folder(
                        case_root, item.doc_type, item.account_name))
                    src = Path(item.source_path)
                    item.proposed_name = fs.build_filename(
                        item.detected_date,
                        item.detected_case_no or self.settings.primary_case_no,
                        clean_desc(src.stem), src.suffix.lstrip('.'),
                    )
                total += 1
            g.confirmed = True
        self._populate_group_list()
        if self._current_group_idx >= 0:
            self._populate_file_table(self.groups[self._current_group_idx])
        self.lbl_status.setText(f'Accepted suggestions for {total} file(s) across {len(self.groups)} group(s).')

    # ── Sync checkboxes back before filing ──────────────────────────────────

    def _sync_file_table_to_items(self):
        if self._current_group_idx < 0:
            return
        group = self.groups[self._current_group_idx]
        for r, item in enumerate(group.items):
            chk = self.file_table.item(r, 0)
            if chk:
                item.action = 'accept' if chk.checkState() == Qt.Checked else 'skip'
            date_cell = self.file_table.item(r, 2)
            if date_cell:
                item.detected_date = date_cell.text().strip()

    # ── Confirm & execute ────────────────────────────────────────────────────

    def _confirm(self):
        self._sync_file_table_to_items()

        # Collect all accepted items across all groups
        all_items = [item for g in self.groups for item in g.items]
        accepted  = [i for i in all_items if i.action == 'accept']

        # Warn about files with no date and no proposed name
        no_dest = [i for i in accepted if not i.proposed_folder or not i.proposed_name]
        if no_dest:
            reply = QMessageBox.question(
                self, 'Missing Destinations',
                f'{len(no_dest)} file(s) have no destination folder set and will be skipped.\n'
                'Continue with the rest?',
                QMessageBox.Yes | QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return

        if not accepted:
            QMessageBox.information(self, 'Nothing to do', 'No files are accepted.')
            return

        reply = QMessageBox.question(
            self, 'Confirm Organize',
            f'Organize {len(accepted)} file(s) into the case folder structure?\n\n'
            'Files from 02_Normalized/ will be MOVED.\n'
            'Files from outside the case folder will be COPIED (originals untouched).',
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        self.btn_confirm.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, 0)
        self.lbl_status.setText(f'Organizing {len(accepted)} files...')

        review_fallback = self.settings.base_folder or ''
        self._worker = IntakeWorker(accepted, self.settings,
                                    review_fallback=review_fallback, parent=self)
        self._worker.finished.connect(self._on_done)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    def _on_done(self, results: list):
        self.progress_bar.setVisible(False)
        # results are (source, dest, category) 3-tuples
        ok      = [r for r in results if len(r) > 2 and r[2] == 'ok']
        review  = [r for r in results if len(r) > 2 and r[2] == 'review']
        skipped = [r for r in results if len(r) > 2 and r[2] == 'skip']
        errs    = [r for r in results if len(r) > 2 and r[2] == 'error']

        # Write intake comparison report
        report_path = None
        try:
            from app import filestore as _fs
            case_root   = _fs.get_case_root(
                self.settings.base_folder, self.settings.primary_case_no)
            report_path = _fs.write_intake_report(results, case_root)
        except Exception:
            pass

        msg = (f'Organized: {len(ok)} files.\n'
               f'Sent to _Review/: {len(review)}\n'
               f'Skipped: {len(skipped)}\n'
               f'Errors: {len(errs)}')
        if report_path:
            msg += f'\n\nReport saved to case folder:\n{report_path.name}'
        if errs:
            msg += '\n\nErrors:\n' + '\n'.join(r[1] for r in errs[:5])
        if len(ok) == 0 and len(review) == 0:
            msg += ('\n\nNO FILES WERE ORGANIZED.\n'
                    'Check that Document Folder and Primary Case No. are set in Settings,\n'
                    'then try Scan & Analyze again.')
        self.lbl_status.setText(msg.split('\n')[0])
        QMessageBox.information(self, 'Intake Complete', msg)
        self.accept()

    def _on_error(self, err: str):
        self.progress_bar.setVisible(False)
        self.btn_confirm.setEnabled(True)
        QMessageBox.critical(self, 'Intake Error', err)


# ---------------------------------------------------------------------------
# Intake tab
# ---------------------------------------------------------------------------

def _scrolling_layout(host: QWidget) -> QVBoxLayout:
    """Return a vertical layout for `host` whose content scrolls when the window is
    smaller than the content, instead of forcing the window's minimum size up (which
    hides controls on large Windows text sizes)."""
    inner = QWidget()
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setWidget(inner)
    host_lay = QVBoxLayout(host)
    host_lay.setContentsMargins(0, 0, 0, 0)
    host_lay.addWidget(scroll)
    return QVBoxLayout(inner)


class IntakeTab(QWidget):
    """
    Three-step intake pipeline:
      Step 1 — Normalize  (flatten, unzip, convert, OCR)
      Step 2 — Scan       (analyze first pages, check pattern library)
      Step 3 — Categorize (streaming Q&A + auto-apply patterns)
      Step 4 — Organize   (grouped review + copy to case structure)
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: list          = []
        self._scan_folder: str     = ''
        self._norm_folder: str     = ''
        self._norm_worker: Optional[StepWorker] = None
        self._scan_worker: Optional[ScanWorker]      = None
        self._norm_step_start: Optional[float] = None   # time.monotonic() at start of current step
        self._norm_step_total: int = 0                  # total for current step (to detect resets)
        self._n_auto   = 0
        self._n_review = 0

        # Pending Q&A — keyed by group_key so same type batches together
        # _pending_groups: {group_key: [IntakeItem, ...]}
        # _pending_order:  [group_key, ...] in arrival order (what to show next)
        # _answered:       {group_key: dict(doc_type, date, account, notes)}
        self._pending_groups: dict = {}
        self._pending_order: list  = []
        self._answered: dict       = {}
        self._current_group_key: str = ''

        outer = _scrolling_layout(self)

        # ── Header ───────────────────────────────────────────────────────────
        hdr = theme.role(QLabel('Document Intake'), "title")
        outer.addWidget(hdr)

        # ── Source folder ────────────────────────────────────────────────────
        fg = QGroupBox('Step 1 — Select Source Folder')
        fg_lay = QHBoxLayout(fg)
        self.le_folder = QComboBox()
        self.le_folder.setEditable(True)
        self.le_folder.setInsertPolicy(QComboBox.NoInsert)
        self.le_folder.lineEdit().setPlaceholderText('Folder containing the mess...')
        self.le_folder.setMinimumWidth(300)
        # Selecting from dropdown applies immediately; typing requires Enter/browse
        self.le_folder.activated.connect(
            lambda idx: self._set_source_folder(self.le_folder.itemText(idx)))
        fg_lay.addWidget(self.le_folder, 1)
        self.btn_pick = QPushButton('Browse...')
        self.btn_pick.clicked.connect(self._pick_folder)
        fg_lay.addWidget(self.btn_pick)
        outer.addWidget(fg)

        # ── NC Courts Forms & Local Rules ─────────────────────────────────────
        forms_box = QGroupBox('Reference — Download NC Courts Forms && Local Rules')
        forms_lay = QFormLayout(forms_box)
        forms_lay.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        # AOC statewide forms row
        aoc_row = QHBoxLayout()
        self.btn_forms = QPushButton('Download All AOC Forms')
        theme.variant(self.btn_forms, "secondary")
        self.btn_forms.setToolTip('nccourts.gov/documents/forms → Forms/AOC/')
        self.btn_forms.clicked.connect(self._download_forms)
        aoc_row.addWidget(self.btn_forms)
        aoc_row.addStretch()
        forms_lay.addRow('Statewide forms:', aoc_row)

        # Local rules row — county picker
        local_row = QHBoxLayout()
        self.cb_county = QComboBox()
        self.cb_county.addItem('All counties', '')
        for county_name in county_names():
            self.cb_county.addItem(county_name, county_name)
        self.cb_county.setMaximumWidth(160)
        local_row.addWidget(self.cb_county)
        self.btn_local_rules = QPushButton('Download Local Rules')
        theme.variant(self.btn_local_rules, "secondary")
        self.btn_local_rules.setToolTip('nccourts.gov/documents/local-rules-and-forms → Forms/Local Rules/')
        self.btn_local_rules.clicked.connect(self._download_local_rules)
        local_row.addWidget(self.btn_local_rules)
        local_row.addStretch()
        forms_lay.addRow('Local rules:', local_row)

        # Shared progress + cancel
        prog_row = QHBoxLayout()
        self.forms_progress = QProgressBar()
        self.forms_progress.setVisible(False)
        prog_row.addWidget(self.forms_progress, 1)
        self.btn_cancel_forms = QPushButton('Cancel')
        theme.variant(self.btn_cancel_forms, "danger-quiet")
        self.btn_cancel_forms.setVisible(False)
        self.btn_cancel_forms.clicked.connect(self._cancel_forms)
        prog_row.addWidget(self.btn_cancel_forms)
        forms_lay.addRow('', prog_row)

        self.lbl_forms_status = QLabel('')
        forms_lay.addRow('', self.lbl_forms_status)
        outer.addWidget(forms_box)
        self._forms_worker: Optional[StepWorker] = None

        # ── Normalize ────────────────────────────────────────────────────────
        ng = QGroupBox('Step 2 — Normalize  (unzip, convert to PDF, OCR)')
        ng_lay = QVBoxLayout(ng)
        norm_row = QHBoxLayout()
        self.btn_normalize = QPushButton('Normalize Folder')
        theme.variant(self.btn_normalize, "primary")
        self.btn_normalize.setEnabled(False)
        self.btn_normalize.clicked.connect(self._normalize)
        norm_row.addWidget(self.btn_normalize)
        self.norm_progress = QProgressBar()
        self.norm_progress.setVisible(False)
        norm_row.addWidget(self.norm_progress, 1)
        self.btn_cancel_norm = QPushButton('Cancel')
        theme.variant(self.btn_cancel_norm, "danger-quiet")
        self.btn_cancel_norm.setVisible(False)
        self.btn_cancel_norm.clicked.connect(self._cancel_normalize)
        norm_row.addWidget(self.btn_cancel_norm)
        ng_lay.addLayout(norm_row)
        self.lbl_norm_status = QLabel('Select a folder above to begin.')
        ng_lay.addWidget(self.lbl_norm_status)
        outer.addWidget(ng)

        # ── Scan + streaming categorize ──────────────────────────────────────
        sg = QGroupBox('Step 3 — Scan && Categorize')
        sg_lay = QVBoxLayout(sg)

        scan_row = QHBoxLayout()
        self.btn_scan = QPushButton('Scan && Analyze')
        theme.variant(self.btn_scan, "primary")
        self.btn_scan.setEnabled(False)
        self.btn_scan.clicked.connect(self._scan)
        scan_row.addWidget(self.btn_scan)
        self.scan_progress = QProgressBar()
        self.scan_progress.setVisible(False)
        scan_row.addWidget(self.scan_progress, 1)
        self.btn_cancel_scan = QPushButton('Cancel')
        theme.variant(self.btn_cancel_scan, "danger-quiet")
        self.btn_cancel_scan.setVisible(False)
        self.btn_cancel_scan.clicked.connect(self._cancel_scan)
        scan_row.addWidget(self.btn_cancel_scan)
        sg_lay.addLayout(scan_row)

        # Live counters
        counters_row = QHBoxLayout()
        self.lbl_auto   = QLabel('Auto-identified: 0')
        theme.role(self.lbl_auto, "success")
        self.lbl_needs  = QLabel('Need your input: 0')
        theme.role(self.lbl_needs, "danger")
        self.lbl_remain = QLabel('Remaining: 0')
        theme.role(self.lbl_remain, "muted")
        counters_row.addWidget(self.lbl_auto)
        counters_row.addWidget(self.lbl_needs)
        counters_row.addWidget(self.lbl_remain)
        counters_row.addStretch()
        sg_lay.addLayout(counters_row)

        # "What is this?" panel — shown when an unmatched file arrives
        self.qa_panel = QGroupBox('What is this file?')
        self.qa_panel.setProperty("variant", "attention")
        self.qa_panel.setVisible(False)
        qa_lay = QHBoxLayout(self.qa_panel)

        # Thumbnail — click to enlarge
        thumb_col = QVBoxLayout()
        self.qa_thumb = QLabel('No preview\n(click to enlarge)')
        self.qa_thumb.setFixedSize(160, 200)
        self.qa_thumb.setAlignment(Qt.AlignCenter)
        theme.role(self.qa_thumb, "thumb")
        self.qa_thumb.setCursor(Qt.PointingHandCursor)
        self.qa_thumb.mousePressEvent = self._thumb_clicked
        self._thumb_bytes: bytes = b''
        self._current_source_path: str = ''
        thumb_col.addWidget(self.qa_thumb)
        btn_open_file = QPushButton('Open File')
        btn_open_file.setToolTip('Open the file in the default application')
        btn_open_file.clicked.connect(self._open_current_file)
        thumb_col.addWidget(btn_open_file)
        thumb_col.addStretch()
        qa_lay.addLayout(thumb_col)

        # Form
        qa_form_w = QWidget()
        qa_form = QFormLayout(qa_form_w)
        qa_form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        self.qa_filename = QLabel('')
        theme.role(self.qa_filename, "muted")
        self.qa_filename.setWordWrap(True)
        qa_form.addRow('File:', self.qa_filename)

        self.qa_pagetext = QLabel('')
        theme.role(self.qa_pagetext, "mono")
        self.qa_pagetext.setWordWrap(True)
        self.qa_pagetext.setMaximumHeight(60)
        qa_form.addRow('Content:', self.qa_pagetext)

        self.qa_type = QComboBox()
        self.qa_type.addItems(list(DOC_TYPE_LABELS.values()))
        self.qa_type.currentTextChanged.connect(self._qa_type_changed)
        qa_form.addRow('What type:', self.qa_type)

        self.qa_account_row_lbl = QLabel('Account name:')
        self.qa_account = QComboBox()
        self.qa_account.setEditable(True)
        self.qa_account.setInsertPolicy(QComboBox.NoInsert)
        self.qa_account.lineEdit().setPlaceholderText('e.g. WellsFargo-Checking-1234')
        qa_form.addRow(self.qa_account_row_lbl, self.qa_account)
        self.qa_account_row_lbl.setVisible(False)
        self.qa_account.setVisible(False)

        self.qa_date = QLineEdit(placeholderText='YYYY-MM-DD')
        qa_form.addRow('Date:', self.qa_date)

        self.qa_notes = QLineEdit(placeholderText='Notes (optional)')
        qa_form.addRow('Notes:', self.qa_notes)

        self.lbl_similar = QLabel('')
        theme.role(self.lbl_similar, "hint")
        qa_form.addRow('', self.lbl_similar)

        qa_btns = QHBoxLayout()
        self.btn_qa_skip = QPushButton('Skip This File')
        self.btn_qa_skip.clicked.connect(self._qa_skip)
        self.btn_qa_apply = QPushButton('Apply && Remember')
        theme.variant(self.btn_qa_apply, "primary", "sm")
        self.btn_qa_apply.clicked.connect(self._qa_apply)
        qa_btns.addWidget(self.btn_qa_skip)
        qa_btns.addWidget(self.btn_qa_apply)
        qa_btns.addStretch()
        qa_form.addRow('', qa_btns)

        qa_lay.addWidget(qa_form_w, 1)
        sg_lay.addWidget(self.qa_panel)
        outer.addWidget(sg)

        # ── Step 4: Organize ─────────────────────────────────────────────────
        self.btn_review = QPushButton('Step 4 — Review && Organize All Files...')
        theme.variant(self.btn_review, "primary")
        self.btn_review.setEnabled(False)
        self.btn_review.clicked.connect(self._open_review)
        outer.addWidget(self.btn_review)

        # ── Folder setup ─────────────────────────────────────────────────────
        outer.addSpacing(8)
        setup_g = QGroupBox('Case Folder Structure')
        setup_lay = QVBoxLayout(setup_g)
        setup_lay.addWidget(QLabel('Creates the full folder tree. Safe to run multiple times.'))
        self.btn_setup = QPushButton('Create / Verify Folder Structure')
        self.btn_setup.clicked.connect(self._setup_folders)
        setup_lay.addWidget(self.btn_setup)
        outer.addWidget(setup_g)
        outer.addStretch()
        # Load history after all widgets are built
        self._load_folder_history()

    # ── AOC Forms ────────────────────────────────────────────────────────────

    def _get_case_root(self):
        s = db.load_settings()
        if not s.base_folder or not s.primary_case_no:
            QMessageBox.warning(self, 'Settings Required',
                'Set Document Folder and Primary Case No. in Settings first.')
            return None
        from app import filestore
        return filestore.get_case_root(s.base_folder, s.primary_case_no)

    def _download_forms(self):
        case_root = self._get_case_root()
        if not case_root:
            return
        self._start_forms_worker(str(case_root / 'Forms' / 'AOC'), 'aoc', '')

    def _download_local_rules(self):
        case_root = self._get_case_root()
        if not case_root:
            return
        county = self.cb_county.currentData() or ''
        self._start_forms_worker(
            str(case_root / 'Forms' / 'Local Rules'), 'local_rules', county)

    def _start_forms_worker(self, dest: str, mode: str, county: str):
        self.btn_forms.setEnabled(False)
        self.btn_local_rules.setEnabled(False)
        self.forms_progress.setVisible(True)
        self.forms_progress.setRange(0, 0)
        self.btn_cancel_forms.setVisible(True)
        label = f'Connecting to nccourts.gov ({county or "all counties"})…' \
                if mode == 'local_rules' else 'Connecting to nccourts.gov…'
        self.lbl_forms_status.setText(label)

        self._forms_worker = StepWorker(FormsStep(dest, mode=mode, county=county), parent=self)
        self._forms_worker.progress.connect(self._on_forms_progress)
        self._forms_worker.finished.connect(self._on_forms_done)
        self._forms_worker.cancelled.connect(self._on_forms_cancelled)
        self._forms_worker.error.connect(self._on_forms_error)
        self._forms_worker.start()

    def _cancel_forms(self):
        if self._forms_worker and self._forms_worker.isRunning():
            self._forms_worker.stop()
            self.btn_cancel_forms.setEnabled(False)
            self.btn_cancel_forms.setText('Cancelling…')

    def _on_forms_progress(self, label: str, done: int, total: int):
        self.lbl_forms_status.setText(label)
        if total > 0:
            self.forms_progress.setRange(0, total)
            self.forms_progress.setValue(done)

    def _on_forms_done(self, result):
        downloaded, skipped = result.data['downloaded'], result.data['skipped']
        self.forms_progress.setVisible(False)
        self.btn_cancel_forms.setVisible(False)
        self.btn_cancel_forms.setEnabled(True)
        self.btn_cancel_forms.setText('Cancel')
        self.btn_forms.setEnabled(True)
        self.btn_local_rules.setEnabled(True)
        msg = f'{downloaded} form(s) downloaded, {skipped} already had.'
        self.lbl_forms_status.setText(msg)
        if downloaded:
            QMessageBox.information(self, 'AOC Forms',
                f'{msg}\n\nSaved to Forms/AOC/ in your case folder.')

    def _on_forms_cancelled(self):
        self.forms_progress.setVisible(False)
        self.btn_cancel_forms.setVisible(False)
        self.btn_cancel_forms.setEnabled(True)
        self.btn_cancel_forms.setText('Cancel')
        self.btn_forms.setEnabled(True)
        self.btn_local_rules.setEnabled(True)
        self.lbl_forms_status.setText('Cancelled — files downloaded so far are kept.')

    def _on_forms_error(self, err: str):
        self.forms_progress.setVisible(False)
        self.btn_cancel_forms.setVisible(False)
        self.btn_forms.setEnabled(True)
        self.btn_local_rules.setEnabled(True)
        self.lbl_forms_status.setText(f'Error: {err}')
        QMessageBox.critical(self, 'Forms Download Failed', err)

    # ── Folder picker ────────────────────────────────────────────────────────

    def _load_folder_history(self):
        recent = db.get_recent('intake_source_folder')
        self.le_folder.clear()
        for path in recent:
            self.le_folder.addItem(path)
        self.le_folder.setCurrentText('')
        # Load account history too
        acct_recent = db.get_recent('intake_account_name')
        self.qa_account.clear()
        for a in acct_recent:
            self.qa_account.addItem(a)
        self.qa_account.setCurrentText('')

    def _pick_folder(self):
        current = self.le_folder.currentText() or str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, 'Select Source Folder', current)
        if folder:
            self._set_source_folder(folder)

    def _set_source_folder(self, folder: str):
        self._scan_folder = folder
        # Add to combo history if not already first
        if self.le_folder.findText(folder) < 0:
            self.le_folder.insertItem(0, folder)
        self.le_folder.setCurrentText(folder)
        db.save_recent('intake_source_folder', folder)
        self.btn_normalize.setEnabled(True)
        self.btn_scan.setEnabled(True)
        self.lbl_norm_status.setText('Ready. Click Normalize or skip to Scan directly.')
        self._items   = []
        self._pending = []
        self.btn_review.setEnabled(False)
        self._reset_counters()

    # ── Normalize ────────────────────────────────────────────────────────────

    def _normalize(self):
        settings = db.load_settings()
        if not settings.base_folder or not settings.primary_case_no:
            QMessageBox.warning(self, 'Settings Required',
                'Set Document Folder and Primary Case No. in Settings first.')
            return
        from app import filestore
        case_root = filestore.get_case_root(settings.base_folder, settings.primary_case_no)
        self.btn_normalize.setEnabled(False)
        self.btn_scan.setEnabled(False)
        self.norm_progress.setVisible(True)
        self.norm_progress.setRange(0, 0)
        self.btn_cancel_norm.setVisible(True)
        self._norm_step_start = None
        self._norm_step_total = 0
        self._norm_worker = StepWorker(
            NormalizeStep(self._scan_folder, str(case_root)), parent=self)
        self._norm_worker.progress.connect(self._on_norm_progress)
        self._norm_worker.finished.connect(self._on_norm_done)
        self._norm_worker.cancelled.connect(self._on_norm_cancelled)
        self._norm_worker.error.connect(self._on_norm_error)
        self._norm_worker.start()

    def _on_norm_progress(self, label: str, done: int, total: int):
        import time
        if total > 0:
            # Detect a new step when total changes — reset the step timer
            if total != self._norm_step_total:
                self._norm_step_total = total
                self._norm_step_start = time.monotonic()

            eta = ''
            if done > 0 and self._norm_step_start is not None:
                elapsed = time.monotonic() - self._norm_step_start
                remaining = elapsed * (total - done) / done
                if remaining >= 3600:
                    eta = f'  (~{int(remaining // 3600)}h {int((remaining % 3600) // 60)}m remaining)'
                elif remaining >= 60:
                    eta = f'  (~{int(remaining // 60)}m {int(remaining % 60)}s remaining)'
                elif remaining >= 5:
                    eta = f'  (~{int(remaining)}s remaining)'

            self.lbl_norm_status.setText(label + eta)
            # Scale to KB to avoid Qt 32-bit int overflow on large collections
            self.norm_progress.setRange(0, max(total // 1024, 1))
            self.norm_progress.setValue(done // 1024)
        else:
            self.lbl_norm_status.setText(label)

    def _cancel_normalize(self):
        if self._norm_worker and self._norm_worker.isRunning():
            self._norm_worker.stop()
            self.btn_cancel_norm.setEnabled(False)
            self.btn_cancel_norm.setText('Cancelling…')
            self.lbl_norm_status.setText('Cancelling…')

    def _on_norm_cancelled(self):
        self.norm_progress.setVisible(False)
        self.btn_cancel_norm.setVisible(False)
        self.btn_cancel_norm.setEnabled(True)
        self.btn_cancel_norm.setText('Cancel')
        self.btn_normalize.setEnabled(True)
        self.btn_scan.setEnabled(bool(self._norm_folder))
        self.lbl_norm_status.setText('Normalize cancelled — partial results kept.')

    def _on_norm_done(self, result):
        normalized_path = result.data['normalized_path']
        self._norm_folder = normalized_path
        self.norm_progress.setVisible(False)
        self.btn_cancel_norm.setVisible(False)
        self.btn_cancel_norm.setText('Cancel')
        self.btn_normalize.setEnabled(True)
        self.btn_scan.setEnabled(True)
        n = len(list(Path(normalized_path).iterdir())) if Path(normalized_path).exists() else 0
        self.lbl_norm_status.setText(
            f'Done. {n} searchable PDFs ready — Scan will analyze 02_Normalized/ automatically.')

    def _on_norm_error(self, err: str):
        self.norm_progress.setVisible(False)
        self.btn_cancel_norm.setVisible(False)
        self.btn_normalize.setEnabled(True)
        self.lbl_norm_status.setText(f'Error: {err}')
        QMessageBox.critical(self, 'Normalize Error', err)

    # ── Scan ─────────────────────────────────────────────────────────────────

    def _scan(self):
        # Use typed/selected path from combo if user changed it manually
        typed = self.le_folder.currentText().strip()
        if typed and typed != self._scan_folder:
            self._set_source_folder(typed)
        folder = self._norm_folder or self._scan_folder
        if not folder:
            return
        settings = db.load_settings()
        self._items            = []
        self._pending_groups   = {}
        self._pending_order    = []
        self._answered         = {}
        self._current_group_key = ''
        self._thumb_worker: Optional[_ThumbWorker] = None
        self._n_auto  = 0
        self._n_review = 0
        self.btn_scan.setEnabled(False)
        self.btn_review.setEnabled(False)
        self.qa_panel.setVisible(False)
        self.scan_progress.setVisible(True)
        self.scan_progress.setRange(0, 0)
        self.btn_cancel_scan.setVisible(True)
        self._reset_counters()

        self._scan_worker = ScanWorker(folder, settings, parent=self)
        self._scan_worker.progress.connect(self._on_scan_progress)
        self._scan_worker.item_ready.connect(self._on_item_ready)
        self._scan_worker.finished.connect(self._on_scan_done)
        self._scan_worker.cancelled.connect(self._on_scan_cancelled)
        self._scan_worker.error.connect(self._on_scan_error)
        self._scan_worker.start()

    def _on_scan_progress(self, done: int, total: int):
        self.scan_progress.setRange(0, total)
        self.scan_progress.setValue(done)
        self.lbl_remain.setText(f'Remaining: {total - done}')

    def _on_item_ready(self, item):
        self._items.append(item)
        if not item.needs_review:
            self._n_auto += 1
            self._update_counters()
            return

        # Group key: financial items cluster by doc_type + auto-detected account
        # (same account → one prompt; different accounts → separate prompts).
        # Content fingerprint is NOT used here — it changes month to month and
        # forces a new prompt for every file. Account name assignment for groups
        # with no auto-detected account is deferred to GroupedReviewDialog (Step 4).
        is_financial = 'financial' in (item.doc_type or '')
        if is_financial:
            group_key = f'{item.doc_type}|{item.account_name or ""}'
        else:
            group_key = item.doc_type or 'unknown'

        # If this type was already answered during this session, auto-apply
        if group_key in self._answered:
            ans = self._answered[group_key]
            self._apply_answer(item, ans['doc_type'], ans['date'],
                               ans['account'], ans['notes'])
            self._n_auto += 1
            self._update_counters()
            return

        # Add to the pending group for this type
        if group_key not in self._pending_groups:
            self._pending_groups[group_key] = []
            self._pending_order.append(group_key)
        self._pending_groups[group_key].append(item)
        self._n_review = sum(len(v) for v in self._pending_groups.values())
        self._update_counters()

        # Show Q&A panel if not currently showing anything
        if not self._current_group_key and not self.qa_panel.isVisible():
            self._advance_qa()

    def _cancel_scan(self):
        if self._scan_worker and self._scan_worker.isRunning():
            self._scan_worker.stop()
            self.btn_cancel_scan.setEnabled(False)
            self.btn_cancel_scan.setText('Cancelling…')

    def _on_scan_cancelled(self):
        self.scan_progress.setVisible(False)
        self.btn_cancel_scan.setVisible(False)
        self.btn_cancel_scan.setEnabled(True)
        self.btn_cancel_scan.setText('Cancel')
        self.btn_scan.setEnabled(True)
        self.btn_review.setEnabled(len(self._items) > 0)

    def _on_scan_done(self, items: list):
        self.scan_progress.setVisible(False)
        self.btn_cancel_scan.setVisible(False)
        self.btn_scan.setEnabled(True)
        self.btn_review.setEnabled(len(self._items) > 0)
        if not self._pending:
            self.qa_panel.setVisible(False)

    def _on_scan_error(self, err: str):
        self.scan_progress.setVisible(False)
        self.btn_cancel_scan.setVisible(False)
        self.btn_scan.setEnabled(True)
        QMessageBox.critical(self, 'Scan Error', err)

    # ── Q&A panel ────────────────────────────────────────────────────────────

    def _show_qa(self, group_key: str):
        group = self._pending_groups.get(group_key, [])
        if not group:
            self._advance_qa()
            return
        self._current_group_key = group_key
        item = group[0]   # representative file

        n_groups = len(self._pending_order)
        pos      = (self._pending_order.index(group_key) + 1
                    if group_key in self._pending_order else 1)
        n_files  = len(group)

        self.qa_panel.setVisible(True)
        self.qa_panel.setTitle(
            f'What is this?  (Group {pos} of {n_groups} — '
            f'{n_files} file{"s" if n_files != 1 else ""} like this)')

        self._current_source_path = item.source_path
        self.qa_filename.setText(Path(item.source_path).name)
        self.qa_pagetext.setText((item.page_text or '')[:250])
        self.qa_date.setText(item.detected_date or '')
        self.qa_notes.setText('')
        self.qa_account.setCurrentText(item.account_name or '')

        label = DOC_TYPE_LABELS.get(item.doc_type, DOC_TYPE_LABELS['unknown'])
        idx = self.qa_type.findText(label)
        if idx >= 0:
            self.qa_type.setCurrentIndex(idx)

        # Generate thumbnail in background — synchronous call freezes UI on large PDFs
        self.qa_thumb.setText('Loading preview…')
        self._thumb_bytes = b''
        if hasattr(self, '_thumb_worker') and self._thumb_worker.isRunning():
            self._thumb_worker.quit()
        self._thumb_worker = _ThumbWorker(item.source_path, parent=self)
        self._thumb_worker.done.connect(lambda b, i=item: self._on_thumb_ready(b, i))
        self._thumb_worker.start()

        self.lbl_similar.setText(
            f'Answer applies to all {n_files} file(s) in this group.'
            if n_files > 1 else '')

    def _on_thumb_ready(self, thumb: bytes, item):
        self._thumb_bytes = thumb
        item.thumbnail = thumb
        if thumb:
            try:
                from PySide6.QtGui import QPixmap
                pix = QPixmap()
                pix.loadFromData(thumb, 'PNG')
                self.qa_thumb.setPixmap(
                    pix.scaled(160, 200, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                self.qa_thumb.setToolTip('Click to view full size')
            except Exception:
                self.qa_thumb.setText('No preview')
        else:
            self.qa_thumb.setText('No preview\n(click to enlarge)')

    def _thumb_clicked(self, event=None):
        if not self._thumb_bytes:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle('Document Preview')
        dlg.setModal(False)   # non-modal so user can still fill the form
        lay = QVBoxLayout(dlg)
        lbl = QLabel()
        lbl.setAlignment(Qt.AlignCenter)
        from PySide6.QtGui import QPixmap
        pix = QPixmap()
        pix.loadFromData(self._thumb_bytes, 'PNG')
        # Scale to 85% of screen height
        screen = self.screen().availableGeometry()
        max_h  = int(screen.height() * 0.85)
        max_w  = int(screen.width()  * 0.85)
        lbl.setPixmap(pix.scaled(max_w, max_h, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        lay.addWidget(lbl)
        close_btn = QPushButton('Close')
        close_btn.clicked.connect(dlg.accept)
        lay.addWidget(close_btn)
        dlg.adjustSize()
        dlg.show()

    def _open_current_file(self):
        if self._current_source_path and Path(self._current_source_path).exists():
            import os
            os.startfile(str(self._current_source_path))

    def _qa_type_changed(self, label: str):
        is_bank = 'Bank Statement' in label
        self.qa_account_row_lbl.setVisible(is_bank)
        self.qa_account.setVisible(is_bank)

    def _qa_skip(self):
        key = self._current_group_key
        if key and key in self._pending_groups:
            for item in self._pending_groups.pop(key):
                item.action = 'skip'
            if key in self._pending_order:
                self._pending_order.remove(key)
        self._current_group_key = ''
        self._advance_qa()

    def _qa_apply(self):
        key = self._current_group_key
        if not key or key not in self._pending_groups:
            self.qa_panel.setVisible(False)
            self._current_group_key = ''
            return

        label    = self.qa_type.currentText()
        doc_type = DOC_TYPE_FROM_LABEL.get(label, 'unknown')
        date     = self.qa_date.text().strip()
        is_bank  = 'bank' in doc_type or 'financial' in doc_type
        account  = self.qa_account.currentText().strip() if is_bank else ''
        notes    = self.qa_notes.text().strip()

        if account:
            db.save_recent('intake_account_name', account)
            if self.qa_account.findText(account) < 0:
                self.qa_account.insertItem(0, account)

        # Apply answer to every item in this group
        group = self._pending_groups.pop(key)
        if key in self._pending_order:
            self._pending_order.remove(key)

        for item in group:
            self._apply_answer(item, doc_type, date, account, notes)

        # Remember this answer for items of the same type arriving later
        self._answered[key] = dict(doc_type=doc_type, date=date,
                                   account=account, notes=notes)

        # Save pattern so future sessions auto-match
        from app.intake import save_pattern
        if group:
            save_pattern(group[0])

        self._n_auto  += len(group)
        self._n_review = sum(len(v) for v in self._pending_groups.values())
        self._current_group_key = ''
        self._update_counters()
        self._advance_qa()

    def _apply_answer(self, item, doc_type: str, date: str,
                      account: str, notes: str):
        from app.intake import clean_desc
        settings = db.load_settings()
        item.doc_type     = doc_type
        if account:  # preserve auto-detected account when user leaves field blank
            item.account_name = account
        item.needs_review = False
        item.action       = 'accept'
        if date:
            item.detected_date = date
        if notes:
            item.notes = notes
        if settings.base_folder and settings.primary_case_no:
            from app import filestore
            case_root = filestore.get_case_root(
                settings.base_folder, settings.primary_case_no)
            item.proposed_folder = str(filestore.get_dest_folder(
                case_root, doc_type, item.account_name))
            src = Path(item.source_path)
            item.proposed_name = filestore.build_filename(
                item.detected_date,
                item.detected_case_no or settings.primary_case_no,
                clean_desc(src.stem), src.suffix.lstrip('.'))

    def _advance_qa(self):
        if self._pending_order:
            self._show_qa(self._pending_order[0])
        else:
            self.qa_panel.setVisible(False)
            self._current_group_key = ''
            if self._scan_worker and not self._scan_worker.isRunning():
                self.btn_review.setEnabled(True)

    def _reset_counters(self):
        self._n_auto   = 0
        self._n_review = 0
        self.lbl_auto.setText('Auto-identified: 0')
        self.lbl_needs.setText('Need your input: 0')
        self.lbl_remain.setText('Remaining: 0')

    def _update_counters(self):
        n_groups = len(self._pending_order)
        n_files  = sum(len(v) for v in self._pending_groups.values())
        self.lbl_auto.setText(f'Auto-identified: {self._n_auto}')
        if n_groups:
            self.lbl_needs.setText(
                f'Need your input: {n_files} files in {n_groups} group(s)')

    # ── Review & Organize ────────────────────────────────────────────────────

    def _open_review(self):
        if not self._items:
            return
        settings = db.load_settings()
        if not settings.primary_case_no:
            QMessageBox.warning(self, 'No Primary Case',
                'Set Primary Case No. in Settings first.')
            return
        if not settings.base_folder:
            QMessageBox.warning(self, 'No Document Folder',
                'Set Document Folder in Settings first.')
            return
        from app.intake import group_items
        groups = group_items(self._items)
        dlg = GroupedReviewDialog(groups, settings, parent=self)
        dlg.exec()
        self._items   = []
        self._pending = []
        self.btn_review.setEnabled(False)
        self._reset_counters()

    def _setup_folders(self):
        settings = db.load_settings()
        if not settings.base_folder or not settings.primary_case_no:
            QMessageBox.warning(self, 'Settings Required',
                'Set Document Folder and Primary Case No. in Settings.')
            return
        from app import filestore
        case_root = filestore.get_case_root(settings.base_folder, settings.primary_case_no)
        try:
            filestore.ensure_case_structure(case_root)
            QMessageBox.information(self, 'Done',
                f'Folder structure verified at:\n{case_root}')
        except Exception as exc:
            QMessageBox.critical(self, 'Error', str(exc))


# ---------------------------------------------------------------------------
# Search tab
# ---------------------------------------------------------------------------

class SearchTab(QWidget):
    run_requested   = Signal(object, object)          # (SavedSearch, Settings)
    print_requested = Signal(object, object, str)     # (SavedSearch, Settings, dest_folder)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._worker: Optional[ScrapeWorker] = None
        layout = _scrolling_layout(self)

        # Saved searches list
        sg = QGroupBox("Saved Searches")
        sg_layout = QVBoxLayout(sg)
        self.search_list = QListWidget()
        self.search_list.currentRowChanged.connect(self._on_search_selected)
        sg_layout.addWidget(self.search_list)
        btns = QHBoxLayout()
        self.btn_delete_search = QPushButton("Delete")
        self.btn_delete_search.clicked.connect(self._delete_search)
        btns.addStretch()
        btns.addWidget(self.btn_delete_search)
        sg_layout.addLayout(btns)
        layout.addWidget(sg)

        # New search form
        fg = QGroupBox("New / Edit Search")
        fg_layout = QFormLayout(fg)
        self.le_label = QLineEdit(placeholderText="Search label")
        fg_layout.addRow("Label:", self.le_label)
        self.cb_mode = QComboBox()
        self.cb_mode.addItems(["Attorney Bar #", "Case Number", "Party Name", "Date Range"])
        self.cb_mode.currentIndexChanged.connect(self._update_fields)
        fg_layout.addRow("Mode:", self.cb_mode)

        self.le_bar    = QLineEdit(placeholderText="Bar number")
        self.le_case   = QLineEdit(placeholderText="Case number (e.g. 23CR012345-910)")
        self.le_first  = QLineEdit(placeholderText="First name")
        self.le_last   = QLineEdit(placeholderText="Last name")
        self.le_start  = QLineEdit(placeholderText="YYYY-MM-DD")
        self.le_end    = QLineEdit(placeholderText="YYYY-MM-DD")
        # Optional advanced filters (shown for all modes)
        self.lbl_adv_sep  = QLabel("Advanced filters (optional):")
        theme.role(self.lbl_adv_sep, "muted")
        self.le_adv_start = QLineEdit(placeholderText="MM/DD/YYYY  (filed from)")
        self.le_adv_end   = QLineEdit(placeholderText="MM/DD/YYYY  (filed to)")

        self.cb_case_type = QComboBox()
        for txt, val in [
            ("-- Any case type --", ""),
            ("All Civil, Family, and Probate Public Case Types", "All Civil, Family, and Probate Public Case Types"),
            ("All Public Records", "All Public Records"),
            ("Bond Forfeiture", "Bond Forfeiture"),
            ("Civil Actions", "Civil Actions"),
            ("Civil Misc. Judgment ex:Lis Pendens,Claims of Lien", "Civil Misc. Judgment ex:Lis Pendens,Claims of Lien"),
            ("Civil/Family/Probate (excl. Summary Ejectment)", "Civil/Family/Probate(excluding Summary Ejectment)"),
            ("Criminal and Infraction", "Criminal and Infraction"),
            ("Estates", "Estates"),
            ("Family", "Family"),
            ("Incompetency", "Incompetency"),
            ("Registration", "Registration"),
            ("Special Proceedings (non-confidential)", "Special Proceedings (non-confidential)"),
            ("Wills Deposited for Safekeeping", "Wills Deposited for Safekeeping"),
        ]:
            self.cb_case_type.addItem(txt, val)

        self.cb_case_status = QComboBox()
        self.cb_case_status.addItem("-- Any status --", "")
        for txt, val in CASE_STATUSES:
            self.cb_case_status.addItem(txt, val)

        fg_layout.addRow("Bar Number:", self.le_bar)
        fg_layout.addRow("Case Number:", self.le_case)
        fg_layout.addRow("First Name:", self.le_first)
        fg_layout.addRow("Last Name:", self.le_last)
        fg_layout.addRow("Start Date:", self.le_start)
        fg_layout.addRow("End Date:", self.le_end)
        fg_layout.addRow("", self.lbl_adv_sep)
        fg_layout.addRow("Filed From:", self.le_adv_start)
        fg_layout.addRow("Filed To:", self.le_adv_end)
        fg_layout.addRow("Case Type:", self.cb_case_type)
        fg_layout.addRow("Case Status:", self.cb_case_status)
        self.le_dob_from = QLineEdit(placeholderText="MM/DD/YYYY  (Date of Birth From)")
        self.le_dob_to   = QLineEdit(placeholderText="MM/DD/YYYY  (Date of Birth To)")
        fg_layout.addRow("Birth Date From:", self.le_dob_from)
        fg_layout.addRow("Birth Date To:", self.le_dob_to)

        self._fg_layout = fg_layout   # needed for setRowVisible

        self.btn_save_search = QPushButton("Save Search")
        self.btn_save_search.setToolTip("Update the search selected above (or create one if none is selected).")
        self.btn_save_search.clicked.connect(lambda: self._save_search())
        self.btn_save_new = QPushButton("Save as New")
        self.btn_save_new.setToolTip("Create a new saved search from this form, leaving the selected one unchanged.")
        self.btn_save_new.clicked.connect(lambda: self._save_search(as_new=True))
        save_row = QHBoxLayout()
        save_row.addWidget(self.btn_save_search)
        save_row.addWidget(self.btn_save_new)
        fg_layout.addRow("", save_row)
        layout.addWidget(fg)

        # Run controls
        run_layout = QHBoxLayout()
        self.btn_run  = QPushButton("Run Selected Search")
        theme.variant(self.btn_run, "primary")
        self.btn_print_dockets = QPushButton("Save Docket PDFs…")
        self.btn_print_dockets.setToolTip(
            "Run the selected search; for every result save the full docket "
            "PDF plus every document linked on it, into <folder>\\Cases\\CaseNo<number>\\ "
            "named YYYY-MM-DD-<Description>-CaseNo<number>.pdf.")
        theme.variant(self.btn_print_dockets, "secondary")
        self.btn_stop = QPushButton("Stop")
        theme.variant(self.btn_stop, "danger")
        self.btn_stop.setEnabled(False)
        self.btn_run.clicked.connect(self._run_search)
        self.btn_print_dockets.clicked.connect(self._print_dockets)
        self.btn_stop.clicked.connect(self._stop_search)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        run_layout.addWidget(self.btn_run)
        run_layout.addWidget(self.btn_print_dockets)
        run_layout.addWidget(self.btn_stop)
        run_layout.addWidget(self.progress, 1)
        layout.addLayout(run_layout)
        layout.addStretch()

        self._update_fields(0)
        self._reload_searches()

    # ---- search list ----

    def _reload_searches(self):
        self.search_list.clear()
        for s in db.get_searches():
            item = QListWidgetItem(f"[{s.mode}] {s.label}")
            item.setData(Qt.UserRole, s)
            self.search_list.addItem(item)

    def _on_search_selected(self, row: int):
        item = self.search_list.item(row)
        if item is None:
            return
        s: models.SavedSearch = item.data(Qt.UserRole)
        self.le_label.setText(s.label)
        mode_map = {"attorney": 0, "case_number": 1, "party": 2, "date_range": 3}
        self.cb_mode.setCurrentIndex(mode_map.get(s.mode, 0))
        p = s.params
        self.le_bar.setText(p.get("bar_number", ""))
        self.le_case.setText(p.get("case_number", ""))
        self.le_first.setText(p.get("first_name", ""))
        self.le_last.setText(p.get("last_name", ""))
        # Date Range mode uses le_start/le_end as primary fields
        if s.mode == "date_range":
            self.le_start.setText(p.get("start_date", ""))
            self.le_end.setText(p.get("end_date", ""))
            self.le_adv_start.clear()
            self.le_adv_end.clear()
        else:
            self.le_start.clear()
            self.le_end.clear()
            self.le_adv_start.setText(p.get("start_date", ""))
            self.le_adv_end.setText(p.get("end_date", ""))

        # Restore case type / status dropdowns
        for cb, key in [(self.cb_case_type, "case_type"), (self.cb_case_status, "case_status")]:
            val = p.get(key, "")
            idx = cb.findData(val)
            cb.setCurrentIndex(idx if idx >= 0 else 0)
        self.le_dob_from.setText(p.get("dob_from", ""))
        self.le_dob_to.setText(p.get("dob_to", ""))

    def _save_search(self, as_new: bool = False):
        """Update the search selected in the list; with as_new (or nothing selected) insert a new one."""
        label = self.le_label.text().strip()
        if not label:
            QMessageBox.warning(self, "Error", "Enter a label for the search.")
            return
        mode_names = ["attorney", "case_number", "party", "date_range"]
        mode = mode_names[self.cb_mode.currentIndex()]
        params = self._build_params(mode)
        item = None if as_new else self.search_list.currentItem()
        if item is not None:
            old: models.SavedSearch = item.data(Qt.UserRole)
            # Keep the fields the form doesn't edit (history, tracked party).
            s = models.SavedSearch(
                id=old.id, mode=mode, label=label, params=params,
                primary_case_no=old.primary_case_no, tracked_party=old.tracked_party,
                tracked_party_role=old.tracked_party_role,
                created_at=old.created_at, last_run_at=old.last_run_at)
        else:
            s = models.SavedSearch(id=None, mode=mode, label=label, params=params)
        saved_id = db.upsert_search(s)
        self._reload_searches()
        for i in range(self.search_list.count()):
            if self.search_list.item(i).data(Qt.UserRole).id == saved_id:
                self.search_list.setCurrentRow(i)
                break

    def _delete_search(self):
        item = self.search_list.currentItem()
        if not item:
            return
        s: models.SavedSearch = item.data(Qt.UserRole)
        if QMessageBox.question(self, "Delete?", f"Delete search '{s.label}'?") == QMessageBox.Yes:
            try:
                db.delete_search(s.id)
                self._reload_searches()
            except Exception as exc:
                QMessageBox.critical(self, "Delete Failed", str(exc))

    def _build_params(self, mode: str) -> dict:
        adv_start   = self.le_adv_start.text().strip()
        adv_end     = self.le_adv_end.text().strip()
        case_type   = self.cb_case_type.currentData()   or ""
        case_status = self.cb_case_status.currentData() or ""
        dob_from    = "" if mode == "attorney" else self.le_dob_from.text().strip()
        dob_to      = "" if mode == "attorney" else self.le_dob_to.text().strip()

        if mode == "attorney":
            p = {"bar_number": self.le_bar.text().strip()}
        elif mode == "case_number":
            p = {"case_number": self.le_case.text().strip()}
        elif mode == "party":
            p = {"first_name": self.le_first.text().strip(), "last_name": self.le_last.text().strip()}
        else:
            p = {"start_date": self.le_start.text().strip(), "end_date": self.le_end.text().strip()}
            if case_type:   p["case_type"]   = case_type
            if case_status: p["case_status"] = case_status
            if dob_from:    p["dob_from"]    = dob_from
            if dob_to:      p["dob_to"]      = dob_to
            return p
        if adv_start:   p["start_date"]  = adv_start
        if adv_end:     p["end_date"]    = adv_end
        if case_type:   p["case_type"]   = case_type
        if case_status: p["case_status"] = case_status
        if dob_from:    p["dob_from"]    = dob_from
        if dob_to:      p["dob_to"]      = dob_to
        return p

    def _update_fields(self, idx: int):
        # 0=attorney  1=case_number  2=party  3=date_range
        show_by_mode: list = [
            [self.le_bar],
            [self.le_case],
            [self.le_first, self.le_last],
            [self.le_start, self.le_end],
        ]
        primary = [self.le_bar, self.le_case, self.le_first, self.le_last,
                   self.le_start, self.le_end]
        visible_primary = show_by_mode[idx]
        for w in primary:
            self._fg_layout.setRowVisible(w, w in visible_primary)

        # Advanced filters shown for all modes except plain date_range
        show_adv = idx != 3
        self._fg_layout.setRowVisible(self.lbl_adv_sep,    show_adv)
        self._fg_layout.setRowVisible(self.le_adv_start,   show_adv)
        self._fg_layout.setRowVisible(self.le_adv_end,     show_adv)
        self._fg_layout.setRowVisible(self.cb_case_type,   show_adv)
        self._fg_layout.setRowVisible(self.cb_case_status, show_adv)

        # Birth-date filters can't be used with a bar-number search (the portal
        # rejects it with "Please enter a last/first name"); hide and clear them.
        allow_dob = idx != 0
        self._fg_layout.setRowVisible(self.le_dob_from, allow_dob)
        self._fg_layout.setRowVisible(self.le_dob_to,   allow_dob)
        if not allow_dob:
            self.le_dob_from.clear()
            self.le_dob_to.clear()

    # ---- run ----

    def _run_search(self):
        item = self.search_list.currentItem()
        if not item:
            QMessageBox.warning(self, "No search selected", "Select a saved search first.")
            return
        s: models.SavedSearch = item.data(Qt.UserRole)
        settings = db.load_settings()
        self.run_requested.emit(s, settings)

    def _print_dockets(self):
        item = self.search_list.currentItem()
        if not item:
            QMessageBox.warning(self, "No search selected", "Select a saved search first.")
            return
        s: models.SavedSearch = item.data(Qt.UserRole)
        settings = db.load_settings()
        dest = QFileDialog.getExistingDirectory(
            self, "Save docket PDFs to…", docket_print_dest(settings))
        if not dest:
            return
        settings.docket_print_folder = dest
        db.save_settings(settings)
        self.print_requested.emit(s, settings, dest)

    def start_worker(self, worker: ScrapeWorker):
        self._worker = worker
        self.btn_run.setEnabled(False)
        self.btn_print_dockets.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.progress.setValue(0)

    def worker_done(self):
        self._worker = None
        self.btn_run.setEnabled(True)
        self.btn_print_dockets.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.progress.setValue(100)

    def update_progress(self, done: int, total: int):
        if total > 0:
            self.progress.setValue(int(done / total * 100))

    def _stop_search(self):
        if self._worker:
            self._worker.stop()


# ---------------------------------------------------------------------------
# Results tab
# ---------------------------------------------------------------------------

class ResultsTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        self.cb_search = QComboBox()
        self.cb_search.currentIndexChanged.connect(self._reload)
        top.addWidget(QLabel("Search:"))
        top.addWidget(self.cb_search, 1)
        self.btn_refresh = QPushButton("Refresh")
        self.btn_refresh.clicked.connect(self._reload)
        top.addWidget(self.btn_refresh)
        layout.addLayout(top)

        self._model = CaseTableModel()
        self._proxy = QSortFilterProxyModel()
        self._proxy.setSourceModel(self._model)
        self._proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self._proxy.setFilterKeyColumn(-1)

        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Filter:"))
        self.le_filter = QLineEdit()
        self.le_filter.textChanged.connect(self._proxy.setFilterFixedString)
        filter_row.addWidget(self.le_filter, 1)
        layout.addLayout(filter_row)

        self.table = QTableView()
        self.table.setModel(self._proxy)
        self.table.setSortingEnabled(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        layout.addWidget(self.table)

        self._search_map: dict = {}

    def reload_searches(self):
        self.cb_search.blockSignals(True)
        current_id = self.cb_search.currentData()
        self.cb_search.clear()
        self._search_map.clear()
        for s in db.get_searches():
            self.cb_search.addItem(f"[{s.mode}] {s.label}", s.id)
            self._search_map[s.id] = s
        # restore selection
        idx = self.cb_search.findData(current_id)
        if idx >= 0:
            self.cb_search.setCurrentIndex(idx)
        self.cb_search.blockSignals(False)
        self._reload()

    def _reload(self):
        sid = self.cb_search.currentData()
        if sid is None:
            return
        records = db.get_cases(sid)
        self._model.load(records)

    def append_case(self, record: models.CaseRecord):
        sid = self.cb_search.currentData()
        if sid == record.search_id:
            self._model.append(record)


# ---------------------------------------------------------------------------
# Changes tab
# ---------------------------------------------------------------------------

class ChangesTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        self.cb_search = QComboBox()
        self.cb_search.currentIndexChanged.connect(self._reload)
        top.addWidget(QLabel("Search:"))
        top.addWidget(self.cb_search, 1)
        self.btn_refresh = QPushButton("Refresh")
        self.btn_refresh.clicked.connect(self._reload)
        top.addWidget(self.btn_refresh)
        layout.addLayout(top)

        self._model = ChangesTableModel()
        self.table = QTableView()
        self.table.setModel(self._model)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setAlternatingRowColors(True)
        layout.addWidget(self.table)

    def reload_searches(self):
        self.cb_search.blockSignals(True)
        current_id = self.cb_search.currentData()
        self.cb_search.clear()
        for s in db.get_searches():
            self.cb_search.addItem(f"[{s.mode}] {s.label}", s.id)
        idx = self.cb_search.findData(current_id)
        if idx >= 0:
            self.cb_search.setCurrentIndex(idx)
        self.cb_search.blockSignals(False)
        self._reload()

    def _reload(self):
        sid = self.cb_search.currentData()
        if sid is None:
            return
        records = db.get_changes(search_id=sid)
        self._model.load(records)

    def refresh_after_run(self, run_id: int):
        records = db.get_changes(run_id=run_id)
        self._model.load(records)


# ---------------------------------------------------------------------------
# Settings tab
# ---------------------------------------------------------------------------
# Gmail tab
# ---------------------------------------------------------------------------

class GmailTab(QWidget):
    """Pull case emails from Gmail into 02_Normalized/ for the intake pipeline."""
    request_scan = Signal(str)   # emitted after import; payload = normalized_dir path

    _COL_CHK  = 0
    _COL_DATE = 1
    _COL_DIR  = 2
    _COL_FROM = 3
    _COL_SUBJ = 4
    _COL_ATT  = 5
    _COL_STAT = 6

    def __init__(self, parent=None):
        super().__init__(parent)
        self._user_email  = ''
        self._auth_worker: Optional[GmailAuthWorker]             = None
        self._search_worker: Optional[GmailSearchWorker]         = None
        self._import_worker: Optional[GmailImportWorker]         = None
        self._sai_worker: Optional[GmailSearchAndImportWorker]   = None
        self._row_metas: List[dict] = []   # parallel to table rows

        outer = QVBoxLayout(self)
        # Sections 1-2 sit in a scrollable top pane; a splitter lets the user drag
        # space between them and the Messages table (section 3).
        top_pane = QWidget()
        top_lay = QVBoxLayout(top_pane)
        top_lay.setContentsMargins(0, 0, 0, 0)

        # ── 1. Connection ────────────────────────────────────────────────────
        conn_box = QGroupBox('1 — Gmail Connection')
        conn_lay = QVBoxLayout(conn_box)

        creds_row = QHBoxLayout()
        creds_row.addWidget(QLabel('credentials.json:'))
        self.le_creds = QLineEdit()
        self.le_creds.setPlaceholderText('Path to OAuth credentials JSON from Google Cloud Console')
        creds_row.addWidget(self.le_creds, 1)
        btn_browse_creds = QPushButton('Browse...')
        btn_browse_creds.clicked.connect(self._browse_creds)
        creds_row.addWidget(btn_browse_creds)
        self.btn_connect = QPushButton('Connect Gmail')
        theme.variant(self.btn_connect, "primary")
        self.btn_connect.clicked.connect(self._connect)
        creds_row.addWidget(self.btn_connect)
        conn_lay.addLayout(creds_row)

        status_row = QHBoxLayout()
        self.lbl_conn_status = QLabel('● Not connected')
        theme.role(self.lbl_conn_status, "danger")
        status_row.addWidget(self.lbl_conn_status, 1)
        self.btn_disconnect = QPushButton('Disconnect')
        self.btn_disconnect.setVisible(False)
        self.btn_disconnect.clicked.connect(self._disconnect)
        status_row.addWidget(self.btn_disconnect)
        self.btn_reimport_missing = QPushButton('Re-import Missing Files')
        self.btn_reimport_missing.setToolTip(
            'Removes DB records for Gmail messages whose files no longer exist on disk,\n'
            'then triggers Import All New so they are re-downloaded.')
        self.btn_reimport_missing.clicked.connect(self._reimport_missing)
        status_row.addWidget(self.btn_reimport_missing)
        conn_lay.addLayout(status_row)
        top_lay.addWidget(conn_box)

        # ── 2. Search ────────────────────────────────────────────────────────
        search_box = QGroupBox('2 — Search')
        search_form = QFormLayout(search_box)
        search_form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        self.le_case_kw = QLineEdit()
        self.le_case_kw.setPlaceholderText('e.g. 20CVD006144  (pre-filled from Settings)')
        search_form.addRow('Case No. / Keywords:', self.le_case_kw)

        self.le_extra_kw = QLineEdit()
        self.le_extra_kw.setPlaceholderText('e.g.  discovery  OR  motion  (optional)')
        search_form.addRow('Additional terms:', self.le_extra_kw)

        self.le_from_to = QLineEdit()
        self.le_from_to.setPlaceholderText('email1@example.com, email2@example.com  (comma-separated, optional)')
        search_form.addRow('From or To:', self.le_from_to)

        date_row = QHBoxLayout()
        self.le_date_from = QLineEdit()
        self.le_date_from.setPlaceholderText('YYYY-MM-DD')
        self.le_date_from.setMaximumWidth(120)
        self.le_date_to = QLineEdit()
        self.le_date_to.setPlaceholderText('YYYY-MM-DD')
        self.le_date_to.setMaximumWidth(120)
        date_row.addWidget(self.le_date_from)
        date_row.addWidget(QLabel('to'))
        date_row.addWidget(self.le_date_to)
        date_row.addStretch()
        search_form.addRow('Date range:', date_row)

        max_row = QHBoxLayout()
        self.sb_max_results = QSpinBox()
        self.sb_max_results.setRange(0, 100000)
        self.sb_max_results.setValue(0)
        self.sb_max_results.setSpecialValueText('No limit')
        self.sb_max_results.setSuffix(' messages')
        self.sb_max_results.setMaximumWidth(160)
        max_row.addWidget(self.sb_max_results)
        max_row.addStretch()
        search_form.addRow('Max results:', max_row)

        btn_row = QHBoxLayout()
        self.btn_search = QPushButton('Search (preview first)')
        theme.variant(self.btn_search, "primary")
        self.btn_search.setEnabled(False)
        self.btn_search.clicked.connect(self._search)
        self.btn_import_all_new = QPushButton('Import All New')
        theme.variant(self.btn_import_all_new, "secondary")
        self.btn_import_all_new.setToolTip(
            'Searches and imports new messages simultaneously — faster than Search then Import.\n'
            'Skips anything already imported. No preview step.')
        self.btn_import_all_new.setEnabled(False)
        self.btn_import_all_new.clicked.connect(self._import_all_new)
        btn_row.addWidget(self.btn_search)
        btn_row.addWidget(self.btn_import_all_new)
        btn_row.addStretch()
        search_form.addRow('', btn_row)

        search_prog_row = QHBoxLayout()
        self.search_progress = QProgressBar()
        self.search_progress.setVisible(False)
        search_prog_row.addWidget(self.search_progress, 1)
        self.btn_cancel_gmail = QPushButton('Cancel')
        theme.variant(self.btn_cancel_gmail, "danger-quiet")
        self.btn_cancel_gmail.setVisible(False)
        self.btn_cancel_gmail.clicked.connect(self._cancel_gmail)
        search_prog_row.addWidget(self.btn_cancel_gmail)
        search_form.addRow('', search_prog_row)
        top_lay.addWidget(search_box)

        # ── 3. Results ───────────────────────────────────────────────────────
        results_box = QGroupBox('3 — Messages')
        results_lay = QVBoxLayout(results_box)

        self.lbl_results = QLabel('No search run yet.')
        results_lay.addWidget(self.lbl_results)

        self.tbl = QTableWidget(0, 7)
        self.tbl.setHorizontalHeaderLabels(
            ['✓', 'Date', '↕', 'From', 'Subject', 'Att', 'Status'])
        self.tbl.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.tbl.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.tbl.setColumnWidth(self._COL_CHK,  30)
        self.tbl.setColumnWidth(self._COL_DATE, 90)
        self.tbl.setColumnWidth(self._COL_DIR,  25)
        self.tbl.setColumnWidth(self._COL_ATT,  30)
        self.tbl.setColumnWidth(self._COL_STAT, 110)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        results_lay.addWidget(self.tbl)

        sel_row = QHBoxLayout()
        btn_all  = QPushButton('Select All')
        btn_none = QPushButton('Select None')
        btn_new  = QPushButton('Select New Only')
        btn_all.clicked.connect(lambda: self._select(True))
        btn_none.clicked.connect(lambda: self._select(False))
        btn_new.clicked.connect(self._select_new)
        sel_row.addWidget(btn_all)
        sel_row.addWidget(btn_none)
        sel_row.addWidget(btn_new)
        sel_row.addStretch()
        results_lay.addLayout(sel_row)
        top_scroll = QScrollArea()
        top_scroll.setWidgetResizable(True)
        top_scroll.setFrameShape(QFrame.NoFrame)
        top_scroll.setWidget(top_pane)
        gmail_split = QSplitter(Qt.Vertical)
        gmail_split.addWidget(top_scroll)
        gmail_split.addWidget(results_box)
        gmail_split.setChildrenCollapsible(False)
        gmail_split.setStretchFactor(0, 0)
        gmail_split.setStretchFactor(1, 1)
        gmail_split.setSizes([460, 320])
        outer.addWidget(gmail_split, 1)

        # ── 4. Import ────────────────────────────────────────────────────────
        self.import_progress = QProgressBar()
        self.import_progress.setVisible(False)
        outer.addWidget(self.import_progress)

        self.lbl_import_status = QLabel('')
        outer.addWidget(self.lbl_import_status)

        self.btn_import = QPushButton('Import Selected  →  02_Normalized/')
        theme.variant(self.btn_import, "primary")
        self.btn_import.setEnabled(False)
        self.btn_import.clicked.connect(self._import)
        outer.addWidget(self.btn_import)

        self._load_saved_state()

    # ── Init / state ─────────────────────────────────────────────────────────

    def _load_saved_state(self):
        s = db.load_settings()
        self.le_creds.setText(s.gmail_credentials_path)
        self.le_case_kw.setText(s.primary_case_no)
        self.le_extra_kw.setText(s.gmail_search_extra_kw)
        self.le_from_to.setText(s.gmail_search_from_to)
        if s.gmail_last_scan_date:
            self.le_date_from.setText(s.gmail_last_scan_date)
        self.le_date_to.setText(s.gmail_search_date_to)
        if s.gmail_search_max_results:
            self.sb_max_results.setValue(s.gmail_search_max_results)

    def _save_search_state(self, update_scan_date: bool = False):
        s = db.load_settings()
        s.gmail_search_extra_kw    = self.le_extra_kw.text().strip()
        s.gmail_search_from_to     = self.le_from_to.text().strip()
        s.gmail_search_date_to     = self.le_date_to.text().strip()
        s.gmail_search_max_results = self.sb_max_results.value()
        if update_scan_date:
            from datetime import date
            s.gmail_last_scan_date = date.today().isoformat()
        db.save_settings(s)

    # ── Connection ────────────────────────────────────────────────────────────

    def _browse_creds(self):
        path, _ = QFileDialog.getOpenFileName(
            self, 'Select Gmail credentials.json', '', 'JSON files (*.json)')
        if path:
            self.le_creds.setText(path)
            s = db.load_settings()
            s.gmail_credentials_path = path
            db.save_settings(s)

    def _connect(self):
        creds = self.le_creds.text().strip()
        if not creds:
            QMessageBox.warning(self, 'Credentials Required',
                'Select your credentials.json file first.\n\n'
                'Get it from: Google Cloud Console → APIs & Services → Credentials\n'
                '→ Create OAuth 2.0 Client ID (Desktop app) → Download JSON')
            return
        self.btn_connect.setEnabled(False)
        self.btn_connect.setText('Connecting...')
        self.lbl_conn_status.setText('● Opening browser for Google sign-in...')
        theme.role(self.lbl_conn_status, "warning")
        self._auth_worker = GmailAuthWorker(creds, parent=self)
        self._auth_worker.finished.connect(self._on_auth_done)
        self._auth_worker.error.connect(self._on_auth_error)
        self._auth_worker.start()

    def _on_auth_done(self, email: str):
        self._user_email = email
        self.btn_connect.setText('Reconnect')
        self.btn_connect.setEnabled(True)
        self.btn_disconnect.setVisible(True)
        self.btn_search.setEnabled(True)
        self.btn_import_all_new.setEnabled(True)
        self.lbl_conn_status.setText(f'● Connected as {email}')
        theme.role(self.lbl_conn_status, "success")
        s = db.load_settings()
        s.gmail_credentials_path = self.le_creds.text().strip()
        db.save_settings(s)

    def _on_auth_error(self, err: str):
        self.btn_connect.setText('Connect Gmail')
        self.btn_connect.setEnabled(True)
        self.lbl_conn_status.setText('● Connection failed')
        theme.role(self.lbl_conn_status, "danger")
        QMessageBox.critical(self, 'Gmail Connection Failed', err)

    def _disconnect(self):
        from app.gmail_intake import revoke_token
        revoke_token()
        self._user_email = ''
        self.btn_disconnect.setVisible(False)
        self.btn_search.setEnabled(False)
        self.btn_import.setEnabled(False)
        self.lbl_conn_status.setText('● Not connected')
        theme.role(self.lbl_conn_status, "danger")

    def _reimport_missing(self):
        """Prune DB records for missing files then trigger Import All New."""
        removed = db.prune_missing_gmail_imports()
        if removed == 0:
            QMessageBox.information(self, 'Nothing to Re-import',
                'All previously imported Gmail files are still on disk.\n'
                'If you deleted _Intake/, make sure 02_Normalized/ is gone too.')
            return
        QMessageBox.information(self, 'Records Cleared',
            f'{removed} message record(s) cleared — files were missing from disk.\n'
            'Click Import All New to re-download them.')

    # ── Search ────────────────────────────────────────────────────────────────

    def _search(self):
        from app.gmail_intake import build_query
        creds = self.le_creds.text().strip()
        query = build_query(
            case_no   = self.le_case_kw.text().strip(),
            keywords  = self.le_extra_kw.text().strip(),
            from_to   = self.le_from_to.text().strip(),
            date_from = self.le_date_from.text().strip(),
            date_to   = self.le_date_to.text().strip(),
        )
        if not query:
            QMessageBox.warning(self, 'No Search Terms',
                'Enter at least a case number or keyword.')
            return

        self.tbl.setRowCount(0)
        self._row_metas.clear()
        self.btn_search.setEnabled(False)
        self.btn_import.setEnabled(False)
        self.lbl_results.setText('Searching...')
        self.search_progress.setVisible(True)
        self.search_progress.setRange(0, 0)
        self.btn_cancel_gmail.setVisible(True)

        self._search_worker = GmailSearchWorker(
            creds, query, self.sb_max_results.value(), parent=self)
        self._search_worker.result_ready.connect(self._on_result_ready)
        self._search_worker.progress.connect(self._on_search_progress)
        self._search_worker.finished.connect(self._on_search_done)
        self._search_worker.cancelled.connect(self._on_gmail_cancelled)
        self._search_worker.error.connect(self._on_search_error)
        self._search_worker.start()

    def _on_result_ready(self, meta: dict):
        already = db.has_gmail_import(meta['id'])
        row = self.tbl.rowCount()
        self.tbl.insertRow(row)
        self._row_metas.append(meta)

        chk = QTableWidgetItem()
        chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
        chk.setCheckState(Qt.Unchecked if already else Qt.Checked)
        self.tbl.setItem(row, self._COL_CHK, chk)

        self.tbl.setItem(row, self._COL_DATE, QTableWidgetItem(meta.get('date_iso', '')))
        direction = '→' if meta.get('direction') == 'outbound' else '←'
        self.tbl.setItem(row, self._COL_DIR,  QTableWidgetItem(direction))

        from_short = meta.get('from', '')
        m = re.search(r'<(.+?)>', from_short)
        if m:
            from_short = m.group(1)
        self.tbl.setItem(row, self._COL_FROM, QTableWidgetItem(from_short[:40]))
        self.tbl.setItem(row, self._COL_SUBJ, QTableWidgetItem(meta.get('subject', '')))

        n_att = meta.get('n_att', 0)
        self.tbl.setItem(row, self._COL_ATT, QTableWidgetItem(str(n_att) if n_att else ''))

        status_text = 'Imported' if already else 'New'
        status_item = QTableWidgetItem(status_text)
        status_item.setForeground(theme.color('ink-subtle') if already else theme.color('success'))
        self.tbl.setItem(row, self._COL_STAT, status_item)

    def _on_search_progress(self, done: int, total: int):
        self.search_progress.setRange(0, total)
        self.search_progress.setValue(done)
        self.lbl_results.setText(f'Fetching metadata… {done}/{total}')

    def _on_search_done(self, total: int):
        self.search_progress.setVisible(False)
        self.btn_cancel_gmail.setVisible(False)
        self.btn_search.setEnabled(True)
        new_count = sum(
            1 for r in range(self.tbl.rowCount())
            if self.tbl.item(r, self._COL_STAT) and
               self.tbl.item(r, self._COL_STAT).text() == 'New'
        )
        self.lbl_results.setText(
            f'{total} messages found  —  {new_count} new, '
            f'{total - new_count} already imported')
        self.btn_import.setEnabled(total > 0)
        self._save_search_state()

    def _on_search_error(self, err: str):
        self.search_progress.setVisible(False)
        self.btn_cancel_gmail.setVisible(False)
        self.btn_search.setEnabled(True)
        self.lbl_results.setText('Search failed.')
        QMessageBox.critical(self, 'Search Failed', err)

    # ── Import All New (pipelined search + import) ────────────────────────────

    def _import_all_new(self):
        s = db.load_settings()
        if not s.base_folder or not s.primary_case_no:
            QMessageBox.warning(self, 'Settings Required',
                'Set Document Folder and Primary Case No. in Settings first.')
            return
        from app.gmail_intake import build_query
        query = build_query(
            case_no   = self.le_case_kw.text().strip(),
            keywords  = self.le_extra_kw.text().strip(),
            from_to   = self.le_from_to.text().strip(),
            date_from = self.le_date_from.text().strip(),
            date_to   = self.le_date_to.text().strip(),
        )
        if not query:
            QMessageBox.warning(self, 'No Search Terms',
                'Enter at least a case number or keyword.')
            return

        from app import filestore
        case_root      = filestore.get_case_root(s.base_folder, s.primary_case_no)
        normalized_dir = case_root / '_Intake' / '02_Normalized'
        normalized_dir.mkdir(parents=True, exist_ok=True)

        self.tbl.setRowCount(0)
        self._row_metas.clear()
        self.btn_search.setEnabled(False)
        self.btn_import_all_new.setEnabled(False)
        self.btn_import.setEnabled(False)
        self.import_progress.setVisible(True)
        self.import_progress.setRange(0, 0)
        self.btn_cancel_gmail.setVisible(True)
        self.lbl_import_status.setText('Searching and importing…')
        self.lbl_results.setText('Searching and importing simultaneously…')

        self._sai_worker = GmailSearchAndImportWorker(
            self.le_creds.text().strip(), query,
            str(normalized_dir), self._user_email,
            self.sb_max_results.value(), parent=self)
        self._sai_worker.progress.connect(self._on_sai_progress)
        self._sai_worker.msg_found.connect(self._on_sai_msg_found)
        self._sai_worker.finished.connect(self._on_sai_done)
        self._sai_worker.cancelled.connect(self._on_gmail_cancelled)
        self._sai_worker.error.connect(self._on_sai_error)
        self._sai_worker.start()

    def _on_sai_progress(self, imported: int, found: int, label: str):
        self.import_progress.setRange(0, max(found, 1))
        self.import_progress.setValue(imported)
        self.lbl_import_status.setText(label)

    def _on_sai_msg_found(self, meta: dict):
        already = meta.get('status') == 'skipped'
        row = self.tbl.rowCount()
        self.tbl.insertRow(row)
        self._row_metas.append(meta)

        chk = QTableWidgetItem()
        chk.setFlags(Qt.ItemIsEnabled)   # not checkable — already handled
        chk.setCheckState(Qt.Unchecked if already else Qt.Checked)
        self.tbl.setItem(row, self._COL_CHK, chk)
        self.tbl.setItem(row, self._COL_DATE, QTableWidgetItem(meta.get('date_iso', '')))
        direction = '→' if meta.get('direction') == 'outbound' else '←'
        self.tbl.setItem(row, self._COL_DIR, QTableWidgetItem(direction))
        from_short = meta.get('from', '')
        m = re.search(r'<(.+?)>', from_short)
        if m:
            from_short = m.group(1)
        self.tbl.setItem(row, self._COL_FROM, QTableWidgetItem(from_short[:40]))
        self.tbl.setItem(row, self._COL_SUBJ, QTableWidgetItem(meta.get('subject', '')))
        n_att = meta.get('n_att', 0)
        self.tbl.setItem(row, self._COL_ATT, QTableWidgetItem(str(n_att) if n_att else ''))
        status_text = 'Already imported' if already else 'Imported'
        status_item = QTableWidgetItem(status_text)
        status_item.setForeground(theme.color('ink-subtle') if already else theme.color('success'))
        self.tbl.setItem(row, self._COL_STAT, status_item)
        self.tbl.scrollToBottom()

    def _cancel_gmail(self):
        for w in (self._search_worker, self._import_worker, self._sai_worker):
            if w and w.isRunning():
                w.stop()
        self.btn_cancel_gmail.setEnabled(False)
        self.btn_cancel_gmail.setText('Cancelling…')

    def _on_gmail_cancelled(self):
        self.search_progress.setVisible(False)
        self.import_progress.setVisible(False)
        self.btn_cancel_gmail.setVisible(False)
        self.btn_cancel_gmail.setEnabled(True)
        self.btn_cancel_gmail.setText('Cancel')
        self.btn_search.setEnabled(True)
        self.btn_import_all_new.setEnabled(True)
        self.btn_import.setEnabled(self.tbl.rowCount() > 0)
        self.lbl_import_status.setText('Cancelled.')

    def _on_sai_done(self, imported: int, skipped: int):
        self.import_progress.setVisible(False)
        self.btn_cancel_gmail.setVisible(False)
        self.btn_search.setEnabled(True)
        self.btn_import_all_new.setEnabled(True)
        self.lbl_results.setText(
            f'Done — {imported} imported, {skipped} already had.')
        self.lbl_import_status.setText(
            f'{imported} message(s) saved to 02_Normalized/.')
        self._save_search_state(update_scan_date=True)
        if imported:
            self.le_date_from.setText(db.load_settings().gmail_last_scan_date)
        if imported:
            s = db.load_settings()
            if s.base_folder and s.primary_case_no:
                from app import filestore
                norm_dir = str(filestore.get_case_root(
                    s.base_folder, s.primary_case_no) / '_Intake' / '02_Normalized')
                self.request_scan.emit(norm_dir)
            else:
                QMessageBox.information(self, 'Import Complete',
                    f'{imported} new message(s) imported.\n'
                    'Go to Intake tab → Scan & Analyze to categorize them.')

    def _on_sai_error(self, err: str):
        self.import_progress.setVisible(False)
        self.btn_cancel_gmail.setVisible(False)
        self.btn_search.setEnabled(True)
        self.btn_import_all_new.setEnabled(True)
        self.lbl_import_status.setText('Import failed.')
        QMessageBox.critical(self, 'Import Failed', err)

    # ── Selection helpers ─────────────────────────────────────────────────────

    def _select(self, checked: bool):
        for r in range(self.tbl.rowCount()):
            item = self.tbl.item(r, self._COL_CHK)
            if item:
                item.setCheckState(Qt.Checked if checked else Qt.Unchecked)

    def _select_new(self):
        for r in range(self.tbl.rowCount()):
            chk  = self.tbl.item(r, self._COL_CHK)
            stat = self.tbl.item(r, self._COL_STAT)
            if chk and stat:
                chk.setCheckState(
                    Qt.Checked if stat.text() == 'New' else Qt.Unchecked)

    # ── Import ────────────────────────────────────────────────────────────────

    def _import(self):
        s = db.load_settings()
        if not s.base_folder or not s.primary_case_no:
            QMessageBox.warning(self, 'Settings Required',
                'Set Document Folder and Primary Case No. in Settings first.')
            return

        from app import filestore
        case_root      = filestore.get_case_root(s.base_folder, s.primary_case_no)
        normalized_dir = case_root / '_Intake' / '02_Normalized'
        normalized_dir.mkdir(parents=True, exist_ok=True)

        selected = [
            self._row_metas[r]['id']
            for r in range(self.tbl.rowCount())
            if self.tbl.item(r, self._COL_CHK) and
               self.tbl.item(r, self._COL_CHK).checkState() == Qt.Checked
        ]
        if not selected:
            QMessageBox.information(self, 'Nothing Selected',
                'Check at least one message to import.')
            return

        reply = QMessageBox.question(
            self, 'Import Messages',
            f'Import {len(selected)} message(s) into:\n{normalized_dir}\n\n'
            'Email bodies and attachments will be saved as PDFs/files.\n'
            'Run Scan & Analyze in the Intake tab afterwards to categorize them.',
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        self.btn_import.setEnabled(False)
        self.btn_search.setEnabled(False)
        self.import_progress.setVisible(True)
        self.import_progress.setRange(0, len(selected))
        self.import_progress.setValue(0)
        self.lbl_import_status.setText(f'Importing 0 / {len(selected)}…')

        self._import_worker = GmailImportWorker(
            self.le_creds.text().strip(), selected,
            str(normalized_dir), self._user_email, parent=self)
        self._import_worker.progress.connect(self._on_import_progress)
        self._import_worker.finished.connect(self._on_import_done)
        self._import_worker.error.connect(self._on_import_error)
        self._import_worker.start()

    def _on_import_progress(self, done: int, total: int, label: str):
        self.import_progress.setValue(done)
        self.lbl_import_status.setText(f'{label}  ({done}/{total})')

    def _on_import_done(self, results: list):
        self.import_progress.setVisible(False)
        self.btn_import.setEnabled(True)
        self.btn_search.setEnabled(True)
        ok  = sum(1 for r in results if r.get('ok'))
        err = sum(1 for r in results if not r.get('ok'))
        self._save_search_state(update_scan_date=bool(ok))
        if ok:
            self.le_date_from.setText(db.load_settings().gmail_last_scan_date)
        msg = f'Import complete.\n\n{ok} message(s) saved to 02_Normalized/.'
        if err:
            msg += f'\n{err} failed (see log for details).'
        msg += '\n\nGo to the Intake tab → Scan & Analyze to categorize them.'
        QMessageBox.information(self, 'Import Complete', msg)
        self._search()   # refresh status column

    def _on_import_error(self, err: str):
        self.import_progress.setVisible(False)
        self.btn_import.setEnabled(True)
        self.btn_search.setEnabled(True)
        QMessageBox.critical(self, 'Import Failed', err)


# ---------------------------------------------------------------------------

def format_checks(checks) -> str:
    """Plain-text list of setup checks: OK / FIX (needed) / optional."""
    lines = []
    for c in checks:
        tag = "OK" if c.ok else ("FIX" if c.required else "optional")
        lines.append(f"[{tag}]  {c.name}\n        {c.detail}")
    return "\n\n".join(lines)


class FirstRunWizard(QWizard):
    """Shown once after install: pick a documents folder and see what (if anything) is missing."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Welcome - let's get you set up")
        self.setWizardStyle(QWizard.ModernStyle)
        self._settings = db.load_settings()

        intro = QWizardPage()
        intro.setTitle("Welcome")
        lay = QVBoxLayout(intro)
        lbl = QLabel(
            "This program searches the NC court portal for cases and saves the dockets and "
            "documents to your computer.\n\n"
            "It uses your own Google Chrome. When you run a search, a separate Chrome window "
            "opens by itself. If the portal shows a \"Human Verification\" puzzle, solve it in "
            "that window and the search continues.\n\n"
            "The next two steps pick where files are saved and check that everything is ready.")
        lbl.setWordWrap(True)
        lay.addWidget(lbl)
        self.addPage(intro)

        folder_page = QWizardPage()
        folder_page.setTitle("Where should files be saved?")
        fl = QFormLayout(folder_page)
        default_dir = str(Path.home() / "Documents" / "ProSe Engine")
        self.le_folder = QLineEdit(self._settings.base_folder or default_dir)
        btn = QPushButton("Browse...")
        btn.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.le_folder, 1)
        row.addWidget(btn)
        fl.addRow("Folder:", row)
        self.addPage(folder_page)

        self.check_page = QWizardPage()
        self.check_page.setTitle("Is this computer ready?")
        cl = QVBoxLayout(self.check_page)
        self.lbl_checks = QLabel("")
        self.lbl_checks.setWordWrap(True)
        self.lbl_checks.setTextInteractionFlags(Qt.TextSelectableByMouse)
        cl.addWidget(self.lbl_checks)
        self.addPage(self.check_page)
        self.currentIdChanged.connect(self._on_page)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Choose a folder", self.le_folder.text())
        if d:
            self.le_folder.setText(d)

    def _on_page(self, page_id: int):
        if self.page(page_id) is self.check_page:
            checks = setup_check.run_checks(self.le_folder.text().strip(), self._settings.cdp_url)
            self.lbl_checks.setText(
                format_checks(checks) +
                "\n\nItems marked FIX are needed. Items marked optional only matter for the "
                "Intake tab's scanned documents. You can re-run this any time from "
                "Settings > Check my setup.")

    def accept(self):
        s = db.load_settings()
        s.base_folder = self.le_folder.text().strip()
        s.first_run_done = 1
        db.save_settings(s)
        super().accept()


class SettingsTab(QWidget):
    settings_saved = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        # The form is tall; without a scroll area its full height becomes the main
        # window's minimum size and the layout breaks on larger Windows font sizes.
        inner = QWidget()
        layout = QFormLayout(inner)
        layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(inner)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        self.le_cdp    = QLineEdit(placeholderText="http://127.0.0.1:9222")
        self.le_smtp_host = QLineEdit()
        self.le_smtp_port = QSpinBox()
        self.le_smtp_port.setRange(1, 65535)
        self.le_smtp_port.setValue(587)
        self.le_smtp_user = QLineEdit(placeholderText="you@gmail.com")
        self.le_smtp_pass = QLineEdit(placeholderText="Gmail app password (16 chars)")
        self.le_smtp_pass.setEchoMode(QLineEdit.Password)
        self.le_recipients = QLineEdit(placeholderText="a@b.com, 7573722841@vtext.com")
        self.sb_delay_min = QSpinBox()
        self.sb_delay_min.setRange(1, 60)
        self.sb_delay_min.setValue(5)
        self.sb_delay_max = QSpinBox()
        self.sb_delay_max.setRange(1, 120)
        self.sb_delay_max.setValue(10)

        # Primary Case No
        self.le_primary_case = QLineEdit(placeholderText="e.g. 20CVD006144-590")

        # Party names (used by intake to identify whose docs are whose)
        self.le_plaintiff = QLineEdit(placeholderText="e.g. Winston Hensley  (your name / the plaintiff)")
        self.le_defendant = QLineEdit(placeholderText="e.g. Erika Cione  (opposing party)")

        # Cataloging program (rule-template variables + thresholds)
        self.le_plaintiff_counsel = QLineEdit(placeholderText="(self / pro se)")
        self.le_plaintiff_firm = QLineEdit(placeholderText="(n/a)")
        self.le_defendant_counsel = QLineEdit(placeholderText="e.g. Wesley Steven White")
        self.le_defendant_firm = QLineEdit(placeholderText="e.g. (sole practitioner)")
        self.le_judge = QLineEdit(placeholderText="e.g. Jena Culler")
        self.le_case_no = QLineEdit(placeholderText="e.g. 20CVD006144-590  (other forms are normalized)")
        self.le_working_ledger = QLineEdit(placeholderText="path to working copy of the ledger .xlsx")
        self.sb_conf_threshold = QDoubleSpinBox()
        self.sb_conf_threshold.setRange(0.0, 1.0)
        self.sb_conf_threshold.setSingleStep(0.05)
        self.sb_ocr_empty = QSpinBox()
        self.sb_ocr_empty.setRange(0, 100000)
        self.sb_ocr_low = QSpinBox()
        self.sb_ocr_low.setRange(0, 100000)
        self.sb_ocr_window = QSpinBox()
        self.sb_ocr_window.setRange(1, 100)

        # Document folder
        self.le_base_folder = QLineEdit(placeholderText="(optional) C:\\NC Case Files")
        self.btn_browse = QPushButton("Browse...")
        self.btn_browse.clicked.connect(self._browse_folder)

        # Auto-schedule
        self.chk_schedule = QCheckBox("Enable auto-schedule")
        self.sb_sched_min = QSpinBox()
        self.sb_sched_min.setRange(5, 1440)
        self.sb_sched_min.setValue(120)
        self.sb_sched_min.setSuffix(" min")
        self.sb_sched_max = QSpinBox()
        self.sb_sched_max.setRange(5, 1440)
        self.sb_sched_max.setValue(360)
        self.sb_sched_max.setSuffix(" min")

        # --- Browser ---
        cdp_row = QHBoxLayout()
        cdp_row.addWidget(self.le_cdp, 1)
        self.btn_launch_edge = QPushButton("Launch Chrome")
        self.btn_launch_edge.setToolTip(
            "Launch Google Chrome with remote debugging enabled on the CDP port above"
        )
        self.btn_launch_edge.clicked.connect(self._launch_edge)
        self.btn_check_cdp = QPushButton("Check CDP")
        self.btn_check_cdp.setToolTip("Verify the browser is reachable at the CDP URL")
        self.btn_check_cdp.clicked.connect(self._check_cdp)
        cdp_row.addWidget(self.btn_launch_edge)
        cdp_row.addWidget(self.btn_check_cdp)
        layout.addRow("CDP URL:", cdp_row)

        layout.addRow("Primary Case No.:", self.le_primary_case)
        layout.addRow("Plaintiff Name:", self.le_plaintiff)
        layout.addRow("Defendant Name:", self.le_defendant)
        layout.addRow("Plaintiff Counsel:", self.le_plaintiff_counsel)
        layout.addRow("Plaintiff Firm:", self.le_plaintiff_firm)
        layout.addRow("Defendant Counsel:", self.le_defendant_counsel)
        layout.addRow("Defendant Firm:", self.le_defendant_firm)
        layout.addRow("Judge:", self.le_judge)
        layout.addRow("Case No. (rules):", self.le_case_no)
        layout.addRow("Working ledger path:", self.le_working_ledger)
        layout.addRow("Confidence threshold:", self.sb_conf_threshold)
        layout.addRow("OCR empty-text threshold (chars):", self.sb_ocr_empty)
        layout.addRow("OCR low-text threshold (chars):", self.sb_ocr_low)
        layout.addRow("First-pages OCR window:", self.sb_ocr_window)
        layout.addRow("SMTP Host:", self.le_smtp_host)
        layout.addRow("SMTP Port:", self.le_smtp_port)
        layout.addRow("SMTP User:", self.le_smtp_user)
        layout.addRow("SMTP Password:", self.le_smtp_pass)
        layout.addRow("Recipients (comma-sep):", self.le_recipients)
        layout.addRow("Scrape delay min (s):", self.sb_delay_min)
        layout.addRow("Scrape delay max (s):", self.sb_delay_max)

        folder_row = QHBoxLayout()
        folder_row.addWidget(self.le_base_folder, 1)
        folder_row.addWidget(self.btn_browse)
        layout.addRow("Document folder:", folder_row)

        layout.addRow("", self.chk_schedule)
        sched_row = QHBoxLayout()
        sched_row.addWidget(QLabel("Min:"))
        sched_row.addWidget(self.sb_sched_min)
        sched_row.addWidget(QLabel("Max:"))
        sched_row.addWidget(self.sb_sched_max)
        sched_row.addStretch()
        layout.addRow("Run interval:", sched_row)

        row = QHBoxLayout()
        self.btn_save = QPushButton("Save Settings")
        self.btn_save.clicked.connect(self._save)
        self.btn_test_smtp = QPushButton("Test SMTP")
        self.btn_test_smtp.clicked.connect(self._test_smtp)
        row.addWidget(self.btn_save)
        row.addWidget(self.btn_test_smtp)
        row.addStretch()
        layout.addRow("", row)

        # ── Setup help ───────────────────────────────────────────────────────
        self.chk_advanced = QCheckBox("Show advanced tabs (Changes, Gmail)")
        layout.addRow("Tabs:", self.chk_advanced)
        layout.setRowVisible(self.chk_advanced, paths.is_frozen())   # installer-only
        help_row = QHBoxLayout()
        btn_check = QPushButton("Check my setup")
        btn_check.setToolTip("Checks Chrome, OCR tools, your documents folder and saved data.")
        btn_check.clicked.connect(self._check_setup)
        btn_diag = QPushButton("Copy diagnostics")
        btn_diag.setToolTip("Copies the end of the log so you can paste it into an email for help.")
        btn_diag.clicked.connect(self._copy_diagnostics)
        help_row.addWidget(btn_check)
        help_row.addWidget(btn_diag)
        help_row.addStretch()
        layout.addRow("Help:", help_row)

        # ── Developer Tools ──────────────────────────────────────────────────
        dev_box = QGroupBox("Developer Tools")
        dev_box.setCheckable(True)
        dev_box.setChecked(False)
        dev_lay = QFormLayout(dev_box)
        dev_lay.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        self.chk_verbose = QCheckBox("Write DEBUG log to _Intake/debug.log")
        dev_lay.addRow("Verbose logging:", self.chk_verbose)

        log_btns = QHBoxLayout()
        btn_open_log = QPushButton("Open Log File")
        btn_open_log.clicked.connect(self._open_log)
        btn_open_manifest = QPushButton("Open Manifest CSV")
        btn_open_manifest.clicked.connect(self._open_manifest)
        log_btns.addWidget(btn_open_log)
        log_btns.addWidget(btn_open_manifest)
        log_btns.addStretch()
        dev_lay.addRow("Logs:", log_btns)

        row1 = QHBoxLayout()
        btn_reset_normalize = QPushButton("Reset Normalize (keep Gmail files)")
        theme.variant(btn_reset_normalize, "danger-quiet")
        btn_reset_normalize.setToolTip(
            "Deletes 01_Originals/, manifest.csv, and non-Gmail files in 02_Normalized/.\n"
            "Gmail-imported files are preserved. Re-run Normalize to rebuild.")
        btn_reset_normalize.clicked.connect(self._reset_normalize)
        btn_reset_organized = QPushButton("Reset Organize (keep _Intake/)")
        theme.variant(btn_reset_organized, "danger-quiet")
        btn_reset_organized.setToolTip(
            "Deletes organized case folders. Leaves 02_Normalized/ intact.\n"
            "Re-run Scan & Organize to rebuild.")
        btn_reset_organized.clicked.connect(self._reset_organized)
        row1.addWidget(btn_reset_normalize)
        row1.addWidget(btn_reset_organized)
        row1.addStretch()
        dev_lay.addRow("Reset:", row1)

        row2 = QHBoxLayout()
        btn_clear_cache = QPushButton("Clear Scan Cache")
        theme.variant(btn_clear_cache, "danger-quiet")
        btn_clear_cache.setToolTip(
            "Clears the scan cache so all files are re-analyzed on the next scan.\n"
            "Use when files have been edited outside the app.")
        btn_clear_cache.clicked.connect(self._clear_scan_cache)
        row2.addWidget(btn_clear_cache)
        btn_reset_patterns = QPushButton("Reset Learned Patterns")
        theme.variant(btn_reset_patterns, "danger-quiet")
        btn_reset_patterns.setToolTip(
            "Clears the intake pattern library so Q&A asks about every file type again.")
        btn_reset_patterns.clicked.connect(self._reset_patterns)
        btn_reset_gmail = QPushButton("Reset Gmail Records")
        theme.variant(btn_reset_gmail, "danger-quiet")
        btn_reset_gmail.setToolTip(
            "Clears gmail_imports DB records so all messages show as New again.\n"
            "Files already in 02_Normalized/ are kept.")
        btn_reset_gmail.clicked.connect(self._reset_gmail_records)
        btn_reset_all = QPushButton("Full Reset")
        theme.variant(btn_reset_all, "danger-quiet")
        btn_reset_all.setToolTip("Deletes the entire case folder including _Intake/.")
        btn_reset_all.clicked.connect(self._reset_all)
        row2.addWidget(btn_reset_patterns)
        row2.addWidget(btn_reset_gmail)
        row2.addWidget(btn_reset_all)
        row2.addStretch()
        dev_lay.addRow("", row2)

        layout.addRow(dev_box)

        self._load()

    def _load(self):
        s = db.load_settings()
        self.le_cdp.setText(s.cdp_url)
        self.le_primary_case.setText(s.primary_case_no)
        self.le_plaintiff.setText(s.plaintiff_name)
        self.le_defendant.setText(s.defendant_name)
        self.le_plaintiff_counsel.setText(s.plaintiff_counsel)
        self.le_plaintiff_firm.setText(s.plaintiff_firm)
        self.le_defendant_counsel.setText(s.defendant_counsel)
        self.le_defendant_firm.setText(s.defendant_firm)
        self.le_judge.setText(s.judge_name)
        self.le_case_no.setText(s.case_no)
        self.le_working_ledger.setText(s.working_ledger_path)
        self.sb_conf_threshold.setValue(s.confidence_threshold)
        self.sb_ocr_empty.setValue(s.ocr_empty_text_threshold)
        self.sb_ocr_low.setValue(s.ocr_low_text_threshold)
        self.sb_ocr_window.setValue(s.first_pages_ocr_window)
        # Don't pre-fill API key for security — just show placeholder
        self.le_smtp_host.setText(s.smtp_host)
        self.le_smtp_port.setValue(s.smtp_port)
        self.le_smtp_user.setText(s.smtp_user)
        self.le_recipients.setText(s.notify_recipients)
        self.sb_delay_min.setValue(s.scrape_delay_min)
        self.sb_delay_max.setValue(s.scrape_delay_max)
        self.le_base_folder.setText(s.base_folder)
        self.chk_schedule.setChecked(bool(s.schedule_enabled))
        self.sb_sched_min.setValue(s.schedule_min_min)
        self.sb_sched_max.setValue(s.schedule_max_min)
        self.chk_verbose.setChecked(bool(s.dev_verbose))
        self.chk_advanced.setChecked(bool(s.advanced_mode))
        # Don't fill password fields from encrypted blobs for security

    def _save(self):
        s = db.load_settings()
        s.cdp_url           = self.le_cdp.text().strip()
        s.primary_case_no   = normalize_case_no(self.le_primary_case.text())
        s.plaintiff_name    = self.le_plaintiff.text().strip()
        s.defendant_name    = self.le_defendant.text().strip()
        s.plaintiff_counsel = self.le_plaintiff_counsel.text().strip()
        s.plaintiff_firm    = self.le_plaintiff_firm.text().strip()
        s.defendant_counsel = self.le_defendant_counsel.text().strip()
        s.defendant_firm    = self.le_defendant_firm.text().strip()
        s.judge_name        = self.le_judge.text().strip()
        s.case_no           = normalize_case_no(self.le_case_no.text())
        s.working_ledger_path = self.le_working_ledger.text().strip()
        s.confidence_threshold = self.sb_conf_threshold.value()
        s.ocr_empty_text_threshold = self.sb_ocr_empty.value()
        s.ocr_low_text_threshold = self.sb_ocr_low.value()
        s.first_pages_ocr_window = self.sb_ocr_window.value()
        s.smtp_host        = self.le_smtp_host.text().strip()
        s.smtp_port         = self.le_smtp_port.value()
        s.smtp_user         = self.le_smtp_user.text().strip()
        s.notify_recipients = self.le_recipients.text().strip()
        s.scrape_delay_min  = self.sb_delay_min.value()
        s.scrape_delay_max  = self.sb_delay_max.value()
        s.base_folder       = self.le_base_folder.text().strip()
        s.schedule_enabled  = 1 if self.chk_schedule.isChecked() else 0
        s.schedule_min_min  = self.sb_sched_min.value()
        s.schedule_max_min  = self.sb_sched_max.value()
        s.dev_verbose       = 1 if self.chk_verbose.isChecked() else 0
        s.advanced_mode     = 1 if self.chk_advanced.isChecked() else 0
        _apply_log_level(s.dev_verbose)

        pw = self.le_smtp_pass.text()
        if pw:
            try:
                s.smtp_password_enc = notify.encrypt_password(pw)
                self.le_smtp_pass.clear()
            except RuntimeError as exc:
                # Master passphrase unset — save the rest of the settings anyway
                # rather than losing every other edit in this dialog.
                QMessageBox.warning(self, "Password not saved", str(exc))

        db.save_settings(s)
        self.settings_saved.emit()
        QMessageBox.information(self, "Saved", "Settings saved.")

    def _check_setup(self):
        checks = setup_check.run_checks(self.le_base_folder.text().strip(),
                                        self.le_cdp.text().strip() or "http://127.0.0.1:9222")
        QMessageBox.information(self, "Check my setup", format_checks(checks))

    def _copy_diagnostics(self):
        QApplication.clipboard().setText(setup_check.diagnostics_text())
        QMessageBox.information(self, "Copied",
            "The end of the log was copied. Paste it into an email to get help.")

    def _browse_folder(self):
        current = self.le_base_folder.text().strip() or str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "Select Document Base Folder", current)
        if folder:
            self.le_base_folder.setText(folder)

    def _launch_edge(self):
        """Same launch path and profile as the scraper's auto-launch (issue #18)."""
        cdp_url = self.le_cdp.text().strip() or "http://127.0.0.1:9222"
        if cdp_reachable(cdp_url):
            QMessageBox.information(self, "Chrome Already Running",
                f"Chrome is already reachable at {cdp_url}.")
            return
        try:
            ensure_debug_browser(cdp_url, log.info)
        except RuntimeError as exc:
            QMessageBox.warning(self, "Chrome Not Launched", str(exc))
            return
        QMessageBox.information(self, "Chrome Launched",
            f"Chrome launched with remote debugging at {cdp_url}.\n"
            "Navigate to the Tyler portal and solve any CAPTCHA before running a search.")

    def _check_cdp(self):
        import urllib.request, urllib.error
        cdp_url = self.le_cdp.text().strip() or "http://127.0.0.1:9222"
        try:
            with urllib.request.urlopen(f"{cdp_url}/json/version", timeout=3) as resp:
                data = json.loads(resp.read())
            browser = data.get("Browser", "Unknown browser")
            QMessageBox.information(self, "CDP Reachable",
                f"Connected.\n{browser}")
        except urllib.error.URLError:
            QMessageBox.warning(self, "CDP Not Reachable",
                f"Could not connect to {cdp_url}.\n\n"
                "Click 'Launch Chrome' to start Chrome with remote debugging,\n"
                "or launch it manually:\n\n"
                "chrome --remote-debugging-port=9222 --user-data-dir=%LOCALAPPDATA%\\pro-se-engine\\chrome-debug")
        except Exception as exc:
            QMessageBox.critical(self, "CDP Error", str(exc))

    def _test_smtp(self):
        self._save()
        s = db.load_settings()
        test_change = models.ChangeRecord(
            id=None, run_id=0, case_number="TEST-000",
            change_type="new", old_value=None, new_value="SMTP test",
            detected_at=datetime.now().isoformat(),
        )
        try:
            notify.send_notification(s, [test_change])
            QMessageBox.information(self, "SMTP Test", "Test email sent successfully.")
        except Exception as exc:
            QMessageBox.critical(self, "SMTP Test Failed", str(exc))

    # ── Dev tools ────────────────────────────────────────────────────────────

    def _case_root(self) -> Optional[Path]:
        s = db.load_settings()
        if not s.base_folder or not s.primary_case_no:
            QMessageBox.warning(self, "Settings Required",
                "Set Document Folder and Primary Case No. first.")
            return None
        from app import filestore
        return filestore.get_case_root(s.base_folder, s.primary_case_no)

    def _open_log(self):
        p = _LOG_PATH
        if not p.exists():
            QMessageBox.information(self, "No Log",
                f"Log file not found:\n{p}\n\n"
                "Enable verbose logging, Save Settings, then run a scan.")
            return
        import os
        os.startfile(str(p))

    def _open_manifest(self):
        root = self._case_root()
        if root is None:
            return
        p = root / '_Intake' / 'manifest.csv'
        if not p.exists():
            QMessageBox.information(self, "No Manifest", f"manifest.csv not found:\n{p}\n\nRun Normalize first.")
            return
        import os
        os.startfile(str(p))

    def _reset_organized(self):
        root = self._case_root()
        if root is None:
            return
        intake = root / '_Intake'
        reply = QMessageBox.question(
            self, "Delete Organized Files",
            f"Delete all organized files in:\n{root}\n\n"
            f"_Intake/ (normalized files) will be KEPT.\n\n"
            "This cannot be undone. Continue?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        import shutil
        errors = []
        for item in root.iterdir():
            if item.resolve() == intake.resolve():
                continue
            try:
                if item.is_dir():
                    shutil.rmtree(item)
                else:
                    item.unlink()
            except Exception as exc:
                errors.append(str(exc))
        msg = "Organized files deleted. _Intake/ preserved."
        if errors:
            msg += f"\n\nErrors ({len(errors)}):\n" + "\n".join(errors[:5])
        QMessageBox.information(self, "Reset Complete", msg)

    def _reset_normalize(self):
        root = self._case_root()
        if root is None:
            return
        intake       = root / '_Intake'
        originals    = intake / '01_Originals'
        normalized   = intake / '02_Normalized'
        manifest     = intake / 'manifest.csv'

        # Build set of Gmail-imported file paths to protect
        import json as _json
        gmail_files: set = set()
        for rec in db.get_gmail_imports():
            for p in _json.loads(rec.get('files_json', '[]')):
                gmail_files.add(Path(p).resolve())

        reply = QMessageBox.question(
            self, "Reset Normalize",
            f"This will delete:\n"
            f"  • {originals}\n"
            f"  • {manifest}\n"
            f"  • Non-Gmail files in {normalized}\n\n"
            f"Gmail-imported files ({len(gmail_files)}) will be preserved.\n\n"
            "Cannot be undone. Continue?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        import shutil
        errors = []
        deleted = 0

        # Delete 01_Originals entirely
        if originals.exists():
            try:
                shutil.rmtree(originals)
            except Exception as exc:
                errors.append(str(exc))

        # Delete manifest
        if manifest.exists():
            try:
                manifest.unlink()
            except Exception as exc:
                errors.append(str(exc))

        # Delete non-Gmail files from 02_Normalized
        if normalized.exists():
            for f in list(normalized.iterdir()):
                if not f.is_file():
                    continue
                if f.resolve() in gmail_files:
                    continue
                try:
                    f.unlink()
                    deleted += 1
                except Exception as exc:
                    errors.append(str(exc))

        msg = f"Normalize reset. {deleted} file(s) removed from 02_Normalized/. Gmail files preserved."
        if errors:
            msg += f"\n\nErrors:\n" + "\n".join(errors[:5])
        QMessageBox.information(self, "Reset Complete", msg)

    def _clear_scan_cache(self):
        reply = QMessageBox.question(
            self, "Clear Scan Cache",
            "Clear the scan cache?\n\n"
            "All files will be re-analyzed on the next scan.\n"
            "This is useful if files were edited outside the app.",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        db.clear_scan_cache()
        QMessageBox.information(self, "Cache Cleared",
            "Scan cache cleared. Next scan will re-analyze all files.")

    def _reset_patterns(self):
        reply = QMessageBox.question(
            self, "Reset Learned Patterns",
            "Clear all learned document patterns?\n\n"
            "The Q&A step will ask about every file type again on the next scan.\n\n"
            "Cannot be undone.",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        with db._conn() as con:
            con.execute("DELETE FROM intake_patterns")
        QMessageBox.information(self, "Reset Complete",
            "Pattern library cleared. Next scan will ask Q&A for all file types.")

    def _reset_gmail_records(self):
        reply = QMessageBox.question(
            self, "Reset Gmail Records",
            "Clear all Gmail import records from the database?\n\n"
            "Files already in 02_Normalized/ are kept.\n"
            "All messages will show as 'New' on the next search.\n\n"
            "Cannot be undone.",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        with db._conn() as con:
            con.execute("DELETE FROM gmail_imports")
        QMessageBox.information(self, "Reset Complete",
            "Gmail import records cleared. Files in 02_Normalized/ are untouched.")

    def _reset_all(self):
        root = self._case_root()
        if root is None:
            return
        reply = QMessageBox.question(
            self, "Full Reset",
            f"DELETE EVERYTHING in:\n{root}\n\n"
            "This includes _Intake/, all normalized files, manifest.csv, and all organized files.\n\n"
            "This cannot be undone. Are you sure?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        # Second confirmation for full wipe
        reply2 = QMessageBox.question(
            self, "Full Reset — Confirm",
            "Last chance. Permanently delete the entire case folder?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply2 != QMessageBox.Yes:
            return
        import shutil
        try:
            shutil.rmtree(root)
            QMessageBox.information(self, "Reset Complete", f"Deleted:\n{root}")
        except Exception as exc:
            QMessageBox.critical(self, "Reset Failed", str(exc))


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("NC Pro-Se Litigation Engine")
        # Never open larger than the usable screen (large Windows text/scale sizes shrink it).
        # resize() sets the inside of the window; the title bar and borders come on top,
        # so leave room for them here and fit the real frame once it exists (_fit_to_screen).
        avail = self.screen().availableGeometry()
        self.resize(min(1100, avail.width() - 16), min(750, avail.height() - 48))
        self._placed = False

        # DB must exist before any tab tries to query it
        db.init_db()
        stale = db.mark_stale_runs()
        if stale:
            log.warning('Marked %d interrupted run(s) as error', stale)

        # debug.log is always on; verbose (restored from last session) adds DEBUG
        s = db.load_settings()
        _apply_log_level(s.dev_verbose)

        # Central splitter: tabs on top, log on bottom
        splitter = QSplitter(Qt.Vertical)
        self.setCentralWidget(splitter)

        # Tab widget
        self.tabs = QTabWidget()
        self.tab_search   = SearchTab()
        self.tab_results  = ResultsTab()
        self.tab_changes  = ChangesTab()
        self.tab_settings = SettingsTab()
        self.tab_intake   = IntakeTab()
        self.tab_gmail    = GmailTab()
        self.tabs.addTab(self.tab_search,   "Search")
        self.tabs.addTab(self.tab_results,  "Results")
        self.tabs.addTab(self.tab_changes,  "Changes")
        self.tabs.addTab(self.tab_settings, "Settings")
        self.tabs.addTab(self.tab_intake,   "Intake")
        self.tabs.addTab(self.tab_gmail,    "Gmail")

        # After Import All New completes, auto-switch to Intake and start scan
        self.tab_gmail.request_scan.connect(self._on_gmail_import_complete)
        splitter.addWidget(self.tabs)

        # Log pane
        log_widget = QWidget()
        log_layout = QVBoxLayout(log_widget)
        log_layout.setContentsMargins(4, 2, 4, 2)
        log_label = QLabel("Log")
        theme.role(log_label, "muted")
        log_layout.addWidget(log_label)
        self.log_pane = QPlainTextEdit()
        self.log_pane.setReadOnly(True)
        self.log_pane.setMaximumBlockCount(2000)
        self.log_pane.setObjectName("logPane")
        self.log_pane.setFont(theme.mono_font(9))
        log_layout.addWidget(self.log_pane)
        splitter.addWidget(log_widget)
        splitter.setSizes([560, 180])
        splitter.setHandleWidth(6)
        splitter.setChildrenCollapsible(False)
        self.log_pane.setMinimumHeight(60)

        # Status bar
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("Ready")

        # Wire up log handler
        self._log_handler = _QtLogHandler()
        self._log_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))
        self._log_handler.message.connect(self._append_log)
        # Scraper messages already reach the pane via the worker's log_cb.
        self._log_handler.addFilter(lambda rec: rec.name != RUN_LOGGER_NAME)
        logging.getLogger().addHandler(self._log_handler)

        # Worker
        self._worker: Optional[ScrapeWorker] = None

        # Scheduler state
        self._schedule_timer = QTimer(self)
        self._schedule_timer.setSingleShot(True)
        self._schedule_timer.timeout.connect(self._scheduled_run)
        self._pending_searches: List[models.SavedSearch] = []
        self._is_scheduled_run = False

        # Wire search tab and settings
        self.tab_search.run_requested.connect(self._start_run)
        self.tab_search.print_requested.connect(self._start_print_run)
        self.tab_settings.settings_saved.connect(self._on_settings_saved)
        self._apply_tab_mode()

        self._reload_all_searches()

        # Start auto-schedule if enabled in settings
        settings = db.load_settings()
        if settings.schedule_enabled:
            self._restart_schedule_timer()

    # ------------------------------------------------------------------ #

    def _append_log(self, msg: str):
        self.log_pane.appendPlainText(msg)

    def log(self, msg: str):
        self._append_log(f"{datetime.now().strftime('%H:%M:%S')} {msg}")

    def _reload_all_searches(self):
        self.tab_results.reload_searches()
        self.tab_changes.reload_searches()

    # ------------------------------------------------------------------ #
    # Run lifecycle                                                         #
    # ------------------------------------------------------------------ #

    def _start_run(self, search: models.SavedSearch, settings: models.Settings):
        if self._worker and self._worker.isRunning():
            QMessageBox.warning(self, "Busy", "A scrape run is already in progress.")
            return

        self._worker = ScrapeWorker(search, settings, parent=self)
        self._worker.log_line.connect(self._append_log)
        self._worker.progress.connect(self.tab_search.update_progress)
        self._worker.case_saved.connect(self.tab_results.append_case)
        self._worker.captcha_needed.connect(self._show_captcha_dialog)
        self._worker.finished_run.connect(self._on_run_finished)
        self._worker.error.connect(self._on_run_error)
        self._worker.finished.connect(self.tab_search.worker_done)

        self.tab_search.start_worker(self._worker)
        self.status_bar.showMessage(f"Running: {search.label} ...")
        self._worker.start()

    def _show_captcha_dialog(self):
        dlg = CaptchaDialog(self)
        dlg.exec()
        if self._worker:
            self._worker.captcha_resolved()

    def _start_print_run(self, search: models.SavedSearch,
                         settings: models.Settings, dest_folder: str):
        if self._worker and self._worker.isRunning():
            QMessageBox.warning(self, "Busy", "A scrape run is already in progress.")
            return
        self._worker = ScrapeWorker(search, settings, parent=self,
                                    mode="print", dest_folder=dest_folder)
        self._worker.log_line.connect(self._append_log)
        self._worker.progress.connect(self.tab_search.update_progress)
        self._worker.captcha_needed.connect(self._show_captcha_dialog)
        self._worker.finished_run.connect(self._on_run_finished)
        self._worker.error.connect(self._on_run_error)
        self._worker.finished.connect(self.tab_search.worker_done)
        self.tab_search.start_worker(self._worker)
        self._worker.start()

    def _on_run_finished(self, run_id: int, changes: int):
        if run_id < 0:   # docket-print run: no run record, no change diffing
            self.status_bar.showMessage("Docket print complete — see log for the saved/failed summary.")
            self.log("Docket print run finished.")
            return
        self.status_bar.showMessage(f"Run complete. Changes: {changes}")
        self.log(f"Run {run_id} finished. {changes} change(s) detected.")
        self.tab_changes.refresh_after_run(run_id)
        if changes > 0:
            self.tabs.setCurrentWidget(self.tab_changes)
        self._reload_all_searches()

        # If more searches are queued (scheduled batch), run the next one
        if self._pending_searches:
            next_search = self._pending_searches.pop(0)
            self._start_run(next_search, db.load_settings())
        elif self._is_scheduled_run:
            self._is_scheduled_run = False
            self._restart_schedule_timer()

    def _scheduled_run(self):
        settings = db.load_settings()
        if not settings.schedule_enabled:
            return
        if self._worker and self._worker.isRunning():
            # Already busy; try again in 15 minutes
            self._schedule_timer.start(15 * 60 * 1000)
            return
        searches = db.get_searches()
        if not searches:
            self._restart_schedule_timer()
            return
        self.log("Auto-schedule: starting run for all saved searches.")
        self._is_scheduled_run = True
        self._pending_searches = list(searches[1:])
        self._start_run(searches[0], settings)

    def _on_gmail_import_complete(self, normalized_dir: str):
        """Switch to Intake tab and auto-start scan after Gmail Import All New.
        Sets _norm_folder directly so the source combo (original messy folder) is preserved."""
        intake_idx = self.tabs.indexOf(self.tab_intake)
        self.tabs.setCurrentIndex(intake_idx)
        self.tab_intake._norm_folder = normalized_dir
        self.tab_intake.btn_scan.setEnabled(True)
        self.tab_intake.lbl_norm_status.setText(
            f'Gmail import complete — scanning {normalized_dir}')
        self.tab_intake._scan()

    def _apply_tab_mode(self):
        """Simple mode hides the Changes and Gmail tabs; Settings → advanced shows them."""
        # Packaged app only; running from source always shows every tab.
        advanced = (not paths.is_frozen()) or bool(db.load_settings().advanced_mode)
        for tab in (self.tab_changes, self.tab_gmail):
            self.tabs.setTabVisible(self.tabs.indexOf(tab), advanced)

    def _on_settings_saved(self):
        self._apply_tab_mode()
        settings = db.load_settings()
        if settings.schedule_enabled:
            self._restart_schedule_timer()
        else:
            self._schedule_timer.stop()
            self.log("Auto-schedule disabled.")

    def _restart_schedule_timer(self):
        settings = db.load_settings()
        if not settings.schedule_enabled:
            return
        lo = max(5, settings.schedule_min_min)
        hi = max(lo, settings.schedule_max_min)
        mins = random.randint(lo, hi)
        self.log(f"Next auto-run in {mins} min ({mins/60:.1f} h).")
        self._schedule_timer.start(mins * 60 * 1000)

    def _on_run_error(self, msg: str):
        self.status_bar.showMessage(f"Error: {msg}")
        self.log(f"ERROR: {msg}")
        if "ECONNREFUSED" in msg or "connect_over_cdp" in msg:
            cdp_url = db.load_settings().cdp_url
            QMessageBox.critical(
                self, "Browser Not Connected",
                f"Could not reach the browser at {cdp_url}.\n\n"
                "Chrome must be running with remote debugging enabled.\n\n"
                "Go to the Settings tab and click 'Launch Chrome', or run:\n\n"
                "  chrome --remote-debugging-port=9222 --user-data-dir=%LOCALAPPDATA%\\pro-se-engine\\chrome-debug\n\n"
                "Then navigate to the Tyler portal and try again."
            )

    def showEvent(self, event):
        super().showEvent(event)
        if not self._placed:
            self._placed = True
            QTimer.singleShot(0, self._fit_to_screen)  # frame size is known only after showing

    def _fit_to_screen(self):
        """Keep the whole window, title bar included, on the usable part of the screen."""
        if self.isMaximized() or self.isFullScreen():
            return
        avail = self.screen().availableGeometry()
        frame, inner = self.frameGeometry(), self.geometry()
        extra_w = frame.width() - inner.width()
        extra_h = frame.height() - inner.height()
        w = min(self.width(), avail.width() - extra_w)
        h = min(self.height(), avail.height() - extra_h)
        self.resize(w, h)
        x = avail.x() + (avail.width() - (w + extra_w)) // 2
        y = avail.y() + (avail.height() - (h + extra_h)) // 2
        self.move(max(avail.x(), x), max(avail.y(), y))  # move() places the frame's top-left

    def closeEvent(self, event):
        if self._worker and self._worker.isRunning():
            self._worker.stop()
            self._worker.wait(5000)  # give it up to 5 s to finish cleanly
        event.accept()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Dependency bootstrap
# ---------------------------------------------------------------------------

def _patch_system_paths() -> None:
    """Add known install locations for Tesseract and Ghostscript to PATH
    so they work even when the installer forgot to set PATH."""
    import glob
    import os

    candidates = list(paths.vendor_bin_dirs())   # bundled Tesseract / Ghostscript first

    # Ghostscript — versioned install dir on Windows
    for pattern in [
        r'C:\Program Files\gs\gs*\bin',
        r'C:\Program Files (x86)\gs\gs*\bin',
    ]:
        candidates.extend(glob.glob(pattern))

    # Tesseract — common install locations
    candidates += [
        r'C:\Program Files\Tesseract-OCR',
        r'C:\Program Files (x86)\Tesseract-OCR',
    ]

    current = os.environ.get('PATH', '')
    additions = [p for p in candidates
                 if os.path.isdir(p) and p not in current]
    if additions:
        os.environ['PATH'] = current + os.pathsep + os.pathsep.join(additions)


_patch_system_paths()

# import_name → pip package name
_REQUIRED_PACKAGES = {
    'fitz':      'pymupdf',
    'PIL':       'Pillow',
    'ocrmypdf':  'ocrmypdf',
    'docx':      'python-docx',
    'pptx':      'python-pptx',
    'openpyxl':  'openpyxl',
    'py7zr':     'py7zr',
    'anthropic': 'anthropic',
    'openai':    'openai',
}

# System binaries required but not pip-installable
_REQUIRED_BINARIES = {
    'tesseract': 'Tesseract OCR  →  winget install UB-Mannheim.TesseractOCR',
    'gswin64c':  'Ghostscript    →  winget install ArtifexSoftware.GhostScript',
}


def _check_and_install_deps(parent: QWidget) -> None:
    """Check for missing packages and offer to install them.
    Must be called after the event loop is running (use QTimer.singleShot).
    """
    import importlib.util
    import shutil

    missing = []
    if not paths.is_frozen():   # a packaged exe has its libraries built in; never pip-install there
        for import_name, pip_name in _REQUIRED_PACKAGES.items():
            try:
                if importlib.util.find_spec(import_name) is None:
                    missing.append(pip_name)
            except Exception:
                missing.append(pip_name)

    missing_bins = []
    for binary, install_hint in _REQUIRED_BINARIES.items():
        if shutil.which(binary) is None:
            missing_bins.append(install_hint)

    if not missing and not missing_bins:
        return

    sections = []
    if missing:
        sections.append('Python packages (will be installed automatically):\n' +
                        '\n'.join(f'  • {p}' for p in missing))
    if missing_bins:
        sections.append('System programs (manual install required):\n' +
                        '\n'.join(f'  • {h}' for h in missing_bins))

    msg = '\n\n'.join(sections)
    if missing_bins and not missing:
        QMessageBox.warning(parent, 'System Dependencies Missing',
            f'{msg}\n\nInstall the above, then restart the app.')
        return

    pkg_list = '\n'.join(f'  • {p}' for p in missing)
    bins_note = ('\n\nAlso install these system programs manually:\n' +
                 '\n'.join(f'  • {h}' for h in missing_bins)) if missing_bins else ''
    reply = QMessageBox.question(
        parent,
        'Missing Dependencies',
        f'The following packages are not installed:\n\n{pkg_list}{bins_note}\n\n'
        'Install Python packages now?',
        QMessageBox.Yes | QMessageBox.No,
    )
    if reply != QMessageBox.Yes:
        return

    dlg = QDialog(parent)
    dlg.setWindowTitle('Installing Dependencies…')
    dlg.setMinimumWidth(560)
    lay = QVBoxLayout(dlg)
    lay.addWidget(QLabel('Installing missing packages — please wait…'))
    log_box = QPlainTextEdit()
    log_box.setReadOnly(True)
    log_box.setMaximumBlockCount(2000)
    lay.addWidget(log_box)
    close_btn = QPushButton('Continue')
    close_btn.setEnabled(False)
    close_btn.clicked.connect(dlg.accept)
    lay.addWidget(close_btn)
    dlg.show()

    app = QApplication.instance()
    for pkg in missing:
        log_box.appendPlainText(f'\n▶ pip install {pkg}')
        app.processEvents()
        try:
            proc = subprocess.run(
                [sys.executable, '-m', 'pip', 'install', pkg],
                capture_output=True, text=True,
            )
            if proc.returncode == 0:
                log_box.appendPlainText(f'✓ {pkg} installed.')
            else:
                log_box.appendPlainText(f'ERROR:\n{proc.stderr.strip()}')
        except Exception as exc:
            log_box.appendPlainText(f'Failed: {exc}')
        app.processEvents()

    log_box.appendPlainText('\nDone. Some changes take effect on next launch.')
    close_btn.setEnabled(True)
    dlg.exec()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("NC Pro-Se Litigation Engine")
    app.setOrganizationName("pro-se-litigation-engine")
    theme.apply(app, os.environ.get("PRO_SE_ENGINE_THEME"))  # light | dark | unset = follow the OS
    win = MainWindow()
    win.show()
    def _first_run():
        # Installer-only: running from source (run.bat) never shows the wizard.
        if paths.is_frozen() and not db.load_settings().first_run_done:
            FirstRunWizard(win).exec()
            # Mark as seen even if the user cancelled, so it doesn't nag every launch.
            s = db.load_settings()
            s.first_run_done = 1
            db.save_settings(s)
    QTimer.singleShot(200, lambda: (_first_run(), _check_and_install_deps(win)))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
