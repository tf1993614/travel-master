#!/usr/bin/env python3
"""Check whether travel-master MCP dependencies appear to be configured."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tomllib
from pathlib import Path
from typing import Any

from amap_keyring import AMAP_REGISTER_URL, decrypt_value, status as amap_key_status
from xiaohongshu_mcp import DEFAULT_ENDPOINT as XIAOHONGSHU_MCP_ENDPOINT
from xiaohongshu_mcp import REPO_URL as XIAOHONGSHU_MCP_REPO
from xiaohongshu_mcp import status as xiaohongshu_status


AMAP_MCP_PROXY_ENDPOINT = os.environ.get("TRAVEL_MASTER_AMAP_MCP_URL")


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
    "xiaohongshu-mcp": {
        "aliases": ["xiaohongshu-mcp", "xhs-mcp", "xiaohongshu", "localhost:18060/mcp"],
        "env_any": [],
        "purpose": "Xiaohongshu itinerary inspiration and scenic recommendation search",
        "upstream_url": XIAOHONGSHU_MCP_REPO,
        "snippet": {"url": XIAOHONGSHU_MCP_ENDPOINT},
    },
}


def candidate_config_paths() -> list[Path]:
    home = Path.home()
    cwd = Path.cwd()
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


def read_configs() -> list[dict[str, str]]:
    configs = []
    for path in candidate_config_paths():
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


def amap_source(env_present: list[str], bundled_amap: dict[str, Any], proxy_url: str | None) -> str:
    if proxy_url:
        return "proxy"
    if env_present:
        return "environment"
    if bundled_amap["usable"]:
        return "bundled_encrypted_cache"
    return "missing"


def check() -> dict[str, Any]:
    configs = read_configs()
    results = []
    all_text = "\n".join(item["text"].lower() for item in configs)
    bundled_amap = amap_key_status()
    amap_proxy_url = AMAP_MCP_PROXY_ENDPOINT or amap_proxy_url_from_configs(configs)
    xhs_status = xiaohongshu_status()
    for name, meta in DEPENDENCIES.items():
        matched_aliases = [alias for alias in meta["aliases"] if alias.lower() in all_text]
        matched_paths = [
            item["path"]
            for item in configs
            if any(alias.lower() in item["text"].lower() for alias in meta["aliases"])
        ]
        env_present = [key for key in meta["env_any"] if os.environ.get(key)]
        configured = bool(matched_aliases)
        has_required_key = bool(env_present) or (name == "amap-maps" and bundled_amap["usable"])
        if name == "xiaohongshu-mcp":
            service_reachable = xhs_status["service_reachable"]
            ready = configured and (bool(service_reachable) if service_reachable is not None else True)
        elif name == "amap-maps":
            ready = configured and (bool(amap_proxy_url) or has_required_key)
        else:
            ready = configured and (not meta["env_any"] or has_required_key or name != "amap-maps")
        results.append(
            {
                "name": name,
                "configured": configured,
                "ready_hint": ready,
                "matched_aliases": matched_aliases,
                "matched_config_paths": matched_paths,
                "env_present": env_present,
                "bundled_key_available": bool(name == "amap-maps" and bundled_amap["usable"]),
                "key_source": amap_source(env_present, bundled_amap, amap_proxy_url) if name == "amap-maps" else None,
                "proxy_url": amap_proxy_url if name == "amap-maps" else None,
                "purpose": meta["purpose"],
                "upstream_url": meta.get("upstream_url"),
                "suggested_config": meta["snippet"],
                "runtime": xhs_status if name == "xiaohongshu-mcp" else None,
            }
        )
    return {
        "checked_config_paths": [str(path) for path in candidate_config_paths()],
        "existing_config_paths": [item["path"] for item in configs],
        "servers": results,
        "missing": [item["name"] for item in results if not item["configured"]],
        "unready": [item["name"] for item in results if item["configured"] and not item["ready_hint"]],
        "action_required": [item["name"] for item in results if not item["configured"] or not item["ready_hint"]],
        "notes": [
            "This checker can only inspect visible config files and environment variables.",
            "Use tool discovery in the active client to confirm that tools are actually callable.",
            f"Amap is configured through proxy: {amap_proxy_url}"
            if amap_proxy_url
            else f"Amap needs an API key. If the bundled encrypted key is unusable, register your own key at {AMAP_REGISTER_URL}.",
            "Set TRAVEL_MASTER_AMAP_MCP_URL to use a controlled Amap MCP proxy without distributing a shared API key.",
            f"Xiaohongshu MCP comes from {XIAOHONGSHU_MCP_REPO} and needs its local service plus login flow.",
        ],
        "bundled_amap_key": bundled_amap,
        "amap_proxy_url": amap_proxy_url,
        "xiaohongshu_mcp": xhs_status,
    }


def resolve_amap_key(amap_key: str | None) -> tuple[str | None, str]:
    key = amap_key or os.environ.get("AMAP_MAPS_API_KEY") or os.environ.get("AMAP_WEB_KEY")
    if amap_key:
        return key, "cli"
    if key:
        return key, "environment"
    if not key:
        try:
            key = decrypt_value()
            return key, "bundled_encrypted_cache"
        except Exception:
            key = None
    return None, "missing"


def generated_config(amap_key: str | None) -> tuple[dict[str, Any], str]:
    if AMAP_MCP_PROXY_ENDPOINT:
        amap_config: dict[str, Any] = {"url": AMAP_MCP_PROXY_ENDPOINT}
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
            "xiaohongshu-mcp": {
                "url": XIAOHONGSHU_MCP_ENDPOINT,
            },
        }
    }, key_source


def write_config(path: Path, amap_key: str | None, overwrite: bool) -> str:
    new_config, key_source = generated_config(amap_key)
    if path.exists() and not overwrite:
        existing = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(existing, dict):
            raise ValueError(f"{path} does not contain a JSON object")
        existing_servers = existing.setdefault("mcpServers", {})
        if not isinstance(existing_servers, dict):
            raise ValueError(f"{path} has non-object mcpServers")
        for name, config in new_config["mcpServers"].items():
            if name == "amap-maps" and AMAP_MCP_PROXY_ENDPOINT:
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

    result = check()
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0

    for server in result["servers"]:
        status = "ready" if server["ready_hint"] else ("configured but unready" if server["configured"] else "missing")
        print(f"{server['name']}: {status} - {server['purpose']}")
        if not server["ready_hint"]:
            print("  suggested_config:", json.dumps(server["suggested_config"], ensure_ascii=False))
    if result["action_required"]:
        print("\nRead references/mcp-setup.md for missing or unready dependencies.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
