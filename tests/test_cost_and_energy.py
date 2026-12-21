"""Unit and CLI contract tests for cost_comparison.v2 and energy_plan.v2."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from typing import Any

from tests.helpers import FIXTURES_DIR, PY, run_cli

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
        import v1_compat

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
            self.assertEqual(v1_compat.find_legacy_fields_in_v2(merged), [])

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

        # 8. Missing distance_km on non-driving route-backed hub_transfer / trunk leg -> incomplete (Spec A2)
        b_hub_no_dist = _make_domestic_flight_bundle()
        b_hub_no_dist["routes"][0]["distance_km"] = None  # taxi_rideshare airport_transfer route
        res_hub_no_dist = cost_compare.compare(b_hub_no_dist)
        ft_hub_no_dist = next(o for o in res_hub_no_dist["options"] if o["option_id"] == "flight_transit")
        self.assertEqual(ft_hub_no_dist["status"], "incomplete")
        self.assertTrue(any("distance" in m for m in ft_hub_no_dist["missing_required"]))

    def test_original_currency_components_emitted_and_multiday_empty_hotels_contract(self) -> None:
        import cost_compare

        # 1. original_currency_components emitted directly by cost_compare (H3 / C6)
        b = _make_domestic_flight_bundle()
        b["trip"]["preferences"]["needs_checked_baggage"] = False
        b["fx_rates"] = [
            {
                "base": "USD",
                "quote": "CNY",
                "rate": "7.20",
                "rate_date": "2026-09-20",
                "rate_type": "reference_mid",
                "source_id": "src-fx-usd-cny",
            }
        ]
        # Give outbound flight USD tax + USD baggage extra_fee (extra_fee must be IGNORED when needs_checked_baggage=False)
        b["tickets"][0]["taxes_included"] = False
        b["tickets"][0]["taxes_and_fees"] = _money("20", "USD")
        b["tickets"][0]["flight_details"]["checked_baggage"] = {
            "included": False,
            "allowance": "0kg",
            "extra_fee": _money("50", "USD"),
        }
        res = cost_compare.compare(b)
        ft = next(o for o in res["options"] if o["option_id"] == "flight_transit")
        self.assertIn("original_currency_components", ft)
        # 20 USD * 2 travelers = 40.00 USD (NOT 140 USD because needs_checked_baggage=False)
        self.assertEqual(ft["original_currency_components"]["ticket_taxes_and_baggage"]["USD"], "40.00")
        self.assertEqual(ft["original_currency_components"]["hotels"]["CNY"], "1800.00")

        # 2. Multi-day empty hotels[] requires lodging_not_required_reason (decoupled from daily_plans, Spec C4)
        b_no_hotel = _make_domestic_flight_bundle()
        b_no_hotel["hotels"] = []
        b_no_hotel["daily_plans"] = [
            {"day_index": 1, "lodging": {"type": "self_arranged", "reason": "亲友家"}},
            {"day_index": 2, "lodging": {"type": "self_arranged", "reason": "亲友家"}},
            {"day_index": 3, "lodging": {"type": "return_home"}},
        ]
        res_missing_reason = cost_compare.compare(b_no_hotel)
        self.assertEqual(res_missing_reason["recommendation_status"], "blocked_incomplete")
        for opt in res_missing_reason["options"]:
            if opt["applicability"] == "applicable":
                self.assertEqual(opt["status"], "incomplete")
                self.assertTrue(any("lodging cost" in m for m in opt["missing_required"]))

        b_no_hotel["trip"]["lodging_not_required_reason"] = "入住三亚亲友住所"
        res_with_reason = cost_compare.compare(b_no_hotel)
        self.assertEqual(res_with_reason["recommendation_status"], "recommended")
        for opt in res_with_reason["options"]:
            if opt["applicability"] == "applicable":
                self.assertEqual(opt["status"], "complete")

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

    def test_strict_vehicle_uniqueness_rejects_ambiguous_omitted_vehicle_id_and_prices_unique_rental(self) -> None:
        import cost_compare

        shanghai = _place("上海")
        hangzhou = _place("杭州")

        def _drive_bundle(
            *,
            vehicles: list[dict[str, Any]],
            mode: str,
            vehicle_id: str | None = None,
        ) -> dict[str, Any]:
            leg_out: dict[str, Any] = {
                "id": "leg-out",
                "role": "outbound",
                "mode": mode,
                "origin": shanghai,
                "destination": hangzhou,
                "route_id": "r-out",
                "day_index": 1,
            }
            leg_ret: dict[str, Any] = {
                "id": "leg-ret",
                "role": "return",
                "mode": mode,
                "origin": hangzhou,
                "destination": shanghai,
                "route_id": "r-ret",
                "day_index": 2,
            }
            if vehicle_id is not None:
                leg_out["vehicle_id"] = vehicle_id
                leg_ret["vehicle_id"] = vehicle_id
            return {
                "schema_version": "trip_bundle.v2",
                "trip": {
                    "title": "车辆严格唯一性测试",
                    "origin": shanghai,
                    "destinations": [hangzhou],
                    "destination": "杭州",
                    "start_date": "2026-10-01",
                    "end_date": "2026-10-02",
                    "days": 2,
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
                    "preferences": {"priority": "balanced", "needs_checked_baggage": False},
                },
                "vehicles": vehicles,
                "routes": [
                    {
                        "id": "r-out",
                        "mode": mode,
                        "origin": shanghai,
                        "destination": hangzhou,
                        "travel_regions": ["mainland_china"],
                        "distance_km": 100,
                        "duration_min": 90,
                        "toll_status": "confirmed_zero",
                        "toll": _money("0", "CNY"),
                        "source_id": "s-r1",
                    },
                    {
                        "id": "r-ret",
                        "mode": mode,
                        "origin": hangzhou,
                        "destination": shanghai,
                        "travel_regions": ["mainland_china"],
                        "distance_km": 100,
                        "duration_min": 90,
                        "toll_status": "confirmed_zero",
                        "toll": _money("0", "CNY"),
                        "source_id": "s-r2",
                    },
                ],
                "tickets": [],
                "hotels": [
                    {
                        "id": "h-1",
                        "name": "杭州酒店",
                        "nights": 1,
                        "rooms": 1,
                        "nightly_rate": _money("400", "CNY"),
                        "taxes_included": True,
                        "source_id": "s-h1",
                    }
                ],
                "fx_rates": [],
                "transport_options": [
                    {
                        "id": "drive_opt",
                        "name": "自驾/租车方案",
                        "template": "self_drive" if mode == "driving" else "custom",
                        "applicability": "applicable",
                        "legs": [leg_out, leg_ret],
                    }
                ],
                "daily_plans": [],
                "risks": [],
                "sources": [],
            }

        owned_pair = [
            {
                "id": "v-own-gas",
                "ownership": "owned",
                "energy_type": "gasoline",
                "usable_range_km": 600,
                "reserve_ratio": 0.2,
                "fuel_consumption_l_per_100km": 8.0,
                "fuel_price_per_l": _money("8", "CNY"),
            },
            {
                "id": "v-own-ev",
                "ownership": "owned",
                "energy_type": "ev",
                "usable_range_km": 420,
                "reserve_ratio": 0.2,
                "charge_consumption_kwh_per_100km": 16.0,
                "charge_price_per_kwh": _money("1.5", "CNY"),
            },
        ]

        # 1. Multiple owned vehicles + omitted vehicle_id -> MUST be incomplete and NEVER price candidates[0]
        res_amb_own = cost_compare.compare(_drive_bundle(vehicles=owned_pair, mode="driving"))
        opt_amb_own = res_amb_own["options"][0]
        self.assertEqual(opt_amb_own["status"], "incomplete")
        self.assertNotIn("driving_energy", opt_amb_own["components"])
        self.assertTrue(
            any("ambiguous" in item or "vehicle_id" in item for item in opt_amb_own["missing_required"]),
            f"expected ambiguous/missing vehicle_id in {opt_amb_own['missing_required']}",
        )

        # Explicit vehicle_id disambiguates cleanly -> 200km * 16/100 * 1.5 = 48.00
        res_explicit = cost_compare.compare(_drive_bundle(vehicles=owned_pair, mode="driving", vehicle_id="v-own-ev"))
        opt_explicit = res_explicit["options"][0]
        self.assertEqual(opt_explicit["status"], "complete")
        self.assertEqual(opt_explicit["components"]["driving_energy"], "48.00")

        # 2. Multiple rental vehicles + omitted vehicle_id -> MUST be incomplete and NEVER price candidates[0]
        rental_pair = [
            {
                "id": "v-rent-1",
                "ownership": "rental",
                "energy_type": "gasoline",
                "vehicle_class": "compact",
                "fuel_price_per_l": _money("8", "CNY"),
                "rental_terms": {"daily_rate": _money("200", "CNY"), "rental_days": 2},
            },
            {
                "id": "v-rent-2",
                "ownership": "rental",
                "energy_type": "gasoline",
                "vehicle_class": "suv",
                "fuel_price_per_l": _money("10", "CNY"),
                "rental_terms": {"daily_rate": _money("500", "CNY"), "rental_days": 2},
            },
        ]
        res_amb_rent = cost_compare.compare(_drive_bundle(vehicles=rental_pair, mode="rental_car"))
        opt_amb_rent = res_amb_rent["options"][0]
        self.assertEqual(opt_amb_rent["status"], "incomplete")
        self.assertNotIn("driving_energy", opt_amb_rent["components"])
        self.assertNotIn("rental", opt_amb_rent["components"])
        self.assertTrue(
            any("ambiguous" in item or "vehicle_id" in item for item in opt_amb_rent["missing_required"]),
            f"expected ambiguous/missing vehicle_id in {opt_amb_rent['missing_required']}",
        )

        # 3. Implicitly-unique rental vehicle (1 owned + 1 rental, omitted vehicle_id) -> prices rental + energy cleanly!
        mixed_unique = [
            owned_pair[0],
            {
                "id": "v-rent-only",
                "ownership": "rental",
                "energy_type": "gasoline",
                "vehicle_class": "compact",  # preset 7.5 L/100km -> 200/100 * 7.5 * 8 = 120.00
                "fuel_price_per_l": _money("8", "CNY"),
                "rental_terms": {"daily_rate": _money("280", "CNY"), "rental_days": 2},
            },
        ]
        res_unique_rent = cost_compare.compare(_drive_bundle(vehicles=mixed_unique, mode="rental_car"))
        opt_unique_rent = res_unique_rent["options"][0]
        self.assertEqual(opt_unique_rent["status"], "complete", f"unexpected missing: {opt_unique_rent['missing_required']}")
        self.assertEqual(opt_unique_rent["components"]["rental"], "560.00")
        self.assertEqual(opt_unique_rent["components"]["driving_energy"], "120.00")
        # 90 + 90 + 45 (single pickup+return handover for unique rental vehicle) = 225 min
        self.assertEqual(opt_unique_rent["metrics"]["door_to_door_min"], 225)

        # 4. Explicit unknown vehicle_id -> incomplete, never falls through to implicit unique vehicle
        res_unknown = cost_compare.compare(_drive_bundle(vehicles=mixed_unique, mode="driving", vehicle_id="v-ghost"))
        opt_unknown = res_unknown["options"][0]
        self.assertEqual(opt_unknown["status"], "incomplete")
        self.assertNotIn("driving_energy", opt_unknown["components"])
        self.assertIn("drive_opt missing vehicle v-ghost", opt_unknown["missing_required"])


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

    def test_energy_plan_v2_strict_vehicle_uniqueness_and_implicit_unique_inference(self) -> None:
        import refuel_charge_planner as rcp

        def _bundle_with_vehicles(vehicles: list[dict[str, Any]], mode: str = "driving") -> dict[str, Any]:
            return _make_energy_v2_bundle(
                daily_plan_option_id="opt-drive",
                start_date="2026-10-01",
                end_date="2026-10-01",
                days=1,
                vehicles=vehicles,
                routes=[
                    {
                        "id": "r-1",
                        "mode": mode,
                        "origin": _energy_place("上海"),
                        "destination": _energy_place("杭州"),
                        "travel_regions": ["mainland_china"],
                        "distance_km": 180,
                        "duration_min": 140,
                    }
                ],
                transport_options=[
                    {
                        "id": "opt-drive",
                        "name": "自驾/租车方案",
                        "template": "self_drive" if mode == "driving" else "flight_rental",
                        "applicability": "applicable",
                        "legs": [
                            {
                                "id": "leg-1",
                                "role": "outbound" if mode == "driving" else "in_destination",
                                "mode": mode,
                                "origin": _energy_place("上海"),
                                "destination": _energy_place("杭州"),
                                "travel_regions": ["mainland_china"],
                                "route_id": "r-1",
                                # vehicle_id intentionally omitted
                            }
                        ],
                    }
                ],
            )

        # 1. Two owned vehicles + omitted vehicle_id -> rejected as ambiguous/missing (never silently picks first)
        ambiguous_owned = _bundle_with_vehicles(
            [
                {"id": "v-own-1", "ownership": "owned", "energy_type": "gasoline", "usable_range_km": 600, "reserve_ratio": 0.2},
                {"id": "v-own-2", "ownership": "owned", "energy_type": "ev", "usable_range_km": 400, "reserve_ratio": 0.2},
            ],
            mode="driving",
        )
        with self.assertRaises(ValueError) as ctx_own:
            rcp.plan_v2(ambiguous_owned)
        self.assertIn("vehicle_id", str(ctx_own.exception))

        # 2. Two rental vehicles + omitted vehicle_id -> rejected as ambiguous/missing
        ambiguous_rental = _bundle_with_vehicles(
            [
                {"id": "v-rent-1", "ownership": "rental", "energy_type": "gasoline", "vehicle_class": "compact"},
                {"id": "v-rent-2", "ownership": "rental", "energy_type": "ev", "vehicle_class": "suv"},
            ],
            mode="rental_car",
        )
        with self.assertRaises(ValueError) as ctx_rent:
            rcp.plan_v2(ambiguous_rental)
        self.assertIn("vehicle_id", str(ctx_rent.exception))

        # 3. Exactly 1 owned + 1 rental + rental_car leg omits vehicle_id -> infers unique rental cleanly
        mixed_unique = _bundle_with_vehicles(
            [
                {"id": "v-own-1", "ownership": "owned", "energy_type": "gasoline", "usable_range_km": 600, "reserve_ratio": 0.2},
                {"id": "v-rent-only", "ownership": "rental", "energy_type": "gasoline", "vehicle_class": "suv"},
            ],
            mode="rental_car",
        )
        plan_res = rcp.plan_v2(mixed_unique)
        self.assertEqual(plan_res["options"][0]["vehicles"][0]["vehicle_id"], "v-rent-only")
        self.assertTrue(plan_res["options"][0]["vehicles"][0]["legs"][0]["return_refuel_reminder"])

    def test_vehicle_ownership_mismatch_rejected_symmetrically_by_cost_and_energy(self) -> None:
        import cost_compare
        import refuel_charge_planner as rcp

        # Case A: rental_car leg referencing owned vehicle (explicit)
        rental_with_owned = _make_energy_v2_bundle(
            daily_plan_option_id="opt-mismatch-rent",
            start_date="2026-10-01",
            end_date="2026-10-01",
            days=1,
            vehicles=[
                {
                    "id": "veh-own-only",
                    "ownership": "owned",
                    "energy_type": "gasoline",
                    "usable_range_km": 600,
                    "reserve_ratio": 0.2,
                    "fuel_consumption_l_per_100km": 7.0,
                    "fuel_price_per_l": {"amount": "8.00", "currency": "CNY"},
                    "rental_terms": {"daily_rate": {"amount": "300.00", "currency": "CNY"}, "rental_days": 1},
                }
            ],
            routes=[
                {
                    "id": "r-1",
                    "mode": "rental_car",
                    "origin": _energy_place("上海"),
                    "destination": _energy_place("杭州"),
                    "travel_regions": ["mainland_china"],
                    "distance_km": 200,
                    "duration_min": 150,
                    "toll_status": "confirmed_zero",
                    "toll": {"amount": "0", "currency": "CNY"},
                }
            ],
            transport_options=[
                {
                    "id": "opt-mismatch-rent",
                    "name": "Mismatch Rental",
                    "template": "custom",
                    "applicability": "applicable",
                    "legs": [
                        {
                            "id": "leg-1",
                            "role": "outbound",
                            "mode": "rental_car",
                            "origin": _energy_place("上海"),
                            "destination": _energy_place("杭州"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r-1",
                            "vehicle_id": "veh-own-only",
                        },
                        {
                            "id": "leg-2",
                            "role": "return",
                            "mode": "rental_car",
                            "origin": _energy_place("杭州"),
                            "destination": _energy_place("上海"),
                            "travel_regions": ["mainland_china"],
                            "route_id": "r-1",
                            "vehicle_id": "veh-own-only",
                        },
                    ],
                }
            ],
        )
        cc_rent = cost_compare.compare(rental_with_owned)
        opt_rent = cc_rent["options"][0]
        self.assertEqual(opt_rent["status"], "incomplete")
        self.assertTrue(any("ownership mismatch" in m for m in opt_rent["missing_required"]), opt_rent["missing_required"])
        self.assertNotIn("driving_energy", opt_rent["components"])
        self.assertNotIn("rental", opt_rent["components"])

        with self.assertRaises(ValueError) as err_rent:
            rcp.plan_v2(rental_with_owned)
        self.assertIn("ownership", str(err_rent.exception).lower())

        # Case B: driving leg referencing rental vehicle (explicit & sole-vehicle implicit)
        drive_with_rental = copy.deepcopy(rental_with_owned)
        drive_with_rental["vehicles"] = [
            {
                "id": "veh-rent-only",
                "ownership": "rental",
                "vehicle_class": "compact",
                "energy_type": "gasoline",
                "fuel_price_per_l": {"amount": "8.00", "currency": "CNY"},
            }
        ]
        drive_with_rental["routes"][0]["mode"] = "driving"
        drive_with_rental["transport_options"][0]["template"] = "self_drive"
        for leg in drive_with_rental["transport_options"][0]["legs"]:
            leg["mode"] = "driving"
            leg.pop("vehicle_id", None)  # sole-vehicle implicit mismatch!

        cc_drv = cost_compare.compare(drive_with_rental)
        opt_drv = cc_drv["options"][0]
        self.assertEqual(opt_drv["status"], "incomplete")
        self.assertTrue(any("ownership mismatch" in m for m in opt_drv["missing_required"]), opt_drv["missing_required"])
        self.assertNotIn("driving_energy", opt_drv["components"])

        with self.assertRaises(ValueError) as err_drv:
            rcp.plan_v2(drive_with_rental)
        self.assertIn("ownership", str(err_drv.exception).lower())

    def test_owned_reserve_ratio_none_and_specs_error_symmetry_across_all_scripts(self) -> None:
        import cost_compare
        import refuel_charge_planner as rcp
        import trip_bundle_v2 as v2
        import validate_trip_bundle

        # 1. reserve_ratio: None and "" default cleanly to 0.20 in resolve_vehicle_specs, TripBundle, cost, energy, validator
        for raw_reserve in (None, ""):
            veh_dict = {
                "id": "veh-own-null-res",
                "ownership": "owned",
                "energy_type": "gasoline",
                "usable_range_km": 500,
                "reserve_ratio": raw_reserve,
                "fuel_consumption_l_per_100km": 7.0,
                "fuel_price_per_l": {"amount": "8.00", "currency": "CNY"},
            }
            resolved = v2.resolve_vehicle_specs(veh_dict)
            self.assertEqual(resolved["reserve_ratio"], 0.20)
            self.assertEqual(resolved["effective_safe_range_km"], 400.0)

            bundle = _make_energy_v2_bundle(
                daily_plan_option_id="opt-own",
                start_date="2026-10-01",
                end_date="2026-10-01",
                days=1,
                vehicles=[veh_dict],
                routes=[
                    {
                        "id": "r-1",
                        "mode": "driving",
                        "origin": _energy_place("上海"),
                        "destination": _energy_place("杭州"),
                        "travel_regions": ["mainland_china"],
                        "distance_km": 200,
                        "duration_min": 150,
                        "toll_status": "confirmed_zero",
                        "toll": {"amount": "0", "currency": "CNY"},
                    }
                ],
                transport_options=[
                    {
                        "id": "opt-own",
                        "name": "自驾",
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
                                "route_id": "r-1",
                                "vehicle_id": "veh-own-null-res",
                            },
                            {
                                "id": "leg-2",
                                "role": "return",
                                "mode": "driving",
                                "origin": _energy_place("杭州"),
                                "destination": _energy_place("上海"),
                                "travel_regions": ["mainland_china"],
                                "route_id": "r-1",
                                "vehicle_id": "veh-own-null-res",
                            },
                        ],
                    }
                ],
            )
            tb = v2.load_trip_bundle(bundle)
            self.assertIsNone(tb.vehicles.get("veh-own-null-res").specs_error)

            cc = cost_compare.compare(bundle)
            self.assertEqual(cc["options"][0]["status"], "complete")
            self.assertEqual(cc["options"][0]["components"]["driving_energy"], "224.00")

            ep = rcp.plan_v2(bundle)
            self.assertEqual(ep["options"][0]["vehicles"][0]["reserve_ratio"], 0.2)
            self.assertEqual(ep["options"][0]["vehicles"][0]["practical_range_km"], 400.0)

            val = validate_trip_bundle.evaluate_bundle(bundle)
            self.assertFalse(
                any("TypeError" in e or "reserve_ratio" in e for e in val.errors),
                val.errors,
            )

        # 2. Invalid vehicle specs (e.g. reserve_ratio=0.95 -> specs_error) mark cost_compare incomplete instead of crashing
        bad_spec_bundle = copy.deepcopy(bundle)
        bad_spec_bundle["vehicles"][0]["reserve_ratio"] = 0.95
        cc_bad = cost_compare.compare(bad_spec_bundle)
        self.assertEqual(cc_bad["options"][0]["status"], "incomplete")
        self.assertIn("opt-own driving energy cost", cc_bad["options"][0]["missing_required"])


if __name__ == "__main__":
    unittest.main()
