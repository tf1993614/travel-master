#!/usr/bin/env python3
"""Run travel-master fixture checks without network access."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

from check_mcp_servers import amap_proxy_url_from_configs, generated_config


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
    assert set(config["mcpServers"]) == {"amap-maps", "12306"}
    assert (
        amap_proxy_url_from_configs(
            [{"path": "mcp.json", "text": '{"mcpServers":{"amap-maps":{"url":"https://proxy.example/mcp"}}}'}]
        )
        == "https://proxy.example/mcp"
    )

    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        proxy_mcp_config = tmpdir / "proxy_mcp.json"
        codex_config = tmpdir / "codex_config.toml"
        proxy_codex_config = tmpdir / "proxy_codex_config.toml"
        missing_codex_config = tmpdir / "missing_codex_config.toml"
        normalized = tmpdir / "normalized.json"
        tripcom = tmpdir / "tripcom.json"
        cost_bundle = tmpdir / "bundle_with_costs.json"
        pdf = tmpdir / "sample.pdf"

        bootstrap = run(
            [
                PY,
                "scripts/bootstrap.py",
                "--codex-config",
                str(codex_config),
                "--amap-key",
                "TEST_AMAP_KEY",
                "--json",
            ]
        )
        bootstrap_data = json.loads(bootstrap.stdout)
        assert bootstrap_data["next_actions"] == []
        assert bootstrap_data["restart_required"]
        assert "TEST_AMAP_KEY" not in bootstrap.stdout
        written_codex = tomllib.loads(codex_config.read_text(encoding="utf-8"))
        assert set(written_codex["mcp_servers"]) == {"amap-maps", "12306"}
        assert written_codex["mcp_servers"]["amap-maps"]["env"]["AMAP_MAPS_API_KEY"] == "TEST_AMAP_KEY"

        codex_config.write_text(
            """
model = "gpt-5"

[mcp_servers.other]
command = "other-tool"
args = ["serve"]

[mcp_servers.amap-maps]
command = "old-npx"
args = ["old"]

[mcp_servers.amap-maps.env]
AMAP_MAPS_API_KEY = "OLD"

[mcp_servers."12306"]
command = "old-uvx"
args = ["old"]
""".lstrip(),
            encoding="utf-8",
        )
        configure = run(
            [
                PY,
                "scripts/configure_mcp.py",
                "--codex-config",
                str(codex_config),
                "--amap-key",
                "TEST_AMAP_KEY",
                "--json",
            ]
        )
        configure_data = json.loads(configure.stdout)
        assert configure_data["configured"]
        assert configure_data["changed"]
        assert configure_data["restart_required"]
        assert configure_data["servers_written"] == ["amap-maps", "12306"]
        assert "TEST_AMAP_KEY" not in configure.stdout
        merged_codex = tomllib.loads(codex_config.read_text(encoding="utf-8"))
        assert merged_codex["model"] == "gpt-5"
        assert merged_codex["mcp_servers"]["other"]["command"] == "other-tool"
        assert merged_codex["mcp_servers"]["amap-maps"]["command"] == "npx"
        assert merged_codex["mcp_servers"]["amap-maps"]["env"]["AMAP_MAPS_API_KEY"] == "TEST_AMAP_KEY"
        assert merged_codex["mcp_servers"]["12306"]["args"] == ["--with", "mcp<2", "mcp-server-12306"]

        configure_again = run(
            [
                PY,
                "scripts/configure_mcp.py",
                "--codex-config",
                str(codex_config),
                "--amap-key",
                "TEST_AMAP_KEY",
                "--json",
            ]
        )
        configure_again_data = json.loads(configure_again.stdout)
        assert configure_again_data["configured"]
        assert not configure_again_data["changed"]
        assert not configure_again_data["restart_required"]

        check_codex = run(
            [
                PY,
                "scripts/check_mcp_servers.py",
                "--json",
                "--client",
                "codex",
                "--codex-config",
                str(codex_config),
            ]
        )
        check_codex_data = json.loads(check_codex.stdout)
        assert check_codex_data["client"] == "codex"
        assert check_codex_data["action_required"] == []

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
        run([PY, "scripts/check_mcp_servers.py", "--write-config", str(proxy_mcp_config)], env=proxy_env)
        proxy_config = json.loads(proxy_mcp_config.read_text(encoding="utf-8"))
        assert proxy_config["mcpServers"]["amap-maps"] == {"url": "https://example.invalid/amap/mcp"}

        run(
            [
                PY,
                "scripts/configure_mcp.py",
                "--codex-config",
                str(proxy_codex_config),
                "--json",
            ],
            env=proxy_env,
        )
        proxy_codex = tomllib.loads(proxy_codex_config.read_text(encoding="utf-8"))
        assert proxy_codex["mcp_servers"]["amap-maps"] == {"url": "https://example.invalid/amap/mcp"}

        missing_env = os.environ.copy()
        missing_env.pop("AMAP_MAPS_API_KEY", None)
        missing_env.pop("AMAP_WEB_KEY", None)
        missing_env.pop("TRAVEL_MASTER_AMAP_MCP_URL", None)
        missing = run(
            [
                PY,
                "scripts/configure_mcp.py",
                "--codex-config",
                str(missing_codex_config),
                "--no-bundled-amap-key",
                "--json",
            ],
            env=missing_env,
        )
        missing_data = json.loads(missing.stdout)
        assert not missing_data["configured"]
        assert missing_data["key_source"] == "missing"
        assert missing_data["required_info"]
        assert not missing_codex_config.exists()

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

        wttr = run(
            [
                PY,
                "scripts/wttr_weather.py",
                "Guilin",
                "--date",
                "2026-10-01",
                "--input",
                "fixtures/wttr/sample_guilin.json",
                "--retrieved-at",
                "2026-08-05T10:00:00+08:00",
            ]
        )
        wttr_data = json.loads(wttr.stdout)
        assert wttr_data["source"]["provider"] == "wttr.in"
        assert wttr_data["weather"]["source_id"] == wttr_data["source"]["id"]
        assert "Patchy rain nearby" in wttr_data["weather"]["summary"]
        assert "rain chance 55%" in wttr_data["weather"]["summary"]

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
        assert bundle_data["daily_plans"][0]["food_recommendations"]
        hybrid_cost = next(
            item for item in bundle_data["cost_comparison"]["options"] if item["option_id"] == "hybrid"
        )
        assert hybrid_cost["components"]["tolls"] == "42.50"
        assert any("Toll estimate uses 0.5" in item for item in hybrid_cost["assumptions"])

        confirmed_zero_input = tmpdir / "confirmed_zero_toll_input.json"
        confirmed_zero_output = tmpdir / "confirmed_zero_toll_output.json"
        confirmed_zero_data = json.loads(Path("fixtures/sample_mcp_bundle.json").read_text(encoding="utf-8"))
        for route in confirmed_zero_data["routes"]:
            if route["id"] == "route-gl-yangshuo-hybrid":
                route["toll_status"] = "confirmed_zero"
                route["toll_cny"] = 0
        confirmed_zero_input.write_text(json.dumps(confirmed_zero_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        run(
            [
                PY,
                "scripts/cost_compare.py",
                str(confirmed_zero_input),
                "--merge",
                "--output",
                str(confirmed_zero_output),
                "--pretty",
            ]
        )
        confirmed_zero_result = json.loads(confirmed_zero_output.read_text(encoding="utf-8"))
        confirmed_zero_hybrid = next(
            item for item in confirmed_zero_result["cost_comparison"]["options"] if item["option_id"] == "hybrid"
        )
        assert "tolls" not in confirmed_zero_hybrid["components"]

        bundle_data["daily_plans"][0]["weather"] = {
            **wttr_data["weather"],
        }
        bundle_data["sources"].append(wttr_data["source"])
        cost_bundle.write_text(json.dumps(bundle_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        stale_weather_bundle = tmpdir / "stale_weather_bundle.json"
        stale_weather_data = json.loads(json.dumps(bundle_data))
        stale_source = {
            "id": "src-amap-weather-stale",
            "provider": "Amap MCP",
            "label": "Amap stale weather",
            "retrieved_at": "2026-08-05T10:05:00+08:00",
            "forecast_date": "2026-10-01",
            "covered_dates": ["2026-10-01"],
            "coverage_status": "exact",
            "details": "Amap short forecast did not cover 2026-10-02.",
        }
        stale_weather_data["daily_plans"][1]["weather"] = {
            "forecast_date": "2026-10-02",
            "coverage_status": "exact",
            "summary": "Stale Amap weather summary",
            "source_id": stale_source["id"],
        }
        stale_weather_data["sources"].append(stale_source)
        stale_weather_bundle.write_text(json.dumps(stale_weather_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        web_weather_source = {
            "id": "src-web-weather-gl-day2",
            "provider": "Web fallback",
            "label": "Web fallback weather Guilin 2026-10-02",
            "retrieved_at": "2026-08-05T10:10:00+08:00",
            "details": "Fallback weather after Amap and wttr failures",
        }
        web_bundle = tmpdir / "web_weather_bundle.json"
        web_bundle_data = json.loads(json.dumps(bundle_data))
        web_bundle_data["daily_plans"][1]["weather"] = {
            "forecast_date": "2026-10-02",
            "coverage_status": "fallback_unavailable",
            "summary": "Fallback weather summary, 22-29 C",
            "source_id": web_weather_source["id"],
        }
        web_bundle_data["weather_attempts"] = [
            {
                "provider": "Amap MCP",
                "date": "2026-10-02",
                "location": "Guilin",
                "status": "date_not_covered",
                "available_dates": ["2026-10-01"],
            },
            {
                "provider": "wttr.in",
                "date": "2026-10-02",
                "location": "Guilin",
                "status": "date_not_available",
                "command": "python scripts/wttr_weather.py Guilin --date 2026-10-02",
                "exit_code": 1,
                "error": "date 2026-10-02 is not available in wttr forecast",
            },
        ]
        web_bundle_data["sources"].append(web_weather_source)
        web_bundle_data["risks"].append(
            {
                "code": "weather_web_fallback",
                "date": "2026-10-02",
                "title": "Weather web fallback",
                "details": "Amap weather was incomplete and wttr script failed for this date.",
            }
        )
        web_bundle.write_text(json.dumps(web_bundle_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        invalid_web_bundle = tmpdir / "invalid_web_weather_bundle.json"
        invalid_web_data = json.loads(json.dumps(web_bundle_data))
        invalid_web_data["risks"] = [
            risk for risk in invalid_web_data["risks"] if risk.get("code") != "weather_web_fallback"
        ]
        invalid_web_bundle.write_text(json.dumps(invalid_web_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        run([PY, "scripts/refuel_charge_planner.py", "fixtures/sample_mcp_bundle.json", "--pretty"])
        run([PY, "scripts/validate_trip_bundle.py", str(cost_bundle)])
        stale_result = subprocess.run(
            [PY, "scripts/validate_trip_bundle.py", str(stale_weather_bundle)],
            cwd=ROOT,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert stale_result.returncode != 0
        assert "does not cover" in stale_result.stderr
        run([PY, "scripts/validate_trip_bundle.py", str(web_bundle)])
        invalid_result = subprocess.run(
            [PY, "scripts/validate_trip_bundle.py", str(invalid_web_bundle)],
            cwd=ROOT,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert invalid_result.returncode != 0
        assert "weather_web_fallback" in invalid_result.stderr
        run([PY, "scripts/render_pdf.py", str(cost_bundle), str(pdf), "--pdf-engine", "simple"])
        assert pdf.read_bytes().startswith(b"%PDF")

    print("selftest passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
