# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec: one-FOLDER, windowed build of the desktop app.
# One-folder (not one-file) starts faster and trips far fewer antivirus false positives.
#
# Build:  packaging\build.ps1      (creates a clean venv, builds, checks for leaked files)
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).parent          # repo root (SPECPATH is the packaging/ folder)

datas, binaries, hiddenimports = [], [], []
for pkg in (
    "playwright",            # ships its own node driver; Chrome itself is the user's, not bundled
    "ocrmypdf", "pymupdf", "fitz", "pillow_heif", "py7zr",
    "googleapiclient", "google_auth_oauthlib", "google.auth",
    "docx", "pptx", "fpdf", "openpyxl", "yaml", "cryptography",
):
    try:
        d, b, h = collect_all(pkg)
    except Exception:                  # package not installed in this venv -> skip, build will warn
        continue
    datas += d
    binaries += b
    hiddenimports += h

# Read-only data the app needs at runtime (only if present in the repo).
for rel in ("app/doc_types", "app/assets"):  # assets: theme.qss + IBM Plex fonts
    p = ROOT / rel
    if p.is_dir():
        datas.append((str(p), rel))

icon = ROOT / "packaging" / "app.ico"

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["pytest", "tests", "tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ProSeEngine",
    console=False,                     # no black console window for the user
    icon=str(icon) if icon.exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name="ProSeEngine",
)
