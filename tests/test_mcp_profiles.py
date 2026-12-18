"""Offline TDD contract tests for tiered MCP profiles (mainland / mainland_flights / overseas / all) and --probe."""

from __future__ import annotations

import http.server
import importlib.util
import json
import os
import socket
import tempfile
import threading
import time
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
                for prof in ("mainland", "mainland_flights", "overseas", "all"):
                    res = check_mcp_servers.check(client="codex", codex_config=cfg, profile=prof)
                    self.assertEqual(res["probe_mode"], "static_local")
                    self.assertEqual(res["probe_results"], [])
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
                    (norm_hmt, "all", "active", ["mainland_china", "overseas"]),
                    (mixed_raw, "all", "active", ["mainland_china", "overseas"]),
                    (norm_eu, "overseas", "active", ["overseas"]),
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

    def test_activated_overseas_and_all_profiles_preserve_custom_sections_and_never_return_reserved_m2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            codex_cfg = tmpdir / "custom.toml"
            original_content = '[mcp_servers.other]\ncommand = "keep-me"\nargs = []\n'
            codex_cfg.write_text(original_content, encoding="utf-8")

            with isolated_bin_env(
                commands=(),
                strip_env=(
                    "AMAP_MAPS_API_KEY",
                    "AMAP_WEB_KEY",
                    "TRAVEL_MASTER_AMAP_MCP_URL",
                    "VARIFLIGHT_API_KEY",
                    "TRAVEL_MASTER_VARIFLIGHT_MCP_URL",
                    "TOMTOM_API_KEY",
                    "TRAVEL_MASTER_TOMTOM_MAPS_MCP_URL",
                    "GOOGLE_MAPS_API_KEY",
                    "TRAVEL_MASTER_GOOGLE_MAPS_MCP_URL",
                    "HERE_API_KEY",
                    "TRAVEL_MASTER_HERE_MAPS_MCP_URL",
                    "GEOAPIFY_API_KEY",
                    "ORS_API_KEY",
                    "OCM_API_KEY",
                    "SERPAPI_API_KEY",
                    "TRAVEL_MASTER_SERPAPI_MCP_URL",
                    "TRAVEL_MASTER_KIWI_FLIGHTS_MCP_URL",
                    "TDX_CLIENT_ID",
                    "TDX_CLIENT_SECRET",
                ),
            ) as (env, _bin_dir):
                for profile in ("overseas", "all"):
                    with self.subTest(profile=profile):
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
                        self.assertEqual(chk_json["profile_status"], "active")
                        self.assertTrue(chk_json["profile_activated"])
                        self.assertEqual(chk_json["profile_milestone"], "m2")
                        self.assertIsNone(chk_json["placeholder_notice"])
                        self.assertEqual(chk_json["probe_mode"], "static_local")
                        self.assertEqual(chk_json["capability_slots"]["overseas_maps"]["status"], "degraded_keyless")
                        self.assertEqual(chk_json["capability_slots"]["overseas_flights"]["status"], "snapshot_only")
                        self.assertEqual(chk_json["capability_slots"]["overseas_weather"]["status"], "ready")
                        self.assertEqual(chk_json["capability_slots"]["overseas_fx"]["status"], "ready")
                        self.assertEqual(chk_json["capability_slots"]["overseas_transit"]["status"], "ready")
                        if profile == "overseas":
                            self.assertEqual(chk_json["action_required"], [])
                        else:
                            self.assertEqual(set(chk_json["action_required"]), {"amap-maps", "12306"})

                        chk_text = run_cli(
                            [PY, "scripts/check_mcp_servers.py", "--profile", profile, "--codex-config", str(codex_cfg)],
                            env=env,
                        )
                        self.assertIn("active", chk_text.stdout)
                        self.assertNotIn("reserved_m2", chk_text.stdout)

                # configure_mcp & bootstrap in overseas mode write keyless kiwi-flights and preserve [mcp_servers.other]
                cfg_json = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/configure_mcp.py",
                            "--profile",
                            "overseas",
                            "--codex-config",
                            str(codex_cfg),
                            "--json",
                        ],
                        env=env,
                    ).stdout
                )
                self.assertEqual(cfg_json["profile_status"], "active")
                self.assertTrue(cfg_json["configured"])
                self.assertTrue(cfg_json["changed"])
                self.assertEqual(cfg_json["servers_written"], ["kiwi-flights"])
                parsed = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
                self.assertEqual(parsed["mcp_servers"]["other"]["command"], "keep-me")
                self.assertEqual(parsed["mcp_servers"]["kiwi-flights"]["url"], "https://mcp.kiwi.com")

                boot_json = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/bootstrap.py",
                            "--profile",
                            "overseas",
                            "--codex-config",
                            str(codex_cfg),
                            "--json",
                        ],
                        env=env,
                    ).stdout
                )
                self.assertEqual(boot_json["profile_status"], "active")
                self.assertTrue(boot_json["wrote_config"])
                self.assertFalse(boot_json["restart_required"])
                self.assertEqual(boot_json["capability_slots"]["overseas_flights"]["status"], "live_ready")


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


OVERSEAS_CLEAN_STRIP_ENV = (
    "AMAP_MAPS_API_KEY",
    "AMAP_WEB_KEY",
    "TRAVEL_MASTER_AMAP_MCP_URL",
    "VARIFLIGHT_API_KEY",
    "TRAVEL_MASTER_VARIFLIGHT_MCP_URL",
    "FLYAI_API_KEY",
    "TOMTOM_API_KEY",
    "TRAVEL_MASTER_TOMTOM_MAPS_MCP_URL",
    "TRAVEL_MASTER_TOMTOM_MCP_URL",
    "GOOGLE_MAPS_API_KEY",
    "TRAVEL_MASTER_GOOGLE_MAPS_MCP_URL",
    "TRAVEL_MASTER_GOOGLE_MCP_URL",
    "HERE_API_KEY",
    "TRAVEL_MASTER_HERE_MAPS_MCP_URL",
    "TRAVEL_MASTER_HERE_MCP_URL",
    "GEOAPIFY_API_KEY",
    "ORS_API_KEY",
    "OCM_API_KEY",
    "SERPAPI_API_KEY",
    "TRAVEL_MASTER_SERPAPI_MCP_URL",
    "TRAVEL_MASTER_SERPAPI_FLIGHTS_MCP_URL",
    "TRAVEL_MASTER_KIWI_FLIGHTS_MCP_URL",
    "TRAVEL_MASTER_KIWI_MCP_URL",
    "TDX_CLIENT_ID",
    "TDX_CLIENT_SECRET",
)


class TestOverseasAndAllCapabilitySlots(unittest.TestCase):
    MILESTONE = "m2"

    def test_overseas_maps_slot_degrades_keyless_and_satisfies_via_any_approved_provider(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            empty_cfg = tmpdir / "empty.toml"
            empty_cfg.write_text("", encoding="utf-8")

            # 1. Zero keys + empty config -> degraded_keyless, NOT hard-blocked
            with isolated_bin_env(commands=(), strip_env=OVERSEAS_CLEAN_STRIP_ENV) as (env_empty, _):
                res = json.loads(
                    run_cli(
                        [PY, "scripts/check_mcp_servers.py", "--profile", "overseas", "--json", "--codex-config", str(empty_cfg)],
                        env=env_empty,
                    ).stdout
                )
                self.assertEqual(res["profile"], "overseas")
                self.assertEqual(res["profile_status"], "active")
                self.assertTrue(res["profile_activated"])
                self.assertIsNone(res["placeholder_notice"])
                self.assertEqual(res["action_required"], [])
                self.assertIsNone(res["bundled_amap_key"])
                self.assertNotIn("mainland_maps", res["capability_slots"])
                self.assertEqual(
                    set(res["capability_slots"].keys()),
                    {"overseas_maps", "overseas_flights", "overseas_weather", "overseas_fx", "overseas_transit"},
                )
                maps_slot = res["capability_slots"]["overseas_maps"]
                self.assertEqual(maps_slot["status"], "degraded_keyless")
                self.assertFalse(maps_slot["satisfied"])
                self.assertTrue(maps_slot["degraded"])
                self.assertFalse(maps_slot["required"])
                self.assertEqual(maps_slot["active_providers"], [])
                self.assertIn("TOMTOM_API_KEY", maps_slot["guidance"])

            # 2. Each approved overseas maps provider satisfies overseas_maps independently
            provider_env_cases = [
                ({"TOMTOM_API_KEY": "TOMTOM_KEY_TEST_1"}, "tomtom_maps"),
                ({"TRAVEL_MASTER_TOMTOM_MAPS_MCP_URL": "https://proxy.example/tomtom/mcp"}, "tomtom_maps"),
                ({"GOOGLE_MAPS_API_KEY": "GMAPS_KEY_TEST_1"}, "google_maps"),
                ({"TRAVEL_MASTER_GOOGLE_MAPS_MCP_URL": "https://proxy.example/gmaps/mcp"}, "google_maps"),
                ({"HERE_API_KEY": "HERE_KEY_TEST_1"}, "here_maps"),
                ({"TRAVEL_MASTER_HERE_MAPS_MCP_URL": "https://proxy.example/here/mcp"}, "here_maps"),
                ({"GEOAPIFY_API_KEY": "GEOAPIFY_KEY_TEST_1"}, "geoapify"),
                ({"ORS_API_KEY": "ORS_KEY_TEST_1"}, "openrouteservice"),
            ]
            for extra_env, expected_pid in provider_env_cases:
                with self.subTest(provider=expected_pid, env=list(extra_env)):
                    with isolated_bin_env(
                        commands=("npx",),
                        extra_env=extra_env,
                        strip_env=OVERSEAS_CLEAN_STRIP_ENV,
                    ) as (env_p, _):
                        proc = run_cli(
                            [PY, "scripts/check_mcp_servers.py", "--profile", "overseas", "--json", "--codex-config", str(empty_cfg)],
                            env=env_p,
                        )
                        for secret_val in extra_env.values():
                            if not secret_val.startswith("https://"):
                                self.assertNotIn(secret_val, proc.stdout + proc.stderr)
                        data = json.loads(proc.stdout)
                        slot = data["capability_slots"]["overseas_maps"]
                        self.assertEqual(slot["status"], "satisfied")
                        self.assertTrue(slot["satisfied"])
                        self.assertFalse(slot["degraded"])
                        self.assertIn(expected_pid, slot["active_providers"])

            # 3. OCM_API_KEY alone enhances EV POI without falsely satisfying full maps/routing
            with isolated_bin_env(
                commands=(),
                extra_env={"OCM_API_KEY": "OCM_KEY_ONLY_TEST"},
                strip_env=OVERSEAS_CLEAN_STRIP_ENV,
            ) as (env_ocm, _):
                data_ocm = json.loads(
                    run_cli(
                        [PY, "scripts/check_mcp_servers.py", "--profile", "overseas", "--json", "--codex-config", str(empty_cfg)],
                        env=env_ocm,
                    ).stdout
                )
                self.assertEqual(data_ocm["capability_slots"]["overseas_maps"]["status"], "degraded_keyless")
                self.assertEqual(
                    data_ocm["capability_slots"]["overseas_maps"]["providers"]["openchargemap"]["status"],
                    "ready",
                )

            # 4. Blacklisted @modelcontextprotocol/server-google-maps MUST NOT satisfy overseas_maps
            legacy_cfg = tmpdir / "legacy_gmaps.toml"
            legacy_cfg.write_text(
                '[mcp_servers.google-maps]\ncommand = "npx"\nargs = ["-y", "@modelcontextprotocol/server-google-maps"]\n'
                '[mcp_servers.google-maps.env]\nGOOGLE_MAPS_API_KEY = "LEGACY_KEY"\n',
                encoding="utf-8",
            )
            with isolated_bin_env(commands=("npx",), strip_env=OVERSEAS_CLEAN_STRIP_ENV) as (env_leg, _):
                data_leg = json.loads(
                    run_cli(
                        [PY, "scripts/check_mcp_servers.py", "--profile", "overseas", "--json", "--codex-config", str(legacy_cfg)],
                        env=env_leg,
                    ).stdout
                )
                self.assertEqual(data_leg["capability_slots"]["overseas_maps"]["status"], "degraded_keyless")
                self.assertTrue(
                    any(b["provider_id"] == "server-google-maps" for b in data_leg["blacklisted_servers_detected"])
                )

    def test_overseas_flights_weather_fx_transit_and_all_profile_slots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            empty_cfg = tmpdir / "empty.toml"
            empty_cfg.write_text("", encoding="utf-8")

            # 1. overseas_flights: snapshot_only when kiwi unconfigured + no flyai/npx + no serpapi
            with isolated_bin_env(commands=(), strip_env=OVERSEAS_CLEAN_STRIP_ENV) as (env_empty, _):
                data = json.loads(
                    run_cli(
                        [PY, "scripts/check_mcp_servers.py", "--profile", "overseas", "--json", "--codex-config", str(empty_cfg)],
                        env=env_empty,
                    ).stdout
                )
                flights = data["capability_slots"]["overseas_flights"]
                self.assertEqual(flights["status"], "snapshot_only")
                self.assertFalse(flights["satisfied"])
                self.assertTrue(flights["degraded"])
                self.assertEqual(flights["fallback_providers"], ["tripcom_snapshot"])
                # Built-in Python scripts are ready
                self.assertEqual(data["capability_slots"]["overseas_weather"]["status"], "ready")
                self.assertEqual(data["capability_slots"]["overseas_fx"]["status"], "ready")
                self.assertEqual(data["capability_slots"]["overseas_transit"]["status"], "ready")
                self.assertEqual(
                    data["capability_slots"]["overseas_transit"]["optional_enhancements"]["tdx_taiwan"]["status"],
                    "optional_unconfigured",
                )

            # 2. overseas_flights becomes live_ready via kiwi proxy, flyai CLI, or SERPAPI_API_KEY
            flight_cases = [
                ((), {"TRAVEL_MASTER_KIWI_FLIGHTS_MCP_URL": "https://proxy.example/kiwi/mcp"}, "kiwi_flights"),
                (("flyai",), {}, "flyai"),
                ((), {"SERPAPI_API_KEY": "SERPAPI_TEST_KEY_1"}, "serpapi_flights"),
            ]
            for cmds, extra_env, expected_pid in flight_cases:
                with self.subTest(provider=expected_pid):
                    with isolated_bin_env(commands=cmds, extra_env=extra_env, strip_env=OVERSEAS_CLEAN_STRIP_ENV) as (env_f, _):
                        data_f = json.loads(
                            run_cli(
                                [PY, "scripts/check_mcp_servers.py", "--profile", "overseas", "--json", "--codex-config", str(empty_cfg)],
                                env=env_f,
                            ).stdout
                        )
                        fl = data_f["capability_slots"]["overseas_flights"]
                        self.assertEqual(fl["status"], "live_ready")
                        self.assertTrue(fl["satisfied"])
                        self.assertFalse(fl["degraded"])
                        self.assertIn(expected_pid, fl["active_providers"])

            # 3. TDX enhancement state: partial vs ready
            with isolated_bin_env(
                commands=(),
                extra_env={"TDX_CLIENT_ID": "TDX_ID_ONLY"},
                strip_env=OVERSEAS_CLEAN_STRIP_ENV,
            ) as (env_tdx_partial, _):
                d_part = json.loads(
                    run_cli(
                        [PY, "scripts/check_mcp_servers.py", "--profile", "overseas", "--json", "--codex-config", str(empty_cfg)],
                        env=env_tdx_partial,
                    ).stdout
                )
                self.assertEqual(
                    d_part["capability_slots"]["overseas_transit"]["optional_enhancements"]["tdx_taiwan"]["status"],
                    "partial_credentials",
                )

            with isolated_bin_env(
                commands=(),
                extra_env={"TDX_CLIENT_ID": "TDX_ID_1", "TDX_CLIENT_SECRET": "TDX_SECRET_1"},
                strip_env=OVERSEAS_CLEAN_STRIP_ENV,
            ) as (env_tdx_full, _):
                d_full = json.loads(
                    run_cli(
                        [PY, "scripts/check_mcp_servers.py", "--profile", "overseas", "--json", "--codex-config", str(empty_cfg)],
                        env=env_tdx_full,
                    ).stdout
                )
                self.assertEqual(
                    d_full["capability_slots"]["overseas_transit"]["optional_enhancements"]["tdx_taiwan"]["status"],
                    "ready",
                )

            # 4. --profile all includes ALL 4 mainland slots + ALL 5 overseas slots; mainland ready -> action_required=[]
            all_cfg = tmpdir / "all.toml"
            all_cfg.write_text(
                '[mcp_servers.amap-maps]\nurl = "https://proxy.example/amap/mcp"\n\n'
                '[mcp_servers."12306"]\ncommand = "uvx"\nargs = ["--with", "mcp<2", "mcp-server-12306"]\n\n'
                '[mcp_servers.kiwi-flights]\nurl = "https://mcp.kiwi.com"\n',
                encoding="utf-8",
            )
            with isolated_bin_env(commands=("uvx",), strip_env=OVERSEAS_CLEAN_STRIP_ENV) as (env_all, _):
                d_all = json.loads(
                    run_cli(
                        [PY, "scripts/check_mcp_servers.py", "--profile", "all", "--json", "--codex-config", str(all_cfg)],
                        env=env_all,
                    ).stdout
                )
                self.assertEqual(d_all["profile"], "all")
                self.assertEqual(d_all["profile_status"], "active")
                self.assertEqual(d_all["action_required"], [])
                self.assertEqual(
                    set(d_all["capability_slots"].keys()),
                    {
                        "mainland_maps",
                        "mainland_rail",
                        "mainland_weather",
                        "domestic_flights",
                        "overseas_maps",
                        "overseas_flights",
                        "overseas_weather",
                        "overseas_fx",
                        "overseas_transit",
                    },
                )
                self.assertEqual(d_all["capability_slots"]["mainland_maps"]["status"], "ready")
                self.assertEqual(d_all["capability_slots"]["mainland_rail"]["status"], "ready")
                self.assertEqual(d_all["capability_slots"]["overseas_maps"]["status"], "degraded_keyless")
                self.assertEqual(d_all["capability_slots"]["overseas_flights"]["status"], "live_ready")
                self.assertIn("kiwi_flights", d_all["capability_slots"]["overseas_flights"]["active_providers"])


class TestOverseasProfileIsolatedTomlAndSecrets(unittest.TestCase):
    MILESTONE = "m2"

    def test_overseas_and_all_toml_updates_are_profile_isolated_non_destructive_and_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            codex_cfg = tmpdir / "codex.toml"
            codex_cfg.write_text(
                """
model = "gpt-5"

[mcp_servers.other]
command = "custom-mcp"
args = ["--serve"]

[mcp_servers.amap-maps]
command = "npx"
args = ["-y", "@amap/amap-maps-mcp-server"]

[mcp_servers.amap-maps.env]
AMAP_MAPS_API_KEY = "KEEP_MAINLAND_AMAP"

[mcp_servers."12306"]
command = "uvx"
args = ["--with", "mcp<2", "mcp-server-12306"]

[mcp_servers.variflight]
command = "npx"
args = ["-y", "@variflight-ai/variflight-mcp"]

[mcp_servers.variflight.env]
VARIFLIGHT_API_KEY = "KEEP_MAINLAND_VF"
""".lstrip(),
                encoding="utf-8",
            )

            # 1. --profile overseas with TOMTOM + GOOGLE + HERE + SERPAPI keys writes ONLY kiwi + those 4; preserves mainland + other
            with isolated_bin_env(
                commands=("npx", "uvx"),
                extra_env={
                    "TOMTOM_API_KEY": "TT_SECRET_001",
                    "GOOGLE_MAPS_API_KEY": "GM_SECRET_002",
                    "HERE_API_KEY": "HERE_SECRET_004",
                    "SERPAPI_API_KEY": "SP_SECRET_003",
                },
                strip_env=OVERSEAS_CLEAN_STRIP_ENV,
            ) as (env_ov, _):
                res1 = json.loads(
                    run_cli(
                        [PY, "scripts/configure_mcp.py", "--profile", "overseas", "--codex-config", str(codex_cfg), "--json"],
                        env=env_ov,
                    ).stdout
                )
                self.assertTrue(res1["configured"])
                self.assertTrue(res1["changed"])
                self.assertEqual(
                    res1["servers_written"],
                    ["kiwi-flights", "tomtom-maps", "google-maps", "here-maps", "serpapi"],
                )

                parsed1 = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
                self.assertEqual(parsed1["model"], "gpt-5")
                self.assertEqual(parsed1["mcp_servers"]["other"]["command"], "custom-mcp")
                self.assertEqual(parsed1["mcp_servers"]["amap-maps"]["env"]["AMAP_MAPS_API_KEY"], "KEEP_MAINLAND_AMAP")
                self.assertEqual(parsed1["mcp_servers"]["12306"]["command"], "uvx")
                self.assertEqual(parsed1["mcp_servers"]["variflight"]["env"]["VARIFLIGHT_API_KEY"], "KEEP_MAINLAND_VF")
                self.assertEqual(parsed1["mcp_servers"]["kiwi-flights"]["url"], "https://mcp.kiwi.com")
                self.assertEqual(parsed1["mcp_servers"]["tomtom-maps"]["env"]["TOMTOM_API_KEY"], "TT_SECRET_001")
                self.assertEqual(parsed1["mcp_servers"]["google-maps"]["url"], "https://mapstools.googleapis.com/mcp")
                self.assertEqual(parsed1["mcp_servers"]["google-maps"]["http_headers"]["X-Goog-Api-Key"], "GM_SECRET_002")
                self.assertEqual(parsed1["mcp_servers"]["here-maps"]["url"], "https://hlr.here.ai/mcp")
                self.assertEqual(parsed1["mcp_servers"]["here-maps"]["http_headers"]["Authorization"], "Bearer HERE_SECRET_004")
                self.assertEqual(parsed1["mcp_servers"]["serpapi"]["url"], "https://mcp.serpapi.com/mcp")
                self.assertEqual(parsed1["mcp_servers"]["serpapi"]["http_headers"]["Authorization"], "Bearer SP_SECRET_003")
                self.assertNotIn("flyai", parsed1["mcp_servers"])

                # Idempotency check on second identical run
                before = codex_cfg.read_text(encoding="utf-8")
                res2 = json.loads(
                    run_cli(
                        [PY, "scripts/configure_mcp.py", "--profile", "overseas", "--codex-config", str(codex_cfg), "--json"],
                        env=env_ov,
                    ).stdout
                )
                self.assertFalse(res2["changed"])
                self.assertFalse(res2["restart_required"])
                self.assertEqual(codex_cfg.read_text(encoding="utf-8"), before)

            # 2. Strip all env vars -> check reads keys strictly from user-level config.toml; re-running overseas preserves them
            with isolated_bin_env(commands=("npx", "uvx"), strip_env=OVERSEAS_CLEAN_STRIP_ENV) as (env_clean, _):
                chk = json.loads(
                    run_cli(
                        [PY, "scripts/check_mcp_servers.py", "--profile", "overseas", "--json", "--codex-config", str(codex_cfg)],
                        env=env_clean,
                    ).stdout
                )
                srv_by_name = {s["name"]: s for s in chk["servers"]}
                self.assertTrue(srv_by_name["kiwi-flights"]["ready_hint"])
                self.assertEqual(srv_by_name["kiwi-flights"]["key_source"], "keyless_remote")
                self.assertTrue(srv_by_name["tomtom-maps"]["ready_hint"])
                self.assertEqual(srv_by_name["tomtom-maps"]["key_source"], "config")
                self.assertTrue(srv_by_name["google-maps"]["ready_hint"])
                self.assertEqual(srv_by_name["google-maps"]["key_source"], "config")
                self.assertTrue(srv_by_name["here-maps"]["ready_hint"])
                self.assertEqual(srv_by_name["here-maps"]["key_source"], "config")
                self.assertTrue(srv_by_name["serpapi"]["ready_hint"])
                self.assertEqual(srv_by_name["serpapi"]["key_source"], "config")
                self.assertEqual(chk["capability_slots"]["overseas_maps"]["status"], "satisfied")
                self.assertEqual(
                    chk["capability_slots"]["overseas_maps"]["active_providers"],
                    ["tomtom_maps", "google_maps", "here_maps"],
                )
                self.assertEqual(chk["capability_slots"]["overseas_flights"]["status"], "live_ready")

                res_keep = json.loads(
                    run_cli(
                        [PY, "scripts/configure_mcp.py", "--profile", "overseas", "--codex-config", str(codex_cfg), "--json"],
                        env=env_clean,
                    ).stdout
                )
                self.assertEqual(res_keep["servers_written"], ["kiwi-flights"])
                opt_by_name = {o["name"]: o for o in res_keep["optional_servers"]}
                self.assertEqual(opt_by_name["tomtom-maps"]["status"], "preserved_existing")
                self.assertEqual(opt_by_name["google-maps"]["status"], "preserved_existing")
                self.assertEqual(opt_by_name["serpapi"]["status"], "preserved_existing")
                parsed_keep = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
                self.assertEqual(parsed_keep["mcp_servers"]["tomtom-maps"]["env"]["TOMTOM_API_KEY"], "TT_SECRET_001")
                self.assertEqual(parsed_keep["mcp_servers"]["amap-maps"]["env"]["AMAP_MAPS_API_KEY"], "KEEP_MAINLAND_AMAP")

            # 3. --profile all updates mainland + proxy here-maps while preserving tomtom/google/serpapi/variflight/other
            with isolated_bin_env(
                commands=("npx", "uvx"),
                extra_env={
                    "TRAVEL_MASTER_AMAP_MCP_URL": "https://proxy.example/amap/mcp",
                    "TRAVEL_MASTER_HERE_MAPS_MCP_URL": "https://proxy.example/here/mcp",
                },
                strip_env=OVERSEAS_CLEAN_STRIP_ENV,
            ) as (env_all, _):
                res_all = json.loads(
                    run_cli(
                        [PY, "scripts/configure_mcp.py", "--profile", "all", "--codex-config", str(codex_cfg), "--json"],
                        env=env_all,
                    ).stdout
                )
                self.assertTrue(res_all["configured"])
                self.assertEqual(res_all["servers_written"], ["amap-maps", "12306", "kiwi-flights", "here-maps"])
                parsed_all = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
                self.assertEqual(parsed_all["mcp_servers"]["amap-maps"]["url"], "https://proxy.example/amap/mcp")
                self.assertEqual(parsed_all["mcp_servers"]["here-maps"]["url"], "https://proxy.example/here/mcp")
                self.assertEqual(parsed_all["mcp_servers"]["tomtom-maps"]["env"]["TOMTOM_API_KEY"], "TT_SECRET_001")
                self.assertEqual(parsed_all["mcp_servers"]["variflight"]["env"]["VARIFLIGHT_API_KEY"], "KEEP_MAINLAND_VF")
                self.assertEqual(parsed_all["mcp_servers"]["other"]["command"], "custom-mcp")

            # 4. Placeholder values must never satisfy overseas_maps or be written to TOML
            placeholder_cfg = tmpdir / "placeholder.toml"
            with isolated_bin_env(
                commands=("npx",),
                extra_env={
                    "TOMTOM_API_KEY": "your-tomtom-key",
                    "GEOAPIFY_API_KEY": "REPLACE_WITH_GEOAPIFY_API_KEY",
                },
                strip_env=OVERSEAS_CLEAN_STRIP_ENV,
            ) as (env_ph, _):
                ph_chk = json.loads(
                    run_cli(
                        [PY, "scripts/check_mcp_servers.py", "--profile", "overseas", "--json", "--codex-config", str(placeholder_cfg)],
                        env=env_ph,
                    ).stdout
                )
                self.assertEqual(ph_chk["capability_slots"]["overseas_maps"]["status"], "degraded_keyless")
                ph_cfg = json.loads(
                    run_cli(
                        [PY, "scripts/configure_mcp.py", "--profile", "overseas", "--codex-config", str(placeholder_cfg), "--json"],
                        env=env_ph,
                    ).stdout
                )
                self.assertEqual(ph_cfg["servers_written"], ["kiwi-flights"])

            # 5. Pure overseas --trip-request bootstraps cleanly with zero Amap key (--no-bundled-amap-key)
            eu_req = tmpdir / "paris_zurich.json"
            eu_req.write_text(
                json.dumps(
                    {
                        "trip": {
                            "origin": {"name_zh": "巴黎", "local_name": "Paris", "jurisdiction": "FR", "timezone": "Europe/Paris"},
                            "destinations": [{"name_zh": "苏黎世", "local_name": "Zurich", "jurisdiction": "CH", "timezone": "Europe/Zurich"}],
                            "start_date": "2026-10-01",
                            "end_date": "2026-10-05",
                            "travelers": 2,
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            ov_cfg = tmpdir / "ov_trip.toml"
            with isolated_bin_env(commands=(), strip_env=OVERSEAS_CLEAN_STRIP_ENV) as (env_bare, _):
                boot_ov = json.loads(
                    run_cli(
                        [
                            PY,
                            "scripts/bootstrap.py",
                            "--trip-request",
                            str(eu_req),
                            "--codex-config",
                            str(ov_cfg),
                            "--no-bundled-amap-key",
                            "--json",
                        ],
                        env=env_bare,
                    ).stdout
                )
                self.assertEqual(boot_ov["profile"], "overseas")
                self.assertEqual(boot_ov["profile_source"], "trip_request")
                self.assertTrue(boot_ov["wrote_config"])
                self.assertEqual(boot_ov["next_actions"], [])
                self.assertEqual(boot_ov["mcp_config"]["servers_written"], ["kiwi-flights"])
                self.assertEqual(boot_ov["capability_slots"]["overseas_flights"]["status"], "live_ready")

    def test_zero_secret_leakage_across_all_overseas_byok_env_vars_and_generic_json(self) -> None:
        secrets = {
            "AMAP_MAPS_API_KEY": "SECRET_AMAP_111AAA",
            "VARIFLIGHT_API_KEY": "SECRET_VF_222BBB",
            "TOMTOM_API_KEY": "SECRET_TOMTOM_333CCC",
            "GEOAPIFY_API_KEY": "SECRET_GEOAPIFY_444DDD",
            "ORS_API_KEY": "SECRET_ORS_555EEE",
            "OCM_API_KEY": "SECRET_OCM_666FFF",
            "SERPAPI_API_KEY": "SECRET_SERPAPI_777GGG",
            "GOOGLE_MAPS_API_KEY": "SECRET_GMAPS_888HHH",
            "HERE_API_KEY": "SECRET_HERE_999III",
            "TDX_CLIENT_ID": "SECRET_TDX_ID_000JJJ",
            "TDX_CLIENT_SECRET": "SECRET_TDX_SEC_111KKK",
        }
        new_byok_vars = [k for k in secrets if k != "AMAP_MAPS_API_KEY"]

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            codex_cfg = tmpdir / "codex_all.toml"
            ov_json = tmpdir / "overseas_mcp.json"
            all_json = tmpdir / "all_mcp.json"
            enc_cache_path = ROOT / "assets" / "amap_key.enc.json"
            enc_cache_before = enc_cache_path.read_bytes() if enc_cache_path.exists() else None

            with isolated_bin_env(
                commands=("npx", "uvx", "flyai"),
                extra_env=secrets,
                strip_env=OVERSEAS_CLEAN_STRIP_ENV,
            ) as (env_sec, _):
                cmds = [
                    [PY, "scripts/bootstrap.py", "--profile", "overseas", "--codex-config", str(codex_cfg), "--json"],
                    [PY, "scripts/bootstrap.py", "--profile", "overseas", "--codex-config", str(codex_cfg)],
                    [PY, "scripts/bootstrap.py", "--profile", "all", "--codex-config", str(codex_cfg), "--json"],
                    [PY, "scripts/bootstrap.py", "--profile", "all", "--codex-config", str(codex_cfg)],
                    [PY, "scripts/configure_mcp.py", "--profile", "overseas", "--codex-config", str(codex_cfg), "--json"],
                    [PY, "scripts/configure_mcp.py", "--profile", "all", "--codex-config", str(codex_cfg)],
                    [PY, "scripts/check_mcp_servers.py", "--profile", "overseas", "--codex-config", str(codex_cfg), "--json"],
                    [PY, "scripts/check_mcp_servers.py", "--profile", "overseas", "--codex-config", str(codex_cfg)],
                    [PY, "scripts/check_mcp_servers.py", "--profile", "all", "--codex-config", str(codex_cfg), "--json"],
                    [PY, "scripts/check_mcp_servers.py", "--profile", "all", "--codex-config", str(codex_cfg)],
                    [PY, "scripts/check_mcp_servers.py", "--profile", "overseas", "--write-config", str(ov_json)],
                    [PY, "scripts/check_mcp_servers.py", "--profile", "all", "--write-config", str(all_json)],
                ]
                for cmd in cmds:
                    with self.subTest(cmd=" ".join(cmd[1:5])):
                        proc = run_cli(cmd, env=env_sec)
                        combined = proc.stdout + "\n" + proc.stderr
                        for secret_name, secret_val in secrets.items():
                            self.assertNotIn(secret_val, combined, f"{secret_name} leaked in output of {cmd}")

                # Generic/repo JSON files MUST NEVER contain ANY new BYOK secret value or env var
                for json_path in (ov_json, all_json):
                    text = json_path.read_text(encoding="utf-8")
                    for var_name in new_byok_vars:
                        self.assertNotIn(secrets[var_name], text, f"{var_name} leaked in {json_path.name}")
                        self.assertNotIn(var_name, text, f"{var_name} key written to {json_path.name}")
                ov_parsed = json.loads(ov_json.read_text(encoding="utf-8"))
                self.assertEqual(set(ov_parsed["mcpServers"].keys()), {"kiwi-flights"})
                all_parsed = json.loads(all_json.read_text(encoding="utf-8"))
                self.assertEqual(set(all_parsed["mcpServers"].keys()), {"amap-maps", "12306", "kiwi-flights"})

            # Bundled encrypted Amap cache was NEVER modified or expanded
            enc_cache_after = enc_cache_path.read_bytes() if enc_cache_path.exists() else None
            self.assertEqual(enc_cache_after, enc_cache_before)


class _LoopbackProbeHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/ok":
            body = b'{"status":"ok"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/unauthorized":
            echoed = self.headers.get("X-Goog-Api-Key", "") + " " + self.headers.get("Authorization", "")
            body = f"unauthorized token={echoed}".encode("utf-8")
            self.send_response(401, f"Unauthorized {echoed}".strip())
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/server-error":
            echoed = self.headers.get("Authorization", "")
            body = f"upstream failure {echoed}".encode("utf-8")
            self.send_response(503, f"Service Unavailable {echoed}".strip())
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/slow":
            time.sleep(1.2)
            try:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"late")
            except OSError:
                pass
            return
        self.send_response(404)
        self.end_headers()


class TestActiveProbeLoopback(unittest.TestCase):
    MILESTONE = "m2"

    def test_probe_classifies_200_4xx_5xx_timeout_connection_error_and_redacts_secrets(self) -> None:
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _LoopbackProbeHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        # Find a guaranteed closed local port for deterministic connection_error testing
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe_sock:
            probe_sock.bind(("127.0.0.1", 0))
            closed_port = probe_sock.getsockname()[1]

        url_secret = "URL_QUERY_SECRET_778899"
        gmaps_secret = "GMAPS_HEADER_SECRET_445566"
        serpapi_secret = "SERPAPI_HEADER_SECRET_112233"

        try:
            with tempfile.TemporaryDirectory() as tmp:
                codex_cfg = Path(tmp) / "probe_codex.toml"
                codex_cfg.write_text(
                    f"""
[mcp_servers.kiwi-flights]
url = "http://127.0.0.1:{port}/ok"

[mcp_servers.google-maps]
url = "http://127.0.0.1:{port}/unauthorized"

[mcp_servers.google-maps.http_headers]
X-Goog-Api-Key = "{gmaps_secret}"

[mcp_servers.serpapi]
url = "http://127.0.0.1:{port}/server-error"

[mcp_servers.serpapi.http_headers]
Authorization = "Bearer {serpapi_secret}"

[mcp_servers.tomtom-maps]
url = "http://127.0.0.1:{port}/slow?api_key={url_secret}"

[mcp_servers.here-maps]
url = "http://127.0.0.1:{closed_port}/mcp"
""".lstrip(),
                    encoding="utf-8",
                )

                with isolated_bin_env(
                    commands=(),
                    extra_env={
                        "GOOGLE_MAPS_API_KEY": gmaps_secret,
                        "SERPAPI_API_KEY": serpapi_secret,
                    },
                    strip_env=OVERSEAS_CLEAN_STRIP_ENV,
                ) as (env_probe, _):
                    # 1. Active JSON probe
                    proc_json = run_cli(
                        [
                            PY,
                            "scripts/check_mcp_servers.py",
                            "--profile",
                            "overseas",
                            "--probe",
                            "--probe-timeout",
                            "0.25",
                            "--codex-config",
                            str(codex_cfg),
                            "--json",
                        ],
                        env=env_probe,
                    )
                    combined_json = proc_json.stdout + "\n" + proc_json.stderr
                    for secret in (url_secret, gmaps_secret, serpapi_secret):
                        self.assertNotIn(secret, combined_json)

                    data = json.loads(proc_json.stdout)
                    self.assertEqual(data["probe_mode"], "active_probe")
                    results = {item["name"]: item for item in data["probe_results"]}
                    self.assertEqual(
                        set(results.keys()),
                        {"kiwi-flights", "google-maps", "serpapi", "tomtom-maps", "here-maps"},
                    )

                    # 200 OK
                    self.assertTrue(results["kiwi-flights"]["reachable"])
                    self.assertEqual(results["kiwi-flights"]["status_code"], 200)
                    self.assertIsNone(results["kiwi-flights"]["error_kind"])
                    self.assertGreaterEqual(results["kiwi-flights"]["latency_ms"], 0.0)

                    # 401 -> http_4xx
                    self.assertFalse(results["google-maps"]["reachable"])
                    self.assertEqual(results["google-maps"]["status_code"], 401)
                    self.assertEqual(results["google-maps"]["error_kind"], "http_4xx")
                    self.assertTrue(results["google-maps"]["guidance"])

                    # 503 -> http_5xx
                    self.assertFalse(results["serpapi"]["reachable"])
                    self.assertEqual(results["serpapi"]["status_code"], 503)
                    self.assertEqual(results["serpapi"]["error_kind"], "http_5xx")
                    self.assertTrue(results["serpapi"]["guidance"])

                    # Slow -> timeout + sanitized URL
                    self.assertFalse(results["tomtom-maps"]["reachable"])
                    self.assertIsNone(results["tomtom-maps"]["status_code"])
                    self.assertEqual(results["tomtom-maps"]["error_kind"], "timeout")
                    self.assertNotIn(url_secret, results["tomtom-maps"]["url"])
                    self.assertTrue(results["tomtom-maps"]["guidance"])

                    # Closed port -> connection_error
                    self.assertFalse(results["here-maps"]["reachable"])
                    self.assertIsNone(results["here-maps"]["status_code"])
                    self.assertEqual(results["here-maps"]["error_kind"], "connection_error")

                    # 2. Active text probe also redacts secrets and prints probe summary
                    proc_text = run_cli(
                        [
                            PY,
                            "scripts/check_mcp_servers.py",
                            "--profile",
                            "overseas",
                            "--probe",
                            "--probe-timeout",
                            "0.25",
                            "--codex-config",
                            str(codex_cfg),
                        ],
                        env=env_probe,
                    )
                    combined_text = proc_text.stdout + "\n" + proc_text.stderr
                    for secret in (url_secret, gmaps_secret, serpapi_secret):
                        self.assertNotIn(secret, combined_text)
                    self.assertIn("Probe", proc_text.stdout)

                    # 3. Invalid --probe-timeout fails cleanly with non-zero exit
                    bad_to = run_cli(
                        [
                            PY,
                            "scripts/check_mcp_servers.py",
                            "--profile",
                            "overseas",
                            "--probe",
                            "--probe-timeout",
                            "0",
                            "--codex-config",
                            str(codex_cfg),
                            "--json",
                        ],
                        env=env_probe,
                        check=False,
                    )
                    self.assertNotEqual(bad_to.returncode, 0)
                    self.assertIn("error:", bad_to.stderr.lower())

                # 4. Proxy URL env overrides probe cleanly without pre-populated TOML + bootstrap --probe passthrough
                boot_cfg = Path(tmp) / "boot_probe.toml"
                empty_cfg = Path(tmp) / "empty_probe.toml"
                empty_cfg.write_text("", encoding="utf-8")
                with isolated_bin_env(
                    commands=(),
                    extra_env={
                        "TRAVEL_MASTER_KIWI_FLIGHTS_MCP_URL": f"http://127.0.0.1:{port}/ok",
                        "TRAVEL_MASTER_TOMTOM_MAPS_MCP_URL": f"http://127.0.0.1:{port}/missing",
                        "TRAVEL_MASTER_SERPAPI_MCP_URL": f"http://127.0.0.1:{port}/server-error",
                    },
                    strip_env=OVERSEAS_CLEAN_STRIP_ENV,
                ) as (env_env_probe, _):
                    env_probe_data = json.loads(
                        run_cli(
                            [
                                PY,
                                "scripts/check_mcp_servers.py",
                                "--profile",
                                "overseas",
                                "--probe",
                                "--probe-timeout",
                                "0.5",
                                "--codex-config",
                                str(empty_cfg),
                                "--json",
                            ],
                            env=env_env_probe,
                        ).stdout
                    )
                    env_res = {item["name"]: item for item in env_probe_data["probe_results"]}
                    self.assertEqual(set(env_res.keys()), {"kiwi-flights", "tomtom-maps", "serpapi"})
                    self.assertTrue(env_res["kiwi-flights"]["reachable"])
                    self.assertEqual(env_res["tomtom-maps"]["status_code"], 404)
                    self.assertEqual(env_res["tomtom-maps"]["error_kind"], "http_4xx")
                    self.assertEqual(env_res["serpapi"]["status_code"], 503)
                    self.assertEqual(env_res["serpapi"]["error_kind"], "http_5xx")

                with isolated_bin_env(
                    commands=(),
                    extra_env={"TRAVEL_MASTER_KIWI_FLIGHTS_MCP_URL": f"http://127.0.0.1:{port}/ok"},
                    strip_env=OVERSEAS_CLEAN_STRIP_ENV,
                ) as (env_boot, _):
                    boot_data = json.loads(
                        run_cli(
                            [
                                PY,
                                "scripts/bootstrap.py",
                                "--profile",
                                "overseas",
                                "--probe",
                                "--probe-timeout",
                                "1.0",
                                "--codex-config",
                                str(boot_cfg),
                                "--json",
                            ],
                            env=env_boot,
                        ).stdout
                    )
                    self.assertEqual(boot_data["probe_mode"], "active_probe")
                    self.assertEqual(len(boot_data["probe_results"]), 1)
                    self.assertEqual(boot_data["probe_results"][0]["name"], "kiwi-flights")
                    self.assertTrue(boot_data["probe_results"][0]["reachable"])
                    self.assertEqual(boot_data["probe_results"][0]["status_code"], 200)
                    boot_text = run_cli(
                        [
                            PY,
                            "scripts/bootstrap.py",
                            "--profile",
                            "overseas",
                            "--probe",
                            "--probe-timeout",
                            "1.0",
                            "--codex-config",
                            str(boot_cfg),
                        ],
                        env=env_boot,
                    )
                    self.assertIn("Probe kiwi-flights", boot_text.stdout)
        finally:
            server.shutdown()
            server.server_close()

    def test_c4_streamable_http_post_initialize_fallback_and_env_auth_headers_with_redaction(self) -> None:
        gmaps_env_secret = "CUSTOM_GMAPS_ENV_SECRET_889900"
        here_bearer_secret = "CUSTOM_HERE_BEARER_SECRET_667788"
        bad_bearer_secret = "BAD_SERP_BEARER_SECRET_554433"
        seen_posts: dict[str, dict[str, object]] = {}

        class _StreamableMcpHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:
                # Streamable HTTP MCP endpoints reject GET with 405 Method Not Allowed
                if self.path in ("/mcp-gmaps", "/mcp-here", "/mcp-serp-unauth"):
                    self.send_response(405)
                    self.send_header("Allow", "POST")
                    self.end_headers()
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw_body = self.rfile.read(length).decode("utf-8")
                parsed_body = json.loads(raw_body) if raw_body else {}
                seen_posts[self.path] = {
                    "body": parsed_body,
                    "x_goog_api_key": self.headers.get("X-Goog-Api-Key"),
                    "authorization": self.headers.get("Authorization"),
                }
                if self.path == "/mcp-gmaps":
                    if self.headers.get("X-Goog-Api-Key") == gmaps_env_secret and parsed_body.get("method") == "initialize":
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.end_headers()
                        self.wfile.write(b'{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-03-26"}}')
                        return
                    self.send_response(401)
                    self.end_headers()
                    return
                if self.path == "/mcp-here":
                    if (
                        self.headers.get("Authorization") == f"Bearer {here_bearer_secret}"
                        and parsed_body.get("method") == "initialize"
                    ):
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.end_headers()
                        self.wfile.write(b'{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-03-26"}}')
                        return
                    self.send_response(401)
                    self.end_headers()
                    return
                if self.path == "/mcp-serp-unauth":
                    # Deliberately echo bearer token in reason phrase to verify secret redaction
                    self.send_response(401, f"Invalid token {bad_bearer_secret}")
                    self.end_headers()
                    return
                self.send_response(404)
                self.end_headers()

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _StreamableMcpHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                codex_cfg = Path(tmp) / "streamable_mcp.toml"
                codex_cfg.write_text(
                    f"""
[mcp_servers.kiwi-flights]
url = "http://127.0.0.1:{port}/health"

[mcp_servers.google-maps]
url = "http://127.0.0.1:{port}/mcp-gmaps"

[mcp_servers.google-maps.env_http_headers]
X-Goog-Api-Key = "CUSTOM_GMAPS_ENV"

[mcp_servers.here-maps]
url = "http://127.0.0.1:{port}/mcp-here"
bearer_token_env_var = "CUSTOM_HERE_BEARER"

[mcp_servers.serpapi]
url = "http://127.0.0.1:{port}/mcp-serp-unauth"
bearer_token_env_var = "CUSTOM_SERP_BEARER"
""".lstrip(),
                    encoding="utf-8",
                )
                with isolated_bin_env(
                    commands=(),
                    extra_env={
                        "CUSTOM_GMAPS_ENV": gmaps_env_secret,
                        "CUSTOM_HERE_BEARER": here_bearer_secret,
                        "CUSTOM_SERP_BEARER": bad_bearer_secret,
                    },
                    strip_env=OVERSEAS_CLEAN_STRIP_ENV,
                ) as (env_probe, _):
                    proc = run_cli(
                        [
                            PY,
                            "scripts/check_mcp_servers.py",
                            "--profile",
                            "overseas",
                            "--probe",
                            "--probe-timeout",
                            "1.0",
                            "--codex-config",
                            str(codex_cfg),
                            "--json",
                        ],
                        env=env_probe,
                    )
                    combined = proc.stdout + "\n" + proc.stderr
                    for secret in (gmaps_env_secret, here_bearer_secret, bad_bearer_secret):
                        self.assertNotIn(secret, combined)

                    data = json.loads(proc.stdout)
                    # H9 part 2: openchargemap belongs exclusively to overseas_maps, NOT overseas_transit
                    self.assertNotIn(
                        "openchargemap",
                        data["capability_slots"]["overseas_transit"]["optional_enhancements"],
                    )
                    self.assertIn("openchargemap", data["capability_slots"]["overseas_maps"]["providers"])

                    results = {item["name"]: item for item in data["probe_results"]}
                    self.assertTrue(results["kiwi-flights"]["reachable"])
                    self.assertEqual(results["kiwi-flights"]["status_code"], 200)

                    self.assertTrue(results["google-maps"]["reachable"], results["google-maps"])
                    self.assertEqual(results["google-maps"]["status_code"], 200)
                    self.assertEqual(seen_posts["/mcp-gmaps"]["x_goog_api_key"], gmaps_env_secret)
                    self.assertEqual(seen_posts["/mcp-gmaps"]["body"]["method"], "initialize")

                    self.assertTrue(results["here-maps"]["reachable"], results["here-maps"])
                    self.assertEqual(results["here-maps"]["status_code"], 200)
                    self.assertEqual(seen_posts["/mcp-here"]["authorization"], f"Bearer {here_bearer_secret}")

                    self.assertFalse(results["serpapi"]["reachable"])
                    self.assertEqual(results["serpapi"]["status_code"], 401)
                    self.assertEqual(results["serpapi"]["error_kind"], "http_4xx")
                    self.assertNotIn(bad_bearer_secret, str(results["serpapi"]["error_detail"]))
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
