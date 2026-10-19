"""Download NC AOC forms or a county's local rules from nccourts.gov as a step."""
from __future__ import annotations

from pathlib import Path

from app import forms_scraper
from app.steps.base import CANCELLED, COMPLETE, Step, StepContext, StepResult

AOC, LOCAL_RULES = "aoc", "local_rules"


def county_names() -> list:
    """Counties with a local-rules page, for the picker."""
    return sorted(forms_scraper.COUNTY_IDS)


class FormsStep(Step):
    name = "forms"

    def __init__(self, dest_folder: str, mode: str = AOC, county: str = ""):
        if mode not in (AOC, LOCAL_RULES):
            raise ValueError(f"unknown forms mode {mode!r}")
        self.dest_folder, self.mode, self.county = Path(dest_folder), mode, county

    def run(self, ctx: StepContext) -> StepResult:
        self.dest_folder.mkdir(parents=True, exist_ok=True)
        if self.mode == LOCAL_RULES:
            downloaded, skipped = forms_scraper.download_local_rules(
                self.dest_folder, county=self.county,
                progress_cb=ctx.progress, stop_check=ctx.should_stop)
        else:
            downloaded, skipped = forms_scraper.download_aoc_forms(
                self.dest_folder, progress_cb=ctx.progress, stop_check=ctx.should_stop)
        status = CANCELLED if ctx.should_stop() else COMPLETE
        return StepResult(status, {"downloaded": downloaded, "skipped": skipped})
