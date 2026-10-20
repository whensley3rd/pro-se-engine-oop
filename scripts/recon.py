"""Dump the live challenge page as JSON: iframes, sitekeys, recaptcha shape.

Run while the "Human Verification" page is on screen. Waits for the challenge
to render before dumping. Prints whether a clickable checkbox exists, which
decides whether the widget is v2 checkbox or v2 invisible.

    python scripts/recon.py [cdp_url]
"""

from __future__ import annotations

import json
import sys
import time

from playwright.sync_api import sync_playwright

CDP = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:9222"
PORTAL = "https://portal-nc.tylertech.cloud/Portal/Home/Dashboard/29"
WAIT_S = 45.0

PROBE = """() => {
  const out = {title: document.title, iframes: [], sitekeys: [], flags: {}};
  for (const f of document.querySelectorAll('iframe')) {
    out.iframes.push({src: f.getAttribute('src'), id: f.id, title: f.getAttribute('title')});
  }
  for (const el of document.querySelectorAll('[data-sitekey]')) {
    out.sitekeys.push({tag: el.tagName, cls: String(el.className), key: el.getAttribute('data-sitekey')});
  }
  const q = (s) => !!document.querySelector(s);
  out.flags = {
    captcha_container: q('#captcha-container'),
    challenge_container: q('#challenge-container'),
    grecaptcha_div: q('.g-recaptcha'),
    anchor_frame: q('iframe[src*="recaptcha/api2/anchor"]'),
    bframe: q('iframe[src*="recaptcha/api2/bframe"]'),
    badge: q('.grecaptcha-badge'),
    checkbox: q('#recaptcha-anchor'),
  };
  out.scripts = [...document.querySelectorAll('script[src]')]
    .map((s) => s.src).filter((s) => s.includes('recaptcha'));
  out.body = document.body ? document.body.innerText.slice(0, 500) : '';
  return out;
}"""

with sync_playwright() as pw:
    try:
        browser = pw.chromium.connect_over_cdp(CDP)
    except Exception as exc:
        print(f"could not attach to {CDP}: {exc}")
        raise SystemExit(1)

    contexts = list(browser.contexts)
    pages = [p for ctx in contexts for p in ctx.pages]
    if not pages:
        print("no tabs open - opening the portal")
        pages = [contexts[0].new_page()]
        pages[0].goto(PORTAL, wait_until="domcontentloaded")

    page = pages[0]
    deadline = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        probe = page.evaluate(PROBE)
        if probe["flags"]["captcha_container"] or probe["flags"]["anchor_frame"] or probe["flags"]["grecaptcha_div"]:
            break
        page.wait_for_timeout(1000)

    print(f"url: {page.url[:160]}")
    print(json.dumps(probe, indent=2))
    print("")
    print("playwright frames:")
    for f in page.frames:
        print(f"  {f.name!r} {(f.url or '')[:160]}")