"""Offline CLI and contract tests for scripts/overseas_transit.py (Issue #25, M2)."""

from __future__ import annotations

import http.server
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path

from tests.helpers import FIXTURES_DIR, PY, run_cli
from cost_compare import compare as compare_costs  # noqa: E402
from provider_registry import check_provider, provider_attribution_matches  # noqa: E402
from trip_bundle_v2 import parse_iso_to_utc  # noqa: E402

MILESTONE = "m2"

TRANSIT_FIXTURES = FIXTURES_DIR / "v2" / "overseas_transit"
TRANSITOUS_ATTRIBUTION = "Routing by Transitous / MOTIS (public GTFS feeds)"


class TestOverseasTransitTransitousAndGovernance(unittest.TestCase):
    def test_transitous_offline_produces_schedule_only_tickets_and_attribution(self) -> None:
        retrieved_at = "2026-10-01T08:00:00+02:00"
        res = run_cli(
            [
                PY,
                "scripts/overseas_transit.py",
                "--provider",
                "transitous",
                "--input",
                str(TRANSIT_FIXTURES / "transitous_zurich_bern.json"),
                "--origin-name-zh",
                "苏黎世中央车站",
                "--destination-name-zh",
                "伯尔尼车站",
                "--origin-jurisdiction",
                "CH",
                "--destination-jurisdiction",
                "CH",
                "--origin-tz",
                "Europe/Zurich",
                "--destination-tz",
                "Europe/Zurich",
                "--retrieved-at",
                retrieved_at,
                "--pretty",
            ]
        )
        data = json.loads(res.stdout)

        self.assertEqual(data["provider_id"], "transitous")
        self.assertEqual(data["travel_region"], "overseas")
        self.assertEqual(data["retrieved_at"], retrieved_at)
        self.assertEqual(len(data["tickets"]), 2)

        first = data["tickets"][0]
        self.assertEqual(first["transport_type"], "rail")
        self.assertEqual(first["provider_id"], "transitous")
        self.assertEqual(first["carrier"], "SBB CFF FFS")
        self.assertEqual(first["service_no"], "IC 1")
        self.assertEqual(first["origin_hub"]["name_zh"], "苏黎世中央车站")
        self.assertEqual(first["origin_hub"]["local_name"], "Zürich HB")
        self.assertEqual(first["origin_hub"]["jurisdiction"], "CH")
        self.assertEqual(first["origin_hub"]["timezone"], "Europe/Zurich")
        self.assertAlmostEqual(first["origin_hub"]["coords"]["lat"], 47.3779, places=4)
        self.assertAlmostEqual(first["origin_hub"]["coords"]["lon"], 8.5402, places=4)
        self.assertEqual(first["destination_hub"]["name_zh"], "伯尔尼车站")
        self.assertEqual(first["destination_hub"]["local_name"], "Bern")
        self.assertEqual(first["destination_hub"]["jurisdiction"], "CH")
        self.assertEqual(first["destination_hub"]["timezone"], "Europe/Zurich")
        self.assertEqual(first["depart_at"], "2026-10-01T08:02:00+02:00")
        self.assertEqual(first["arrive_at"], "2026-10-01T08:59:00+02:00")
        self.assertGreater(parse_iso_to_utc(first["arrive_at"]), parse_iso_to_utc(first["depart_at"]))
        self.assertEqual(first["duration_min"], 57)
        self.assertEqual(first["transfers"], 0)
        self.assertEqual(first["fare_status"], "unavailable_schedule_only")
        self.assertIsNone(first["fare"])
        self.assertEqual(first["booking_url"], "https://www.sbb.ch/")

        second = data["tickets"][1]
        self.assertEqual(second["transfers"], 1)
        self.assertEqual(second["duration_min"], 70)
        self.assertEqual(second["service_no"], "IR 16 / IC 6")
        self.assertEqual(second["fare_status"], "unavailable_schedule_only")
        self.assertIsNone(second["fare"])

        self.assertEqual(len(data["sources"]), 1)
        source = data["sources"][0]
        self.assertEqual(first["source_id"], source["id"])
        self.assertEqual(source["provider_id"], "transitous")
        self.assertEqual(source["retrieved_at"], retrieved_at)
        self.assertEqual(source["attribution"], TRANSITOUS_ATTRIBUTION)
        self.assertTrue(provider_attribution_matches("transitous", source["attribution"]))
        self.assertTrue(check_provider(source["provider_id"], region="overseas", capability="rail")["allowed"])

    def test_blacklisted_providers_and_urls_are_rejected(self) -> None:
        for bad_provider in ("v6.db.transport.rest", "db-vendo-client", "db_transport_rest", "amadeus"):
            res = run_cli(
                [
                    PY,
                    "scripts/overseas_transit.py",
                    "--provider",
                    bad_provider,
                    "--input",
                    str(TRANSIT_FIXTURES / "transitous_zurich_bern.json"),
                ],
                check=False,
            )
            self.assertNotEqual(res.returncode, 0, msg=f"expected rejection for {bad_provider}")
            self.assertIn("blacklist", res.stderr.lower())

        res_url = run_cli(
            [
                PY,
                "scripts/overseas_transit.py",
                "--provider",
                "transitous",
                "--base-url",
                "https://v6.db.transport.rest/journeys",
                "--input",
                str(TRANSIT_FIXTURES / "transitous_zurich_bern.json"),
            ],
            check=False,
        )
        self.assertNotEqual(res_url.returncode, 0)
        self.assertIn("blacklist", res_url.stderr.lower())


class TestOverseasTransitHKMTR(unittest.TestCase):
    def test_hk_mtr_airport_express_offline_schedule_and_csv_exact_fare(self) -> None:
        retrieved_at = "2026-10-01T10:00:00+08:00"
        res = run_cli(
            [
                PY,
                "scripts/overseas_transit.py",
                "--provider",
                "hk_mtr",
                "--line",
                "AEL",
                "--origin",
                "HOK",
                "--destination",
                "AIR",
                "--input",
                str(TRANSIT_FIXTURES / "hk_mtr_ael_hok.json"),
                "--fare-input",
                str(TRANSIT_FIXTURES / "hk_mtr_airport_express_fares.csv"),
                "--retrieved-at",
                retrieved_at,
                "--pretty",
            ]
        )
        data = json.loads(res.stdout)

        self.assertEqual(data["provider_id"], "hk_mtr")
        self.assertEqual(data["travel_region"], "overseas")
        self.assertEqual(len(data["tickets"]), 2)

        tkt = data["tickets"][0]
        self.assertEqual(tkt["transport_type"], "rail")
        self.assertEqual(tkt["provider_id"], "hk_mtr")
        self.assertEqual(tkt["origin_hub"]["name_zh"], "香港站")
        self.assertEqual(tkt["origin_hub"]["local_name"], "Hong Kong")
        self.assertEqual(tkt["origin_hub"]["jurisdiction"], "HK")
        self.assertEqual(tkt["origin_hub"]["timezone"], "Asia/Hong_Kong")
        self.assertEqual(tkt["origin_hub"]["code"], "HOK")
        self.assertEqual(tkt["destination_hub"]["name_zh"], "机场站")
        self.assertEqual(tkt["destination_hub"]["local_name"], "Airport")
        self.assertEqual(tkt["destination_hub"]["jurisdiction"], "HK")
        self.assertEqual(tkt["destination_hub"]["timezone"], "Asia/Hong_Kong")
        self.assertEqual(tkt["destination_hub"]["code"], "AIR")
        self.assertEqual(tkt["depart_at"], "2026-10-01T10:10:00+08:00")
        self.assertEqual(tkt["arrive_at"], "2026-10-01T10:34:00+08:00")
        self.assertEqual(tkt["duration_min"], 24)
        self.assertEqual(tkt["fare_status"], "exact")
        self.assertEqual(tkt["fare"], {"amount": "110.00", "currency": "HKD"})
        self.assertEqual(tkt["booking_url"], "https://www.mtr.com.hk/")

        self.assertGreaterEqual(len(data["sources"]), 2)
        self.assertTrue(all(src["provider_id"] == "hk_mtr" for src in data["sources"]))
        self.assertTrue(all(check_provider(src["provider_id"], region="overseas", capability="rail")["allowed"] for src in data["sources"]))

    def test_hk_mtr_heavy_rail_octopus_vs_single_and_missing_fare_degradation(self) -> None:
        retrieved_at = "2026-10-01T14:00:00+08:00"
        res_oct = run_cli(
            [
                PY,
                "scripts/overseas_transit.py",
                "--provider",
                "hk_mtr",
                "--line",
                "ISL",
                "--origin",
                "CEN",
                "--destination",
                "ADM",
                "--direction",
                "UP",
                "--fare-type",
                "octopus",
                "--input",
                str(TRANSIT_FIXTURES / "hk_mtr_isl_cen.json"),
                "--fare-input",
                str(TRANSIT_FIXTURES / "hk_mtr_lines_fares.csv"),
                "--retrieved-at",
                retrieved_at,
            ]
        )
        oct_data = json.loads(res_oct.stdout)
        self.assertEqual(oct_data["tickets"][0]["fare_status"], "exact")
        self.assertEqual(oct_data["tickets"][0]["fare"], {"amount": "4.90", "currency": "HKD"})
        self.assertEqual(oct_data["tickets"][0]["depart_at"], "2026-10-01T14:03:00+08:00")
        self.assertEqual(oct_data["tickets"][0]["arrive_at"], "2026-10-01T14:05:00+08:00")
        self.assertEqual(oct_data["tickets"][0]["duration_min"], 2)

        res_single = run_cli(
            [
                PY,
                "scripts/overseas_transit.py",
                "--provider",
                "hk_mtr",
                "--line",
                "ISL",
                "--origin",
                "CEN",
                "--destination",
                "ADM",
                "--direction",
                "UP",
                "--fare-type",
                "single",
                "--input",
                str(TRANSIT_FIXTURES / "hk_mtr_isl_cen.json"),
                "--fare-input",
                str(TRANSIT_FIXTURES / "hk_mtr_lines_fares.csv"),
                "--retrieved-at",
                retrieved_at,
            ]
        )
        single_data = json.loads(res_single.stdout)
        self.assertEqual(single_data["tickets"][0]["fare_status"], "exact")
        self.assertEqual(single_data["tickets"][0]["fare"], {"amount": "5.00", "currency": "HKD"})

        # Without fare CSV, must honestly degrade to unavailable_schedule_only (never 0 HKD!)
        res_no_fare = run_cli(
            [
                PY,
                "scripts/overseas_transit.py",
                "--provider",
                "hk_mtr",
                "--line",
                "ISL",
                "--origin",
                "CEN",
                "--destination",
                "ADM",
                "--direction",
                "UP",
                "--input",
                str(TRANSIT_FIXTURES / "hk_mtr_isl_cen.json"),
                "--retrieved-at",
                retrieved_at,
            ]
        )
        no_fare_data = json.loads(res_no_fare.stdout)
        self.assertEqual(no_fare_data["tickets"][0]["fare_status"], "unavailable_schedule_only")
        self.assertIsNone(no_fare_data["tickets"][0]["fare"])
        self.assertTrue(no_fare_data["warnings"])


class TestOverseasTransitSwissAndReferenceRange(unittest.TestCase):
    def test_swiss_opendata_offline_normalizes_offset_duration_and_schedule_only(self) -> None:
        retrieved_at = "2026-10-01T07:30:00+02:00"
        res = run_cli(
            [
                PY,
                "scripts/overseas_transit.py",
                "--provider",
                "transport.opendata.ch",
                "--input",
                str(TRANSIT_FIXTURES / "swiss_zurich_geneva.json"),
                "--origin-name-zh",
                "苏黎世中央车站",
                "--destination-name-zh",
                "日内瓦车站",
                "--retrieved-at",
                retrieved_at,
                "--pretty",
            ]
        )
        data = json.loads(res.stdout)

        self.assertEqual(data["provider_id"], "swiss_opendata_transport")
        self.assertEqual(data["travel_region"], "overseas")
        self.assertEqual(len(data["tickets"]), 2)

        first = data["tickets"][0]
        self.assertEqual(first["transport_type"], "rail")
        self.assertEqual(first["provider_id"], "swiss_opendata_transport")
        self.assertEqual(first["service_no"], "IC 1")
        self.assertEqual(first["carrier"], "SBB")
        self.assertEqual(first["origin_hub"]["name_zh"], "苏黎世中央车站")
        self.assertEqual(first["origin_hub"]["local_name"], "Zürich HB")
        self.assertEqual(first["origin_hub"]["jurisdiction"], "CH")
        self.assertEqual(first["origin_hub"]["timezone"], "Europe/Zurich")
        self.assertAlmostEqual(first["origin_hub"]["coords"]["lat"], 47.377847, places=4)
        self.assertAlmostEqual(first["origin_hub"]["coords"]["lon"], 8.540192, places=4)
        self.assertEqual(first["destination_hub"]["name_zh"], "日内瓦车站")
        self.assertEqual(first["destination_hub"]["local_name"], "Genève")
        self.assertEqual(first["destination_hub"]["jurisdiction"], "CH")
        self.assertEqual(first["destination_hub"]["timezone"], "Europe/Zurich")
        self.assertEqual(first["depart_at"], "2026-10-01T08:02:00+02:00")
        self.assertEqual(first["arrive_at"], "2026-10-01T10:55:00+02:00")
        self.assertGreater(parse_iso_to_utc(first["arrive_at"]), parse_iso_to_utc(first["depart_at"]))
        self.assertEqual(first["duration_min"], 173)
        self.assertEqual(first["transfers"], 0)
        self.assertEqual(first["fare_status"], "unavailable_schedule_only")
        self.assertIsNone(first["fare"])
        self.assertEqual(first["booking_url"], "https://www.sbb.ch/")

        source = data["sources"][0]
        self.assertEqual(source["provider_id"], "swiss_opendata_transport")
        self.assertEqual(source["retrieved_at"], retrieved_at)
        self.assertTrue(check_provider(source["provider_id"], region="overseas", capability="rail")["allowed"])

    def test_reference_range_upgrades_schedule_only_and_rejects_invalid_bounds(self) -> None:
        retrieved_at = "2026-10-01T07:30:00+02:00"
        res = run_cli(
            [
                PY,
                "scripts/overseas_transit.py",
                "--provider",
                "swiss_opendata_transport",
                "--input",
                str(TRANSIT_FIXTURES / "swiss_zurich_geneva.json"),
                "--reference-fare-min",
                "52.00",
                "--reference-fare-max",
                "92.00",
                "--reference-currency",
                "CHF",
                "--booking-url",
                "https://www.sbb.ch/en",
                "--retrieved-at",
                retrieved_at,
            ]
        )
        data = json.loads(res.stdout)
        tkt = data["tickets"][0]
        self.assertEqual(tkt["fare_status"], "reference_range")
        self.assertIsNone(tkt["fare"])
        self.assertEqual(tkt["fare_range"], {"min": "52.00", "max": "92.00", "currency": "CHF"})
        self.assertEqual(tkt["booking_url"], "https://www.sbb.ch/en")

        # Partial or inverted range bounds must fail cleanly
        res_bad = run_cli(
            [
                PY,
                "scripts/overseas_transit.py",
                "--provider",
                "swiss_opendata_transport",
                "--input",
                str(TRANSIT_FIXTURES / "swiss_zurich_geneva.json"),
                "--reference-fare-min",
                "100",
                "--reference-fare-max",
                "50",
                "--reference-currency",
                "CHF",
            ],
            check=False,
        )
        self.assertNotEqual(res_bad.returncode, 0)
        self.assertIn("reference-fare", res_bad.stderr.lower())

        res_partial = run_cli(
            [
                PY,
                "scripts/overseas_transit.py",
                "--provider",
                "swiss_opendata_transport",
                "--input",
                str(TRANSIT_FIXTURES / "swiss_zurich_geneva.json"),
                "--reference-fare-min",
                "50",
            ],
            check=False,
        )
        self.assertNotEqual(res_partial.returncode, 0)
        self.assertIn("reference-fare", res_partial.stderr.lower())


class TestOverseasTransitTDX(unittest.TestCase):
    def test_tdx_thsr_offline_timetable_and_fare_without_credentials(self) -> None:
        retrieved_at = "2026-10-01T07:00:00+08:00"
        clean_env = {k: v for k, v in os.environ.items() if k not in ("TDX_CLIENT_ID", "TDX_CLIENT_SECRET")}
        res = run_cli(
            [
                PY,
                "scripts/overseas_transit.py",
                "--provider",
                "tdx_taiwan",
                "--tdx-system",
                "thsr",
                "--input",
                str(TRANSIT_FIXTURES / "tdx_thsr_taipei_zuoying_timetable.json"),
                "--fare-input",
                str(TRANSIT_FIXTURES / "tdx_thsr_taipei_zuoying_fare.json"),
                "--retrieved-at",
                retrieved_at,
                "--pretty",
            ],
            env=clean_env,
        )
        data = json.loads(res.stdout)

        self.assertEqual(data["provider_id"], "tdx_taiwan")
        self.assertEqual(data["travel_region"], "overseas")
        self.assertEqual(len(data["tickets"]), 2)

        first = data["tickets"][0]
        self.assertEqual(first["transport_type"], "rail")
        self.assertEqual(first["provider_id"], "tdx_taiwan")
        self.assertEqual(first["service_no"], "THSR 0615")
        self.assertEqual(first["origin_hub"]["name_zh"], "台北")
        self.assertEqual(first["origin_hub"]["local_name"], "Taipei")
        self.assertEqual(first["origin_hub"]["jurisdiction"], "TW")
        self.assertEqual(first["origin_hub"]["timezone"], "Asia/Taipei")
        self.assertEqual(first["origin_hub"]["code"], "1000")
        self.assertEqual(first["destination_hub"]["name_zh"], "左營")
        self.assertEqual(first["destination_hub"]["local_name"], "Zuoying")
        self.assertEqual(first["destination_hub"]["code"], "1070")
        self.assertEqual(first["depart_at"], "2026-10-01T08:11:00+08:00")
        self.assertEqual(first["arrive_at"], "2026-10-01T10:15:00+08:00")
        self.assertEqual(first["duration_min"], 124)
        self.assertEqual(first["fare_status"], "exact")
        self.assertEqual(first["fare"], {"amount": "1490", "currency": "TWD"})
        self.assertEqual(first["booking_url"], "https://www.thsrc.com.tw/")

        # Business cabin selector
        res_biz = run_cli(
            [
                PY,
                "scripts/overseas_transit.py",
                "--provider",
                "tdx_taiwan",
                "--tdx-system",
                "thsr",
                "--cabin-class",
                "business",
                "--input",
                str(TRANSIT_FIXTURES / "tdx_thsr_taipei_zuoying_timetable.json"),
                "--fare-input",
                str(TRANSIT_FIXTURES / "tdx_thsr_taipei_zuoying_fare.json"),
                "--retrieved-at",
                retrieved_at,
            ],
            env=clean_env,
        )
        biz_data = json.loads(res_biz.stdout)
        self.assertEqual(biz_data["tickets"][0]["fare"], {"amount": "2440", "currency": "TWD"})
        self.assertTrue(all(check_provider(s["provider_id"], region="overseas", capability="rail")["allowed"] for s in data["sources"]))

    def test_tdx_tra_v3_overnight_rollover_and_exact_fare(self) -> None:
        retrieved_at = "2026-10-01T12:00:00+08:00"
        res = run_cli(
            [
                PY,
                "scripts/overseas_transit.py",
                "--provider",
                "tdx",
                "--tdx-system",
                "tra",
                "--input",
                str(TRANSIT_FIXTURES / "tdx_tra_taipei_kaohsiung.json"),
                "--retrieved-at",
                retrieved_at,
            ]
        )
        data = json.loads(res.stdout)
        tkt = data["tickets"][0]
        self.assertEqual(tkt["service_no"], "TRA 149")
        self.assertEqual(tkt["depart_at"], "2026-10-01T21:30:00+08:00")
        self.assertEqual(tkt["arrive_at"], "2026-10-02T01:20:00+08:00")
        self.assertEqual(tkt["duration_min"], 230)
        self.assertEqual(tkt["fare_status"], "exact")
        self.assertEqual(tkt["fare"], {"amount": "843", "currency": "TWD"})
        self.assertEqual(tkt["booking_url"], "https://www.railway.gov.tw/")

    def test_tdx_live_missing_credentials_reports_guidance_without_secret_leak(self) -> None:
        secret_canary = "tdx-secret-canary-987654321"
        partial_env = {k: v for k, v in os.environ.items() if k not in ("TDX_CLIENT_ID", "TDX_CLIENT_SECRET")}
        partial_env["TDX_CLIENT_SECRET"] = secret_canary

        res = run_cli(
            [
                PY,
                "scripts/overseas_transit.py",
                "--provider",
                "tdx_taiwan",
                "--origin",
                "1000",
                "--destination",
                "1070",
                "--date",
                "2026-10-01",
            ],
            env=partial_env,
            check=False,
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("TDX_CLIENT_ID", res.stderr)
        self.assertIn("TDX_CLIENT_SECRET", res.stderr)
        self.assertNotIn(secret_canary, res.stdout)
        self.assertNotIn(secret_canary, res.stderr)

    def test_tdx_live_oauth2_loopback_caches_token_and_redacts_secrets(self) -> None:
        tt_bytes = (TRANSIT_FIXTURES / "tdx_thsr_taipei_zuoying_timetable.json").read_bytes()
        fare_bytes = (TRANSIT_FIXTURES / "tdx_thsr_taipei_zuoying_fare.json").read_bytes()
        token_canary = "bearer-token-canary-xyz123"
        secret_canary = "client-secret-canary-abc789"
        counts = {"token": 0, "timetable": 0, "fare": 0}
        seen_auth: list[str] = []

        class _TDXHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                counts["token"] += 1
                body = json.dumps({"access_token": token_canary, "expires_in": 86400}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                seen_auth.append(str(self.headers.get("Authorization") or ""))
                if "ODFare" in self.path:
                    counts["fare"] += 1
                    payload = fare_bytes
                else:
                    counts["timetable"] += 1
                    payload = tt_bytes
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(payload)

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _TDXHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                env = os.environ.copy()
                env["TDX_CLIENT_ID"] = "tdx-demo-client"
                env["TDX_CLIENT_SECRET"] = secret_canary
                cmd = [
                    PY,
                    "scripts/overseas_transit.py",
                    "--provider",
                    "tdx_taiwan",
                    "--tdx-system",
                    "thsr",
                    "--origin",
                    "1000",
                    "--destination",
                    "1070",
                    "--date",
                    "2026-10-01",
                    "--token-url",
                    f"http://127.0.0.1:{port}/token",
                    "--base-url",
                    f"http://127.0.0.1:{port}/api/basic",
                    "--token-cache-dir",
                    tmp,
                    "--retrieved-at",
                    "2026-10-01T07:00:00+08:00",
                ]
                res1 = run_cli(cmd, env=env)
                res2 = run_cli(cmd, env=env)
        finally:
            server.shutdown()
            server.server_close()

        self.assertEqual(counts["token"], 1)
        self.assertEqual(counts["timetable"], 2)
        self.assertEqual(counts["fare"], 2)
        self.assertTrue(all(h == f"Bearer {token_canary}" for h in seen_auth))
        for res in (res1, res2):
            self.assertNotIn(secret_canary, res.stdout)
            self.assertNotIn(secret_canary, res.stderr)
            self.assertNotIn(token_canary, res.stdout)
            self.assertNotIn(token_canary, res.stderr)
            parsed = json.loads(res.stdout)
            self.assertEqual(parsed["tickets"][0]["fare"], {"amount": "1490", "currency": "TWD"})
            self.assertEqual(parsed["tickets"][0]["fare_status"], "exact")


class TestOverseasTransitGoogleRoutes(unittest.TestCase):
    def test_google_transit_offline_with_and_without_transit_fare(self) -> None:
        retrieved_at = "2026-10-01T08:00:00+09:00"
        clean_env = {k: v for k, v in os.environ.items() if k != "GOOGLE_MAPS_API_KEY"}

        res_fare = run_cli(
            [
                PY,
                "scripts/overseas_transit.py",
                "--provider",
                "google_transit",
                "--input",
                str(TRANSIT_FIXTURES / "google_transit_tokyo_kyoto_with_fare.json"),
                "--origin-name-zh",
                "东京站",
                "--destination-name-zh",
                "京都站",
                "--origin-jurisdiction",
                "JP",
                "--destination-jurisdiction",
                "JP",
                "--retrieved-at",
                retrieved_at,
                "--pretty",
            ],
            env=clean_env,
        )
        data_fare = json.loads(res_fare.stdout)
        self.assertEqual(data_fare["provider_id"], "google_maps")
        tkt = data_fare["tickets"][0]
        self.assertEqual(tkt["transport_type"], "rail")
        self.assertEqual(tkt["provider_id"], "google_maps")
        self.assertEqual(tkt["carrier"], "JR Central")
        self.assertEqual(tkt["service_no"], "Nozomi 21")
        self.assertEqual(tkt["origin_hub"]["name_zh"], "东京站")
        self.assertEqual(tkt["origin_hub"]["local_name"], "Tokyo Station")
        self.assertEqual(tkt["origin_hub"]["jurisdiction"], "JP")
        self.assertEqual(tkt["origin_hub"]["timezone"], "Asia/Tokyo")
        self.assertEqual(tkt["depart_at"], "2026-10-01T09:00:00+09:00")
        self.assertEqual(tkt["arrive_at"], "2026-10-01T11:15:00+09:00")
        self.assertEqual(tkt["duration_min"], 135)
        self.assertEqual(tkt["fare_status"], "exact")
        self.assertEqual(tkt["fare"], {"amount": "14720", "currency": "JPY"})
        self.assertEqual(tkt["booking_url"], "https://smart-ex.jp/")

        src = data_fare["sources"][0]
        self.assertEqual(src["provider_id"], "google_maps")
        self.assertEqual(src["attribution"], "Map data © Google")
        self.assertTrue(provider_attribution_matches("google_maps", src["attribution"]))
        self.assertTrue(check_provider(src["provider_id"], region="overseas", capability="transit")["allowed"])
        self.assertTrue(check_provider(src["provider_id"], region="overseas", capability="rail")["allowed"])

        # Without transitFare (Eurostar Paris -> London across timezones)
        res_nofare = run_cli(
            [
                PY,
                "scripts/overseas_transit.py",
                "--provider",
                "google_maps",
                "--input",
                str(TRANSIT_FIXTURES / "google_transit_paris_london_no_fare.json"),
                "--origin-name-zh",
                "巴黎北站",
                "--destination-name-zh",
                "伦敦圣潘克拉斯站",
                "--origin-jurisdiction",
                "FR",
                "--destination-jurisdiction",
                "GB",
                "--retrieved-at",
                "2026-10-01T08:00:00+02:00",
            ],
            env=clean_env,
        )
        data_nofare = json.loads(res_nofare.stdout)
        es_tkt = data_nofare["tickets"][0]
        self.assertEqual(es_tkt["transport_type"], "rail")
        self.assertEqual(es_tkt["depart_at"], "2026-10-01T09:13:00+02:00")
        self.assertEqual(es_tkt["arrive_at"], "2026-10-01T10:30:00+01:00")
        self.assertEqual(es_tkt["duration_min"], 137)
        self.assertEqual(es_tkt["fare_status"], "unavailable_schedule_only")
        self.assertIsNone(es_tkt["fare"])
        self.assertEqual(es_tkt["booking_url"], "https://www.eurostar.com/")

    def test_google_transit_missing_key_and_live_header_redaction(self) -> None:
        clean_env = {k: v for k, v in os.environ.items() if k != "GOOGLE_MAPS_API_KEY"}
        res_missing = run_cli(
            [
                PY,
                "scripts/overseas_transit.py",
                "--provider",
                "google_maps",
                "--origin",
                "Tokyo Station",
                "--destination",
                "Kyoto Station",
            ],
            env=clean_env,
            check=False,
        )
        self.assertNotEqual(res_missing.returncode, 0)
        self.assertIn("GOOGLE_MAPS_API_KEY", res_missing.stderr)

        # Live loopback verifies key sent in X-Goog-Api-Key header only and never leaked
        key_canary = "AIzaSy-test-secret-canary-445566"
        fixture_bytes = (TRANSIT_FIXTURES / "google_transit_tokyo_kyoto_with_fare.json").read_bytes()
        seen: dict[str, str] = {}

        class _GoogleHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                seen["api_key"] = str(self.headers.get("X-Goog-Api-Key") or "")
                seen["field_mask"] = str(self.headers.get("X-Goog-FieldMask") or "")
                seen["path"] = self.path
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(fixture_bytes)

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _GoogleHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            live_env = dict(clean_env)
            live_env["GOOGLE_MAPS_API_KEY"] = key_canary
            res_live = run_cli(
                [
                    PY,
                    "scripts/overseas_transit.py",
                    "--provider",
                    "google_maps",
                    "--origin",
                    "Tokyo Station",
                    "--destination",
                    "Kyoto Station",
                    "--origin-jurisdiction",
                    "JP",
                    "--destination-jurisdiction",
                    "JP",
                    "--base-url",
                    f"http://127.0.0.1:{port}/directions/v2:computeRoutes",
                    "--retrieved-at",
                    "2026-10-01T08:00:00+09:00",
                ],
                env=live_env,
            )
        finally:
            server.shutdown()
            server.server_close()

        self.assertEqual(seen["api_key"], key_canary)
        self.assertIn("transitFare", seen["field_mask"])
        self.assertNotIn(key_canary, seen["path"])
        self.assertNotIn(key_canary, res_live.stdout)
        self.assertNotIn(key_canary, res_live.stderr)
        live_data = json.loads(res_live.stdout)
        self.assertEqual(live_data["tickets"][0]["fare"], {"amount": "14720", "currency": "JPY"})

    def test_google_transit_vehicle_classification_distinguishes_rail_metro_bus_ferry(self) -> None:
        import overseas_transit as ot

        def _steps(*vtypes: str) -> list[dict[str, object]]:
            return [{"transitDetails": {"transitLine": {"vehicle": {"type": vt}}}} for vt in vtypes]

        for vt in ("HIGH_SPEED_TRAIN", "HEAVY_RAIL", "RAIL", "LONG_DISTANCE_TRAIN", "COMMUTER_TRAIN"):
            with self.subTest(vehicle_type=vt):
                self.assertEqual(ot._classify_google_transit_type(_steps(vt)), "rail")
        for vt in ("SUBWAY", "METRO_RAIL", "TRAM"):
            with self.subTest(vehicle_type=vt):
                self.assertEqual(ot._classify_google_transit_type(_steps(vt)), "public_transit")
        self.assertEqual(ot._classify_google_transit_type(_steps("BUS", "INTERCITY_BUS")), "coach")
        self.assertEqual(ot._classify_google_transit_type(_steps("FERRY")), "ferry")
        # Mixed rail + subway classifies as rail
        self.assertEqual(ot._classify_google_transit_type(_steps("SUBWAY", "HIGH_SPEED_TRAIN")), "rail")

    def test_transitous_and_google_transit_synthesize_departure_time_from_date_and_time(self) -> None:
        transitous_bytes = (TRANSIT_FIXTURES / "transitous_zurich_bern.json").read_bytes()
        google_bytes = (TRANSIT_FIXTURES / "google_transit_tokyo_kyoto_with_fare.json").read_bytes()
        captured: dict[str, object] = {}

        class _TimeCaptureHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:
                captured["transitous_path"] = self.path
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(transitous_bytes)

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                captured["google_body"] = json.loads(self.rfile.read(length).decode("utf-8"))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(google_bytes)

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _TimeCaptureHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            # 1. Transitous with --date and --time (no --departure-time)
            run_cli(
                [
                    PY,
                    "scripts/overseas_transit.py",
                    "--provider",
                    "transitous",
                    "--origin",
                    "47.3779,8.5402",
                    "--destination",
                    "46.9488,7.4391",
                    "--date",
                    "2026-10-02",
                    "--time",
                    "08:00",
                    "--origin-jurisdiction",
                    "CH",
                    "--base-url",
                    f"http://127.0.0.1:{port}/api/v1/plan",
                    "--retrieved-at",
                    "2026-10-01T08:00:00+02:00",
                ]
            )
            self.assertIn("time=2026-10-02T08%3A00%3A00%2B02%3A00", str(captured.get("transitous_path", "")))

            # 2. Transitous with --date/--time without jurisdiction -> UTC Z
            run_cli(
                [
                    PY,
                    "scripts/overseas_transit.py",
                    "--provider",
                    "transitous",
                    "--origin",
                    "47.3779,8.5402",
                    "--destination",
                    "46.9488,7.4391",
                    "--date",
                    "2026-10-02",
                    "--time",
                    "08:00",
                    "--base-url",
                    f"http://127.0.0.1:{port}/api/v1/plan",
                    "--retrieved-at",
                    "2026-10-01T08:00:00Z",
                ]
            )
            self.assertIn("time=2026-10-02T08%3A00%3A00Z", str(captured.get("transitous_path", "")))

            # 3. Google Routes TRANSIT with --date and --time (no --departure-time)
            live_env = dict(os.environ)
            live_env["GOOGLE_MAPS_API_KEY"] = "test-google-key-synth-123"
            run_cli(
                [
                    PY,
                    "scripts/overseas_transit.py",
                    "--provider",
                    "google_maps",
                    "--origin",
                    "Tokyo Station",
                    "--destination",
                    "Kyoto Station",
                    "--origin-jurisdiction",
                    "JP",
                    "--destination-jurisdiction",
                    "JP",
                    "--date",
                    "2026-10-02",
                    "--time",
                    "09:15",
                    "--base-url",
                    f"http://127.0.0.1:{port}/directions/v2:computeRoutes",
                    "--retrieved-at",
                    "2026-10-01T08:00:00+09:00",
                ],
                env=live_env,
            )
            gbody = captured.get("google_body")
            self.assertIsInstance(gbody, dict)
            self.assertEqual(gbody["departureTime"], "2026-10-02T09:15:00+09:00")
        finally:
            server.shutdown()
            server.server_close()


class TestOverseasTransitCostCompareIntegrationAndErrors(unittest.TestCase):
    def test_emitted_tickets_drive_cost_compare_complete_estimated_and_incomplete_states(self) -> None:
        # 1. Exact HK MTR ticket -> complete
        mtr_out = json.loads(
            run_cli(
                [
                    PY,
                    "scripts/overseas_transit.py",
                    "--provider",
                    "hk_mtr",
                    "--line",
                    "AEL",
                    "--origin",
                    "HOK",
                    "--destination",
                    "AIR",
                    "--input",
                    str(TRANSIT_FIXTURES / "hk_mtr_ael_hok.json"),
                    "--fare-input",
                    str(TRANSIT_FIXTURES / "hk_mtr_airport_express_fares.csv"),
                    "--retrieved-at",
                    "2026-10-01T10:00:00+08:00",
                ]
            ).stdout
        )
        exact_ticket = mtr_out["tickets"][0]

        # 2. Reference-range Swiss rail ticket -> estimated
        swiss_ref_out = json.loads(
            run_cli(
                [
                    PY,
                    "scripts/overseas_transit.py",
                    "--provider",
                    "swiss_opendata_transport",
                    "--input",
                    str(TRANSIT_FIXTURES / "swiss_zurich_geneva.json"),
                    "--reference-fare-min",
                    "52.00",
                    "--reference-fare-max",
                    "92.00",
                    "--reference-currency",
                    "CHF",
                    "--retrieved-at",
                    "2026-10-01T07:30:00+02:00",
                ]
            ).stdout
        )
        range_ticket = swiss_ref_out["tickets"][0]

        # 3. Schedule-only Transitous ticket -> incomplete (never recommended)
        transitous_out = json.loads(
            run_cli(
                [
                    PY,
                    "scripts/overseas_transit.py",
                    "--provider",
                    "transitous",
                    "--input",
                    str(TRANSIT_FIXTURES / "transitous_zurich_bern.json"),
                    "--origin-jurisdiction",
                    "CH",
                    "--destination-jurisdiction",
                    "CH",
                    "--retrieved-at",
                    "2026-10-01T08:00:00+02:00",
                ]
            ).stdout
        )
        sched_only_ticket = transitous_out["tickets"][0]

        bundle = {
            "schema_version": "trip_bundle.v2",
            "trip": {
                "origin": {"name_zh": "苏黎世", "jurisdiction": "CH", "timezone": "Europe/Zurich"},
                "destinations": [{"name_zh": "日内瓦", "jurisdiction": "CH", "timezone": "Europe/Zurich"}],
                "return_to": None,
                "start_date": "2026-10-01",
                "end_date": "2026-10-01",
                "days": 1,
                "travelers": 2,
                "settlement_currency": "CNY",
                "preferences": {"priority": "balanced"},
            },
            "fx_rates": [
                {
                    "base": "HKD",
                    "quote": "CNY",
                    "rate": "0.92",
                    "rate_date": "2026-10-01",
                    "source_id": "src-fx-hkd",
                },
                {
                    "base": "CHF",
                    "quote": "CNY",
                    "rate": "8.00",
                    "rate_date": "2026-10-01",
                    "source_id": "src-fx-chf",
                },
            ],
            "tickets": [exact_ticket, range_ticket, sched_only_ticket],
            "transport_options": [
                {
                    "id": "opt_exact_rail",
                    "label": "官方固定票价轨道方案",
                    "template": "hsr",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-exact",
                            "role": "outbound",
                            "mode": "rail",
                            "ticket_id": exact_ticket["id"],
                            "origin": exact_ticket["origin_hub"],
                            "destination": exact_ticket["destination_hub"],
                        }
                    ],
                },
                {
                    "id": "opt_range_rail",
                    "label": "官网参考区间铁路方案",
                    "template": "custom",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-range",
                            "role": "outbound",
                            "mode": "rail",
                            "ticket_id": range_ticket["id"],
                            "origin": range_ticket["origin_hub"],
                            "destination": range_ticket["destination_hub"],
                        }
                    ],
                },
                {
                    "id": "opt_sched_only",
                    "label": "仅时刻表铁路方案",
                    "template": "custom",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-sched-only",
                            "role": "outbound",
                            "mode": "rail",
                            "ticket_id": sched_only_ticket["id"],
                            "origin": sched_only_ticket["origin_hub"],
                            "destination": sched_only_ticket["destination_hub"],
                        }
                    ],
                },
            ],
            "sources": mtr_out["sources"] + swiss_ref_out["sources"] + transitous_out["sources"],
        }

        comparison = compare_costs(bundle)
        by_id = {opt["option_id"]: opt for opt in comparison["options"]}

        self.assertEqual(comparison["settlement_currency"], "CNY")
        self.assertEqual(by_id["opt_exact_rail"]["status"], "complete")
        self.assertEqual(by_id["opt_exact_rail"]["total"], "202.40")

        self.assertEqual(by_id["opt_range_rail"]["status"], "estimated")
        self.assertEqual(by_id["opt_range_rail"]["total"], "1152.00")
        self.assertEqual(by_id["opt_range_rail"]["total_range"]["min"], "832.00")
        self.assertEqual(by_id["opt_range_rail"]["total_range"]["max"], "1472.00")

        self.assertEqual(by_id["opt_sched_only"]["status"], "incomplete")
        self.assertTrue(
            any("unavailable_schedule_only" in item for item in by_id["opt_sched_only"]["missing_required"])
        )
        self.assertNotEqual(comparison["recommended_option_id"], "opt_sched_only")
        self.assertEqual(comparison["recommended_option_id"], "opt_exact_rail")

    def test_output_file_and_error_cases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            out_path = tmpdir / "swiss_out.json"
            run_cli(
                [
                    PY,
                    "scripts/overseas_transit.py",
                    "--provider",
                    "swiss_opendata_transport",
                    "--input",
                    str(TRANSIT_FIXTURES / "swiss_zurich_geneva.json"),
                    "--retrieved-at",
                    "2026-10-01T07:30:00+02:00",
                    "--output",
                    str(out_path),
                    "--pretty",
                ]
            )
            written = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(written["provider_id"], "swiss_opendata_transport")
            self.assertEqual(len(written["tickets"]), 2)

            # Malformed JSON
            bad_json = tmpdir / "bad.json"
            bad_json.write_text("{broken", encoding="utf-8")
            res_bad = run_cli(
                [PY, "scripts/overseas_transit.py", "--provider", "transitous", "--input", str(bad_json)],
                check=False,
            )
            self.assertNotEqual(res_bad.returncode, 0)
            self.assertIn("valid json", res_bad.stderr.lower())

            # HK MTR suspended status=0
            mtr_down = tmpdir / "mtr_down.json"
            mtr_down.write_text('{"status": 0, "message": "Service suspended"}', encoding="utf-8")
            res_down = run_cli(
                [PY, "scripts/overseas_transit.py", "--provider", "hk_mtr", "--input", str(mtr_down)],
                check=False,
            )
            self.assertNotEqual(res_down.returncode, 0)
            self.assertIn("suspended", res_down.stderr.lower())

            # Unknown provider
            res_unk = run_cli(
                [
                    PY,
                    "scripts/overseas_transit.py",
                    "--provider",
                    "totally_unknown_rail_xyz",
                    "--input",
                    str(TRANSIT_FIXTURES / "transitous_zurich_bern.json"),
                ],
                check=False,
            )
            self.assertNotEqual(res_unk.returncode, 0)
            self.assertIn("not registered", res_unk.stderr.lower())





