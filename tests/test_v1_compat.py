"""v1 end-to-end compatibility, non-destructive --merge, PATH-isolated MCP, and v1->v2 upgrade tests."""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import tempfile
import tomllib
import unittest
from pathlib import Path

from tests.helpers import (
    FIXTURES_DIR,
    PY,
    count_pdf_pages,
    find_chrome,
    isolated_bin_env,
    require_chrome_enabled,
    run_cli,
)

MILESTONE = "m1"


class TestV1McpCompatibility(unittest.TestCase):
    def test_generated_config_and_proxy_url_parsing(self) -> None:
        from check_mcp_servers import amap_proxy_url_from_configs, generated_config

        config, key_source = generated_config("TEST_AMAP_KEY")
        self.assertEqual(key_source, "cli")
        self.assertEqual(
            config["mcpServers"]["12306"],
            {"command": "uvx", "args": ["--with", "mcp<2", "mcp-server-12306"]},
        )
        self.assertNotIn("12306-mcp", config["mcpServers"])
        self.assertEqual(set(config["mcpServers"]), {"amap-maps", "12306"})
        self.assertEqual(
            amap_proxy_url_from_configs(
                [{"path": "mcp.json", "text": '{"mcpServers":{"amap-maps":{"url":"https://proxy.example/mcp"}}}'}]
            ),
            "https://proxy.example/mcp",
        )

    def test_bootstrap_configure_and_check_with_isolated_path_stubs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            codex_config = tmpdir / "codex_config.toml"
            proxy_mcp_config = tmpdir / "proxy_mcp.json"
            proxy_codex_config = tmpdir / "proxy_codex_config.toml"
            missing_codex_config = tmpdir / "missing_codex_config.toml"

            with isolated_bin_env(commands=("npx", "uvx")) as (stub_env, _bin_dir):
                bootstrap = run_cli(
                    [
                        PY,
                        "scripts/bootstrap.py",
                        "--codex-config",
                        str(codex_config),
                        "--amap-key",
                        "TEST_AMAP_KEY",
                        "--json",
                    ],
                    env=stub_env,
                )
                bootstrap_data = json.loads(bootstrap.stdout)
                self.assertEqual(bootstrap_data["next_actions"], [])
                self.assertTrue(bootstrap_data["restart_required"])
                self.assertNotIn("TEST_AMAP_KEY", bootstrap.stdout)
                written_codex = tomllib.loads(codex_config.read_text(encoding="utf-8"))
                self.assertEqual(set(written_codex["mcp_servers"]), {"amap-maps", "12306"})
                self.assertEqual(
                    written_codex["mcp_servers"]["amap-maps"]["env"]["AMAP_MAPS_API_KEY"],
                    "TEST_AMAP_KEY",
                )

                # Merge existing Codex TOML preserving unrelated sections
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
                configure = run_cli(
                    [
                        PY,
                        "scripts/configure_mcp.py",
                        "--codex-config",
                        str(codex_config),
                        "--amap-key",
                        "TEST_AMAP_KEY",
                        "--json",
                    ],
                    env=stub_env,
                )
                configure_data = json.loads(configure.stdout)
                self.assertTrue(configure_data["configured"])
                self.assertTrue(configure_data["changed"])
                self.assertTrue(configure_data["restart_required"])
                self.assertEqual(configure_data["servers_written"], ["amap-maps", "12306"])
                self.assertNotIn("TEST_AMAP_KEY", configure.stdout)

                merged_codex = tomllib.loads(codex_config.read_text(encoding="utf-8"))
                self.assertEqual(merged_codex["model"], "gpt-5")
                self.assertEqual(merged_codex["mcp_servers"]["other"]["command"], "other-tool")
                self.assertEqual(merged_codex["mcp_servers"]["amap-maps"]["command"], "npx")
                self.assertEqual(
                    merged_codex["mcp_servers"]["amap-maps"]["env"]["AMAP_MAPS_API_KEY"],
                    "TEST_AMAP_KEY",
                )
                self.assertEqual(
                    merged_codex["mcp_servers"]["12306"]["args"],
                    ["--with", "mcp<2", "mcp-server-12306"],
                )

                # Idempotency check
                configure_again = run_cli(
                    [
                        PY,
                        "scripts/configure_mcp.py",
                        "--codex-config",
                        str(codex_config),
                        "--amap-key",
                        "TEST_AMAP_KEY",
                        "--json",
                    ],
                    env=stub_env,
                )
                configure_again_data = json.loads(configure_again.stdout)
                self.assertTrue(configure_again_data["configured"])
                self.assertFalse(configure_again_data["changed"])
                self.assertFalse(configure_again_data["restart_required"])

                # Ready when isolated PATH provides npx & uvx stubs
                check_ready = run_cli(
                    [
                        PY,
                        "scripts/check_mcp_servers.py",
                        "--json",
                        "--client",
                        "codex",
                        "--codex-config",
                        str(codex_config),
                    ],
                    env=stub_env,
                )
                check_ready_data = json.loads(check_ready.stdout)
                self.assertEqual(check_ready_data["client"], "codex")
                self.assertEqual(check_ready_data["action_required"], [])

            # Unready when isolated PATH has neither npx nor uvx (proves zero host PATH leakage)
            with isolated_bin_env(commands=()) as (empty_path_env, _bin_dir):
                check_missing_bins = run_cli(
                    [
                        PY,
                        "scripts/check_mcp_servers.py",
                        "--json",
                        "--client",
                        "codex",
                        "--codex-config",
                        str(codex_config),
                    ],
                    env=empty_path_env,
                )
                missing_bins_data = json.loads(check_missing_bins.stdout)
                self.assertEqual(set(missing_bins_data["action_required"]), {"amap-maps", "12306"})
                self.assertEqual(set(missing_bins_data["unready"]), {"amap-maps", "12306"})

            # Proxy mode via TRAVEL_MASTER_AMAP_MCP_URL
            with isolated_bin_env(
                commands=("npx", "uvx"),
                extra_env={"TRAVEL_MASTER_AMAP_MCP_URL": "https://example.invalid/amap/mcp"},
            ) as (proxy_env, _bin_dir):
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
                run_cli(
                    [PY, "scripts/check_mcp_servers.py", "--write-config", str(proxy_mcp_config)],
                    env=proxy_env,
                )
                proxy_config = json.loads(proxy_mcp_config.read_text(encoding="utf-8"))
                self.assertEqual(
                    proxy_config["mcpServers"]["amap-maps"],
                    {"url": "https://example.invalid/amap/mcp"},
                )

                run_cli(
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
                self.assertEqual(
                    proxy_codex["mcp_servers"]["amap-maps"],
                    {"url": "https://example.invalid/amap/mcp"},
                )

            # Missing Amap key refuses to write file
            with isolated_bin_env(
                commands=("npx", "uvx"),
                strip_env=("AMAP_MAPS_API_KEY", "AMAP_WEB_KEY", "TRAVEL_MASTER_AMAP_MCP_URL"),
            ) as (missing_env, _bin_dir):
                missing = run_cli(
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
                self.assertFalse(missing_data["configured"])
                self.assertEqual(missing_data["key_source"], "missing")
                self.assertTrue(missing_data["required_info"])
                self.assertFalse(missing_codex_config.exists())

    def test_amap_keyring_round_trip(self) -> None:
        if importlib.util.find_spec("cryptography") is None:
            self.skipTest("optional cryptography dependency is not installed")

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            codex_toml = tmpdir / "codex.toml"
            enc_out = tmpdir / "amap_key.enc.json"
            codex_toml.write_text(
                '[mcp_servers.amap-maps.env]\nAMAP_MAPS_API_KEY = "ROUNDTRIP_SECRET_VALUE"\n',
                encoding="utf-8",
            )
            env = os.environ.copy()
            env["TRAVEL_MASTER_KEYRING_SECRET"] = "unit-test-keyring-secret"

            run_cli(
                [
                    PY,
                    "scripts/amap_keyring.py",
                    "import-from-codex",
                    "--config",
                    str(codex_toml),
                    "--output",
                    str(enc_out),
                ],
                env=env,
            )
            self.assertTrue(enc_out.exists())
            self.assertNotIn("ROUNDTRIP_SECRET_VALUE", enc_out.read_text(encoding="utf-8"))

            status_res = run_cli(
                [PY, "scripts/amap_keyring.py", "status", "--path", str(enc_out), "--json"],
                env=env,
            )
            status_data = json.loads(status_res.stdout)
            self.assertTrue(status_data["usable"])
            self.assertEqual(status_data["source"], "bundled_encrypted_cache")
            self.assertNotIn("ROUNDTRIP_SECRET_VALUE", status_res.stdout)


class TestV1PipelineCompatibility(unittest.TestCase):
    def test_v1_end_to_end_pipeline_merge_non_destructive_and_simple_pdf(self) -> None:
        raw_v1_bundle = json.loads((FIXTURES_DIR / "sample_mcp_bundle.json").read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            normalized = tmpdir / "normalized.json"
            tripcom = tmpdir / "tripcom.json"
            cost_bundle = tmpdir / "bundle_with_costs.json"
            pdf_simple = tmpdir / "sample_simple.pdf"

            # 1. Request normalization v1
            run_cli(
                [
                    PY,
                    "scripts/normalize_trip_request.py",
                    "fixtures/sample_request.json",
                    "--output",
                    str(normalized),
                    "--pretty",
                ]
            )
            normalized_data = json.loads(normalized.read_text(encoding="utf-8"))
            self.assertEqual(normalized_data["trip"]["days"], 2)

            # 2. Trip.com hotel HTML snapshot parser
            run_cli(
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
            self.assertTrue(tripcom_data["hotels"])

            # 3. wttr weather offline fixture
            wttr = run_cli(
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
            self.assertEqual(wttr_data["source"]["provider"], "wttr.in")
            self.assertEqual(wttr_data["weather"]["source_id"], wttr_data["source"]["id"])
            self.assertIn("Patchy rain nearby", wttr_data["weather"]["summary"])
            self.assertIn("rain chance 55%", wttr_data["weather"]["summary"])

            # 4. cost_compare --merge must preserve every original v1 business field on disk
            run_cli(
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
            for v1_key, original_val in raw_v1_bundle.items():
                self.assertEqual(
                    bundle_data[v1_key],
                    original_val,
                    f"--merge altered original v1 field {v1_key!r} on disk",
                )
            self.assertNotIn("schema_version", bundle_data)
            self.assertTrue(bundle_data["cost_comparison"]["options"])
            self.assertTrue(bundle_data["daily_plans"][0]["food_recommendations"])
            hybrid_cost = next(
                item for item in bundle_data["cost_comparison"]["options"] if item["option_id"] == "hybrid"
            )
            self.assertEqual(hybrid_cost["components"]["tolls"], "42.50")
            self.assertTrue(any("Toll estimate uses 0.5" in item for item in hybrid_cost["assumptions"]))

            # Confirmed-zero toll mutation
            confirmed_zero_input = tmpdir / "confirmed_zero_toll_input.json"
            confirmed_zero_output = tmpdir / "confirmed_zero_toll_output.json"
            confirmed_zero_data = copy.deepcopy(raw_v1_bundle)
            for route in confirmed_zero_data["routes"]:
                if route["id"] == "route-gl-yangshuo-hybrid":
                    route["toll_status"] = "confirmed_zero"
                    route["toll_cny"] = 0
            confirmed_zero_input.write_text(
                json.dumps(confirmed_zero_data, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            run_cli(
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
            self.assertNotIn("tolls", confirmed_zero_hybrid["components"])

            # 5. refuel_charge_planner on unversioned v1 bundle
            energy_res = run_cli([PY, "scripts/refuel_charge_planner.py", "fixtures/sample_mcp_bundle.json", "--pretty"])
            self.assertIn("energy_plan", json.loads(energy_res.stdout))

            # 6. validate_trip_bundle positive + stale weather + web fallback + missing risk
            bundle_data["daily_plans"][0]["weather"] = {**wttr_data["weather"]}
            bundle_data["sources"].append(wttr_data["source"])
            cost_bundle.write_text(json.dumps(bundle_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            run_cli([PY, "scripts/validate_trip_bundle.py", str(cost_bundle)])

            stale_weather_bundle = tmpdir / "stale_weather_bundle.json"
            stale_weather_data = copy.deepcopy(bundle_data)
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
            stale_weather_bundle.write_text(
                json.dumps(stale_weather_data, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            stale_result = run_cli([PY, "scripts/validate_trip_bundle.py", str(stale_weather_bundle)], check=False)
            self.assertNotEqual(stale_result.returncode, 0)
            self.assertIn("does not cover", stale_result.stderr)

            web_weather_source = {
                "id": "src-web-weather-gl-day2",
                "provider": "Web fallback",
                "label": "Web fallback weather Guilin 2026-10-02",
                "retrieved_at": "2026-08-05T10:10:00+08:00",
                "details": "Fallback weather after Amap and wttr failures",
            }
            web_bundle = tmpdir / "web_weather_bundle.json"
            web_bundle_data = copy.deepcopy(bundle_data)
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
            web_bundle.write_text(
                json.dumps(web_bundle_data, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            run_cli([PY, "scripts/validate_trip_bundle.py", str(web_bundle)])

            invalid_web_bundle = tmpdir / "invalid_web_weather_bundle.json"
            invalid_web_data = copy.deepcopy(web_bundle_data)
            invalid_web_data["risks"] = [
                risk for risk in invalid_web_data["risks"] if risk.get("code") != "weather_web_fallback"
            ]
            invalid_web_bundle.write_text(
                json.dumps(invalid_web_data, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            invalid_result = run_cli([PY, "scripts/validate_trip_bundle.py", str(invalid_web_bundle)], check=False)
            self.assertNotEqual(invalid_result.returncode, 0)
            self.assertIn("weather_web_fallback", invalid_result.stderr)

            # 7. render_pdf simple engine
            run_cli([PY, "scripts/render_pdf.py", str(cost_bundle), str(pdf_simple), "--pdf-engine", "simple"])
            simple_bytes = pdf_simple.read_bytes()
            self.assertTrue(simple_bytes.startswith(b"%PDF"))
            self.assertGreater(count_pdf_pages(simple_bytes), 0)

    def test_v1_pdf_chrome_parity(self) -> None:
        chrome_bin = find_chrome()
        if not chrome_bin:
            if require_chrome_enabled():
                self.fail("--require-chrome was requested but no Chrome/Chromium binary was found")
            self.skipTest("Chrome/Chromium not installed; skipped Chrome PDF parity check")

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            cost_bundle = tmpdir / "bundle_with_costs.json"
            pdf_simple = tmpdir / "sample_simple.pdf"
            pdf_chrome = tmpdir / "sample_chrome.pdf"

            run_cli(
                [
                    PY,
                    "scripts/cost_compare.py",
                    "fixtures/sample_mcp_bundle.json",
                    "--merge",
                    "--output",
                    str(cost_bundle),
                ]
            )
            run_cli([PY, "scripts/render_pdf.py", str(cost_bundle), str(pdf_simple), "--pdf-engine", "simple"])
            run_cli([PY, "scripts/render_pdf.py", str(cost_bundle), str(pdf_chrome), "--pdf-engine", "chrome"])
            simple_bytes = pdf_simple.read_bytes()
            chrome_bytes = pdf_chrome.read_bytes()
            self.assertTrue(simple_bytes.startswith(b"%PDF"))
            self.assertTrue(chrome_bytes.startswith(b"%PDF"))
            self.assertEqual(count_pdf_pages(chrome_bytes), count_pdf_pages(simple_bytes))


class TestV1UpgradeAndLegacyFieldGuard(unittest.TestCase):
    def test_find_legacy_fields_catches_all_prohibited_v1_fields_and_allows_valid_v2_option_ids(self) -> None:
        import trip_bundle_v2 as v2

        mixed = {
            "schema_version": "trip_bundle.v2",
            "vehicle": {"model": "Legacy"},
            "routes": [{"id": "r1", "option_ids": ["self_drive"], "toll_cny": 100}],
            "tickets": [{"id": "t1", "option_ids": ["hsr"], "train_no": "G1", "price_cny": 200}],
            "hotels": [{"id": "h1", "option_ids": ["hsr"], "amap_source_id": "src-1", "nightly_rate_cny": 300}],
            "trip_fees": [{"kind": "visa", "option_ids": ["hsr"]}],
        }
        violations = v2.find_legacy_fields_in_v2(mixed)
        joined = "\n".join(violations)
        self.assertIn("vehicle", joined)
        self.assertIn("routes[0].option_ids", joined)
        self.assertIn("routes[0].toll_cny", joined)
        self.assertIn("tickets[0].option_ids", joined)
        self.assertIn("tickets[0].train_no", joined)
        self.assertIn("tickets[0].price_cny", joined)
        self.assertIn("hotels[0].amap_source_id", joined)
        self.assertIn("hotels[0].nightly_rate_cny", joined)
        # Valid v2 option_ids on hotels[] and trip_fees[] must NOT be flagged
        self.assertNotIn("hotels[0].option_ids", joined)
        self.assertNotIn("trip_fees[0].option_ids", joined)

    def test_upgrade_cli_stdin_and_idempotency(self) -> None:
        import trip_bundle_v2 as v2

        raw_text = (FIXTURES_DIR / "sample_mcp_bundle.json").read_text(encoding="utf-8")
        res = run_cli([PY, "scripts/trip_bundle_v2.py", "upgrade", "-"], input_text=raw_text)
        upgraded = json.loads(res.stdout)
        self.assertEqual(upgraded["schema_version"], "trip_bundle.v2")
        self.assertEqual(v2.find_legacy_fields_in_v2(upgraded), [])

        # Re-adapting an already-v2 bundle is idempotent
        again = v2.adapt_bundle_v1_to_v2(upgraded)
        self.assertEqual(again, upgraded)

        # Upgrading a v1 bundle that already has merged cost_comparison also strips total_cny cleanly
        with tempfile.TemporaryDirectory() as tmp:
            merged_v1 = Path(tmp) / "merged_v1.json"
            upgraded_merged = Path(tmp) / "upgraded_merged.json"
            run_cli(
                [
                    PY,
                    "scripts/cost_compare.py",
                    "fixtures/sample_mcp_bundle.json",
                    "--merge",
                    "-o",
                    str(merged_v1),
                ]
            )
            run_cli(
                [
                    PY,
                    "scripts/trip_bundle_v2.py",
                    "upgrade",
                    str(merged_v1),
                    "-o",
                    str(upgraded_merged),
                ]
            )
            upgraded_data = json.loads(upgraded_merged.read_text(encoding="utf-8"))
            self.assertEqual(v2.find_legacy_fields_in_v2(upgraded_data), [])
            self.assertEqual(upgraded_data["cost_comparison"]["settlement_currency"], "CNY")

            # Upgraded merged v1 bundle MUST pass v2 validate_trip_bundle with 0 errors
            val_merged = json.loads(
                run_cli(
                    [PY, "scripts/validate_trip_bundle.py", str(upgraded_merged), "--json"],
                    check=False,
                ).stdout
            )
            self.assertTrue(val_merged["valid"], f"upgraded merged v1 errors: {val_merged['errors']}")
            self.assertEqual(val_merged["errors"], [])

            # Upgraded raw v1 bundle -> cost_compare --merge -> validate_trip_bundle MUST pass with 0 errors
            upgraded_raw = Path(tmp) / "upgraded_raw.json"
            upgraded_raw_cost = Path(tmp) / "upgraded_raw_cost.json"
            run_cli(
                [
                    PY,
                    "scripts/trip_bundle_v2.py",
                    "upgrade",
                    "fixtures/sample_mcp_bundle.json",
                    "-o",
                    str(upgraded_raw),
                ]
            )
            run_cli(
                [
                    PY,
                    "scripts/cost_compare.py",
                    str(upgraded_raw),
                    "--merge",
                    "-o",
                    str(upgraded_raw_cost),
                ]
            )
            raw_cost_data = json.loads(upgraded_raw_cost.read_text(encoding="utf-8"))
            self.assertEqual(raw_cost_data["cost_comparison"]["recommendation_status"], "recommended")
            for opt in raw_cost_data["cost_comparison"]["options"]:
                self.assertEqual(opt["status"], "complete", f"option {opt['option_id']} not complete: {opt}")
            val_raw = json.loads(
                run_cli(
                    [PY, "scripts/validate_trip_bundle.py", str(upgraded_raw_cost), "--json"],
                    check=False,
                ).stdout
            )
            self.assertTrue(val_raw["valid"], f"upgraded raw+cost v1 errors: {val_raw['errors']}")
            self.assertEqual(val_raw["errors"], [])


if __name__ == "__main__":
    unittest.main()
