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
    ensure_chrome_or_skip,
    isolated_bin_env,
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
        ensure_chrome_or_skip(self)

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
        import v1_compat

        mixed = {
            "schema_version": "trip_bundle.v2",
            "vehicle": {"model": "Legacy"},
            "routes": [{"id": "r1", "option_ids": ["self_drive"], "toll_cny": 100}],
            "tickets": [{"id": "t1", "option_ids": ["hsr"], "train_no": "G1", "price_cny": 200}],
            "hotels": [{"id": "h1", "option_ids": ["hsr"], "amap_source_id": "src-1", "nightly_rate_cny": 300}],
            "trip_fees": [{"kind": "visa", "option_ids": ["hsr"]}],
        }
        violations = v1_compat.find_legacy_fields_in_v2(mixed)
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
        import v1_compat

        raw_text = (FIXTURES_DIR / "sample_mcp_bundle.json").read_text(encoding="utf-8")
        res = run_cli([PY, "scripts/trip_bundle_v2.py", "upgrade", "-"], input_text=raw_text)
        upgraded = json.loads(res.stdout)
        self.assertEqual(upgraded["schema_version"], "trip_bundle.v2")
        self.assertEqual(v1_compat.find_legacy_fields_in_v2(upgraded), [])

        # Re-adapting an already-v2 bundle is idempotent
        again = v1_compat.adapt_bundle_v1_to_v2(upgraded)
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
            self.assertEqual(v1_compat.find_legacy_fields_in_v2(upgraded_data), [])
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


class TestV1CompatModule(unittest.TestCase):
    """Direct in-process seam tests for scripts/v1_compat.py."""

    def test_find_legacy_fields_in_v2_direct_seam(self) -> None:
        import v1_compat

        mixed = {
            "schema_version": "trip_bundle.v2",
            "vehicle": {"model": "Legacy", "fuel_price_cny_per_l": 7.8},
            "cost_inputs": {"parking_cny_per_day": 40},
            "routes": [{"id": "r1", "option_ids": ["self_drive"], "toll_cny": 100}],
            "tickets": [{"id": "t1", "option_ids": ["hsr"], "train_no": "G1", "price_cny": 200}],
            "hotels": [{"id": "h1", "option_ids": ["hsr"], "amap_source_id": "src-1", "nightly_rate_cny": 300}],
            "trip_fees": [{"id": "fee-1", "option_ids": ["hsr"]}],
            "daily_plans": [
                {
                    "day_index": 1,
                    "food_recommendations": [{"name": "Noodles", "price_hint_cny": "20-40", "amap_source_id": "s2"}],
                }
            ],
        }
        violations = v1_compat.find_legacy_fields_in_v2(mixed)
        self.assertIn("vehicle (singular legacy field; use vehicles[])", violations)
        self.assertIn("vehicle.fuel_price_cny_per_l", violations)
        self.assertIn("cost_inputs.parking_cny_per_day", violations)
        self.assertIn("routes[0].option_ids", violations)
        self.assertIn("routes[0].toll_cny", violations)
        self.assertIn("tickets[0].option_ids", violations)
        self.assertIn("tickets[0].train_no", violations)
        self.assertIn("tickets[0].price_cny", violations)
        self.assertIn("hotels[0].amap_source_id", violations)
        self.assertIn("hotels[0].nightly_rate_cny", violations)
        self.assertIn("daily_plans[0].food_recommendations[0].price_hint_cny", violations)
        self.assertIn("daily_plans[0].food_recommendations[0].amap_source_id", violations)
        self.assertNotIn("hotels[0].option_ids", violations)
        self.assertNotIn("trip_fees[0].option_ids", violations)

        clean = {
            "schema_version": "trip_bundle.v2",
            "vehicles": [{"id": "v1", "ownership": "owned"}],
            "hotels": [{"id": "h1", "option_ids": ["hsr"], "poi_source_id": "src-1"}],
            "trip_fees": [{"id": "fee-1", "option_ids": ["hsr"]}],
        }
        self.assertEqual(v1_compat.find_legacy_fields_in_v2(clean), [])

    def test_convert_v1_vehicle_to_v2_owned_rental_and_non_destructive(self) -> None:
        import v1_compat

        raw_owned = {
            "model": "Legacy EV",
            "energy_type": "ev",
            "usable_range_km": 480,
            "charge_consumption_kwh_per_100km": 16.5,
            "charge_price_cny_per_kwh": 1.35,
            "fuel_price_cny_per_l": 7.8,
            "extra_fee_cny": 50,
            "notes": ["fast-charge"],
        }
        snapshot = copy.deepcopy(raw_owned)

        converted = v1_compat.convert_v1_vehicle_to_v2(raw_owned, "CNY")
        self.assertEqual(raw_owned, snapshot)
        self.assertEqual(converted["id"], "default-vehicle")
        self.assertEqual(converted["ownership"], "owned")
        self.assertEqual(converted["charge_price_per_kwh"], {"amount": "1.35", "currency": "CNY"})
        self.assertEqual(converted["fuel_price_per_l"], {"amount": "7.8", "currency": "CNY"})
        self.assertNotIn("charge_price_cny_per_kwh", converted)
        self.assertNotIn("fuel_price_cny_per_l", converted)
        self.assertNotIn("extra_fee_cny", converted)
        converted["notes"].append("mutated")
        self.assertEqual(raw_owned["notes"], ["fast-charge"])

        # Preserves explicit id/ownership on request vehicles[] and fills rental vehicle_class
        req_rental = {
            "id": "dest-rental",
            "ownership": "rental",
            "energy_type": "gasoline",
            "fuel_price_cny_per_l": 8.1,
        }
        converted_req_rental = v1_compat.convert_v1_vehicle_to_v2(
            req_rental,
            "CNY",
            default_rental_vehicle_class="suv",
        )
        self.assertEqual(converted_req_rental["id"], "dest-rental")
        self.assertEqual(converted_req_rental["ownership"], "rental")
        self.assertEqual(converted_req_rental["vehicle_class"], "suv")
        self.assertEqual(converted_req_rental["fuel_price_per_l"], {"amount": "8.1", "currency": "CNY"})
        self.assertNotIn("rental_terms", converted_req_rental)

        # Synthesizes rental vehicle_class (from travelers) and rental_terms (from raw_cost_inputs)
        synth_rental = v1_compat.convert_v1_vehicle_to_v2(
            raw_owned,
            "CNY",
            vehicle_id="default-rental-vehicle",
            ownership="rental",
            travelers=4,
            days=3,
            raw_cost_inputs={"rental_cny_per_day": 280, "rental_days": 2},
        )
        self.assertEqual(synth_rental["id"], "default-rental-vehicle")
        self.assertEqual(synth_rental["ownership"], "rental")
        self.assertEqual(synth_rental["vehicle_class"], "suv")
        self.assertEqual(
            synth_rental["rental_terms"],
            {
                "daily_rate": {"amount": "280", "currency": "CNY"},
                "rental_days": 2,
                "one_way_fee": None,
            },
        )

    def test_normalize_trip_request_delegates_v1_vehicle_conversion(self) -> None:
        import normalize_trip_request as ntr
        import v1_compat

        req = {
            "trip": {
                "origin": {"name_zh": "北京", "jurisdiction": "CN"},
                "destinations": [{"name_zh": "三亚", "jurisdiction": "CN"}],
                "start_date": "2026-10-01",
                "end_date": "2026-10-04",
                "travelers": 4,
                "currency": "CNY",
            },
            "vehicles": [
                {
                    "id": "veh-ev",
                    "ownership": "owned",
                    "energy_type": "ev",
                    "charge_price_cny_per_kwh": 1.2,
                },
                {
                    "id": "veh-rental",
                    "ownership": "rental",
                    "energy_type": "gasoline",
                    "fuel_price_cny_per_l": 8.0,
                },
            ],
        }
        skeleton = ntr.normalize(req, schema="v2")
        self.assertEqual(v1_compat.find_legacy_fields_in_v2(skeleton), [])
        by_id = {v["id"]: v for v in skeleton["vehicles"]}
        self.assertEqual(by_id["veh-ev"]["charge_price_per_kwh"], {"amount": "1.2", "currency": "CNY"})
        self.assertEqual(by_id["veh-rental"]["fuel_price_per_l"], {"amount": "8.0", "currency": "CNY"})
        self.assertEqual(by_id["veh-rental"]["vehicle_class"], "suv")

    def test_adapt_bundle_v1_to_v2_non_destructive_and_complete_mapping(self) -> None:
        import v1_compat

        raw_v1 = json.loads((FIXTURES_DIR / "sample_mcp_bundle.json").read_text(encoding="utf-8"))
        snapshot = copy.deepcopy(raw_v1)

        adapted = v1_compat.adapt_bundle_v1_to_v2(raw_v1)
        self.assertEqual(raw_v1, snapshot)
        self.assertEqual(adapted["schema_version"], "trip_bundle.v2")
        self.assertEqual(v1_compat.find_legacy_fields_in_v2(adapted), [])

        self.assertEqual(adapted["trip"]["origin"]["jurisdiction"], "CN")
        self.assertEqual(adapted["trip"]["origin"]["timezone"], "Asia/Shanghai")
        self.assertEqual(adapted["trip"]["travel_regions"], ["mainland_china"])
        self.assertEqual(adapted["trip"]["border_crossing"]["type"], "none")
        self.assertEqual(adapted["trip"]["preferences"]["compare_modes"], ["self_drive", "hsr", "hsr_rental"])

        self.assertEqual(adapted["cost_inputs"]["parking_per_day"], {"amount": "40", "currency": "CNY"})
        self.assertEqual(adapted["cost_inputs"]["toll_per_km"], {"amount": "0.5", "currency": "CNY"})
        self.assertEqual(adapted["cost_inputs"]["misc"], {"amount": "100", "currency": "CNY"})

        veh_by_id = {v["id"]: v for v in adapted["vehicles"]}
        self.assertEqual(set(veh_by_id), {"default-vehicle", "default-rental-vehicle"})
        self.assertEqual(veh_by_id["default-vehicle"]["ownership"], "owned")
        self.assertEqual(veh_by_id["default-vehicle"]["fuel_price_per_l"], {"amount": "7.8", "currency": "CNY"})
        self.assertEqual(veh_by_id["default-rental-vehicle"]["ownership"], "rental")
        self.assertEqual(
            veh_by_id["default-rental-vehicle"]["rental_terms"]["daily_rate"],
            {"amount": "260", "currency": "CNY"},
        )

        route_by_id = {r["id"]: r for r in adapted["routes"]}
        self.assertEqual(route_by_id["route-gz-gl-self"]["toll"], {"amount": "220", "currency": "CNY"})
        self.assertIsNone(route_by_id["route-gl-yangshuo-hybrid"]["toll"])
        self.assertNotIn("route-gz-gl-self-return", route_by_id)

        ticket_by_id = {t["id"]: t for t in adapted["tickets"]}
        self.assertEqual(ticket_by_id["ticket-gz-gl-out"]["service_no"], "G2906")
        self.assertEqual(ticket_by_id["ticket-gz-gl-out"]["fare"], {"amount": "165", "currency": "CNY"})
        self.assertEqual(ticket_by_id["ticket-gz-gl-out"]["depart_at"], "2026-10-01T08:00:00+08:00")
        self.assertEqual(ticket_by_id["ticket-gl-gz-return"]["depart_at"], "2026-10-02T17:00:00+08:00")
        self.assertEqual(ticket_by_id["ticket-gz-gl-out"]["cabin_or_class"], "second")

        opt_by_id = {o["id"]: o for o in adapted["transport_options"]}
        self.assertEqual(set(opt_by_id), {"self_drive", "hsr", "hybrid"})
        self.assertEqual(opt_by_id["hybrid"]["template"], "hsr_rental")

        self.assertEqual(adapted["hotels"][0]["nightly_rate"], {"amount": "420", "currency": "CNY"})
        self.assertEqual(adapted["hotels"][0]["poi_source_id"], "src-amap-hotel-gl-001")
        self.assertEqual(adapted["energy_pois"][0]["name_zh"], "Wuzhou Service Area Gas Station")
        self.assertEqual(adapted["energy_pois"][0]["kind"], "gas_station")

        day1, day2 = adapted["daily_plans"]
        self.assertEqual(day1["timezone"], "Asia/Shanghai")
        self.assertEqual(day1["lodging"]["type"], "hotel")
        self.assertEqual(day1["lodging"]["hotel_id"], "hotel-gl-001")
        self.assertEqual(
            day1["food_recommendations"][0]["price_hint"],
            {"min": "15", "max": "30", "currency": "CNY"},
        )
        self.assertEqual(day1["food_recommendations"][0]["poi_source_id"], "src-amap-food-guilin-rice-noodles")
        self.assertEqual(day2["lodging"]["type"], "return_home")

        # Already-v2 input returns an equal independent deep copy
        re_adapted = v1_compat.adapt_bundle_v1_to_v2(adapted)
        self.assertEqual(re_adapted, adapted)
        re_adapted["trip"]["days"] = 99
        self.assertEqual(adapted["trip"]["days"], 2)

    def test_upgrade_bundle_v1_to_v2_mirrors_return_binds_daily_plans_and_is_idempotent(self) -> None:
        import v1_compat

        raw_v1 = json.loads((FIXTURES_DIR / "sample_mcp_bundle.json").read_text(encoding="utf-8"))
        snapshot = copy.deepcopy(raw_v1)

        upgraded = v1_compat.upgrade_bundle_v1_to_v2(raw_v1)
        self.assertEqual(raw_v1, snapshot)
        self.assertEqual(v1_compat.find_legacy_fields_in_v2(upgraded), [])

        route_ids = {r["id"] for r in upgraded["routes"]}
        self.assertIn("route-gz-gl-self-return", route_ids)
        poi_route_ids = [p["route_id"] for p in upgraded["energy_pois"]]
        self.assertIn("route-gz-gl-self-return", poi_route_ids)

        self_drive = next(o for o in upgraded["transport_options"] if o["id"] == "self_drive")
        self.assertTrue(any(leg["role"] == "return" for leg in self_drive["legs"]))

        day1, day2 = upgraded["daily_plans"]
        self.assertIn("leg-self_drive-route-gz-gl-self", day1["leg_ids"])
        self.assertIn("leg-self_drive-route-gz-gl-self-return", day2["leg_ids"])
        self.assertEqual(day2["driving"]["route_id"], "route-gz-gl-self-return")
        self.assertEqual(day2["lodging"]["type"], "return_home")
        self.assertEqual(day2["lodging"]["leg_id"], "leg-self_drive-route-gz-gl-self-return")
        self.assertEqual(day2["lodging"]["route_id"], "route-gz-gl-self-return")

        # Persistent upgrade is strictly idempotent on already-upgraded v2 bundles
        upgraded_again = v1_compat.upgrade_bundle_v1_to_v2(upgraded)
        self.assertEqual(upgraded_again, upgraded)

        # One-way v1 bundle does NOT synthesize a mirrored return route; handles EV POI, text price_hint, self_arranged
        one_way_v1 = copy.deepcopy(raw_v1)
        one_way_v1["trip"]["return_to"] = None
        one_way_v1["energy_pois"].append(
            {"name": "高速超级充电站", "route_id": "route-gz-gl-self", "km_marker": 200, "source_id": "src-amap-energy-wuzhou"}
        )
        one_way_v1["daily_plans"][0]["food_recommendations"][0]["price_hint_cny"] = "人均约45"
        one_way_v1["daily_plans"][1]["lodging"] = {"name": "Friend's home"}
        upgraded_one_way = v1_compat.upgrade_bundle_v1_to_v2(one_way_v1)
        self.assertEqual(v1_compat.find_legacy_fields_in_v2(upgraded_one_way), [])
        self.assertNotIn("route-gz-gl-self-return", {r["id"] for r in upgraded_one_way["routes"]})
        self.assertEqual(upgraded_one_way["energy_pois"][-1]["kind"], "charging_station")
        self.assertEqual(
            upgraded_one_way["daily_plans"][0]["food_recommendations"][0]["price_hint"],
            {"text": "人均约45", "currency": "CNY"},
        )
        self.assertEqual(upgraded_one_way["daily_plans"][1]["lodging"]["type"], "self_arranged")

    def test_upgrade_binds_hsr_and_three_day_hybrid_daily_plans_cleanly(self) -> None:
        import v1_compat

        raw_v1 = json.loads((FIXTURES_DIR / "sample_mcp_bundle.json").read_text(encoding="utf-8"))

        # Primary option = hsr: strips non-primary driving/energy and links return_home to return ticket
        hsr_v1 = copy.deepcopy(raw_v1)
        hsr_v1["daily_plan_option_id"] = "hsr"
        upgraded_hsr = v1_compat.upgrade_bundle_v1_to_v2(hsr_v1)
        self.assertEqual(v1_compat.find_legacy_fields_in_v2(upgraded_hsr), [])
        for day in upgraded_hsr["daily_plans"]:
            self.assertNotIn("driving", day)
            self.assertNotIn("energy", day)
        self.assertEqual(upgraded_hsr["daily_plans"][1]["lodging"]["ticket_id"], "ticket-gl-gz-return")
        self.assertEqual(upgraded_hsr["daily_plans"][1]["lodging"]["leg_id"], "leg-hsr-ticket-gl-gz-return")

        # 3-day primary option = hybrid: in_destination rental leg binds to Day 2 (index 1)
        hybrid_3d = copy.deepcopy(raw_v1)
        hybrid_3d["trip"]["end_date"] = "2026-10-03"
        hybrid_3d["trip"]["days"] = 3
        hybrid_3d["daily_plan_option_id"] = "hybrid"
        day3 = copy.deepcopy(hybrid_3d["daily_plans"][1])
        day3["day_index"] = 3
        day3["date"] = "2026-10-03"
        hybrid_3d["daily_plans"][1]["lodging"] = copy.deepcopy(hybrid_3d["daily_plans"][0]["lodging"])
        hybrid_3d["daily_plans"].append(day3)

        upgraded_hybrid = v1_compat.upgrade_bundle_v1_to_v2(hybrid_3d)
        self.assertEqual(v1_compat.find_legacy_fields_in_v2(upgraded_hybrid), [])
        self.assertIn("leg-hybrid-ticket-gz-gl-out", upgraded_hybrid["daily_plans"][0]["leg_ids"])
        self.assertIn("leg-hybrid-route-gl-yangshuo-hybrid", upgraded_hybrid["daily_plans"][1]["leg_ids"])
        self.assertEqual(upgraded_hybrid["daily_plans"][1]["driving"]["route_id"], "route-gl-yangshuo-hybrid")
        self.assertIn("leg-hybrid-ticket-gl-gz-return", upgraded_hybrid["daily_plans"][2]["leg_ids"])
        self.assertEqual(upgraded_hybrid["daily_plans"][2]["lodging"]["ticket_id"], "ticket-gl-gz-return")

    def test_v2_core_and_request_normalizer_quarantine_and_acyclic_dag(self) -> None:
        import ast
        import check_repo_hygiene as hygiene

        scripts_dir = FIXTURES_DIR.parent / "scripts"
        for filename in ("trip_bundle_v2.py", "normalize_trip_request.py"):
            tree = ast.parse((scripts_dir / filename).read_text(encoding="utf-8"), filename=filename)
            leaked = [
                (node.lineno, node.value.strip())
                for node in ast.walk(tree)
                if isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and hygiene.LEGACY_V1_FIELD_RE.match(node.value.strip())
            ]
            self.assertEqual(leaked, [], f"{filename} still contains legacy v1 literals: {leaked}")

        # Ensure trip_bundle_v2.py does not import v1_compat at module top level (keeps DAG acyclic)
        core_tree = ast.parse((scripts_dir / "trip_bundle_v2.py").read_text(encoding="utf-8"))
        top_level_imports: set[str] = set()
        for node in core_tree.body:
            if isinstance(node, ast.Import):
                top_level_imports.update(alias.name.split(".", 1)[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                top_level_imports.add(node.module.split(".", 1)[0])
        self.assertNotIn("v1_compat", top_level_imports)

        # Every function in v1_compat.py must be <= 250 lines
        v1_tree = ast.parse((scripts_dir / "v1_compat.py").read_text(encoding="utf-8"))
        oversized = [
            (node.name, (node.end_lineno or node.lineno) - node.lineno + 1)
            for node in ast.walk(v1_tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and ((node.end_lineno or node.lineno) - node.lineno + 1) > hygiene.MAX_NEW_FUNCTION_LINES
        ]
        self.assertEqual(oversized, [], f"v1_compat.py functions exceed 250-line cap: {oversized}")

    def test_plan_v1_energy_direct_seam_and_planner_quarantine(self) -> None:
        import ast
        import check_repo_hygiene as hygiene
        import refuel_charge_planner as rcp
        import v1_compat

        raw_v1 = json.loads((FIXTURES_DIR / "sample_mcp_bundle.json").read_text(encoding="utf-8"))
        snapshot = copy.deepcopy(raw_v1)

        direct = v1_compat.plan_v1_energy(raw_v1)
        via_planner = rcp.plan(raw_v1)
        self.assertEqual(raw_v1, snapshot)
        self.assertEqual(direct, via_planner)
        self.assertNotIn("schema_version", direct)
        by_route = {item["route_id"]: item for item in direct["energy_plan"]}
        self.assertEqual(set(by_route), {"route-gz-gl-self", "route-gl-yangshuo-hybrid"})
        self.assertEqual(by_route["route-gz-gl-self"]["practical_range_km"], 520.0)
        self.assertEqual(by_route["route-gz-gl-self"]["mandatory_stop_count"], 0)
        self.assertEqual(by_route["route-gz-gl-self"]["kind"], "gas_station")

        # Long routes produce poi_selected + legacy needs_amap_poi_search statuses
        long_v1 = copy.deepcopy(raw_v1)
        long_v1["routes"][0]["distance_km"] = 620
        long_v1["routes"][1]["distance_km"] = 600
        long_plan = v1_compat.plan_v1_energy(long_v1)
        long_by_route = {item["route_id"]: item for item in long_plan["energy_plan"]}
        self.assertEqual(long_by_route["route-gz-gl-self"]["stops"][0]["status"], "poi_selected")
        self.assertEqual(long_by_route["route-gl-yangshuo-hybrid"]["stops"][0]["status"], "needs_amap_poi_search")

        # Missing usable_range_km raises ValueError clearly
        bad_v1 = copy.deepcopy(raw_v1)
        bad_v1["vehicle"]["usable_range_km"] = 0
        with self.assertRaises(ValueError):
            v1_compat.plan_v1_energy(bad_v1)

        # refuel_charge_planner.py must contain zero plan_v1 definition and every function <= 250 lines
        scripts_dir = FIXTURES_DIR.parent / "scripts"
        rcp_tree = ast.parse((scripts_dir / "refuel_charge_planner.py").read_text(encoding="utf-8"))
        rcp_funcs = {
            node.name: (node.end_lineno or node.lineno) - node.lineno + 1
            for node in ast.walk(rcp_tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        self.assertNotIn("plan_v1", rcp_funcs)
        oversized_rcp = [(name, ln) for name, ln in rcp_funcs.items() if ln > hygiene.MAX_NEW_FUNCTION_LINES]
        self.assertEqual(oversized_rcp, [], f"refuel_charge_planner.py functions exceed 250-line cap: {oversized_rcp}")

    def test_compare_v1_bundle_direct_seam_and_cost_compare_quarantine(self) -> None:
        import ast
        import check_repo_hygiene as hygiene
        import cost_compare
        import v1_compat

        raw_v1 = json.loads((FIXTURES_DIR / "sample_mcp_bundle.json").read_text(encoding="utf-8"))
        snapshot = copy.deepcopy(raw_v1)

        direct = v1_compat.compare_v1_bundle(raw_v1)
        via_compare = cost_compare.compare(raw_v1)
        self.assertEqual(raw_v1, snapshot)
        self.assertEqual(direct, via_compare)

        # ADR-0002 Consequence 4 exact v1 outputs
        self.assertEqual(direct["schema_version"], "cost_comparison.v2")
        self.assertEqual(direct["settlement_currency"], "CNY")
        self.assertEqual(direct["currency"], "CNY")
        self.assertEqual(direct["recommended_option_id"], "self_drive")
        by_id = {o["option_id"]: o for o in direct["options"]}
        self.assertEqual(set(by_id), {"self_drive", "hsr", "hybrid"})
        self.assertEqual(by_id["self_drive"]["total"], "1803.95")
        self.assertEqual(by_id["hsr"]["total"], "2140.00")
        self.assertEqual(by_id["hybrid"]["total"], "2290.24")
        self.assertEqual(by_id["hybrid"]["components"]["tolls"], "42.50")
        for opt in direct["options"]:
            self.assertEqual(opt["total_cny"], opt["total"])
            self.assertEqual(opt["status"], "complete")
            self.assertEqual(opt["assumptions"], sorted(opt["assumptions"]))

        self.assertIn("Fuel cost uses 7.2 L/100km at 7.8 CNY/L.", by_id["self_drive"]["assumptions"])
        self.assertIn("Meals use 180 CNY/person/day.", by_id["self_drive"]["assumptions"])
        self.assertIn("Parking uses 40 CNY/day for 2 driving day(s).", by_id["self_drive"]["assumptions"])
        self.assertIn("Local transit uses 120 CNY/day.", by_id["hsr"]["assumptions"])
        self.assertIn("Rental uses 260 CNY/day for 1 days.", by_id["hybrid"]["assumptions"])
        self.assertIn("Parking uses 40 CNY/day for 1 driving day(s).", by_id["hybrid"]["assumptions"])
        self.assertIn(
            "Toll estimate uses 0.5 CNY/km where exact toll is missing.",
            by_id["hybrid"]["assumptions"],
        )

        # Legacy v1 confirmed_zero toll: explicit 0 omits tolls; None marks incomplete
        zero_explicit = copy.deepcopy(raw_v1)
        zero_explicit["routes"][1]["toll_status"] = "confirmed_zero"
        zero_explicit["routes"][1]["toll_cny"] = 0
        res_zero_ok = v1_compat.compare_v1_bundle(zero_explicit)
        hyb_ok = next(o for o in res_zero_ok["options"] if o["option_id"] == "hybrid")
        self.assertEqual(hyb_ok["status"], "complete")
        self.assertNotIn("tolls", hyb_ok["components"])

        zero_none = copy.deepcopy(raw_v1)
        zero_none["routes"][1]["toll_status"] = "confirmed_zero"
        zero_none["routes"][1]["toll_cny"] = None
        res_zero_miss = v1_compat.compare_v1_bundle(zero_none)
        hyb_miss = next(o for o in res_zero_miss["options"] if o["option_id"] == "hybrid")
        self.assertEqual(hyb_miss["status"], "incomplete")
        self.assertIn("hybrid route route-gl-yangshuo-hybrid toll", hyb_miss["missing_required"])

        # EV v1 bundle produces exact legacy English charging assumption
        ev_v1 = copy.deepcopy(raw_v1)
        ev_v1["vehicle"] = {
            "model": "Legacy EV",
            "energy_type": "ev",
            "usable_range_km": 450,
            "reserve_ratio": 0.2,
            "charge_consumption_kwh_per_100km": 16.0,
            "charge_price_cny_per_kwh": 1.2,
        }
        ev_res = v1_compat.compare_v1_bundle(ev_v1)
        ev_sd = next(o for o in ev_res["options"] if o["option_id"] == "self_drive")
        self.assertIn("Charging cost uses 16.0 kWh/100km at 1.2 CNY/kWh.", ev_sd["assumptions"])

        # Relaxed v1 3-option topology checks detect missing driving/ticket/rental legs
        broken_v1 = copy.deepcopy(raw_v1)
        broken_v1["tickets"] = broken_v1["tickets"][:1]
        broken_v1["routes"] = []
        broken_res = v1_compat.compare_v1_bundle(broken_v1)
        b_by_id = {o["option_id"]: o for o in broken_res["options"]}
        self.assertIn("self_drive driving route", b_by_id["self_drive"]["missing_required"])
        self.assertIn("hsr outbound and return tickets", b_by_id["hsr"]["missing_required"])
        self.assertIn("hybrid outbound and return HSR tickets", b_by_id["hybrid"]["missing_required"])
        self.assertIn("hybrid rental-car route", b_by_id["hybrid"]["missing_required"])

        # Static quarantine checks: zero legacy_v1 identifiers, zero v1 field literals, acyclic DAG, <=250 lines
        scripts_dir = FIXTURES_DIR.parent / "scripts"
        for filename in ("cost_compare.py", "refuel_charge_planner.py"):
            tree = ast.parse((scripts_dir / filename).read_text(encoding="utf-8"), filename=filename)
            leaked = [
                (node.lineno, node.value.strip())
                for node in ast.walk(tree)
                if isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and hygiene.LEGACY_V1_FIELD_RE.match(node.value.strip())
            ]
            self.assertEqual(leaked, [], f"{filename} still contains legacy v1 literals: {leaked}")
            oversized = [
                (node.name, (node.end_lineno or node.lineno) - node.lineno + 1)
                for node in ast.walk(tree)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and ((node.end_lineno or node.lineno) - node.lineno + 1) > hygiene.MAX_NEW_FUNCTION_LINES
            ]
            self.assertEqual(oversized, [], f"{filename} functions exceed 250-line cap: {oversized}")

        cc_tree = ast.parse((scripts_dir / "cost_compare.py").read_text(encoding="utf-8"), filename="cost_compare.py")
        legacy_refs = [
            node.lineno
            for node in ast.walk(cc_tree)
            if (isinstance(node, ast.Name) and node.id == "legacy_v1")
            or (isinstance(node, ast.arg) and node.arg == "legacy_v1")
            or (isinstance(node, ast.keyword) and node.arg == "legacy_v1")
        ]
        self.assertEqual(legacy_refs, [], f"cost_compare.py still references legacy_v1 at lines: {legacy_refs}")

        # v1_compat.py must NOT top-level import cost_compare or refuel_charge_planner (acyclic DAG)
        v1_tree = ast.parse((scripts_dir / "v1_compat.py").read_text(encoding="utf-8"), filename="v1_compat.py")
        v1_top_imports: set[str] = set()
        for node in v1_tree.body:
            if isinstance(node, ast.Import):
                v1_top_imports.update(alias.name.split(".", 1)[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                v1_top_imports.add(node.module.split(".", 1)[0])
        self.assertNotIn("cost_compare", v1_top_imports)
        self.assertNotIn("refuel_charge_planner", v1_top_imports)
        oversized_v1 = [
            (node.name, (node.end_lineno or node.lineno) - node.lineno + 1)
            for node in ast.walk(v1_tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and ((node.end_lineno or node.lineno) - node.lineno + 1) > hygiene.MAX_NEW_FUNCTION_LINES
        ]
        self.assertEqual(oversized_v1, [], f"v1_compat.py functions exceed 250-line cap: {oversized_v1}")

    def test_v1_compat_has_zero_hidden_circular_imports_and_shares_single_source_helpers(self) -> None:
        import ast
        import provider_registry as pr
        import trip_bundle_v2 as v2
        import v1_compat

        scripts_dir = FIXTURES_DIR.parent / "scripts"
        v1_src = (scripts_dir / "v1_compat.py").read_text(encoding="utf-8")
        v1_tree = ast.parse(v1_src, filename="v1_compat.py")

        # 1. Zero circular imports (top-level OR function-local) from v1_compat into higher-level engines
        all_v1_imports: set[str] = set()
        for node in ast.walk(v1_tree):
            if isinstance(node, ast.Import):
                all_v1_imports.update(alias.name.split(".", 1)[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                all_v1_imports.add(node.module.split(".", 1)[0])
        forbidden_higher_layers = {
            "cost_compare",
            "refuel_charge_planner",
            "validate_trip_bundle",
            "validate_overseas",
            "render_pdf",
        }
        self.assertEqual(
            all_v1_imports & forbidden_higher_layers,
            set(),
            f"v1_compat.py has circular/upward imports: {sorted(all_v1_imports & forbidden_higher_layers)}",
        )

        # 2. Centralized single-source helpers exist and duplicated _v1_* clones are removed
        self.assertEqual(v2.energy_poi_kind_for_vehicle({"energy_type": "ev"}), "charging_station")
        self.assertEqual(v2.energy_poi_kind_for_vehicle({"energy_type": "phev"}), "gas_station_or_charging_station")
        self.assertEqual(v2.energy_poi_kind_for_vehicle({"energy_type": "gasoline"}), "gas_station")
        self.assertFalse(hasattr(v1_compat, "_v1_poi_kind"))

        for shared_fn in (
            "resolve_source_provider_id",
            "source_covers_date",
            "text_mentions_provider",
            "weather_attempt_matches_failed_provider",
            "risk_mentions_provider_groups",
        ):
            self.assertTrue(hasattr(pr, shared_fn), f"provider_registry missing shared helper {shared_fn!r}")

        for dup_fn in (
            "_v1_resolved_provider_id",
            "_v1_source_covers_date",
            "_v1_text_mentions_provider",
            "_v1_attempt_matches_provider",
            "_v1_has_weather_fallback_risk",
        ):
            self.assertFalse(hasattr(v1_compat, dup_fn), f"duplicated helper {dup_fn!r} still in v1_compat.py")


if __name__ == "__main__":
    unittest.main()
