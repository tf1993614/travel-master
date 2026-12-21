"""Pure in-process seam tests for the indexed Trip Bundle v2 core (Issue #35)."""

from __future__ import annotations

import copy
import json
import unittest
from dataclasses import FrozenInstanceError
from decimal import Decimal

import trip_bundle_v2 as v2
import v1_compat
from tests.helpers import FIXTURES_DIR

MILESTONE = "all"


class TestCentralizedCatalogsAndSeverity(unittest.TestCase):
    def test_canonical_catalogs_match_domain_contract(self) -> None:
        self.assertEqual(
            v2.V2_SOURCE_REF_KEYS,
            (
                "source_id",
                "poi_source_id",
                "toll_source_id",
                "fare_source_id",
                "fuel_price_source_id",
                "charge_price_source_id",
            ),
        )
        self.assertEqual(
            v2.CANONICAL_COMPONENTS,
            (
                "tickets",
                "ticket_taxes_and_baggage",
                "hub_transfers",
                "hotels",
                "rental",
                "driving_energy",
                "tolls",
                "passes",
                "parking",
                "local_transit",
                "entry_and_option_fees",
                "meals",
                "misc",
            ),
        )
        self.assertEqual(set(v2.COMPONENT_LABELS_ZH.keys()), set(v2.CANONICAL_COMPONENTS))
        self.assertEqual(
            v2.PROFILE_LABELS_ZH,
            {
                "balanced": "均衡优先",
                "budget_first": "省钱优先",
                "time_first": "省时优先",
                "low_fatigue": "低疲劳优先",
            },
        )
        self.assertEqual(
            v2.FATIGUE_LABELS_ZH,
            {
                "none": "无驾驶",
                "low": "低疲劳",
                "moderate": "中等疲劳",
                "high": "高疲劳",
                "extreme": "极高疲劳",
            },
        )
        self.assertEqual(
            v2.FATIGUE_SHORT_LABELS_ZH,
            {
                "none": "无驾驶",
                "low": "低",
                "moderate": "中",
                "high": "高",
                "extreme": "极高",
            },
        )
        self.assertEqual(v2.TRUNK_ROLES, frozenset({"outbound", "intercity", "return"}))
        self.assertEqual(v2.HUB_TRANSFER_ROLES, frozenset({"airport_transfer", "station_transfer"}))

    def test_collect_v2_source_refs_recurses_scalars_and_lists(self) -> None:
        payload = {
            "routes": [
                {"source_id": "src-r1", "toll_source_id": "src-toll"},
                {"fuel_price_source_id": "", "charge_price_source_id": "src-chg"},
            ],
            "hotels": [{"poi_source_id": "src-poi", "fare_source_id": "src-fare"}],
            "daily_plans": [
                {
                    "energy": {"source_ids": ["src-e1", "", None, "src-e2"]},
                    "travel_prep": {"verified_source_ids": ["src-v1"]},
                }
            ],
        }
        self.assertEqual(
            v2.collect_v2_source_refs(payload),
            {"src-r1", "src-toll", "src-chg", "src-poi", "src-fare", "src-e1", "src-e2", "src-v1"},
        )

    def test_normalize_risk_severity_handles_explicit_critical_and_code_defaults(self) -> None:
        self.assertEqual(v2.normalize_risk_severity({"severity": "critical"}), "high")
        self.assertEqual(v2.normalize_risk_severity({"severity": "HIGH"}), "high")
        self.assertEqual(v2.normalize_risk_severity({"severity": "low"}), "low")
        self.assertEqual(v2.normalize_risk_severity({"severity": "info"}), "info")
        self.assertEqual(v2.normalize_risk_severity({"code": v2.RISK_OPTION_NOT_APPLICABLE}), "info")
        self.assertEqual(v2.normalize_risk_severity({"code": v2.RISK_RENTAL_VEHICLE_ASSUMED}), "info")
        self.assertEqual(v2.normalize_risk_severity({"code": v2.RISK_SELF_TRANSFER_TIGHT}), "high")
        self.assertEqual(v2.normalize_risk_severity({"code": v2.RISK_DRIVER_LICENSE_INELIGIBLE}), "high")
        self.assertEqual(v2.normalize_risk_severity({"code": "unknown_custom_code"}), "medium")
        self.assertEqual(v2.normalize_risk_severity({"severity": "bogus", "code": v2.RISK_OPTION_NOT_APPLICABLE}), "info")
        self.assertEqual(v2.normalize_risk_severity("critical"), "high")
        self.assertEqual(v2.normalize_risk_severity(None, code=v2.RISK_EXTREME_DRIVING_FATIGUE), "high")


class TestIndexedPoolsAndImmutability(unittest.TestCase):
    def test_load_trip_bundle_indexes_valid_v2_and_preserves_readonly_raw(self) -> None:
        raw = json.loads((FIXTURES_DIR / "v2" / "cn_ev_multiday_hangzhou.json").read_text(encoding="utf-8"))
        original_title = raw["trip"]["title"]
        bundle = v2.load_trip_bundle(raw)

        self.assertTrue(bundle.root_valid)
        self.assertTrue(bundle.is_v2)
        self.assertFalse(bundle.is_v1)
        self.assertEqual(bundle.settlement_currency, "CNY")
        self.assertEqual(bundle.travel_regions, ("mainland_china",))
        self.assertEqual(bundle.anomalies, ())
        self.assertEqual(len(bundle.sources), len(raw["sources"]))
        self.assertEqual(len(bundle.vehicles), len(raw["vehicles"]))
        self.assertEqual(len(bundle.routes), len(raw["routes"]))
        self.assertEqual(len(bundle.tickets), len(raw["tickets"]))
        self.assertEqual(len(bundle.hotels), len(raw["hotels"]))
        self.assertEqual(len(bundle.options), len(raw["transport_options"]))
        self.assertEqual(len(bundle.daily_plans), len(raw["daily_plans"]))
        self.assertEqual(len(bundle.risks), len(raw["risks"]))

        # Mutating caller input does NOT affect loaded immutable TripBundle
        raw["trip"]["title"] = "MUTATED"
        self.assertEqual(bundle.trip_raw["title"], original_title)

        # Dataclass and .raw records are strictly read-only
        with self.assertRaises(FrozenInstanceError):
            bundle.settlement_currency = "USD"  # type: ignore[misc]
        with self.assertRaises(TypeError):
            bundle.raw["trip"] = {}  # type: ignore[index]
        with self.assertRaises(TypeError):
            bundle.trip_raw["title"] = "hack"  # type: ignore[index]
        first_route = bundle.routes.items[0]
        with self.assertRaises(TypeError):
            first_route.raw["distance_km"] = 999  # type: ignore[index]
        with self.assertRaises(TypeError):
            bundle.routes.by_id["hack"] = first_route  # type: ignore[index]

        # .raw remains dict/json/deepcopy compatible for downstream callers
        self.assertIsInstance(first_route.raw, dict)
        self.assertEqual(json.loads(json.dumps(first_route.raw))["id"], first_route.id)
        cloned = copy.deepcopy(first_route.raw)
        cloned["distance_km"] = 12345
        self.assertNotEqual(first_route.raw["distance_km"], 12345)

    def test_load_trip_bundle_handles_adapted_v1_fixture(self) -> None:
        raw_v1 = json.loads((FIXTURES_DIR / "sample_mcp_bundle.json").read_text(encoding="utf-8"))
        adapted = v1_compat.adapt_bundle_v1_to_v2(raw_v1)
        bundle = v2.TripBundle.from_raw(adapted)

        self.assertTrue(bundle.root_valid)
        self.assertTrue(bundle.is_v2)
        self.assertEqual(bundle.anomalies, ())
        self.assertIn("self_drive", bundle.options)
        self.assertIn("hsr", bundle.options)
        self.assertIn("hybrid", bundle.options)
        self.assertIsNotNone(bundle.primary_option())

    def test_load_trip_bundle_never_crashes_on_non_object_root(self) -> None:
        for bad_root in (None, [1, 2, 3], "oops", 42):
            with self.subTest(bad_root=bad_root):
                bundle = v2.load_trip_bundle(bad_root)
                self.assertFalse(bundle.root_valid)
                self.assertEqual(bundle.settlement_currency, "CNY")
                self.assertEqual(len(bundle.routes), 0)
                self.assertTrue(any(a.kind == "non_object_root" for a in bundle.anomalies))

    def test_indexed_pools_capture_all_structural_anomalies_with_first_seen_id_wins(self) -> None:
        malformed = {
            "schema_version": v2.SCHEMA_VERSION_V2,
            "trip": {
                "currency": "NOT-A-CUR",
                "origin": {"name_zh": "上海", "jurisdiction": "INVALID", "timezone": "Not/A_TZ"},
                "destinations": "not-a-list",
                "start_date": "bad-date",
                "end_date": 12345,
                "days": "three",
                "travelers": "two",
                "travel_regions": ["mars"],
                "border_crossing": {"type": "bogus"},
            },
            "sources": "not-a-list",
            "routes": [
                "not-an-object",
                {"mode": "driving", "distance_km": "abc"},  # missing_id
                {"id": 999, "mode": "driving"},  # non_string_id
                {"id": True, "mode": "driving"},  # non_string_id (bool)
                {"id": "r-dup", "mode": "driving", "distance_km": 111},  # first-seen wins
                {"id": "r-dup", "mode": "driving", "distance_km": 222},  # duplicate_id
            ],
            "tickets": [
                {
                    "id": "t-bad-ts",
                    "depart_at": "2026-99-99T99:00:00",
                    "arrive_at": "invalid",
                    "duration_min": "nan",
                }
            ],
            "vehicles": [
                {"id": "v-bad", "ownership": "spaceship", "usable_range_km": "NaN", "reserve_ratio": 9.9}
            ],
            "transport_options": [
                "not-an-option",
                {
                    "id": "opt-1",
                    "name": "Bad Option",
                    "template": "self_drive",
                    "applicability": "applicable",
                    "legs": [
                        123,
                        {"mode": "driving", "buffer_min": "abc", "day_index": "bad"},
                        {"id": "leg-dup", "mode": "driving", "route_id": "r-dup"},
                        {"id": "leg-dup", "mode": "driving", "route_id": "r-dup"},
                    ],
                    "passes": "not-a-list",
                },
            ],
        }

        bundle = v2.load_trip_bundle(malformed)
        self.assertTrue(bundle.root_valid)
        self.assertEqual(bundle.settlement_currency, "CNY")

        # sources non_list_pool
        self.assertTrue(bundle.sources.present)
        self.assertFalse(bundle.sources.is_list)
        self.assertEqual([a.kind for a in bundle.sources.anomalies], ["non_list_pool"])

        # routes anomalies & first-seen wins
        route_kinds = [a.kind for a in bundle.routes.anomalies]
        self.assertEqual(
            route_kinds,
            ["non_object_entry", "missing_id", "non_string_id", "non_string_id", "duplicate_id"],
        )
        # All 5 dict entries preserved in items; only first r-dup wins in by_id
        self.assertEqual(len(bundle.routes.items), 5)
        self.assertEqual(list(bundle.routes.by_id.keys()), ["r-dup"])
        self.assertEqual(bundle.routes.get("r-dup").raw["distance_km"], 111)

        # Malformed timestamps / vehicle specs recorded without crashing
        tkt = bundle.tickets.get("t-bad-ts")
        self.assertIsNotNone(tkt)
        self.assertIsNone(tkt.depart_at_utc)
        self.assertIsNotNone(tkt.depart_at_error)
        self.assertIsNone(tkt.arrive_at_utc)
        self.assertIsNotNone(tkt.arrive_at_error)

        veh = bundle.vehicles.get("v-bad")
        self.assertIsNotNone(veh)
        self.assertIsNone(veh.specs)
        self.assertIsNotNone(veh.specs_error)

        # Per-option sub-pool anomalies bubble up to bundle.anomalies
        opt = bundle.options.get("opt-1")
        self.assertIsNotNone(opt)
        self.assertEqual(
            [a.kind for a in opt.legs.anomalies],
            ["non_object_entry", "missing_id", "duplicate_id"],
        )
        self.assertEqual([a.kind for a in opt.passes.anomalies], ["non_list_pool"])
        self.assertTrue(any(a.pool == "transport_options[opt-1].legs" for a in bundle.anomalies))
        self.assertTrue(any(a.pool == "transport_options[opt-1].passes" for a in bundle.anomalies))

    def test_adversarial_missing_dest_name_zh_non_list_driving_ids_and_non_finite_ints_never_crash(self) -> None:
        import validate_trip_bundle

        # 1. Partial bundle omitting destinations[].name_zh or using non-string name_zh must never crash
        for bad_dest in ({"jurisdiction": "JP"}, {"jurisdiction": "JP", "name_zh": 123}, {"jurisdiction": "JP", "name_zh": None}):
            partial = {
                "schema_version": v2.SCHEMA_VERSION_V2,
                "trip": {
                    "origin": {"jurisdiction": "CN"},
                    "destinations": [bad_dest],
                },
            }
            tb = v2.load_trip_bundle(partial)
            self.assertEqual(tb.border_crossing_type, "international")
            self.assertEqual(tb.travel_regions, ("mainland_china", "overseas"))

            errors, _warnings = validate_trip_bundle.validate_bundle(partial)
            self.assertTrue(errors, "partial bundle must report validation errors rather than crashing")

        # 2. OptionView.resolve_schedule_date must guard non-list/tuple driving.leg_ids & driving.route_ids
        bad_sched_raw = {
            "schema_version": v2.SCHEMA_VERSION_V2,
            "trip": {
                "currency": "CNY",
                "start_date": "2026-08-01",
                "end_date": "2026-08-02",
            },
            "daily_plan_option_id": "opt-1",
            "routes": [{"id": "r-1", "mode": "driving", "distance_km": 100}],
            "transport_options": [
                {
                    "id": "opt-1",
                    "name": "Opt 1",
                    "template": "self_drive",
                    "applicability": "applicable",
                    "legs": [
                        {"id": "l", "mode": "driving", "role": "outbound", "route_id": "r"},
                        {"id": "leg-1", "mode": "driving", "role": "return", "route_id": "r-1"},
                    ],
                }
            ],
            "daily_plans": [
                {
                    "day_index": 1,
                    "date": "2026-08-01",
                    "driving": {"leg_ids": 12345, "route_ids": 67890},
                },
                {
                    "day_index": 2,
                    "date": "2026-08-02",
                    "driving": {"leg_ids": "leg-1", "route_ids": "r-1"},
                },
            ],
        }
        tb_sched = v2.load_trip_bundle(bad_sched_raw)
        opt_view = tb_sched.option_view("opt-1")
        assert opt_view is not None
        # Neither crashing on int nor iterating characters ('l' from 'leg-1', 'r' from 'r-1')
        self.assertEqual(opt_view.resolve_schedule_date("l"), (None, None))
        self.assertEqual(opt_view.resolve_schedule_date("leg-1"), (None, None))

        # 3. Non-finite floats (inf / -inf / nan) in integer fields must never raise OverflowError / ValueError
        non_finite_raw = {
            "schema_version": v2.SCHEMA_VERSION_V2,
            "trip": {
                "currency": "CNY",
                "days": float("inf"),
                "travelers": float("nan"),
                "rooms": float("-inf"),
            },
            "transport_options": [
                {
                    "id": "opt-nf",
                    "name": "NF",
                    "template": "self_drive",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-nf",
                            "mode": "driving",
                            "role": "outbound",
                            "day_index": float("inf"),
                            "buffer_min": float("nan"),
                        }
                    ],
                }
            ],
            "daily_plans": [{"day_index": float("-inf"), "date": "2026-08-01"}],
            "risks": [{"code": "x", "day_index": float("inf")}],
        }
        tb_nf = v2.load_trip_bundle(non_finite_raw)
        self.assertEqual(tb_nf.travelers, 1)
        self.assertEqual(tb_nf.rooms, 1)
        self.assertIsNone(tb_nf.options.get("opt-nf").legs.get("leg-nf").local_day_index)
        self.assertIsNone(tb_nf.options.get("opt-nf").legs.get("leg-nf").buffer.explicit_buffer_min)
        self.assertIsNone(tb_nf.daily_plans.items[0].day_index)
        self.assertIsNone(tb_nf.risks.items[0].day_index)

    def test_idl_ticket_fields_applicable_route_filtering_applicability_default_and_shared_helpers(self) -> None:
        from datetime import date

        raw = {
            "schema_version": v2.SCHEMA_VERSION_V2,
            "trip": {
                "currency": "CNY",
                "origin": {"name_zh": "上海", "jurisdiction": "CN", "timezone": "Asia/Shanghai"},
                "destinations": [{"name_zh": "旧金山", "jurisdiction": "US", "timezone": "America/Los_Angeles"}],
            },
            "vehicles": [
                {"id": "veh-rent", "ownership": "rental", "energy_type": "gasoline", "vehicle_class": "compact"}
            ],
            "routes": [
                {"id": "r-shared", "mode": "driving", "distance_km": 100},
            ],
            "tickets": [
                {
                    "id": "t-east-idl",
                    "transport_type": "flight",
                    "depart_at": "2026-08-01T14:00:00+08:00",
                    "arrive_at": "2026-08-01T11:00:00-07:00",
                },
                {
                    "id": "t-west-idl",
                    "transport_type": "flight",
                    "depart_at": "2026-08-05T13:00:00-07:00",
                    "arrive_at": "2026-08-07T17:00:00+08:00",
                },
                {
                    "id": "t-normal",
                    "transport_type": "flight",
                    "depart_at": "2026-08-01T08:00:00+08:00",
                    "arrive_at": "2026-08-01T12:00:00+09:00",
                },
            ],
            "transport_options": [
                {
                    "id": "opt-omitted-app",
                    "name": "Omitted Applicability",
                    "template": "flight_rental",
                    # omits applicability -> defaults to "applicable"
                    "legs": [
                        {
                            "id": "leg-rent",
                            "role": "in_destination",
                            "mode": "rental_car",
                            "route_id": "r-shared",
                            "origin": {"name_zh": "旧金山", "jurisdiction": "US", "timezone": "America/Los_Angeles"},
                            "destination": {"name_zh": "蒙特雷", "jurisdiction": "US", "timezone": "America/Los_Angeles"},
                        },
                        {
                            "id": "leg-flight",
                            "role": "outbound",
                            "mode": "flight",
                            "ticket_id": "t-east-idl",
                        },
                    ],
                },
                {
                    "id": "opt-excluded",
                    "name": "Excluded Option",
                    "template": "self_drive",
                    "applicability": "not_applicable",
                    "not_applicable_reason": "Excluded",
                    "legs": [
                        {
                            "id": "leg-excluded",
                            "role": "outbound",
                            "mode": "driving",
                            "route_id": "r-shared",
                            "origin": {"name_zh": "东京", "jurisdiction": "JP", "timezone": "Asia/Tokyo"},
                            "destination": {"name_zh": "大阪", "jurisdiction": "JP", "timezone": "Asia/Tokyo"},
                        }
                    ],
                },
            ],
        }
        tb = v2.load_trip_bundle(raw)

        # 1. IDL metadata computed once on ResolvedTicket
        t_east = tb.tickets.get("t-east-idl")
        t_west = tb.tickets.get("t-west-idl")
        t_norm = tb.tickets.get("t-normal")
        assert t_east is not None and t_west is not None and t_norm is not None
        self.assertEqual(t_east.utc_offset_delta_hours, -15.0)
        self.assertEqual(t_east.idl_crossing_direction, "eastbound")
        self.assertEqual(t_east.local_day_delta, 0)
        self.assertEqual(t_west.utc_offset_delta_hours, 15.0)
        self.assertEqual(t_west.idl_crossing_direction, "westbound")
        self.assertEqual(t_west.local_day_delta, 2)
        self.assertEqual(t_norm.utc_offset_delta_hours, 1.0)
        self.assertIsNone(t_norm.idl_crossing_direction)

        # 2. legs_by_route_id excludes not_applicable options so route.jurisdictions isn't polluted by JP
        r_shared = tb.routes.get("r-shared")
        assert r_shared is not None
        self.assertEqual(r_shared.jurisdictions, ("US",))
        self.assertEqual(r_shared.travel_regions, ("overseas",))

        # 3. Omitted applicability defaults to "applicable"; rental_vehicle_key exposed on ResolvedLeg
        opt_app = tb.option_view("opt-omitted-app")
        assert opt_app is not None
        self.assertEqual(opt_app.applicability, "applicable")
        self.assertTrue(opt_app.is_applicable)
        self.assertEqual(opt_app.legs.get("leg-rent").rental_vehicle_key, "veh-rent")
        self.assertIsNone(opt_app.legs.get("leg-flight").rental_vehicle_key)

        # 4. Public parse_iso_date & removal of dead _decimal_to_plain_str alias
        self.assertEqual(v2.parse_iso_date("2026-08-01"), date(2026, 8, 1))
        self.assertIsNone(v2.parse_iso_date("not-a-date"))
        self.assertFalse(hasattr(v2, "_decimal_to_plain_str"))


class TestStrictUniquenessVehicleResolution(unittest.TestCase):
    def _bundle_with_vehicles(self, vehicles: list[dict], legs: list[dict]) -> v2.TripBundle:
        return v2.load_trip_bundle(
            {
                "schema_version": v2.SCHEMA_VERSION_V2,
                "trip": {"currency": "CNY"},
                "vehicles": vehicles,
                "transport_options": [
                    {
                        "id": "opt-test",
                        "name": "Test Option",
                        "template": "self_drive",
                        "applicability": "applicable",
                        "legs": legs,
                    }
                ],
            }
        )

    def test_explicit_vehicle_id_does_exact_lookup_without_fallthrough(self) -> None:
        bundle = self._bundle_with_vehicles(
            vehicles=[
                {"id": "veh-own", "ownership": "owned", "energy_type": "gasoline"},
                {"id": "veh-rent", "ownership": "rental", "energy_type": "gasoline"},
            ],
            legs=[
                {"id": "leg-exact-ok", "mode": "driving", "role": "outbound", "vehicle_id": "veh-own"},
                {"id": "leg-exact-mismatch", "mode": "driving", "role": "intercity", "vehicle_id": "veh-rent"},
                {"id": "leg-unknown", "mode": "driving", "role": "return", "vehicle_id": "veh-ghost"},
            ],
        )
        opt = bundle.option_view("opt-test")
        assert opt is not None

        ok = opt.legs.get("leg-exact-ok").vehicle
        self.assertEqual(ok.status, "resolved")
        self.assertEqual(ok.vehicle.id, "veh-own")
        self.assertEqual(ok.required_ownership, "owned")
        self.assertFalse(ok.ownership_mismatch)

        mismatch = opt.legs.get("leg-exact-mismatch").vehicle
        self.assertEqual(mismatch.status, "resolved")
        self.assertEqual(mismatch.vehicle.id, "veh-rent")
        self.assertTrue(mismatch.ownership_mismatch)

        unknown = opt.legs.get("leg-unknown").vehicle
        self.assertEqual(unknown.status, "unknown_id")
        self.assertIsNone(unknown.vehicle)
        self.assertEqual(unknown.requested_id, "veh-ghost")
        self.assertFalse(unknown.ownership_mismatch)

    def test_omitted_vehicle_id_infers_unique_ownership_and_rejects_ambiguity(self) -> None:
        # 1 owned + 1 rental -> both resolve uniquely without ambiguity
        unique_bundle = self._bundle_with_vehicles(
            vehicles=[
                {"id": "veh-own-1", "ownership": "owned", "energy_type": "ev"},
                {"id": "veh-rent-1", "ownership": "rental", "energy_type": "gasoline"},
            ],
            legs=[
                {"id": "leg-drive", "mode": "driving", "role": "outbound"},
                {"id": "leg-rent", "mode": "rental_car", "role": "in_destination"},
                {"id": "leg-flight", "mode": "flight", "role": "return"},
            ],
        )
        opt = unique_bundle.option_view("opt-test")
        assert opt is not None

        self.assertEqual(opt.legs.get("leg-drive").vehicle.status, "resolved")
        self.assertEqual(opt.legs.get("leg-drive").vehicle.vehicle.id, "veh-own-1")
        self.assertFalse(opt.legs.get("leg-drive").vehicle.ownership_mismatch)

        self.assertEqual(opt.legs.get("leg-rent").vehicle.status, "resolved")
        self.assertEqual(opt.legs.get("leg-rent").vehicle.vehicle.id, "veh-rent-1")
        self.assertFalse(opt.legs.get("leg-rent").vehicle.ownership_mismatch)

        self.assertEqual(opt.legs.get("leg-flight").vehicle.status, "missing")
        self.assertIsNone(opt.legs.get("leg-flight").vehicle.required_ownership)

        # 2 owned + 2 rental -> omitted vehicle_id MUST resolve as ambiguous, NEVER pick first!
        ambig_bundle = self._bundle_with_vehicles(
            vehicles=[
                {"id": "veh-own-1", "ownership": "owned"},
                {"id": "veh-own-2", "ownership": "owned"},
                {"id": "veh-rent-1", "ownership": "rental"},
                {"id": "veh-rent-2", "ownership": "rental"},
            ],
            legs=[
                {"id": "leg-drive", "mode": "driving", "role": "outbound"},
                {"id": "leg-rent", "mode": "rental_car", "role": "in_destination"},
            ],
        )
        ambig_opt = ambig_bundle.option_view("opt-test")
        assert ambig_opt is not None

        drive_res = ambig_opt.legs.get("leg-drive").vehicle
        self.assertEqual(drive_res.status, "ambiguous")
        self.assertIsNone(drive_res.vehicle)
        self.assertEqual(drive_res.candidate_ids, ("veh-own-1", "veh-own-2"))

        rent_res = ambig_opt.legs.get("leg-rent").vehicle
        self.assertEqual(rent_res.status, "ambiguous")
        self.assertIsNone(rent_res.vehicle)
        self.assertEqual(rent_res.candidate_ids, ("veh-rent-1", "veh-rent-2"))

    def test_sole_vehicle_surfaces_ownership_mismatch_while_multi_wrong_ownership_is_missing(self) -> None:
        # 1 owned vehicle total, rental_car leg omits vehicle_id -> sole vehicle with ownership_mismatch=True
        sole_bundle = self._bundle_with_vehicles(
            vehicles=[{"id": "veh-sole-own", "ownership": "owned"}],
            legs=[{"id": "leg-rent", "mode": "rental_car", "role": "in_destination"}],
        )
        sole_res = sole_bundle.option_view("opt-test").legs.get("leg-rent").vehicle
        self.assertEqual(sole_res.status, "resolved")
        self.assertEqual(sole_res.vehicle.id, "veh-sole-own")
        self.assertTrue(sole_res.ownership_mismatch)

        # 2 owned vehicles, 0 rentals, rental_car leg omits vehicle_id -> missing (not ambiguous, not sole)
        wrong_multi = self._bundle_with_vehicles(
            vehicles=[
                {"id": "veh-own-1", "ownership": "owned"},
                {"id": "veh-own-2", "ownership": "owned"},
            ],
            legs=[{"id": "leg-rent", "mode": "rental_car", "role": "in_destination"}],
        )
        wrong_res = wrong_multi.option_view("opt-test").legs.get("leg-rent").vehicle
        self.assertEqual(wrong_res.status, "missing")
        self.assertIsNone(wrong_res.vehicle)
        self.assertFalse(wrong_res.ownership_mismatch)

        # 0 vehicles -> missing
        empty_bundle = self._bundle_with_vehicles(
            vehicles=[],
            legs=[{"id": "leg-drive", "mode": "driving", "role": "outbound"}],
        )
        empty_res = empty_bundle.option_view("opt-test").legs.get("leg-drive").vehicle
        self.assertEqual(empty_res.status, "missing")
        self.assertIsNone(empty_res.vehicle)


class TestGeographyConnectionsBuffersAndHandover(unittest.TestCase):
    def test_route_geography_unions_transit_and_linked_leg_jurisdictions(self) -> None:
        raw = {
            "schema_version": v2.SCHEMA_VERSION_V2,
            "trip": {
                "currency": "CNY",
                "travel_regions": ["mainland_china"],
            },
            "routes": [
                {
                    "id": "r-alpine",
                    "mode": "rental_car",
                    "origin": {"name_zh": "慕尼黑", "jurisdiction": "DE", "timezone": "Europe/Berlin"},
                    "destination": {"name_zh": "苏黎世", "jurisdiction": "CH", "timezone": "Europe/Zurich"},
                    "transit_jurisdictions": ["AT"],
                    "distance_km": 320,
                    "duration_min": 240,
                },
                {
                    "id": "r-hmt",
                    "mode": "driving",
                    "travel_regions": ["mainland_china"],
                    "distance_km": 40,
                    "duration_min": 50,
                },
                {
                    "id": "r-fallback",
                    "mode": "driving",
                    "distance_km": 20,
                    "duration_min": 30,
                },
            ],
            "transport_options": [
                {
                    "id": "opt-1",
                    "name": "Drive",
                    "template": "flight_rental",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-alpine",
                            "role": "intercity",
                            "mode": "rental_car",
                            "route_id": "r-alpine",
                            "destination": {"name_zh": "米兰", "jurisdiction": "IT", "timezone": "Europe/Rome"},
                        },
                        {
                            "id": "leg-hmt",
                            "role": "outbound",
                            "mode": "driving",
                            "route_id": "r-hmt",
                            "origin": {"name_zh": "深圳", "jurisdiction": "CN", "timezone": "Asia/Shanghai"},
                            "destination": {"name_zh": "香港", "jurisdiction": "HK", "timezone": "Asia/Hong_Kong"},
                        },
                    ],
                }
            ],
        }
        bundle = v2.load_trip_bundle(raw)
        alpine = bundle.routes.get("r-alpine")
        self.assertEqual(alpine.jurisdictions, ("DE", "CH", "AT", "IT"))
        self.assertEqual(alpine.travel_regions, ("overseas",))

        hmt = bundle.routes.get("r-hmt")
        self.assertEqual(hmt.jurisdictions, ("CN", "HK"))
        self.assertEqual(hmt.travel_regions, ("mainland_china", "overseas"))

        fb = bundle.routes.get("r-fallback")
        self.assertEqual(fb.jurisdictions, ())
        self.assertEqual(fb.travel_regions, ("mainland_china",))

        # Standalone route geography helpers remain callable directly
        self.assertEqual(
            v2.extract_route_jurisdictions(raw["routes"][0], raw["transport_options"][0]["legs"][:1]),
            ["DE", "CH", "AT", "IT"],
        )
        self.assertEqual(
            v2.effective_route_travel_regions(raw["routes"][1], ["mainland_china"], raw["transport_options"][0]["legs"][1:]),
            ["mainland_china", "overseas"],
        )

    def test_hotel_travel_region_follows_exact_five_step_priority(self) -> None:
        raw = {
            "schema_version": v2.SCHEMA_VERSION_V2,
            "trip": {
                "currency": "CNY",
                "origin": {"name_zh": "上海", "local_name": "Shanghai", "jurisdiction": "CN", "timezone": "Asia/Shanghai"},
                "destinations": [
                    {"name_zh": "东京", "local_name": "Shinjuku", "jurisdiction": "JP", "timezone": "Asia/Tokyo"},
                    {"name_zh": "北京", "local_name": "Beijing", "jurisdiction": "CN", "timezone": "Asia/Shanghai"},
                ],
                "travel_regions": ["mainland_china", "overseas"],
            },
            "hotels": [
                {"id": "h-step1", "name": "Step1", "jurisdiction": "JP", "travel_region": "mainland_china"},
                {"id": "h-step2", "name": "Step2", "travel_region": "overseas"},
                {"id": "h-step3-id", "name": "Step3ById"},
                {"id": "h-step3-src", "name": "Step3BySrc", "source_id": "src-h3"},
                {"id": "h-step4", "name": "Prince Hotel", "city": "Shinjuku"},
                {"id": "h-step5-ambig", "name": "Mystery Lodge"},
            ],
            "daily_plans": [
                {
                    "day_index": 1,
                    "date": "2026-06-01",
                    "base_place": {"name_zh": "香港", "jurisdiction": "HK", "timezone": "Asia/Hong_Kong"},
                    "lodging": {"type": "hotel", "hotel_id": "h-step3-id"},
                },
                {
                    "day_index": 2,
                    "date": "2026-06-02",
                    "base_place": {"name_zh": "杭州", "jurisdiction": "CN", "timezone": "Asia/Shanghai"},
                    "lodging": {"type": "hotel", "source_id": "src-h3"},
                },
            ],
        }
        bundle = v2.load_trip_bundle(raw)
        self.assertEqual(bundle.hotels.get("h-step1").travel_region, "overseas")
        self.assertEqual(bundle.hotels.get("h-step2").travel_region, "overseas")
        self.assertEqual(bundle.hotels.get("h-step3-id").travel_region, "overseas")
        self.assertEqual(bundle.hotels.get("h-step3-src").travel_region, "mainland_china")
        self.assertEqual(bundle.hotels.get("h-step4").travel_region, "overseas")
        self.assertIsNone(bundle.hotels.get("h-step5-ambig").travel_region)

        # Step 5a: single unique destination region wins over mixed trip_regions (CN origin -> JP dest)
        cn_to_jp = v2.load_trip_bundle(
            {
                "schema_version": v2.SCHEMA_VERSION_V2,
                "trip": {
                    "origin": {"name_zh": "上海", "jurisdiction": "CN", "timezone": "Asia/Shanghai"},
                    "destinations": [{"name_zh": "大阪", "jurisdiction": "JP", "timezone": "Asia/Tokyo"}],
                    "travel_regions": ["mainland_china", "overseas"],
                },
                "hotels": [{"id": "h-dest", "name": "Unlabeled Hotel"}],
            }
        )
        self.assertEqual(cn_to_jp.hotels.get("h-dest").travel_region, "overseas")

        # Step 5b: single trip_regions fallback when destinations lack jurisdiction
        single_reg = v2.load_trip_bundle(
            {
                "schema_version": v2.SCHEMA_VERSION_V2,
                "trip": {"travel_regions": ["mainland_china"]},
                "hotels": [{"id": "h-trip", "name": "Local Inn"}],
            }
        )
        self.assertEqual(single_reg.hotels.get("h-trip").travel_region, "mainland_china")

    def test_leg_connections_preserve_actual_vs_effective_wait_and_drive_buffers(self) -> None:
        raw = {
            "schema_version": v2.SCHEMA_VERSION_V2,
            "trip": {"currency": "CNY"},
            "tickets": [
                {
                    "id": "t1",
                    "transport_type": "flight",
                    "depart_at": "2026-07-01T08:00:00+08:00",
                    "arrive_at": "2026-07-01T12:00:00+08:00",
                    "duration_min": 240,
                },
                {
                    "id": "t2",
                    "transport_type": "flight",
                    "depart_at": "2026-07-01T13:45:00+08:00",  # +105 min after t1
                    "arrive_at": "2026-07-02T01:00:00+08:00",  # overnight!
                    "duration_min": 675,
                },
                {
                    "id": "t3",
                    "transport_type": "flight",
                    "depart_at": "2026-07-02T00:25:00+08:00",  # -35 min overlap with t2!
                    "arrive_at": "2026-07-02T03:00:00+08:00",
                    "duration_min": 155,
                },
                {
                    "id": "t4-no-ts",
                    "transport_type": "rail",
                    "duration_min": 90,
                },
                {
                    "id": "t5-far",
                    "transport_type": "flight",
                    "depart_at": "2026-07-05T10:00:00+08:00",  # >1440 min later
                    "arrive_at": "2026-07-05T12:00:00+08:00",
                    "duration_min": 120,
                },
            ],
            "transport_options": [
                {
                    "id": "opt-conn",
                    "name": "Connected Flights",
                    "template": "flight_transit",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-1",
                            "role": "outbound",
                            "mode": "flight",
                            "ticket_id": "t1",
                            "border_crossing": {"type": "international"},
                        },
                        {
                            "id": "leg-2",
                            "role": "outbound",
                            "mode": "flight",
                            "ticket_id": "t2",
                            "border_crossing": {"type": "international"},
                            # implicit same-direction trunk connection!
                        },
                        {
                            "id": "leg-3",
                            "role": "outbound",
                            "mode": "flight",
                            "ticket_id": "t3",
                            "border_crossing": {"type": "international"},
                            "connection": {"min_connection_min": 90, "is_self_transfer": True},
                        },
                        {
                            "id": "leg-4",
                            "role": "intercity",
                            "mode": "rail",
                            "ticket_id": "t4-no-ts",
                            "overnight": True,
                            "connection": {"min_connection_min": 60, "actual_connection_min": 75},
                        },
                        {
                            "id": "leg-5",
                            "role": "outbound",
                            "mode": "flight",
                            "ticket_id": "t5-far",
                        },
                    ],
                }
            ],
        }
        bundle = v2.load_trip_bundle(raw)
        opt = bundle.option_view("opt-conn")
        assert opt is not None

        # leg-1 -> leg-2: implicit same-direction trunk (+105 min)
        c2 = opt.legs.get("leg-2").connection
        self.assertIsNotNone(c2)
        self.assertFalse(c2.is_explicit)
        self.assertTrue(c2.is_same_direction_trunk)
        self.assertEqual(c2.actual_wait_min, 105)
        self.assertEqual(c2.effective_wait_min, 105)
        self.assertTrue(c2.connected_for_validation)
        self.assertTrue(c2.connected_for_costing)

        # leg-2 -> leg-3: explicit connection with -35 min negative overlap!
        c3 = opt.legs.get("leg-3").connection
        self.assertIsNotNone(c3)
        self.assertTrue(c3.is_explicit)
        self.assertTrue(c3.is_self_transfer)
        self.assertEqual(c3.actual_wait_min, -35)
        self.assertIsNone(c3.effective_wait_min)
        self.assertEqual(c3.min_connection_min, 90)
        self.assertTrue(c3.connected_for_validation)
        self.assertFalse(c3.connected_for_costing)

        # leg-3 -> leg-4: explicit connection without timestamps -> distinct actual (75) vs effective (60)
        c4 = opt.legs.get("leg-4").connection
        self.assertIsNotNone(c4)
        self.assertEqual(c4.actual_wait_min, 75)
        self.assertEqual(c4.effective_wait_min, 60)
        self.assertTrue(c4.connected_for_validation)
        self.assertTrue(c4.connected_for_costing)

        # leg-5: separate journey (>1440 min, no explicit connection) -> None
        self.assertIsNone(opt.legs.get("leg-5").connection)

        # Decomposed international flight buffers respect connections:
        # leg-1 connects to leg-2 (to_next only -> pre buffer: floor 90, rec 150)
        b1 = opt.legs.get("leg-1").buffer
        self.assertEqual((b1.effective_floor_min, b1.effective_recommended_min, b1.default_costing_buffer_min), (90, 150, 150))
        # leg-2 connects from leg-1 AND to leg-3 (validation: both -> 0, 0; costing: from_prev only since c3 not connected_for_costing -> post 60!)
        b2 = opt.legs.get("leg-2").buffer
        self.assertEqual((b2.effective_floor_min, b2.effective_recommended_min), (0, 0))
        self.assertEqual(b2.default_costing_buffer_min, 60)
        # leg-3 connects from leg-2 (val) and to leg-4 (val+cost): validation -> 0, 0; costing -> pre 150!
        b3 = opt.legs.get("leg-3").buffer
        self.assertEqual((b3.effective_floor_min, b3.effective_recommended_min), (0, 0))
        self.assertEqual(b3.default_costing_buffer_min, 150)

        # Overnight count: leg-2 (via ticket dates) + leg-4 (via overnight=True) = 2
        self.assertEqual(opt.overnight_legs_count, 2)

    def test_rental_handover_bounds_and_per_leg_handover_buffers(self) -> None:
        raw = {
            "schema_version": v2.SCHEMA_VERSION_V2,
            "trip": {"currency": "CNY"},
            "vehicles": [
                {"id": "veh-rent-a", "ownership": "rental", "energy_type": "gasoline"},
                {"id": "veh-rent-b", "ownership": "rental", "energy_type": "gasoline"},
            ],
            "transport_options": [
                {
                    "id": "opt-rental",
                    "name": "Multi-Leg Rental",
                    "template": "flight_rental",
                    "applicability": "applicable",
                    "legs": [
                        {"id": "leg-a1", "role": "in_destination", "mode": "rental_car", "vehicle_id": "veh-rent-a"},
                        {"id": "leg-a2", "role": "in_destination", "mode": "rental_car", "vehicle_id": "veh-rent-a"},
                        {"id": "leg-a3", "role": "in_destination", "mode": "rental_car", "vehicle_id": "veh-rent-a"},
                        {"id": "leg-b1", "role": "in_destination", "mode": "rental_car", "vehicle_id": "veh-rent-b"},
                    ],
                }
            ],
        }
        bundle = v2.load_trip_bundle(raw)
        opt = bundle.option_view("opt-rental")
        assert opt is not None

        self.assertEqual(
            dict(opt.rental_handover_bounds),
            {"veh-rent-a": ("leg-a1", "leg-a3"), "veh-rent-b": ("leg-b1", "leg-b1")},
        )
        self.assertEqual(opt.first_rental_leg_ids, frozenset({"leg-a1", "leg-b1"}))
        self.assertEqual(opt.last_rental_leg_ids, frozenset({"leg-a3", "leg-b1"}))

        # Pickup only (first): floor 15, rec 30
        self.assertEqual(
            (opt.legs.get("leg-a1").buffer.effective_floor_min, opt.legs.get("leg-a1").buffer.effective_recommended_min),
            (15, 30),
        )
        # Middle day: floor 0, rec 0
        self.assertEqual(
            (opt.legs.get("leg-a2").buffer.effective_floor_min, opt.legs.get("leg-a2").buffer.effective_recommended_min),
            (0, 0),
        )
        # Return only (last): floor 10, rec 15
        self.assertEqual(
            (opt.legs.get("leg-a3").buffer.effective_floor_min, opt.legs.get("leg-a3").buffer.effective_recommended_min),
            (10, 15),
        )
        # Single rental leg (both first & last): floor 25, rec 45
        self.assertEqual(
            (opt.legs.get("leg-b1").buffer.effective_floor_min, opt.legs.get("leg-b1").buffer.effective_recommended_min),
            (25, 45),
        )


class TestOptionViewAndDailyPlanDecoupling(unittest.TestCase):
    def test_applicable_hotels_trip_fees_and_cost_input_overrides(self) -> None:
        raw = {
            "schema_version": v2.SCHEMA_VERSION_V2,
            "trip": {"currency": "CNY"},
            "cost_inputs": {
                "parking_per_day": {"amount": "40", "currency": "CNY"},
                "local_transit_per_day": {"amount": "30", "currency": "CNY"},
                "by_option": {
                    "opt-a": {
                        "parking_per_day": {"amount": "80", "currency": "CNY"},
                        "local_transit_per_day": None,
                    }
                },
            },
            "hotels": [
                {"id": "h-shared", "name": "Shared Hotel"},
                {"id": "h-a", "name": "Hotel A", "option_ids": ["opt-a"]},
                {"id": "h-b", "name": "Hotel B", "option_ids": ["opt-b"]},
            ],
            "trip_fees": [
                {"id": "fee-visa", "name": "Visa"},
                {"id": "fee-b", "name": "Option B Fee", "option_ids": ["opt-b"]},
            ],
            "transport_options": [
                {"id": "opt-a", "name": "A", "template": "self_drive", "applicability": "applicable", "legs": []},
                {"id": "opt-b", "name": "B", "template": "hsr", "applicability": "applicable", "legs": []},
            ],
        }
        bundle = v2.load_trip_bundle(raw)
        opt_a = bundle.option_view("opt-a")
        opt_b = bundle.option_view("opt-b")
        assert opt_a is not None and opt_b is not None

        self.assertEqual([h.id for h in opt_a.applicable_hotels], ["h-shared", "h-a"])
        self.assertEqual([h.id for h in opt_b.applicable_hotels], ["h-shared", "h-b"])
        self.assertEqual([f.id for f in opt_a.applicable_trip_fees], ["fee-visa"])
        self.assertEqual([f.id for f in opt_b.applicable_trip_fees], ["fee-visa", "fee-b"])

        # Per-option override vs top-level fallback vs explicit None fallback vs default
        val_p, is_ovr_p = opt_a.cost_input("parking_per_day")
        self.assertEqual(val_p["amount"], "80")
        self.assertTrue(is_ovr_p)

        val_lt, is_ovr_lt = opt_a.cost_input("local_transit_per_day")
        self.assertEqual(val_lt["amount"], "30")
        self.assertFalse(is_ovr_lt)

        val_b, is_ovr_b = opt_b.cost_input("parking_per_day")
        self.assertEqual(val_b["amount"], "40")
        self.assertFalse(is_ovr_b)

        self.assertEqual(opt_b.cost_input("missing_key", default="fallback"), ("fallback", False))
        self.assertEqual(bundle.cost_input("parking_per_day", option_id="opt-a")[1], True)
        self.assertEqual(bundle.cost_input("parking_per_day")[1], False)

    def test_leg_local_day_date_strictly_decoupled_from_daily_plans_per_adr_0002(self) -> None:
        raw = {
            "schema_version": v2.SCHEMA_VERSION_V2,
            "trip": {"currency": "CNY", "start_date": "2026-08-01", "end_date": "2026-08-04"},
            "daily_plan_option_id": "opt-primary",
            "routes": [
                {"id": "r-shared", "mode": "driving", "distance_km": 150, "duration_min": 120},
            ],
            "transport_options": [
                {
                    "id": "opt-primary",
                    "name": "Primary",
                    "template": "flight_rental",
                    "applicability": "applicable",
                    "legs": [
                        {"id": "leg-p1", "role": "outbound", "mode": "flight"},
                        {"id": "leg-p2", "role": "in_destination", "mode": "rental_car", "route_id": "r-shared"},
                    ],
                },
                {
                    "id": "opt-unchosen",
                    "name": "Unchosen",
                    "template": "self_drive",
                    "applicability": "applicable",
                    "legs": [
                        {"id": "leg-u-shared", "role": "outbound", "mode": "driving", "route_id": "r-shared"},
                        {"id": "leg-u-day2", "role": "in_destination", "mode": "driving", "day_index": 2},
                        {"id": "leg-u-date", "role": "return", "mode": "driving", "date": "2026-08-04"},
                    ],
                },
            ],
            "daily_plans": [
                {"day_index": 1, "date": "2026-08-01", "leg_ids": ["leg-p1"]},
                # Primary option has an IDL date jump on day 2 -> 2026-08-03
                {"day_index": 2, "date": "2026-08-03", "driving": {"route_id": "r-shared"}},
            ],
        }
        bundle = v2.load_trip_bundle(raw)
        opt_primary = bundle.option_view("opt-primary")
        opt_unchosen = bundle.option_view("opt-unchosen")
        assert opt_primary is not None and opt_unchosen is not None

        # Leg-local attributes NEVER read daily_plans even on the primary option
        leg_p1 = opt_primary.legs.get("leg-p1")
        leg_p2 = opt_primary.legs.get("leg-p2")
        self.assertIsNone(leg_p1.local_day_index)
        self.assertIsNone(leg_p1.local_date)
        self.assertIsNone(leg_p2.local_day_index)
        self.assertIsNone(leg_p2.local_date)

        # Explicit resolve_schedule_date consults daily_plans for the bound primary option
        self.assertEqual(opt_primary.resolve_schedule_date(leg_p1), (1, "2026-08-01"))
        self.assertEqual(opt_primary.resolve_schedule_date("leg-p2"), (2, "2026-08-03"))

        # Unchosen option is 100% decoupled from primary option's daily_plans!
        self.assertEqual(opt_unchosen.resolve_schedule_date("leg-u-shared"), (None, None))
        # Derives 2026-08-02 strictly from trip.start_date (NOT 2026-08-03 from primary's IDL daily_plans!)
        self.assertEqual(opt_unchosen.resolve_schedule_date("leg-u-day2"), (2, "2026-08-02"))
        # Derives day_index=4 strictly from trip.start_date
        self.assertEqual(opt_unchosen.resolve_schedule_date("leg-u-date"), (4, "2026-08-04"))

        # Unpinned bundle (no daily_plan_option_id): daily_plans applies
        unpinned_raw = copy.deepcopy(raw)
        unpinned_raw.pop("daily_plan_option_id")
        unpinned_bundle = v2.load_trip_bundle(unpinned_raw)
        unpinned_opt = unpinned_bundle.option_view("opt-unchosen")
        assert unpinned_opt is not None
        self.assertEqual(unpinned_opt.resolve_schedule_date("leg-u-shared"), (2, "2026-08-03"))


class TestScopedRiskQueries(unittest.TestCase):
    def test_explicit_non_magic_scoped_risk_matching_and_severity_ranks(self) -> None:
        raw = {
            "schema_version": v2.SCHEMA_VERSION_V2,
            "trip": {"currency": "CNY"},
            "transport_options": [
                {"id": "opt-1", "name": "Opt 1", "template": "flight_rental", "applicability": "applicable", "legs": []},
                {"id": "opt-2", "name": "Opt 2", "template": "hsr", "applicability": "applicable", "legs": []},
            ],
            "risks": [
                {
                    "code": v2.RISK_SELF_TRANSFER_TIGHT,
                    "severity": "critical",
                    "option_id": "opt-1",
                    "leg_id": "leg-a",
                    "title": "Tight connection",
                },
                {
                    "code": v2.RISK_EV_CHARGING_POI_UNAVAILABLE,
                    "option_id": "opt-1",
                    "vehicle_id": "veh-ev",
                    "route_id": "r-1",
                    # omits severity -> inferred high via RISK_CODE_SEVERITY
                },
                {
                    "code": v2.RISK_TOLL_ESTIMATE_UNVERIFIED,
                    "severity": "medium",
                    # unscoped wildcard!
                },
                {
                    "code": v2.RISK_EXTREME_DRIVING_FATIGUE,
                    "severity": "high",
                    "day_index": 3,
                    "date": "2026-08-03",
                    "jurisdiction": "de",
                },
                {
                    "code": "unrelated_note",
                    "severity": "high",
                    "details": "self_transfer 自助中转 非联程",  # prose only -> must NOT match!
                },
                {
                    "code": v2.RISK_OVERSEAS_POI_UNVERIFIED,
                    "severity": "medium",
                    "hotel_id": "h-1",
                    "ticket_id": "t-1",
                },
            ],
        }
        bundle = v2.load_trip_bundle(raw)
        opt1 = bundle.option_view("opt-1")
        opt2 = bundle.option_view("opt-2")
        assert opt1 is not None and opt2 is not None

        # Canonical code + critical severity satisfies min_severity="high" & "critical" while normalizing display to "high"
        matches = bundle.matching_risks(
            v2.RISK_CODES_SELF_TRANSFER,
            option_id="opt-1",
            leg_id="leg-a",
            min_severity="high",
        )
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].severity, "high")
        self.assertEqual(matches[0].raw_severity, "critical")
        self.assertTrue(
            bundle.has_risk(v2.RISK_SELF_TRANSFER_TIGHT, option_id="opt-1", leg_id="leg-a", min_severity="critical")
        )
        # Narrowly leg-scoped risk MUST NOT waive broader option-wide or unscoped checks
        self.assertFalse(bundle.has_risk(v2.RISK_SELF_TRANSFER_TIGHT, option_id="opt-1", min_severity="critical"))
        self.assertFalse(bundle.has_risk(v2.RISK_SELF_TRANSFER_TIGHT))
        self.assertFalse(bundle.has_risk(v2.RISK_SELF_TRANSFER_TIGHT, option_id="opt-2", min_severity="high"))
        self.assertFalse(bundle.has_risk(v2.RISK_SELF_TRANSFER_TIGHT, option_id="opt-1", leg_id="leg-b"))

        # Inferred high severity satisfies min_severity="high", NOT "critical"
        self.assertTrue(
            opt1.has_risk(
                v2.RISK_EV_CHARGING_POI_UNAVAILABLE,
                vehicle_id="veh-ev",
                route_id="r-1",
                leg_id="leg-any-wildcard",
                min_severity="high",
            )
        )
        self.assertFalse(opt1.has_risk(v2.RISK_EV_CHARGING_POI_UNAVAILABLE, min_severity="critical"))
        self.assertFalse(opt2.has_risk(v2.RISK_EV_CHARGING_POI_UNAVAILABLE))

        # Unscoped wildcard matches any option / route / leg AND unscoped bundle-level checks
        self.assertTrue(bundle.has_risk(v2.RISK_TOLL_ESTIMATE_UNVERIFIED, min_severity="medium"))
        self.assertTrue(opt2.has_risk(v2.RISK_TOLL_ESTIMATE_UNVERIFIED, route_id="r-any", min_severity="medium"))
        self.assertFalse(opt2.has_risk(v2.RISK_TOLL_ESTIMATE_UNVERIFIED, min_severity="high"))

        # day_index, date, jurisdiction, hotel_id, ticket_id scope filtering
        self.assertTrue(
            bundle.has_risk(
                v2.RISK_EXTREME_DRIVING_FATIGUE,
                day_index=3,
                date="2026-08-03",
                jurisdiction="DE",
                min_severity="high",
            )
        )
        self.assertFalse(bundle.has_risk(v2.RISK_EXTREME_DRIVING_FATIGUE))
        self.assertFalse(bundle.has_risk(v2.RISK_EXTREME_DRIVING_FATIGUE, day_index=4))
        self.assertFalse(bundle.has_risk(v2.RISK_EXTREME_DRIVING_FATIGUE, jurisdiction="FR"))
        self.assertTrue(bundle.has_risk(v2.RISK_OVERSEAS_POI_UNVERIFIED, hotel_id="h-1", ticket_id="t-1"))
        self.assertFalse(bundle.has_risk(v2.RISK_OVERSEAS_POI_UNVERIFIED, hotel_id="h-1"))
        self.assertFalse(bundle.has_risk(v2.RISK_OVERSEAS_POI_UNVERIFIED, hotel_id="h-2"))

        # Non-magic: prose keywords in unrelated_note do NOT trigger RISK_CODES_SELF_TRANSFER
        self.assertEqual(len(bundle.matching_risks(v2.RISK_CODES_SELF_TRANSFER)), 1)

        # Empty codes iterable matches nothing; codes=None matches all matching scope
        self.assertEqual(bundle.matching_risks([]), ())
        self.assertEqual(len(bundle.matching_risks(None, min_severity="high")), 4)

        # Invalid min_severity or invalid jurisdiction filter raises ValueError
        with self.assertRaises(ValueError):
            bundle.has_risk(v2.RISK_SELF_TRANSFER_TIGHT, min_severity="invalid_level")
        for bad_jur in ("INVALID", "", "123", "A"):
            with self.assertRaises(ValueError):
                bundle.matching_risks(v2.RISK_VIGNETTE_REQUIRED, jurisdiction=bad_jur)
            with self.assertRaises(ValueError):
                bundle.has_risk(v2.RISK_VIGNETTE_REQUIRED, jurisdiction=bad_jur)


class TestFxSettlementOnTripBundle(unittest.TestCase):
    def test_zero_spread_direct_reciprocal_multihop_rejection_and_per_bucket_rounding(self) -> None:
        raw = {
            "schema_version": v2.SCHEMA_VERSION_V2,
            "trip": {"currency": "CNY"},
            "fx_rates": [
                {"base": "EUR", "quote": "CNY", "rate": "7.805", "source_id": "src-fx-eur"},
                {"base": "CNY", "quote": "USD", "rate": "0.125", "source_id": "src-fx-usd"},  # exact reciprocal: 1 USD = 8 CNY
                # Multi-hop trap: JPY -> USD exists and CNY -> USD exists, but NO direct/reciprocal JPY <-> CNY
                {"base": "JPY", "quote": "USD", "rate": "0.0065", "source_id": "src-fx-jpy-usd"},
            ],
        }
        bundle = v2.load_trip_bundle(raw)

        # Direct & exact reciprocal conversion
        eur_rate, eur_snap, eur_mode = bundle.lookup_fx_rate("EUR")
        self.assertEqual(eur_rate, Decimal("7.805"))
        self.assertEqual(eur_mode, "direct")
        self.assertEqual(eur_snap["source_id"], "src-fx-eur")

        usd_amt, usd_snap = bundle.convert_money({"amount": "10", "currency": "USD"}, quantize=True)
        self.assertEqual(usd_amt, Decimal("80.00"))
        self.assertEqual(usd_snap["source_id"], "src-fx-usd")

        # Multi-hop JPY -> USD -> CNY MUST be rejected!
        with self.assertRaises(v2.FxRateMissingError):
            bundle.lookup_fx_rate("JPY")
        with self.assertRaises(v2.FxRateMissingError):
            bundle.convert_money({"amount": "1000", "currency": "JPY"})

        # Full-precision intra-bucket accumulation + single ROUND_HALF_UP per bucket:
        # tickets: 1.00 EUR + 1.00 EUR = 7.805 + 7.805 = 15.610 -> 15.61 (NOT 7.81 + 7.81 = 15.62!)
        # hotels: 1.00 EUR = 7.805 -> ROUND_HALF_UP -> 7.81
        # meals: point=10 USD (80.00 CNY), range=[8 USD (64.00), 12 USD (96.00)]
        settlement = bundle.settle_buckets(
            {
                "tickets": [
                    {"amount": "1.00", "currency": "EUR"},
                    {"amount": "1.00", "currency": "EUR"},
                ],
                "hotels": [
                    v2.SettlementItem(amount=Decimal("1.00"), currency="EUR"),
                ],
                "meals": [
                    v2.SettlementItem(
                        amount=Decimal("10"),
                        currency="USD",
                        min_amount=Decimal("8"),
                        max_amount=Decimal("12"),
                    ),
                ],
                "misc": [
                    v2.SettlementItem(amount=Decimal("0"), currency="CNY"),
                ],
            }
        )
        self.assertEqual(settlement.settlement_currency, "CNY")
        self.assertEqual(dict(settlement.components), {"tickets": "15.61", "hotels": "7.81", "meals": "80.00"})
        self.assertEqual(settlement.total, "103.42")
        self.assertEqual(settlement.total_dec, Decimal("103.42"))
        self.assertEqual(settlement.total_min, "87.42")
        self.assertEqual(settlement.total_max, "119.42")
        self.assertEqual(
            {k: dict(v) for k, v in settlement.original_currency_components.items()},
            {
                "tickets": {"EUR": "2.00"},
                "hotels": {"EUR": "1.00"},
                "meals": {"USD": "10.00"},
            },
        )
        self.assertEqual(dict(settlement.original_currency_totals), {"EUR": "3.00", "USD": "10.00"})
        self.assertEqual([fx["source_id"] for fx in settlement.used_fx], ["src-fx-eur", "src-fx-usd"])
        self.assertEqual(settlement.missing_fx_pairs, ())

        # Missing FX in non-strict mode records missing_fx_pairs cleanly; strict_fx=True raises
        missing_res = bundle.settle_buckets(
            {"tickets": [{"amount": "1000", "currency": "JPY"}]},
            strict_fx=False,
        )
        self.assertEqual(missing_res.missing_fx_pairs, (("JPY", "CNY"),))
        self.assertEqual(missing_res.total, "0.00")

        with self.assertRaises(v2.FxRateMissingError):
            bundle.settle_buckets({"tickets": [{"amount": "1000", "currency": "JPY"}]}, strict_fx=True)

    def test_settlement_respects_iso4217_zero_and_three_decimal_currencies(self) -> None:
        jpy_bundle = v2.load_trip_bundle({"schema_version": v2.SCHEMA_VERSION_V2, "trip": {"currency": "JPY"}})
        res_jpy = jpy_bundle.settle_buckets({"tickets": [v2.SettlementItem(amount=Decimal("10.5"), currency="JPY")]})
        self.assertEqual(res_jpy.total, "11")
        self.assertEqual(dict(res_jpy.components), {"tickets": "11"})

        kwd_bundle = v2.load_trip_bundle({"schema_version": v2.SCHEMA_VERSION_V2, "trip": {"currency": "KWD"}})
        res_kwd = kwd_bundle.settle_buckets({"tickets": [v2.SettlementItem(amount=Decimal("1.2345"), currency="KWD")]})
        self.assertEqual(res_kwd.total, "1.235")
        self.assertEqual(dict(res_kwd.components), {"tickets": "1.235"})


class TestAllFixturesAndScalarPrimitivePreservation(unittest.TestCase):
    def test_all_v2_and_adapted_v1_fixtures_load_cleanly_with_zero_anomalies(self) -> None:
        v2_fixture_names = (
            "cn_ev_multiday_hangzhou.json",
            "cn_flight_rental_sanya.json",
            "hmt_hsr_hk_macao.json",
            "overseas_degraded_idl_us.json",
            "overseas_jp_redline_tokyo_osaka.json",
            "overseas_schengen_openjaw_drive.json",
        )
        for name in v2_fixture_names:
            with self.subTest(fixture=name):
                raw = json.loads((FIXTURES_DIR / "v2" / name).read_text(encoding="utf-8"))
                bundle = v2.load_trip_bundle(raw)
                self.assertEqual(bundle.anomalies, ())
                self.assertEqual(bundle.missing_source_refs, ())
                primary = bundle.primary_option()
                self.assertIsNotNone(primary)
                self.assertTrue(primary.is_applicable)
                for opt in bundle.applicable_options():
                    for leg in opt.driving_legs:
                        self.assertEqual(leg.vehicle.status, "resolved", f"{name} {opt.id}/{leg.id}")
                        self.assertFalse(leg.vehicle.ownership_mismatch, f"{name} {opt.id}/{leg.id}")
                for hotel in bundle.hotels:
                    self.assertIn(hotel.travel_region, v2.TRAVEL_REGIONS, f"{name} hotel {hotel.id}")

        # Schengen fixture driving leg geo unions route transit_jurisdictions (e.g. AT/CH/DE/FR)
        schengen_raw = json.loads((FIXTURES_DIR / "v2" / "overseas_schengen_openjaw_drive.json").read_text(encoding="utf-8"))
        schengen = v2.load_trip_bundle(schengen_raw)
        all_drive_jurs = {
            jur
            for opt in schengen.applicable_options()
            for leg in opt.driving_legs
            for jur in leg.geo.jurisdictions
        }
        self.assertIn("CH", all_drive_jurs)
        self.assertIn("FR", all_drive_jurs)
        self.assertIn("IT", all_drive_jurs)

        # Adapted v1 fixture also loads cleanly with zero anomalies
        v1_raw = json.loads((FIXTURES_DIR / "sample_mcp_bundle.json").read_text(encoding="utf-8"))
        v1_bundle = v2.load_trip_bundle(v1_compat.adapt_bundle_v1_to_v2(v1_raw))
        self.assertEqual(v1_bundle.anomalies, ())
        self.assertEqual(v1_bundle.missing_source_refs, ())

    def test_leg_geo_includes_linked_route_transit_jurisdictions_and_missing_source_refs_detected(self) -> None:
        raw = {
            "schema_version": v2.SCHEMA_VERSION_V2,
            "trip": {"currency": "CNY"},
            "sources": [{"id": "src-ok", "provider": "tomtom", "label": "ok", "retrieved_at": "2026-01-01", "details": "ok"}],
            "routes": [
                {
                    "id": "r-trans",
                    "mode": "rental_car",
                    "origin": {"name_zh": "慕尼黑", "jurisdiction": "DE", "timezone": "Europe/Berlin"},
                    "destination": {"name_zh": "苏黎世", "jurisdiction": "CH", "timezone": "Europe/Zurich"},
                    "transit_jurisdictions": ["AT"],
                    "source_id": "src-missing",
                }
            ],
            "transport_options": [
                {
                    "id": "opt-1",
                    "name": "Drive",
                    "template": "flight_rental",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-1",
                            "role": "intercity",
                            "mode": "rental_car",
                            "route_id": "r-trans",
                            "origin": {"name_zh": "慕尼黑", "jurisdiction": "DE", "timezone": "Europe/Berlin"},
                            "destination": {"name_zh": "苏黎世", "jurisdiction": "CH", "timezone": "Europe/Zurich"},
                        }
                    ],
                }
            ],
        }
        bundle = v2.load_trip_bundle(raw)
        leg = bundle.option_view("opt-1").legs.get("leg-1")
        self.assertEqual(leg.geo.origin_jurisdiction, "DE")
        self.assertEqual(leg.geo.destination_jurisdiction, "CH")
        self.assertEqual(leg.geo.jurisdictions, ("DE", "CH", "AT"))
        self.assertEqual(bundle.missing_source_refs, ("src-missing",))

    def test_standalone_scalar_primitives_remain_directly_callable(self) -> None:
        place = v2.normalize_place("上海", default_jurisdiction="CN")
        self.assertEqual(place["jurisdiction"], "CN")
        self.assertEqual(v2.travel_region_for_jurisdiction("JP"), v2.TRAVEL_REGION_OVERSEAS)
        self.assertEqual(v2.make_money("12.30", "usd"), {"amount": "12.30", "currency": "USD"})
        self.assertEqual(v2.parse_money({"amount": "50", "currency": "EUR"}), (Decimal("50"), "EUR"))
        self.assertEqual(v2.default_leg_buffer_spec("flight", "international")["total_min"], 210)
        specs = v2.resolve_vehicle_specs({"id": "v1", "ownership": "rental", "vehicle_class": "suv", "energy_type": "ev"})
        self.assertEqual(specs["spec_source"], "conservative_default")
        self.assertEqual(v2.parse_iso_to_utc("2026-06-01T08:00:00+08:00").hour, 0)


if __name__ == "__main__":
    unittest.main()
