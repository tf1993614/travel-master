"""Offline CLI contract tests for Open-Meteo weather and Trip.com flight snapshot extensions."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.helpers import FIXTURES_DIR, PY, run_cli

MILESTONE = "m1"

OPEN_METEO_FIXTURES = FIXTURES_DIR / "v2" / "open_meteo"
TRIPCOM_FIXTURES = FIXTURES_DIR / "tripcom"
OPEN_METEO_ATTRIBUTION = "Weather data by Open-Meteo.com (CC BY 4.0)"
HISTORICAL_DISCLAIMER = "历史同期气候参考，非实时预报"


class TestOpenMeteoWeatherCLI(unittest.TestCase):
    def test_geocode_chinese_place_offline_returns_place_and_cc_by_source(self) -> None:
        retrieved_at = "2026-09-20T09:00:00+08:00"
        res = run_cli(
            [
                PY,
                "scripts/open_meteo_weather.py",
                "三亚",
                "--mode",
                "geocode",
                "--input",
                str(OPEN_METEO_FIXTURES / "geocode_sanya.json"),
                "--retrieved-at",
                retrieved_at,
                "--pretty",
            ]
        )
        data = json.loads(res.stdout)

        self.assertEqual(data["mode"], "geocode")
        self.assertEqual(data["query"], "三亚")
        place = data["place"]
        self.assertEqual(place["name_zh"], "三亚")
        self.assertEqual(place["jurisdiction"], "CN")
        self.assertEqual(place["timezone"], "Asia/Shanghai")
        self.assertAlmostEqual(place["coords"]["lat"], 18.24306, places=4)
        self.assertAlmostEqual(place["coords"]["lon"], 109.505, places=4)
        self.assertEqual(place["admin1"], "海南省")
        self.assertEqual(len(data["results"]), 2)

        source = data["source"]
        self.assertEqual(source["provider_id"], "open_meteo")
        self.assertEqual(source["provider"], "Open-Meteo")
        self.assertEqual(source["retrieved_at"], retrieved_at)
        self.assertEqual(source["attribution"], OPEN_METEO_ATTRIBUTION)
        self.assertIn("CC BY 4.0", source["details"])
        self.assertEqual(data["sources"], [source])

    def test_exact_forecast_single_date_and_day16_boundary(self) -> None:
        retrieved_at = "2026-10-01T09:00:00+08:00"
        res = run_cli(
            [
                PY,
                "scripts/open_meteo_weather.py",
                "三亚",
                "--mode",
                "forecast",
                "--date",
                "2026-10-04",
                "--input",
                str(OPEN_METEO_FIXTURES / "forecast_sanya_16d.json"),
                "--retrieved-at",
                retrieved_at,
                "--pretty",
            ]
        )
        data = json.loads(res.stdout)

        self.assertEqual(data["mode"], "forecast")
        self.assertEqual(data["date"], "2026-10-04")
        weather = data["weather"]
        self.assertEqual(weather["forecast_date"], "2026-10-04")
        self.assertEqual(weather["date"], "2026-10-04")
        self.assertEqual(weather["coverage_status"], "exact")
        self.assertIn("小雨", weather["summary"])
        self.assertIn("23.8-28.4", weather["summary"])
        self.assertIn("80%", weather["summary"])
        self.assertIn("12.6", weather["summary"])
        self.assertIn("27.8", weather["summary"])
        self.assertEqual(weather["details"]["weather_code"], 61)
        self.assertAlmostEqual(weather["details"]["min_temp_c"], 23.8)
        self.assertAlmostEqual(weather["details"]["max_temp_c"], 28.4)
        self.assertAlmostEqual(weather["details"]["precip_probability_percent"], 80.0)
        self.assertAlmostEqual(weather["details"]["precip_mm"], 12.6)
        self.assertAlmostEqual(weather["details"]["wind_speed_max_kmh"], 27.8)

        source = data["source"]
        self.assertEqual(weather["source_id"], source["id"])
        self.assertEqual(source["provider_id"], "open_meteo")
        self.assertEqual(source["provider"], "Open-Meteo")
        self.assertEqual(source["covered_dates"], ["2026-10-04"])
        self.assertEqual(source["forecast_date"], "2026-10-04")
        self.assertEqual(source["coverage_status"], "exact")
        self.assertEqual(source["retrieved_at"], retrieved_at)
        self.assertEqual(source["attribution"], OPEN_METEO_ATTRIBUTION)
        self.assertIn("CC BY 4.0", source["details"])
        self.assertEqual(data["sources"], [source])

        # Day 16 boundary in auto mode should also resolve as exact forecast
        res_d16 = run_cli(
            [
                PY,
                "scripts/open_meteo_weather.py",
                "三亚",
                "--date",
                "2026-10-16",
                "--input",
                str(OPEN_METEO_FIXTURES / "forecast_sanya_16d.json"),
                "--retrieved-at",
                retrieved_at,
            ]
        )
        d16 = json.loads(res_d16.stdout)
        self.assertEqual(d16["weather"]["forecast_date"], "2026-10-16")
        self.assertEqual(d16["weather"]["coverage_status"], "exact")
        self.assertIn("多云", d16["weather"]["summary"])
        self.assertEqual(d16["source"]["covered_dates"], ["2026-10-16"])

    def test_exact_forecast_multi_day_range_with_output_file_and_geocode_input(self) -> None:
        retrieved_at = "2026-10-01T09:00:00+08:00"
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "sanya_6d.json"
            run_cli(
                [
                    PY,
                    "scripts/open_meteo_weather.py",
                    "三亚",
                    "--mode",
                    "forecast",
                    "--start-date",
                    "2026-10-01",
                    "--end-date",
                    "2026-10-06",
                    "--input",
                    str(OPEN_METEO_FIXTURES / "forecast_sanya_16d.json"),
                    "--geocode-input",
                    str(OPEN_METEO_FIXTURES / "geocode_sanya.json"),
                    "--retrieved-at",
                    retrieved_at,
                    "--output",
                    str(out_path),
                    "--pretty",
                ]
            )
            data = json.loads(out_path.read_text(encoding="utf-8"))

        expected_dates = [
            "2026-10-01",
            "2026-10-02",
            "2026-10-03",
            "2026-10-04",
            "2026-10-05",
            "2026-10-06",
        ]
        self.assertEqual(data["dates"], expected_dates)
        self.assertEqual(len(data["daily_weather"]), 6)
        self.assertEqual([item["forecast_date"] for item in data["daily_weather"]], expected_dates)
        self.assertTrue(all(item["coverage_status"] == "exact" for item in data["daily_weather"]))
        self.assertEqual(data["source"]["covered_dates"], expected_dates)
        self.assertEqual(data["source"]["provider_id"], "open_meteo")
        self.assertEqual(data["source"]["attribution"], OPEN_METEO_ATTRIBUTION)
        self.assertEqual(data["place"]["jurisdiction"], "CN")
        self.assertEqual(data["place"]["timezone"], "Asia/Shanghai")
        self.assertTrue(all(item["source_id"] == data["source"]["id"] for item in data["daily_weather"]))

    def test_historical_climate_beyond_16_days_explicit_and_auto_mode(self) -> None:
        retrieved_at = "2026-10-01T09:00:00+08:00"
        # Explicit historical_climate mode for a single date >16 days ahead
        res = run_cli(
            [
                PY,
                "scripts/open_meteo_weather.py",
                "三亚",
                "--mode",
                "historical_climate",
                "--date",
                "2026-11-15",
                "--input",
                str(OPEN_METEO_FIXTURES / "historical_sanya_era5.json"),
                "--retrieved-at",
                retrieved_at,
                "--pretty",
            ]
        )
        data = json.loads(res.stdout)

        self.assertEqual(data["mode"], "historical_climate")
        self.assertEqual(data["date"], "2026-11-15")
        weather = data["weather"]
        self.assertEqual(weather["forecast_date"], "2026-11-15")
        self.assertEqual(weather["coverage_status"], "historical_climate")
        self.assertIn(HISTORICAL_DISCLAIMER, weather["summary"])
        self.assertIn("21.3-27.7", weather["summary"])
        self.assertIn("晴间多云", weather["summary"])
        self.assertEqual(weather["disclaimer"], HISTORICAL_DISCLAIMER)

        details = weather["details"]
        self.assertTrue(details["is_historical_baseline"])
        self.assertEqual(details["sample_years"], [2021, 2022, 2023, 2024, 2025])
        self.assertEqual(details["sample_count"], 5)
        self.assertAlmostEqual(details["min_temp_c"], 21.3, places=1)
        self.assertAlmostEqual(details["max_temp_c"], 27.7, places=1)
        self.assertAlmostEqual(details["precip_mm"], 1.7, places=1)
        self.assertAlmostEqual(details["rainy_day_ratio_percent"], 40.0, places=1)
        self.assertAlmostEqual(details["wind_speed_max_kmh"], 18.7, places=1)

        source = data["source"]
        self.assertEqual(weather["source_id"], source["id"])
        self.assertEqual(source["provider_id"], "open_meteo")
        self.assertEqual(source["provider"], "Open-Meteo")
        self.assertEqual(source["covered_dates"], ["2026-11-15"])
        self.assertEqual(source["coverage_status"], "historical_climate")
        self.assertEqual(source["retrieved_at"], retrieved_at)
        self.assertEqual(source["attribution"], OPEN_METEO_ATTRIBUTION)
        self.assertIn(HISTORICAL_DISCLAIMER, source["details"])
        self.assertIn("CC BY 4.0", source["details"])

        # Auto mode with >16-day multi-day range detects historical_climate
        res_auto = run_cli(
            [
                PY,
                "scripts/open_meteo_weather.py",
                "三亚",
                "--start-date",
                "2026-11-15",
                "--end-date",
                "2026-11-16",
                "--input",
                str(OPEN_METEO_FIXTURES / "historical_sanya_era5.json"),
                "--retrieved-at",
                retrieved_at,
            ]
        )
        auto_data = json.loads(res_auto.stdout)
        self.assertEqual(auto_data["mode"], "historical_climate")
        self.assertEqual(auto_data["dates"], ["2026-11-15", "2026-11-16"])
        self.assertEqual(len(auto_data["daily_weather"]), 2)
        self.assertEqual(auto_data["daily_weather"][1]["forecast_date"], "2026-11-16")
        self.assertEqual(auto_data["daily_weather"][1]["coverage_status"], "historical_climate")
        self.assertIn("晴", auto_data["daily_weather"][1]["summary"])
        self.assertIn(HISTORICAL_DISCLAIMER, auto_data["daily_weather"][1]["summary"])
        self.assertEqual(auto_data["source"]["covered_dates"], ["2026-11-15", "2026-11-16"])
        self.assertIn(HISTORICAL_DISCLAIMER, auto_data["source"]["details"])
        self.assertEqual(auto_data["source"]["attribution"], OPEN_METEO_ATTRIBUTION)

    def test_open_meteo_error_cases_return_nonzero_and_clear_stderr(self) -> None:
        retrieved_at = "2026-10-01T09:00:00+08:00"

        # 1. Out-of-coverage date in forecast mode
        res_ooc = run_cli(
            [
                PY,
                "scripts/open_meteo_weather.py",
                "三亚",
                "--mode",
                "forecast",
                "--date",
                "2026-10-25",
                "--input",
                str(OPEN_METEO_FIXTURES / "forecast_sanya_16d.json"),
                "--retrieved-at",
                retrieved_at,
            ],
            check=False,
        )
        self.assertNotEqual(res_ooc.returncode, 0)
        self.assertIn("2026-10-25", res_ooc.stderr)
        self.assertIn("not covered", res_ooc.stderr.lower())

        # 2. Out-of-coverage month-day in historical_climate mode
        res_hist_miss = run_cli(
            [
                PY,
                "scripts/open_meteo_weather.py",
                "三亚",
                "--mode",
                "historical_climate",
                "--date",
                "2026-12-01",
                "--input",
                str(OPEN_METEO_FIXTURES / "historical_sanya_era5.json"),
                "--retrieved-at",
                retrieved_at,
            ],
            check=False,
        )
        self.assertNotEqual(res_hist_miss.returncode, 0)
        self.assertIn("12-01", res_hist_miss.stderr)

        # 3. Forecast file (same year only, no prior years) rejected in historical_climate mode
        res_hist_same_yr = run_cli(
            [
                PY,
                "scripts/open_meteo_weather.py",
                "三亚",
                "--mode",
                "historical_climate",
                "--date",
                "2026-10-04",
                "--input",
                str(OPEN_METEO_FIXTURES / "forecast_sanya_16d.json"),
                "--retrieved-at",
                retrieved_at,
            ],
            check=False,
        )
        self.assertNotEqual(res_hist_same_yr.returncode, 0)
        self.assertIn("prior to 2026", res_hist_same_yr.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)

            # 4. Invalid JSON
            bad_json = tmpdir / "bad.json"
            bad_json.write_text("{not valid json", encoding="utf-8")
            res_bad_json = run_cli(
                [PY, "scripts/open_meteo_weather.py", "三亚", "--mode", "forecast", "--input", str(bad_json)],
                check=False,
            )
            self.assertNotEqual(res_bad_json.returncode, 0)
            self.assertIn("valid JSON", res_bad_json.stderr)

            # 5. Empty geocode results (missing results key & empty results list)
            empty_geo = tmpdir / "empty_geo.json"
            empty_geo.write_text('{"generationtime_ms": 0.1}', encoding="utf-8")
            res_empty_geo = run_cli(
                [PY, "scripts/open_meteo_weather.py", "不存在之地", "--mode", "geocode", "--input", str(empty_geo)],
                check=False,
            )
            self.assertNotEqual(res_empty_geo.returncode, 0)
            self.assertIn("no results", res_empty_geo.stderr.lower())

            # 6. Geocode country-code filter with zero matches
            res_cc_miss = run_cli(
                [
                    PY,
                    "scripts/open_meteo_weather.py",
                    "三亚",
                    "--mode",
                    "geocode",
                    "--country-code",
                    "JP",
                    "--input",
                    str(OPEN_METEO_FIXTURES / "geocode_sanya.json"),
                ],
                check=False,
            )
            self.assertNotEqual(res_cc_miss.returncode, 0)
            self.assertIn("country_code", res_cc_miss.stderr)

            # 7. Open-Meteo error payload
            api_err = tmpdir / "api_err.json"
            api_err.write_text('{"error": true, "reason": "Latitude out of range"}', encoding="utf-8")
            res_api_err = run_cli(
                [PY, "scripts/open_meteo_weather.py", "三亚", "--mode", "forecast", "--input", str(api_err)],
                check=False,
            )
            self.assertNotEqual(res_api_err.returncode, 0)
            self.assertIn("Latitude out of range", res_api_err.stderr)

            # 8. Empty daily.time and mismatched array lengths
            empty_daily = tmpdir / "empty_daily.json"
            empty_daily.write_text('{"daily": {"time": []}}', encoding="utf-8")
            res_empty_daily = run_cli(
                [PY, "scripts/open_meteo_weather.py", "三亚", "--mode", "forecast", "--input", str(empty_daily)],
                check=False,
            )
            self.assertNotEqual(res_empty_daily.returncode, 0)
            self.assertIn("daily.time", res_empty_daily.stderr)

            mismatched = tmpdir / "mismatched.json"
            mismatched.write_text(
                '{"daily": {"time": ["2026-10-01", "2026-10-02"], "temperature_2m_max": [30.0]}}',
                encoding="utf-8",
            )
            res_mismatch = run_cli(
                [PY, "scripts/open_meteo_weather.py", "三亚", "--mode", "forecast", "--input", str(mismatched)],
                check=False,
            )
            self.assertNotEqual(res_mismatch.returncode, 0)
            self.assertIn("does not match", res_mismatch.stderr)

            # 9. Invalid date ordering & malformed date
            res_bad_range = run_cli(
                [
                    PY,
                    "scripts/open_meteo_weather.py",
                    "三亚",
                    "--mode",
                    "forecast",
                    "--start-date",
                    "2026-10-06",
                    "--end-date",
                    "2026-10-01",
                    "--input",
                    str(OPEN_METEO_FIXTURES / "forecast_sanya_16d.json"),
                ],
                check=False,
            )
            self.assertNotEqual(res_bad_range.returncode, 0)
            self.assertIn("end-date", res_bad_range.stderr)

            res_bad_date = run_cli(
                [
                    PY,
                    "scripts/open_meteo_weather.py",
                    "三亚",
                    "--mode",
                    "forecast",
                    "--date",
                    "2026/10/01",
                    "--input",
                    str(OPEN_METEO_FIXTURES / "forecast_sanya_16d.json"),
                ],
                check=False,
            )
            self.assertNotEqual(res_bad_date.returncode, 0)
            self.assertIn("YYYY-MM-DD", res_bad_date.stderr)

    def test_geocode_zh_non_cn_does_not_copy_chinese_name_into_local_name(self) -> None:
        import open_meteo_weather as omw

        zh_payload = {
            "results": [
                {
                    "id": 1850147,
                    "name": "东京",
                    "latitude": 35.6895,
                    "longitude": 139.6917,
                    "country_code": "JP",
                    "country": "日本",
                    "timezone": "Asia/Tokyo",
                }
            ]
        }
        res_zh = omw.normalize_geocode(zh_payload, "东京", lang="zh", retrieved_at="2026-09-20T09:00:00+08:00")
        self.assertEqual(res_zh["place"]["name_zh"], "东京")
        self.assertNotIn("local_name", res_zh["place"])

        en_payload = {
            "results": [
                {
                    "id": 1850147,
                    "name": "Tokyo",
                    "latitude": 35.6895,
                    "longitude": 139.6917,
                    "country_code": "JP",
                    "country": "Japan",
                    "timezone": "Asia/Tokyo",
                }
            ]
        }
        res_en = omw.normalize_geocode(en_payload, "Tokyo", lang="en", retrieved_at="2026-09-20T09:00:00+08:00")
        self.assertEqual(res_en["place"]["local_name"], "Tokyo")


class TestTripcomFlightSnapshotV2CLI(unittest.TestCase):
    def test_parse_flight_v2_extracts_taxes_baggage_and_refund_policy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "tripcom_flights_v2.json"
            run_cli(
                [
                    PY,
                    "scripts/tripcom_scraper.py",
                    "parse",
                    "--input",
                    str(TRIPCOM_FIXTURES / "sample_flight_v2.html"),
                    "--kind",
                    "flight_search",
                    "--include-flights",
                    "--output",
                    str(out_path),
                    "--pretty",
                ]
            )
            data = json.loads(out_path.read_text(encoding="utf-8"))

            # Schema validation command must pass cleanly
            val = run_cli(
                [
                    PY,
                    "scripts/tripcom_scraper.py",
                    "validate",
                    "--input",
                    str(out_path),
                    "--json",
                ]
            )
            self.assertTrue(json.loads(val.stdout)["valid"])

        self.assertEqual(data["schema_version"], "tripcom_prices.v1")
        self.assertFalse(data["blocked_page_detected"])
        self.assertEqual(data["warnings"], [])
        self.assertEqual(data["hotels"], [])

        flights_by_no = {item["flight_no"]: item for item in data["flights"]}
        self.assertEqual(set(flights_by_no), {"CA1353", "9C8851", "HO1227"})

        # Full-service flight: base fare + separate taxes + included 20kg baggage + verified refund policy
        ca = flights_by_no["CA1353"]
        self.assertEqual(ca["airline"], "Air China")
        self.assertEqual(ca["origin"], "PEK")
        self.assertEqual(ca["destination"], "SYX")
        self.assertEqual(ca["price"]["amount"], "1280.00")
        self.assertEqual(ca["price"]["currency"], "CNY")
        self.assertIs(ca["taxes_included"], False)
        self.assertEqual(ca["taxes_and_fees"], {"amount": "120.00", "currency": "CNY"})
        self.assertEqual(
            ca["checked_baggage"],
            {"included": True, "allowance": "20kg", "extra_fee": None},
        )
        self.assertEqual(
            ca["refund_change_policy"],
            {"status": "verified", "summary": "起飞前4小时外退票扣20%，改签扣10%加差价"},
        )

        # LCC flight: taxes included + no free checked baggage + explicit extra fee + verified policy
        lcc = flights_by_no["9C8851"]
        self.assertEqual(lcc["airline"], "Spring Airlines")
        self.assertEqual(lcc["price"]["amount"], "860.00")
        self.assertEqual(lcc["price"]["currency"], "CNY")
        self.assertIs(lcc["taxes_included"], True)
        self.assertEqual(lcc["taxes_and_fees"], {"amount": "120.00", "currency": "CNY"})
        self.assertEqual(
            lcc["checked_baggage"],
            {
                "included": False,
                "allowance": "0kg（无免费托运行李）",
                "extra_fee": {"amount": "180.00", "currency": "CNY"},
            },
        )
        self.assertEqual(
            lcc["refund_change_policy"],
            {"status": "verified", "summary": "特价票不可退改，仅退机建燃油费"},
        )

        # Visible text FLIGHT fallback line: taxes + baggage extracted, missing policy -> unverified
        ho = flights_by_no["HO1227"]
        self.assertEqual(ho["airline"], "Juneyao Airlines")
        self.assertEqual(ho["price"]["amount"], "1120.00")
        self.assertEqual(ho["price"]["currency"], "CNY")
        self.assertIs(ho["taxes_included"], False)
        self.assertEqual(ho["taxes_and_fees"], {"amount": "120.00", "currency": "CNY"})
        self.assertEqual(
            ho["checked_baggage"],
            {"included": True, "allowance": "20kg", "extra_fee": None},
        )
        self.assertEqual(
            ho["refund_change_policy"],
            {"status": "unverified", "summary": None},
        )

    def test_v1_hotel_and_flight_snapshots_remain_100_percent_backward_compatible(self) -> None:
        res_hotel = run_cli(
            [
                PY,
                "scripts/tripcom_scraper.py",
                "parse",
                "--input",
                str(TRIPCOM_FIXTURES / "sample_hotel.html"),
            ]
        )
        hotel_data = json.loads(res_hotel.stdout)
        self.assertFalse(hotel_data["blocked_page_detected"])
        self.assertEqual(hotel_data["flights"], [])
        hotel_names = {h["name"] for h in hotel_data["hotels"]}
        self.assertIn("Riverside Guilin Hotel", hotel_names)
        self.assertIn("Backup Yangshuo Inn", hotel_names)
        self.assertEqual(hotel_data["validation_errors"], [])

        res_flight = run_cli(
            [
                PY,
                "scripts/tripcom_scraper.py",
                "parse",
                "--input",
                str(TRIPCOM_FIXTURES / "sample_flight.html"),
                "--include-flights",
            ]
        )
        flight_data = json.loads(res_flight.stdout)
        self.assertFalse(flight_data["blocked_page_detected"])
        self.assertEqual(len(flight_data["flights"]), 1)
        f = flight_data["flights"][0]
        self.assertEqual(f["flight_no"], "MU1234")
        self.assertEqual(f["airline"], "Sample Airlines")
        self.assertEqual(f["origin"], "CAN")
        self.assertEqual(f["destination"], "KWL")
        self.assertEqual(f["depart_time"], "09:10")
        self.assertEqual(f["arrive_time"], "10:35")
        self.assertEqual(f["price"]["amount"], "680.00")
        self.assertEqual(f["price"]["currency"], "CNY")
        # Absent v2 fields cleanly default to unknown/unverified without fabricating values
        self.assertIsNone(f["taxes_included"])
        self.assertIsNone(f["taxes_and_fees"])
        self.assertEqual(
            f["checked_baggage"],
            {"included": None, "allowance": None, "extra_fee": None},
        )
        self.assertEqual(
            f["refund_change_policy"],
            {"status": "unverified", "summary": None},
        )
        self.assertEqual(flight_data["validation_errors"], [])

    def test_blocked_captcha_and_login_pages_stop_immediately_and_live_capture_stays_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)

            # 1. Chinese CAPTCHA/login page that ALSO embeds flight JSON must return zero records
            cn_blocked = tmpdir / "blocked_cn.html"
            cn_blocked.write_text(
                """<!doctype html>
<html>
<body>
  <h1>请完成滑动验证并登录后继续访问</h1>
  <script id="__NEXT_DATA__" type="application/json">
  {"flights": [{"flightNo": "CA1353", "airline": "Air China", "fare": {"amount": "1280.00", "currency": "CNY"}}]}
  </script>
</body>
</html>
""",
                encoding="utf-8",
            )
            res_cn = run_cli(
                [
                    PY,
                    "scripts/tripcom_scraper.py",
                    "parse",
                    "--input",
                    str(cn_blocked),
                    "--include-flights",
                ]
            )
            cn_data = json.loads(res_cn.stdout)
            self.assertTrue(cn_data["blocked_page_detected"])
            self.assertEqual(cn_data["flights"], [])
            self.assertEqual(cn_data["hotels"], [])
            self.assertTrue(any(w.get("code") == "blocked_page_detected" for w in cn_data["warnings"]))

            # 2. English CAPTCHA appearing after >10KB of inline CSS must still block parsing
            en_blocked = tmpdir / "blocked_en_large_head.html"
            padding_css = "/* css padding */\n" * 700  # >12KB
            en_blocked.write_text(
                f"""<!doctype html>
<html>
<head><style>{padding_css}</style></head>
<body>
  <div>Security check: Please complete the CAPTCHA verification to sign in.</div>
  <script type="application/json">
  {{"flights": [{{"flightNo": "MU5101", "airline": "China Eastern", "fare": {{"amount": "950.00", "currency": "CNY"}}}}]}}
  </script>
</body>
</html>
""",
                encoding="utf-8",
            )
            res_en = run_cli(
                [
                    PY,
                    "scripts/tripcom_scraper.py",
                    "parse",
                    "--input",
                    str(en_blocked),
                    "--include-flights",
                ]
            )
            en_data = json.loads(res_en.stdout)
            self.assertTrue(en_data["blocked_page_detected"])
            self.assertEqual(en_data["flights"], [])
            self.assertEqual(en_data["hotels"], [])
            self.assertTrue(any(w.get("code") == "blocked_page_detected" for w in en_data["warnings"]))

            # 3. Zero anti-bot bypass: capture-playwright must refuse live capture
            out_dummy = tmpdir / "dummy.html"
            res_no_confirm = run_cli(
                [
                    PY,
                    "scripts/tripcom_scraper.py",
                    "capture-playwright",
                    "--url",
                    "https://www.trip.com/flights/",
                    "--output",
                    str(out_dummy),
                ],
                check=False,
            )
            self.assertNotEqual(res_no_confirm.returncode, 0)

            res_confirm = run_cli(
                [
                    PY,
                    "scripts/tripcom_scraper.py",
                    "capture-playwright",
                    "--url",
                    "https://www.trip.com/flights/",
                    "--output",
                    str(out_dummy),
                    "--i-confirm-terms-and-manual-use",
                ],
                check=False,
            )
            self.assertNotEqual(res_confirm.returncode, 0)
            self.assertFalse(out_dummy.exists())

    def test_parse_flight_split_taxes_js_state_and_retrieved_at_override(self) -> None:
        retrieved_at = "2026-09-20T10:30:00Z"
        with tempfile.TemporaryDirectory() as tmp:
            snap = Path(tmp) / "js_state_flight.html"
            snap.write_text(
                """<!doctype html>
<html>
<body>
  <script>
    window.__INITIAL_STATE__ = {
      "searchResult": {
        "flights": [
          {
            "flightNo": "CZ6712",
            "carrier": "China Southern",
            "departureAirport": "CAN",
            "arrivalAirport": "SYX",
            "departTime": "11:05",
            "arriveTime": "12:45",
            "fare": {"amount": "740.00", "currency": "CNY"},
            "taxesIncluded": "不含税",
            "airportTax": "CNY 50.00",
            "fuelSurcharge": "CNY 70.00",
            "flightDetails": {
              "checkedBaggage": "不含托运行李，加购 CNY 150"
            },
            "refundPolicy": "起飞前2小时外退票扣30%",
            "changePolicy": "同舱改签扣15%加差价"
          }
        ]
      }
    };
  </script>
</body>
</html>
""",
                encoding="utf-8",
            )
            res = run_cli(
                [
                    PY,
                    "scripts/tripcom_scraper.py",
                    "parse",
                    "--input",
                    str(snap),
                    "--include-flights",
                    "--retrieved-at",
                    retrieved_at,
                ]
            )
            data = json.loads(res.stdout)

        self.assertEqual(data["generated_at"], retrieved_at)
        self.assertEqual(data["sources"][0]["captured_at"], retrieved_at)
        self.assertFalse(data["blocked_page_detected"])
        self.assertEqual(len(data["flights"]), 1)
        cz = data["flights"][0]
        self.assertEqual(cz["flight_no"], "CZ6712")
        self.assertIs(cz["taxes_included"], False)
        self.assertEqual(cz["taxes_and_fees"], {"amount": "120.00", "currency": "CNY"})
        self.assertEqual(cz["checked_baggage"]["included"], False)
        self.assertEqual(cz["checked_baggage"]["extra_fee"], {"amount": "150", "currency": "CNY"})
        self.assertEqual(cz["refund_change_policy"]["status"], "verified")
        self.assertIn("退票：起飞前2小时外退票扣30%", cz["refund_change_policy"]["summary"])
        self.assertIn("改签：同舱改签扣15%加差价", cz["refund_change_policy"]["summary"])

    def test_blocked_re_does_not_false_block_verification_status_navbar_login_or_fare_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            benign = tmpdir / "benign_flight_with_navbar_and_verification_status.html"
            benign.write_text(
                """<!doctype html>
<html>
<body>
  <header><nav><a href="/login">登录</a> | <a href="/en/signin">Sign in</a></nav></header>
  <main>
    <p>温馨提示：特价机票退改需验证身份证原件，出票前请核对乘机人信息。</p>
  </main>
  <script id="__NEXT_DATA__" type="application/json">
  {
    "flights": [
      {
        "flightNo": "CA1353",
        "airline": "Air China",
        "departureAirport": "PEK",
        "arrivalAirport": "SYX",
        "fare": {"amount": "1280.00", "currency": "CNY"},
        "taxesIncluded": true,
        "refundChangePolicy": {
          "verificationStatus": "verified",
          "summary": "退改需验证身份证，起飞前4小时外退票扣20%"
        }
      }
    ]
  }
  </script>
</body>
</html>
""",
                encoding="utf-8",
            )
            res = run_cli(
                [
                    PY,
                    "scripts/tripcom_scraper.py",
                    "parse",
                    "--input",
                    str(benign),
                    "--include-flights",
                ]
            )
            data = json.loads(res.stdout)
            self.assertFalse(data["blocked_page_detected"])
            self.assertEqual(data["warnings"], [])
            self.assertEqual(len(data["flights"]), 1)
            self.assertEqual(data["flights"][0]["flight_no"], "CA1353")
            self.assertEqual(data["flights"][0]["refund_change_policy"]["status"], "verified")

            # Real login-wall interstitial still blocks cleanly
            login_wall = tmpdir / "login_wall.html"
            login_wall.write_text(
                "<!doctype html><html><body><h2>请先登录后查看完整报价</h2></body></html>",
                encoding="utf-8",
            )
            res_wall = run_cli(
                [
                    PY,
                    "scripts/tripcom_scraper.py",
                    "parse",
                    "--input",
                    str(login_wall),
                    "--include-flights",
                ]
            )
            wall_data = json.loads(res_wall.stdout)
            self.assertTrue(wall_data["blocked_page_detected"])
            self.assertEqual(wall_data["flights"], [])





