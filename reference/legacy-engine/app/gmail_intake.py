"""
Gmail ingestion — pull case-related emails into 02_Normalized/.

Authentication uses OAuth 2.0 with a credentials.json (Desktop app type)
downloaded from Google Cloud Console → APIs & Services → Credentials.
The token is cached at ~/.pro-se-litigation-engine/gmail_token.json.

Each imported message produces:
  • One PDF  — email headers + plain-text body
  • One file per attachment — saved with date prefix
Both land flat in 02_Normalized/ for the existing scan/categorize pipeline.
"""
from __future__ import annotations

import base64
import logging
import re
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from app.caseno import case_no_variants

log = logging.getLogger(__name__)

SCOPES     = ['https://www.googleapis.com/auth/gmail.readonly']
TOKEN_PATH = Path.home() / '.pro-se-litigation-engine' / 'gmail_token.json'


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

def get_service(credentials_path: str = ''):
    """Return an authenticated Gmail API service, running OAuth if needed."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    creds = None

    if TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError as exc:
                # e.g. 'deleted_client': the token was issued by an OAuth client that
                # no longer exists. It can never work again, so drop it and sign in anew.
                log.warning('Cached Gmail token is unusable (%s); signing in again.', exc)
                creds = None
                TOKEN_PATH.unlink(missing_ok=True)
        if not creds or not creds.valid:
            creds_file = Path(credentials_path) if credentials_path else Path('credentials.json')
            if not creds_file.exists():
                raise FileNotFoundError(
                    f'Gmail credentials not found: {creds_file}\n\n'
                    'To set up Gmail access:\n'
                    '1. Go to console.cloud.google.com\n'
                    '2. Create a project, enable Gmail API\n'
                    '3. Create OAuth 2.0 credentials (Desktop app)\n'
                    '4. Download the JSON and point to it here')
            flow = InstalledAppFlow.from_client_secrets_file(str(creds_file), SCOPES)
            creds = flow.run_local_server(port=0, open_browser=True)
        TOKEN_PATH.write_text(creds.to_json())

    return build('gmail', 'v1', credentials=creds, cache_discovery=False)


def get_user_email(service) -> str:
    try:
        return service.users().getProfile(userId='me').execute().get('emailAddress', '')
    except Exception:
        return ''


def revoke_token() -> None:
    if TOKEN_PATH.exists():
        TOKEN_PATH.unlink()
        log.info('Gmail token revoked')


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

def build_query(case_no: str = '', keywords: str = '',
                from_to: str = '', date_from: str = '', date_to: str = '') -> str:
    parts = []
    if case_no:
        # A case number is searched in every rendering (20CVD006144-590, 20-CVD-6144, ...).
        # Anything that is not a case number (free keywords) is passed through as typed.
        variants = case_no_variants(case_no)
        if len(variants) > 1:
            parts.append('(' + ' OR '.join(f'"{v}"' for v in variants) + ')')
        else:
            parts.append(case_no)
    if keywords:
        parts.append(keywords)
    if from_to:
        addrs = [a.strip() for a in re.split(r'[,\s]+', from_to) if a.strip()]
        clauses = ' OR '.join(f'from:{a} OR to:{a}' for a in addrs)
        parts.append(f'({clauses})')
    if date_from:
        parts.append(f'after:{date_from.replace("-", "/")}')
    if date_to:
        parts.append(f'before:{date_to.replace("-", "/")}')
    return ' '.join(parts)


def search_messages(service, query: str, max_results: int = 0) -> List[Dict]:
    """Return [{id, threadId}, ...] for all messages matching query.
    max_results=0 means no cap — fetch all pages."""
    results: List[Dict] = []
    page_token = None
    while True:
        kwargs: Dict = {'userId': 'me', 'maxResults': 100}
        if query:
            kwargs['q'] = query
        if page_token:
            kwargs['pageToken'] = page_token
        resp  = service.users().messages().list(**kwargs).execute()
        batch = resp.get('messages', [])
        results.extend(batch)
        page_token = resp.get('nextPageToken')
        if not page_token or not batch:
            break
        if max_results and len(results) >= max_results:
            break
    return results


def fetch_message_meta(service, msg_id: str) -> Dict:
    """Lightweight fetch — headers only, no body download."""
    msg     = service.users().messages().get(
        userId='me', id=msg_id, format='metadata',
        metadataHeaders=['From', 'To', 'Subject', 'Date'],
    ).execute()
    headers = msg.get('payload', {}).get('headers', [])
    parts   = msg.get('payload', {}).get('parts', [])
    n_att   = _count_attachments(parts)
    date_raw = _get_header(headers, 'Date')
    return {
        'id':        msg_id,
        'thread_id': msg.get('threadId', ''),
        'from':      _get_header(headers, 'From'),
        'to':        _get_header(headers, 'To'),
        'subject':   _get_header(headers, 'Subject') or '(no subject)',
        'date_raw':  date_raw,
        'date_iso':  _parse_date(date_raw),
        'n_att':     n_att,
    }


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------

def import_message(
    service,
    msg_id: str,
    normalized_dir: Path,
    user_email: str = '',
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Tuple[List[Path], Dict]:
    """
    Download and convert one Gmail message.
    Saves email PDF + attachments to normalized_dir.
    Returns (saved_paths, metadata_dict).
    """
    def _cb(s: str):
        if progress_cb:
            progress_cb(s)

    msg      = service.users().messages().get(
        userId='me', id=msg_id, format='full').execute()
    payload  = msg.get('payload', {})
    headers  = payload.get('headers', [])

    from_addr = _get_header(headers, 'From')
    to_addr   = _get_header(headers, 'To')
    date_raw  = _get_header(headers, 'Date')
    subject   = _get_header(headers, 'Subject') or '(no subject)'
    date_iso  = _parse_date(date_raw)

    direction = ('outbound'
                 if user_email and user_email.lower() in from_addr.lower()
                 else 'inbound')

    safe_subj = re.sub(r'[<>:"/\\|?*\x00-\x1f]', ' ', subject)
    safe_subj = re.sub(r'\s+', ' ', safe_subj).strip()[:60]
    dir_label = 'Outbound' if direction == 'outbound' else 'Inbound'
    stem      = f'{date_iso} Email {dir_label} {safe_subj}'

    saved: List[Path] = []

    # ── Email body → PDF ────────────────────────────────────────────────────
    _cb(f'Converting: {subject[:50]}')
    try:
        pdf_bytes = _message_to_pdf(msg, from_addr, to_addr, date_raw, subject, direction)
        dest = normalized_dir / _unique_name(normalized_dir, f'{stem}.pdf')
        dest.write_bytes(pdf_bytes)
        saved.append(dest)
        log.debug('Gmail: saved %s', dest.name)
        _seed_scan_cache(dest, f'email_{direction}', date_iso,
                         f'{direction.upper()} EMAIL RECORD\nFrom: {from_addr}\n'
                         f'Subject: {subject}', needs_review=False)
    except Exception as exc:
        log.error('Gmail: email→PDF failed %s: %s', msg_id, exc)

    # ── Attachments ─────────────────────────────────────────────────────────
    for filename, att_id in _list_attachments(payload):
        _cb(f'Downloading attachment: {filename}')
        try:
            raw  = service.users().messages().attachments().get(
                userId='me', messageId=msg_id, id=att_id).execute()
            data = base64.urlsafe_b64decode(raw['data'] + '==')
            safe_fn  = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', filename)
            att_name = f'{date_iso} Attachment {safe_fn}'
            dest = normalized_dir / _unique_name(normalized_dir, att_name)
            dest.write_bytes(data)
            saved.append(dest)
            log.debug('Gmail: saved attachment %s', dest.name)
            # Pre-detect attachment type so scan skips Q&A for known files
            _seed_scan_cache_detect(dest, date_iso)
        except Exception as exc:
            log.error('Gmail: attachment failed %s / %s: %s', msg_id, filename, exc)

    meta = {
        'message_id': msg_id,
        'thread_id':  msg.get('threadId', ''),
        'subject':    subject,
        'from_addr':  from_addr,
        'to_addr':    to_addr,
        'date_str':   date_iso,
        'direction':  direction,
        'files':      [str(p) for p in saved],
    }
    return saved, meta


# ---------------------------------------------------------------------------
# Email → PDF
# ---------------------------------------------------------------------------

def _message_to_pdf(msg: Dict, from_addr: str, to_addr: str,
                    date_raw: str, subject: str, direction: str = 'inbound') -> bytes:
    from fpdf import FPDF
    body   = _extract_text(msg.get('payload', {}))
    pdf    = FPDF()
    pdf.set_margins(15, 15, 15)
    pdf.add_page()
    cell_w = pdf.w - pdf.l_margin - pdf.r_margin

    pdf.set_font('Helvetica', 'B', 11)
    _mc(pdf, cell_w, 7, direction.upper() + ' EMAIL RECORD')
    pdf.ln(3)
    pdf.set_font('Helvetica', '', 10)
    for label, val in [('From', from_addr), ('To', to_addr),
                       ('Date', date_raw), ('Subject', subject)]:
        if val:
            _mc(pdf, cell_w, 5, f'{label}: {val}')
    pdf.ln(4)
    pdf.set_draw_color(180, 180, 180)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.ln(4)
    pdf.set_font('Courier', '', 9)
    for line in (body or '(no body)').splitlines()[:600]:
        while len(line) > 190:
            _mc(pdf, cell_w, 4, line[:190])
            line = line[190:]
        _mc(pdf, cell_w, 4, line)
    return bytes(pdf.output())


def _mc(pdf, w: float, h: float, text: str) -> None:
    try:
        safe = str(text).encode('latin-1', errors='replace').decode('latin-1')[:500]
        pdf.multi_cell(w, h, safe)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Payload helpers
# ---------------------------------------------------------------------------

def _get_header(headers: List[Dict], name: str) -> str:
    nl = name.lower()
    for h in headers:
        if h.get('name', '').lower() == nl:
            return h.get('value', '')
    return ''


def _decode_b64(data: str) -> str:
    try:
        return base64.urlsafe_b64decode(data + '==').decode('utf-8', errors='ignore')
    except Exception:
        return ''


def _extract_text(payload: Dict) -> str:
    mime  = payload.get('mimeType', '')
    parts = payload.get('parts', [])
    if mime == 'text/plain':
        return _decode_b64(payload.get('body', {}).get('data', ''))
    if mime == 'text/html':
        return re.sub(r'<[^>]+>', '', _decode_b64(payload.get('body', {}).get('data', '')))
    # multipart — prefer text/plain
    for p in parts:
        if p.get('mimeType') == 'text/plain':
            return _decode_b64(p.get('body', {}).get('data', ''))
    # recurse
    for p in parts:
        t = _extract_text(p)
        if t.strip():
            return t
    return ''


def _list_attachments(payload: Dict) -> List[Tuple[str, str]]:
    """Return [(filename, attachment_id), ...] skipping inline images."""
    result: List[Tuple[str, str]] = []
    for part in payload.get('parts', []):
        fname  = part.get('filename', '').strip()
        att_id = part.get('body', {}).get('attachmentId', '')
        if fname and att_id:
            result.append((fname, att_id))
        if part.get('parts'):
            result.extend(_list_attachments(part))
    return result


def _count_attachments(parts: List[Dict]) -> int:
    n = 0
    for p in parts:
        if p.get('filename') and p.get('body', {}).get('attachmentId'):
            n += 1
        if p.get('parts'):
            n += _count_attachments(p['parts'])
    return n


def _parse_date(date_str: str) -> str:
    if not date_str:
        return datetime.now().strftime('%Y-%m-%d')
    try:
        return parsedate_to_datetime(date_str).strftime('%Y-%m-%d')
    except Exception:
        m = re.search(r'(\d{1,2})\s+(\w{3})\s+(\d{4})', date_str)
        if m:
            months = {'jan':1,'feb':2,'mar':3,'apr':4,'may':5,'jun':6,
                      'jul':7,'aug':8,'sep':9,'oct':10,'nov':11,'dec':12}
            mo = months.get(m.group(2).lower(), 1)
            return f'{m.group(3)}-{mo:02d}-{int(m.group(1)):02d}'
        return datetime.now().strftime('%Y-%m-%d')


def _unique_name(folder: Path, name: str) -> str:
    if not (folder / name).exists():
        return name
    stem = Path(name).stem
    ext  = Path(name).suffix
    for n in range(1, 9999):
        candidate = f'{stem}_{n:04d}{ext}'
        if not (folder / candidate).exists():
            return candidate
    return name


def _seed_scan_cache(dest: Path, doc_type: str, date_iso: str,
                     page_text: str, needs_review: bool = True) -> None:
    """Write a scan cache entry so the scan step skips this file."""
    try:
        from app import db as _db
        stat = dest.stat()
        _db.save_scan_cache({
            'file_path':       str(dest),
            'mtime':           stat.st_mtime,
            'size':            stat.st_size,
            'doc_type':        doc_type,
            'detected_date':   date_iso,
            'detected_case_no': '',
            'party':           '',
            'account_name':    '',
            'confidence':      'high' if not needs_review else 'medium',
            'needs_review':    needs_review,
            'notes':           'pre-categorized at Gmail import',
            'page_text':       page_text[:500],
            'proposed_name':   '',
            'proposed_folder': '',
        })
    except Exception as exc:
        log.debug('scan cache seed failed %s: %s', dest.name, exc)


def _seed_scan_cache_detect(dest: Path, date_iso: str) -> None:
    """Extract text from an attachment and pre-seed the scan cache."""
    try:
        from app.intake import extract_page_data, detect_type_from_text
        text, _ = extract_page_data(dest, with_thumbnail=False)
        doc_type = detect_type_from_text(text, dest.suffix.lower())
        needs_review = doc_type == 'unknown'
        _seed_scan_cache(dest, doc_type, date_iso, text, needs_review)
    except Exception as exc:
        log.debug('attachment detect failed %s: %s', dest.name, exc)
