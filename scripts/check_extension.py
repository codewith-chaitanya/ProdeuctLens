"""Exercise the extension collector and its real service worker with a guarded, public page."""

import http.client
import json
import os
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright

from backend import db
from backend.main import app
from backend.net import transport

URL = "https://www.decathlon.in/p/8543432/cycling-mountain-bike-hand-pump"


def main():
    root = Path("runtime").resolve()
    root.mkdir(exist_ok=True)
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(root / "browsers"))
    os.environ["DATABASE_PATH"] = str(root / "extension-test.db")
    page = transport.get(URL)
    if page.status != "ok":
        raise RuntimeError(f"Page unavailable {page.status} {page.detail}")
    ext = str(Path("extension").resolve())
    with tempfile.TemporaryDirectory(dir=root, ignore_cleanup_errors=True) as profile, sync_playwright() as p:
        browser = p.chromium.launch_persistent_context(
            profile, channel=os.getenv("TEST_BROWSER", "msedge"), headless=True,
            chromium_sandbox=True, ignore_default_args=["--disable-extensions"],
            args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}", "--disable-background-networking"])
        worker = browser.service_workers[0] if browser.service_workers else browser.wait_for_event("serviceworker")
        os.environ["PRODUCTLENS_EXTENSION_ID"] = worker.url.split("/")[2]
        config = uvicorn.Config(app, host="127.0.0.1", port=8000, proxy_headers=False, access_log=False)
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started or not thread.is_alive():
                    break
                time.sleep(.05)
            if not server.started:
                raise RuntimeError("Test requires free loopback port 8000")
            tab = browser.new_page()
            # Use the exact guarded response. Deny scripts and subresources, including analytics.
            tab.route("**/*", lambda r: r.fulfill(status=200, body=page.body, content_type="text/html; charset=utf-8",
                      headers={"Content-Security-Policy": "default-src 'none'"})
                      if r.request.url == URL and r.request.is_navigation_request() else r.abort())
            tab.goto(URL)
            collector = worker.evaluate("readProduct.toString()")
            payload = tab.evaluate("(" + collector + ")()")
            rid = worker.evaluate("v => submitCapture(v)", payload)
            stored = db.load(rid)
            assert stored["sources"][0]["final_url"] == URL
            f = stored["observations"][0]["fields"]
            assert f["sku"] == "8543432" and f["name"] in tab.locator("body").inner_text()
            assert f["currency"] == "INR" and f["price"]
            print("PASS capture", rid, f["name"], f["price"], page.sha256, flush=True)
            connection = http.client.HTTPConnection("127.0.0.1", 8000, timeout=15)
            connection.request("POST", "/analysis", json.dumps({"run_ids":[rid],"include_local":False}),
                               {"Content-Type":"application/json"})
            response = connection.getresponse()
            report = json.loads(response.read())
            assert response.status == 200 and report["recommendation"]["label"] == "Insufficient Evidence"
            assert report["offers"][0]["status"] == "user_supplied"
            connection.request("GET", "/analysis/" + report["id"])
            assert json.loads(connection.getresponse().read()) == report
            connection.close()
            print("PASS loopback analysis", report["id"], report["recommendation"]["label"])
        finally:
            server.should_exit = True
            thread.join(10)
            browser.close()


if __name__ == "__main__":
    main()
