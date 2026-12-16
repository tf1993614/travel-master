#!/usr/bin/env python3
"""Check whether travel-master MCP and CLI dependencies appear to be configured.

Supports tiered regional profiles (`mainland`, `mainland_flights`, and M2-reserved
`overseas`, `all`) and deterministic `--trip-request` profile derivation using
100% static local inspection by default (zero outbound network probes).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tomllib
from pathlib import Path
from typing import Any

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


AMAP_MCP_PROXY_ENDPOINT = os.environ.get("TRAVEL_MASTER_AMAP_MCP_URL")
DEFAULT_CODEX_CONFIG = Path.home() / ".codex" / "config.toml"

VARIFLIGHT_REGISTER_URL = "https://ai.variflight.com"
FLYAI_PORTAL_URL = "https://open.fly.ai/"

VALID_PROFILES = ("mainland", "mainland_flights", "overseas", "all")
ACTIVE_PROFILES = ("mainland", "mainland_flights")
RESERVED_PROFILES = ("overseas", "all")

PROFILE_MANAGED_SERVERS: dict[str, tuple[str, ...]] = {
    "mainland": ("amap-maps", "12306"),
    "mainland_flights": ("amap-maps", "12306", "variflight"),
    "overseas": (),
    "all": (),
}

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

PROXY_ENV_OVERRIDES = {
    "amap-maps": "TRAVEL_MASTER_AMAP_MCP_URL",
    "variflight": "TRAVEL_MASTER_VARIFLIGHT_MCP_URL",
}


def proxy_url_env_var(server_name: str) -> str:
    if server_name in PROXY_ENV_OVERRIDES:
        return PROXY_ENV_OVERRIDES[server_name]
    token = re.sub(r"[^A-Za-z0-9]+", "_", server_name).strip("_").upper()
    return f"TRAVEL_MASTER_{token}_MCP_URL"


def _amap_suggested_config() -> dict[str, Any]:
    proxy_url = os.environ.get("TRAVEL_MASTER_AMAP_MCP_URL")
    if proxy_url:
        return {"url": proxy_url}
    return {
        "command": "npx",
        "args": ["-y", "@amap/amap-maps-mcp-server"],
        "env": {"AMAP_MAPS_API_KEY": "your-amap-key"},
    }


def _variflight_suggested_config() -> dict[str, Any]:
    proxy_url = os.environ.get("TRAVEL_MASTER_VARIFLIGHT_MCP_URL")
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
        "snippet": {"url": AMAP_MCP_PROXY_ENDPOINT}
        if AMAP_MCP_PROXY_ENDPOINT
        else {
            "command": "npx",
            "args": ["-y", "@amap/amap-maps-mcp-server"],
            "env": {"AMAP_MAPS_API_KEY": "your-amap-key"},
        },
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
        home / ".codex" / "config.toml",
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


def server_config_has_key(
    configs: list[dict[str, Any]],
    env_keys: list[str],
    placeholders: frozenset[str],
) -> bool:
    for config in configs:
        env = config.get("env")
        if not isinstance(env, dict):
            continue
        for env_key in env_keys:
            val = env.get(env_key)
            if val and str(val).strip() not in placeholders:
                return True
    return False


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
        reason = "Trip spans both mainland_china and overseas Travel Regions; derived profile is 'all' (reserved for M2)."
    elif has_overseas:
        derived = "overseas"
        reason = "Trip Travel Region is overseas; derived profile is 'overseas' (reserved for M2)."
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

    activated = effective in ACTIVE_PROFILES
    status = "active" if activated else "reserved_m2"
    milestone = "m1" if activated else "m2"
    placeholder_notice: str | None = None
    if not activated:
        placeholder_notice = (
            f"Profile {effective!r} is reserved for Milestone M2 and is not activated in M1. "
            "No overseas MCP sections were written or required. "
            "Use --profile mainland or --profile mainland_flights for M1 domestic workflows."
        )

    return {
        "profile": effective,
        "profile_source": source,
        "profile_status": status,
        "profile_activated": activated,
        "profile_milestone": milestone,
        "placeholder_notice": placeholder_notice,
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
        "proxy_url": proxy_url,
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


def _build_m2_placeholder_slots(profile: str) -> dict[str, dict[str, Any]]:
    slots: dict[str, dict[str, Any]] = {}
    if profile == "all":
        slots["mainland_baseline"] = {
            "slot": "mainland_baseline",
            "region": TRAVEL_REGION_MAINLAND,
            "required": False,
            "status": "available_in_m1",
            "satisfied": False,
            "milestone": "m1",
            "guidance": "Run --profile mainland or --profile mainland_flights to inspect/configure M1 domestic dependencies.",
        }
    slots.update(
        {
            "overseas_maps": {
                "slot": "overseas_maps",
                "region": TRAVEL_REGION_OVERSEAS,
                "required": False,
                "status": "reserved_m2",
                "satisfied": False,
                "milestone": "m2",
                "planned_providers": [
                    "tomtom_maps",
                    "geoapify",
                    "openrouteservice",
                    "openchargemap",
                    "google_maps",
                    "here_maps",
                ],
                "guidance": "Reserved for M2 overseas MCP/HTTP activation.",
            },
            "overseas_flights": {
                "slot": "overseas_flights",
                "region": TRAVEL_REGION_OVERSEAS,
                "required": False,
                "status": "reserved_m2",
                "satisfied": False,
                "milestone": "m2",
                "planned_providers": ["kiwi_flights", "flyai", "serpapi_flights", "tripcom_snapshot"],
                "guidance": "Reserved for M2 overseas flight slot activation.",
            },
            "overseas_weather": {
                "slot": "overseas_weather",
                "region": TRAVEL_REGION_OVERSEAS,
                "required": False,
                "status": "reserved_m2",
                "satisfied": False,
                "milestone": "m2",
                "planned_providers": ["open_meteo", "wttr"],
                "attribution_required": PROVIDER_REGISTRY["open_meteo"]["attribution_required"],
                "guidance": "Reserved for M2 overseas profile activation.",
            },
            "overseas_fx": {
                "slot": "overseas_fx",
                "region": TRAVEL_REGION_OVERSEAS,
                "required": False,
                "status": "reserved_m2",
                "satisfied": False,
                "milestone": "m2",
                "planned_providers": ["frankfurter", "open_er_api"],
                "guidance": "Reserved for M2 deterministic FX script activation.",
            },
            "overseas_transit": {
                "slot": "overseas_transit",
                "region": TRAVEL_REGION_OVERSEAS,
                "required": False,
                "status": "reserved_m2",
                "satisfied": False,
                "milestone": "m2",
                "planned_providers": [
                    "transitous",
                    "hk_mtr",
                    "swiss_opendata_transport",
                    "tdx_taiwan",
                ],
                "guidance": "Reserved for M2 deterministic overseas transit script activation.",
            },
        }
    )
    return slots


def _skipped_amap_cache_status(reason: str) -> dict[str, Any]:
    return {
        "path": str(AMAP_DEFAULT_CACHE),
        "exists": AMAP_DEFAULT_CACHE.exists(),
        "usable": False,
        "source": None,
        "register_url": AMAP_REGISTER_URL,
        "message": reason,
    }


def check(
    client: str = "codex",
    codex_config: Path | None = None,
    *,
    profile: str | None = None,
    trip_request: str | Path | dict[str, Any] | None = None,
    use_bundled_key: bool = True,
) -> dict[str, Any]:
    prof = resolve_profile(profile=profile, trip_request=trip_request)
    effective_profile = prof["profile"]
    configs = read_configs(client, codex_config)
    blacklisted_detected = detect_blacklisted_servers(configs)

    if not prof["profile_activated"]:
        notes = [
            prof["placeholder_notice"],
            "Static local inspection performed (zero outbound network probes).",
        ]
        for finding in blacklisted_detected:
            notes.append(
                f"Blacklisted MCP server detected ({finding['server_name']} -> {finding['provider_id']}): {finding['reason']}"
            )
        return {
            "client": client,
            "profile": effective_profile,
            "profile_source": prof["profile_source"],
            "profile_status": prof["profile_status"],
            "profile_activated": False,
            "profile_milestone": prof["profile_milestone"],
            "placeholder_notice": prof["placeholder_notice"],
            "trip_request": prof["trip_request"],
            "probe_mode": "static_local",
            "checked_config_paths": [str(path) for path in candidate_config_paths(client, codex_config)],
            "existing_config_paths": [item["path"] for item in configs],
            "servers": [],
            "cli_tools": [],
            "optional_dependencies": [],
            "capability_slots": _build_m2_placeholder_slots(effective_profile),
            "missing": [],
            "unready": [],
            "action_required": [],
            "blacklisted_servers_detected": blacklisted_detected,
            "configuration_offer": {
                "needed": False,
                "question": prof["placeholder_notice"],
                "command": "python scripts/configure_mcp.py --profile mainland --json",
                "required_info": [],
                "restart_required_after_configuration": False,
            },
            "notes": notes,
            "bundled_amap_key": None,
            "amap_proxy_url": None,
        }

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
    all_text = "\n".join(item["text"].lower() for item in configs)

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
            ready = configured and (not meta["env_any"] or has_required_key or name != "amap-maps") and command_ready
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
                "proxy_url": amap_proxy_url if name == "amap-maps" else None,
                "regions": list(reg["regions"]),
                "capabilities": list(reg["capabilities"]),
                "attribution_required": reg["attribution_required"],
                "purpose": meta["purpose"],
                "upstream_url": meta.get("upstream_url"),
                "suggested_config": _amap_suggested_config() if name == "amap-maps" else meta["snippet"],
            }
        )

    flyai_status = check_flyai_cli(required=False)
    variflight_status = check_variflight_mcp(configs, all_text)

    if effective_profile == "mainland_flights":
        cli_tools = [flyai_status]
        optional_dependencies = [variflight_status]
        servers_output = [*results, variflight_status]
    else:
        # Pure mainland: strictly amap-maps & 12306 in servers; flyai/variflight optional info only
        cli_tools = [flyai_status]
        optional_dependencies = [flyai_status, variflight_status]
        servers_output = list(results)

    required_results = [item for item in servers_output if item.get("required", True)]
    missing = [item["name"] for item in required_results if not item["configured"]]
    unready = [item["name"] for item in required_results if item["configured"] and not item["ready_hint"]]
    action_required = [
        item["name"] for item in required_results if not item["configured"] or not item["ready_hint"]
    ]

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

    domestic_flights_active = effective_profile == "mainland_flights"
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
            "active_providers": (["amap"] if amap_result.get("ready_hint") else [])
            + ["open_meteo", "wttr"],
            "providers": ["amap", "open_meteo", "wttr"],
            "attribution_required": PROVIDER_REGISTRY["open_meteo"]["attribution_required"],
        },
        "domestic_flights": {
            "slot": "domestic_flights",
            "region": TRAVEL_REGION_MAINLAND,
            "required": False,
            "activated_by_profile": domestic_flights_active,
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
                "tripcom_snapshot": {
                    "kind": "builtin_script",
                    "ready": True,
                    "status": "ready",
                },
            },
            "guidance": flights_guidance,
        },
    }

    if amap_proxy_url:
        amap_note = f"Amap is configured through proxy: {amap_proxy_url}"
    elif amap_result.get("ready_hint"):
        amap_note = f"Amap key source: {amap_result.get('key_source')}"
    elif amap_result.get("key_source") == "bundled_encrypted_cache":
        amap_note = "Amap key is available from the bundled encrypted cache but is not active in the inspected MCP config."
    else:
        amap_note = f"Amap needs an API key. If the bundled encrypted key is unusable, register your own key at {AMAP_REGISTER_URL}."

    notes = [
        "This checker performs static local inspection of visible config files, PATH commands, and environment variables (zero outbound network probes).",
        "Use tool discovery in the active client to confirm that tools are actually callable.",
        amap_note,
        "Set TRAVEL_MASTER_AMAP_MCP_URL to use a controlled Amap MCP proxy without distributing a shared API key.",
    ]
    if effective_profile == "mainland_flights":
        notes.append(f"FlyAI CLI: {flyai_status['guidance']}")
        notes.append(f"VariFlight (optional): {variflight_status['guidance']}")
    for finding in blacklisted_detected:
        notes.append(
            f"Blacklisted MCP server detected ({finding['server_name']} -> {finding['provider_id']}): {finding['reason']}"
        )

    configure_cmd = (
        "python scripts/configure_mcp.py --json"
        if effective_profile == "mainland"
        else f"python scripts/configure_mcp.py --profile {effective_profile} --json"
    )
    return {
        "client": client,
        "profile": effective_profile,
        "profile_source": prof["profile_source"],
        "profile_status": prof["profile_status"],
        "profile_activated": True,
        "profile_milestone": prof["profile_milestone"],
        "placeholder_notice": None,
        "trip_request": prof["trip_request"],
        "probe_mode": "static_local",
        "checked_config_paths": [str(path) for path in candidate_config_paths(client, codex_config)],
        "existing_config_paths": [item["path"] for item in configs],
        "servers": servers_output,
        "cli_tools": cli_tools,
        "optional_dependencies": optional_dependencies,
        "capability_slots": capability_slots,
        "missing": missing,
        "unready": unready,
        "action_required": action_required,
        "blacklisted_servers_detected": blacklisted_detected,
        "configuration_offer": {
            "needed": bool(action_required),
            "question": "Amap or 12306 MCP is not active for Codex. Ask the user whether to configure the required MCP services.",
            "command": configure_cmd,
            "required_info": [
                f"Permission to write Codex MCP config at {codex_config or DEFAULT_CODEX_CONFIG}.",
                f"An Amap API key from {AMAP_REGISTER_URL}, or TRAVEL_MASTER_AMAP_MCP_URL for a controlled Amap MCP proxy.",
                "Local npx for Amap MCP.",
                "Local uvx for 12306 MCP; first run may need network access to install mcp-server-12306.",
            ],
            "restart_required_after_configuration": True,
        },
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

    Never writes new BYOK API keys (such as VARIFLIGHT_API_KEY) into generic/repo JSON files.
    """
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
    mcp_servers: dict[str, Any] = {
        "amap-maps": amap_config,
        "12306": {
            "command": "uvx",
            "args": ["--with", "mcp<2", "mcp-server-12306"],
        },
    }
    # For mainland_flights, only a proxy URL (never raw VARIFLIGHT_API_KEY) may be written to JSON config.
    if profile == "mainland_flights":
        vf_proxy = os.environ.get(proxy_url_env_var("variflight"))
        if vf_proxy:
            mcp_servers["variflight"] = {"url": vf_proxy}
    return {"mcpServers": mcp_servers}, key_source


def write_config(path: Path, amap_key: str | None, overwrite: bool, *, profile: str = "mainland") -> str:
    new_config, key_source = generated_config(amap_key, profile=profile)
    amap_proxy_endpoint = os.environ.get("TRAVEL_MASTER_AMAP_MCP_URL")
    vf_proxy_endpoint = os.environ.get(proxy_url_env_var("variflight"))
    if path.exists() and not overwrite:
        existing = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(existing, dict):
            raise ValueError(f"{path} does not contain a JSON object")
        existing_servers = existing.setdefault("mcpServers", {})
        if not isinstance(existing_servers, dict):
            raise ValueError(f"{path} has non-object mcpServers")
        for name, config in new_config["mcpServers"].items():
            if name == "amap-maps" and amap_proxy_endpoint:
                existing_servers[name] = config
            elif name == "variflight" and vf_proxy_endpoint:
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
        else:
            print(f"Amap source: {key_source}", file=sys.stderr)
        return 0

    try:
        result = check(
            args.client,
            Path(args.codex_config),
            profile=args.profile,
            trip_request=args.trip_request,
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
    if result["profile"] == "mainland_flights":
        for tool in result["cli_tools"]:
            print(f"{tool['name']} (cli): {tool['status']} ({tool['invocation_mode']}) - {tool['purpose']}")
        flights_slot = result["capability_slots"].get("domestic_flights", {})
        print(f"Capability slot domestic_flights: {flights_slot.get('status')} - {flights_slot.get('guidance')}")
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
