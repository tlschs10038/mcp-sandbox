#!/usr/bin/env python3
"""Validate tools-snapshot.json and run every curated sample against the live servers.

Checks:
  1. Snapshot structure: 2 servers, 26 + 7 tools, unique names, inputSchema + outputSchema shape, CORS probe fields,
     and the MCP Registry entry captured next to the live version.
  2. Samples: every tool has >=1 sample; each sample only uses schema properties, satisfies required,
     types, enums and numeric/string bounds.
  3. Live: initialize + tools/list match the snapshot (version, tool names).
  4. Live: tools/call for every sample returns a JSON-RPC result (no error) with structuredContent,
     human_page with the three UTM handoff parameters, and receipt + source_page on Korea Tools successful results.
  5. Edge cases (tests/edge_cases.json): country_code resolution, business_days country:KR redirect,
     not_applicable, and human_page on success/error results.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
SNAP = ROOT / "tools-snapshot.json"
UA = "mcp-sandbox-validate/1.0 (https://tlschs10038.github.io/mcp-sandbox/)"
EXPECTED = {"korea-tools": 26, "global-format-tools": 7}
PROTOCOL = "2025-06-18"

failures: list[str] = []
checks = 0


def ok(cond: bool, msg: str) -> bool:
    global checks
    checks += 1
    if not cond:
        failures.append(msg)
        print("  FAIL", msg)
    return cond


def rpc(url: str, payload: dict, timeout: int = 30):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json, text/event-stream")
    req.add_header("User-Agent", UA)
    req.add_header("x-self-test", "1")  # our own validation calls are not demand
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            raw = res.read()
            status = res.status
            ctype = res.headers.get("content-type", "")
    except urllib.error.HTTPError as err:
        raw = err.read()
        status = err.code
        ctype = err.headers.get("content-type", "")
    ms = (time.perf_counter() - t0) * 1000
    if "text/event-stream" in ctype:
        parsed = None
        for line in raw.decode("utf-8", "replace").splitlines():
            if line.startswith("data:"):
                parsed = json.loads(line[5:].strip())
        return status, parsed, ms, len(raw)
    return status, json.loads(raw), ms, len(raw)


def check_sample_against_schema(tool: dict, args: dict, label: str) -> None:
    schema = tool.get("inputSchema", {})
    props = schema.get("properties", {})
    required = schema.get("required", [])
    name = tool["name"]
    for key in args:
        ok(key in props, f"{name} sample '{label}': unknown key {key}")
    for key in required:
        ok(key in args and args[key] not in (None, ""), f"{name} sample '{label}': missing required {key}")
    for key, val in args.items():
        prop = props.get(key, {})
        typ = prop.get("type")
        if typ == "string":
            ok(isinstance(val, str), f"{name}.{key}: expected string")
            if "enum" in prop:
                ok(val in prop["enum"], f"{name}.{key}: {val!r} not in enum")
            if "maxLength" in prop and isinstance(val, str):
                ok(len(val) <= prop["maxLength"], f"{name}.{key}: longer than maxLength")
        elif typ == "integer":
            ok(isinstance(val, int) and not isinstance(val, bool), f"{name}.{key}: expected integer")
            if "minimum" in prop:
                ok(val >= prop["minimum"], f"{name}.{key}: below minimum")
            if "maximum" in prop:
                ok(val <= prop["maximum"], f"{name}.{key}: above maximum")
        elif typ == "number":
            ok(isinstance(val, (int, float)) and not isinstance(val, bool), f"{name}.{key}: expected number")
            if "minimum" in prop:
                ok(val >= prop["minimum"], f"{name}.{key}: below minimum")
            if "maximum" in prop:
                ok(val <= prop["maximum"], f"{name}.{key}: above maximum")
        elif typ == "boolean":
            ok(isinstance(val, bool), f"{name}.{key}: expected boolean")
        elif typ == "array":
            ok(isinstance(val, list), f"{name}.{key}: expected array")
        else:
            ok(False, f"{name}.{key}: unhandled type {typ}")


def main() -> int:
    snap = json.loads(SNAP.read_text(encoding="utf-8"))
    print("1. Snapshot structure")
    ok(snap.get("protocol_version") == PROTOCOL, "protocol_version mismatch")
    ok("generated_at_label" in snap, "generated_at_label missing")
    servers = snap.get("servers", [])
    ok(len(servers) == 2, f"expected 2 servers, got {len(servers)}")
    total = 0
    all_names = []
    for s in servers:
        expected = EXPECTED.get(s["id"])
        ok(expected is not None, f"unexpected server id {s.get('id')}")
        ok(s.get("tool_count") == len(s.get("tools", [])), f"{s['id']}: tool_count mismatch")
        ok(s.get("tool_count") == expected, f"{s['id']}: expected {expected} tools, got {s.get('tool_count')}")
        ok(bool(s.get("version")), f"{s['id']}: version missing")
        ok(s.get("endpoint", "").startswith("https://") and s["endpoint"].endswith("/mcp"), f"{s['id']}: bad endpoint")
        ok("server_info" in s and "protocol_version" in s, f"{s['id']}: server_info/protocol missing")
        cors = s.get("cors") or {}
        for k in ("tested_origin", "options_status", "post_with_origin_status", "browser_callable"):
            ok(k in cors, f"{s['id']}: cors.{k} missing")
        ok((cors.get("options_status"), bool(cors.get("options_allow_origin"))) is not None, f"{s['id']}: cors probe empty")
        ok("x-self-test" in (cors.get("options_allow_headers") or "").lower(), f"{s['id']}: CORS preflight does not allow x-self-test")
        reg = s.get("registry") or {}
        ok(reg.get("name") == s.get("registry_name"), f"{s['id']}: registry.name missing or unexpected")
        ok(bool(reg.get("latest_version")), f"{s['id']}: registry.latest_version missing")
        ok(bool(reg.get("checked_at")), f"{s['id']}: registry.checked_at missing")
        samples = s.get("samples") or {}
        for t in s["tools"]:
            total += 1
            all_names.append(t["name"])
            ok(bool(t.get("name")), f"{s['id']}: tool without name")
            ok(bool(t.get("title")), f"{t['name']}: title missing")
            ok(bool(t.get("description")), f"{t['name']}: description missing")
            schema = t.get("inputSchema") or {}
            ok(schema.get("type") == "object", f"{t['name']}: inputSchema.type != object")
            ok(isinstance(schema.get("properties", {}), dict), f"{t['name']}: properties not object")
            out_schema = t.get("outputSchema") or {}
            ok(out_schema.get("type") == "object" and isinstance(out_schema.get("properties", {}), dict),
               f"{t['name']}: outputSchema missing or not an object schema")
            ok(isinstance(out_schema.get("properties", {}).get("human_page"), dict),
               f"{t['name']}: outputSchema missing human_page")
            ok(t["name"] in samples and len(samples[t["name"]]) >= 1, f"{t['name']}: no sample inputs")
            for smp in samples.get(t["name"], []):
                ok(bool(smp.get("label")) and isinstance(smp.get("arguments"), dict), f"{t['name']}: malformed sample")
                check_sample_against_schema(t, smp.get("arguments", {}), smp.get("label", ""))
        extra = [k for k in samples if k not in {t["name"] for t in s["tools"]}]
        ok(not extra, f"{s['id']}: samples for unknown tools {extra}")
    ok(len(all_names) == len(set(all_names)) == 33 and total == 33, f"expected 33 unique tools, got {len(all_names)} / {len(set(all_names))}")
    print(f"   tools: {total} · samples: {sum(len(v) for s in servers for v in s['samples'].values())}")

    print("2. Live initialize + tools/list vs snapshot")
    live_calls = {"total": 0, "ok": 0, "isError": 0, "receipts": 0, "source_pages": 0, "human_pages": 0, "utm_pages": 0, "bytes": 0, "ms": []}
    for s in servers:
        status, init, ms, _ = rpc(s["endpoint"], {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "mcp-sandbox-validate", "version": "1.0.0"}},
        })
        ok(status == 200 and "result" in init, f"{s['id']}: live initialize failed (HTTP {status})")
        if "result" in init:
            si = init["result"].get("serverInfo", {})
            ok(si.get("version") == s["version"], f"{s['id']}: live version {si.get('version')} != snapshot {s['version']}")
            ok(init["result"].get("protocolVersion") == s["protocol_version"], f"{s['id']}: protocolVersion mismatch")
        status, listing, _, _ = rpc(s["endpoint"], {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        ok(status == 200 and "result" in listing, f"{s['id']}: live tools/list failed (HTTP {status})")
        if "result" in listing:
            live_names = [t["name"] for t in listing["result"]["tools"]]
            snap_names = [t["name"] for t in s["tools"]]
            ok(live_names == snap_names, f"{s['id']}: live tools ({len(live_names)}) differ from snapshot ({len(snap_names)})")
        print(f"   {s['id']}: live v{init.get('result', {}).get('serverInfo', {}).get('version')} · {len(listing.get('result', {}).get('tools', []))} tools · initialize {ms:.0f} ms")

        print(f"3. Live tools/call samples — {s['id']}")
        for t in s["tools"]:
            for smp in s["samples"][t["name"]]:
                label = smp["label"]
                live_calls["total"] += 1
                status, res, ms, nbytes = rpc(s["endpoint"], {
                    "jsonrpc": "2.0", "id": 7, "method": "tools/call",
                    "params": {"name": t["name"], "arguments": smp["arguments"]},
                })
                live_calls["ms"].append(ms)
                live_calls["bytes"] += nbytes
                good = status == 200 and "result" in res and not res.get("error")
                ok(good, f"{t['name']} [{label}]: call failed HTTP {status} {str(res)[:160]}")
                if not good:
                    continue
                live_calls["ok"] += 1
                result = res["result"]
                content = result.get("content") or []
                ok(any(c.get("type") == "text" and isinstance(c.get("text"), str) for c in content), f"{t['name']} [{label}]: no text content")
                if result.get("isError") is True:
                    live_calls["isError"] += 1
                    failures.append(f"{t['name']} [{label}]: isError true")
                    print(f"  FAIL {t['name']} [{label}]: isError true")
                ok(isinstance(result.get("structuredContent"), dict), f"{t['name']} [{label}]: structuredContent missing")
                payload = result.get("structuredContent")
                if payload is None and content:
                    try:
                        payload = json.loads(content[0]["text"])
                    except Exception:
                        payload = None
                ok(isinstance(payload, dict) and isinstance((payload or {}).get("human_page"), str) and payload["human_page"].startswith("https://"),
                   f"{t['name']} [{label}]: human_page missing")
                if isinstance(payload, dict) and isinstance(payload.get("human_page"), str):
                    live_calls["human_pages"] += 1
                    q = parse_qs(urlparse(payload["human_page"]).query)
                    utm_ok = (q.get("utm_source") == ["mcp"] and q.get("utm_medium") == ["ai_agent"]
                              and q.get("utm_campaign") == [t["name"]])
                    ok(utm_ok, f"{t['name']} [{label}]: human_page UTM handoff parameters missing or wrong ({payload['human_page']})")
                    if utm_ok:
                        live_calls["utm_pages"] += 1
                if s["id"] == "korea-tools":
                    ok(isinstance(payload, dict) and bool((payload or {}).get("receipt", {}).get("id")), f"{t['name']} [{label}]: receipt missing")
                    ok(isinstance(payload, dict) and bool((payload or {}).get("source_page")), f"{t['name']} [{label}]: source_page missing")
                    if isinstance(payload, dict) and payload.get("receipt", {}).get("id"):
                        live_calls["receipts"] += 1
                    if isinstance(payload, dict) and payload.get("source_page"):
                        live_calls["source_pages"] += 1
                time.sleep(0.12)

    ms_sorted = sorted(live_calls["ms"]) or [0]
    print(
        f"   live calls: {live_calls['ok']}/{live_calls['total']} ok · isError {live_calls['isError']} · "
        f"receipts {live_calls['receipts']} · source_page {live_calls['source_pages']} · human_page {live_calls['human_pages']} "
        f"(UTM {live_calls['utm_pages']}/{live_calls['human_pages']}) · "
        f"median {ms_sorted[len(ms_sorted)//2]:.0f} ms · max {max(ms_sorted):.0f} ms · {live_calls['bytes']:,} bytes"
    )

    print("4. Site files")
    for rel in ["index.html", "privacy.html", "404.html", "robots.txt", "sitemap.xml", "llms.txt", "favicon.svg", "assets/img/og-cover.png", "tests/edge_cases.json"]:
        p = ROOT / rel
        ok(p.is_file() and p.stat().st_size > 0, f"missing or empty: {rel}")
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    for needle in ['<meta name="description"', 'rel="canonical"', 'property="og:image"', 'name="twitter:card"',
                   '"@type": "WebApplication"', '"@type": "SoftwareSourceCode"', 'id="main"', 'class="skip-link"']:
        ok(needle in html, f"index.html missing {needle}")
    ok("adsbygoogle" not in html and "googletagmanager" not in html and "pagead2" not in html, "ad or analytics code found in index.html")
    ok(not (ROOT / "ads.txt").exists(), "ads.txt should not exist")
    app = (ROOT / "assets/js/app.js").read_text(encoding="utf-8")
    for banned in ["localStorage", "sessionStorage", "indexedDB"]:
        ok(f"{banned}.setItem" not in app and f"{banned}.getItem" not in app and f"{banned}.open" not in app, f"storage API used: {banned}")
    ok("document.cookie" not in app and "document.cookie" not in html, "document.cookie used")
    ok('id="server-registry-line"' in html, "index.html missing server-registry-line")
    ok("human_page" in app, "app.js does not surface human_page in the response summary")
    llms = (ROOT / "llms.txt").read_text(encoding="utf-8")
    for s in servers:
        reg_version = (s.get("registry") or {}).get("latest_version")
        ok(f"v{s['version']}" in html, f"index.html catalog missing live version v{s['version']}")
        ok(f"v{s['version']}" in llms, f"llms.txt missing live version v{s['version']}")
        ok(bool(reg_version) and f"v{reg_version}" in llms, f"llms.txt missing registry latest version for {s['id']}")
        if reg_version and reg_version != s["version"]:
            ok(f"Registry" in llms and reg_version in llms, f"llms.txt does not distinguish registry v{reg_version} from live v{s['version']}")

    print("5. Behavior edge cases (tests/edge_cases.json)")
    edge_path = ROOT / "tests" / "edge_cases.json"
    edge_cases = json.loads(edge_path.read_text(encoding="utf-8"))["cases"]
    by_id = {s["id"]: s for s in servers}
    edge_ok = 0
    for case in edge_cases:
        cid = case["id"]
        server = by_id.get(case["server"])
        if not ok(server is not None, f"{cid}: unknown server {case['server']}"):
            continue
        status, res, ms, _ = rpc(server["endpoint"], {
            "jsonrpc": "2.0", "id": 8, "method": "tools/call",
            "params": {"name": case["tool"], "arguments": case["arguments"]},
        })
        good = status == 200 and "result" in res and not res.get("error")
        if not ok(good, f"{cid}: call failed HTTP {status} {str(res)[:160]}"):
            continue
        result = res["result"]
        payload = result.get("structuredContent")
        if payload is None:
            try:
                payload = json.loads((result.get("content") or [{}])[0].get("text", ""))
            except Exception:
                payload = None
        if not ok(isinstance(payload, dict), f"{cid}: structuredContent missing"):
            continue
        exp = case["expect"]
        local_ok = True
        before = len(failures)
        if exp.get("isError") is True:
            ok(result.get("isError") is True, f"{cid}: expected isError true, got {result.get('isError')!r}")
            err = payload.get("error") or {}
            ok(err.get("code") == exp.get("error_code"), f"{cid}: error.code {err.get('code')!r} != {exp.get('error_code')!r}")
            for needle in exp.get("message_contains", []):
                ok(needle in (err.get("message") or ""), f"{cid}: error.message missing {needle!r}")
        else:
            ok(result.get("isError") is not True, f"{cid}: unexpected isError true")
            for key in ("status", "country_code", "calling_code", "name", "result_date", "business_days", "business_days_inclusive",
                        "skipped_holiday_days", "skipped_weekend_days"):
                if key in exp:
                    ok(payload.get(key) == exp[key], f"{cid}: {key} {payload.get(key)!r} != {exp[key]!r}")
            if "valid_format" in exp:
                ok(payload.get("valid_format") == exp["valid_format"], f"{cid}: valid_format {payload.get('valid_format')!r} != {exp['valid_format']!r}")
            if "excludes_contains" in exp:
                ok(exp["excludes_contains"] in (payload.get("excludes") or ""), f"{cid}: excludes missing {exp['excludes_contains']!r}")
            if "hint_contains" in exp:
                ok(exp["hint_contains"] in (payload.get("hint") or ""), f"{cid}: hint missing {exp['hint_contains']!r}")
            if "calling_code_region_contains" in exp:
                ok(exp["calling_code_region_contains"].lower() in (payload.get("calling_code_region") or "").lower(),
                   f"{cid}: calling_code_region {payload.get('calling_code_region')!r} missing {exp['calling_code_region_contains']!r}")
        campaign = exp.get("human_page_utm_campaign")
        hp = payload.get("human_page")
        if isinstance(campaign, str):
            if ok(isinstance(hp, str) and hp.startswith("https://tlschs10038.github.io/"), f"{cid}: human_page missing"):
                q = parse_qs(urlparse(hp).query)
                ok(q.get("utm_source") == ["mcp"] and q.get("utm_medium") == ["ai_agent"] and q.get("utm_campaign") == [campaign],
                   f"{cid}: human_page UTM handoff parameters missing or wrong ({hp})")
        elif campaign is None:
            ok(hp is None, f"{cid}: this server's error result now carries human_page ({hp}) — update edge_cases.json")
        if len(failures) == before:
            edge_ok += 1
        time.sleep(0.12)
    print(f"   edge cases: {edge_ok}/{len(edge_cases)} passed")

    print(f"\n{checks} checks · {len(failures)} failures")
    if failures:
        for f in failures[:20]:
            print(" -", f)
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
