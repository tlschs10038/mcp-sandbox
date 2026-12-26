#!/usr/bin/env python3
"""Regenerate the static tool catalog in index.html and llms.txt from tools-snapshot.json."""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNAP = ROOT / "tools-snapshot.json"
INDEX = ROOT / "index.html"
LLMS = ROOT / "llms.txt"
SITE = "https://tlschs10038.github.io/mcp-sandbox/"
START = "<!-- CATALOG:START -->"
END = "<!-- CATALOG:END -->"


def first_sentence(text: str) -> str:
    text = re.sub(r"\s+", " ", (text or "").strip())
    # Do not cut at an abbreviation such as "incl." inside parentheses: the next word starts lowercase.
    m = re.match(r"(.+?[.!?])(?=\s+[A-Z가-힣(\"']|\s*$)", text)
    return (m.group(1) if m else text).strip()


def registry_line(s: dict) -> str | None:
    reg = s.get("registry") or {}
    reg_ver = reg.get("latest_version")
    if not reg_ver:
        return None
    live = s.get("version", "?")
    if str(reg_ver) == str(live):
        return f"MCP Registry latest: v{reg_ver} · matches live"
    return f"MCP Registry latest: v{reg_ver} · live endpoint: v{live}"


def catalog_html(snap: dict) -> str:
    out = ['<div class="catalog-grid">']
    for s in snap["servers"]:
        out.append('  <article class="catalog-card">')
        out.append(
            f'    <h3>{html.escape(s["title"])} '
            f'<span class="version-tag">v{html.escape(str(s.get("version", "?")))}</span> '
            f'<span class="version-tag">{s["tool_count"]} tools</span></h3>'
        )
        out.append(f'    <p class="cat-meta">{html.escape(s["endpoint"])}</p>')
        reg_text = registry_line(s)
        if reg_text:
            out.append(f'    <p class="cat-meta">{html.escape(reg_text)}</p>')
        out.append('    <ul class="catalog-list">')
        for t in s["tools"]:
            name = html.escape(t["name"])
            title = html.escape(t.get("title") or t["name"])
            desc = html.escape(first_sentence(t.get("description", "")))
            out.append(f"      <li><code>{name}</code><span><strong>{title}</strong> — {desc}</span></li>")
        out.append("    </ul>")
        out.append("  </article>")
    out.append("</div>")
    return "\n".join(out)


def llms_txt(snap: dict) -> str:
    counts = {s["id"]: s["tool_count"] for s in snap["servers"]}
    lines = [
        "# MCP Sandbox",
        "",
        "> A static browser console and schema reference for two free, unauthenticated remote MCP servers: "
        f"Korea Tools ({counts.get('korea-tools', '?')} tools) and Global Format Tools ({counts.get('global-format-tools', '?')} tools). It shows each tool's live JSON Schema, "
        "builds a JSON-RPC 2.0 tools/call request, and provides copyable cURL, Python and client configs. "
        "It never simulates a result when a browser CORS block prevents a live call.",
        "",
        "Canonical URL: " + SITE,
        "Schema snapshot: " + SITE + "tools-snapshot.json (captured " + snap["generated_at_label"] + " from live initialize + tools/list)",
        "Privacy: " + SITE + "privacy.html — no cookies, no analytics, no localStorage/sessionStorage",
        "",
        "## Endpoints",
        "",
        "Both servers speak JSON-RPC 2.0 over stateless Streamable HTTP: POST to /mcp, Accept: application/json, text/event-stream. "
        "No auth, no API key, no session ID. A single tools/call POST works without a prior initialize. Protocol " + snap.get("protocol_version", "2025-06-18") + ". Rate limits apply.",
        "",
        "Every result carries `human_page`: the original page a person can open to verify or recalculate, tagged "
        "`utm_source=mcp`, `utm_medium=ai_agent`, `utm_campaign=<tool>`. Share it with the person; do not fetch it yourself. "
        "Global Format Tools results carry `status` and `valid_format` (null = not judged, e.g. unsupported_country). "
        "`business_days` takes no country argument: passing `country: \"KR\"` returns an error that redirects to Korea Tools "
        "`korea_holidays` / `korea_date_calc`.",
        "",
    ]
    for s in snap["servers"]:
        lines.append(f"### {s['title']} (v{s.get('version', '?')}, {s['tool_count']} tools)")
        lines.append("")
        lines.append("- Endpoint: " + s["endpoint"])
        reg = s.get("registry") or {}
        if reg.get("latest_version"):
            same = str(reg["latest_version"]) == str(s.get("version"))
            lines.append(
                f"- MCP Registry: {reg['name']} · latest published v{reg['latest_version']} · "
                f"live endpoint v{s.get('version')}" + (" (same)" if same else " (registry is behind live)")
            )
        instr = re.sub(r"\s+", " ", s.get("instructions", "")).strip()
        if instr:
            lines.append("- Server instructions: " + instr)
        cors = s.get("cors") or {}
        lines.append(
            f"- CORS at snapshot: OPTIONS HTTP {cors.get('options_status')}, "
            f"Access-Control-Allow-Origin {cors.get('options_allow_origin') or 'absent'} (origin {cors.get('tested_origin')})"
        )
        lines.append("- Tools:")
        for t in s["tools"]:
            desc = first_sentence(t.get("description", ""))
            req = (t.get("inputSchema") or {}).get("required") or []
            req_note = f" [required: {', '.join(req)}]" if req else ""
            lines.append(f"  - `{t['name']}` — {t.get('title') or t['name']}: {desc}{req_note}")
        lines.append("")
    lines += [
        "## Client configuration",
        "",
        "- Claude Code: `claude mcp add --transport http korea-tools " + snap["servers"][0]["endpoint"] + "` or .mcp.json `{\"mcpServers\":{\"korea-tools\":{\"type\":\"http\",\"url\":\"" + snap["servers"][0]["endpoint"] + "\"}}}`",
        "- Cursor (.cursor/mcp.json): `{\"mcpServers\":{\"<server-key>\":{\"url\":\"<endpoint>\"}}}`",
        "- VS Code (.vscode/mcp.json): `{\"servers\":{\"<server-key>\":{\"type\":\"http\",\"url\":\"<endpoint>\"}}}`",
        "- Claude Desktop: Settings → Connectors for remote MCP, or `{\"mcpServers\":{\"<server-key>\":{\"command\":\"npx\",\"args\":[\"-y\",\"mcp-remote\",\"<endpoint>\"]}}}`",
        "- Server keys used on this site: `korea-tools`, `global-format-tools`.",
        "",
        "## Example call",
        "",
        "```",
        "curl -sS -X POST " + snap["servers"][0]["endpoint"] + " \\",
        "  -H 'Content-Type: application/json' \\",
        "  -H 'Accept: application/json, text/event-stream' \\",
        "  -d '{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/call\",\"params\":{\"name\":\"korea_net_salary\",\"arguments\":{\"monthly_gross_krw\":4000000}}}'",
        "```",
        "",
        "Korea Tools results carry `receipt {id, as_of}`, `source_page` and `human_page`; cite them as: Korea Tools <tool> <as_of> <id> <source_page>. "
        "Results are simplified general-information estimates, not legal, tax or financial advice. "
        "Global Format Tools validates format and checksum only and never proves existence, issuance, ownership or usability. "
        "Do not send personal information or full payment credentials.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    snap = json.loads(SNAP.read_text(encoding="utf-8"))
    page = INDEX.read_text(encoding="utf-8")
    block = START + "\n" + catalog_html(snap) + "\n    " + END
    if START not in page or END not in page:
        raise SystemExit("catalog markers missing in index.html")
    page = re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: block, page, flags=re.S)
    INDEX.write_text(page, encoding="utf-8")
    LLMS.write_text(llms_txt(snap), encoding="utf-8")
    print(f"updated catalog in index.html ({len(snap['servers'])} servers, {sum(s['tool_count'] for s in snap['servers'])} tools)")
    print(f"wrote llms.txt ({LLMS.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
