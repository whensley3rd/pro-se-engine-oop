"""
Phase 0 — normalize a messy source folder into clean searchable PDFs.

Pipeline (runs once before intake analysis):
  1. Flatten   → recursively copy everything to _Intake/01_Originals/
  2. Unzip     → extract .zip / .7z, move archives to 01_Originals/Zipped/
  3. Convert   → non-PDF files → PDF, move originals to 01_Originals/Converted/
  4. OCR       → scanned PDFs → searchable, move to 01_Originals/Scanned/
  5. Output    → _Intake/02_Normalized/ + manifest.csv

The manifest CSV records the chain of custody for every file so that
Claude / ChatGPT can verify what any document claimed to be.
"""
from __future__ import annotations

import csv
import hashlib
import logging
import os
import re
import shutil
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

log = logging.getLogger(__name__)

MANIFEST_FIELDS = [
    'OriginalPath', 'OriginalFilename', 'NormalizedFilename',
    'ConversionStep', 'SHA256_Original', 'SHA256_Normalized', 'DateProcessed',
]

SKIP_NAMES = {'.ds_store', 'thumbs.db', 'desktop.ini', '.gitkeep'}
SKIP_EXTS  = {'.tmp', '.lnk', '.url', '.pyc', '.pyo', '.db', '.ini'}
IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.heic', '.bmp', '.tiff', '.tif'}
AUDIO_EXTS = {'.mp3', '.m4a', '.wav', '.ogg', '.aac', '.flac'}
OFFICE_EXTS = {'.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx'}
ZIP_EXTS   = {'.zip', '.7z'}

# Leptonica (used by fitz OCR) is not thread-safe — serialize calls through this lock.
# ocrmypdf is subprocess-based and doesn't need it, but the fitz fallback does.
_leptonica_lock = threading.Lock()

_CPU_COUNT = os.cpu_count() or 4


def normalize_folder(
    source_folder: str,
    case_root: Path,
    progress_cb: Optional[Callable[[str, int, int], None]] = None,
    stop_check: Optional[Callable[[], bool]] = None,
) -> Path:
    """
    Run the full normalization pipeline.
    Returns path to 02_Normalized/ for intake to scan.
    progress_cb(step_label, done, total)
    stop_check() returns True when cancellation is requested.
    """
    def _prog(label: str, done: int = 0, total: int = 0):
        if progress_cb:
            progress_cb(label, done, total)

    def _stopped() -> bool:
        return bool(stop_check and stop_check())

    intake_dir    = case_root / '_Intake'
    originals_dir = intake_dir / '01_Originals'
    normalized_dir = intake_dir / '02_Normalized'

    for d in (originals_dir / 'Zipped',
              originals_dir / 'Converted',
              originals_dir / 'Scanned',
              normalized_dir):
        d.mkdir(parents=True, exist_ok=True)

    manifest_path = intake_dir / 'manifest.csv'
    manifest_rows: List[dict] = []

    # Load already-processed SHA256s so we never re-process a file
    already_done: set = _load_processed_hashes(manifest_path)

    # Fast-lookup: stems already present in 02_Normalized/ (no file reads needed)
    normalized_stems = {p.stem.lower() for p in normalized_dir.glob('*') if p.is_file()}

    # ── Step 1: Flatten ──────────────────────────────────────────────────────
    _prog('Scanning source folder...')
    intake_dir_resolved = intake_dir.resolve()

    all_files = []
    for p in Path(source_folder).rglob('*'):
        if not p.is_file():
            continue
        # Never re-process files that live inside _Intake/ itself
        try:
            p.resolve().relative_to(intake_dir_resolved)
            continue   # file is inside _Intake/ — skip
        except ValueError:
            pass
        if p.name.lower() in SKIP_NAMES:
            continue
        if p.suffix.lower() in SKIP_EXTS:
            continue
        # Skip _OCR copies
        if '_OCR.' in p.name or p.stem.endswith('_OCR'):
            continue
        all_files.append(p)

    # Filter out already-processed files:
    #   1. Fast path — output stem already exists in 02_Normalized/
    #   2. SHA256 in manifest (catches renames / format conversions)
    #   3. Content dedup — same SHA256 as another file already queued this run
    # Cache hashes here so Step 1 and Step 3/4 manifest rows don't re-read.
    file_hashes: Dict[str, str] = {}   # source path str → sha256
    seen_hashes: set = set(already_done)
    new_files = []
    for p in all_files:
        if p.stem.lower() in normalized_stems:
            continue
        h = _sha256(p)
        file_hashes[str(p)] = h
        if h in seen_hashes:
            log.info('Dedup: skipping duplicate content %s', p.name)
            continue
        seen_hashes.add(h)
        new_files.append(p)
    skipped = len(all_files) - len(new_files)
    if skipped:
        _prog(f'Skipping {skipped} already-normalized / duplicate file(s)...')

    all_files = new_files
    copy_total_bytes = sum(p.stat().st_size for p in all_files)
    _prog(f'Flattening {len(all_files)} new file(s)...', 0, max(copy_total_bytes, 1))

    flat_files: List[Path] = []
    copy_hashes: Dict[str, str] = {}   # copy path str → sha256 (reused from source)
    copy_bytes_done = 0
    for src in all_files:
        if _stopped():
            _write_manifest(manifest_path, manifest_rows)
            return normalized_dir
        dest_name = _unique_name(originals_dir, src.name)
        dest = originals_dir / dest_name
        shutil.copy2(src, dest)
        flat_files.append(dest)
        copy_hashes[str(dest)] = file_hashes.get(str(src), '')
        copy_bytes_done += src.stat().st_size
        _prog(f'Copying {src.name}', copy_bytes_done, max(copy_total_bytes, 1))

    # ── Step 2: Unzip ────────────────────────────────────────────────────────
    if _stopped():
        _write_manifest(manifest_path, manifest_rows)
        return normalized_dir
    zips = [f for f in flat_files if f.suffix.lower() in ZIP_EXTS]
    if zips:
        _prog(f'Extracting {len(zips)} archive(s)...', 0, len(zips))
        for i, z in enumerate(zips):
            if _stopped():
                _write_manifest(manifest_path, manifest_rows)
                return normalized_dir
            extracted = _extract_archive(z, originals_dir)
            flat_files.extend(extracted)
            shutil.move(str(z), str(originals_dir / 'Zipped' / z.name))
            flat_files = [f for f in flat_files if f != z]
            _prog(f'Extracted {z.name}', i + 1, len(zips))

    # ── Step 3: Convert to PDF ───────────────────────────────────────────────
    if _stopped():
        _write_manifest(manifest_path, manifest_rows)
        return normalized_dir
    to_convert = [f for f in flat_files
                  if f.suffix.lower() in IMAGE_EXTS
                  and f.exists()]
    if to_convert:
        _prog(f'Converting {len(to_convert)} image(s) to PDF...', 0, len(to_convert))
        converted: List[Tuple[Path, Optional[Path]]] = []

        def _do_convert(src: Path) -> Tuple[Path, Optional[Path]]:
            return src, _convert_to_pdf(src, originals_dir)

        with ThreadPoolExecutor(max_workers=_CPU_COUNT) as pool:
            img_futures = {pool.submit(_do_convert, src): src for src in to_convert}
            for i, future in enumerate(as_completed(img_futures)):
                if _stopped():
                    _write_manifest(manifest_path, manifest_rows)
                    return normalized_dir
                src, pdf_path = future.result()
                converted.append((src, pdf_path))
                _prog(f'Converted {src.name}', i + 1, len(to_convert))

        converted_srcs = set()
        for src, pdf_path in converted:
            if pdf_path:
                manifest_rows.append({
                    'OriginalPath':      str(src),
                    'OriginalFilename':  src.name,
                    'NormalizedFilename': pdf_path.name,
                    'ConversionStep':    'convert',
                    'SHA256_Original':   copy_hashes.get(str(src), _sha256(src)),
                    'SHA256_Normalized': _sha256(pdf_path),
                    'DateProcessed':     datetime.now().isoformat(),
                })
                flat_files.append(pdf_path)
                try:
                    shutil.move(str(src), str(originals_dir / 'Converted' / src.name))
                except Exception:
                    pass
            converted_srcs.add(src)
        flat_files = [f for f in flat_files if f not in converted_srcs]

    # ── Step 4: OCR all PDFs (parallel) ─────────────────────────────────────
    pdfs = [f for f in flat_files if f.suffix.lower() == '.pdf' and f.exists()]
    pdf_sizes = {p: p.stat().st_size for p in pdfs}
    ocr_total_bytes = max(sum(pdf_sizes.values()), 1)
    _prog(f'OCR-ing {len(pdfs)} PDFs...', 0, ocr_total_bytes)
    ocr_bytes_done = [0]
    ocr_prog_lock  = threading.Lock()

    def _run_ocr(pdf: Path):
        out_path, step = _ocr_pdf(pdf, normalized_dir)
        return pdf, out_path, step, copy_hashes.get(str(pdf), _sha256(pdf))

    with ThreadPoolExecutor(max_workers=_CPU_COUNT) as pool:
        futures = {pool.submit(_run_ocr, pdf): pdf for pdf in pdfs}
        for future in as_completed(futures):
            if _stopped():
                for f in futures:
                    f.cancel()
                _write_manifest(manifest_path, manifest_rows)
                return normalized_dir
            try:
                pdf, out_path, step, sha_orig = future.result()
            except Exception as exc:
                pdf = futures[future]
                log.error('OCR failed %s: %s', pdf.name, exc)
                continue
            with ocr_prog_lock:
                ocr_bytes_done[0] += pdf_sizes.get(pdf, 0)
                _prog(f'OCR: {pdf.name}', ocr_bytes_done[0], ocr_total_bytes)
            manifest_rows.append({
                'OriginalPath':       str(pdf),
                'OriginalFilename':   pdf.name,
                'NormalizedFilename': out_path.name,
                'ConversionStep':     step,
                'SHA256_Original':    sha_orig,
                'SHA256_Normalized':  _sha256(out_path),
                'DateProcessed':      datetime.now().isoformat(),
            })
            if step == 'ocr':
                try:
                    shutil.move(str(pdf), str(originals_dir / 'Scanned' / pdf.name))
                except Exception:
                    pass

    # ── Step 5: Pass-through anything left (office docs, audio, text, other) ──
    # Images were converted to PDF and OCR'd above. Everything else — .docx,
    # .xlsx, .eml, .txt, audio, etc. — is copied as-is so the scan step can
    # extract text natively and categorise them.
    leftover = [f for f in flat_files
                if f.suffix.lower() not in {'.pdf'}
                and f.exists()]
    if leftover:
        pass_total_bytes = max(sum(f.stat().st_size for f in leftover), 1)
        _prog(f'Copying {len(leftover)} audio/other file(s)...', 0, pass_total_bytes)
        pass_bytes_done = 0
        for f in leftover:
            dest_name = _unique_name(normalized_dir, f.name)
            dest = normalized_dir / dest_name
            shutil.copy2(f, dest)
            manifest_rows.append({
                'OriginalPath':      str(f),
                'OriginalFilename':  f.name,
                'NormalizedFilename': dest.name,
                'ConversionStep':    'passthrough',
                'SHA256_Original':   _sha256(f),
                'SHA256_Normalized': _sha256(dest),
                'DateProcessed':     datetime.now().isoformat(),
            })
            pass_bytes_done += f.stat().st_size
            _prog(f'Copied {f.name}', pass_bytes_done, pass_total_bytes)

    # ── Write manifest ───────────────────────────────────────────────────────
    _write_manifest(manifest_path, manifest_rows)
    _prog('Normalization complete.', 1, 1)

    log.info('Normalized %d files → %s', len(list(normalized_dir.iterdir())), normalized_dir)
    return normalized_dir


# ── Helpers ──────────────────────────────────────────────────────────────────

def _unique_name(folder: Path, name: str) -> str:
    """Return a filename that doesn't collide in folder."""
    dest = folder / name
    if not dest.exists():
        return name
    stem = Path(name).stem
    ext  = Path(name).suffix
    for n in range(1, 9999):
        candidate = f'{stem}_{n:04d}{ext}'
        if not (folder / candidate).exists():
            return candidate
    return name


def _extract_archive(archive: Path, dest_dir: Path) -> List[Path]:
    extracted: List[Path] = []
    try:
        if archive.suffix.lower() == '.zip':
            with zipfile.ZipFile(archive) as z:
                for member in z.namelist():
                    info = z.getinfo(member)
                    if info.is_dir():
                        continue
                    filename = Path(member).name
                    if not filename or filename.lower() in SKIP_NAMES:
                        continue
                    dest_name = _unique_name(dest_dir, filename)
                    with z.open(member) as src, (dest_dir / dest_name).open('wb') as dst:
                        shutil.copyfileobj(src, dst)
                    extracted.append(dest_dir / dest_name)
        elif archive.suffix.lower() == '.7z':
            try:
                import py7zr
                with py7zr.SevenZipFile(archive, mode='r') as z:
                    z.extractall(path=dest_dir)
                    extracted = [dest_dir / n for n in z.getnames()
                                 if not n.endswith('/')]
            except ImportError:
                log.warning('py7zr not installed — skipping .7z: %s', archive.name)
    except Exception as exc:
        log.error('Archive extraction failed %s: %s', archive.name, exc)
    return extracted


def _convert_to_pdf(src: Path, work_dir: Path) -> Optional[Path]:
    ext  = src.suffix.lower()
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', src.stem)
    out  = work_dir / _unique_name(work_dir, f'{stem}.pdf')
    try:
        if ext in IMAGE_EXTS:
            return _image_to_pdf(src, out)
    except Exception as exc:
        log.error('Convert failed %s: %s', src.name, exc)
    return None


def _image_to_pdf(src: Path, out: Path) -> Optional[Path]:
    try:
        # Register HEIC support if available
        if src.suffix.lower() == '.heic':
            try:
                from pillow_heif import register_heif_opener
                register_heif_opener()
            except ImportError:
                log.warning('pillow-heif not installed — skipping HEIC: %s', src.name)
                return None
        from PIL import Image
        img = Image.open(src).convert('RGB')
        img.save(str(out), 'PDF', resolution=150)
        return out
    except ImportError:
        # Fallback: pymupdf
        try:
            import fitz
            doc = fitz.open(str(src))
            pdf = fitz.open()
            pdf.insert_pdf(doc)
            pdf.save(str(out))
            return out
        except Exception as exc2:
            log.error('Image-to-PDF fallback failed %s: %s', src.name, exc2)
    return None


def _ocr_pdf(src: Path, normalized_dir: Path) -> Tuple[Path, str]:
    """
    Copy src to normalized_dir. If scanned (no text layer), run OCR first.
    Tries ocrmypdf first (better quality, thread-safe). Falls back to fitz
    with a lock to prevent Leptonica thread collisions.
    Returns (dest_path, step) where step is 'passthrough' or 'ocr'.
    """
    dest_name = _unique_name(normalized_dir, src.name)
    dest = normalized_dir / dest_name

    # Check if the PDF already has a usable text layer
    try:
        import fitz
        doc = fitz.open(str(src))
        text = ''.join(p.get_text() for p in doc)
        doc.close()
        if len(text.strip()) > 50:
            shutil.copy2(src, dest)
            return dest, 'passthrough'
    except Exception:
        pass

    # Primary: ocrmypdf — subprocess-based, thread-safe, Tesseract LSTM quality
    try:
        import ocrmypdf
        ocrmypdf.ocr(
            str(src), str(dest),
            skip_text=True,       # don't re-OCR pages that already have text
            deskew=True,          # straighten tilted scans
            rotate_pages=True,    # fix upside-down / sideways pages
            optimize=1,
            progress_bar=False,
        )
        return dest, 'ocr'
    except ImportError:
        pass
    except Exception as exc:
        log.warning('ocrmypdf failed %s (%s) — falling back to fitz', src.name, exc)

    # Fallback: fitz OCR serialized through lock (Leptonica is not thread-safe)
    try:
        import fitz
        doc = fitz.open(str(src))
        out_doc = fitz.open()
        for page in doc:
            pix = page.get_pixmap(dpi=300)
            with _leptonica_lock:
                out_doc.insert_pdf(fitz.open('pdf', pix.pdfocr_tobytes()))
        out_doc.save(str(dest))
        doc.close()
        return dest, 'ocr'
    except Exception as exc:
        log.error('OCR failed %s: %s', src.name, exc)
        shutil.copy2(src, dest)
        return dest, 'passthrough'


def _sha256(path: Path) -> str:
    if not path.exists():
        return ''
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def _load_processed_hashes(manifest_path: Path) -> set:
    """Return set of SHA256_Original hashes already in the manifest."""
    hashes: set = set()
    if not manifest_path.exists():
        return hashes
    try:
        with manifest_path.open(newline='', encoding='utf-8-sig') as f:
            for row in csv.DictReader(f):
                h = row.get('SHA256_Original', '').strip()
                if h:
                    hashes.add(h)
    except Exception as exc:
        log.warning('Could not read manifest: %s', exc)
    return hashes


def _write_manifest(path: Path, rows: List[dict]) -> None:
    write_header = not path.exists()
    try:
        with path.open('a', newline='', encoding='utf-8-sig') as f:
            w = csv.DictWriter(f, fieldnames=MANIFEST_FIELDS, extrasaction='ignore')
            if write_header:
                w.writeheader()
            w.writerows(rows)
    except OSError as exc:
        log.error('Manifest write failed: %s', exc)
