#!/usr/bin/env python3
"""Playwright QA for MCP Sandbox (desktop 1440x900 + mobile 390x844).

Usage: python3 tests/browser_qa.py [URL]
Default URL: http://localhost:8080/
"""
from __future__ import annotations

import json
import os
import sys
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

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

URL = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8080/").rstrip("/") + "/"
SIZES = [
    {"name": "pc", "w": 1440, "h": 900, "mobile": False},
    {"name": "mobile", "w": 390, "h": 844, "mobile": True},
]
failures: list[str] = []


def fail(msg: str) -> None:
    failures.append(msg)
    print("  FAIL", msg)


def check(cond: bool, msg: str) -> None:
    if not cond:
        fail(msg)


OVERFLOW_JS = """() => {
  const de = document.documentElement;
  return Math.max(de.scrollWidth, document.body.scrollWidth) - window.innerWidth;
}"""

TOUCH_JS = """() => {
  const sel = 'a[href], button, input:not([type="hidden"]), select, textarea, summary, [tabindex]:not([tabindex="-1"])';
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    if (el.disabled) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    if (r.width < 31.5 || r.height < 31.5) {
      const id = el.id ? '#' + el.id : '';
      const cls = el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\\s+/).join('.') : '';
      const txt = (el.textContent || el.getAttribute('aria-label') || el.getAttribute('placeholder') || '').trim().slice(0, 28);
      out.push(`${el.tagName.toLowerCase()}${id}${cls} "${txt}" ${Math.round(r.width)}x${Math.round(r.height)}`);
    }
  }
  return out;
}"""


def run_viewport(b, cfg: dict) -> dict:
    name, w, h = cfg["name"], cfg["w"], cfg["h"]
    print(f"\n=== {name} ({w}x{h}) {URL}")
    ctx = b.new_context(
        viewport={"width": w, "height": h},
        device_scale_factor=1,
        is_mobile=cfg["mobile"],
        has_touch=cfg["mobile"],
        extra_http_headers={"x-self-test": "1"},
    )
    try:
        ctx.grant_permissions(["clipboard-read", "clipboard-write"])
    except Exception:
        pass
    page = ctx.new_page()
    console_all: list[dict] = []
    pageerrors: list[str] = []
    failed_reqs: list[str] = []
    bad_responses: list[str] = []
    page.on("console", lambda m: console_all.append({"type": m.type, "text": m.text}))
    page.on("pageerror", lambda e: pageerrors.append(str(e)))
    page.on("requestfailed", lambda r: failed_reqs.append(f"{r.url} :: {r.failure}"))
    page.on("response", lambda r: bad_responses.append(f"{r.status} {r.url}") if r.status >= 400 else None)

    stats = {"overflow": [], "touch": [], "shots": []}
    phase = {"name": "load"}

    def errors_now() -> list[dict]:
        return [m for m in console_all if m["type"] == "error"]

    def expected_cors(errs: list[dict]) -> bool:
        allowed = ("CORS", "Access-Control-Allow-Origin", "Failed to fetch", "net::ERR_FAILED")
        return all(any(a in e["text"] for a in allowed) for e in errs)

    def overflow(label: str) -> None:
        diff = page.evaluate(OVERFLOW_JS)
        stats["overflow"].append((label, diff))
        if diff > 1:
            fail(f"{name} overflow at {label}: scrollWidth exceeds viewport by {diff}px")

    def touch(label: str) -> None:
        bad = page.evaluate(TOUCH_JS)
        stats["touch"].append((label, bad))
        if bad:
            fail(f"{name} touch targets <32px at {label}: {bad[:6]}")

    def shot(label: str, full: bool = False) -> None:
        p = SHOTS / f"{name}-{label}.png"
        page.screenshot(path=str(p), full_page=full)
        stats["shots"].append(str(p.relative_to(ROOT)))

    # ---------- load ----------
    page.goto(URL, wait_until="load", timeout=60000)
    page.wait_for_selector("#tool-list .tool-item", timeout=20000)
    page.wait_for_timeout(400)
    check("MCP Sandbox" in page.title(), f"{name}: title missing MCP Sandbox ({page.title()!r})")
    check(page.locator("#tool-list .tool-item").count() == 26, f"{name}: expected 26 Korea Tools on load, got {page.locator('#tool-list .tool-item').count()}")
    check(page.locator("#stat-tools").inner_text().strip() == "33", f"{name}: stat-tools != 33")
    check("KST" in page.locator("#stat-snapshot").inner_text(), f"{name}: snapshot label missing KST")
    snap = json.loads((ROOT / "tools-snapshot.json").read_text(encoding="utf-8"))
    cors_ok = all(s.get("cors", {}).get("browser_callable") for s in snap["servers"])
    pill_mode0 = page.locator("#mode-pill").get_attribute("data-mode")
    pill_text0 = page.locator("#mode-pill-text").inner_text().strip()
    if cors_ok:
        check(pill_mode0 == "ready" and pill_text0 == "Live-ready · press Run",
              f"{name}: mode pill should start live-ready when snapshot CORS allows browser calls (got {pill_mode0!r} / {pill_text0!r})")
    else:
        check(pill_mode0 == "snapshot", f"{name}: mode pill should start as snapshot (got {pill_mode0!r})")
    check(page.locator("#catalog .catalog-list li").count() == 33, f"{name}: catalog should list 33 tools")
    check(page.locator("#workspace-content").is_visible(), f"{name}: workspace not visible after load")
    check(any(k in page.locator("#server-cors-line").inner_text().lower() for k in ("allowed", "live")), f"{name}: cors line should report browser calls allowed ({page.locator('#server-cors-line').inner_text()!r})")
    reg_line = page.locator("#server-registry-line").inner_text().strip()
    korea_reg = next((s.get("registry") or {} for s in snap["servers"] if s["id"] == "korea-tools"), {})
    check("MCP Registry latest" in reg_line and korea_reg.get("latest_version", "") in reg_line,
          f"{name}: registry line should show latest published version ({reg_line!r})")
    check("live endpoint" in reg_line and snap["servers"][0]["version"] in reg_line or "matches live" in reg_line,
          f"{name}: registry line should distinguish live version ({reg_line!r})")
    check(page.locator("#tool-title").inner_text().strip() == "공모전·지원금 마감", f"{name}: initial tool title unexpected: {page.locator('#tool-title').inner_text()!r}")
    overflow("initial")
    touch("initial")
    shot("01-initial")
    load_errors = errors_now()
    if load_errors:
        fail(f"{name}: console errors on load: {[e['text'][:160] for e in load_errors]}")
    err_mark = len(console_all)

    # ---------- salary tool: form, preset, raw, request ----------
    page.locator('#tool-list [data-tool="korea_net_salary"]').click()
    page.wait_for_timeout(350)
    check(page.locator("#tool-title").inner_text().strip() == "실수령액 계산기", f"{name}: salary tool title mismatch")
    check(page.locator("#f-monthly_gross_krw").count() == 1, f"{name}: salary form field missing")
    check("net_monthly_krw" in page.locator("#output-schema-view").text_content(), f"{name}: output schema view missing net_monthly_krw")
    check("output fields" in page.locator("#tool-badges").inner_text(), f"{name}: output fields badge missing")
    page.locator("#preset-chips .preset-chip").first.click()
    page.wait_for_timeout(150)
    check(page.locator("#f-monthly_gross_krw").input_value() == "4000000", f"{name}: preset did not fill monthly_gross_krw")
    check(page.locator("#f-dependents").input_value() == "1", f"{name}: schema default dependents should be 1")
    overflow("salary_form")
    touch("salary_form")
    shot("02-salary-form")

    page.locator("#mode-raw").click()
    page.wait_for_timeout(120)
    raw_val = page.locator("#raw-input").input_value()
    check('"monthly_gross_krw": 4000000' in raw_val, f"{name}: raw JSON did not serialize the form values")
    check(page.locator("#raw-wrap").is_visible() and not page.locator("#call-form").is_visible(), f"{name}: raw editor not shown")
    page.locator("#mode-form").click()
    page.wait_for_timeout(120)
    check(page.locator("#f-monthly_gross_krw").input_value() == "4000000", f"{name}: switching back to Form lost the value")

    page.locator("#resp-tab-request").click()
    page.wait_for_timeout(120)
    req_txt = page.locator("#response-body").inner_text()
    check('"method": "tools/call"' in req_txt and "korea_net_salary" in req_txt, f"{name}: Request tab missing drafted JSON-RPC body")
    page.locator("#resp-tab-pretty").click()

    # validation: empty required field shows inline error, no request sent
    page.locator("#f-monthly_gross_krw").fill("")
    page.locator("#run-call").click()
    page.wait_for_timeout(200)
    check(page.locator("#form-error").is_visible() and "monthly_gross_krw is required" in page.locator("#form-error").inner_text(), f"{name}: required-field validation missing")
    page.locator("#preset-chips .preset-chip").first.click()
    page.wait_for_timeout(150)

    # ---------- copy cURL ----------
    page.locator("#copy-curl").click()
    page.wait_for_timeout(250)
    toast_txt = page.locator("#toast").inner_text()
    check("Copied" in toast_txt, f"{name}: copy cURL toast missing ({toast_txt!r})")
    try:
        clip = page.evaluate("navigator.clipboard.readText()")
        check("curl -sS -X POST" in clip and "korea_net_salary" in clip, f"{name}: clipboard missing cURL")
    except Exception as e:
        print("  note: clipboard read unavailable:", str(e)[:80])

    # ---------- live run -> real tools/call success (CORS open) ----------
    page.locator("#run-call").click()
    page.wait_for_function("() => { const t = document.getElementById('response-meta').textContent; return t.includes('HTTP 200') || t.includes('blocked') || t.includes('timed out'); }", timeout=30000)
    page.wait_for_timeout(200)
    body_txt = page.locator("#response-body").inner_text()
    meta_txt = page.locator("#response-meta").inner_text()
    check("HTTP 200" in meta_txt, f"{name}: expected live HTTP 200, got meta {meta_txt!r}")
    check("isError: false" in meta_txt, f"{name}: expected isError: false, got meta {meta_txt!r}")
    check("receipt kt-" in meta_txt, f"{name}: receipt chip missing ({meta_txt!r})")
    check("net_monthly_krw" in body_txt, f"{name}: live salary response missing net_monthly_krw")
    summary_txt = page.locator("#response-summary").inner_text()
    check("outputschema" in summary_txt.lower() and "matches" in summary_txt.lower(), f"{name}: outputSchema match row missing ({summary_txt[:120]!r})")
    check("human_page" in summary_txt.lower() and "utm_source=mcp" in summary_txt and "utm_medium=ai_agent" in summary_txt and "utm_campaign=korea_net_salary" in summary_txt,
          f"{name}: human_page UTM handoff row missing ({summary_txt[:200]!r})")
    check(page.locator("#response-summary a").count() == 2, f"{name}: expected source_page + human_page anchors in summary ({page.locator('#response-summary a').count()})")
    check(page.locator("#mode-pill").get_attribute("data-mode") == "live", f"{name}: mode pill should flip to live")
    check("Live · browser calls allowed" in page.locator("#mode-pill-text").inner_text(), f"{name}: mode pill text mismatch")
    check("live" in page.locator("#server-cors-line").inner_text().lower(), f"{name}: cors line did not switch to live")
    page.locator("#response-panel").scroll_into_view_if_needed()
    page.wait_for_timeout(250)
    overflow("response_live")
    touch("response_live")
    shot("03-response-live")
    run_errors = errors_now()
    if run_errors:
        fail(f"{name}: console errors during live run: {[e['text'][:160] for e in run_errors]}")
    print("  live Run click: real tools/call answered HTTP 200 with receipt (0 console errors)")

    # ---------- probe live ----------
    page.locator("#probe-live").scroll_into_view_if_needed()
    page.locator("#probe-live").click()
    page.wait_for_function("() => { const t = document.getElementById('probe-result').textContent; return t.includes('Blocked') || t.includes('Live'); }", timeout=15000)
    probe_txt = page.locator("#probe-result").inner_text()
    check("Live: initialize returned" in probe_txt, f"{name}: probe should report Live initialize, got {probe_txt!r}")
    check(page.locator("#mode-pill").get_attribute("data-mode") == "live", f"{name}: pill should stay live after probe")

    # ---------- global tools server ----------
    page.locator('#server-tabs .seg-btn[data-server="global-format-tools"]').click()
    page.wait_for_timeout(350)
    check(page.locator("#tool-list .tool-item").count() == 7, f"{name}: Global server should list 7 tools")
    check(page.locator("#tool-title").inner_text().strip() == "IBAN 형식 검증", f"{name}: first Global tool should be IBAN validator")
    page.locator('#tool-list [data-tool="country_facts"]').click()
    page.wait_for_timeout(250)
    check(page.locator("#tool-title").inner_text().strip() == "국가 기본정보", f"{name}: country_facts not selected")
    page.locator("#preset-chips .preset-chip").first.click()
    page.wait_for_timeout(120)
    check(page.locator("#f-country_code").input_value() == "KR", f"{name}: country preset did not set KR")
    page.locator("#run-call").click()
    page.wait_for_function("() => { const t = document.getElementById('response-meta').textContent; return t.includes('HTTP 200') || t.includes('blocked') || t.includes('timed out'); }", timeout=30000)
    page.wait_for_timeout(150)
    gmeta = page.locator("#response-meta").inner_text()
    gbody = page.locator("#response-body").inner_text()
    check("HTTP 200" in gmeta and "isError: false" in gmeta, f"{name}: global live call failed ({gmeta!r})")
    check("South Korea" in gbody or '"KR"' in gbody or "KOR" in gbody, f"{name}: global live response missing KR country facts")
    gsum = page.locator("#response-summary").inner_text()
    check("outputschema" in gsum.lower() and "matches" in gsum.lower(), f"{name}: global outputSchema match row missing ({gsum[:120]!r})")
    overflow("global_live")
    touch("global_live")
    shot("04-global-live")

    # ---------- Global: not_applicable shows valid_format null (not judged) ----------
    page.locator('#tool-list [data-tool="postal_format_validate"]').click()
    page.wait_for_timeout(250)
    page.locator("#f-country_code").fill("AE")
    page.locator("#f-postal_code").fill("00000")
    page.wait_for_timeout(150)
    page.locator("#run-call").click()
    page.wait_for_function("() => { const t = document.getElementById('response-meta').textContent; return t.includes('HTTP 200') || t.includes('blocked') || t.includes('timed out'); }", timeout=30000)
    page.wait_for_timeout(150)
    nasum = page.locator("#response-summary").inner_text()
    check("not_applicable" in nasum, f"{name}: not_applicable status missing in summary ({nasum[:120]!r})")
    check("null" in nasum and "not judged" in nasum, f"{name}: valid_format null note missing in summary ({nasum[:160]!r})")
    check("outputschema" in nasum.lower() and "matches" in nasum.lower(), f"{name}: outputSchema row missing for null result ({nasum[:160]!r})")
    overflow("global_na")
    touch("global_na")
    shot("04b-global-not-applicable")

    # ---------- Global: country_code +82 -> KR valid_format true; +1 shared -> unsupported_country / null ----------
    page.locator("#preset-chips .preset-chip").nth(2).click()  # KR · +82 calling code → KR
    page.wait_for_timeout(120)
    page.locator("#run-call").click()
    page.wait_for_function("() => { const t = document.getElementById('response-meta').textContent; return t.includes('HTTP 200') || t.includes('blocked') || t.includes('timed out'); }", timeout=30000)
    page.wait_for_timeout(150)
    p82sum = page.locator("#response-summary").inner_text()
    p82body = page.locator("#response-body").inner_text()
    check('"valid_format": true' in p82body and '"country_code": "KR"' in p82body, f"{name}: +82 postal should resolve to KR valid_format true ({p82body[:160]!r})")
    check("human_page" in p82sum.lower() and "utm_campaign=postal_format_validate" in p82sum, f"{name}: +82 postal summary missing human_page ({p82sum[:160]!r})")
    page.locator("#preset-chips .preset-chip").nth(3).click()  # +1 shared code -> unsupported_country
    page.wait_for_timeout(120)
    page.locator("#run-call").click()
    page.wait_for_function("() => { const t = document.getElementById('response-meta').textContent; return t.includes('HTTP 200') || t.includes('blocked') || t.includes('timed out'); }", timeout=30000)
    page.wait_for_timeout(150)
    p1sum = page.locator("#response-summary").inner_text()
    check("unsupported_country" in p1sum, f"{name}: +1 shared code should be unsupported_country ({p1sum[:160]!r})")
    check("null" in p1sum and "not judged" in p1sum, f"{name}: +1 shared code valid_format should be null not judged ({p1sum[:160]!r})")
    overflow("global_postal_plus")
    touch("global_postal_plus")
    shot("04c-global-postal-plus1")

    # ---------- Global: business_days with country KR -> error redirect + human_page ----------
    page.locator('#tool-list [data-tool="business_days"]').click()
    page.wait_for_timeout(250)
    page.locator("#mode-raw").click()
    page.wait_for_timeout(120)
    page.locator("#raw-input").fill('{"start_date":"2026-12-21","end_date":"2026-12-31","country":"KR"}')
    page.locator("#run-call").click()
    page.wait_for_function("() => { const t = document.getElementById('response-meta').textContent; return t.includes('HTTP 200') || t.includes('blocked') || t.includes('timed out'); }", timeout=30000)
    page.wait_for_timeout(150)
    bdmeta = page.locator("#response-meta").inner_text()
    bdsum = page.locator("#response-summary").inner_text()
    bdbody = page.locator("#response-body").inner_text()
    check("isError: true" in bdmeta, f"{name}: business_days country KR should be isError true ({bdmeta!r})")
    check("unknown_argument" in bdsum and "korea_holidays" in bdsum and "korea_date_calc" in bdsum,
          f"{name}: business_days country KR redirect guidance missing ({bdsum[:240]!r})")
    check("human_page" in bdsum.lower() and "utm_campaign=business_days" in bdsum, f"{name}: business_days error human_page missing ({bdsum[:240]!r})")
    check("korea_date_calc" in bdbody, f"{name}: raw business_days error body missing redirect")
    page.locator("#mode-form").click()
    page.wait_for_timeout(120)
    overflow("global_business_days_kr")
    touch("global_business_days_kr")
    shot("04d-global-business-days-kr")

    # ---------- connect section ----------
    page.locator("#connect").scroll_into_view_if_needed()
    page.wait_for_timeout(250)
    check("global-format-tools" in page.locator("#config-code").inner_text(), f"{name}: config should follow active server key")
    tabs = page.locator("#client-tabs .seg-btn")
    tabs.nth(1).click()  # Cursor
    page.wait_for_timeout(100)
    check('"mcpServers"' in page.locator("#config-code").inner_text() and ".cursor/mcp.json" in page.locator("#config-file").inner_text(), f"{name}: Cursor config wrong")
    tabs.nth(2).click()  # VS Code
    page.wait_for_timeout(100)
    check('"servers"' in page.locator("#config-code").inner_text() and ".vscode/mcp.json" in page.locator("#config-file").inner_text(), f"{name}: VS Code config wrong")
    tabs.nth(3).click()  # Claude Desktop
    page.wait_for_timeout(100)
    check("mcp-remote" in page.locator("#config-code").inner_text(), f"{name}: Claude Desktop config missing mcp-remote")
    tabs.nth(0).click()  # Claude Code
    page.wait_for_timeout(100)
    check('"type": "http"' in page.locator("#config-code").inner_text() and ".mcp.json" in page.locator("#config-file").inner_text(), f"{name}: Claude Code config wrong")
    page.locator("#copy-config-main").click()
    page.wait_for_timeout(200)
    check("Copied" in page.locator("#toast").inner_text(), f"{name}: copy config toast missing")
    overflow("connect")
    touch("connect")
    shot("05-connect")

    # ---------- catalog ----------
    page.locator("#catalog").scroll_into_view_if_needed()
    page.wait_for_timeout(250)
    overflow("catalog")
    touch("catalog")
    shot("06-catalog")

    # ---------- back to korea + search filter ----------
    page.locator('#server-tabs .seg-btn[data-server="korea-tools"]').click()
    page.wait_for_timeout(300)
    page.locator("#tool-search").fill("annual_leave")
    page.wait_for_timeout(200)
    check(page.locator("#tool-count").inner_text().strip() == "1 of 26 tools", f"{name}: search 'annual_leave' count mismatch ({page.locator('#tool-count').inner_text()!r})")
    check(page.locator("#tool-list .tool-item").count() == 1, f"{name}: search 'annual_leave' should show 1 item")
    page.locator("#tool-search").fill("")
    page.wait_for_timeout(200)
    check(page.locator("#tool-list .tool-item").count() == 26, f"{name}: clearing search should restore 26 tools")

    # ---------- storage / cookies ----------
    storage = page.evaluate("() => ({ls: localStorage.length, ss: sessionStorage.length, ck: document.cookie})")
    check(storage["ls"] == 0 and storage["ss"] == 0 and storage["ck"] == "", f"{name}: browser storage/cookie not empty: {storage}")

    # ---------- deep link ----------
    page.goto(URL + "#tool=korea_severance", wait_until="load", timeout=60000)
    page.wait_for_selector("#tool-list .tool-item", timeout=20000)
    page.wait_for_timeout(400)
    check("퇴직금" in page.locator("#tool-title").inner_text(), f"{name}: deep link did not select severance tool ({page.locator('#tool-title').inner_text()!r})")
    check("퇴직금 계산기" in page.title() and "MCP Sandbox" in page.title(), f"{name}: deep link title not updated ({page.title()!r})")
    check(page.locator('#tool-list [data-tool="korea_severance"]').get_attribute("aria-current") == "true", f"{name}: deep-linked tool not highlighted")

    # ---------- privacy page ----------
    page.goto(URL + "privacy.html", wait_until="load", timeout=60000)
    page.wait_for_timeout(300)
    check("Privacy" in page.title(), f"{name}: privacy title missing")
    check(page.locator("h1").inner_text().strip() == "Privacy", f"{name}: privacy h1 missing")
    overflow("privacy")
    touch("privacy")
    shot("07-privacy")

    # ---------- summary of this viewport ----------
    load_err_list = [e for e in console_all if e["type"] == "error"]
    other_err = load_err_list
    if other_err:
        fail(f"{name}: console errors: {[e['text'][:140] for e in other_err]}")
    if pageerrors:
        fail(f"{name}: page errors: {pageerrors}")
    real_failed = failed_reqs
    if real_failed:
        fail(f"{name}: failed requests: {real_failed[:4]}")
    if bad_responses:
        fail(f"{name}: HTTP >=400 responses: {bad_responses[:4]}")

    max_overflow = max((d for _, d in stats["overflow"]), default=0)
    touch_violations = sum(len(x) for _, x in stats["touch"])
    print(f"  console errors: {len(other_err)}")
    print(f"  pageerrors: {len(pageerrors)} · failed requests: {len(real_failed)} · HTTP>=400: {len(bad_responses)}")
    print(f"  max horizontal overflow: {max_overflow}px · touch targets <32px: {touch_violations}")
    print(f"  screenshots: {len(stats['shots'])}")
    ctx.close()
    return {
        "name": name,
        "unexpected_console": len(other_err),
        "cors_console": 0,
        "pageerrors": len(pageerrors),
        "overflow": max_overflow,
        "touch": touch_violations,
    }


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
        results = [run_viewport(browser, c) for c in SIZES]
        browser.close()
    print("\n=== summary")
    for r in results:
        print(f"  {r['name']}: console errors {r['unexpected_console']}, page errors {r['pageerrors']}, overflow {r['overflow']}px, touch<32 {r['touch']}")
    if failures:
        print(f"\n{len(failures)} FAILURES")
        return 1
    print("\nPASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
