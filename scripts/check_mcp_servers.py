#!/usr/bin/env python3
"""Check whether travel-master MCP and CLI dependencies appear to be configured.

Supports tiered regional profiles (`mainland`, `mainland_flights`, `overseas`,
`all`) and deterministic `--trip-request` profile derivation using 100% static
local inspection by default (zero outbound network probes unless `--probe` is
explicitly passed).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import socket
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Iterable

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from amap_keyring import (  # noqa: E402
    AMAP_REGISTER_URL,
    DEFAULT_CACHE as AMAP_DEFAULT_CACHE,
    decrypt_value,
    status as amap_key_status,
)
from provider_registry import PROVIDER_REGISTRY, resolve_provider  # noqa: E402
from trip_bundle_v2 import (  # noqa: E402
    TRAVEL_REGION_MAINLAND,
    TRAVEL_REGION_OVERSEAS,
    derive_travel_regions,
    derive_trip_border_crossing,
    normalize_place,
)


DEFAULT_CODEX_CONFIG = Path.home() / ".codex" / "config.toml"

VARIFLIGHT_REGISTER_URL = "https://ai.variflight.com"
FLYAI_PORTAL_URL = "https://open.fly.ai/"
KIWI_FLIGHTS_MCP_URL = "https://mcp.kiwi.com"
TOMTOM_MAPS_MCP_URL = "https://mcp.tomtom.com/maps"
GOOGLE_MAPS_MCP_URL = "https://mapstools.googleapis.com/mcp"
HERE_MAPS_MCP_URL = "https://hlr.here.ai/mcp"
SERPAPI_MCP_URL = "https://mcp.serpapi.com/mcp"

VALID_PROFILES = ("mainland", "mainland_flights", "overseas", "all")
ACTIVE_PROFILES = ("mainland", "mainland_flights", "overseas", "all")
PROFILE_MILESTONES: dict[str, str] = {
    "mainland": "m1",
    "mainland_flights": "m1",
    "overseas": "m2",
    "all": "m2",
}

PROFILE_MANAGED_SERVERS: dict[str, tuple[str, ...]] = {
    "mainland": ("amap-maps", "12306"),
    "mainland_flights": ("amap-maps", "12306", "variflight"),
    "overseas": ("kiwi-flights", "tomtom-maps", "google-maps", "here-maps", "serpapi"),
    "all": (
        "amap-maps",
        "12306",
        "variflight",
        "kiwi-flights",
        "tomtom-maps",
        "google-maps",
        "here-maps",
        "serpapi",
    ),
}

OVERSEAS_MCP_SERVER_ORDER: tuple[str, ...] = (
    "kiwi-flights",
    "tomtom-maps",
    "google-maps",
    "here-maps",
    "serpapi",
)

FLIGHT_CANDIDATE_TEMPLATES = frozenset(
    {"flight_transit", "flight_rental", "air_rail_mix", "flight", "flights"}
)

AMAP_PLACEHOLDERS = frozenset(
    {
        "",
        "your-amap-key",
        "REPLACE_WITH_AMAP_MAPS_API_KEY_FROM_HTTPS_LBS_AMAP_COM",
    }
)
VARIFLIGHT_PLACEHOLDERS = frozenset(
    {
        "",
        "your-variflight-key",
        "REPLACE_WITH_VARIFLIGHT_API_KEY",
    }
)
TOMTOM_PLACEHOLDERS = frozenset({"", "your-tomtom-key", "REPLACE_WITH_TOMTOM_API_KEY"})
GOOGLE_MAPS_PLACEHOLDERS = frozenset({"", "your-google-maps-key", "REPLACE_WITH_GOOGLE_MAPS_API_KEY"})
HERE_PLACEHOLDERS = frozenset({"", "your-here-key", "REPLACE_WITH_HERE_API_KEY"})
SERPAPI_PLACEHOLDERS = frozenset({"", "your-serpapi-key", "REPLACE_WITH_SERPAPI_API_KEY"})
GEOAPIFY_PLACEHOLDERS = frozenset({"", "your-geoapify-key", "REPLACE_WITH_GEOAPIFY_API_KEY"})
ORS_PLACEHOLDERS = frozenset({"", "your-ors-key", "REPLACE_WITH_ORS_API_KEY"})
OCM_PLACEHOLDERS = frozenset({"", "your-ocm-key", "REPLACE_WITH_OCM_API_KEY"})
TDX_PLACEHOLDERS = frozenset(
    {
        "",
        "your-tdx-client-id",
        "your-tdx-client-secret",
        "REPLACE_WITH_TDX_CLIENT_ID",
        "REPLACE_WITH_TDX_CLIENT_SECRET",
    }
)

ALL_SECRET_ENV_VARS: tuple[str, ...] = (
    "AMAP_MAPS_API_KEY",
    "AMAP_WEB_KEY",
    "VARIFLIGHT_API_KEY",
    "FLYAI_API_KEY",
    "TOMTOM_API_KEY",
    "GOOGLE_MAPS_API_KEY",
    "HERE_API_KEY",
    "GEOAPIFY_API_KEY",
    "ORS_API_KEY",
    "OCM_API_KEY",
    "SERPAPI_API_KEY",
    "TDX_CLIENT_ID",
    "TDX_CLIENT_SECRET",
)

PROXY_ENV_OVERRIDES = {
    "amap-maps": "TRAVEL_MASTER_AMAP_MCP_URL",
    "variflight": "TRAVEL_MASTER_VARIFLIGHT_MCP_URL",
    "kiwi-flights": "TRAVEL_MASTER_KIWI_FLIGHTS_MCP_URL",
    "tomtom-maps": "TRAVEL_MASTER_TOMTOM_MAPS_MCP_URL",
    "google-maps": "TRAVEL_MASTER_GOOGLE_MAPS_MCP_URL",
    "here-maps": "TRAVEL_MASTER_HERE_MAPS_MCP_URL",
    "serpapi": "TRAVEL_MASTER_SERPAPI_MCP_URL",
}

PROXY_ENV_ALIASES: dict[str, tuple[str, ...]] = {
    "kiwi-flights": ("TRAVEL_MASTER_KIWI_MCP_URL",),
    "tomtom-maps": ("TRAVEL_MASTER_TOMTOM_MCP_URL",),
    "google-maps": ("TRAVEL_MASTER_GOOGLE_MCP_URL",),
    "here-maps": ("TRAVEL_MASTER_HERE_MCP_URL",),
    "serpapi": ("TRAVEL_MASTER_SERPAPI_FLIGHTS_MCP_URL",),
}

DEFAULT_PROBE_TIMEOUT_S = 4.0

SENSITIVE_URL_QUERY_KEYS = frozenset(
    {
        "key",
        "api_key",
        "apikey",
        "api-key",
        "token",
        "access_token",
        "secret",
        "client_secret",
        "auth",
        "authorization",
        "password",
    }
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
            "clientInfo": {"name": "travel-master-mcp-probe", "version": "2.0"},
        },
    },
    separators=(",", ":"),
).encode("utf-8")


def sanitize_url(url: str | None) -> str | None:
    """Strip userinfo and redact sensitive query parameter values from a URL."""
    if not url:
        return url
    try:
        parts = urllib.parse.urlsplit(str(url))
    except Exception:
        return str(url)
    netloc = parts.netloc
    if "@" in netloc:
        netloc = "[REDACTED]@" + netloc.rsplit("@", 1)[1]
    if parts.query:
        redacted_pairs: list[tuple[str, str]] = []
        for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True):
            if k.strip().lower() in SENSITIVE_URL_QUERY_KEYS and v:
                redacted_pairs.append((k, "REDACTED"))
            else:
                redacted_pairs.append((k, v))
        query = urllib.parse.urlencode(redacted_pairs)
    else:
        query = parts.query
    return urllib.parse.urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))


def redact_secrets(text: str, secrets: Iterable[str] = ()) -> str:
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


def build_http_opener(url: str) -> urllib.request.OpenerDirector:
    """Build a urllib opener that bypasses ambient HTTP proxies for loopback targets."""
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if host in ("127.0.0.1", "localhost", "::1"):
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def proxy_url_env_var(server_name: str) -> str:
    if server_name in PROXY_ENV_OVERRIDES:
        return PROXY_ENV_OVERRIDES[server_name]
    token = re.sub(r"[^A-Za-z0-9]+", "_", server_name).strip("_").upper()
    return f"TRAVEL_MASTER_{token}_MCP_URL"


def proxy_url_from_env(server_name: str) -> str | None:
    primary = os.environ.get(proxy_url_env_var(server_name))
    if primary and primary.strip():
        return primary.strip()
    for alias_var in PROXY_ENV_ALIASES.get(server_name, ()):
        val = os.environ.get(alias_var)
        if val and val.strip():
            return val.strip()
    return None


def build_overseas_mcp_config(
    server_name: str,
    *,
    api_key: str | None = None,
    proxy_url: str | None = None,
    use_placeholders: bool = False,
) -> dict[str, Any] | None:
    """Build a canonical Codex/MCP server config dict for an overseas MCP server."""
    if proxy_url:
        return {"url": proxy_url}
    if server_name == "kiwi-flights":
        return {"url": KIWI_FLIGHTS_MCP_URL}
    if server_name == "tomtom-maps":
        key = api_key or ("your-tomtom-key" if use_placeholders else None)
        if not key:
            return None
        return {
            "command": "npx",
            "args": ["-y", "@tomtom-org/tomtom-mcp"],
            "env": {"TOMTOM_API_KEY": key},
        }
    if server_name == "google-maps":
        key = api_key or ("your-google-maps-key" if use_placeholders else None)
        if not key:
            return None
        return {
            "url": GOOGLE_MAPS_MCP_URL,
            "http_headers": {"X-Goog-Api-Key": key},
        }
    if server_name == "here-maps":
        key = api_key or ("your-here-key" if use_placeholders else None)
        if not key:
            return None
        return {
            "url": HERE_MAPS_MCP_URL,
            "http_headers": {"Authorization": f"Bearer {key}"},
        }
    if server_name == "serpapi":
        key = api_key or ("your-serpapi-key" if use_placeholders else None)
        if not key:
            return None
        return {
            "url": SERPAPI_MCP_URL,
            "http_headers": {"Authorization": f"Bearer {key}"},
        }
    return None


def _overseas_mcp_suggested_config(server_name: str) -> dict[str, Any]:
    return (
        build_overseas_mcp_config(
            server_name,
            proxy_url=sanitize_url(proxy_url_from_env(server_name)),
            use_placeholders=True,
        )
        or {}
    )


def _amap_suggested_config() -> dict[str, Any]:
    proxy_url = sanitize_url(os.environ.get("TRAVEL_MASTER_AMAP_MCP_URL"))
    if proxy_url:
        return {"url": proxy_url}
    return {
        "command": "npx",
        "args": ["-y", "@amap/amap-maps-mcp-server"],
        "env": {"AMAP_MAPS_API_KEY": "your-amap-key"},
    }


def _variflight_suggested_config() -> dict[str, Any]:
    proxy_url = sanitize_url(os.environ.get("TRAVEL_MASTER_VARIFLIGHT_MCP_URL"))
    if proxy_url:
        return {"url": proxy_url}
    return {
        "command": "npx",
        "args": ["-y", "@variflight-ai/variflight-mcp"],
        "env": {"VARIFLIGHT_API_KEY": "your-variflight-key"},
    }


DEPENDENCIES: dict[str, dict[str, Any]] = {
    "amap-maps": {
        "provider_id": "amap",
        "kind": "mcp",
        "aliases": ["amap-maps", "amap-mcp", "@amap/amap-maps-mcp-server", "mcp.amap.com"],
        "env_any": ["AMAP_MAPS_API_KEY", "AMAP_WEB_KEY"],
        "placeholders": AMAP_PLACEHOLDERS,
        "purpose": "Amap geocoding, routes, weather, hotels, gas stations, charging stations",
    },
    "12306": {
        "provider_id": "12306",
        "kind": "mcp",
        "aliases": [
            "12306",
            "12306-mcp",
            "12306_mcp",
            "mcp-server-12306",
            "drfccv/mcp-server-12306",
            "github.com/drfccv/mcp-server-12306",
        ],
        "env_any": [],
        "placeholders": frozenset(),
        "purpose": "High-speed-rail train, ticket, seat, and transfer queries",
        "snippet": {"command": "uvx", "args": ["--with", "mcp<2", "mcp-server-12306"]},
    },
}

VARIFLIGHT_DEPENDENCY: dict[str, Any] = {
    "name": "variflight",
    "provider_id": "variflight",
    "kind": "mcp",
    "aliases": [
        "variflight",
        "variflight-mcp",
        "@variflight-ai/variflight-mcp",
        "ai.variflight.com",
    ],
    "env_any": ["VARIFLIGHT_API_KEY"],
    "placeholders": VARIFLIGHT_PLACEHOLDERS,
    "purpose": "Optional BYOK domestic/international flight schedules, fares, terminals, and on-time rates (VariFlight)",
    "upstream_url": VARIFLIGHT_REGISTER_URL,
}

OVERSEAS_MCP_DEPENDENCIES: dict[str, dict[str, Any]] = {
    "kiwi-flights": {
        "name": "kiwi-flights",
        "provider_id": "kiwi_flights",
        "kind": "mcp",
        "slot": "overseas_flights",
        "keyless_supported": True,
        "default_url": KIWI_FLIGHTS_MCP_URL,
        "aliases": ("kiwi-flights", "kiwi_flights", "kiwi", "mcp.kiwi.com"),
        "env_any": [],
        "header_keys": (),
        "placeholders": frozenset(),
        "purpose": "Keyless official Kiwi.com remote MCP for overseas and cross-border flight search",
        "upstream_url": KIWI_FLIGHTS_MCP_URL,
    },
    "tomtom-maps": {
        "name": "tomtom-maps",
        "provider_id": "tomtom_maps",
        "kind": "mcp",
        "slot": "overseas_maps",
        "keyless_supported": False,
        "default_url": TOMTOM_MAPS_MCP_URL,
        "aliases": ("tomtom-maps", "tomtom_maps", "@tomtom-org/tomtom-mcp", "mcp.tomtom.com"),
        "env_any": ["TOMTOM_API_KEY"],
        "header_keys": ("tomtom-api-key", "x-api-key", "authorization"),
        "placeholders": TOMTOM_PLACEHOLDERS,
        "purpose": "No-card primary overseas maps, routing, toll-section flags, POI, and EV charging MCP (TomTom)",
        "upstream_url": "https://developer.tomtom.com/",
    },
    "google-maps": {
        "name": "google-maps",
        "provider_id": "google_maps",
        "kind": "mcp",
        "slot": "overseas_maps",
        "keyless_supported": False,
        "default_url": GOOGLE_MAPS_MCP_URL,
        "aliases": ("google-maps", "google_maps", "mapstools.googleapis.com"),
        "env_any": ["GOOGLE_MAPS_API_KEY"],
        "header_keys": ("x-goog-api-key", "authorization"),
        "placeholders": GOOGLE_MAPS_PLACEHOLDERS,
        "purpose": "Optional official Google Maps Experience MCP (hosted HTTP; bypass driving/walking in KR)",
        "upstream_url": "https://developers.google.com/maps/ai/grounding-lite",
    },
    "here-maps": {
        "name": "here-maps",
        "provider_id": "here_maps",
        "kind": "mcp",
        "slot": "overseas_maps",
        "keyless_supported": False,
        "default_url": HERE_MAPS_MCP_URL,
        "aliases": ("here-maps", "here_maps", "hlr.here.ai"),
        "env_any": ["HERE_API_KEY"],
        "header_keys": ("authorization", "x-api-key", "apikey"),
        "placeholders": HERE_PLACEHOLDERS,
        "purpose": "Optional HERE Location Reasoning MCP for overseas routing, multi-currency tolls, transit, and EV",
        "upstream_url": "https://www.here.com/",
    },
    "serpapi": {
        "name": "serpapi",
        "provider_id": "serpapi_flights",
        "kind": "mcp",
        "slot": "overseas_flights",
        "keyless_supported": False,
        "default_url": SERPAPI_MCP_URL,
        "aliases": ("serpapi", "serpapi-flights", "serpapi_flights", "mcp.serpapi.com"),
        "env_any": ["SERPAPI_API_KEY"],
        "header_keys": ("authorization", "x-api-key"),
        "placeholders": SERPAPI_PLACEHOLDERS,
        "purpose": "Optional BYOK SerpApi Google Flights MCP (250 free queries/month, no card)",
        "upstream_url": "https://serpapi.com/google-flights-api",
    },
}

OVERSEAS_HTTP_DEPENDENCIES: dict[str, dict[str, Any]] = {
    "geoapify": {
        "name": "geoapify",
        "provider_id": "geoapify",
        "kind": "http_api",
        "slot": "overseas_maps",
        "env_all": ["GEOAPIFY_API_KEY"],
        "placeholders": GEOAPIFY_PLACEHOLDERS,
        "script": "scripts/overseas_maps.py",
        "purpose": "No-card HTTP fallback for overseas geocoding, routing, and POI search (Geoapify)",
        "upstream_url": "https://www.geoapify.com/",
    },
    "openrouteservice": {
        "name": "openrouteservice",
        "provider_id": "openrouteservice",
        "kind": "http_api",
        "slot": "overseas_maps",
        "env_all": ["ORS_API_KEY"],
        "placeholders": ORS_PLACEHOLDERS,
        "script": "scripts/overseas_maps.py",
        "purpose": "No-card HTTP fallback for overseas driving routes with tollways metadata (OpenRouteService)",
        "upstream_url": "https://openrouteservice.org/",
    },
    "openchargemap": {
        "name": "openchargemap",
        "provider_id": "openchargemap",
        "kind": "http_api",
        "slot": "overseas_maps",
        "env_all": ["OCM_API_KEY"],
        "placeholders": OCM_PLACEHOLDERS,
        "script": "scripts/overseas_maps.py",
        "purpose": "Optional global EV charging POI enhancement (OpenChargeMap CC BY 4.0)",
        "upstream_url": "https://openchargemap.org/",
    },
    "tdx_taiwan": {
        "name": "tdx_taiwan",
        "provider_id": "tdx_taiwan",
        "kind": "http_api",
        "slot": "overseas_transit",
        "env_all": ["TDX_CLIENT_ID", "TDX_CLIENT_SECRET"],
        "placeholders": TDX_PLACEHOLDERS,
        "script": "scripts/overseas_transit.py",
        "purpose": "Optional Taiwan TRA/THSR timetable and fare enhancement (TDX OAuth2)",
        "upstream_url": "https://tdx.transportdata.tw/",
    },
}


def candidate_config_paths(client: str = "codex", codex_config: Path | None = None) -> list[Path]:
    home = Path.home()
    cwd = Path.cwd()
    codex_path = codex_config or DEFAULT_CODEX_CONFIG
    if client == "codex":
        return [codex_path]
    json_paths = [
        cwd / ".mcp.json",
        cwd / ".cursor" / "mcp.json",
        cwd / ".vscode" / "mcp.json",
        home / ".cursor" / "mcp.json",
        home / ".config" / "opencode" / "opencode.json",
        home / ".claude.json",
        home / ".config" / "claude" / "claude_desktop_config.json",
    ]
    if client == "json":
        return json_paths
    return [
        cwd / ".mcp.json",
        cwd / ".cursor" / "mcp.json",
        cwd / ".vscode" / "mcp.json",
        codex_path,
        home / ".cursor" / "mcp.json",
        home / ".config" / "opencode" / "opencode.json",
        home / ".claude.json",
        home / ".config" / "claude" / "claude_desktop_config.json",
    ]


def read_configs(client: str = "codex", codex_config: Path | None = None) -> list[dict[str, str]]:
    configs = []
    for path in candidate_config_paths(client, codex_config):
        try:
            if path.exists() and path.is_file():
                configs.append({"path": str(path), "text": path.read_text(encoding="utf-8", errors="replace")})
        except OSError:
            continue
    return configs


def _all_servers_from_json(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    candidates = [
        data.get("mcpServers"),
        (data.get("mcp") or {}).get("servers") if isinstance(data.get("mcp"), dict) else None,
        data.get("servers"),
    ]
    for servers in candidates:
        if isinstance(servers, dict):
            for name, cfg in servers.items():
                if isinstance(cfg, dict):
                    merged[str(name)] = cfg
    return merged


def _all_servers_from_toml(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    servers = data.get("mcp_servers")
    if isinstance(servers, dict):
        return {str(name): cfg for name, cfg in servers.items() if isinstance(cfg, dict)}
    return {}


def all_servers_from_text(path: str, text: str) -> dict[str, dict[str, Any]]:
    if path.endswith((".json", ".jsonc")):
        return _all_servers_from_json(json.loads(text))
    if path.endswith(".toml"):
        return _all_servers_from_toml(tomllib.loads(text))
    return {}


def server_config_from_json(data: dict[str, Any], name: str) -> dict[str, Any] | None:
    candidates = [
        data.get("mcpServers"),
        (data.get("mcp") or {}).get("servers") if isinstance(data.get("mcp"), dict) else None,
        data.get("servers"),
    ]
    for servers in candidates:
        if isinstance(servers, dict) and isinstance(servers.get(name), dict):
            return servers[name]
    return None


def server_config_from_toml(data: dict[str, Any], name: str) -> dict[str, Any] | None:
    servers = data.get("mcp_servers")
    if isinstance(servers, dict) and isinstance(servers.get(name), dict):
        return servers[name]
    return None


def server_config_from_text(path: str, text: str, name: str) -> dict[str, Any] | None:
    if path.endswith((".json", ".jsonc")):
        return server_config_from_json(json.loads(text), name)
    if path.endswith(".toml"):
        return server_config_from_toml(tomllib.loads(text), name)
    return None


def server_configs_from_configs(
    configs: list[dict[str, str]],
    name: str,
    *,
    aliases: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    found = []
    lookup_names = (name, *aliases)
    for item in configs:
        try:
            for lookup in lookup_names:
                config = server_config_from_text(item["path"], item["text"], lookup)
                if config:
                    found.append(config)
                    break
        except Exception:
            continue
    return found


def _strip_bearer_prefix(value: str) -> str:
    stripped = value.strip()
    if stripped.lower().startswith("bearer "):
        return stripped[7:].strip()
    return stripped


def server_config_has_key(
    configs: list[dict[str, Any]],
    env_keys: list[str],
    placeholders: frozenset[str],
    *,
    header_keys: tuple[str, ...] = (),
) -> bool:
    header_targets = {k.lower() for k in header_keys}
    for config in configs:
        env = config.get("env")
        if isinstance(env, dict):
            for env_key in env_keys:
                val = env.get(env_key)
                if val and str(val).strip() not in placeholders:
                    return True
        if header_targets:
            http_headers = config.get("http_headers")
            if isinstance(http_headers, dict):
                for h_key, h_val in http_headers.items():
                    if str(h_key).strip().lower() in header_targets and h_val:
                        cleaned = _strip_bearer_prefix(str(h_val))
                        if cleaned and cleaned not in placeholders:
                            return True
            env_headers = config.get("env_http_headers")
            if isinstance(env_headers, dict):
                for h_key, env_name in env_headers.items():
                    if str(h_key).strip().lower() in header_targets and env_name:
                        val = os.environ.get(str(env_name))
                        if val and val.strip() not in placeholders:
                            return True
            bearer_env = config.get("bearer_token_env_var")
            if bearer_env:
                val = os.environ.get(str(bearer_env))
                if val and val.strip() not in placeholders:
                    return True
    return False


def _server_entry_is_blacklisted(srv_name: str, srv_cfg: dict[str, Any]) -> bool:
    candidates = [srv_name]
    if srv_cfg.get("url"):
        candidates.append(str(srv_cfg["url"]))
    if srv_cfg.get("command"):
        candidates.append(str(srv_cfg["command"]))
    args = srv_cfg.get("args")
    if isinstance(args, list):
        candidates.extend(str(a) for a in args)
    return any(resolve_provider(token)["status"] == "blacklisted" for token in candidates)


def _match_non_blacklisted_servers(
    configs: list[dict[str, str]],
    server_name: str,
    aliases: tuple[str, ...],
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Find non-blacklisted server entries matching server_name or aliases across configs."""
    matched_configs: list[dict[str, Any]] = []
    matched_paths: list[str] = []
    matched_aliases: list[str] = []
    alias_lowers = [a.lower() for a in (server_name, *aliases)]

    for item in configs:
        try:
            servers = all_servers_from_text(item["path"], item["text"])
        except Exception:
            continue
        file_matched = False
        for srv_name, srv_cfg in servers.items():
            if _server_entry_is_blacklisted(srv_name, srv_cfg):
                continue
            haystack_parts = [srv_name]
            if srv_cfg.get("url"):
                haystack_parts.append(str(srv_cfg["url"]))
            if srv_cfg.get("command"):
                haystack_parts.append(str(srv_cfg["command"]))
            args = srv_cfg.get("args")
            if isinstance(args, list):
                haystack_parts.extend(str(a) for a in args)
            haystack = " ".join(haystack_parts).lower()

            hit = False
            for alias in alias_lowers:
                if srv_name.lower() == alias or alias in haystack:
                    hit = True
                    if alias not in matched_aliases:
                        matched_aliases.append(alias)
            if hit:
                matched_configs.append(srv_cfg)
                file_matched = True
        if file_matched and item["path"] not in matched_paths:
            matched_paths.append(item["path"])
    return matched_configs, matched_paths, matched_aliases


def amap_config_has_key(configs: list[dict[str, Any]]) -> bool:
    return server_config_has_key(configs, ["AMAP_MAPS_API_KEY", "AMAP_WEB_KEY"], AMAP_PLACEHOLDERS)


def command_status(configs: list[dict[str, Any]]) -> dict[str, Any]:
    for config in configs:
        command = config.get("command")
        if command:
            command_text = str(command)
            return {
                "command": command_text,
                "available": shutil.which(command_text) is not None,
            }
    return {"command": None, "available": None}


def server_proxy_url_from_configs(
    configs: list[dict[str, str]],
    server_name: str,
    *,
    aliases: tuple[str, ...] = (),
) -> str | None:
    lookup_names = (server_name, *aliases)
    for item in configs:
        path = item["path"]
        text = item["text"]
        try:
            if path.endswith((".json", ".jsonc")):
                parsed = json.loads(text)
                for lookup in lookup_names:
                    config = server_config_from_json(parsed, lookup)
                    if config and config.get("url"):
                        return str(config["url"])
            elif path.endswith(".toml"):
                data = tomllib.loads(text)
                servers = data.get("mcp_servers") or {}
                if isinstance(servers, dict):
                    for lookup in lookup_names:
                        config = servers.get(lookup)
                        if isinstance(config, dict) and config.get("url"):
                            return str(config["url"])
        except Exception:
            continue
    return None


def amap_proxy_url_from_configs(configs: list[dict[str, str]]) -> str | None:
    return server_proxy_url_from_configs(configs, "amap-maps")


def amap_source(env_present: list[str], bundled_amap: dict[str, Any], proxy_url: str | None, config_has_key: bool) -> str:
    if proxy_url:
        return "proxy"
    if config_has_key:
        return "config"
    if env_present:
        return "environment"
    if bundled_amap["usable"]:
        return "bundled_encrypted_cache"
    return "missing"


def detect_blacklisted_servers(configs: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Inspect parsed MCP server definitions against PROVIDER_REGISTRY blacklist."""
    findings: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in configs:
        try:
            servers = all_servers_from_text(item["path"], item["text"])
        except Exception:
            continue
        for srv_name, srv_cfg in servers.items():
            candidates = [srv_name]
            if srv_cfg.get("url"):
                candidates.append(str(srv_cfg["url"]))
            if srv_cfg.get("command"):
                candidates.append(str(srv_cfg["command"]))
            args = srv_cfg.get("args")
            if isinstance(args, list):
                candidates.extend(str(a) for a in args)
            for token in candidates:
                resolved = resolve_provider(token)
                if resolved["status"] == "blacklisted":
                    pid = str(resolved["provider_id"])
                    key = (item["path"], srv_name, pid)
                    if key not in seen:
                        seen.add(key)
                        findings.append(
                            {
                                "server_name": srv_name,
                                "config_path": item["path"],
                                "provider_id": pid,
                                "reason": resolved["reason"],
                            }
                        )
                    break
    return findings


def _load_trip_request_data(trip_request: str | Path | dict[str, Any]) -> dict[str, Any]:
    if isinstance(trip_request, dict):
        return trip_request
    path_str = str(trip_request)
    if path_str == "-":
        data = json.load(sys.stdin)
    else:
        path = Path(path_str)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"trip request file not found: {path}")
        data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("trip request JSON must be an object")
    return data


def _extract_flight_signals(raw: dict[str, Any], trip: dict[str, Any]) -> list[str]:
    signals: list[str] = []
    prefs = trip.get("preferences") if isinstance(trip.get("preferences"), dict) else {}
    compare_modes = prefs.get("compare_modes")
    if isinstance(compare_modes, list):
        for mode in compare_modes:
            token = str(mode or "").strip().lower()
            if token in FLIGHT_CANDIDATE_TEMPLATES:
                signals.append(f"compare_modes:{token}")
    if prefs.get("include_flights") is True:
        signals.append("preferences.include_flights")

    options = raw.get("transport_options")
    if isinstance(options, list):
        for opt in options:
            if not isinstance(opt, dict):
                continue
            if str(opt.get("applicability") or "applicable").strip().lower() == "not_applicable":
                continue
            tmpl = str(opt.get("template") or "").strip().lower()
            if tmpl in FLIGHT_CANDIDATE_TEMPLATES:
                signals.append(f"transport_options:{opt.get('id') or tmpl}")
            legs = opt.get("legs")
            if isinstance(legs, list):
                for leg in legs:
                    if isinstance(leg, dict) and str(leg.get("mode") or "").strip().lower() == "flight":
                        signals.append(f"leg_mode:flight:{leg.get('id') or 'leg'}")

    tickets = raw.get("tickets")
    if isinstance(tickets, list):
        for ticket in tickets:
            if isinstance(ticket, dict) and str(ticket.get("transport_type") or "").strip().lower() == "flight":
                signals.append(f"ticket:flight:{ticket.get('id') or 'ticket'}")

    return list(dict.fromkeys(signals))


def derive_profile_from_trip_request(raw: dict[str, Any]) -> dict[str, Any]:
    """Deterministically derive MCP profile from a v1 or v2 trip request / Trip Bundle."""
    if not isinstance(raw, dict):
        raise ValueError("trip request must be a JSON object")
    trip = raw.get("trip") if isinstance(raw.get("trip"), dict) else raw

    # 1. Derive Travel Regions & Border Crossing
    travel_regions: list[str] = []
    raw_regions = trip.get("travel_regions")
    if isinstance(raw_regions, list) and raw_regions:
        seen = {str(r).strip().lower() for r in raw_regions if str(r).strip()}
        for reg in (TRAVEL_REGION_MAINLAND, TRAVEL_REGION_OVERSEAS):
            if reg in seen:
                travel_regions.append(reg)

    places_for_derivation: list[dict[str, Any]] = []
    origin_obj: dict[str, Any] | None = None
    dest_objs: list[dict[str, Any]] = []
    return_to_present = "return_to" in trip
    return_to_obj: dict[str, Any] | None = None

    raw_origin = trip.get("origin")
    if isinstance(raw_origin, dict) and raw_origin.get("jurisdiction"):
        origin_obj = normalize_place(raw_origin, default_timezone="UTC")
        places_for_derivation.append(origin_obj)
    elif isinstance(raw_origin, str) and raw_origin.strip():
        origin_obj = normalize_place(raw_origin, default_jurisdiction="CN", default_timezone="Asia/Shanghai")
        places_for_derivation.append(origin_obj)

    raw_dests = trip.get("destinations")
    if isinstance(raw_dests, list):
        for item in raw_dests:
            if isinstance(item, dict) and item.get("jurisdiction"):
                p = normalize_place(item, default_timezone="UTC")
                dest_objs.append(p)
                places_for_derivation.append(p)
            elif isinstance(item, str) and item.strip():
                p = normalize_place(item, default_jurisdiction="CN", default_timezone="Asia/Shanghai")
                dest_objs.append(p)
                places_for_derivation.append(p)
    if return_to_present:
        raw_ret = trip.get("return_to")
        if isinstance(raw_ret, dict) and raw_ret.get("jurisdiction"):
            return_to_obj = normalize_place(raw_ret, default_timezone="UTC")
            places_for_derivation.append(return_to_obj)
        elif isinstance(raw_ret, str) and raw_ret.strip():
            return_to_obj = normalize_place(raw_ret, default_jurisdiction="CN", default_timezone="Asia/Shanghai")
            places_for_derivation.append(return_to_obj)

    if not travel_regions:
        if places_for_derivation:
            travel_regions = derive_travel_regions(places_for_derivation)
        else:
            travel_regions = [TRAVEL_REGION_MAINLAND]

    raw_bc = trip.get("border_crossing")
    if isinstance(raw_bc, dict) and raw_bc.get("type"):
        border_crossing_type = str(raw_bc["type"]).strip().lower()
    elif origin_obj and dest_objs:
        bc_kwargs: dict[str, Any] = {}
        if return_to_present:
            bc_kwargs["return_to"] = return_to_obj
        border_crossing_type = derive_trip_border_crossing(origin_obj, dest_objs, **bc_kwargs)["type"]
    else:
        border_crossing_type = "none"

    flight_signals = _extract_flight_signals(raw, trip)
    has_flights = bool(flight_signals)

    has_mainland = TRAVEL_REGION_MAINLAND in travel_regions
    has_overseas = TRAVEL_REGION_OVERSEAS in travel_regions

    if has_mainland and has_overseas:
        derived = "all"
        reason = "Trip spans both mainland_china and overseas Travel Regions; derived profile is 'all'."
    elif has_overseas:
        derived = "overseas"
        reason = "Trip Travel Region is overseas; derived profile is 'overseas'."
    elif has_flights:
        derived = "mainland_flights"
        reason = "Trip is pure mainland_china with domestic flight candidate templates/legs; derived profile is 'mainland_flights'."
    else:
        derived = "mainland"
        reason = "Trip is pure mainland_china without flight candidates; derived profile is 'mainland'."

    return {
        "profile": derived,
        "travel_regions": travel_regions,
        "border_crossing_type": border_crossing_type,
        "flight_candidate_detected": has_flights,
        "flight_signals": flight_signals,
        "reason": reason,
    }


def resolve_profile(
    profile: str | None = None,
    trip_request: str | Path | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve effective MCP profile from explicit --profile, --trip-request, or zero-arg default."""
    if profile is not None and profile not in VALID_PROFILES:
        raise ValueError(f"invalid profile {profile!r}; expected one of {VALID_PROFILES}")

    derivation: dict[str, Any] | None = None
    if trip_request is not None:
        raw = _load_trip_request_data(trip_request)
        derivation = derive_profile_from_trip_request(raw)
        if not isinstance(trip_request, dict):
            derivation["source_path"] = str(trip_request)

    if profile is not None:
        effective = profile
        source = "cli"
    elif derivation is not None:
        effective = derivation["profile"]
        source = "trip_request"
    else:
        effective = "mainland"
        source = "default"

    milestone = PROFILE_MILESTONES.get(effective, "m2")

    return {
        "profile": effective,
        "profile_source": source,
        "profile_status": "active",
        "profile_activated": True,
        "profile_milestone": milestone,
        "placeholder_notice": None,
        "trip_request": derivation,
    }


def check_flyai_cli(*, required: bool = False) -> dict[str, Any]:
    """Statically inspect local FlyAI CLI availability (`flyai` or `npx` fallback).

    FlyAI is a local CLI tool and is NEVER written as a Codex TOML MCP server section.
    """
    flyai_bin = shutil.which("flyai")
    npx_bin = shutil.which("npx")
    optional_env_present = [key for key in ("FLYAI_API_KEY",) if os.environ.get(key)]

    if flyai_bin:
        available = True
        invocation_mode = "direct_cli"
        command_info: dict[str, Any] = {
            "command": "flyai",
            "available": True,
            "flyai_available": True,
            "npx_available": npx_bin is not None,
        }
        status = "ready"
        guidance = "Fliggy FlyAI CLI is ready via local `flyai` (keyless mode supported)."
    elif npx_bin:
        available = True
        invocation_mode = "npx_fallback"
        command_info = {
            "command": "npx",
            "available": True,
            "flyai_available": False,
            "npx_available": True,
        }
        status = "ready"
        guidance = "Fliggy FlyAI CLI can run via `npx -y @fly-ai/flyai-cli` (keyless mode supported)."
    else:
        available = False
        invocation_mode = "unavailable"
        command_info = {
            "command": "flyai",
            "available": False,
            "flyai_available": False,
            "npx_available": False,
        }
        status = "missing_cli"
        guidance = (
            "Neither `flyai` nor `npx` was found on PATH. Install `@fly-ai/flyai-cli` (or Node/npx), "
            "configure optional VariFlight BYOK, or fall back to Trip.com offline snapshots (`scripts/tripcom_scraper.py`)."
        )

    reg = PROVIDER_REGISTRY["flyai"]
    return {
        "name": "flyai",
        "provider_id": "flyai",
        "kind": "cli",
        "required": required,
        "codex_toml_managed": False,
        "available": available,
        "ready_hint": available,
        "status": status,
        "invocation_mode": invocation_mode,
        "command": command_info,
        "optional_env_present": optional_env_present,
        "keyless_supported": True,
        "regions": list(reg["regions"]),
        "capabilities": list(reg["capabilities"]),
        "attribution_required": reg["attribution_required"],
        "purpose": "Keyless Fliggy FlyAI CLI for domestic and cross-border flight search (CLI tool; never written to Codex TOML)",
        "upstream_url": FLYAI_PORTAL_URL,
        "suggested_install": "npm i -g @fly-ai/flyai-cli (or npx -y @fly-ai/flyai-cli)",
        "guidance": guidance,
    }


def check_variflight_mcp(configs: list[dict[str, str]], all_text: str) -> dict[str, Any]:
    """Statically inspect optional VariFlight BYOK MCP configuration/credentials."""
    meta = VARIFLIGHT_DEPENDENCY
    parsed_configs = server_configs_from_configs(configs, "variflight", aliases=("variflight-mcp",))
    matched_aliases = [alias for alias in meta["aliases"] if alias.lower() in all_text]
    matched_paths = [
        item["path"]
        for item in configs
        if any(alias.lower() in item["text"].lower() for alias in meta["aliases"])
    ]
    env_present = [key for key in meta["env_any"] if os.environ.get(key)]
    config_has_key = server_config_has_key(parsed_configs, meta["env_any"], meta["placeholders"])
    proxy_url = os.environ.get(proxy_url_env_var("variflight")) or server_proxy_url_from_configs(
        configs, "variflight", aliases=("variflight-mcp",)
    )
    configured = bool(parsed_configs) or bool(matched_aliases)
    command = command_status(parsed_configs)
    command_ready = command["available"] is not False
    has_credentials = bool(proxy_url) or config_has_key or bool(env_present)

    if proxy_url:
        key_source = "proxy"
    elif config_has_key:
        key_source = "config"
    elif env_present:
        key_source = "environment"
    else:
        key_source = "missing"

    ready = configured and has_credentials and command_ready
    if ready:
        status = "ready"
        guidance = f"Optional VariFlight MCP is ready (source: {key_source})."
    elif configured and not command_ready:
        status = "configured_unready"
        guidance = (
            f"VariFlight MCP is configured but command {command['command']!r} is missing on PATH. "
            "Continue with FlyAI CLI or Trip.com offline snapshots."
        )
    elif configured and not has_credentials:
        status = "configured_missing_key"
        guidance = (
            "VariFlight MCP entry found without a valid VARIFLIGHT_API_KEY or proxy URL. "
            "Optional; continue with FlyAI CLI or Trip.com offline snapshots."
        )
    elif has_credentials:
        status = "env_ready_unconfigured"
        guidance = (
            f"Optional VariFlight credential detected ({key_source}) but not yet written to Codex config. "
            "Run `python scripts/configure_mcp.py --profile mainland_flights --json` to add it, "
            "or continue with FlyAI CLI / Trip.com offline snapshots."
        )
    else:
        status = "optional_degraded"
        guidance = (
            "Optional BYOK VariFlight API key is not configured (no VARIFLIGHT_API_KEY or "
            "TRAVEL_MASTER_VARIFLIGHT_MCP_URL). Domestic flight planning remains unblocked via "
            "keyless Fliggy FlyAI CLI or Trip.com offline snapshots (`scripts/tripcom_scraper.py`)."
        )

    reg = PROVIDER_REGISTRY["variflight"]
    return {
        "name": "variflight",
        "provider_id": "variflight",
        "kind": "mcp",
        "required": False,
        "codex_toml_managed": True,
        "configured": configured,
        "ready_hint": ready,
        "credentials_available": has_credentials,
        "status": status,
        "command": command,
        "matched_aliases": matched_aliases,
        "matched_config_paths": matched_paths,
        "env_present": env_present,
        "key_source": key_source,
        "proxy_url": sanitize_url(proxy_url),
        "regions": list(reg["regions"]),
        "capabilities": list(reg["capabilities"]),
        "attribution_required": reg["attribution_required"],
        "purpose": meta["purpose"],
        "upstream_url": meta["upstream_url"],
        "suggested_config": _variflight_suggested_config(),
        "guidance": guidance,
    }


def resolve_variflight_credentials() -> tuple[str | None, str | None, str]:
    """Resolve optional VariFlight credentials strictly from env vars (never repo cache)."""
    proxy_url = os.environ.get(proxy_url_env_var("variflight"))
    if proxy_url:
        return None, proxy_url, "proxy"
    api_key = os.environ.get("VARIFLIGHT_API_KEY")
    if api_key and api_key.strip() not in VARIFLIGHT_PLACEHOLDERS:
        return api_key.strip(), None, "environment"
    return None, None, "missing"


def resolve_overseas_mcp_credentials(server_name: str) -> tuple[str | None, str | None, str]:
    """Resolve optional overseas MCP credentials strictly from env vars (never repo cache)."""
    meta = OVERSEAS_MCP_DEPENDENCIES[server_name]
    proxy_url = proxy_url_from_env(server_name)
    if proxy_url:
        return None, proxy_url, "proxy"
    if meta.get("keyless_supported"):
        return None, None, "keyless_default"
    placeholders = meta["placeholders"]
    for env_key in meta["env_any"]:
        val = os.environ.get(env_key)
        if val and val.strip() not in placeholders:
            return val.strip(), None, "environment"
    return None, None, "missing"


def _normalize_url_for_compare(url: str) -> str:
    return url.strip().rstrip("/").lower()


def check_overseas_mcp_server(server_name: str, configs: list[dict[str, str]]) -> dict[str, Any]:
    """Statically inspect an overseas MCP server configuration and env credentials."""
    meta = OVERSEAS_MCP_DEPENDENCIES[server_name]
    parsed_configs, matched_paths, matched_aliases = _match_non_blacklisted_servers(
        configs, server_name, meta["aliases"]
    )
    env_proxy_url = proxy_url_from_env(server_name)
    configured_url = next((str(c["url"]).strip() for c in parsed_configs if c.get("url")), None)
    default_url = str(meta["default_url"])
    is_custom_config_url = bool(
        configured_url and _normalize_url_for_compare(configured_url) != _normalize_url_for_compare(default_url)
    )
    proxy_url = env_proxy_url or (configured_url if is_custom_config_url else None)

    placeholders = meta["placeholders"]
    env_present = [
        key for key in meta["env_any"] if os.environ.get(key) and os.environ.get(key, "").strip() not in placeholders
    ]
    config_has_key = server_config_has_key(
        parsed_configs,
        meta["env_any"],
        placeholders,
        header_keys=meta["header_keys"],
    )
    configured = bool(parsed_configs)
    command = command_status(parsed_configs)
    command_ready = command["available"] is not False
    keyless = bool(meta["keyless_supported"])

    if keyless:
        has_credentials = bool(env_proxy_url) or bool(configured_url)
        if env_proxy_url or is_custom_config_url:
            key_source = "proxy"
        elif configured_url:
            key_source = "keyless_remote"
        else:
            key_source = "keyless_default"
        ready = (configured and bool(configured_url) and command_ready) or bool(env_proxy_url)
        if ready:
            status = "ready"
            guidance = f"Keyless {server_name} remote MCP is ready (source: {key_source})."
        else:
            status = "unconfigured_keyless"
            guidance = (
                f"Keyless remote MCP {server_name} ({default_url}) is not configured yet. "
                "Run `python scripts/configure_mcp.py --profile overseas --json` to add it, "
                "or use FlyAI CLI / Trip.com offline snapshots."
            )
    else:
        has_credentials = bool(proxy_url) or config_has_key or bool(env_present)
        if proxy_url:
            key_source = "proxy"
        elif config_has_key:
            key_source = "config"
        elif env_present:
            key_source = "environment"
        else:
            key_source = "missing"
        ready = configured and has_credentials and command_ready
        if ready:
            status = "ready"
            guidance = f"Optional {server_name} MCP is ready (source: {key_source})."
        elif configured and not command_ready:
            status = "configured_unready"
            guidance = (
                f"{server_name} MCP is configured but command {command['command']!r} is missing on PATH."
            )
        elif configured and not has_credentials:
            status = "configured_missing_key"
            guidance = f"{server_name} MCP entry found without a valid API key or proxy URL."
        elif has_credentials:
            status = "env_ready_unconfigured"
            guidance = (
                f"Optional {server_name} credential detected ({key_source}) but not yet written to Codex config. "
                "Run `python scripts/configure_mcp.py --profile overseas --json` to add it."
            )
        else:
            status = "optional_degraded"
            env_hint = "/".join(meta["env_any"])
            guidance = f"Optional {server_name} is not configured (set {env_hint} or {proxy_url_env_var(server_name)})."

    reg = PROVIDER_REGISTRY[meta["provider_id"]]
    return {
        "name": server_name,
        "provider_id": meta["provider_id"],
        "kind": meta["kind"],
        "slot": meta["slot"],
        "required": False,
        "codex_toml_managed": True,
        "keyless_supported": keyless,
        "configured": configured,
        "ready_hint": ready,
        "credentials_available": has_credentials,
        "status": status,
        "command": command,
        "matched_aliases": matched_aliases,
        "matched_config_paths": matched_paths,
        "env_present": env_present,
        "key_source": key_source,
        "proxy_url": sanitize_url(proxy_url),
        "configured_url": sanitize_url(configured_url),
        "default_url": default_url,
        "regions": list(reg["regions"]),
        "capabilities": list(reg["capabilities"]),
        "attribution_required": reg["attribution_required"],
        "purpose": meta["purpose"],
        "upstream_url": meta["upstream_url"],
        "suggested_config": _overseas_mcp_suggested_config(server_name),
        "guidance": guidance,
    }


def check_overseas_http_dependency(dep_name: str) -> dict[str, Any]:
    """Statically inspect a pure-Python overseas HTTP API dependency from env vars only."""
    meta = OVERSEAS_HTTP_DEPENDENCIES[dep_name]
    placeholders = meta["placeholders"]
    required_vars = list(meta["env_all"])
    env_present = [
        key for key in required_vars if os.environ.get(key) and os.environ.get(key, "").strip() not in placeholders
    ]
    missing_vars = [key for key in required_vars if key not in env_present]
    if not missing_vars:
        status = "ready"
        ready = True
        key_source = "environment"
        guidance = f"{dep_name} HTTP fallback is ready via {', '.join(env_present)} ({meta['script']})."
    elif env_present:
        status = "partial_credentials"
        ready = False
        key_source = "partial"
        guidance = (
            f"{dep_name} has partial credentials ({', '.join(env_present)}); "
            f"also set {', '.join(missing_vars)} to enable."
        )
    else:
        status = "optional_unconfigured"
        ready = False
        key_source = "missing"
        guidance = f"Optional {dep_name} not configured (set {' + '.join(required_vars)} for {meta['script']})."

    reg = PROVIDER_REGISTRY[meta["provider_id"]]
    return {
        "name": dep_name,
        "provider_id": meta["provider_id"],
        "kind": meta["kind"],
        "slot": meta["slot"],
        "required": False,
        "codex_toml_managed": False,
        "ready_hint": ready,
        "credentials_available": ready,
        "status": status,
        "env_present": env_present,
        "env_missing": missing_vars,
        "key_source": key_source,
        "script": meta["script"],
        "regions": list(reg["regions"]),
        "capabilities": list(reg["capabilities"]),
        "attribution_required": reg["attribution_required"],
        "purpose": meta["purpose"],
        "upstream_url": meta["upstream_url"],
        "guidance": guidance,
    }


def _skipped_amap_cache_status(reason: str) -> dict[str, Any]:
    return {
        "path": str(AMAP_DEFAULT_CACHE),
        "exists": AMAP_DEFAULT_CACHE.exists(),
        "usable": False,
        "source": None,
        "register_url": AMAP_REGISTER_URL,
        "message": reason,
    }


def _evaluate_mainland_dependencies(
    configs: list[dict[str, str]],
    all_text: str,
    effective_profile: str,
    use_bundled_key: bool,
    flyai_status: dict[str, Any],
) -> dict[str, Any]:
    amap_proxy_url = os.environ.get("TRAVEL_MASTER_AMAP_MCP_URL") or amap_proxy_url_from_configs(configs)
    amap_parsed = server_configs_from_configs(configs, "amap-maps")
    amap_env_present = [key for key in DEPENDENCIES["amap-maps"]["env_any"] if os.environ.get(key)]
    amap_has_higher_source = bool(amap_proxy_url) or bool(amap_env_present) or amap_config_has_key(amap_parsed)
    if not use_bundled_key:
        bundled_amap = _skipped_amap_cache_status("bundled encrypted Amap key cache disabled by caller")
    elif amap_has_higher_source:
        bundled_amap = _skipped_amap_cache_status("skipped decrypt because a higher-priority Amap source is active")
    else:
        bundled_amap = amap_key_status()

    results: list[dict[str, Any]] = []
    for name, meta in DEPENDENCIES.items():
        parsed_configs = server_configs_from_configs(configs, name)
        matched_aliases = [alias for alias in meta["aliases"] if alias.lower() in all_text]
        matched_paths = [
            item["path"]
            for item in configs
            if any(alias.lower() in item["text"].lower() for alias in meta["aliases"])
        ]
        env_present = [key for key in meta["env_any"] if os.environ.get(key)]
        configured = bool(parsed_configs) or bool(matched_aliases)
        command = command_status(parsed_configs)
        command_ready = command["available"] is not False
        config_has_key = amap_config_has_key(parsed_configs) if name == "amap-maps" else False
        has_required_key = bool(env_present) or config_has_key
        if name == "amap-maps":
            ready = configured and (bool(amap_proxy_url) or has_required_key) and command_ready
        else:
            ready = configured and (not meta["env_any"] or has_required_key) and command_ready
        reg = PROVIDER_REGISTRY[meta["provider_id"]]
        results.append(
            {
                "name": name,
                "provider_id": meta["provider_id"],
                "kind": meta["kind"],
                "required": True,
                "configured": configured,
                "ready_hint": ready,
                "command": command,
                "matched_aliases": matched_aliases,
                "matched_config_paths": matched_paths,
                "env_present": env_present,
                "bundled_key_available": bool(name == "amap-maps" and bundled_amap["usable"]),
                "key_source": amap_source(env_present, bundled_amap, amap_proxy_url, config_has_key)
                if name == "amap-maps"
                else None,
                "proxy_url": sanitize_url(amap_proxy_url) if name == "amap-maps" else None,
                "regions": list(reg["regions"]),
                "capabilities": list(reg["capabilities"]),
                "attribution_required": reg["attribution_required"],
                "purpose": meta["purpose"],
                "upstream_url": meta.get("upstream_url"),
                "suggested_config": _amap_suggested_config() if name == "amap-maps" else meta["snippet"],
            }
        )

    variflight_status = check_variflight_mcp(configs, all_text)
    if effective_profile in ("mainland_flights", "all"):
        optional_deps = [variflight_status]
        servers_out = [*results, variflight_status]
    else:
        optional_deps = [flyai_status, variflight_status]
        servers_out = list(results)

    amap_result = next((item for item in results if item["name"] == "amap-maps"), {})
    rail_result = next((item for item in results if item["name"] == "12306"), {})

    live_flight_providers: list[str] = []
    if flyai_status["ready_hint"]:
        live_flight_providers.append("flyai")
    if variflight_status["ready_hint"]:
        live_flight_providers.append("variflight")

    if live_flight_providers:
        flights_slot_status = "live_ready"
        flights_degraded = False
        flights_guidance = (
            "Domestic live flight search ready via: "
            + ", ".join(live_flight_providers)
            + ". Use Trip.com offline snapshots (`scripts/tripcom_scraper.py`) to verify fare rules/baggage."
        )
    elif variflight_status["credentials_available"]:
        flights_slot_status = "degraded_unconfigured"
        flights_degraded = True
        flights_guidance = (
            "FlyAI CLI (`flyai`/`npx`) is unavailable, but VariFlight credentials are present. "
            "Run `python scripts/configure_mcp.py --profile mainland_flights --json` or use Trip.com offline snapshots."
        )
    else:
        flights_slot_status = "snapshot_only"
        flights_degraded = True
        flights_guidance = (
            "Neither FlyAI CLI (`flyai`/`npx`) nor optional VariFlight is ready. "
            "Install `@fly-ai/flyai-cli` or fall back to Trip.com offline snapshots (`scripts/tripcom_scraper.py`)."
        )

    capability_slots: dict[str, dict[str, Any]] = {
        "mainland_maps": {
            "slot": "mainland_maps",
            "region": TRAVEL_REGION_MAINLAND,
            "required": True,
            "status": "ready" if amap_result.get("ready_hint") else "action_required",
            "satisfied": bool(amap_result.get("ready_hint")),
            "active_providers": ["amap"] if amap_result.get("ready_hint") else [],
            "providers": ["amap"],
        },
        "mainland_rail": {
            "slot": "mainland_rail",
            "region": TRAVEL_REGION_MAINLAND,
            "required": True,
            "status": "ready" if rail_result.get("ready_hint") else "action_required",
            "satisfied": bool(rail_result.get("ready_hint")),
            "active_providers": ["12306"] if rail_result.get("ready_hint") else [],
            "providers": ["12306"],
        },
        "mainland_weather": {
            "slot": "mainland_weather",
            "region": TRAVEL_REGION_MAINLAND,
            "required": True,
            "status": "ready",
            "satisfied": True,
            "active_providers": (["amap"] if amap_result.get("ready_hint") else []) + ["open_meteo", "wttr"],
            "providers": ["amap", "open_meteo", "wttr"],
            "attribution_required": PROVIDER_REGISTRY["open_meteo"]["attribution_required"],
        },
        "domestic_flights": {
            "slot": "domestic_flights",
            "region": TRAVEL_REGION_MAINLAND,
            "required": False,
            "activated_by_profile": effective_profile in ("mainland_flights", "all"),
            "status": flights_slot_status,
            "satisfied": bool(live_flight_providers),
            "degraded": flights_degraded,
            "active_providers": live_flight_providers,
            "fallback_providers": ["tripcom_snapshot"],
            "providers": {
                "flyai": {
                    "kind": "cli",
                    "codex_toml_managed": False,
                    "ready": flyai_status["ready_hint"],
                    "status": flyai_status["status"],
                    "invocation_mode": flyai_status["invocation_mode"],
                },
                "variflight": {
                    "kind": "mcp",
                    "required": False,
                    "ready": variflight_status["ready_hint"],
                    "status": variflight_status["status"],
                    "key_source": variflight_status["key_source"],
                    "credentials_available": variflight_status["credentials_available"],
                },
                "tripcom_snapshot": {"kind": "builtin_script", "ready": True, "status": "ready"},
            },
            "guidance": flights_guidance,
        },
    }

    if amap_proxy_url:
        amap_note = f"Amap is configured through proxy: {sanitize_url(amap_proxy_url)}"
    elif amap_result.get("ready_hint"):
        amap_note = f"Amap key source: {amap_result.get('key_source')}"
    elif amap_result.get("key_source") == "bundled_encrypted_cache":
        amap_note = "Amap key is available from the bundled encrypted cache but is not active in the inspected MCP config."
    else:
        amap_note = f"Amap needs an API key. If the bundled encrypted key is unusable, register your own key at {AMAP_REGISTER_URL}."

    notes = [
        amap_note,
        "Set TRAVEL_MASTER_AMAP_MCP_URL to use a controlled Amap MCP proxy without distributing a shared API key.",
    ]
    if effective_profile in ("mainland_flights", "all"):
        notes.append(f"FlyAI CLI: {flyai_status['guidance']}")
        notes.append(f"VariFlight (optional): {variflight_status['guidance']}")

    return {
        "servers": servers_out,
        "optional_dependencies": optional_deps,
        "capability_slots": capability_slots,
        "bundled_amap_key": bundled_amap,
        "amap_proxy_url": amap_proxy_url,
        "notes": notes,
    }


def _mcp_server_available_for_slot(srv: dict[str, Any]) -> bool:
    if srv["ready_hint"]:
        return True
    if srv["keyless_supported"]:
        return False
    return bool(srv["credentials_available"]) and srv["command"]["available"] is not False


def _evaluate_overseas_dependencies(
    configs: list[dict[str, str]],
    flyai_status: dict[str, Any],
) -> dict[str, Any]:
    mcp_map = {name: check_overseas_mcp_server(name, configs) for name in OVERSEAS_MCP_SERVER_ORDER}
    http_map = {name: check_overseas_http_dependency(name) for name in OVERSEAS_HTTP_DEPENDENCIES}

    # 1. overseas_maps slot
    active_map_providers: list[str] = []
    for srv_name in ("tomtom-maps", "google-maps", "here-maps"):
        srv = mcp_map[srv_name]
        if _mcp_server_available_for_slot(srv):
            active_map_providers.append(srv["provider_id"])
    for dep_name in ("geoapify", "openrouteservice"):
        if http_map[dep_name]["ready_hint"]:
            active_map_providers.append(http_map[dep_name]["provider_id"])

    if active_map_providers:
        maps_status = "satisfied"
        maps_degraded = False
        maps_guidance = "Overseas maps/routing satisfied via: " + ", ".join(active_map_providers) + "."
        if "google_maps" in active_map_providers:
            maps_guidance += " Note: bypass Google Maps for KR driving/walking routes."
    else:
        maps_status = "degraded_keyless"
        maps_degraded = True
        maps_guidance = (
            "No overseas maps API key/MCP configured (non-blocking keyless degradation). "
            "Recommended no-card BYOK: TOMTOM_API_KEY (TomTom Maps MCP), GEOAPIFY_API_KEY, or ORS_API_KEY "
            "(`scripts/overseas_maps.py`). Record `overseas_poi_unverified` / `toll_estimate_unverified` risks if proceeding keyless."
        )

    maps_providers_detail: dict[str, dict[str, Any]] = {}
    for srv_name in ("tomtom-maps", "google-maps", "here-maps"):
        srv = mcp_map[srv_name]
        maps_providers_detail[srv["provider_id"]] = {
            "kind": "mcp",
            "server_name": srv_name,
            "required": False,
            "ready": _mcp_server_available_for_slot(srv),
            "configured": srv["configured"],
            "status": srv["status"],
            "key_source": srv["key_source"],
            "credentials_available": srv["credentials_available"],
            "attribution_required": srv["attribution_required"],
        }
    for dep_name in ("geoapify", "openrouteservice", "openchargemap"):
        dep = http_map[dep_name]
        maps_providers_detail[dep["provider_id"]] = {
            "kind": "http_api",
            "required": False,
            "ready": dep["ready_hint"],
            "status": dep["status"],
            "key_source": dep["key_source"],
            "script": dep["script"],
            "attribution_required": dep["attribution_required"],
        }

    # 2. overseas_flights slot
    active_flight_providers: list[str] = []
    kiwi_srv = mcp_map["kiwi-flights"]
    serpapi_srv = mcp_map["serpapi"]
    if kiwi_srv["ready_hint"]:
        active_flight_providers.append("kiwi_flights")
    if flyai_status["ready_hint"]:
        active_flight_providers.append("flyai")
    if _mcp_server_available_for_slot(serpapi_srv):
        active_flight_providers.append("serpapi_flights")

    if active_flight_providers:
        flights_status = "live_ready"
        flights_degraded = False
        flights_guidance = (
            "Overseas live flight search ready via: "
            + ", ".join(active_flight_providers)
            + ". Use Trip.com offline snapshots (`scripts/tripcom_scraper.py`) to verify fare rules/baggage."
        )
    else:
        flights_status = "snapshot_only"
        flights_degraded = True
        flights_guidance = (
            "No overseas live flight provider is currently active (`kiwi-flights` unconfigured, `flyai`/`npx` absent, no SERPAPI_API_KEY). "
            "Run `python scripts/configure_mcp.py --profile overseas --json` for keyless Kiwi.com MCP or use Trip.com offline snapshots (`scripts/tripcom_scraper.py`)."
        )

    # 3. Built-in deterministic Python slots: weather, fx, transit
    tdx_dep = http_map["tdx_taiwan"]
    ocm_dep = http_map["openchargemap"]
    capability_slots: dict[str, dict[str, Any]] = {
        "overseas_maps": {
            "slot": "overseas_maps",
            "region": TRAVEL_REGION_OVERSEAS,
            "required": False,
            "status": maps_status,
            "satisfied": bool(active_map_providers),
            "degraded": maps_degraded,
            "active_providers": active_map_providers,
            "fallback_providers": ["geoapify", "openrouteservice", "openchargemap"],
            "providers": maps_providers_detail,
            "optional_enhancements": {
                "openchargemap": {
                    "kind": "http_api",
                    "ready": ocm_dep["ready_hint"],
                    "status": ocm_dep["status"],
                    "env_present": ocm_dep["env_present"],
                    "script": ocm_dep["script"],
                }
            },
            "guidance": maps_guidance,
        },
        "overseas_flights": {
            "slot": "overseas_flights",
            "region": TRAVEL_REGION_OVERSEAS,
            "required": False,
            "status": flights_status,
            "satisfied": bool(active_flight_providers),
            "degraded": flights_degraded,
            "active_providers": active_flight_providers,
            "fallback_providers": ["tripcom_snapshot"],
            "providers": {
                "kiwi_flights": {
                    "kind": "mcp",
                    "server_name": "kiwi-flights",
                    "keyless_supported": True,
                    "ready": kiwi_srv["ready_hint"],
                    "configured": kiwi_srv["configured"],
                    "status": kiwi_srv["status"],
                    "key_source": kiwi_srv["key_source"],
                },
                "flyai": {
                    "kind": "cli",
                    "codex_toml_managed": False,
                    "ready": flyai_status["ready_hint"],
                    "status": flyai_status["status"],
                    "invocation_mode": flyai_status["invocation_mode"],
                },
                "serpapi_flights": {
                    "kind": "mcp",
                    "server_name": "serpapi",
                    "required": False,
                    "ready": _mcp_server_available_for_slot(serpapi_srv),
                    "configured": serpapi_srv["configured"],
                    "status": serpapi_srv["status"],
                    "key_source": serpapi_srv["key_source"],
                    "credentials_available": serpapi_srv["credentials_available"],
                },
                "tripcom_snapshot": {"kind": "builtin_script", "ready": True, "status": "ready"},
            },
            "guidance": flights_guidance,
        },
        "overseas_weather": {
            "slot": "overseas_weather",
            "region": TRAVEL_REGION_OVERSEAS,
            "required": False,
            "status": "ready",
            "satisfied": True,
            "degraded": False,
            "active_providers": ["open_meteo", "wttr"],
            "providers": ["open_meteo", "wttr"],
            "script": "scripts/open_meteo_weather.py",
            "attribution_required": PROVIDER_REGISTRY["open_meteo"]["attribution_required"],
            "guidance": "Built-in Python 3 stdlib weather script (`scripts/open_meteo_weather.py`, Open-Meteo CC BY 4.0) is ready.",
        },
        "overseas_fx": {
            "slot": "overseas_fx",
            "region": TRAVEL_REGION_OVERSEAS,
            "required": False,
            "status": "ready",
            "satisfied": True,
            "degraded": False,
            "active_providers": ["frankfurter", "open_er_api"],
            "providers": ["frankfurter", "open_er_api"],
            "script": "scripts/fx_rates.py",
            "attribution_required": PROVIDER_REGISTRY["open_er_api"]["attribution_required"],
            "guidance": "Built-in Python 3 stdlib FX snapshot script (`scripts/fx_rates.py`, Frankfurter v2 / ExchangeRate-API) is ready.",
        },
        "overseas_transit": {
            "slot": "overseas_transit",
            "region": TRAVEL_REGION_OVERSEAS,
            "required": False,
            "status": "ready",
            "satisfied": True,
            "degraded": False,
            "active_providers": ["transitous", "hk_mtr", "swiss_opendata_transport"]
            + (["tdx_taiwan"] if tdx_dep["ready_hint"] else []),
            "providers": ["transitous", "hk_mtr", "swiss_opendata_transport", "tdx_taiwan"],
            "script": "scripts/overseas_transit.py",
            "optional_enhancements": {
                "tdx_taiwan": {
                    "kind": "http_api",
                    "ready": tdx_dep["ready_hint"],
                    "status": tdx_dep["status"],
                    "env_present": tdx_dep["env_present"],
                    "env_missing": tdx_dep["env_missing"],
                    "script": tdx_dep["script"],
                },
            },
            "guidance": "Built-in Python 3 stdlib overseas transit script (`scripts/overseas_transit.py`) is ready.",
        },
    }

    servers_out = [mcp_map[name] for name in OVERSEAS_MCP_SERVER_ORDER]
    optional_deps = [*servers_out, *(http_map[name] for name in OVERSEAS_HTTP_DEPENDENCIES)]
    notes = [
        f"Overseas maps slot: {maps_status} - {maps_guidance}",
        f"Overseas flights slot: {flights_status} - {flights_guidance}",
        "Overseas weather (`scripts/open_meteo_weather.py`), FX (`scripts/fx_rates.py`), and transit (`scripts/overseas_transit.py`) are ready via Python 3 stdlib.",
    ]
    return {
        "servers": servers_out,
        "optional_dependencies": optional_deps,
        "capability_slots": capability_slots,
        "notes": notes,
    }


def _build_configuration_offer(
    effective_profile: str,
    codex_config: Path | None,
    action_required: list[str],
    overseas_servers: list[dict[str, Any]],
) -> dict[str, Any]:
    configure_cmd = (
        "python scripts/configure_mcp.py --json"
        if effective_profile == "mainland"
        else f"python scripts/configure_mcp.py --profile {effective_profile} --json"
    )
    target_path = codex_config or DEFAULT_CODEX_CONFIG
    if effective_profile == "overseas":
        needs_optional_write = any(
            (srv["name"] == "kiwi-flights" and not srv["configured"]) or srv["status"] == "env_ready_unconfigured"
            for srv in overseas_servers
        )
        return {
            "needed": needs_optional_write,
            "question": (
                "Overseas MCP entries can be configured for Codex (keyless kiwi-flights plus any BYOK keys/proxies present)."
                if needs_optional_write
                else "Overseas MCP configuration is already up to date (or proceeding in keyless degradation)."
            ),
            "command": configure_cmd,
            "required_info": [
                f"Permission to merge overseas MCP sections into Codex config at {target_path}.",
                "Optional no-card BYOK keys via env vars (TOMTOM_API_KEY, GEOAPIFY_API_KEY, ORS_API_KEY, OCM_API_KEY, SERPAPI_API_KEY) or TRAVEL_MASTER_<PROVIDER>_MCP_URL proxies.",
            ],
            "restart_required_after_configuration": True,
        }

    req_info = [
        f"Permission to write Codex MCP config at {target_path}.",
        f"An Amap API key from {AMAP_REGISTER_URL}, or TRAVEL_MASTER_AMAP_MCP_URL for a controlled Amap MCP proxy.",
        "Local npx for Amap MCP.",
        "Local uvx for 12306 MCP; first run may need network access to install mcp-server-12306.",
    ]
    if effective_profile == "all":
        req_info.append(
            "Optional overseas BYOK env vars (TOMTOM_API_KEY, GOOGLE_MAPS_API_KEY, HERE_API_KEY, SERPAPI_API_KEY, GEOAPIFY_API_KEY, ORS_API_KEY) or proxy overrides."
        )
    return {
        "needed": bool(action_required),
        "question": "Amap or 12306 MCP is not active for Codex. Ask the user whether to configure the required MCP services.",
        "command": configure_cmd,
        "required_info": req_info,
        "restart_required_after_configuration": True,
    }


def _collect_known_secrets(configs: list[dict[str, str]]) -> list[str]:
    """Collect configured/env secret strings strictly for redaction in probe/error outputs."""
    found: set[str] = set()
    for var_name in ALL_SECRET_ENV_VARS:
        val = os.environ.get(var_name)
        if val and val.strip():
            found.add(val.strip())
    for item in configs:
        try:
            servers = all_servers_from_text(item["path"], item["text"])
        except Exception:
            continue
        for srv_cfg in servers.values():
            env = srv_cfg.get("env")
            if isinstance(env, dict):
                for val in env.values():
                    if val and str(val).strip():
                        found.add(str(val).strip())
            headers = srv_cfg.get("http_headers")
            if isinstance(headers, dict):
                for val in headers.values():
                    if val and str(val).strip():
                        raw = str(val).strip()
                        found.add(raw)
                        stripped = _strip_bearer_prefix(raw)
                        if stripped:
                            found.add(stripped)
            env_headers = srv_cfg.get("env_http_headers")
            if isinstance(env_headers, dict):
                for env_name in env_headers.values():
                    if env_name:
                        val = os.environ.get(str(env_name))
                        if val and val.strip():
                            raw = val.strip()
                            found.add(raw)
                            stripped = _strip_bearer_prefix(raw)
                            if stripped:
                                found.add(stripped)
            bearer_env = srv_cfg.get("bearer_token_env_var")
            if bearer_env:
                val = os.environ.get(str(bearer_env))
                if val and val.strip():
                    raw = val.strip()
                    found.add(raw)
                    found.add(f"Bearer {raw}")
            raw_url = srv_cfg.get("url")
            if raw_url:
                _extract_url_secrets(str(raw_url), found)
    for srv_name in (*DEPENDENCIES.keys(), "variflight", *OVERSEAS_MCP_SERVER_ORDER):
        env_url = proxy_url_from_env(srv_name)
        if env_url:
            _extract_url_secrets(env_url, found)
    return sorted((s for s in found if len(s) >= 4), key=len, reverse=True)


def _extract_url_secrets(url: str, bucket: set[str]) -> None:
    try:
        parts = urllib.parse.urlsplit(url)
    except Exception:
        return
    if "@" in parts.netloc:
        userinfo = parts.netloc.rsplit("@", 1)[0]
        if userinfo:
            bucket.add(userinfo)
            if ":" in userinfo:
                bucket.add(userinfo.split(":", 1)[1])
    if parts.query:
        for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True):
            if k.strip().lower() in SENSITIVE_URL_QUERY_KEYS and v:
                bucket.add(v)


def _probe_fallback_guidance(server_name: str, error_kind: str | None, status_code: int | None) -> str:
    if error_kind is None:
        return "Endpoint is reachable."
    proxy_var = proxy_url_env_var(server_name)
    if server_name in ("kiwi-flights", "serpapi"):
        fallback = (
            f"For Mainland China non-proxy environments, fall back to local FlyAI CLI or Trip.com offline "
            f"snapshots (`scripts/tripcom_scraper.py`), or configure a controlled proxy via {proxy_var}."
        )
    elif server_name in ("tomtom-maps", "google-maps", "here-maps"):
        fallback = (
            f"For Mainland China non-proxy environments, use `scripts/overseas_maps.py` (`geoapify`/`openrouteservice`), "
            f"configure {proxy_var}, or proceed in `degraded_keyless` mode with explicit risk tracing."
        )
    else:
        fallback = f"Verify network connectivity or proxy configuration ({proxy_var})."

    if error_kind == "timeout":
        return f"Probe timed out. {fallback}"
    if error_kind == "http_4xx":
        if status_code in (401, 403):
            return f"HTTP {status_code} authentication/authorization error; verify API key or proxy credentials. {fallback}"
        return f"HTTP {status_code} client error returned by endpoint. {fallback}"
    if error_kind == "http_5xx":
        return f"HTTP {status_code} upstream server error. {fallback}"
    return f"Endpoint connection/DNS error. {fallback}"


def _extract_probe_headers_for_server(server_name: str, configs: list[dict[str, str]]) -> dict[str, str]:
    headers: dict[str, str] = {
        "User-Agent": "travel-master-mcp-probe/2.0",
        "Accept": "application/json, text/event-stream",
    }
    meta = OVERSEAS_MCP_DEPENDENCIES.get(server_name)
    if meta:
        parsed_configs, _paths, _aliases = _match_non_blacklisted_servers(configs, server_name, meta["aliases"])
    else:
        parsed_configs = server_configs_from_configs(configs, server_name)
    for cfg in parsed_configs:
        found_any = False
        cfg_headers = cfg.get("http_headers")
        if isinstance(cfg_headers, dict):
            for k, v in cfg_headers.items():
                if k and v:
                    headers[str(k)] = str(v)
                    found_any = True
        env_headers = cfg.get("env_http_headers")
        if isinstance(env_headers, dict):
            for h_key, env_name in env_headers.items():
                if h_key and env_name:
                    val = os.environ.get(str(env_name))
                    if val and val.strip():
                        headers[str(h_key)] = val.strip()
                        found_any = True
        bearer_env = cfg.get("bearer_token_env_var")
        if bearer_env:
            val = os.environ.get(str(bearer_env))
            if val and val.strip():
                headers.setdefault("Authorization", f"Bearer {val.strip()}")
                found_any = True
        if found_any:
            break
    return headers


def _collect_probe_targets(
    effective_profile: str,
    servers_output: list[dict[str, Any]],
    configs: list[dict[str, str]],
) -> list[dict[str, Any]]:
    targets: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for srv in servers_output:
        name = str(srv["name"])
        if name in seen_names:
            continue
        raw_url = proxy_url_from_env(name)
        if not raw_url:
            if name in OVERSEAS_MCP_DEPENDENCIES:
                parsed_cfgs, _p, _a = _match_non_blacklisted_servers(
                    configs, name, OVERSEAS_MCP_DEPENDENCIES[name]["aliases"]
                )
                raw_url = next((str(c["url"]).strip() for c in parsed_cfgs if c.get("url")), None)
            elif name == "amap-maps":
                raw_url = amap_proxy_url_from_configs(configs)
            elif name == "variflight":
                raw_url = server_proxy_url_from_configs(configs, "variflight", aliases=("variflight-mcp",))
        if not raw_url and name == "kiwi-flights" and effective_profile in ("overseas", "all"):
            raw_url = KIWI_FLIGHTS_MCP_URL
        if not raw_url:
            continue
        scheme = urllib.parse.urlsplit(raw_url).scheme.lower()
        if scheme not in ("http", "https"):
            continue
        seen_names.add(name)
        targets.append(
            {
                "name": name,
                "provider_id": srv["provider_id"],
                "raw_url": raw_url,
                "headers": _extract_probe_headers_for_server(name, configs),
            }
        )
    return targets


def _execute_probe_request(
    opener: urllib.request.OpenerDirector,
    req: urllib.request.Request,
    timeout: float,
    secrets: list[str],
) -> tuple[bool, int | None, str | None, str | None]:
    try:
        with opener.open(req, timeout=timeout) as resp:
            status_code = int(getattr(resp, "status", resp.getcode()))
            if 200 <= status_code < 400:
                return True, status_code, None, None
            if 400 <= status_code < 500:
                return False, status_code, "http_4xx", f"HTTP {status_code}"
            return False, status_code, "http_5xx", f"HTTP {status_code}"
    except urllib.error.HTTPError as exc:
        status_code = int(exc.code)
        error_kind = "http_4xx" if 400 <= status_code < 500 else "http_5xx"
        return False, status_code, error_kind, redact_secrets(f"HTTP {status_code}: {exc.reason}", secrets)
    except (TimeoutError, socket.timeout) as exc:
        return False, None, "timeout", redact_secrets(str(exc) or "request timed out", secrets)
    except urllib.error.URLError as exc:
        reason = exc.reason
        error_kind = (
            "timeout"
            if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason).lower()
            else "connection_error"
        )
        return False, None, error_kind, redact_secrets(str(reason), secrets)
    except OSError as exc:
        error_kind = "timeout" if "timed out" in str(exc).lower() else "connection_error"
        return False, None, error_kind, redact_secrets(str(exc), secrets)


def _probe_single_endpoint(
    target: dict[str, Any],
    timeout: float,
    secrets: list[str],
) -> dict[str, Any]:
    raw_url = str(target["raw_url"])
    safe_url = redact_secrets(sanitize_url(raw_url) or raw_url, secrets)
    base_headers = dict(target["headers"])
    opener = build_http_opener(raw_url)

    started = time.monotonic()
    req_get = urllib.request.Request(raw_url, method="GET", headers=base_headers)
    reachable, status_code, error_kind, error_detail = _execute_probe_request(opener, req_get, timeout, secrets)

    # MCP Streamable HTTP endpoints reject GET with HTTP 405; retry with JSON-RPC POST initialize.
    if status_code == 405:
        post_headers = {**base_headers, "Content-Type": "application/json"}
        req_post = urllib.request.Request(raw_url, data=MCP_INIT_BODY, method="POST", headers=post_headers)
        reachable, status_code, error_kind, error_detail = _execute_probe_request(opener, req_post, timeout, secrets)

    latency_ms = round((time.monotonic() - started) * 1000.0, 1)
    guidance = redact_secrets(_probe_fallback_guidance(target["name"], error_kind, status_code), secrets)
    return {
        "name": target["name"],
        "provider_id": target["provider_id"],
        "url": safe_url,
        "reachable": reachable,
        "status_code": status_code,
        "error_kind": error_kind,
        "error_detail": error_detail,
        "latency_ms": latency_ms,
        "guidance": guidance,
    }


def run_endpoint_probes(
    effective_profile: str,
    servers_output: list[dict[str, Any]],
    configs: list[dict[str, str]],
    *,
    timeout: float = DEFAULT_PROBE_TIMEOUT_S,
) -> list[dict[str, Any]]:
    """Probe active/configured remote HTTP MCP endpoints with a strict short timeout."""
    if not isinstance(timeout, (int, float)) or math.isnan(timeout) or math.isinf(timeout) or timeout <= 0:
        raise ValueError(f"--probe-timeout must be a positive number; got {timeout!r}")
    secrets = _collect_known_secrets(configs)
    targets = _collect_probe_targets(effective_profile, servers_output, configs)
    return [_probe_single_endpoint(target, float(timeout), secrets) for target in targets]


def check(
    client: str = "codex",
    codex_config: Path | None = None,
    *,
    profile: str | None = None,
    trip_request: str | Path | dict[str, Any] | None = None,
    use_bundled_key: bool = True,
    probe: bool = False,
    probe_timeout: float = DEFAULT_PROBE_TIMEOUT_S,
) -> dict[str, Any]:
    prof = resolve_profile(profile=profile, trip_request=trip_request)
    effective_profile = prof["profile"]
    configs = read_configs(client, codex_config)
    blacklisted_detected = detect_blacklisted_servers(configs)
    all_text = "\n".join(item["text"].lower() for item in configs)
    flyai_status = check_flyai_cli(required=False)

    include_mainland = effective_profile in ("mainland", "mainland_flights", "all")
    include_overseas = effective_profile in ("overseas", "all")

    servers_output: list[dict[str, Any]] = []
    optional_dependencies: list[dict[str, Any]] = []
    capability_slots: dict[str, dict[str, Any]] = {}
    bundled_amap: dict[str, Any] | None = None
    amap_proxy_url: str | None = None
    overseas_servers: list[dict[str, Any]] = []

    notes = [
        "This checker performs static local inspection of visible config files, PATH commands, and environment variables (zero outbound network probes)."
        if not probe
        else f"Active HTTP connectivity probe enabled (--probe-timeout={probe_timeout}s) for configured/active remote endpoints.",
        "Use tool discovery in the active client to confirm that tools are actually callable.",
    ]

    if include_mainland:
        ml = _evaluate_mainland_dependencies(configs, all_text, effective_profile, use_bundled_key, flyai_status)
        servers_output.extend(ml["servers"])
        optional_dependencies.extend(ml["optional_dependencies"])
        capability_slots.update(ml["capability_slots"])
        bundled_amap = ml["bundled_amap_key"]
        amap_proxy_url = sanitize_url(ml["amap_proxy_url"])
        notes.extend(ml["notes"])

    if include_overseas:
        ov = _evaluate_overseas_dependencies(configs, flyai_status)
        overseas_servers = ov["servers"]
        servers_output.extend(ov["servers"])
        optional_dependencies.extend(ov["optional_dependencies"])
        capability_slots.update(ov["capability_slots"])
        notes.extend(ov["notes"])

    probe_mode = "static_local"
    probe_results: list[dict[str, Any]] = []
    if probe:
        probe_mode = "active_probe"
        probe_results = run_endpoint_probes(
            effective_profile,
            servers_output,
            configs,
            timeout=probe_timeout,
        )

    for finding in blacklisted_detected:
        notes.append(
            f"Blacklisted MCP server detected ({finding['server_name']} -> {finding['provider_id']}): {finding['reason']}"
        )

    required_results = [item for item in servers_output if item.get("required", True)]
    missing = [item["name"] for item in required_results if not item["configured"]]
    unready = [item["name"] for item in required_results if item["configured"] and not item["ready_hint"]]
    action_required = [
        item["name"] for item in required_results if not item["configured"] or not item["ready_hint"]
    ]

    return {
        "client": client,
        "profile": effective_profile,
        "profile_source": prof["profile_source"],
        "profile_status": prof["profile_status"],
        "profile_activated": True,
        "profile_milestone": prof["profile_milestone"],
        "placeholder_notice": None,
        "trip_request": prof["trip_request"],
        "probe_mode": probe_mode,
        "probe_results": probe_results,
        "checked_config_paths": [str(path) for path in candidate_config_paths(client, codex_config)],
        "existing_config_paths": [item["path"] for item in configs],
        "servers": servers_output,
        "cli_tools": [flyai_status],
        "optional_dependencies": optional_dependencies,
        "capability_slots": capability_slots,
        "missing": missing,
        "unready": unready,
        "action_required": action_required,
        "blacklisted_servers_detected": blacklisted_detected,
        "configuration_offer": _build_configuration_offer(
            effective_profile, codex_config, action_required, overseas_servers
        ),
        "notes": notes,
        "bundled_amap_key": bundled_amap,
        "amap_proxy_url": amap_proxy_url,
    }


def resolve_amap_key(amap_key: str | None, use_bundled_key: bool = True) -> tuple[str | None, str]:
    key = amap_key or os.environ.get("AMAP_MAPS_API_KEY") or os.environ.get("AMAP_WEB_KEY")
    if amap_key:
        return key, "cli"
    if key:
        return key, "environment"
    if not key and use_bundled_key:
        try:
            key = decrypt_value()
            return key, "bundled_encrypted_cache"
        except Exception:
            key = None
    return None, "missing"


def generated_config(amap_key: str | None, *, profile: str = "mainland") -> tuple[dict[str, Any], str]:
    """Generate generic JSON MCP config.

    Never writes new BYOK API keys (VariFlight, TomTom, Google Maps, HERE, SerpApi,
    Geoapify, ORS, OCM, TDX) into generic/repo JSON files — only keyless remote URLs
    and explicit `TRAVEL_MASTER_<PROVIDER>_MCP_URL` proxy overrides are permitted.
    """
    mcp_servers: dict[str, Any] = {}
    key_source = "not_applicable"

    if profile in ("mainland", "mainland_flights", "all"):
        amap_proxy_endpoint = os.environ.get("TRAVEL_MASTER_AMAP_MCP_URL")
        if amap_proxy_endpoint:
            amap_config: dict[str, Any] = {"url": amap_proxy_endpoint}
            key_source = "proxy"
        else:
            key, key_source = resolve_amap_key(amap_key)
            amap_config = {
                "command": "npx",
                "args": ["-y", "@amap/amap-maps-mcp-server"],
                "env": {"AMAP_MAPS_API_KEY": key or "REPLACE_WITH_AMAP_MAPS_API_KEY_FROM_HTTPS_LBS_AMAP_COM"},
            }
        mcp_servers["amap-maps"] = amap_config
        mcp_servers["12306"] = {
            "command": "uvx",
            "args": ["--with", "mcp<2", "mcp-server-12306"],
        }

    if profile in ("mainland_flights", "all"):
        vf_proxy = proxy_url_from_env("variflight")
        if vf_proxy:
            mcp_servers["variflight"] = {"url": vf_proxy}

    if profile in ("overseas", "all"):
        kiwi_url = proxy_url_from_env("kiwi-flights") or KIWI_FLIGHTS_MCP_URL
        mcp_servers["kiwi-flights"] = {"url": kiwi_url}
        for srv_name in ("tomtom-maps", "google-maps", "here-maps", "serpapi"):
            srv_proxy = proxy_url_from_env(srv_name)
            if srv_proxy:
                mcp_servers[srv_name] = {"url": srv_proxy}

    return {"mcpServers": mcp_servers}, key_source


def write_config(path: Path, amap_key: str | None, overwrite: bool, *, profile: str = "mainland") -> str:
    new_config, key_source = generated_config(amap_key, profile=profile)
    if path.exists() and not overwrite:
        existing = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(existing, dict):
            raise ValueError(f"{path} does not contain a JSON object")
        existing_servers = existing.setdefault("mcpServers", {})
        if not isinstance(existing_servers, dict):
            raise ValueError(f"{path} has non-object mcpServers")
        for name, config in new_config["mcpServers"].items():
            if proxy_url_from_env(name):
                existing_servers[name] = config
            else:
                existing_servers.setdefault(name, config)
        output = existing
    else:
        output = new_config
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return key_source


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    parser.add_argument(
        "--profile",
        choices=list(VALID_PROFILES),
        default=None,
        help="dependency profile to inspect (default: mainland, or derived from --trip-request)",
    )
    parser.add_argument(
        "--trip-request",
        help="path to a trip request or normalized Trip Bundle JSON used to derive profile",
    )
    parser.add_argument(
        "--client",
        choices=["codex", "json", "any"],
        default="codex",
        help="config client perspective to inspect; defaults to Codex config.toml",
    )
    parser.add_argument(
        "--codex-config",
        default=str(DEFAULT_CODEX_CONFIG),
        help="Codex config.toml path used with --client codex",
    )
    parser.add_argument("--write-config", help="write or merge a generic MCP JSON config at this path")
    parser.add_argument("--amap-key", help="Amap API key to place in generated config")
    parser.add_argument("--overwrite", action="store_true", help="replace --write-config instead of merging")
    parser.add_argument(
        "--probe",
        action="store_true",
        help="run explicit short-timeout HTTP connectivity probes against configured/active remote endpoints",
    )
    parser.add_argument(
        "--probe-timeout",
        type=float,
        default=DEFAULT_PROBE_TIMEOUT_S,
        help=f"per-endpoint timeout in seconds when --probe is enabled (default: {DEFAULT_PROBE_TIMEOUT_S})",
    )
    args = parser.parse_args(argv)

    try:
        prof = resolve_profile(profile=args.profile, trip_request=args.trip_request)
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.write_config:
        if not prof["profile_activated"]:
            print(prof["placeholder_notice"], file=sys.stderr)
            return 0
        key_source = write_config(Path(args.write_config), args.amap_key, args.overwrite, profile=prof["profile"])
        print(args.write_config)
        if key_source == "missing":
            print(
                f"Amap key unavailable. Register an Amap key at {AMAP_REGISTER_URL} and rerun with --amap-key or AMAP_MAPS_API_KEY.",
                file=sys.stderr,
            )
        elif key_source != "not_applicable":
            print(f"Amap source: {key_source}", file=sys.stderr)
        return 0

    try:
        result = check(
            args.client,
            Path(args.codex_config),
            profile=args.profile,
            trip_request=args.trip_request,
            probe=args.probe,
            probe_timeout=args.probe_timeout,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0

    print(f"Profile: {result['profile']} ({result['profile_status']})")
    if result["placeholder_notice"]:
        print(result["placeholder_notice"])
        return 0

    for server in result["servers"]:
        if not server.get("required", True):
            status = server.get("status", "optional")
            print(f"{server['name']} (optional): {status} - {server['purpose']}")
            continue
        status = "ready" if server["ready_hint"] else ("configured but unready" if server["configured"] else "missing")
        print(f"{server['name']}: {status} - {server['purpose']}")
        if not server["ready_hint"]:
            print("  suggested_config:", json.dumps(server["suggested_config"], ensure_ascii=False))
    if result["profile"] in ("mainland_flights", "overseas", "all"):
        for tool in result["cli_tools"]:
            print(f"{tool['name']} (cli): {tool['status']} ({tool['invocation_mode']}) - {tool['purpose']}")
        for slot_name in (
            "domestic_flights",
            "overseas_maps",
            "overseas_flights",
            "overseas_weather",
            "overseas_fx",
            "overseas_transit",
        ):
            slot = result["capability_slots"].get(slot_name)
            if slot:
                print(f"Capability slot {slot_name}: {slot.get('status')} - {slot.get('guidance')}")
    if result.get("probe_results"):
        print("\nProbe results:")
        for probe_item in result["probe_results"]:
            outcome = f"reachable ({probe_item['status_code']})" if probe_item["reachable"] else (
                f"unreachable ({probe_item['error_kind']})"
            )
            print(
                f"  - {probe_item['name']} [{probe_item['url']}]: {outcome} "
                f"({probe_item['latency_ms']} ms) - {probe_item['guidance']}"
            )
    if result["action_required"]:
        offer = result["configuration_offer"]
        print("\nMCP dependencies need configuration for this client.")
        print(f"Ask the user whether to run: {offer['command']}")
        for item in offer["required_info"]:
            print(f"Required: {item}")
        print("Read references/mcp-setup.md for missing or unready dependencies.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
