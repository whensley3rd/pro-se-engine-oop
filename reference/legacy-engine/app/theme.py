"""App-wide look: the calm-dashboard design system.

One stylesheet for the whole app (app/assets/theme.qss, filled from the tokens
below), IBM Plex fonts, and a light or dark palette that follows the OS.

Widgets never carry inline colours. They declare what they are:

    theme.variant(button, "primary")      # primary | secondary | ghost | danger | danger-quiet
    theme.role(label, "muted")            # title | muted | subtle | success | warning | danger | hint
    theme.color("success-surface")        # a QColor for model BackgroundRole etc.

Token values mirror the design system's tokens.json; change them there first.
"""
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication, QWidget

from app import paths

log = logging.getLogger(__name__)

TOKENS: dict[str, dict[str, str]] = {
    "light": {
        "surface-page": "#f5f6f3", "surface": "#ffffff", "surface-sunken": "#eceee9",
        "border": "#d8dcd5", "border-strong": "#868f88",
        "ink": "#1e2823", "ink-muted": "#4c5852", "ink-subtle": "#66716b",
        "accent": "#2b6a86", "accent-hover": "#22566d", "accent-surface": "#e4eff4", "on-accent": "#ffffff",
        "success": "#2a7149", "success-surface": "#e1f0e6",
        "warning": "#85570a", "warning-surface": "#faefd6",
        "danger": "#b0302a", "danger-surface": "#f9e3e1", "on-danger": "#ffffff",
        "console-surface": "#1e2823", "console-text": "#dde4df",
    },
    "dark": {
        "surface-page": "#121815", "surface": "#19211d", "surface-sunken": "#0f1412",
        "border": "#2c3631", "border-strong": "#66736b",
        "ink": "#e5ebe6", "ink-muted": "#aab5ae", "ink-subtle": "#8f9b94",
        "accent": "#86bdd6", "accent-hover": "#a3cfe2", "accent-surface": "#1c2f38", "on-accent": "#0e1b21",
        "success": "#82c99e", "success-surface": "#1b3226",
        "warning": "#e2b660", "warning-surface": "#352b16",
        "danger": "#f1918a", "danger-surface": "#3b201e", "on-danger": "#0e1b21",
        "console-surface": "#0c110f", "console-text": "#d4ddd7",
    },
}

UI_FONT = "IBM Plex Sans"
MONO_FONT = "IBM Plex Mono"

_mode = "light"


def assets_dir() -> Path:
    return paths.resource_dir() / "app" / "assets"


def mode() -> str:
    return _mode


def color(token: str) -> QColor:
    """A token's colour in the active theme."""
    return QColor(TOKENS[_mode][token])


def mono_font(point_size: int = 9) -> QFont:
    f = QFont(MONO_FONT, point_size)
    f.setStyleHint(QFont.Monospace)
    return f


def _restyle(w: QWidget) -> None:
    style = w.style()
    style.unpolish(w)
    style.polish(w)


def variant(button: QWidget, name: str, size: str | None = None) -> QWidget:
    """Mark a button primary / secondary / ghost / danger / danger-quiet (and optionally size='sm')."""
    button.setProperty("variant", name)
    if size:
        button.setProperty("size", size)
    _restyle(button)
    return button


def role(label: QWidget, name: str) -> QWidget:
    """Mark a label title / muted / subtle / success / warning / danger / hint."""
    label.setProperty("role", name)
    _restyle(label)
    return label


def _load_fonts() -> None:
    font_dir = assets_dir() / "fonts"
    for f in sorted(font_dir.glob("*.ttf")):
        if QFontDatabase.addApplicationFont(str(f)) < 0:
            log.warning("Could not load font %s", f.name)


def _detect_mode() -> str:
    try:
        scheme = QGuiApplication.styleHints().colorScheme()
        return "dark" if scheme == Qt.ColorScheme.Dark else "light"
    except AttributeError:  # Qt < 6.5
        return "light"


def _palette(t: dict[str, str]) -> QPalette:
    pal = QPalette()
    pairs = [
        (QPalette.Window, "surface-page"), (QPalette.Base, "surface"),
        (QPalette.AlternateBase, "surface"), (QPalette.Button, "surface"),
        (QPalette.WindowText, "ink"), (QPalette.Text, "ink"), (QPalette.ButtonText, "ink"),
        (QPalette.ToolTipBase, "ink"), (QPalette.ToolTipText, "surface"),
        (QPalette.Highlight, "accent"), (QPalette.HighlightedText, "on-accent"),
        (QPalette.PlaceholderText, "ink-subtle"), (QPalette.Link, "accent"),
    ]
    for r, key in pairs:
        pal.setColor(r, QColor(t[key]))
    for r in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, r, QColor(t["ink-subtle"]))
    return pal


def apply(app: QApplication, theme_mode: str | None = None) -> str:
    """Load fonts, palette and stylesheet. theme_mode: 'light', 'dark' or None to follow the OS."""
    global _mode
    _mode = theme_mode if theme_mode in TOKENS else _detect_mode()
    t = TOKENS[_mode]
    _load_fonts()
    app.setFont(QFont(UI_FONT, 10))
    app.setPalette(_palette(t))
    qss = (assets_dir() / "theme.qss").read_text(encoding="utf-8")
    qss = qss.replace("@icons", (assets_dir() / "icons").as_posix()).replace("@mode", _mode)
    for key in sorted(t, key=len, reverse=True):  # longest first: @accent-hover before @accent
        qss = qss.replace(f"@{key}", t[key])
    app.setStyleSheet(qss)
    return _mode
