#!/usr/bin/env python3
"""First-run workspace bootstrap for the travel-master skill."""

from __future__ import annotations

import argparse
import json
import platform
from pathlib import Path
from typing import Any

from check_mcp_servers import XIAOHONGSHU_MCP_ENDPOINT, XIAOHONGSHU_MCP_REPO, write_config, xiaohongshu_status


def current_platform_assets() -> dict[str, str | None]:
    system = platform.system().lower()
    machine = platform.machine().lower()
    if system == "linux" and machine in {"x86_64", "amd64"}:
        suffix = "linux-amd64"
    elif system == "darwin" and machine in {"arm64", "aarch64"}:
        suffix = "darwin-arm64"
    elif system == "windows" and machine in {"x86_64", "amd64"}:
        suffix = "windows-amd64.exe"
    else:
        return {"server": None, "login": None}
    return {"server": f"xiaohongshu-mcp-{suffix}", "login": f"xiaohongshu-login-{suffix}"}


def build_next_actions(status: dict[str, Any]) -> list[str]:
    actions = []
    assets = current_platform_assets()
    if not assets["server"]:
        actions.append("Install xiaohongshu-mcp through Docker or source because this platform has no upstream release binary.")
    elif not status["cookie_present"]:
        actions.append(f"Download and run the upstream login helper once: {assets['login']}.")
    if not status["service_reachable"]:
        if assets["server"]:
            actions.append(f"Start the upstream MCP service before planning: {assets['server']}.")
        else:
            actions.append("Start the upstream Docker/source MCP service before planning.")
    if actions:
        actions.append(f"The MCP client endpoint is already configured as {XIAOHONGSHU_MCP_ENDPOINT}.")
    return actions


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        default=".mcp.json",
        help="workspace MCP JSON config to create or merge; defaults to .mcp.json",
    )
    parser.add_argument("--amap-key", help="Amap API key to place in generated config")
    parser.add_argument("--overwrite", action="store_true", help="replace --config instead of merging")
    parser.add_argument("--skip-config", action="store_true", help="only report status; do not write MCP config")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    args = parser.parse_args()

    config_path = Path(args.config)
    key_source = None
    if not args.skip_config:
        key_source = write_config(config_path, args.amap_key, args.overwrite)

    xhs = xiaohongshu_status()
    result = {
        "config_path": str(config_path),
        "wrote_config": not args.skip_config,
        "amap_key_source": key_source,
        "xiaohongshu_mcp": xhs,
        "xiaohongshu_release_assets_for_platform": current_platform_assets(),
        "next_actions": build_next_actions(xhs),
        "upstream_url": XIAOHONGSHU_MCP_REPO,
    }

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        if args.skip_config:
            print(f"Skipped MCP config write for {config_path}")
        else:
            print(f"Wrote or merged MCP config: {config_path}")
            print(f"Amap key source: {key_source}")
        print(f"Xiaohongshu MCP endpoint: {xhs['endpoint']}")
        print(f"Xiaohongshu service reachable: {xhs['service_reachable']}")
        print(f"Xiaohongshu cookie present: {xhs['cookie_present']}")
        for action in result["next_actions"]:
            print(f"Next action: {action}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
