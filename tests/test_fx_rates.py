"""Offline CLI, cache, failover, and cost-integration contract tests for scripts/fx_rates.py."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

import cost_compare
import fx_rates
import provider_registry
import validate_trip_bundle
from tests.helpers import FIXTURES_DIR, PY, run_cli

MILESTONE = "m2"

FX_FIXTURES = FIXTURES_DIR / "v2" / "fx"
OPEN_ER_ATTRIBUTION = "Rates By Exchange Rate API (https://www.exchangerate-api.com)"
CORE_16 = {
    "CNY",
    "HKD",
    "MOP",
    "TWD",
    "VND",
    "JPY",
    "KRW",
    "THB",
    "SGD",
    "MYR",
    "USD",
    "EUR",
    "GBP",
    "AUD",
    "CAD",
    "CHF",
}


class TestFxRatesCLI(unittest.TestCase):
    MILESTONE = "m2"

    def test_offline_frankfurter_v2_covers_all_16_core_currencies(self) -> None:
        retrieved_at = "2026-12-15T10:00:00+08:00"
        res = run_cli(
            [
                PY,
                "scripts/fx_rates.py",
                "--base",
                "CNY",
                "--quotes",
                "core16",
                "--input",
                str(FX_FIXTURES / "frankfurter_v2_rates.json"),
                "--retrieved-at",
                retrieved_at,
                "--no-cache",
                "--pretty",
            ]
        )
        data = json.loads(res.stdout)

        self.assertEqual(data["provider_id"], "frankfurter")
        self.assertEqual(data["base"], "CNY")
        self.assertEqual(data["rate_date"], "2026-12-15")
        self.assertEqual(data["retrieved_at"], retrieved_at)
        self.assertFalse(data["cache_hit"])
        self.assertFalse(data["fallback_used"])
        self.assertEqual(set(data["covered_currencies"]), CORE_16)

        fx_rates = data["fx_rates"]
        self.assertEqual(len(fx_rates), 15)
        by_quote = {item["quote"]: item for item in fx_rates}
        self.assertEqual(set(by_quote.keys()) | {"CNY"}, CORE_16)

        # Verify TWD, VND, MOP (missing in v1, required in v2) are present as plain decimal strings
        self.assertEqual(by_quote["TWD"]["rate"], "4.9496")
        self.assertEqual(by_quote["VND"]["rate"], "3896.918")
        self.assertEqual(by_quote["MOP"]["rate"], "1.2079")
        self.assertEqual(by_quote["JPY"]["rate"], "22.9204")

        for item in fx_rates:
            self.assertEqual(item["base"], "CNY")
            self.assertIsInstance(item["rate"], str)
            self.assertNotIn("e", item["rate"].lower())
            self.assertEqual(item["rate_date"], "2026-12-15")
            self.assertEqual(item["rate_type"], "reference_mid")
            self.assertEqual(item["retrieved_at"], retrieved_at)
            self.assertIn("参考中间汇率", item["disclaimer"])
            self.assertIn("非银行", item["disclaimer"])
            self.assertEqual(item["source_id"], data["source"]["id"])

        source = data["source"]
        self.assertEqual(source["provider_id"], "frankfurter")
        self.assertEqual(source["provider"], "Frankfurter (ECB)")
        self.assertEqual(source["rate_date"], "2026-12-15")
        self.assertEqual(source["retrieved_at"], retrieved_at)
        self.assertIn("/v2/rates", source["url"])
        self.assertNotIn("/v1/", source["url"])
        self.assertIn("参考中间汇率", source["details"])
        self.assertEqual(data["sources"], [source])
        self.assertEqual(data["warnings"], [])

    def test_failover_to_open_er_api_when_primary_missing_target_currencies(self) -> None:
        retrieved_at = "2026-12-15T10:05:00+08:00"
        res = run_cli(
            [
                PY,
                "scripts/fx_rates.py",
                "--base",
                "CNY",
                "--quotes",
                "core16",
                "--input",
                str(FX_FIXTURES / "frankfurter_v2_missing_quotes.json"),
                "--fallback-input",
                str(FX_FIXTURES / "open_er_api_latest.json"),
                "--retrieved-at",
                retrieved_at,
                "--no-cache",
            ]
        )
        data = json.loads(res.stdout)

        self.assertEqual(data["provider_id"], "open_er_api")
        self.assertTrue(data["fallback_used"])
        self.assertEqual(data["rate_date"], "2026-12-15")
        self.assertEqual(set(data["covered_currencies"]), CORE_16)

        by_quote = {item["quote"]: item for item in data["fx_rates"]}
        self.assertEqual(by_quote["TWD"]["rate"], "4.949")
        self.assertEqual(by_quote["VND"]["rate"], "3896.9")
        self.assertEqual(by_quote["MOP"]["rate"], "1.207")

        source = data["source"]
        self.assertEqual(source["provider_id"], "open_er_api")
        self.assertEqual(source["provider"], "ExchangeRate-API")
        self.assertEqual(source["attribution"], OPEN_ER_ATTRIBUTION)
        self.assertTrue(provider_registry.provider_attribution_matches("open_er_api", source["attribution"]))
        self.assertTrue(provider_registry.provider_attribution_matches("open_er_api", source["details"]))
        self.assertIn("open.er-api.com/v6/latest/CNY", source["url"])
        self.assertEqual(data["sources"], [source])

        self.assertEqual(len(data["warnings"]), 1)
        self.assertEqual(data["warnings"][0]["code"], "fx_primary_fallback")
        self.assertIn("TWD", data["warnings"][0]["message"])

    def test_failover_to_open_er_api_when_primary_unavailable_or_corrupt(self) -> None:
        retrieved_at = "2026-12-15T10:10:00+08:00"
        with tempfile.TemporaryDirectory() as tmp:
            broken_primary = Path(tmp) / "broken.json"
            broken_primary.write_text("{not-json", encoding="utf-8")
            res = run_cli(
                [
                    PY,
                    "scripts/fx_rates.py",
                    "--base",
                    "CNY",
                    "--quotes",
                    "HKD,MOP,TWD,VND,JPY",
                    "--input",
                    str(broken_primary),
                    "--fallback-input",
                    str(FX_FIXTURES / "open_er_api_latest.json"),
                    "--retrieved-at",
                    retrieved_at,
                    "--no-cache",
                ]
            )
        data = json.loads(res.stdout)

        self.assertEqual(data["provider_id"], "open_er_api")
        self.assertTrue(data["fallback_used"])
        self.assertEqual(len(data["fx_rates"]), 5)
        self.assertEqual(data["source"]["attribution"], OPEN_ER_ATTRIBUTION)
        self.assertEqual(data["warnings"][0]["code"], "fx_primary_fallback")

    def test_offline_input_failure_without_fallback_input_fails_closed_no_network(self) -> None:
        res = run_cli(
            [
                PY,
                "scripts/fx_rates.py",
                "--base",
                "CNY",
                "--quotes",
                "TWD,VND",
                "--input",
                str(FX_FIXTURES / "frankfurter_v2_missing_quotes.json"),
                "--retrieved-at",
                "2026-12-15T10:10:00+08:00",
                "--no-cache",
            ],
            check=False,
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("error:", res.stderr)
        self.assertIn("TWD", res.stderr)

    def test_direct_open_er_api_provider_and_frankfurter_object_format(self) -> None:
        retrieved_at = "2026-12-15T10:15:00+08:00"
        res = run_cli(
            [
                PY,
                "scripts/fx_rates.py",
                "--provider",
                "open_er_api",
                "--base",
                "CNY",
                "--quotes",
                "JPY,EUR,HKD",
                "--input",
                str(FX_FIXTURES / "open_er_api_latest.json"),
                "--retrieved-at",
                retrieved_at,
                "--no-cache",
            ]
        )
        data = json.loads(res.stdout)
        self.assertEqual(data["provider_id"], "open_er_api")
        self.assertFalse(data["fallback_used"])
        self.assertEqual(data["source"]["attribution"], OPEN_ER_ATTRIBUTION)
        self.assertEqual(len(data["fx_rates"]), 3)

        # Defensive Frankfurter object-with-rates format also parses cleanly
        with tempfile.TemporaryDirectory() as tmp:
            obj_payload = Path(tmp) / "ff_obj.json"
            obj_payload.write_text(
                json.dumps({"date": "2026-12-15", "base": "CNY", "rates": {"JPY": 22.92, "TWD": 4.95}}),
                encoding="utf-8",
            )
            res_obj = run_cli(
                [
                    PY,
                    "scripts/fx_rates.py",
                    "--provider",
                    "frankfurter",
                    "--base",
                    "CNY",
                    "--quotes",
                    "JPY,TWD",
                    "--input",
                    str(obj_payload),
                    "--retrieved-at",
                    retrieved_at,
                    "--no-cache",
                ]
            )
        obj_data = json.loads(res_obj.stdout)
        self.assertEqual(obj_data["provider_id"], "frankfurter")
        self.assertEqual({x["quote"]: x["rate"] for x in obj_data["fx_rates"]}, {"JPY": "22.92", "TWD": "4.95"})

    def test_fetcher_seam_primary_network_error_falls_back_to_open_er_api(self) -> None:
        seen_urls: list[str] = []
        er_payload = json.loads((FX_FIXTURES / "open_er_api_latest.json").read_text(encoding="utf-8"))

        def fake_fetcher(url: str, timeout: float = 12.0) -> object:
            seen_urls.append(url)
            if "api.frankfurter.dev" in url:
                raise fx_rates.FxRatesError("simulated TLS timeout")
            if "open.er-api.com" in url:
                return er_payload
            raise AssertionError(f"unexpected URL requested: {url}")

        result = fx_rates.fetch_fx_snapshot(
            base="CNY",
            quotes="HKD,TWD,VND",
            retrieved_at="2026-12-15T10:20:00+08:00",
            no_cache=True,
            fetcher=fake_fetcher,
        )
        self.assertEqual(len(seen_urls), 2)
        self.assertIn("https://api.frankfurter.dev/v2/rates?", seen_urls[0])
        self.assertNotIn("/v1/", seen_urls[0])
        self.assertEqual(seen_urls[1], "https://open.er-api.com/v6/latest/CNY")
        self.assertEqual(result["provider_id"], "open_er_api")
        self.assertTrue(result["fallback_used"])
        self.assertEqual(result["source"]["attribution"], OPEN_ER_ATTRIBUTION)

    def test_fetch_json_read_timeout_triggers_auto_failover_to_open_er_api(self) -> None:
        from unittest import mock

        er_bytes = (FX_FIXTURES / "open_er_api_latest.json").read_bytes()
        seen_urls: list[str] = []

        class _TimeoutResponse:
            def __enter__(self) -> "_TimeoutResponse":
                return self

            def __exit__(self, *_args: object) -> None:
                return None

            def read(self) -> bytes:
                raise TimeoutError("timed out reading body")

        class _OkResponse:
            def __enter__(self) -> "_OkResponse":
                return self

            def __exit__(self, *_args: object) -> None:
                return None

            def read(self) -> bytes:
                return er_bytes

        def fake_urlopen(req: object, timeout: float = 12.0) -> object:
            url = req.full_url if hasattr(req, "full_url") else str(req)
            seen_urls.append(url)
            if "api.frankfurter.dev" in url:
                return _TimeoutResponse()
            if "open.er-api.com" in url:
                return _OkResponse()
            raise AssertionError(f"unexpected URL requested: {url}")

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            with self.assertRaises(fx_rates.FxRatesError):
                fx_rates.fetch_json("https://api.frankfurter.dev/v2/rates?base=CNY&quotes=JPY", timeout=1.0)
            seen_urls.clear()
            result = fx_rates.fetch_fx_snapshot(
                base="CNY",
                quotes="HKD,TWD,VND",
                retrieved_at="2026-12-15T10:25:00+08:00",
                no_cache=True,
                fetcher=fx_rates.fetch_json,
            )

        self.assertEqual(len(seen_urls), 2)
        self.assertIn("api.frankfurter.dev", seen_urls[0])
        self.assertEqual(seen_urls[1], "https://open.er-api.com/v6/latest/CNY")
        self.assertEqual(result["provider_id"], "open_er_api")
        self.assertTrue(result["fallback_used"])
        self.assertEqual(result["source"]["attribution"], OPEN_ER_ATTRIBUTION)

    def test_daily_cache_same_day_hit_zero_repeat_fetch_and_home_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cache_dir = tmp_path / "fx_cache"
            fake_home = tmp_path / "home"
            fake_xdg = tmp_path / "xdg"
            fake_home.mkdir()
            fake_xdg.mkdir()

            env = os.environ.copy()
            env["HOME"] = str(fake_home)
            env["XDG_CACHE_HOME"] = str(fake_xdg)
            env.pop("TRAVEL_MASTER_FX_CACHE_DIR", None)

            # 1. Cold query populates isolated cache dir
            res1 = run_cli(
                [
                    PY,
                    "scripts/fx_rates.py",
                    "--base",
                    "CNY",
                    "--quotes",
                    "core16",
                    "--input",
                    str(FX_FIXTURES / "frankfurter_v2_rates.json"),
                    "--retrieved-at",
                    "2026-12-15T10:00:00+08:00",
                    "--cache-dir",
                    str(cache_dir),
                ],
                env=env,
            )
            data1 = json.loads(res1.stdout)
            self.assertFalse(data1["cache_hit"])
            self.assertEqual(
                data1["cache_key"],
                {"provider_id": "frankfurter", "base": "CNY", "rate_date": "2026-12-15"},
            )
            cache_file = cache_dir / "frankfurter_CNY_2026-12-15.json"
            self.assertTrue(cache_file.exists())

            # 2. Same-day repeat query hits cache without --input and without network
            res2 = run_cli(
                [
                    PY,
                    "scripts/fx_rates.py",
                    "--base",
                    "CNY",
                    "--quotes",
                    "HKD,MOP,TWD,VND,JPY",
                    "--retrieved-at",
                    "2026-12-15T18:30:00+08:00",
                    "--cache-dir",
                    str(cache_dir),
                ],
                env=env,
            )
            data2 = json.loads(res2.stdout)
            self.assertTrue(data2["cache_hit"])
            self.assertEqual(data2["provider_id"], "frankfurter")
            self.assertEqual(data2["rate_date"], "2026-12-15")
            self.assertEqual(
                {x["quote"]: x["rate"] for x in data2["fx_rates"]},
                {"HKD": "1.1637", "MOP": "1.2079", "TWD": "4.9496", "VND": "3896.918", "JPY": "22.9204"},
            )

            # 3. Offline --input without --cache-dir and without --no-cache must also never touch fake_home/fake_xdg
            run_cli(
                [
                    PY,
                    "scripts/fx_rates.py",
                    "--base",
                    "CNY",
                    "--quotes",
                    "JPY",
                    "--input",
                    str(FX_FIXTURES / "frankfurter_v2_rates.json"),
                    "--retrieved-at",
                    "2026-12-15T19:00:00+08:00",
                ],
                env=env,
            )
            self.assertEqual(list(fake_home.iterdir()), [])
            self.assertEqual(list(fake_xdg.iterdir()), [])

    def test_cache_invalidation_next_day_expiry_corrupt_and_no_cache_flag(self) -> None:
        ff_payload = json.loads((FX_FIXTURES / "frankfurter_v2_rates.json").read_text(encoding="utf-8"))
        er_payload = json.loads((FX_FIXTURES / "open_er_api_latest.json").read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / "cache"
            calls = {"count": 0}

            def ff_spy(url: str, timeout: float = 12.0) -> object:
                calls["count"] += 1
                return ff_payload

            # Cold -> fetch #1
            r1 = fx_rates.fetch_fx_snapshot(
                base="CNY",
                quotes="JPY,EUR",
                retrieved_at="2026-12-15T09:00:00+08:00",
                cache_dir=cache_dir,
                fetcher=ff_spy,
            )
            self.assertFalse(r1["cache_hit"])
            self.assertEqual(calls["count"], 1)

            # Warm same day -> cache hit, zero repeat fetch
            r2 = fx_rates.fetch_fx_snapshot(
                base="CNY",
                quotes="JPY,EUR",
                retrieved_at="2026-12-15T15:00:00+08:00",
                cache_dir=cache_dir,
                fetcher=ff_spy,
            )
            self.assertTrue(r2["cache_hit"])
            self.assertEqual(calls["count"], 1)

            # --no-cache bypasses cache -> fetch #2
            r3 = fx_rates.fetch_fx_snapshot(
                base="CNY",
                quotes="JPY,EUR",
                retrieved_at="2026-12-15T15:05:00+08:00",
                cache_dir=cache_dir,
                no_cache=True,
                fetcher=ff_spy,
            )
            self.assertFalse(r3["cache_hit"])
            self.assertEqual(calls["count"], 2)

            # Next day misses cache -> fetch #3
            r4 = fx_rates.fetch_fx_snapshot(
                base="CNY",
                quotes="JPY,EUR",
                retrieved_at="2026-12-16T09:00:00+08:00",
                cache_dir=cache_dir,
                fetcher=ff_spy,
            )
            self.assertFalse(r4["cache_hit"])
            self.assertEqual(calls["count"], 3)

            # Corrupted cache file is ignored cleanly -> fetch #4
            (cache_dir / "frankfurter_CNY_2026-12-15.json").write_text("{corrupt", encoding="utf-8")
            r5 = fx_rates.fetch_fx_snapshot(
                base="CNY",
                quotes="JPY,EUR",
                retrieved_at="2026-12-15T16:00:00+08:00",
                cache_dir=cache_dir,
                fetcher=ff_spy,
            )
            self.assertFalse(r5["cache_hit"])
            self.assertEqual(calls["count"], 4)

            # open_er_api respects time_next_update_unix expiry even on same calendar date
            er_calls = {"count": 0}
            er_short_ttl = dict(er_payload)
            # 2026-12-15T12:00:00+00:00 == 1797336000
            er_short_ttl["time_next_update_unix"] = 1797336000

            def er_spy(url: str, timeout: float = 12.0) -> object:
                er_calls["count"] += 1
                return er_short_ttl

            e1 = fx_rates.fetch_fx_snapshot(
                base="CNY",
                quotes="TWD,VND",
                provider="open_er_api",
                retrieved_at="2026-12-15T10:00:00Z",
                cache_dir=cache_dir,
                fetcher=er_spy,
            )
            self.assertFalse(e1["cache_hit"])
            self.assertEqual(er_calls["count"], 1)

            # Before time_next_update_unix -> hit
            e2 = fx_rates.fetch_fx_snapshot(
                base="CNY",
                quotes="TWD,VND",
                provider="open_er_api",
                retrieved_at="2026-12-15T11:30:00Z",
                cache_dir=cache_dir,
                fetcher=er_spy,
            )
            self.assertTrue(e2["cache_hit"])
            self.assertEqual(er_calls["count"], 1)

            # After time_next_update_unix -> expired miss, re-fetches!
            e3 = fx_rates.fetch_fx_snapshot(
                base="CNY",
                quotes="TWD,VND",
                provider="open_er_api",
                retrieved_at="2026-12-15T12:30:00Z",
                cache_dir=cache_dir,
                fetcher=er_spy,
            )
            self.assertFalse(e3["cache_hit"])
            self.assertEqual(er_calls["count"], 2)

    def test_optional_fawazahmed0_excluded_by_default_and_works_when_opted_in(self) -> None:
        # 1. Registered in PROVIDER_REGISTRY with capability=fx
        reg = provider_registry.check_provider("fawazahmed0", region="overseas", capability="fx")
        self.assertTrue(reg["allowed"])
        self.assertEqual(reg["provider_id"], "fawazahmed0")
        self.assertIsNone(reg["attribution_required"])

        # 2. Default auto chain MUST NOT touch jsdelivr/pages.dev even when both primary and fallback fail
        seen_default: list[str] = []

        def all_fail(url: str, timeout: float = 12.0) -> object:
            seen_default.append(url)
            raise fx_rates.FxRatesError("simulated upstream failure")

        with self.assertRaises(fx_rates.FxRatesError):
            fx_rates.fetch_fx_snapshot(
                base="CNY",
                quotes="JPY,TWD",
                retrieved_at="2026-12-15T10:00:00+08:00",
                no_cache=True,
                fetcher=all_fail,
            )
        self.assertEqual(len(seen_default), 2)
        self.assertTrue(all("jsdelivr" not in u and "pages.dev" not in u for u in seen_default))

        # 3. Direct CLI --provider fawazahmed0 parses lowercase fixture cleanly
        res_direct = run_cli(
            [
                PY,
                "scripts/fx_rates.py",
                "--provider",
                "fawazahmed0",
                "--base",
                "CNY",
                "--quotes",
                "core16",
                "--input",
                str(FX_FIXTURES / "fawazahmed0_cny.json"),
                "--retrieved-at",
                "2026-12-15T10:30:00+08:00",
                "--no-cache",
            ]
        )
        direct_data = json.loads(res_direct.stdout)
        self.assertEqual(direct_data["provider_id"], "fawazahmed0")
        self.assertEqual(set(direct_data["covered_currencies"]), CORE_16)
        self.assertEqual(len(direct_data["fx_rates"]), 15)

        # 4. Opt-in --enable-overseas-fallback kicks in when both primary and open_er_api fail
        fawaz_payload = json.loads((FX_FIXTURES / "fawazahmed0_cny.json").read_text(encoding="utf-8"))
        seen_opt_in: list[str] = []

        def tier3_fetcher(url: str, timeout: float = 12.0) -> object:
            seen_opt_in.append(url)
            if "api.frankfurter.dev" in url or "open.er-api.com" in url:
                raise fx_rates.FxRatesError("primary & fallback unreachable")
            if "jsdelivr.net" in url:
                return fawaz_payload
            raise AssertionError(f"unexpected URL: {url}")

        res_opt = fx_rates.fetch_fx_snapshot(
            base="CNY",
            quotes="TWD,VND,MOP",
            enable_overseas_fallback=True,
            retrieved_at="2026-12-15T10:35:00+08:00",
            no_cache=True,
            fetcher=tier3_fetcher,
        )
        self.assertEqual(res_opt["provider_id"], "fawazahmed0")
        self.assertTrue(res_opt["fallback_used"])
        self.assertEqual(len(seen_opt_in), 3)
        self.assertIn("jsdelivr.net", seen_opt_in[2])

    def test_invert_output_file_and_invalid_cli_args(self) -> None:
        retrieved_at = "2026-12-15T11:00:00+08:00"
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "nested" / "fx_inv.json"
            run_cli(
                [
                    PY,
                    "scripts/fx_rates.py",
                    "--base",
                    "CNY",
                    "--quotes",
                    "HKD,JPY",
                    "--invert",
                    "--input",
                    str(FX_FIXTURES / "frankfurter_v2_rates.json"),
                    "--retrieved-at",
                    retrieved_at,
                    "--no-cache",
                    "--output",
                    str(out_path),
                    "--pretty",
                ]
            )
            data = json.loads(out_path.read_text(encoding="utf-8"))

        self.assertTrue(data["inverted"])
        by_base = {item["base"]: item for item in data["fx_rates"]}
        self.assertEqual(set(by_base.keys()), {"HKD", "JPY"})
        self.assertEqual(by_base["HKD"]["quote"], "CNY")
        self.assertEqual(by_base["JPY"]["quote"], "CNY")
        # 1 / 1.1637 = 0.859328005499... -> plain decimal string without scientific notation
        self.assertTrue(by_base["HKD"]["rate"].startswith("0.859328"))
        self.assertTrue(by_base["JPY"]["rate"].startswith("0.043629"))
        self.assertNotIn("e", by_base["JPY"]["rate"].lower())

        # Invalid currency code fails with exit code 1
        bad_cur = run_cli(
            [
                PY,
                "scripts/fx_rates.py",
                "--base",
                "123",
                "--input",
                str(FX_FIXTURES / "frankfurter_v2_rates.json"),
            ],
            check=False,
        )
        self.assertEqual(bad_cur.returncode, 1)
        self.assertIn("error:", bad_cur.stderr)

        # Invalid date fails with exit code 1
        bad_date = run_cli(
            [
                PY,
                "scripts/fx_rates.py",
                "--date",
                "2026-99-99",
                "--input",
                str(FX_FIXTURES / "frankfurter_v2_rates.json"),
            ],
            check=False,
        )
        self.assertEqual(bad_date.returncode, 1)
        self.assertIn("error:", bad_date.stderr)

    def test_fx_snapshot_splices_into_v2_bundle_for_cost_compare_and_validator(self) -> None:
        retrieved_at = "2026-12-15T10:00:00+08:00"
        fx_res = run_cli(
            [
                PY,
                "scripts/fx_rates.py",
                "--base",
                "CNY",
                "--quotes",
                "core16",
                "--input",
                str(FX_FIXTURES / "frankfurter_v2_rates.json"),
                "--retrieved-at",
                retrieved_at,
                "--no-cache",
            ]
        )
        fx_out = json.loads(fx_res.stdout)

        def _make_bundle(
            settlement: str,
            *,
            ticket_each_money: dict[str, str],
            hotel_money: dict[str, str] | None = None,
            meal_money: dict[str, str] | None = None,
            fx_payload: dict[str, object] = fx_out,
        ) -> dict[str, object]:
            origin = {
                "name_zh": "深圳",
                "jurisdiction": "CN",
                "timezone": "Asia/Shanghai",
            }
            dest = {
                "name_zh": "东京",
                "local_name": "Tokyo",
                "jurisdiction": "JP",
                "timezone": "Asia/Tokyo",
            }
            hotels = []
            if hotel_money is not None:
                hotels.append(
                    {
                        "id": "h1",
                        "city": "东京",
                        "name": "测试酒店",
                        "nights": 2,
                        "rooms": 1,
                        "nightly_rate": hotel_money,
                        "taxes_included": True,
                        "source_id": "src-hotel",
                    }
                )
            cost_inputs: dict[str, object] = {}
            if meal_money is not None:
                cost_inputs["meal_per_person_day"] = meal_money
            return {
                "schema_version": "trip_bundle.v2",
                "trip": {
                    "origin": origin,
                    "destinations": [dest],
                    "start_date": "2026-12-20",
                    "end_date": "2026-12-20",
                    "days": 1,
                    "travelers": 1,
                    "currency": settlement,
                    "travel_regions": ["mainland_china", "overseas"],
                    "border_crossing": {"type": "international"},
                    "preferences": {
                        "priority_profile": "balanced",
                        "needs_checked_baggage": False,
                    },
                },
                "routes": [],
                "tickets": [
                    {
                        "id": "t1",
                        "transport_type": "rail",
                        "service_no": "NEX-1",
                        "origin_hub": origin,
                        "destination_hub": dest,
                        "depart_at": "2026-12-20T09:00:00+08:00",
                        "arrive_at": "2026-12-20T12:00:00+09:00",
                        "duration_min": 120,
                        "fare_status": "live_exact",
                        "fare": ticket_each_money,
                        "taxes_included": True,
                        "count": 1,
                        "source_id": "src-tkt",
                    },
                    {
                        "id": "t2",
                        "transport_type": "rail",
                        "service_no": "NEX-2",
                        "origin_hub": dest,
                        "destination_hub": origin,
                        "depart_at": "2026-12-20T16:00:00+09:00",
                        "arrive_at": "2026-12-20T17:00:00+08:00",
                        "duration_min": 120,
                        "fare_status": "live_exact",
                        "fare": ticket_each_money,
                        "taxes_included": True,
                        "count": 1,
                        "source_id": "src-tkt",
                    },
                ],
                "hotels": hotels,
                "vehicles": [],
                "fx_rates": fx_payload["fx_rates"],
                "cost_inputs": cost_inputs,
                "transport_options": [
                    {
                        "id": "opt1",
                        "name": "跨境测试方案",
                        "template": "hsr",
                        "applicability": "applicable",
                        "legs": [
                            {
                                "id": "l1",
                                "role": "outbound",
                                "mode": "rail",
                                "origin": origin,
                                "destination": dest,
                                "ticket_id": "t1",
                            },
                            {
                                "id": "l2",
                                "role": "return",
                                "mode": "rail",
                                "origin": dest,
                                "destination": origin,
                                "ticket_id": "t2",
                            },
                        ],
                    }
                ],
                "daily_plan_option_id": "opt1",
                "daily_plans": [],
                "sources": [
                    {
                        "id": "src-tkt",
                        "provider": "Official portal",
                        "provider_id": "official_portal",
                        "label": "票价",
                        "retrieved_at": retrieved_at,
                        "details": "official fare",
                    },
                    {
                        "id": "src-hotel",
                        "provider": "Trip.com snapshot",
                        "provider_id": "tripcom_snapshot",
                        "label": "酒店",
                        "retrieved_at": retrieved_at,
                        "details": "hotel quote",
                    },
                    *fx_payload["sources"],
                ],
            }

        # 1. CNY (2 dp) via reciprocal lookup: JPY + HKD + MOP -> CNY
        # (5000+5000) / 22.9204 = 436.29; (1000*2) / 1.1637 = 1718.66; 500 / 1.2079 = 413.94 -> total 2568.89
        r_cny = cost_compare.compare(
            _make_bundle(
                "CNY",
                ticket_each_money={"amount": "5000", "currency": "JPY"},
                hotel_money={"amount": "1000", "currency": "HKD"},
                meal_money={"amount": "500", "currency": "MOP"},
            )
        )
        opt_cny = r_cny["options"][0]
        self.assertEqual(opt_cny["status"], "complete")
        self.assertEqual(opt_cny["components"], {"tickets": "436.29", "hotels": "1718.66", "meals": "413.94"})
        self.assertEqual(opt_cny["total"], "2568.89")
        self.assertEqual(len(r_cny["fx_rates_used"]), 3)

        # 2. JPY (0 dp) via direct lookup: CNY -> JPY
        # (50+50) * 22.9204 = 2292; (250*2) * 22.9204 = 11460; 50 * 22.9204 = 1146 -> total 14898
        r_jpy = cost_compare.compare(
            _make_bundle(
                "JPY",
                ticket_each_money={"amount": "50", "currency": "CNY"},
                hotel_money={"amount": "250", "currency": "CNY"},
                meal_money={"amount": "50", "currency": "CNY"},
            )
        )
        opt_jpy = r_jpy["options"][0]
        self.assertEqual(opt_jpy["components"], {"tickets": "2292", "hotels": "11460", "meals": "1146"})
        self.assertEqual(opt_jpy["total"], "14898")

        # 3. KRW (0 dp) via direct lookup: CNY -> KRW
        # (50+50) * 214.7666 = 21477; (250*2) * 214.7666 = 107383; 50 * 214.7666 = 10738 -> total 139598
        r_krw = cost_compare.compare(
            _make_bundle(
                "KRW",
                ticket_each_money={"amount": "50", "currency": "CNY"},
                hotel_money={"amount": "250", "currency": "CNY"},
                meal_money={"amount": "50", "currency": "CNY"},
            )
        )
        opt_krw = r_krw["options"][0]
        self.assertEqual(opt_krw["components"], {"tickets": "21477", "hotels": "107383", "meals": "10738"})
        self.assertEqual(opt_krw["total"], "139598")

        # 4. EUR (2 dp) via direct lookup with ROUND_HALF_UP boundary (.155 -> .16)
        # (500+500) * 0.14231 = 142.31; (250*2) * 0.14231 = 71.155 -> 71.16 -> total 213.47
        r_eur = cost_compare.compare(
            _make_bundle(
                "EUR",
                ticket_each_money={"amount": "500", "currency": "CNY"},
                hotel_money={"amount": "250", "currency": "CNY"},
            )
        )
        opt_eur = r_eur["options"][0]
        self.assertEqual(opt_eur["components"], {"tickets": "142.31", "hotels": "71.16"})
        self.assertEqual(opt_eur["total"], "213.47")

        # 5. HKD & MOP (2 dp) via direct lookup
        r_hkd = cost_compare.compare(_make_bundle("HKD", ticket_each_money={"amount": "500", "currency": "CNY"}))
        self.assertEqual(r_hkd["options"][0]["total"], "1163.70")
        r_mop = cost_compare.compare(_make_bundle("MOP", ticket_each_money={"amount": "500", "currency": "CNY"}))
        self.assertEqual(r_mop["options"][0]["total"], "1207.90")

        # 6. open_er_api failover output satisfies validate_trip_bundle attribution governance (zero missing_attribution)
        er_res = run_cli(
            [
                PY,
                "scripts/fx_rates.py",
                "--base",
                "CNY",
                "--quotes",
                "JPY,HKD,MOP,TWD,VND",
                "--input",
                str(FX_FIXTURES / "frankfurter_v2_missing_quotes.json"),
                "--fallback-input",
                str(FX_FIXTURES / "open_er_api_latest.json"),
                "--retrieved-at",
                retrieved_at,
                "--no-cache",
            ]
        )
        er_out = json.loads(er_res.stdout)
        er_bundle = _make_bundle(
            "CNY",
            ticket_each_money={"amount": "5000", "currency": "JPY"},
            fx_payload=er_out,
        )
        r_er = cost_compare.compare(er_bundle)
        self.assertEqual(r_er["options"][0]["status"], "complete")
        self.assertEqual(r_er["options"][0]["total"], "436.30")
        val_errors, val_warnings = validate_trip_bundle.validate_bundle(er_bundle)
        missing_attr_warnings = [
            w for w in val_warnings if w.get("code") == "missing_attribution"
        ]
        self.assertEqual(missing_attr_warnings, [])
        self.assertFalse(any("open_er_api" in err or "blacklist" in err.lower() for err in val_errors))


if __name__ == "__main__":
    unittest.main()
