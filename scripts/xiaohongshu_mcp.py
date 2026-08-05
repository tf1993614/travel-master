#!/usr/bin/env python3
"""Run and inspect the bundled Xiaohongshu MCP binaries."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parents[1]
REPO_URL = "https://github.com/xpzouying/xiaohongshu-mcp"
RELEASE_TAG = "v2.4.3"
DEFAULT_ENDPOINT = os.environ.get("TRAVEL_MASTER_XHS_MCP_URL", "http://localhost:18060/mcp")
DEFAULT_COOKIE_PATH = Path(
    os.environ.get("TRAVEL_MASTER_XHS_COOKIE_PATH", str(Path.home() / ".travel-master" / "xiaohongshu" / "cookies.json"))
).expanduser()
MANIFEST_PATH = ROOT / "bin" / "xiaohongshu-mcp" / RELEASE_TAG / "manifest.json"


def load_manifest() -> dict[str, Any]:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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


def binary_status() -> list[dict[str, Any]]:
    if not MANIFEST_PATH.exists():
        return []
    manifest = load_manifest()
    base = MANIFEST_PATH.parent
    results = []
    for item in manifest["files"]:
        path = base / item["relative_path"]
        exists = path.exists()
        size = path.stat().st_size if exists else None
        actual_sha256 = file_sha256(path) if exists else None
        results.append(
            {
                "role": item["role"],
                "name": item["name"],
                "path": str(path),
                "download_url": item["download_url"],
                "exists": exists,
                "executable": os.access(path, os.X_OK) if exists else False,
                "size": size,
                "expected_size": item["size"],
                "size_ok": size == item["size"] if exists else False,
                "sha256": actual_sha256,
                "expected_sha256": item["sha256"],
                "sha256_ok": actual_sha256 == item["sha256"] if exists else False,
            }
        )
    return results


def binary_path(role: str) -> Path:
    for item in binary_status():
        if item["role"] == role:
            path = Path(item["path"])
            if item["exists"] and item["sha256_ok"]:
                return path
            raise RuntimeError(f"bundled Xiaohongshu {role} binary is missing or failed sha256 verification: {path}")
    raise RuntimeError(f"unknown Xiaohongshu binary role: {role}")


def status() -> dict[str, Any]:
    parsed = urlparse(DEFAULT_ENDPOINT)
    local_hosts = {"localhost", "127.0.0.1", "::1"}
    is_local = parsed.hostname in local_hosts
    binaries = binary_status()
    manifest_present = MANIFEST_PATH.exists()
    return {
        "endpoint": DEFAULT_ENDPOINT,
        "upstream_url": REPO_URL,
        "release_tag": RELEASE_TAG,
        "manifest_path": str(MANIFEST_PATH),
        "manifest_present": manifest_present,
        "binary_ready": bool(manifest_present and binaries)
        and all(item["exists"] and item["executable"] and item["size_ok"] and item["sha256_ok"] for item in binaries),
        "binaries": binaries,
        "cookie_path": str(DEFAULT_COOKIE_PATH),
        "cookie_present": DEFAULT_COOKIE_PATH.exists(),
        "local_endpoint": is_local,
        "service_reachable": endpoint_reachable(DEFAULT_ENDPOINT) if is_local else None,
        "notes": [
            "Travel Master bundles the Linux amd64 upstream release binaries.",
            "First login is interactive; enter credentials in the browser opened by the upstream login program.",
            "Travel Master does not read, store, or accept Xiaohongshu passwords.",
        ],
    }


def process_env() -> dict[str, str]:
    env = os.environ.copy()
    DEFAULT_COOKIE_PATH.parent.mkdir(parents=True, exist_ok=True)
    env["COOKIES_PATH"] = str(DEFAULT_COOKIE_PATH)
    return env


def run_login() -> int:
    path = binary_path("login")
    print("Starting Xiaohongshu login.", file=sys.stderr)
    print("Enter your Xiaohongshu credentials only in the browser window opened by the upstream login program.", file=sys.stderr)
    print(f"Cookies will be saved at: {DEFAULT_COOKIE_PATH}", file=sys.stderr)
    return subprocess.run([str(path)], env=process_env()).returncode


def run_start(port: str, headless: bool, background: bool, json_output: bool) -> int:
    path = binary_path("server")
    command = [str(path), f"-headless={str(headless).lower()}", "-port", port]
    env = process_env()
    if not background:
        return subprocess.run(command, env=env).returncode

    run_dir = DEFAULT_COOKIE_PATH.parent
    log_path = run_dir / "xiaohongshu-mcp.log"
    pid_path = run_dir / "xiaohongshu-mcp.pid"
    log_handle = log_path.open("ab")
    process = subprocess.Popen(command, env=env, stdout=log_handle, stderr=subprocess.STDOUT, start_new_session=True)
    log_handle.close()
    pid_path.write_text(str(process.pid) + "\n", encoding="utf-8")
    result = {"pid": process.pid, "log_path": str(log_path), "pid_path": str(pid_path), "endpoint": DEFAULT_ENDPOINT}
    if json_output:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"Started Xiaohongshu MCP server pid={process.pid}")
        print(f"Log: {log_path}")
        print(f"Endpoint: {DEFAULT_ENDPOINT}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    status_cmd = sub.add_parser("status", help="check bundled binaries, cookie, and endpoint status")
    status_cmd.add_argument("--json", action="store_true")

    sub.add_parser("login", help="run the bundled interactive Xiaohongshu login helper")

    start_cmd = sub.add_parser("start", help="run the bundled Xiaohongshu MCP server")
    start_cmd.add_argument("--port", default=":18060")
    start_cmd.add_argument("--headed", action="store_true", help="run the browser with a visible UI")
    start_cmd.add_argument("--background", action="store_true", help="start the server in the background")
    start_cmd.add_argument("--json", action="store_true", help="emit machine-readable output with --background")

    paths_cmd = sub.add_parser("paths", help="print important Xiaohongshu MCP paths")
    paths_cmd.add_argument("--json", action="store_true")

    args = parser.parse_args()
    try:
        if args.command == "status":
            result = status()
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print("ready" if result["binary_ready"] else "unready")
                print(f"cookie: {result['cookie_path']}")
                print(f"endpoint: {result['endpoint']}")
            return 0 if result["binary_ready"] else 1
        if args.command == "login":
            return run_login()
        if args.command == "start":
            return run_start(args.port, not args.headed, args.background, args.json)
        if args.command == "paths":
            result = {
                "manifest_path": str(MANIFEST_PATH),
                "cookie_path": str(DEFAULT_COOKIE_PATH),
                "binaries": binary_status(),
            }
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print(result["manifest_path"])
                print(result["cookie_path"])
            return 0
    except Exception as exc:  # noqa: BLE001
        if getattr(args, "json", False):
            print(json.dumps({"error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
