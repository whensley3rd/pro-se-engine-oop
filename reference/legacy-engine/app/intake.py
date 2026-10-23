"""
Intake pipeline: scan a folder of disorganized case documents.

Phase 1 -scan_folder():
  Walk the folder, extract first-page text + thumbnail from every file.
  Detect date, party, account, doc_type from actual document content
  (not just filename -filenames are often garbage).

Phase 2 -group_items():
  Cluster IntakeItems by (doc_type, party, account_hint).
  Returns FileGroup list for the Review Queue.

Phase 3 -execute_intake():
  Copy accepted items to proposed destinations + OCR.
  Never touches originals.
"""
from __future__ import annotations

import collections
import hashlib
import logging
import os
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from app.models import FileGroup, IntakeItem, Settings
from app import filestore

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pattern library helpers
# ---------------------------------------------------------------------------

def make_pattern_key(page_text: str, source_path: str = '') -> str:
    """
    Fingerprint a document by its top content keywords + source subfolder.
    Two documents with the same fingerprint are treated as the same type.
    """
    # Content keywords
    words = re.findall(r'\b[a-zA-Z]{4,}\b', page_text.lower())
    stopwords = {
        'that', 'this', 'with', 'from', 'have', 'been', 'were', 'they',
        'their', 'will', 'which', 'when', 'also', 'such', 'each', 'into',
        'than', 'more', 'other', 'some', 'time', 'your', 'upon', 'herein',
        'thereof', 'shall', 'pursuant', 'said', 'above', 'below', 'court',
        'case', 'north', 'carolina', 'county', 'state', 'plaintiff',
        'defendant', 'attorney', 'hereby', 'thereof', 'wherein', 'hereof',
    }
    keywords = [w for w in words if w not in stopwords]
    top = [w for w, _ in collections.Counter(keywords).most_common(12)]

    # Source subfolder hint (e.g. "WF_Statements" is a strong signal)
    folder_hint = Path(source_path).parent.name.lower()[:30] if source_path else ''

    combined = ' '.join(sorted(top)) + '|' + folder_hint
    return hashlib.md5(combined.encode()).hexdigest()


def check_pattern(page_text: str, source_path: str = '') -> Optional[dict]:
    """Check pattern library. Returns match dict or None."""
    from app import db
    key = make_pattern_key(page_text, source_path)
    return db.match_pattern(key)


def save_pattern(item: IntakeItem) -> None:
    """Persist the user's answer as a reusable pattern."""
    from app import db
    key = make_pattern_key(item.page_text, item.source_path)
    folder_hint = Path(item.source_path).parent.name[:30]
    db.save_pattern(key, item.doc_type, item.party, item.account_name, folder_hint)

# ── Patterns ────────────────────────────────────────────────────────────────

_NC_CASE_RE = re.compile(r'\b(\d{2}[A-Z]{2,3}\d{5,9}(?:-\d{3})?)\b', re.IGNORECASE)

_DATE_PATTERNS = [
    re.compile(r'(\d{4})[-/\.](\d{2})[-/\.](\d{2})'),    # YYYY-MM-DD
    re.compile(r'(\d{2})[-/\.](\d{2})[-/\.](\d{4})'),    # MM-DD-YYYY
    re.compile(r'(\d{1,2})/(\d{1,2})/(\d{4})'),           # M/D/YYYY
    re.compile(r'(\w+ \d{1,2},? \d{4})'),                 # January 15, 2024
]

_MONTH_RE = re.compile(
    r'\b(january|february|march|april|may|june|july|august|september|'
    r'october|november|december)\s+(\d{1,2}),?\s+(\d{4})\b', re.IGNORECASE
)

_ACCT_RE  = re.compile(r'(?:account|acct|account\s+number|acct\s+#)[^\d]*(\d{4,})', re.IGNORECASE)
_LAST4_RE = re.compile(r'[xX*]{3,}\d{4}|ending\s+(?:in\s+)?(\d{4})', re.IGNORECASE)

# doc_type detection keywords (searched against full first-page text)
_TEXT_TYPE_RULES: List[Tuple[List[str], str]] = [
    (['register of actions', 'register of action', 'case events',
      'case summary'],                                         'docket'),
    (['notice of hearing', 'hearing notice', 'calendar notice',
      'webex notice', 'continuance notice', 'hearing scheduled',
      'reset by court'],                                       'hearing_notice'),
    (['verbatim transcript', 'official transcript', 'court reporter',
      'reporter\'s transcript'],                              'hearing_transcript'),
    (['response to interrogatories', 'answers to interrogatories',
      'objections to interrogatories'],                       'discovery_response'),
    (['response to request for production',
      'response to rfp'],                                     'discovery_response'),
    (['response to request for admission',
      'response to rfa'],                                     'discovery_response'),
    (['interrogatories to', 'interrogatories propounded',
      'set of interrogatories'],                              'discovery_received'),
    (['request for production', 'request to produce',
      'produce the following'],                               'discovery_received'),
    (['request for admission', 'admit that',
      'requests for admission'],                              'discovery_received'),
    (['production documents', 'bates', 'produced herewith'],  'discovery_production'),
    (['subpoena duces tecum', 'subpoena to appear',
      'you are commanded'],                                   'discovery_served'),
    (['w-2 wage', 'wages, tips', 'employer identification',
      'form w-2'],                                            'financial_unknown_w2'),
    (['form 1040', 'u.s. individual income tax',
      'irs', 'schedule c', 'schedule e', 'adjusted gross income',
      'federal income tax return'],                           'financial_unknown_tax'),
    (['account statement', 'statement of account',
      'available balance', 'beginning balance', 'ending balance',
      'deposits and other', 'withdrawals and other',
      'checking account', 'savings account'],                 'financial_unknown_bank'),
    (['earnings statement', 'pay statement', 'pay stub',
      'gross earnings', 'net pay', 'ytd gross', 'hours worked',
      'regular earnings', 'overtime'],                        'financial_unknown_paystub'),
    (['notice of appeal', 'notice of filing', 'notice of service',
      'notice of voluntary dismissal'],                       'case_event'),
    (['motion to', 'motion for', 'memorandum of law',
      'brief in support', 'memorandum in support',
      'plaintiff moves', 'defendant moves'],                  'motion_received'),
    (['it is ordered', 'it is hereby ordered', 'ordered that',
      'the court orders', 'the court finds', 'judgment entered',
      'decree of', 'temporary restraining order'],            'order'),
    (['this is to certify', 'certificate of service',
      'exhibit', 'attached hereto'],                          'exhibit'),
    (['affidavit of', 'sworn to before', 'notary public',
      'subscribed and sworn', 'under penalty of perjury'],    'exhibit'),
    (['pacer', 'united states district court', 'bankruptcy court',
      'case management/ecf'],                                 'public_record'),
    (['outbound email record'],                               'email_outbound'),
    (['inbound email record', 'email record'],                'email_inbound'),
    (['imessage', 'whatsapp', 'facebook messenger',
      'instagram', 'text message', 'sms',
      'delivered', 'read receipts', 'seen',
      'message screenshot'],                                  'screenshot_messages'),
]

IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.heic', '.bmp', '.tiff', '.tif'}
AUDIO_EXTS = {'.mp3', '.m4a', '.wav', '.ogg', '.aac', '.flac'}
SKIP_NAMES = {'.ds_store', 'thumbs.db', 'desktop.ini'}
SKIP_EXTS  = {'.tmp', '.lnk', '.url', '.pyc', '.pyo', '.db'}

# Labels for FileGroup display
_GROUP_LABELS: Dict[str, str] = {
    'docket':                    'Dockets / Registers of Actions',
    'case_event':                'Case Events',
    'hearing_notice':            'Hearing Notices & Calendar Entries',
    'hearing_audio':             'Hearing Audio Recordings',
    'hearing_transcript':        'Hearing Transcripts',
    'motion_filed':              'Motions (Filed by Us)',
    'motion_received':           'Motions (Filed Against Us)',
    'discovery_served':          'Discovery (Served by Us)',
    'discovery_received':        'Discovery (Received)',
    'discovery_response':        'Discovery Responses',
    'discovery_production':      'Document Productions',
    'order':                     'Court Orders & Judgments',
    'exhibit':                   'Exhibits & Affidavits',
    'email_inbound':             'Inbound Email',
    'email_outbound':            'Outbound Email',
    'letter_inbound':            'Inbound Letters',
    'letter_outbound':           'Outbound Letters',
    'financial_unknown_tax':     'Financial -Tax Returns (Party Unknown)',
    'financial_unknown_w2':      'Financial -W2s (Party Unknown)',
    'financial_unknown_bank':    'Financial -Bank Statements (Party Unknown)',
    'financial_unknown_paystub': 'Financial -Paystubs (Party Unknown)',
    'financial_unknown_other':   'Financial -Other (Party Unknown)',
    'financial_plaintiff_tax':   'Plaintiff -Tax Returns',
    'financial_plaintiff_w2':    'Plaintiff -W2s',
    'financial_plaintiff_bank':  'Plaintiff -Bank Statements',
    'financial_plaintiff_paystub': 'Plaintiff -Paystubs',
    'financial_plaintiff_other': 'Plaintiff -Other Financial',
    'financial_defendant_tax':   'Defendant -Tax Returns',
    'financial_defendant_w2':    'Defendant -W2s',
    'financial_defendant_bank':  'Defendant -Bank Statements',
    'financial_defendant_paystub': 'Defendant -Paystubs',
    'financial_defendant_other': 'Defendant -Other Financial',
    'public_record':             'Public Records / PACER',
    'screenshot_messages':       'Screenshots — Text / Message Conversations',
    'screenshot':                'Screenshots — General',
    'draft':                     'Drafts',
    'note':                      'Notes',
    'unknown':                   'Unidentified -Needs Review',
}


# ── First-page extraction ────────────────────────────────────────────────────

def extract_page_data(path: Path, with_thumbnail: bool = False) -> Tuple[str, bytes]:
    """
    Extract first-page text from a file.
    Thumbnail is only generated when with_thumbnail=True (deferred by default).
    Returns (text, thumbnail_bytes).
    """
    text  = ''
    thumb = b''
    ext   = path.suffix.lower()

    if ext == '.pdf':
        text, thumb = _extract_pdf(path, with_thumbnail)
    elif ext in IMAGE_EXTS:
        text, thumb = _extract_image(path, with_thumbnail)
    elif ext in {'.docx', '.doc'}:
        text = _extract_docx(path)
    elif ext in {'.xlsx', '.xls'}:
        text = _extract_xlsx(path)
    elif ext in {'.pptx', '.ppt'}:
        text = _extract_pptx(path)
    elif ext == '.eml':
        text = _extract_eml(path)
    elif ext == '.txt':
        try:
            text = path.read_text(errors='ignore')[:2000]
        except Exception:
            pass

    return text[:2000], thumb


def get_thumbnail(source_path: str) -> bytes:
    """Generate thumbnail on demand for the Q&A/Review panel."""
    path = Path(source_path)
    if not path.exists():
        return b''
    ext = path.suffix.lower()
    try:
        if ext == '.pdf':
            _, thumb = _extract_pdf(path, with_thumbnail=True)
        elif ext in IMAGE_EXTS:
            _, thumb = _extract_image(path, with_thumbnail=True)
        else:
            thumb = b''
    except Exception:
        thumb = b''
    return thumb


def _extract_docx(path: Path) -> str:
    try:
        import docx
        doc = docx.Document(str(path))
        return '\n'.join(p.text for p in doc.paragraphs if p.text.strip())[:2000]
    except ImportError:
        log.warning('python-docx not installed — cannot extract text from %s', path.name)
    except Exception as exc:
        log.debug('DOCX extract failed %s: %s', path.name, exc)
    return ''


def _extract_xlsx(path: Path) -> str:
    try:
        import openpyxl
        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
        ws = wb.active
        lines = []
        for row in ws.iter_rows(max_row=50, values_only=True):
            row_text = '  '.join(str(v) for v in row if v is not None)
            if row_text.strip():
                lines.append(row_text)
        wb.close()
        return '\n'.join(lines)[:2000]
    except Exception as exc:
        log.debug('XLSX extract failed %s: %s', path.name, exc)
    return ''


def _extract_pptx(path: Path) -> str:
    try:
        from pptx import Presentation
        prs = Presentation(str(path))
        lines = []
        for slide in prs.slides:
            for shape in slide.shapes:
                if hasattr(shape, 'text') and shape.text.strip():
                    lines.append(shape.text)
        return '\n'.join(lines)[:2000]
    except ImportError:
        log.warning('python-pptx not installed — cannot extract text from %s', path.name)
    except Exception as exc:
        log.debug('PPTX extract failed %s: %s', path.name, exc)
    return ''


def _extract_eml(path: Path) -> str:
    try:
        import email as email_lib
        msg = email_lib.message_from_bytes(path.read_bytes())
        lines = [
            f'From: {msg.get("From", "")}',
            f'To: {msg.get("To", "")}',
            f'Date: {msg.get("Date", "")}',
            f'Subject: {msg.get("Subject", "")}',
            '',
        ]
        for part in msg.walk():
            if part.get_content_type() == 'text/plain':
                payload = part.get_payload(decode=True)
                if payload:
                    lines += payload.decode(errors='ignore').splitlines()[:100]
                break
        return '\n'.join(lines)[:2000]
    except Exception as exc:
        log.debug('EML extract failed %s: %s', path.name, exc)
    return ''


def _extract_pdf(path: Path, with_thumbnail: bool = False) -> Tuple[str, bytes]:
    try:
        import fitz
        doc = fitz.open(str(path))
        if not doc.page_count:
            return '', b''
        page = doc[0]

        text = page.get_text()
        if len(text.strip()) < 30:
            try:
                pix_ocr = page.get_pixmap(dpi=150)
                ocr_pdf = fitz.open('pdf', pix_ocr.pdfocr_tobytes())
                text = ocr_pdf[0].get_text()
            except Exception:
                pass

        thumb = b''
        if with_thumbnail:
            pix   = page.get_pixmap(dpi=72)
            thumb = pix.tobytes('png')
        doc.close()
        return text, thumb
    except ImportError:
        return '', b''
    except Exception as exc:
        log.debug('PDF extract failed %s: %s', path.name, exc)
        return '', b''


def _extract_image(path: Path, with_thumbnail: bool = False) -> Tuple[str, bytes]:
    try:
        import fitz
        doc = fitz.open(str(path))
        if not doc.page_count:
            return '', b''
        page = doc[0]
        try:
            pix  = page.get_pixmap(dpi=150)
            text = fitz.open('pdf', pix.pdfocr_tobytes())[0].get_text()
        except Exception:
            text = ''
        thumb = b''
        if with_thumbnail:
            pix_thumb = page.get_pixmap(dpi=72)
            thumb     = pix_thumb.tobytes('png')
        doc.close()
        return text, thumb
    except Exception as exc:
        log.debug('Image extract failed %s: %s', path.name, exc)
        return '', b''


# ── Metadata detection from text ────────────────────────────────────────────

def detect_date_from_text(text: str) -> str:
    """Extract the most prominent date from document text."""
    # Month-name format first (most reliable in legal docs)
    m = _MONTH_RE.search(text)
    if m:
        months = {'january':1,'february':2,'march':3,'april':4,'may':5,'june':6,
                  'july':7,'august':8,'september':9,'october':10,'november':11,'december':12}
        mo = months.get(m.group(1).lower(), 0)
        if mo:
            try:
                return f'{int(m.group(3)):04d}-{mo:02d}-{int(m.group(2)):02d}'
            except ValueError:
                pass

    # Numeric patterns
    for pat in _DATE_PATTERNS[:3]:
        m2 = pat.search(text)
        if not m2:
            continue
        g = m2.groups()
        try:
            if len(g[0]) == 4:
                y, mo, d = int(g[0]), int(g[1]), int(g[2])
            elif len(g[2]) == 4:
                y, mo, d = int(g[2]), int(g[0]), int(g[1])
            else:
                continue
            if 1990 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31:
                return f'{y:04d}-{mo:02d}-{d:02d}'
        except (ValueError, IndexError):
            pass
    return ''


_BANK_NAMES = [
    ('navy federal', 'Navy Federal'), ('wells fargo', 'Wells Fargo'),
    ('bank of america', 'Bank of America'), ('chase bank', 'Chase'),
    ('jpmorgan', 'Chase'), ('citibank', 'Citibank'), ('td bank', 'TD Bank'),
    ('us bank', 'US Bank'), ('pnc bank', 'PNC'), ('capital one', 'Capital One'),
    ('ally bank', 'Ally'), ('discover bank', 'Discover'),
    ('american express', 'Amex'), ('fidelity', 'Fidelity'),
    ('vanguard', 'Vanguard'), ('schwab', 'Schwab'),
    ('morgan stanley', 'Morgan Stanley'), ('merrill lynch', 'Merrill Lynch'),
    ('edward jones', 'Edward Jones'), ('truist', 'Truist'),
    ('regions bank', 'Regions'), ('fifth third', 'Fifth Third'),
    ('huntington', 'Huntington'), ('keybank', 'KeyBank'),
    ('citizens bank', 'Citizens'), ('synchrony', 'Synchrony'),
    ('usaa', 'USAA'), ('sofi', 'SoFi'), ('marcus', 'Marcus'),
    ('first national', 'First National'), ('suntrust', 'SunTrust'),
]


def detect_bank_name_from_text(text: str) -> str:
    tl = text.lower()
    for pattern, name in _BANK_NAMES:
        if pattern in tl:
            return name
    return ''


def detect_account_from_text(text: str) -> str:
    """Return 'BankName Acct-XXXX' if detectable, else 'Acct-XXXX', else ''."""
    bank = detect_bank_name_from_text(text)
    last4 = ''
    m = _ACCT_RE.search(text)
    if m:
        raw = m.group(1)
        last4 = f'Acct-{raw[-4:]}' if len(raw) > 4 else f'Acct-{raw}'
    else:
        m2 = _LAST4_RE.search(text)
        if m2:
            last4 = f'Acct-{m2.group(1) or m2.group(0)[-4:]}'
    if bank and last4:
        return f'{bank} {last4}'
    return bank or last4


def detect_party_from_text(text: str, settings: Settings,
                           source_path: str = '') -> str:
    """Match plaintiff/defendant from document text, filename, and folder name.
    Checks full name first, then last name only, then folder hints.
    Returns 'Plaintiff', 'Defendant', or ''.
    """
    tl = text.lower()

    def _name_variants(full_name: str):
        """Full name + last name alone."""
        parts = [full_name.lower()]
        last = full_name.strip().split()[-1].lower() if full_name.strip() else ''
        if last and len(last) > 2:
            parts.append(last)
        return parts

    # Text match — defendant checked first so plaintiff name wins on shared docs
    if settings.defendant_name:
        if any(v in tl for v in _name_variants(settings.defendant_name)):
            # Make sure plaintiff name isn't also present (plaintiff name takes priority)
            if not (settings.plaintiff_name and
                    any(v in tl for v in _name_variants(settings.plaintiff_name))):
                return 'Defendant'
    if settings.plaintiff_name:
        if any(v in tl for v in _name_variants(settings.plaintiff_name)):
            return 'Plaintiff'

    # Folder / filename hint (e.g. source folder named "Plaintiff Docs" or "Winston")
    path_lower = (source_path or '').lower().replace('\\', '/').replace('_', ' ')
    if settings.plaintiff_name:
        for v in _name_variants(settings.plaintiff_name):
            if v in path_lower:
                return 'Plaintiff'
    if settings.defendant_name:
        for v in _name_variants(settings.defendant_name):
            if v in path_lower:
                return 'Defendant'
    if 'plaintiff' in path_lower:
        return 'Plaintiff'
    if 'defendant' in path_lower:
        return 'Defendant'

    return ''


def detect_type_from_text(text: str, ext: str) -> str:
    if ext in AUDIO_EXTS:
        return 'hearing_audio'
    tl = text.lower()
    for keywords, doc_type in _TEXT_TYPE_RULES:
        if any(kw in tl for kw in keywords):
            return doc_type
    # Raw image files with no recognizable text are almost certainly screenshots
    if ext in IMAGE_EXTS and not tl.strip():
        return 'screenshot'
    return 'unknown'


def _detect_date_from_name(filename: str, mtime: Optional[float] = None) -> Optional[str]:
    """Extract date from filename with strict pattern priority.
    Returns 'YYYY-MM-DD' or None (never falls back to mtime).

    Priority:
      1. YYYY-MM-DD or YYYY_MM_DD
      2. Standalone YYYY (→ YYYY-01-01)
      3. MM-DD-YY or MM-DD-YYYY (only if year is plausible)
    Rejects years < 1990 or > current_year + 1.

    >>> _detect_date_from_name('2018_Tax return.pdf')
    '2018-01-01'
    >>> _detect_date_from_name('Parenting Plan 04-21-21.docx')
    '2021-04-21'
    >>> _detect_date_from_name('15. 490 Purchase Documents.docx')
    >>> _detect_date_from_name('6862 Winston Hensley 10-09-20.pdf')
    '2020-10-09'
    """
    import datetime as _dt
    max_year = _dt.date.today().year + 1
    stem = Path(filename).stem

    # 1. YYYY-MM-DD or YYYY_MM_DD
    for sep in (r'[-]', r'[_]'):
        m = re.search(rf'\b((?:19[9]\d|20\d{{2}})){sep}([01]\d){sep}([0-3]\d)\b', stem)
        if m:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if 1990 <= y <= max_year and 1 <= mo <= 12 and 1 <= d <= 31:
                return f'{y:04d}-{mo:02d}-{d:02d}'

    # 2. Standalone 4-digit year (must be surrounded by non-digits)
    m = re.search(r'(?<!\d)((?:19[9]\d|20\d{2}))(?!\d)', stem)
    if m:
        y = int(m.group(1))
        if 1990 <= y <= max_year:
            return f'{y:04d}-01-01'

    # 3. MM-DD-YY(YY) — only if 2-digit year maps to a plausible 4-digit year
    m = re.search(r'\b([01]?\d)[_-]([0-3]\d)[_-](\d{2})\b', stem)
    if m:
        mo, d, yy = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y = 2000 + yy if yy <= (max_year - 2000) else 1900 + yy
        if 1990 <= y <= max_year and 1 <= mo <= 12 and 1 <= d <= 31:
            return f'{y:04d}-{mo:02d}-{d:02d}'

    return None


def _detect_case_no(text: str) -> str:
    m = _NC_CASE_RE.search(text)
    return m.group(1).upper() if m else ''


def clean_desc(stem: str) -> str:
    s = re.sub(r'(\d{4})[-/\.](\d{2})[-/\.](\d{2})', '', stem)   # YYYY-MM-DD
    s = re.sub(                                                     # Month YYYY
        r'\b(january|february|march|april|may|june|july|august|'
        r'september|october|november|december)\s+\d{4}\b', '', s, flags=re.IGNORECASE)
    s = re.sub(r'\b(0?[1-9]|1[0-2])\s+(19|20)\d{2}\b', '', s)    # MM YYYY (e.g. "03 2022")
    s = re.sub(r'\b(19|20)\d{2}\b', '', s)                         # standalone year
    s = _NC_CASE_RE.sub('', s)
    s = re.sub(r'\s*\(\d+\)\s*', ' ', s)                           # (0) (1) copy counters
    s = re.sub(r'[-_]+', ' ', s)
    s = re.sub(r'\s+', ' ', s).strip()
    return filestore.truncate(s, 60) or 'Document'


# ── Scan ────────────────────────────────────────────────────────────────────

def scan_folder(folder_path: str, settings: Settings,
                progress_cb: Optional[Callable[[int, int], None]] = None,
                item_cb: Optional[Callable[[IntakeItem], None]] = None,
                stop_event: Optional[threading.Event] = None) -> List[IntakeItem]:
    """
    Scan folder recursively using parallel workers + scan cache.
    Unchanged files (same mtime+size) are served from cache — no text extraction.
    progress_cb(done, total) and item_cb(item) are called as each file completes.
    """
    root = Path(folder_path)
    if not root.exists():
        log.error('Intake folder not found: %s', folder_path)
        return []

    paths = [p for p in sorted(root.rglob('*'))
             if p.is_file()
             and p.name.lower() not in SKIP_NAMES
             and p.suffix.lower() not in SKIP_EXTS
             and not p.name.startswith('.')
             and '_OCR.' not in p.name
             and not p.stem.endswith('_OCR')]

    total   = len(paths)
    items: List[IntakeItem] = []
    counter = [0]
    lock    = threading.Lock()

    def _process(src: Path) -> IntakeItem:
        from app import db as _db
        stat   = src.stat()
        cached = _db.get_scan_cache(str(src), stat.st_mtime, stat.st_size)
        if cached:
            return IntakeItem(
                source_path      = str(src),
                detected_date    = cached['detected_date'],
                detected_case_no = cached['detected_case_no'],
                doc_type         = cached['doc_type'],
                party            = cached['party'],
                account_name     = cached['account_name'],
                proposed_name    = cached['proposed_name'],
                proposed_folder  = cached['proposed_folder'],
                confidence       = cached['confidence'],
                needs_review     = bool(cached['needs_review']),
                action           = 'accept',
                notes            = cached['notes'],
                page_text        = cached['page_text'],
                thumbnail        = b'',  # deferred
            )

        item = _analyze(src, settings)

        # Check pattern library for unknown/needs-review items
        if item.doc_type == 'unknown' or item.needs_review:
            match = check_pattern(item.page_text, item.source_path)
            if match:
                item.doc_type     = match['doc_type']
                item.party        = match['party']
                item.account_name = match['account_name']
                item.needs_review = False
                item.notes        = 'auto-matched from pattern library'
                item.confidence   = 'high'
                if settings.base_folder and settings.primary_case_no:
                    case_root = filestore.get_case_root(
                        settings.base_folder, settings.primary_case_no)
                    item.proposed_folder = str(filestore.get_dest_folder(
                        case_root, item.doc_type, item.account_name))
                    src_p = Path(item.source_path)
                    item.proposed_name = filestore.build_filename(
                        item.detected_date,
                        item.detected_case_no or settings.primary_case_no,
                        clean_desc(src_p.stem), src_p.suffix.lstrip('.'))

        # Save to cache (thumbnail excluded — deferred)
        _db.save_scan_cache({
            'file_path':       str(src),
            'mtime':           stat.st_mtime,
            'size':            stat.st_size,
            'doc_type':        item.doc_type,
            'detected_date':   item.detected_date,
            'detected_case_no': item.detected_case_no,
            'party':           item.party,
            'account_name':    item.account_name,
            'confidence':      item.confidence,
            'needs_review':    item.needs_review,
            'notes':           item.notes,
            'page_text':       item.page_text,
            'proposed_name':   item.proposed_name,
            'proposed_folder': item.proposed_folder,
        })
        return item

    with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
        futures = {pool.submit(_process, p): p for p in paths}
        for future in as_completed(futures):
            if stop_event and stop_event.is_set():
                for f in futures:
                    f.cancel()
                break
            try:
                item = future.result()
            except Exception as exc:
                src = futures[future]
                log.error('Scan failed %s: %s', src.name, exc)
                item = IntakeItem(source_path=str(src), doc_type='unknown',
                                  needs_review=True, notes=f'Scan error: {exc}')
            with lock:
                items.append(item)
                counter[0] += 1
                done = counter[0]
            if item_cb:
                item_cb(item)
            if progress_cb:
                progress_cb(done, total)

    log.info('Scanned %d files in %s (%d from cache)',
             len(items), folder_path,
             sum(1 for i in items if not i.thumbnail and i.doc_type != 'unknown'))
    return items


def _analyze(src: Path, settings: Settings) -> IntakeItem:
    ext = src.suffix.lower()

    # Extract text + thumbnail from actual document content
    page_text, thumbnail = extract_page_data(src)

    # Detect from content first, fall back to filename; never fall back to mtime
    date = detect_date_from_text(page_text)
    date_source = 'text' if date else ''
    if not date:
        date = _detect_date_from_name(src.name) or ''
        if date:
            date_source = 'filename'
    if not date:
        date_source = 'undated'

    # Case number: text first, then filename
    case_no = _detect_case_no(page_text) or _detect_case_no(src.name)
    assumed_case = not case_no
    if not case_no:
        case_no = settings.primary_case_no

    # Doc type from text (much better than filename for messy files)
    doc_type = detect_type_from_text(page_text, ext)
    if doc_type == 'unknown':
        # Try filename as fallback
        name_text = src.name.lower().replace('_', ' ').replace('-', ' ')
        doc_type = _detect_type_from_name(name_text, ext)

    # Party from content, filename, and folder
    party = detect_party_from_text(page_text, settings, str(src))

    # Account number (only for bank statements)
    account_name = ''
    if 'bank' in doc_type:
        account_name = detect_account_from_text(page_text)

    # Resolve party into financial doc type
    if doc_type.startswith('financial_unknown'):
        if party == 'Plaintiff':
            doc_type = doc_type.replace('financial_unknown', 'financial_plaintiff')
        elif party == 'Defendant':
            doc_type = doc_type.replace('financial_unknown', 'financial_defendant')
        # else leave as financial_unknown_* — flagged for review below
    elif party == 'Plaintiff' and doc_type.startswith('financial_defendant'):
        doc_type = doc_type.replace('financial_defendant', 'financial_plaintiff')

    # Build flags
    flags = []
    if not date:
        flags.append('no date -show thumbnail')
    if assumed_case:
        flags.append('case # assumed')
    if doc_type == 'unknown':
        flags.append('type unclear')
    if 'bank' in doc_type and not account_name:
        flags.append('account name needed')
    if 'financial' in doc_type and not party:
        flags.append('whose document?')

    confidence = ('high' if not flags else
                  'medium' if len(flags) == 1 and date and doc_type != 'unknown' else
                  'low')

    desc          = clean_desc(src.stem)
    proposed_name = filestore.build_filename(date, case_no, desc, ext.lstrip('.'))

    proposed_folder = ''
    if settings.base_folder and settings.primary_case_no and case_no:
        case_root = filestore.get_case_root(settings.base_folder, settings.primary_case_no)
        proposed_folder = str(filestore.get_dest_folder(case_root, doc_type, account_name))

    rel_folder = str(Path(proposed_folder).relative_to(
        filestore.get_case_root(settings.base_folder, settings.primary_case_no)
    )) if proposed_folder and settings.base_folder and settings.primary_case_no else proposed_folder
    log.info('Filed: %s -> %s/%s [date_source=%s, type=%s, party=%s]',
             src.name, rel_folder, proposed_name, date_source, doc_type, party or 'unknown')

    return IntakeItem(
        source_path     = str(src),
        detected_date   = date,
        detected_case_no = case_no,
        doc_type        = doc_type,
        party           = party,
        account_name    = account_name,
        proposed_name   = proposed_name,
        proposed_folder = proposed_folder,
        confidence      = confidence,
        needs_review    = bool(flags),
        action          = 'accept',
        notes           = '; '.join(flags),
        page_text       = page_text[:500],
        thumbnail       = thumbnail,
    )


def _detect_type_from_name(text: str, ext: str) -> str:
    """Filename-based fallback type detection."""
    rules = [
        (['register of actions', 'roa', 'docket'],          'docket'),
        (['transcript'],                                      'hearing_transcript'),
        (['hearing', 'calendar', 'webex', 'continuance'],   'hearing_notice'),
        (['w2', 'w-2', 'wage'],                              'financial_unknown_w2'),
        (['1040', 'tax return'],                             'financial_unknown_tax'),
        (['bank statement', 'statement', 'checking'],        'financial_unknown_bank'),
        (['paystub', 'pay stub', 'earnings'],                'financial_unknown_paystub'),
        (['motion', 'mtn'],                                  'motion_received'),
        (['order', 'judgment'],                              'order'),
        (['subpoena'],                                       'discovery_served'),
        (['interrogat'],                                     'discovery_received'),
        (['exhibit', 'affidavit'],                           'exhibit'),
        (['email outbound', 'outbound email'],               'email_outbound'),
        (['email', 'gmail'],                                 'email_inbound'),
        (['screenshot', 'screen shot', 'screen capture',
          'messages', 'whatsapp', 'imessage'],               'screenshot_messages'),
        (['screenshot', 'screen shot', 'screen capture',
          'collage', 'photo'],                               'screenshot'),
    ]
    for keywords, doc_type in rules:
        if any(kw in text for kw in keywords):
            return doc_type
    return 'unknown'


# ── Grouping ────────────────────────────────────────────────────────────────

def group_items(items: List[IntakeItem]) -> List['FileGroup']:
    """
    Cluster IntakeItems into FileGroups by (doc_type, party, account_hint).
    Groups sorted by size descending so largest groups are reviewed first.
    """
    from app.models import FileGroup
    buckets: Dict[str, FileGroup] = {}

    for item in items:
        dt    = item.doc_type or 'unknown'
        party = item.party or ''
        acct  = item.account_name or ''

        # For financial docs with no account yet, use a content fingerprint
        # so different banks/cards don't get merged into one group.
        # This ensures each distinct financial document source gets its own
        # group in the review dialog → user must name each account separately.
        fin_fingerprint = ''
        if 'financial' in dt and not acct and item.page_text:
            fin_fingerprint = make_pattern_key(item.page_text, item.source_path)[:8]

        key = f'{dt}|{party}|{acct}|{fin_fingerprint}'

        if key not in buckets:
            label = _group_label(dt, party, acct)
            buckets[key] = FileGroup(
                group_id=key,
                label=label,
                doc_type=dt,
                party=party,
                account_name=acct,
                items=[],
            )
        buckets[key].items.append(item)

    groups = sorted(buckets.values(), key=lambda g: -len(g.items))
    return groups


def _group_label(doc_type: str, party: str, account: str) -> str:
    base = _GROUP_LABELS.get(doc_type, f'Unknown ({doc_type})')
    if account:
        base += f' -{account}'
    # For generic financial types, party is embedded in base label already
    return base


# ── Execute ──────────────────────────────────────────────────────────────────

def execute_intake(items: List[IntakeItem], ocr: bool = True,
                   review_fallback: str = '',
                   settings: Optional[Settings] = None) -> List[Tuple[str, str, str]]:
    """
    Move/copy accepted items to proposed destinations.
    Files inside _Intake/02_Normalized/ are MOVED (they're already in the case
    folder — no need for a third copy; 01_Originals/ preserves chain of custody).
    Files from outside the case folder are COPIED (originals untouched).
    Returns list of (source_path, final_dest_or_error, category).
    """
    # Load current settings once if not supplied
    if settings is None:
        from app import db as _db
        settings = _db.load_settings()

    results: List[Tuple[str, str, str]] = []
    for item in items:
        if item.action != 'accept':
            results.append((item.source_path, 'SKIPPED by user', 'skip'))
            continue

        src = Path(item.source_path)
        if not src.exists():
            results.append((item.source_path, 'ERROR: source file not found', 'error'))
            continue

        # Rebuild proposed_folder/name if missing (settings may have been
        # configured after the scan ran)
        if (not item.proposed_folder) and settings.base_folder and settings.primary_case_no:
            case_no = item.detected_case_no or settings.primary_case_no
            case_root = filestore.get_case_root(settings.base_folder, settings.primary_case_no)
            item.proposed_folder = str(filestore.get_dest_folder(
                case_root, item.doc_type or 'unknown', item.account_name))
        if (not item.proposed_name) and settings.primary_case_no:
            case_no = item.detected_case_no or settings.primary_case_no
            item.proposed_name = filestore.build_filename(
                item.detected_date, case_no,
                clean_desc(Path(item.source_path).stem),
                Path(item.source_path).suffix.lstrip('.'))

        # If no destination set, fall back to _Review/ folder
        if not item.proposed_folder or not item.proposed_name:
            if review_fallback:
                review_dir = Path(review_fallback) / '_Review'
                review_dir.mkdir(parents=True, exist_ok=True)
                dest = review_dir / src.name
                try:
                    final, sha = filestore.save_file(dest, src)
                    results.append((str(src), str(final), 'review'))
                    log.info('Filed to _Review: %s', src.name)
                except Exception as exc:
                    results.append((str(src), f'ERROR: {exc}', 'error'))
            else:
                results.append((item.source_path, 'SKIP: no destination set', 'skip'))
            continue

        dest = Path(item.proposed_folder) / item.proposed_name
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            # If source is inside _Intake/02_Normalized/, MOVE it (it's already
            # in the case folder — no need to duplicate). Otherwise copy.
            src_parts_lower = {p.lower() for p in src.parts}
            is_normalized = '_intake' in src_parts_lower and '02_normalized' in src_parts_lower

            if is_normalized:
                # Move: rename within the case folder tree
                if dest.exists():
                    sha = filestore.sha256_file(dest)
                    if filestore.sha256_file(src) == sha:
                        src.unlink()   # identical already at dest, just remove
                        final = dest
                    else:
                        # Different content — version the dest, then move
                        for v in range(2, 100):
                            candidate = dest.with_name(f'{dest.stem} v{v:02d}{dest.suffix}')
                            if not candidate.exists():
                                shutil.move(str(src), str(candidate))
                                final = candidate
                                break
                else:
                    shutil.move(str(src), str(dest))
                    final = dest
            else:
                final, _ = filestore.save_file(dest, src)

            results.append((str(src), str(final), 'ok'))
            log.info('Filed: %s -> %s', Path(item.source_path).name, final.name)
            # Skip OCR for files from 02_Normalized/ — already done by normalize step
            if ocr and not is_normalized:
                _ocr_copy(final)
        except Exception as exc:
            log.error('Failed %s: %s', src.name, exc)
            results.append((str(src), f'ERROR: {exc}', 'error'))
    return results


def _ocr_copy(path: Path) -> None:
    if path.suffix.lower() not in {'.pdf'} | IMAGE_EXTS:
        return
    ocr_path = path.with_name(path.stem + '_OCR' + path.suffix)
    if ocr_path.exists():
        return
    try:
        import fitz
        doc = fitz.open(str(path))
        existing = ''.join(p.get_text() for p in doc)
        if len(existing.strip()) > 50:
            shutil.copy2(path, ocr_path)
        else:
            out = fitz.open()
            for page in doc:
                pix = page.get_pixmap(dpi=300)
                out.insert_pdf(fitz.open('pdf', pix.pdfocr_tobytes()))
            out.save(str(ocr_path))
        doc.close()
    except ImportError:
        pass
    except Exception as exc:
        log.warning('OCR failed %s: %s', path.name, exc)
