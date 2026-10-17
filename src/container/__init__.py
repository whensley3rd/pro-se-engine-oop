"""The Wire-Up: the only package allowed to import both ``src.ui`` and
``src.features``. Builds concrete objects and injects them."""

from src.container.wiring import Services, build_mock, build_production
from src.container.docket_worker import build_docket_worker
from src.container.local_login import local_session

__all__ = ["Services", "build_mock", "build_production", "build_docket_worker", "local_session"]
