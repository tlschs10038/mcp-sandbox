# MCP Sandbox

A static, developer-facing console for two free, unauthenticated remote MCP servers:

- **Korea Tools** — `https://korea-tools.tlschs10038.workers.dev/mcp` (26 tools: deadlines, taxes, payroll, housing, loans, gift tax, age/date calculator)
- **Global Format Tools** — `https://global-format-tools.tlschs10038.workers.dev/mcp` (7 tools: IBAN, phone, postal, email, identifier checksum, country facts, business days)

**Live site:** https://tlschs10038.github.io/mcp-sandbox/

## What it does

- **Schema explorer** — server tabs, keyword filter, and a schema-driven request form built from each tool's live `inputSchema` (enums become selects, numbers get min/max/step, booleans become switches, arrays accept comma-separated values or JSON). The snapshot also carries each tool's `outputSchema` (33/33 tools at v0.8.16 / v0.1.18): an **Output schema (JSON)** panel shows it and a badge counts its output fields. Live results are read from `structuredContent` and checked against the output schema in the response summary (required keys present, declared types match — or the missing/mismatched keys are listed).
- **Sample presets** — one to three curated inputs per tool in `scripts/samples.json`, all verified against the live servers.
- **Raw JSON mode** — edit the `arguments` object directly, then run it or copy `cURL`.
- **Honest live calls** — pressing **Run tools/call** sends a real JSON-RPC 2.0 `POST` from the browser. On success the response panel shows HTTP status, latency, response bytes, `isError`, and the `receipt {id, as_of}` / `source_page` / `human_page` summary. If the browser blocks the call (CORS), it shows the real network error and a ready-to-run `cURL` and Python command for the same call — it never fakes a result.
- **Client setup** — copy-ready configs for Claude Code, Cursor, VS Code and Claude Desktop, for both servers.
- **Live connection probe** — sends a real `initialize` request; the status pill flips to **Live** only after a valid response is parsed.
- **Status summary** — the response summary shows `status`, `valid_format` (including `null — not judged` for `unsupported_country` / `not_applicable`), masked value, receipt/source_page and the outputSchema check.
- **No storage** — no cookies, no analytics, no ads, no `localStorage`/`sessionStorage`. Inputs live in memory and go only to the MCP endpoint you pick.

## Layout

```
index.html                  console UI, client setup, limits, static tool catalog
privacy.html                404.html
tools-snapshot.json         live initialize + tools/list + CORS probe + samples
favicon.svg                 llms.txt  robots.txt  sitemap.xml
assets/css/style.css        assets/js/app.js        assets/fonts/ (Inter, OFL)
assets/img/og-cover.png     1200×630 social card
scripts/build_snapshot.py   re-captures tools-snapshot.json from the live endpoints
scripts/samples.json        curated preset inputs per server/tool
scripts/build_discovery.py  regenerates the index.html catalog block and llms.txt
scripts/make_og.py          renders og-cover.png with headless Chromium
tests/                      structural validation, live call checks, browser QA
```

## Local development

```bash
python3 -m http.server 8080      # open http://localhost:8080/
```

The page fetches `tools-snapshot.json` on load, so serve it over HTTP rather than opening `file://`.

## Refreshing the snapshot

When a server changes its tools:

```bash
python3 scripts/build_snapshot.py     # initialize + tools/list + CORS probe → tools-snapshot.json
python3 scripts/build_discovery.py    # catalog in index.html + llms.txt
```

Both scripts use only the Python standard library. A plain browser-like `User-Agent` is sent because Cloudflare rejects the default `Python-urllib` agent. Every snapshot/validation request also sends `x-self-test: 1` so our own probes are not counted as demand in the server call counter.

## CORS status

Both Workers endpoints now answer `OPTIONS` with **HTTP 204** and send `Access-Control-Allow-Origin: *` (Korea Tools v0.8.16, Global Format Tools v0.1.18), so browsers can call them directly from `https://tlschs10038.github.io` and the console runs in **Live** mode. The snapshot still records the CORS probe; if an endpoint ever drops the headers, the console falls back to **Snapshot mode** with the exact network error and a copyable `cURL` — no site change is needed.

## Tests

```bash
python3 tests/validate_snapshot.py                     # snapshot schema + live tools/call for every preset
python3 tests/browser_qa.py http://localhost:8080/    # Playwright QA against a local server
python3 tests/browser_qa.py https://tlschs10038.github.io/mcp-sandbox/   # Playwright QA against GitHub Pages
python3 tests/live_mode_sim.py                        # exercises Live mode via a temporary same-origin CORS proxy
```

Browser QA runs at 1280×900 (desktop) and 390×844 (mobile): console errors, page errors, failed requests, horizontal overflow, touch targets smaller than 32 px, a real Run click (honest CORS block), and the client config tabs. Screenshots are written to `tests/shots/`.

## License

MIT (see `LICENSE`). Bundled Inter font is licensed under the SIL Open Font License 1.1 (`assets/fonts/OFL.txt`).
