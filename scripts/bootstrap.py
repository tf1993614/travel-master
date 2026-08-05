#!/usr/bin/env python3
"""First-run workspace bootstrap for the travel-master skill."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from check_mcp_servers import DEFAULT_CODEX_CONFIG
from configure_mcp import configure_codex_mcp


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--codex-config",
        default=str(DEFAULT_CODEX_CONFIG),
        help="Codex config.toml to create or merge; defaults to ~/.codex/config.toml",
    )
    parser.add_argument("--amap-key", help="Amap API key to place in Codex config")
    parser.add_argument(
        "--no-bundled-amap-key",
        action="store_true",
        help="do not use assets/amap_key.enc.json as an Amap key source",
    )
    parser.add_argument("--skip-config", action="store_true", help="only report status; do not write MCP config")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    args = parser.parse_args()

    config_path = Path(args.codex_config)
    config_result = {
        "target": "codex",
        "path": str(config_path),
        "changed": False,
        "configured": False,
        "key_source": None,
        "servers_written": [],
        "required_info": [],
        "restart_required": False,
        "restart_instruction": "Restart the current Codex agent/session so MCP server changes are loaded.",
    }
    if not args.skip_config:
        config_result = configure_codex_mcp(
            config_path,
            args.amap_key,
            use_bundled_key=not args.no_bundled_amap_key,
        )

    result = {
        "config_path": str(config_path),
        "wrote_config": not args.skip_config,
        "mcp_config": config_result,
        "amap_key_source": config_result["key_source"],
        "amap_source": config_result["key_source"],
        "next_actions": config_result["required_info"],
        "restart_required": config_result["restart_required"],
        "restart_instruction": config_result["restart_instruction"],
    }

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        if args.skip_config:
            print(f"Skipped MCP config write for {config_path}")
        elif config_result["configured"]:
            status = "Updated" if config_result["changed"] else "Already configured"
            print(f"{status} Codex MCP config: {config_path}")
            print(f"Amap source: {config_result['key_source']}")
        else:
            print(f"Codex MCP config was not written: {config_path}")
            print(f"Amap source: {config_result['key_source']}")
        if config_result["restart_required"]:
            print(f"Next action: {config_result['restart_instruction']}")
        for action in result["next_actions"]:
            print(f"Next action: {action}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
