"""Where the app keeps its files, whether run from source or as a frozen (PyInstaller) exe."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR_NAME = "ProSeEngine"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def resource_dir() -> Path:
    """Folder holding bundled read-only files (the repo root from source, _MEIPASS when frozen)."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def install_dir() -> Path:
    """Folder containing the exe (frozen) or the repo root (source)."""
    return Path(sys.executable).parent if is_frozen() else resource_dir()


def app_data_dir() -> Path:
    """Writable per-user folder for logs and diagnostics (created on demand)."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    p = Path(base) / APP_DIR_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def log_path() -> Path:
    """debug.log: repo root when run from source (as before); per-user folder when installed."""
    if is_frozen():
        return app_data_dir() / "debug.log"
    return resource_dir() / "debug.log"


def vendor_bin_dirs() -> list[str]:
    """Existing folders under <install>/vendor that hold bundled Tesseract / Ghostscript."""
    root = install_dir() / "vendor"
    candidates = [root / "tesseract", root / "gs" / "bin"]
    return [str(c) for c in candidates if c.is_dir()]
