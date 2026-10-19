"""File storage for NC Pro-Se Litigation Engine.

Naming: YYYY-MM-DD Case No. XXXXX Description[_OCR].ext
OCR copy gets _OCR suffix before extension, lives in same folder.
"""
from __future__ import annotations

import base64
import csv
import hashlib
import logging
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Tuple

log = logging.getLogger(__name__)
_WIN_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_MULTI_SPACE  = re.compile(r' {2,}')

FOLDER_MAP = {
    'docket':                    ['Docket'],
    'case_event':                ['Case Events'],
    'hearing_notice':            ['Hearings', 'Notices & Orders'],
    'hearing_audio':             ['Hearings', 'Audio'],
    'hearing_transcript':        ['Hearings', 'Transcripts'],
    'motion_filed':              ['Motions', 'Filed'],
    'motion_received':           ['Motions', 'Received'],
    'discovery_served':          ['Discovery', 'Served'],
    'discovery_received':        ['Discovery', 'Received'],
    'discovery_response':        ['Discovery', 'Responses'],
    'discovery_production':      ['Discovery', 'Productions'],
    'order':                     ['Orders'],
    'exhibit':                   ['Exhibits'],
    'email_inbound':             ['Correspondence', 'Email', 'Inbound'],
    'email_outbound':            ['Correspondence', 'Email', 'Outbound'],
    'letter_inbound':            ['Correspondence', 'Letters', 'Inbound'],
    'letter_outbound':           ['Correspondence', 'Letters', 'Outbound'],
    'financial_plaintiff_tax':      ['Financials', 'Plaintiff', 'Tax Returns'],
    'financial_plaintiff_w2':       ['Financials', 'Plaintiff', 'W2s'],
    'financial_plaintiff_bank':     ['Financials', 'Plaintiff', 'Bank Statements'],
    'financial_plaintiff_paystub':  ['Financials', 'Plaintiff', 'Paystubs'],
    'financial_plaintiff_other':    ['Financials', 'Plaintiff', 'Other'],
    'financial_defendant_tax':      ['Financials', 'Defendant', 'Tax Returns'],
    'financial_defendant_w2':       ['Financials', 'Defendant', 'W2s'],
    'financial_defendant_bank':     ['Financials', 'Defendant', 'Bank Statements'],
    'financial_defendant_paystub':  ['Financials', 'Defendant', 'Paystubs'],
    'financial_defendant_other':    ['Financials', 'Defendant', 'Other'],
    'screenshot_messages':        ['Evidence', 'Screenshots', 'Messages'],
    'screenshot':                ['Evidence', 'Screenshots'],
    'financial_unknown_tax':     ['Financials', '_Review', 'Tax Returns'],
    'financial_unknown_w2':      ['Financials', '_Review', 'W2s'],
    'financial_unknown_bank':    ['Financials', '_Review', 'Bank Statements'],
    'financial_unknown_paystub': ['Financials', '_Review', 'Paystubs'],
    'financial_unknown_other':   ['Financials', '_Review', 'Other'],
    'public_record':             ['Public Records'],
    'form_aoc':                  ['Forms', 'AOC'],
    'form_local_rule':           ['Forms', 'Local Rules'],
    'form_federal':              ['Forms', 'Federal'],
    'form_other':                ['Forms', 'Other'],
    'draft':                     ['Drafts'],
    'note':                      ['Notes'],
    'unknown':                   ['_Review'],
}

_CASE_TREE = [
    ['Docket'], ['Case Events'],
    ['Hearings', 'Audio'], ['Hearings', 'Transcripts'], ['Hearings', 'Notices & Orders'],
    ['Motions', 'Filed'], ['Motions', 'Received'],
    ['Discovery', 'Served'], ['Discovery', 'Received'],
    ['Discovery', 'Responses'], ['Discovery', 'Productions'],
    ['Orders'], ['Exhibits'],
    ['Correspondence', 'Email', 'Inbound'], ['Correspondence', 'Email', 'Outbound'],
    ['Correspondence', 'Letters', 'Inbound'], ['Correspondence', 'Letters', 'Outbound'],
    ['Financials', 'Plaintiff', 'Tax Returns'], ['Financials', 'Plaintiff', 'W2s'],
    ['Financials', 'Plaintiff', 'Bank Statements'], ['Financials', 'Plaintiff', 'Paystubs'],
    ['Financials', 'Plaintiff', 'Other'],
    ['Financials', 'Defendant', 'Tax Returns'], ['Financials', 'Defendant', 'W2s'],
    ['Financials', 'Defendant', 'Bank Statements'], ['Financials', 'Defendant', 'Paystubs'],
    ['Financials', 'Defendant', 'Other'],
    ['Financials', '_Review', 'Tax Returns'], ['Financials', '_Review', 'W2s'],
    ['Financials', '_Review', 'Bank Statements'], ['Financials', '_Review', 'Paystubs'],
    ['Financials', '_Review', 'Other'],
    ['Evidence', 'Screenshots', 'Messages'], ['Evidence', 'Screenshots'],
    ['Public Records'],
    ['Forms', 'AOC'], ['Forms', 'Local Rules'],
    ['Forms', 'Federal'], ['Forms', 'Other'],
    ['Drafts'],
    ['Notes'], ['Notes', 'Audits'], ['Notes', 'Cite Checks'],
    ['_Review'],
]

CSV_FIELDS = [
    'CaseNumber', 'County', 'Caption', 'Category', 'EventDate', 'EventIndex',
    'Description', 'CreatedDateTime', 'JudicialOfficer', 'FilingParty',
    'DownloadedDateTime', 'SourceUrl', 'LocalPath', 'SHA256',
]


# ---------------------------------------------------------------------------
# String helpers
# ---------------------------------------------------------------------------

def sanitize(s: str) -> str:
    return _MULTI_SPACE.sub(' ', _WIN_ILLEGAL.sub(' ', s)).strip()


def truncate(s: str, maxlen: int = 80) -> str:
    return sanitize(s)[:maxlen].rstrip()


def _to_iso(date_str: str) -> str:
    if not date_str:
        return ''
    if re.match(r'\d{4}-\d{2}-\d{2}', date_str):
        return date_str[:10]
    m = re.match(r'(\d{1,2})/(\d{1,2})/(\d{4})', date_str.strip())
    if m:
        return f'{m.group(3)}-{m.group(1).zfill(2)}-{m.group(2).zfill(2)}'
    return date_str.strip()


def _created_tag(dt_str: str) -> str:
    if not dt_str or dt_str.lower() in ('unknown', ''):
        return 'Created Unknown'
    for fmt in ('%m/%d/%Y %I:%M %p', '%m/%d/%Y %I:%M:%S %p',
                '%m/%d/%Y %H:%M', '%m/%d/%Y %H:%M:%S'):
        try:
            dt = datetime.strptime(dt_str.strip(), fmt)
            return f'Created {dt.strftime("%Y-%m-%d %H%M")}'
        except ValueError:
            pass
    return f'Created {sanitize(dt_str)}'


# ---------------------------------------------------------------------------
# Folder routing
# ---------------------------------------------------------------------------

def get_case_root(base: str, primary_case_no: str,
                  tracked_party: str = '', tracked_party_role: str = '',
                  tracked_case_no: str = '') -> Path:
    cn = sanitize(primary_case_no)
    root = Path(base) / f'Case No. {cn}'
    if tracked_party and tracked_case_no:
        role_tag = f' - {tracked_party_role}' if tracked_party_role else ''
        party_dir = sanitize(f'{tracked_party}{role_tag}')
        tcn = sanitize(tracked_case_no)
        root = root / 'Tracked Parties' / party_dir / 'Cases' / f'Case No. {tcn}'
    return root


def ensure_case_structure(case_root: Path) -> None:
    for parts in _CASE_TREE:
        d = case_root
        for p in parts:
            d = d / p
        d.mkdir(parents=True, exist_ok=True)


def get_dest_folder(case_root: Path, doc_type: str, account_name: str = '') -> Path:
    parts = FOLDER_MAP.get(doc_type, FOLDER_MAP['unknown'])
    dest = case_root
    for p in parts:
        dest = dest / p
    if account_name and 'Bank Statements' in str(dest):
        dest = dest / sanitize(account_name)
    dest.mkdir(parents=True, exist_ok=True)
    return dest


def ensure_case_dirs(base: str, case_number: str) -> Tuple[Path, Path, Path]:
    """Create and return (docket_dir, events_dir, hearings_dir) for a scraped case.

    Routes through FOLDER_MAP so the scraper lands documents in the same tree
    the intake pipeline uses: Docket/, Case Events/, Hearings/Notices & Orders/.
    """
    root = get_case_root(base, case_number)
    docket_dir   = get_dest_folder(root, 'docket')
    events_dir   = get_dest_folder(root, 'case_event')
    hearings_dir = get_dest_folder(root, 'hearing_notice')
    return docket_dir, events_dir, hearings_dir


# ---------------------------------------------------------------------------
# Filename builders
# ---------------------------------------------------------------------------

def build_filename(date_str: str, case_no: str, description: str,
                   ext: str, ocr: bool = False) -> str:
    d    = _to_iso(date_str) if date_str else 'Undated'
    cn   = truncate(sanitize(case_no), 40)
    desc = truncate(description, 80)
    sfx  = '_OCR' if ocr else ''
    return f'{d} Case No. {cn} {desc}{sfx}.{ext.lstrip(".")}'


def docket_filename(case_number: str) -> str:
    return build_filename(datetime.now().strftime('%Y-%m-%d'), case_number, 'Docket', 'pdf')


def docket_run_filename(date_str: str, description: str, case_number: str) -> str:
    """Filename for docket-print runs: YYYY-MM-DD-<Description>-CaseNo<number>.pdf.

    date_str '' -> 'Undated'. Description is sanitized and truncated so deep
    Cases\\CaseNo… trees stay inside Windows path limits.
    """
    d    = _to_iso(date_str) if date_str else 'Undated'
    desc = truncate(description, 60) or 'Document'
    cn   = sanitize(case_number)
    return f'{d}-{desc}-CaseNo{cn}.pdf'


def docket_run_case_dir(dest_root: Path, case_number: str) -> Path:
    """Per-case folder for docket-print runs: <dest>/Cases/CaseNo<number>/."""
    d = dest_root / 'Cases' / f'CaseNo{sanitize(case_number)}'
    d.mkdir(parents=True, exist_ok=True)
    return d


def event_filename(case_number: str, event_date: str, index: str,
                   description: str, created_str: str) -> str:
    d    = _to_iso(event_date)
    cn   = truncate(case_number, 40)
    idx  = index or 'Unknown'
    desc = truncate(description, 80)
    cre  = _created_tag(created_str)
    return f'{d} Case No. {cn} Event Index {idx} - {desc} - {cre}.pdf'


def hearing_filename(case_number: str, hearing_date: str,
                     description: str, created_str: str) -> str:
    d    = _to_iso(hearing_date)
    cn   = truncate(case_number, 40)
    desc = truncate(description, 80)
    cre  = _created_tag(created_str)
    return f'{d} Case No. {cn} Hearing - {desc} - {cre}.pdf'


# ---------------------------------------------------------------------------
# File I/O with hash dedup
# ---------------------------------------------------------------------------

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def save_file(dest: Path, source: Path) -> Tuple[Path, str]:
    """Copy source to dest. Skip if identical, version if changed."""
    new_hash = sha256_file(source)
    if dest.exists():
        if sha256_file(dest) == new_hash:
            return dest, new_hash
        for v in range(2, 100):
            candidate = dest.with_name(f'{dest.stem} v{v:02d}{dest.suffix}')
            if not candidate.exists():
                dest = candidate
                break
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, dest)
    return dest, new_hash


def save_pdf_bytes(dest: Path, data: bytes) -> Tuple[Path, str]:
    new_hash = hashlib.sha256(data).hexdigest()
    if dest.exists():
        if hashlib.sha256(dest.read_bytes()).hexdigest() == new_hash:
            return dest, new_hash
        for v in range(2, 100):
            candidate = dest.with_name(f'{dest.stem} v{v:02d}{dest.suffix}')
            if not candidate.exists():
                dest = candidate
                break
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return dest, new_hash


def pdf_via_cdp(page) -> bytes:
    """Print current page to PDF bytes via raw CDP (works in headed Chrome)."""
    client = page.context.new_cdp_session(page)
    try:
        result = client.send('Page.printToPDF', {
            'printBackground': True, 'preferCSSPageSize': True,
            'paperWidth': 8.5, 'paperHeight': 11,
            'marginTop': 0.4, 'marginBottom': 0.4,
            'marginLeft': 0.4, 'marginRight': 0.4,
        })
    finally:
        client.detach()
    data = result.get('data', '')
    if not data:
        raise RuntimeError('Page.printToPDF returned no data')
    return base64.b64decode(data)


# ---------------------------------------------------------------------------
# CSV index
# ---------------------------------------------------------------------------

def write_intake_report(results: list, case_root: Path) -> Path:
    """Write a CSV report of what was organized and where.
    results: list of (source_path, dest_or_error, category) tuples from execute_intake.
    Returns path to the written report.
    """
    ts   = datetime.now().strftime('%Y-%m-%d %H-%M')
    dest = case_root / f'Intake Report {ts}.csv'
    fields = ['SourcePath', 'SourceFilename', 'OrganizedPath', 'OrganizedFilename',
              'Status', 'Category']
    try:
        with dest.open('w', newline='', encoding='utf-8-sig') as f:
            w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
            w.writeheader()
            for src, organized, category in results:
                src_p  = Path(src)
                org_p  = Path(organized) if not organized.startswith('ERROR') else None
                w.writerow({
                    'SourcePath':       src,
                    'SourceFilename':   src_p.name,
                    'OrganizedPath':    organized if org_p else '',
                    'OrganizedFilename': org_p.name if org_p else '',
                    'Status':           category.upper(),
                    'Category':         category,
                })
    except OSError as exc:
        log.error('Intake report write failed: %s', exc)
    return dest


def update_csv_index(base: str, row: dict) -> None:
    csv_path = Path(base) / 'Case File Index.csv'
    write_header = not csv_path.exists()
    try:
        with csv_path.open('a', newline='', encoding='utf-8-sig') as f:
            w = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction='ignore')
            if write_header:
                w.writeheader()
            w.writerow({k: row.get(k, '') for k in CSV_FIELDS})
    except OSError as exc:
        log.error('CSV index write failed: %s', exc)
