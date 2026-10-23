"""Plain-language "is this computer ready?" checks, shared by the first-run wizard and Settings."""
from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import List

from app import db, paths
from app.scraper import cdp_reachable, find_chrome


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    required: bool = True


def _writable(folder: str) -> tuple[bool, str]:
    if not folder:
        return False, "No folder chosen yet."
    p = Path(folder)
    try:
        p.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=p, delete=True):
            pass
        return True, str(p)
    except OSError as exc:
        return False, f"Can't write to {p}: {exc}"


def run_checks(base_folder: str = "", cdp_url: str = "http://127.0.0.1:9222") -> List[Check]:
    """Return one Check per requirement. Never raises."""
    out: List[Check] = []

    chrome = find_chrome()
    out.append(Check(
        "Google Chrome", bool(chrome),
        chrome or "Not found. Install Chrome from https://www.google.com/chrome — the docket "
                  "search drives your own Chrome.",
    ))

    up = cdp_reachable(cdp_url)
    out.append(Check(
        "Chrome debug window", up,
        "Running." if up else "Not running yet. It starts automatically when you run a search.",
        required=False,
    ))

    tess = shutil.which("tesseract")
    out.append(Check(
        "Tesseract OCR (reads scanned PDFs)", bool(tess),
        tess or "Not installed. Only needed for the Intake tab's scanned documents.",
        required=False,
    ))
    gs = shutil.which("gswin64c") or shutil.which("gs")
    out.append(Check(
        "Ghostscript (PDF repair for OCR)", bool(gs),
        gs or "Not installed. Only needed for the Intake tab's scanned documents.",
        required=False,
    ))

    if base_folder:
        ok, detail = _writable(base_folder)
        out.append(Check("Documents folder", ok, detail))

    try:
        db.init_db()
        db.load_settings()
        out.append(Check("Saved-data file", True, str(db.get_db_path())))
    except Exception as exc:  # noqa: BLE001 — report, don't crash the wizard
        out.append(Check("Saved-data file", False, f"Problem opening the database: {exc}"))

    return out


def diagnostics_text(max_lines: int = 200) -> str:
    """Last lines of the debug log plus a short environment header, for pasting into an email."""
    lines: list[str] = []
    lines.append(f"ProSe Engine diagnostics | frozen={paths.is_frozen()} | log={paths.log_path()}")
    p = paths.log_path()
    if p.exists():
        try:
            tail = p.read_text(encoding="utf-8", errors="replace").splitlines()[-max_lines:]
            lines.extend(tail)
        except OSError as exc:
            lines.append(f"(could not read log: {exc})")
    else:
        lines.append("(no log file yet)")
    return "\n".join(lines)
