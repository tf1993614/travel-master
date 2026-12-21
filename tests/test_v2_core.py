"""Unit and CLI contract tests for Trip Bundle v2 core, provider registry, and normalizers."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from tests.helpers import FIXTURES_DIR, PY, ROOT, run_cli

MILESTONE = "m1"


class TestProviderRegistryCLI(unittest.TestCase):
    def test_list_json_includes_approved_providers_attributions_and_blacklist(self) -> None:
        res = run_cli([PY, "scripts/provider_registry.py", "--list", "--json"])
        payload = json.loads(res.stdout)

        # Human-readable text CLI modes also succeed without error
        text_list = run_cli([PY, "scripts/provider_registry.py", "--list"])
        self.assertIn("open_meteo", text_list.stdout)
        text_check = run_cli([PY, "scripts/provider_registry.py", "--check", "Open-Meteo"])
        self.assertIn("ALLOWED", text_check.stdout)
        self.assertIn("CC BY 4.0", text_check.stdout)

        providers = {item["provider_id"]: item for item in payload["providers"]}
        self.assertIn("amap", providers)
        self.assertEqual(providers["amap"]["regions"], ["mainland_china"])
        self.assertIn("12306", providers)
        self.assertIn("flyai", providers)
        self.assertIn("open_meteo", providers)
        self.assertIn("CC BY 4.0", providers["open_meteo"]["attribution_required"])
        self.assertIn("open_er_api", providers)
        self.assertTrue(providers["open_er_api"]["attribution_required"])
        self.assertIn("geoapify", providers)
        self.assertTrue(providers["geoapify"]["attribution_required"])

        blacklisted = {item["provider_id"] for item in payload["blacklisted"]}
        for banned in (
            "amadeus_self_service",
            "db_transport_rest",
            "server-google-maps",
            "passport_index_dataset",
            "fast_flights",
            "fli",
            "flightticketmcp",
        ):
            self.assertIn(banned, blacklisted)

    def test_check_approved_provider_and_aliases_and_region_capability_gates(self) -> None:
        # Alias resolution + attribution check
        res = run_cli([PY, "scripts/provider_registry.py", "--check", "Open-Meteo", "--json"])
        data = json.loads(res.stdout)
        self.assertEqual(data["status"], "allowed")
        self.assertEqual(data["provider_id"], "open_meteo")
        self.assertIn("CC BY 4.0", data["attribution_required"])

        # Fliggy FlyAI must resolve to flyai and NOT be falsely caught by blacklisted "fli"
        res_flyai = run_cli([PY, "scripts/provider_registry.py", "--check", "Fliggy FlyAI", "--json"])
        flyai_data = json.loads(res_flyai.stdout)
        self.assertEqual(flyai_data["status"], "allowed")
        self.assertEqual(flyai_data["provider_id"], "flyai")

        # Amap allowed in mainland_china, disallowed in overseas
        res_amap_cn = run_cli(
            [
                PY,
                "scripts/provider_registry.py",
                "--check",
                "Amap MCP",
                "--region",
                "mainland_china",
                "--capability",
                "maps_routing",
                "--json",
            ]
        )
        self.assertEqual(json.loads(res_amap_cn.stdout)["allowed"], True)

        res_amap_overseas = run_cli(
            [
                PY,
                "scripts/provider_registry.py",
                "--check",
                "Amap MCP",
                "--region",
                "overseas",
                "--capability",
                "maps_routing",
                "--json",
            ],
            check=False,
        )
        self.assertNotEqual(res_amap_overseas.returncode, 0)
        self.assertEqual(json.loads(res_amap_overseas.stdout)["allowed"], False)

    def test_descriptive_chinese_aliases_and_registry_attribution_verification(self) -> None:
        import provider_registry as pr

        for raw_label, expected_pid in (
            ("高德 (驾车)", "amap"),
            ("高德MCP路线", "amap"),
            ("飞猪机票", "flyai"),
            ("飞常准航班", "variflight"),
            ("携程(机票)", "tripcom_snapshot"),
        ):
            with self.subTest(raw_label=raw_label):
                resolved = pr.resolve_provider(raw_label)
                self.assertEqual(resolved["status"], "allowed")
                self.assertEqual(resolved["provider_id"], expected_pid)

        # Short ASCII blacklist tokens like "fli" must still NOT match descriptive strings
        self.assertEqual(pr.resolve_provider("Fliggy flights")["provider_id"], "flyai")

        # Registry-driven attribution token checks reject placeholder strings like "x"
        self.assertTrue(pr.provider_attribution_matches("open_meteo", "Weather data by Open-Meteo.com (CC BY 4.0)"))
        self.assertFalse(pr.provider_attribution_matches("open_meteo", "x"))
        self.assertFalse(pr.provider_attribution_matches("open_meteo", "Open-Meteo only without license"))
        self.assertTrue(pr.provider_attribution_matches("open_er_api", "Rates By Exchange Rate API"))
        self.assertFalse(pr.provider_attribution_matches("open_er_api", "x"))
        self.assertTrue(pr.provider_attribution_matches("geoapify", "Powered by Geoapify | © OpenStreetMap contributors"))
        self.assertFalse(pr.provider_attribution_matches("geoapify", "Geoapify only"))
        self.assertTrue(pr.provider_attribution_matches("tomtom_maps", "© TomTom"))
        self.assertFalse(pr.provider_attribution_matches("tomtom_maps", "x"))
        self.assertIn("高德", pr.provider_aliases("amap"))
        self.assertIn("open-meteo", pr.provider_aliases("open_meteo"))
        self.assertIn("wttr.in", pr.provider_aliases("wttr"))

        # Google Maps blocked for KR maps_routing
        res_gmaps_kr = run_cli(
            [
                PY,
                "scripts/provider_registry.py",
                "--check",
                "Google Maps Experience MCP",
                "--region",
                "overseas",
                "--capability",
                "maps_routing",
                "--jurisdiction",
                "KR",
                "--json",
            ],
            check=False,
        )
        self.assertNotEqual(res_gmaps_kr.returncode, 0)
        self.assertEqual(json.loads(res_gmaps_kr.stdout)["allowed"], False)

    def test_check_blacklisted_providers_all_rejected(self) -> None:
        banned_queries = [
            ("amadeus_self_service", "amadeus_self_service"),
            ("Amadeus Self-Service", "amadeus_self_service"),
            ("db_transport_rest", "db_transport_rest"),
            ("v6.db.transport.rest", "db_transport_rest"),
            ("server-google-maps", "server-google-maps"),
            ("@modelcontextprotocol/server-google-maps", "server-google-maps"),
            ("passport_index_dataset", "passport_index_dataset"),
            ("passport-index-dataset", "passport_index_dataset"),
            ("fast_flights", "fast_flights"),
            ("fast-flights", "fast_flights"),
            ("fli", "fli"),
            ("flightticketmcp", "flightticketmcp"),
            ("FlightTicketMCP", "flightticketmcp"),
        ]
        for query, expected_id in banned_queries:
            with self.subTest(query=query):
                res = run_cli(
                    [PY, "scripts/provider_registry.py", "--check", query, "--json"],
                    check=False,
                )
                self.assertNotEqual(res.returncode, 0)
                data = json.loads(res.stdout)
                self.assertEqual(data["status"], "blacklisted")
                self.assertEqual(data["provider_id"], expected_id)
                self.assertEqual(data["allowed"], False)
                self.assertTrue(data["reason"])

    def test_check_unknown_provider_returns_nonzero(self) -> None:
        res = run_cli(
            [PY, "scripts/provider_registry.py", "--check", "random-unknown-source", "--json"],
            check=False,
        )
        self.assertNotEqual(res.returncode, 0)
        data = json.loads(res.stdout)
        self.assertEqual(data["status"], "unknown")
        self.assertEqual(data["allowed"], False)
        self.assertIsNone(data["provider_id"])

    def test_non_pricing_toll_providers_and_portal_url_predicates(self) -> None:
        import provider_registry as pr

        # Non-pricing toll providers must remain registered map providers
        self.assertEqual(
            pr.NON_PRICING_TOLL_PROVIDERS,
            frozenset({"tomtom_maps", "geoapify", "openrouteservice", "mapbox"}),
        )
        for pid in pr.NON_PRICING_TOLL_PROVIDERS:
            self.assertIn(pid, pr.PROVIDER_REGISTRY)

        # HTTP URL validity
        self.assertTrue(pr.is_valid_http_url("https://www.nia.gov.cn/"))
        self.assertTrue(pr.is_valid_http_url("http://cs.mfa.gov.cn/path"))
        self.assertFalse(pr.is_valid_http_url(""))
        self.assertFalse(pr.is_valid_http_url(None))
        self.assertFalse(pr.is_valid_http_url("ftp://example.gov/file"))
        self.assertFalse(pr.is_valid_http_url("https://localhost/foo"))

        # Official portal domain acceptance (gov/embassy/immigration/transport/carrier)
        for good_url in (
            "https://cs.mfa.gov.cn/",
            "https://www.mofa.go.jp/j_info/visit/visa/index.html",
            "https://france-visas.gouv.fr/",
            "https://www.asfinag.at/en/toll/vignette/",
            "https://www.iatatravelcentre.com/",
            "https://www.ana.co.jp/en/jp/",
        ):
            with self.subTest(good_url=good_url):
                self.assertTrue(pr.is_official_portal_url(good_url))

        # Disallowed third-party blogs, wikis, static visa datasets, blacklisted URLs, and random hosts
        for bad_url in (
            "https://en.wikipedia.org/wiki/Visa_requirements",
            "https://www.passportindex.org/passport/china/",
            "https://github.com/ilyankou/passport-index-dataset",
            "https://www.reddit.com/r/travel/",
            "https://www.example.com/visa",
            "https://random-travel-blog.net/visa-free",
            "not-a-url",
        ):
            with self.subTest(bad_url=bad_url):
                self.assertFalse(pr.is_official_portal_url(bad_url))


class TestTripBundleV2Core(unittest.TestCase):
    def test_place_travel_region_border_crossing_and_topology(self) -> None:
        import trip_bundle_v2 as v2

        # Strict two-valued Travel Region: CN -> mainland_china, HK/MO/TW/JP/FR -> overseas
        self.assertEqual(v2.travel_region_for_jurisdiction("CN"), "mainland_china")
        for code in ("HK", "MO", "TW", "JP", "KR", "FR", "US"):
            self.assertEqual(v2.travel_region_for_jurisdiction(code), "overseas")

        # Place normalization auto-fills Asia/Shanghai for CN, requires timezone overseas
        beijing = v2.normalize_place({"name_zh": "北京", "jurisdiction": "CN"})
        self.assertEqual(beijing["timezone"], "Asia/Shanghai")
        with self.assertRaises(ValueError):
            v2.normalize_place({"name_zh": "东京", "local_name": "Tokyo", "jurisdiction": "JP"})

        hk = v2.normalize_place(
            {"name_zh": "香港", "local_name": "Hong Kong", "jurisdiction": "HK", "timezone": "Asia/Hong_Kong"}
        )
        mo = v2.normalize_place(
            {"name_zh": "澳门", "local_name": "Macao", "jurisdiction": "MO", "timezone": "Asia/Macau"}
        )
        paris = v2.normalize_place(
            {"name_zh": "巴黎", "local_name": "Paris", "jurisdiction": "FR", "timezone": "Europe/Paris"}
        )
        zurich = v2.normalize_place(
            {"name_zh": "苏黎世", "local_name": "Zurich", "jurisdiction": "CH", "timezone": "Europe/Zurich"}
        )
        milan = v2.normalize_place(
            {"name_zh": "米兰", "local_name": "Milan", "jurisdiction": "IT", "timezone": "Europe/Rome"}
        )
        shenzhen = v2.normalize_place({"name_zh": "深圳", "jurisdiction": "CN"})
        sanya = v2.normalize_place({"name_zh": "三亚", "jurisdiction": "CN"})

        # Rolled-up Travel Region set never emits cross_region
        self.assertEqual(v2.derive_travel_regions([beijing, sanya]), ["mainland_china"])
        self.assertEqual(v2.derive_travel_regions([shenzhen, hk, mo]), ["mainland_china", "overseas"])
        self.assertEqual(v2.derive_travel_regions([paris, zurich]), ["overseas"])

        # Orthogonal Border Crossing derivations
        self.assertEqual(v2.derive_border_crossing(beijing, sanya)["type"], "none")
        self.assertEqual(v2.derive_border_crossing(shenzhen, hk)["type"], "mainland_hmt")
        self.assertEqual(v2.derive_border_crossing(hk, mo)["type"], "mainland_hmt")
        self.assertEqual(v2.derive_border_crossing(paris, zurich)["type"], "schengen_internal")
        self.assertEqual(v2.derive_border_crossing(beijing, paris)["type"], "international")
        self.assertEqual(v2.derive_border_crossing("GB", "FR")["type"], "international")

        # Trip-level rollup: Shenzhen -> HK + Macao -> Shenzhen is mainland_hmt
        hmt_bc = v2.derive_trip_border_crossing(shenzhen, [hk, mo])
        self.assertEqual(hmt_bc["type"], "mainland_hmt")

        # Trip-level rollup: Beijing -> Paris -> Zurich -> Milan (open-jaw return to Beijing) is international
        eu_bc = v2.derive_trip_border_crossing(beijing, [paris, zurich, milan])
        self.assertEqual(eu_bc["type"], "international")

        # Topology derivation: round_trip vs one_way vs open_jaw + multi_city
        rt = v2.derive_trip_topology(beijing, [sanya])
        self.assertEqual(rt["trip_type"], "round_trip")
        self.assertFalse(rt["is_multi_city"])

        ow = v2.derive_trip_topology(beijing, [sanya], return_to=None)
        self.assertEqual(ow["trip_type"], "one_way")

        oj = v2.derive_trip_topology(beijing, [paris, zurich], return_to=shenzhen)
        self.assertEqual(oj["trip_type"], "open_jaw")
        self.assertTrue(oj["is_multi_city"])

    def test_money_fx_direct_reciprocal_no_multihop_and_currency_precision(self) -> None:
        import trip_bundle_v2 as v2

        fx_rates = [
            {
                "base": "EUR",
                "quote": "CNY",
                "rate": "7.85",
                "rate_date": "2026-09-01",
                "rate_type": "reference_mid",
                "source_id": "src-fx-eur-cny",
            },
            {
                "base": "CNY",
                "quote": "JPY",
                "rate": "20.0",
                "rate_date": "2026-09-01",
                "rate_type": "reference_mid",
                "source_id": "src-fx-cny-jpy",
            },
            {
                "base": "USD",
                "quote": "EUR",
                "rate": "0.92",
                "rate_date": "2026-09-01",
                "rate_type": "reference_mid",
                "source_id": "src-fx-usd-eur",
            },
        ]

        # Direct lookup: 100 EUR -> 785.00 CNY
        amt, snap = v2.convert_money({"amount": "100", "currency": "EUR"}, "CNY", fx_rates)
        self.assertEqual(amt, Decimal("785.00"))
        self.assertEqual(snap["source_id"], "src-fx-eur-cny")

        # Exact reciprocal: 1000 JPY -> 50 CNY using CNY->JPY = 20.0
        amt_jpy, snap_jpy = v2.convert_money({"amount": "1000", "currency": "JPY"}, "CNY", fx_rates)
        self.assertEqual(amt_jpy, Decimal("50"))
        self.assertEqual(snap_jpy["source_id"], "src-fx-cny-jpy")

        # Multi-hop strictly prohibited: USD -> EUR -> CNY MUST fail
        with self.assertRaises(v2.FxRateMissingError):
            v2.convert_money({"amount": "100", "currency": "USD"}, "CNY", fx_rates)

        # Currency precision and ROUND_HALF_UP (2 decimals CNY vs 0 decimals JPY/KRW/VND)
        self.assertEqual(v2.currency_decimals("CNY"), 2)
        self.assertEqual(v2.currency_decimals("EUR"), 2)
        self.assertEqual(v2.currency_decimals("HKD"), 2)
        self.assertEqual(v2.currency_decimals("JPY"), 0)
        self.assertEqual(v2.currency_decimals("KRW"), 0)
        self.assertEqual(v2.currency_decimals("VND"), 0)

        self.assertEqual(v2.format_money_amount(Decimal("12.345"), "CNY"), "12.35")
        self.assertEqual(v2.format_money_amount(Decimal("1234.5"), "JPY"), "1235")
        self.assertEqual(v2.format_money_amount(Decimal("1234.4"), "KRW"), "1234")

        # Component full-precision sum before single ROUND_HALF_UP
        # Two 1 EUR items at rate 7.854 -> 7.854 + 7.854 = 15.708 -> rounds to 15.71 (NOT 7.85 + 7.85 = 15.70)
        fine_fx = [
            {"base": "EUR", "quote": "CNY", "rate": "7.854", "rate_date": "2026-09-01", "source_id": "src-fx-1"}
        ]
        comp_total, used = v2.sum_and_round_component(
            [{"amount": "1", "currency": "EUR"}, {"amount": "1", "currency": "EUR"}],
            "CNY",
            fine_fx,
        )
        self.assertEqual(comp_total, Decimal("15.71"))
        self.assertEqual(len(used), 1)

    def test_rental_3x3_presets_and_owned_vehicle_guard(self) -> None:
        import trip_bundle_v2 as v2

        # All 3x3 rental presets verified against ADR-0005 / Issue #9 table
        expected = [
            ("gasoline", "compact", 550.0, 0.20, 440.0, "fuel_consumption_l_per_100km", 7.5),
            ("gasoline", "suv", 550.0, 0.20, 440.0, "fuel_consumption_l_per_100km", 9.5),
            ("gasoline", "mpv", 550.0, 0.20, 440.0, "fuel_consumption_l_per_100km", 10.5),
            ("hybrid", "compact", 700.0, 0.20, 560.0, "fuel_consumption_l_per_100km", 5.5),
            ("phev", "suv", 680.0, 0.20, 544.0, "fuel_consumption_l_per_100km", 6.8),
            ("hybrid", "mpv", 680.0, 0.20, 544.0, "fuel_consumption_l_per_100km", 7.5),
            ("ev", "compact", 320.0, 0.25, 240.0, "charge_consumption_kwh_per_100km", 17.0),
            ("bev", "suv", 340.0, 0.25, 255.0, "charge_consumption_kwh_per_100km", 20.0),
            ("ev", "mpv", 340.0, 0.25, 255.0, "charge_consumption_kwh_per_100km", 20.0),
        ]
        for energy_type, vclass, rng, resv, safe_rng, cons_key, cons_val in expected:
            with self.subTest(energy_type=energy_type, vehicle_class=vclass):
                resolved = v2.resolve_vehicle_specs(
                    {"id": "veh-rent", "ownership": "rental", "energy_type": energy_type, "vehicle_class": vclass}
                )
                self.assertEqual(resolved["spec_source"], "conservative_default")
                self.assertEqual(resolved["usable_range_km"], rng)
                self.assertEqual(resolved["reserve_ratio"], resv)
                self.assertEqual(resolved["effective_safe_range_km"], safe_rng)
                self.assertEqual(resolved[cons_key], cons_val)
                # Hard rule: never hardcode local fuel/charging unit prices
                self.assertIsNone(resolved.get("fuel_price_per_l"))
                self.assertIsNone(resolved.get("charge_price_per_kwh"))

        # Partial default when one field is explicitly given
        partial = v2.resolve_vehicle_specs(
            {
                "id": "veh-rent-partial",
                "ownership": "rental",
                "energy_type": "gasoline",
                "vehicle_class": "suv",
                "fuel_consumption_l_per_100km": 8.2,
            }
        )
        self.assertEqual(partial["spec_source"], "partial_default")
        self.assertEqual(partial["fuel_consumption_l_per_100km"], 8.2)
        self.assertEqual(partial["usable_range_km"], 550.0)

        # Owned vehicle guard: NEVER applies rental defaults
        owned = v2.resolve_vehicle_specs({"id": "veh-owned", "ownership": "owned", "energy_type": "ev"})
        self.assertEqual(owned["spec_source"], "explicit")
        self.assertIsNone(owned.get("usable_range_km"))
        self.assertIsNone(owned.get("charge_consumption_kwh_per_100km"))
        self.assertIn("usable_range_km", owned["missing_physical_fields"])
        with self.assertRaises(ValueError):
            v2.require_vehicle_physical_specs(owned)

        # Rental class inference: 1-3 compact, 4-5 or bulky suv, 6+ mpv
        self.assertEqual(v2.infer_rental_vehicle_class(2), "compact")
        self.assertEqual(v2.infer_rental_vehicle_class(3, bulky_luggage=True), "suv")
        self.assertEqual(v2.infer_rental_vehicle_class(4), "suv")
        self.assertEqual(v2.infer_rental_vehicle_class(6), "mpv")

    def test_zoneinfo_utc_conversion_and_buffer_tables(self) -> None:
        import trip_bundle_v2 as v2

        # Cross-timezone UTC conversion: Shanghai 10:00 (+08:00) == Tokyo 11:00 (+09:00) == 02:00 UTC
        sh_utc = v2.local_time_to_utc("2026-10-01", "10:00", "Asia/Shanghai")
        tyo_utc = v2.local_time_to_utc("2026-10-01", "11:00", "Asia/Tokyo")
        self.assertEqual(sh_utc, datetime(2026, 10, 1, 2, 0, tzinfo=timezone.utc))
        self.assertEqual(sh_utc, tyo_utc)

        # ISO-8601 offset timestamp parsing; naive timestamps rejected
        iso_utc = v2.parse_iso_to_utc("2026-10-01T08:00:00+08:00")
        self.assertEqual(iso_utc, datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc))
        with self.assertRaises(ValueError):
            v2.parse_iso_to_utc("2026-10-01T08:00:00")

        # Timeline window with overnight rollover and item-level timezone + day_offset override
        start_u, end_u = v2.parse_timeline_window_utc("2026-10-01", "23:30-01:15", "Asia/Shanghai")
        self.assertEqual(v2.utc_minutes_between(start_u, end_u), 105)
        override_start, override_end = v2.parse_timeline_window_utc(
            "2026-10-01",
            "07:00-08:30",
            "Asia/Shanghai",
            item_timezone="Asia/Tokyo",
            day_offset=1,
        )
        self.assertEqual(override_start, datetime(2026, 10, 1, 22, 0, tzinfo=timezone.utc))
        self.assertEqual(v2.utc_minutes_between(override_start, override_end), 90)

        # Shared default buffer & hard-floor table (ADR-0002 / ADR-0003: 120/210/150/40/90/30/75/45)
        self.assertEqual(v2.default_leg_buffer_spec("flight", "none")["total_min"], 120)
        self.assertEqual(v2.default_leg_buffer_spec("flight", "none")["pre_floor_min"], 60)
        self.assertEqual(v2.default_leg_buffer_spec("flight", "none")["post_floor_min"], 15)

        self.assertEqual(v2.default_leg_buffer_spec("flight", "international")["total_min"], 210)
        self.assertEqual(v2.default_leg_buffer_spec("flight", "mainland_hmt")["total_min"], 210)
        self.assertEqual(v2.default_leg_buffer_spec("flight", "schengen_internal")["total_min"], 150)

        self.assertEqual(v2.default_leg_buffer_spec("rail", "none")["total_min"], 40)
        self.assertEqual(v2.default_leg_buffer_spec("rail", "schengen_internal")["total_min"], 40)
        self.assertEqual(v2.default_leg_buffer_spec("rail", "mainland_hmt")["total_min"], 90)
        self.assertEqual(v2.default_leg_buffer_spec("rail", "international")["total_min"], 90)

        self.assertEqual(v2.default_leg_buffer_spec("ferry", "none")["total_min"], 30)
        self.assertEqual(v2.default_leg_buffer_spec("coach", "international")["total_min"], 75)
        self.assertEqual(v2.default_leg_buffer_spec("rental_car", "none")["total_min"], 45)
        self.assertEqual(v2.default_leg_buffer_spec("driving", "none")["total_min"], 0)
        self.assertEqual(v2.SELF_TRANSFER_HARD_FLOOR_MIN, 120)
        self.assertEqual(v2.SELF_TRANSFER_HIGH_RISK_THRESHOLD_MIN, 180)

    def test_v1_in_memory_adapter_non_destructive_and_upgrade_cli(self) -> None:
        import v1_compat

        raw_v1 = json.loads((FIXTURES_DIR / "sample_mcp_bundle.json").read_text(encoding="utf-8"))
        snapshot = copy.deepcopy(raw_v1)

        adapted = v1_compat.adapt_bundle_v1_to_v2(raw_v1)
        # Input must remain untouched
        self.assertEqual(raw_v1, snapshot)
        self.assertEqual(adapted["schema_version"], "trip_bundle.v2")
        self.assertEqual(v1_compat.find_legacy_fields_in_v2(adapted), [])

        # Persistent upgrade CLI produces clean v2 JSON with zero legacy fields
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "upgraded_v2.json"
            run_cli(
                [
                    PY,
                    "scripts/trip_bundle_v2.py",
                    "upgrade",
                    "fixtures/sample_mcp_bundle.json",
                    "-o",
                    str(out_path),
                    "--pretty",
                ]
            )
            upgraded = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(upgraded["schema_version"], "trip_bundle.v2")
            self.assertEqual(v1_compat.find_legacy_fields_in_v2(upgraded), [])
            self.assertNotIn("vehicle", upgraded)
            self.assertEqual(upgraded["trip"]["origin"]["jurisdiction"], "CN")
            self.assertEqual(upgraded["trip"]["origin"]["timezone"], "Asia/Shanghai")
            self.assertEqual(upgraded["trip"]["travel_regions"], ["mainland_china"])
            self.assertEqual(upgraded["trip"]["border_crossing"]["type"], "none")
            option_map = {opt["id"]: opt for opt in upgraded["transport_options"]}
            self.assertEqual(set(option_map), {"self_drive", "hsr", "hybrid"})
            self.assertEqual(option_map["hybrid"]["template"], "hsr_rental")
            self.assertTrue(all("service_no" in t and "fare" in t for t in upgraded["tickets"]))
            self.assertTrue(all("nightly_rate" in h and "poi_source_id" in h for h in upgraded["hotels"]))
            self.assertTrue(any(v["ownership"] == "owned" for v in upgraded["vehicles"]))
            self.assertTrue(any(v["ownership"] == "rental" for v in upgraded["vehicles"]))


class TestNormalizeTripRequestV2(unittest.TestCase):
    def test_structured_v2_request_produces_clean_skeleton_and_inspect_meta(self) -> None:
        import v1_compat

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "normalized_v2.json"
            res = run_cli(
                [
                    PY,
                    "scripts/normalize_trip_request.py",
                    "fixtures/v2/sample_request_v2.json",
                    "--output",
                    str(out_path),
                    "--inspect-meta",
                    "--pretty",
                ]
            )
            meta = json.loads(res.stdout)
            skeleton = json.loads(out_path.read_text(encoding="utf-8"))

            # Clean v2 skeleton on disk: no transient meta fields, no legacy v1 fields
            self.assertEqual(skeleton["schema_version"], "trip_bundle.v2")
            self.assertEqual(v1_compat.find_legacy_fields_in_v2(skeleton), [])
            for forbidden_transient in ("_meta", "meta", "derived", "recommended_profile", "mcp_profile"):
                self.assertNotIn(forbidden_transient, skeleton)

            trip = skeleton["trip"]
            self.assertEqual(trip["origin"]["timezone"], "Asia/Shanghai")
            self.assertEqual(trip["destinations"][0]["timezone"], "Asia/Shanghai")
            self.assertEqual(trip["days"], 6)
            self.assertEqual(trip["rooms"], 2)
            self.assertEqual(trip["travel_regions"], ["mainland_china"])
            self.assertEqual(trip["border_crossing"]["type"], "none")
            self.assertEqual(trip["preferences"]["priority"], "balanced")
            self.assertTrue(trip["preferences"]["needs_checked_baggage"])
            self.assertEqual(trip["preferences"]["rental_vehicle_class"], "suv")
            self.assertIn("vehicles", skeleton)
            self.assertIn("fx_rates", skeleton)
            self.assertIn("transport_options", skeleton)

            # Inspect meta printed only to stdout
            self.assertEqual(meta["schema_version"], "trip_bundle.v2")
            self.assertEqual(meta["trip_type"], "round_trip")
            self.assertTrue(meta["rooms_derived"])
            self.assertTrue(meta["priority_derived"])
            self.assertTrue(meta["needs_checked_baggage_derived"])
            self.assertEqual(meta["default_rental_vehicle_class"], "suv")
            self.assertFalse(meta["requires_travel_prep"])
            self.assertIn("origin", meta["auto_filled_timezones"])

    def test_v2_request_economy_oneway_openjaw_hmt_and_vehicle_class_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # Economy short domestic one-way for 2 pax -> budget_first, compact, no checked baggage
            short_req = Path(tmp) / "short.json"
            short_req.write_text(
                json.dumps(
                    {
                        "trip": {
                            "origin": {"name_zh": "上海", "jurisdiction": "CN"},
                            "destinations": [{"name_zh": "杭州", "jurisdiction": "CN"}],
                            "return_to": None,
                            "start_date": "2026-10-01",
                            "end_date": "2026-10-02",
                            "travelers": 2,
                            "preferences": {"budget_tier": "economy"},
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            res = run_cli([PY, "scripts/normalize_trip_request.py", str(short_req)])
            out = json.loads(res.stdout)
            self.assertIsNone(out["trip"]["return_to"])
            self.assertEqual(out["trip"]["preferences"]["priority"], "budget_first")
            self.assertFalse(out["trip"]["preferences"]["needs_checked_baggage"])
            self.assertEqual(out["trip"]["preferences"]["rental_vehicle_class"], "compact")

            # Cross-border HMT multi-city for 6 pax -> mainland_hmt, overseas in regions, checked baggage True, mpv
            hmt_req = Path(tmp) / "hmt.json"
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
                            "end_date": "2026-10-02",
                            "travelers": 6,
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            res_hmt = run_cli([PY, "scripts/normalize_trip_request.py", str(hmt_req), "--inspect-meta"])
            meta_hmt = json.loads(res_hmt.stdout)
            self.assertEqual(meta_hmt["travel_regions"], ["mainland_china", "overseas"])
            self.assertEqual(meta_hmt["border_crossing"]["type"], "mainland_hmt")
            self.assertTrue(meta_hmt["needs_checked_baggage"])
            self.assertEqual(meta_hmt["default_rental_vehicle_class"], "mpv")
            self.assertTrue(meta_hmt["requires_travel_prep"])

            # Open-jaw international multi-city trip
            openjaw_req = Path(tmp) / "openjaw.json"
            openjaw_req.write_text(
                json.dumps(
                    {
                        "trip": {
                            "origin": {"name_zh": "北京", "jurisdiction": "CN"},
                            "destinations": [
                                {"name_zh": "巴黎", "local_name": "Paris", "jurisdiction": "FR", "timezone": "Europe/Paris"},
                                {"name_zh": "苏黎世", "local_name": "Zurich", "jurisdiction": "CH", "timezone": "Europe/Zurich"},
                            ],
                            "return_to": {"name_zh": "上海", "jurisdiction": "CN"},
                            "start_date": "2026-10-01",
                            "end_date": "2026-10-09",
                            "travelers": 3,
                            "preferences": {"bulky_luggage": True},
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            res_oj = run_cli([PY, "scripts/normalize_trip_request.py", str(openjaw_req), "--inspect-meta"])
            meta_oj = json.loads(res_oj.stdout)
            self.assertEqual(meta_oj["trip_type"], "open_jaw")
            self.assertTrue(meta_oj["is_multi_city"])
            self.assertEqual(meta_oj["border_crossing"]["type"], "international")
            self.assertEqual(meta_oj["default_rental_vehicle_class"], "suv")
            self.assertIn("return_to", meta_oj["auto_filled_timezones"])

    def test_v1_flat_request_backward_compatible_and_explicit_schema_v2(self) -> None:
        # Without args, flat v1 input produces v1 shape
        res_v1 = run_cli([PY, "scripts/normalize_trip_request.py", "fixtures/sample_request.json"])
        v1_out = json.loads(res_v1.stdout)
        self.assertNotIn("schema_version", v1_out)
        self.assertEqual(v1_out["trip"]["origin"], "Guangzhou")
        self.assertEqual(v1_out["trip"]["days"], 2)
        self.assertIn("vehicle", v1_out)

        # With --schema v2, flat input upgrades cleanly to v2 skeleton
        res_v2 = run_cli([PY, "scripts/normalize_trip_request.py", "fixtures/sample_request.json", "--schema", "v2"])
        v2_out = json.loads(res_v2.stdout)
        self.assertEqual(v2_out["schema_version"], "trip_bundle.v2")
        self.assertEqual(v2_out["trip"]["origin"]["jurisdiction"], "CN")
        self.assertEqual(v2_out["trip"]["origin"]["timezone"], "Asia/Shanghai")
        self.assertNotIn("vehicle", v2_out)
        self.assertEqual(len(v2_out["vehicles"]), 1)
        self.assertEqual(v2_out["vehicles"][0]["fuel_price_per_l"], {"amount": "7.8", "currency": "CNY"})


class TestNormalizeMcpResultsV2(unittest.TestCase):
    def test_v2_fact_pools_and_registry_source_normalization(self) -> None:
        res = run_cli(
            [PY, "scripts/normalize_mcp_results.py", "fixtures/v2/sample_mcp_results_v2.json", "--pretty"]
        )
        out = json.loads(res.stdout)

        self.assertEqual(out["warnings"], [])
        source_by_id = {src["id"]: src for src in out["sources"]}

        # Route normalized with amap source
        route = out["routes"][0]
        self.assertIn(route["source_id"], source_by_id)
        self.assertEqual(source_by_id[route["source_id"]]["provider_id"], "amap")

        # Flight & rail tickets normalized with flyai and 12306 sources
        tickets = {t["id"]: t for t in out["tickets"]}
        flight_src = source_by_id[tickets["ticket-pek-syx-out"]["source_id"]]
        self.assertEqual(flight_src["provider_id"], "flyai")
        self.assertIn("CA1353", flight_src["details"])
        rail_src = source_by_id[tickets["ticket-gz-gl-rail"]["source_id"]]
        self.assertEqual(rail_src["provider_id"], "12306")

        # Hotel normalized with tripcom_snapshot source
        hotel = out["hotels"][0]
        self.assertIn(hotel["source_id"], source_by_id)
        self.assertEqual(source_by_id[hotel["source_id"]]["provider_id"], "tripcom_snapshot")

        # Vehicle fuel price + rental_terms sources synthesized
        veh = out["vehicles"][0]
        self.assertIn(veh["fuel_price_source_id"], source_by_id)
        self.assertEqual(source_by_id[veh["fuel_price_source_id"]]["provider_id"], "official_portal")
        self.assertIn(veh["rental_terms"]["source_id"], source_by_id)
        self.assertEqual(source_by_id[veh["rental_terms"]["source_id"]]["provider_id"], "tripcom_snapshot")

        # FX rate normalized with frankfurter source
        fx = out["fx_rates"][0]
        self.assertIn(fx["source_id"], source_by_id)
        self.assertEqual(source_by_id[fx["source_id"]]["provider_id"], "frankfurter")

        # Existing Open-Meteo source receives canonical provider_id and CC BY 4.0 attribution
        om_src = source_by_id["src-openmeteo-sanya-forecast"]
        self.assertEqual(om_src["provider_id"], "open_meteo")
        self.assertIn("CC BY 4.0", om_src["attribution"])

    def test_blacklisted_provider_warns_and_v1_scratch_remains_compatible(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp) / "scratch.json"
            scratch.write_text(
                json.dumps(
                    {
                        "routes": [
                            {
                                "id": "r1",
                                "origin": "Guangzhou",
                                "destination": "Guilin",
                                "distance_km": 470,
                                "duration_min": 360,
                            }
                        ],
                        "tickets": [
                            {
                                "id": "t-v1",
                                "from_station": "Guangzhou South",
                                "to_station": "Guilin North",
                                "train_no": "G2906",
                                "price_cny": 165,
                                "source_provider": "12306 MCP",
                                "retrieved_at": "2026-08-04T12:15:00+08:00",
                            },
                            {
                                "id": "t-banned",
                                "service_no": "LH123",
                                "fare": {"amount": "150", "currency": "EUR"},
                                "source_provider": "amadeus_self_service",
                                "retrieved_at": "2026-08-04T12:20:00+08:00",
                            },
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            res = run_cli([PY, "scripts/normalize_mcp_results.py", str(scratch)])
            out = json.loads(res.stdout)
            warning_codes = {w["code"] for w in out["warnings"]}
            self.assertIn("route_missing_source_metadata", warning_codes)
            self.assertIn("blacklisted_provider", warning_codes)

            v1_ticket = next(t for t in out["tickets"] if t["id"] == "t-v1")
            self.assertTrue(v1_ticket["source_id"])
            src = next(s for s in out["sources"] if s["id"] == v1_ticket["source_id"])
            self.assertEqual(src["provider_id"], "12306")
            self.assertIn("G2906", src["details"])

    def test_hotel_missing_source_metadata_emits_warning_for_partial_or_absent_meta(self) -> None:
        import normalize_mcp_results as nmr

        out = nmr.normalize(
            {
                "hotels": [
                    {
                        "id": "h-partial",
                        "name": "Partial Meta Hotel",
                        "source_provider": "Trip.com snapshot",
                    },
                    {
                        "id": "h-none",
                        "name": "No Meta Hotel",
                    },
                ]
            }
        )
        hotel_warns = [w for w in out["warnings"] if w.get("code") == "hotel_missing_source_metadata"]
        warn_ids = {w.get("id") for w in hotel_warns}
        self.assertEqual(warn_ids, {"h-partial", "h-none"})


class TestSelftestOrchestrator(unittest.TestCase):
    def test_selftest_discovery_and_milestone_filtering(self) -> None:
        import selftest

        args_default = selftest.parse_args([])
        self.assertEqual(args_default.milestone, "all")
        self.assertFalse(args_default.require_chrome)

        args_m1 = selftest.parse_args(["--milestone", "m1", "--require-chrome"])
        self.assertEqual(args_m1.milestone, "m1")
        self.assertTrue(args_m1.require_chrome)

        suite_m1 = selftest.discover_suite(milestone="m1")
        suite_all = selftest.discover_suite(milestone="all")
        suite_m2 = selftest.discover_suite(milestone="m2")
        m1_ids = {case.id() for case in selftest._iter_test_cases(suite_m1)}
        m2_ids = {case.id() for case in selftest._iter_test_cases(suite_m2)}
        all_ids = {case.id() for case in selftest._iter_test_cases(suite_all)}
        self.assertGreater(len(m1_ids), 0)
        self.assertGreater(len(m2_ids), 0)
        self.assertEqual(m1_ids | m2_ids, all_ids)
        self.assertIn(self.id(), m1_ids)
        self.assertNotIn(self.id(), m2_ids)

    def test_selftest_require_chrome_fails_when_chrome_missing_from_path(self) -> None:
        from tests.helpers import isolated_bin_env

        with isolated_bin_env(commands=()) as (no_chrome_env, _bin_dir):
            res = run_cli(
                [PY, "scripts/selftest.py", "--milestone", "m1", "--require-chrome"],
                env=no_chrome_env,
                check=False,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("chrome", (res.stderr + res.stdout).lower())

    def test_github_actions_workflow_is_zero_secret_and_runs_require_chrome(self) -> None:
        workflow_path = ROOT / ".github" / "workflows" / "selftest.yml"
        self.assertTrue(workflow_path.is_file(), "missing .github/workflows/selftest.yml")
        content = workflow_path.read_text(encoding="utf-8")
        self.assertIn("ubuntu-latest", content)
        self.assertIn("3.11", content)
        self.assertIn("python3 scripts/selftest.py --milestone all --require-chrome", content)
        self.assertNotIn("secrets.", content)


if __name__ == "__main__":
    unittest.main()
