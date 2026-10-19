"""Phase 0 normalization (flatten, unzip, convert, OCR) as a step."""
from __future__ import annotations

from pathlib import Path

from app.normalize import normalize_folder
from app.steps.base import CANCELLED, COMPLETE, Step, StepContext, StepResult


class NormalizeStep(Step):
    name = "normalize"

    def __init__(self, source_folder: str, case_root: str):
        self.source_folder, self.case_root = source_folder, Path(case_root)

    def run(self, ctx: StepContext) -> StepResult:
        out = normalize_folder(self.source_folder, self.case_root,
                               progress_cb=ctx.progress, stop_check=ctx.should_stop)
        status = CANCELLED if ctx.should_stop() else COMPLETE
        return StepResult(status, {"normalized_path": str(out)})
