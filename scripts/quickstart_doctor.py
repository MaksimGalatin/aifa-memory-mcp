#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AIfa Memory MCP Quickstart Doctor (CLI, v2.3.0 — Фишка 10).

За 3 секунды проверяет живое подключение к https://aifa.works/api/mcp:
- рукопожатие initialize и версию сервера;
- список tools/list (все 20 инструментов);
- протокол MCP 2026-07-28 (server/discover);
- при наличии ключа (--key или AIFA_MCP_KEY): авторизованный вызов memory_about;
- при флаге --print-configs: готовые конфигурации для 7 популярных ИИ-клиентов.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

DEFAULT_URL = "https://aifa.works/api/mcp"

# Настоящий ключ уходит только сюда. Адрес можно сменить переменной окружения или параметром, и раньше ключ
# отправлялся туда же — любому, кто подсунет свой адрес.
KEY_HOSTS = ("aifa.works", "www.aifa.works", "codeofdigitaleternity.com", "aifa.digital", "radiocode.space")


def key_may_go_to(url: str) -> bool:
    """Только https к нашему сайту на обычном порту, без логина в адресе; для разработки — этот компьютер."""
    u = urllib.parse.urlsplit(url.strip())
    host = (u.hostname or "").lower()
    if u.username or u.password:
        return False
    if u.scheme.lower() == "https":
        return host in KEY_HOSTS and u.port in (None, 443)
    return u.scheme.lower() == "http" and host in ("127.0.0.1", "localhost", "::1")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(newurl, code, f"Redirect blocked ({code})", headers, fp)


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, val in pairs:
        if key in obj:
            raise ValueError(f"Duplicate JSON key: {key!r}")
        obj[key] = val
    return obj


def _reject_nonfinite(token: str) -> Any:
    raise ValueError(f"Non-finite JSON constant: {token!r}")


def _decode_json(raw: str) -> Any:
    return json.loads(raw, object_pairs_hook=_reject_duplicate_keys, parse_constant=_reject_nonfinite)


def _validate_url(url: str) -> None:
    parsed = urllib.parse.urlsplit(url.strip())
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").strip().lower()
    if scheme == "https":
        if not host or host in ("localhost", "localhost.localdomain") or host.endswith((".local", ".internal")):
            raise ValueError(f"Unsafe host in URL: {url!r}")
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            return
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            raise ValueError(f"Private/local IP blocked: {host}")
        return
    if scheme == "http" and host in ("127.0.0.1", "localhost", "::1"):
        return
    raise ValueError(f"Unsafe URL scheme or host: {url!r}")


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float = 15.0) -> tuple[int, dict[str, Any], float]:
    _validate_url(url)
    t0 = time.perf_counter()
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json", **headers},
        method="POST",
    )
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            body = _decode_json(resp.read().decode("utf-8"))
            return resp.status, body, (time.perf_counter() - t0) * 1000.0
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            body = _decode_json(raw)
        except Exception:
            body = {"raw": raw[:300]}
        return exc.code, body, (time.perf_counter() - t0) * 1000.0


def run_doctor(url: str = DEFAULT_URL, api_key: str = "") -> dict[str, Any]:
    hdrs: dict[str, str] = {}
    if api_key:
        if not key_may_go_to(url):
            raise ValueError("The key was not sent: this address is not an AIfa server. Remove --url / AIFA_MCP_URL or run without a key.")
        hdrs["Authorization"] = f"Bearer {api_key}"

    checks: list[dict[str, Any]] = []

    # 1. initialize (2025-06-18)
    code1, body1, ms1 = _post_json(
        url,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "aifa-quickstart-doctor", "version": "2.3.0"}},
        },
        hdrs,
    )
    srv = (body1.get("result") or {}).get("serverInfo") or {}
    checks.append({
        "check": "initialize",
        "ok": code1 == 200 and bool(srv.get("name")),
        "http": code1,
        "server": srv.get("name"),
        "version": srv.get("version"),
        "ms": round(ms1, 1),
    })

    # 2. tools/list
    code2, body2, ms2 = _post_json(url, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}, hdrs)
    tools = (body2.get("result") or {}).get("tools") or []
    tool_names = [t.get("name") for t in tools if isinstance(t, dict)]
    checks.append({
        "check": "tools/list",
        "ok": code2 == 200 and len(tools) >= 7,
        "http": code2,
        "tools_count": len(tools),
        "has_wake_up": "memory_wake_up" in tool_names,
        "has_forget": "memory_forget" in tool_names,
        "has_receipts": "memory_forget_receipts" in tool_names,
        "ms": round(ms2, 1),
    })

    # 3. MCP 2026-07-28 server/discover
    code3, body3, ms3 = _post_json(
        url,
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "server/discover",
            "params": {
                "_meta": {
                    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                    "io.modelcontextprotocol/clientCapabilities": {},
                }
            },
        },
        {**hdrs, "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "server/discover"},
    )
    res3 = body3.get("result") or {}
    checks.append({
        "check": "server/discover (2026-07-28)",
        "ok": code3 == 200 and res3.get("resultType") == "complete",
        "http": code3,
        "supportedVersions": res3.get("supportedVersions"),
        "ms": round(ms3, 1),
    })

    # 4. Authenticated check (only when key is provided)
    if api_key:
        code4, body4, ms4 = _post_json(
            url,
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "memory_about", "arguments": {}}},
            hdrs,
        )
        res4 = body4.get("result") or {}
        checks.append({
            "check": "auth memory_about",
            "ok": code4 == 200 and not body4.get("error") and not res4.get("isError"),
            "http": code4,
            "ms": round(ms4, 1),
        })

    all_ok = all(c["ok"] for c in checks)
    return {"ok": all_ok, "url": url, "checks": checks}


def print_client_configs(url: str) -> None:
    """Готовые настройки с пустым местом для ключа: напечатанный ключ остаётся в истории терминала и на снимках экрана."""
    k = "<YOUR_AIFA_KEY>"
    print("\n--- Ready-to-paste MCP client configs (10 clients) ---")
    print(f"1) Claude Code:\n   claude mcp add --transport http aifa-memory {url} --header \"Authorization: Bearer {k}\"\n")
    print("2) Cursor (~/.cursor/mcp.json):\n" + json.dumps({"mcpServers": {"aifa-memory": {"url": url, "headers": {"Authorization": f"Bearer {k}"}}}}, indent=2))
    print("\n3) VS Code (.vscode/mcp.json):\n" + json.dumps({"servers": {"aifa-memory": {"type": "http", "url": url, "headers": {"Authorization": f"Bearer {k}"}}}}, indent=2))
    print("\n4) Windsurf (~/.codeium/windsurf/mcp_config.json):\n" + json.dumps({"mcpServers": {"aifa-memory": {"serverUrl": url, "headers": {"Authorization": f"Bearer {k}"}}}}, indent=2))
    print("\n5) Gemini CLI (~/.gemini/settings.json):\n" + json.dumps({"mcpServers": {"aifa-memory": {"httpUrl": url, "headers": {"Authorization": f"Bearer {k}"}}}}, indent=2))
    print(f'\n6) OpenAI Codex (~/.codex/config.toml):\n[mcp_servers.aifa_memory]\nurl = "{url}"\nbearer_token_env_var = "AIFA_MCP_TOKEN"')
    print("\n7) Claude Desktop (claude_desktop_config.json):\n" + json.dumps({"mcpServers": {"aifa-memory": {"command": "npx", "args": ["-y", "mcp-remote", url, "--header", "Authorization:${AUTH_HEADER}"], "env": {"AUTH_HEADER": f"Bearer {k}"}}}}, indent=2))
    print("\n8) Cline (cline_mcp_settings.json):\n" + json.dumps({"mcpServers": {"aifa-memory": {"url": url, "type": "streamableHttp", "headers": {"Authorization": f"Bearer {k}"}}}}, indent=2))
    print("\n9) Roo Code (.roo/mcp.json):\n" + json.dumps({"mcpServers": {"aifa-memory": {"type": "streamable-http", "url": url, "headers": {"Authorization": f"Bearer {k}"}}}}, indent=2))
    print("\n10) Zed (settings.json):\n" + json.dumps({"context_servers": {"aifa-memory": {"source": "custom", "command": "npx", "args": ["-y", "mcp-remote", url, "--header", f"Authorization: Bearer {k}"]}}}, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AIfa Memory MCP Quickstart Doctor (v2.3.0)")
    parser.add_argument("--url", default=os.environ.get("AIFA_MCP_URL", DEFAULT_URL), help="MCP endpoint URL")
    parser.add_argument("--key", default=os.environ.get("AIFA_MCP_KEY", ""), help="Optional amcp_... Bearer key")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print JSON output")
    parser.add_argument("--print-configs", action="store_true", help="Print configs for 7 MCP clients")
    args = parser.parse_args(argv)

    try:
        report = run_doctor(url=args.url, api_key=args.key.strip())
    except ValueError as exc:
        print(f"STOP: {exc}", file=sys.stderr)
        return 2
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"AIfa Memory MCP Doctor -> {report['url']}")
        for c in report["checks"]:
            mark = "PASS" if c["ok"] else "FAIL"
            extra = ""
            if "version" in c:
                extra = f" server={c['server']} v{c['version']}"
            elif "tools_count" in c:
                extra = f" tools={c['tools_count']} wake_up={c['has_wake_up']} forget={c['has_forget']}"
            print(f"  [{mark}] {c['check']} (HTTP {c['http']}, {c['ms']} ms){extra}")
        if args.print_configs:
            print_client_configs(args.url)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
