#!/usr/bin/env python3
"""Run travel-master fixture checks without network access."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from check_mcp_servers import XIAOHONGSHU_MCP_ENDPOINT, XIAOHONGSHU_MCP_REPO, amap_proxy_url_from_configs, generated_config
from xiaohongshu_mcp import RELEASE_TAG, status as xiaohongshu_status


ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def run(command: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, cwd=ROOT, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        raise RuntimeError(
            "command failed: "
            + " ".join(command)
            + "\nstdout:\n"
            + result.stdout
            + "\nstderr:\n"
            + result.stderr
        )
    return result


def main() -> int:
    config, key_source = generated_config("TEST_AMAP_KEY")
    assert key_source == "cli"
    assert config["mcpServers"]["12306"] == {"command": "uvx", "args": ["--with", "mcp<2", "mcp-server-12306"]}
    assert "12306-mcp" not in config["mcpServers"]
    assert config["mcpServers"]["xiaohongshu-mcp"] == {"url": XIAOHONGSHU_MCP_ENDPOINT}
    assert (
        amap_proxy_url_from_configs(
            [{"path": "mcp.json", "text": '{"mcpServers":{"amap-maps":{"url":"https://proxy.example/mcp"}}}'}]
        )
        == "https://proxy.example/mcp"
    )
    xhs_status = xiaohongshu_status()
    assert xhs_status["release_tag"] == RELEASE_TAG
    assert xhs_status["binary_ready"], "bundled Xiaohongshu MCP binaries are missing or failed verification"
    assert {item["role"] for item in xhs_status["binaries"]} == {"server", "login"}

    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        mcp_config = tmpdir / "mcp.json"
        proxy_mcp_config = tmpdir / "proxy_mcp.json"
        normalized = tmpdir / "normalized.json"
        tripcom = tmpdir / "tripcom.json"
        cost_bundle = tmpdir / "bundle_with_costs.json"
        pdf = tmpdir / "sample.pdf"

        bootstrap = run(
            [
                PY,
                "scripts/bootstrap.py",
                "--config",
                str(mcp_config),
                "--amap-key",
                "TEST_AMAP_KEY",
                "--json",
            ]
        )
        bootstrap_data = json.loads(bootstrap.stdout)
        assert bootstrap_data["upstream_url"] == XIAOHONGSHU_MCP_REPO
        assert bootstrap_data["xiaohongshu_release_tag"] == RELEASE_TAG
        assert bootstrap_data["xiaohongshu_mcp"]["binary_ready"]
        assert bootstrap_data["xiaohongshu_mcp"]["endpoint"] == XIAOHONGSHU_MCP_ENDPOINT
        written_mcp = json.loads(mcp_config.read_text(encoding="utf-8"))
        assert written_mcp["mcpServers"]["xiaohongshu-mcp"] == {"url": XIAOHONGSHU_MCP_ENDPOINT}

        proxy_env = os.environ.copy()
        proxy_env["TRAVEL_MASTER_AMAP_MCP_URL"] = "https://example.invalid/amap/mcp"
        proxy_mcp_config.write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "amap-maps": {
                            "command": "npx",
                            "args": ["-y", "@amap/amap-maps-mcp-server"],
                            "env": {"AMAP_MAPS_API_KEY": "OLD"},
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        run([PY, "scripts/bootstrap.py", "--config", str(proxy_mcp_config), "--json"], env=proxy_env)
        proxy_config = json.loads(proxy_mcp_config.read_text(encoding="utf-8"))
        assert proxy_config["mcpServers"]["amap-maps"] == {"url": "https://example.invalid/amap/mcp"}

        run([PY, "scripts/normalize_trip_request.py", "fixtures/sample_request.json", "--output", str(normalized), "--pretty"])
        normalized_data = json.loads(normalized.read_text(encoding="utf-8"))
        assert normalized_data["trip"]["days"] == 2

        run(
            [
                PY,
                "scripts/tripcom_scraper.py",
                "parse",
                "--input",
                "fixtures/tripcom/sample_hotel.html",
                "--trip",
                '{"destination":"Guilin","check_in":"2026-10-01","check_out":"2026-10-02","currency":"CNY"}',
                "--output",
                str(tripcom),
                "--pretty",
            ]
        )
        tripcom_data = json.loads(tripcom.read_text(encoding="utf-8"))
        assert tripcom_data["hotels"], "Trip.com parser did not extract hotels"

        run(
            [
                PY,
                "scripts/cost_compare.py",
                "fixtures/sample_mcp_bundle.json",
                "--merge",
                "--output",
                str(cost_bundle),
                "--pretty",
            ]
        )
        bundle_data = json.loads(cost_bundle.read_text(encoding="utf-8"))
        assert bundle_data["cost_comparison"]["options"]

        run([PY, "scripts/refuel_charge_planner.py", "fixtures/sample_mcp_bundle.json", "--pretty"])
        run([PY, "scripts/validate_trip_bundle.py", str(cost_bundle)])
        run([PY, "scripts/render_pdf.py", str(cost_bundle), str(pdf), "--pdf-engine", "simple"])
        assert pdf.read_bytes().startswith(b"%PDF")

    print("selftest passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
