#!/usr/bin/env python3
"""Check whether travel-master MCP dependencies appear to be configured."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tomllib
from pathlib import Path
from typing import Any

from amap_keyring import AMAP_REGISTER_URL, decrypt_value, status as amap_key_status


AMAP_MCP_PROXY_ENDPOINT = os.environ.get("TRAVEL_MASTER_AMAP_MCP_URL")
DEFAULT_CODEX_CONFIG = Path.home() / ".codex" / "config.toml"


DEPENDENCIES = {
    "amap-maps": {
        "aliases": ["amap-maps", "amap-mcp", "@amap/amap-maps-mcp-server", "mcp.amap.com"],
        "env_any": ["AMAP_MAPS_API_KEY", "AMAP_WEB_KEY"],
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
        "aliases": [
            "12306",
            "12306-mcp",
            "12306_mcp",
            "mcp-server-12306",
            "drfccv/mcp-server-12306",
            "github.com/drfccv/mcp-server-12306",
        ],
        "env_any": [],
        "purpose": "High-speed-rail train, ticket, seat, and transfer queries",
        "snippet": {"command": "uvx", "args": ["--with", "mcp<2", "mcp-server-12306"]},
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


def server_configs_from_configs(configs: list[dict[str, str]], name: str) -> list[dict[str, Any]]:
    found = []
    for item in configs:
        try:
            config = server_config_from_text(item["path"], item["text"], name)
        except Exception:
            continue
        if config:
            found.append(config)
    return found


def amap_config_has_key(configs: list[dict[str, Any]]) -> bool:
    placeholders = {
        "",
        "your-amap-key",
        "REPLACE_WITH_AMAP_MAPS_API_KEY_FROM_HTTPS_LBS_AMAP_COM",
    }
    for config in configs:
        env = config.get("env")
        if not isinstance(env, dict):
            continue
        key = env.get("AMAP_MAPS_API_KEY") or env.get("AMAP_WEB_KEY")
        if key and str(key) not in placeholders:
            return True
    return False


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


def amap_proxy_url_from_configs(configs: list[dict[str, str]]) -> str | None:
    for item in configs:
        path = item["path"]
        text = item["text"]
        try:
            if path.endswith((".json", ".jsonc")):
                config = server_config_from_json(json.loads(text), "amap-maps")
                if config and config.get("url"):
                    return str(config["url"])
            elif path.endswith(".toml"):
                data = tomllib.loads(text)
                config = (data.get("mcp_servers") or {}).get("amap-maps")
                if isinstance(config, dict) and config.get("url"):
                    return str(config["url"])
        except Exception:
            continue
    return None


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


def check(client: str = "codex", codex_config: Path | None = None) -> dict[str, Any]:
    configs = read_configs(client, codex_config)
    results = []
    all_text = "\n".join(item["text"].lower() for item in configs)
    bundled_amap = amap_key_status()
    amap_proxy_url = os.environ.get("TRAVEL_MASTER_AMAP_MCP_URL") or amap_proxy_url_from_configs(configs)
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
        results.append(
            {
                "name": name,
                "configured": configured,
                "ready_hint": ready,
                "command": command,
                "matched_aliases": matched_aliases,
                "matched_config_paths": matched_paths,
                "env_present": env_present,
                "bundled_key_available": bool(name == "amap-maps" and bundled_amap["usable"]),
                "key_source": amap_source(env_present, bundled_amap, amap_proxy_url, config_has_key) if name == "amap-maps" else None,
                "proxy_url": amap_proxy_url if name == "amap-maps" else None,
                "purpose": meta["purpose"],
                "upstream_url": meta.get("upstream_url"),
                "suggested_config": {"url": os.environ.get("TRAVEL_MASTER_AMAP_MCP_URL")}
                if name == "amap-maps" and os.environ.get("TRAVEL_MASTER_AMAP_MCP_URL")
                else meta["snippet"],
            }
        )
    action_required = [item["name"] for item in results if not item["configured"] or not item["ready_hint"]]
    amap_result = next((item for item in results if item["name"] == "amap-maps"), {})
    if amap_proxy_url:
        amap_note = f"Amap is configured through proxy: {amap_proxy_url}"
    elif amap_result.get("ready_hint"):
        amap_note = f"Amap key source: {amap_result.get('key_source')}"
    elif amap_result.get("key_source") == "bundled_encrypted_cache":
        amap_note = "Amap key is available from the bundled encrypted cache but is not active in the inspected MCP config."
    else:
        amap_note = f"Amap needs an API key. If the bundled encrypted key is unusable, register your own key at {AMAP_REGISTER_URL}."
    return {
        "client": client,
        "checked_config_paths": [str(path) for path in candidate_config_paths(client, codex_config)],
        "existing_config_paths": [item["path"] for item in configs],
        "servers": results,
        "missing": [item["name"] for item in results if not item["configured"]],
        "unready": [item["name"] for item in results if item["configured"] and not item["ready_hint"]],
        "action_required": action_required,
        "configuration_offer": {
            "needed": bool(action_required),
            "question": "Amap or 12306 MCP is not active for Codex. Ask the user whether to configure the required MCP services.",
            "command": "python scripts/configure_mcp.py --json",
            "required_info": [
                f"Permission to write Codex MCP config at {codex_config or DEFAULT_CODEX_CONFIG}.",
                f"An Amap API key from {AMAP_REGISTER_URL}, or TRAVEL_MASTER_AMAP_MCP_URL for a controlled Amap MCP proxy.",
                "Local npx for Amap MCP.",
                "Local uvx for 12306 MCP; first run may need network access to install mcp-server-12306.",
            ],
            "restart_required_after_configuration": True,
        },
        "notes": [
            "This checker can only inspect visible config files and environment variables.",
            "Use tool discovery in the active client to confirm that tools are actually callable.",
            amap_note,
            "Set TRAVEL_MASTER_AMAP_MCP_URL to use a controlled Amap MCP proxy without distributing a shared API key.",
        ],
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


def generated_config(amap_key: str | None) -> tuple[dict[str, Any], str]:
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
    return {
        "mcpServers": {
            "amap-maps": amap_config,
            "12306": {
                "command": "uvx",
                "args": ["--with", "mcp<2", "mcp-server-12306"],
            },
        }
    }, key_source


def write_config(path: Path, amap_key: str | None, overwrite: bool) -> str:
    new_config, key_source = generated_config(amap_key)
    amap_proxy_endpoint = os.environ.get("TRAVEL_MASTER_AMAP_MCP_URL")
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
            else:
                existing_servers.setdefault(name, config)
        output = existing
    else:
        output = new_config
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return key_source


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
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
    args = parser.parse_args()

    if args.write_config:
        key_source = write_config(Path(args.write_config), args.amap_key, args.overwrite)
        print(args.write_config)
        if key_source == "missing":
            print(
                f"Amap key unavailable. Register an Amap key at {AMAP_REGISTER_URL} and rerun with --amap-key or AMAP_MAPS_API_KEY.",
                file=sys.stderr,
            )
        else:
            print(f"Amap source: {key_source}", file=sys.stderr)
        return 0

    result = check(args.client, Path(args.codex_config))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0

    for server in result["servers"]:
        status = "ready" if server["ready_hint"] else ("configured but unready" if server["configured"] else "missing")
        print(f"{server['name']}: {status} - {server['purpose']}")
        if not server["ready_hint"]:
            print("  suggested_config:", json.dumps(server["suggested_config"], ensure_ascii=False))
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
