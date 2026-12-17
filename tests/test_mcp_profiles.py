"""Offline TDD contract tests for tiered MCP profiles (mainland / mainland_flights / M2 placeholders)."""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import tempfile
import tomllib
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from tests.helpers import FIXTURES_DIR, PY, ROOT, isolated_bin_env, run_cli

MILESTONE = "m1"


class TestMainlandDefaultEquivalence(unittest.TestCase):
    def test_zero_arg_and_explicit_mainland_are_strictly_equivalent_across_clis(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            cfg_default = tmpdir / "default.toml"
            cfg_mainland = tmpdir / "mainland.toml"

            with isolated_bin_env(
                commands=("npx", "uvx"),
                strip_env=(
                    "AMAP_MAPS_API_KEY",
                    "AMAP_WEB_KEY",
                    "TRAVEL_MASTER_AMAP_MCP_URL",
                    "VARIFLIGHT_API_KEY",
                    "TRAVEL_MASTER_VARIFLIGHT_MCP_URL",
                    "FLYAI_API_KEY",
                ),
            ) as (env, _bin_dir):
                boot_default = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/bootstrap.py",
                            "--codex-config",
                            str(cfg_default),
                            "--amap-key",
                            "AMAP_SECRET_UNIT_1",
                            "--json",
                        ],
                        env=env,
                    ).stdout
                )
                boot_mainland = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/bootstrap.py",
                            "--profile",
                            "mainland",
                            "--codex-config",
                            str(cfg_mainland),
                            "--amap-key",
                            "AMAP_SECRET_UNIT_1",
                            "--json",
                        ],
                        env=env,
                    ).stdout
                )

                self.assertEqual(boot_default["profile"], "mainland")
                self.assertEqual(boot_default["profile_source"], "default")
                self.assertEqual(boot_mainland["profile"], "mainland")
                self.assertEqual(boot_mainland["profile_source"], "cli")
                self.assertEqual(boot_default["profile_status"], "active")
                self.assertTrue(boot_default["profile_activated"])
                self.assertEqual(boot_default["next_actions"], [])
                self.assertEqual(boot_mainland["next_actions"], [])
                self.assertEqual(
                    cfg_default.read_text(encoding="utf-8"),
                    cfg_mainland.read_text(encoding="utf-8"),
                )

                chk_default = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/check_mcp_servers.py",
                            "--json",
                            "--client",
                            "codex",
                            "--codex-config",
                            str(cfg_default),
                        ],
                        env=env,
                    ).stdout
                )
                chk_mainland = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/check_mcp_servers.py",
                            "--profile",
                            "mainland",
                            "--json",
                            "--client",
                            "codex",
                            "--codex-config",
                            str(cfg_mainland),
                        ],
                        env=env,
                    ).stdout
                )

                for payload in (chk_default, chk_mainland):
                    self.assertEqual(payload["profile"], "mainland")
                    self.assertEqual(payload["profile_status"], "active")
                    self.assertEqual(payload["probe_mode"], "static_local")
                    self.assertEqual([s["name"] for s in payload["servers"]], ["amap-maps", "12306"])
                    self.assertEqual(payload["missing"], [])
                    self.assertEqual(payload["unready"], [])
                    self.assertEqual(payload["action_required"], [])
                    opt_names = {item["name"] for item in payload["optional_dependencies"]}
                    self.assertEqual(opt_names, {"flyai", "variflight"})
                    for opt in payload["optional_dependencies"]:
                        self.assertFalse(opt["required"])

            # Even when flyai and npx are missing in mainland (proxy amap + uvx 12306),
            # optional flyai/variflight MUST NEVER trigger action_required.
            with isolated_bin_env(
                commands=("uvx",),
                extra_env={"TRAVEL_MASTER_AMAP_MCP_URL": "https://proxy.example/amap/mcp"},
                strip_env=("AMAP_MAPS_API_KEY", "AMAP_WEB_KEY", "VARIFLIGHT_API_KEY", "TRAVEL_MASTER_VARIFLIGHT_MCP_URL"),
            ) as (env_no_flight_bins, _bin_dir):
                cfg_proxy = tmpdir / "proxy.toml"
                run_cli(
                    [
                        PY,
                        "scripts/configure_mcp.py",
                        "--profile",
                        "mainland",
                        "--codex-config",
                        str(cfg_proxy),
                        "--json",
                    ],
                    env=env_no_flight_bins,
                )
                chk_proxy = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/check_mcp_servers.py",
                            "--profile",
                            "mainland",
                            "--json",
                            "--client",
                            "codex",
                            "--codex-config",
                            str(cfg_proxy),
                        ],
                        env=env_no_flight_bins,
                    ).stdout
                )
                self.assertEqual(chk_proxy["action_required"], [])
                self.assertEqual(chk_proxy["missing"], [])
                self.assertEqual(chk_proxy["unready"], [])
                self.assertFalse(chk_proxy["capability_slots"]["domestic_flights"]["required"])

    def test_static_check_performs_zero_outbound_network_calls(self) -> None:
        import check_mcp_servers

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "codex.toml"
            cfg.write_text(
                """
[mcp_servers.amap-maps]
url = "https://proxy.example/amap/mcp"

[mcp_servers."12306"]
command = "uvx"
args = ["--with", "mcp<2", "mcp-server-12306"]
""".lstrip(),
                encoding="utf-8",
            )
            with mock.patch.object(
                socket,
                "create_connection",
                side_effect=AssertionError("network socket opened during static check"),
            ), mock.patch.object(
                urllib.request,
                "urlopen",
                side_effect=AssertionError("HTTP probe attempted during static check"),
            ):
                for prof in ("mainland", "mainland_flights", "overseas"):
                    res = check_mcp_servers.check(client="codex", codex_config=cfg, profile=prof)
                    self.assertEqual(res["probe_mode"], "static_local")
                    self.assertEqual(res["profile"], prof)

    def test_candidate_config_paths_any_client_honors_explicit_codex_config(self) -> None:
        import check_mcp_servers as cms

        custom = Path("/tmp/custom-codex-config.toml")
        paths = cms.candidate_config_paths(client="any", codex_config=custom)
        self.assertIn(custom, paths)
        self.assertNotIn(Path.home() / ".codex" / "config.toml", paths)


class TestMainlandFlightsProfile(unittest.TestCase):
    def test_flyai_cli_detection_direct_npx_and_missing_never_written_to_toml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            codex_cfg = tmpdir / "codex.toml"

            # 1. Direct `flyai` binary + `uvx` + Amap proxy (no `npx`, no `VARIFLIGHT_API_KEY`)
            with isolated_bin_env(
                commands=("flyai", "uvx"),
                extra_env={"TRAVEL_MASTER_AMAP_MCP_URL": "https://proxy.example/amap/mcp"},
                strip_env=(
                    "AMAP_MAPS_API_KEY",
                    "AMAP_WEB_KEY",
                    "VARIFLIGHT_API_KEY",
                    "TRAVEL_MASTER_VARIFLIGHT_MCP_URL",
                    "FLYAI_API_KEY",
                ),
            ) as (env_direct_flyai, _bin_dir):
                cfg_res = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/configure_mcp.py",
                            "--profile",
                            "mainland_flights",
                            "--codex-config",
                            str(codex_cfg),
                            "--json",
                        ],
                        env=env_direct_flyai,
                    ).stdout
                )
                self.assertTrue(cfg_res["configured"])
                self.assertEqual(cfg_res["servers_written"], ["amap-maps", "12306"])
                toml_data = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
                self.assertEqual(set(toml_data["mcp_servers"]), {"amap-maps", "12306"})
                self.assertNotIn("flyai", toml_data["mcp_servers"])
                self.assertNotIn("variflight", toml_data["mcp_servers"])

                chk_direct = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/check_mcp_servers.py",
                            "--profile",
                            "mainland_flights",
                            "--json",
                            "--codex-config",
                            str(codex_cfg),
                        ],
                        env=env_direct_flyai,
                    ).stdout
                )
                self.assertEqual(chk_direct["action_required"], [])
                flyai = chk_direct["cli_tools"][0]
                self.assertEqual(flyai["name"], "flyai")
                self.assertEqual(flyai["kind"], "cli")
                self.assertFalse(flyai["codex_toml_managed"])
                self.assertTrue(flyai["ready_hint"])
                self.assertEqual(flyai["invocation_mode"], "direct_cli")

                vf = next(s for s in chk_direct["servers"] if s["name"] == "variflight")
                self.assertFalse(vf["required"])
                self.assertFalse(vf["ready_hint"])
                self.assertEqual(vf["status"], "optional_degraded")
                self.assertIn("FlyAI", vf["guidance"])
                self.assertIn("Trip.com", vf["guidance"])

                slot = chk_direct["capability_slots"]["domestic_flights"]
                self.assertEqual(slot["status"], "live_ready")
                self.assertTrue(slot["satisfied"])
                self.assertEqual(slot["active_providers"], ["flyai"])

            # 2. No `flyai` binary, fallback via `npx`
            with isolated_bin_env(
                commands=("npx", "uvx"),
                extra_env={"TRAVEL_MASTER_AMAP_MCP_URL": "https://proxy.example/amap/mcp"},
                strip_env=("VARIFLIGHT_API_KEY", "TRAVEL_MASTER_VARIFLIGHT_MCP_URL", "FLYAI_API_KEY"),
            ) as (env_npx_only, _bin_dir):
                chk_npx = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/check_mcp_servers.py",
                            "--profile",
                            "mainland_flights",
                            "--json",
                            "--codex-config",
                            str(codex_cfg),
                        ],
                        env=env_npx_only,
                    ).stdout
                )
                self.assertEqual(chk_npx["action_required"], [])
                self.assertEqual(chk_npx["cli_tools"][0]["invocation_mode"], "npx_fallback")
                self.assertTrue(chk_npx["cli_tools"][0]["ready_hint"])
                self.assertEqual(chk_npx["capability_slots"]["domestic_flights"]["status"], "live_ready")

            # 3. Neither `flyai` nor `npx` available, no VariFlight -> snapshot_only degraded, base still unblocked
            with isolated_bin_env(
                commands=("uvx",),
                extra_env={"TRAVEL_MASTER_AMAP_MCP_URL": "https://proxy.example/amap/mcp"},
                strip_env=("VARIFLIGHT_API_KEY", "TRAVEL_MASTER_VARIFLIGHT_MCP_URL", "FLYAI_API_KEY"),
            ) as (env_no_flyai, _bin_dir):
                chk_missing = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/check_mcp_servers.py",
                            "--profile",
                            "mainland_flights",
                            "--json",
                            "--codex-config",
                            str(codex_cfg),
                        ],
                        env=env_no_flyai,
                    ).stdout
                )
                self.assertEqual(chk_missing["action_required"], [])
                self.assertFalse(chk_missing["cli_tools"][0]["available"])
                self.assertEqual(chk_missing["cli_tools"][0]["status"], "missing_cli")
                slot = chk_missing["capability_slots"]["domestic_flights"]
                self.assertEqual(slot["status"], "snapshot_only")
                self.assertFalse(slot["satisfied"])
                self.assertTrue(slot["degraded"])
                self.assertEqual(slot["fallback_providers"], ["tripcom_snapshot"])

    def test_variflight_env_user_config_and_proxy_url_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            codex_cfg = tmpdir / "codex_vf.toml"
            proxy_cfg = tmpdir / "codex_vf_proxy.toml"
            vf_secret = "VF_SECRET_TOKEN_987654"
            amap_secret = "AMAP_SECRET_TOKEN_123456"

            # 1. VARIFLIGHT_API_KEY in env -> detected before configure, written to user TOML on configure
            with isolated_bin_env(
                commands=("npx", "uvx"),
                extra_env={"VARIFLIGHT_API_KEY": vf_secret, "AMAP_MAPS_API_KEY": amap_secret},
                strip_env=("TRAVEL_MASTER_AMAP_MCP_URL", "TRAVEL_MASTER_VARIFLIGHT_MCP_URL"),
            ) as (env_with_vf, _bin_dir):
                pre_chk = run_cli(
                    [
                        PY,
                        "scripts/check_mcp_servers.py",
                        "--profile",
                        "mainland_flights",
                        "--json",
                        "--codex-config",
                        str(codex_cfg),
                    ],
                    env=env_with_vf,
                )
                self.assertNotIn(vf_secret, pre_chk.stdout + pre_chk.stderr)
                self.assertNotIn(amap_secret, pre_chk.stdout + pre_chk.stderr)
                pre_data = json.loads(pre_chk.stdout)
                vf_pre = next(s for s in pre_data["servers"] if s["name"] == "variflight")
                self.assertEqual(vf_pre["key_source"], "environment")
                self.assertEqual(vf_pre["env_present"], ["VARIFLIGHT_API_KEY"])
                self.assertEqual(vf_pre["status"], "env_ready_unconfigured")
                self.assertTrue(vf_pre["credentials_available"])

                cfg_proc = run_cli(
                    [
                        PY,
                        "scripts/configure_mcp.py",
                        "--profile",
                        "mainland_flights",
                        "--codex-config",
                        str(codex_cfg),
                        "--json",
                    ],
                    env=env_with_vf,
                )
                self.assertNotIn(vf_secret, cfg_proc.stdout + cfg_proc.stderr)
                self.assertNotIn(amap_secret, cfg_proc.stdout + cfg_proc.stderr)
                cfg_data = json.loads(cfg_proc.stdout)
                self.assertTrue(cfg_data["configured"])
                self.assertEqual(cfg_data["servers_written"], ["amap-maps", "12306", "variflight"])
                written = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
                self.assertEqual(set(written["mcp_servers"]), {"amap-maps", "12306", "variflight"})
                self.assertNotIn("flyai", written["mcp_servers"])
                self.assertEqual(
                    written["mcp_servers"]["variflight"]["env"]["VARIFLIGHT_API_KEY"],
                    vf_secret,
                )

            # 2. Strip env vars -> check reads VARIFLIGHT_API_KEY strictly from user-level config.toml
            with isolated_bin_env(
                commands=("npx", "uvx"),
                strip_env=(
                    "AMAP_MAPS_API_KEY",
                    "AMAP_WEB_KEY",
                    "TRAVEL_MASTER_AMAP_MCP_URL",
                    "VARIFLIGHT_API_KEY",
                    "TRAVEL_MASTER_VARIFLIGHT_MCP_URL",
                ),
            ) as (env_clean, _bin_dir):
                post_chk = run_cli(
                    [
                        PY,
                        "scripts/check_mcp_servers.py",
                        "--profile",
                        "mainland_flights",
                        "--json",
                        "--codex-config",
                        str(codex_cfg),
                    ],
                    env=env_clean,
                )
                self.assertNotIn(vf_secret, post_chk.stdout + post_chk.stderr)
                self.assertNotIn(amap_secret, post_chk.stdout + post_chk.stderr)
                post_data = json.loads(post_chk.stdout)
                vf_post = next(s for s in post_data["servers"] if s["name"] == "variflight")
                self.assertTrue(vf_post["configured"])
                self.assertTrue(vf_post["ready_hint"])
                self.assertEqual(vf_post["key_source"], "config")
                self.assertEqual(vf_post["status"], "ready")
                self.assertEqual(
                    post_data["capability_slots"]["domestic_flights"]["active_providers"],
                    ["flyai", "variflight"],
                )

            # 3. TRAVEL_MASTER_VARIFLIGHT_MCP_URL proxy works even without npx/flyai
            with isolated_bin_env(
                commands=("uvx",),
                extra_env={
                    "TRAVEL_MASTER_AMAP_MCP_URL": "https://proxy.example/amap/mcp",
                    "TRAVEL_MASTER_VARIFLIGHT_MCP_URL": "https://proxy.example/variflight/mcp",
                },
                strip_env=("AMAP_MAPS_API_KEY", "AMAP_WEB_KEY", "VARIFLIGHT_API_KEY"),
            ) as (env_proxy, _bin_dir):
                run_cli(
                    [
                        PY,
                        "scripts/configure_mcp.py",
                        "--profile",
                        "mainland_flights",
                        "--codex-config",
                        str(proxy_cfg),
                        "--json",
                    ],
                    env=env_proxy,
                )
                proxy_toml = tomllib.loads(proxy_cfg.read_text(encoding="utf-8"))
                self.assertEqual(
                    proxy_toml["mcp_servers"]["variflight"],
                    {"url": "https://proxy.example/variflight/mcp"},
                )
                chk_proxy = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/check_mcp_servers.py",
                            "--profile",
                            "mainland_flights",
                            "--json",
                            "--codex-config",
                            str(proxy_cfg),
                        ],
                        env=env_proxy,
                    ).stdout
                )
                vf_proxy = next(s for s in chk_proxy["servers"] if s["name"] == "variflight")
                self.assertTrue(vf_proxy["ready_hint"])
                self.assertEqual(vf_proxy["key_source"], "proxy")
                self.assertEqual(
                    chk_proxy["capability_slots"]["domestic_flights"]["status"],
                    "live_ready",
                )
                self.assertEqual(
                    chk_proxy["capability_slots"]["domestic_flights"]["active_providers"],
                    ["variflight"],
                )


class TestTripRequestDerivationAndM2Placeholders(unittest.TestCase):
    def test_trip_request_derives_profiles_deterministically_across_v1_v2_and_regions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            codex_cfg = tmpdir / "codex.toml"

            # Normalized v2 domestic flight request (Beijing -> Sanya from fixtures/v2/sample_request_v2.json)
            norm_sanya = tmpdir / "norm_sanya.json"
            run_cli(
                [
                    PY,
                    "scripts/normalize_trip_request.py",
                    str(FIXTURES_DIR / "v2" / "sample_request_v2.json"),
                    "-o",
                    str(norm_sanya),
                ]
            )

            # Normalized v2 pure mainland non-flight request (Shanghai -> Hangzhou)
            hz_req = tmpdir / "hz_req.json"
            hz_req.write_text(
                json.dumps(
                    {
                        "trip": {
                            "origin": {"name_zh": "上海", "jurisdiction": "CN"},
                            "destinations": [{"name_zh": "杭州", "jurisdiction": "CN"}],
                            "start_date": "2026-10-01",
                            "end_date": "2026-10-03",
                            "travelers": 2,
                            "preferences": {"compare_modes": ["self_drive", "hsr", "hsr_rental"]},
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            norm_hz = tmpdir / "norm_hz.json"
            run_cli([PY, "scripts/normalize_trip_request.py", str(hz_req), "-o", str(norm_hz)])

            # Cross-region Mainland <-> HMT (Shenzhen -> Hong Kong + Macao)
            hmt_req = tmpdir / "hmt_req.json"
            hmt_req.write_text(
                json.dumps(
                    {
                        "trip": {
                            "origin": {"name_zh": "深圳", "jurisdiction": "CN"},
                            "destinations": [
                                {"name_zh": "香港", "local_name": "Hong Kong", "jurisdiction": "HK", "timezone": "Asia/Hong_Kong"},
                                {"name_zh": "澳门", "local_name": "Macao", "jurisdiction": "MO", "timezone": "Asia/Macau"},
                            ],
                            "start_date": "2026-10-01",
                            "end_date": "2026-10-03",
                            "travelers": 2,
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            norm_hmt = tmpdir / "norm_hmt.json"
            run_cli([PY, "scripts/normalize_trip_request.py", str(hmt_req), "-o", str(norm_hmt)])

            # Pure overseas (Paris -> Zurich)
            eu_req = tmpdir / "eu_req.json"
            eu_req.write_text(
                json.dumps(
                    {
                        "trip": {
                            "origin": {"name_zh": "巴黎", "local_name": "Paris", "jurisdiction": "FR", "timezone": "Europe/Paris"},
                            "destinations": [
                                {"name_zh": "苏黎世", "local_name": "Zurich", "jurisdiction": "CH", "timezone": "Europe/Zurich"}
                            ],
                            "start_date": "2026-10-01",
                            "end_date": "2026-10-05",
                            "travelers": 2,
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            norm_eu = tmpdir / "norm_eu.json"
            run_cli([PY, "scripts/normalize_trip_request.py", str(eu_req), "-o", str(norm_eu)])

            # Raw mixed string origin + overseas destination dict (must still detect mainland_china + overseas -> all)
            mixed_raw = tmpdir / "mixed_raw.json"
            mixed_raw.write_text(
                json.dumps(
                    {
                        "trip": {
                            "origin": "上海",
                            "destinations": [{"name_zh": "东京", "local_name": "Tokyo", "jurisdiction": "JP"}],
                            "start_date": "2026-10-01",
                            "end_date": "2026-10-06",
                            "travelers": 2,
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            # Domestic bundle where only flight option is marked not_applicable -> mainland
            non_flight_bundle = tmpdir / "non_flight_bundle.json"
            non_flight_bundle.write_text(
                json.dumps(
                    {
                        "schema_version": "trip_bundle.v2",
                        "trip": {
                            "travel_regions": ["mainland_china"],
                            "border_crossing": {"type": "none"},
                            "preferences": {"compare_modes": ["self_drive", "hsr"]},
                        },
                        "transport_options": [
                            {"id": "flight_transit", "template": "flight_transit", "applicability": "not_applicable"},
                            {"id": "hsr", "template": "hsr", "applicability": "applicable"},
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            with isolated_bin_env(
                commands=("npx", "uvx"),
                extra_env={"TRAVEL_MASTER_AMAP_MCP_URL": "https://proxy.example/amap/mcp"},
                strip_env=("AMAP_MAPS_API_KEY", "AMAP_WEB_KEY", "VARIFLIGHT_API_KEY", "TRAVEL_MASTER_VARIFLIGHT_MCP_URL"),
            ) as (env, _bin_dir):
                # Bootstrap and configure_mcp with normalized Beijing->Sanya v2 request derive mainland_flights
                boot = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/bootstrap.py",
                            "--trip-request",
                            str(norm_sanya),
                            "--codex-config",
                            str(codex_cfg),
                            "--json",
                        ],
                        env=env,
                    ).stdout
                )
                self.assertEqual(boot["profile"], "mainland_flights")
                self.assertEqual(boot["profile_source"], "trip_request")
                self.assertTrue(boot["profile_activated"])
                self.assertEqual(boot["trip_request"]["travel_regions"], ["mainland_china"])
                self.assertTrue(boot["trip_request"]["flight_candidate_detected"])

                cfg_from_req = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/configure_mcp.py",
                            "--trip-request",
                            str(norm_sanya),
                            "--codex-config",
                            str(codex_cfg),
                            "--json",
                        ],
                        env=env,
                    ).stdout
                )
                self.assertEqual(cfg_from_req["profile"], "mainland_flights")
                self.assertEqual(cfg_from_req["profile_source"], "trip_request")
                self.assertTrue(cfg_from_req["configured"])
                self.assertNotIn("flyai", tomllib.loads(codex_cfg.read_text(encoding="utf-8"))["mcp_servers"])

                cases = [
                    (FIXTURES_DIR / "sample_request.json", "mainland", "active", ["mainland_china"]),
                    (norm_hz, "mainland", "active", ["mainland_china"]),
                    (non_flight_bundle, "mainland", "active", ["mainland_china"]),
                    (FIXTURES_DIR / "v2" / "sample_request_v2.json", "mainland_flights", "active", ["mainland_china"]),
                    (norm_sanya, "mainland_flights", "active", ["mainland_china"]),
                    (norm_hmt, "all", "reserved_m2", ["mainland_china", "overseas"]),
                    (mixed_raw, "all", "reserved_m2", ["mainland_china", "overseas"]),
                    (norm_eu, "overseas", "reserved_m2", ["overseas"]),
                ]
                for req_path, expected_profile, expected_status, expected_regions in cases:
                    with self.subTest(req=req_path.name):
                        chk = json.loads(
                            run_cli(
                                [
                                    PY,
                                    "scripts/check_mcp_servers.py",
                                    "--trip-request",
                                    str(req_path),
                                    "--json",
                                    "--codex-config",
                                    str(codex_cfg),
                                ],
                                env=env,
                            ).stdout
                        )
                        self.assertEqual(chk["profile"], expected_profile)
                        self.assertEqual(chk["profile_source"], "trip_request")
                        self.assertEqual(chk["profile_status"], expected_status)
                        self.assertEqual(chk["trip_request"]["travel_regions"], expected_regions)

                # Explicit --profile overrides --trip-request while keeping derivation metadata
                override = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/check_mcp_servers.py",
                            "--profile",
                            "mainland",
                            "--trip-request",
                            str(norm_sanya),
                            "--json",
                            "--codex-config",
                            str(codex_cfg),
                        ],
                        env=env,
                    ).stdout
                )
                self.assertEqual(override["profile"], "mainland")
                self.assertEqual(override["profile_source"], "cli")
                self.assertEqual(override["trip_request"]["profile"], "mainland_flights")

                # Missing trip-request file returns clean non-zero error across all 3 CLIs
                missing_req = tmpdir / "does_not_exist.json"
                for script in ("scripts/check_mcp_servers.py", "scripts/configure_mcp.py", "scripts/bootstrap.py"):
                    bad = run_cli([PY, script, "--trip-request", str(missing_req), "--json"], env=env, check=False)
                    self.assertNotEqual(bad.returncode, 0)
                    self.assertIn("error:", bad.stderr.lower())

    def test_m2_reserved_overseas_and_all_placeholders_never_crash_or_mutate_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            codex_cfg = tmpdir / "untouched.toml"
            original_content = '[mcp_servers.other]\ncommand = "keep-me"\nargs = []\n'
            codex_cfg.write_text(original_content, encoding="utf-8")

            with isolated_bin_env(
                commands=(),
                strip_env=("AMAP_MAPS_API_KEY", "AMAP_WEB_KEY", "TRAVEL_MASTER_AMAP_MCP_URL", "VARIFLIGHT_API_KEY"),
            ) as (env, _bin_dir):
                for profile in ("overseas", "all"):
                    with self.subTest(profile=profile):
                        # check_mcp_servers JSON + text
                        chk_json = json.loads(
                            run_cli(
                                [
                                    PY,
                                    "scripts/check_mcp_servers.py",
                                    "--profile",
                                    profile,
                                    "--json",
                                    "--codex-config",
                                    str(codex_cfg),
                                ],
                                env=env,
                            ).stdout
                        )
                        self.assertEqual(chk_json["profile"], profile)
                        self.assertEqual(chk_json["profile_status"], "reserved_m2")
                        self.assertFalse(chk_json["profile_activated"])
                        self.assertEqual(chk_json["profile_milestone"], "m2")
                        self.assertEqual(chk_json["action_required"], [])
                        self.assertTrue(chk_json["placeholder_notice"])
                        self.assertEqual(chk_json["capability_slots"]["overseas_maps"]["status"], "reserved_m2")

                        chk_text = run_cli(
                            [PY, "scripts/check_mcp_servers.py", "--profile", profile, "--codex-config", str(codex_cfg)],
                            env=env,
                        )
                        self.assertIn("reserved_m2", chk_text.stdout)

                        # configure_mcp JSON + text (must NOT mutate codex_cfg)
                        cfg_json = json.loads(
                            run_cli(
                                [
                                    PY,
                                    "scripts/configure_mcp.py",
                                    "--profile",
                                    profile,
                                    "--codex-config",
                                    str(codex_cfg),
                                    "--json",
                                ],
                                env=env,
                            ).stdout
                        )
                        self.assertEqual(cfg_json["profile_status"], "reserved_m2")
                        self.assertFalse(cfg_json["configured"])
                        self.assertFalse(cfg_json["changed"])
                        self.assertEqual(cfg_json["servers_written"], [])
                        self.assertEqual(codex_cfg.read_text(encoding="utf-8"), original_content)

                        # bootstrap JSON + text (must NOT mutate codex_cfg)
                        boot_json = json.loads(
                            run_cli(
                                [
                                    PY,
                                    "scripts/bootstrap.py",
                                    "--profile",
                                    profile,
                                    "--codex-config",
                                    str(codex_cfg),
                                    "--json",
                                ],
                                env=env,
                            ).stdout
                        )
                        self.assertEqual(boot_json["profile_status"], "reserved_m2")
                        self.assertFalse(boot_json["wrote_config"])
                        self.assertFalse(boot_json["restart_required"])
                        self.assertEqual(codex_cfg.read_text(encoding="utf-8"), original_content)


class TestProfileIsolatedTomlUpdates(unittest.TestCase):
    def test_configure_mcp_is_profile_isolated_non_destructive_and_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            codex_cfg = Path(tmp) / "codex.toml"
            codex_cfg.write_text(
                """
model = "gpt-5"

[mcp_servers.other]
command = "custom-mcp"
args = ["--serve"]

[mcp_servers.tomtom-maps]
command = "npx"
args = ["-y", "@tomtom-org/tomtom-mcp"]

[mcp_servers.tomtom-maps.env]
TOMTOM_API_KEY = "KEEP_TOMTOM_KEY"

[mcp_servers.kiwi-flights]
url = "https://mcp.kiwi.com"

[mcp_servers.variflight]
command = "npx"
args = ["-y", "@variflight-ai/variflight-mcp"]

[mcp_servers.variflight.env]
VARIFLIGHT_API_KEY = "EXISTING_USER_VF_KEY"

[mcp_servers.amap-maps]
command = "old-npx"
args = ["old"]

[mcp_servers.amap-maps.env]
AMAP_MAPS_API_KEY = "OLD_AMAP"

[mcp_servers."12306"]
command = "old-uvx"
args = ["old"]
""".lstrip(),
                encoding="utf-8",
            )

            # 1. --profile mainland only updates amap-maps & 12306; preserves variflight, tomtom-maps, kiwi-flights, other
            with isolated_bin_env(
                commands=("npx", "uvx"),
                strip_env=(
                    "AMAP_MAPS_API_KEY",
                    "AMAP_WEB_KEY",
                    "TRAVEL_MASTER_AMAP_MCP_URL",
                    "VARIFLIGHT_API_KEY",
                    "TRAVEL_MASTER_VARIFLIGHT_MCP_URL",
                ),
            ) as (env_base, _bin_dir):
                res1 = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/configure_mcp.py",
                            "--profile",
                            "mainland",
                            "--codex-config",
                            str(codex_cfg),
                            "--amap-key",
                            "NEW_AMAP_KEY",
                            "--json",
                        ],
                        env=env_base,
                    ).stdout
                )
                self.assertTrue(res1["configured"])
                self.assertTrue(res1["changed"])
                self.assertEqual(res1["servers_written"], ["amap-maps", "12306"])

                parsed1 = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
                self.assertEqual(parsed1["model"], "gpt-5")
                self.assertEqual(parsed1["mcp_servers"]["other"]["command"], "custom-mcp")
                self.assertEqual(
                    parsed1["mcp_servers"]["tomtom-maps"]["env"]["TOMTOM_API_KEY"],
                    "KEEP_TOMTOM_KEY",
                )
                self.assertEqual(parsed1["mcp_servers"]["kiwi-flights"]["url"], "https://mcp.kiwi.com")
                self.assertEqual(
                    parsed1["mcp_servers"]["variflight"]["env"]["VARIFLIGHT_API_KEY"],
                    "EXISTING_USER_VF_KEY",
                )
                self.assertEqual(
                    parsed1["mcp_servers"]["amap-maps"]["env"]["AMAP_MAPS_API_KEY"],
                    "NEW_AMAP_KEY",
                )
                self.assertEqual(
                    parsed1["mcp_servers"]["12306"]["args"],
                    ["--with", "mcp<2", "mcp-server-12306"],
                )

                # Idempotency on second --profile mainland run
                snapshot_before = codex_cfg.read_text(encoding="utf-8")
                res2 = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/configure_mcp.py",
                            "--profile",
                            "mainland",
                            "--codex-config",
                            str(codex_cfg),
                            "--amap-key",
                            "NEW_AMAP_KEY",
                            "--json",
                        ],
                        env=env_base,
                    ).stdout
                )
                self.assertTrue(res2["configured"])
                self.assertFalse(res2["changed"])
                self.assertFalse(res2["restart_required"])
                self.assertEqual(codex_cfg.read_text(encoding="utf-8"), snapshot_before)

                # 2. --profile mainland_flights WITHOUT VARIFLIGHT_API_KEY preserves existing user variflight
                res_mf_keep = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/configure_mcp.py",
                            "--profile",
                            "mainland_flights",
                            "--codex-config",
                            str(codex_cfg),
                            "--amap-key",
                            "NEW_AMAP_KEY",
                            "--json",
                        ],
                        env=env_base,
                    ).stdout
                )
                self.assertTrue(res_mf_keep["configured"])
                self.assertFalse(res_mf_keep["changed"])
                self.assertEqual(res_mf_keep["servers_written"], ["amap-maps", "12306"])
                self.assertEqual(res_mf_keep["optional_servers"][0]["status"], "preserved_existing")
                parsed_keep = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
                self.assertEqual(
                    parsed_keep["mcp_servers"]["variflight"]["env"]["VARIFLIGHT_API_KEY"],
                    "EXISTING_USER_VF_KEY",
                )
                self.assertNotIn("flyai", parsed_keep["mcp_servers"])

            # 3. --profile mainland_flights WITH VARIFLIGHT_API_KEY updates variflight while preserving overseas/other
            with isolated_bin_env(
                commands=("npx", "uvx"),
                extra_env={"VARIFLIGHT_API_KEY": "ROTATED_VF_KEY"},
                strip_env=("AMAP_MAPS_API_KEY", "AMAP_WEB_KEY", "TRAVEL_MASTER_AMAP_MCP_URL", "TRAVEL_MASTER_VARIFLIGHT_MCP_URL"),
            ) as (env_vf, _bin_dir):
                res_mf_upd = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/configure_mcp.py",
                            "--profile",
                            "mainland_flights",
                            "--codex-config",
                            str(codex_cfg),
                            "--amap-key",
                            "NEW_AMAP_KEY",
                            "--json",
                        ],
                        env=env_vf,
                    ).stdout
                )
                self.assertTrue(res_mf_upd["configured"])
                self.assertTrue(res_mf_upd["changed"])
                self.assertEqual(res_mf_upd["servers_written"], ["amap-maps", "12306", "variflight"])

                parsed_upd = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
                self.assertEqual(
                    parsed_upd["mcp_servers"]["variflight"]["env"]["VARIFLIGHT_API_KEY"],
                    "ROTATED_VF_KEY",
                )
                self.assertEqual(
                    parsed_upd["mcp_servers"]["tomtom-maps"]["env"]["TOMTOM_API_KEY"],
                    "KEEP_TOMTOM_KEY",
                )
                self.assertEqual(parsed_upd["mcp_servers"]["kiwi-flights"]["url"], "https://mcp.kiwi.com")
                self.assertEqual(parsed_upd["mcp_servers"]["other"]["command"], "custom-mcp")
                self.assertNotIn("flyai", parsed_upd["mcp_servers"])

                # Idempotency on second mainland_flights run
                res_mf_again = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/configure_mcp.py",
                            "--profile",
                            "mainland_flights",
                            "--codex-config",
                            str(codex_cfg),
                            "--amap-key",
                            "NEW_AMAP_KEY",
                            "--json",
                        ],
                        env=env_vf,
                    ).stdout
                )
                self.assertFalse(res_mf_again["changed"])
                self.assertFalse(res_mf_again["restart_required"])

            # 4. Switching back to --profile mainland preserves ROTATED_VF_KEY and other profiles
            with isolated_bin_env(
                commands=("npx", "uvx"),
                strip_env=("AMAP_MAPS_API_KEY", "AMAP_WEB_KEY", "TRAVEL_MASTER_AMAP_MCP_URL", "VARIFLIGHT_API_KEY", "TRAVEL_MASTER_VARIFLIGHT_MCP_URL"),
            ) as (env_back, _bin_dir):
                run_cli(
                    [
                        PY,
                        "scripts/configure_mcp.py",
                        "--profile",
                        "mainland",
                        "--codex-config",
                        str(codex_cfg),
                        "--amap-key",
                        "NEW_AMAP_KEY",
                        "--json",
                    ],
                    env=env_back,
                )
                parsed_back = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
                self.assertEqual(
                    parsed_back["mcp_servers"]["variflight"]["env"]["VARIFLIGHT_API_KEY"],
                    "ROTATED_VF_KEY",
                )
                self.assertEqual(
                    parsed_back["mcp_servers"]["tomtom-maps"]["env"]["TOMTOM_API_KEY"],
                    "KEEP_TOMTOM_KEY",
                )
                self.assertEqual(parsed_back["mcp_servers"]["kiwi-flights"]["url"], "https://mcp.kiwi.com")


class TestCredentialRedlinesRegistryAndKeyring(unittest.TestCase):
    def test_zero_plaintext_secret_leakage_in_json_text_and_repo_json_config(self) -> None:
        amap_secret = "AMAP_SUPER_SECRET_KEY_XYZ999"
        vf_secret = "VARIFLIGHT_SUPER_SECRET_KEY_ABC777"

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            codex_cfg = tmpdir / "codex.toml"
            generic_json_cfg = tmpdir / "repo_mcp.json"
            enc_cache_path = ROOT / "assets" / "amap_key.enc.json"
            enc_cache_before = enc_cache_path.read_bytes() if enc_cache_path.exists() else None

            with isolated_bin_env(
                commands=("npx", "uvx", "flyai"),
                extra_env={
                    "AMAP_MAPS_API_KEY": amap_secret,
                    "VARIFLIGHT_API_KEY": vf_secret,
                },
                strip_env=("TRAVEL_MASTER_AMAP_MCP_URL", "TRAVEL_MASTER_VARIFLIGHT_MCP_URL"),
            ) as (env, _bin_dir):
                commands = [
                    [PY, "scripts/bootstrap.py", "--profile", "mainland_flights", "--codex-config", str(codex_cfg), "--amap-key", amap_secret, "--json"],
                    [PY, "scripts/bootstrap.py", "--profile", "mainland_flights", "--codex-config", str(codex_cfg), "--amap-key", amap_secret],
                    [PY, "scripts/configure_mcp.py", "--profile", "mainland_flights", "--codex-config", str(codex_cfg), "--amap-key", amap_secret, "--json"],
                    [PY, "scripts/configure_mcp.py", "--profile", "mainland_flights", "--codex-config", str(codex_cfg), "--amap-key", amap_secret],
                    [PY, "scripts/check_mcp_servers.py", "--profile", "mainland_flights", "--codex-config", str(codex_cfg), "--json"],
                    [PY, "scripts/check_mcp_servers.py", "--profile", "mainland_flights", "--codex-config", str(codex_cfg)],
                    [
                        PY,
                        "scripts/check_mcp_servers.py",
                        "--profile",
                        "mainland_flights",
                        "--write-config",
                        str(generic_json_cfg),
                    ],
                ]
                for cmd in commands:
                    with self.subTest(cmd=" ".join(cmd[1:4])):
                        proc = run_cli(cmd, env=env)
                        combined = proc.stdout + "\n" + proc.stderr
                        self.assertNotIn(amap_secret, combined)
                        self.assertNotIn(vf_secret, combined)

                # Generic/repo JSON config MUST NEVER contain new BYOK key VARIFLIGHT_API_KEY
                written_json_text = generic_json_cfg.read_text(encoding="utf-8")
                self.assertNotIn(vf_secret, written_json_text)
                self.assertNotIn("VARIFLIGHT_API_KEY", written_json_text)
                written_json = json.loads(written_json_text)
                self.assertNotIn("variflight", written_json["mcpServers"])

            # Existing repo encrypted cache was not modified
            enc_cache_after = enc_cache_path.read_bytes() if enc_cache_path.exists() else None
            self.assertEqual(enc_cache_after, enc_cache_before)

    def test_isolated_path_stubs_reproduce_ready_and_unready_and_detect_blacklisted_mcp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            codex_cfg = Path(tmp) / "codex_blacklist.toml"
            codex_cfg.write_text(
                """
[mcp_servers.amap-maps]
command = "npx"
args = ["-y", "@amap/amap-maps-mcp-server"]

[mcp_servers.amap-maps.env]
AMAP_MAPS_API_KEY = "FAKE_TEST_AMAP_KEY"

[mcp_servers."12306"]
command = "uvx"
args = ["--with", "mcp<2", "mcp-server-12306"]

[mcp_servers.legacy-gmaps]
command = "npx"
args = ["-y", "@modelcontextprotocol/server-google-maps"]
""".lstrip(),
                encoding="utf-8",
            )

            # Ready when npx + uvx stubs exist on isolated PATH
            with isolated_bin_env(
                commands=("npx", "uvx"),
                strip_env=("AMAP_MAPS_API_KEY", "AMAP_WEB_KEY", "TRAVEL_MASTER_AMAP_MCP_URL"),
            ) as (ready_env, _bin_dir):
                ready_data = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/check_mcp_servers.py",
                            "--profile",
                            "mainland",
                            "--json",
                            "--codex-config",
                            str(codex_cfg),
                        ],
                        env=ready_env,
                    ).stdout
                )
                self.assertEqual(ready_data["action_required"], [])
                self.assertEqual(ready_data["unready"], [])
                # PROVIDER_REGISTRY blacklist check catches legacy @modelcontextprotocol/server-google-maps
                banned = ready_data["blacklisted_servers_detected"]
                self.assertEqual(len(banned), 1)
                self.assertEqual(banned[0]["server_name"], "legacy-gmaps")
                self.assertEqual(banned[0]["provider_id"], "server-google-maps")

            # Unready when isolated PATH has only uvx (npx missing -> amap-maps unready, 12306 ready)
            with isolated_bin_env(
                commands=("uvx",),
                strip_env=("AMAP_MAPS_API_KEY", "AMAP_WEB_KEY", "TRAVEL_MASTER_AMAP_MCP_URL"),
            ) as (partial_env, _bin_dir):
                partial_data = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/check_mcp_servers.py",
                            "--profile",
                            "mainland",
                            "--json",
                            "--codex-config",
                            str(codex_cfg),
                        ],
                        env=partial_env,
                    ).stdout
                )
                self.assertEqual(partial_data["unready"], ["amap-maps"])
                self.assertEqual(partial_data["action_required"], ["amap-maps"])

            # Both unready when isolated PATH is empty
            with isolated_bin_env(
                commands=(),
                strip_env=("AMAP_MAPS_API_KEY", "AMAP_WEB_KEY", "TRAVEL_MASTER_AMAP_MCP_URL"),
            ) as (empty_env, _bin_dir):
                empty_data = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/check_mcp_servers.py",
                            "--profile",
                            "mainland_flights",
                            "--json",
                            "--codex-config",
                            str(codex_cfg),
                        ],
                        env=empty_env,
                    ).stdout
                )
                self.assertEqual(set(empty_data["unready"]), {"amap-maps", "12306"})
                self.assertEqual(set(empty_data["action_required"]), {"amap-maps", "12306"})
                self.assertEqual(empty_data["cli_tools"][0]["status"], "missing_cli")
                self.assertEqual(empty_data["capability_slots"]["domestic_flights"]["status"], "snapshot_only")

    def test_amap_keyring_cli_round_trip_stays_amap_only_and_skips_without_cryptography(self) -> None:
        if importlib.util.find_spec("cryptography") is None:
            self.skipTest("optional cryptography dependency is not installed")

        amap_secret = "KEYRING_AMAP_SECRET_42"
        vf_secret = "KEYRING_VF_MUST_NOT_STORE_99"
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            codex_toml = tmpdir / "codex.toml"
            enc_out = tmpdir / "amap_key.enc.json"
            codex_toml.write_text(
                f"""
[mcp_servers.amap-maps.env]
AMAP_MAPS_API_KEY = "{amap_secret}"

[mcp_servers.variflight.env]
VARIFLIGHT_API_KEY = "{vf_secret}"
""".lstrip(),
                encoding="utf-8",
            )
            env = os.environ.copy()
            env["TRAVEL_MASTER_KEYRING_SECRET"] = "mcp-profile-roundtrip-secret"

            imp = run_cli(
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
            self.assertNotIn(amap_secret, imp.stdout + imp.stderr)
            self.assertNotIn(vf_secret, imp.stdout + imp.stderr)
            enc_text = enc_out.read_text(encoding="utf-8")
            self.assertNotIn(amap_secret, enc_text)
            self.assertNotIn(vf_secret, enc_text)

            st_json = run_cli(
                [PY, "scripts/amap_keyring.py", "status", "--path", str(enc_out), "--json"],
                env=env,
            )
            self.assertNotIn(amap_secret, st_json.stdout + st_json.stderr)
            self.assertNotIn(vf_secret, st_json.stdout + st_json.stderr)
            st_data = json.loads(st_json.stdout)
            self.assertTrue(st_data["usable"])
            self.assertEqual(st_data["source"], "bundled_encrypted_cache")

            st_text = run_cli(
                [PY, "scripts/amap_keyring.py", "status", "--path", str(enc_out)],
                env=env,
            )
            self.assertEqual(st_text.stdout.strip(), "usable")
            self.assertNotIn(amap_secret, st_text.stdout + st_text.stderr)

            # Wrong secret cannot decrypt
            wrong_env = dict(env)
            wrong_env["TRAVEL_MASTER_KEYRING_SECRET"] = "different-secret"
            bad_st = run_cli(
                [PY, "scripts/amap_keyring.py", "status", "--path", str(enc_out), "--json"],
                env=wrong_env,
                check=False,
            )
            self.assertNotEqual(bad_st.returncode, 0)
            self.assertFalse(json.loads(bad_st.stdout)["usable"])


if __name__ == "__main__":
    unittest.main()
