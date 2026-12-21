#!/usr/bin/env python3
"""Playwright QA for MCP Sandbox (desktop 1280x900 + mobile 390x844).

Usage: python3 tests/browser_qa.py [URL]
Default URL: http://localhost:8080/
"""
from __future__ import annotations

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
    {"name": "pc", "w": 1280, "h": 900, "mobile": False},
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
    check(page.locator("#tool-list .tool-item").count() == 24, f"{name}: expected 24 Korea Tools on load, got {page.locator('#tool-list .tool-item').count()}")
    check(page.locator("#stat-tools").inner_text().strip() == "31", f"{name}: stat-tools != 31")
    check("KST" in page.locator("#stat-snapshot").inner_text(), f"{name}: snapshot label missing KST")
    check(page.locator("#mode-pill").get_attribute("data-mode") == "snapshot", f"{name}: mode pill should start as snapshot")
    check(page.locator("#catalog .catalog-list li").count() == 31, f"{name}: catalog should list 31 tools")
    check(page.locator("#workspace-content").is_visible(), f"{name}: workspace not visible after load")
    check("blocked" in page.locator("#server-cors-line").inner_text().lower(), f"{name}: cors line should report blocked")
    check(page.locator("#tool-title").inner_text().strip() == "Korea Contest & Grant Deadlines", f"{name}: initial tool title unexpected: {page.locator('#tool-title').inner_text()!r}")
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
    check(page.locator("#tool-title").inner_text().strip() == "Korea Net Salary Calculator", f"{name}: salary tool title mismatch")
    check(page.locator("#f-monthly_gross_krw").count() == 1, f"{name}: salary form field missing")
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

    # ---------- live run -> honest CORS block ----------
    page.locator("#run-call").click()
    page.wait_for_selector("#response-body .block-notice", timeout=15000)
    page.wait_for_timeout(150)
    body_txt = page.locator("#response-body").inner_text()
    meta_txt = page.locator("#response-meta").inner_text()
    check("CORS" in body_txt, f"{name}: block notice should mention CORS")
    check("No response" in body_txt, f"{name}: block notice should say No response")
    check("curl -sS -X POST" in body_txt and "https://korea-tools.tlschs10038.workers.dev/mcp" in body_txt, f"{name}: block notice missing cURL command")
    check("python" in body_txt.lower() or "urllib.request" in body_txt, f"{name}: block notice missing Python snippet")
    check("net_monthly_krw" not in body_txt, f"{name}: fabricated result leaked into blocked response!")
    check("blocked in browser" in meta_txt, f"{name}: response meta missing blocked chip ({meta_txt!r})")
    check(page.locator("#mode-pill").get_attribute("data-mode") == "snapshot", f"{name}: pill must stay in snapshot mode after CORS block")
    page.locator("#response-panel").scroll_into_view_if_needed()
    page.wait_for_timeout(250)
    overflow("response_blocked")
    touch("response_blocked")
    shot("03-response-cors")
    run_errors = errors_now()[len([e for e in console_all[:err_mark] if e["type"] == "error"]):]
    all_err = errors_now()
    if all_err and not expected_cors(all_err):
        fail(f"{name}: unexpected console error during run: {[e['text'][:160] for e in all_err]}")
    run_cors = [e for e in run_errors if e["type"] == "error"]
    check(len(run_cors) >= 1 and all(expected_cors([e]) for e in run_cors), f"{name}: Run click should only produce browser CORS/network-block messages, got {[e['text'][:80] for e in run_cors]}")
    print(f"  live Run click: browser logged {len(run_cors)} console message(s) for the blocked fetch (expected: CORS policy + ERR_FAILED)")

    # ---------- probe live ----------
    page.locator("#probe-live").scroll_into_view_if_needed()
    page.locator("#probe-live").click()
    page.wait_for_function("() => { const t = document.getElementById('probe-result').textContent; return t.includes('Blocked') || t.includes('Live'); }", timeout=15000)
    probe_txt = page.locator("#probe-result").inner_text()
    check("Blocked" in probe_txt, f"{name}: probe should honestly report Blocked, got {probe_txt!r}")
    check(page.locator("#mode-pill").get_attribute("data-mode") == "snapshot", f"{name}: pill must stay snapshot after blocked probe")

    # ---------- global tools server ----------
    page.locator('#server-tabs .seg-btn[data-server="global-format-tools"]').click()
    page.wait_for_timeout(350)
    check(page.locator("#tool-list .tool-item").count() == 7, f"{name}: Global server should list 7 tools")
    check(page.locator("#tool-title").inner_text().strip() == "IBAN Format Validator", f"{name}: first Global tool should be IBAN validator")
    page.locator('#tool-list [data-tool="country_facts"]').click()
    page.wait_for_timeout(250)
    check(page.locator("#tool-title").inner_text().strip() == "Country Facts Lookup", f"{name}: country_facts not selected")
    page.locator("#preset-chips .preset-chip").first.click()
    page.wait_for_timeout(120)
    check(page.locator("#f-country_code").input_value() == "KR", f"{name}: country preset did not set KR")
    page.locator("#run-call").click()
    page.wait_for_selector("#response-body .block-notice", timeout=15000)
    page.wait_for_timeout(120)
    gbody = page.locator("#response-body").inner_text()
    check("https://global-format-tools.tlschs10038.workers.dev/mcp" in gbody and "CORS" in gbody, f"{name}: global block notice missing endpoint/CORS")
    check("South Korea" not in gbody, f"{name}: fabricated country result in blocked pane")
    overflow("global_blocked")
    touch("global_blocked")
    shot("04-global-blocked")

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
    check(page.locator("#tool-count").inner_text().strip() == "1 of 24 tools", f"{name}: search 'annual_leave' count mismatch ({page.locator('#tool-count').inner_text()!r})")
    check(page.locator("#tool-list .tool-item").count() == 1, f"{name}: search 'annual_leave' should show 1 item")
    page.locator("#tool-search").fill("")
    page.wait_for_timeout(200)
    check(page.locator("#tool-list .tool-item").count() == 24, f"{name}: clearing search should restore 24 tools")

    # ---------- storage / cookies ----------
    storage = page.evaluate("() => ({ls: localStorage.length, ss: sessionStorage.length, ck: document.cookie})")
    check(storage["ls"] == 0 and storage["ss"] == 0 and storage["ck"] == "", f"{name}: browser storage/cookie not empty: {storage}")

    # ---------- deep link ----------
    page.goto(URL + "#tool=korea_severance", wait_until="load", timeout=60000)
    page.wait_for_selector("#tool-list .tool-item", timeout=20000)
    page.wait_for_timeout(400)
    check("Severance Pay" in page.locator("#tool-title").inner_text(), f"{name}: deep link did not select severance tool ({page.locator('#tool-title').inner_text()!r})")
    check("Severance" in page.title() and "MCP Sandbox" in page.title(), f"{name}: deep link title not updated ({page.title()!r})")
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
    cors_noise = [e for e in load_err_list if any(a in e["text"] for a in ("CORS", "Access-Control-Allow-Origin", "Failed to fetch", "net::ERR_FAILED"))]
    other_err = [e for e in load_err_list if e not in cors_noise]
    if other_err:
        fail(f"{name}: non-CORS console errors: {[e['text'][:140] for e in other_err]}")
    if pageerrors:
        fail(f"{name}: page errors: {pageerrors}")
    real_failed = [r for r in failed_reqs if "workers.dev/mcp" not in r]
    if real_failed:
        fail(f"{name}: failed requests: {real_failed[:4]}")
    mcp_failed = [r for r in failed_reqs if "workers.dev/mcp" in r]
    # any failed request to the MCP endpoints must be the deliberate live attempt
    if len(mcp_failed) < 3 and "/mcp" not in URL:
        fail(f"{name}: expected 3 deliberate MCP fetch failures (run x2 + probe), got {len(mcp_failed)}")
    if bad_responses:
        fail(f"{name}: HTTP >=400 responses: {bad_responses[:4]}")

    max_overflow = max((d for _, d in stats["overflow"]), default=0)
    touch_violations = sum(len(x) for _, x in stats["touch"])
    print(f"  console errors: {len(other_err)} unexpected · {len(cors_noise)} CORS messages from deliberate live attempts")
    print(f"  pageerrors: {len(pageerrors)} · failed non-MCP requests: {len(real_failed)} · MCP failed fetches: {len(mcp_failed)} · HTTP>=400: {len(bad_responses)}")
    print(f"  max horizontal overflow: {max_overflow}px · touch targets <32px: {touch_violations}")
    print(f"  screenshots: {len(stats['shots'])}")
    ctx.close()
    return {
        "name": name,
        "unexpected_console": len(other_err),
        "cors_console": len(cors_noise),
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
        print(f"  {r['name']}: unexpected console errors {r['unexpected_console']}, CORS messages {r['cors_console']}, page errors {r['pageerrors']}, overflow {r['overflow']}px, touch<32 {r['touch']}")
    if failures:
        print(f"\n{len(failures)} FAILURES")
        return 1
    print("\nPASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
