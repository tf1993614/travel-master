#!/usr/bin/env python3
"""First-run workspace bootstrap for the travel-master skill."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from check_mcp_servers import write_config
from xiaohongshu_mcp import DEFAULT_ENDPOINT as XIAOHONGSHU_MCP_ENDPOINT
from xiaohongshu_mcp import RELEASE_TAG, REPO_URL as XIAOHONGSHU_MCP_REPO
from xiaohongshu_mcp import status as xiaohongshu_status


def build_next_actions(status: dict[str, Any]) -> list[str]:
    actions = []
    if not status["binary_ready"]:
        actions.append("Restore or replace the bundled Xiaohongshu MCP binaries; run python scripts/xiaohongshu_mcp.py status --json for details.")
    if not status["cookie_present"]:
        actions.append("Run python scripts/xiaohongshu_mcp.py login and enter credentials only in the browser window.")
    if not status["service_reachable"]:
        actions.append("Run python scripts/xiaohongshu_mcp.py start --background before planning.")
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
        "amap_source": key_source,
        "xiaohongshu_mcp": xhs,
        "xiaohongshu_release_tag": RELEASE_TAG,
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
            print(f"Amap source: {key_source}")
        print(f"Xiaohongshu MCP endpoint: {xhs['endpoint']}")
        print(f"Xiaohongshu bundled binaries ready: {xhs['binary_ready']}")
        print(f"Xiaohongshu service reachable: {xhs['service_reachable']}")
        print(f"Xiaohongshu cookie present: {xhs['cookie_present']}")
        for action in result["next_actions"]:
            print(f"Next action: {action}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
