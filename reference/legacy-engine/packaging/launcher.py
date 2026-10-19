"""Entry point for the packaged (PyInstaller) app. Runs the same GUI as `python -m app.gui`."""
from __future__ import annotations

import multiprocessing


def run() -> None:
    multiprocessing.freeze_support()   # ocrmypdf spawns worker processes; required when frozen
    from app.gui import main
    main()


if __name__ == "__main__":
    run()
