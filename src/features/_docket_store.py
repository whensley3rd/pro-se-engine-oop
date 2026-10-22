"""Shared atomic, no-overwrite storage for docket PDFs and original filings."""

from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path

from contracts import SearchAbortedError, StopCheck


class _VersionedFileStore:
    def __init__(self, folder: Path):
        self.folder = folder

    @staticmethod
    def digest(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    @staticmethod
    def matches(data: bytes, size: int, digest: str) -> bool:
        return len(data) == size and _VersionedFileStore.digest(data) == digest

    def save(self, filename: str, data: bytes, stop: StopCheck | None = None,
             pattern: str | None = None) -> Path | None:
        self.folder.mkdir(parents=True, exist_ok=True)
        if pattern is not None:
            digest = self.digest(data)
            for existing in self.folder.glob(pattern):
                if not existing.is_symlink() and self.matches(existing.read_bytes(), len(data), digest):
                    return None
        staging = self.folder / f".prose-{uuid.uuid4().hex}.part"
        created = False
        try:
            with staging.open("xb") as output:
                created = True
                for start in range(0, len(data), 65536):
                    self._stop(stop)
                    output.write(data[start:start + 65536])
                output.flush()
                os.fsync(output.fileno())
            self._stop(stop)
            return self.publish(staging, filename)
        finally:
            if created:
                staging.unlink(missing_ok=True)

    def publish(self, source: Path, filename: str) -> Path:
        """Move source without overwriting; collisions get ' v02', ' v03', ..."""
        target = self.folder / filename
        version = 1
        while True:
            try:
                if os.name == "nt":
                    os.rename(source, target)  # Windows rename refuses existing files
                else:
                    os.link(source, target)  # atomic publication, refuses existing files
                    source.unlink()
                return target
            except FileExistsError:
                version += 1
                target = self.folder / f"{Path(filename).stem} v{version:02d}{Path(filename).suffix}"

    @staticmethod
    def _stop(stop: StopCheck | None) -> None:
        if stop and stop():
            raise SearchAbortedError()
