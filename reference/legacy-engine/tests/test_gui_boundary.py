"""The GUI only calls feature steps; it holds no feature logic (owner decision 2026-10-10).

AST scan of app/gui.py. KNOWN_VIOLATIONS is the baseline of what gui.py did when
this rule was introduced. Each refactor stage moves logic out of the GUI and must
delete the matching entries. The test fails both on a NEW violation and on a
baseline entry that no longer occurs, so the list can only shrink.
"""
from __future__ import annotations

import ast
from pathlib import Path

GUI = Path(__file__).resolve().parent.parent / "app" / "gui.py"

FORBIDDEN_IMPORTS = {"sqlite3", "openpyxl", "fitz", "yaml", "shutil"}
FORBIDDEN_CALLS = {"rmtree", "unlink", "rmdir", "_conn"}            # attribute or bare name
FORBIDDEN_OS_CALLS = {"remove"}                                     # os.remove
# App modules the GUI may import. Everything else is reached through app.steps.
ALLOWED_APP_IMPORTS = {"app", "app.steps", "app.db", "app.models", "app.paths", "app.theme",
                       "app.caseno", "app.setup_check", "app.notify"}
# Feature tables that belong in a feature module, not the GUI.
FORBIDDEN_TABLES = {"DOC_TYPE_OPTIONS", "DOC_TYPE_LABELS", "DOC_TYPE_FROM_LABEL"}

KNOWN_VIOLATIONS = {
    # Baseline from a scan of gui.py on 2026-10-10. Delete entries as stages land.
    # Stage 2/3 (classifier tab, retire legacy Intake tab):
    "app-import:app.intake", "app-import:app.filestore",
    "table:DOC_TYPE_OPTIONS", "table:DOC_TYPE_LABELS", "table:DOC_TYPE_FROM_LABEL",
    # Stage 4 (maintenance + Gmail steps):
    "app-import:app.gmail_intake", "call:db._conn", "call:shutil.rmtree", "call:f.unlink",
    "call:item.unlink", "call:manifest.unlink",
    # Scrape step (after the pause primitive is proven on the classifier):
    "app-import:app.scraper",
    # Stage 5 (bootstrap out of gui.py; also used by the resets above):
    "import:shutil",
}


def scan(source: str) -> set:
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for a in node.names:
                root = a.name.split(".")[0]
                if root in FORBIDDEN_IMPORTS:
                    found.add(f"import:{a.name}")
                if root == "app" and a.name not in ALLOWED_APP_IMPORTS:
                    found.add(f"app-import:{a.name}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            root = node.module.split(".")[0]
            if root in FORBIDDEN_IMPORTS:
                found.add(f"import:{node.module}")
            if root == "app":
                if node.module == "app":
                    for a in node.names:
                        if f"app.{a.name}" not in ALLOWED_APP_IMPORTS:
                            found.add(f"app-import:app.{a.name}")
                elif not (node.module in ALLOWED_APP_IMPORTS or node.module.startswith("app.steps.")):
                    found.add(f"app-import:{node.module}")
        elif isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
            if name in FORBIDDEN_CALLS:
                owner = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else ""
                found.add(f"call:{owner + '.' if owner else ''}{name}")
            if (name in FORBIDDEN_OS_CALLS and isinstance(f, ast.Attribute)
                    and isinstance(f.value, ast.Name) and f.value.id == "os"):
                found.add(f"call:os.{name}")
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id in FORBIDDEN_TABLES:
                    found.add(f"table:{t.id}")
    return found


def test_gui_adds_no_new_feature_logic():
    new = scan(GUI.read_text(encoding="utf-8")) - KNOWN_VIOLATIONS
    assert not new, ("gui.py gained feature logic; put it in an app/steps Step instead: "
                     + ", ".join(sorted(new)))


def test_baseline_only_shrinks():
    gone = KNOWN_VIOLATIONS - scan(GUI.read_text(encoding="utf-8"))
    assert not gone, "these were moved out of gui.py; delete them from KNOWN_VIOLATIONS: " + ", ".join(sorted(gone))


def test_scanner_catches_each_rule():
    src = ("import shutil\nfrom app import intake\nfrom app.filestore import x\nimport os\n"
           "DOC_TYPE_LABELS = {}\nshutil.rmtree(p)\nos.remove(p)\nwith db._conn() as c: pass\n"
           "from app.steps.forms_step import FormsStep\nfrom app import db\n")
    assert scan(src) == {"import:shutil", "app-import:app.intake", "app-import:app.filestore",
                         "table:DOC_TYPE_LABELS", "call:shutil.rmtree", "call:os.remove", "call:db._conn"}
