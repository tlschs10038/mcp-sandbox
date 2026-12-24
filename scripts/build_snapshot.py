#!/usr/bin/env python3
"""Build tools-snapshot.json from the two live MCP endpoints.

Captures, in one pass:
  * JSON-RPC `initialize` result per server
  * JSON-RPC `tools/list` result per server (verbatim)
  * CORS probe result from a browser origin (OPTIONS preflight + POST with Origin)
  * Curated sample inputs from samples.json

Run:  python3 scripts/build_snapshot.py
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT = ROOT / "tools-snapshot.json"
SAMPLES = Path(__file__).resolve().parent / "samples.json"

KST = timezone(timedelta(hours=9))
PROTOCOL_VERSION = "2025-06-18"
BROWSER_ORIGIN = "https://tlschs10038.github.io"

SERVERS = [
    {
        "id": "korea-tools",
        "title": "Korea Tools",
        "endpoint": "https://korea-tools.tlschs10038.workers.dev/mcp",
        "repo": "https://github.com/tlschs10038/korea-tools",
        "homepage": "https://tlschs10038.github.io/calc/",
    },
    {
        "id": "global-format-tools",
        "title": "Global Format Tools",
        "endpoint": "https://global-format-tools.tlschs10038.workers.dev/mcp",
        "repo": None,
        "homepage": "https://tlschs10038.github.io/tools/",
    },
]


def request(method: str, url: str, body: dict | None = None, headers: dict | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("User-Agent", "mcp-sandbox-snapshot/1.0 (https://tlschs10038.github.io/mcp-sandbox/)")
    req.add_header("x-self-test", "1")  # our own snapshot probes are not demand
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return res.status, {k.lower(): v for k, v in res.headers.items()}, res.read()
    except urllib.error.HTTPError as err:
        return err.code, {k.lower(): v for k, v in err.headers.items()}, err.read()


def rpc(endpoint: str, payload: dict) -> dict:
    status, headers, raw = request(
        "POST",
        endpoint,
        payload,
        {"Accept": "application/json, text/event-stream"},
    )
    if status != 200:
        raise SystemExit(f"RPC {payload.get('method')} failed: HTTP {status} {raw[:200]!r}")
    ctype = headers.get("content-type", "")
    if "text/event-stream" in ctype:
        text = raw.decode("utf-8", "replace")
        for line in text.splitlines():
            if line.startswith("data:"):
                return json.loads(line[5:].strip())
        raise SystemExit("SSE response without data line")
    return json.loads(raw)


def probe_cors(endpoint: str) -> dict:
    opt_status, opt_headers, _ = request(
        "OPTIONS",
        endpoint,
        headers={
            "Origin": BROWSER_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type, mcp-protocol-version, accept",
        },
    )
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "mcp-sandbox-snapshot", "version": "1.0.0"},
        },
    }
    post_status, post_headers, _ = request(
        "POST",
        endpoint,
        init,
        {
            "Origin": BROWSER_ORIGIN,
            "Accept": "application/json, text/event-stream",
        },
    )
    acao_opt = opt_headers.get("access-control-allow-origin")
    acao_post = post_headers.get("access-control-allow-origin")
    return {
        "tested_origin": BROWSER_ORIGIN,
        "options_status": opt_status,
        "options_allow_origin": acao_opt,
        "post_with_origin_status": post_status,
        "post_allow_origin": acao_post,
        "browser_callable": bool(acao_post) and opt_status in (200, 204),
    }


def main() -> int:
    now = datetime.now(KST)
    samples = json.loads(SAMPLES.read_text(encoding="utf-8"))
    servers = []
    for spec in SERVERS:
        init = rpc(
            spec["endpoint"],
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "mcp-sandbox-snapshot", "version": "1.0.0"},
                },
            },
        )
        listing = rpc(
            spec["endpoint"],
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        )
        if "error" in init or "error" in listing:
            print(f"ERROR from {spec['id']}: {init.get('error') or listing.get('error')}", file=sys.stderr)
            return 1
        tools = listing["result"]["tools"]
        names = [t["name"] for t in tools]
        server_samples = samples[spec["id"]]
        missing_samples = [n for n in names if n not in server_samples]
        extra_samples = [n for n in server_samples if n not in names]
        if missing_samples or extra_samples:
            print(f"sample mismatch for {spec['id']}: missing={missing_samples} extra={extra_samples}", file=sys.stderr)
            return 1
        cors = probe_cors(spec["endpoint"])
        servers.append(
            {
                **spec,
                "version": init["result"]["serverInfo"].get("version"),
                "server_info": init["result"]["serverInfo"],
                "protocol_version": init["result"].get("protocolVersion"),
                "instructions": init["result"].get("instructions", ""),
                "capabilities": init["result"].get("capabilities", {}),
                "tool_count": len(tools),
                "tools": tools,
                "samples": server_samples,
                "cors": cors,
            }
        )
        print(
            f"{spec['id']}: v{servers[-1]['version']} · {len(tools)} tools · "
            f"OPTIONS {cors['options_status']} ACAO={cors['options_allow_origin']} · browser_callable={cors['browser_callable']}"
        )

    snapshot = {
        "generated_at": now.isoformat(timespec="seconds"),
        "generated_at_label": now.strftime("%Y-%m-%d %H:%M KST"),
        "protocol_version": PROTOCOL_VERSION,
        "capture_method": "Live JSON-RPC POST (initialize, tools/list) captured by scripts/build_snapshot.py",
        "servers": servers,
    }
    SNAPSHOT.write_text(json.dumps(snapshot, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {SNAPSHOT.relative_to(ROOT)} ({SNAPSHOT.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
