#!/usr/bin/env python3
"""First-run workspace bootstrap for the travel-master skill."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from check_mcp_servers import write_config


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

    result = {
        "config_path": str(config_path),
        "wrote_config": not args.skip_config,
        "amap_key_source": key_source,
        "amap_source": key_source,
        "next_actions": [],
    }

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        if args.skip_config:
            print(f"Skipped MCP config write for {config_path}")
        else:
            print(f"Wrote or merged MCP config: {config_path}")
            print(f"Amap source: {key_source}")
        for action in result["next_actions"]:
            print(f"Next action: {action}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
