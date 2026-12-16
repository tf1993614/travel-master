"""Unit and CLI contract tests for cost_comparison.v2 and energy_plan.v2."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.helpers import FIXTURES_DIR, PY, run_cli

MILESTONE = "m1"


def _energy_place(name_zh: str, jurisdiction: str = "CN", timezone: str = "Asia/Shanghai", local_name: str | None = None) -> dict[str, Any]:
    place: dict[str, Any] = {
        "name_zh": name_zh,
        "jurisdiction": jurisdiction,
        "timezone": timezone,
    }
    if local_name:
        place["local_name"] = local_name
    return place


def _make_energy_v2_bundle(
    *,
    vehicles: list[dict[str, Any]],
    routes: list[dict[str, Any]],
    transport_options: list[dict[str, Any]],
    daily_plan_option_id: str | None = None,
    daily_plans: list[dict[str, Any]] | None = None,
    hotels: list[dict[str, Any]] | None = None,
    energy_pois: list[dict[str, Any]] | None = None,
    risks: list[dict[str, Any]] | None = None,
    cost_comparison: dict[str, Any] | None = None,
    start_date: str = "2026-10-01",
    end_date: str = "2026-10-03",
    days: int = 3,
) -> dict[str, Any]:
    origin = _energy_place("上海")
    dest = _energy_place("杭州")
    bundle: dict[str, Any] = {
        "schema_version": "trip_bundle.v2",
        "trip": {
            "title": "Energy plan v2 test trip",
            "origin": origin,
            "destinations": [dest],
            "destination": "杭州",
            "start_date": start_date,
            "end_date": end_date,
            "days": days,
            "travelers": 2,
            "rooms": 1,
            "currency": "CNY",
            "travel_regions": ["mainland_china"],
            "border_crossing": {
                "type": "none",
                "from_jurisdiction": "CN",
                "to_jurisdiction": "CN",
                "override_reason": None,
            },
        },
        "vehicles": vehicles,
        "routes": routes,
        "tickets": [],
        "hotels": hotels or [],
        "fx_rates": [],
        "transport_options": transport_options,
        "daily_plans": daily_plans or [],
        "energy_pois": energy_pois or [],
        "risks": risks or [],
        "sources": [],
    }
    if daily_plan_option_id is not None:
        bundle["daily_plan_option_id"] = daily_plan_option_id
    if cost_comparison is not None:
        bundle["cost_comparison"] = cost_comparison
    return bundle


class TestEnergyPlanV2(unittest.TestCase):
    MILESTONE = "m1"

    def test_v2_schema_default_primary_scope_all_options_and_merge(self) -> None:
        origin = _energy_place("北京")
        dest = _energy_place("三亚")
        bundle = _make_energy_v2_bundle(
            daily_plan_option_id="flight_rental",
            vehicles=[
                {
                    "id": "veh-owned-bj",
                    "ownership": "owned",
                    "energy_type": "gasoline",
                    "usable_range_km": 600,
                    "reserve_ratio": 0.2,
                },
                {
                    "id": "veh-rental-sanya",
                    "ownership": "rental",
                    "energy_type": "gasoline",
                    "vehicle_class": "compact",
                },
                {
                    "id": "veh-rental-alt",
                    "ownership": "rental",
                    "energy_type": "ev",
                    "vehicle_class": "suv",
                },
            ],
            routes=[
                {
                    "id": "route-bj-sanya-drive",
                    "mode": "driving",
                    "origin": origin,
                    "destination": dest,
                    "travel_regions": ["mainland_china"],
                    "distance_km": 2800,
                    "duration_min": 1800,
                },
                {
                    "id": "route-sanya-d1",
                    "mode": "rental_car",
                    "origin": dest,
                    "destination": _energy_place("海棠湾"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 120,
                    "duration_min": 110,
                },
                {
                    "id": "route-sanya-ev-d1",
                    "mode": "rental_car",
                    "origin": dest,
                    "destination": _energy_place("亚龙湾"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 90,
                    "duration_min": 80,
                },
            ],
            transport_options=[
                {
                    "id": "self_drive",
                    "name": "全程自驾",
                    "template": "self_drive",
                    "applicability": "not_applicable",
                    "not_applicable_reason": "跨海且单程超 2800 km",
                    "legs": [
                        {
                            "id": "leg-self-1",
                            "role": "outbound",
                            "mode": "driving",
                            "origin": origin,
                            "destination": dest,
                            "travel_regions": ["mainland_china"],
                            "route_id": "route-bj-sanya-drive",
                            "vehicle_id": "veh-owned-bj",
                        }
                    ],
                },
                {
                    "id": "flight_transit",
                    "name": "直飞 + 公共交通",
                    "template": "flight_transit",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-flt-only",
                            "role": "outbound",
                            "mode": "flight",
                            "origin": origin,
                            "destination": dest,
                            "travel_regions": ["mainland_china"],
                            "ticket_id": "tkt-1",
                        }
                    ],
                },
                {
                    "id": "flight_rental",
                    "name": "直飞 + 燃油租车",
                    "template": "flight_rental",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-flt-out",
                            "role": "outbound",
                            "mode": "flight",
                            "origin": origin,
                            "destination": dest,
                            "travel_regions": ["mainland_china"],
                            "ticket_id": "tkt-1",
                        },
                        {
                            "id": "leg-sanya-d1",
                            "role": "in_destination",
                            "mode": "rental_car",
                            "origin": dest,
                            "destination": _energy_place("海棠湾"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "route-sanya-d1",
                            "vehicle_id": "veh-rental-sanya",
                            "day_index": 1,
                            "date": "2026-10-01",
                        },
                    ],
                },
                {
                    "id": "flight_rental_ev",
                    "name": "直飞 + 纯电租车",
                    "template": "flight_rental",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-sanya-ev-d1",
                            "role": "in_destination",
                            "mode": "rental_car",
                            "origin": dest,
                            "destination": _energy_place("亚龙湾"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "route-sanya-ev-d1",
                            "vehicle_id": "veh-rental-alt",
                            "day_index": 1,
                            "date": "2026-10-01",
                        }
                    ],
                },
            ],
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle_path = tmpdir / "v2_bundle.json"
            merged_path = tmpdir / "v2_merged.json"
            bundle_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")

            # Default scope: only primary option (daily_plan_option_id)
            res_default = run_cli([PY, "scripts/refuel_charge_planner.py", str(bundle_path), "--pretty"])
            data_default = json.loads(res_default.stdout)
            self.assertEqual(data_default["schema_version"], "energy_plan.v2")
            self.assertEqual(data_default["scope"], "primary_option")
            self.assertEqual(data_default["primary_option_id"], "flight_rental")
            self.assertEqual([opt["option_id"] for opt in data_default["options"]], ["flight_rental"])

            # --all-options: all applicable options with driving legs (excludes not_applicable & non-driving)
            res_all = run_cli([PY, "scripts/refuel_charge_planner.py", str(bundle_path), "--all-options"])
            data_all = json.loads(res_all.stdout)
            self.assertEqual(data_all["schema_version"], "energy_plan.v2")
            self.assertEqual(data_all["scope"], "all_options")
            self.assertEqual(
                [opt["option_id"] for opt in data_all["options"]],
                ["flight_rental", "flight_rental_ev"],
            )

            # --merge writes full v2 bundle with energy_plan.v2 attached without altering original fields
            run_cli([PY, "scripts/refuel_charge_planner.py", str(bundle_path), "--merge", "-o", str(merged_path)])
            merged = json.loads(merged_path.read_text(encoding="utf-8"))
            self.assertEqual(merged["energy_plan"], data_default)
            for key, orig_val in bundle.items():
                self.assertEqual(merged[key], orig_val)

            # Fallback to cost_comparison.recommended_option_id when daily_plan_option_id is omitted
            fallback_bundle = copy.deepcopy(bundle)
            fallback_bundle.pop("daily_plan_option_id", None)
            fallback_bundle["cost_comparison"] = {"recommended_option_id": "flight_rental_ev"}
            fallback_path = tmpdir / "v2_fallback.json"
            fallback_path.write_text(json.dumps(fallback_bundle, ensure_ascii=False), encoding="utf-8")
            res_fb = run_cli([PY, "scripts/refuel_charge_planner.py", str(fallback_path)])
            data_fb = json.loads(res_fb.stdout)
            self.assertEqual(data_fb["primary_option_id"], "flight_rental_ev")
            self.assertEqual([opt["option_id"] for opt in data_fb["options"]], ["flight_rental_ev"])

            # Non-driving primary option (flight_transit) produces valid empty options[] without error
            transit_bundle = copy.deepcopy(bundle)
            transit_bundle["daily_plan_option_id"] = "flight_transit"
            transit_path = tmpdir / "v2_transit.json"
            transit_path.write_text(json.dumps(transit_bundle, ensure_ascii=False), encoding="utf-8")
            res_transit = run_cli([PY, "scripts/refuel_charge_planner.py", str(transit_path)])
            data_transit = json.loads(res_transit.stdout)
            self.assertEqual(data_transit["schema_version"], "energy_plan.v2")
            self.assertEqual(data_transit["primary_option_id"], "flight_transit")
            self.assertEqual(data_transit["options"], [])

    def test_rental_3x3_conservative_presets_spec_source_no_unit_price_and_owned_guard(self) -> None:
        import refuel_charge_planner as rcp

        expected_matrix = [
            ("gasoline", "compact", 550.0, 0.20, 440.0, "gas_station"),
            ("gasoline", "suv", 550.0, 0.20, 440.0, "gas_station"),
            ("gasoline", "mpv", 550.0, 0.20, 440.0, "gas_station"),
            ("hybrid", "compact", 700.0, 0.20, 560.0, "gas_station_or_charging_station"),
            ("phev", "suv", 680.0, 0.20, 544.0, "gas_station_or_charging_station"),
            ("hybrid", "mpv", 680.0, 0.20, 544.0, "gas_station_or_charging_station"),
            ("ev", "compact", 320.0, 0.25, 240.0, "charging_station"),
            ("bev", "suv", 340.0, 0.25, 255.0, "charging_station"),
            ("ev", "mpv", 340.0, 0.25, 255.0, "charging_station"),
        ]

        def _single_leg_bundle(vehicle: dict[str, Any], distance_km: float = 100.0) -> dict[str, Any]:
            mode = "rental_car" if vehicle.get("ownership") == "rental" else "driving"
            return _make_energy_v2_bundle(
                daily_plan_option_id="opt-drive",
                vehicles=[vehicle],
                routes=[
                    {
                        "id": "route-1",
                        "mode": mode,
                        "origin": _energy_place("三亚"),
                        "destination": _energy_place("万宁"),
                        "travel_regions": ["mainland_china"],
                        "distance_km": distance_km,
                        "duration_min": 90,
                    }
                ],
                transport_options=[
                    {
                        "id": "opt-drive",
                        "name": "驾车方案",
                        "template": "flight_rental" if mode == "rental_car" else "self_drive",
                        "applicability": "applicable",
                        "legs": [
                            {
                                "id": "leg-1",
                                "role": "in_destination",
                                "mode": mode,
                                "origin": _energy_place("三亚"),
                                "destination": _energy_place("万宁"),
                                "travel_regions": ["mainland_china"],
                                "route_id": "route-1",
                                "vehicle_id": vehicle["id"],
                                "day_index": 1,
                                "date": "2026-10-01",
                            }
                        ],
                    }
                ],
            )

        for energy_type, vclass, exp_range, exp_reserve, exp_safe, exp_kind in expected_matrix:
            with self.subTest(energy_type=energy_type, vehicle_class=vclass):
                bundle = _single_leg_bundle(
                    {
                        "id": f"veh-{energy_type}-{vclass}",
                        "ownership": "rental",
                        "energy_type": energy_type,
                        "vehicle_class": vclass,
                    }
                )
                result = rcp.plan(bundle)
                veh_plan = result["options"][0]["vehicles"][0]
                self.assertEqual(veh_plan["spec_source"], "conservative_default")
                self.assertEqual(veh_plan["usable_range_km"], exp_range)
                self.assertEqual(veh_plan["reserve_ratio"], exp_reserve)
                self.assertEqual(veh_plan["practical_range_km"], exp_safe)
                self.assertEqual(veh_plan["kind"], exp_kind)
                self.assertTrue(veh_plan["needs_rental_vehicle_assumed_risk"])
                self.assertTrue(veh_plan["assumptions"])
                # Zero hardcoded fuel or charging unit prices anywhere in energy plan output
                serialized = json.dumps(veh_plan, ensure_ascii=False)
                self.assertNotIn("fuel_price_per_l", serialized)
                self.assertNotIn("charge_price_per_kwh", serialized)

        # Omitted vehicle_class & energy_type on rental defaults to compact gasoline
        minimal_rental = rcp.plan(_single_leg_bundle({"id": "veh-min-rental", "ownership": "rental"}))
        min_v = minimal_rental["options"][0]["vehicles"][0]
        self.assertEqual(min_v["vehicle_class"], "compact")
        self.assertEqual(min_v["energy_type"], "gasoline")
        self.assertEqual(min_v["practical_range_km"], 440.0)
        self.assertEqual(min_v["spec_source"], "conservative_default")

        # Partial default: explicit usable_range_km overrides preset while EV reserve_ratio falls back to 0.25
        partial_rental = rcp.plan(
            _single_leg_bundle(
                {
                    "id": "veh-partial-ev",
                    "ownership": "rental",
                    "energy_type": "ev",
                    "vehicle_class": "compact",
                    "usable_range_km": 400,
                }
            )
        )
        part_v = partial_rental["options"][0]["vehicles"][0]
        self.assertEqual(part_v["spec_source"], "partial_default")
        self.assertEqual(part_v["usable_range_km"], 400.0)
        self.assertEqual(part_v["reserve_ratio"], 0.25)
        self.assertEqual(part_v["practical_range_km"], 300.0)
        self.assertTrue(part_v["needs_rental_vehicle_assumed_risk"])

        # Explicit rental specs: spec_source == "explicit", no rental_vehicle_assumed needed
        explicit_rental = rcp.plan(
            _single_leg_bundle(
                {
                    "id": "veh-explicit-rental",
                    "ownership": "rental",
                    "energy_type": "gasoline",
                    "vehicle_class": "suv",
                    "usable_range_km": 600,
                    "reserve_ratio": 0.2,
                    "fuel_consumption_l_per_100km": 8.5,
                }
            )
        )
        exp_v = explicit_rental["options"][0]["vehicles"][0]
        self.assertEqual(exp_v["spec_source"], "explicit")
        self.assertEqual(exp_v["practical_range_km"], 480.0)
        self.assertFalse(exp_v["needs_rental_vehicle_assumed_risk"])
        self.assertEqual(exp_v["assumptions"], [])

        # Owned vehicle missing usable_range_km MUST fail via CLI with clear error (never silently defaulted)
        owned_missing_bundle = _single_leg_bundle(
            {
                "id": "veh-owned-ev-missing",
                "ownership": "owned",
                "energy_type": "ev",
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            bad_path = Path(tmp) / "owned_missing.json"
            bad_path.write_text(json.dumps(owned_missing_bundle, ensure_ascii=False), encoding="utf-8")
            bad_res = run_cli([PY, "scripts/refuel_charge_planner.py", str(bad_path)], check=False)
            self.assertNotEqual(bad_res.returncode, 0)
            self.assertIn("usable_range_km", bad_res.stderr)
            self.assertIn("veh-owned-ev-missing", bad_res.stderr)

    def test_single_leg_cumulative_triggers_stop_reset_and_vehicle_isolation(self) -> None:
        import refuel_charge_planner as rcp

        # 1. ADR-0005 worked example: four 210 km days in compact gasoline rental (safe range 440 km)
        four_day_routes = [
            {
                "id": f"route-d{day}",
                "mode": "rental_car",
                "origin": _energy_place(f"站点{day}"),
                "destination": _energy_place(f"站点{day + 1}"),
                "travel_regions": ["mainland_china"],
                "distance_km": 210,
                "duration_min": 180,
            }
            for day in range(1, 5)
        ]
        four_day_legs = [
            {
                "id": f"leg-d{day}",
                "role": "in_destination",
                "mode": "rental_car",
                "origin": _energy_place(f"站点{day}"),
                "destination": _energy_place(f"站点{day + 1}"),
                "travel_regions": ["mainland_china"],
                "route_id": f"route-d{day}",
                "vehicle_id": "veh-rent-compact",
                "day_index": day,
                "date": f"2026-10-0{day}",
            }
            for day in range(1, 5)
        ]
        cum_bundle = _make_energy_v2_bundle(
            daily_plan_option_id="flight_rental",
            start_date="2026-10-01",
            end_date="2026-10-04",
            days=4,
            vehicles=[{"id": "veh-rent-compact", "ownership": "rental", "energy_type": "gasoline", "vehicle_class": "compact"}],
            routes=four_day_routes,
            transport_options=[
                {
                    "id": "flight_rental",
                    "name": "直飞 + 租车",
                    "template": "flight_rental",
                    "applicability": "applicable",
                    "legs": four_day_legs,
                }
            ],
        )
        cum_plan = rcp.plan(cum_bundle)
        opt = cum_plan["options"][0]
        veh = opt["vehicles"][0]
        legs = veh["legs"]
        self.assertEqual(veh["total_distance_km"], 840.0)
        self.assertEqual(veh["mandatory_stop_count"], 1)
        self.assertEqual(opt["mandatory_stop_count"], 1)

        # Day 1: 0 -> 210, no stop
        self.assertEqual(legs[0]["cumulative_km_before"], 0.0)
        self.assertEqual(legs[0]["cumulative_km_after"], 210.0)
        self.assertIsNone(legs[0]["stop_trigger"])
        self.assertEqual(legs[0]["mandatory_stop_count"], 0)

        # Day 2: 210 -> 420, no stop
        self.assertEqual(legs[1]["cumulative_km_before"], 210.0)
        self.assertEqual(legs[1]["cumulative_km_after"], 420.0)
        self.assertIsNone(legs[1]["stop_trigger"])
        self.assertEqual(legs[1]["mandatory_stop_count"], 0)

        # Day 3: 420 + 210 > 440 -> cumulative stop at target_km=20.0, leaving 190.0 km after stop
        self.assertEqual(legs[2]["cumulative_km_before"], 420.0)
        self.assertEqual(legs[2]["cumulative_km_after"], 190.0)
        self.assertEqual(legs[2]["stop_trigger"], "cumulative")
        self.assertEqual(legs[2]["mandatory_stop_count"], 1)
        self.assertEqual(legs[2]["stops"][0]["target_km"], 20.0)
        self.assertEqual(legs[2]["stops"][0]["stop_trigger"], "cumulative")
        self.assertEqual(legs[2]["stops"][0]["cumulative_km_at_stop"], 440.0)

        # Day 4: reset by Day 3's planned stop -> 190 + 210 = 400 <= 440, no stop
        self.assertEqual(legs[3]["cumulative_km_before"], 190.0)
        self.assertEqual(legs[3]["cumulative_km_after"], 400.0)
        self.assertIsNone(legs[3]["stop_trigger"])
        self.assertEqual(legs[3]["mandatory_stop_count"], 0)

        # 2. Single long leg (950 km) needing 2 stops + Day 2 (400 km) triggering cumulative stop
        long_bundle = _make_energy_v2_bundle(
            daily_plan_option_id="flight_rental",
            vehicles=[{"id": "veh-rent-compact", "ownership": "rental", "energy_type": "gasoline", "vehicle_class": "compact"}],
            routes=[
                {
                    "id": "route-long",
                    "mode": "rental_car",
                    "origin": _energy_place("A"),
                    "destination": _energy_place("B"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 950,
                    "duration_min": 600,
                },
                {
                    "id": "route-day2",
                    "mode": "rental_car",
                    "origin": _energy_place("B"),
                    "destination": _energy_place("C"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 400,
                    "duration_min": 280,
                },
            ],
            transport_options=[
                {
                    "id": "flight_rental",
                    "name": "长途租车",
                    "template": "flight_rental",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-long",
                            "role": "intercity",
                            "mode": "rental_car",
                            "origin": _energy_place("A"),
                            "destination": _energy_place("B"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "route-long",
                            "vehicle_id": "veh-rent-compact",
                            "day_index": 1,
                        },
                        {
                            "id": "leg-day2",
                            "role": "intercity",
                            "mode": "rental_car",
                            "origin": _energy_place("B"),
                            "destination": _energy_place("C"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "route-day2",
                            "vehicle_id": "veh-rent-compact",
                            "day_index": 2,
                        },
                    ],
                }
            ],
        )
        long_plan = rcp.plan(long_bundle)
        long_legs = long_plan["options"][0]["vehicles"][0]["legs"]
        self.assertEqual(long_legs[0]["stop_trigger"], "single_leg")
        self.assertEqual(long_legs[0]["mandatory_stop_count"], 2)
        self.assertEqual([s["target_km"] for s in long_legs[0]["stops"]], [440.0, 880.0])
        self.assertEqual([s["stop_trigger"] for s in long_legs[0]["stops"]], ["single_leg", "single_leg"])
        self.assertEqual(long_legs[0]["cumulative_km_before"], 0.0)
        self.assertEqual(long_legs[0]["cumulative_km_after"], 70.0)

        self.assertEqual(long_legs[1]["stop_trigger"], "cumulative")
        self.assertEqual(long_legs[1]["mandatory_stop_count"], 1)
        self.assertEqual(long_legs[1]["cumulative_km_before"], 70.0)
        self.assertEqual(long_legs[1]["stops"][0]["target_km"], 370.0)
        self.assertEqual(long_legs[1]["cumulative_km_after"], 30.0)

        # 3. Multi-vehicle isolation within one option: owned EV + destination rental
        multi_veh_bundle = _make_energy_v2_bundle(
            daily_plan_option_id="flight_rental",
            vehicles=[
                {
                    "id": "veh-owned-ev",
                    "ownership": "owned",
                    "energy_type": "ev",
                    "usable_range_km": 300,
                    "reserve_ratio": 0.2,
                },
                {
                    "id": "veh-dest-rental",
                    "ownership": "rental",
                    "energy_type": "gasoline",
                    "vehicle_class": "compact",
                },
            ],
            routes=[
                {
                    "id": "r-to-airport",
                    "mode": "driving",
                    "origin": _energy_place("家"),
                    "destination": _energy_place("机场"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 150,
                    "duration_min": 120,
                },
                {
                    "id": "r-dest-loop",
                    "mode": "rental_car",
                    "origin": _energy_place("三亚"),
                    "destination": _energy_place("万宁"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 200,
                    "duration_min": 150,
                },
                {
                    "id": "r-from-airport",
                    "mode": "driving",
                    "origin": _energy_place("机场"),
                    "destination": _energy_place("家"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 150,
                    "duration_min": 120,
                },
            ],
            transport_options=[
                {
                    "id": "flight_rental",
                    "name": "自驾去机场 + 飞 + 租车",
                    "template": "flight_rental",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-ev-out",
                            "role": "airport_transfer",
                            "mode": "driving",
                            "origin": _energy_place("家"),
                            "destination": _energy_place("机场"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r-to-airport",
                            "vehicle_id": "veh-owned-ev",
                            "day_index": 1,
                        },
                        {
                            "id": "leg-rent-mid",
                            "role": "in_destination",
                            "mode": "rental_car",
                            "origin": _energy_place("三亚"),
                            "destination": _energy_place("万宁"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r-dest-loop",
                            "vehicle_id": "veh-dest-rental",
                            "day_index": 2,
                        },
                        {
                            "id": "leg-ev-ret",
                            "role": "airport_transfer",
                            "mode": "driving",
                            "origin": _energy_place("机场"),
                            "destination": _energy_place("家"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r-from-airport",
                            "vehicle_id": "veh-owned-ev",
                            "day_index": 3,
                        },
                    ],
                }
            ],
        )
        mv_plan = rcp.plan(multi_veh_bundle)
        v_by_id = {v["vehicle_id"]: v for v in mv_plan["options"][0]["vehicles"]}
        self.assertEqual(v_by_id["veh-dest-rental"]["legs"][0]["cumulative_km_before"], 0.0)
        self.assertEqual(v_by_id["veh-dest-rental"]["legs"][0]["cumulative_km_after"], 200.0)
        self.assertEqual(v_by_id["veh-owned-ev"]["legs"][0]["cumulative_km_after"], 150.0)
        self.assertEqual(v_by_id["veh-owned-ev"]["legs"][1]["cumulative_km_before"], 150.0)
        self.assertEqual(v_by_id["veh-owned-ev"]["legs"][1]["stop_trigger"], "cumulative")
        self.assertEqual(v_by_id["veh-owned-ev"]["legs"][1]["stops"][0]["target_km"], 90.0)
        self.assertEqual(v_by_id["veh-owned-ev"]["legs"][1]["cumulative_km_after"], 60.0)

    def test_ev_overnight_charging_reset_and_explicit_planned_stop_reset(self) -> None:
        import refuel_charge_planner as rcp

        # 1. EV with safe range 240 km (300 * 0.8):
        # Day 1 morning 100 km + Day 1 afternoon 100 km (same day -> NO reset -> 200 km)
        # Night 1: hotel-ev-1 has overnight_charging_confirmed=True -> resets before Day 2!
        # Day 2: 180 km (0 -> 180 km, no stop)
        # Night 2: hotel-no-charge has overnight_charging_confirmed=False -> NO reset before Day 3!
        # Day 3: 180 km (180 + 180 = 360 > 240 -> cumulative stop at 60.0 km, after=120.0)
        ev_bundle = _make_energy_v2_bundle(
            daily_plan_option_id="self_drive_ev",
            start_date="2026-10-01",
            end_date="2026-10-03",
            days=3,
            vehicles=[
                {
                    "id": "veh-owned-ev",
                    "ownership": "owned",
                    "energy_type": "ev",
                    "usable_range_km": 300,
                    "reserve_ratio": 0.2,
                },
                {
                    "id": "veh-owned-gas",
                    "ownership": "owned",
                    "energy_type": "gasoline",
                    "usable_range_km": 300,
                    "reserve_ratio": 0.2,
                },
            ],
            hotels=[
                {
                    "id": "hotel-ev-1",
                    "name": "杭州慢充酒店",
                    "check_in": "2026-10-01",
                    "check_out": "2026-10-02",
                    "overnight_charging_confirmed": True,
                },
                {
                    "id": "hotel-no-charge",
                    "name": "莫干山民宿",
                    "check_in": "2026-10-02",
                    "check_out": "2026-10-03",
                    "overnight_charging_confirmed": False,
                },
            ],
            routes=[
                {
                    "id": "r-d1-am",
                    "mode": "driving",
                    "origin": _energy_place("上海"),
                    "destination": _energy_place("嘉兴"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 100,
                    "duration_min": 80,
                },
                {
                    "id": "r-d1-pm",
                    "mode": "driving",
                    "origin": _energy_place("嘉兴"),
                    "destination": _energy_place("杭州"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 100,
                    "duration_min": 85,
                },
                {
                    "id": "r-d2",
                    "mode": "driving",
                    "origin": _energy_place("杭州"),
                    "destination": _energy_place("莫干山"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 180,
                    "duration_min": 150,
                },
                {
                    "id": "r-d3",
                    "mode": "driving",
                    "origin": _energy_place("莫干山"),
                    "destination": _energy_place("上海"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 180,
                    "duration_min": 160,
                },
            ],
            daily_plans=[
                {
                    "day_index": 1,
                    "date": "2026-10-01",
                    "leg_ids": ["leg-d1-am", "leg-d1-pm"],
                    "lodging": {"type": "hotel", "hotel_id": "hotel-ev-1", "name": "杭州慢充酒店"},
                },
                {
                    "day_index": 2,
                    "date": "2026-10-02",
                    "leg_ids": ["leg-d2"],
                    "lodging": {"type": "hotel", "hotel_id": "hotel-no-charge", "name": "莫干山民宿"},
                },
                {
                    "day_index": 3,
                    "date": "2026-10-03",
                    "leg_ids": ["leg-d3"],
                    "lodging": {"type": "return_home"},
                },
            ],
            transport_options=[
                {
                    "id": "self_drive_ev",
                    "name": "自有纯电自驾",
                    "template": "self_drive",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-d1-am",
                            "role": "outbound",
                            "mode": "driving",
                            "origin": _energy_place("上海"),
                            "destination": _energy_place("嘉兴"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r-d1-am",
                            "vehicle_id": "veh-owned-ev",
                            "day_index": 1,
                            "date": "2026-10-01",
                        },
                        {
                            "id": "leg-d1-pm",
                            "role": "outbound",
                            "mode": "driving",
                            "origin": _energy_place("嘉兴"),
                            "destination": _energy_place("杭州"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r-d1-pm",
                            "vehicle_id": "veh-owned-ev",
                            "day_index": 1,
                            "date": "2026-10-01",
                        },
                        {
                            "id": "leg-d2",
                            "role": "in_destination",
                            "mode": "driving",
                            "origin": _energy_place("杭州"),
                            "destination": _energy_place("莫干山"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r-d2",
                            "vehicle_id": "veh-owned-ev",
                            "day_index": 2,
                            "date": "2026-10-02",
                        },
                        {
                            "id": "leg-d3",
                            "role": "return",
                            "mode": "driving",
                            "origin": _energy_place("莫干山"),
                            "destination": _energy_place("上海"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r-d3",
                            "vehicle_id": "veh-owned-ev",
                            "day_index": 3,
                            "date": "2026-10-03",
                        },
                    ],
                },
                {
                    "id": "self_drive_gas",
                    "name": "同路线燃油车对比",
                    "template": "self_drive",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-g1",
                            "role": "outbound",
                            "mode": "driving",
                            "origin": _energy_place("上海"),
                            "destination": _energy_place("杭州"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r-d2",
                            "vehicle_id": "veh-owned-gas",
                            "day_index": 1,
                            "date": "2026-10-01",
                        },
                        {
                            "id": "leg-g2",
                            "role": "return",
                            "mode": "driving",
                            "origin": _energy_place("杭州"),
                            "destination": _energy_place("上海"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r-d3",
                            "vehicle_id": "veh-owned-gas",
                            "day_index": 2,
                            "date": "2026-10-02",
                        },
                    ],
                },
            ],
        )

        ev_plan = rcp.plan(ev_bundle, all_options=True)
        opts = {opt["option_id"]: opt for opt in ev_plan["options"]}

        ev_legs = opts["self_drive_ev"]["vehicles"][0]["legs"]
        # Same-day legs do NOT reset
        self.assertEqual(ev_legs[0]["cumulative_km_after"], 100.0)
        self.assertFalse(ev_legs[1]["overnight_charging_reset"])
        self.assertEqual(ev_legs[1]["cumulative_km_before"], 100.0)
        self.assertEqual(ev_legs[1]["cumulative_km_after"], 200.0)
        # Overnight charging after Day 1 resets before Day 2!
        self.assertTrue(ev_legs[2]["overnight_charging_reset"])
        self.assertEqual(ev_legs[2]["cumulative_km_before"], 0.0)
        self.assertEqual(ev_legs[2]["cumulative_km_after"], 180.0)
        self.assertEqual(ev_legs[2]["mandatory_stop_count"], 0)
        # No overnight charging after Day 2 -> cumulative stop on Day 3
        self.assertFalse(ev_legs[3]["overnight_charging_reset"])
        self.assertEqual(ev_legs[3]["cumulative_km_before"], 180.0)
        self.assertEqual(ev_legs[3]["stop_trigger"], "cumulative")
        self.assertEqual(ev_legs[3]["stops"][0]["target_km"], 60.0)
        self.assertEqual(ev_legs[3]["cumulative_km_after"], 120.0)

        # Gasoline car MUST NOT reset on hotel overnight_charging_confirmed=True!
        gas_legs = opts["self_drive_gas"]["vehicles"][0]["legs"]
        self.assertFalse(gas_legs[1]["overnight_charging_reset"])
        self.assertEqual(gas_legs[1]["cumulative_km_before"], 180.0)
        self.assertEqual(gas_legs[1]["stop_trigger"], "cumulative")
        self.assertEqual(gas_legs[1]["stops"][0]["target_km"], 60.0)

        # 2. Day-level overnight_charging_confirmed=True (without hotel flag) & non-primary --all-options hotel check
        day_flag_bundle = copy.deepcopy(ev_bundle)
        day_flag_bundle["hotels"] = [
            {
                "id": "hotel-ev-other-opt",
                "name": "仅备选方案酒店",
                "check_in": "2026-10-01",
                "check_out": "2026-10-02",
                "overnight_charging_confirmed": True,
                "option_ids": ["self_drive_ev"],
            }
        ]
        day_flag_bundle["daily_plans"] = [
            {
                "day_index": 1,
                "date": "2026-10-01",
                "overnight_charging_confirmed": False,
                "lodging": {"type": "self_arranged", "reason": "friend"},
            },
            {
                "day_index": 2,
                "date": "2026-10-02",
                "overnight_charging_confirmed": True,
                "lodging": {"type": "self_arranged", "reason": "home charger"},
            },
            {
                "day_index": 3,
                "date": "2026-10-03",
                "lodging": {"type": "return_home"},
            },
        ]
        # Night 1 covered by hotel-ev-other-opt (check_in/check_out), Night 2 covered by day_plans[1].overnight_charging_confirmed!
        day_flag_plan = rcp.plan(day_flag_bundle)
        df_legs = day_flag_plan["options"][0]["vehicles"][0]["legs"]
        self.assertTrue(df_legs[2]["overnight_charging_reset"])
        self.assertEqual(df_legs[2]["cumulative_km_before"], 0.0)
        self.assertTrue(df_legs[3]["overnight_charging_reset"])
        self.assertEqual(df_legs[3]["cumulative_km_before"], 0.0)
        self.assertEqual(df_legs[3]["mandatory_stop_count"], 0)

        # 3. Voluntary planned stop (planned=True on POI) resets cumulative, while candidate POI does NOT
        voluntary_bundle = _make_energy_v2_bundle(
            daily_plan_option_id="ev_opt",
            vehicles=[
                {
                    "id": "veh-ev",
                    "ownership": "owned",
                    "energy_type": "ev",
                    "usable_range_km": 300,
                    "reserve_ratio": 0.2,
                }
            ],
            routes=[
                {
                    "id": "r1",
                    "mode": "driving",
                    "origin": _energy_place("A"),
                    "destination": _energy_place("B"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 180,
                    "duration_min": 140,
                },
                {
                    "id": "r2",
                    "mode": "driving",
                    "origin": _energy_place("B"),
                    "destination": _energy_place("C"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 180,
                    "duration_min": 140,
                },
            ],
            energy_pois=[
                {
                    "name_zh": "湖州超充站",
                    "kind": "charging_station",
                    "route_id": "r1",
                    "leg_id": "leg-1",
                    "km_marker": 150,
                    "planned": True,
                    "source_id": "src-amap-ev-1",
                }
            ],
            transport_options=[
                {
                    "id": "ev_opt",
                    "name": "自驾纯电",
                    "template": "self_drive",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-1",
                            "role": "outbound",
                            "mode": "driving",
                            "origin": _energy_place("A"),
                            "destination": _energy_place("B"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r1",
                            "vehicle_id": "veh-ev",
                            "day_index": 1,
                        },
                        {
                            "id": "leg-2",
                            "role": "return",
                            "mode": "driving",
                            "origin": _energy_place("B"),
                            "destination": _energy_place("C"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r2",
                            "vehicle_id": "veh-ev",
                            "day_index": 2,
                        },
                    ],
                }
            ],
        )
        vol_plan = rcp.plan(voluntary_bundle)
        vol_legs = vol_plan["options"][0]["vehicles"][0]["legs"]
        # Leg 1 planned stop at km 150 -> only 30 km left after stop
        self.assertTrue(vol_legs[0]["planned_stop_reset"])
        self.assertEqual(vol_legs[0]["mandatory_stop_count"], 0)
        self.assertEqual(vol_legs[0]["cumulative_km_after"], 30.0)
        # Leg 2 starts at 30 km -> 30 + 180 = 210 <= 240 -> no mandatory stop!
        self.assertEqual(vol_legs[1]["cumulative_km_before"], 30.0)
        self.assertEqual(vol_legs[1]["cumulative_km_after"], 210.0)
        self.assertEqual(vol_legs[1]["mandatory_stop_count"], 0)

        # Removing planned=True leaves it as a regular candidate POI -> MUST NOT prematurely reset!
        candidate_only_bundle = copy.deepcopy(voluntary_bundle)
        candidate_only_bundle["energy_pois"][0].pop("planned")
        cand_plan = rcp.plan(candidate_only_bundle)
        cand_legs = cand_plan["options"][0]["vehicles"][0]["legs"]
        self.assertFalse(cand_legs[0]["planned_stop_reset"])
        self.assertEqual(cand_legs[0]["cumulative_km_after"], 180.0)
        self.assertEqual(cand_legs[1]["cumulative_km_before"], 180.0)
        self.assertEqual(cand_legs[1]["stop_trigger"], "cumulative")
        self.assertEqual(cand_legs[1]["mandatory_stop_count"], 1)

    def test_rental_final_leg_return_refuel_reminder_and_owned_never_reminded(self) -> None:
        import refuel_charge_planner as rcp

        bundle = _make_energy_v2_bundle(
            daily_plan_option_id="flight_rental",
            vehicles=[
                {
                    "id": "veh-owned-car",
                    "ownership": "owned",
                    "energy_type": "gasoline",
                    "usable_range_km": 600,
                    "reserve_ratio": 0.2,
                },
                {
                    "id": "veh-rental-gas",
                    "ownership": "rental",
                    "energy_type": "gasoline",
                    "vehicle_class": "suv",
                },
                {
                    "id": "veh-rental-ev",
                    "ownership": "rental",
                    "energy_type": "ev",
                    "vehicle_class": "compact",
                },
            ],
            routes=[
                {
                    "id": "r1",
                    "mode": "driving",
                    "origin": _energy_place("A"),
                    "destination": _energy_place("B"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 100,
                    "duration_min": 80,
                },
                {
                    "id": "r2",
                    "mode": "rental_car",
                    "origin": _energy_place("C"),
                    "destination": _energy_place("D"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 90,
                    "duration_min": 75,
                },
                {
                    "id": "r3",
                    "mode": "rental_car",
                    "origin": _energy_place("D"),
                    "destination": _energy_place("C"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 95,
                    "duration_min": 80,
                },
            ],
            transport_options=[
                {
                    "id": "self_drive",
                    "name": "自有车自驾",
                    "template": "self_drive",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-own-1",
                            "role": "outbound",
                            "mode": "driving",
                            "origin": _energy_place("A"),
                            "destination": _energy_place("B"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r1",
                            "vehicle_id": "veh-owned-car",
                            "day_index": 1,
                        },
                        {
                            "id": "leg-own-2",
                            "role": "return",
                            "mode": "driving",
                            "origin": _energy_place("B"),
                            "destination": _energy_place("A"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r1",
                            "vehicle_id": "veh-owned-car",
                            "day_index": 2,
                        },
                    ],
                },
                {
                    "id": "flight_rental",
                    "name": "直飞 + 多段燃油租车",
                    "template": "flight_rental",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-rent-1",
                            "role": "in_destination",
                            "mode": "rental_car",
                            "origin": _energy_place("C"),
                            "destination": _energy_place("D"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r2",
                            "vehicle_id": "veh-rental-gas",
                            "day_index": 1,
                        },
                        {
                            "id": "leg-rent-2",
                            "role": "in_destination",
                            "mode": "rental_car",
                            "origin": _energy_place("D"),
                            "destination": _energy_place("C"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r3",
                            "vehicle_id": "veh-rental-gas",
                            "day_index": 2,
                        },
                    ],
                },
                {
                    "id": "flight_rental_ev_single",
                    "name": "直飞 + 单段纯电租车",
                    "template": "flight_rental",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-ev-single",
                            "role": "in_destination",
                            "mode": "rental_car",
                            "origin": _energy_place("C"),
                            "destination": _energy_place("D"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r2",
                            "vehicle_id": "veh-rental-ev",
                            "day_index": 1,
                        }
                    ],
                },
            ],
        )

        result = rcp.plan(bundle, all_options=True)
        opts = {opt["option_id"]: opt for opt in result["options"]}

        # Owned vehicle: NEVER emits return_refuel_reminder on any leg
        own_legs = opts["self_drive"]["vehicles"][0]["legs"]
        self.assertFalse(own_legs[0]["return_refuel_reminder"])
        self.assertIsNone(own_legs[0]["return_refuel_note"])
        self.assertFalse(own_legs[1]["return_refuel_reminder"])
        self.assertIsNone(own_legs[1]["return_refuel_note"])

        # Multi-leg gasoline rental: False on non-final leg, True on final leg with note
        rent_legs = opts["flight_rental"]["vehicles"][0]["legs"]
        self.assertFalse(rent_legs[0]["return_refuel_reminder"])
        self.assertIsNone(rent_legs[0]["return_refuel_note"])
        self.assertTrue(rent_legs[1]["return_refuel_reminder"])
        self.assertTrue(rent_legs[1]["return_refuel_note"])
        self.assertIn("fuel", rent_legs[1]["return_refuel_note"].lower())

        # Single-leg EV rental: that single leg IS the final leg -> True with EV recharge note
        ev_single_leg = opts["flight_rental_ev_single"]["vehicles"][0]["legs"][0]
        self.assertTrue(ev_single_leg["return_refuel_reminder"])
        self.assertTrue(ev_single_leg["return_refuel_note"])
        self.assertIn("charge", ev_single_leg["return_refuel_note"].lower())

    def test_region_agnostic_stop_statuses_and_extended_energy_poi_matching(self) -> None:
        import refuel_charge_planner as rcp

        # 1. EV POI matching: leg_id beats route_id, preserves full EV metadata + local_name + coords,
        #    and ignores gas_station-only POIs even if closer to target_km!
        ev_poi_leg = {
            "name_zh": "嘉兴超充中心",
            "local_name": "Jiaxing Supercharger Hub",
            "kind": "charging_station",
            "route_id": "r-long-ev",
            "leg_id": "leg-ev-1",
            "km_marker": 215.0,
            "coords": {"lat": 30.752, "lng": 120.755},
            "network": "State Grid / TELD",
            "connector_types": ["GB/T DC", "GB/T AC"],
            "max_power_kw": 120,
            "availability_note": "24h open, 8 DC fast stalls",
            "source_id": "src-amap-ev-jiaxing",
        }
        ev_poi_route_only = {
            "name_zh": "同路线通用充电站",
            "kind": "charging_station",
            "route_id": "r-long-ev",
            "km_marker": 240.0,
            "network": "Star Charge",
            "connector_types": ["GB/T DC"],
            "max_power_kw": 60,
            "source_id": "src-amap-ev-generic",
        }
        gas_poi_closer = {
            "name_zh": "纯加油站(不兼容纯电)",
            "kind": "gas_station",
            "route_id": "r-long-ev",
            "leg_id": "leg-ev-1",
            "km_marker": 239.0,
            "source_id": "src-amap-gas-only",
        }
        wrong_leg_ev_poi = {
            "name_zh": "其他航段充电站",
            "kind": "charging_station",
            "route_id": "r-long-ev",
            "leg_id": "leg-other",
            "km_marker": 240.0,
            "source_id": "src-amap-ev-other",
        }

        bundle = _make_energy_v2_bundle(
            daily_plan_option_id="ev_drive",
            vehicles=[
                {
                    "id": "veh-ev-rent",
                    "ownership": "rental",
                    "energy_type": "ev",
                    "vehicle_class": "compact",  # safe range 240 km
                },
                {
                    "id": "veh-gas-rent",
                    "ownership": "rental",
                    "energy_type": "gasoline",
                    "vehicle_class": "compact",  # safe range 440 km
                },
            ],
            routes=[
                {
                    "id": "r-long-ev",
                    "mode": "rental_car",
                    "origin": _energy_place("上海"),
                    "destination": _energy_place("黄山"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 380,
                    "duration_min": 280,
                },
                {
                    "id": "r-long-ev-nopoi",
                    "mode": "rental_car",
                    "origin": _energy_place("黄山"),
                    "destination": _energy_place("景德镇"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 350,
                    "duration_min": 260,
                },
                {
                    "id": "r-long-gas-risk",
                    "mode": "rental_car",
                    "origin": _energy_place("西宁"),
                    "destination": _energy_place("茶卡"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 520,
                    "duration_min": 380,
                },
            ],
            energy_pois=[gas_poi_closer, wrong_leg_ev_poi, ev_poi_route_only, ev_poi_leg],
            risks=[
                {
                    "code": "energy_poi_unavailable",
                    "route_id": "r-long-gas-risk",
                    "title": "Remote fuel corridor",
                    "details": "No verified fuel POI on remote corridor",
                },
                {
                    # ICE code MUST NOT satisfy EV leg!
                    "code": "energy_poi_unavailable",
                    "route_id": "r-long-ev-nopoi",
                    "title": "Wrong risk code for EV",
                    "details": "EV requires ev_charging_poi_unavailable",
                },
            ],
            transport_options=[
                {
                    "id": "ev_drive",
                    "name": "纯电租车",
                    "template": "flight_rental",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-ev-1",
                            "role": "intercity",
                            "mode": "rental_car",
                            "origin": _energy_place("上海"),
                            "destination": _energy_place("黄山"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r-long-ev",
                            "vehicle_id": "veh-ev-rent",
                            "day_index": 1,
                        },
                        {
                            "id": "leg-ev-2",
                            "role": "intercity",
                            "mode": "rental_car",
                            "origin": _energy_place("黄山"),
                            "destination": _energy_place("景德镇"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r-long-ev-nopoi",
                            "vehicle_id": "veh-ev-rent",
                            "day_index": 2,
                        },
                    ],
                },
                {
                    "id": "gas_drive",
                    "name": "燃油租车",
                    "template": "flight_rental",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-gas-1",
                            "role": "intercity",
                            "mode": "rental_car",
                            "origin": _energy_place("西宁"),
                            "destination": _energy_place("茶卡"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r-long-gas-risk",
                            "vehicle_id": "veh-gas-rent",
                            "day_index": 1,
                        }
                    ],
                },
            ],
        )

        result = rcp.plan(bundle, all_options=True)
        # Never emit legacy needs_amap_poi_search anywhere in energy_plan.v2
        self.assertNotIn("needs_amap_poi_search", json.dumps(result, ensure_ascii=False))

        opts = {opt["option_id"]: opt for opt in result["options"]}
        ev_leg1_stop = opts["ev_drive"]["vehicles"][0]["legs"][0]["stops"][0]
        self.assertEqual(ev_leg1_stop["status"], "poi_selected")
        poi = ev_leg1_stop["poi"]
        self.assertEqual(poi["name_zh"], "嘉兴超充中心")
        self.assertEqual(poi["local_name"], "Jiaxing Supercharger Hub")
        self.assertEqual(poi["leg_id"], "leg-ev-1")
        self.assertEqual(poi["coords"], {"lat": 30.752, "lng": 120.755})
        self.assertEqual(poi["network"], "State Grid / TELD")
        self.assertEqual(poi["connector_types"], ["GB/T DC", "GB/T AC"])
        self.assertEqual(poi["max_power_kw"], 120)
        self.assertEqual(poi["availability_note"], "24h open, 8 DC fast stalls")

        # EV leg 2 has no matching POI and only ICE risk code -> MUST remain "needs_poi_search"
        ev_leg2_stop = opts["ev_drive"]["vehicles"][0]["legs"][1]["stops"][0]
        self.assertEqual(ev_leg2_stop["status"], "needs_poi_search")
        self.assertIsNone(ev_leg2_stop["poi"])

        # Gasoline leg 1 has no POI, but has scoped energy_poi_unavailable risk -> "poi_unavailable_risk_noted"
        gas_leg1_stop = opts["gas_drive"]["vehicles"][0]["legs"][0]["stops"][0]
        self.assertEqual(gas_leg1_stop["status"], "poi_unavailable_risk_noted")
        self.assertIsNone(gas_leg1_stop["poi"])

        # Adding ev_charging_poi_unavailable for EV leg 2 transitions it to "poi_unavailable_risk_noted"
        ev_risk_bundle = copy.deepcopy(bundle)
        ev_risk_bundle["risks"].append(
            {
                "code": "ev_charging_poi_unavailable",
                "leg_id": "leg-ev-2",
                "severity": "high",
                "title": "EV fast charging POI unverified",
                "details": "Verify charger network and connector compatibility before departure.",
            }
        )
        ev_risk_plan = rcp.plan(ev_risk_bundle)
        self.assertEqual(
            ev_risk_plan["options"][0]["vehicles"][0]["legs"][1]["stops"][0]["status"],
            "poi_unavailable_risk_noted",
        )

        # Fallback to route_id when leg_id-specific POI is absent; service_area matches both EV and gasoline
        route_only_bundle = copy.deepcopy(bundle)
        route_only_bundle["energy_pois"] = [
            {
                "name_zh": "服务区综合补能站",
                "kind": "service_area",
                "route_id": "r-long-ev",
                "km_marker": 230.0,
                "source_id": "src-amap-svc",
            }
        ]
        route_only_plan = rcp.plan(route_only_bundle)
        ro_stop = route_only_plan["options"][0]["vehicles"][0]["legs"][0]["stops"][0]
        self.assertEqual(ro_stop["status"], "poi_selected")
        self.assertEqual(ro_stop["poi"]["name_zh"], "服务区综合补能站")

        # Gasoline car ignores charging_station-only POI
        gas_only_ev_poi = copy.deepcopy(bundle)
        gas_only_ev_poi["risks"] = []
        gas_only_ev_poi["energy_pois"] = [
            {
                "name_zh": "纯充电站",
                "kind": "charging_station",
                "route_id": "r-long-gas-risk",
                "km_marker": 430.0,
                "source_id": "src-amap-ev-only",
            }
        ]
        gas_plan_no_match = rcp.plan(gas_only_ev_poi, all_options=True)
        gas_opt = next(o for o in gas_plan_no_match["options"] if o["option_id"] == "gas_drive")
        self.assertEqual(gas_opt["vehicles"][0]["legs"][0]["stops"][0]["status"], "needs_poi_search")
        self.assertIsNone(gas_opt["vehicles"][0]["legs"][0]["stops"][0]["poi"])

    def test_v1_backward_compat_non_destructive_merge_and_edge_guards(self) -> None:
        import refuel_charge_planner as rcp

        raw_v1 = json.loads((FIXTURES_DIR / "sample_mcp_bundle.json").read_text(encoding="utf-8"))
        raw_v1_snapshot = copy.deepcopy(raw_v1)

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            # 1. Exact legacy {"energy_plan": [...]} contract on sample_mcp_bundle.json
            res_v1 = run_cli([PY, "scripts/refuel_charge_planner.py", "fixtures/sample_mcp_bundle.json", "--pretty"])
            v1_out = json.loads(res_v1.stdout)
            self.assertNotIn("schema_version", v1_out)
            self.assertIn("energy_plan", v1_out)
            by_route = {item["route_id"]: item for item in v1_out["energy_plan"]}
            self.assertEqual(set(by_route), {"route-gz-gl-self", "route-gl-yangshuo-hybrid"})
            self.assertEqual(by_route["route-gz-gl-self"]["practical_range_km"], 520.0)
            self.assertEqual(by_route["route-gz-gl-self"]["mandatory_stop_count"], 0)
            self.assertEqual(by_route["route-gz-gl-self"]["kind"], "gas_station")

            # 2. v1 long route preserves legacy needs_amap_poi_search & poi_selected statuses
            v1_long = copy.deepcopy(raw_v1)
            v1_long["routes"][0]["distance_km"] = 620
            v1_long["routes"][1]["distance_km"] = 600
            v1_long_path = tmpdir / "v1_long.json"
            v1_long_path.write_text(json.dumps(v1_long, ensure_ascii=False), encoding="utf-8")
            res_v1_long = run_cli([PY, "scripts/refuel_charge_planner.py", str(v1_long_path)])
            long_by_route = {item["route_id"]: item for item in json.loads(res_v1_long.stdout)["energy_plan"]}
            self.assertEqual(long_by_route["route-gz-gl-self"]["stops"][0]["status"], "poi_selected")
            self.assertEqual(
                long_by_route["route-gz-gl-self"]["stops"][0]["poi"]["name"],
                "Wuzhou Service Area Gas Station",
            )
            self.assertEqual(long_by_route["route-gl-yangshuo-hybrid"]["stops"][0]["status"], "needs_amap_poi_search")

            # 3. Non-destructive --merge on v1 keeps all original v1 fields untouched and writes list energy_plan
            v1_merged_path = tmpdir / "v1_merged.json"
            run_cli(
                [
                    PY,
                    "scripts/refuel_charge_planner.py",
                    "fixtures/sample_mcp_bundle.json",
                    "--merge",
                    "-o",
                    str(v1_merged_path),
                    "--pretty",
                ]
            )
            v1_merged = json.loads(v1_merged_path.read_text(encoding="utf-8"))
            self.assertNotIn("schema_version", v1_merged)
            self.assertIsInstance(v1_merged["energy_plan"], list)
            for key, val in raw_v1_snapshot.items():
                self.assertEqual(v1_merged[key], val, f"v1 --merge modified original field {key!r}")

            # 4. In-memory plan() never mutates input v1 or v2 dicts
            _ = rcp.plan(raw_v1)
            self.assertEqual(raw_v1, raw_v1_snapshot)

            # 5. Stdin '-' works for v2, owned reserve_ratio=None defaults cleanly, and invalid refs fail clearly
            v2_stdin_bundle = _make_energy_v2_bundle(
                daily_plan_option_id="opt-own",
                start_date="2026-10-01",
                end_date="2026-10-03",
                days=3,
                vehicles=[
                    {
                        "id": "veh-own",
                        "ownership": "owned",
                        "energy_type": "ev",
                        "usable_range_km": 300,
                        "reserve_ratio": None,
                    }
                ],
                hotels=[
                    {
                        "id": "h-rest-day",
                        "name": "中转休息酒店",
                        "check_in": "2026-10-02",
                        "check_out": "2026-10-03",
                        "overnight_charging_confirmed": True,
                    }
                ],
                routes=[
                    {
                        "id": "r-d1",
                        "mode": "driving",
                        "origin": _energy_place("上海"),
                        "destination": _energy_place("杭州"),
                        "travel_regions": ["mainland_china"],
                        "distance_km": 190,
                        "duration_min": 150,
                    },
                    {
                        "id": "r-d3",
                        "mode": "driving",
                        "origin": _energy_place("杭州"),
                        "destination": _energy_place("上海"),
                        "travel_regions": ["mainland_china"],
                        "distance_km": 190,
                        "duration_min": 150,
                    },
                ],
                transport_options=[
                    {
                        "id": "opt-own",
                        "name": "隔日纯电自驾",
                        "template": "self_drive",
                        "applicability": "applicable",
                        "legs": [
                            {
                                "id": "leg-1",
                                "role": "outbound",
                                "mode": "driving",
                                "origin": _energy_place("上海"),
                                "destination": _energy_place("杭州"),
                                "travel_regions": ["mainland_china"],
                                "route_id": "r-d1",
                                "vehicle_id": "veh-own",
                                "day_index": 1,
                                "date": "2026-10-01",
                            },
                            {
                                "id": "leg-3",
                                "role": "return",
                                "mode": "driving",
                                "origin": _energy_place("杭州"),
                                "destination": _energy_place("上海"),
                                "travel_regions": ["mainland_china"],
                                "route_id": "r-d3",
                                "vehicle_id": "veh-own",
                                "day_index": 3,
                                "date": "2026-10-03",
                            },
                        ],
                    }
                ],
            )
            v2_snapshot = copy.deepcopy(v2_stdin_bundle)
            stdin_res = run_cli(
                [PY, "scripts/refuel_charge_planner.py", "-"],
                input_text=json.dumps(v2_stdin_bundle, ensure_ascii=False),
            )
            stdin_data = json.loads(stdin_res.stdout)
            self.assertEqual(stdin_data["schema_version"], "energy_plan.v2")
            self.assertEqual(stdin_data["options"][0]["vehicles"][0]["practical_range_km"], 240.0)
            # Rest-day hotel charging on night of Oct 2 resets cumulative before Oct 3 leg!
            self.assertTrue(stdin_data["options"][0]["vehicles"][0]["legs"][1]["overnight_charging_reset"])
            self.assertEqual(stdin_data["options"][0]["vehicles"][0]["legs"][1]["cumulative_km_before"], 0.0)
            self.assertEqual(stdin_data["options"][0]["vehicles"][0]["legs"][1]["mandatory_stop_count"], 0)
            _ = rcp.plan(v2_stdin_bundle)
            self.assertEqual(v2_stdin_bundle, v2_snapshot)

            # Error guard: primary option marked not_applicable fails clearly via CLI
            bad_primary = copy.deepcopy(v2_stdin_bundle)
            bad_primary["transport_options"][0]["applicability"] = "not_applicable"
            bad_primary_path = tmpdir / "bad_primary.json"
            bad_primary_path.write_text(json.dumps(bad_primary, ensure_ascii=False), encoding="utf-8")
            bad_primary_res = run_cli([PY, "scripts/refuel_charge_planner.py", str(bad_primary_path)], check=False)
            self.assertNotEqual(bad_primary_res.returncode, 0)
            self.assertIn("not applicable", bad_primary_res.stderr.lower())

            # Error guard: missing route_id fails clearly
            bad_route = copy.deepcopy(v2_stdin_bundle)
            bad_route["transport_options"][0]["legs"][0]["route_id"] = "route-nonexistent"
            with self.assertRaises(ValueError):
                rcp.plan(bad_route)


if __name__ == "__main__":
    unittest.main()
