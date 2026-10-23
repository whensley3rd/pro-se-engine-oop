# pro-se-litigation-engine

A pro-se litigation engine aiding in construction & maintenance of a chronological
ledger of events from discovery documents, email and text message correspondence,
and public records obtained on eCourts public records.

The repository currently contains **two subsystems**:

1. **Legacy desktop engine** (`app/`) — a working PySide6 application: NC Tyler
   eCourts scraper with change detection and notification, Gmail intake, folder
   normalization (unzip → convert → OCR → manifest), and an all-in-one document
   intake pipeline. Its intake classifier predates the current governance rules
   and is slated for replacement (see `LESSONS_LEARNED.md` §L14).
2. **Cataloging program** (specified, being built) — a rule-driven,
   pause-on-unknown classifier with a human-gated proposals → inventory
   promotion step and a master xlsx ledger as the source of truth. Governing
   documents, in required load order:
   1. `SCANNER_OPERATING_RULES.md` — runtime contract
   2. `CATALOGING_RULES_DESIGN.md` — rules/registry design contract
   3. `CATALOGING_REVISION_SPEC.md` — master architectural spec
   4. `LESSONS_LEARNED.md` — prior failure modes

Claude Code sessions must read `CLAUDE.md` first; it defines the load order,
hard rules, and session-start acknowledgment. Superseded documents live in
`old/` with date-stamped names — nothing at the repository root should carry a
version suffix.

## Setup

Windows: `install.bat` (installs dependencies, Playwright Chromium, and wires
the pre-commit hygiene hook via `git config core.hooksPath scripts`).
Unix: `install.sh`. Run the GUI with `run.bat` / `run.sh` (`python -m app.gui`).

### Required environment variable

`PRO_SE_ENGINE_MASTER_KEY` — the passphrase the stored SMTP password is
encrypted under. It is read from the environment and never stored in source.
Without it, saved notification credentials cannot be decrypted (the app logs
the misconfiguration and skips sending) and entering a new password in Settings
is declined with a warning while the rest of the save proceeds.

```bash
setx PRO_SE_ENGINE_MASTER_KEY "your-passphrase"
```

Changing the value invalidates the stored password — re-enter it in Settings.

### Appearance

The app follows the OS light/dark setting. To force one, set `PRO_SE_ENGINE_THEME`
to `light` or `dark`. Styling lives in `app/assets/theme.qss` and `app/theme.py`
(colours, fonts); widgets declare a role with `theme.variant(...)` / `theme.role(...)`
instead of inline stylesheets.

## Gmail access (`credentials.json`)

Only the **Gmail** tab needs this. It reads your mail (read-only) to import case emails and
attachments. The scraper, Intake and everything else work without it.

`sample.credentials.json` in the repo root shows the shape of the file. It contains placeholders
only and cannot work as-is. You need your own real one:

1. Go to <https://console.cloud.google.com/> and create a project (any name).
2. **APIs & Services -> Library**: search for "Gmail API" and click **Enable**.
3. **APIs & Services -> OAuth consent screen**: choose **External**, fill in the app name and your
   email, and under **Test users** add the Gmail address you will read from. (While the app is
   in "Testing" mode, only listed test users can sign in.)
4. **APIs & Services -> Credentials -> Create credentials -> OAuth client ID**, and set
   **Application type** to **Desktop app**. Any name is fine.
5. Click **Download JSON** on the new client. The download is named `client_secret_<...>.json`.
   Copy the values into the same shape as `sample.credentials.json`, or simply use the
   downloaded file as is. Both have the same `"installed"` structure. Save it as
   `credentials.json` somewhere only you can read.
6. In the app: **Gmail** tab -> **credentials.json** -> browse to that file -> **Connect**.
   A browser window opens once for Google sign-in. Approve the read-only access.

The values you need to find, and where they are:

| Field in the file | Where it comes from |
|---|---|
| `client_id` | Credentials page -> your OAuth client (ends in `.apps.googleusercontent.com`) |
| `client_secret` | Same client's detail page / the downloaded JSON |
| `project_id` | The project ID shown in the console's project picker |
| `auth_uri`, `token_uri`, `auth_provider_x509_cert_url`, `redirect_uris` | Fixed values, same for everyone; leave as in the sample |

The app asks for one scope only: `https://www.googleapis.com/auth/gmail.readonly`.
After the first sign-in it caches a token at `~/.pro-se-litigation-engine/gmail_token.json`;
delete that file to sign in again or switch accounts.

**Keep these private.** `credentials.json` and `gmail_token.json` are in `.gitignore`, and the
pre-commit hook rejects a commit that stages `credentials.json`. Never paste either file into a
chat, issue or email. If one leaks, delete the OAuth client in the console and create a new one.

## Running the classifier (cataloging, Phase 3)

```
python -m app.classifier --case 20-CVD-6144 --root "<folder of PDFs>" --source-context local_disk
```

It classifies only with human-authored rules in `cases/<case>/rules/`, and **stops at the first file it cannot classify**
(UNKNOWN, OCR problem, incomplete match, or a high-risk conflict), showing the text and why. At the prompt:
`s` skips (marks the file `UNKNOWN_PENDING_REVIEW`), `r` reloads after you edit `rules/` or `app/doc_types/`
(files skipped earlier are re-checked), `a` aborts. Output goes only to `cases/<case>/doc_proposals.xlsx`
(proposals, never inventory). `--resume R0001` continues a stopped run; `--dry-run <rule file>` shows what one
rule would match and writes nothing.

It refuses to start if any of the eight template variables in Settings is empty, if a rule or registry entry fails
validation, or if `--root` can't be reached. Interim: the file queue and vocabulary come from this command and the
spec-gate CSV until issues #27 and #8 land.

## Tests

```bash
python -m pip install -e ".[dev]" && python -m pytest
```

Covers filename construction and routing, intake's text-detection helpers,
change-detection hashes, and the SMTP crypto, plus the doctests in
`app/intake.py`. Everything runs on the standard library plus `cryptography` —
no Qt, network, PyMuPDF, or Tesseract required. `app/gui.py` is excluded from
collection: it mutates `PATH` at import and its `main()` can trigger a
dependency-install dialog.

## Releasing the installer (the `production` branch)

`main` is where all development happens. `production` is **not a fork** — it is `main`
at a known-good commit, so every fix lands once and is released by merging. The same
`app/` code serves both the source run and the installer (`app/paths.py` switches
behaviour when frozen); everything installer-specific lives in `packaging/`.

One-time prerequisites on the build machine (Windows): Python 3.11+, Inno Setup
(`winget install JRSoftware.InnoSetup`), and the two tools that get bundled into the installer:
`winget install ArtifexSoftware.GhostScript` and `winget install UB-Mannheim.TesseractOCR`.

To cut a release:

```
git checkout production
git merge main
packaging\build.ps1          # builds dist\ProSeEngine and dist\ProSeEngine-Setup-<version>.exe
```

`build.ps1` builds in a fresh venv and **fails** if personal files (`records.db`, tokens,
`credentials.json`, `cases/`, `.claude/`) end up in the build. Bump `version` in
`pyproject.toml` before a release. **Status:** first build run 2026-10-04: the app folder
builds (about 544 MB), the leak check passes, `ProSeEngine-Setup-0.1.0.exe` (about 131 MB)
installs silently, the installed app starts, and uninstall keeps user data. Ghostscript and
Tesseract OCR (with English data) are **bundled** under `vendor\` (copied from the build machine by
`packaging\stage-vendor.ps1`, which also checks they run with no system install; a scanned PDF was OCR'd
using only the bundled copies). Licenses and the Ghostscript (AGPL) source offer ship in
`vendor\THIRD-PARTY-NOTICES.txt`. Google Chrome is not bundled: the app drives the user's own Chrome.
Not yet done: a test on a clean Windows profile, and code signing (deliberately skipped: recipients see
SmartScreen's "More info -> Run anyway"). **Licensing flag:** PyMuPDF (used for PDF text) is AGPL-3.0, so
giving the installer to other people carries AGPL obligations for this application too; see issue #22.

Developing: just work on `main` and merge when you want a release. You do not need to
touch `packaging/` for ordinary app changes.
