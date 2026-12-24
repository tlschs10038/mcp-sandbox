#!/usr/bin/env python3
"""Live Playwright verification against the deployed GitHub Pages site.

Confirms: Live mode badge, a real tools/call success (isError: false, receipt shown),
a second run on a new v0.8.0+ tool (korea_date_calc), initialize probe, and zero console errors.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "tests" / "shots"
SHOTS.mkdir(parents=True, exist_ok=True)
CHROME = os.environ.get("CHROME_PATH", "/workspace/.cache/ms-playwright/chromium_headless_shell-1148/chrome-linux/headless_shell")
if not os.environ.get("LD_LIBRARY_PATH"):
    os.environ["LD_LIBRARY_PATH"] = "/workspace/tmp-apt/root/usr/lib/x86_64-linux-gnu"
from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "https://tlschs10038.github.io/mcp-sandbox/"
OUT = {"url": URL, "checks": {}, "console": [], "pageerrors": [], "failed": [], "bad_responses": []}
fails = []

def check(cond, msg, detail=""):
    OUT["checks"][msg] = bool(cond)
    if not cond:
        fails.append(msg + (f" — {detail}" if detail else ""))
        print("  FAIL", msg, detail)
    else:
        print("  ok  ", msg)

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.on("console", lambda m: OUT["console"].append({"type": m.type, "text": m.text}))
    page.on("pageerror", lambda e: OUT["pageerrors"].append(str(e)))
    page.on("requestfailed", lambda r: OUT["failed"].append(f"{r.url} :: {r.failure}"))
    page.on("response", lambda r: OUT["bad_responses"].append(f"{r.status} {r.url}") if r.status >= 400 else None)

    page.goto(URL, wait_until="load", timeout=60000)
    page.wait_for_selector("#tool-list .tool-item", timeout=20000)
    page.wait_for_timeout(500)

    check(page.locator("#stat-tools").inner_text().strip() == "33", "stat tools = 33", page.locator("#stat-tools").inner_text())
    check(page.locator("#tool-list .tool-item").count() == 26, "Korea Tools list = 26", str(page.locator("#tool-list .tool-item").count()))
    check(page.locator("#catalog .catalog-list li").count() == 33, "catalog list = 33", str(page.locator("#catalog .catalog-list li").count()))
    srv_text = page.locator("#server-card").inner_text() if page.locator("#server-card").count() else ""
    check("v0.8.16" in srv_text, "server card shows v0.8.16", srv_text[:120])
    cors_line = page.locator("#server-cors-line").inner_text()
    check("allowed" in cors_line.lower() or "live" in cors_line.lower(), "CORS line says browser calls allowed", cors_line)

    # Run korea_net_salary preset (first tool) through the real live endpoint
    page.locator('#tool-list [data-tool="korea_net_salary"]').click()
    page.wait_for_timeout(300)
    page.locator("#preset-chips .preset-chip").first.click()
    page.wait_for_timeout(150)
    page.locator("#run-call").click()
    page.wait_for_function("() => { const t = document.getElementById('response-meta').textContent; return t.includes('HTTP 200') || t.includes('blocked') || t.includes('timed out'); }", timeout=30000)
    page.wait_for_timeout(300)
    meta = page.locator("#response-meta").inner_text()
    body = page.locator("#response-body").inner_text()
    pill = page.locator("#mode-pill-text").inner_text().strip()
    pill_mode = page.locator("#mode-pill").get_attribute("data-mode")
    print("  meta:", meta.replace("\n", " | ")[:200])
    print("  pill:", pill, pill_mode)
    check("HTTP 200" in meta, "salary call HTTP 200", meta[:120])
    check("isError: false" in meta, "salary call isError: false", meta[:120])
    check("receipt kt-" in meta, "salary call receipt chip", meta[:200])
    check("net_monthly_krw" in body, "salary response has net_monthly_krw")
    check(pill == "Live · browser calls allowed" and pill_mode == "live", "badge shows 'Live · browser calls allowed'", f"{pill} / {pill_mode}")
    cors_after = page.locator("#server-cors-line").inner_text()
    check("live" in cors_after.lower(), "CORS line switched to live", cors_after)
    page.locator("#response-panel").scroll_into_view_if_needed()
    page.wait_for_timeout(250)
    page.screenshot(path=str(SHOTS / "live-verify-salary.png"), full_page=False)

    # New v0.8.0 tool: korea_date_calc (dday preset)
    page.locator('#tool-list [data-tool="korea_date_calc"]').click()
    page.wait_for_timeout(300)
    page.locator("#preset-chips .preset-chip").nth(1).click()
    page.wait_for_timeout(150)
    page.locator("#run-call").click()
    page.wait_for_function("() => { const m = document.getElementById('response-meta'); const t = m ? m.textContent : ''; return (t.includes('HTTP 200') && !t.includes('sending')) || t.includes('blocked') || t.includes('timed out'); }", timeout=30000)
    page.wait_for_timeout(300)
    meta2 = page.locator("#response-meta").inner_text()
    body2 = page.locator("#response-body").inner_text()
    print("  meta2:", meta2.replace("\n", " | ")[:200])
    check("HTTP 200" in meta2 and "isError: false" in meta2, "date_calc call HTTP 200 isError: false", meta2[:120])
    check("receipt kt-" in meta2, "date_calc call receipt chip", meta2[:200])
    check('"label": "D-10"' in body2 or '"label":"D-10"' in body2 or "D-10" in body2, "date_calc response contains D-10 label")
    page.screenshot(path=str(SHOTS / "live-verify-date-calc.png"), full_page=False)

    # Probe initialize on Korea Tools
    page.locator("#probe-live").scroll_into_view_if_needed()
    page.locator("#probe-live").click()
    page.wait_for_function("() => { const t = document.getElementById('probe-result').textContent; return t.includes('Live: initialize') || t.includes('Blocked'); }", timeout=20000)
    probe = page.locator("#probe-result").inner_text()
    print("  probe:", probe)
    check("Live: initialize returned" in probe and "0.8.16" in probe, "probe returns Live initialize 0.8.16", probe)

    # Global Format Tools: run country_facts
    page.locator('#server-tabs .seg-btn[data-server="global-format-tools"]').click()
    page.wait_for_timeout(350)
    check(page.locator("#tool-list .tool-item").count() == 7, "Global Format Tools list = 7", str(page.locator("#tool-list .tool-item").count()))
    v = page.locator("#server-version").inner_text()
    check("0.1.18" in v, "Global server version 0.1.18", v)
    page.locator('#tool-list [data-tool="country_facts"]').click()
    page.wait_for_timeout(250)
    page.locator("#preset-chips .preset-chip").first.click()
    page.wait_for_timeout(120)
    page.locator("#run-call").click()
    page.wait_for_function("() => { const t = document.getElementById('response-meta').textContent; return t.includes('HTTP 200') || t.includes('blocked') || t.includes('timed out'); }", timeout=30000)
    page.wait_for_timeout(250)
    meta3 = page.locator("#response-meta").inner_text()
    body3 = page.locator("#response-body").inner_text()
    check("HTTP 200" in meta3 and "isError: false" in meta3, "GF country_facts HTTP 200 isError: false", meta3[:120])
    check("South Korea" in body3 or "KR" in body3, "GF country_facts response contains KR data")
    page.screenshot(path=str(SHOTS / "live-verify-global.png"), full_page=False)

    # Console errors / page errors / failed requests
    errors = [c for c in OUT["console"] if c["type"] == "error"]
    warnings = [c for c in OUT["console"] if c["type"] == "warning"]
    OUT["console_error_count"] = len(errors)
    OUT["console_warning_count"] = len(warnings)
    check(len(errors) == 0, "console errors = 0", json.dumps(errors[:3], ensure_ascii=False))
    check(len(OUT["pageerrors"]) == 0, "page errors = 0", json.dumps(OUT["pageerrors"][:3], ensure_ascii=False))
    check(len(OUT["failed"]) == 0, "failed requests = 0", json.dumps(OUT["failed"][:3], ensure_ascii=False))
    check(len(OUT["bad_responses"]) == 0, "HTTP >=400 responses = 0", json.dumps(OUT["bad_responses"][:3], ensure_ascii=False))
    ctx.close(); b.close()

OUT["failures"] = fails
Path(SHOTS / "live-verify-result.json").write_text(json.dumps(OUT, ensure_ascii=False, indent=1), encoding="utf-8")
print("\nconsole errors:", OUT["console_error_count"], "· warnings:", OUT["console_warning_count"], "· pageerrors:", len(OUT["pageerrors"]), "· failed:", len(OUT["failed"]))
print("RESULT:", "PASS" if not fails else f"FAIL ({len(fails)})")
sys.exit(0 if not fails else 1)
