"""Recorded end-to-end run of the document workflow (issue #9).

Drives the real Tk window (``MainWindow``) over ``build_production`` services
in a throwaway directory, using only synthetic files and invented party names.
The only stand-in is the modal pause dialog: its ``show`` is replaced by a
scripted human who either authors a rule through the production rule-authoring
service and answers Reload, or answers Skip. Everything else is the real
screen code. Prints a transcript to stdout.

    python docs/verification/run_document_workflow.py
"""

from __future__ import annotations

import hashlib
import sys
import tempfile
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from contracts import (  # noqa: E402
    CaseSettings,
    MatchStatus,
    ReviewStatus,
    Resolution,
    RuleDefinition,
    RuleTerm,
)
from src.container import build_production  # noqa: E402
from src.ui.screens import classify as classify_module  # noqa: E402
from src.ui.main_window import MainWindow  # noqa: E402

SETTINGS = CaseSettings(
    plaintiff_name="Pat Plaintiff", defendant_name="Dana Defendant", plaintiff_counsel="self",
    plaintiff_firm="n/a", defendant_counsel="Casey Counsel", defendant_firm="Sample Firm LLP",
    judge_name="Jordan Judge", case_no="99CVD000001-000",
)
STATEMENT = (
    "Example Credit Union\nStatement Period 01/01/2024 to 01/31/2024\nAccount Holder: Dana Defendant\n"
    + "Ending balance and transaction detail follow for the period shown above. " * 8
)
MEMO = "A memorandum for which no rule exists yet. " * 20
RULE = RuleDefinition(
    rule_id="EXAMPLE_CU_STATEMENT",
    doc_type="bank_statement",
    required=(
        RuleTerm(text="Example Credit Union", anchor_class="institution_anchor"),
        RuleTerm(text="Statement Period", anchor_class="period_anchor"),
        RuleTerm(text="Account Holder:", anchor_class="holder_anchor"),
    ),
    fields=(("institution", "Example Credit Union"), ("holder", "defendant")),
)

_step = 0


def say(text: str = "") -> None:
    print(text, flush=True)


def step(title: str) -> None:
    global _step
    _step += 1
    say(f"\n### {_step}. {title}\n")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def main() -> None:
    root = Path(tempfile.mkdtemp(prefix="prose-run-"))
    say("# Recorded document-workflow run")
    say(f"\nPython {sys.version.split()[0]}, Tk {tk.TkVersion}. Throwaway directory; all inputs are synthetic.")

    def services():
        return build_production(
            root / "app.db", workspace_root=root / "workspace", cdp_url="http://127.0.0.1:9",
            token_path=root / "gmail_token.json", log_path=root / "debug.log",
        )

    def window(svc, session=None):
        win = MainWindow(
            authenticator=svc.authenticator, cases=svc.cases, intake=svc.intake, normalizer=svc.normalizer,
            classifier=svc.classifier, rule_authoring=svc.rule_authoring, review=svc.review, docket=svc.docket,
            docket_worker=svc.docket_worker, mail=svc.mail, scheduler=svc.scheduler, forms=svc.forms,
            setup=svc.setup, notifier=svc.notifier, session=session,
        )
        win._root.withdraw()
        return win

    svc = services()
    win = window(svc)
    status = lambda: win._status.get()  # noqa: E731

    step("Register and log in (login screen)")
    win._username.insert(0, "operator")
    win._password.insert(0, "correct horse")
    win._on_register()
    say(f"- Register: {status()}")
    win._on_login()
    say(f"- Login: {status()}")
    say(f"- Tabs: {', '.join(win._tabs.tab(t, 'text') for t in win._tabs.tabs())}")

    step("Create the case")
    win._new_case.insert(0, SETTINGS.case_no)
    win._on_new_case()
    say(f"- {status()}")
    case_id = win.case_id

    step("Classification is blocked until all eight template variables are set")
    win._classify_screen._on_start()
    say(f"- Start with empty settings: {status()}")

    step("Fill case settings and save")
    for name, field in win._settings_screen._fields.items():
        field.set(str(getattr(SETTINGS, name)))
    win._settings_screen._on_save()
    say(f"- {status()}")

    step("Prepare synthetic originals")
    originals = root / "originals"
    originals.mkdir()
    (originals / "a_statement.txt").write_text(STATEMENT, encoding="utf-8")
    (originals / "b_memo.txt").write_text(MEMO, encoding="utf-8")
    (originals / "b_memo_copy.txt").write_text(MEMO, encoding="utf-8")  # duplicate content
    (originals / "c_notes.txt").write_text("too short", encoding="utf-8")  # becomes an OCR-problem PDF
    video = root / "video"
    video.mkdir()
    (video / "clip.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    before = {p.name: sha(p) for d in (originals, video) for p in d.iterdir()}
    for name, digest in before.items():
        say(f"- `{name}` sha256 `{digest}...`")

    step("Normalize (Normalize tab)")
    screen = win._normalize_screen
    screen._source.insert(0, str(originals))
    screen._on_normalize()
    say(f"- {status()}")
    say(f"- Manifest rows: {len(svc.normalizer.manifest(win.session, case_id))}")
    normalized = Path(svc.normalizer.manifest(win.session, case_id)[0].output_path).parent

    step("Intake the normalized folder, then the video folder (Intake tab)")
    for folder in (normalized, video):
        win._intake_screen._folder.delete(0, "end")
        win._intake_screen._folder.insert(0, str(folder))
        win._intake_screen._source.set("local_disk")
        win._intake_screen._on_intake()
        say(f"- {folder.name}: {status()}")
    for record in svc.intake.files(win.session, case_id):
        say(f"- {record.file_id} `{record.original_filename}` {record.medium.value} -> {record.phase2_status.value}"
            f" (ocr {record.ocr_quality_status.value})")

    step("Classify with a scripted human at the pause dialog")
    pauses: list[str] = []

    class ScriptedPause:
        def __init__(self, parent, payload, resolve, author=None):
            self.payload, self.resolve = payload, resolve

        def show(self):
            payload = self.payload
            while payload is not None:
                pauses.append(f"{payload.file_id} ({payload.reason.value})")
                say(f"- Pause at {payload.file_id}, reason `{payload.reason.value}`, "
                    f"file {payload.position} of {payload.total}")
                if payload.file_id == first_file and not authored:
                    authored.append(True)
                    authoring = svc.rule_authoring
                    draft = authoring.begin(win.session, case_id, win._classify_screen._run_id, RULE.rule_id, "bank_statement")
                    authoring.edit(win.session, draft.draft_id, RULE)
                    authoring.confirm(win.session, draft.draft_id, "operator")
                    authoring.dry_run(win.session, draft.draft_id)
                    authoring.activate(win.session, draft.draft_id, "operator")
                    say(f"  - Human authored and activated rule `{RULE.rule_id}`; answers Reload")
                    payload = self.resolve(Resolution.RELOAD)
                else:
                    say("  - Human answers Skip")
                    payload = self.resolve(Resolution.SKIP)

    first_file = svc.intake.files(win.session, case_id)[0].file_id
    authored: list[bool] = []
    classify_module.PauseDialog = ScriptedPause
    win._classify_screen._on_start()
    say(f"- Start: {status()}")
    win._classify_screen._on_step()
    say(f"- After the run: {status()}")
    (run,) = svc.classifier.runs(win.session, case_id)
    say(f"- Run {run.run_id}: {run.status.value}, processed {run.processed} of {run.total}")

    step("Review: promote the matched proposal, reject the unknown one (Review tab)")
    review = win._review_screen
    review.refresh()
    proposals = review._proposals
    for p in proposals.items():
        say(f"- Proposal {p.proposal_id} for {p.file_id}: {p.match_status.value}, type `{p.doc_type}`, "
            f"rule `{p.rule_id}`")
    proposals.select_where(lambda p: p.match_status is MatchStatus.MATCHED)
    review._reviewer.set("operator")
    review._on_promote()
    say(f"- {status()}")
    proposals.select_where(lambda p: p.match_status is not MatchStatus.MATCHED and p.review_status is ReviewStatus.PENDING)
    review._reviewer.set("operator")
    review._notes.set("not a case document")
    review._on_reject()
    say(f"- {status()}")
    inventory = svc.review.inventory(win.session, case_id)
    say(f"- Inventory: {[(d.doc_id, d.doc_type, d.content_hash[:12]) for d in inventory]}")
    say(f"- Decision log: {[(e.action.value, e.actor) for e in svc.review.decision_log(win.session, case_id)]}")

    step("Source preservation")
    after = {p.name: sha(p) for d in (originals, video) for p in d.iterdir()}
    say(f"- Originals unchanged: {before == after}")

    step("Restart: rebuild the services and reopen the window")
    win.destroy()
    svc2 = services()
    session2 = svc2.authenticator.login("operator", "correct horse")
    win2 = window(svc2, session=session2)
    say(f"- Inventory after restart: {len(svc2.review.inventory(session2, case_id))} row(s) "
        f"(identical: {svc2.review.inventory(session2, case_id) == inventory})")
    say(f"- Decision log after restart: {len(svc2.review.decision_log(session2, case_id))} entries")
    say(f"- Settings after restart match: {svc2.cases.settings(session2, case_id) == SETTINGS}")
    win2.destroy()

    step("Setup checks and diagnostics")
    report = svc2.setup.run_checks(str(root))
    for result in report.results:
        say(f"- {result.check.value}: {result.status.value} ({'required' if result.required else 'optional'})")
    diagnostics = svc2.setup.diagnostics()
    say(f"- Log path `{Path(diagnostics.log_path).name}`; {len(diagnostics.log_tail)} line(s); error: "
        f"{diagnostics.log_error or 'none'}")
    say(f"\nPauses seen: {pauses}")


if __name__ == "__main__":
    try:
        main()
    except tk.TclError as exc:
        print(f"Tk unavailable: {exc}", file=sys.stderr)
        raise SystemExit(2)
