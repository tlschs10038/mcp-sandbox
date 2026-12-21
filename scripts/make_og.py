#!/usr/bin/env python3
"""Render assets/img/og-cover.png (1200x630) with headless Chromium."""
from __future__ import annotations

import base64
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
FONT = ROOT / "assets/fonts/inter-var.woff2"
OUT = ROOT / "assets/img/og-cover.png"
CHROME = os.environ.get(
    "CHROME_PATH",
    "/workspace/.cache/ms-playwright/chromium_headless_shell-1148/chrome-linux/headless_shell",
)


def build_html() -> str:
    b64 = base64.b64encode(FONT.read_bytes()).decode("ascii")
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
@font-face {{ font-family: Inter; src: url(data:font/woff2;base64,{b64}) format('woff2'); font-weight: 100 900; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; }}
body {{
  width: 1200px; height: 630px; position: relative; overflow: hidden;
  background: #0f1319; color: #eef2f6; font-family: Inter, sans-serif;
}}
.grid {{
  position: absolute; inset: 0;
  background-image:
    linear-gradient(rgba(255,255,255,0.045) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255,255,255,0.045) 1px, transparent 1px);
  background-size: 48px 48px;
  mask-image: linear-gradient(100deg, rgba(0,0,0,0.9), rgba(0,0,0,0.35) 60%, rgba(0,0,0,0.15));
}}
.glow {{
  position: absolute; width: 720px; height: 720px; right: -220px; top: -260px; border-radius: 50%;
  background: radial-gradient(circle, rgba(86,150,255,0.22), rgba(86,150,255,0) 62%);
}}
.left {{ position: absolute; left: 64px; top: 54px; width: 520px; }}
.brand {{ display: flex; align-items: center; gap: 14px; margin-bottom: 44px; }}
.mark {{ width: 44px; height: 44px; border-radius: 11px; background: #1b222c; border: 1px solid #2d3947; display: flex; align-items: center; justify-content: center; }}
.mark span {{ font-family: monospace; color: #9fe0c0; font-weight: 700; font-size: 20px; letterspacing: -2px; }}
.brand b {{ font-size: 23px; font-weight: 650; letter-spacing: -0.01em; }}
.brand b i {{ font-style: normal; color: #8f9dae; font-weight: 500; }}
h1 {{ font-size: 61px; line-height: 1.04; letter-spacing: -0.042em; font-weight: 720; margin: 0 0 20px; }}
h1 em {{ font-style: normal; color: #9fe0c0; }}
.sub {{ font-size: 20.5px; line-height: 1.45; color: #9eabba; font-weight: 450; margin: 0 0 26px; max-width: 470px; }}
.pills {{ display: flex; gap: 10px; flex-wrap: wrap; }}
.pill {{ font-family: monospace; font-size: 14.5px; padding: 7px 13px; border-radius: 999px; border: 1px solid #2b3745; background: #151b23; color: #cbd5e1; font-weight: 500; }}
.pill.green {{ border-color: #2d5548; background: #13251f; color: #9fe0c0; }}
.pill.blue {{ border-color: #2c4370; background: #141d2d; color: #a9c8ff; }}
.url {{ position: absolute; left: 64px; bottom: 42px; font-family: monospace; font-size: 15px; color: #73818f; }}
.card {{
  position: absolute; right: 54px; top: 82px; width: 540px; border-radius: 18px;
  background: #141a22; border: 1px solid #2b3644; overflow: hidden;
  box-shadow: 0 30px 70px rgba(0,0,0,0.5), 0 0 0 1px rgba(255,255,255,0.02) inset;
}}
.card-head {{ display: flex; align-items: center; gap: 8px; padding: 14px 18px; border-bottom: 1px solid #232d39; background: #171e27; }}
.dot {{ width: 11px; height: 11px; border-radius: 50%; background: #3a4656; }}
.card-title {{ margin-left: 8px; font-family: monospace; font-size: 13.5px; color: #8fa0b2; }}
.card-body {{ padding: 20px 22px 18px; font-family: monospace; font-size: 15px; line-height: 1.62; white-space: pre; color: #cdd7e2; }}
.k {{ color: #8ec5ff; }} .s {{ color: #b6e3c5; }} .n {{ color: #ffd08a; }} .m {{ color: #7f8ea0; }}
.res {{ display: flex; align-items: center; gap: 10px; padding: 13px 20px; border-top: 1px solid #232d39; background: #121820; font-family: monospace; font-size: 13.5px; color: #9fb0c1; }}
.res .led {{ width: 9px; height: 9px; border-radius: 50%; background: #39c98a; box-shadow: 0 0 12px #39c98a; }}
.res b {{ color: #b6e3c5; font-weight: 600; }}
.res .sep {{ color: #405063; }}
</style></head>
<body>
  <div class="grid"></div><div class="glow"></div>
  <div class="left">
    <div class="brand">
      <div class="mark"><span>&gt;_</span></div>
      <b>MCP <i>Sandbox</i></b>
    </div>
    <h1>Inspect schemas.<br>Run real <em>tools/call</em>.</h1>
    <p class="sub">A browser console for two free remote MCP servers — JSON Schema, argument builder, response viewer and copyable configs.</p>
    <div class="pills">
      <span class="pill blue">Korea Tools · 24</span>
      <span class="pill blue">Global Format Tools · 7</span>
      <span class="pill green">no auth · no key</span>
    </div>
  </div>
  <div class="card">
    <div class="card-head"><span class="dot"></span><span class="dot"></span><span class="dot"></span><span class="card-title">POST /mcp · JSON-RPC 2.0</span></div>
    <div class="card-body">{{
  <span class="k">"jsonrpc"</span>: <span class="s">"2.0"</span>,
  <span class="k">"method"</span>: <span class="s">"tools/call"</span>,
  <span class="k">"params"</span>: {{
    <span class="k">"name"</span>: <span class="s">"korea_net_salary"</span>,
    <span class="k">"arguments"</span>: {{ <span class="k">"monthly_gross_krw"</span>: <span class="n">4000000</span> }}
  }}
}}</div>
    <div class="res"><span class="led"></span><b>200 OK</b><span>· 38 ms</span><span class="sep">·</span><span>receipt kt-23366952</span></div>
  </div>
  <div class="url">tlschs10038.github.io/mcp-sandbox</div>
</body></html>"""


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1200, "height": 630}, device_scale_factor=1)
        page.set_content(build_html(), wait_until="load")
        page.evaluate("document.fonts.ready")
        page.wait_for_timeout(300)
        page.screenshot(path=str(OUT), type="png")
        browser.close()
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
