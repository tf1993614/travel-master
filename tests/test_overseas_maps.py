"""Offline contract and integration tests for scripts/overseas_maps.py (Issue #26)."""

from __future__ import annotations

import http.server
import json
import socketserver
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path
from typing import Any

from tests.helpers import FIXTURES_DIR, PY, SCRIPTS_DIR, isolated_bin_env, run_cli
from provider_registry import (  # noqa: E402
    check_provider,
    provider_attribution_matches,
    resolve_provider,
)

MILESTONE = "m2"

MAPS_FIXTURES = FIXTURES_DIR / "v2" / "overseas_maps"
GEOAPIFY_ATTRIBUTION = "Powered by Geoapify | © OpenStreetMap contributors"
ORS_ATTRIBUTION = "© openrouteservice.org by HeiGIT | Map data © OpenStreetMap contributors"
OCM_ATTRIBUTION = "Charging location data © OpenChargeMap (CC BY 4.0)"


class TestOverseasMapsCLI(unittest.TestCase):
    MILESTONE = "m2"

    def test_ors_route_with_tollways_emits_missing_estimate_and_heigit_attribution(self) -> None:
        retrieved_at = "2026-10-01T08:00:00+02:00"
        res = run_cli(
            [
                PY,
                "scripts/overseas_maps.py",
                "--provider",
                "ors",
                "--mode",
                "route",
                "--route-id",
                "route-zrh-mil",
                "--origin-name",
                "苏黎世",
                "--origin-local-name",
                "Zürich",
                "--origin-jurisdiction",
                "CH",
                "--origin-tz",
                "Europe/Zurich",
                "--dest-name",
                "米兰",
                "--dest-local-name",
                "Milano",
                "--dest-jurisdiction",
                "IT",
                "--dest-tz",
                "Europe/Rome",
                "--input",
                str(MAPS_FIXTURES / "ors_route_zurich_milan_tolls.json"),
                "--retrieved-at",
                retrieved_at,
                "--pretty",
            ]
        )
        data = json.loads(res.stdout)

        self.assertEqual(data["provider_id"], "openrouteservice")
        self.assertEqual(data["mode"], "route")
        self.assertEqual(len(data["routes"]), 1)

        route = data["routes"][0]
        self.assertEqual(route["id"], "route-zrh-mil")
        self.assertEqual(route["mode"], "driving")
        self.assertAlmostEqual(route["distance_km"], 279.4, places=1)
        self.assertEqual(route["duration_min"], 216)
        self.assertEqual(route["travel_regions"], ["overseas"])
        self.assertEqual(route["origin"]["name_zh"], "苏黎世")
        self.assertEqual(route["origin"]["local_name"], "Zürich")
        self.assertEqual(route["origin"]["jurisdiction"], "CH")
        self.assertEqual(route["destination"]["name_zh"], "米兰")
        self.assertEqual(route["destination"]["local_name"], "Milano")
        self.assertEqual(route["destination"]["jurisdiction"], "IT")

        # Honest toll degradation: non-pricing source with tollways MUST NOT emit confirmed_zero
        self.assertTrue(route["has_tolls"])
        self.assertEqual(route["toll_status"], "missing_estimate")
        self.assertIsNone(route["toll"])
        self.assertAlmostEqual(route["toll_details"]["toll_distance_km"], 198.2, places=1)
        self.assertAlmostEqual(route["toll_details"]["toll_share_percent"], 70.93, places=2)
        self.assertFalse(route["toll_details"]["pricing_supported"])

        # Canonical Source Entry & mandatory HeiGIT / OSM attribution
        self.assertEqual(len(data["sources"]), 1)
        source = data["sources"][0]
        self.assertEqual(route["source_id"], source["id"])
        self.assertEqual(source["provider_id"], "openrouteservice")
        self.assertEqual(source["provider"], "OpenRouteService")
        self.assertEqual(source["retrieved_at"], retrieved_at)
        self.assertEqual(source["attribution"], ORS_ATTRIBUTION)
        self.assertIn("openrouteservice", source["details"].lower())
        self.assertIn("openstreetmap", source["details"].lower())

        warning_codes = [w["code"] for w in data["warnings"]]
        self.assertIn("toll_estimate_unverified", warning_codes)

    def test_ors_route_without_tollways_sets_has_tolls_false_and_confirmed_zero(self) -> None:
        retrieved_at = "2026-10-01T09:00:00+02:00"
        res = run_cli(
            [
                PY,
                "scripts/overseas_maps.py",
                "--provider",
                "ors",
                "--mode",
                "route",
                "--origin-name",
                "慕尼黑",
                "--origin-local-name",
                "München",
                "--origin-jurisdiction",
                "DE",
                "--dest-name",
                "菲森",
                "--dest-local-name",
                "Füssen",
                "--dest-jurisdiction",
                "DE",
                "--input",
                str(MAPS_FIXTURES / "ors_route_munich_notoll.json"),
                "--retrieved-at",
                retrieved_at,
            ]
        )
        data = json.loads(res.stdout)
        route = data["routes"][0]
        self.assertAlmostEqual(route["distance_km"], 128.4, places=1)
        self.assertEqual(route["duration_min"], 94)
        self.assertFalse(route["has_tolls"])
        self.assertEqual(route["toll_status"], "confirmed_zero")
        self.assertIsNone(route["toll"])
        self.assertEqual(data["warnings"], [])

    def test_geoapify_route_with_toll_steps_emits_missing_estimate_and_attribution(self) -> None:
        retrieved_at = "2026-10-02T09:00:00+02:00"
        res = run_cli(
            [
                PY,
                "scripts/overseas_maps.py",
                "--provider",
                "geoapify",
                "--mode",
                "route",
                "--route-id",
                "route-par-lyo",
                "--route-mode",
                "rental_car",
                "--origin-name",
                "巴黎",
                "--origin-local-name",
                "Paris",
                "--origin-jurisdiction",
                "FR",
                "--origin-tz",
                "Europe/Paris",
                "--dest-name",
                "里昂",
                "--dest-local-name",
                "Lyon",
                "--dest-jurisdiction",
                "FR",
                "--dest-tz",
                "Europe/Paris",
                "--input",
                str(MAPS_FIXTURES / "geoapify_route_paris_lyon_tolls.json"),
                "--retrieved-at",
                retrieved_at,
            ]
        )
        data = json.loads(res.stdout)

        self.assertEqual(data["provider_id"], "geoapify")
        self.assertEqual(data["mode"], "route")
        route = data["routes"][0]
        self.assertEqual(route["id"], "route-par-lyo")
        self.assertEqual(route["mode"], "rental_car")
        self.assertAlmostEqual(route["distance_km"], 465.2, places=1)
        self.assertEqual(route["duration_min"], 278)
        self.assertEqual(route["travel_regions"], ["overseas"])
        self.assertTrue(route["has_tolls"])
        self.assertEqual(route["toll_status"], "missing_estimate")
        self.assertIsNone(route["toll"])
        self.assertAlmostEqual(route["toll_details"]["toll_distance_km"], 412.8, places=1)
        self.assertAlmostEqual(route["toll_details"]["toll_share_percent"], 88.74, places=2)

        source = data["sources"][0]
        self.assertEqual(route["source_id"], source["id"])
        self.assertEqual(source["provider_id"], "geoapify")
        self.assertEqual(source["provider"], "Geoapify")
        self.assertEqual(source["retrieved_at"], retrieved_at)
        self.assertEqual(source["attribution"], GEOAPIFY_ATTRIBUTION)
        self.assertNotIn("apiKey", source["url"])
        self.assertIn("toll_estimate_unverified", [w["code"] for w in data["warnings"]])

    def test_route_missing_toll_metadata_never_emits_confirmed_zero(self) -> None:
        geo_raw = json.loads((MAPS_FIXTURES / "geoapify_route_paris_lyon_tolls.json").read_text(encoding="utf-8"))
        geo_props = geo_raw["features"][0]["properties"]
        geo_props.pop("toll", None)
        geo_props.pop("details", None)
        for leg in geo_props["legs"]:
            for step in leg["steps"]:
                step.pop("toll", None)

        ors_raw = json.loads((MAPS_FIXTURES / "ors_route_zurich_milan_tolls.json").read_text(encoding="utf-8"))
        ors_raw["features"][0]["properties"].pop("extras", None)

        with tempfile.TemporaryDirectory() as tmp:
            geo_path = Path(tmp) / "geo_no_details.json"
            ors_path = Path(tmp) / "ors_no_extras.json"
            geo_path.write_text(json.dumps(geo_raw), encoding="utf-8")
            ors_path.write_text(json.dumps(ors_raw), encoding="utf-8")

            geo_res = run_cli(
                [
                    PY,
                    "scripts/overseas_maps.py",
                    "--provider",
                    "geoapify",
                    "--mode",
                    "route",
                    "--input",
                    str(geo_path),
                    "--retrieved-at",
                    "2026-10-02T10:00:00+02:00",
                ]
            )
            ors_res = run_cli(
                [
                    PY,
                    "scripts/overseas_maps.py",
                    "--provider",
                    "ors",
                    "--mode",
                    "route",
                    "--input",
                    str(ors_path),
                    "--retrieved-at",
                    "2026-10-02T10:00:00+02:00",
                ]
            )

        for res in (geo_res, ors_res):
            data = json.loads(res.stdout)
            route = data["routes"][0]
            self.assertIsNone(route["has_tolls"])
            self.assertEqual(route["toll_status"], "missing_estimate")
            self.assertIsNone(route["toll"])
            self.assertIn("toll_estimate_unverified", [w["code"] for w in data["warnings"]])

    def test_geoapify_geocode_emits_bilingual_overseas_place_and_attribution(self) -> None:
        retrieved_at = "2026-10-01T08:15:00+02:00"
        res = run_cli(
            [
                PY,
                "scripts/overseas_maps.py",
                "--provider",
                "geoapify",
                "--mode",
                "geocode",
                "--query",
                "苏黎世",
                "--input",
                str(MAPS_FIXTURES / "geoapify_geocode_zurich.json"),
                "--retrieved-at",
                retrieved_at,
            ]
        )
        data = json.loads(res.stdout)

        self.assertEqual(data["provider_id"], "geoapify")
        self.assertEqual(data["mode"], "geocode")
        self.assertEqual(data["query"], "苏黎世")
        self.assertEqual(len(data["places"]), 2)

        place = data["place"]
        self.assertEqual(place["name_zh"], "苏黎世")
        self.assertEqual(place["local_name"], "Zürich")
        self.assertEqual(place["jurisdiction"], "CH")
        self.assertEqual(place["timezone"], "Europe/Zurich")
        self.assertEqual(place["travel_region"], "overseas")
        self.assertAlmostEqual(place["coords"]["lat"], 47.376887, places=5)
        self.assertAlmostEqual(place["coords"]["lon"], 8.541694, places=5)

        source = data["sources"][0]
        self.assertEqual(source["provider_id"], "geoapify")
        self.assertEqual(source["attribution"], GEOAPIFY_ATTRIBUTION)
        self.assertEqual(source["retrieved_at"], retrieved_at)
        self.assertNotIn("apiKey", source["url"])

    def test_geoapify_poi_extracts_general_pois_and_gas_station_energy_pois(self) -> None:
        retrieved_at = "2026-10-01T08:30:00+02:00"
        res = run_cli(
            [
                PY,
                "scripts/overseas_maps.py",
                "--provider",
                "geoapify",
                "--mode",
                "poi",
                "--categories",
                "fuel,dining,hotel",
                "--route-id",
                "route-zrh-mil",
                "--km-marker",
                "112.5",
                "--input",
                str(MAPS_FIXTURES / "geoapify_places_gotthard_poi.json"),
                "--retrieved-at",
                retrieved_at,
            ]
        )
        data = json.loads(res.stdout)

        self.assertEqual(data["provider_id"], "geoapify")
        self.assertEqual(data["mode"], "poi")
        self.assertEqual(len(data["pois"]), 3)
        self.assertEqual([p["category"] for p in data["pois"]], ["gas_station", "dining", "hotel"])

        self.assertEqual(len(data["energy_pois"]), 1)
        fuel = data["energy_pois"][0]
        self.assertEqual(fuel["kind"], "gas_station")
        self.assertEqual(fuel["name_zh"], "壳牌圣哥达北服务区加油站")
        self.assertEqual(fuel["local_name"], "Shell Gotthard Nord")
        self.assertEqual(fuel["route_id"], "route-zrh-mil")
        self.assertAlmostEqual(fuel["km_marker"], 112.5, places=1)
        self.assertEqual(fuel["network"], "Shell")
        self.assertIn("24/7", fuel["availability_note"])
        self.assertAlmostEqual(fuel["coords"]["lat"], 46.8291, places=4)
        self.assertAlmostEqual(fuel["coords"]["lon"], 8.6455, places=4)

        source = data["sources"][0]
        self.assertEqual(fuel["source_id"], source["id"])
        self.assertEqual(source["provider_id"], "geoapify")
        self.assertEqual(source["attribution"], GEOAPIFY_ATTRIBUTION)
        self.assertNotIn("apiKey", source["url"])

    def test_ocm_ev_normalizes_bilingual_pois_connectors_power_and_cc_by_attribution(self) -> None:
        retrieved_at = "2026-10-01T08:45:00+02:00"
        res = run_cli(
            [
                PY,
                "scripts/overseas_maps.py",
                "--provider",
                "ocm",
                "--mode",
                "ev",
                "--route-id",
                "route-zrh-mil",
                "--origin-coords",
                "47.37689,8.54169",
                "--input",
                str(MAPS_FIXTURES / "ocm_ev_gotthard_corridor.json"),
                "--retrieved-at",
                retrieved_at,
                "--pretty",
            ]
        )
        data = json.loads(res.stdout)

        self.assertEqual(data["provider_id"], "openchargemap")
        self.assertEqual(data["mode"], "ev")
        self.assertEqual(len(data["energy_pois"]), 3)

        source = data["sources"][0]
        self.assertEqual(source["provider_id"], "openchargemap")
        self.assertEqual(source["provider"], "OpenChargeMap")
        self.assertEqual(source["retrieved_at"], retrieved_at)
        self.assertEqual(source["attribution"], OCM_ATTRIBUTION)
        self.assertIn("CC BY 4.0", source["details"])

        by_id = {item["id"]: item for item in data["energy_pois"]}
        ionity = by_id["ocm-214582"]
        self.assertEqual(ionity["local_name"], "IONITY Gotthard Raststätte Nord")
        self.assertIn("超充站", ionity["name_zh"])
        self.assertEqual(ionity["kind"], "charging_station")
        self.assertEqual(ionity["route_id"], "route-zrh-mil")
        self.assertEqual(ionity["jurisdiction"], "CH")
        self.assertEqual(ionity["network"], "IONITY")
        self.assertEqual(ionity["connector_types"], ["CCS2"])
        self.assertEqual(ionity["max_power_kw"], 350)
        self.assertEqual(ionity["stall_count"], 6)
        self.assertIn("Operational", ionity["availability_note"])
        self.assertIn("24/7", ionity["availability_note"])
        self.assertEqual(ionity["source_id"], source["id"])
        self.assertGreater(ionity["km_marker"], 50.0)

        fastned = by_id["ocm-312045"]
        self.assertEqual(fastned["local_name"], "Fastned Bellinzona Nord")
        self.assertEqual(fastned["connector_types"], ["CCS2", "CHAdeMO", "Type 2"])
        self.assertEqual(fastned["max_power_kw"], 300)
        self.assertGreater(fastned["km_marker"], ionity["km_marker"])

        tesla = by_id["ocm-298410"]
        self.assertEqual(tesla["network"], "Tesla")
        self.assertEqual(tesla["connector_types"], ["NACS", "CCS2"])
        self.assertEqual(tesla["max_power_kw"], 250)

    def test_ocm_ev_min_power_filter_and_ccs1_connector_normalization(self) -> None:
        us_sample = [
            {
                "ID": 550001,
                "OperatorInfo": {"Title": "Electrify America"},
                "UsageType": {"Title": "Public - Pay At Location"},
                "StatusType": {"Title": "Operational", "IsOperational": True},
                "AddressInfo": {
                    "Title": "Electrify America Kettleman City",
                    "AddressLine1": "33141 Bernard Dr",
                    "Town": "Kettleman City",
                    "Country": {"ISOCode": "US", "Title": "United States"},
                    "Latitude": 35.9876,
                    "Longitude": -119.9612,
                },
                "OpeningTimes": "24/7",
                "Connections": [
                    {"ConnectionType": {"Title": "CCS (Type 1)"}, "PowerKW": 350, "Quantity": 6},
                    {"ConnectionType": {"Title": "SAE J3400"}, "PowerKW": 350, "Quantity": 2},
                ],
            },
            {
                "ID": 550002,
                "OperatorInfo": {"Title": "ChargePoint"},
                "StatusType": {"Title": "Operational", "IsOperational": True},
                "AddressInfo": {
                    "Title": "Hotel Level 2 Charger",
                    "Country": {"ISOCode": "US", "Title": "United States"},
                    "Latitude": 35.99,
                    "Longitude": -119.96,
                },
                "Connections": [
                    {"ConnectionType": {"Title": "Type 1 (J1772)"}, "PowerKW": 7.2, "Quantity": 2},
                ],
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            sample_path = Path(tmp) / "us_ocm.json"
            sample_path.write_text(json.dumps(us_sample), encoding="utf-8")
            res = run_cli(
                [
                    PY,
                    "scripts/overseas_maps.py",
                    "--provider",
                    "openchargemap",
                    "--mode",
                    "ev",
                    "--min-power-kw",
                    "150",
                    "--km-marker",
                    "240.0",
                    "--input",
                    str(sample_path),
                    "--retrieved-at",
                    "2026-10-05T10:00:00-07:00",
                ]
            )
        data = json.loads(res.stdout)
        self.assertEqual(len(data["energy_pois"]), 1)
        poi = data["energy_pois"][0]
        self.assertEqual(poi["id"], "ocm-550001")
        self.assertEqual(poi["local_name"], "Electrify America Kettleman City")
        self.assertEqual(poi["connector_types"], ["CCS1", "NACS"])
        self.assertEqual(poi["max_power_kw"], 350)
        self.assertAlmostEqual(poi["km_marker"], 240.0, places=1)

    def test_blacklisted_and_mainland_providers_are_rejected_and_not_referenced(self) -> None:
        script_text = (SCRIPTS_DIR / "overseas_maps.py").read_text(encoding="utf-8")
        self.assertNotIn("nominatim.openstreetmap.org", script_text)
        self.assertNotIn("router.project-osrm.org", script_text)

        for banned in (
            "osmf_nominatim",
            "nominatim.openstreetmap.org",
            "osrm_demo",
            "router.project-osrm.org",
        ):
            res = run_cli(
                [PY, "scripts/overseas_maps.py", "--provider", banned, "--mode", "route"],
                check=False,
            )
            self.assertEqual(res.returncode, 1)
            self.assertIn("blacklisted", res.stderr.lower())

        res_amap = run_cli(
            [PY, "scripts/overseas_maps.py", "--provider", "amap", "--mode", "route"],
            check=False,
        )
        self.assertEqual(res_amap.returncode, 1)
        self.assertIn("unsupported", res_amap.stderr.lower())

        # J1: _sanitize_url strips both userinfo credentials and sensitive query parameters
        import overseas_maps as om

        cleaned_url = om._sanitize_url(
            "https://alice:supersecret99@api.geoapify.com/v1/routing?apiKey=MY_GEO_KEY&mode=drive"
        )
        self.assertNotIn("supersecret99", cleaned_url)
        self.assertNotIn("alice", cleaned_url)
        self.assertNotIn("MY_GEO_KEY", cleaned_url)
        self.assertIn("mode=drive", cleaned_url)
        self.assertIn("api.geoapify.com", cleaned_url)

        for provider, bad_mode in (("ors", "geocode"), ("ocm", "route"), ("geoapify", "ev")):
            res_bad = run_cli(
                [
                    PY,
                    "scripts/overseas_maps.py",
                    "--provider",
                    provider,
                    "--mode",
                    bad_mode,
                    "--input",
                    str(MAPS_FIXTURES / "ors_route_zurich_milan_tolls.json"),
                ],
                check=False,
            )
            self.assertEqual(res_bad.returncode, 1)

    def test_missing_api_keys_in_live_mode_give_env_guidance_and_output_flag_works(self) -> None:
        with isolated_bin_env(
            commands=(),
            strip_env=("GEOAPIFY_API_KEY", "ORS_API_KEY", "OCM_API_KEY"),
        ) as (env, _):
            res_geo = run_cli(
                [
                    PY,
                    "scripts/overseas_maps.py",
                    "--provider",
                    "geoapify",
                    "--mode",
                    "geocode",
                    "--query",
                    "Zurich",
                ],
                env=env,
                check=False,
            )
            self.assertEqual(res_geo.returncode, 1)
            self.assertIn("GEOAPIFY_API_KEY", res_geo.stderr)
            self.assertIn("--input", res_geo.stderr)

            res_ors = run_cli(
                [
                    PY,
                    "scripts/overseas_maps.py",
                    "--provider",
                    "ors",
                    "--mode",
                    "route",
                    "--origin-coords",
                    "47.37689,8.54169",
                    "--dest-coords",
                    "45.4642,9.19",
                ],
                env=env,
                check=False,
            )
            self.assertEqual(res_ors.returncode, 1)
            self.assertIn("ORS_API_KEY", res_ors.stderr)
            self.assertIn("--input", res_ors.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "ors_out.json"
            run_cli(
                [
                    PY,
                    "scripts/overseas_maps.py",
                    "--provider",
                    "ors",
                    "--mode",
                    "route",
                    "--input",
                    str(MAPS_FIXTURES / "ors_route_zurich_milan_tolls.json"),
                    "--retrieved-at",
                    "2026-10-01T08:00:00+02:00",
                    "--output",
                    str(out_file),
                    "--pretty",
                ]
            )
            written = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(written["provider_id"], "openrouteservice")
            self.assertEqual(written["routes"][0]["toll_status"], "missing_estimate")


class TestOverseasMapsLiveLoopback(unittest.TestCase):
    MILESTONE = "m2"

    def _start_server(
        self,
        routes: dict[str, tuple[int, Any]],
    ) -> tuple[socketserver.TCPServer, str, list[dict[str, Any]]]:
        captured: list[dict[str, Any]] = []

        class _Handler(http.server.BaseHTTPRequestHandler):
            def _handle(self, method: str) -> None:
                parsed = urllib.parse.urlsplit(self.path)
                length = int(self.headers.get("Content-Length") or "0")
                raw_body = self.rfile.read(length).decode("utf-8") if length > 0 else ""
                captured.append(
                    {
                        "method": method,
                        "path": parsed.path,
                        "query": urllib.parse.parse_qs(parsed.query),
                        "headers": {k.lower(): v for k, v in self.headers.items()},
                        "body": raw_body,
                    }
                )
                status, payload = routes.get(parsed.path, (404, {"error": "not found"}))
                body_bytes = (
                    payload.encode("utf-8")
                    if isinstance(payload, str)
                    else json.dumps(payload, ensure_ascii=False).encode("utf-8")
                )
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body_bytes)))
                self.end_headers()
                self.wfile.write(body_bytes)

            def do_GET(self) -> None:  # noqa: N802
                self._handle("GET")

            def do_POST(self) -> None:  # noqa: N802
                self._handle("POST")

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        server = socketserver.TCPServer(("127.0.0.1", 0), _Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, f"http://127.0.0.1:{port}", captured

    def test_live_geoapify_ors_ocm_requests_and_zero_secret_leakage(self) -> None:
        geo_secret = "SECRET_GEOAPIFY_TOKEN_999"
        ors_secret = "SECRET_ORS_TOKEN_888"
        ocm_secret = "SECRET_OCM_TOKEN_777"

        geo_route_fixture = json.loads((MAPS_FIXTURES / "geoapify_route_paris_lyon_tolls.json").read_text(encoding="utf-8"))
        geo_geocode_fixture = json.loads((MAPS_FIXTURES / "geoapify_geocode_zurich.json").read_text(encoding="utf-8"))
        geo_poi_fixture = json.loads((MAPS_FIXTURES / "geoapify_places_gotthard_poi.json").read_text(encoding="utf-8"))
        ors_fixture = json.loads((MAPS_FIXTURES / "ors_route_zurich_milan_tolls.json").read_text(encoding="utf-8"))
        ocm_fixture = json.loads((MAPS_FIXTURES / "ocm_ev_gotthard_corridor.json").read_text(encoding="utf-8"))

        server, base_url, captured = self._start_server(
            {
                "/v1/routing": (200, geo_route_fixture),
                "/v1/geocode/search": (200, geo_geocode_fixture),
                "/v2/places": (200, geo_poi_fixture),
                "/v2/directions/driving-car/geojson": (200, ors_fixture),
                "/v3/poi": (200, ocm_fixture),
            }
        )
        try:
            with isolated_bin_env(
                commands=(),
                extra_env={
                    "GEOAPIFY_API_KEY": geo_secret,
                    "ORS_API_KEY": ors_secret,
                    "OCM_API_KEY": ocm_secret,
                    "TRAVEL_MASTER_GEOAPIFY_BASE_URL": base_url,
                    "TRAVEL_MASTER_ORS_BASE_URL": base_url,
                    "TRAVEL_MASTER_OCM_BASE_URL": base_url,
                },
            ) as (env, _):
                # 1. Geoapify route
                res_geo_route = run_cli(
                    [
                        PY,
                        "scripts/overseas_maps.py",
                        "--provider",
                        "geoapify",
                        "--mode",
                        "route",
                        "--origin-coords",
                        "48.856614,2.352222",
                        "--dest-coords",
                        "45.764043,4.835659",
                        "--retrieved-at",
                        "2026-10-02T09:00:00+02:00",
                    ],
                    env=env,
                )
                self.assertNotIn(geo_secret, res_geo_route.stdout)
                self.assertNotIn(geo_secret, res_geo_route.stderr)
                geo_route_data = json.loads(res_geo_route.stdout)
                self.assertNotIn("apiKey", geo_route_data["sources"][0]["url"])
                self.assertEqual(geo_route_data["routes"][0]["toll_status"], "missing_estimate")

                # 2. Geoapify geocode & poi
                res_geo_gc = run_cli(
                    [
                        PY,
                        "scripts/overseas_maps.py",
                        "--provider",
                        "geoapify",
                        "--mode",
                        "geocode",
                        "--query",
                        "苏黎世",
                        "--retrieved-at",
                        "2026-10-02T09:05:00+02:00",
                    ],
                    env=env,
                )
                self.assertNotIn(geo_secret, res_geo_gc.stdout)
                self.assertNotIn("apiKey", json.loads(res_geo_gc.stdout)["sources"][0]["url"])

                res_geo_poi = run_cli(
                    [
                        PY,
                        "scripts/overseas_maps.py",
                        "--provider",
                        "geoapify",
                        "--mode",
                        "poi",
                        "--categories",
                        "fuel",
                        "--coords",
                        "46.8291,8.6455",
                        "--radius-km",
                        "15",
                        "--retrieved-at",
                        "2026-10-02T09:10:00+02:00",
                    ],
                    env=env,
                )
                self.assertNotIn(geo_secret, res_geo_poi.stdout)
                self.assertNotIn("apiKey", json.loads(res_geo_poi.stdout)["sources"][0]["url"])

                # 3. ORS POST with extra_info: ["tollways"] & avoid_features
                res_ors = run_cli(
                    [
                        PY,
                        "scripts/overseas_maps.py",
                        "--provider",
                        "ors",
                        "--mode",
                        "route",
                        "--origin-coords",
                        "47.37689,8.54169",
                        "--dest-coords",
                        "45.4642,9.19",
                        "--avoid-tolls",
                        "--retrieved-at",
                        "2026-10-02T09:15:00+02:00",
                    ],
                    env=env,
                )
                self.assertNotIn(ors_secret, res_ors.stdout)
                self.assertNotIn(ors_secret, res_ors.stderr)

                # 4. OCM GET with X-API-Key
                res_ocm = run_cli(
                    [
                        PY,
                        "scripts/overseas_maps.py",
                        "--provider",
                        "ocm",
                        "--mode",
                        "ev",
                        "--coords",
                        "46.8421,8.6342",
                        "--radius-km",
                        "25",
                        "--retrieved-at",
                        "2026-10-02T09:20:00+02:00",
                    ],
                    env=env,
                )
                self.assertNotIn(ocm_secret, res_ocm.stdout)
                self.assertNotIn(ocm_secret, res_ocm.stderr)

            # Verify wire protocol fidelity against captured requests
            by_path = {req["path"]: req for req in captured}
            self.assertEqual(by_path["/v1/routing"]["query"]["waypoints"], ["48.856614,2.352222|45.764043,4.835659"])
            self.assertEqual(by_path["/v1/routing"]["query"]["details"], ["route_details"])
            self.assertEqual(by_path["/v1/routing"]["query"]["apiKey"], [geo_secret])
            self.assertEqual(by_path["/v2/places"]["query"]["filter"], ["circle:8.6455,46.8291,15000"])
            self.assertEqual(by_path["/v2/places"]["query"]["categories"], ["service.vehicle.fuel"])

            ors_req = by_path["/v2/directions/driving-car/geojson"]
            self.assertEqual(ors_req["method"], "POST")
            self.assertEqual(ors_req["headers"].get("authorization"), ors_secret)
            ors_body = json.loads(ors_req["body"])
            self.assertEqual(ors_body["coordinates"], [[8.54169, 47.37689], [9.19, 45.4642]])
            self.assertEqual(ors_body["extra_info"], ["tollways"])
            self.assertEqual(ors_body["options"]["avoid_features"], ["tollways"])

            ocm_req = by_path["/v3/poi"]
            self.assertEqual(ocm_req["headers"].get("x-api-key"), ocm_secret)
            self.assertEqual(ocm_req["query"]["opendata"], ["true"])
            self.assertEqual(ocm_req["query"]["distanceunit"], ["KM"])
        finally:
            server.shutdown()
            server.server_close()

    def test_http_errors_redact_api_keys_from_stderr(self) -> None:
        geo_secret = "SUPER_SECRET_GEO_12345"
        ors_secret = "SUPER_SECRET_ORS_67890"
        ocm_secret = "SUPER_SECRET_OCM_54321"

        server, base_url, _ = self._start_server(
            {
                "/v1/geocode/search": (401, {"error": f"unauthorized apiKey={geo_secret}"}),
                "/v2/directions/driving-car/geojson": (403, {"error": f"invalid key {ors_secret}"}),
                "/v3/poi": (403, {"error": f"forbidden X-API-Key {ocm_secret}"}),
            }
        )
        try:
            with isolated_bin_env(
                commands=(),
                extra_env={
                    "GEOAPIFY_API_KEY": geo_secret,
                    "ORS_API_KEY": ors_secret,
                    "OCM_API_KEY": ocm_secret,
                    "TRAVEL_MASTER_GEOAPIFY_BASE_URL": base_url,
                    "TRAVEL_MASTER_ORS_BASE_URL": base_url,
                    "TRAVEL_MASTER_OCM_BASE_URL": base_url,
                },
            ) as (env, _):
                r1 = run_cli(
                    [PY, "scripts/overseas_maps.py", "--provider", "geoapify", "--mode", "geocode", "--query", "Zurich"],
                    env=env,
                    check=False,
                )
                r2 = run_cli(
                    [
                        PY,
                        "scripts/overseas_maps.py",
                        "--provider",
                        "ors",
                        "--mode",
                        "route",
                        "--origin-coords",
                        "47.37,8.54",
                        "--dest-coords",
                        "45.46,9.19",
                    ],
                    env=env,
                    check=False,
                )
                r3 = run_cli(
                    [PY, "scripts/overseas_maps.py", "--provider", "ocm", "--mode", "ev", "--coords", "46.84,8.63"],
                    env=env,
                    check=False,
                )

            for res, secret in ((r1, geo_secret), (r2, ors_secret), (r3, ocm_secret)):
                self.assertEqual(res.returncode, 1)
                self.assertNotIn(secret, res.stdout)
                self.assertNotIn(secret, res.stderr)
            self.assertIn("OCM_API_KEY", r3.stderr)
        finally:
            server.shutdown()
            server.server_close()

    def test_ocm_live_mode_works_without_optional_api_key(self) -> None:
        ocm_fixture = json.loads((MAPS_FIXTURES / "ocm_ev_gotthard_corridor.json").read_text(encoding="utf-8"))
        server, base_url, captured = self._start_server({"/v3/poi": (200, ocm_fixture)})
        try:
            with isolated_bin_env(
                commands=(),
                strip_env=("OCM_API_KEY",),
                extra_env={"TRAVEL_MASTER_OCM_BASE_URL": base_url},
            ) as (env, _):
                res = run_cli(
                    [
                        PY,
                        "scripts/overseas_maps.py",
                        "--provider",
                        "ocm",
                        "--mode",
                        "ev",
                        "--coords",
                        "46.8421,8.6342",
                        "--retrieved-at",
                        "2026-10-02T09:25:00+02:00",
                    ],
                    env=env,
                )
            data = json.loads(res.stdout)
            self.assertEqual(len(data["energy_pois"]), 3)
            self.assertNotIn("x-api-key", captured[0]["headers"])
        finally:
            server.shutdown()
            server.server_close()


class TestOverseasMapsDownstreamIntegration(unittest.TestCase):
    MILESTONE = "m2"

    def test_all_emitted_sources_pass_provider_registry_overseas_and_attribution_gates(self) -> None:
        cases = [
            (
                ["--provider", "ors", "--mode", "route", "--input", str(MAPS_FIXTURES / "ors_route_zurich_milan_tolls.json")],
                "maps_routing",
            ),
            (
                ["--provider", "geoapify", "--mode", "route", "--input", str(MAPS_FIXTURES / "geoapify_route_paris_lyon_tolls.json")],
                "maps_routing",
            ),
            (
                ["--provider", "geoapify", "--mode", "geocode", "--query", "苏黎世", "--input", str(MAPS_FIXTURES / "geoapify_geocode_zurich.json")],
                "poi",
            ),
            (
                ["--provider", "geoapify", "--mode", "poi", "--categories", "fuel", "--input", str(MAPS_FIXTURES / "geoapify_places_gotthard_poi.json")],
                "poi",
            ),
            (
                ["--provider", "ocm", "--mode", "ev", "--input", str(MAPS_FIXTURES / "ocm_ev_gotthard_corridor.json")],
                "ev_charging",
            ),
        ]
        for cli_args, expected_cap in cases:
            res = run_cli(
                [PY, "scripts/overseas_maps.py", *cli_args, "--retrieved-at", "2026-10-01T10:00:00+02:00"]
            )
            data = json.loads(res.stdout)
            self.assertTrue(data["sources"])
            for src in data["sources"]:
                gate = check_provider(src["provider_id"], region="overseas", capability=expected_cap)
                self.assertTrue(gate["allowed"], f"{src['provider_id']} failed registry gate: {gate}")
                self.assertTrue(
                    provider_attribution_matches(src["provider_id"], src.get("attribution", "")),
                    f"missing attribution on {src}",
                )
                self.assertTrue(
                    provider_attribution_matches(src["provider_id"], src.get("details", "")),
                    f"missing attribution in details on {src}",
                )
                self.assertNotEqual(resolve_provider(src.get("url", ""))["status"], "blacklisted")

    def test_ors_routes_and_ocm_ev_pois_drive_cumulative_refuel_charge_planner(self) -> None:
        # Leg 1: Munich -> Füssen (128.4 km, Day 1 - below 255 km safe range)
        leg1_res = run_cli(
            [
                PY,
                "scripts/overseas_maps.py",
                "--provider",
                "ors",
                "--mode",
                "route",
                "--route-id",
                "route-d1-alpine",
                "--route-mode",
                "rental_car",
                "--origin-name",
                "慕尼黑",
                "--origin-local-name",
                "München",
                "--origin-jurisdiction",
                "DE",
                "--dest-name",
                "苏黎世",
                "--dest-local-name",
                "Zürich",
                "--dest-jurisdiction",
                "CH",
                "--input",
                str(MAPS_FIXTURES / "ors_route_munich_notoll.json"),
                "--retrieved-at",
                "2026-10-01T08:00:00+02:00",
            ]
        )
        # Leg 2: Zürich -> Milano (279.4 km, Day 2 - exceeds 255 km safe range AND accumulates from Day 1)
        leg2_res = run_cli(
            [
                PY,
                "scripts/overseas_maps.py",
                "--provider",
                "ors",
                "--mode",
                "route",
                "--route-id",
                "route-d2-gotthard",
                "--route-mode",
                "rental_car",
                "--origin-name",
                "苏黎世",
                "--origin-local-name",
                "Zürich",
                "--origin-jurisdiction",
                "CH",
                "--dest-name",
                "米兰",
                "--dest-local-name",
                "Milano",
                "--dest-jurisdiction",
                "IT",
                "--input",
                str(MAPS_FIXTURES / "ors_route_zurich_milan_tolls.json"),
                "--retrieved-at",
                "2026-10-01T08:05:00+02:00",
            ]
        )
        # OCM EV POIs along Day 2 Gotthard corridor
        ocm_res = run_cli(
            [
                PY,
                "scripts/overseas_maps.py",
                "--provider",
                "ocm",
                "--mode",
                "ev",
                "--route-id",
                "route-d2-gotthard",
                "--origin-coords",
                "47.37689,8.54169",
                "--input",
                str(MAPS_FIXTURES / "ocm_ev_gotthard_corridor.json"),
                "--retrieved-at",
                "2026-10-01T08:10:00+02:00",
            ]
        )

        leg1_data = json.loads(leg1_res.stdout)
        leg2_data = json.loads(leg2_res.stdout)
        ocm_data = json.loads(ocm_res.stdout)

        bundle = {
            "schema_version": "trip_bundle.v2",
            "trip": {
                "start_date": "2026-10-01",
                "end_date": "2026-10-02",
                "origin": {"name_zh": "慕尼黑", "local_name": "München", "jurisdiction": "DE", "timezone": "Europe/Berlin"},
                "destination": {"name_zh": "米兰", "local_name": "Milano", "jurisdiction": "IT", "timezone": "Europe/Rome"},
            },
            "daily_plan_option_id": "alpine_ev_drive",
            "vehicles": [
                {
                    "id": "veh-eu-ev-suv",
                    "ownership": "rental",
                    "vehicle_class": "suv",
                    "energy_type": "ev",
                }
            ],
            "routes": [*leg1_data["routes"], *leg2_data["routes"]],
            "energy_pois": ocm_data["energy_pois"],
            "sources": [*leg1_data["sources"], *leg2_data["sources"], *ocm_data["sources"]],
            "transport_options": [
                {
                    "id": "alpine_ev_drive",
                    "name": "阿尔卑斯纯电租车自驾",
                    "template": "flight_rental",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-d1",
                            "role": "intercity",
                            "mode": "rental_car",
                            "route_id": "route-d1-alpine",
                            "vehicle_id": "veh-eu-ev-suv",
                            "day_index": 1,
                            "date": "2026-10-01",
                        },
                        {
                            "id": "leg-d2",
                            "role": "intercity",
                            "mode": "rental_car",
                            "route_id": "route-d2-gotthard",
                            "vehicle_id": "veh-eu-ev-suv",
                            "day_index": 2,
                            "date": "2026-10-02",
                        },
                    ],
                }
            ],
            "daily_plans": [
                {"day_index": 1, "date": "2026-10-01", "leg_ids": ["leg-d1"]},
                {"day_index": 2, "date": "2026-10-02", "leg_ids": ["leg-d2"]},
            ],
        }

        with tempfile.TemporaryDirectory() as tmp:
            bundle_path = Path(tmp) / "overseas_ev_bundle.json"
            bundle_path.write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
            plan_res = run_cli([PY, "scripts/refuel_charge_planner.py", str(bundle_path)])

        plan = json.loads(plan_res.stdout)
        self.assertEqual(plan["schema_version"], "energy_plan.v2")
        veh_plan = plan["options"][0]["vehicles"][0]
        self.assertEqual(veh_plan["energy_bucket"], "ev")
        self.assertAlmostEqual(veh_plan["practical_range_km"], 255.0, places=1)
        self.assertEqual(veh_plan["legs"][0]["mandatory_stop_count"], 0)

        d2_leg = veh_plan["legs"][1]
        self.assertGreaterEqual(d2_leg["mandatory_stop_count"], 1)
        self.assertTrue(d2_leg["return_refuel_reminder"])

        first_stop = d2_leg["stops"][0]
        self.assertEqual(first_stop["status"], "poi_selected")
        poi = first_stop["poi"]
        self.assertIsNotNone(poi)
        self.assertEqual(poi["kind"], "charging_station")
        self.assertEqual(poi["local_name"], "Fastned Bellinzona Nord")
        self.assertEqual(poi["network"], "Fastned")
        self.assertEqual(poi["connector_types"], ["CCS2", "CHAdeMO", "Type 2"])
        self.assertEqual(poi["max_power_kw"], 300)
        self.assertIn("Operational", poi["availability_note"])
        self.assertEqual(poi["source_id"], ocm_data["sources"][0]["id"])

    def test_geoapify_route_and_fuel_poi_integrate_with_refuel_charge_planner(self) -> None:
        route_res = run_cli(
            [
                PY,
                "scripts/overseas_maps.py",
                "--provider",
                "geoapify",
                "--mode",
                "route",
                "--route-id",
                "route-par-lyo",
                "--route-mode",
                "rental_car",
                "--origin-name",
                "巴黎",
                "--origin-local-name",
                "Paris",
                "--origin-jurisdiction",
                "FR",
                "--dest-name",
                "里昂",
                "--dest-local-name",
                "Lyon",
                "--dest-jurisdiction",
                "FR",
                "--input",
                str(MAPS_FIXTURES / "geoapify_route_paris_lyon_tolls.json"),
                "--retrieved-at",
                "2026-10-02T09:00:00+02:00",
            ]
        )
        poi_res = run_cli(
            [
                PY,
                "scripts/overseas_maps.py",
                "--provider",
                "geoapify",
                "--mode",
                "poi",
                "--categories",
                "fuel",
                "--route-id",
                "route-par-lyo",
                "--km-marker",
                "430.0",
                "--input",
                str(MAPS_FIXTURES / "geoapify_places_gotthard_poi.json"),
                "--retrieved-at",
                "2026-10-02T09:05:00+02:00",
            ]
        )

        route_data = json.loads(route_res.stdout)
        poi_data = json.loads(poi_res.stdout)

        bundle = {
            "schema_version": "trip_bundle.v2",
            "trip": {
                "start_date": "2026-10-02",
                "end_date": "2026-10-02",
                "origin": {"name_zh": "巴黎", "local_name": "Paris", "jurisdiction": "FR", "timezone": "Europe/Paris"},
                "destination": {"name_zh": "里昂", "local_name": "Lyon", "jurisdiction": "FR", "timezone": "Europe/Paris"},
            },
            "daily_plan_option_id": "fr_ice_drive",
            "vehicles": [
                {
                    "id": "veh-fr-compact",
                    "ownership": "rental",
                    "vehicle_class": "compact",
                    "energy_type": "gasoline",
                }
            ],
            "routes": route_data["routes"],
            "energy_pois": poi_data["energy_pois"],
            "sources": [*route_data["sources"], *poi_data["sources"]],
            "transport_options": [
                {
                    "id": "fr_ice_drive",
                    "name": "巴黎至里昂租车自驾",
                    "template": "flight_rental",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-par-lyo",
                            "role": "intercity",
                            "mode": "rental_car",
                            "route_id": "route-par-lyo",
                            "vehicle_id": "veh-fr-compact",
                            "day_index": 1,
                            "date": "2026-10-02",
                        }
                    ],
                }
            ],
        }

        with tempfile.TemporaryDirectory() as tmp:
            bundle_path = Path(tmp) / "fr_ice_bundle.json"
            bundle_path.write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
            plan_res = run_cli([PY, "scripts/refuel_charge_planner.py", str(bundle_path)])

        plan = json.loads(plan_res.stdout)
        d1_leg = plan["options"][0]["vehicles"][0]["legs"][0]
        self.assertEqual(d1_leg["mandatory_stop_count"], 1)
        stop = d1_leg["stops"][0]
        self.assertEqual(stop["status"], "poi_selected")
        self.assertEqual(stop["poi"]["kind"], "gas_station")
        self.assertEqual(stop["poi"]["local_name"], "Shell Gotthard Nord")
        self.assertEqual(stop["poi"]["network"], "Shell")
        self.assertEqual(stop["poi"]["source_id"], poi_data["sources"][0]["id"])


if __name__ == "__main__":
    unittest.main()
