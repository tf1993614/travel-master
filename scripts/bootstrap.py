#!/usr/bin/env python3
"""First-run workspace bootstrap for the travel-master skill.

Supports tiered regional profiles (`mainland`, `mainland_flights`, `overseas`,
`all`) and `--trip-request` profile derivation with static local checks by
default (or explicit `--probe` connectivity probing).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from check_mcp_servers import (  # noqa: E402
    DEFAULT_CODEX_CONFIG,
    DEFAULT_PROBE_TIMEOUT_S,
    PROFILE_MANAGED_SERVERS,
    VALID_PROFILES,
    check as check_mcp,
    resolve_profile,
)
from configure_mcp import RESTART_INSTRUCTION, configure_codex_mcp  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profile",
        choices=list(VALID_PROFILES),
        default=None,
        help="dependency profile to bootstrap (default: mainland, or derived from --trip-request)",
    )
    parser.add_argument(
        "--trip-request",
        help="path to a trip request or normalized Trip Bundle JSON used to derive profile",
    )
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
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    args = parser.parse_args(argv)

    try:
        prof = resolve_profile(profile=args.profile, trip_request=args.trip_request)
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1

    config_path = Path(args.codex_config)
    effective_profile = prof["profile"]
    config_result: dict[str, Any] = {
        "target": "codex",
        "path": str(config_path),
        "profile": effective_profile,
        "profile_source": prof["profile_source"],
        "profile_status": prof["profile_status"],
        "profile_activated": prof["profile_activated"],
        "profile_milestone": prof["profile_milestone"],
        "placeholder_notice": prof["placeholder_notice"],
        "trip_request": prof["trip_request"],
        "managed_servers": list(PROFILE_MANAGED_SERVERS.get(effective_profile, ())),
        "changed": False,
        "configured": False,
        "key_source": None,
        "servers_written": [],
        "optional_servers": [],
        "cli_tools": [],
        "required_info": [],
        "notes": [prof["placeholder_notice"]] if prof["placeholder_notice"] else [],
        "restart_required": False,
        "restart_instruction": RESTART_INSTRUCTION,
    }

    wrote_config = False
    if not args.skip_config and prof["profile_activated"]:
        config_result = configure_codex_mcp(
            config_path,
            args.amap_key,
            use_bundled_key=not args.no_bundled_amap_key,
            profile=args.profile,
            trip_request=args.trip_request,
        )
        wrote_config = True

    try:
        static_check = check_mcp(
            client="codex",
            codex_config=config_path,
            profile=args.profile,
            trip_request=args.trip_request,
            use_bundled_key=not args.no_bundled_amap_key,
            probe=args.probe,
            probe_timeout=args.probe_timeout,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1

    result = {
        "profile": effective_profile,
        "profile_source": prof["profile_source"],
        "profile_status": prof["profile_status"],
        "profile_activated": prof["profile_activated"],
        "profile_milestone": prof["profile_milestone"],
        "placeholder_notice": prof["placeholder_notice"],
        "trip_request": prof["trip_request"],
        "probe_mode": static_check["probe_mode"],
        "probe_results": static_check["probe_results"],
        "config_path": str(config_path),
        "wrote_config": wrote_config,
        "mcp_config": config_result,
        "capability_slots": static_check["capability_slots"],
        "cli_tools": static_check["cli_tools"],
        "optional_dependencies": static_check["optional_dependencies"],
        "amap_key_source": config_result["key_source"],
        "amap_source": config_result["key_source"],
        "next_actions": config_result["required_info"],
        "restart_required": config_result["restart_required"],
        "restart_instruction": config_result["restart_instruction"],
    }

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"Profile: {result['profile']} ({result['profile_status']})")
        if result["placeholder_notice"]:
            print(result["placeholder_notice"])
            return 0
        if args.skip_config:
            print(f"Skipped MCP config write for {config_path}")
        elif config_result["configured"]:
            status = "Updated" if config_result["changed"] else "Already configured"
            print(f"{status} Codex MCP config: {config_path}")
            if config_result["key_source"] not in (None, "not_applicable"):
                print(f"Amap source: {config_result['key_source']}")
            for note in config_result.get("notes", []):
                print(f"Note: {note}")
        else:
            print(f"Codex MCP config was not written: {config_path}")
            print(f"Amap source: {config_result['key_source']}")
        if config_result["restart_required"]:
            print(f"Next action: {config_result['restart_instruction']}")
        for probe_item in result.get("probe_results", []):
            outcome = (
                f"reachable ({probe_item['status_code']})"
                if probe_item["reachable"]
                else f"unreachable ({probe_item['error_kind']})"
            )
            print(f"Probe {probe_item['name']} [{probe_item['url']}]: {outcome} ({probe_item['latency_ms']} ms)")
        for action in result["next_actions"]:
            print(f"Next action: {action}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
