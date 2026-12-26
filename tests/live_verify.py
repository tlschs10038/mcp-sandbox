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
    ctx = b.new_context(viewport={"width": 1440, "height": 900}, extra_http_headers={"x-self-test": "1"})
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
    check("v0.8.18" in srv_text, "server card shows v0.8.18", srv_text[:120])
    reg_line = page.locator("#server-registry-line").inner_text()
    check("MCP Registry latest" in reg_line and "v0.8.17" in reg_line and "v0.8.18" in reg_line, "registry line shows v0.8.17 (latest published) vs live v0.8.18", reg_line)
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
    summary = page.locator("#response-summary").inner_text()
    check("human_page" in summary.lower() and "utm_source=mcp" in summary and "utm_medium=ai_agent" in summary and "utm_campaign=korea_net_salary" in summary,
          "salary summary shows human_page UTM handoff", summary[:200])
    check(page.locator("#response-summary a").count() == 2, "salary summary has source_page + human_page anchors", str(page.locator("#response-summary a").count()))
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
    check("Live: initialize returned" in probe and "0.8.18" in probe, "probe returns Live initialize 0.8.18", probe)

    # Global Format Tools: run country_facts
    page.locator('#server-tabs .seg-btn[data-server="global-format-tools"]').click()
    page.wait_for_timeout(350)
    check(page.locator("#tool-list .tool-item").count() == 7, "Global Format Tools list = 7", str(page.locator("#tool-list .tool-item").count()))
    v = page.locator("#server-version").inner_text()
    check("0.1.23" in v, "Global server version 0.1.23", v)
    g_reg = page.locator("#server-registry-line").inner_text()
    check("v0.1.21" in g_reg and "v0.1.23" in g_reg, "Global registry line shows v0.1.21 vs live v0.1.23", g_reg)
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

    # Global Format Tools 0.1.21+: postal +82 -> KR valid_format true; shared +1 -> unsupported_country (null, not judged)
    page.locator('#tool-list [data-tool="postal_format_validate"]').click()
    page.wait_for_timeout(250)
    page.locator("#preset-chips .preset-chip").nth(2).click()
    page.wait_for_timeout(120)
    page.locator("#run-call").click()
    page.wait_for_function("() => { const t = document.getElementById('response-meta').textContent; return t.includes('HTTP 200') || t.includes('blocked') || t.includes('timed out'); }", timeout=30000)
    page.wait_for_timeout(250)
    meta4 = page.locator("#response-meta").inner_text()
    body4 = page.locator("#response-body").inner_text()
    sum4 = page.locator("#response-summary").inner_text()
    check("HTTP 200" in meta4 and "isError: false" in meta4, "postal +82 call HTTP 200 isError: false", meta4[:120])
    check('"valid_format": true' in body4 and '"country_code": "KR"' in body4, "postal +82 resolves to KR valid_format true", body4[:160])
    check("human_page" in sum4.lower() and "utm_campaign=postal_format_validate" in sum4, "postal summary shows human_page UTM", sum4[:200])
    page.locator("#preset-chips .preset-chip").nth(3).click()
    page.wait_for_timeout(120)
    page.locator("#run-call").click()
    page.wait_for_function("() => { const t = document.getElementById('response-meta').textContent; return t.includes('HTTP 200') || t.includes('blocked') || t.includes('timed out'); }", timeout=30000)
    page.wait_for_timeout(250)
    meta5 = page.locator("#response-meta").inner_text()
    sum5 = page.locator("#response-summary").inner_text()
    check("HTTP 200" in meta5 and "isError: false" in meta5, "postal +1 call HTTP 200 isError: false", meta5[:120])
    check("unsupported_country" in sum5 and "null" in sum5 and "not judged" in sum5, "postal +1 is unsupported_country with valid_format null (not judged)", sum5[:200])
    page.screenshot(path=str(SHOTS / "live-verify-postal-plus1.png"), full_page=False)

    # business_days with country:KR -> error redirect + human_page (raw JSON mode)
    page.locator('#tool-list [data-tool="business_days"]').click()
    page.wait_for_timeout(250)
    page.locator("#mode-raw").click()
    page.wait_for_timeout(120)
    page.locator("#raw-input").fill('{"start_date":"2026-12-21","end_date":"2026-12-31","country":"KR"}')
    page.locator("#run-call").click()
    page.wait_for_function("() => { const t = document.getElementById('response-meta').textContent; return t.includes('HTTP 200') || t.includes('blocked') || t.includes('timed out'); }", timeout=30000)
    page.wait_for_timeout(250)
    meta6 = page.locator("#response-meta").inner_text()
    sum6 = page.locator("#response-summary").inner_text()
    check("isError: true" in meta6, "business_days country KR returns isError true", meta6[:120])
    check("unknown_argument" in sum6 and "korea_holidays" in sum6 and "korea_date_calc" in sum6, "business_days country KR shows redirect guidance", sum6[:240])
    check("human_page" in sum6.lower() and "utm_campaign=business_days" in sum6, "business_days error shows human_page UTM", sum6[:240])
    page.screenshot(path=str(SHOTS / "live-verify-business-days-kr.png"), full_page=False)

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
