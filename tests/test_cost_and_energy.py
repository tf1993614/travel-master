"""Unit and CLI contract tests for v2 multidimensional cost comparison (and energy planner)."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from typing import Any

from tests.helpers import PY, run_cli

MILESTONE = "m1"


def _place(
    name_zh: str,
    *,
    jurisdiction: str = "CN",
    timezone: str = "Asia/Shanghai",
    code: str | None = None,
    local_name: str | None = None,
) -> dict[str, Any]:
    place: dict[str, Any] = {
        "name_zh": name_zh,
        "jurisdiction": jurisdiction,
        "timezone": timezone,
    }
    if code:
        place["code"] = code
    if local_name:
        place["local_name"] = local_name
    return place


def _money(amount: str | int | float, currency: str = "CNY") -> dict[str, str]:
    return {"amount": str(amount), "currency": currency}


def _make_domestic_flight_bundle() -> dict[str, Any]:
    """Build a realistic Beijing -> Sanya 4-day Trip Bundle v2 with flight_transit, flight_rental, and self_drive (not_applicable)."""
    beijing = _place("北京", code="PEK")
    sanya = _place("三亚", code="SYX")
    return {
        "schema_version": "trip_bundle.v2",
        "trip": {
            "title": "北京至三亚4日旅行方案",
            "origin": beijing,
            "destinations": [sanya],
            "destination": "三亚",
            "start_date": "2026-10-01",
            "end_date": "2026-10-04",
            "days": 4,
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
            "preferences": {
                "priority": "balanced",
                "budget_tier": "comfort",
                "needs_checked_baggage": True,
                "compare_modes": ["flight_transit", "flight_rental", "self_drive"],
            },
        },
        "vehicles": [
            {
                "id": "veh-sanya-rental",
                "ownership": "rental",
                "vehicle_class": "compact",
                "energy_type": "gasoline",
                "fuel_consumption_l_per_100km": 8.0,
                "usable_range_km": 550,
                "reserve_ratio": 0.2,
                "fuel_price_per_l": _money("8.5", "CNY"),
                "rental_terms": {
                    "daily_rate": _money("240", "CNY"),
                    "rental_days": 3,
                    "one_way_fee": _money("80", "CNY"),
                    "source_id": "src-rental",
                },
            }
        ],
        "routes": [
            {
                "id": "route-pek-transfer-out",
                "mode": "taxi_rideshare",
                "origin": beijing,
                "destination": beijing,
                "travel_regions": ["mainland_china"],
                "distance_km": 32,
                "duration_min": 45,
                "toll_status": "confirmed_zero",
                "toll": _money("0", "CNY"),
                "fare": _money("90", "CNY"),
                "source_id": "src-amap-1",
            },
            {
                "id": "route-pek-transfer-ret",
                "mode": "taxi_rideshare",
                "origin": beijing,
                "destination": beijing,
                "travel_regions": ["mainland_china"],
                "distance_km": 32,
                "duration_min": 45,
                "toll_status": "confirmed_zero",
                "toll": _money("0", "CNY"),
                "fare": _money("90", "CNY"),
                "source_id": "src-amap-2",
            },
            {
                "id": "route-syx-transfer-out",
                "mode": "taxi_rideshare",
                "origin": sanya,
                "destination": sanya,
                "travel_regions": ["mainland_china"],
                "distance_km": 18,
                "duration_min": 30,
                "toll_status": "confirmed_zero",
                "toll": _money("0", "CNY"),
                "fare": _money("60", "CNY"),
                "source_id": "src-amap-3",
            },
            {
                "id": "route-syx-transfer-ret",
                "mode": "taxi_rideshare",
                "origin": sanya,
                "destination": sanya,
                "travel_regions": ["mainland_china"],
                "distance_km": 18,
                "duration_min": 30,
                "toll_status": "confirmed_zero",
                "toll": _money("0", "CNY"),
                "fare": _money("60", "CNY"),
                "source_id": "src-amap-4",
            },
            {
                "id": "route-sanya-drive-d2",
                "mode": "rental_car",
                "origin": sanya,
                "destination": sanya,
                "travel_regions": ["mainland_china"],
                "distance_km": 100,
                "duration_min": 120,
                "toll_status": "provided",
                "toll": _money("35", "CNY"),
                "source_id": "src-amap-5",
            },
            {
                "id": "route-sanya-drive-d3",
                "mode": "rental_car",
                "origin": sanya,
                "destination": sanya,
                "travel_regions": ["mainland_china"],
                "distance_km": 50,
                "duration_min": 60,
                "toll_status": "confirmed_zero",
                "toll": _money("0", "CNY"),
                "source_id": "src-amap-6",
            },
        ],
        "tickets": [
            {
                "id": "tkt-pek-syx",
                "transport_type": "flight",
                "provider": "FlyAI",
                "carrier": "CA",
                "service_no": "CA1353",
                "origin_hub": beijing,
                "destination_hub": sanya,
                "depart_at": "2026-10-01T08:30:00+08:00",
                "arrive_at": "2026-10-01T12:30:00+08:00",
                "duration_min": 240,
                "fare_status": "live_exact",
                "fare": _money("900", "CNY"),
                "taxes_included": False,
                "taxes_and_fees": _money("110", "CNY"),
                "count": 2,
                "cabin_or_class": "economy",
                "source_id": "src-flight-out",
                "flight_details": {
                    "stops": 0,
                    "segments": [],
                    "is_self_transfer": False,
                    "checked_baggage": {
                        "included": False,
                        "allowance": "0kg",
                        "extra_fee": _money("100", "CNY"),
                    },
                    "refund_change_policy": {"status": "verified", "summary": "按航司客规"},
                },
            },
            {
                "id": "tkt-syx-pek",
                "transport_type": "flight",
                "provider": "FlyAI",
                "carrier": "CA",
                "service_no": "CA1354",
                "origin_hub": sanya,
                "destination_hub": beijing,
                "depart_at": "2026-10-04T15:00:00+08:00",
                "arrive_at": "2026-10-04T19:00:00+08:00",
                "duration_min": 240,
                "fare_status": "live_exact",
                "fare": _money("950", "CNY"),
                "taxes_included": True,
                "taxes_and_fees": None,
                "count": 2,
                "cabin_or_class": "economy",
                "source_id": "src-flight-ret",
                "flight_details": {
                    "stops": 0,
                    "segments": [],
                    "is_self_transfer": False,
                    "checked_baggage": {
                        "included": True,
                        "allowance": "20kg",
                        "extra_fee": None,
                    },
                    "refund_change_policy": {"status": "verified", "summary": "按航司客规"},
                },
            },
        ],
        "hotels": [
            {
                "id": "hotel-syx-1",
                "city": "三亚",
                "name": "亚龙湾度假酒店",
                "nights": 3,
                "rooms": 1,
                "nightly_rate": _money("600", "CNY"),
                "taxes_included": True,
                "source_id": "src-hotel-1",
            }
        ],
        "fx_rates": [],
        "trip_fees": [
            {
                "kind": "insurance",
                "label": "旅行意外险",
                "cost": _money("50", "CNY"),
                "per_person": True,
                "source_id": "src-fee-ins",
            }
        ],
        "cost_inputs": {
            "parking_per_day": _money("30", "CNY"),
            "local_transit_per_day": _money("100", "CNY"),
            "meal_per_person_day": _money("150", "CNY"),
            "misc": _money("200", "CNY"),
        },
        "transport_options": [
            {
                "id": "flight_transit",
                "name": "直飞三亚 + 市内打车/公交",
                "template": "flight_transit",
                "applicability": "applicable",
                "legs": [
                    {
                        "id": "leg-ft-1",
                        "role": "airport_transfer",
                        "mode": "taxi_rideshare",
                        "origin": beijing,
                        "destination": beijing,
                        "travel_regions": ["mainland_china"],
                        "route_id": "route-pek-transfer-out",
                    },
                    {
                        "id": "leg-ft-2",
                        "role": "outbound",
                        "mode": "flight",
                        "origin": beijing,
                        "destination": sanya,
                        "travel_regions": ["mainland_china"],
                        "ticket_id": "tkt-pek-syx",
                    },
                    {
                        "id": "leg-ft-3",
                        "role": "airport_transfer",
                        "mode": "taxi_rideshare",
                        "origin": sanya,
                        "destination": sanya,
                        "travel_regions": ["mainland_china"],
                        "route_id": "route-syx-transfer-out",
                    },
                    {
                        "id": "leg-ft-4",
                        "role": "airport_transfer",
                        "mode": "taxi_rideshare",
                        "origin": sanya,
                        "destination": sanya,
                        "travel_regions": ["mainland_china"],
                        "route_id": "route-syx-transfer-ret",
                    },
                    {
                        "id": "leg-ft-5",
                        "role": "return",
                        "mode": "flight",
                        "origin": sanya,
                        "destination": beijing,
                        "travel_regions": ["mainland_china"],
                        "ticket_id": "tkt-syx-pek",
                    },
                    {
                        "id": "leg-ft-6",
                        "role": "airport_transfer",
                        "mode": "taxi_rideshare",
                        "origin": beijing,
                        "destination": beijing,
                        "travel_regions": ["mainland_china"],
                        "route_id": "route-pek-transfer-ret",
                    },
                ],
            },
            {
                "id": "flight_rental",
                "name": "直飞三亚 + 目的地租车",
                "template": "flight_rental",
                "applicability": "applicable",
                "option_fees": [
                    {
                        "kind": "child_seat",
                        "label": "租车附加保障",
                        "cost": _money("90", "CNY"),
                        "per_person": False,
                        "source_id": "src-opt-fee",
                    }
                ],
                "legs": [
                    {
                        "id": "leg-fr-1",
                        "role": "airport_transfer",
                        "mode": "taxi_rideshare",
                        "origin": beijing,
                        "destination": beijing,
                        "travel_regions": ["mainland_china"],
                        "route_id": "route-pek-transfer-out",
                    },
                    {
                        "id": "leg-fr-2",
                        "role": "outbound",
                        "mode": "flight",
                        "origin": beijing,
                        "destination": sanya,
                        "travel_regions": ["mainland_china"],
                        "ticket_id": "tkt-pek-syx",
                    },
                    {
                        "id": "leg-fr-3",
                        "role": "in_destination",
                        "mode": "rental_car",
                        "origin": sanya,
                        "destination": sanya,
                        "travel_regions": ["mainland_china"],
                        "route_id": "route-sanya-drive-d2",
                        "vehicle_id": "veh-sanya-rental",
                        "day_index": 2,
                    },
                    {
                        "id": "leg-fr-4",
                        "role": "in_destination",
                        "mode": "rental_car",
                        "origin": sanya,
                        "destination": sanya,
                        "travel_regions": ["mainland_china"],
                        "route_id": "route-sanya-drive-d3",
                        "vehicle_id": "veh-sanya-rental",
                        "day_index": 3,
                    },
                    {
                        "id": "leg-fr-5",
                        "role": "return",
                        "mode": "flight",
                        "origin": sanya,
                        "destination": beijing,
                        "travel_regions": ["mainland_china"],
                        "ticket_id": "tkt-syx-pek",
                    },
                    {
                        "id": "leg-fr-6",
                        "role": "airport_transfer",
                        "mode": "taxi_rideshare",
                        "origin": beijing,
                        "destination": beijing,
                        "travel_regions": ["mainland_china"],
                        "route_id": "route-pek-transfer-ret",
                    },
                ],
            },
            {
                "id": "self_drive",
                "name": "北京全程自驾至三亚",
                "template": "self_drive",
                "applicability": "not_applicable",
                "not_applicable_reason": "单程超 2800 km 且需琼州海峡轮渡，4 日行程不可行。",
                "legs": [],
            },
        ],
        "daily_plans": [],
        "risks": [],
        "sources": [],
    }


class TestCostCompareV2(unittest.TestCase):
    MILESTONE = "m1"

    def test_v2_dynamic_options_canonical_components_not_applicable_and_clean_merge(self) -> None:
        import trip_bundle_v2 as v2

        bundle = _make_domestic_flight_bundle()
        with tempfile.TemporaryDirectory() as tmp:
            inp = Path(tmp) / "bundle_v2.json"
            merged_out = Path(tmp) / "bundle_v2_merged.json"
            inp.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")

            res = run_cli(
                [
                    PY,
                    "scripts/cost_compare.py",
                    str(inp),
                    "--merge",
                    "-o",
                    str(merged_out),
                    "--pretty",
                ]
            )
            self.assertEqual(res.returncode, 0)
            merged = json.loads(merged_out.read_text(encoding="utf-8"))
            self.assertEqual(v2.find_legacy_fields_in_v2(merged), [])

            cc = merged["cost_comparison"]
            self.assertEqual(cc["schema_version"], "cost_comparison.v2")
            self.assertEqual(cc["settlement_currency"], "CNY")
            self.assertNotIn("currency", cc)
            self.assertEqual(cc["priority_profile"], "balanced")
            self.assertEqual(
                cc["weights"],
                {"cost": 40, "duration": 30, "transfers": 15, "driving_comfort": 15},
            )
            self.assertEqual(cc["recommendation_status"], "recommended")
            self.assertIn(cc["recommended_option_id"], {"flight_transit", "flight_rental"})

            by_id = {opt["option_id"]: opt for opt in cc["options"]}
            self.assertEqual(set(by_id), {"flight_transit", "flight_rental", "self_drive"})

            # not_applicable option is neither priced nor scored
            sd = by_id["self_drive"]
            self.assertEqual(sd["applicability"], "not_applicable")
            self.assertEqual(sd["status"], "not_applicable")
            self.assertIn("琼州海峡", sd["not_applicable_reason"])
            self.assertIsNone(sd["total"])
            self.assertIsNone(sd["scores"])
            self.assertEqual(sd["components"], {})

            # flight_transit hand-verified totals:
            # tickets = (900 + 950) * 2 = 3700.00
            # ticket_taxes_and_baggage = (110 + 100) * 2 = 420.00
            # hub_transfers = 90 + 60 + 60 + 90 = 300.00
            # hotels = 600 * 3 * 1 = 1800.00
            # local_transit = 100 * 4 = 400.00
            # entry_and_option_fees = 50 * 2 = 100.00
            # meals = 150 * 2 * 4 = 1200.00
            # misc = 200.00
            # total = 8120.00
            ft = by_id["flight_transit"]
            self.assertEqual(ft["status"], "complete")
            self.assertNotIn("total_cny", ft)
            self.assertEqual(
                ft["components"],
                {
                    "tickets": "3700.00",
                    "ticket_taxes_and_baggage": "420.00",
                    "hub_transfers": "300.00",
                    "hotels": "1800.00",
                    "local_transit": "400.00",
                    "entry_and_option_fees": "100.00",
                    "meals": "1200.00",
                    "misc": "200.00",
                },
            )
            self.assertEqual(ft["total"], "8120.00")
            self.assertEqual(ft["original_currency_totals"], {"CNY": "8120.00"})
            self.assertIsNone(ft["total_range"])

            # flight_rental hand-verified totals:
            # tickets = 3700.00
            # ticket_taxes_and_baggage = 420.00
            # hub_transfers = 90 + 90 = 180.00
            # hotels = 1800.00
            # rental = 240 * 3 + 80 = 800.00
            # driving_energy = 150 / 100 * 8.0 * 8.5 = 102.00
            # tolls = 35.00
            # parking = 30 * 3 = 90.00 (from rental_terms.rental_days)
            # entry_and_option_fees = 50 * 2 + 90 = 190.00
            # meals = 1200.00
            # misc = 200.00
            # total = 8717.00
            fr = by_id["flight_rental"]
            self.assertEqual(fr["status"], "complete")
            self.assertEqual(
                fr["components"],
                {
                    "tickets": "3700.00",
                    "ticket_taxes_and_baggage": "420.00",
                    "hub_transfers": "180.00",
                    "hotels": "1800.00",
                    "rental": "800.00",
                    "driving_energy": "102.00",
                    "tolls": "35.00",
                    "parking": "90.00",
                    "entry_and_option_fees": "190.00",
                    "meals": "1200.00",
                    "misc": "200.00",
                },
            )
            self.assertEqual(fr["total"], "8717.00")
            self.assertEqual(
                sum((Decimal(v) for v in fr["components"].values()), Decimal("0")),
                Decimal(fr["total"]),
            )
            self.assertIn("headline_zh", cc["recommendation_summary"])
            self.assertTrue(cc["recommendation_summary"]["reasons_zh"])
            self.assertTrue(ft["scores"]["badges"])

    def test_flight_tax_and_baggage_completeness_gates_hotel_tax_nonblocking_and_leg_metrics_gates(
        self,
    ) -> None:
        import cost_compare

        # 1. Flight taxes_included == None -> forced incomplete
        b_null_tax = _make_domestic_flight_bundle()
        b_null_tax["tickets"][0]["taxes_included"] = None
        res_null_tax = cost_compare.compare(b_null_tax)
        ft_null = next(o for o in res_null_tax["options"] if o["option_id"] == "flight_transit")
        self.assertEqual(ft_null["status"], "incomplete")
        self.assertTrue(any("taxes_included" in m for m in ft_null["missing_required"]))

        # 2. Flight taxes_included == False without taxes_and_fees -> forced incomplete
        b_no_tax_fee = _make_domestic_flight_bundle()
        b_no_tax_fee["tickets"][0]["taxes_included"] = False
        b_no_tax_fee["tickets"][0]["taxes_and_fees"] = None
        res_no_tax = cost_compare.compare(b_no_tax_fee)
        ft_no_tax = next(o for o in res_no_tax["options"] if o["option_id"] == "flight_transit")
        self.assertEqual(ft_no_tax["status"], "incomplete")
        self.assertTrue(any("taxes_and_fees" in m for m in ft_no_tax["missing_required"]))

        # 3. needs_checked_baggage=True & checked_baggage.included in (False, None) without extra_fee -> incomplete
        for bag_inc in (False, None):
            with self.subTest(checked_baggage_included=bag_inc):
                b_bag = _make_domestic_flight_bundle()
                b_bag["tickets"][0]["flight_details"]["checked_baggage"]["included"] = bag_inc
                b_bag["tickets"][0]["flight_details"]["checked_baggage"]["extra_fee"] = None
                res_bag = cost_compare.compare(b_bag)
                ft_bag = next(o for o in res_bag["options"] if o["option_id"] == "flight_transit")
                self.assertEqual(ft_bag["status"], "incomplete")
                self.assertTrue(any("checked_baggage" in m for m in ft_bag["missing_required"]))

        # 4. needs_checked_baggage=False allows omitted extra_fee without blocking
        b_no_need_bag = _make_domestic_flight_bundle()
        b_no_need_bag["trip"]["preferences"]["needs_checked_baggage"] = False
        b_no_need_bag["tickets"][0]["flight_details"]["checked_baggage"]["included"] = False
        b_no_need_bag["tickets"][0]["flight_details"]["checked_baggage"]["extra_fee"] = None
        res_no_need = cost_compare.compare(b_no_need_bag)
        ft_no_need = next(o for o in res_no_need["options"] if o["option_id"] == "flight_transit")
        self.assertEqual(ft_no_need["status"], "complete")
        # Only taxes (110 * 2 = 220), no baggage fee added
        self.assertEqual(ft_no_need["components"]["ticket_taxes_and_baggage"], "220.00")

        # 5. Hotel city tax unknown (taxes_included=None or False without extra_taxes_per_night) does NOT block
        b_hotel_tax = _make_domestic_flight_bundle()
        b_hotel_tax["hotels"][0]["taxes_included"] = None
        res_hotel_tax = cost_compare.compare(b_hotel_tax)
        ft_ht = next(o for o in res_hotel_tax["options"] if o["option_id"] == "flight_transit")
        self.assertEqual(ft_ht["status"], "complete")
        self.assertTrue(any("城市税" in a or "附加税" in a for a in ft_ht["assumptions"]))

        # 6. Hub transfer priority: ticket/route fare -> cost_inputs fallback -> incomplete if all missing
        b_hub_fb = _make_domestic_flight_bundle()
        b_hub_fb["routes"][0]["fare"] = None  # PEK outbound transfer lacks route.fare
        # Without cost_inputs hub_transfer fallback -> incomplete
        res_hub_miss = cost_compare.compare(b_hub_fb)
        ft_hub_miss = next(o for o in res_hub_miss["options"] if o["option_id"] == "flight_transit")
        self.assertEqual(ft_hub_miss["status"], "incomplete")
        self.assertTrue(any("hub_transfer" in m for m in ft_hub_miss["missing_required"]))

        # With cost_inputs.by_option hub_transfer_fare fallback -> complete
        b_hub_fb["cost_inputs"]["by_option"] = {
            "flight_transit": {"hub_transfer_fare": _money("75", "CNY")},
            "flight_rental": {"hub_transfer_fare": _money("85", "CNY")},
        }
        res_hub_ok = cost_compare.compare(b_hub_fb)
        ft_hub_ok = next(o for o in res_hub_ok["options"] if o["option_id"] == "flight_transit")
        fr_hub_ok = next(o for o in res_hub_ok["options"] if o["option_id"] == "flight_rental")
        self.assertEqual(ft_hub_ok["status"], "complete")
        self.assertEqual(ft_hub_ok["components"]["hub_transfers"], "285.00")  # 75 + 60 + 60 + 90
        self.assertEqual(fr_hub_ok["status"], "complete")
        self.assertEqual(fr_hub_ok["components"]["hub_transfers"], "175.00")  # 85 + 90

        # Ticket-bound hub transfer with unavailable fare falls back to cost_inputs before marking incomplete
        b_hub_tkt_fb = _make_domestic_flight_bundle()
        b_hub_tkt_fb["tickets"].append(
            {
                "id": "tkt-airport-exp-unavail",
                "transport_type": "rail",
                "service_no": "AE1",
                "duration_min": 30,
                "fare_status": "unavailable_schedule_only",
                "fare": None,
                "taxes_included": True,
                "count": 2,
                "source_id": "src-ae",
            }
        )
        b_hub_tkt_fb["transport_options"][0]["legs"][0].pop("route_id", None)
        b_hub_tkt_fb["transport_options"][0]["legs"][0]["mode"] = "rail"
        b_hub_tkt_fb["transport_options"][0]["legs"][0]["ticket_id"] = "tkt-airport-exp-unavail"
        b_hub_tkt_fb["cost_inputs"]["by_option"] = {
            "flight_transit": {"hub_transfer_fare": _money("50", "CNY")},
        }
        res_hub_tkt_ok = cost_compare.compare(b_hub_tkt_fb)
        ft_tkt_ok = next(o for o in res_hub_tkt_ok["options"] if o["option_id"] == "flight_transit")
        self.assertEqual(ft_tkt_ok["status"], "complete")
        self.assertEqual(ft_tkt_ok["components"]["hub_transfers"], "260.00")  # 50 + 60 + 60 + 90

        # 7. Missing duration_min on trunk leg & missing distance_km on driving leg -> incomplete
        b_no_dur = _make_domestic_flight_bundle()
        b_no_dur["tickets"][0]["duration_min"] = None
        res_no_dur = cost_compare.compare(b_no_dur)
        ft_no_dur = next(o for o in res_no_dur["options"] if o["option_id"] == "flight_transit")
        self.assertEqual(ft_no_dur["status"], "incomplete")
        self.assertTrue(any("duration_min" in m for m in ft_no_dur["missing_required"]))

        b_no_dist = _make_domestic_flight_bundle()
        b_no_dist["routes"][4]["distance_km"] = None
        res_no_dist = cost_compare.compare(b_no_dist)
        fr_no_dist = next(o for o in res_no_dist["options"] if o["option_id"] == "flight_rental")
        self.assertEqual(fr_no_dist["status"], "incomplete")
        self.assertTrue(any("distance" in m for m in fr_no_dist["missing_required"]))

    def test_reference_range_estimated_passes_dedup_fees_and_rental_3x3_presets(self) -> None:
        import cost_compare

        tokyo = _place("东京", jurisdiction="JP", timezone="Asia/Tokyo", local_name="Tokyo")
        osaka = _place("大阪", jurisdiction="JP", timezone="Asia/Tokyo", local_name="Osaka")

        # 1. reference_range (midpoint vs explicit fare) + passes/pass_covered dedup + trip_fees/option_fees
        bundle = {
            "schema_version": "trip_bundle.v2",
            "trip": {
                "title": "东京至大阪3日铁路对比",
                "origin": tokyo,
                "destinations": [osaka],
                "destination": "大阪",
                "start_date": "2026-10-01",
                "end_date": "2026-10-03",
                "days": 3,
                "travelers": 2,
                "rooms": 1,
                "currency": "CNY",
                "travel_regions": ["overseas"],
                "border_crossing": {
                    "type": "none",
                    "from_jurisdiction": "JP",
                    "to_jurisdiction": "JP",
                    "override_reason": None,
                },
                "preferences": {"priority": "budget_first"},
            },
            "vehicles": [
                {
                    "id": "veh-rent-suv-unknown",
                    "ownership": "rental",
                    "vehicle_class": "suv",
                    "energy_type": "gasoline",
                    "fuel_price_per_l": _money("10", "CNY"),
                    "rental_terms": {
                        "daily_rate": _money("300", "CNY"),
                        "rental_days": 2,
                        "one_way_fee": None,
                    },
                },
                {
                    "id": "veh-rent-ev-unknown",
                    "ownership": "rental",
                    "vehicle_class": "compact",
                    "energy_type": "ev",
                    "charge_price_per_kwh": _money("2", "CNY"),
                    "rental_terms": {
                        "daily_rate": _money("260", "CNY"),
                        "rental_days": 2,
                        "one_way_fee": None,
                    },
                },
            ],
            "routes": [
                {
                    "id": "r-drive-out",
                    "mode": "rental_car",
                    "origin": tokyo,
                    "destination": osaka,
                    "travel_regions": ["overseas"],
                    "distance_km": 200,
                    "duration_min": 180,
                    "toll_status": "pass_covered",
                    "toll": None,
                    "pass_id": "pass-etc",
                    "source_id": "src-r1",
                },
                {
                    "id": "r-drive-ret",
                    "mode": "rental_car",
                    "origin": osaka,
                    "destination": tokyo,
                    "travel_regions": ["overseas"],
                    "distance_km": 200,
                    "duration_min": 180,
                    "toll_status": "pass_covered",
                    "toll": None,
                    "pass_id": "pass-etc",
                    "source_id": "src-r2",
                },
                {
                    "id": "r-local-metro",
                    "mode": "public_transit",
                    "origin": osaka,
                    "destination": osaka,
                    "travel_regions": ["overseas"],
                    "distance_km": 12,
                    "duration_min": 30,
                    "toll_status": "confirmed_zero",
                    "toll": _money("0", "CNY"),
                    "fare": _money("25", "CNY"),
                    "source_id": "src-r3",
                },
            ],
            "tickets": [
                {
                    "id": "tkt-range-mid",
                    "transport_type": "rail",
                    "service_no": "NOZOMI-1",
                    "duration_min": 150,
                    "fare_status": "reference_range",
                    "fare": None,
                    "fare_range": {"min": "600", "max": "700", "currency": "CNY"},
                    "taxes_included": True,
                    "count": 2,
                    "source_id": "src-t1",
                },
                {
                    "id": "tkt-range-explicit",
                    "transport_type": "rail",
                    "service_no": "NOZOMI-2",
                    "duration_min": 150,
                    "fare_status": "reference_range",
                    "fare": _money("620", "CNY"),
                    "fare_range": {"min": "600", "max": "700", "currency": "CNY"},
                    "taxes_included": True,
                    "count": 2,
                    "source_id": "src-t2",
                },
                {
                    "id": "tkt-pass-out",
                    "transport_type": "rail",
                    "service_no": "HIKARI-1",
                    "duration_min": 180,
                    "fare_status": "pass_covered",
                    "fare": None,
                    "pass_id": "pass-jr",
                    "taxes_included": True,
                    "count": 2,
                    "source_id": "src-t3",
                },
                {
                    "id": "tkt-pass-ret",
                    "transport_type": "rail",
                    "service_no": "HIKARI-2",
                    "duration_min": 180,
                    "fare_status": "pass_covered",
                    "fare": None,
                    "pass_id": "pass-jr",
                    "taxes_included": True,
                    "count": 2,
                    "source_id": "src-t4",
                },
            ],
            "hotels": [
                {
                    "id": "h1",
                    "name": "大阪酒店",
                    "nights": 2,
                    "rooms": 1,
                    "nightly_rate": _money("500", "CNY"),
                    "taxes_included": True,
                    "source_id": "src-h1",
                }
            ],
            "trip_fees": [
                {
                    "kind": "visa",
                    "label": "签证费",
                    "cost": _money("150", "CNY"),
                    "per_person": True,
                    "source_id": "src-visa",
                },
                {
                    "kind": "wifi",
                    "label": "限定方案随身WiFi",
                    "cost": _money("60", "CNY"),
                    "per_person": False,
                    "option_ids": ["hsr_range"],
                    "source_id": "src-wifi",
                },
            ],
            "cost_inputs": {
                "local_transit_per_day": _money("80", "CNY"),
            },
            "fx_rates": [],
            "transport_options": [
                {
                    "id": "hsr_range",
                    "name": "新干线单买（参考区间）",
                    "template": "hsr",
                    "applicability": "applicable",
                    "legs": [
                        {"id": "l1", "role": "outbound", "mode": "rail", "origin": tokyo, "destination": osaka, "ticket_id": "tkt-range-mid"},
                        {"id": "l2", "role": "in_destination", "mode": "public_transit", "origin": osaka, "destination": osaka, "route_id": "r-local-metro"},
                        {"id": "l3", "role": "return", "mode": "rail", "origin": osaka, "destination": tokyo, "ticket_id": "tkt-range-explicit"},
                    ],
                },
                {
                    "id": "hsr_pass",
                    "name": "铁路周游券方案",
                    "template": "hsr",
                    "applicability": "applicable",
                    "passes": [
                        {
                            "id": "pass-jr",
                            "kind": "rail_pass",
                            "name": "JR 区域周游券",
                            "cost": _money("1500", "CNY"),
                            "coverage_summary": "往返铁路通票",
                            "source_id": "src-pass-jr",
                        },
                        {
                            "id": "pass-metro",
                            "kind": "transit_pass",
                            "name": "大阪地铁通票（团体1份）",
                            "cost": _money("120", "CNY"),
                            "per_person": False,
                            "coverage_summary": "市内交通",
                            "source_id": "src-pass-metro",
                        },
                    ],
                    "legs": [
                        {"id": "lp1", "role": "outbound", "mode": "rail", "origin": tokyo, "destination": osaka, "ticket_id": "tkt-pass-out"},
                        {"id": "lp2", "role": "return", "mode": "rail", "origin": osaka, "destination": tokyo, "ticket_id": "tkt-pass-ret"},
                    ],
                },
                {
                    "id": "drive_suv_pass",
                    "name": "未知车款SUV租车 + 高速通票",
                    "template": "custom",
                    "applicability": "applicable",
                    "passes": [
                        {
                            "id": "pass-etc",
                            "kind": "toll_pass",
                            "name": "ETC 高速通票",
                            "cost": _money("220", "CNY"),
                            "coverage_summary": "全程高速",
                            "source_id": "src-etc",
                        }
                    ],
                    "legs": [
                        {"id": "ld1", "role": "outbound", "mode": "rental_car", "origin": tokyo, "destination": osaka, "route_id": "r-drive-out", "vehicle_id": "veh-rent-suv-unknown", "day_index": 1},
                        {"id": "ld2", "role": "return", "mode": "rental_car", "origin": osaka, "destination": tokyo, "route_id": "r-drive-ret", "vehicle_id": "veh-rent-suv-unknown", "day_index": 3},
                    ],
                },
                {
                    "id": "drive_ev_qty",
                    "name": "未知车款纯电租车 + 显式数量通票",
                    "template": "custom",
                    "applicability": "applicable",
                    "passes": [
                        {
                            "id": "pass-etc",
                            "kind": "toll_pass",
                            "name": "ETC 高速通票（2车）",
                            "cost": _money("220", "CNY"),
                            "quantity": 2,
                            "coverage_summary": "双车高速",
                            "source_id": "src-etc",
                        }
                    ],
                    "legs": [
                        {"id": "le1", "role": "outbound", "mode": "rental_car", "origin": tokyo, "destination": osaka, "route_id": "r-drive-out", "vehicle_id": "veh-rent-ev-unknown", "day_index": 1},
                        {"id": "le2", "role": "return", "mode": "rental_car", "origin": osaka, "destination": tokyo, "route_id": "r-drive-ret", "vehicle_id": "veh-rent-ev-unknown", "day_index": 3},
                    ],
                },
            ],
            "daily_plans": [],
            "risks": [],
            "sources": [],
        }

        res = cost_compare.compare(bundle)
        by_id = {o["option_id"]: o for o in res["options"]}

        # hsr_range:
        # tickets point = 650*2 (midpoint) + 620*2 (explicit) = 1300 + 1240 = 2540.00
        # tickets min = (600 + 600)*2 = 2400.00, max = (700 + 700)*2 = 2800.00
        # local_transit = explicit route fare 25 * 2 = 50.00 (global local_transit_per_day NOT stacked!)
        # hotels = 1000.00; entry_and_option_fees = 150*2 + 60 = 360.00
        # total = 3950.00; total_range = {min: 3810.00, max: 4210.00}
        hr = by_id["hsr_range"]
        self.assertEqual(hr["status"], "estimated")
        self.assertEqual(hr["components"]["tickets"], "2540.00")
        self.assertEqual(hr["components"]["local_transit"], "50.00")
        self.assertEqual(hr["components"]["entry_and_option_fees"], "360.00")
        self.assertEqual(hr["total"], "3950.00")
        self.assertEqual(hr["total_range"], {"min": "3810.00", "max": "4210.00"})
        self.assertIn("区间估算", hr["scores"]["badges"])

        # hsr_pass: pass_covered tickets add 0 to tickets; rail_pass defaults per-person (1500*2=3000) + transit_pass per_person=False (120) = 3120.00
        hp = by_id["hsr_pass"]
        self.assertEqual(hp["status"], "complete")
        self.assertNotIn("tickets", hp["components"])
        self.assertEqual(hp["components"]["passes"], "3120.00")
        self.assertEqual(hp["components"]["local_transit"], "240.00")  # 80 * 3 (no explicit in_destination legs)
        self.assertEqual(hp["components"]["entry_and_option_fees"], "300.00")  # visa only, not scoped wifi

        # drive_suv_pass: 3x3 preset gasoline suv = 9.5 L/100km -> 400/100 * 9.5 * 10 = 380.00; toll_pass default qty=1 -> 220.00; tolls omitted (pass_covered!)
        ds = by_id["drive_suv_pass"]
        self.assertEqual(ds["status"], "complete")
        self.assertNotIn("tolls", ds["components"])
        self.assertEqual(ds["components"]["passes"], "220.00")
        self.assertEqual(ds["components"]["driving_energy"], "380.00")
        self.assertTrue(any("conservative_default" in a for a in ds["assumptions"]))

        # drive_ev_qty: 3x3 preset ev compact = 17.0 kWh/100km -> 400/100 * 17.0 * 2 = 136.00; explicit quantity=2 -> passes 440.00
        de = by_id["drive_ev_qty"]
        self.assertEqual(de["status"], "complete")
        self.assertNotIn("tolls", de["components"])
        self.assertEqual(de["components"]["passes"], "440.00")
        self.assertEqual(de["components"]["driving_energy"], "136.00")

        # 2. Estimated option can be officially recommended (estimated_recommended) when it wins
        only_est = copy.deepcopy(bundle)
        only_est["transport_options"] = [bundle["transport_options"][0]]
        res_est = cost_compare.compare(only_est)
        self.assertEqual(res_est["recommendation_status"], "estimated_recommended")
        self.assertEqual(res_est["recommended_option_id"], "hsr_range")
        self.assertIn("估算推荐", res_est["options"][0]["scores"]["badges"])

        # 3. Missing fuel/charge unit price on rental -> NEVER hardcode, forced incomplete
        no_price = copy.deepcopy(bundle)
        no_price["vehicles"][0].pop("fuel_price_per_l")
        no_price["vehicles"][1].pop("charge_price_per_kwh")
        res_np = cost_compare.compare(no_price)
        np_by_id = {o["option_id"]: o for o in res_np["options"]}
        self.assertEqual(np_by_id["drive_suv_pass"]["status"], "incomplete")
        self.assertEqual(np_by_id["drive_ev_qty"]["status"], "incomplete")

        # 4. Owned vehicle missing consumption -> NEVER applies rental defaults -> incomplete
        owned_missing = copy.deepcopy(bundle)
        owned_missing["vehicles"][0]["ownership"] = "owned"
        res_owned = cost_compare.compare(owned_missing)
        om_by_id = {o["option_id"]: o for o in res_owned["options"]}
        self.assertEqual(om_by_id["drive_suv_pass"]["status"], "incomplete")

        # 5. Broken pass_id on pass_covered ticket or missing fare_range on reference_range -> incomplete
        bad_pass = copy.deepcopy(bundle)
        bad_pass["tickets"][2]["pass_id"] = "nonexistent-pass"
        bad_pass["tickets"][0]["fare_range"] = None
        res_bp = cost_compare.compare(bad_pass)
        bp_by_id = {o["option_id"]: o for o in res_bp["options"]}
        self.assertEqual(bp_by_id["hsr_pass"]["status"], "incomplete")
        self.assertEqual(bp_by_id["hsr_range"]["status"], "incomplete")

    def test_multicurrency_zero_spread_component_rounding_2dec_0dec_and_missing_fx_gate(self) -> None:
        import cost_compare

        paris = _place("巴黎", jurisdiction="FR", timezone="Europe/Paris", local_name="Paris")
        lyon = _place("里昂", jurisdiction="FR", timezone="Europe/Paris", local_name="Lyon")

        def _make_fx_bundle(settlement: str, fx_rates: list[dict[str, Any]], *, ticket_amt: str, hotel_amt: str, meal_amt: str, quote_cur: str = "EUR", misc_money: dict[str, str] | None = None) -> dict[str, Any]:
            return {
                "schema_version": "trip_bundle.v2",
                "trip": {
                    "title": f"多币种舍入测试 ({settlement})",
                    "origin": paris,
                    "destinations": [lyon],
                    "destination": "里昂",
                    "start_date": "2026-10-01",
                    "end_date": "2026-10-02",
                    "days": 2,
                    "travelers": 1,
                    "rooms": 1,
                    "currency": settlement,
                    "travel_regions": ["overseas"],
                    "border_crossing": {"type": "none", "from_jurisdiction": "FR", "to_jurisdiction": "FR", "override_reason": None},
                    "preferences": {"priority": "balanced"},
                },
                "vehicles": [],
                "routes": [],
                "tickets": [
                    {
                        "id": "t1",
                        "transport_type": "rail",
                        "service_no": "TGV1",
                        "duration_min": 120,
                        "fare_status": "live_exact",
                        "fare": _money(ticket_amt, quote_cur),
                        "taxes_included": True,
                        "count": 1,
                        "source_id": "src-t1",
                    },
                    {
                        "id": "t2",
                        "transport_type": "rail",
                        "service_no": "TGV2",
                        "duration_min": 120,
                        "fare_status": "live_exact",
                        "fare": _money(ticket_amt, quote_cur),
                        "taxes_included": True,
                        "count": 1,
                        "source_id": "src-t2",
                    },
                ],
                "hotels": [
                    {
                        "id": "h1",
                        "name": "里昂酒店",
                        "nights": 1,
                        "rooms": 1,
                        "nightly_rate": _money(hotel_amt, quote_cur),
                        "taxes_included": True,
                        "source_id": "src-h1",
                    }
                ],
                "cost_inputs": {
                    "meal_per_person_day": _money(meal_amt, quote_cur),
                    **({"misc": misc_money} if misc_money is not None else {}),
                },
                "fx_rates": fx_rates,
                "transport_options": [
                    {
                        "id": "hsr",
                        "name": "高铁往返",
                        "template": "hsr",
                        "applicability": "applicable",
                        "legs": [
                            {"id": "l1", "role": "outbound", "mode": "rail", "origin": paris, "destination": lyon, "ticket_id": "t1"},
                            {"id": "l2", "role": "return", "mode": "rail", "origin": lyon, "destination": paris, "ticket_id": "t2"},
                        ],
                    }
                ],
                "daily_plans": [],
                "risks": [],
                "sources": [],
            }

        # 1. CNY (2 decimals): direct EUR->CNY (7.854) + reciprocal CNY->JPY (21)
        # tickets: 1 EUR + 1 EUR = 15.708 -> 15.71 (NOT 7.85 + 7.85 = 15.70)
        # hotels: 2 EUR = 15.708 -> 15.71
        # meals: 1 EUR * 1 pax * 2 days = 2 EUR = 15.708 -> 15.71
        # misc: 100 JPY / 21 = 4.761904... -> 4.76
        # Sum of rounded components = 15.71 + 15.71 + 15.71 + 4.76 = 51.89
        # (End-only rounding of raw sum 51.8859... would match 51.89, so also check without misc: 47.13 vs raw 47.124 -> 47.12!)
        fx_cny = [
            {"base": "EUR", "quote": "CNY", "rate": "7.854", "rate_date": "2026-09-01", "rate_type": "reference_mid", "source_id": "src-fx-eur-cny"},
            {"base": "CNY", "quote": "JPY", "rate": "21", "rate_date": "2026-09-01", "rate_type": "reference_mid", "source_id": "src-fx-cny-jpy"},
        ]
        b_cny_no_misc = _make_fx_bundle("CNY", fx_cny, ticket_amt="1", hotel_amt="2", meal_amt="1")
        r_cny_nm = cost_compare.compare(b_cny_no_misc)
        opt_nm = r_cny_nm["options"][0]
        self.assertEqual(opt_nm["components"], {"tickets": "15.71", "hotels": "15.71", "meals": "15.71"})
        self.assertEqual(opt_nm["total"], "47.13")  # NOT 47.12!
        self.assertEqual(opt_nm["original_currency_totals"], {"EUR": "6.00"})

        b_cny_mix = _make_fx_bundle("CNY", fx_cny, ticket_amt="1", hotel_amt="2", meal_amt="1", misc_money=_money("100", "JPY"))
        r_cny_mix = cost_compare.compare(b_cny_mix)
        opt_mix = r_cny_mix["options"][0]
        self.assertEqual(opt_mix["components"]["misc"], "4.76")
        self.assertEqual(opt_mix["total"], "51.89")
        self.assertEqual(opt_mix["original_currency_totals"], {"EUR": "6.00", "JPY": "100"})
        self.assertEqual({f["source_id"] for f in r_cny_mix["fx_rates_used"]}, {"src-fx-eur-cny", "src-fx-cny-jpy"})

        # 2. JPY (0 decimals): EUR->JPY = 162.35
        # tickets: 1 EUR + 1 EUR = 324.70 -> 325 (NOT 162 + 162 = 324)
        # hotels: 10 EUR = 1623.50 -> 1624 (ROUND_HALF_UP)
        # meals: 5 EUR * 1 * 2 = 10 EUR = 1623.50 -> 1624 (ROUND_HALF_UP)
        # Sum of rounded = 325 + 1624 + 1624 = 3573 (NOT raw 3571.70 -> 3572!)
        fx_jpy = [{"base": "EUR", "quote": "JPY", "rate": "162.35", "rate_date": "2026-09-01", "source_id": "src-fx-eur-jpy"}]
        r_jpy = cost_compare.compare(_make_fx_bundle("JPY", fx_jpy, ticket_amt="1", hotel_amt="10", meal_amt="5"))
        opt_jpy = r_jpy["options"][0]
        self.assertEqual(r_jpy["settlement_currency"], "JPY")
        self.assertEqual(opt_jpy["components"], {"tickets": "325", "hotels": "1624", "meals": "1624"})
        self.assertEqual(opt_jpy["total"], "3573")

        # 3. KRW (0 decimals): EUR->KRW = 1450.5
        # tickets: 1 EUR + 1 EUR = 2901.0 -> 2901; hotels: 1 EUR = 1450.5 -> 1451; meals: 0.5 EUR * 2 = 1 EUR = 1450.5 -> 1451
        # Sum of rounded = 2901 + 1451 + 1451 = 5803 (NOT raw 5802.0 -> 5802!)
        fx_krw = [{"base": "EUR", "quote": "KRW", "rate": "1450.5", "rate_date": "2026-09-01", "source_id": "src-fx-eur-krw"}]
        r_krw = cost_compare.compare(_make_fx_bundle("KRW", fx_krw, ticket_amt="1", hotel_amt="1", meal_amt="0.5"))
        opt_krw = r_krw["options"][0]
        self.assertEqual(opt_krw["components"], {"tickets": "2901", "hotels": "1451", "meals": "1451"})
        self.assertEqual(opt_krw["total"], "5803")

        # 4. EUR (2 decimals): CNY->EUR = 0.1274
        fx_eur = [{"base": "CNY", "quote": "EUR", "rate": "0.1274", "rate_date": "2026-09-01", "source_id": "src-fx-cny-eur"}]
        r_eur = cost_compare.compare(_make_fx_bundle("EUR", fx_eur, ticket_amt="100", hotel_amt="200", meal_amt="50", quote_cur="CNY"))
        opt_eur = r_eur["options"][0]
        self.assertEqual(opt_eur["components"], {"tickets": "25.48", "hotels": "25.48", "meals": "12.74"})
        self.assertEqual(opt_eur["total"], "63.70")

        # 5. Missing FX snapshot (including prohibited multi-hop USD->EUR->CNY) marks ONLY affected option incomplete & Blocked Contender
        b_miss_fx = copy.deepcopy(b_cny_no_misc)
        b_miss_fx["fx_rates"] = [
            {"base": "EUR", "quote": "CNY", "rate": "7.854", "rate_date": "2026-09-01", "source_id": "src-fx-eur-cny"},
            {"base": "USD", "quote": "EUR", "rate": "0.92", "rate_date": "2026-09-01", "source_id": "src-fx-usd-eur"},
        ]
        b_miss_fx["tickets"].extend(
            [
                {
                    "id": "t-usd-1",
                    "transport_type": "rail",
                    "service_no": "TGV-U1",
                    "duration_min": 120,
                    "fare_status": "live_exact",
                    "fare": _money("50", "USD"),
                    "taxes_included": True,
                    "count": 1,
                    "source_id": "src-tu1",
                },
                {
                    "id": "t-usd-2",
                    "transport_type": "rail",
                    "service_no": "TGV-U2",
                    "duration_min": 120,
                    "fare_status": "live_exact",
                    "fare": _money("50", "USD"),
                    "taxes_included": True,
                    "count": 1,
                    "source_id": "src-tu2",
                },
            ]
        )
        b_miss_fx["transport_options"].append(
            {
                "id": "hsr_usd",
                "name": "美元计价高铁（缺 USD->CNY 汇率）",
                "template": "hsr",
                "applicability": "applicable",
                "legs": [
                    {"id": "lu1", "role": "outbound", "mode": "rail", "origin": paris, "destination": lyon, "ticket_id": "t-usd-1"},
                    {"id": "lu2", "role": "return", "mode": "rail", "origin": lyon, "destination": paris, "ticket_id": "t-usd-2"},
                ],
            }
        )
        r_miss_fx = cost_compare.compare(b_miss_fx)
        mf_by_id = {o["option_id"]: o for o in r_miss_fx["options"]}
        self.assertEqual(mf_by_id["hsr"]["status"], "complete")
        self.assertEqual(mf_by_id["hsr_usd"]["status"], "incomplete")
        self.assertTrue(any("USD->CNY" in m for m in mf_by_id["hsr_usd"]["missing_required"]))
        self.assertEqual(r_miss_fx["recommendation_status"], "conditional")
        self.assertEqual(r_miss_fx["recommended_option_id"], "hsr")
        self.assertEqual(len(r_miss_fx["blocked_contenders"]), 1)
        self.assertEqual(r_miss_fx["blocked_contenders"][0]["option_id"], "hsr_usd")
        self.assertIsNone(r_miss_fx["blocked_contenders"][0]["known_lower_bound"])

    def test_four_preference_profiles_tie_break_chain_decoupled_metrics_and_daily_plans_invariance(
        self,
    ) -> None:
        import cost_compare

        shanghai = _place("上海", code="SHA")
        chengdu = _place("成都", code="CTU")
        hk = _place("香港", jurisdiction="HK", timezone="Asia/Hong_Kong", local_name="Hong Kong", code="HKG")

        # 1. Three-option fixture to verify all 4 Preference Profiles pick different winners
        def _profile_bundle(priority: str | None = None, budget_tier: str = "comfort") -> dict[str, Any]:
            prefs: dict[str, Any] = {"budget_tier": budget_tier, "needs_checked_baggage": False}
            if priority is not None:
                prefs["priority"] = priority
            return {
                "schema_version": "trip_bundle.v2",
                "trip": {
                    "title": "偏好配置验证",
                    "origin": shanghai,
                    "destinations": [chengdu],
                    "destination": "成都",
                    "start_date": "2026-10-01",
                    "end_date": "2026-10-03",
                    "days": 3,
                    "travelers": 1,
                    "rooms": 1,
                    "currency": "CNY",
                    "travel_regions": ["mainland_china"],
                    "border_crossing": {"type": "none", "from_jurisdiction": "CN", "to_jurisdiction": "CN", "override_reason": None},
                    "preferences": prefs,
                },
                "vehicles": [
                    {
                        "id": "veh-own",
                        "ownership": "owned",
                        "energy_type": "gasoline",
                        "usable_range_km": 600,
                        "reserve_ratio": 0.2,
                        "fuel_consumption_l_per_100km": 10.0,
                        "fuel_price_per_l": _money("10", "CNY"),
                    }
                ],
                "routes": [
                    {
                        "id": "r-sd-out",
                        "mode": "driving",
                        "origin": shanghai,
                        "destination": chengdu,
                        "travel_regions": ["mainland_china"],
                        "distance_km": 400,
                        "duration_min": 480,
                        "toll_status": "provided",
                        "toll": _money("100", "CNY"),
                        "source_id": "src-sd1",
                    },
                    {
                        "id": "r-sd-ret",
                        "mode": "driving",
                        "origin": chengdu,
                        "destination": shanghai,
                        "travel_regions": ["mainland_china"],
                        "distance_km": 400,
                        "duration_min": 480,
                        "toll_status": "provided",
                        "toll": _money("100", "CNY"),
                        "source_id": "src-sd2",
                    },
                ],
                "tickets": [
                    {
                        "id": "t-hsr-out",
                        "transport_type": "rail",
                        "service_no": "G1",
                        "duration_min": 300,
                        "fare_status": "live_exact",
                        "fare": _money("1000", "CNY"),
                        "taxes_included": True,
                        "count": 1,
                        "source_id": "src-h1",
                    },
                    {
                        "id": "t-hsr-ret",
                        "transport_type": "rail",
                        "service_no": "G2",
                        "duration_min": 300,
                        "fare_status": "live_exact",
                        "fare": _money("1000", "CNY"),
                        "taxes_included": True,
                        "count": 1,
                        "source_id": "src-h2",
                    },
                    {
                        "id": "t-flt-out",
                        "transport_type": "flight",
                        "service_no": "MU1",
                        "duration_min": 80,
                        "fare_status": "live_exact",
                        "fare": _money("1550", "CNY"),
                        "taxes_included": True,
                        "count": 1,
                        "source_id": "src-f1",
                        "flight_details": {"stops": 1, "is_self_transfer": True, "checked_baggage": {"included": True}},
                    },
                    {
                        "id": "t-flt-ret",
                        "transport_type": "flight",
                        "service_no": "MU2",
                        "duration_min": 80,
                        "fare_status": "live_exact",
                        "fare": _money("1550", "CNY"),
                        "taxes_included": True,
                        "count": 1,
                        "source_id": "src-f2",
                        "flight_details": {"stops": 1, "is_self_transfer": False, "checked_baggage": {"included": True}},
                    },
                ],
                "hotels": [
                    {
                        "id": "h-base",
                        "name": "基础酒店",
                        "nights": 2,
                        "rooms": 1,
                        "nightly_rate": _money("250", "CNY"),
                        "taxes_included": True,
                        "source_id": "src-hotel",
                    }
                ],
                "fx_rates": [],
                "transport_options": [
                    {
                        "id": "self_drive",
                        "name": "全程自驾",
                        "template": "self_drive",
                        "applicability": "applicable",
                        "legs": [
                            {"id": "l-sd1", "role": "outbound", "mode": "driving", "origin": shanghai, "destination": chengdu, "route_id": "r-sd-out", "vehicle_id": "veh-own", "day_index": 1},
                            {"id": "l-sd2", "role": "return", "mode": "driving", "origin": chengdu, "destination": shanghai, "route_id": "r-sd-ret", "vehicle_id": "veh-own", "day_index": 3},
                        ],
                    },
                    {
                        "id": "hsr_comfy",
                        "name": "直达高铁",
                        "template": "hsr",
                        "applicability": "applicable",
                        "legs": [
                            {"id": "l-h1", "role": "outbound", "mode": "rail", "origin": shanghai, "destination": chengdu, "ticket_id": "t-hsr-out"},
                            {"id": "l-h2", "role": "return", "mode": "rail", "origin": chengdu, "destination": shanghai, "ticket_id": "t-hsr-ret"},
                        ],
                    },
                    {
                        "id": "flight_fast",
                        "name": "极速航班（含中转）",
                        "template": "flight_transit",
                        "applicability": "applicable",
                        "legs": [
                            {"id": "l-f1", "role": "outbound", "mode": "flight", "origin": shanghai, "destination": chengdu, "ticket_id": "t-flt-out"},
                            {"id": "l-f2", "role": "return", "mode": "flight", "origin": chengdu, "destination": shanghai, "ticket_id": "t-flt-ret"},
                        ],
                    },
                ],
                "daily_plans": [],
                "risks": [],
                "sources": [],
            }

        # Totals: self_drive = 500 + 800 + 200 = 1500.00 (dur 960, peak 480 high, drv=5.0, tr=100)
        #         hsr_comfy = 500 + 2000 = 2500.00 (dur 680, drv=100, tr=100)
        #         flight_fast = 500 + 3100 = 3600.00 (dur 400, transfer_count=2, self_transfer_count=1 -> tr=35, drv=100)
        res_budget = cost_compare.compare(_profile_bundle("budget_first"))
        self.assertEqual(res_budget["weights"], {"cost": 65, "duration": 15, "transfers": 10, "driving_comfort": 10})
        self.assertEqual(res_budget["recommended_option_id"], "self_drive")

        res_time = cost_compare.compare(_profile_bundle("time_first"))
        self.assertEqual(res_time["weights"], {"cost": 20, "duration": 55, "transfers": 15, "driving_comfort": 10})
        self.assertEqual(res_time["recommended_option_id"], "flight_fast")

        res_low = cost_compare.compare(_profile_bundle("low_fatigue"))
        self.assertEqual(res_low["weights"], {"cost": 20, "duration": 20, "transfers": 25, "driving_comfort": 35})
        self.assertEqual(res_low["recommended_option_id"], "hsr_comfy")

        res_bal = cost_compare.compare(_profile_bundle("balanced"))
        self.assertEqual(res_bal["weights"], {"cost": 40, "duration": 30, "transfers": 15, "driving_comfort": 15})
        self.assertEqual(res_bal["recommended_option_id"], "hsr_comfy")

        # Default priority: economy -> budget_first, comfort -> balanced
        self.assertEqual(cost_compare.compare(_profile_bundle(None, "economy"))["priority_profile"], "budget_first")
        self.assertEqual(cost_compare.compare(_profile_bundle(None, "comfort"))["priority_profile"], "balanced")

        # Exact metric assertions
        bal_by_id = {o["option_id"]: o for o in res_bal["options"]}
        self.assertEqual(bal_by_id["self_drive"]["metrics"]["door_to_door_min"], 960)
        self.assertEqual(bal_by_id["self_drive"]["metrics"]["driving_fatigue"], "high")
        self.assertEqual(bal_by_id["self_drive"]["scores"]["driving_comfort"], 5.0)
        self.assertEqual(bal_by_id["hsr_comfy"]["metrics"]["door_to_door_min"], 680)
        self.assertEqual(bal_by_id["hsr_comfy"]["metrics"]["driving_fatigue"], "none")
        self.assertEqual(bal_by_id["flight_fast"]["metrics"]["door_to_door_min"], 400)
        self.assertEqual(bal_by_id["flight_fast"]["metrics"]["transfer_count"], 2)
        self.assertEqual(bal_by_id["flight_fast"]["metrics"]["self_transfer_count"], 1)
        self.assertEqual(bal_by_id["flight_fast"]["scores"]["transfers"], 35.0)

        # 2. Complete independence from daily_plans (parking, duration, fatigue never read daily_plans)
        b_empty_dp = _make_domestic_flight_bundle()
        b_heavy_dp = copy.deepcopy(b_empty_dp)
        b_heavy_dp["daily_plans"] = [
            {
                "day_index": 1,
                "date": "2026-10-01",
                "driving": {"route_id": "route-sanya-drive-d2", "summary": "fake day 1"},
            },
            {
                "day_index": 2,
                "date": "2026-10-02",
                "driving": {"route_id": "route-sanya-drive-d2", "summary": "fake day 2"},
            },
            {
                "day_index": 3,
                "date": "2026-10-03",
                "driving": {"route_id": "route-sanya-drive-d3", "summary": "fake day 3"},
            },
            {
                "day_index": 4,
                "date": "2026-10-04",
                "driving": {"route_id": "route-sanya-drive-d3", "summary": "fake day 4"},
            },
        ]
        self.assertEqual(cost_compare.compare(b_empty_dp), cost_compare.compare(b_heavy_dp))

        # 3. Tie-break chain (<= 2.0): complete > estimated -> lower cost -> shorter duration -> option_id
        def _two_rail_bundle(
            *,
            opt_a_id: str,
            opt_b_id: str,
            a_fare: str,
            b_fare: str,
            a_dur: int,
            b_dur: int,
            a_estimated: bool = False,
            b_estimated: bool = False,
            a_stops: int = 0,
            b_stops: int = 0,
        ) -> dict[str, Any]:
            def _make_tkt(tid: str, fare: str, dur: int, est: bool, stops: int) -> dict[str, Any]:
                t: dict[str, Any] = {
                    "id": tid,
                    "transport_type": "rail" if stops == 0 else "flight",
                    "service_no": tid,
                    "duration_min": dur,
                    "fare_status": "reference_range" if est else "live_exact",
                    "fare": _money(fare, "CNY"),
                    "taxes_included": True,
                    "count": 1,
                    "source_id": "src",
                }
                if est:
                    t["fare_range"] = {"min": str(int(fare) - 20), "max": str(int(fare) + 20), "currency": "CNY"}
                if stops > 0:
                    t["flight_details"] = {"stops": stops, "is_self_transfer": False, "checked_baggage": {"included": True}}
                return t

            mode_a = "rail" if a_stops == 0 else "flight"
            mode_b = "rail" if b_stops == 0 else "flight"
            return {
                "schema_version": "trip_bundle.v2",
                "trip": {
                    "title": "平局决胜链",
                    "origin": shanghai,
                    "destinations": [chengdu],
                    "destination": "成都",
                    "start_date": "2026-10-01",
                    "end_date": "2026-10-01",
                    "days": 1,
                    "travelers": 1,
                    "rooms": 1,
                    "currency": "CNY",
                    "travel_regions": ["mainland_china"],
                    "border_crossing": {"type": "none", "from_jurisdiction": "CN", "to_jurisdiction": "CN", "override_reason": None},
                    "preferences": {"priority": "balanced", "needs_checked_baggage": False},
                },
                "vehicles": [],
                "routes": [],
                "tickets": [
                    _make_tkt("ta1", a_fare, a_dur, a_estimated, a_stops),
                    _make_tkt("ta2", a_fare, a_dur, a_estimated, a_stops),
                    _make_tkt("tb1", b_fare, b_dur, b_estimated, b_stops),
                    _make_tkt("tb2", b_fare, b_dur, b_estimated, b_stops),
                ],
                "hotels": [],
                "fx_rates": [],
                "transport_options": [
                    {
                        "id": opt_a_id,
                        "name": opt_a_id,
                        "template": "custom",
                        "applicability": "applicable",
                        "legs": [
                            {"id": "la1", "role": "outbound", "mode": mode_a, "origin": shanghai, "destination": chengdu, "ticket_id": "ta1", "buffer_min": 0},
                            {"id": "la2", "role": "return", "mode": mode_a, "origin": chengdu, "destination": shanghai, "ticket_id": "ta2", "buffer_min": 0},
                        ],
                    },
                    {
                        "id": opt_b_id,
                        "name": opt_b_id,
                        "template": "custom",
                        "applicability": "applicable",
                        "legs": [
                            {"id": "lb1", "role": "outbound", "mode": mode_b, "origin": shanghai, "destination": chengdu, "ticket_id": "tb1", "buffer_min": 0},
                            {"id": "lb2", "role": "return", "mode": mode_b, "origin": chengdu, "destination": shanghai, "ticket_id": "tb2", "buffer_min": 0},
                        ],
                    },
                ],
                "daily_plans": [],
                "risks": [],
                "sources": [],
            }

        # 3a. complete > estimated within <= 2.0 gap (est scores 100.0, complete scores ~98.1 -> gap <= 2.0 -> complete wins)
        r_tie_status = cost_compare.compare(
            _two_rail_bundle(opt_a_id="est_a", opt_b_id="comp_b", a_fare="500", b_fare="525", a_dur=100, b_dur=100, a_estimated=True)
        )
        self.assertEqual(r_tie_status["recommended_option_id"], "comp_b")

        # 3b. lower cost within <= 2.0 gap (opt_b costs less but slightly slower, score gap <= 2.0 -> lower cost wins)
        r_tie_cost = cost_compare.compare(
            _two_rail_bundle(opt_a_id="fast_pricier", opt_b_id="cheaper_slower", a_fare="510", b_fare="500", a_dur=100, b_dur=106)
        )
        self.assertEqual(r_tie_cost["recommended_option_id"], "cheaper_slower")

        # 3c. shorter door_to_door_min within <= 2.0 gap when status & cost are equal
        # opt_a: dur=100 (100), 1 stop on outbound (tr=80) -> balanced = 40+30+12+15 = 97.0? Wait: 1 stop on BOTH legs -> tr=60 (94.0);
        # Let's give opt_b dur=105 (dur_score = 95.2 -> 28.56) and 0 stops (tr=100 -> 15) => opt_b = 98.6, opt_a = 94.0 (too far).
        # Instead make opt_b dur=125 (dur_score=80 -> 24.0, total=94.0) vs opt_a dur=100, 2 stops (tr=60 -> 9.0, total=94.0): exact same score & cost!
        r_tie_dur = cost_compare.compare(
            _two_rail_bundle(opt_a_id="z_faster", opt_b_id="a_slower", a_fare="500", b_fare="500", a_dur=100, b_dur=125, a_stops=1, b_stops=0)
        )
        self.assertEqual(r_tie_dur["recommended_option_id"], "z_faster")

        # 3d. lexicographical option_id when status, cost, and duration are all equal
        r_tie_lex = cost_compare.compare(
            _two_rail_bundle(opt_a_id="opt_z", opt_b_id="opt_a", a_fare="500", b_fare="500", a_dur=100, b_dur=100)
        )
        self.assertEqual(r_tie_lex["recommended_option_id"], "opt_a")

        # 4. Continuous split-ticket connection wait + cross-border buffer table (HMT flight 210 / pre 150 + post 60)
        conn_bundle = {
            "schema_version": "trip_bundle.v2",
            "trip": {
                "title": "经香港中转耗时与缓冲测试",
                "origin": shanghai,
                "destinations": [chengdu],
                "destination": "成都",
                "start_date": "2026-10-01",
                "end_date": "2026-10-01",
                "days": 1,
                "travelers": 1,
                "rooms": 1,
                "currency": "CNY",
                "travel_regions": ["mainland_china", "overseas"],
                "border_crossing": {"type": "mainland_hmt", "from_jurisdiction": "CN", "to_jurisdiction": "HK", "override_reason": None},
                "preferences": {"priority": "balanced", "needs_checked_baggage": False},
            },
            "vehicles": [],
            "routes": [],
            "tickets": [
                {
                    "id": "t-sha-hkg",
                    "transport_type": "flight",
                    "service_no": "CX1",
                    "depart_at": "2026-10-01T08:00:00+08:00",
                    "arrive_at": "2026-10-01T10:30:00+08:00",
                    "duration_min": 150,
                    "fare_status": "live_exact",
                    "fare": _money("700", "CNY"),
                    "taxes_included": True,
                    "count": 1,
                    "source_id": "src-1",
                    "flight_details": {"stops": 0, "checked_baggage": {"included": True}},
                },
                {
                    "id": "t-hkg-ctu",
                    "transport_type": "flight",
                    "service_no": "CX2",
                    "depart_at": "2026-10-01T13:30:00+08:00",
                    "arrive_at": "2026-10-01T16:00:00+08:00",
                    "duration_min": 150,
                    "fare_status": "live_exact",
                    "fare": _money("700", "CNY"),
                    "taxes_included": True,
                    "count": 1,
                    "source_id": "src-2",
                    "flight_details": {"stops": 0, "checked_baggage": {"included": True}},
                },
            ],
            "hotels": [],
            "fx_rates": [],
            "transport_options": [
                {
                    "id": "split_hkg",
                    "name": "上海经香港自助中转至成都（单程）",
                    "template": "flight_transit",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "l1",
                            "role": "outbound",
                            "mode": "flight",
                            "origin": shanghai,
                            "destination": hk,
                            "border_crossing": {"type": "mainland_hmt", "from_jurisdiction": "CN", "to_jurisdiction": "HK", "override_reason": None},
                            "ticket_id": "t-sha-hkg",
                        },
                        {
                            "id": "l2",
                            "role": "outbound",
                            "mode": "flight",
                            "origin": hk,
                            "destination": chengdu,
                            "border_crossing": {"type": "mainland_hmt", "from_jurisdiction": "HK", "to_jurisdiction": "CN", "override_reason": None},
                            "ticket_id": "t-hkg-ctu",
                            "connection": {"is_self_transfer": True, "min_connection_min": 180, "same_hub": True},
                        },
                    ],
                }
            ],
            "daily_plans": [],
            "risks": [],
            "sources": [],
        }
        conn_bundle["trip"]["return_to"] = None  # one-way
        r_conn = cost_compare.compare(conn_bundle)
        opt_conn = r_conn["options"][0]
        # pre(HMT flight)=150 + dur1(150) + wait(10:30->13:30 = 180) + dur2(150) + post(HMT flight)=60 = 690 min
        self.assertEqual(opt_conn["status"], "complete")
        self.assertEqual(opt_conn["metrics"]["door_to_door_min"], 690)
        self.assertEqual(opt_conn["metrics"]["transfer_count"], 1)
        self.assertEqual(opt_conn["metrics"]["self_transfer_count"], 1)
        self.assertEqual(opt_conn["scores"]["transfers"], 55.0)

    def test_blocked_contender_triggers_non_blocked_dominated_incomplete_and_blocked_incomplete(
        self,
    ) -> None:
        import cost_compare

        beijing = _place("北京", code="PEK")
        guangzhou = _place("广州", code="CAN")

        def _base_bc_bundle(inc_fare: str, inc_dur: int, *, drop_return: bool = False) -> dict[str, Any]:
            inc_legs: list[dict[str, Any]] = [
                {
                    "id": "l-f1",
                    "role": "outbound",
                    "mode": "flight",
                    "origin": beijing,
                    "destination": guangzhou,
                    "ticket_id": "t-f1",
                    "buffer_min": 0,
                }
            ]
            if not drop_return:
                inc_legs.append(
                    {
                        "id": "l-f2",
                        "role": "return",
                        "mode": "flight",
                        "origin": guangzhou,
                        "destination": beijing,
                        "ticket_id": "t-f2",
                        "buffer_min": 0,
                    }
                )
            return {
                "schema_version": "trip_bundle.v2",
                "trip": {
                    "title": "Blocked Contender 边界验证",
                    "origin": beijing,
                    "destinations": [guangzhou],
                    "destination": "广州",
                    "start_date": "2026-10-01",
                    "end_date": "2026-10-03",
                    "days": 3,
                    "travelers": 1,
                    "rooms": 1,
                    "currency": "CNY",
                    "travel_regions": ["mainland_china"],
                    "border_crossing": {"type": "none", "from_jurisdiction": "CN", "to_jurisdiction": "CN", "override_reason": None},
                    "preferences": {"priority": "balanced", "needs_checked_baggage": True},
                },
                "vehicles": [],
                "routes": [],
                "tickets": [
                    {
                        "id": "t-r1",
                        "transport_type": "rail",
                        "service_no": "G79",
                        "duration_min": 250,
                        "fare_status": "live_exact",
                        "fare": _money("750", "CNY"),
                        "taxes_included": True,
                        "count": 1,
                        "source_id": "src-r1",
                    },
                    {
                        "id": "t-r2",
                        "transport_type": "rail",
                        "service_no": "G80",
                        "duration_min": 250,
                        "fare_status": "live_exact",
                        "fare": _money("750", "CNY"),
                        "taxes_included": True,
                        "count": 1,
                        "source_id": "src-r2",
                    },
                    {
                        "id": "t-f1",
                        "transport_type": "flight",
                        "service_no": "LCC1",
                        "duration_min": inc_dur,
                        "fare_status": "live_exact",
                        "fare": _money(inc_fare, "CNY"),
                        "taxes_included": True,
                        "count": 1,
                        "source_id": "src-f1",
                        # Missing checked baggage extra_fee when needs_checked_baggage=True -> incomplete!
                        "flight_details": {"stops": 0, "checked_baggage": {"included": False, "extra_fee": None}},
                    },
                    {
                        "id": "t-f2",
                        "transport_type": "flight",
                        "service_no": "LCC2",
                        "duration_min": inc_dur,
                        "fare_status": "live_exact",
                        "fare": _money(inc_fare, "CNY"),
                        "taxes_included": True,
                        "count": 1,
                        "source_id": "src-f2",
                        "flight_details": {"stops": 0, "checked_baggage": {"included": True}},
                    },
                ],
                "hotels": [
                    {
                        "id": "h1",
                        "name": "广州酒店",
                        "nights": 2,
                        "rooms": 1,
                        "nightly_rate": _money("250", "CNY"),
                        "taxes_included": True,
                        "source_id": "src-h1",
                    }
                ],
                "fx_rates": [],
                "transport_options": [
                    {
                        "id": "hsr",
                        "name": "京广高铁往返",
                        "template": "hsr",
                        "applicability": "applicable",
                        "legs": [
                            {"id": "l-r1", "role": "outbound", "mode": "rail", "origin": beijing, "destination": guangzhou, "ticket_id": "t-r1", "buffer_min": 0},
                            {"id": "l-r2", "role": "return", "mode": "rail", "origin": guangzhou, "destination": beijing, "ticket_id": "t-r2", "buffer_min": 0},
                        ],
                    },
                    {
                        "id": "lcc_flight",
                        "name": "廉航往返（缺行李费）",
                        "template": "flight_transit",
                        "applicability": "applicable",
                        "legs": inc_legs,
                    },
                ],
                "daily_plans": [],
                "risks": [],
                "sources": [],
            }

        # Winner hsr: total = 2000.00 (750*2 + 500), door_to_door_min = 500

        # 1. Trigger (a): incomplete option has lower-bound cost <= winner (1500 <= 2000), slower (600 >= 500) -> conditional!
        r_cost = cost_compare.compare(_base_bc_bundle("500", 300))
        self.assertEqual(r_cost["recommended_option_id"], "hsr")
        self.assertEqual(r_cost["recommendation_status"], "conditional")
        self.assertEqual(len(r_cost["blocked_contenders"]), 1)
        bc = r_cost["blocked_contenders"][0]
        self.assertEqual(bc["option_id"], "lcc_flight")
        self.assertEqual(bc["known_lower_bound"], "1500.00")
        self.assertIn("lower_bound_cost", bc["triggers"])
        self.assertIn("条件推荐", r_cost["recommendation_summary"]["headline_zh"])
        self.assertIn("廉航往返", r_cost["recommendation_summary"]["headline_zh"])
        hsr_opt = next(o for o in r_cost["options"] if o["option_id"] == "hsr")
        lcc_opt = next(o for o in r_cost["options"] if o["option_id"] == "lcc_flight")
        self.assertIn("条件推荐", hsr_opt["scores"]["badges"])
        self.assertTrue(lcc_opt["is_blocked_contender"])
        self.assertIsNone(lcc_opt["scores"])

        # 2. Trigger (b): incomplete option is MORE expensive (2500 > 2000) but FASTER (400 < 500) -> conditional!
        r_fast = cost_compare.compare(_base_bc_bundle("1000", 200))
        self.assertEqual(r_fast["recommended_option_id"], "hsr")
        self.assertEqual(r_fast["recommendation_status"], "conditional")
        self.assertIn("faster_duration", r_fast["blocked_contenders"][0]["triggers"])

        # 3. Trigger (c): incomplete option is missing return trunk leg -> no valid lower bound -> conditional!
        r_trunk = cost_compare.compare(_base_bc_bundle("3000", 300, drop_return=True))
        self.assertEqual(r_trunk["recommended_option_id"], "hsr")
        self.assertEqual(r_trunk["recommendation_status"], "conditional")
        self.assertIsNone(r_trunk["blocked_contenders"][0]["known_lower_bound"])
        self.assertIn("missing_lower_bound", r_trunk["blocked_contenders"][0]["triggers"])

        # 4. Non-blocked incomplete: already MORE expensive (2500 > 2000) AND NO faster (600 >= 500) with valid lower bound -> recommended!
        r_dom = cost_compare.compare(_base_bc_bundle("1000", 300))
        self.assertEqual(r_dom["recommended_option_id"], "hsr")
        self.assertEqual(r_dom["recommendation_status"], "recommended")
        self.assertEqual(r_dom["blocked_contenders"], [])
        lcc_dom = next(o for o in r_dom["options"] if o["option_id"] == "lcc_flight")
        self.assertFalse(lcc_dom["is_blocked_contender"])

        # 5. All applicable options incomplete -> recommended_option_id is None & recommendation_status == blocked_incomplete
        b_all_inc = _base_bc_bundle("500", 200)
        b_all_inc["tickets"][0]["fare"] = None  # break hsr too
        r_all_inc = cost_compare.compare(b_all_inc)
        self.assertIsNone(r_all_inc["recommended_option_id"])
        self.assertEqual(r_all_inc["recommendation_status"], "blocked_incomplete")
        self.assertEqual({bc["option_id"] for bc in r_all_inc["blocked_contenders"]}, {"hsr", "lcc_flight"})
        self.assertIsNone(r_all_inc["recommendation_summary"]["vs_lowest_cost"])
        self.assertIsNone(r_all_inc["recommendation_summary"]["vs_fastest"])
        self.assertIn("无完整可推荐方案", r_all_inc["recommendation_summary"]["headline_zh"])

    def test_v1_bundle_cli_stdin_mirrored_fields_and_english_assumptions_parity(self) -> None:
        from tests.helpers import FIXTURES_DIR

        raw_v1_text = (FIXTURES_DIR / "sample_mcp_bundle.json").read_text(encoding="utf-8")
        res = run_cli([PY, "scripts/cost_compare.py", "-"], input_text=raw_v1_text)
        data = json.loads(res.stdout)

        self.assertEqual(data["schema_version"], "cost_comparison.v2")
        self.assertEqual(data["settlement_currency"], "CNY")
        self.assertEqual(data["currency"], "CNY")
        self.assertEqual(data["recommended_option_id"], "self_drive")
        by_id = {o["option_id"]: o for o in data["options"]}
        self.assertEqual(set(by_id), {"self_drive", "hsr", "hybrid"})

        # Mirror total_cny == total on every option
        for opt in data["options"]:
            self.assertEqual(opt["total_cny"], opt["total"])
            self.assertEqual(opt["status"], "complete")

        # Legacy English assumption strings preserved for v1 render_pdf.py zh_assumption() compatibility
        self.assertIn("Fuel cost uses 7.2 L/100km at 7.8 CNY/L.", by_id["self_drive"]["assumptions"])
        self.assertIn("Meals use 180 CNY/person/day.", by_id["self_drive"]["assumptions"])
        self.assertIn("Local transit uses 120 CNY/day.", by_id["hsr"]["assumptions"])
        self.assertIn("Rental uses 260 CNY/day for 1 days.", by_id["hybrid"]["assumptions"])
        self.assertIn("Parking uses 40 CNY/day for 1 driving day(s).", by_id["hybrid"]["assumptions"])
        self.assertIn(
            "Toll estimate uses 0.5 CNY/km where exact toll is missing.",
            by_id["hybrid"]["assumptions"],
        )

    def test_parking_days_priority_five_fatigue_tiers_and_air_rail_mix_template(self) -> None:
        import cost_compare

        beijing = _place("北京", code="PEK")
        chengdu = _place("成都", code="CTU")
        chongqing = _place("重庆", code="CKG")

        # Parking days priority: by_option.parking_days > rental_terms.rental_days > distinct driving leg days > self_drive trip.days
        b_park = _make_domestic_flight_bundle()
        # 1. Default for flight_rental uses rental_terms.rental_days (3 -> 30 * 3 = 90.00)
        res1 = cost_compare.compare(b_park)
        fr1 = next(o for o in res1["options"] if o["option_id"] == "flight_rental")
        self.assertEqual(fr1["components"]["parking"], "90.00")

        # 2. by_option.parking_days overrides rental_terms.rental_days (5 -> 30 * 5 = 150.00)
        b_park_override = copy.deepcopy(b_park)
        b_park_override["cost_inputs"]["by_option"] = {"flight_rental": {"parking_days": 5}}
        res2 = cost_compare.compare(b_park_override)
        fr2 = next(o for o in res2["options"] if o["option_id"] == "flight_rental")
        self.assertEqual(fr2["components"]["parking"], "150.00")

        # 3. Without rental_terms.rental_days, falls back to distinct driving leg days (day 2 & day 3 -> 2 days -> 60.00)
        b_park_legs = copy.deepcopy(b_park)
        b_park_legs["vehicles"][0]["rental_terms"]["rental_days"] = None
        res3 = cost_compare.compare(b_park_legs)
        fr3 = next(o for o in res3["options"] if o["option_id"] == "flight_rental")
        self.assertEqual(fr3["components"]["parking"], "60.00")

        # 4. self_drive with undated driving legs falls back to trip.days (4 -> 30 * 4 = 120.00), and test 5 fatigue tiers + air_rail_mix
        def _fatigue_bundle(day1_min: int, day2_min: int) -> dict[str, Any]:
            return {
                "schema_version": "trip_bundle.v2",
                "trip": {
                    "title": "疲劳分档与空铁混搭测试",
                    "origin": beijing,
                    "destinations": [chengdu, chongqing],
                    "destination": "成都 / 重庆",
                    "start_date": "2026-10-01",
                    "end_date": "2026-10-04",
                    "days": 4,
                    "travelers": 1,
                    "rooms": 1,
                    "currency": "CNY",
                    "travel_regions": ["mainland_china"],
                    "border_crossing": {"type": "none", "from_jurisdiction": "CN", "to_jurisdiction": "CN", "override_reason": None},
                    "preferences": {"priority": "balanced", "needs_checked_baggage": False},
                },
                "vehicles": [
                    {
                        "id": "v-own",
                        "ownership": "owned",
                        "energy_type": "gasoline",
                        "usable_range_km": 600,
                        "reserve_ratio": 0.2,
                        "fuel_consumption_l_per_100km": 8.0,
                        "fuel_price_per_l": _money("8", "CNY"),
                    }
                ],
                "routes": [
                    {
                        "id": "r-d1",
                        "mode": "driving",
                        "origin": beijing,
                        "destination": chengdu,
                        "travel_regions": ["mainland_china"],
                        "distance_km": 200,
                        "duration_min": day1_min,
                        "toll_status": "confirmed_zero",
                        "toll": _money("0", "CNY"),
                        "source_id": "s1",
                    },
                    {
                        "id": "r-d2",
                        "mode": "driving",
                        "origin": chengdu,
                        "destination": beijing,
                        "travel_regions": ["mainland_china"],
                        "distance_km": 200,
                        "duration_min": day2_min,
                        "toll_status": "confirmed_zero",
                        "toll": _money("0", "CNY"),
                        "source_id": "s2",
                    },
                ],
                "tickets": [
                    {
                        "id": "t-flt-out",
                        "transport_type": "flight",
                        "service_no": "CA1",
                        "duration_min": 160,
                        "fare_status": "live_exact",
                        "fare": _money("800", "CNY"),
                        "taxes_included": True,
                        "count": 1,
                        "source_id": "s3",
                        "flight_details": {"stops": 0, "checked_baggage": {"included": True}},
                    },
                    {
                        "id": "t-rail-mid",
                        "transport_type": "rail",
                        "service_no": "G8501",
                        "duration_min": 75,
                        "fare_status": "live_exact",
                        "fare": _money("150", "CNY"),
                        "taxes_included": True,
                        "count": 1,
                        "source_id": "s4",
                    },
                    {
                        "id": "t-flt-ret",
                        "transport_type": "flight",
                        "service_no": "CA2",
                        "duration_min": 155,
                        "fare_status": "live_exact",
                        "fare": _money("800", "CNY"),
                        "taxes_included": True,
                        "count": 1,
                        "source_id": "s5",
                        "flight_details": {"stops": 0, "checked_baggage": {"included": True}},
                    },
                ],
                "hotels": [
                    {
                        "id": "h1",
                        "name": "酒店",
                        "nights": 3,
                        "rooms": 1,
                        "nightly_rate": _money("300", "CNY"),
                        "taxes_included": True,
                        "source_id": "s6",
                    }
                ],
                "cost_inputs": {"parking_per_day": _money("30", "CNY")},
                "fx_rates": [],
                "transport_options": [
                    {
                        "id": "sd",
                        "name": "自驾",
                        "template": "self_drive",
                        "applicability": "applicable",
                        "legs": [
                            {"id": "l1", "role": "outbound", "mode": "driving", "origin": beijing, "destination": chengdu, "route_id": "r-d1", "vehicle_id": "v-own"},
                            {"id": "l2", "role": "return", "mode": "driving", "origin": chengdu, "destination": beijing, "route_id": "r-d2", "vehicle_id": "v-own"},
                        ],
                    },
                    {
                        "id": "air_rail",
                        "name": "空铁混搭",
                        "template": "air_rail_mix",
                        "applicability": "applicable",
                        "legs": [
                            {"id": "la1", "role": "outbound", "mode": "flight", "origin": beijing, "destination": chengdu, "ticket_id": "t-flt-out"},
                            {"id": "la2", "role": "intercity", "mode": "rail", "origin": chengdu, "destination": chongqing, "ticket_id": "t-rail-mid"},
                            {"id": "la3", "role": "return", "mode": "flight", "origin": chongqing, "destination": beijing, "ticket_id": "t-flt-ret"},
                        ],
                    },
                ],
                "daily_plans": [],
                "risks": [],
                "sources": [],
            }

        fatigue_cases = [
            (150, 150, "low"),       # peak 150 <= 240 & total 300 <= 360
            (200, 200, "moderate"),  # peak 200 <= 240 BUT total 400 > 360
            (300, 60, "moderate"),   # peak 300 in (240, 360]
            (420, 60, "high"),       # peak 420 in (360, 480]
            (500, 60, "extreme"),    # peak 500 > 480
        ]
        for d1, d2, expected_tier in fatigue_cases:
            with self.subTest(day1_min=d1, day2_min=d2):
                r = cost_compare.compare(_fatigue_bundle(d1, d2))
                sd_opt = next(o for o in r["options"] if o["option_id"] == "sd")
                ar_opt = next(o for o in r["options"] if o["option_id"] == "air_rail")
                self.assertEqual(sd_opt["metrics"]["driving_fatigue"], expected_tier)
                self.assertEqual(sd_opt["components"]["parking"], "120.00")  # self_drive undated fallback -> trip.days=4
                self.assertEqual(ar_opt["status"], "complete")
                self.assertEqual(ar_opt["metrics"]["driving_fatigue"], "none")
                # air_rail door_to_door: (160+120) + (75+40) + (155+120) = 670
                self.assertEqual(ar_opt["metrics"]["door_to_door_min"], 670)








if __name__ == "__main__":
    unittest.main()
