"""
NC Courts document downloader.

Handles two listing pages (same Drupal structure):
  - AOC statewide forms:  /documents/forms
  - Local rules & forms:  /documents/local-rules-and-forms

Pagination: ?page=N  (0-indexed; no param = page 1)
Each listing item links to a detail page; the PDF is on the detail page.
County filter for local rules: ?field_county_target_id=<ID>
"""
from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

log = logging.getLogger(__name__)

BASE_URL        = 'https://www.nccourts.gov'
FORMS_URL       = BASE_URL + '/documents/forms'
LOCAL_RULES_URL = BASE_URL + '/documents/local-rules-and-forms'

# County name → Drupal taxonomy ID (from the filter sidebar HTML)
COUNTY_IDS: Dict[str, str] = {
    'Alamance':'138','Alexander':'139','Alleghany':'140','Anson':'141',
    'Ashe':'142','Avery':'143','Beaufort':'144','Bertie':'145',
    'Bladen':'146','Brunswick':'147','Buncombe':'148','Burke':'149',
    'Cabarrus':'150','Caldwell':'151','Camden':'152','Carteret':'153',
    'Caswell':'154','Catawba':'155','Chatham':'156','Cherokee':'157',
    'Chowan':'158','Clay':'159','Cleveland':'160','Columbus':'161',
    'Craven':'162','Cumberland':'163','Currituck':'164','Dare':'165',
    'Davidson':'166','Davie':'167','Duplin':'168','Durham':'169',
    'Edgecombe':'170','Forsyth':'171','Franklin':'172','Gaston':'173',
    'Gates':'174','Graham':'175','Granville':'176','Greene':'177',
    'Guilford':'178','Halifax':'179','Harnett':'180','Haywood':'181',
    'Henderson':'182','Hertford':'183','Hoke':'184','Hyde':'185',
    'Iredell':'186','Jackson':'187','Johnston':'188','Jones':'189',
    'Lee':'190','Lenoir':'191','Lincoln':'192','Macon':'193',
    'Madison':'194','Martin':'195','McDowell':'196','Mecklenburg':'197',
    'Mitchell':'198','Montgomery':'199','Moore':'200','Nash':'201',
    'New Hanover':'202','Northampton':'203','Onslow':'204','Orange':'205',
    'Pamlico':'206','Pasquotank':'207','Pender':'208','Perquimans':'209',
    'Person':'210','Pitt':'211','Polk':'212','Randolph':'213',
    'Richmond':'214','Robeson':'215','Rockingham':'216','Rowan':'217',
    'Rutherford':'218','Sampson':'219','Scotland':'220','Stanly':'221',
    'Stokes':'222','Surry':'223','Swain':'224','Transylvania':'225',
    'Tyrrell':'226','Union':'227','Vance':'228','Wake':'229',
    'Warren':'230','Washington':'231','Watauga':'232','Wayne':'233',
    'Wilkes':'234','Wilson':'235','Yadkin':'236','Yancey':'237',
}

_HEADERS = {
    'User-Agent':      'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                       'AppleWebKit/537.36 (KHTML, like Gecko) '
                       'Chrome/124.0.0.0 Safari/537.36',
    'Accept':          'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.5',
    'Referer':         'https://www.nccourts.gov/',
}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def download_aoc_forms(
    dest_folder: Path,
    progress_cb: Optional[Callable[[str, int, int], None]] = None,
    stop_check:  Optional[Callable[[], bool]] = None,
) -> Tuple[int, int]:
    """Download all statewide AOC forms."""
    return _download_listing(
        listing_url = FORMS_URL,
        dest_folder = dest_folder,
        county_id   = '',
        progress_cb = progress_cb,
        stop_check  = stop_check,
    )


def download_local_rules(
    dest_folder: Path,
    county: str = '',
    progress_cb: Optional[Callable[[str, int, int], None]] = None,
    stop_check:  Optional[Callable[[], bool]] = None,
) -> Tuple[int, int]:
    """Download local rules and forms, optionally filtered by county name."""
    county_id = COUNTY_IDS.get(county, '') if county else ''
    return _download_listing(
        listing_url = LOCAL_RULES_URL,
        dest_folder = dest_folder,
        county_id   = county_id,
        progress_cb = progress_cb,
        stop_check  = stop_check,
    )


# ---------------------------------------------------------------------------
# Core pipeline
# ---------------------------------------------------------------------------

def _download_listing(
    listing_url: str,
    dest_folder: Path,
    county_id:   str,
    progress_cb: Optional[Callable],
    stop_check:  Optional[Callable],
) -> Tuple[int, int]:

    def _prog(label: str, done: int = 0, total: int = 0):
        if progress_cb:
            progress_cb(label, done, total)

    def _stopped() -> bool:
        return bool(stop_check and stop_check())

    dest_folder.mkdir(parents=True, exist_ok=True)
    existing = {p.name.lower() for p in dest_folder.iterdir() if p.is_file()}

    import requests
    session = requests.Session()
    session.headers.update(_HEADERS)

    # ── Step 1: collect all detail-page URLs from listing ───────────────────
    _prog('Scanning listing pages…')
    detail_items: List[Tuple[str, str]] = []  # [(title, detail_url), ...]

    page_num = 0
    while True:
        if _stopped():
            break
        params: Dict[str, str] = {}
        if page_num > 0:
            params['page'] = str(page_num)
        if county_id:
            params['field_county_target_id'] = county_id

        url = listing_url
        if params:
            url += '?' + '&'.join(f'{k}={v}' for k, v in params.items())

        _prog(f'Scanning page {page_num + 1}…', page_num, 0)
        html = _fetch(session, url)
        if not html:
            break

        # Log total on first page
        if page_num == 0:
            m = re.search(r'([\d,]+)\s+(?:Local Rules|Documents|Forms)', html)
            if m:
                _prog(f'Found {m.group(1)} total items — collecting pages…')

        items = _parse_listing_items(html)
        if not items:
            break
        detail_items.extend(items)

        if not _has_next_page(html, page_num):
            break
        page_num += 1
        time.sleep(0.15)

    if not detail_items:
        _prog('No items found on listing pages.')
        return 0, 0

    _prog(f'Found {len(detail_items)} items — fetching documents…',
          0, len(detail_items))

    # ── Step 2: fetch each detail page, find PDF, download ──────────────────
    downloaded = 0
    skipped    = 0

    def _process(title: str, detail_url: str) -> str:
        """Returns 'downloaded', 'skipped', or 'error:...'"""
        fname = _title_to_filename(title)
        if fname.lower() in existing:
            return 'skipped'
        html2 = _fetch(session, detail_url)
        if not html2:
            return 'error:no html'
        pdf_url = _find_pdf_url(html2, detail_url)
        if not pdf_url:
            return 'error:no pdf'
        try:
            resp = session.get(pdf_url, timeout=30)
            resp.raise_for_status()
            dest = dest_folder / fname
            dest.write_bytes(resp.content)
            existing.add(fname.lower())
            return 'downloaded'
        except Exception as exc:
            return f'error:{exc}'

    done_count = [0]
    total = len(detail_items)

    with ThreadPoolExecutor(max_workers=6) as pool:
        future_map = {
            pool.submit(_process, title, url): title
            for title, url in detail_items
        }
        for future in as_completed(future_map):
            if _stopped():
                for f in future_map:
                    f.cancel()
                break
            result = future.result()
            done_count[0] += 1
            if result == 'downloaded':
                downloaded += 1
            elif result == 'skipped':
                skipped += 1
            else:
                log.warning('%s → %s', future_map[future][:60], result)
            _prog(
                f'Downloaded {downloaded}, skipped {skipped}…',
                done_count[0], total,
            )

    _prog(f'Done. {downloaded} downloaded, {skipped} already had.',
          total, total)
    return downloaded, skipped


# ---------------------------------------------------------------------------
# HTML parsing helpers
# ---------------------------------------------------------------------------

def _parse_listing_items(html: str) -> List[Tuple[str, str]]:
    """Extract (title, absolute_detail_url) from a listing page."""
    items = []
    # Match <article ... about="..."> blocks
    for block in re.findall(
            r'<article[^>]+class="list__item"[^>]*>(.*?)</article>',
            html, re.DOTALL):
        # Get the h3 link
        m = re.search(
            r'<h3[^>]+class="list__title"[^>]*>.*?<a\s+href="([^"]+)"[^>]*>([^<]+)</a>',
            block, re.DOTALL)
        if not m:
            continue
        href  = m.group(1).strip()
        title = re.sub(r'\s+', ' ', m.group(2)).strip()
        if not href.startswith('http'):
            href = BASE_URL + href
        items.append((title, href))
    return items


def _has_next_page(html: str, current_page: int) -> bool:
    """Return True if there's a next page link."""
    # Look for the Next link (not disabled)
    m = re.search(
        r'<li class="pagination__next">\s*<a href="[^"]*page=(\d+)"',
        html)
    if m:
        return True
    # Also check for pagination items beyond current page
    next_page_param = str(current_page + 1)
    if f'page={next_page_param}' in html:
        return True
    return False


def _find_pdf_url(html: str, page_url: str) -> str:
    """Find the PDF download URL on a detail page."""
    # Common patterns on nccourts.gov detail pages:
    # 1. <a href="...s3fs-public/...pdf">
    # 2. <a href="/sites/default/files/...pdf">
    # 3. <a class="file--mime-application-pdf" href="...">
    # 4. <a href="...pdf">Download</a>

    candidates = []

    # Pattern 1: explicit PDF href
    for m in re.finditer(r'href="([^"]*\.pdf[^"]*)"', html, re.IGNORECASE):
        href = m.group(1)
        if not href.startswith('http'):
            href = BASE_URL + href
        candidates.append(href)

    # Pattern 2: file link class
    for m in re.finditer(
            r'class="[^"]*file[^"]*"[^>]*href="([^"]+)"', html, re.IGNORECASE):
        href = m.group(1)
        if not href.startswith('http'):
            href = BASE_URL + href
        candidates.append(href)

    # Pattern 3: s3fs-public links (common on this site)
    for m in re.finditer(r'(https?://[^"\']+s3fs-public[^"\']+)', html):
        candidates.append(m.group(1))

    # Prefer links that contain 'pdf' and look like files
    for c in candidates:
        if '.pdf' in c.lower() and 'nccourts.gov' in c:
            return c
    for c in candidates:
        if '.pdf' in c.lower():
            return c
    # Last resort: any s3 or file link
    for c in candidates:
        if c:
            return c
    return ''


def _title_to_filename(title: str) -> str:
    """Convert a document title to a safe filename."""
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f&]', ' ', title)
    safe = re.sub(r'\s+', ' ', safe).strip()[:120]
    return safe + '.pdf' if not safe.lower().endswith('.pdf') else safe


def _fetch(session, url: str, retries: int = 3) -> str:
    """Fetch URL with retries. Returns HTML string or ''."""
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=20)
            if resp.status_code == 200:
                return resp.text
            if resp.status_code == 403 and attempt == 0:
                # Try with a slight delay
                time.sleep(1)
                continue
            log.warning('HTTP %d fetching %s', resp.status_code, url)
            return ''
        except Exception as exc:
            log.debug('Fetch error %s: %s', url, exc)
            if attempt < retries - 1:
                time.sleep(1)
    return ''
