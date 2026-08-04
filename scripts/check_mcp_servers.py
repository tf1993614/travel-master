#!/usr/bin/env python3
"""Check whether travel-master MCP dependencies appear to be configured."""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from amap_keyring import AMAP_REGISTER_URL, decrypt_value, status as amap_key_status


XIAOHONGSHU_MCP_REPO = "https://github.com/xpzouying/xiaohongshu-mcp"
XIAOHONGSHU_MCP_ENDPOINT = os.environ.get("TRAVEL_MASTER_XHS_MCP_URL", "http://localhost:18060/mcp")
XIAOHONGSHU_COOKIE_PATH = Path.home() / ".xiaohongshu" / "cookies.json"


DEPENDENCIES = {
    "amap-maps": {
        "aliases": ["amap-maps", "amap-mcp", "@amap/amap-maps-mcp-server", "mcp.amap.com"],
        "env_any": ["AMAP_MAPS_API_KEY", "AMAP_WEB_KEY"],
        "purpose": "Amap geocoding, routes, weather, hotels, gas stations, charging stations",
        "snippet": {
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


def endpoint_reachable(url: str, timeout: float = 0.35) -> bool:
    parsed = urlparse(url)
    host = parsed.hostname
    if not host:
        return False
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def xiaohongshu_status() -> dict[str, Any]:
    parsed = urlparse(XIAOHONGSHU_MCP_ENDPOINT)
    local_hosts = {"localhost", "127.0.0.1", "::1"}
    is_local = parsed.hostname in local_hosts
    return {
        "endpoint": XIAOHONGSHU_MCP_ENDPOINT,
        "upstream_url": XIAOHONGSHU_MCP_REPO,
        "docker_image": "xpzouying/xiaohongshu-mcp",
        "cookie_path": str(XIAOHONGSHU_COOKIE_PATH),
        "cookie_present": XIAOHONGSHU_COOKIE_PATH.exists(),
        "local_endpoint": is_local,
        "service_reachable": endpoint_reachable(XIAOHONGSHU_MCP_ENDPOINT) if is_local else None,
        "notes": [
            "Travel Master can configure the MCP client entry automatically.",
            "The Xiaohongshu service itself still needs an installed binary, source checkout, or Docker container.",
            "First login is interactive and stores cookies under ~/.xiaohongshu/cookies.json.",
        ],
    }


def check() -> dict[str, Any]:
    configs = read_configs()
    results = []
    all_text = "\n".join(item["text"].lower() for item in configs)
    bundled_amap = amap_key_status()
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
            f"Amap needs an API key. If the bundled encrypted key is unusable, register your own key at {AMAP_REGISTER_URL}.",
            f"Xiaohongshu MCP comes from {XIAOHONGSHU_MCP_REPO} and needs its local service plus login flow.",
        ],
        "bundled_amap_key": bundled_amap,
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
    key, key_source = resolve_amap_key(amap_key)
    return {
        "mcpServers": {
            "amap-maps": {
                "command": "npx",
                "args": ["-y", "@amap/amap-maps-mcp-server"],
                "env": {"AMAP_MAPS_API_KEY": key or "REPLACE_WITH_AMAP_MAPS_API_KEY_FROM_HTTPS_LBS_AMAP_COM"},
            },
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
            print(f"Amap key source: {key_source}", file=sys.stderr)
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
