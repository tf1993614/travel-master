#!/usr/bin/env python3
"""Configure Codex MCP dependencies for the travel-master skill.

Supports tiered regional profiles (`mainland`, `mainland_flights`, `overseas`,
`all`) and `--trip-request` profile derivation, with profile-isolated
non-destructive TOML updates and zero secret leakage to stdout/stderr.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Iterable

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from check_mcp_servers import (  # noqa: E402
    AMAP_REGISTER_URL,
    DEFAULT_CODEX_CONFIG,
    GOOGLE_MAPS_MCP_URL,
    HERE_MAPS_MCP_URL,
    KIWI_FLIGHTS_MCP_URL,
    OVERSEAS_MCP_DEPENDENCIES,
    OVERSEAS_MCP_SERVER_ORDER,
    PROFILE_MANAGED_SERVERS,
    SERPAPI_MCP_URL,
    VALID_PROFILES,
    VARIFLIGHT_PLACEHOLDERS,
    check_flyai_cli,
    check_overseas_mcp_server,
    resolve_amap_key,
    resolve_overseas_mcp_credentials,
    resolve_profile,
    resolve_variflight_credentials,
    server_config_has_key,
    server_configs_from_configs,
    server_proxy_url_from_configs,
)


MANAGED_SERVERS = ("amap-maps", "12306")
MANAGED_COMMENT = "# Managed by travel-master. Edit with scripts/configure_mcp.py."
RESTART_INSTRUCTION = "Restart the current Codex agent/session so MCP server changes are loaded."


def toml_string(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def toml_array(values: list[str]) -> str:
    return "[" + ", ".join(toml_string(item) for item in values) + "]"


def format_server_key(name: str) -> str:
    """Format a TOML key segment under `mcp_servers` (keep numeric IDs like `12306` quoted)."""
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", name):
        return name
    return toml_string(name)


def managed_section_pattern(name: str) -> re.Pattern[str]:
    bare = re.escape(name)
    quoted = re.escape(json.dumps(name))
    single_quoted = re.escape(f"'{name}'")
    return re.compile(rf"^mcp_servers\.(?:{bare}|{quoted}|{single_quoted})(?:\.|$)")


def is_toml_header(line: str) -> bool:
    return bool(re.match(r"^\s*\[[^\]]+\]", line))


def header_name(line: str) -> str:
    match = re.match(r"^\s*\[([^\]]+)\]", line)
    return match.group(1).replace(" ", "") if match else ""


def is_managed_header(line: str, managed_servers: Iterable[str] = MANAGED_SERVERS) -> bool:
    section = header_name(line)
    return any(managed_section_pattern(name).match(section) for name in managed_servers)


def strip_managed_sections(text: str, managed_servers: Iterable[str] = MANAGED_SERVERS) -> str:
    targets = tuple(managed_servers)
    output: list[str] = []
    skip = False
    for line in text.splitlines():
        if line.strip() == MANAGED_COMMENT:
            continue
        if is_toml_header(line):
            skip = is_managed_header(line, targets)
        if not skip:
            output.append(line)
    stripped = "\n".join(output)
    stripped = re.sub(r"\n{3,}", "\n\n", stripped).strip("\n")
    return stripped + "\n" if stripped else ""


def _overseas_codex_servers() -> dict[str, dict[str, Any]]:
    """Build conditional overseas Codex MCP server configs strictly from env/keyless defaults."""
    servers: dict[str, dict[str, Any]] = {}

    _k, kiwi_proxy, _src = resolve_overseas_mcp_credentials("kiwi-flights")
    servers["kiwi-flights"] = {"url": kiwi_proxy or KIWI_FLIGHTS_MCP_URL}

    tt_key, tt_proxy, _src = resolve_overseas_mcp_credentials("tomtom-maps")
    if tt_proxy:
        servers["tomtom-maps"] = {"url": tt_proxy}
    elif tt_key:
        servers["tomtom-maps"] = {
            "command": "npx",
            "args": ["-y", "@tomtom-org/tomtom-mcp"],
            "env": {"TOMTOM_API_KEY": tt_key},
        }

    gm_key, gm_proxy, _src = resolve_overseas_mcp_credentials("google-maps")
    if gm_proxy:
        servers["google-maps"] = {"url": gm_proxy}
    elif gm_key:
        servers["google-maps"] = {
            "url": GOOGLE_MAPS_MCP_URL,
            "http_headers": {"X-Goog-Api-Key": gm_key},
        }

    here_key, here_proxy, _src = resolve_overseas_mcp_credentials("here-maps")
    if here_proxy:
        servers["here-maps"] = {"url": here_proxy}
    elif here_key:
        servers["here-maps"] = {
            "url": HERE_MAPS_MCP_URL,
            "http_headers": {"Authorization": f"Bearer {here_key}"},
        }

    sp_key, sp_proxy, _src = resolve_overseas_mcp_credentials("serpapi")
    if sp_proxy:
        servers["serpapi"] = {"url": sp_proxy}
    elif sp_key:
        servers["serpapi"] = {
            "url": SERPAPI_MCP_URL,
            "http_headers": {"Authorization": f"Bearer {sp_key}"},
        }

    return servers


def codex_servers(
    amap_key: str | None,
    use_bundled_key: bool = True,
    *,
    profile: str = "mainland",
) -> tuple[dict[str, dict[str, Any]], str, list[str]]:
    if profile not in VALID_PROFILES:
        return {}, "not_applicable", []

    if profile == "overseas":
        return _overseas_codex_servers(), "not_applicable", []

    proxy_url = os.environ.get("TRAVEL_MASTER_AMAP_MCP_URL")
    if proxy_url:
        amap_config: dict[str, Any] = {"url": proxy_url}
        key_source = "proxy"
    else:
        key, key_source = resolve_amap_key(amap_key, use_bundled_key=use_bundled_key)
        if not key:
            return {}, "missing", [
                f"Provide an Amap API key from {AMAP_REGISTER_URL} with --amap-key or AMAP_MAPS_API_KEY.",
                "Alternatively set TRAVEL_MASTER_AMAP_MCP_URL to a controlled Amap MCP proxy URL.",
            ]
        amap_config = {
            "command": "npx",
            "args": ["-y", "@amap/amap-maps-mcp-server"],
            "env": {"AMAP_MAPS_API_KEY": key},
        }

    servers: dict[str, dict[str, Any]] = {
        "amap-maps": amap_config,
        "12306": {
            "command": "uvx",
            "args": ["--with", "mcp<2", "mcp-server-12306"],
        },
    }

    # In mainland_flights / all:
    # - flyai is a local CLI tool and is NEVER written as a Codex TOML MCP section.
    # - variflight is optional BYOK; only written when TRAVEL_MASTER_VARIFLIGHT_MCP_URL
    #   or VARIFLIGHT_API_KEY is supplied in the environment.
    if profile in ("mainland_flights", "all"):
        vf_key, vf_proxy, _vf_source = resolve_variflight_credentials()
        if vf_proxy:
            servers["variflight"] = {"url": vf_proxy}
        elif vf_key:
            servers["variflight"] = {
                "command": "npx",
                "args": ["-y", "@variflight-ai/variflight-mcp"],
                "env": {"VARIFLIGHT_API_KEY": vf_key},
            }

    if profile == "all":
        servers.update(_overseas_codex_servers())

    return servers, key_source, []


def render_server_section(name: str, config: dict[str, Any]) -> str:
    key_seg = format_server_key(name)
    header = f"[mcp_servers.{key_seg}]"
    lines = [header]
    if config.get("url"):
        lines.append(f"url = {toml_string(str(config['url']))}")
    else:
        lines.append(f"command = {toml_string(str(config['command']))}")
        lines.append(f"args = {toml_array([str(item) for item in config.get('args', [])])}")
    http_headers = config.get("http_headers")
    if isinstance(http_headers, dict) and http_headers:
        lines.append("")
        lines.append(f"[mcp_servers.{key_seg}.http_headers]")
        for key, value in sorted(http_headers.items()):
            lines.append(f"{format_server_key(str(key))} = {toml_string(str(value))}")
    env = config.get("env")
    if isinstance(env, dict) and env:
        lines.append("")
        lines.append(f"[mcp_servers.{key_seg}.env]")
        for key, value in sorted(env.items()):
            lines.append(f"{key} = {toml_string(str(value))}")
    return "\n".join(lines)


def render_managed_sections(
    servers: dict[str, dict[str, Any]],
    order: Iterable[str] | None = None,
) -> str:
    parts = [MANAGED_COMMENT]
    ordered_names = list(order) if order is not None else list(servers.keys())
    for name in ordered_names:
        if name in servers:
            parts.append(render_server_section(name, servers[name]))
    return "\n\n".join(parts).rstrip() + "\n"


def merge_codex_config(
    existing_text: str,
    servers: dict[str, dict[str, Any]],
    *,
    managed_servers: Iterable[str] | None = None,
) -> str:
    targets = tuple(managed_servers) if managed_servers is not None else tuple(servers.keys())
    base = strip_managed_sections(existing_text, targets).rstrip()
    managed = render_managed_sections(servers, order=targets).rstrip()
    if base:
        return base + "\n\n" + managed + "\n"
    return managed + "\n"


def _inspect_optional_variflight_state(
    codex_config: Path,
    old_text: str,
    servers: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    vf_key, vf_proxy, vf_source = resolve_variflight_credentials()
    if "variflight" in servers:
        return {
            "name": "variflight",
            "provider_id": "variflight",
            "required": False,
            "configured": True,
            "written": True,
            "preserved": False,
            "key_source": vf_source,
            "status": "configured",
            "guidance": f"Optional VariFlight MCP written to Codex config (source: {vf_source}).",
        }
    configs = [{"path": str(codex_config), "text": old_text}] if old_text else []
    parsed = server_configs_from_configs(configs, "variflight", aliases=("variflight-mcp",))
    existing_proxy = server_proxy_url_from_configs(configs, "variflight", aliases=("variflight-mcp",))
    existing_key = server_config_has_key(parsed, ["VARIFLIGHT_API_KEY"], VARIFLIGHT_PLACEHOLDERS)
    if parsed and (existing_proxy or existing_key):
        src = "proxy" if existing_proxy else "config"
        return {
            "name": "variflight",
            "provider_id": "variflight",
            "required": False,
            "configured": True,
            "written": False,
            "preserved": True,
            "key_source": src,
            "status": "preserved_existing",
            "guidance": f"Preserved existing user-configured VariFlight MCP section (source: {src}).",
        }
    return {
        "name": "variflight",
        "provider_id": "variflight",
        "required": False,
        "configured": False,
        "written": False,
        "preserved": False,
        "key_source": "missing",
        "status": "optional_degraded",
        "guidance": (
            "Optional VariFlight BYOK key/proxy not set; skipped without blocking. "
            "Use keyless Fliggy FlyAI CLI or Trip.com offline snapshots (`scripts/tripcom_scraper.py`), "
            "or set VARIFLIGHT_API_KEY / TRAVEL_MASTER_VARIFLIGHT_MCP_URL."
        ),
    }


def _inspect_optional_overseas_states(
    codex_config: Path,
    old_text: str,
    servers: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    configs = [{"path": str(codex_config), "text": old_text}] if old_text else []
    states: list[dict[str, Any]] = []
    for srv_name in OVERSEAS_MCP_SERVER_ORDER:
        meta = OVERSEAS_MCP_DEPENDENCIES[srv_name]
        _key, _proxy, env_src = resolve_overseas_mcp_credentials(srv_name)
        if srv_name in servers:
            states.append(
                {
                    "name": srv_name,
                    "provider_id": meta["provider_id"],
                    "required": False,
                    "configured": True,
                    "written": True,
                    "preserved": False,
                    "key_source": env_src,
                    "status": "configured",
                    "guidance": f"Overseas MCP {srv_name} written to Codex config (source: {env_src}).",
                }
            )
            continue
        existing = check_overseas_mcp_server(srv_name, configs)
        if existing["configured"] and (existing["credentials_available"] or existing["keyless_supported"]):
            states.append(
                {
                    "name": srv_name,
                    "provider_id": meta["provider_id"],
                    "required": False,
                    "configured": True,
                    "written": False,
                    "preserved": True,
                    "key_source": existing["key_source"],
                    "status": "preserved_existing",
                    "guidance": f"Preserved existing user-configured {srv_name} MCP section (source: {existing['key_source']}).",
                }
            )
        else:
            states.append(
                {
                    "name": srv_name,
                    "provider_id": meta["provider_id"],
                    "required": False,
                    "configured": False,
                    "written": False,
                    "preserved": False,
                    "key_source": "missing",
                    "status": "optional_degraded",
                    "guidance": existing["guidance"],
                }
            )
    return states


def configure_codex_mcp(
    codex_config: Path,
    amap_key: str | None,
    use_bundled_key: bool = True,
    *,
    profile: str | None = None,
    trip_request: str | Path | dict[str, Any] | None = None,
) -> dict[str, Any]:
    prof = resolve_profile(profile=profile, trip_request=trip_request)
    effective_profile = prof["profile"]
    managed_for_profile = list(PROFILE_MANAGED_SERVERS.get(effective_profile, ()))

    if not prof["profile_activated"]:
        return {
            "target": "codex",
            "path": str(codex_config),
            "profile": effective_profile,
            "profile_source": prof["profile_source"],
            "profile_status": prof["profile_status"],
            "profile_activated": False,
            "profile_milestone": prof["profile_milestone"],
            "placeholder_notice": prof["placeholder_notice"],
            "trip_request": prof["trip_request"],
            "managed_servers": managed_for_profile,
            "changed": False,
            "configured": False,
            "key_source": None,
            "servers_written": [],
            "optional_servers": [],
            "cli_tools": [],
            "required_info": [],
            "notes": [prof["placeholder_notice"]],
            "restart_required": False,
            "restart_instruction": RESTART_INSTRUCTION,
        }

    servers, key_source, required_info = codex_servers(
        amap_key,
        use_bundled_key=use_bundled_key,
        profile=effective_profile,
    )
    old_text = codex_config.read_text(encoding="utf-8") if codex_config.exists() else ""

    cli_tools: list[dict[str, Any]] = []
    optional_servers: list[dict[str, Any]] = []
    notes: list[str] = []
    if effective_profile in ("mainland_flights", "overseas", "all"):
        flyai_info = check_flyai_cli(required=False)
        cli_tools.append(flyai_info)
        notes.append("Fliggy FlyAI is a local CLI tool and is never written to Codex config.toml.")
    if effective_profile in ("mainland_flights", "all"):
        vf_state = _inspect_optional_variflight_state(codex_config, old_text, servers)
        optional_servers.append(vf_state)
        notes.append(vf_state["guidance"])
    if effective_profile in ("overseas", "all"):
        ov_states = _inspect_optional_overseas_states(codex_config, old_text, servers)
        optional_servers.extend(ov_states)
        for st in ov_states:
            if st["written"] or st["preserved"]:
                notes.append(st["guidance"])
        notes.append(
            "Pure Python overseas fallback scripts (`scripts/overseas_maps.py`, `scripts/fx_rates.py`, "
            "`scripts/overseas_transit.py`, `scripts/open_meteo_weather.py`) read optional env vars directly and are never written to Codex config.toml."
        )

    result: dict[str, Any] = {
        "target": "codex",
        "path": str(codex_config),
        "profile": effective_profile,
        "profile_source": prof["profile_source"],
        "profile_status": prof["profile_status"],
        "profile_activated": True,
        "profile_milestone": prof["profile_milestone"],
        "placeholder_notice": None,
        "trip_request": prof["trip_request"],
        "managed_servers": managed_for_profile,
        "changed": False,
        "configured": False,
        "key_source": key_source,
        "servers_written": [],
        "optional_servers": optional_servers,
        "cli_tools": cli_tools,
        "required_info": required_info,
        "notes": notes,
        "restart_required": False,
        "restart_instruction": RESTART_INSTRUCTION,
    }
    if required_info:
        return result

    servers_written = list(servers.keys())
    new_text = merge_codex_config(old_text, servers, managed_servers=servers_written)
    changed = new_text != old_text
    if changed:
        codex_config.parent.mkdir(parents=True, exist_ok=True)
        codex_config.write_text(new_text, encoding="utf-8")
    result.update(
        {
            "changed": changed,
            "configured": True,
            "servers_written": servers_written,
            "restart_required": changed,
        }
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    parser.add_argument(
        "--profile",
        choices=list(VALID_PROFILES),
        default=None,
        help="dependency profile to configure (default: mainland, or derived from --trip-request)",
    )
    parser.add_argument(
        "--trip-request",
        help="path to a trip request or normalized Trip Bundle JSON used to derive profile",
    )
    parser.add_argument(
        "--codex-config",
        default=str(DEFAULT_CODEX_CONFIG),
        help="Codex config.toml path to create or merge",
    )
    parser.add_argument("--amap-key", help="Amap API key to place in Codex config")
    parser.add_argument(
        "--no-bundled-amap-key",
        action="store_true",
        help="do not use assets/amap_key.enc.json as an Amap key source",
    )
    args = parser.parse_args(argv)

    try:
        result = configure_codex_mcp(
            Path(args.codex_config),
            args.amap_key,
            use_bundled_key=not args.no_bundled_amap_key,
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

    if result["configured"]:
        status = "Updated" if result["changed"] else "Already configured"
        print(f"{status}: {result['path']}")
        if result["key_source"] not in (None, "not_applicable"):
            print(f"Amap source: {result['key_source']}")
        print(f"Servers written: {', '.join(result['servers_written'])}")
        for note in result["notes"]:
            print(f"Note: {note}")
        if result["restart_required"]:
            print(result["restart_instruction"])
    else:
        print("Codex MCP config was not written.")
        for item in result["required_info"]:
            print(f"Required: {item}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
