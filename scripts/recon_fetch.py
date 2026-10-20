"""Can portal documents be fetched directly with HTTP?

Answers the three questions that decide whether parallel downloading is viable:

  1. Is the document viewer URL stable and constructible from the DOM?
  2. Does it return raw PDF bytes, or an HTML wrapper around a PDF?
  3. Are cookies alone enough, or is a per-request token needed?

Run while a case docket is open in the debug Chrome. It watches the network for
a few seconds - open ONE document during that window - then prints candidate
URLs, the browser's cookies, and attempts a direct fetch with requests.

    python scripts/recon_fetch.py [cdp_url] [watch_seconds]
"""

from __future__ import annotations

import sys
from urllib.parse import urljoin

import requests
from playwright.sync_api import sync_playwright

CDP = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:9222"
WATCH_S = float(sys.argv[2]) if len(sys.argv) > 2 else 25.0
DOC_WORDS = ("document", "viewer", "download", "pdf", "material", "filing")

seen: list[tuple[int, str, str]] = []

with sync_playwright() as pw:
    browser = pw.chromium.connect_over_cdp(CDP)
    ctx = browser.contexts[0]
    if not ctx.pages:
        print("no tabs - start the app and load a docket first")
        raise SystemExit(1)
    page = ctx.pages[0]

    def on_response(resp) -> None:
        try:
            ct = (resp.headers or {}).get("content-type", "")
            low = resp.url.lower()
            if "pdf" in ct or any(w in low for w in DOC_WORDS):
                seen.append((resp.status, ct, resp.url))
        except Exception:
            pass

    page.on("response", on_response)
    print(f"watching {WATCH_S:.0f}s - open ONE document in Chrome now")
    page.wait_for_timeout(int(WATCH_S * 1000))

    print("")
    print("-- candidate document URLs in the DOM --")
    cands = page.evaluate(
        """() => {
          const out = [];
          for (const a of document.querySelectorAll('a[href]')) {
            const h = a.getAttribute('href') || '';
            if (/document|viewer|download|pdf|material|filing/i.test(h))
              out.push({url: h, what: 'a', extra: a.textContent.trim().slice(0, 60)});
          }
          for (const el of document.querySelectorAll('[data-url],[data-href],[data-documentid],[data-id]')) {
            out.push({url: el.getAttribute('data-url') || el.getAttribute('data-href') || '',
                      what: el.tagName,
                      extra: 'id=' + (el.getAttribute('data-documentid') || el.getAttribute('data-id')) +
                             ' cls=' + String(el.className).slice(0, 70)});
          }
          for (const el of document.querySelectorAll('iframe[src],embed[src],object[data]')) {
            out.push({url: el.getAttribute('src') || el.getAttribute('data'), what: el.tagName, extra: ''});
          }
          return out.slice(0, 40);
        }"""
    )
    for c in cands:
        print(f"  {c['what']} {c['url'][:130]}")
        if c["extra"]:
            print(f"     {c['extra'][:150]}")
    if not cands:
        print("  (none - the docket may not be open)")

    print("")
    print("-- document-ish responses seen --")
    for status, ct, url in seen[-25:]:
        print(f"  {status} {ct[:38]:38} {url[:125]}")
    if not seen:
        print("  (none - did you open a document?)")

    jar = ctx.cookies()
    print("")
    print(f"-- cookies held ({len(jar)}) --")
    for c in jar:
        print(f"  {c['name']:32} domain={c['domain']} len={len(c['value'])}")

    target = None
    for _status, ct, url in reversed(seen):
        if "pdf" in ct.lower():
            target = url
            break
    if target is None:
        for c in cands:
            low = c["url"].lower()
            if low.endswith(".pdf") or "document" in low or "viewer" in low:
                target = urljoin(page.url, c["url"])
                break

    print("")
    print("-- direct fetch attempt --")
    if target is None:
        print("  no candidate URL - open a document and rerun")
        raise SystemExit(0)

    session = requests.Session()
    for c in jar:
        session.cookies.set(c["name"], c["value"], domain=c["domain"], path=c.get("path", "/"))
    session.headers.update({"User-Agent": page.evaluate("() => navigator.userAgent")})

    print(f"  GET {target[:130]}")
    try:
        r = session.get(target, timeout=30, allow_redirects=True)
    except Exception as exc:
        print(f"  request failed: {exc}")
        raise SystemExit(0)

    print(f"  status={r.status_code} content-type={r.headers.get('content-type')}")
    print(f"  bytes={len(r.content)} magic={r.content[:8]!r}")
    if r.content[:4] == b"%PDF":
        print("  ==> RAW PDF BYTES. Direct parallel fetch works.")
    elif b"%PDF" in r.content[:8192]:
        print("  ==> HTML wrapper containing a PDF.")
    else:
        print("  ==> not a PDF. Body head:")
        print(r.text[:400])