"""One module per notebook tab. Each screen holds exactly one injected
``contracts`` service, parses input, makes one interface call per handler and
renders the result or the error through the shell (the main window)."""

from src.ui.screens.base import Screen, Shell
from src.ui.screens.classify import ClassifyScreen
from src.ui.screens.docket import DocketScreen
from src.ui.screens.filing import FilingScreen
from src.ui.screens.grouped import GroupedScreen
from src.ui.screens.audit import AuditScreen
from src.ui.screens.projection import ProjectionScreen
from src.ui.screens.catalog_setup import CatalogSetupScreen
from src.ui.screens.ledger import LedgerScreen
from src.ui.screens.recatalog import RecatalogScreen
from src.ui.screens.forms import FormsScreen
from src.ui.screens.intake import IntakeScreen
from src.ui.screens.mail import MailScreen
from src.ui.screens.normalize import NormalizeScreen
from src.ui.screens.notify import NotifyScreen
from src.ui.screens.review import ReviewScreen
from src.ui.screens.schedule import ScheduleScreen
from src.ui.screens.settings import SettingsScreen
from src.ui.screens.setup import SetupScreen

__all__ = [
    "Screen",
    "Shell",
    "IntakeScreen",
    "NormalizeScreen",
    "NotifyScreen",
    "ClassifyScreen",
    "ReviewScreen",
    "DocketScreen",
    "MailScreen",
    "ScheduleScreen",
    "SettingsScreen",
    "FilingScreen",
    "LedgerScreen",
    "CatalogSetupScreen",
    "ProjectionScreen",
    "AuditScreen",
    "GroupedScreen",
    "RecatalogScreen",
    "FormsScreen",
    "SetupScreen",
]
