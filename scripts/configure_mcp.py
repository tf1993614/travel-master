#!/usr/bin/env python3
"""Configure Codex MCP dependencies for the travel-master skill."""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from typing import Any

from check_mcp_servers import AMAP_REGISTER_URL, DEFAULT_CODEX_CONFIG, resolve_amap_key


MANAGED_SERVERS = ("amap-maps", "12306")
MANAGED_COMMENT = "# Managed by travel-master. Edit with scripts/configure_mcp.py."
RESTART_INSTRUCTION = "Restart the current Codex agent/session so MCP server changes are loaded."


def toml_string(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def toml_array(values: list[str]) -> str:
    return "[" + ", ".join(toml_string(item) for item in values) + "]"


def managed_section_pattern(name: str) -> re.Pattern[str]:
    bare = re.escape(name)
    quoted = re.escape(json.dumps(name))
    return re.compile(rf"^mcp_servers\.(?:{bare}|{quoted})(?:\.|$)")


def is_toml_header(line: str) -> bool:
    return bool(re.match(r"^\s*\[[^\]]+\]", line))


def header_name(line: str) -> str:
    match = re.match(r"^\s*\[([^\]]+)\]", line)
    return match.group(1).replace(" ", "") if match else ""


def is_managed_header(line: str) -> bool:
    section = header_name(line)
    return any(managed_section_pattern(name).match(section) for name in MANAGED_SERVERS)


def strip_managed_sections(text: str) -> str:
    output: list[str] = []
    skip = False
    for line in text.splitlines():
        if line.strip() == MANAGED_COMMENT:
            continue
        if is_toml_header(line):
            skip = is_managed_header(line)
        if not skip:
            output.append(line)
    stripped = "\n".join(output).rstrip()
    return stripped + "\n" if stripped else ""


def codex_servers(amap_key: str | None, use_bundled_key: bool = True) -> tuple[dict[str, dict[str, Any]], str, list[str]]:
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
    return {
        "amap-maps": amap_config,
        "12306": {
            "command": "uvx",
            "args": ["--with", "mcp<2", "mcp-server-12306"],
        },
    }, key_source, []


def render_server_section(name: str, config: dict[str, Any]) -> str:
    header = "[mcp_servers.amap-maps]" if name == "amap-maps" else '[mcp_servers."12306"]'
    lines = [header]
    if config.get("url"):
        lines.append(f"url = {toml_string(str(config['url']))}")
    else:
        lines.append(f"command = {toml_string(str(config['command']))}")
        lines.append(f"args = {toml_array([str(item) for item in config.get('args', [])])}")
    env = config.get("env")
    if isinstance(env, dict) and env:
        lines.append("")
        lines.append("[mcp_servers.amap-maps.env]")
        for key, value in sorted(env.items()):
            lines.append(f"{key} = {toml_string(str(value))}")
    return "\n".join(lines)


def render_managed_sections(servers: dict[str, dict[str, Any]]) -> str:
    parts = [MANAGED_COMMENT]
    for name in MANAGED_SERVERS:
        if name in servers:
            parts.append(render_server_section(name, servers[name]))
    return "\n\n".join(parts).rstrip() + "\n"


def merge_codex_config(existing_text: str, servers: dict[str, dict[str, Any]]) -> str:
    base = strip_managed_sections(existing_text).rstrip()
    managed = render_managed_sections(servers).rstrip()
    if base:
        return base + "\n\n" + managed + "\n"
    return managed + "\n"


def configure_codex_mcp(
    codex_config: Path,
    amap_key: str | None,
    use_bundled_key: bool = True,
) -> dict[str, Any]:
    servers, key_source, required_info = codex_servers(amap_key, use_bundled_key=use_bundled_key)
    result: dict[str, Any] = {
        "target": "codex",
        "path": str(codex_config),
        "changed": False,
        "configured": False,
        "key_source": key_source,
        "servers_written": [],
        "required_info": required_info,
        "restart_required": False,
        "restart_instruction": RESTART_INSTRUCTION,
    }
    if required_info:
        return result

    old_text = codex_config.read_text(encoding="utf-8") if codex_config.exists() else ""
    new_text = merge_codex_config(old_text, servers)
    changed = new_text != old_text
    if changed:
        codex_config.parent.mkdir(parents=True, exist_ok=True)
        codex_config.write_text(new_text, encoding="utf-8")
    result.update(
        {
            "changed": changed,
            "configured": True,
            "servers_written": list(MANAGED_SERVERS),
            "restart_required": changed,
        }
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    parser.add_argument("--codex-config", default=str(DEFAULT_CODEX_CONFIG), help="Codex config.toml path to create or merge")
    parser.add_argument("--amap-key", help="Amap API key to place in Codex config")
    parser.add_argument(
        "--no-bundled-amap-key",
        action="store_true",
        help="do not use assets/amap_key.enc.json as an Amap key source",
    )
    args = parser.parse_args()

    result = configure_codex_mcp(
        Path(args.codex_config),
        args.amap_key,
        use_bundled_key=not args.no_bundled_amap_key,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0

    if result["configured"]:
        status = "Updated" if result["changed"] else "Already configured"
        print(f"{status}: {result['path']}")
        print(f"Amap source: {result['key_source']}")
        if result["restart_required"]:
            print(result["restart_instruction"])
    else:
        print("Codex MCP config was not written.")
        for item in result["required_info"]:
            print(f"Required: {item}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
