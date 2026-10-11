"""One module per notebook tab. Each screen holds exactly one injected
``contracts`` service, parses input, makes one interface call per handler and
renders the result or the error through the shell (the main window)."""

from src.ui.screens.base import Screen, Shell
from src.ui.screens.classify import ClassifyScreen
from src.ui.screens.docket import DocketScreen
from src.ui.screens.intake import IntakeScreen
from src.ui.screens.mail import MailScreen
from src.ui.screens.normalize import NormalizeScreen
from src.ui.screens.review import ReviewScreen

__all__ = [
    "Screen",
    "Shell",
    "IntakeScreen",
    "NormalizeScreen",
    "ClassifyScreen",
    "ReviewScreen",
    "DocketScreen",
    "MailScreen",
]
