#!/usr/bin/env python3
"""Standalone opt-in live connectivity smoke tool for travel-master v2 sources (Issue #32).

Pure Python 3.11+ standard library CLI. NEVER invoked by `scripts/selftest.py` or CI.
Probes default keyless public endpoints plus auto-detected configured BYOK sources,
detects Mainland direct vs proxy network mode, enforces zero secret leakage, and emits
structured JSON and/or Markdown reachability & latency reports.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from check_mcp_servers import (  # noqa: E402
    ALL_SECRET_ENV_VARS,
    GEOAPIFY_PLACEHOLDERS,
    GOOGLE_MAPS_PLACEHOLDERS,
    HERE_PLACEHOLDERS,
    KIWI_FLIGHTS_MCP_URL,
    OCM_PLACEHOLDERS,
    ORS_PLACEHOLDERS,
    SERPAPI_PLACEHOLDERS,
    TDX_PLACEHOLDERS,
    TOMTOM_PLACEHOLDERS,
    VARIFLIGHT_PLACEHOLDERS,
    sanitize_url,
)

SCHEMA_VERSION = "live_smoke_report.v1"
DEFAULT_TIMEOUT_S = 8.0
DEFAULT_JOBS = 6
USER_AGENT = "travel-master-live-smoke/2.0 (+https://github.com/tf1993614/travel-master)"

PROXY_ENV_NAMES: tuple[str, ...] = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
)

_SECRET_QUERY_RE = re.compile(
    r"(?i)(api_?key|apikey|key|token|access_token|client_secret|secret|password)=([^&\s\"']+)"
)

MCP_INIT_BODY = json.dumps(
    {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "travel-master-live-smoke", "version": "2.0"},
        },
    },
    separators=(",", ":"),
).encode("utf-8")


KEYLESS_HTTP_SPECS: tuple[dict[str, Any], ...] = (
    {
        "id": "open_meteo_geocoding",
        "name": "Open-Meteo Geocoding",
        "provider_id": "open_meteo",
        "tier": "keyless",
        "method": "GET",
        "url": "https://geocoding-api.open-meteo.com/v1/search?name=Tokyo&count=1&language=en&format=json",
    },
    {
        "id": "open_meteo_forecast",
        "name": "Open-Meteo Forecast",
        "provider_id": "open_meteo",
        "tier": "keyless",
        "method": "GET",
        "url": "https://api.open-meteo.com/v1/forecast?latitude=35.6895&longitude=139.6917&daily=temperature_2m_max&forecast_days=1&timezone=auto",
    },
    {
        "id": "open_meteo_archive",
        "name": "Open-Meteo ERA5 Archive",
        "provider_id": "open_meteo",
        "tier": "keyless",
        "method": "GET",
        "url": "https://archive-api.open-meteo.com/v1/archive?latitude=34.0522&longitude=-118.2437&start_date=2025-10-10&end_date=2025-10-10&daily=temperature_2m_max&timezone=auto",
    },
    {
        "id": "frankfurter_v2",
        "name": "Frankfurter FX v2",
        "provider_id": "frankfurter",
        "tier": "keyless",
        "method": "GET",
        "url": "https://api.frankfurter.dev/v2/rates?base=USD&quotes=CNY,HKD,MOP,TWD,VND",
    },
    {
        "id": "open_er_api",
        "name": "ExchangeRate-API Open Access",
        "provider_id": "open_er_api",
        "tier": "keyless",
        "method": "GET",
        "url": "https://open.er-api.com/v6/latest/USD",
    },
    {
        "id": "transitous_motis",
        "name": "Transitous / MOTIS Plan",
        "provider_id": "transitous",
        "tier": "keyless",
        "method": "GET",
        "url": "https://api.transitous.org/api/v1/plan?fromPlace=47.3779,8.5402&toPlace=46.9489,7.4391&numItineraries=1",
    },
    {
        "id": "hk_mtr_schedule",
        "name": "HK MTR Live Schedule",
        "provider_id": "hk_mtr",
        "tier": "keyless",
        "method": "GET",
        "url": "https://rt.data.gov.hk/v1/transport/mtr/getSchedule.php?line=AEL&sta=HOK",
    },
    {
        "id": "hk_mtr_fares_csv",
        "name": "HK MTR Official Fares CSV",
        "provider_id": "hk_mtr",
        "tier": "keyless",
        "method": "GET",
        "url": "https://opendata.mtr.com.hk/data/mtr_lines_fares.csv",
    },
    {
        "id": "swiss_opendata_transport",
        "name": "Swiss transport.opendata.ch",
        "provider_id": "swiss_opendata_transport",
        "tier": "keyless",
        "method": "GET",
        "url": "https://transport.opendata.ch/v1/connections?from=Zurich&to=Bern&limit=1",
    },
    {
        "id": "kiwi_mcp",
        "name": "Kiwi.com Remote MCP",
        "provider_id": "kiwi_flights",
        "tier": "keyless",
        "method": "POST",
        "url": KIWI_FLIGHTS_MCP_URL,
        "headers": {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        "body": MCP_INIT_BODY,
    },
)


BYOK_HTTP_SPECS: tuple[dict[str, Any], ...] = (
    {
        "id": "tomtom_maps",
        "name": "TomTom Search Geocode (BYOK)",
        "provider_id": "tomtom_maps",
        "tier": "byok",
        "env_vars": ("TOMTOM_API_KEY",),
        "placeholders": TOMTOM_PLACEHOLDERS,
        "method": "GET",
        "url": "https://api.tomtom.com/search/2/geocode/Tokyo.json?limit=1",
        "query_secret": ("key", "TOMTOM_API_KEY"),
    },
    {
        "id": "geoapify",
        "name": "Geoapify Geocode (BYOK)",
        "provider_id": "geoapify",
        "tier": "byok",
        "env_vars": ("GEOAPIFY_API_KEY",),
        "placeholders": GEOAPIFY_PLACEHOLDERS,
        "method": "GET",
        "url": "https://api.geoapify.com/v1/geocode/search?text=Tokyo&limit=1",
        "query_secret": ("apiKey", "GEOAPIFY_API_KEY"),
    },
    {
        "id": "openrouteservice",
        "name": "OpenRouteService Geocode (BYOK)",
        "provider_id": "openrouteservice",
        "tier": "byok",
        "env_vars": ("ORS_API_KEY",),
        "placeholders": ORS_PLACEHOLDERS,
        "method": "GET",
        "url": "https://api.openrouteservice.org/geocode/search?text=Zurich&size=1",
        "header_secret": ("Authorization", "{ORS_API_KEY}"),
    },
    {
        "id": "openchargemap",
        "name": "OpenChargeMap POI (BYOK)",
        "provider_id": "openchargemap",
        "tier": "byok",
        "env_vars": ("OCM_API_KEY",),
        "placeholders": OCM_PLACEHOLDERS,
        "method": "GET",
        "url": "https://api.openchargemap.io/v3/poi?latitude=46.842&longitude=8.634&distance=10&distanceunit=KM&maxresults=1&opendata=true",
        "header_secret": ("X-API-Key", "{OCM_API_KEY}"),
    },
    {
        "id": "serpapi_flights",
        "name": "SerpApi Account Smoke (BYOK)",
        "provider_id": "serpapi_flights",
        "tier": "byok",
        "env_vars": ("SERPAPI_API_KEY",),
        "placeholders": SERPAPI_PLACEHOLDERS,
        "method": "GET",
        "url": "https://serpapi.com/account.json",
        "query_secret": ("api_key", "SERPAPI_API_KEY"),
    },
    {
        "id": "google_maps",
        "name": "Google Maps Hosted MCP (BYOK)",
        "provider_id": "google_maps",
        "tier": "byok",
        "env_vars": ("GOOGLE_MAPS_API_KEY",),
        "placeholders": GOOGLE_MAPS_PLACEHOLDERS,
        "method": "POST",
        "url": "https://mapstools.googleapis.com/mcp",
        "headers": {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        "header_secret": ("X-Goog-Api-Key", "{GOOGLE_MAPS_API_KEY}"),
        "body": MCP_INIT_BODY,
    },
    {
        "id": "here_maps",
        "name": "HERE Geocode (BYOK)",
        "provider_id": "here_maps",
        "tier": "byok",
        "env_vars": ("HERE_API_KEY",),
        "placeholders": HERE_PLACEHOLDERS,
        "method": "GET",
        "url": "https://geocode.search.hereapi.com/v1/geocode?q=Zurich&limit=1",
        "query_secret": ("apiKey", "HERE_API_KEY"),
    },
    {
        "id": "variflight",
        "name": "VariFlight Portal / Proxy (BYOK)",
        "provider_id": "variflight",
        "tier": "byok",
        "env_vars": ("VARIFLIGHT_API_KEY",),
        "placeholders": VARIFLIGHT_PLACEHOLDERS,
        "method": "GET",
        "url": "https://ai.variflight.com",
        "header_secret": ("Authorization", "Bearer {VARIFLIGHT_API_KEY}"),
    },
    {
        "id": "tdx_taiwan",
        "name": "Taiwan TDX OAuth2 Token (BYOK)",
        "provider_id": "tdx_taiwan",
        "tier": "byok",
        "env_vars": ("TDX_CLIENT_ID", "TDX_CLIENT_SECRET"),
        "placeholders": TDX_PLACEHOLDERS,
        "method": "POST",
        "url": "https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token",
        "headers": {"Content-Type": "application/x-www-form-urlencoded"},
        "form_secret": True,
    },
)


def detect_network_mode(env: dict[str, str] | None = None) -> dict[str, Any]:
    """Detect Mainland direct vs proxy mode from standard proxy environment variables."""
    mapping = os.environ if env is None else env
    active_vars: list[str] = []
    for name in PROXY_ENV_NAMES:
        val = str(mapping.get(name) or "").strip()
        if val:
            active_vars.append(name)
    if active_vars:
        return {
            "network_mode": "proxy",
            "network_mode_label": "代理环境",
            "proxy_env_vars": active_vars,
        }
    return {
        "network_mode": "direct_mainland",
        "network_mode_label": "大陆直连",
        "proxy_env_vars": [],
    }


def _collect_secrets(env: dict[str, str]) -> list[str]:
    found: set[str] = set()
    for var_name in ALL_SECRET_ENV_VARS:
        val = str(env.get(var_name) or "").strip()
        if len(val) >= 4:
            found.add(val)
    for var_name in PROXY_ENV_NAMES:
        raw = str(env.get(var_name) or "").strip()
        if not raw:
            continue
        try:
            parsed = urllib.parse.urlsplit(raw)
        except Exception:
            continue
        if "@" in parsed.netloc:
            userinfo = parsed.netloc.rsplit("@", 1)[0]
            if len(userinfo) >= 4:
                found.add(userinfo)
            if ":" in userinfo:
                pwd = userinfo.split(":", 1)[1]
                if len(pwd) >= 4:
                    found.add(pwd)
    return sorted(found, key=len, reverse=True)


def redact_secrets(text: str, secrets: list[str]) -> str:
    """Remove any known secret values (raw or URL-encoded) and sensitive query params."""
    cleaned = str(text or "")
    for secret in secrets:
        if not secret:
            continue
        cleaned = cleaned.replace(secret, "[REDACTED]")
        quoted = urllib.parse.quote(secret, safe="")
        if quoted and quoted != secret:
            cleaned = cleaned.replace(quoted, "[REDACTED]")
    cleaned = _SECRET_QUERY_RE.sub(r"\1=[REDACTED]", cleaned)
    return cleaned


def _append_query_param(url: str, key: str, value: str) -> str:
    parts = urllib.parse.urlsplit(url)
    pairs = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    pairs.append((key, value))
    return urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(pairs), parts.fragment)
    )


def _byok_credentials_ready(spec: dict[str, Any], env: dict[str, str]) -> tuple[bool, dict[str, str]]:
    placeholders = spec.get("placeholders") or frozenset()
    values: dict[str, str] = {}
    for var in spec.get("env_vars") or ():
        val = str(env.get(var) or "").strip()
        if not val or val in placeholders:
            return False, {}
        values[var] = val
    return True, values


def _build_opener_for_url(url: str) -> urllib.request.OpenerDirector:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if host in ("127.0.0.1", "localhost", "::1"):
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def _probe_http_target(
    spec: dict[str, Any],
    *,
    overrides: dict[str, str],
    timeout: float,
    env: dict[str, str],
    secrets: list[str],
) -> dict[str, Any]:
    target_id = str(spec["id"])
    tier = str(spec["tier"])
    base_url = overrides.get(target_id) or str(spec["url"])
    safe_url = redact_secrets(sanitize_url(base_url) or base_url, secrets)

    cred_values: dict[str, str] = {}
    if tier == "byok":
        ready, cred_values = _byok_credentials_ready(spec, env)
        if not ready:
            missing_vars = ", ".join(spec.get("env_vars") or ())
            return {
                "id": target_id,
                "name": spec["name"],
                "provider_id": spec["provider_id"],
                "tier": tier,
                "kind": "http",
                "env_vars": list(spec.get("env_vars") or ()),
                "url": safe_url,
                "status": "skipped_no_key",
                "reachable": False,
                "status_code": None,
                "latency_ms": None,
                "detail": f"Skipped: required env var(s) not configured ({missing_vars}).",
            }

    request_url = base_url
    headers: dict[str, str] = {"User-Agent": USER_AGENT, **dict(spec.get("headers") or {})}
    body: bytes | None = spec.get("body")

    if "query_secret" in spec:
        q_key, env_var = spec["query_secret"]
        request_url = _append_query_param(request_url, q_key, cred_values[env_var])
    if "header_secret" in spec:
        h_key, h_tpl = spec["header_secret"]
        headers[h_key] = h_tpl.format(**cred_values)
    if spec.get("form_secret"):
        body = urllib.parse.urlencode(
            {
                "grant_type": "client_credentials",
                "client_id": cred_values["TDX_CLIENT_ID"],
                "client_secret": cred_values["TDX_CLIENT_SECRET"],
            }
        ).encode("utf-8")

    req = urllib.request.Request(request_url, data=body, method=str(spec.get("method") or "GET"), headers=headers)
    opener = _build_opener_for_url(request_url)

    started = time.monotonic()
    status_code: int | None = None
    status = "connection_error"
    reachable = False
    detail = ""

    try:
        with opener.open(req, timeout=timeout) as resp:
            status_code = int(getattr(resp, "status", resp.getcode()))
            sample = resp.read(256)
            if 200 <= status_code < 400:
                status = "reachable"
                reachable = True
                detail = f"HTTP {status_code} ({len(sample)}B preview read)"
            elif 400 <= status_code < 500:
                status = "http_4xx"
                detail = f"HTTP {status_code}"
            else:
                status = "http_5xx"
                detail = f"HTTP {status_code}"
    except urllib.error.HTTPError as exc:
        status_code = int(exc.code)
        status = "http_4xx" if 400 <= status_code < 500 else "http_5xx"
        detail = f"HTTP {status_code}: {exc.reason}"
    except (TimeoutError, socket.timeout) as exc:
        status = "timeout"
        detail = str(exc) or "request timed out"
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason).lower():
            status = "timeout"
        else:
            status = "connection_error"
        detail = str(reason)
    except OSError as exc:
        status = "timeout" if "timed out" in str(exc).lower() else "connection_error"
        detail = str(exc)

    latency_ms = round((time.monotonic() - started) * 1000.0, 1)
    return {
        "id": target_id,
        "name": spec["name"],
        "provider_id": spec["provider_id"],
        "tier": tier,
        "kind": "http",
        "env_vars": list(spec.get("env_vars") or ()),
        "url": redact_secrets(sanitize_url(request_url) or safe_url, secrets),
        "status": status,
        "reachable": reachable,
        "status_code": status_code,
        "latency_ms": latency_ms,
        "detail": redact_secrets(detail, secrets),
    }


def _probe_flyai_cli(
    *,
    flyai_cmd: str | None,
    timeout: float,
    env: dict[str, str],
    secrets: list[str],
) -> dict[str, Any]:
    path_val = env.get("PATH")
    resolved = None
    if flyai_cmd:
        cand = Path(flyai_cmd)
        if cand.is_file() and os.access(cand, os.X_OK):
            resolved = str(cand)
        else:
            resolved = shutil.which(flyai_cmd, path=path_val)
    else:
        resolved = shutil.which("flyai", path=path_val)

    started = time.monotonic()
    if resolved:
        try:
            proc = subprocess.run(
                [resolved, "--version"],
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            if proc.returncode != 0:
                proc = subprocess.run(
                    [resolved, "--help"],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
            latency_ms = round((time.monotonic() - started) * 1000.0, 1)
            if proc.returncode == 0:
                snippet = (proc.stdout or proc.stderr or "").strip().splitlines()
                first_line = snippet[0][:100] if snippet else "ok"
                return {
                    "id": "flyai_cli",
                    "name": "Local FlyAI CLI",
                    "provider_id": "flyai",
                    "tier": "keyless",
                    "kind": "cli",
                    "env_vars": [],
                    "url": None,
                    "status": "reachable",
                    "reachable": True,
                    "status_code": 0,
                    "latency_ms": latency_ms,
                    "detail": redact_secrets(f"flyai ready ({first_line})", secrets),
                }
            return {
                "id": "flyai_cli",
                "name": "Local FlyAI CLI",
                "provider_id": "flyai",
                "tier": "keyless",
                "kind": "cli",
                "env_vars": [],
                "url": None,
                "status": "cli_error",
                "reachable": False,
                "status_code": proc.returncode,
                "latency_ms": latency_ms,
                "detail": redact_secrets(f"flyai exited {proc.returncode}", secrets),
            }
        except subprocess.TimeoutExpired:
            latency_ms = round((time.monotonic() - started) * 1000.0, 1)
            return {
                "id": "flyai_cli",
                "name": "Local FlyAI CLI",
                "provider_id": "flyai",
                "tier": "keyless",
                "kind": "cli",
                "env_vars": [],
                "url": None,
                "status": "timeout",
                "reachable": False,
                "status_code": None,
                "latency_ms": latency_ms,
                "detail": "flyai CLI probe timed out",
            }

    npx_path = None if flyai_cmd else shutil.which("npx", path=path_val)
    latency_ms = round((time.monotonic() - started) * 1000.0, 1)
    if npx_path:
        return {
            "id": "flyai_cli",
            "name": "Local FlyAI CLI",
            "provider_id": "flyai",
            "tier": "keyless",
            "kind": "cli",
            "env_vars": [],
            "url": None,
            "status": "npx_fallback_ready",
            "reachable": True,
            "status_code": None,
            "latency_ms": latency_ms,
            "detail": "flyai not installed globally; npx is available for on-demand @fly-ai/flyai-cli invocation",
        }
    return {
        "id": "flyai_cli",
        "name": "Local FlyAI CLI",
        "provider_id": "flyai",
        "tier": "keyless",
        "kind": "cli",
        "env_vars": [],
        "url": None,
        "status": "unavailable",
        "reachable": False,
        "status_code": None,
        "latency_ms": latency_ms,
        "detail": "Neither flyai nor npx found on PATH",
    }


def run_smoke_probes(
    *,
    timeout: float = DEFAULT_TIMEOUT_S,
    overrides: dict[str, str] | None = None,
    flyai_cmd: str | None = None,
    skip_byok: bool = False,
    only_ids: set[str] | None = None,
    jobs: int = DEFAULT_JOBS,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Execute opt-in keyless + auto-detected BYOK probes and return structured report dict."""
    if not isinstance(timeout, (int, float)) or math.isnan(timeout) or math.isinf(timeout) or timeout <= 0:
        raise ValueError(f"--timeout must be a positive number; got {timeout!r}")

    eff_env = dict(os.environ if env is None else env)
    eff_overrides = dict(overrides or {})
    secrets = _collect_secrets(eff_env)
    net_info = detect_network_mode(eff_env)

    http_specs: list[dict[str, Any]] = list(KEYLESS_HTTP_SPECS)
    if not skip_byok:
        http_specs.extend(BYOK_HTTP_SPECS)
    if only_ids is not None:
        http_specs = [spec for spec in http_specs if spec["id"] in only_ids]

    include_flyai = only_ids is None or "flyai_cli" in only_ids

    def _run_http(spec: dict[str, Any]) -> dict[str, Any]:
        return _probe_http_target(
            spec,
            overrides=eff_overrides,
            timeout=float(timeout),
            env=eff_env,
            secrets=secrets,
        )

    workers = max(1, min(int(jobs), max(1, len(http_specs))))
    if workers > 1 and len(http_specs) > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_run_http, http_specs))
    else:
        results = [_run_http(spec) for spec in http_specs]

    if include_flyai:
        flyai_result = _probe_flyai_cli(
            flyai_cmd=flyai_cmd,
            timeout=float(timeout),
            env=eff_env,
            secrets=secrets,
        )
        keyless_count = sum(1 for item in results if item["tier"] == "keyless")
        results.insert(keyless_count, flyai_result)

    keyless_items = [item for item in results if item["tier"] == "keyless"]
    byok_items = [item for item in results if item["tier"] == "byok"]
    byok_probed = [item for item in byok_items if item["status"] != "skipped_no_key"]

    summary = {
        "total": len(results),
        "keyless_total": len(keyless_items),
        "keyless_reachable": sum(1 for item in keyless_items if item["reachable"]),
        "byok_total": len(byok_items),
        "byok_configured": len(byok_probed),
        "byok_reachable": sum(1 for item in byok_probed if item["reachable"]),
        "byok_skipped": sum(1 for item in byok_items if item["status"] == "skipped_no_key"),
    }

    return {
        "schema_version": SCHEMA_VERSION,
        "executed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "timeout_s": float(timeout),
        "network_mode": net_info["network_mode"],
        "network_mode_label": net_info["network_mode_label"],
        "proxy_env_vars": net_info["proxy_env_vars"],
        "summary": summary,
        "results": results,
    }


def render_markdown_report(report: dict[str, Any]) -> str:
    """Render a concise Markdown reachability & latency report from structured smoke results."""
    summary = report["summary"]
    proxy_note = ", ".join(report["proxy_env_vars"]) if report["proxy_env_vars"] else "无（未检测到 HTTP(S)/ALL_PROXY）"
    lines: list[str] = [
        "# Travel Master v2 Opt-In Live Connectivity Smoke Report",
        "",
        f"- **Executed At (UTC)**: `{report['executed_at']}`",
        f"- **Network Mode**: **{report['network_mode_label']}** (`{report['network_mode']}`)",
        f"- **Proxy Env Vars Detected**: {proxy_note}",
        f"- **Timeout**: `{report['timeout_s']}s`",
        (
            f"- **Summary**: Keyless `{summary['keyless_reachable']}/{summary['keyless_total']}` reachable · "
            f"BYOK `{summary['byok_reachable']}/{summary['byok_configured']}` reachable "
            f"(`{summary['byok_skipped']}` skipped without key)"
        ),
        "",
        "## Endpoint Reachability & Latency",
        "",
        "| ID | Tier | Provider | Status | HTTP/Exit | Latency (ms) | Detail |",
        "| :--- | :--- | :--- | :--- | :---: | :---: | :--- |",
    ]
    for item in report["results"]:
        code_str = "-" if item["status_code"] is None else str(item["status_code"])
        lat_str = "-" if item["latency_ms"] is None else f"{item['latency_ms']:.1f}"
        detail = str(item.get("detail") or "").replace("|", "\\|")
        lines.append(
            f"| `{item['id']}` | `{item['tier']}` | `{item['provider_id']}` | `{item['status']}` | "
            f"{code_str} | {lat_str} | {detail} |"
        )
    lines.append("")
    return "\n".join(lines)


def _parse_overrides(raw_list: list[str] | None) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for item in raw_list or []:
        if "=" not in item:
            raise ValueError(f"invalid override {item!r}; expected <id>=<url>")
        key, url = item.split("=", 1)
        key = key.strip()
        url = url.strip()
        if not key or not url:
            raise ValueError(f"invalid override {item!r}; expected non-empty <id>=<url>")
        overrides[key] = url
    return overrides


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_S,
        help=f"per-endpoint request timeout in seconds (default: {DEFAULT_TIMEOUT_S})",
    )
    parser.add_argument(
        "--format",
        choices=["json", "markdown", "both"],
        default="markdown",
        help="stdout output format (default: markdown)",
    )
    parser.add_argument("--output-json", help="optional file path to write JSON report")
    parser.add_argument("--output-markdown", help="optional file path to write Markdown report")
    parser.add_argument(
        "--endpoint-override",
        "--override-url",
        dest="endpoint_overrides",
        action="append",
        default=[],
        help="override endpoint URL as <id>=<url> (repeatable; useful for offline loopback tests)",
    )
    parser.add_argument(
        "--flyai-cmd",
        default=None,
        help="override local flyai CLI executable name or path",
    )
    parser.add_argument(
        "--skip-byok",
        action="store_true",
        help="only probe keyless endpoints and omit BYOK entries",
    )
    parser.add_argument(
        "--only",
        default=None,
        help="comma-separated subset of target IDs to probe",
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=DEFAULT_JOBS,
        help=f"parallel probe workers (default: {DEFAULT_JOBS}; use 1 for sequential)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
        overrides = _parse_overrides(args.endpoint_overrides)
        only_ids = (
            {tok.strip() for tok in args.only.split(",") if tok.strip()}
            if args.only
            else None
        )
        report = run_smoke_probes(
            timeout=args.timeout,
            overrides=overrides,
            flyai_cmd=args.flyai_cmd,
            skip_byok=args.skip_byok,
            only_ids=only_ids,
            jobs=args.jobs,
        )
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    json_text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    md_text = render_markdown_report(report)

    if args.output_json:
        out_json = Path(args.output_json)
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json_text, encoding="utf-8")
    if args.output_markdown:
        out_md = Path(args.output_markdown)
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(md_text, encoding="utf-8")

    if args.format == "json":
        sys.stdout.write(json_text)
    elif args.format == "markdown":
        sys.stdout.write(md_text)
    else:
        sys.stdout.write(md_text)
        if not args.output_json:
            sys.stdout.write("\n```json\n" + json_text + "```\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
