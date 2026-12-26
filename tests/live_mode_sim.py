#!/usr/bin/env python3
"""Simulate a CORS-enabled deployment to exercise the Live mode code path.

Serves a temporary copy of the site on 127.0.0.1:8099 with the snapshot's endpoints
rewritten to a same-origin proxy that forwards JSON-RPC to the real Workers.
Then drives Chromium: Run tools/call → live result chips, receipt/source_page summary,
mode pill switching to Live, probe initialize, Global Format Tools validation result.

The production site is not modified. Screenshots go to tests/shots/sim-live-*.png.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "tests" / "shots"
SHOTS.mkdir(parents=True, exist_ok=True)
CHROME = os.environ.get(
    "CHROME_PATH",
    "/workspace/.cache/ms-playwright/chromium_headless_shell-1148/chrome-linux/headless_shell",
)
if not os.environ.get("LD_LIBRARY_PATH"):
    os.environ["LD_LIBRARY_PATH"] = "/workspace/tmp-apt/root/usr/lib/x86_64-linux-gnu"

from playwright.sync_api import sync_playwright

PORT = 8099
REAL = {
    "korea": "https://korea-tools.tlschs10038.workers.dev/mcp",
    "global": "https://global-format-tools.tlschs10038.workers.dev/mcp",
}

tmp = Path(tempfile.mkdtemp(prefix="mcp-sandbox-sim-"))
for item in ROOT.iterdir():
    if item.name in (".git", "tests", "__pycache__"):
        continue
    dst = tmp / item.name
    if item.is_dir():
        shutil.copytree(item, dst)
    else:
        shutil.copy2(item, dst)
snap_path = tmp / "tools-snapshot.json"
snap = json.loads(snap_path.read_text(encoding="utf-8"))
for s in snap["servers"]:
    s["endpoint"] = f"http://127.0.0.1:{PORT}/proxy/{'korea' if s['id'] == 'korea-tools' else 'global'}"
    s["cors"]["options_status"] = 204
    s["cors"]["options_allow_origin"] = "*"
    s["cors"]["post_with_origin_status"] = 200
    s["cors"]["post_allow_origin"] = "*"
    s["cors"]["browser_callable"] = True
snap_path.write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # quiet
        pass

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "content-type, accept, mcp-protocol-version")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_POST(self):
        if not self.path.startswith("/proxy/"):
            self.send_response(404)
            self.end_headers()
            return
        key = self.path.split("/")[-1]
        body = self.rfile.read(int(self.headers.get("content-length", "0")))
        req = urllib.request.Request(REAL[key], data=body, method="POST", headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "mcp-sandbox-sim/1.0",
            "x-self-test": "1",
        })
        with urllib.request.urlopen(req, timeout=30) as res:
            data = res.read()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self._cors()
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        rel = self.path.split("?")[0].lstrip("/") or "index.html"
        if rel.endswith("/"):
            rel += "index.html"
        p = (tmp / rel).resolve()
        if not str(p).startswith(str(tmp.resolve())) or not p.is_file():
            self.send_response(404)
            self.end_headers()
            return
        data = p.read_bytes()
        ctype = {
            ".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "application/javascript",
            ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2",
            ".txt": "text/plain; charset=utf-8", ".xml": "application/xml",
        }.get(p.suffix, "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self._cors()
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("  FAIL", msg)


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.context.set_extra_http_headers({"x-self-test": "1"})
        errs = []
        page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
        page.goto(f"http://127.0.0.1:{PORT}/", wait_until="load", timeout=60000)
        page.wait_for_selector("#tool-list .tool-item", timeout=20000)
        page.wait_for_timeout(300)
        print("cors note (sim):", page.locator("#cors-note").inner_text()[:120])

        # --- Korea Tools live run ---
        page.locator('#tool-list [data-tool="korea_net_salary"]').click()
        page.wait_for_timeout(250)
        page.locator("#preset-chips .preset-chip").first.click()
        page.wait_for_timeout(100)
        page.locator("#run-call").click()
        page.wait_for_function("() => document.getElementById('response-meta').textContent.includes('isError')", timeout=20000)
        page.wait_for_timeout(200)
        meta = page.locator("#response-meta").inner_text()
        summary = page.locator("#response-summary").inner_text()
        body = page.locator("#response-body").inner_text()
        pill = page.locator("#mode-pill").get_attribute("data-mode")
        print("  live meta:", " | ".join(meta.splitlines()))
        print("  summary:", " | ".join(summary.splitlines())[:200])
        check("HTTP 200" in meta and "live" in meta and "isError: false" in meta, f"live meta chips incomplete: {meta!r}")
        check(pill == "live", f"mode pill should switch to live, got {pill}")
        check("receipt" in summary.lower() and "kt-" in summary and "source_page" in summary.lower(), f"summary missing receipt/source_page: {summary!r}")
        check("human_page" in summary.lower() and "utm_source=mcp" in summary and "utm_medium=ai_agent" in summary and "utm_campaign=korea_net_salary" in summary,
              f"summary missing human_page UTM handoff: {summary!r}")
        check("https://tlschs10038.github.io/calc/salary-net/" in summary, "source_page link missing in summary")
        check('"net_monthly_krw"' in body and '337' in body, "actual live result not rendered")
        check(page.locator("#response-summary a").count() == 2, f"expected source_page + human_page anchors, got {page.locator('#response-summary a').count()}")
        check(page.locator("#response-summary a").first.get_attribute("href") == "https://tlschs10038.github.io/calc/salary-net/", "source_page anchor href wrong")
        page.locator("#response-panel").scroll_into_view_if_needed()
        page.wait_for_timeout(250)
        page.screenshot(path=str(SHOTS / "sim-live-korea.png"))

        # Raw tab shows original JSON-RPC text; Request tab shows sent body
        page.locator("#resp-tab-raw").click()
        page.wait_for_timeout(100)
        check('"structuredContent"' in page.locator("#response-body").inner_text(), "Raw tab missing raw JSON-RPC response")
        page.locator("#resp-tab-request").click()
        page.wait_for_timeout(100)
        check('"method": "tools/call"' in page.locator("#response-body").inner_text(), "Request tab missing sent request")
        page.locator("#resp-tab-pretty").click()

        # Probe initialize now that CORS works
        page.locator("#probe-live").scroll_into_view_if_needed()
        page.locator("#probe-live").click()
        page.wait_for_function("() => document.getElementById('probe-result').textContent.includes('Live:')", timeout=15000)
        probe = page.locator("#probe-result").inner_text()
        print("  probe:", probe)
        check("Live: initialize returned korea-tools v0.8.18" in probe, f"probe live text wrong: {probe!r}")

        # --- Global Format Tools live run ---
        page.locator('#server-tabs .seg-btn[data-server="global-format-tools"]').click()
        page.wait_for_timeout(250)
        page.locator('#tool-list [data-tool="iban_format_validate"]').click()
        page.wait_for_timeout(200)
        page.locator("#preset-chips .preset-chip").first.click()
        page.wait_for_timeout(100)
        page.locator("#run-call").click()
        page.wait_for_function("() => document.getElementById('response-meta').textContent.includes('isError')", timeout=20000)
        page.wait_for_timeout(200)
        gmeta = page.locator("#response-meta").inner_text()
        gsum = page.locator("#response-summary").inner_text()
        gbody = page.locator("#response-body").inner_text()
        print("  global meta:", " | ".join(gmeta.splitlines()))
        print("  global summary:", " | ".join(gsum.splitlines())[:160])
        check("HTTP 200" in gmeta and "isError: false" in gmeta, f"global live meta incomplete: {gmeta!r}")
        check("valid_format" in gsum and "valid_format\": true" in gbody.replace("\n", " ").replace("  ", " ") or '"valid_format": true' in gbody, "global live result missing valid_format true")
        check('"masked"' in gbody, "global live result missing masked field")
        page.locator("#response-panel").scroll_into_view_if_needed()
        page.wait_for_timeout(250)
        page.screenshot(path=str(SHOTS / "sim-live-global.png"))

        # invalid preset -> valid_format false chip
        page.locator("#preset-chips .preset-chip").nth(1).click()
        page.wait_for_timeout(100)
        page.locator("#run-call").click()
        page.wait_for_function("() => document.getElementById('response-meta').textContent.includes('isError')", timeout=20000)
        page.wait_for_timeout(200)
        gsum2 = page.locator("#response-summary").inner_text()
        check("invalid_format" in gsum2 or "false" in gsum2, f"invalid IBAN result not shown: {gsum2!r}")

        # --- Global Format Tools 0.1.21~0.1.23: +82 -> KR, +1 shared -> unsupported_country (null) ---
        page.locator('#tool-list [data-tool="postal_format_validate"]').click()
        page.wait_for_timeout(200)
        page.locator("#preset-chips .preset-chip").nth(2).click()
        page.wait_for_timeout(100)
        page.locator("#run-call").click()
        page.wait_for_function("() => document.getElementById('response-meta').textContent.includes('isError')", timeout=20000)
        page.wait_for_timeout(200)
        p82sum = page.locator("#response-summary").inner_text()
        p82body = page.locator("#response-body").inner_text()
        check('"valid_format": true' in p82body and '"country_code": "KR"' in p82body, f"postal +82 not KR valid_format true: {p82body[:160]!r}")
        check("human_page" in p82sum.lower() and "utm_campaign=postal_format_validate" in p82sum, f"postal +82 summary missing human_page: {p82sum!r}")
        page.locator("#preset-chips .preset-chip").nth(3).click()
        page.wait_for_timeout(100)
        page.locator("#run-call").click()
        page.wait_for_function("() => document.getElementById('response-meta').textContent.includes('isError')", timeout=20000)
        page.wait_for_timeout(200)
        p1sum = page.locator("#response-summary").inner_text()
        check("unsupported_country" in p1sum and "null" in p1sum and "not judged" in p1sum, f"postal +1 not unsupported_country/null: {p1sum!r}")

        # --- business_days with country:KR -> isError true, redirect guidance, human_page ---
        page.locator('#tool-list [data-tool="business_days"]').click()
        page.wait_for_timeout(200)
        page.locator("#mode-raw").click()
        page.wait_for_timeout(100)
        page.locator("#raw-input").fill('{"start_date":"2026-12-21","end_date":"2026-12-31","country":"KR"}')
        page.locator("#run-call").click()
        page.wait_for_function("() => document.getElementById('response-meta').textContent.includes('isError')", timeout=20000)
        page.wait_for_timeout(200)
        bdmeta = page.locator("#response-meta").inner_text()
        bdsum = page.locator("#response-summary").inner_text()
        check("isError: true" in bdmeta, f"business_days country KR meta not isError true: {bdmeta!r}")
        check("unknown_argument" in bdsum and "korea_holidays" in bdsum and "korea_date_calc" in bdsum, f"business_days country KR redirect guidance missing: {bdsum!r}")
        check("human_page" in bdsum.lower() and "utm_campaign=business_days" in bdsum, f"business_days error human_page missing: {bdsum!r}")
        page.locator("#mode-form").click()
        page.wait_for_timeout(100)

        print("  console errors during live simulation:", len(errs), errs[:2])
        check(not errs, f"console errors in live simulation: {errs[:3]}")
        browser.close()
finally:
    server.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)

print("\nLIVE-MODE SIM:", "PASS" if not failures else f"{len(failures)} FAILURES")
raise SystemExit(1 if failures else 0)
