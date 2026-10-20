"""Dump the CAPTCHA frame tree from the already-open Chrome.

Run while a CAPTCHA is on screen. Attaches over CDP to the browser the app
already uses, so no second browser is launched, and prints every frame plus
the reCAPTCHA sitekey. This is how the selectors in docket.py get confirmed
rather than guessed.

    python scripts/recon.py [cdp_url]
"""

from __future__ import annotations

import re
import sys

from playwright.sync_api import sync_playwright

CDP = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:9222"
PORTAL = "https://portal-nc.tylertech.cloud/Portal/Home/Dashboard/29"
CANDIDATES = ("#recaptcha-anchor", ".recaptcha-checkbox", "div.recaptcha-checkbox-border")

with sync_playwright() as pw:
    try:
        browser = pw.chromium.connect_over_cdp(CDP)
    except Exception as exc:
        print(f"could not attach to {CDP}: {exc}")
        print("press 'Open debug Chrome' on the Docket tab first")
        raise SystemExit(1)

    contexts = list(browser.contexts)
    print(f"attached to {CDP}, {len(contexts)} context(s)")

    pages = [p for ctx in contexts for p in ctx.pages]
    if not pages:
        print("no tabs open - opening the portal")
        pages = [contexts[0].new_page()]
        pages[0].goto(PORTAL, wait_until="domcontentloaded")

    for i, page in enumerate(pages):
        print(f"--- page {i}: {page.title()!r}")
        print(f"    url: {page.url[:140]}")
        for frame in page.frames:
            url = frame.url or ""
            if "recaptcha" not in url and frame is page.main_frame:
                continue
            tag = "  <== recaptcha" if "recaptcha" in url else ""
            print(f"    frame name={frame.name!r}{tag}")
            print(f"      {url[:140]}")
            key = re.search(r"[?&]k=([^&]+)", url)
            if key:
                print(f"      sitekey k={key.group(1)}")
            for sel in CANDIDATES:
                try:
                    found = frame.query_selector(sel) is not None
                except Exception as exc:
                    found = f"error: {exc}"
                print(f"      {sel}: {found}")