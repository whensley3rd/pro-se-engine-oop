# ProSe Docket (Chrome extension)

Runs the docket work of `src/features/docket*.py` inside your own signed-in Chrome, instead of
attaching Playwright to a debug browser: saved eCourts searches, change detection, docket PDFs
and the original filings. It is a Manifest V3 extension with no build step.

**Status: not exercised against the live portal.** Everything below is split into what was run
and what only the live portal can confirm.

## Which Python code it mirrors

The port follows `src/features/_docket*.py` and `docket.py` as of `feature/docket-faster-downloads`
@ `d1de9c4` (read every pager page before downloading, direct viewer fetch with retries, viewer
address in a tab, one more try for failed filings). The DOM harness was run against that branch's
`src`/`tests` and against `main` @ `19684ff`; both pass. When the Python engine's portal code
changes, re-run the harness against it: that is what shows the two have drifted.

## Load it

1. `chrome://extensions` → turn on **Developer mode** → **Load unpacked** → choose this `extension/` folder.
2. Click the toolbar button. A tab (`runner.html`) opens; the work runs in that tab, so keep it open.
3. **Choose folder…** for the output. Chrome asks you to re-allow access once per browser session.
4. Make a saved search, then **Run & detect changes** or **Save dockets & filings**.

The extension uses the portal tab that is already open (or opens one). Sign in there first. If the
portal shows a CAPTCHA the tab is brought to the front; solve it and the job continues. A CAPTCHA is
never automated.

## What it does (ported from the Python engine)

| Piece | Source of truth |
| --- | --- |
| Smart Search form, status list, search modes | `docket.py` (`_do_search`, `CASE_STATUSES`) |
| Scoped outer/inner pagination, count checks, partial results | `_docket_pagination.py` |
| Register of Actions fields, judge, events (deduplicated on `Index #`) | `docket.py` (`_parse_events`) |
| Change detection (all eight change types, silent baseline run) | `docket.py` (`_store_case`) |
| Docket PDF (`Page.printToPDF`, same paper/margins; print-control popup) | `docket.py` (`_do_print_docket`) |
| Filing discovery, lazy sections, Kendo and Material pagers, event-total check | `_docket_documents.py` |
| Download order: document address → viewer address (3 tries) → viewer address in a tab → click | `_docket_documents.py` (`download`) |
| Document identity, file names, `v02` collisions, manifest, Case File Index.csv | `_docket_files.py` |
| End-of-case retry of each failed filing, pacing (5–10 s between pages, 1–2 s between documents) | `_docket_files.py`, `docket.py` |

Output matches the Python tree so either engine can resume the other's folder:

```
<chosen folder>/Case File Index.csv
<chosen folder>/Case No. <case>/Docket/<YYYY-MM-DD> Case No. <case> Docket.pdf
<chosen folder>/Case No. <case>/Case Events/<date> Case No. <case> <event>.<ext>
<chosen folder>/Case No. <case>/Hearings/Notices & Orders/…
<chosen folder>/Case No. <case>/.prose-case-files.json
```

A saved search is never rewritten: nothing is overwritten except the app-owned manifest, a taken name
gets ` v02`, ` v03`, a case whose Docket folder already has a docket PDF is not re-printed, and a failed
or aborted collection never advances the last-run time or sets a baseline.

## Cases at once

The **Cases at once** box (default 3, 1 to 6) is how many portal windows read cases at the same time.
Worker 1 is your portal tab; the others are spawned in their own windows and closed when the job
ends. Each window keeps its own 5 to 10 second pause, so 3 windows send about 3 times the requests
of 1. Raise it only as far as the portal tolerates; if you start seeing CAPTCHAs or `202` bot-check
pages, lower it. A CAPTCHA in any window is brought to the front and waited on. The search itself
and the results walk still run in one window. Not verified on the live portal: whether Chrome
throttles a spawned window that is covered by other windows.

## Permissions

| Permission | Why |
| --- | --- |
| `host_permissions: https://portal-nc.tylertech.cloud/*` | read the portal tab; fetch documents with your session |
| `scripting` | run the page readers (`portal-dom.js`) in the portal tab's page context |
| `debugger` | print the docket to PDF and perform a trusted click on a document control (a scripted click cannot open the portal's popup). Chrome shows a “started debugging this browser” bar while this happens |
| `webNavigation` | know when a navigation has reached `DOMContentLoaded` or failed |
| `downloads` | cancel and delete a stray file when the viewer address, opened in a tab to clear the portal's bot check, downloads instead of displaying |
| `unlimitedStorage` | IndexedDB holds searches, runs, cases and change history (events JSON can be large) |

No remote code, no analytics, no network traffic except to the portal. Because `debugger` attaches
to the tab, **it cannot run while the Python app's Playwright is attached to the same Chrome**.

## Verified here

- `node --test "tests/*.test.js"` (Node ≥ 20, no dependencies): 37 tests.
  - Names, document identity, event JSON, viewer URL, CSV row, dates and statuses are compared with
    values the Python engine produced (`tests/golden.json`, regenerated by `tests/gen_golden.py`
    from the repository root). The hashes match, which is what lets the two engines recognise each
    other's files.
  - Event/judge/header parsing, the diff for all eight change types, search validation, document
    validation.
  - The case-file store, manifest, collisions, docket de-duplication and the index CSV against an
    in-memory File System Access stand-in.
  - The filing batch (download, duplicate identity, restricted document, one retry, second run
    finds files present, stop mid-case) with fake page readers.
  - The collector against a scripted portal (page walk, short page, missing grid, party cards).
- `python -m pytest <this folder>/tests/test_dom_harness.py`, run from the Python repository's
  root: 21 tests. It loads `portal-dom.js` and the real collector/document code into headless Chrome
  against the Python engine's synthetic portal markup (`tests/test_docket_pagination.py`,
  `tests/test_docket_documents.py`, `tests/fixtures/*`) and checks the extension returns the same
  cases, the same issue reasons, and the same document identities, titles and sections as the Python
  engine on the same markup.

- `python -m pytest <this folder>/tests/test_extension_smoke.py`, from the same root: 10 tests. It
  loads this folder as an unpacked extension into Playwright's bundled Chromium (branded Chrome 137+
  ignores `--load-extension`, so this was not run in your Chrome) and answers every request to the
  portal host with a stand-in page. Checked: the service worker and `runner.html` start, a saved
  search persists in IndexedDB across a reload, `portal-dom.js` injects into the page's main world,
  navigation and page reads work, an authenticated `fetch()` returns bytes and headers,
  `chrome.debugger` prints a real PDF, a trusted click opens a popup that is tracked and closed, the
  click path takes a document that opens as a bare PDF popup (which cannot be scripted) and puts the
  case tab back, and a CAPTCHA page pauses the job, tells the UI, and resumes once the page clears.

## Not verified (needs the live portal)

- The Smart Search form fill (`fill` sets the value and fires `input`/`change`/`blur`; Playwright's
  `fill` differs in detail), submit, and the `WorkspaceMode` / `.loading` wait.
- CAPTCHA and WAF detection on the portal's real challenge pages (the pause/resume loop itself is covered by the smoke test, against a stand-in).
- The trusted click through `Input.dispatchMouseEvent`, the print-control popup, and the viewer
  popup/download paths.
- `fetch()` of the DisplayDoc address from the portal tab on the real portal (headers, `content-length`, the bot-check
  202 behaviour). Bytes travel from the page to the extension as base64 inside a script result; a very large filing may hit Chrome's result-size limit (unverified).
- Folder permission prompts and `showDirectoryPicker` behaviour (the smoke test never opens the picker), and writing through a real directory handle (the file tests use an in-memory stand-in).
- The live ROA markup. The selectors are the Python engine's, which its notes say were checked on
  2026-10-16/17; this extension has not re-checked them.

## Not ported (differences from the Python engine)

- **OS file locks.** A Web Lock keeps two extension tabs off one case; it cannot keep the Python app
  out. Do not run both on the same folder at once.
- **PyMuPDF page-count check and zip CRC test.** A PDF is accepted on its `%PDF-` header and `%%EOF`
  trailer; a zip on its `PK` header.
- **CDP Network-domain response capture and its eviction recovery.** Bytes come from same-origin
  `fetch()` or, for a viewer popup, from the embedded viewer's own address. A document the portal
  serves only as a browser download from the click path will time out and be reported failed.
- **The tab download in `_fetch_in_tab`.** The extension cannot read a file Chrome saved. It opens
  the viewer address in a tab to clear the bot check, cancels and deletes any download that starts,
  and asks again with a plain `fetch()`.
- **`LocalPath` in `Case File Index.csv`** is relative to the chosen folder; the browser does not
  expose absolute paths.
- Timestamps in `.prose-case-files.json` are written as ISO strings with a `Z` suffix.
- One search can run at a time, from one runner tab.

## If a selector is wrong

Save the page (Ctrl+S, “Webpage, Complete”) for a results page, a case page, and, if filings fail,
the expanded Case Events section. Selectors live in `portal-dom.js`; the same markup can be dropped
into `tests/` as a fixture the way `tests/fixtures/roa_*.html` are used by the Python tests.
