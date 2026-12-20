"""Programmatic TDD validation tests for Trip Bundle v2 core validator and --strict gate (M1)."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.helpers import FIXTURES_DIR, PY, run_cli
import validate_trip_bundle as validator_cli

MILESTONE = "m1"


def make_clean_v2_bundle() -> dict[str, Any]:
    """Build a realistic, self-consistent, zero-error zero-warning M1 domestic flight+rental v2 bundle.

    Scenario: Beijing (PEK) -> Sanya (SYX), 3 days (2026-10-01 to 2026-10-03), 4 travelers, 2 rooms.
    Options:
      - flight_rental (applicable, primary): PEK->SYX flight + unknown-model rental SUV + SYX->PEK flight
      - flight_transit (applicable): PEK->SYX flight + local transit + SYX->PEK flight
      - self_drive (not_applicable): sea-crossing Hainan strait > 2700 km, disclosed in risks[]
    """
    return {
        "schema_version": "trip_bundle.v2",
        "trip": {
            "title": "北京至三亚3日航空租车方案",
            "origin": {
                "name_zh": "北京",
                "jurisdiction": "CN",
                "timezone": "Asia/Shanghai",
                "code": "BJS",
            },
            "destinations": [
                {
                    "name_zh": "三亚",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                    "code": "SYX",
                }
            ],
            "destination": "三亚",
            "start_date": "2026-10-01",
            "end_date": "2026-10-03",
            "days": 3,
            "travelers": 4,
            "rooms": 2,
            "currency": "CNY",
            "travel_regions": ["mainland_china"],
            "border_crossing": {
                "type": "none",
                "from_jurisdiction": "CN",
                "to_jurisdiction": "CN",
                "override_reason": None,
            },
            "preferences": {
                "budget_tier": "comfort",
                "priority": "balanced",
                "compare_modes": ["flight_rental", "flight_transit", "self_drive"],
                "needs_checked_baggage": True,
            },
        },
        "vehicles": [
            {
                "id": "veh-sanya-rental-suv",
                "ownership": "rental",
                "vehicle_class": "suv",
                "energy_type": "gasoline",
                "fuel_price_per_l": {"amount": "8.95", "currency": "CNY"},
                "fuel_price_source_id": "src-fuel-hainan",
                "rental_terms": {
                    "daily_rate": {"amount": "280", "currency": "CNY"},
                    "rental_days": 3,
                    "one_way_fee": None,
                    "pickup_place": {
                        "name_zh": "三亚凤凰国际机场",
                        "jurisdiction": "CN",
                        "timezone": "Asia/Shanghai",
                        "code": "SYX",
                    },
                    "dropoff_place": {
                        "name_zh": "三亚凤凰国际机场",
                        "jurisdiction": "CN",
                        "timezone": "Asia/Shanghai",
                        "code": "SYX",
                    },
                    "source_id": "src-rental-syx",
                },
            }
        ],
        "routes": [
            {
                "id": "route-syx-yalong-d1",
                "mode": "rental_car",
                "origin": {
                    "name_zh": "三亚凤凰国际机场",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                    "code": "SYX",
                },
                "destination": {
                    "name_zh": "亚龙湾度假区",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                },
                "travel_regions": ["mainland_china"],
                "distance_km": 38,
                "duration_min": 50,
                "toll_status": "confirmed_zero",
                "toll": {"amount": "0", "currency": "CNY"},
                "source_id": "src-amap-route-d1",
            },
            {
                "id": "route-yalong-loop-d2",
                "mode": "rental_car",
                "origin": {
                    "name_zh": "亚龙湾度假区",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                },
                "destination": {
                    "name_zh": "太阳湾与热带天堂森林公园",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                },
                "travel_regions": ["mainland_china"],
                "distance_km": 42,
                "duration_min": 65,
                "toll_status": "confirmed_zero",
                "toll": {"amount": "0", "currency": "CNY"},
                "source_id": "src-amap-route-d2",
            },
            {
                "id": "route-yalong-syx-d3",
                "mode": "rental_car",
                "origin": {
                    "name_zh": "亚龙湾度假区",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                },
                "destination": {
                    "name_zh": "三亚凤凰国际机场",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                    "code": "SYX",
                },
                "travel_regions": ["mainland_china"],
                "distance_km": 38,
                "duration_min": 50,
                "toll_status": "confirmed_zero",
                "toll": {"amount": "0", "currency": "CNY"},
                "source_id": "src-amap-route-d3",
            },
            {
                "id": "route-syx-taxi-d1",
                "mode": "taxi_rideshare",
                "origin": {
                    "name_zh": "三亚凤凰国际机场",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                    "code": "SYX",
                },
                "destination": {
                    "name_zh": "亚龙湾度假区",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                },
                "travel_regions": ["mainland_china"],
                "distance_km": 38,
                "duration_min": 50,
                "fare": {"amount": "110", "currency": "CNY"},
                "source_id": "src-amap-route-d1",
            },
            {
                "id": "route-syx-taxi-d3",
                "mode": "taxi_rideshare",
                "origin": {
                    "name_zh": "亚龙湾度假区",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                },
                "destination": {
                    "name_zh": "三亚凤凰国际机场",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                    "code": "SYX",
                },
                "travel_regions": ["mainland_china"],
                "distance_km": 38,
                "duration_min": 50,
                "fare": {"amount": "110", "currency": "CNY"},
                "source_id": "src-amap-route-d3",
            },
        ],
        "tickets": [
            {
                "id": "ticket-pek-syx-out",
                "transport_type": "flight",
                "provider": "Fliggy FlyAI",
                "carrier": "Air China",
                "service_no": "CA1353",
                "origin_hub": {
                    "name_zh": "北京首都国际机场",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                    "code": "PEK",
                    "terminal": "T3",
                },
                "destination_hub": {
                    "name_zh": "三亚凤凰国际机场",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                    "code": "SYX",
                    "terminal": "T1",
                },
                "depart_at": "2026-10-01T08:30:00+08:00",
                "arrive_at": "2026-10-01T12:35:00+08:00",
                "duration_min": 245,
                "fare_status": "live_exact",
                "fare": {"amount": "1280", "currency": "CNY"},
                "taxes_included": False,
                "taxes_and_fees": {"amount": "120", "currency": "CNY"},
                "count": 4,
                "cabin_or_class": "economy",
                "source_id": "src-flyai-out",
                "flight_details": {
                    "stops": 0,
                    "segments": [
                        {
                            "carrier": "Air China",
                            "service_no": "CA1353",
                            "origin_code": "PEK",
                            "destination_code": "SYX",
                            "depart_at": "2026-10-01T08:30:00+08:00",
                            "arrive_at": "2026-10-01T12:35:00+08:00",
                        }
                    ],
                    "is_self_transfer": False,
                    "checked_baggage": {
                        "included": True,
                        "allowance": "20kg",
                        "extra_fee": None,
                    },
                    "refund_change_policy": {
                        "status": "verified",
                        "summary": "起飞前4小时外退票扣20%，改签扣10%加差价",
                    },
                },
            },
            {
                "id": "ticket-syx-pek-ret",
                "transport_type": "flight",
                "provider": "Fliggy FlyAI",
                "carrier": "Air China",
                "service_no": "CA1354",
                "origin_hub": {
                    "name_zh": "三亚凤凰国际机场",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                    "code": "SYX",
                    "terminal": "T1",
                },
                "destination_hub": {
                    "name_zh": "北京首都国际机场",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                    "code": "PEK",
                    "terminal": "T3",
                },
                "depart_at": "2026-10-03T17:30:00+08:00",
                "arrive_at": "2026-10-03T21:35:00+08:00",
                "duration_min": 245,
                "fare_status": "live_exact",
                "fare": {"amount": "1320", "currency": "CNY"},
                "taxes_included": False,
                "taxes_and_fees": {"amount": "120", "currency": "CNY"},
                "count": 4,
                "cabin_or_class": "economy",
                "source_id": "src-flyai-ret",
                "flight_details": {
                    "stops": 0,
                    "segments": [
                        {
                            "carrier": "Air China",
                            "service_no": "CA1354",
                            "origin_code": "SYX",
                            "destination_code": "PEK",
                            "depart_at": "2026-10-03T17:30:00+08:00",
                            "arrive_at": "2026-10-03T21:35:00+08:00",
                        }
                    ],
                    "is_self_transfer": False,
                    "checked_baggage": {
                        "included": True,
                        "allowance": "20kg",
                        "extra_fee": None,
                    },
                    "refund_change_policy": {
                        "status": "verified",
                        "summary": "起飞前4小时外退票扣20%，改签扣10%加差价",
                    },
                },
            },
        ],
        "hotels": [
            {
                "id": "hotel-yalong-01",
                "city": "三亚",
                "name": "亚龙湾海景度假酒店",
                "address": "三亚市吉阳区亚龙湾国家旅游度假区",
                "check_in": "2026-10-01",
                "check_out": "2026-10-03",
                "nights": 2,
                "rooms": 2,
                "nightly_rate": {"amount": "680", "currency": "CNY"},
                "rating": 4.7,
                "coords": {"lat": 18.2015, "lon": 109.6350},
                "poi_source_id": "src-amap-hotel-yalong",
                "source_id": "src-tripcom-hotel-yalong",
            }
        ],
        "fx_rates": [],
        "cost_inputs": {
            "parking_per_day": {"amount": "30", "currency": "CNY"},
            "local_transit_per_day": {"amount": "180", "currency": "CNY"},
            "meal_per_person_day": {"amount": "180", "currency": "CNY"},
            "misc": {"amount": "200", "currency": "CNY"},
        },
        "transport_options": [
            {
                "id": "flight_rental",
                "name": "直飞 + 三亚机场租车",
                "template": "flight_rental",
                "applicability": "applicable",
                "legs": [
                    {
                        "id": "leg-fr-out",
                        "role": "outbound",
                        "mode": "flight",
                        "origin": {
                            "name_zh": "北京首都国际机场",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                            "code": "PEK",
                        },
                        "destination": {
                            "name_zh": "三亚凤凰国际机场",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                            "code": "SYX",
                        },
                        "travel_regions": ["mainland_china"],
                        "ticket_id": "ticket-pek-syx-out",
                        "day_index": 1,
                        "date": "2026-10-01",
                    },
                    {
                        "id": "leg-fr-drive-d1",
                        "role": "in_destination",
                        "mode": "rental_car",
                        "origin": {
                            "name_zh": "三亚凤凰国际机场",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                            "code": "SYX",
                        },
                        "destination": {
                            "name_zh": "亚龙湾度假区",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                        },
                        "travel_regions": ["mainland_china"],
                        "route_id": "route-syx-yalong-d1",
                        "vehicle_id": "veh-sanya-rental-suv",
                        "day_index": 1,
                        "date": "2026-10-01",
                    },
                    {
                        "id": "leg-fr-drive-d2",
                        "role": "in_destination",
                        "mode": "rental_car",
                        "origin": {
                            "name_zh": "亚龙湾度假区",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                        },
                        "destination": {
                            "name_zh": "太阳湾与热带天堂森林公园",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                        },
                        "travel_regions": ["mainland_china"],
                        "route_id": "route-yalong-loop-d2",
                        "vehicle_id": "veh-sanya-rental-suv",
                        "day_index": 2,
                        "date": "2026-10-02",
                    },
                    {
                        "id": "leg-fr-drive-d3",
                        "role": "in_destination",
                        "mode": "rental_car",
                        "origin": {
                            "name_zh": "亚龙湾度假区",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                        },
                        "destination": {
                            "name_zh": "三亚凤凰国际机场",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                            "code": "SYX",
                        },
                        "travel_regions": ["mainland_china"],
                        "route_id": "route-yalong-syx-d3",
                        "vehicle_id": "veh-sanya-rental-suv",
                        "day_index": 3,
                        "date": "2026-10-03",
                    },
                    {
                        "id": "leg-fr-ret",
                        "role": "return",
                        "mode": "flight",
                        "origin": {
                            "name_zh": "三亚凤凰国际机场",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                            "code": "SYX",
                        },
                        "destination": {
                            "name_zh": "北京首都国际机场",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                            "code": "PEK",
                        },
                        "travel_regions": ["mainland_china"],
                        "ticket_id": "ticket-syx-pek-ret",
                        "day_index": 3,
                        "date": "2026-10-03",
                    },
                ],
            },
            {
                "id": "flight_transit",
                "name": "直飞 + 市内打车",
                "template": "flight_transit",
                "applicability": "applicable",
                "legs": [
                    {
                        "id": "leg-ft-out",
                        "role": "outbound",
                        "mode": "flight",
                        "origin": {
                            "name_zh": "北京首都国际机场",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                            "code": "PEK",
                        },
                        "destination": {
                            "name_zh": "三亚凤凰国际机场",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                            "code": "SYX",
                        },
                        "travel_regions": ["mainland_china"],
                        "ticket_id": "ticket-pek-syx-out",
                        "day_index": 1,
                        "date": "2026-10-01",
                    },
                    {
                        "id": "leg-ft-xfer-d1",
                        "role": "airport_transfer",
                        "mode": "taxi_rideshare",
                        "origin": {
                            "name_zh": "三亚凤凰国际机场",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                            "code": "SYX",
                        },
                        "destination": {
                            "name_zh": "亚龙湾度假区",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                        },
                        "travel_regions": ["mainland_china"],
                        "route_id": "route-syx-taxi-d1",
                        "day_index": 1,
                        "date": "2026-10-01",
                    },
                    {
                        "id": "leg-ft-xfer-d3",
                        "role": "airport_transfer",
                        "mode": "taxi_rideshare",
                        "origin": {
                            "name_zh": "亚龙湾度假区",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                        },
                        "destination": {
                            "name_zh": "三亚凤凰国际机场",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                            "code": "SYX",
                        },
                        "travel_regions": ["mainland_china"],
                        "route_id": "route-syx-taxi-d3",
                        "day_index": 3,
                        "date": "2026-10-03",
                    },
                    {
                        "id": "leg-ft-ret",
                        "role": "return",
                        "mode": "flight",
                        "origin": {
                            "name_zh": "三亚凤凰国际机场",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                            "code": "SYX",
                        },
                        "destination": {
                            "name_zh": "北京首都国际机场",
                            "jurisdiction": "CN",
                            "timezone": "Asia/Shanghai",
                            "code": "PEK",
                        },
                        "travel_regions": ["mainland_china"],
                        "ticket_id": "ticket-syx-pek-ret",
                        "day_index": 3,
                        "date": "2026-10-03",
                    },
                ],
            },
            {
                "id": "self_drive",
                "name": "全程自驾",
                "template": "self_drive",
                "applicability": "not_applicable",
                "not_applicable_reason": "北京至三亚单程超2700公里且需跨琼州海峡轮渡，3日行程不可行。",
                "legs": [],
            },
        ],
        "daily_plan_option_id": "flight_rental",
        "daily_plans": [
            {
                "day_index": 1,
                "date": "2026-10-01",
                "timezone": "Asia/Shanghai",
                "base_place": {
                    "name_zh": "三亚亚龙湾",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                },
                "leg_ids": ["leg-fr-out", "leg-fr-drive-d1"],
                "weather": {
                    "forecast_date": "2026-10-01",
                    "coverage_status": "exact",
                    "summary": "多云，25-31°C，降水概率 20%",
                    "source_id": "src-openmeteo-sanya",
                },
                "driving": {
                    "summary": "三亚凤凰机场至亚龙湾酒店，38 km，约 50 分钟。",
                    "route_id": "route-syx-yalong-d1",
                },
                "energy": {
                    "conclusion": "当日仅行驶 38 km，远低于安全续航 440 km，无需中途补能。",
                    "source_ids": ["src-amap-route-d1"],
                },
                "lodging": {
                    "type": "hotel",
                    "hotel_id": "hotel-yalong-01",
                    "name": "亚龙湾海景度假酒店",
                    "source_id": "src-tripcom-hotel-yalong",
                },
                "food_recommendations": [
                    {
                        "name": "亚龙湾椰子鸡餐厅",
                        "category": "海南椰子鸡",
                        "area_or_address": "亚龙湾百花谷商业街",
                        "reason": "抵达后就近用餐，口味清爽适合亲子。",
                        "price_hint": {"min": "90", "max": "130", "currency": "CNY"},
                        "source_id": "src-food-sanya",
                        "poi_source_id": "src-amap-food-1",
                    },
                    {
                        "name": "老海南清补凉甜品铺",
                        "category": "海南甜品小吃",
                        "area_or_address": "亚龙湾东榕美食广场",
                        "reason": "海滩漫步后消暑补水，步行可达。",
                        "price_hint": {"min": "20", "max": "35", "currency": "CNY"},
                        "source_id": "src-food-sanya",
                        "poi_source_id": "src-amap-food-2",
                    },
                ],
                "timeline": [
                    {
                        "time": "07:00-08:30",
                        "kind": "buffer",
                        "activity": "北京首都机场T3值机、托运与安检候机",
                        "leg_id": "leg-fr-out",
                        "source_id": "src-flyai-out",
                    },
                    {
                        "time": "08:30-12:35",
                        "kind": "transport",
                        "activity": "乘坐国航 CA1353 北京PEK飞往三亚SYX",
                        "leg_id": "leg-fr-out",
                        "ticket_id": "ticket-pek-syx-out",
                        "source_id": "src-flyai-out",
                    },
                    {
                        "time": "12:35-13:05",
                        "kind": "buffer",
                        "activity": "三亚凤凰机场提取托运行李与出站",
                        "leg_id": "leg-fr-out",
                        "source_id": "src-flyai-out",
                    },
                    {
                        "time": "13:05-13:35",
                        "kind": "buffer",
                        "activity": "机场租车柜台验车取车办理",
                        "leg_id": "leg-fr-drive-d1",
                        "source_id": "src-rental-syx",
                    },
                    {
                        "time": "13:35-14:25",
                        "kind": "transport",
                        "activity": "自驾由三亚凤凰机场前往亚龙湾酒店",
                        "leg_id": "leg-fr-drive-d1",
                        "source_id": "src-amap-route-d1",
                    },
                    {
                        "time": "14:40-15:10",
                        "kind": "lodging",
                        "activity": "亚龙湾海景度假酒店办理入住并休整",
                        "hotel_id": "hotel-yalong-01",
                        "source_id": "src-tripcom-hotel-yalong",
                    },
                    {
                        "time": "16:00-18:00",
                        "kind": "sightseeing",
                        "activity": "亚龙湾公共海滩日落漫步",
                        "area": "亚龙湾",
                        "coords": {"lat": 18.2030, "lon": 109.6390},
                        "source_id": "src-amap-poi-beach",
                    },
                    {
                        "time": "18:30-20:00",
                        "kind": "meal",
                        "activity": "亚龙湾百花谷椰子鸡晚餐",
                        "area": "亚龙湾",
                        "coords": {"lat": 18.2050, "lon": 109.6400},
                        "source_id": "src-amap-food-1",
                    },
                ],
                "notes": ["三亚紫外线强，提前备好防晒与驱蚊用品。"],
            },
            {
                "day_index": 2,
                "date": "2026-10-02",
                "timezone": "Asia/Shanghai",
                "base_place": {
                    "name_zh": "三亚亚龙湾",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                },
                "leg_ids": ["leg-fr-drive-d2"],
                "weather": {
                    "forecast_date": "2026-10-02",
                    "coverage_status": "exact",
                    "summary": "晴间多云，26-32°C，降水概率 15%",
                    "source_id": "src-openmeteo-sanya",
                },
                "driving": {
                    "summary": "亚龙湾往返热带天堂森林公园及太阳湾滨海公路，42 km，约 65 分钟。",
                    "route_id": "route-yalong-loop-d2",
                },
                "energy": {
                    "conclusion": "累计行驶 80 km，油箱余量充足，无需中途补能。",
                    "source_ids": ["src-amap-route-d2"],
                },
                "lodging": {
                    "type": "hotel",
                    "hotel_id": "hotel-yalong-01",
                    "name": "亚龙湾海景度假酒店",
                    "source_id": "src-tripcom-hotel-yalong",
                },
                "food_recommendations": [
                    {
                        "name": "热带天堂山顶海景茶室",
                        "category": "海南简餐茶饮",
                        "area_or_address": "亚龙湾热带天堂森林公园内",
                        "reason": "游览森林公园中途就近午餐。",
                        "price_hint": {"min": "60", "max": "100", "currency": "CNY"},
                        "source_id": "src-food-sanya",
                        "poi_source_id": "src-amap-food-1",
                    },
                    {
                        "name": "亚龙湾糟粕醋海鲜火锅",
                        "category": "海南特色海鲜",
                        "area_or_address": "亚龙湾东榕美食广场",
                        "reason": "当地招牌糟粕醋汤底，距酒店 2 km。",
                        "price_hint": {"min": "110", "max": "160", "currency": "CNY"},
                        "source_id": "src-food-sanya",
                        "poi_source_id": "src-amap-food-2",
                    },
                    {
                        "name": "海南抱罗粉老店",
                        "category": "本地早餐小吃",
                        "area_or_address": "亚龙湾博后村入口",
                        "reason": "清晨顺路品尝本地特色粉类。",
                        "price_hint": {"min": "18", "max": "30", "currency": "CNY"},
                        "source_id": "src-food-sanya",
                        "poi_source_id": "src-amap-food-1",
                    },
                ],
                "timeline": [
                    {
                        "time": "09:00-11:30",
                        "kind": "sightseeing",
                        "activity": "游览亚龙湾热带天堂森林公园玻璃栈道",
                        "area": "热带天堂",
                        "coords": {"lat": 18.2340, "lon": 109.6220},
                        "source_id": "src-amap-poi-forest",
                    },
                    {
                        "time": "12:00-13:30",
                        "kind": "meal",
                        "activity": "森林公园山顶简餐与午休",
                        "area": "热带天堂",
                        "coords": {"lat": 18.2350, "lon": 109.6230},
                        "source_id": "src-amap-food-1",
                    },
                    {
                        "time": "14:00-16:00",
                        "kind": "sightseeing",
                        "activity": "自驾太阳湾最美滨海公路观景台",
                        "area": "太阳湾",
                        "coords": {"lat": 18.1870, "lon": 109.6100},
                        "source_id": "src-amap-poi-sunbay",
                    },
                    {
                        "time": "16:30-18:00",
                        "kind": "sightseeing",
                        "activity": "返回亚龙湾中心广场海滨休憩",
                        "area": "亚龙湾",
                        "coords": {"lat": 18.2020, "lon": 109.6360},
                        "source_id": "src-amap-poi-beach",
                    },
                    {
                        "time": "18:30-20:00",
                        "kind": "meal",
                        "activity": "东榕美食广场糟粕醋海鲜晚餐",
                        "area": "亚龙湾",
                        "coords": {"lat": 18.2040, "lon": 109.6380},
                        "source_id": "src-amap-food-2",
                    },
                ],
                "notes": ["太阳湾盘山弯道较多，注意控制车速。"],
            },
            {
                "day_index": 3,
                "date": "2026-10-03",
                "timezone": "Asia/Shanghai",
                "base_place": {
                    "name_zh": "三亚至北京",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                },
                "leg_ids": ["leg-fr-drive-d3", "leg-fr-ret"],
                "weather": {
                    "forecast_date": "2026-10-03",
                    "coverage_status": "exact",
                    "summary": "多云，25-30°C，降水概率 25%",
                    "source_id": "src-openmeteo-sanya",
                },
                "driving": {
                    "summary": "亚龙湾退房自驾返回三亚凤凰机场还车，38 km，约 50 分钟。",
                    "route_id": "route-yalong-syx-d3",
                },
                "energy": {
                    "conclusion": "全程累计行驶 118 km，无需中途强制补能；还车前在机场周边加油站加满油箱。",
                    "source_ids": ["src-amap-route-d3"],
                },
                "lodging": {
                    "type": "return_home",
                    "name": "当日返京，无住宿",
                    "leg_id": "leg-fr-ret",
                    "ticket_id": "ticket-syx-pek-ret",
                    "source_id": "src-flyai-ret",
                },
                "food_recommendations": [
                    {
                        "name": "亚龙湾酒店海景早午餐",
                        "category": "酒店餐饮",
                        "area_or_address": "亚龙湾海景度假酒店",
                        "reason": "退房前从容用餐，不赶时间。",
                        "price_hint": {"min": "80", "max": "120", "currency": "CNY"},
                        "source_id": "src-food-sanya",
                        "poi_source_id": "src-amap-hotel-yalong",
                    },
                ],
                "timeline": [
                    {
                        "time": "09:30-11:30",
                        "kind": "sightseeing",
                        "activity": "亚龙湾沙滩晨间游览与拍照",
                        "area": "亚龙湾",
                        "coords": {"lat": 18.2030, "lon": 109.6390},
                        "source_id": "src-amap-poi-beach",
                    },
                    {
                        "time": "12:00-13:30",
                        "kind": "meal",
                        "activity": "退房并享用海南特色午餐",
                        "area": "亚龙湾",
                        "coords": {"lat": 18.2040, "lon": 109.6380},
                        "source_id": "src-amap-food-1",
                    },
                    {
                        "time": "14:40-15:30",
                        "kind": "transport",
                        "activity": "自驾由亚龙湾前往三亚凤凰机场（含加满油）",
                        "leg_id": "leg-fr-drive-d3",
                        "source_id": "src-amap-route-d3",
                    },
                    {
                        "time": "15:30-15:50",
                        "kind": "buffer",
                        "activity": "机场租车网点满油验车还车",
                        "leg_id": "leg-fr-drive-d3",
                        "source_id": "src-rental-syx",
                    },
                    {
                        "time": "16:00-17:30",
                        "kind": "buffer",
                        "activity": "三亚凤凰机场T1值机托运与安检候机",
                        "leg_id": "leg-fr-ret",
                        "source_id": "src-flyai-ret",
                    },
                    {
                        "time": "17:30-21:35",
                        "kind": "transport",
                        "activity": "乘坐国航 CA1354 三亚SYX飞返北京PEK",
                        "leg_id": "leg-fr-ret",
                        "ticket_id": "ticket-syx-pek-ret",
                        "source_id": "src-flyai-ret",
                    },
                    {
                        "time": "21:35-22:05",
                        "kind": "buffer",
                        "activity": "北京首都机场T3提取行李出站返家",
                        "leg_id": "leg-fr-ret",
                        "source_id": "src-flyai-ret",
                    },
                ],
                "notes": ["还车前请按满油取还协议留存加油小票。"],
            },
        ],
        "cost_comparison": {
            "schema_version": "cost_comparison.v2",
            "settlement_currency": "CNY",
            "priority_profile": "balanced",
            "recommendation_status": "recommended",
            "recommended_option_id": "flight_rental",
            "options": [
                {
                    "option_id": "flight_rental",
                    "name": "直飞 + 三亚机场租车",
                    "template": "flight_rental",
                    "applicability": "applicable",
                    "status": "complete",
                    "total": "17330.00",
                },
                {
                    "option_id": "flight_transit",
                    "name": "直飞 + 市内打车",
                    "template": "flight_transit",
                    "applicability": "applicable",
                    "status": "complete",
                    "total": "17080.00",
                },
                {
                    "option_id": "self_drive",
                    "name": "全程自驾",
                    "template": "self_drive",
                    "applicability": "not_applicable",
                    "not_applicable_reason": "北京至三亚单程超2700公里且需跨琼州海峡轮渡，3日行程不可行。",
                    "status": "not_applicable",
                    "total": None,
                },
            ],
        },
        "risks": [
            {
                "code": "option_not_applicable",
                "option_id": "self_drive",
                "severity": "low",
                "title": "全程自驾方案不适用",
                "details": "北京至三亚单程超2700公里且需跨琼州海峡轮渡，3日行程不可行。",
            },
            {
                "code": "rental_vehicle_assumed",
                "option_id": "flight_rental",
                "vehicle_id": "veh-sanya-rental-suv",
                "severity": "medium",
                "title": "租车采用保守物理默认规格",
                "details": "未锁定具体车款，按 SUV 燃油保守预设（安全续航 440 km、油耗 9.5 L/100km）测算。",
            },
        ],
        "sources": [
            {
                "id": "src-amap-route-d1",
                "provider": "Amap MCP",
                "provider_id": "amap",
                "label": "Amap 驾车路线：三亚凤凰机场至亚龙湾",
                "retrieved_at": "2026-09-20T09:00:00+08:00",
                "details": "38 km, 50 min, 海南环岛高速免费",
            },
            {
                "id": "src-amap-route-d2",
                "provider": "Amap MCP",
                "provider_id": "amap",
                "label": "Amap 驾车路线：亚龙湾环线",
                "retrieved_at": "2026-09-20T09:02:00+08:00",
                "details": "42 km, 65 min, 免高速费",
            },
            {
                "id": "src-amap-route-d3",
                "provider": "Amap MCP",
                "provider_id": "amap",
                "label": "Amap 驾车路线：亚龙湾至三亚凤凰机场",
                "retrieved_at": "2026-09-20T09:04:00+08:00",
                "details": "38 km, 50 min, 免高速费",
            },
            {
                "id": "src-flyai-out",
                "provider": "Fliggy FlyAI",
                "provider_id": "flyai",
                "label": "FlyAI 去程航班 CA1353 PEK-SYX",
                "retrieved_at": "2026-09-20T09:05:00+08:00",
                "details": "CA1353 08:30-12:35, 票价 1280 CNY + 税费 120 CNY, 含 20kg 托运行李",
            },
            {
                "id": "src-flyai-ret",
                "provider": "Fliggy FlyAI",
                "provider_id": "flyai",
                "label": "FlyAI 返程航班 CA1354 SYX-PEK",
                "retrieved_at": "2026-09-20T09:06:00+08:00",
                "details": "CA1354 17:30-21:35, 票价 1320 CNY + 税费 120 CNY, 含 20kg 托运行李",
            },
            {
                "id": "src-tripcom-hotel-yalong",
                "provider": "Trip.com snapshot",
                "provider_id": "tripcom_snapshot",
                "label": "亚龙湾海景度假酒店房价快照",
                "retrieved_at": "2026-09-20T09:10:00+08:00",
                "details": "680 CNY/晚，2 晚 2 间",
            },
            {
                "id": "src-amap-hotel-yalong",
                "provider": "Amap MCP",
                "provider_id": "amap",
                "label": "Amap 酒店 POI：亚龙湾海景度假酒店",
                "retrieved_at": "2026-09-20T09:11:00+08:00",
                "details": "三亚市吉阳区亚龙湾国家旅游度假区",
            },
            {
                "id": "src-rental-syx",
                "provider": "Trip.com snapshot",
                "provider_id": "tripcom_snapshot",
                "label": "三亚机场 SUV 租车报价快照",
                "retrieved_at": "2026-09-20T09:12:00+08:00",
                "details": "SUV 280 CNY/天，3 天满油取还",
            },
            {
                "id": "src-fuel-hainan",
                "provider": "Official portal",
                "provider_id": "official_portal",
                "label": "海南省 92# 汽油零售指导价",
                "retrieved_at": "2026-09-20T09:13:00+08:00",
                "details": "8.95 CNY/L（含海南燃油附加费）",
            },
            {
                "id": "src-openmeteo-sanya",
                "provider": "Open-Meteo",
                "provider_id": "open_meteo",
                "label": "Open-Meteo 三亚 3 日精确预报",
                "retrieved_at": "2026-09-20T09:15:00+08:00",
                "covered_dates": ["2026-10-01", "2026-10-02", "2026-10-03"],
                "coverage_status": "exact",
                "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
                "details": "覆盖 2026-10-01 至 2026-10-03 精确预报；Weather data by Open-Meteo.com (CC BY 4.0)",
            },
            {
                "id": "src-food-sanya",
                "provider": "Bundled reference",
                "provider_id": "bundled_reference",
                "label": "三亚亚龙湾餐饮推荐参考",
                "retrieved_at": "2026-09-20T09:16:00+08:00",
                "details": "亚龙湾本地餐饮与甜品参考清单",
            },
            {
                "id": "src-amap-food-1",
                "provider": "Amap MCP",
                "provider_id": "amap",
                "label": "Amap 餐饮 POI：亚龙湾椰子鸡餐厅",
                "retrieved_at": "2026-09-20T09:17:00+08:00",
                "details": "亚龙湾百花谷商业街",
            },
            {
                "id": "src-amap-food-2",
                "provider": "Amap MCP",
                "provider_id": "amap",
                "label": "Amap 餐饮 POI：亚龙湾东榕美食广场",
                "retrieved_at": "2026-09-20T09:18:00+08:00",
                "details": "亚龙湾东榕美食广场",
            },
            {
                "id": "src-amap-poi-beach",
                "provider": "Amap MCP",
                "provider_id": "amap",
                "label": "Amap 景点 POI：亚龙湾海滩",
                "retrieved_at": "2026-09-20T09:19:00+08:00",
                "details": "亚龙湾公共海滩及中心广场",
            },
            {
                "id": "src-amap-poi-forest",
                "provider": "Amap MCP",
                "provider_id": "amap",
                "label": "Amap 景点 POI：亚龙湾热带天堂森林公园",
                "retrieved_at": "2026-09-20T09:20:00+08:00",
                "details": "亚龙湾热带天堂森林公园",
            },
            {
                "id": "src-amap-poi-sunbay",
                "provider": "Amap MCP",
                "provider_id": "amap",
                "label": "Amap 景点 POI：太阳湾滨海公路",
                "retrieved_at": "2026-09-20T09:21:00+08:00",
                "details": "太阳湾观景台",
            },
        ],
    }


def run_validator(
    bundle: dict[str, Any],
    *,
    strict: bool = False,
    as_json: bool = True,
    use_subprocess: bool = False,
) -> tuple[int, dict[str, Any] | None, str, str]:
    if use_subprocess:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bundle.json"
            path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
            argv = [str(path)]
            if as_json:
                argv.append("--json")
            if strict:
                argv.append("--strict")
            proc = run_cli([PY, "scripts/validate_trip_bundle.py", *argv], check=False)
            rc, stdout, stderr = proc.returncode, proc.stdout, proc.stderr
        parsed = json.loads(stdout) if as_json and stdout.strip() else None
    else:
        result = validator_cli.evaluate_bundle(bundle, strict=strict)
        rc = 0 if result.valid else 1
        parsed = result.to_dict() if as_json else None
        stdout, stderr = "", ""

    if parsed is not None:
        # Invariant check on every JSON response: canonical warning shape
        for w in parsed.get("warnings", []):
            if set(w.keys()) != {"code", "day_index", "severity", "details"}:
                raise AssertionError(f"Malformed warning object keys: {w!r}")
            if w["severity"] not in {"low", "medium", "high"}:
                raise AssertionError(f"Invalid warning severity: {w!r}")
            if not isinstance(w["code"], str) or not w["code"]:
                raise AssertionError(f"Invalid warning code: {w!r}")
            if not isinstance(w["details"], str) or not w["details"]:
                raise AssertionError(f"Invalid warning details: {w!r}")
    return rc, parsed, stdout, stderr


class TestDualLayerContractAndLegacyBlock(unittest.TestCase):
    def test_clean_v2_bundle_passes_strict_with_zero_errors_and_zero_warnings(self) -> None:
        bundle = make_clean_v2_bundle()
        # Real subprocess CLI contract check (--json --strict + text mode + stdin)
        rc, data, _out, err = run_validator(bundle, strict=True, as_json=True, use_subprocess=True)
        self.assertEqual(rc, 0, f"expected clean strict pass, got data={data}, stderr={err}")
        assert data is not None
        self.assertTrue(data["valid"])
        self.assertEqual(data["errors"], [])
        self.assertEqual(data["warnings"], [])

        # Human-readable text CLI mode & stdin '-' via real subprocess
        proc_stdin = run_cli(
            [PY, "scripts/validate_trip_bundle.py", "-", "--strict"],
            input_text=json.dumps(bundle, ensure_ascii=False),
            check=False,
        )
        self.assertEqual(proc_stdin.returncode, 0, proc_stdin.stdout + proc_stdin.stderr)
        self.assertIn("valid", proc_stdin.stdout.lower())

        # Backward-compatible Python API: validate(bundle) -> list[str] & validate_bundle(bundle) -> (errors, warnings)
        self.assertEqual(validator_cli.validate(bundle), [])
        api_errors, api_warnings = validator_cli.validate_bundle(bundle)
        self.assertEqual(api_errors, [])
        self.assertEqual(api_warnings, [])

    def test_evaluate_bundle_and_validation_result_strict_semantics(self) -> None:
        clean = make_clean_v2_bundle()
        res_clean = validator_cli.evaluate_bundle(clean, strict=True)
        self.assertIsInstance(res_clean, validator_cli.ValidationResult)
        self.assertTrue(res_clean.valid)
        self.assertEqual(res_clean.errors, ())
        self.assertEqual(res_clean.warnings, ())
        self.assertEqual(res_clean.to_dict(), {"valid": True, "errors": [], "warnings": []})

        with self.assertRaises(AttributeError):
            res_clean.valid = False  # type: ignore[misc]

        warn_bundle = make_clean_v2_bundle()
        warn_bundle["daily_plans"][0]["timeline"][0]["time"] = "07:15-08:30"
        res_non_strict = validator_cli.evaluate_bundle(warn_bundle, strict=False)
        self.assertTrue(res_non_strict.valid)
        self.assertEqual(res_non_strict.errors, ())
        self.assertEqual(len(res_non_strict.warnings), 1)
        self.assertEqual(res_non_strict.warnings[0]["code"], "buffer_below_recommended")

        res_strict = validator_cli.evaluate_bundle(warn_bundle, strict=True)
        self.assertFalse(res_strict.valid)
        self.assertEqual(res_strict.errors, ())
        self.assertEqual(len(res_strict.warnings), 1)
        payload = res_strict.to_dict()
        self.assertFalse(payload["valid"])
        self.assertEqual(payload["errors"], [])
        self.assertEqual(len(payload["warnings"]), 1)
        payload["warnings"][0]["code"] = "mutated"
        self.assertEqual(res_strict.warnings[0]["code"], "buffer_below_recommended")

        err_bundle = make_clean_v2_bundle()
        err_bundle["trip"]["title"] = ""
        res_err = validator_cli.evaluate_bundle(err_bundle, strict=False)
        self.assertFalse(res_err.valid)
        self.assertTrue(any("trip.title" in e for e in res_err.errors))

        res_root = validator_cli.evaluate_bundle(["not-a-dict"])  # type: ignore[arg-type]
        self.assertFalse(res_root.valid)
        self.assertEqual(res_root.errors, ("trip bundle root must be a JSON object",))
        self.assertEqual(res_root.warnings, ())

    def test_end_to_end_cost_compare_and_energy_plan_merge_passes_strict(self) -> None:
        raw = make_clean_v2_bundle()
        raw.pop("cost_comparison", None)
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            p_raw = tmpdir / "raw_v2.json"
            p_cost = tmpdir / "cost_v2.json"
            p_final = tmpdir / "final_v2.json"
            p_raw.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")

            run_cli([PY, "scripts/cost_compare.py", str(p_raw), "--merge", "-o", str(p_cost)])
            run_cli([PY, "scripts/refuel_charge_planner.py", str(p_cost), "--merge", "-o", str(p_final)])
            proc = run_cli(
                [PY, "scripts/validate_trip_bundle.py", str(p_final), "--json", "--strict"],
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertTrue(data["valid"])
            self.assertEqual(data["errors"], [])
            self.assertEqual(data["warnings"], [])

    def test_subprocess_cli_strict_fails_on_warning_while_normal_mode_exits_zero(self) -> None:
        b = make_clean_v2_bundle()
        b["daily_plans"][0]["timeline"][0]["time"] = "07:15-08:30"  # 75m -> warning buffer_below_recommended
        rc_n, data_n, _o, _e = run_validator(b, strict=False, as_json=True, use_subprocess=True)
        self.assertEqual(rc_n, 0, data_n)
        assert data_n is not None
        self.assertTrue(data_n["valid"])
        self.assertEqual(data_n["errors"], [])
        self.assertTrue(data_n["warnings"])

        rc_s, data_s, _o, _e = run_validator(b, strict=True, as_json=True, use_subprocess=True)
        self.assertNotEqual(rc_s, 0)
        assert data_s is not None
        self.assertFalse(data_s["valid"])
        self.assertEqual(data_s["errors"], [])
        self.assertTrue(data_s["warnings"])

        # Text mode under --strict also returns non-zero and prints warning + strict failure to stderr
        rc_txt, _d, _o_txt, err_txt = run_validator(b, strict=True, as_json=False, use_subprocess=True)
        self.assertNotEqual(rc_txt, 0)
        self.assertIn("buffer_below_recommended", err_txt)
        self.assertIn("--strict", err_txt)

    def test_v1_bundle_returns_empty_warnings_passes_strict_and_keeps_toll_conflict_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            merged = Path(tmp) / "merged_v1.json"
            run_cli(
                [
                    PY,
                    "scripts/cost_compare.py",
                    str(FIXTURES_DIR / "sample_mcp_bundle.json"),
                    "--merge",
                    "-o",
                    str(merged),
                ]
            )
            proc = run_cli(
                [PY, "scripts/validate_trip_bundle.py", str(merged), "--json", "--strict"],
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertTrue(data["valid"])
            self.assertEqual(data["errors"], [])
            self.assertEqual(data["warnings"], [])

            # v1 negative toll conflict check (toll_cny=0 with toll_status=provided against missing-toll source details)
            v1_bad_toll = json.loads(merged.read_text(encoding="utf-8"))
            v1_snapshot = copy.deepcopy(v1_bad_toll)
            v1_bad_toll["routes"][1]["toll_status"] = "provided"
            v1_bad_toll["routes"][1]["toll_cny"] = 0
            rc_t, data_t, _o, _e = run_validator(v1_bad_toll)
            self.assertNotEqual(rc_t, 0)
            assert data_t is not None
            self.assertEqual(data_t["warnings"], [])
            self.assertTrue(any("toll_cny=0" in err for err in data_t["errors"]), data_t["errors"])

            # Non-destructive guarantee: calling validate_bundle on v1 dict never mutates it
            orig_copy = copy.deepcopy(v1_snapshot)
            errs, warns = validator_cli.validate_bundle(v1_snapshot)
            self.assertEqual(errs, [])
            self.assertEqual(warns, [])
            self.assertEqual(v1_snapshot, orig_copy)

    def test_v1_compat_validate_v1_bundle_seam(self) -> None:
        import cost_compare
        import v1_compat

        self.assertIn("validate_v1_bundle", v1_compat.__all__)
        self.assertEqual(v1_compat.__all__, sorted(v1_compat.__all__))

        raw_v1 = json.loads((FIXTURES_DIR / "sample_mcp_bundle.json").read_text(encoding="utf-8"))
        merged_v1 = {**raw_v1, "cost_comparison": cost_compare.compare(raw_v1)}
        snapshot = copy.deepcopy(merged_v1)

        errs, warns = v1_compat.validate_v1_bundle(merged_v1)
        self.assertEqual(errs, [])
        self.assertEqual(warns, [])
        self.assertEqual(merged_v1, snapshot)

        bad_ticket = copy.deepcopy(merged_v1)
        bad_ticket["tickets"][0]["source_id"] = "src-amap-route-drive"
        errs_tkt, warns_tkt = v1_compat.validate_v1_bundle(bad_ticket)
        self.assertEqual(warns_tkt, [])
        self.assertTrue(any("12306" in e for e in errs_tkt), errs_tkt)

        res_via_eval = validator_cli.evaluate_bundle(bad_ticket, strict=True)
        self.assertFalse(res_via_eval.valid)
        self.assertEqual(list(res_via_eval.errors), errs_tkt)
        self.assertEqual(list(res_via_eval.warnings), [])

    def test_v2_prohibits_legacy_fields_as_hard_errors(self) -> None:
        mutations: list[tuple[str, str, Any]] = [
            ("singular_vehicle", "vehicle", lambda b: b.__setitem__("vehicle", {"model": "Legacy"})),
            ("toll_cny", "toll_cny", lambda b: b["routes"][0].__setitem__("toll_cny", 0)),
            ("amap_source_id", "amap_source_id", lambda b: b["hotels"][0].__setitem__("amap_source_id", "src-amap-hotel-yalong")),
            ("train_no", "train_no", lambda b: b["tickets"][0].__setitem__("train_no", "G1")),
            ("route_option_ids", "routes[0].option_ids", lambda b: b["routes"][0].__setitem__("option_ids", ["flight_rental"])),
            ("ticket_option_ids", "tickets[0].option_ids", lambda b: b["tickets"][0].__setitem__("option_ids", ["flight_rental"])),
            ("price_cny", "price_cny", lambda b: b["tickets"][0].__setitem__("price_cny", 1280)),
        ]
        for name, expected_token, mutate in mutations:
            with self.subTest(case=name):
                b = make_clean_v2_bundle()
                mutate(b)
                rc, data, _out, _err = run_validator(b, strict=False, as_json=True)
                self.assertNotEqual(rc, 0, f"{name} should fail validation")
                assert data is not None
                self.assertFalse(data["valid"])
                self.assertTrue(
                    any("legacy" in err.lower() and expected_token in err for err in data["errors"]),
                    f"{name} expected legacy error mentioning {expected_token!r}, got {data['errors']}",
                )


class TestApplicabilityTopologyAndTemplates(unittest.TestCase):
    def test_requires_at_least_one_applicable_option(self) -> None:
        b = make_clean_v2_bundle()
        for opt in b["transport_options"]:
            opt["applicability"] = "not_applicable"
            opt["not_applicable_reason"] = "测试不可行"
            b["risks"].append(
                {
                    "code": "option_not_applicable",
                    "option_id": opt["id"],
                    "severity": "low",
                    "title": f"{opt['id']} 不适用",
                    "details": "测试不可行",
                }
            )
        rc, data, _o, _e = run_validator(b)
        self.assertNotEqual(rc, 0)
        assert data is not None
        self.assertTrue(any("applicable" in err.lower() for err in data["errors"]), data["errors"])

    def test_requires_two_distinct_templates_unless_explicit_single_mode(self) -> None:
        # Failure: 2 options with the SAME template when compare_modes is omitted
        b = make_clean_v2_bundle()
        b["trip"]["preferences"].pop("compare_modes", None)
        b["transport_options"] = [
            b["transport_options"][0],
            {**copy.deepcopy(b["transport_options"][0]), "id": "flight_rental_alt", "name": "直飞租车备选"},
        ]
        b["cost_comparison"]["options"] = [
            b["cost_comparison"]["options"][0],
            {**copy.deepcopy(b["cost_comparison"]["options"][0]), "option_id": "flight_rental_alt"},
        ]
        rc, data, _o, _e = run_validator(b)
        self.assertNotEqual(rc, 0)
        assert data is not None
        self.assertTrue(any("template" in err.lower() for err in data["errors"]), data["errors"])

        # Success: explicit single-mode compare_modes allows 1 template
        single = make_clean_v2_bundle()
        single["trip"]["preferences"]["compare_modes"] = ["flight_rental"]
        single["transport_options"] = [single["transport_options"][0]]
        single["cost_comparison"]["options"] = [single["cost_comparison"]["options"][0]]
        single["risks"] = [r for r in single["risks"] if r.get("option_id") != "self_drive"]
        rc_ok, data_ok, _o, _e = run_validator(single, strict=True)
        self.assertEqual(rc_ok, 0, data_ok)

    def test_not_applicable_requires_reason_and_risk_reflection(self) -> None:
        b1 = make_clean_v2_bundle()
        b1["transport_options"][2]["not_applicable_reason"] = ""
        rc1, data1, _o, _e = run_validator(b1)
        self.assertNotEqual(rc1, 0)
        assert data1 is not None
        self.assertTrue(any("not_applicable_reason" in err for err in data1["errors"]), data1["errors"])

        b2 = make_clean_v2_bundle()
        b2["risks"] = [r for r in b2["risks"] if r.get("option_id") != "self_drive"]
        rc2, data2, _o, _e = run_validator(b2)
        self.assertNotEqual(rc2, 0)
        assert data2 is not None
        self.assertTrue(
            any("self_drive" in err and "risks" in err for err in data2["errors"]),
            data2["errors"],
        )

    def test_compare_modes_must_be_fully_covered(self) -> None:
        b = make_clean_v2_bundle()
        b["trip"]["preferences"]["compare_modes"] = ["flight_rental", "flight_transit", "hsr"]
        rc, data, _o, _e = run_validator(b)
        self.assertNotEqual(rc, 0)
        assert data is not None
        self.assertTrue(any("compare_modes" in err and "hsr" in err for err in data["errors"]), data["errors"])

    def test_round_trip_and_one_way_topology_closure(self) -> None:
        # Round-trip missing return leg -> error
        b_rt = make_clean_v2_bundle()
        b_rt["transport_options"][1]["legs"] = [
            leg for leg in b_rt["transport_options"][1]["legs"] if leg["role"] != "return"
        ]
        rc_rt, data_rt, _o, _e = run_validator(b_rt)
        self.assertNotEqual(rc_rt, 0)
        assert data_rt is not None
        self.assertTrue(any("return" in err.lower() for err in data_rt["errors"]), data_rt["errors"])

        # Missing outbound leg -> error
        b_out = make_clean_v2_bundle()
        b_out["transport_options"][1]["legs"] = [
            leg for leg in b_out["transport_options"][1]["legs"] if leg["role"] != "outbound"
        ]
        rc_out, data_out, _o, _e = run_validator(b_out)
        self.assertNotEqual(rc_out, 0)
        assert data_out is not None
        self.assertTrue(any("outbound" in err.lower() for err in data_out["errors"]), data_out["errors"])

        # One-way (return_to: null) without return leg -> valid!
        b_ow = make_clean_v2_bundle()
        b_ow["trip"]["return_to"] = None
        for opt in b_ow["transport_options"]:
            if opt["applicability"] == "applicable":
                opt["legs"] = [
                    leg
                    for leg in opt["legs"]
                    if leg["role"] != "return" and leg["id"] not in ("leg-fr-drive-d3", "leg-ft-xfer-d3")
                ]
        # Adjust day 3 to stay in Sanya (self_arranged onward stay, no return flight)
        d3 = b_ow["daily_plans"][2]
        d3["leg_ids"] = []
        d3.pop("driving", None)
        d3.pop("energy", None)
        d3["lodging"] = {"type": "self_arranged", "reason": "单程抵达后留居三亚亲友处"}
        d3["timeline"] = [
            {
                "time": "09:30-11:30",
                "kind": "sightseeing",
                "activity": "亚龙湾沙滩晨间漫步",
                "area": "亚龙湾",
                "coords": {"lat": 18.2030, "lon": 109.6390},
                "source_id": "src-amap-poi-beach",
            },
            {
                "time": "12:00-13:30",
                "kind": "meal",
                "activity": "亚龙湾海南风味午餐",
                "area": "亚龙湾",
                "coords": {"lat": 18.2040, "lon": 109.6380},
                "source_id": "src-amap-food-1",
            },
            {
                "time": "15:00-17:00",
                "kind": "free_time",
                "activity": "单程行程结束，前往三亚亲友住处",
                "source_id": "src-amap-poi-beach",
            },
        ]
        d3["food_recommendations"] = [
            {
                "name": "亚龙湾海景早午餐",
                "category": "海南菜",
                "area_or_address": "亚龙湾",
                "reason": "单程末日轻松用餐",
                "source_id": "src-food-sanya",
                "poi_source_id": "src-amap-food-1",
            },
            {
                "name": "亚龙湾清补凉",
                "category": "甜品",
                "area_or_address": "亚龙湾",
                "reason": "午后消暑",
                "source_id": "src-food-sanya",
                "poi_source_id": "src-amap-food-2",
            },
            {
                "name": "博后村抱罗粉",
                "category": "小吃",
                "area_or_address": "博后村",
                "reason": "地道早餐",
                "source_id": "src-food-sanya",
                "poi_source_id": "src-amap-food-1",
            },
        ]
        rc_ow, data_ow, _o, _e = run_validator(b_ow, strict=True)
        self.assertEqual(rc_ow, 0, data_ow)

    def test_template_transport_and_vehicle_ownership_consistency(self) -> None:
        # 1. flight_rental missing rental_car leg -> error
        b1 = make_clean_v2_bundle()
        b1["transport_options"][1]["template"] = "flight_rental"
        rc1, data1, _o, _e = run_validator(b1)
        self.assertNotEqual(rc1, 0)
        assert data1 is not None
        self.assertTrue(any("rental_car" in err for err in data1["errors"]), data1["errors"])

        # 2. flight_rental using owned vehicle -> error
        b2 = make_clean_v2_bundle()
        b2["vehicles"][0]["ownership"] = "owned"
        b2["vehicles"][0]["usable_range_km"] = 550
        b2["vehicles"][0]["fuel_consumption_l_per_100km"] = 9.0
        rc2, data2, _o, _e = run_validator(b2)
        self.assertNotEqual(rc2, 0)
        assert data2 is not None
        self.assertTrue(any("rental" in err.lower() and "ownership" in err.lower() for err in data2["errors"]), data2["errors"])

        # 3. self_drive using rental vehicle -> error
        b3 = make_clean_v2_bundle()
        b3["transport_options"][2]["applicability"] = "applicable"
        b3["transport_options"][2].pop("not_applicable_reason", None)
        b3["transport_options"][2]["legs"] = [
            {
                "id": "leg-sd-out",
                "role": "outbound",
                "mode": "driving",
                "origin": b3["trip"]["origin"],
                "destination": b3["trip"]["destinations"][0],
                "travel_regions": ["mainland_china"],
                "route_id": "route-syx-yalong-d1",
                "vehicle_id": "veh-sanya-rental-suv",
            },
            {
                "id": "leg-sd-ret",
                "role": "return",
                "mode": "driving",
                "origin": b3["trip"]["destinations"][0],
                "destination": b3["trip"]["origin"],
                "travel_regions": ["mainland_china"],
                "route_id": "route-yalong-syx-d3",
                "vehicle_id": "veh-sanya-rental-suv",
            },
        ]
        rc3, data3, _o, _e = run_validator(b3)
        self.assertNotEqual(rc3, 0)
        assert data3 is not None
        self.assertTrue(any("owned" in err.lower() and "ownership" in err.lower() for err in data3["errors"]), data3["errors"])

        # 4. air_rail_mix missing trunk rail leg -> error
        b4 = make_clean_v2_bundle()
        b4["trip"]["preferences"]["compare_modes"] = ["flight_rental", "air_rail_mix", "self_drive"]
        b4["transport_options"][1]["template"] = "air_rail_mix"
        rc4, data4, _o, _e = run_validator(b4)
        self.assertNotEqual(rc4, 0)
        assert data4 is not None
        self.assertTrue(any("rail" in err.lower() for err in data4["errors"]), data4["errors"])

        # 5. invalid travel_regions ('cross_region') -> error
        b5 = make_clean_v2_bundle()
        b5["trip"]["travel_regions"] = ["cross_region"]
        rc5, data5, _o, _e = run_validator(b5)
        self.assertNotEqual(rc5, 0)
        assert data5 is not None
        self.assertTrue(any("travel_regions" in err for err in data5["errors"]), data5["errors"])

    def test_malformed_v2_pools_and_ambiguous_multi_vehicle_omitted_id(self) -> None:
        # 1. Non-iterable / malformed pools must not crash evaluate_bundle
        malformed: dict[str, Any] = {
            "schema_version": "trip_bundle.v2",
            "trip": {"title": "Broken", "days": "bad-int"},
            "sources": 123,
            "risks": 456,
            "routes": 789,
            "tickets": 101,
            "vehicles": 202,
            "hotels": 303,
            "transport_options": 404,
            "daily_plans": 505,
        }
        res_bad = validator_cli.evaluate_bundle(malformed, strict=True)
        self.assertFalse(res_bad.valid)
        self.assertTrue(any("sources" in err for err in res_bad.errors), res_bad.errors)
        self.assertTrue(any("transport_options" in err for err in res_bad.errors), res_bad.errors)
        self.assertTrue(any("daily_plans" in err for err in res_bad.errors), res_bad.errors)

        # 2. Ambiguous multi-vehicle omitted vehicle_id must be rejected cleanly
        b_ambig = make_clean_v2_bundle()
        second_rental = copy.deepcopy(b_ambig["vehicles"][0])
        second_rental["id"] = "veh-sanya-rental-compact"
        second_rental["vehicle_class"] = "compact"
        b_ambig["vehicles"].append(second_rental)
        b_ambig["transport_options"][0]["legs"][1].pop("vehicle_id", None)
        res_ambig = validator_cli.evaluate_bundle(b_ambig, strict=False)
        self.assertFalse(res_ambig.valid)
        self.assertTrue(
            any("vehicle_id" in err and "leg-fr-drive-d1" in err for err in res_ambig.errors),
            res_ambig.errors,
        )

        # 3. Unknown explicit vehicle_id must never fall back to implicit match
        b_unk = make_clean_v2_bundle()
        b_unk["transport_options"][0]["legs"][1]["vehicle_id"] = "veh-does-not-exist"
        res_unk = validator_cli.evaluate_bundle(b_unk, strict=False)
        self.assertFalse(res_unk.valid)
        self.assertTrue(
            any("unknown vehicle_id" in err and "veh-does-not-exist" in err for err in res_unk.errors),
            res_unk.errors,
        )

    def test_multiday_applicable_option_lodging_coverage_and_incomplete_recommendation_guard(self) -> None:
        # Secondary applicable option has 0 hotels, 0 overnight legs, no exemption -> error
        b = make_clean_v2_bundle()
        b["hotels"][0]["option_ids"] = ["flight_rental"]
        rc, data, _o, _e = run_validator(b)
        self.assertNotEqual(rc, 0)
        assert data is not None
        self.assertTrue(any("flight_transit" in err and "lodging" in err.lower() for err in data["errors"]), data["errors"])

        # Providing lodging_not_required_reason on flight_transit makes it pass
        b["transport_options"][1]["lodging_not_required_reason"] = "测试免住宿豁免说明"
        rc_ok, data_ok, _o, _e = run_validator(b, strict=True)
        self.assertEqual(rc_ok, 0, data_ok)

        # Recommending an incomplete option -> hard error
        b_inc = make_clean_v2_bundle()
        b_inc["cost_comparison"]["options"][0]["status"] = "incomplete"
        rc_inc, data_inc, _o, _e = run_validator(b_inc)
        self.assertNotEqual(rc_inc, 0)
        assert data_inc is not None
        self.assertTrue(any("incomplete" in err.lower() for err in data_inc["errors"]), data_inc["errors"])


class TestDailyPlanBindingUtcAndBuffers(unittest.TestCase):
    def test_daily_plan_option_binding_leg_coverage_and_unselected_driving_allowed(self) -> None:
        # 1. Missing daily_plan_option_id -> error
        b1 = make_clean_v2_bundle()
        b1.pop("daily_plan_option_id", None)
        rc1, data1, _o, _e = run_validator(b1)
        self.assertNotEqual(rc1, 0)
        assert data1 is not None
        self.assertTrue(any("daily_plan_option_id" in err for err in data1["errors"]), data1["errors"])

        # 2. daily_plan_option_id pointing to not_applicable option -> error
        b2 = make_clean_v2_bundle()
        b2["daily_plan_option_id"] = "self_drive"
        rc2, data2, _o, _e = run_validator(b2)
        self.assertNotEqual(rc2, 0)
        assert data2 is not None
        self.assertTrue(any("daily_plan_option_id" in err for err in data2["errors"]), data2["errors"])

        # 3. Primary option trunk leg omitted from daily_plans[].leg_ids[] -> error
        b3 = make_clean_v2_bundle()
        b3["daily_plans"][0]["leg_ids"] = ["leg-fr-drive-d1"]
        rc3, data3, _o, _e = run_validator(b3)
        self.assertNotEqual(rc3, 0)
        assert data3 is not None
        self.assertTrue(any("leg-fr-out" in err for err in data3["errors"]), data3["errors"])

        # 4. Primary option driving leg omitted from daily_plans[].leg_ids[] -> error
        b4 = make_clean_v2_bundle()
        b4["daily_plans"][1]["leg_ids"] = []
        rc4, data4, _o, _e = run_validator(b4)
        self.assertNotEqual(rc4, 0)
        assert data4 is not None
        self.assertTrue(any("leg-fr-drive-d2" in err for err in data4["errors"]), data4["errors"])

        # 5. Unselected applicable option has its own driving routes NOT in daily_plans -> PASS!
        b5 = make_clean_v2_bundle()
        b5["vehicles"].append(
            {
                "id": "veh-owned-suv",
                "ownership": "owned",
                "model": "比亚迪唐DM-i",
                "energy_type": "hybrid",
                "usable_range_km": 900,
                "reserve_ratio": 0.2,
                "fuel_consumption_l_per_100km": 5.5,
                "fuel_price_per_l": {"amount": "7.8", "currency": "CNY"},
            }
        )
        b5["routes"].extend(
            [
                {
                    "id": "route-unselected-sd-out",
                    "mode": "driving",
                    "origin": b5["trip"]["origin"],
                    "destination": b5["trip"]["destinations"][0],
                    "travel_regions": ["mainland_china"],
                    "distance_km": 380,
                    "duration_min": 300,
                    "toll_status": "provided",
                    "toll": {"amount": "180", "currency": "CNY"},
                    "source_id": "src-amap-route-d1",
                },
                {
                    "id": "route-unselected-sd-ret",
                    "mode": "driving",
                    "origin": b5["trip"]["destinations"][0],
                    "destination": b5["trip"]["origin"],
                    "travel_regions": ["mainland_china"],
                    "distance_km": 380,
                    "duration_min": 300,
                    "toll_status": "provided",
                    "toll": {"amount": "180", "currency": "CNY"},
                    "source_id": "src-amap-route-d3",
                },
            ]
        )
        b5["transport_options"][2] = {
            "id": "self_drive",
            "name": "全程自驾",
            "template": "self_drive",
            "applicability": "applicable",
            "legs": [
                {
                    "id": "leg-sd-out",
                    "role": "outbound",
                    "mode": "driving",
                    "origin": b5["trip"]["origin"],
                    "destination": b5["trip"]["destinations"][0],
                    "travel_regions": ["mainland_china"],
                    "route_id": "route-unselected-sd-out",
                    "vehicle_id": "veh-owned-suv",
                    "day_index": 1,
                },
                {
                    "id": "leg-sd-ret",
                    "role": "return",
                    "mode": "driving",
                    "origin": b5["trip"]["destinations"][0],
                    "destination": b5["trip"]["origin"],
                    "travel_regions": ["mainland_china"],
                    "route_id": "route-unselected-sd-ret",
                    "vehicle_id": "veh-owned-suv",
                    "day_index": 3,
                },
            ],
        }
        b5["cost_comparison"]["options"][2]["applicability"] = "applicable"
        b5["cost_comparison"]["options"][2]["status"] = "complete"
        b5["cost_comparison"]["options"][2]["total"] = "8500.00"
        b5["risks"] = [r for r in b5["risks"] if r.get("option_id") != "self_drive"]
        rc5, data5, _o, _e = run_validator(b5, strict=True)
        self.assertEqual(rc5, 0, data5)

    def test_zoneinfo_utc_intraday_tz_override_and_crossday_monotonicity(self) -> None:
        # 1. Intra-day timezone override inversion: 10:00 Asia/Shanghai (02:00Z) -> 10:45 Asia/Tokyo (01:45Z)
        b1 = make_clean_v2_bundle()
        b1["daily_plans"][1]["timeline"][0]["time"] = "10:00-10:30"
        b1["daily_plans"][1]["timeline"][0]["timezone"] = "Asia/Shanghai"
        b1["daily_plans"][1]["timeline"][1]["time"] = "10:45-11:30"
        b1["daily_plans"][1]["timeline"][1]["timezone"] = "Asia/Tokyo"
        rc1, data1, _o, _e = run_validator(b1)
        self.assertNotEqual(rc1, 0)
        assert data1 is not None
        self.assertTrue(any("utc" in err.lower() or "monotonic" in err.lower() for err in data1["errors"]), data1["errors"])

        # 2. Cross-day UTC inversion: Day 1 last item ends 01:30 (+1 day) while Day 2 starts 01:00
        b2 = make_clean_v2_bundle()
        b2["daily_plans"][0]["timeline"].append(
            {
                "time": "23:30-01:30",
                "kind": "free_time",
                "activity": "海滩深夜活动至次日凌晨",
                "source_id": "src-amap-poi-beach",
            }
        )
        b2["daily_plans"][1]["timeline"][0]["time"] = "01:00-02:00"
        rc2, data2, _o, _e = run_validator(b2)
        self.assertNotEqual(rc2, 0)
        assert data2 is not None
        self.assertTrue(any("utc" in err.lower() or "cross-day" in err.lower() for err in data2["errors"]), data2["errors"])

    def test_timeline_ticket_depart_and_arrive_consistency(self) -> None:
        # Departure mismatch -> error
        b1 = make_clean_v2_bundle()
        b1["daily_plans"][0]["timeline"][1]["time"] = "08:45-12:35"
        rc1, data1, _o, _e = run_validator(b1)
        self.assertNotEqual(rc1, 0)
        assert data1 is not None
        self.assertTrue(any("ticket-pek-syx-out" in err and "depart" in err.lower() for err in data1["errors"]), data1["errors"])

        # Arrival mismatch -> error
        b2 = make_clean_v2_bundle()
        b2["daily_plans"][0]["timeline"][1]["time"] = "08:30-12:50"
        b2["daily_plans"][0]["timeline"][2]["time"] = "12:50-13:20"
        b2["daily_plans"][0]["timeline"][3]["time"] = "13:20-13:50"
        b2["daily_plans"][0]["timeline"][4]["time"] = "13:50-14:40"
        rc2, data2, _o, _e = run_validator(b2)
        self.assertNotEqual(rc2, 0)
        assert data2 is not None
        self.assertTrue(any("ticket-pek-syx-out" in err and "arrive" in err.lower() for err in data2["errors"]), data2["errors"])

    def test_decomposed_buffer_floors_and_recommended_warnings(self) -> None:
        # 1. Domestic flight pre-departure < 60 min (45 min) -> error
        b_fl_pre = make_clean_v2_bundle()
        b_fl_pre["daily_plans"][0]["timeline"][0]["time"] = "07:45-08:30"
        rc, data, _o, _e = run_validator(b_fl_pre)
        self.assertNotEqual(rc, 0)
        assert data is not None
        self.assertTrue(any("buffer" in err.lower() and "60" in err for err in data["errors"]), data["errors"])

        # 2. Domestic flight post-arrival < 15 min (10 min) -> error
        b_fl_post = make_clean_v2_bundle()
        b_fl_post["daily_plans"][0]["timeline"][2]["time"] = "12:35-12:45"
        rc, data, _o, _e = run_validator(b_fl_post)
        self.assertNotEqual(rc, 0)
        assert data is not None
        self.assertTrue(any("buffer" in err.lower() and "15" in err for err in data["errors"]), data["errors"])

        # 3. Domestic flight pre between floor 60 and rec 90 (75 min) -> warning, normal PASS, --strict FAIL
        b_fl_warn = make_clean_v2_bundle()
        b_fl_warn["daily_plans"][0]["timeline"][0]["time"] = "07:15-08:30"
        rc_n, data_n, _o, _e = run_validator(b_fl_warn, strict=False)
        self.assertEqual(rc_n, 0, data_n)
        assert data_n is not None
        self.assertTrue(data_n["valid"])
        self.assertIn("buffer_below_recommended", {w["code"] for w in data_n["warnings"]})
        rc_s, data_s, _o, _e = run_validator(b_fl_warn, strict=True)
        self.assertNotEqual(rc_s, 0)
        assert data_s is not None
        self.assertFalse(data_s["valid"])

        # 4. Flight day missing explicit kind: "buffer" (but with >=90m gap before flight & >=30m after) -> warning only
        b_nobuf = make_clean_v2_bundle()
        b_nobuf["daily_plans"][0]["timeline"] = [
            {
                "time": "06:00-07:00",
                "kind": "practical",
                "activity": "从市区出发前往首都机场T3",
                "source_id": "src-flyai-out",
            },
            *[
                item
                for item in b_nobuf["daily_plans"][0]["timeline"]
                if item.get("kind") != "buffer"
            ],
        ]
        rc_nb, data_nb, _o, _e = run_validator(b_nobuf, strict=False)
        self.assertEqual(rc_nb, 0, data_nb)
        assert data_nb is not None
        self.assertIn("missing_buffer_item", {w["code"] for w in data_nb["warnings"]})
        rc_nbs, _d, _o, _e = run_validator(b_nobuf, strict=True)
        self.assertNotEqual(rc_nbs, 0)

        # 5. Rental pickup < 15 min (10 min) -> error; return < 10 min (5 min) -> error
        b_r_pick = make_clean_v2_bundle()
        b_r_pick["daily_plans"][0]["timeline"][3]["time"] = "13:05-13:15"
        rc, data, _o, _e = run_validator(b_r_pick)
        self.assertNotEqual(rc, 0)
        assert data is not None
        self.assertTrue(any("rental" in err.lower() and "15" in err for err in data["errors"]), data["errors"])

        b_r_ret = make_clean_v2_bundle()
        b_r_ret["daily_plans"][2]["timeline"][3]["time"] = "15:30-15:35"
        rc, data, _o, _e = run_validator(b_r_ret)
        self.assertNotEqual(rc, 0)
        assert data is not None
        self.assertTrue(any("rental" in err.lower() and "10" in err for err in data["errors"]), data["errors"])

        # 6. Domestic rail & ferry/coach hard floors (15/5 and 10/5) -> error
        b_rail = make_clean_v2_bundle()
        b_rail["sources"].append(
            {
                "id": "src-12306-test",
                "provider": "12306 MCP",
                "provider_id": "12306",
                "label": "12306 测试高铁",
                "retrieved_at": "2026-09-20T09:05:00+08:00",
                "details": "G101 08:30-12:35",
            }
        )
        b_rail["tickets"][0]["transport_type"] = "rail"
        b_rail["tickets"][0]["provider"] = "12306 MCP"
        b_rail["tickets"][0]["source_id"] = "src-12306-test"
        b_rail["tickets"][0].pop("flight_details", None)
        b_rail["tickets"][0]["taxes_included"] = True
        b_rail["tickets"][0]["taxes_and_fees"] = None
        b_rail["transport_options"][0]["template"] = "air_rail_mix"
        b_rail["transport_options"][0]["legs"][0]["mode"] = "rail"
        b_rail["transport_options"][1]["template"] = "air_rail_mix"
        b_rail["transport_options"][1]["legs"][0]["mode"] = "rail"
        b_rail["trip"]["preferences"]["compare_modes"] = ["air_rail_mix", "self_drive"]
        # Rail pre-departure 10 min (< 15 floor) -> error
        b_rail["daily_plans"][0]["timeline"][0]["time"] = "08:20-08:30"
        rc_r1, data_r1, _o, _e = run_validator(b_rail)
        self.assertNotEqual(rc_r1, 0)
        assert data_r1 is not None
        self.assertTrue(any("15" in err and "buffer" in err.lower() for err in data_r1["errors"]), data_r1["errors"])

        # Rail post-arrival 3 min (< 5 floor) -> error
        b_rail["daily_plans"][0]["timeline"][0]["time"] = "08:00-08:30"
        b_rail["daily_plans"][0]["timeline"][2]["time"] = "12:35-12:38"
        rc_r2, data_r2, _o, _e = run_validator(b_rail)
        self.assertNotEqual(rc_r2, 0)
        assert data_r2 is not None
        self.assertTrue(any("5" in err and "buffer" in err.lower() for err in data_r2["errors"]), data_r2["errors"])

        # Ferry pre-departure 8 min (< 10 floor) -> error
        b_ferry = copy.deepcopy(b_rail)
        b_ferry["tickets"][0]["transport_type"] = "ferry"
        b_ferry["tickets"][0]["source_id"] = "src-official-ferry"
        b_ferry["sources"].append(
            {
                "id": "src-official-ferry",
                "provider": "Official portal",
                "provider_id": "official_portal",
                "label": "轮渡时刻表",
                "retrieved_at": "2026-09-20T09:05:00+08:00",
                "details": "渡轮 08:30-12:35",
            }
        )
        b_ferry["transport_options"][0]["template"] = "custom"
        b_ferry["transport_options"][0]["legs"][0]["mode"] = "ferry"
        b_ferry["transport_options"][1]["template"] = "custom"
        b_ferry["transport_options"][1]["legs"][0]["mode"] = "ferry"
        b_ferry["trip"]["preferences"]["compare_modes"] = ["custom", "self_drive"]
        b_ferry["daily_plans"][0]["timeline"][0]["time"] = "08:22-08:30"
        b_ferry["daily_plans"][0]["timeline"][2]["time"] = "12:35-12:45"
        rc_f, data_f, _o, _e = run_validator(b_ferry)
        self.assertNotEqual(rc_f, 0)
        assert data_f is not None
        self.assertTrue(any("10" in err and "buffer" in err.lower() for err in data_f["errors"]), data_f["errors"])

    def test_buffer_floor_enforcement_on_ticket_id_only_timeline_boundaries_and_rental_buffer_min(self) -> None:
        # C1: Timeline transport item referencing ticket_id WITHOUT leg_id MUST still enforce buffer floor
        b_tkt = make_clean_v2_bundle()
        b_tkt["daily_plans"][0]["timeline"][0]["time"] = "08:20-08:30"
        b_tkt["daily_plans"][0]["timeline"][0].pop("leg_id", None)
        b_tkt["daily_plans"][0]["timeline"][0]["ticket_id"] = "ticket-pek-syx-out"
        b_tkt["daily_plans"][0]["timeline"][1].pop("leg_id", None)
        rc_tkt, data_tkt, _o, _e = run_validator(b_tkt)
        self.assertNotEqual(rc_tkt, 0)
        assert data_tkt is not None
        self.assertTrue(any("60" in err and "buffer" in err.lower() for err in data_tkt["errors"]), data_tkt["errors"])

        # A1a: Deleting pre-flight buffer (flight at timeline[0], post-flight buffer kept) -> hard error (0 < 60 min)
        b_first = make_clean_v2_bundle()
        b_first["daily_plans"][0]["timeline"] = b_first["daily_plans"][0]["timeline"][1:]
        rc_first, data_first, _o, _e = run_validator(b_first)
        self.assertNotEqual(rc_first, 0)
        assert data_first is not None
        self.assertTrue(any("60" in err and "buffer" in err.lower() for err in data_first["errors"]), data_first["errors"])

        # A1b: Deleting post-flight buffer on return flight (flight at timeline[-1]) -> hard error (0 < 15 min)
        b_last = make_clean_v2_bundle()
        b_last["daily_plans"][2]["timeline"] = b_last["daily_plans"][2]["timeline"][:-1]
        rc_last, data_last, _o, _e = run_validator(b_last)
        self.assertNotEqual(rc_last, 0)
        assert data_last is not None
        self.assertTrue(any("15" in err and "buffer" in err.lower() for err in data_last["errors"]), data_last["errors"])

        # A1c: Explicit leg.buffer_min on rental_car breaching hard floor -> hard error
        b_rent = make_clean_v2_bundle()
        b_rent["transport_options"][0]["legs"][1]["buffer_min"] = 5
        rc_rent, data_rent, _o, _e = run_validator(b_rent)
        self.assertNotEqual(rc_rent, 0)
        assert data_rent is not None
        self.assertTrue(any("buffer_min" in err and "rental" in err.lower() for err in data_rent["errors"]), data_rent["errors"])

    def test_date_line_crossing_requires_verified_idl_crossing_ticket(self) -> None:
        # B1 / H5: Bogus +2 day skip with date_line_crossing on domestic trip MUST fail
        b_skip = make_clean_v2_bundle()
        b_skip["trip"]["end_date"] = "2026-10-04"
        b_skip["daily_plans"][1]["date"] = "2026-10-03"
        b_skip["daily_plans"][1]["date_gap_reason"] = "date_line_crossing"
        b_skip["daily_plans"][1]["weather"]["forecast_date"] = "2026-10-03"
        b_skip["daily_plans"][2]["date"] = "2026-10-04"
        b_skip["daily_plans"][2]["weather"]["forecast_date"] = "2026-10-04"
        rc_skip, data_skip, _o, _e = run_validator(b_skip)
        self.assertNotEqual(rc_skip, 0)
        assert data_skip is not None
        self.assertTrue(any("date progression" in err or "date_line_crossing" in err for err in data_skip["errors"]), data_skip["errors"])

        # B1 / H5: Bogus 0-day repeat with date_line_crossing on domestic trip MUST fail
        b_rep = make_clean_v2_bundle()
        b_rep["trip"]["end_date"] = "2026-10-02"
        b_rep["daily_plans"][1]["date"] = "2026-10-01"
        b_rep["daily_plans"][1]["date_repeat_reason"] = "date_line_crossing"
        b_rep["daily_plans"][1]["weather"]["forecast_date"] = "2026-10-01"
        b_rep["daily_plans"][2]["date"] = "2026-10-02"
        b_rep["daily_plans"][2]["weather"]["forecast_date"] = "2026-10-02"
        rc_rep, data_rep, _o, _e = run_validator(b_rep)
        self.assertNotEqual(rc_rep, 0)
        assert data_rep is not None
        self.assertTrue(any("date progression" in err or "date_line_crossing" in err for err in data_rep["errors"]), data_rep["errors"])

        # Genuine trans-Pacific westbound (+2 local days, -07:00 -> +09:00) & eastbound (0 local days, +09:00 -> -07:00)
        # verified strictly through the public evaluate_bundle() seam.
        def _make_idl_date_chain_bundle(
            *,
            outbound_dep: str,
            outbound_arr: str,
            return_dep: str,
            return_arr: str,
        ) -> dict[str, Any]:
            b = make_clean_v2_bundle()
            b["trip"]["start_date"] = "2026-10-01"
            b["trip"]["end_date"] = "2026-10-03"
            b["tickets"][0]["depart_at"] = outbound_dep
            b["tickets"][0]["arrive_at"] = outbound_arr
            b["tickets"][1]["depart_at"] = return_dep
            b["tickets"][1]["arrive_at"] = return_arr

            # Day 1 (2026-10-01, America/Los_Angeles) -> Day 2 (2026-10-03, Asia/Tokyo, +2 westbound skip)
            # -> Day 3 (2026-10-03, America/Los_Angeles, 0 eastbound repeat)
            b["daily_plans"][0]["date"] = "2026-10-01"
            b["daily_plans"][0]["timezone"] = "America/Los_Angeles"
            b["daily_plans"][0]["weather"]["forecast_date"] = "2026-10-01"

            b["daily_plans"][1]["date"] = "2026-10-03"
            b["daily_plans"][1]["timezone"] = "Asia/Tokyo"
            b["daily_plans"][1]["date_gap_reason"] = "date_line_crossing"
            b["daily_plans"][1]["weather"]["forecast_date"] = "2026-10-03"

            b["daily_plans"][2]["date"] = "2026-10-03"
            b["daily_plans"][2]["timezone"] = "America/Los_Angeles"
            b["daily_plans"][2]["date_repeat_reason"] = "date_line_crossing"
            b["daily_plans"][2]["weather"]["forecast_date"] = "2026-10-03"
            return b

        def _date_chain_errors(bundle: dict[str, Any]) -> list[str]:
            res = validator_cli.evaluate_bundle(bundle)
            return [e for e in res.errors if "date progression" in e or "date_line_crossing" in e]

        # Valid westbound (+2) and eastbound (0) IDL tickets pass date-chain validation
        valid_idl = _make_idl_date_chain_bundle(
            outbound_dep="2026-10-01T23:30:00-07:00",
            outbound_arr="2026-10-03T03:00:00+09:00",
            return_dep="2026-10-03T17:00:00+09:00",
            return_arr="2026-10-03T10:30:00-07:00",
        )
        self.assertEqual(_date_chain_errors(valid_idl), [])

        # Non-IDL outbound flight cannot justify westbound +2 skip (daily_plans[2])
        non_idl_wb = _make_idl_date_chain_bundle(
            outbound_dep="2026-10-01T08:30:00+08:00",
            outbound_arr="2026-10-01T12:35:00+08:00",
            return_dep="2026-10-03T17:00:00+09:00",
            return_arr="2026-10-03T10:30:00-07:00",
        )
        wb_errs = _date_chain_errors(non_idl_wb)
        self.assertTrue(any(e.startswith("daily_plans[2].date") for e in wb_errs), wb_errs)
        self.assertFalse(any(e.startswith("daily_plans[3].date") for e in wb_errs), wb_errs)

        # Non-IDL return flight cannot justify eastbound 0-day repeat (daily_plans[3])
        non_idl_eb = _make_idl_date_chain_bundle(
            outbound_dep="2026-10-01T23:30:00-07:00",
            outbound_arr="2026-10-03T03:00:00+09:00",
            return_dep="2026-10-03T08:30:00+08:00",
            return_arr="2026-10-03T12:35:00+08:00",
        )
        eb_errs = _date_chain_errors(non_idl_eb)
        self.assertFalse(any(e.startswith("daily_plans[2].date") for e in eb_errs), eb_errs)
        self.assertTrue(any(e.startswith("daily_plans[3].date") for e in eb_errs), eb_errs)

    def test_self_transfer_120min_hard_floor_and_180min_high_risk_gate(self) -> None:
        def _make_self_transfer_bundle(gap_min: int, include_high_risk: bool) -> dict[str, Any]:
            b = make_clean_v2_bundle()
            # Split outbound into PEK->CAN (08:30-11:30) + CAN->SYX (11:30+gap_min for 90 min)
            dep2_total = 11 * 60 + 30 + gap_min
            arr2_total = dep2_total + 90
            dep2_hm = f"{dep2_total // 60:02d}:{dep2_total % 60:02d}"
            arr2_hm = f"{arr2_total // 60:02d}:{arr2_total % 60:02d}"
            post_end_total = arr2_total + 30
            pick_end_total = post_end_total + 30
            drv_end_total = pick_end_total + 50
            post_end_hm = f"{post_end_total // 60:02d}:{post_end_total % 60:02d}"
            pick_end_hm = f"{pick_end_total // 60:02d}:{pick_end_total % 60:02d}"
            drv_end_hm = f"{drv_end_total // 60:02d}:{drv_end_total % 60:02d}"

            b["tickets"][0]["arrive_at"] = "2026-10-01T11:30:00+08:00"
            b["tickets"][0]["duration_min"] = 180
            b["tickets"][0]["destination_hub"] = {
                "name_zh": "广州白云国际机场",
                "jurisdiction": "CN",
                "timezone": "Asia/Shanghai",
                "code": "CAN",
            }
            b["tickets"].append(
                {
                    **copy.deepcopy(b["tickets"][0]),
                    "id": "ticket-can-syx-out",
                    "service_no": "CZ6752",
                    "origin_hub": {
                        "name_zh": "广州白云国际机场",
                        "jurisdiction": "CN",
                        "timezone": "Asia/Shanghai",
                        "code": "CAN",
                    },
                    "destination_hub": {
                        "name_zh": "三亚凤凰国际机场",
                        "jurisdiction": "CN",
                        "timezone": "Asia/Shanghai",
                        "code": "SYX",
                    },
                    "depart_at": f"2026-10-01T{dep2_hm}:00+08:00",
                    "arrive_at": f"2026-10-01T{arr2_hm}:00+08:00",
                    "duration_min": 90,
                }
            )
            leg2 = {
                "id": "leg-fr-out-2",
                "role": "outbound",
                "mode": "flight",
                "origin": {
                    "name_zh": "广州白云国际机场",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                    "code": "CAN",
                },
                "destination": {
                    "name_zh": "三亚凤凰国际机场",
                    "jurisdiction": "CN",
                    "timezone": "Asia/Shanghai",
                    "code": "SYX",
                },
                "travel_regions": ["mainland_china"],
                "ticket_id": "ticket-can-syx-out",
                "day_index": 1,
                "date": "2026-10-01",
                "connection": {
                    "is_self_transfer": True,
                    "min_connection_min": 120,
                    "same_hub": True,
                },
            }
            b["transport_options"][0]["legs"].insert(1, leg2)
            b["daily_plans"][0]["leg_ids"] = ["leg-fr-out", "leg-fr-out-2", "leg-fr-drive-d1"]
            b["daily_plans"][0]["timeline"] = [
                {
                    "time": "07:00-08:30",
                    "kind": "buffer",
                    "activity": "首都机场T3值机安检",
                    "leg_id": "leg-fr-out",
                    "source_id": "src-flyai-out",
                },
                {
                    "time": "08:30-11:30",
                    "kind": "transport",
                    "activity": "CA1353 北京PEK-广州CAN",
                    "leg_id": "leg-fr-out",
                    "ticket_id": "ticket-pek-syx-out",
                    "source_id": "src-flyai-out",
                },
                {
                    "time": f"11:30-{dep2_hm}",
                    "kind": "buffer",
                    "activity": "广州白云机场自助中转提取行李再托运",
                    "leg_id": "leg-fr-out-2",
                    "source_id": "src-flyai-out",
                },
                {
                    "time": f"{dep2_hm}-{arr2_hm}",
                    "kind": "transport",
                    "activity": "CZ6752 广州CAN-三亚SYX",
                    "leg_id": "leg-fr-out-2",
                    "ticket_id": "ticket-can-syx-out",
                    "source_id": "src-flyai-out",
                },
                {
                    "time": f"{arr2_hm}-{post_end_hm}",
                    "kind": "buffer",
                    "activity": "三亚机场提取行李出站",
                    "leg_id": "leg-fr-out-2",
                    "source_id": "src-flyai-out",
                },
                {
                    "time": f"{post_end_hm}-{pick_end_hm}",
                    "kind": "buffer",
                    "activity": "三亚机场取车",
                    "leg_id": "leg-fr-drive-d1",
                    "source_id": "src-rental-syx",
                },
                {
                    "time": f"{pick_end_hm}-{drv_end_hm}",
                    "kind": "transport",
                    "activity": "自驾至亚龙湾酒店",
                    "leg_id": "leg-fr-drive-d1",
                    "source_id": "src-amap-route-d1",
                },
                {
                    "time": "18:30-20:00",
                    "kind": "meal",
                    "activity": "亚龙湾椰子鸡晚餐",
                    "area": "亚龙湾",
                    "coords": {"lat": 18.2050, "lon": 109.6400},
                    "source_id": "src-amap-food-1",
                },
            ]
            if include_high_risk:
                b["risks"].append(
                    {
                        "code": "self_transfer_tight",
                        "option_id": "flight_rental",
                        "leg_id": "leg-fr-out-2",
                        "severity": "high",
                        "title": "非联程自助中转衔接紧张",
                        "details": "广州自助中转间隔小于 180 分钟，需重新提取托运行李并值机，前段延误无航司联程保护。",
                    }
                )
            return b

        # 1. < 120 min (90 min) -> hard error even WITH high-severity risk
        rc_90, data_90, _o, _e = run_validator(_make_self_transfer_bundle(90, include_high_risk=True))
        self.assertNotEqual(rc_90, 0)
        assert data_90 is not None
        self.assertTrue(any("120" in err and "self-transfer" in err.lower() for err in data_90["errors"]), data_90["errors"])

        # 2. 150 min (< 180) WITHOUT high-severity risk -> hard error
        rc_150_no, data_150_no, _o, _e = run_validator(_make_self_transfer_bundle(150, include_high_risk=False))
        self.assertNotEqual(rc_150_no, 0)
        assert data_150_no is not None
        self.assertTrue(any("180" in err and "self-transfer" in err.lower() for err in data_150_no["errors"]), data_150_no["errors"])

        # 3. 150 min WITH high-severity risk -> PASS (--strict)!
        rc_150_ok, data_150_ok, _o, _e = run_validator(_make_self_transfer_bundle(150, include_high_risk=True), strict=True)
        self.assertEqual(rc_150_ok, 0, data_150_ok)

        # 4. Single multi-segment ticket with flight_details.is_self_transfer=True and < 120 min gap -> hard error
        b_seg = make_clean_v2_bundle()
        b_seg["tickets"][0]["flight_details"]["is_self_transfer"] = True
        b_seg["tickets"][0]["flight_details"]["stops"] = 1
        b_seg["tickets"][0]["flight_details"]["segments"] = [
            {
                "carrier": "Air China",
                "service_no": "CA1353A",
                "origin_code": "PEK",
                "destination_code": "WUH",
                "depart_at": "2026-10-01T08:30:00+08:00",
                "arrive_at": "2026-10-01T10:00:00+08:00",
            },
            {
                "carrier": "Air China",
                "service_no": "CA1353B",
                "origin_code": "WUH",
                "destination_code": "SYX",
                "depart_at": "2026-10-01T11:15:00+08:00",
                "arrive_at": "2026-10-01T12:35:00+08:00",
            },
        ]
        rc_seg, data_seg, _o, _e = run_validator(b_seg)
        self.assertNotEqual(rc_seg, 0)
        assert data_seg is not None
        self.assertTrue(any("120" in err and "self-transfer" in err.lower() for err in data_seg["errors"]), data_seg["errors"])

        # 5. Explicit leg.buffer_min breaching domestic flight floor (60+15=75) -> hard error
        b_lbuf = make_clean_v2_bundle()
        b_lbuf["transport_options"][0]["legs"][0]["buffer_min"] = 50
        rc_lb, data_lb, _o, _e = run_validator(b_lbuf)
        self.assertNotEqual(rc_lb, 0)
        assert data_lb is not None
        self.assertTrue(any("buffer_min" in err and "75" in err for err in data_lb["errors"]), data_lb["errors"])


def _make_redeye_bundle(*, early_checkin_night: bool, direct_early_checkin: bool, with_luggage_rest: bool) -> dict[str, Any]:
    """Build a 3-day red-eye flight bundle: Day 1 23:00-03:05+1 (in_transit), Day 2 morning arrival in Sanya, Day 3 return."""
    b = make_clean_v2_bundle()
    # Day 1 outbound red-eye: 2026-10-01 23:00 -> 2026-10-02 03:05 (245 min)
    b["tickets"][0]["depart_at"] = "2026-10-01T23:00:00+08:00"
    b["tickets"][0]["arrive_at"] = "2026-10-02T03:05:00+08:00"
    b["tickets"][0]["flight_details"]["segments"][0]["depart_at"] = "2026-10-01T23:00:00+08:00"
    b["tickets"][0]["flight_details"]["segments"][0]["arrive_at"] = "2026-10-02T03:05:00+08:00"

    # Move D1 rental drive to Day 2 morning after landing
    b["transport_options"][0]["legs"][1]["day_index"] = 2
    b["transport_options"][0]["legs"][1]["date"] = "2026-10-02"
    b["transport_options"][1]["legs"][1]["day_index"] = 2
    b["transport_options"][1]["legs"][1]["date"] = "2026-10-02"

    # Hotel nights: if early_checkin_night=True, check_in=2026-10-01..2026-10-03 (2 nights for 1 hotel day + 1 early offset);
    # else check_in=2026-10-02..2026-10-03 (1 night for 1 hotel day)
    if early_checkin_night:
        b["hotels"][0]["check_in"] = "2026-10-01"
        b["hotels"][0]["check_out"] = "2026-10-03"
        b["hotels"][0]["nights"] = 2
        b["hotels"][0]["includes_early_checkin_night"] = True
    else:
        b["hotels"][0]["check_in"] = "2026-10-02"
        b["hotels"][0]["check_out"] = "2026-10-03"
        b["hotels"][0]["nights"] = 1
        b["hotels"][0].pop("includes_early_checkin_night", None)

    # Day 1: pure red-eye departure (in_transit)
    d1 = b["daily_plans"][0]
    d1["leg_ids"] = ["leg-fr-out"]
    d1.pop("driving", None)
    d1.pop("energy", None)
    d1["lodging"] = {
        "type": "in_transit",
        "name": "红眼航班机上过夜",
        "leg_id": "leg-fr-out",
        "ticket_id": "ticket-pek-syx-out",
        "source_id": "src-flyai-out",
    }
    d1["food_recommendations"] = []
    d1["timeline"] = [
        {
            "time": "21:30-23:00",
            "kind": "buffer",
            "activity": "首都机场T3夜间值机安检候机",
            "leg_id": "leg-fr-out",
            "source_id": "src-flyai-out",
        },
        {
            "time": "23:00-03:05",
            "kind": "transport",
            "activity": "乘坐红眼航班 CA1353 北京PEK-三亚SYX",
            "leg_id": "leg-fr-out",
            "ticket_id": "ticket-pek-syx-out",
            "source_id": "src-flyai-out",
        },
    ]

    # Day 2: early arrival < 09:00, covers leg-fr-drive-d1 + leg-fr-drive-d2, <= 1 sightseeing spot
    d2 = b["daily_plans"][1]
    d2["leg_ids"] = ["leg-fr-drive-d1", "leg-fr-drive-d2"]
    d2["driving"] = {
        "summary": "机场取车至亚龙湾酒店并下午轻游太阳湾，共 80 km。",
        "route_ids": ["route-syx-yalong-d1", "route-yalong-loop-d2"],
        "leg_ids": ["leg-fr-drive-d1", "leg-fr-drive-d2"],
    }
    d2["energy"] = {
        "conclusion": "累计行驶 80 km，无需中途补能。",
        "source_ids": ["src-amap-route-d1", "src-amap-route-d2"],
    }
    d2["food_recommendations"] = d2["food_recommendations"][:2]  # red-eye arrival/half day: 1-3

    d2_timeline = [
        {
            "time": "03:05-03:35",
            "kind": "buffer",
            "activity": "三亚凤凰机场凌晨提取行李出站",
            "leg_id": "leg-fr-out",
            "source_id": "src-flyai-out",
        },
        {
            "time": "06:30-07:00",
            "kind": "buffer",
            "activity": "机场租车柜台取车办理",
            "leg_id": "leg-fr-drive-d1",
            "source_id": "src-rental-syx",
        },
        {
            "time": "07:00-07:50",
            "kind": "transport",
            "activity": "自驾由机场前往亚龙湾酒店",
            "leg_id": "leg-fr-drive-d1",
            "source_id": "src-amap-route-d1",
        },
    ]
    if direct_early_checkin:
        d2_timeline.append(
            {
                "time": "08:00-08:30",
                "kind": "lodging",
                "activity": "亚龙湾海景度假酒店提前办理入住补觉",
                "hotel_id": "hotel-yalong-01",
                "source_id": "src-tripcom-hotel-yalong",
            }
        )
    elif with_luggage_rest:
        d2_timeline.append(
            {
                "time": "08:00-09:30",
                "kind": "practical",
                "activity": "酒店礼宾部寄存行李、早餐洗漱并大堂休整",
                "source_id": "src-tripcom-hotel-yalong",
            }
        )
    d2_timeline.extend(
        [
            {
                "time": "10:00-12:00",
                "kind": "sightseeing",
                "activity": "太阳湾滨海公路轻松观景",
                "area": "太阳湾",
                "coords": {"lat": 18.1870, "lon": 109.6100},
                "source_id": "src-amap-poi-sunbay",
            },
            {
                "time": "14:00-14:30",
                "kind": "lodging",
                "activity": "酒店正常办理入住并午休" if not direct_early_checkin else "酒店午休放松",
                "hotel_id": "hotel-yalong-01",
                "source_id": "src-tripcom-hotel-yalong",
            },
            {
                "time": "18:30-20:00",
                "kind": "meal",
                "activity": "亚龙湾糟粕醋海鲜晚餐",
                "area": "亚龙湾",
                "coords": {"lat": 18.2040, "lon": 109.6380},
                "source_id": "src-amap-food-2",
            },
        ]
    )
    d2["timeline"] = d2_timeline
    return b


class TestFourStateLodgingAndRedEye(unittest.TestCase):
    def test_four_state_lodging_required_refs_and_enum(self) -> None:
        # 1. Invalid lodging.type -> error
        b1 = make_clean_v2_bundle()
        b1["daily_plans"][0]["lodging"]["type"] = "camping"
        rc1, data1, _o, _e = run_validator(b1)
        self.assertNotEqual(rc1, 0)
        assert data1 is not None
        self.assertTrue(any("lodging.type" in err for err in data1["errors"]), data1["errors"])

        # 2. hotel missing hotel_id -> error
        b2 = make_clean_v2_bundle()
        b2["daily_plans"][0]["lodging"].pop("hotel_id", None)
        rc2, data2, _o, _e = run_validator(b2)
        self.assertNotEqual(rc2, 0)
        assert data2 is not None
        self.assertTrue(any("hotel_id" in err for err in data2["errors"]), data2["errors"])

        # 3. in_transit missing leg_id & ticket_id -> error
        b3 = _make_redeye_bundle(early_checkin_night=True, direct_early_checkin=True, with_luggage_rest=False)
        b3["daily_plans"][0]["lodging"].pop("leg_id", None)
        b3["daily_plans"][0]["lodging"].pop("ticket_id", None)
        rc3, data3, _o, _e = run_validator(b3)
        self.assertNotEqual(rc3, 0)
        assert data3 is not None
        self.assertTrue(any("in_transit" in err for err in data3["errors"]), data3["errors"])

        # 4. return_home missing leg_id/ticket_id/route_id -> error
        b4 = make_clean_v2_bundle()
        b4["daily_plans"][2]["lodging"].pop("leg_id", None)
        b4["daily_plans"][2]["lodging"].pop("ticket_id", None)
        rc4, data4, _o, _e = run_validator(b4)
        self.assertNotEqual(rc4, 0)
        assert data4 is not None
        self.assertTrue(any("return_home" in err for err in data4["errors"]), data4["errors"])

        # 5. self_arranged missing reason -> error
        b5 = make_clean_v2_bundle()
        b5["daily_plans"][0]["lodging"] = {"type": "self_arranged", "name": "自理"}
        rc5, data5, _o, _e = run_validator(b5)
        self.assertNotEqual(rc5, 0)
        assert data5 is not None
        self.assertTrue(any("self_arranged" in err and "reason" in err for err in data5["errors"]), data5["errors"])

    def test_hotel_date_range_nights_reconciliation_and_early_checkin_offset(self) -> None:
        # 1. Day date outside [check_in, check_out) -> error
        b1 = make_clean_v2_bundle()
        b1["hotels"][0]["check_out"] = "2026-10-02"
        b1["hotels"][0]["nights"] = 1
        rc1, data1, _o, _e = run_validator(b1)
        self.assertNotEqual(rc1, 0)
        assert data1 is not None
        self.assertTrue(any("check_in" in err or "check_out" in err for err in data1["errors"]), data1["errors"])

        # 2. sum(nights) mismatch without early check-in flag -> error
        b2 = make_clean_v2_bundle()
        b2["hotels"][0]["check_out"] = "2026-10-04"
        b2["hotels"][0]["nights"] = 3
        rc2, data2, _o, _e = run_validator(b2)
        self.assertNotEqual(rc2, 0)
        assert data2 is not None
        self.assertTrue(any("nights" in err.lower() for err in data2["errors"]), data2["errors"])

        # 3. includes_early_checkin_night: true permits 1-night offset -> PASS (--strict)!
        b3 = _make_redeye_bundle(early_checkin_night=True, direct_early_checkin=True, with_luggage_rest=False)
        rc3, data3, _o, _e = run_validator(b3, strict=True)
        self.assertEqual(rc3, 0, data3)

        # 4. includes_early_checkin_night: true cannot justify a 2-night mismatch -> error
        b4 = copy.deepcopy(b3)
        b4["hotels"][0]["check_out"] = "2026-10-04"
        b4["hotels"][0]["nights"] = 3
        rc4, data4, _o, _e = run_validator(b4)
        self.assertNotEqual(rc4, 0)
        assert data4 is not None
        self.assertTrue(any("nights" in err.lower() for err in data4["errors"]), data4["errors"])

    def test_legal_empty_hotels_for_single_day_and_all_non_hotel_multiday(self) -> None:
        # 1. Multi-day all self_arranged + return_home with hotels: []
        # 1a. WITHOUT lodging_not_required_reason -> fails BOTH cost_compare (incomplete) and validator (Spec C4)
        b_sa_no_reason = make_clean_v2_bundle()
        b_sa_no_reason["hotels"] = []
        b_sa_no_reason["daily_plans"][0]["lodging"] = {"type": "self_arranged", "name": "住三亚亲友家", "reason": "入住三亚亲友住所"}
        b_sa_no_reason["daily_plans"][1]["lodging"] = {"type": "self_arranged", "name": "住三亚亲友家", "reason": "入住三亚亲友住所"}
        b_sa_no_reason["daily_plans"][0]["timeline"][5] = {
            "time": "14:40-15:10",
            "kind": "practical",
            "activity": "抵达亲友住所安顿行李",
            "source_id": "src-amap-route-d1",
        }
        rc_nr, data_nr, _o, _e = run_validator(b_sa_no_reason, strict=False)
        self.assertNotEqual(rc_nr, 0)
        assert data_nr is not None
        self.assertTrue(any("lodging_not_required_reason" in err for err in data_nr["errors"]), data_nr["errors"])

        # 1b. WITH trip.lodging_not_required_reason -> PASSES both cost_compare (complete) and validator (--strict)
        import cost_compare

        b_sa = copy.deepcopy(b_sa_no_reason)
        b_sa["trip"]["lodging_not_required_reason"] = "入住三亚亲友住所"
        cc_sa = cost_compare.compare(b_sa)
        self.assertEqual(cc_sa["recommendation_status"], "recommended")
        b_sa["cost_comparison"] = cc_sa
        rc_sa, data_sa, _o, _e = run_validator(b_sa, strict=True)
        self.assertEqual(rc_sa, 0, data_sa)

        # 2. days == 1 same-day round-trip with hotels: [] -> PASS (--strict)
        b_1d = make_clean_v2_bundle()
        b_1d["trip"]["end_date"] = "2026-10-01"
        b_1d["trip"]["days"] = 1
        b_1d["hotels"] = []
        b_1d["tickets"][1]["depart_at"] = "2026-10-01T18:30:00+08:00"
        b_1d["tickets"][1]["arrive_at"] = "2026-10-01T22:35:00+08:00"
        b_1d["tickets"][1]["flight_details"]["segments"][0]["depart_at"] = "2026-10-01T18:30:00+08:00"
        b_1d["tickets"][1]["flight_details"]["segments"][0]["arrive_at"] = "2026-10-01T22:35:00+08:00"
        # Simplify options to 1-day flight_rental + flight_transit + self_drive(not_applicable)
        b_1d["transport_options"][0]["legs"] = [
            b_1d["transport_options"][0]["legs"][0],
            b_1d["transport_options"][0]["legs"][1],
            b_1d["transport_options"][0]["legs"][4],
        ]
        b_1d["transport_options"][0]["legs"][2]["day_index"] = 1
        b_1d["transport_options"][0]["legs"][2]["date"] = "2026-10-01"
        b_1d["transport_options"][1]["legs"] = [
            b_1d["transport_options"][1]["legs"][0],
            b_1d["transport_options"][1]["legs"][3],
        ]
        b_1d["daily_plans"] = [
            {
                "day_index": 1,
                "date": "2026-10-01",
                "timezone": "Asia/Shanghai",
                "base_place": {"name_zh": "三亚", "jurisdiction": "CN", "timezone": "Asia/Shanghai"},
                "leg_ids": ["leg-fr-out", "leg-fr-drive-d1", "leg-fr-ret"],
                "weather": b_1d["daily_plans"][0]["weather"],
                "driving": {"summary": "三亚凤凰机场至亚龙湾往返，38 km。", "route_id": "route-syx-yalong-d1"},
                "energy": {"conclusion": "当日仅行驶 38 km，无需中途补能。", "source_ids": ["src-amap-route-d1"]},
                "lodging": {
                    "type": "return_home",
                    "name": "当日往返返京",
                    "leg_id": "leg-fr-ret",
                    "ticket_id": "ticket-syx-pek-ret",
                    "source_id": "src-flyai-ret",
                },
                "food_recommendations": b_1d["daily_plans"][0]["food_recommendations"],
                "timeline": [
                    {
                        "time": "07:00-08:30",
                        "kind": "buffer",
                        "activity": "首都机场T3值机安检",
                        "leg_id": "leg-fr-out",
                        "source_id": "src-flyai-out",
                    },
                    {
                        "time": "08:30-12:35",
                        "kind": "transport",
                        "activity": "CA1353 北京-三亚",
                        "leg_id": "leg-fr-out",
                        "ticket_id": "ticket-pek-syx-out",
                        "source_id": "src-flyai-out",
                    },
                    {
                        "time": "12:35-13:05",
                        "kind": "buffer",
                        "activity": "三亚机场提取行李",
                        "leg_id": "leg-fr-out",
                        "source_id": "src-flyai-out",
                    },
                    {
                        "time": "13:05-13:35",
                        "kind": "buffer",
                        "activity": "三亚机场取车",
                        "leg_id": "leg-fr-drive-d1",
                        "source_id": "src-rental-syx",
                    },
                    {
                        "time": "13:35-14:25",
                        "kind": "transport",
                        "activity": "自驾至亚龙湾",
                        "leg_id": "leg-fr-drive-d1",
                        "source_id": "src-amap-route-d1",
                    },
                    {
                        "time": "14:25-14:40",
                        "kind": "buffer",
                        "activity": "还车验车手续",
                        "leg_id": "leg-fr-drive-d1",
                        "source_id": "src-rental-syx",
                    },
                    {
                        "time": "17:00-18:30",
                        "kind": "buffer",
                        "activity": "三亚机场返程值机安检",
                        "leg_id": "leg-fr-ret",
                        "source_id": "src-flyai-ret",
                    },
                    {
                        "time": "18:30-22:35",
                        "kind": "transport",
                        "activity": "CA1354 三亚-北京",
                        "leg_id": "leg-fr-ret",
                        "ticket_id": "ticket-syx-pek-ret",
                        "source_id": "src-flyai-ret",
                    },
                    {
                        "time": "22:35-23:05",
                        "kind": "buffer",
                        "activity": "北京机场出站",
                        "leg_id": "leg-fr-ret",
                        "source_id": "src-flyai-ret",
                    },
                ],
                "notes": ["当日往返快闪行程。"],
            }
        ]
        rc_1d, data_1d, _o, _e = run_validator(b_1d, strict=True)
        self.assertEqual(rc_1d, 0, data_1d)

        # 3. Illegal empty hotels: [] when daily_plans uses hotel -> error
        b_bad = make_clean_v2_bundle()
        b_bad["hotels"] = []
        rc_bad, data_bad, _o, _e = run_validator(b_bad)
        self.assertNotEqual(rc_bad, 0)
        assert data_bad is not None
        self.assertTrue(any("hotel" in err.lower() for err in data_bad["errors"]), data_bad["errors"])

    def test_redeye_early_arrival_logistics_warning(self) -> None:
        # 1. No luggage/rest and no early check-in night -> warning redeye_early_arrival_logistics
        b_no_rest = _make_redeye_bundle(early_checkin_night=False, direct_early_checkin=False, with_luggage_rest=False)
        rc1, data1, _o, _e = run_validator(b_no_rest, strict=False)
        self.assertEqual(rc1, 0, data1)
        assert data1 is not None
        self.assertIn("redeye_early_arrival_logistics", {w["code"] for w in data1["warnings"]})
        rc1_s, _d, _o, _e = run_validator(b_no_rest, strict=True)
        self.assertNotEqual(rc1_s, 0)

        # 2. Direct early check-in before 09:00 WITHOUT includes_early_checkin_night -> warning
        b_direct = _make_redeye_bundle(early_checkin_night=False, direct_early_checkin=True, with_luggage_rest=False)
        rc2, data2, _o, _e = run_validator(b_direct, strict=False)
        self.assertEqual(rc2, 0, data2)
        assert data2 is not None
        self.assertIn("redeye_early_arrival_logistics", {w["code"] for w in data2["warnings"]})

        # 3. With luggage drop & rest -> NO warning (--strict PASS)!
        b_ok = _make_redeye_bundle(early_checkin_night=False, direct_early_checkin=False, with_luggage_rest=True)
        rc3, data3, _o, _e = run_validator(b_ok, strict=True)
        self.assertEqual(rc3, 0, data3)


class TestDomesticPacingQualityGuardrails(unittest.TestCase):
    def test_route_backtrack_coords_area_fallback_and_no_false_positive_on_fixed_hotel_return(self) -> None:
        # 1. >=3 sightseeing coords triangle backtrack: A -> B (far NE ~17km) -> C (back near A ~1.5km) -> warning
        b_tri = make_clean_v2_bundle()
        b_tri["daily_plans"][1]["timeline"] = [
            {
                "time": "09:00-10:30",
                "kind": "sightseeing",
                "activity": "景点A：亚龙湾西侧",
                "area": "亚龙湾",
                "coords": {"lat": 18.2000, "lon": 109.6300},
                "source_id": "src-amap-poi-beach",
            },
            {
                "time": "11:00-13:00",
                "kind": "sightseeing",
                "activity": "景点B：海棠湾北端",
                "area": "海棠湾",
                "coords": {"lat": 18.3100, "lon": 109.7500},
                "source_id": "src-amap-poi-forest",
            },
            {
                "time": "14:00-16:00",
                "kind": "sightseeing",
                "activity": "景点C：折返亚龙湾东侧",
                "area": "亚龙湾东",
                "coords": {"lat": 18.2080, "lon": 109.6380},
                "source_id": "src-amap-poi-sunbay",
            },
            {
                "time": "18:00-19:30",
                "kind": "meal",
                "activity": "晚餐",
                "area": "亚龙湾",
                "coords": {"lat": 18.2040, "lon": 109.6380},
                "source_id": "src-amap-food-2",
            },
        ]
        rc_t, data_t, _o, _e = run_validator(b_tri, strict=False)
        self.assertEqual(rc_t, 0, data_t)
        assert data_t is not None
        matches = [w for w in data_t["warnings"] if w["code"] == "route_backtrack"]
        self.assertTrue(matches and matches[0]["day_index"] == 2, data_t["warnings"])
        rc_ts, _d, _o, _e = run_validator(b_tri, strict=True)
        self.assertNotEqual(rc_ts, 0)

        # 2. Fixed hotel return (linear sightseeing A -> B -> C, then evening return to fixed hotel near A) -> NO warning
        b_hotel = make_clean_v2_bundle()
        b_hotel["daily_plans"][1]["timeline"] = [
            {
                "time": "09:00-10:30",
                "kind": "sightseeing",
                "activity": "景点A：亚龙湾西侧",
                "area": "亚龙湾",
                "coords": {"lat": 18.2000, "lon": 109.6300},
                "source_id": "src-amap-poi-beach",
            },
            {
                "time": "11:00-13:00",
                "kind": "sightseeing",
                "activity": "景点B：中段森林公园",
                "area": "森林公园",
                "coords": {"lat": 18.2500, "lon": 109.6800},
                "source_id": "src-amap-poi-forest",
            },
            {
                "time": "14:00-16:30",
                "kind": "sightseeing",
                "activity": "景点C：继续向东前往海棠湾南",
                "area": "海棠湾",
                "coords": {"lat": 18.2950, "lon": 109.7350},
                "source_id": "src-amap-poi-sunbay",
            },
            {
                "time": "18:00-19:30",
                "kind": "meal",
                "activity": "返回固定酒店片区晚餐",
                "area": "亚龙湾",
                "coords": {"lat": 18.2040, "lon": 109.6380},
                "source_id": "src-amap-food-2",
            },
            {
                "time": "20:00-20:30",
                "kind": "lodging",
                "activity": "返回亚龙湾固定连住酒店休息",
                "hotel_id": "hotel-yalong-01",
                "coords": {"lat": 18.2015, "lon": 109.6350},
                "source_id": "src-tripcom-hotel-yalong",
            },
        ]
        rc_h, data_h, _o, _e = run_validator(b_hotel, strict=True)
        self.assertEqual(rc_h, 0, data_h)

        # 3. No coords fallback: non-contiguous area repeat A -> B -> A -> warning
        b_area = make_clean_v2_bundle()
        b_area["daily_plans"][1]["timeline"] = [
            {
                "time": "09:00-10:30",
                "kind": "sightseeing",
                "activity": "上午游览海棠湾免税区",
                "area": "海棠湾",
                "source_id": "src-amap-poi-beach",
            },
            {
                "time": "11:30-13:30",
                "kind": "sightseeing",
                "activity": "中午前往太阳湾",
                "area": "太阳湾",
                "source_id": "src-amap-poi-sunbay",
            },
            {
                "time": "15:00-17:00",
                "kind": "sightseeing",
                "activity": "下午折返海棠湾水族馆",
                "area": "海棠湾",
                "source_id": "src-amap-poi-forest",
            },
        ]
        rc_a, data_a, _o, _e = run_validator(b_area, strict=False)
        self.assertEqual(rc_a, 0, data_a)
        assert data_a is not None
        self.assertIn("route_backtrack", {w["code"] for w in data_a["warnings"]})

        # Contiguous same area A -> A -> B (no coords) -> NO route_backtrack warning
        b_area["daily_plans"][1]["timeline"][1]["area"] = "海棠湾"
        b_area["daily_plans"][1]["timeline"][2]["area"] = "太阳湾"
        rc_a2, data_a2, _o, _e = run_validator(b_area, strict=True)
        self.assertEqual(rc_a2, 0, data_a2)

    def test_lodging_zone_mismatch_city_25km_and_rural_loop_40km(self) -> None:
        # Hotel is at (18.2015, 109.6350). ~30 km west is (18.2015, 109.3500) (~30.1 km)
        b_city = make_clean_v2_bundle()
        b_city["daily_plans"][1]["timeline"][-1]["coords"] = {"lat": 18.2015, "lon": 109.3500}
        rc_c, data_c, _o, _e = run_validator(b_city, strict=False)
        self.assertEqual(rc_c, 0, data_c)
        assert data_c is not None
        self.assertIn("lodging_zone_mismatch", {w["code"] for w in data_c["warnings"]})

        # Rural loop self-drive: 30 km (<= 40 km) -> NO warning; 45 km (> 40 km) -> warning
        b_rural = copy.deepcopy(b_city)
        b_rural["daily_plans"][1]["is_rural_loop"] = True
        rc_r_ok, data_r_ok, _o, _e = run_validator(b_rural, strict=True)
        self.assertEqual(rc_r_ok, 0, data_r_ok)

        # ~45 km west: lon 109.2000 (~46.0 km) -> warning
        b_rural["daily_plans"][1]["timeline"][-1]["coords"] = {"lat": 18.2015, "lon": 109.2000}
        rc_r_warn, data_r_warn, _o, _e = run_validator(b_rural, strict=False)
        self.assertEqual(rc_r_warn, 0, data_r_warn)
        assert data_r_warn is not None
        self.assertIn("lodging_zone_mismatch", {w["code"] for w in data_r_warn["warnings"]})

    def test_high_sightseeing_density_full_low_fatigue_transit_and_redeye_caps(self) -> None:
        # 1. Standard full day: 4 sights OK, 5 sights (>4) -> warning
        b_full = make_clean_v2_bundle()
        b_full["daily_plans"][1]["timeline"] = [
            {"time": "09:00-10:00", "kind": "sightseeing", "activity": "景点1", "area": "A", "source_id": "src-amap-poi-beach"},
            {"time": "10:15-11:15", "kind": "sightseeing", "activity": "景点2", "area": "B", "source_id": "src-amap-poi-forest"},
            {"time": "11:30-12:30", "kind": "meal", "activity": "午餐", "area": "B", "source_id": "src-amap-food-1"},
            {"time": "13:00-14:00", "kind": "sightseeing", "activity": "景点3", "area": "C", "source_id": "src-amap-poi-sunbay"},
            {"time": "14:15-15:15", "kind": "sightseeing", "activity": "景点4", "area": "D", "source_id": "src-amap-poi-beach"},
            {"time": "18:00-19:30", "kind": "meal", "activity": "晚餐", "area": "D", "source_id": "src-amap-food-2"},
        ]
        rc_4, data_4, _o, _e = run_validator(b_full, strict=True)
        self.assertEqual(rc_4, 0, data_4)

        # low_fatigue with 4 sights (>3) -> warning!
        b_lf = copy.deepcopy(b_full)
        b_lf["trip"]["preferences"]["priority"] = "low_fatigue"
        rc_lf, data_lf, _o, _e = run_validator(b_lf, strict=False)
        self.assertEqual(rc_lf, 0, data_lf)
        assert data_lf is not None
        self.assertIn("high_sightseeing_density", {w["code"] for w in data_lf["warnings"]})

        # Elderly/children flag with 4 sights (>3) -> warning!
        b_kids = copy.deepcopy(b_full)
        b_kids["trip"]["preferences"]["has_elderly_or_children"] = True
        rc_k, data_k, _o, _e = run_validator(b_kids, strict=False)
        self.assertEqual(rc_k, 0, data_k)
        assert data_k is not None
        self.assertIn("high_sightseeing_density", {w["code"] for w in data_k["warnings"]})

        # Standard full day with 5 sights (>4) -> warning!
        b_5 = copy.deepcopy(b_full)
        b_5["daily_plans"][1]["timeline"].insert(
            5,
            {"time": "15:30-16:30", "kind": "sightseeing", "activity": "景点5", "area": "E", "source_id": "src-amap-poi-forest"},
        )
        rc_5, data_5, _o, _e = run_validator(b_5, strict=False)
        self.assertEqual(rc_5, 0, data_5)
        assert data_5 is not None
        self.assertIn("high_sightseeing_density", {w["code"] for w in data_5["warnings"]})

        # 2. Transit/arrival day (Day 1) with 3 sights (>2) -> warning
        b_tr = make_clean_v2_bundle()
        b_tr["daily_plans"][0]["timeline"].extend(
            [
                {"time": "20:00-20:30", "kind": "sightseeing", "activity": "夜游景点2", "area": "亚龙湾", "source_id": "src-amap-poi-beach"},
                {"time": "20:30-21:00", "kind": "sightseeing", "activity": "夜游景点3", "area": "亚龙湾", "source_id": "src-amap-poi-sunbay"},
            ]
        )
        rc_tr, data_tr, _o, _e = run_validator(b_tr, strict=False)
        self.assertEqual(rc_tr, 0, data_tr)
        assert data_tr is not None
        self.assertIn("high_sightseeing_density", {w["code"] for w in data_tr["warnings"]})

        # 3. Red-eye arrival day (Day 2) with 2 sights (>1) -> warning
        b_re = _make_redeye_bundle(early_checkin_night=True, direct_early_checkin=True, with_luggage_rest=False)
        b_re["daily_plans"][1]["timeline"].insert(
            6,
            {"time": "15:00-17:00", "kind": "sightseeing", "activity": "红眼落地日第二个景点", "area": "森林公园", "source_id": "src-amap-poi-forest"},
        )
        rc_re, data_re, _o, _e = run_validator(b_re, strict=False)
        self.assertEqual(rc_re, 0, data_re)
        assert data_re is not None
        self.assertIn("high_sightseeing_density", {w["code"] for w in data_re["warnings"]})

    def test_high_and_extreme_driving_fatigue_with_error_escalation(self) -> None:
        # 1. > 360 min and <= 480 min (390 min) -> high_driving_fatigue warning, valid=True
        b_hi = make_clean_v2_bundle()
        b_hi["routes"][1]["duration_min"] = 390
        rc_hi, data_hi, _o, _e = run_validator(b_hi, strict=False)
        self.assertEqual(rc_hi, 0, data_hi)
        assert data_hi is not None
        self.assertIn("high_driving_fatigue", {w["code"] for w in data_hi["warnings"]})
        self.assertNotIn("extreme_driving_fatigue", {w["code"] for w in data_hi["warnings"]})

        # 2. > 480 min (510 min) WITHOUT risk -> escalates to hard ERROR!
        b_ext = make_clean_v2_bundle()
        b_ext["routes"][1]["duration_min"] = 510
        rc_e1, data_e1, _o, _e = run_validator(b_ext, strict=False)
        self.assertNotEqual(rc_e1, 0)
        assert data_e1 is not None
        self.assertFalse(data_e1["valid"])
        self.assertTrue(any("extreme_driving_fatigue" in err for err in data_e1["errors"]), data_e1["errors"])
        self.assertIn("extreme_driving_fatigue", {w["code"] for w in data_e1["warnings"]})

        # 3. > 480 min WITH corresponding risk -> normal PASS with high-severity warning, --strict FAIL
        b_ext["risks"].append(
            {
                "code": "extreme_driving_fatigue",
                "day_index": 2,
                "option_id": "flight_rental",
                "severity": "high",
                "title": "第2天驾驶超时高危疲劳提醒",
                "details": "第2天自驾累计 510 分钟超过 8 小时，建议双驾驶员轮换并每 2 小时服务区休整。",
            }
        )
        rc_e2, data_e2, _o, _e = run_validator(b_ext, strict=False)
        self.assertEqual(rc_e2, 0, data_e2)
        assert data_e2 is not None
        ext_warns = [w for w in data_e2["warnings"] if w["code"] == "extreme_driving_fatigue"]
        self.assertTrue(ext_warns and ext_warns[0]["severity"] == "high", data_e2["warnings"])
        rc_e2s, _d, _o, _e = run_validator(b_ext, strict=True)
        self.assertNotEqual(rc_e2s, 0)

    def test_short_overnight_rest_under_9h_and_late_night_early_start(self) -> None:
        # 1. < 9h gap: Day 1 ends 22:30, Day 2 starts 07:00 (8.5h) -> warning
        b1 = make_clean_v2_bundle()
        b1["daily_plans"][0]["timeline"][-1]["time"] = "21:00-22:30"
        b1["daily_plans"][1]["timeline"][0]["time"] = "07:00-09:00"
        rc1, data1, _o, _e = run_validator(b1, strict=False)
        self.assertEqual(rc1, 0, data1)
        assert data1 is not None
        self.assertIn("short_overnight_rest", {w["code"] for w in data1["warnings"]})

        # 2. > 23:00 end and < 08:00 next start (23:10 -> 07:55) -> warning
        b2 = make_clean_v2_bundle()
        b2["daily_plans"][0]["timeline"][-1]["time"] = "21:30-23:10"
        b2["daily_plans"][1]["timeline"][0]["time"] = "07:55-09:30"
        rc2, data2, _o, _e = run_validator(b2, strict=False)
        self.assertEqual(rc2, 0, data2)
        assert data2 is not None
        self.assertIn("short_overnight_rest", {w["code"] for w in data2["warnings"]})

    def test_food_count_out_of_range_across_full_half_and_pure_redeye_return(self) -> None:
        # 1. Full day (Day 2) with 2 restaurants (< 3) -> warning
        b_low = make_clean_v2_bundle()
        b_low["daily_plans"][1]["food_recommendations"] = b_low["daily_plans"][1]["food_recommendations"][:2]
        rc1, data1, _o, _e = run_validator(b_low, strict=False)
        self.assertEqual(rc1, 0, data1)
        assert data1 is not None
        self.assertIn("food_count_out_of_range", {w["code"] for w in data1["warnings"]})

        # 2. Full day (Day 2) with 6 restaurants (> 5) -> warning
        b_high = make_clean_v2_bundle()
        b_high["daily_plans"][1]["food_recommendations"] = b_high["daily_plans"][1]["food_recommendations"] * 2
        rc2, data2, _o, _e = run_validator(b_high, strict=False)
        self.assertEqual(rc2, 0, data2)
        assert data2 is not None
        self.assertIn("food_count_out_of_range", {w["code"] for w in data2["warnings"]})

        # 3. Half/transit day (Day 1) with 0 restaurants (< 1) -> warning
        b_half0 = make_clean_v2_bundle()
        b_half0["daily_plans"][0]["food_recommendations"] = []
        rc3, data3, _o, _e = run_validator(b_half0, strict=False)
        self.assertEqual(rc3, 0, data3)
        assert data3 is not None
        self.assertIn("food_count_out_of_range", {w["code"] for w in data3["warnings"]})

        # 4. Pure return_home day (0 sights) with 0 restaurants -> allowed (NO warning, --strict PASS)!
        b_pure_ret = make_clean_v2_bundle()
        b_pure_ret["daily_plans"][2]["food_recommendations"] = []
        b_pure_ret["daily_plans"][2]["timeline"] = [
            item
            for item in b_pure_ret["daily_plans"][2]["timeline"]
            if item.get("kind") != "sightseeing"
        ]
        rc4, data4, _o, _e = run_validator(b_pure_ret, strict=True)
        self.assertEqual(rc4, 0, data4)


class TestPrimaryEnergyPoiAndRentalAssumed(unittest.TestCase):
    def test_driving_energy_multisegment_support_and_missing_energy_error(self) -> None:
        # Missing daily_plans[].energy on a driving day -> hard error
        b_no_e = make_clean_v2_bundle()
        b_no_e["daily_plans"][1].pop("energy", None)
        rc1, data1, _o, _e = run_validator(b_no_e)
        self.assertNotEqual(rc1, 0)
        assert data1 is not None
        self.assertTrue(any("energy" in err.lower() for err in data1["errors"]), data1["errors"])

        # Missing primary driving route reference in daily_plans[].driving -> error
        b_no_dr = make_clean_v2_bundle()
        b_no_dr["daily_plans"][1].pop("driving", None)
        rc2, data2, _o, _e = run_validator(b_no_dr)
        self.assertNotEqual(rc2, 0)
        assert data2 is not None
        self.assertTrue(any("driving" in err.lower() or "route-yalong-loop-d2" in err for err in data2["errors"]), data2["errors"])

        # Multi-segment driving {summary, route_ids[], leg_ids[]} with energy.source_ids pointing to Amap route source -> PASS
        b_multi = make_clean_v2_bundle()
        b_multi["routes"].append(
            {
                "id": "route-yalong-part2-d2",
                "mode": "rental_car",
                "origin": {"name_zh": "太阳湾", "jurisdiction": "CN", "timezone": "Asia/Shanghai"},
                "destination": {"name_zh": "亚龙湾度假区", "jurisdiction": "CN", "timezone": "Asia/Shanghai"},
                "travel_regions": ["mainland_china"],
                "distance_km": 20,
                "duration_min": 30,
                "toll_status": "confirmed_zero",
                "toll": {"amount": "0", "currency": "CNY"},
                "source_id": "src-amap-route-d2",
            }
        )
        b_multi["transport_options"][0]["legs"].insert(
            3,
            {
                "id": "leg-fr-drive-d2b",
                "role": "in_destination",
                "mode": "rental_car",
                "origin": {"name_zh": "太阳湾", "jurisdiction": "CN", "timezone": "Asia/Shanghai"},
                "destination": {"name_zh": "亚龙湾度假区", "jurisdiction": "CN", "timezone": "Asia/Shanghai"},
                "travel_regions": ["mainland_china"],
                "route_id": "route-yalong-part2-d2",
                "vehicle_id": "veh-sanya-rental-suv",
                "day_index": 2,
                "date": "2026-10-02",
            },
        )
        b_multi["daily_plans"][1]["leg_ids"] = ["leg-fr-drive-d2", "leg-fr-drive-d2b"]
        b_multi["daily_plans"][1]["driving"] = {
            "summary": "亚龙湾两段自驾环线共 62 km，约 95 分钟。",
            "route_ids": ["route-yalong-loop-d2", "route-yalong-part2-d2"],
            "leg_ids": ["leg-fr-drive-d2", "leg-fr-drive-d2b"],
        }
        b_multi["daily_plans"][1]["energy"] = {
            "conclusion": "两段合计 62 km，无需中途补能。",
            "source_ids": ["src-amap-route-d2"],
        }
        rc_m, data_m, _o, _e = run_validator(b_multi, strict=True)
        self.assertEqual(rc_m, 0, data_m)

    def test_unselected_option_never_requires_energy_poi_or_unavailable_risk(self) -> None:
        b = make_clean_v2_bundle()
        b["vehicles"].append(
            {
                "id": "veh-owned-ev-unselected",
                "ownership": "owned",
                "model": "蔚来ES6",
                "energy_type": "ev",
                "usable_range_km": 400,
                "reserve_ratio": 0.2,
                "charge_consumption_kwh_per_100km": 17.5,
                "charge_price_per_kwh": {"amount": "1.6", "currency": "CNY"},
            }
        )
        b["routes"].extend(
            [
                {
                    "id": "route-unselected-ev-out",
                    "mode": "driving",
                    "origin": b["trip"]["origin"],
                    "destination": b["trip"]["destinations"][0],
                    "travel_regions": ["mainland_china"],
                    "distance_km": 900,
                    "duration_min": 600,
                    "toll_status": "provided",
                    "toll": {"amount": "450", "currency": "CNY"},
                    "source_id": "src-amap-route-d1",
                },
                {
                    "id": "route-unselected-ev-ret",
                    "mode": "driving",
                    "origin": b["trip"]["destinations"][0],
                    "destination": b["trip"]["origin"],
                    "travel_regions": ["mainland_china"],
                    "distance_km": 900,
                    "duration_min": 600,
                    "toll_status": "provided",
                    "toll": {"amount": "450", "currency": "CNY"},
                    "source_id": "src-amap-route-d3",
                },
            ]
        )
        b["transport_options"][2] = {
            "id": "self_drive",
            "name": "全程纯电自驾",
            "template": "self_drive",
            "applicability": "applicable",
            "legs": [
                {
                    "id": "leg-sd-ev-out",
                    "role": "outbound",
                    "mode": "driving",
                    "origin": b["trip"]["origin"],
                    "destination": b["trip"]["destinations"][0],
                    "travel_regions": ["mainland_china"],
                    "route_id": "route-unselected-ev-out",
                    "vehicle_id": "veh-owned-ev-unselected",
                    "day_index": 1,
                },
                {
                    "id": "leg-sd-ev-ret",
                    "role": "return",
                    "mode": "driving",
                    "origin": b["trip"]["destinations"][0],
                    "destination": b["trip"]["origin"],
                    "travel_regions": ["mainland_china"],
                    "route_id": "route-unselected-ev-ret",
                    "vehicle_id": "veh-owned-ev-unselected",
                    "day_index": 3,
                },
            ],
        }
        b["cost_comparison"]["options"][2]["applicability"] = "applicable"
        b["cost_comparison"]["options"][2]["status"] = "complete"
        b["cost_comparison"]["options"][2]["total"] = "4200.00"
        b["risks"] = [r for r in b["risks"] if r.get("option_id") != "self_drive"]
        # Unselected option has 900km EV route with NO energy_pois and NO ev_charging_poi_unavailable risk -> MUST PASS!
        rc, data, _o, _e = run_validator(b, strict=True)
        self.assertEqual(rc, 0, data)

    def test_primary_ice_and_ev_cumulative_mandatory_stop_tiered_degradation(self) -> None:
        # 1. ICE primary cumulative > 440 km (D1=200km, D2=260km -> cumulative 460km)
        b_ice = make_clean_v2_bundle()
        b_ice["routes"][0]["distance_km"] = 200
        b_ice["routes"][1]["distance_km"] = 260
        b_ice["routes"][1]["duration_min"] = 220
        b_ice["daily_plans"][1]["timeline"] = [
            b_ice["daily_plans"][1]["timeline"][0],
            b_ice["daily_plans"][1]["timeline"][1],
            b_ice["daily_plans"][1]["timeline"][2],
            b_ice["daily_plans"][1]["timeline"][4],
        ]  # keep <=2 sights since >=120m driving

        # 1a. Missing POI & missing energy_poi_unavailable risk -> hard error
        rc1, data1, _o, _e = run_validator(b_ice)
        self.assertNotEqual(rc1, 0)
        assert data1 is not None
        self.assertTrue(any("energy_poi_unavailable" in err for err in data1["errors"]), data1["errors"])

        # 1b. Missing POI WITH energy_poi_unavailable risk -> valid=True + energy_poi_degraded warning (medium), --strict fails
        b_ice_deg = copy.deepcopy(b_ice)
        b_ice_deg["risks"].append(
            {
                "code": "energy_poi_unavailable",
                "option_id": "flight_rental",
                "route_id": "route-yalong-loop-d2",
                "severity": "medium",
                "title": "沿途加油站 POI 暂缺",
                "details": "第2天环线沿途加油站 POI 暂未检索到，出发前请核对中石化/中石油站点。",
            }
        )
        rc2, data2, _o, _e = run_validator(b_ice_deg, strict=False)
        self.assertEqual(rc2, 0, data2)
        assert data2 is not None
        deg_warns = [w for w in data2["warnings"] if w["code"] == "energy_poi_degraded"]
        self.assertTrue(deg_warns and deg_warns[0]["severity"] == "medium", data2["warnings"])
        rc2_s, _d, _o, _e = run_validator(b_ice_deg, strict=True)
        self.assertNotEqual(rc2_s, 0)

        # 1c. WITH valid Amap gas_station POI -> PASS (--strict)!
        b_ice_poi = copy.deepcopy(b_ice)
        b_ice_poi["sources"].append(
            {
                "id": "src-amap-gas-d2",
                "provider": "Amap MCP",
                "provider_id": "amap",
                "label": "Amap 加油站 POI：中石化亚龙湾站",
                "retrieved_at": "2026-09-20T09:22:00+08:00",
                "details": "中石化亚龙湾加油站",
            }
        )
        b_ice_poi["energy_pois"] = [
            {
                "name_zh": "中石化亚龙湾加油站",
                "kind": "gas_station",
                "route_id": "route-yalong-loop-d2",
                "leg_id": "leg-fr-drive-d2",
                "km_marker": 230,
                "source_id": "src-amap-gas-d2",
            }
        ]
        b_ice_poi["daily_plans"][1]["energy"]["source_ids"] = ["src-amap-gas-d2"]
        rc3, data3, _o, _e = run_validator(b_ice_poi, strict=True)
        self.assertEqual(rc3, 0, data3)

        # 2. EV primary cumulative > 255 km (conservative SUV EV safe range = 340*0.75 = 255km; D1=150km + D2=150km = 300km)
        b_ev = make_clean_v2_bundle()
        b_ev["vehicles"][0]["energy_type"] = "ev"
        b_ev["vehicles"][0].pop("fuel_price_per_l", None)
        b_ev["vehicles"][0].pop("fuel_price_source_id", None)
        b_ev["vehicles"][0]["charge_price_per_kwh"] = {"amount": "1.6", "currency": "CNY"}
        b_ev["routes"][0]["distance_km"] = 150
        b_ev["routes"][1]["distance_km"] = 150
        b_ev["routes"][1]["duration_min"] = 150
        b_ev["daily_plans"][1]["timeline"] = [
            b_ev["daily_plans"][1]["timeline"][0],
            b_ev["daily_plans"][1]["timeline"][1],
            b_ev["daily_plans"][1]["timeline"][2],
            b_ev["daily_plans"][1]["timeline"][4],
        ]

        # 2a. Missing POI & only ICE risk (energy_poi_unavailable) -> STILL hard error for EV!
        b_ev_wrong_risk = copy.deepcopy(b_ev)
        b_ev_wrong_risk["risks"].append(
            {
                "code": "energy_poi_unavailable",
                "option_id": "flight_rental",
                "route_id": "route-yalong-loop-d2",
                "severity": "medium",
                "title": "错误的燃油风险码",
                "details": "纯电不能仅用燃油风险码替代。",
            }
        )
        rc_ev1, data_ev1, _o, _e = run_validator(b_ev_wrong_risk)
        self.assertNotEqual(rc_ev1, 0)
        assert data_ev1 is not None
        self.assertTrue(any("ev_charging_poi_unavailable" in err for err in data_ev1["errors"]), data_ev1["errors"])

        # 2b. Missing POI WITH ev_charging_poi_unavailable risk -> valid=True + ev_charging_poi_degraded (severity=high)
        b_ev_deg = copy.deepcopy(b_ev)
        b_ev_deg["risks"].append(
            {
                "code": "ev_charging_poi_unavailable",
                "option_id": "flight_rental",
                "route_id": "route-yalong-loop-d2",
                "severity": "high",
                "title": "纯电快充桩 POI 暂缺",
                "details": "第2天环线快充站暂缺，需提前核对国标快充接口及充电 App。",
            }
        )
        rc_ev2, data_ev2, _o, _e = run_validator(b_ev_deg, strict=False)
        self.assertEqual(rc_ev2, 0, data_ev2)
        assert data_ev2 is not None
        ev_warns = [w for w in data_ev2["warnings"] if w["code"] == "ev_charging_poi_degraded"]
        self.assertTrue(ev_warns and ev_warns[0]["severity"] == "high", data_ev2["warnings"])
        rc_ev2s, _d, _o, _e = run_validator(b_ev_deg, strict=True)
        self.assertNotEqual(rc_ev2s, 0)

        # 2c. EV overnight_charging_confirmed: true resets cumulative km overnight -> zero stops, --strict PASS!
        b_ev_overnight = copy.deepcopy(b_ev)
        b_ev_overnight["hotels"][0]["overnight_charging_confirmed"] = True
        rc_ev3, data_ev3, _o, _e = run_validator(b_ev_overnight, strict=True)
        self.assertEqual(rc_ev3, 0, data_ev3)

    def test_rental_conservative_default_requires_rental_vehicle_assumed_risk_and_owned_guard(self) -> None:
        # 1. Rental using conservative default WITHOUT rental_vehicle_assumed -> hard error
        b1 = make_clean_v2_bundle()
        b1["risks"] = [r for r in b1["risks"] if r.get("code") != "rental_vehicle_assumed"]
        rc1, data1, _o, _e = run_validator(b1)
        self.assertNotEqual(rc1, 0)
        assert data1 is not None
        self.assertTrue(any("rental_vehicle_assumed" in err for err in data1["errors"]), data1["errors"])

        # 2. Rental with explicit physical specs does NOT require rental_vehicle_assumed -> PASS (--strict)
        b2 = copy.deepcopy(b1)
        b2["vehicles"][0]["usable_range_km"] = 580
        b2["vehicles"][0]["reserve_ratio"] = 0.2
        b2["vehicles"][0]["fuel_consumption_l_per_100km"] = 8.5
        rc2, data2, _o, _e = run_validator(b2, strict=True)
        self.assertEqual(rc2, 0, data2)

        # 3. Owned vehicle missing usable_range_km on an applicable option -> hard error
        b3 = make_clean_v2_bundle()
        b3["vehicles"].append(
            {
                "id": "veh-owned-incomplete",
                "ownership": "owned",
                "energy_type": "gasoline",
                "fuel_price_per_l": {"amount": "7.8", "currency": "CNY"},
            }
        )
        b3["routes"].append(
            {
                "id": "route-owned-test",
                "mode": "driving",
                "origin": b3["trip"]["origin"],
                "destination": b3["trip"]["destinations"][0],
                "travel_regions": ["mainland_china"],
                "distance_km": 200,
                "duration_min": 150,
                "toll_status": "provided",
                "toll": {"amount": "80", "currency": "CNY"},
                "source_id": "src-amap-route-d1",
            }
        )
        b3["transport_options"][2] = {
            "id": "self_drive",
            "name": "自驾",
            "template": "self_drive",
            "applicability": "applicable",
            "legs": [
                {
                    "id": "leg-o1",
                    "role": "outbound",
                    "mode": "driving",
                    "origin": b3["trip"]["origin"],
                    "destination": b3["trip"]["destinations"][0],
                    "travel_regions": ["mainland_china"],
                    "route_id": "route-owned-test",
                    "vehicle_id": "veh-owned-incomplete",
                },
                {
                    "id": "leg-o2",
                    "role": "return",
                    "mode": "driving",
                    "origin": b3["trip"]["destinations"][0],
                    "destination": b3["trip"]["origin"],
                    "travel_regions": ["mainland_china"],
                    "route_id": "route-owned-test",
                    "vehicle_id": "veh-owned-incomplete",
                },
            ],
        }
        b3["cost_comparison"]["options"][2]["applicability"] = "applicable"
        b3["cost_comparison"]["options"][2]["status"] = "complete"
        rc3, data3, _o, _e = run_validator(b3)
        self.assertNotEqual(rc3, 0)
        assert data3 is not None
        self.assertTrue(any("veh-owned-incomplete" in err or "usable_range_km" in err for err in data3["errors"]), data3["errors"])


class TestProviderRegistryWeatherAndFareRules(unittest.TestCase):
    def test_blacklisted_retired_and_disallowed_providers_are_hard_blocked(self) -> None:
        banned_samples = [
            "amadeus_self_service",
            "v6.db.transport.rest",
            "@modelcontextprotocol/server-google-maps",
            "passport_index_dataset",
            "fast_flights",
            "fli",
            "flightticketmcp",
            "osmf_nominatim",
            "osrm_demo",
        ]
        for prov in banned_samples:
            with self.subTest(provider=prov):
                b = make_clean_v2_bundle()
                b["sources"].append(
                    {
                        "id": "src-banned-test",
                        "provider": prov,
                        "label": f"Banned source {prov}",
                        "retrieved_at": "2026-09-20T09:30:00+08:00",
                        "details": "Should be hard-blocked by PROVIDER_REGISTRY",
                    }
                )
                rc, data, _o, _e = run_validator(b)
                self.assertNotEqual(rc, 0, f"blacklisted provider {prov!r} must fail")
                assert data is not None
                self.assertTrue(any("blacklisted" in err.lower() for err in data["errors"]), data["errors"])

    def test_mainland_region_capability_provider_gates_for_maps_rail_flight_hotel_and_tolls(self) -> None:
        # 1. Mainland driving route pointing to overseas-only TomTom -> error
        b_map = make_clean_v2_bundle()
        b_map["sources"][0]["provider"] = "TomTom Maps MCP"
        b_map["sources"][0]["provider_id"] = "tomtom_maps"
        b_map["sources"][0]["attribution"] = "© TomTom"
        rc1, data1, _o, _e = run_validator(b_map)
        self.assertNotEqual(rc1, 0)
        assert data1 is not None
        self.assertTrue(any("tomtom_maps" in err or "mainland_china" in err for err in data1["errors"]), data1["errors"])

        # 2. Mainland flight ticket pointing to 12306 (wrong capability) -> error
        b_fl = make_clean_v2_bundle()
        b_fl["sources"][3]["provider"] = "12306 MCP"
        b_fl["sources"][3]["provider_id"] = "12306"
        rc2, data2, _o, _e = run_validator(b_fl)
        self.assertNotEqual(rc2, 0)
        assert data2 is not None
        self.assertTrue(any("flight" in err.lower() or "12306" in err for err in data2["errors"]), data2["errors"])

        # 3. Mainland rail ticket pointing to Amap (wrong capability) -> error
        b_rl = make_clean_v2_bundle()
        b_rl["tickets"][0]["transport_type"] = "rail"
        b_rl["tickets"][0]["source_id"] = "src-amap-route-d1"
        b_rl["transport_options"][0]["template"] = "air_rail_mix"
        b_rl["transport_options"][0]["legs"][0]["mode"] = "rail"
        b_rl["transport_options"][1]["template"] = "air_rail_mix"
        b_rl["transport_options"][1]["legs"][0]["mode"] = "rail"
        b_rl["trip"]["preferences"]["compare_modes"] = ["air_rail_mix", "self_drive"]
        rc3, data3, _o, _e = run_validator(b_rl)
        self.assertNotEqual(rc3, 0)
        assert data3 is not None
        self.assertTrue(any("rail" in err.lower() and "amap" in err.lower() for err in data3["errors"]), data3["errors"])

        # 4. Mainland hotel missing poi_source_id -> error
        b_ht = make_clean_v2_bundle()
        b_ht["hotels"][0].pop("poi_source_id", None)
        rc4, data4, _o, _e = run_validator(b_ht)
        self.assertNotEqual(rc4, 0)
        assert data4 is not None
        self.assertTrue(any("poi_source_id" in err for err in data4["errors"]), data4["errors"])

        # 5. Driving route toll=0 with toll_status=provided contradicting missing-toll source details -> error
        b_toll = make_clean_v2_bundle()
        b_toll["routes"][0]["toll_status"] = "provided"
        b_toll["routes"][0]["toll"] = {"amount": "0", "currency": "CNY"}
        b_toll["sources"][0]["details"] = "38 km, 50 min; Amap response did not include toll"
        rc5, data5, _o, _e = run_validator(b_toll)
        self.assertNotEqual(rc5, 0)
        assert data5 is not None
        self.assertTrue(any("toll" in err.lower() for err in data5["errors"]), data5["errors"])

    def test_weather_forecast_date_historical_climate_and_legal_attribution_warning(self) -> None:
        # 1. weather.forecast_date != day.date -> error
        b_date = make_clean_v2_bundle()
        b_date["daily_plans"][1]["weather"]["forecast_date"] = "2026-10-01"
        rc1, data1, _o, _e = run_validator(b_date)
        self.assertNotEqual(rc1, 0)
        assert data1 is not None
        self.assertTrue(any("forecast_date" in err for err in data1["errors"]), data1["errors"])

        # 2. exact weather whose source does not cover day.date -> error ("does not cover")
        b_cov = make_clean_v2_bundle()
        for src in b_cov["sources"]:
            if src["id"] == "src-openmeteo-sanya":
                src["covered_dates"] = ["2026-10-01", "2026-10-02"]
        rc2, data2, _o, _e = run_validator(b_cov)
        self.assertNotEqual(rc2, 0)
        assert data2 is not None
        self.assertTrue(any("does not cover" in err for err in data2["errors"]), data2["errors"])

        # 3. historical_climate with Open-Meteo + non-forecast disclaimer + CC BY 4.0 attribution -> PASS (--strict)!
        b_hc = make_clean_v2_bundle()
        for src in b_hc["sources"]:
            if src["id"] == "src-openmeteo-sanya":
                src["coverage_status"] = "historical_climate"
                src["label"] = "Open-Meteo ERA5 历史同期气候：三亚"
                src["details"] = "历史同期气候参考，非实时预报（2021-2025年ERA5）；Weather data by Open-Meteo.com (CC BY 4.0)"
        for day in b_hc["daily_plans"]:
            day["weather"]["coverage_status"] = "historical_climate"
            day["weather"]["disclaimer"] = "历史同期气候参考，非实时预报"
            day["weather"]["summary"] = "历史同期气候参考，非实时预报（2021-2025年ERA5）：常见多云，历年均温 25-31°C"
        rc3, data3, _o, _e = run_validator(b_hc, strict=True)
        self.assertEqual(rc3, 0, data3)

        # 4. historical_climate backed by Amap (lacks weather_climate capability) -> error
        b_hc_bad = copy.deepcopy(b_hc)
        for src in b_hc_bad["sources"]:
            if src["id"] == "src-openmeteo-sanya":
                src["provider"] = "Amap MCP"
                src["provider_id"] = "amap"
        rc4, data4, _o, _e = run_validator(b_hc_bad)
        self.assertNotEqual(rc4, 0)
        assert data4 is not None
        self.assertTrue(any("historical_climate" in err or "weather_climate" in err for err in data4["errors"]), data4["errors"])

        # 5. Missing required legal attribution on Open-Meteo source -> warning missing_attribution (--strict fails)
        b_attr = make_clean_v2_bundle()
        for src in b_attr["sources"]:
            if src["id"] == "src-openmeteo-sanya":
                src.pop("attribution", None)
                src["details"] = "覆盖 2026-10-01 至 2026-10-03 精确预报"
        rc5, data5, _o, _e = run_validator(b_attr, strict=False)
        self.assertEqual(rc5, 0, data5)
        assert data5 is not None
        self.assertIn("missing_attribution", {w["code"] for w in data5["warnings"]})
        rc5_s, _d, _o, _e = run_validator(b_attr, strict=True)
        self.assertNotEqual(rc5_s, 0)

        # 6. Placeholder attribution string like "x" on Open-Meteo source MUST STILL trigger missing_attribution (H4)
        b_attr_fake = make_clean_v2_bundle()
        for src in b_attr_fake["sources"]:
            if src["id"] == "src-openmeteo-sanya":
                src["attribution"] = "x"
        rc6, data6, _o, _e = run_validator(b_attr_fake, strict=False)
        self.assertEqual(rc6, 0, data6)
        assert data6 is not None
        self.assertIn("missing_attribution", {w["code"] for w in data6["warnings"]})
        rc6_s, _d, _o, _e = run_validator(b_attr_fake, strict=True)
        self.assertNotEqual(rc6_s, 0)

        # 7. Cross-border trip (["mainland_china", "overseas"]): overseas hotel omitting jurisdiction
        #    MUST NOT falsely default to mainland_china and demand Amap poi_source_id (Spec C9)
        b_cb = make_clean_v2_bundle()
        tokyo = {"name_zh": "东京", "local_name": "Tokyo", "jurisdiction": "JP", "timezone": "Asia/Tokyo"}
        b_cb["trip"]["destinations"] = [tokyo]
        b_cb["trip"]["destination"] = "东京"
        b_cb["trip"]["travel_regions"] = ["mainland_china", "overseas"]
        b_cb["trip"]["border_crossing"] = {
            "type": "international",
            "from_jurisdiction": "CN",
            "to_jurisdiction": "JP",
            "override_reason": None,
        }
        for d in b_cb["daily_plans"]:
            d["base_place"] = tokyo
        b_cb["hotels"][0]["city"] = "东京"
        b_cb["hotels"][0]["name"] = "新宿王子大饭店"
        b_cb["hotels"][0].pop("jurisdiction", None)
        b_cb["hotels"][0].pop("poi_source_id", None)
        _rc_cb, data_cb, _o, _e = run_validator(b_cb, strict=False)
        assert data_cb is not None
        self.assertFalse(
            any("Mainland China lodging POI" in err for err in data_cb["errors"]),
            data_cb["errors"],
        )

    def test_generalized_mainland_1to4d_and_5to16d_weather_degradation_trails(self) -> None:
        # 1. Mainland 1-4d (retrieved_at 2026-09-29, forecast 2026-10-01 -> day 3 of 4-day window):
        #    Requires failed amap + failed (open_meteo or wttr) AND weather_web_fallback risk
        b_short = make_clean_v2_bundle()
        b_short["sources"].append(
            {
                "id": "src-web-weather-d1",
                "provider": "Web fallback",
                "provider_id": "web_fallback",
                "label": "网页兜底天气：三亚 2026-10-01",
                "retrieved_at": "2026-09-29T09:00:00+08:00",
                "details": "Amap 与 Open-Meteo 均不可用后的网页兜底天气",
            }
        )
        b_short["daily_plans"][0]["weather"] = {
            "forecast_date": "2026-10-01",
            "coverage_status": "fallback_unavailable",
            "summary": "多云，25-31°C（网页兜底参考）",
            "source_id": "src-web-weather-d1",
        }
        b_short["weather_attempts"] = [
            {"provider": "Amap MCP", "date": "2026-10-01", "status": "timeout"},
            {"provider": "Open-Meteo", "date": "2026-10-01", "status": "network_error"},
        ]
        b_short["risks"].append(
            {
                "code": "weather_web_fallback",
                "date": "2026-10-01",
                "severity": "medium",
                "title": "第1天天气降级为网页兜底",
                "details": "1-4天窗口内 Amap 与 Open-Meteo 查询均失败，已降级为网页兜底天气。",
            }
        )
        rc1, data1, _o, _e = run_validator(b_short, strict=True)
        self.assertEqual(rc1, 0, data1)

        # Missing Amap failure attempt on 1-4d -> error!
        b_short_no_amap = copy.deepcopy(b_short)
        b_short_no_amap["weather_attempts"] = [
            {"provider": "Open-Meteo", "date": "2026-10-01", "status": "network_error"},
        ]
        rc2, data2, _o, _e = run_validator(b_short_no_amap)
        self.assertNotEqual(rc2, 0)
        assert data2 is not None
        self.assertTrue(any("amap" in err.lower() and "weather_attempts" in err for err in data2["errors"]), data2["errors"])

        # 2. Mainland 5-16d (retrieved_at 2026-09-20, forecast 2026-10-01 -> day 12 of 16-day window):
        #    Requires ONLY failed open_meteo (NO amap/wttr required!) + weather_web_fallback risk
        b_mid = make_clean_v2_bundle()
        b_mid["sources"].append(
            {
                "id": "src-web-weather-mid",
                "provider": "Web fallback",
                "provider_id": "web_fallback",
                "label": "网页兜底天气：三亚 2026-10-01",
                "retrieved_at": "2026-09-20T09:00:00+08:00",
                "details": "5-16天窗口 Open-Meteo 失败后的网页兜底",
            }
        )
        b_mid["daily_plans"][0]["weather"] = {
            "forecast_date": "2026-10-01",
            "coverage_status": "fallback_unavailable",
            "summary": "多云，25-31°C（网页兜底参考）",
            "source_id": "src-web-weather-mid",
        }
        b_mid["weather_attempts"] = [
            {"provider": "Open-Meteo", "date": "2026-10-01", "status": "network_error"},
        ]
        b_mid["risks"].append(
            {
                "code": "weather_web_fallback",
                "date": "2026-10-01",
                "severity": "medium",
                "title": "第1天长窗口天气降级",
                "details": "5-16天预报窗口 Open-Meteo 查询失败，已降级为网页兜底参考。",
            }
        )
        rc3, data3, _o, _e = run_validator(b_mid, strict=True)
        self.assertEqual(rc3, 0, data3)

        # Missing Open-Meteo failure attempt on 5-16d -> error!
        b_mid_missing = copy.deepcopy(b_mid)
        b_mid_missing["weather_attempts"] = []
        rc4, data4, _o, _e = run_validator(b_mid_missing)
        self.assertNotEqual(rc4, 0)
        assert data4 is not None
        self.assertTrue(any("open_meteo" in err.lower() or "open-meteo" in err.lower() for err in data4["errors"]), data4["errors"])

    def test_flight_unverified_refund_change_policy_emits_warning_without_risk(self) -> None:
        # 1. unverified without unverified_fare_rules risk -> warning, --strict fails
        b1 = make_clean_v2_bundle()
        b1["tickets"][0]["flight_details"]["refund_change_policy"] = {
            "status": "unverified",
            "summary": "退改规则未核验",
        }
        rc1, data1, _o, _e = run_validator(b1, strict=False)
        self.assertEqual(rc1, 0, data1)
        assert data1 is not None
        self.assertIn("unverified_fare_rules", {w["code"] for w in data1["warnings"]})
        rc1_s, _d, _o, _e = run_validator(b1, strict=True)
        self.assertNotEqual(rc1_s, 0)

        # 2. WITH unverified_fare_rules risk -> zero warning (--strict PASS)!
        b2 = copy.deepcopy(b1)
        b2["risks"].append(
            {
                "code": "unverified_fare_rules",
                "ticket_id": "ticket-pek-syx-out",
                "severity": "medium",
                "title": "去程机票退改签规则未核验",
                "details": "下单前须在航司官网或出票平台复核 CA1353 退改手续费规则。",
            }
        )
        rc2, data2, _o, _e = run_validator(b2, strict=True)
        self.assertEqual(rc2, 0, data2)

    def test_duplicate_and_missing_id_tickets_and_pool_anomalies_are_never_skipped(self) -> None:
        import validate_trip_bundle

        # 1. Duplicate-ID ticket carrying bad timestamp, blacklisted provider, and missing source_id must fail
        b_dup = make_clean_v2_bundle()
        first_id = b_dup["tickets"][0]["id"]
        b_dup["tickets"].append(
            {
                "id": first_id,
                "transport_type": "flight",
                "provider": "amadeus_self_service",
                "depart_at": "not-a-timestamp",
                "arrive_at": "also-bad",
                # intentionally omits source_id
            }
        )
        res_dup = validate_trip_bundle.evaluate_bundle(b_dup)
        self.assertFalse(res_dup.valid, "duplicate-ID ticket with errors must fail validation")
        joined_dup = "\n".join(res_dup.errors)
        self.assertIn("duplicate", joined_dup.lower())
        self.assertIn("depart_at", joined_dup)
        self.assertIn("blacklisted", joined_dup.lower())
        self.assertIn("source_id is required", joined_dup)

        # 2. Duplicate-ID pure-overseas rail ticket claiming 12306 must be blocked
        b_dup_12306 = make_clean_v2_bundle()
        b_dup_12306["tickets"].append(
            {
                "id": first_id,
                "transport_type": "rail",
                "provider": "12306",
                "origin_hub": {"name_zh": "巴黎", "jurisdiction": "FR", "timezone": "Europe/Paris"},
                "destination_hub": {"name_zh": "里昂", "jurisdiction": "FR", "timezone": "Europe/Paris"},
                "depart_at": "2026-10-01T10:00:00+02:00",
                "arrive_at": "2026-10-01T12:00:00+02:00",
                "source_id": b_dup_12306["sources"][0]["id"],
            }
        )
        res_12306 = validate_trip_bundle.evaluate_bundle(b_dup_12306)
        self.assertFalse(res_12306.valid)
        self.assertTrue(any("12306" in err for err in res_12306.errors), res_12306.errors)

        # 3. Missing-ID ticket with bad timestamp & blacklisted provider must still be validated
        b_noid = make_clean_v2_bundle()
        b_noid["tickets"].append(
            {
                "transport_type": "flight",
                "provider": "amadeus_self_service",
                "depart_at": "2026-10-01T10:00:00+08:00",
                "arrive_at": "2026-10-01T09:00:00+08:00",
            }
        )
        res_noid = validate_trip_bundle.evaluate_bundle(b_noid)
        self.assertFalse(res_noid.valid)
        joined_noid = "\n".join(res_noid.errors)
        self.assertIn("blacklisted", joined_noid.lower())
        self.assertIn("arrive_at must be after depart_at", joined_noid)
        self.assertIn("missing", joined_noid.lower())

        # 4. Non-string leg.id (e.g. int 456) must be rejected via PoolAnomaly
        b_int_leg = make_clean_v2_bundle()
        b_int_leg["transport_options"][0]["legs"][0]["id"] = 456
        res_int_leg = validate_trip_bundle.evaluate_bundle(b_int_leg)
        self.assertFalse(res_int_leg.valid)
        self.assertTrue(
            any("must be a string" in err and "legs" in err for err in res_int_leg.errors),
            res_int_leg.errors,
        )


if __name__ == "__main__":
    unittest.main()
