"""Open the GitHub Pages build in headless Chromium and fail if any tab errors.

python build_pages.py && python tools/check_pages.py site
"""
from __future__ import annotations

import functools
import http.server
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright


def main(site: str = "site") -> int:
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(Path(site).resolve()))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.on("pageerror", lambda e: errors.append(f"page error: {e}"))
        page.on("console", lambda m: m.type == "error" and errors.append(f"console: {m.text}"))
        page.goto(url)
        page.wait_for_function("window.SD_READY !== undefined", timeout=180_000)
        if not page.evaluate("window.SD_READY"):
            errors.append("the dashboard did not start")
        state = page.evaluate("fetch('/api/state').then(r => r.json())")
        if not isinstance(state, dict) or "game" not in state:
            errors.append(f"/api/state: {state!r}")
        tabs = page.locator("[data-tab]:visible")
        for i in range(tabs.count()):
            name = tabs.nth(i).inner_text().strip()
            tabs.nth(i).click()
            page.wait_for_timeout(1500)
            print("tab ok:", name)
        browser.close()
    httpd.shutdown()
    for e in errors:
        print(e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
