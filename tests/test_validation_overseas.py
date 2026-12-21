"""TDD validation & mutation tests for M2 overseas and cross-border guardrails (#29)."""

from __future__ import annotations

import copy
import unittest
from typing import Any

import validate_trip_bundle as validator_cli

MILESTONE = "m2"


def run_validator(
    bundle: dict[str, Any],
    *,
    strict: bool = False,
) -> tuple[int, dict[str, Any], str, str]:
    """Run validate_trip_bundle.evaluate_bundle() directly in-process."""
    result = validator_cli.evaluate_bundle(bundle, strict=strict)
    return (0 if result.valid else 1), result.to_dict(), "", ""


def make_clean_hmt_bundle() -> dict[str, Any]:
    """Clean Mainland-HMT cross-border bundle (Shenzhen -> Hong Kong + Macao, 3 days).

    Designed to pass `validate_trip_bundle.py --strict` with 0 errors and 0 warnings.
    """
    sz = {"name_zh": "深圳", "local_name": "Shenzhen", "jurisdiction": "CN", "timezone": "Asia/Shanghai"}
    hk = {"name_zh": "香港", "local_name": "Hong Kong", "jurisdiction": "HK", "timezone": "Asia/Hong_Kong"}
    mo = {"name_zh": "澳门", "local_name": "Macao", "jurisdiction": "MO", "timezone": "Asia/Macau"}
    sz_north = {
        "name_zh": "深圳北站",
        "local_name": "Shenzhenbei Station",
        "jurisdiction": "CN",
        "timezone": "Asia/Shanghai",
    }
    hk_wk = {
        "name_zh": "香港西九龙站",
        "local_name": "Hong Kong West Kowloon Station",
        "jurisdiction": "HK",
        "timezone": "Asia/Hong_Kong",
    }
    return {
        "schema_version": "trip_bundle.v2",
        "generated_at": "2026-10-01T08:00:00+08:00",
        "trip": {
            "title": "深圳至香港澳门3日跨境高铁双城游",
            "origin": sz,
            "destinations": [hk, mo],
            "destination": "香港、澳门",
            "start_date": "2026-10-10",
            "end_date": "2026-10-12",
            "days": 3,
            "travelers": 2,
            "rooms": 1,
            "currency": "CNY",
            "travel_regions": ["mainland_china", "overseas"],
            "border_crossing": {
                "type": "mainland_hmt",
                "from_jurisdiction": "CN",
                "to_jurisdiction": "HK",
                "override_reason": None,
            },
            "traveler_documents": {
                "passport_jurisdictions": ["CN"],
                "driver_license_jurisdictions": ["CN"],
            },
            "preferences": {
                "budget_tier": "comfort",
                "priority": "balanced",
                "compare_modes": ["hsr", "custom"],
            },
        },
        "fx_rates": [
            {
                "base": "HKD",
                "quote": "CNY",
                "rate": "0.9200",
                "rate_date": "2026-10-01",
                "rate_type": "reference_mid",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "source_id": "src-fx-frankfurter",
                "disclaimer": "参考中间汇率，非发卡行实时清算价。",
            },
            {
                "base": "MOP",
                "quote": "CNY",
                "rate": "0.8930",
                "rate_date": "2026-10-01",
                "rate_type": "reference_mid",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "source_id": "src-fx-frankfurter",
                "disclaimer": "参考中间汇率，非发卡行实时清算价。",
            },
        ],
        "routes": [
            {
                "id": "route-hk-walk-central",
                "mode": "walking",
                "origin": hk,
                "destination": hk,
                "travel_regions": ["overseas"],
                "distance_km": 2.4,
                "duration_min": 32,
                "source_id": "src-tomtom-hk",
            },
            {
                "id": "route-hk-mtr-local",
                "mode": "public_transit",
                "origin": hk_wk,
                "destination": hk,
                "travel_regions": ["overseas"],
                "distance_km": 6.5,
                "duration_min": 20,
                "fare": {"amount": "12", "currency": "HKD"},
                "source_id": "src-hkmtr-local",
            },
        ],
        "tickets": [
            {
                "id": "tkt-sz-hk-out",
                "transport_type": "rail",
                "provider": "12306 MCP",
                "carrier": "China Railway / MTR",
                "service_no": "G5607",
                "origin_hub": sz_north,
                "destination_hub": hk_wk,
                "depart_at": "2026-10-10T09:00:00+08:00",
                "arrive_at": "2026-10-10T09:18:00+08:00",
                "duration_min": 18,
                "fare_status": "live_exact",
                "fare": {"amount": "75", "currency": "CNY"},
                "taxes_included": True,
                "count": 2,
                "cabin_or_class": "second",
                "source_id": "src-12306-hmt",
            },
            {
                "id": "tkt-hk-mo-ferry",
                "transport_type": "ferry",
                "provider": "Official Government / Carrier Portal",
                "carrier": "TurboJET",
                "service_no": "TJ-1030",
                "origin_hub": hk,
                "destination_hub": mo,
                "depart_at": "2026-10-11T10:30:00+08:00",
                "arrive_at": "2026-10-11T11:30:00+08:00",
                "duration_min": 60,
                "fare_status": "exact",
                "fare": {"amount": "175", "currency": "HKD"},
                "taxes_included": True,
                "count": 2,
                "source_id": "src-official-ferry",
            },
            {
                "id": "tkt-hk-sz-ret",
                "transport_type": "rail",
                "provider": "12306 MCP",
                "carrier": "China Railway / MTR",
                "service_no": "G5612",
                "origin_hub": hk_wk,
                "destination_hub": sz_north,
                "depart_at": "2026-10-12T17:00:00+08:00",
                "arrive_at": "2026-10-12T17:18:00+08:00",
                "duration_min": 18,
                "fare_status": "live_exact",
                "fare": {"amount": "75", "currency": "CNY"},
                "taxes_included": True,
                "count": 2,
                "cabin_or_class": "second",
                "source_id": "src-12306-hmt",
            },
        ],
        "vehicles": [],
        "hotels": [
            {
                "id": "hotel-hk-tsimshatsui",
                "city": "香港",
                "jurisdiction": "HK",
                "name": "尖沙咀海景酒店",
                "local_name": "Tsim Sha Tsui Harbour Hotel",
                "address": "香港九龙尖沙咀弥敦道",
                "check_in": "2026-10-10",
                "check_out": "2026-10-11",
                "nights": 1,
                "rooms": 1,
                "nightly_rate": {"amount": "1200", "currency": "HKD"},
                "coords": {"lat": 22.297, "lon": 114.172},
                "source_id": "src-tripcom-hk-hotel",
                "poi_source_id": "src-tomtom-hk",
            },
            {
                "id": "hotel-mo-cotai",
                "city": "澳门",
                "jurisdiction": "MO",
                "name": "路氹城度假酒店",
                "local_name": "Cotai Resort Hotel",
                "address": "澳门路氹连贯公路",
                "check_in": "2026-10-11",
                "check_out": "2026-10-12",
                "nights": 1,
                "rooms": 1,
                "nightly_rate": {"amount": "1100", "currency": "MOP"},
                "coords": {"lat": 22.148, "lon": 113.560},
                "source_id": "src-tripcom-mo-hotel",
                "poi_source_id": "src-tomtom-mo",
            },
        ],
        "transport_options": [
            {
                "id": "opt-hsr-ferry",
                "name": "高铁+港澳喷射飞航",
                "template": "hsr",
                "applicability": "applicable",
                "legs": [
                    {
                        "id": "leg-out-hsr",
                        "role": "outbound",
                        "mode": "rail",
                        "origin": sz_north,
                        "destination": hk_wk,
                        "border_crossing": {
                            "type": "mainland_hmt",
                            "from_jurisdiction": "CN",
                            "to_jurisdiction": "HK",
                        },
                        "ticket_id": "tkt-sz-hk-out",
                        "day_index": 1,
                    },
                    {
                        "id": "leg-hk-local",
                        "role": "in_destination",
                        "mode": "public_transit",
                        "origin": hk_wk,
                        "destination": hk,
                        "border_crossing": {"type": "none", "from_jurisdiction": "HK", "to_jurisdiction": "HK"},
                        "route_id": "route-hk-mtr-local",
                        "day_index": 1,
                    },
                    {
                        "id": "leg-hk-mo-ferry",
                        "role": "intercity",
                        "mode": "ferry",
                        "origin": hk,
                        "destination": mo,
                        "border_crossing": {
                            "type": "international",
                            "from_jurisdiction": "HK",
                            "to_jurisdiction": "MO",
                        },
                        "ticket_id": "tkt-hk-mo-ferry",
                        "day_index": 2,
                    },
                    {
                        "id": "leg-ret-hsr",
                        "role": "return",
                        "mode": "rail",
                        "origin": hk_wk,
                        "destination": sz_north,
                        "border_crossing": {
                            "type": "mainland_hmt",
                            "from_jurisdiction": "HK",
                            "to_jurisdiction": "CN",
                        },
                        "ticket_id": "tkt-hk-sz-ret",
                        "day_index": 3,
                    },
                ],
            },
            {
                "id": "opt-custom-ferry-only",
                "name": "纯跨境巴士与轮渡方案",
                "template": "custom",
                "applicability": "not_applicable",
                "not_applicable_reason": "本方案仅作为对照，高铁西九龙一地两检耗时更短且班次更稳。",
                "legs": [],
            },
        ],
        "daily_plan_option_id": "opt-hsr-ferry",
        "cost_comparison": {
            "schema_version": "cost_comparison.v2",
            "settlement_currency": "CNY",
            "recommended_option_id": "opt-hsr-ferry",
            "recommendation_status": "recommended",
            "options": [
                {
                    "option_id": "opt-hsr-ferry",
                    "status": "complete",
                    "total_settlement": "2750.00",
                    "components": {"tickets": "622.00", "lodging": "2086.30", "local_transit": "41.70"},
                },
                {
                    "option_id": "opt-custom-ferry-only",
                    "status": "not_applicable",
                    "not_applicable_reason": "本方案仅作为对照，高铁西九龙一地两检耗时更短且班次更稳。",
                },
            ],
        },
        "travel_prep": {
            "disclaimer": "以上入境、签注与口岸规则仅供参考，出发前请务必向目的地官方出入境网站、中国领事服务网及承运航司/铁路承运方复核最新政策。",
            "entry_advisories": [
                {
                    "title": "香港特别行政区入境签注核验",
                    "jurisdictions": ["HK"],
                    "scope": "hmt_crossing",
                    "passport_basis": "CN",
                    "policy_summary": "内地居民赴港须持有效往来港澳通行证及有效赴港签注（一地两检于西九龙站办理出入境）。",
                    "verification_status": "official_source_checked",
                    "official_portal_url": "https://www.immd.gov.hk/hks/services/visas/visit-transit/visit-visa-entry-permit.html",
                    "source_id": "src-official-immd-hk",
                    "recheck_before_departure": True,
                },
                {
                    "title": "澳门特别行政区入境签注核验",
                    "jurisdictions": ["MO"],
                    "scope": "hmt_crossing",
                    "passport_basis": "CN",
                    "policy_summary": "内地居民赴澳须持有效往来港澳通行证及有效赴澳签注，港澳间往返注意签注次数是否足够。",
                    "verification_status": "official_source_checked",
                    "official_portal_url": "https://www.gov.mo/zh-hant/services/ps-1474/",
                    "source_id": "src-official-gov-mo",
                    "recheck_before_departure": True,
                },
            ],
            "practical_essentials": {
                "payments": "香港使用 HKD（八达通/Visa/Mastercard/AlipayHK），澳门使用 MOP（支持 HKD 1:1 流通、MPay/支付宝）。",
                "connectivity": "开通内地运营商港澳漫游流量包或购买港澳双地 eSIM。",
                "power_and_plugs": "港澳均为英标 Type G 三脚扁插，电压 220V/50Hz，须备英标转换插头。",
                "emergency_and_local_rules": "港澳报警与急救电话均为 999；室内公共场所全面禁烟，地铁车厢禁饮食。",
                "source_id": "src-bundled-essentials",
            },
        },
        "daily_plans": [
            {
                "day_index": 1,
                "date": "2026-10-10",
                "timezone": "Asia/Hong_Kong",
                "base_place": hk,
                "leg_ids": ["leg-out-hsr", "leg-hk-local"],
                "weather": {
                    "forecast_date": "2026-10-10",
                    "coverage_status": "exact",
                    "summary": "多云，23-28°C",
                    "source_id": "src-openmeteo-hkmo",
                },
                "lodging": {
                    "type": "hotel",
                    "hotel_id": "hotel-hk-tsimshatsui",
                    "name": "尖沙咀海景酒店",
                    "coords": {"lat": 22.297, "lon": 114.172},
                    "source_id": "src-tripcom-hk-hotel",
                },
                "timeline": [
                    {
                        "time": "08:00-09:00",
                        "kind": "buffer",
                        "leg_id": "leg-out-hsr",
                        "activity": "深圳北站进站安检候车（跨境高铁）",
                        "source_id": "src-12306-hmt",
                    },
                    {
                        "time": "09:00-09:18",
                        "kind": "transport",
                        "leg_id": "leg-out-hsr",
                        "ticket_id": "tkt-sz-hk-out",
                        "activity": "高铁 G5607 深圳北 -> 香港西九龙",
                        "source_id": "src-12306-hmt",
                    },
                    {
                        "time": "09:18-09:50",
                        "kind": "buffer",
                        "leg_id": "leg-out-hsr",
                        "activity": "香港西九龙站一地两检通关出站",
                        "source_id": "src-12306-hmt",
                    },
                    {
                        "time": "10:10-10:30",
                        "kind": "transport",
                        "leg_id": "leg-hk-local",
                        "activity": "港铁前往尖沙咀酒店寄存行李",
                        "source_id": "src-hkmtr-local",
                    },
                    {
                        "time": "14:00-17:30",
                        "kind": "sightseeing",
                        "area": "尖沙咀",
                        "coords": {"lat": 22.293, "lon": 114.174},
                        "activity": "维多利亚港星光大道漫步",
                        "source_id": "src-tomtom-hk",
                    },
                ],
                "food_recommendations": [
                    {
                        "name": "九记牛腩",
                        "local_name": "Kau Kee Restaurant",
                        "category": "港式粉面",
                        "area_or_address": "香港中环歌赋街21号",
                        "reason": "招牌清汤牛腩伊面",
                        "source_id": "src-tomtom-hk",
                        "poi_source_id": "src-tomtom-hk",
                    },
                    {
                        "name": "兰芳园",
                        "local_name": "Lan Fong Yuen",
                        "category": "茶餐厅",
                        "area_or_address": "香港中环结志街2号",
                        "reason": "丝袜奶茶与葱油鸡扒捞丁",
                        "source_id": "src-tomtom-hk",
                        "poi_source_id": "src-tomtom-hk",
                    },
                ],
                "notes": ["携带往来港澳通行证原件办理西九龙一地两检通关。"],
            },
            {
                "day_index": 2,
                "date": "2026-10-11",
                "timezone": "Asia/Macau",
                "base_place": mo,
                "leg_ids": ["leg-hk-mo-ferry"],
                "weather": {
                    "forecast_date": "2026-10-11",
                    "coverage_status": "exact",
                    "summary": "晴间多云，23-29°C",
                    "source_id": "src-openmeteo-hkmo",
                },
                "lodging": {
                    "type": "hotel",
                    "hotel_id": "hotel-mo-cotai",
                    "name": "路氹城度假酒店",
                    "coords": {"lat": 22.148, "lon": 113.560},
                    "source_id": "src-tripcom-mo-hotel",
                },
                "timeline": [
                    {
                        "time": "09:40-10:30",
                        "kind": "buffer",
                        "leg_id": "leg-hk-mo-ferry",
                        "activity": "港澳码头登船与出境边检",
                        "source_id": "src-official-ferry",
                    },
                    {
                        "time": "10:30-11:30",
                        "kind": "transport",
                        "leg_id": "leg-hk-mo-ferry",
                        "ticket_id": "tkt-hk-mo-ferry",
                        "activity": "喷射飞航 香港 -> 澳门外港码头",
                        "source_id": "src-official-ferry",
                    },
                    {
                        "time": "11:30-12:00",
                        "kind": "buffer",
                        "leg_id": "leg-hk-mo-ferry",
                        "activity": "澳门外港码头入境通关",
                        "source_id": "src-official-ferry",
                    },
                    {
                        "time": "14:30-17:30",
                        "kind": "sightseeing",
                        "area": "澳门半岛",
                        "coords": {"lat": 22.197, "lon": 113.541},
                        "activity": "大三巴牌坊与议事亭前地",
                        "source_id": "src-tomtom-mo",
                    },
                ],
                "food_recommendations": [
                    {
                        "name": "玛嘉烈蛋挞店",
                        "local_name": "Margaret's Cafe e Nata",
                        "category": "葡式点心",
                        "area_or_address": "澳门南湾马统领街金来大厦",
                        "reason": "现烤葡式蛋挞",
                        "source_id": "src-tomtom-mo",
                        "poi_source_id": "src-tomtom-mo",
                    },
                    {
                        "name": "陈光记烧味饭店",
                        "local_name": "Chan Kong Kei",
                        "category": "粤式烧腊",
                        "area_or_address": "澳门罗保博士街19号",
                        "reason": "黑椒烧鸭饭",
                        "source_id": "src-tomtom-mo",
                        "poi_source_id": "src-tomtom-mo",
                    },
                ],
                "notes": ["港澳跨境船班需预留 50 分钟登船及边检缓冲。"],
            },
            {
                "day_index": 3,
                "date": "2026-10-12",
                "timezone": "Asia/Hong_Kong",
                "base_place": hk,
                "leg_ids": ["leg-ret-hsr"],
                "weather": {
                    "forecast_date": "2026-10-12",
                    "coverage_status": "exact",
                    "summary": "晴，22-28°C",
                    "source_id": "src-openmeteo-hkmo",
                },
                "lodging": {
                    "type": "return_home",
                    "leg_id": "leg-ret-hsr",
                    "name": "当日高铁返抵深圳",
                    "source_id": "src-12306-hmt",
                },
                "timeline": [
                    {
                        "time": "11:00-13:00",
                        "kind": "sightseeing",
                        "area": "西九文化区",
                        "coords": {"lat": 22.301, "lon": 114.158},
                        "activity": "香港故宫文化博物馆外景与海滨长廊",
                        "source_id": "src-tomtom-hk",
                    },
                    {
                        "time": "16:00-17:00",
                        "kind": "buffer",
                        "leg_id": "leg-ret-hsr",
                        "activity": "香港西九龙站出境通关与安检候车",
                        "source_id": "src-12306-hmt",
                    },
                    {
                        "time": "17:00-17:18",
                        "kind": "transport",
                        "leg_id": "leg-ret-hsr",
                        "ticket_id": "tkt-hk-sz-ret",
                        "activity": "高铁 G5612 香港西九龙 -> 深圳北",
                        "source_id": "src-12306-hmt",
                    },
                    {
                        "time": "17:18-17:50",
                        "kind": "buffer",
                        "leg_id": "leg-ret-hsr",
                        "activity": "深圳北站出站返家",
                        "source_id": "src-12306-hmt",
                    },
                ],
                "food_recommendations": [
                    {
                        "name": "添好运点心专门店",
                        "local_name": "Tim Ho Wan",
                        "category": "港式点心",
                        "area_or_address": "香港深水埗福荣街9-11号",
                        "reason": "酥皮焗叉烧包",
                        "source_id": "src-tomtom-hk",
                        "poi_source_id": "src-tomtom-hk",
                    }
                ],
                "notes": ["西九龙返程高铁须提前至少 60 分钟到站办理出境与安检。"],
            },
        ],
        "risks": [
            {
                "code": "option_not_applicable",
                "option_id": "opt-custom-ferry-only",
                "severity": "info",
                "title": "纯跨境巴士与轮渡方案未采纳",
                "details": "相较西九龙跨境高铁耗时更长，已标记为 not_applicable。",
            }
        ],
        "sources": [
            {
                "id": "src-12306-hmt",
                "provider": "12306 MCP",
                "provider_id": "12306",
                "label": "12306 跨境高铁时刻与票价",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "深圳北<->香港西九龙 G5607/G5612 二等座 ¥75",
            },
            {
                "id": "src-hkmtr-local",
                "provider": "HK MTR Open Data",
                "provider_id": "hk_mtr",
                "label": "港铁官方票价与班次",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "柯士甸/九龙至尖沙咀港铁单程 HK$12",
            },
            {
                "id": "src-official-ferry",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "喷射飞航官方航班表",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.gov.mo/",
                "details": "香港港澳码头至澳门外港码头常规船班 HK$175",
            },
            {
                "id": "src-fx-frankfurter",
                "provider": "Frankfurter (ECB)",
                "provider_id": "frankfurter",
                "label": "Frankfurter v2 参考汇率快照",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "HKD/CNY=0.9200, MOP/CNY=0.8930 (2026-10-01)",
            },
            {
                "id": "src-tomtom-hk",
                "provider": "TomTom Maps MCP",
                "provider_id": "tomtom_maps",
                "label": "TomTom 香港步行路线与 POI",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "© TomTom",
                "details": "香港尖沙咀与中环 POI 核验，© TomTom",
            },
            {
                "id": "src-tomtom-mo",
                "provider": "TomTom Maps MCP",
                "provider_id": "tomtom_maps",
                "label": "TomTom 澳门 POI",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "© TomTom",
                "details": "澳门路氹与大三巴 POI 核验，© TomTom",
            },
            {
                "id": "src-tripcom-hk-hotel",
                "provider": "Trip.com snapshot",
                "provider_id": "tripcom_snapshot",
                "label": "香港尖沙咀酒店报价快照",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "尖沙咀海景酒店 HK$1200/晚",
            },
            {
                "id": "src-tripcom-mo-hotel",
                "provider": "Trip.com snapshot",
                "provider_id": "tripcom_snapshot",
                "label": "澳门路氹酒店报价快照",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "路氹城度假酒店 MOP 1100/晚",
            },
            {
                "id": "src-openmeteo-hkmo",
                "provider": "Open-Meteo",
                "provider_id": "open_meteo",
                "label": "Open-Meteo 港澳 3 日天气预报",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
                "covered_dates": ["2026-10-10", "2026-10-11", "2026-10-12"],
                "details": "2026-10-10 至 2026-10-12 预报，Weather data by Open-Meteo.com (CC BY 4.0)",
            },
            {
                "id": "src-official-immd-hk",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "香港入境事务处官方门户",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.immd.gov.hk/hks/services/visas/visit-transit/visit-visa-entry-permit.html",
                "details": "香港特别行政区入境事务处访港签注规则",
            },
            {
                "id": "src-official-gov-mo",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "澳门特区政府入口网站",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.gov.mo/zh-hant/services/ps-1474/",
                "details": "澳门治安警察局出入境事务厅访澳签注规则",
            },
            {
                "id": "src-bundled-essentials",
                "provider": "Bundled reference",
                "provider_id": "bundled_reference",
                "label": "港澳目的地实用指南基线",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "港澳支付、通讯、电源插头与急救号码静态参考",
            },
        ],
    }


def _add_amap_source(bundle: dict[str, Any]) -> None:
    bundle["sources"].append(
        {
            "id": "src-amap-illegal",
            "provider": "Amap MCP",
            "provider_id": "amap",
            "label": "Amap 越区来源",
            "retrieved_at": "2026-10-01T08:00:00+08:00",
            "covered_dates": ["2026-10-10", "2026-10-11", "2026-10-12"],
            "details": "高德地图数据（仅限中国大陆）",
        }
    )


class TestRegionalCapabilityAndFxValidation(unittest.TestCase):
    def test_clean_hmt_bundle_with_12306_cross_border_passes_strict(self) -> None:
        b = make_clean_hmt_bundle()
        rc, data, _o, _e = run_validator(b, strict=True)
        self.assertEqual(rc, 0, data)
        self.assertTrue(data["valid"], data)
        self.assertEqual(data["errors"], [])
        self.assertEqual(data["warnings"], [])

    def test_amap_blocked_on_overseas_and_hmt_across_routes_hotels_food_energy_pois_and_weather(self) -> None:
        # 1. Amap on HK walking route -> hard error
        b_walk = make_clean_hmt_bundle()
        _add_amap_source(b_walk)
        b_walk["routes"][0]["source_id"] = "src-amap-illegal"
        rc, data, _o, _e = run_validator(b_walk)
        self.assertNotEqual(rc, 0, data)
        self.assertTrue(any("route-hk-walk-central" in e and "amap" in e.lower() for e in data["errors"]), data["errors"])

        # 2. Amap on HK public_transit route (even with forged travel_regions=["mainland_china"]) -> hard error
        b_transit = make_clean_hmt_bundle()
        _add_amap_source(b_transit)
        b_transit["routes"][1]["source_id"] = "src-amap-illegal"
        b_transit["routes"][1]["travel_regions"] = ["mainland_china"]
        rc, data, _o, _e = run_validator(b_transit)
        self.assertNotEqual(rc, 0, data)
        self.assertTrue(any("route-hk-mtr-local" in e for e in data["errors"]), data["errors"])

        # 3. Amap on MO hotel poi_source_id -> hard error
        b_hotel = make_clean_hmt_bundle()
        _add_amap_source(b_hotel)
        b_hotel["hotels"][1]["poi_source_id"] = "src-amap-illegal"
        rc, data, _o, _e = run_validator(b_hotel)
        self.assertNotEqual(rc, 0, data)
        self.assertTrue(any("hotel-mo-cotai" in e and "amap" in e.lower() for e in data["errors"]), data["errors"])

        # 4. Amap on TW hotel poi_source_id -> hard error
        b_tw_hotel = make_clean_hmt_bundle()
        _add_amap_source(b_tw_hotel)
        b_tw_hotel["hotels"][0]["jurisdiction"] = "TW"
        b_tw_hotel["hotels"][0]["poi_source_id"] = "src-amap-illegal"
        rc, data, _o, _e = run_validator(b_tw_hotel)
        self.assertNotEqual(rc, 0, data)
        self.assertTrue(any("hotel-hk-tsimshatsui" in e and "amap" in e.lower() for e in data["errors"]), data["errors"])

        # 5. Amap on HK food poi_source_id -> hard error
        b_food = make_clean_hmt_bundle()
        _add_amap_source(b_food)
        b_food["daily_plans"][0]["food_recommendations"][0]["poi_source_id"] = "src-amap-illegal"
        rc, data, _o, _e = run_validator(b_food)
        self.assertNotEqual(rc, 0, data)
        self.assertTrue(any("food_recommendations" in e and "amap" in e.lower() for e in data["errors"]), data["errors"])

        # 6. Amap on overseas energy_pois[] even when route has 0 mandatory stops -> hard error
        b_epoi = make_clean_hmt_bundle()
        _add_amap_source(b_epoi)
        b_epoi["energy_pois"] = [
            {
                "id": "epoi-hk-01",
                "name_zh": "香港九龙快充站",
                "local_name": "Kowloon Fast Charger",
                "kind": "charging_station",
                "jurisdiction": "HK",
                "source_id": "src-amap-illegal",
            }
        ]
        rc, data, _o, _e = run_validator(b_epoi)
        self.assertNotEqual(rc, 0, data)
        self.assertTrue(any("energy_pois" in e and "amap" in e.lower() for e in data["errors"]), data["errors"])

        # 7. Amap on HK weather -> hard error
        b_weather = make_clean_hmt_bundle()
        _add_amap_source(b_weather)
        b_weather["daily_plans"][0]["weather"]["source_id"] = "src-amap-illegal"
        rc, data, _o, _e = run_validator(b_weather)
        self.assertNotEqual(rc, 0, data)
        self.assertTrue(any("weather" in e and "amap" in e.lower() for e in data["errors"]), data["errors"])

    def test_12306_blocked_on_pure_overseas_rail_while_allowed_on_mainland_hmt(self) -> None:
        # Pure overseas rail (JP -> JP) backed by 12306 MUST fail with hard error
        b = make_clean_hmt_bundle()
        tokyo = {"name_zh": "东京站", "local_name": "Tokyo Station", "jurisdiction": "JP", "timezone": "Asia/Tokyo"}
        osaka = {"name_zh": "新大阪站", "local_name": "Shin-Osaka Station", "jurisdiction": "JP", "timezone": "Asia/Tokyo"}
        b["tickets"].append(
            {
                "id": "tkt-jp-shinkansen",
                "transport_type": "rail",
                "provider": "12306 MCP",
                "carrier": "JR Central",
                "service_no": "Nozomi 15",
                "origin_hub": tokyo,
                "destination_hub": osaka,
                "depart_at": "2026-10-11T09:00:00+09:00",
                "arrive_at": "2026-10-11T11:30:00+09:00",
                "duration_min": 150,
                "fare_status": "exact",
                "fare": {"amount": "14720", "currency": "JPY"},
                "taxes_included": True,
                "count": 2,
                "source_id": "src-12306-hmt",
            }
        )
        rc, data, _o, _e = run_validator(b)
        self.assertNotEqual(rc, 0, data)
        self.assertTrue(
            any("tkt-jp-shinkansen" in e and "12306" in e for e in data["errors"]),
            data["errors"],
        )

        # HK -> MO (neither endpoint CN) backed by 12306 MUST ALSO fail
        b_hmo = make_clean_hmt_bundle()
        b_hmo["tickets"][1]["transport_type"] = "rail"
        b_hmo["tickets"][1]["provider"] = "12306 MCP"
        b_hmo["tickets"][1]["source_id"] = "src-12306-hmt"
        rc2, data2, _o, _e = run_validator(b_hmo)
        self.assertNotEqual(rc2, 0, data2)
        self.assertTrue(
            any("tkt-hk-mo-ferry" in e and "12306" in e for e in data2["errors"]),
            data2["errors"],
        )

    def test_google_maps_blocked_in_kr_for_driving_rental_and_walking_only(self) -> None:
        seoul = {"name_zh": "首尔", "local_name": "Seoul", "jurisdiction": "KR", "timezone": "Asia/Seoul"}
        busan = {"name_zh": "釜山", "local_name": "Busan", "jurisdiction": "KR", "timezone": "Asia/Seoul"}

        for mode in ("driving", "rental_car", "walking"):
            b = make_clean_hmt_bundle()
            b["sources"].append(
                {
                    "id": "src-gmaps-kr",
                    "provider": "Google Maps Experience MCP",
                    "provider_id": "google_maps",
                    "label": "Google Maps KR",
                    "retrieved_at": "2026-10-01T08:00:00+08:00",
                    "attribution": "Map data © Google",
                    "details": "Map data © Google",
                }
            )
            route_entry: dict[str, Any] = {
                "id": f"route-kr-{mode}",
                "mode": mode,
                "origin": seoul,
                "destination": busan if mode != "walking" else seoul,
                "travel_regions": ["overseas"],
                "distance_km": 10 if mode == "walking" else 390,
                "duration_min": 120 if mode == "walking" else 270,
                "source_id": "src-gmaps-kr",
            }
            if mode in ("driving", "rental_car"):
                route_entry["toll_status"] = "provided"
                route_entry["toll"] = {"amount": "21000", "currency": "KRW"}
            b["routes"].append(route_entry)
            rc, data, _o, _e = run_validator(b)
            self.assertNotEqual(rc, 0, f"google_maps should be blocked on KR {mode}: {data}")
            self.assertTrue(
                any(f"route-kr-{mode}" in e and "KR" in e for e in data["errors"]),
                data["errors"],
            )

        # Google Maps public_transit in KR IS allowed (only maps_routing driving/walking is blocked)
        b_tr = make_clean_hmt_bundle()
        b_tr["sources"].append(
            {
                "id": "src-gmaps-kr-transit",
                "provider": "Google Maps Experience MCP",
                "provider_id": "google_maps",
                "label": "Google Transit KR",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "Map data © Google",
                "details": "Map data © Google",
            }
        )
        b_tr["routes"].append(
            {
                "id": "route-kr-transit",
                "mode": "public_transit",
                "origin": seoul,
                "destination": seoul,
                "travel_regions": ["overseas"],
                "distance_km": 8,
                "duration_min": 25,
                "source_id": "src-gmaps-kr-transit",
            }
        )
        rc_tr, data_tr, _o, _e = run_validator(b_tr, strict=True)
        self.assertEqual(rc_tr, 0, data_tr)

    def test_fx_rates_source_date_timestamp_and_attribution_validation(self) -> None:
        # 1. Non-FX provider (e.g. open_meteo) backing fx_rates -> hard error
        b_bad_prov = make_clean_hmt_bundle()
        b_bad_prov["fx_rates"][0]["source_id"] = "src-openmeteo-hkmo"
        rc, data, _o, _e = run_validator(b_bad_prov)
        self.assertNotEqual(rc, 0, data)
        self.assertTrue(any("fx_rates" in e and "fx" in e.lower() for e in data["errors"]), data["errors"])

        # 2. Missing source_id -> hard error
        b_no_src = make_clean_hmt_bundle()
        b_no_src["fx_rates"][0].pop("source_id")
        rc, data, _o, _e = run_validator(b_no_src)
        self.assertNotEqual(rc, 0, data)
        self.assertTrue(any("fx_rates" in e and "source_id" in e for e in data["errors"]), data["errors"])

        # 3. Invalid rate_date -> hard error
        b_bad_date = make_clean_hmt_bundle()
        b_bad_date["fx_rates"][0]["rate_date"] = "2026/10/01"
        rc, data, _o, _e = run_validator(b_bad_date)
        self.assertNotEqual(rc, 0, data)
        self.assertTrue(any("rate_date" in e for e in data["errors"]), data["errors"])

        # 4. Missing or invalid retrieved_at -> hard error
        b_bad_ts = make_clean_hmt_bundle()
        b_bad_ts["fx_rates"][0]["retrieved_at"] = "not-a-timestamp"
        rc, data, _o, _e = run_validator(b_bad_ts)
        self.assertNotEqual(rc, 0, data)
        self.assertTrue(any("retrieved_at" in e for e in data["errors"]), data["errors"])

        # 5. Non-positive rate -> hard error
        b_zero = make_clean_hmt_bundle()
        b_zero["fx_rates"][0]["rate"] = "0"
        rc, data, _o, _e = run_validator(b_zero)
        self.assertNotEqual(rc, 0, data)
        self.assertTrue(any("fx_rates" in e and "rate" in e for e in data["errors"]), data["errors"])

        # 6. open_er_api without required attribution -> passes regular, triggers missing_attribution warning & fails --strict
        b_er = make_clean_hmt_bundle()
        b_er["sources"].append(
            {
                "id": "src-fx-open-er",
                "provider": "ExchangeRate-API",
                "provider_id": "open_er_api",
                "label": "ExchangeRate-API snapshot",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "HKD/CNY=0.9200",
            }
        )
        b_er["fx_rates"][0]["source_id"] = "src-fx-open-er"
        rc_norm, data_norm, _o, _e = run_validator(b_er, strict=False)
        self.assertEqual(rc_norm, 0, data_norm)
        self.assertIn("missing_attribution", {w["code"] for w in data_norm["warnings"]})
        rc_strict, _d, _o, _e = run_validator(b_er, strict=True)
        self.assertNotEqual(rc_strict, 0)

        # 7. open_er_api WITH required attribution -> passes --strict cleanly
        b_er_ok = copy.deepcopy(b_er)
        b_er_ok["sources"][-1]["attribution"] = "Rates By Exchange Rate API (https://www.exchangerate-api.com)"
        rc_ok, data_ok, _o, _e = run_validator(b_er_ok, strict=True)
        self.assertEqual(rc_ok, 0, data_ok)


def make_clean_idl_bundle() -> dict[str, Any]:
    """Clean trans-Pacific round-trip bundle exercising BOTH eastbound (0 repeat) and westbound (+2 skip) IDL crossings."""
    sh = {"name_zh": "上海", "local_name": "Shanghai", "jurisdiction": "CN", "timezone": "Asia/Shanghai"}
    la = {"name_zh": "洛杉矶", "local_name": "Los Angeles", "jurisdiction": "US", "timezone": "America/Los_Angeles"}
    pvg = {"name_zh": "上海浦东国际机场", "local_name": "Shanghai Pudong Intl", "jurisdiction": "CN", "timezone": "Asia/Shanghai", "code": "PVG"}
    lax = {"name_zh": "洛杉矶国际机场", "local_name": "Los Angeles Intl", "jurisdiction": "US", "timezone": "America/Los_Angeles", "code": "LAX"}
    return {
        "schema_version": "trip_bundle.v2",
        "generated_at": "2026-10-01T08:00:00+08:00",
        "trip": {
            "title": "上海至洛杉矶跨日期变更线往返行程",
            "origin": sh,
            "destinations": [la],
            "destination": "洛杉矶",
            "start_date": "2026-10-10",
            "end_date": "2026-10-13",
            "days": 4,
            "travelers": 2,
            "rooms": 1,
            "currency": "CNY",
            "travel_regions": ["mainland_china", "overseas"],
            "border_crossing": {
                "type": "international",
                "from_jurisdiction": "CN",
                "to_jurisdiction": "US",
                "override_reason": None,
            },
            "traveler_documents": {
                "passport_jurisdictions": ["CN"],
            },
            "preferences": {
                "budget_tier": "comfort",
                "priority": "balanced",
                "compare_modes": ["flight_transit", "self_drive"],
            },
        },
        "fx_rates": [
            {
                "base": "USD",
                "quote": "CNY",
                "rate": "7.1000",
                "rate_date": "2026-10-01",
                "rate_type": "reference_mid",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "source_id": "src-fx-frankfurter",
                "disclaimer": "参考中间汇率。",
            }
        ],
        "routes": [
            {
                "id": "route-lax-transit",
                "mode": "public_transit",
                "origin": lax,
                "destination": la,
                "travel_regions": ["overseas"],
                "distance_km": 22,
                "duration_min": 45,
                "fare": {"amount": "10", "currency": "USD"},
                "source_id": "src-transitous-la",
            }
        ],
        "tickets": [
            {
                "id": "tkt-pvg-lax-eb",
                "transport_type": "flight",
                "provider": "Kiwi.com MCP",
                "carrier": "China Eastern",
                "service_no": "MU583",
                "origin_hub": pvg,
                "destination_hub": lax,
                "depart_at": "2026-10-10T14:30:00+08:00",
                "arrive_at": "2026-10-10T11:30:00-07:00",
                "duration_min": 720,
                "fare_status": "live_exact",
                "fare": {"amount": "4500", "currency": "CNY"},
                "taxes_included": True,
                "count": 2,
                "source_id": "src-kiwi-flights",
                "flight_details": {
                    "stops": 0,
                    "is_self_transfer": False,
                    "checked_baggage": {"included": True, "allowance": "2x23kg", "extra_fee": None},
                    "refund_change_policy": {"status": "verified", "summary": "起飞前可改签补差价"},
                },
            },
            {
                "id": "tkt-lax-pvg-wb",
                "transport_type": "flight",
                "provider": "Kiwi.com MCP",
                "carrier": "China Eastern",
                "service_no": "MU586",
                "origin_hub": lax,
                "destination_hub": pvg,
                "depart_at": "2026-10-11T23:30:00-07:00",
                "arrive_at": "2026-10-13T04:30:00+08:00",
                "duration_min": 840,
                "fare_status": "live_exact",
                "fare": {"amount": "4600", "currency": "CNY"},
                "taxes_included": True,
                "count": 2,
                "source_id": "src-kiwi-flights",
                "flight_details": {
                    "stops": 0,
                    "is_self_transfer": False,
                    "checked_baggage": {"included": True, "allowance": "2x23kg", "extra_fee": None},
                    "refund_change_policy": {"status": "verified", "summary": "起飞前可改签补差价"},
                },
            },
        ],
        "vehicles": [],
        "hotels": [
            {
                "id": "hotel-la-downtown",
                "city": "洛杉矶",
                "jurisdiction": "US",
                "name": "洛杉矶市中心酒店",
                "local_name": "Downtown LA Hotel",
                "address": "Los Angeles, CA",
                "check_in": "2026-10-10",
                "check_out": "2026-10-11",
                "nights": 1,
                "rooms": 1,
                "nightly_rate": {"amount": "220", "currency": "USD"},
                "coords": {"lat": 34.052, "lon": -118.243},
                "source_id": "src-tripcom-la-hotel",
                "poi_source_id": "src-tomtom-la",
            }
        ],
        "transport_options": [
            {
                "id": "opt-flight-transit",
                "name": "直飞+洛杉矶公共交通",
                "template": "flight_transit",
                "applicability": "applicable",
                "legs": [
                    {
                        "id": "leg-out-pvg-lax",
                        "role": "outbound",
                        "mode": "flight",
                        "origin": pvg,
                        "destination": lax,
                        "border_crossing": {"type": "international", "from_jurisdiction": "CN", "to_jurisdiction": "US"},
                        "ticket_id": "tkt-pvg-lax-eb",
                        "day_index": 1,
                    },
                    {
                        "id": "leg-lax-transit",
                        "role": "airport_transfer",
                        "mode": "public_transit",
                        "origin": lax,
                        "destination": la,
                        "border_crossing": {"type": "none", "from_jurisdiction": "US", "to_jurisdiction": "US"},
                        "route_id": "route-lax-transit",
                        "day_index": 2,
                    },
                    {
                        "id": "leg-ret-lax-pvg",
                        "role": "return",
                        "mode": "flight",
                        "origin": lax,
                        "destination": pvg,
                        "border_crossing": {"type": "international", "from_jurisdiction": "US", "to_jurisdiction": "CN"},
                        "ticket_id": "tkt-lax-pvg-wb",
                        "day_index": 3,
                    },
                ],
            },
            {
                "id": "opt-self-drive",
                "name": "跨太平洋自驾",
                "template": "self_drive",
                "applicability": "not_applicable",
                "not_applicable_reason": "跨太平洋无法直接驾驶自有车前往美国。",
                "legs": [],
            },
        ],
        "daily_plan_option_id": "opt-flight-transit",
        "cost_comparison": {
            "schema_version": "cost_comparison.v2",
            "settlement_currency": "CNY",
            "recommended_option_id": "opt-flight-transit",
            "recommendation_status": "recommended",
            "options": [
                {
                    "option_id": "opt-flight-transit",
                    "status": "complete",
                    "total_settlement": "19833.00",
                    "components": {"tickets": "18200.00", "lodging": "1562.00", "local_transit": "71.00"},
                },
                {
                    "option_id": "opt-self-drive",
                    "status": "not_applicable",
                    "not_applicable_reason": "跨太平洋无法直接驾驶自有车前往美国。",
                },
            ],
        },
        "travel_prep": {
            "disclaimer": "以上入境签证与 EVUS 登记规则仅供参考，出发前请务必通过美国官方移民/领事网站及承运航司复核最新要求。",
            "entry_advisories": [
                {
                    "title": "美国 B1/B2 签证与 EVUS 核验",
                    "jurisdictions": ["US"],
                    "scope": "destination",
                    "passport_basis": "CN",
                    "policy_summary": "中国大陆护照赴美须持有效美签并完成 EVUS 电子更新登记。",
                    "verification_status": "official_source_checked",
                    "official_portal_url": "https://travel.state.gov/content/travel/en/us-visas.html",
                    "source_id": "src-official-us-state",
                    "recheck_before_departure": True,
                }
            ],
            "practical_essentials": {
                "payments": "Visa/Mastercard/Apple Pay 为主，备少量美元现金用于小费。",
                "connectivity": "美国 eSIM 或国际漫游流量包。",
                "power_and_plugs": "美标 Type A/B，120V/60Hz。",
                "emergency_and_local_rules": "紧急报警/急救 911；餐厅堂食通常需付 15%-20% 小费。",
                "source_id": "src-bundled-us",
            },
        },
        "daily_plans": [
            {
                "day_index": 1,
                "date": "2026-10-10",
                "timezone": "Asia/Shanghai",
                "base_place": sh,
                "leg_ids": ["leg-out-pvg-lax"],
                "weather": {
                    "forecast_date": "2026-10-10",
                    "coverage_status": "exact",
                    "summary": "多云，18-24°C",
                    "source_id": "src-openmeteo-idl",
                },
                "lodging": {
                    "type": "in_transit",
                    "leg_id": "leg-out-pvg-lax",
                    "name": "东行跨日界线航班机上",
                    "source_id": "src-kiwi-flights",
                },
                "timeline": [
                    {
                        "time": "12:00-14:30",
                        "kind": "buffer",
                        "leg_id": "leg-out-pvg-lax",
                        "activity": "浦东机场国际值机、边检与安检",
                        "source_id": "src-kiwi-flights",
                    },
                    {
                        "time": "14:30-11:30",
                        "end_timezone": "America/Los_Angeles",
                        "end_day_offset": 0,
                        "kind": "transport",
                        "leg_id": "leg-out-pvg-lax",
                        "ticket_id": "tkt-pvg-lax-eb",
                        "activity": "航班 MU583 上海浦东 -> 洛杉矶（跨国际日期变更线东行）",
                        "source_id": "src-kiwi-flights",
                    },
                ],
                "food_recommendations": [],
                "notes": ["东行跨越国际日期变更线，抵达洛杉矶仍为当地时间 10 月 10 日上午。"],
            },
            {
                "day_index": 2,
                "date": "2026-10-10",
                "date_repeat_reason": "date_line_crossing",
                "timezone": "America/Los_Angeles",
                "base_place": la,
                "leg_ids": ["leg-lax-transit"],
                "weather": {
                    "forecast_date": "2026-10-10",
                    "coverage_status": "exact",
                    "summary": "晴，16-25°C",
                    "source_id": "src-openmeteo-idl",
                },
                "lodging": {
                    "type": "hotel",
                    "hotel_id": "hotel-la-downtown",
                    "name": "洛杉矶市中心酒店",
                    "coords": {"lat": 34.052, "lon": -118.243},
                    "source_id": "src-tripcom-la-hotel",
                },
                "timeline": [
                    {
                        "time": "11:30-12:30",
                        "kind": "buffer",
                        "leg_id": "leg-out-pvg-lax",
                        "activity": "LAX 入境边检、提取行李与通关",
                        "source_id": "src-kiwi-flights",
                    },
                    {
                        "time": "12:45-13:30",
                        "kind": "transport",
                        "leg_id": "leg-lax-transit",
                        "activity": "机场巴士前往洛杉矶市中心酒店",
                        "source_id": "src-transitous-la",
                    },
                    {
                        "time": "15:00-17:00",
                        "kind": "sightseeing",
                        "area": "Downtown LA",
                        "coords": {"lat": 34.054, "lon": -118.249},
                        "activity": "华特迪士尼音乐厅与中央市场",
                        "source_id": "src-tomtom-la",
                    },
                ],
                "food_recommendations": [
                    {
                        "name": "中央市场美食广场",
                        "local_name": "Grand Central Market",
                        "category": "综合市集",
                        "area_or_address": "317 S Broadway, Los Angeles",
                        "reason": "洛杉矶百年多元餐饮地标",
                        "source_id": "src-tomtom-la",
                        "poi_source_id": "src-tomtom-la",
                    }
                ],
                "notes": ["与第 1 天相同当地日期（跨日界线东行重复日）。"],
            },
            {
                "day_index": 3,
                "date": "2026-10-11",
                "timezone": "America/Los_Angeles",
                "base_place": la,
                "leg_ids": ["leg-ret-lax-pvg"],
                "weather": {
                    "forecast_date": "2026-10-11",
                    "coverage_status": "exact",
                    "summary": "晴，16-24°C",
                    "source_id": "src-openmeteo-idl",
                },
                "lodging": {
                    "type": "in_transit",
                    "leg_id": "leg-ret-lax-pvg",
                    "name": "西行跨日界线返程夜航机上",
                    "source_id": "src-kiwi-flights",
                },
                "timeline": [
                    {
                        "time": "10:00-13:00",
                        "kind": "sightseeing",
                        "area": "Griffith",
                        "coords": {"lat": 34.118, "lon": -118.300},
                        "activity": "格里菲斯天文台俯瞰洛杉矶",
                        "source_id": "src-tomtom-la",
                    },
                    {
                        "time": "21:00-23:30",
                        "kind": "buffer",
                        "leg_id": "leg-ret-lax-pvg",
                        "activity": "LAX 国际航班值机与安检",
                        "source_id": "src-kiwi-flights",
                    },
                    {
                        "time": "23:30-04:30",
                        "end_timezone": "Asia/Shanghai",
                        "end_day_offset": 2,
                        "kind": "transport",
                        "leg_id": "leg-ret-lax-pvg",
                        "ticket_id": "tkt-lax-pvg-wb",
                        "activity": "航班 MU586 洛杉矶 -> 上海浦东（西行跨国际日期变更线 +2 日）",
                        "source_id": "src-kiwi-flights",
                    },
                ],
                "food_recommendations": [
                    {
                        "name": "In-N-Out 汉堡",
                        "local_name": "In-N-Out Burger",
                        "category": "美式快餐",
                        "area_or_address": "Los Angeles",
                        "reason": "加州经典现做汉堡",
                        "source_id": "src-tomtom-la",
                        "poi_source_id": "src-tomtom-la",
                    }
                ],
                "notes": ["夜间起飞西行跨越国际日期变更线，跳过当地 10 月 12 日整日于 10 月 13 日凌晨落地上海。"],
            },
            {
                "day_index": 4,
                "date": "2026-10-13",
                "date_gap_reason": "date_line_crossing",
                "timezone": "Asia/Shanghai",
                "base_place": sh,
                "leg_ids": [],
                "weather": {
                    "forecast_date": "2026-10-13",
                    "coverage_status": "exact",
                    "summary": "多云，17-23°C",
                    "source_id": "src-openmeteo-idl",
                },
                "lodging": {
                    "type": "return_home",
                    "leg_id": "leg-ret-lax-pvg",
                    "name": "凌晨抵沪返家休息",
                    "source_id": "src-kiwi-flights",
                },
                "timeline": [
                    {
                        "time": "04:30-05:30",
                        "kind": "buffer",
                        "leg_id": "leg-ret-lax-pvg",
                        "activity": "浦东机场入境边检、提取行李后乘车返家",
                        "source_id": "src-kiwi-flights",
                    }
                ],
                "food_recommendations": [],
                "notes": ["西行跨国际日期变更线落地日（跳过 2026-10-12）。"],
            },
        ],
        "risks": [
            {
                "code": "option_not_applicable",
                "option_id": "opt-self-drive",
                "severity": "info",
                "title": "跨太平洋自驾方案不适用",
                "details": "无法驾驶中国大陆自有车辆跨海前往美国。",
            }
        ],
        "sources": [
            {
                "id": "src-kiwi-flights",
                "provider": "Kiwi.com MCP",
                "provider_id": "kiwi_flights",
                "label": "Kiwi 跨太平洋直飞时刻与票价",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "MU583/MU586 PVG<->LAX 直飞含税报价",
            },
            {
                "id": "src-transitous-la",
                "provider": "Transitous / MOTIS",
                "provider_id": "transitous",
                "label": "Transitous 洛杉矶机场接驳",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "Routing by Transitous / MOTIS (public GTFS feeds)",
                "details": "LAX FlyAway 巴士，Routing by Transitous / MOTIS (public GTFS feeds)",
            },
            {
                "id": "src-fx-frankfurter",
                "provider": "Frankfurter (ECB)",
                "provider_id": "frankfurter",
                "label": "Frankfurter v2 美元汇率快照",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "USD/CNY=7.1000",
            },
            {
                "id": "src-tomtom-la",
                "provider": "TomTom Maps MCP",
                "provider_id": "tomtom_maps",
                "label": "TomTom 洛杉矶 POI",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "© TomTom",
                "details": "Los Angeles POI verified, © TomTom",
            },
            {
                "id": "src-tripcom-la-hotel",
                "provider": "Trip.com snapshot",
                "provider_id": "tripcom_snapshot",
                "label": "洛杉矶酒店报价快照",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "Downtown LA Hotel USD 220/night",
            },
            {
                "id": "src-openmeteo-idl",
                "provider": "Open-Meteo",
                "provider_id": "open_meteo",
                "label": "Open-Meteo 沪洛两地预报",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
                "covered_dates": ["2026-10-10", "2026-10-11", "2026-10-13"],
                "details": "Weather data by Open-Meteo.com (CC BY 4.0)",
            },
            {
                "id": "src-official-us-state",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "美国国务院签证官网",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://travel.state.gov/content/travel/en/us-visas.html",
                "details": "U.S. Department of State official visitor visa guidance",
            },
            {
                "id": "src-bundled-us",
                "provider": "Bundled reference",
                "provider_id": "bundled_reference",
                "label": "美国出行实用信息基线",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "美国支付、通讯、电源插头与急救信息",
            },
        ],
    }


class TestDateLineCrossingValidation(unittest.TestCase):
    def test_genuine_bidirectional_idl_skip_and_repeat_pass_strict(self) -> None:
        b = make_clean_idl_bundle()
        rc, data, _o, _e = run_validator(b, strict=True)
        self.assertEqual(rc, 0, data)
        self.assertTrue(data["valid"], data)
        self.assertEqual(data["errors"], [])
        self.assertEqual(data["warnings"], [])

    def test_abuse_of_date_line_crossing_reason_on_normal_day_or_day1_is_rejected(self) -> None:
        # 1. date_gap_reason on a normal +1 day (Day 3: 10-10 -> 10-11) -> error
        b1 = make_clean_idl_bundle()
        b1["daily_plans"][2]["date_gap_reason"] = "date_line_crossing"
        rc1, data1, _o, _e = run_validator(b1)
        self.assertNotEqual(rc1, 0, data1)
        self.assertTrue(any("date_gap_reason" in e or "date_line_crossing" in e for e in data1["errors"]), data1["errors"])

        # 2. date_repeat_reason on a normal +1 day (Day 3) -> error
        b2 = make_clean_idl_bundle()
        b2["daily_plans"][2]["date_repeat_reason"] = "date_line_crossing"
        rc2, data2, _o, _e = run_validator(b2)
        self.assertNotEqual(rc2, 0, data2)
        self.assertTrue(any("date_repeat_reason" in e or "date_line_crossing" in e for e in data2["errors"]), data2["errors"])

        # 3. date_gap_reason on Day 1 -> error
        b3 = make_clean_idl_bundle()
        b3["daily_plans"][0]["date_gap_reason"] = "date_line_crossing"
        rc3, data3, _o, _e = run_validator(b3)
        self.assertNotEqual(rc3, 0, data3)
        self.assertTrue(any("date_gap_reason" in e or "date_line_crossing" in e for e in data3["errors"]), data3["errors"])

    def test_mismatched_adjacent_timezones_or_unbacked_idl_jump_and_repeat_are_rejected(self) -> None:
        # 1. Eastbound repeat (Day 1 -> Day 2) but Day 2 claims Asia/Shanghai (no TZ cross-IDL shift!) -> error
        b_tz_eb = make_clean_idl_bundle()
        b_tz_eb["daily_plans"][1]["timezone"] = "Asia/Shanghai"
        # Shift Day 2 times so UTC monotonicity alone doesn't mask the TZ mismatch
        b_tz_eb["daily_plans"][1]["timeline"][0]["time"] = "02:30-03:30"
        b_tz_eb["daily_plans"][1]["timeline"][0]["day_offset"] = 1
        b_tz_eb["daily_plans"][1]["timeline"][1]["time"] = "03:45-04:30"
        b_tz_eb["daily_plans"][1]["timeline"][1]["day_offset"] = 1
        b_tz_eb["daily_plans"][1]["timeline"][2]["time"] = "05:00-07:30"
        b_tz_eb["daily_plans"][1]["timeline"][2]["day_offset"] = 1
        rc1, data1, _o, _e = run_validator(b_tz_eb)
        self.assertNotEqual(rc1, 0, data1)
        self.assertTrue(
            any("date progression" in e or "date_line_crossing" in e or "timezone" in e for e in data1["errors"]),
            data1["errors"],
        )

        # 2. Westbound skip (Day 3 -> Day 4) but Day 4 claims America/Los_Angeles (no TZ cross-IDL shift!) -> error
        b_tz_wb = make_clean_idl_bundle()
        b_tz_wb["daily_plans"][3]["timezone"] = "America/Los_Angeles"
        b_tz_wb["daily_plans"][3]["timeline"][0]["time"] = "13:30-14:30"
        b_tz_wb["daily_plans"][3]["timeline"][0]["day_offset"] = -1
        rc2, data2, _o, _e = run_validator(b_tz_wb)
        self.assertNotEqual(rc2, 0, data2)
        self.assertTrue(
            any("date progression" in e or "date_line_crossing" in e or "timezone" in e for e in data2["errors"]),
            data2["errors"],
        )

        # 3. Missing date_gap_reason on +2 skip -> error
        b_no_gap = make_clean_idl_bundle()
        b_no_gap["daily_plans"][3].pop("date_gap_reason")
        rc3, data3, _o, _e = run_validator(b_no_gap)
        self.assertNotEqual(rc3, 0, data3)
        self.assertTrue(any("date progression" in e for e in data3["errors"]), data3["errors"])

        # 4. Missing date_repeat_reason on 0 repeat -> error
        b_no_rep = make_clean_idl_bundle()
        b_no_rep["daily_plans"][1].pop("date_repeat_reason")
        rc4, data4, _o, _e = run_validator(b_no_rep)
        self.assertNotEqual(rc4, 0, data4)
        self.assertTrue(any("date progression" in e for e in data4["errors"]), data4["errors"])

        # 5. IDL ticket exists ONLY on a non-primary option -> primary option date skip MUST fail
        b_non_primary = make_clean_idl_bundle()
        b_non_primary["transport_options"].append(
            {
                "id": "opt-alt-idl",
                "name": "备选跨日界线直飞",
                "template": "custom",
                "applicability": "applicable",
                "legs": copy.deepcopy(b_non_primary["transport_options"][0]["legs"]),
            }
        )
        # Replace primary option's return ticket with a non-IDL same-offset dummy ticket
        b_non_primary["tickets"].append(
            {
                "id": "tkt-non-idl-ret",
                "transport_type": "flight",
                "provider": "Kiwi.com MCP",
                "carrier": "Test Air",
                "service_no": "TA999",
                "origin_hub": b_non_primary["tickets"][1]["origin_hub"],
                "destination_hub": b_non_primary["tickets"][1]["destination_hub"],
                "depart_at": "2026-10-11T23:30:00+08:00",
                "arrive_at": "2026-10-12T04:30:00+08:00",
                "duration_min": 300,
                "fare_status": "live_exact",
                "fare": {"amount": "4000", "currency": "CNY"},
                "taxes_included": True,
                "count": 2,
                "source_id": "src-kiwi-flights",
            }
        )
        b_non_primary["transport_options"][0]["legs"][2]["ticket_id"] = "tkt-non-idl-ret"
        rc5, data5, _o, _e = run_validator(b_non_primary)
        self.assertNotEqual(rc5, 0, data5)
        self.assertTrue(any("date progression" in e or "date_line_crossing" in e for e in data5["errors"]), data5["errors"])


class TestTravelPrepValidation(unittest.TestCase):
    def test_travel_prep_required_for_overseas_and_border_crossing_and_disclaimer_checked(self) -> None:
        # 1. Missing travel_prep on overseas/HMT bundle -> hard error
        b_missing = make_clean_hmt_bundle()
        b_missing.pop("travel_prep")
        rc, data, _o, _e = run_validator(b_missing)
        self.assertNotEqual(rc, 0, data)
        self.assertTrue(any("travel_prep" in e for e in data["errors"]), data["errors"])

        # 2. Missing disclaimer -> hard error
        b_no_disc = make_clean_hmt_bundle()
        b_no_disc["travel_prep"].pop("disclaimer")
        rc2, data2, _o, _e = run_validator(b_no_disc)
        self.assertNotEqual(rc2, 0, data2)
        self.assertTrue(any("disclaimer" in e for e in data2["errors"]), data2["errors"])

        # 3. Stub disclaimer lacking official portal OR airline/carrier recheck -> hard error
        b_stub_disc = make_clean_hmt_bundle()
        b_stub_disc["travel_prep"]["disclaimer"] = "仅供参考，请注意出行安全。"
        rc3, data3, _o, _e = run_validator(b_stub_disc)
        self.assertNotEqual(rc3, 0, data3)
        self.assertTrue(any("disclaimer" in e for e in data3["errors"]), data3["errors"])

        # 4. Missing practical_essentials keys when overseas -> hard error for each of the 4 keys
        for key in ("payments", "connectivity", "power_and_plugs", "emergency_and_local_rules"):
            b_pe = make_clean_hmt_bundle()
            b_pe["travel_prep"]["practical_essentials"][key] = ""
            rc_pe, data_pe, _o, _e = run_validator(b_pe)
            self.assertNotEqual(rc_pe, 0, f"missing practical_essentials.{key} should fail")
            self.assertTrue(any(key in e for e in data_pe["errors"]), data_pe["errors"])

    def test_passport_jurisdiction_assumed_warning_and_mandatory_risk(self) -> None:
        # Omitted passport_jurisdictions WITHOUT risk -> hard error
        b_no_risk = make_clean_hmt_bundle()
        b_no_risk["trip"].pop("traveler_documents")
        rc1, data1, _o, _e = run_validator(b_no_risk)
        self.assertNotEqual(rc1, 0, data1)
        self.assertTrue(
            any("passport_jurisdiction_assumed" in e for e in data1["errors"]),
            data1["errors"],
        )

        # Omitted passport_jurisdictions WITH risk -> passes normal, emits warning, fails --strict
        b_with_risk = copy.deepcopy(b_no_risk)
        b_with_risk["risks"].append(
            {
                "code": "passport_jurisdiction_assumed",
                "severity": "medium",
                "title": "未声明护照法域，已按出发地 CN 推定",
                "details": "旅客未填写 passport_jurisdictions，已按出发地中国大陆（CN）证件口径评估港澳签注要求。",
            }
        )
        rc2, data2, _o, _e = run_validator(b_with_risk, strict=False)
        self.assertEqual(rc2, 0, data2)
        self.assertIn("passport_jurisdiction_assumed", {w["code"] for w in data2["warnings"]})
        rc2_strict, _d, _o, _e = run_validator(b_with_risk, strict=True)
        self.assertNotEqual(rc2_strict, 0)

    def test_entry_advisories_fields_hmt_split_and_official_provenance(self) -> None:
        # 1. Missing required fields / bad scope / recheck_before_departure != True -> hard error
        mutations = [
            ("jurisdictions", []),
            ("scope", "invalid_scope"),
            ("passport_basis", ""),
            ("policy_summary", ""),
            ("verification_status", "guessed"),
            ("official_portal_url", "not-a-url"),
            ("recheck_before_departure", False),
        ]
        for field, bad_val in mutations:
            b = make_clean_hmt_bundle()
            b["travel_prep"]["entry_advisories"][0][field] = bad_val
            rc, data, _o, _e = run_validator(b)
            self.assertNotEqual(rc, 0, f"bad entry_advisories[0].{field}={bad_val!r} should fail")
            self.assertTrue(any(field in e or "entry_advisories" in e for e in data["errors"]), data["errors"])

        # 2. HMT split: merging HK & MO into one hmt_crossing advisory MUST fail
        b_merged = make_clean_hmt_bundle()
        b_merged["travel_prep"]["entry_advisories"] = [
            {
                **b_merged["travel_prep"]["entry_advisories"][0],
                "jurisdictions": ["HK", "MO"],
            }
        ]
        rc_m, data_m, _o, _e = run_validator(b_merged)
        self.assertNotEqual(rc_m, 0, data_m)
        self.assertTrue(any("hmt_crossing" in e or "MO" in e for e in data_m["errors"]), data_m["errors"])

        # 3. official_source_checked pointing to bundled_reference -> hard error
        b_bundled = make_clean_hmt_bundle()
        b_bundled["travel_prep"]["entry_advisories"][0]["source_id"] = "src-bundled-essentials"
        rc_b, data_b, _o, _e = run_validator(b_bundled)
        self.assertNotEqual(rc_b, 0, data_b)
        self.assertTrue(any("official_source_checked" in e or "entry_official" in e for e in data_b["errors"]), data_b["errors"])

        # 4. official_source_checked with non-official blog/GitHub URL -> hard error
        b_blog = make_clean_hmt_bundle()
        b_blog["travel_prep"]["entry_advisories"][0]["official_portal_url"] = "https://github.com/ilyankou/passport-index-dataset"
        rc_bl, data_bl, _o, _e = run_validator(b_blog)
        self.assertNotEqual(rc_bl, 0, data_bl)
        self.assertTrue(any("official" in e.lower() or "blacklisted" in e.lower() for e in data_bl["errors"]), data_bl["errors"])

        # 5. official_source_checked with third-party travel blog URL -> hard error
        b_blog2 = make_clean_hmt_bundle()
        b_blog2["travel_prep"]["entry_advisories"][0]["official_portal_url"] = "https://my-travel-blog.example.com/hk-visa"
        rc_bl2, data_bl2, _o, _e = run_validator(b_blog2)
        self.assertNotEqual(rc_bl2, 0, data_bl2)
        self.assertTrue(any("official" in e.lower() or "domain" in e.lower() for e in data_bl2["errors"]), data_bl2["errors"])

        # 6. unverified_requires_check asserting guaranteed visa-free entry -> hard error
        b_unv_bad = make_clean_hmt_bundle()
        b_unv_bad["travel_prep"]["entry_advisories"][0]["verification_status"] = "unverified_requires_check"
        b_unv_bad["travel_prep"]["entry_advisories"][0]["policy_summary"] = "中国护照免签可直接入境，无需提前核验。"
        rc_ub, data_ub, _o, _e = run_validator(b_unv_bad)
        self.assertNotEqual(rc_ub, 0, data_ub)

        # 7. unverified_requires_check with honest recheck wording and cs.mfa.gov.cn -> passes --strict
        b_unv_ok = make_clean_hmt_bundle()
        b_unv_ok["travel_prep"]["entry_advisories"][0]["verification_status"] = "unverified_requires_check"
        b_unv_ok["travel_prep"]["entry_advisories"][0]["official_portal_url"] = "https://cs.mfa.gov.cn/"
        b_unv_ok["travel_prep"]["entry_advisories"][0]["policy_summary"] = "签注政策变动较快，出发前请务必通过官方门户复核。"
        rc_uo, data_uo, _o, _e = run_validator(b_unv_ok, strict=True)
        self.assertEqual(rc_uo, 0, data_uo)

    def test_schengen_multicountry_merge_and_third_country_transit_self_transfer_cross_airport(self) -> None:
        # 1. Schengen multi-country merge (FR + CH + IT covered by single scope="schengen_area")
        b_sch = make_clean_idl_bundle()
        paris = {"name_zh": "巴黎", "local_name": "Paris", "jurisdiction": "FR", "timezone": "Europe/Paris"}
        zurich = {"name_zh": "苏黎世", "local_name": "Zurich", "jurisdiction": "CH", "timezone": "Europe/Zurich"}
        milan = {"name_zh": "米兰", "local_name": "Milan", "jurisdiction": "IT", "timezone": "Europe/Rome"}
        b_sch["trip"]["destinations"] = [paris, zurich, milan]
        b_sch["trip"]["border_crossing"] = {
            "type": "international",
            "from_jurisdiction": "CN",
            "to_jurisdiction": "FR",
            "override_reason": None,
        }
        b_sch["sources"].append(
            {
                "id": "src-official-eu-schengen",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "欧盟申根边境与签证官网",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://home-affairs.ec.europa.eu/policies/schengen-borders-and-visa_en",
                "details": "Schengen main destination / first entry application guidance",
            }
        )
        # Complete Schengen merged entry advisory covering FR, CH, IT + US (from flight leg)
        b_sch["travel_prep"]["entry_advisories"] = [
            {
                "title": "申根区多国合并签证核验（法/瑞/意）",
                "jurisdictions": ["FR", "CH", "IT"],
                "scope": "schengen_area",
                "passport_basis": "CN",
                "policy_summary": "按主要停留国/首入国申请申根短期签证，申根区内陆跨境随身携带护照与签证原件。",
                "verification_status": "official_source_checked",
                "official_portal_url": "https://home-affairs.ec.europa.eu/policies/schengen-borders-and-visa_en",
                "source_id": "src-official-eu-schengen",
                "recheck_before_departure": True,
            }
        ]
        rc_sch_ok, data_sch_ok, _o, _e = run_validator(b_sch, strict=True)
        self.assertEqual(rc_sch_ok, 0, data_sch_ok)

        # Missing CH from schengen_area jurisdictions -> hard error
        b_sch_miss = copy.deepcopy(b_sch)
        b_sch_miss["travel_prep"]["entry_advisories"][0]["jurisdictions"] = ["FR", "IT"]
        rc_sm, data_sm, _o, _e = run_validator(b_sch_miss)
        self.assertNotEqual(rc_sm, 0, data_sm)
        self.assertTrue(any("CH" in e for e in data_sm["errors"]), data_sm["errors"])

        # Non-Schengen GB placed inside scope="schengen_area" -> hard error
        b_sch_gb = copy.deepcopy(b_sch)
        b_sch_gb["travel_prep"]["entry_advisories"][0]["jurisdictions"] = ["FR", "CH", "IT", "GB"]
        rc_gb, data_gb, _o, _e = run_validator(b_sch_gb)
        self.assertNotEqual(rc_gb, 0, data_gb)
        self.assertTrue(any("GB" in e and "schengen" in e.lower() for e in data_gb["errors"]), data_gb["errors"])

        # 2. Third-country transit (CN -> SG -> US via multi-segment ticket):
        #    Missing scope="transit" for SG -> hard error
        b_tr = make_clean_idl_bundle()
        b_tr["tickets"][0]["flight_details"] = {
            "stops": 1,
            "is_self_transfer": False,
            "segments": [
                {
                    "carrier": "Singapore Airlines",
                    "service_no": "SQ827",
                    "origin_code": "PVG",
                    "origin_jurisdiction": "CN",
                    "destination_code": "SIN",
                    "destination_jurisdiction": "SG",
                    "depart_at": "2026-10-10T14:30:00+08:00",
                    "arrive_at": "2026-10-10T19:30:00+08:00",
                },
                {
                    "carrier": "Singapore Airlines",
                    "service_no": "SQ38",
                    "origin_code": "SIN",
                    "origin_jurisdiction": "SG",
                    "destination_code": "LAX",
                    "destination_jurisdiction": "US",
                    "depart_at": "2026-10-10T22:40:00+08:00",
                    "arrive_at": "2026-10-10T11:30:00-07:00",
                },
            ],
            "checked_baggage": {"included": True, "allowance": "2x23kg", "extra_fee": None},
            "refund_change_policy": {"status": "verified", "summary": "联程客票可改签"},
        }
        rc_no_tr, data_no_tr, _o, _e = run_validator(b_tr)
        self.assertNotEqual(rc_no_tr, 0, data_no_tr)
        self.assertTrue(any("SG" in e and "transit" in e.lower() for e in data_no_tr["errors"]), data_no_tr["errors"])

        # Adding scope="transit" for SG (non-self-transfer, same airport SIN) -> passes --strict
        b_tr["sources"].append(
            {
                "id": "src-official-ica-sg",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "新加坡移民与关卡局官网",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.ica.gov.sg/enter-transit-depart/transiting-singapore",
                "details": "Singapore transit rules",
            }
        )
        b_tr["travel_prep"]["entry_advisories"].append(
            {
                "title": "新加坡中转过境核验",
                "jurisdictions": ["SG"],
                "scope": "transit",
                "passport_basis": "CN",
                "policy_summary": "联程客票在樟宜机场禁区内中转无需入境；如涉及提行李出境须核验入境及 SG Arrival Card 要求。",
                "verification_status": "official_source_checked",
                "official_portal_url": "https://www.ica.gov.sg/enter-transit-depart/transiting-singapore",
                "source_id": "src-official-ica-sg",
                "recheck_before_departure": True,
            }
        )
        rc_tr_ok, data_tr_ok, _o, _e = run_validator(b_tr, strict=True)
        self.assertEqual(rc_tr_ok, 0, data_tr_ok)

        # 3. Third-country SELF-TRANSFER without transit-visa risk in risks[] -> hard error
        b_st = copy.deepcopy(b_tr)
        b_st["tickets"][0]["flight_details"]["is_self_transfer"] = True
        rc_st_bad, data_st_bad, _o, _e = run_validator(b_st)
        self.assertNotEqual(rc_st_bad, 0, data_st_bad)
        self.assertTrue(any("transit" in e.lower() and "risk" in e.lower() for e in data_st_bad["errors"]), data_st_bad["errors"])

        # Adding transit_visa_required risk -> passes --strict
        b_st["risks"].append(
            {
                "code": "transit_visa_required",
                "severity": "high",
                "title": "新加坡非联程自助中转须核验过境签与提行李入境",
                "details": "非联程中转需办理入境提取托运行李并重新值机，须提前确认新加坡入境/免签资格与 SG Arrival Card。",
            }
        )
        rc_st_ok, data_st_ok, _o, _e = run_validator(b_st, strict=True)
        self.assertEqual(rc_st_ok, 0, data_st_ok)

        # 4. Third-country CROSS-AIRPORT transfer (NRT -> HND in JP, even with is_self_transfer=False) without risk -> hard error
        b_xa = copy.deepcopy(b_tr)
        b_xa["tickets"][0]["flight_details"]["segments"][0]["destination_code"] = "NRT"
        b_xa["tickets"][0]["flight_details"]["segments"][0]["destination_jurisdiction"] = "JP"
        b_xa["tickets"][0]["flight_details"]["segments"][1]["origin_code"] = "HND"
        b_xa["tickets"][0]["flight_details"]["segments"][1]["origin_jurisdiction"] = "JP"
        b_xa["sources"].append(
            {
                "id": "src-official-mofa-jp",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "日本外务省签证官网",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.mofa.go.jp/j_info/visit/visa/",
                "details": "Japan visa and transit entry rules",
            }
        )
        b_xa["travel_prep"]["entry_advisories"][1] = {
            "title": "日本跨机场中转过境签核验",
            "jurisdictions": ["JP"],
            "scope": "transit",
            "passport_basis": "CN",
            "policy_summary": "成田 NRT 至羽田 HND 跨机场中转必须入境日本，须持有效日本签证或过境签。",
            "verification_status": "official_source_checked",
            "official_portal_url": "https://www.mofa.go.jp/j_info/visit/visa/",
            "source_id": "src-official-mofa-jp",
            "recheck_before_departure": True,
        }
        rc_xa_bad, data_xa_bad, _o, _e = run_validator(b_xa)
        self.assertNotEqual(rc_xa_bad, 0, data_xa_bad)
        self.assertTrue(any("cross-airport" in e.lower() or "transit" in e.lower() for e in data_xa_bad["errors"]), data_xa_bad["errors"])

        b_xa["risks"].append(
            {
                "code": "transit_visa_required",
                "severity": "high",
                "title": "东京 NRT -> HND 跨机场中转必须持有效入境/过境签证",
                "details": "跨机场换乘必须入境提取行李并地面转场，未持有效签证将被航司拒绝登机。",
            }
        )
        rc_xa_ok, data_xa_ok, _o, _e = run_validator(b_xa, strict=True)
        self.assertEqual(rc_xa_ok, 0, data_xa_ok)

        # 5. Connected two-leg third-country self-transfer (PVG -> SIN -> LAX) triggers transit + transit_visa_required
        b_conn = make_clean_idl_bundle()
        sin = {"name_zh": "新加坡樟宜机场", "local_name": "Singapore Changi", "jurisdiction": "SG", "timezone": "Asia/Singapore", "code": "SIN"}
        b_conn["tickets"][0]["destination_hub"] = sin
        b_conn["tickets"][0]["arrive_at"] = "2026-10-10T19:30:00+08:00"
        b_conn["tickets"][0]["duration_min"] = 300
        b_conn["tickets"].append(
            {
                "id": "tkt-sin-lax-eb",
                "transport_type": "flight",
                "provider": "Kiwi.com MCP",
                "carrier": "Singapore Airlines",
                "service_no": "SQ38",
                "origin_hub": sin,
                "destination_hub": b_conn["tickets"][1]["origin_hub"],
                "depart_at": "2026-10-10T23:00:00+08:00",
                "arrive_at": "2026-10-10T20:00:00-07:00",
                "duration_min": 720,
                "fare_status": "live_exact",
                "fare": {"amount": "3200", "currency": "CNY"},
                "taxes_included": True,
                "count": 2,
                "source_id": "src-kiwi-flights",
            }
        )
        b_conn["transport_options"][0]["legs"].insert(
            1,
            {
                "id": "leg-out-sin-lax",
                "role": "outbound",
                "mode": "flight",
                "origin": sin,
                "destination": b_conn["tickets"][1]["origin_hub"],
                "border_crossing": {"type": "international", "from_jurisdiction": "SG", "to_jurisdiction": "US"},
                "ticket_id": "tkt-sin-lax-eb",
                "connection": {"is_self_transfer": True, "min_connection_min": 180},
                "day_index": 1,
            },
        )
        rc_c_bad, data_c_bad, _o, _e = run_validator(b_conn)
        self.assertNotEqual(rc_c_bad, 0, data_c_bad)
        self.assertTrue(any("SG" in e and "transit" in e.lower() for e in data_c_bad["errors"]), data_c_bad["errors"])
        self.assertTrue(any("transit_visa_required" in e for e in data_c_bad["errors"]), data_c_bad["errors"])


def make_clean_overseas_drive_bundle() -> dict[str, Any]:
    """Clean Schengen open-jaw driving bundle (Shanghai -> Paris -> Zurich -> Milan, 4 days).

    Exercises Schengen merged Entry Advisory, Driving Advisories (FR/CH/IT), CH Vignette toll_pass,
    ZTL/Crit'Air restricted_driving_zone risk, schengen_internal cross_border_rental_authorization risk,
    and overseas energy_pois with local_name. Passes `--strict` with 0 errors and 0 warnings.
    """
    sh = {"name_zh": "上海", "local_name": "Shanghai", "jurisdiction": "CN", "timezone": "Asia/Shanghai"}
    pvg = {"name_zh": "上海浦东国际机场", "local_name": "Shanghai Pudong Intl", "jurisdiction": "CN", "timezone": "Asia/Shanghai", "code": "PVG"}
    cdg = {"name_zh": "巴黎戴高乐机场", "local_name": "Paris Charles de Gaulle", "jurisdiction": "FR", "timezone": "Europe/Paris", "code": "CDG"}
    paris = {"name_zh": "巴黎", "local_name": "Paris", "jurisdiction": "FR", "timezone": "Europe/Paris"}
    zurich = {"name_zh": "苏黎世", "local_name": "Zurich", "jurisdiction": "CH", "timezone": "Europe/Zurich"}
    milan = {"name_zh": "米兰", "local_name": "Milan", "jurisdiction": "IT", "timezone": "Europe/Rome"}
    mxp = {"name_zh": "米兰马尔彭萨机场", "local_name": "Milan Malpensa", "jurisdiction": "IT", "timezone": "Europe/Rome", "code": "MXP"}
    return {
        "schema_version": "trip_bundle.v2",
        "generated_at": "2026-10-01T08:00:00+08:00",
        "trip": {
            "title": "上海至法瑞意4日申根跨境租车自驾方案",
            "origin": sh,
            "destinations": [paris, zurich, milan],
            "destination": "巴黎、苏黎世、米兰",
            "start_date": "2026-10-10",
            "end_date": "2026-10-13",
            "days": 4,
            "travelers": 2,
            "rooms": 1,
            "currency": "CNY",
            "travel_regions": ["mainland_china", "overseas"],
            "border_crossing": {
                "type": "international",
                "from_jurisdiction": "CN",
                "to_jurisdiction": "FR",
                "override_reason": None,
            },
            "traveler_documents": {
                "passport_jurisdictions": ["CN"],
                "driver_license_jurisdictions": ["CN"],
            },
            "preferences": {
                "budget_tier": "comfort",
                "priority": "balanced",
                "compare_modes": ["flight_rental", "flight_transit"],
            },
        },
        "fx_rates": [
            {
                "base": "EUR",
                "quote": "CNY",
                "rate": "7.8500",
                "rate_date": "2026-10-01",
                "rate_type": "reference_mid",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "source_id": "src-fx-frankfurter",
                "disclaimer": "参考中间汇率。",
            },
            {
                "base": "CHF",
                "quote": "CNY",
                "rate": "8.3200",
                "rate_date": "2026-10-01",
                "rate_type": "reference_mid",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "source_id": "src-fx-frankfurter",
                "disclaimer": "参考中间汇率。",
            },
        ],
        "vehicles": [
            {
                "id": "veh-eu-rental-suv",
                "ownership": "rental",
                "model": "VW Tiguan 1.5 TSI",
                "vehicle_class": "suv",
                "energy_type": "gasoline",
                "usable_range_km": 750,
                "reserve_ratio": 0.2,
                "fuel_consumption_l_per_100km": 7.5,
                "spec_source": "explicit",
                "fuel_price_per_l": {"amount": "1.85", "currency": "EUR"},
                "fuel_price_source_id": "src-official-eu-fuel",
                "rental_terms": {
                    "daily_rate": {"amount": "75", "currency": "EUR"},
                    "rental_days": 4,
                    "one_way_fee": {"amount": "220", "currency": "EUR"},
                    "pickup_place": cdg,
                    "dropoff_place": mxp,
                    "source_id": "src-tripcom-eu-rental",
                },
            }
        ],
        "routes": [
            {
                "id": "route-cdg-paris",
                "mode": "rental_car",
                "origin": cdg,
                "destination": paris,
                "travel_regions": ["overseas"],
                "distance_km": 35,
                "duration_min": 45,
                "toll_status": "confirmed_zero",
                "toll": {"amount": "0", "currency": "EUR"},
                "source_id": "src-here-eu",
            },
            {
                "id": "route-paris-zurich",
                "mode": "rental_car",
                "origin": paris,
                "destination": zurich,
                "travel_regions": ["overseas"],
                "distance_km": 380,
                "duration_min": 250,
                "toll_status": "pass_covered",
                "pass_id": "pass-ch-vignette",
                "source_id": "src-here-eu",
            },
            {
                "id": "route-zurich-milan",
                "mode": "rental_car",
                "origin": zurich,
                "destination": milan,
                "travel_regions": ["overseas"],
                "distance_km": 280,
                "duration_min": 210,
                "toll_status": "provided",
                "toll": {"amount": "18", "currency": "EUR"},
                "source_id": "src-here-eu",
            },
            {
                "id": "route-milan-mxp",
                "mode": "rental_car",
                "origin": milan,
                "destination": mxp,
                "travel_regions": ["overseas"],
                "distance_km": 50,
                "duration_min": 55,
                "toll_status": "provided",
                "toll": {"amount": "5", "currency": "EUR"},
                "source_id": "src-here-eu",
            },
        ],
        "energy_pois": [
            {
                "id": "epoi-ch-gotthard",
                "name_zh": "圣哥达服务区加油站",
                "local_name": "Gotthard Raststätte Agrola",
                "kind": "gas_station",
                "route_id": "route-zurich-milan",
                "km_marker": 95,
                "coords": {"lat": 46.842, "lon": 8.634},
                "source_id": "src-here-eu",
            }
        ],
        "tickets": [
            {
                "id": "tkt-pvg-cdg-out",
                "transport_type": "flight",
                "provider": "Kiwi.com MCP",
                "carrier": "Air France",
                "service_no": "AF117",
                "origin_hub": pvg,
                "destination_hub": cdg,
                "depart_at": "2026-10-10T09:00:00+08:00",
                "arrive_at": "2026-10-10T15:00:00+02:00",
                "duration_min": 720,
                "fare_status": "live_exact",
                "fare": {"amount": "3800", "currency": "CNY"},
                "taxes_included": True,
                "count": 2,
                "source_id": "src-kiwi-eu",
                "flight_details": {
                    "stops": 0,
                    "is_self_transfer": False,
                    "checked_baggage": {"included": True, "allowance": "23kg", "extra_fee": None},
                    "refund_change_policy": {"status": "verified", "summary": "起飞前可改签补差价"},
                },
            },
            {
                "id": "tkt-mxp-pvg-ret",
                "transport_type": "flight",
                "provider": "Kiwi.com MCP",
                "carrier": "Air China",
                "service_no": "CA950",
                "origin_hub": mxp,
                "destination_hub": pvg,
                "depart_at": "2026-10-13T12:30:00+02:00",
                "arrive_at": "2026-10-14T05:30:00+08:00",
                "duration_min": 660,
                "fare_status": "live_exact",
                "fare": {"amount": "3900", "currency": "CNY"},
                "taxes_included": True,
                "count": 2,
                "source_id": "src-kiwi-eu",
                "flight_details": {
                    "stops": 0,
                    "is_self_transfer": False,
                    "checked_baggage": {"included": True, "allowance": "23kg", "extra_fee": None},
                    "refund_change_policy": {"status": "verified", "summary": "起飞前可改签补差价"},
                },
            },
        ],
        "hotels": [
            {
                "id": "hotel-paris-01",
                "city": "巴黎",
                "jurisdiction": "FR",
                "name": "巴黎环城外围酒店",
                "local_name": "Paris Porte Hotel",
                "address": "Paris, France",
                "check_in": "2026-10-10",
                "check_out": "2026-10-11",
                "nights": 1,
                "rooms": 1,
                "nightly_rate": {"amount": "180", "currency": "EUR"},
                "coords": {"lat": 48.856, "lon": 2.352},
                "parking_note": "酒店配地下付费车库 25 EUR/晚，取车确认 Crit'Air 环保贴。",
                "source_id": "src-tripcom-eu-hotel",
                "poi_source_id": "src-here-eu",
            },
            {
                "id": "hotel-zurich-01",
                "city": "苏黎世",
                "jurisdiction": "CH",
                "name": "苏黎世湖畔酒店",
                "local_name": "Zurich Lake Hotel",
                "address": "Zurich, Switzerland",
                "check_in": "2026-10-11",
                "check_out": "2026-10-12",
                "nights": 1,
                "rooms": 1,
                "nightly_rate": {"amount": "240", "currency": "CHF"},
                "coords": {"lat": 47.376, "lon": 8.541},
                "parking_note": "酒店室内车库 30 CHF/晚。",
                "source_id": "src-tripcom-eu-hotel",
                "poi_source_id": "src-here-eu",
            },
            {
                "id": "hotel-milan-01",
                "city": "米兰",
                "jurisdiction": "IT",
                "name": "米兰外环酒店",
                "local_name": "Milan Ring Hotel",
                "address": "Milan, Italy",
                "check_in": "2026-10-12",
                "check_out": "2026-10-13",
                "nights": 1,
                "rooms": 1,
                "nightly_rate": {"amount": "170", "currency": "EUR"},
                "coords": {"lat": 45.464, "lon": 9.190},
                "parking_note": "酒店位于 Area C / ZTL 外围，自带停车位 20 EUR/晚。",
                "source_id": "src-tripcom-eu-hotel",
                "poi_source_id": "src-here-eu",
            },
        ],
        "transport_options": [
            {
                "id": "opt-flight-rental",
                "name": "直飞+法瑞意跨境租车自驾",
                "template": "flight_rental",
                "applicability": "applicable",
                "passes": [
                    {
                        "id": "pass-ch-vignette",
                        "kind": "toll_pass",
                        "name": "瑞士年度电子高速贴 e-Vignette",
                        "cost": {"amount": "40", "currency": "CHF"},
                        "source_id": "src-official-ch-astra",
                    }
                ],
                "legs": [
                    {
                        "id": "leg-pvg-cdg",
                        "role": "outbound",
                        "mode": "flight",
                        "origin": pvg,
                        "destination": cdg,
                        "border_crossing": {"type": "international", "from_jurisdiction": "CN", "to_jurisdiction": "FR"},
                        "ticket_id": "tkt-pvg-cdg-out",
                        "day_index": 1,
                    },
                    {
                        "id": "leg-drive-paris",
                        "role": "in_destination",
                        "mode": "rental_car",
                        "origin": cdg,
                        "destination": paris,
                        "border_crossing": {"type": "none", "from_jurisdiction": "FR", "to_jurisdiction": "FR"},
                        "route_id": "route-cdg-paris",
                        "vehicle_id": "veh-eu-rental-suv",
                        "day_index": 1,
                    },
                    {
                        "id": "leg-drive-fr-ch",
                        "role": "intercity",
                        "mode": "rental_car",
                        "origin": paris,
                        "destination": zurich,
                        "border_crossing": {"type": "schengen_internal", "from_jurisdiction": "FR", "to_jurisdiction": "CH"},
                        "route_id": "route-paris-zurich",
                        "vehicle_id": "veh-eu-rental-suv",
                        "day_index": 2,
                    },
                    {
                        "id": "leg-drive-ch-it",
                        "role": "intercity",
                        "mode": "rental_car",
                        "origin": zurich,
                        "destination": milan,
                        "border_crossing": {"type": "schengen_internal", "from_jurisdiction": "CH", "to_jurisdiction": "IT"},
                        "route_id": "route-zurich-milan",
                        "vehicle_id": "veh-eu-rental-suv",
                        "day_index": 3,
                    },
                    {
                        "id": "leg-drive-milan-mxp",
                        "role": "airport_transfer",
                        "mode": "rental_car",
                        "origin": milan,
                        "destination": mxp,
                        "border_crossing": {"type": "none", "from_jurisdiction": "IT", "to_jurisdiction": "IT"},
                        "route_id": "route-milan-mxp",
                        "vehicle_id": "veh-eu-rental-suv",
                        "day_index": 4,
                    },
                    {
                        "id": "leg-mxp-pvg",
                        "role": "return",
                        "mode": "flight",
                        "origin": mxp,
                        "destination": pvg,
                        "border_crossing": {"type": "international", "from_jurisdiction": "IT", "to_jurisdiction": "CN"},
                        "ticket_id": "tkt-mxp-pvg-ret",
                        "day_index": 4,
                    },
                ],
            },
            {
                "id": "opt-flight-transit",
                "name": "直飞+欧洲高铁",
                "template": "flight_transit",
                "applicability": "not_applicable",
                "not_applicable_reason": "本次聚焦阿尔卑斯公路自驾体验，高铁方案作为对照未采纳。",
                "legs": [],
            },
        ],
        "daily_plan_option_id": "opt-flight-rental",
        "cost_inputs": {
            "parking_per_day": {"amount": "25", "currency": "EUR"},
        },
        "cost_comparison": {
            "schema_version": "cost_comparison.v2",
            "settlement_currency": "CNY",
            "recommended_option_id": "opt-flight-rental",
            "recommendation_status": "recommended",
            "options": [
                {
                    "option_id": "opt-flight-rental",
                    "status": "complete",
                    "total_settlement": "26500.00",
                    "components": {
                        "tickets": "15400.00",
                        "lodging": "4744.30",
                        "car_rental": "4082.00",
                        "fuel_or_charge": "812.00",
                        "tolls": "180.55",
                        "passes": "332.80",
                        "parking": "785.00",
                    },
                },
                {
                    "option_id": "opt-flight-transit",
                    "status": "not_applicable",
                    "not_applicable_reason": "本次聚焦阿尔卑斯公路自驾体验，高铁方案作为对照未采纳。",
                },
            ],
        },
        "travel_prep": {
            "disclaimer": "以上入境签证、申根规则与境外自驾交规仅供参考，出发前请务必向目的地官方政府/交通网站及承运航司复核最新规定。",
            "entry_advisories": [
                {
                    "title": "申根区多国签证核验（法/瑞/意）",
                    "jurisdictions": ["FR", "CH", "IT"],
                    "scope": "schengen_area",
                    "passport_basis": "CN",
                    "policy_summary": "按主要停留国或首入国申请申根 C 类签证；法瑞意申根区内自驾跨境随身携带护照与签证原件。",
                    "verification_status": "official_source_checked",
                    "official_portal_url": "https://home-affairs.ec.europa.eu/policies/schengen-borders-and-visa_en",
                    "source_id": "src-official-eu-schengen",
                    "recheck_before_departure": True,
                }
            ],
            "driving_advisories": [
                {
                    "jurisdiction": "FR",
                    "jurisdiction_name": "法国",
                    "license_basis": "CN",
                    "eligibility_status": "bilateral_mutual_recognition",
                    "required_documents": ["中国大陆驾照原件", "法国官方认可法文翻译件", "护照原件", "主驾实体国际信用卡"],
                    "traffic_side": "RHT",
                    "speed_unit": "kmh",
                    "toll_system": {
                        "schemes": ["distance_toll", "electronic_toll"],
                        "summary": "法国高速公路采用分段计费 Péage 收费站与部分 Flux Libre 电子收费。",
                        "payment_guidance": "刷芯片信用卡或现金缴费；无栅栏自由流路段 72 小时内线上补缴。",
                    },
                    "restricted_zones": {
                        "has_zones": True,
                        "summary": "巴黎等城市设 Crit'Air ZFE 低排放区，须确认租赁车辆已贴有效环保标识。",
                    },
                    "parking_rules_summary": "巴黎市区优先使用地下公共车库或酒店车库。",
                    "official_portal_url": "https://www.securite-routiere.gouv.fr/",
                    "source_id": "src-official-fr-road",
                    "recheck_before_departure": True,
                },
                {
                    "jurisdiction": "CH",
                    "jurisdiction_name": "瑞士",
                    "license_basis": "CN",
                    "eligibility_status": "unilateral_conditional",
                    "required_documents": ["中国大陆驾照原件", "官方认可翻译件", "护照原件", "主驾实体国际信用卡"],
                    "traffic_side": "RHT",
                    "speed_unit": "kmh",
                    "toll_system": {
                        "schemes": ["vignette"],
                        "summary": "瑞士高速公路强制要求购买年度电子高速贴（e-Vignette，CHF 40）。",
                        "payment_guidance": "取车确认或通过瑞士联邦海关官网绑定车牌购买 e-Vignette。",
                    },
                    "restricted_zones": {
                        "has_zones": False,
                        "summary": "瑞士无全国性 ZTL，但老城区部分步行街禁止机动车驶入。",
                    },
                    "parking_rules_summary": "白色车位付费、蓝色车位须置放停车计时盘。",
                    "official_portal_url": "https://www.astra.admin.ch/",
                    "source_id": "src-official-ch-astra",
                    "recheck_before_departure": True,
                },
                {
                    "jurisdiction": "IT",
                    "jurisdiction_name": "意大利",
                    "license_basis": "CN",
                    "eligibility_status": "unilateral_conditional",
                    "required_documents": ["中国大陆驾照原件", "领事认证/宣誓意大利文翻译件", "护照原件", "主驾实体国际信用卡"],
                    "traffic_side": "RHT",
                    "speed_unit": "kmh",
                    "toll_system": {
                        "schemes": ["distance_toll", "congestion_charge"],
                        "summary": "意大利 Autostrada 按里程收费，米兰市中心另设 Area C 拥堵收费区。",
                        "payment_guidance": "高速避开黄色 Telepass 专用道，走白色/蓝色现金刷卡车道。",
                    },
                    "restricted_zones": {
                        "has_zones": True,
                        "summary": "米兰、佛罗伦萨等老城严禁误入 ZTL 限行区及 Area C 拥堵区。",
                    },
                    "parking_rules_summary": "白线免费、蓝线付费、黄线居民专用禁停。",
                    "official_portal_url": "https://www.mit.gov.it/",
                    "source_id": "src-official-it-mit",
                    "recheck_before_departure": True,
                },
            ],
            "practical_essentials": {
                "payments": "法国/意大利使用 EUR，瑞士使用 CHF，Visa/Mastercard 芯片卡通用。",
                "connectivity": "欧洲多国 eSIM（务必确认含非欧盟瑞士漫游流量）。",
                "power_and_plugs": "法/意欧标 Type C/E/L，瑞士 Type J 三脚圆插，230V/50Hz。",
                "emergency_and_local_rules": "全欧通用紧急电话 112；车内须备反光背心与三角警示牌。",
                "source_id": "src-bundled-eu",
            },
        },
        "daily_plans": [
            {
                "day_index": 1,
                "date": "2026-10-10",
                "timezone": "Europe/Paris",
                "base_place": paris,
                "leg_ids": ["leg-pvg-cdg", "leg-drive-paris"],
                "weather": {
                    "forecast_date": "2026-10-10",
                    "coverage_status": "exact",
                    "summary": "多云，11-18°C",
                    "source_id": "src-openmeteo-eu",
                },
                "lodging": {
                    "type": "hotel",
                    "hotel_id": "hotel-paris-01",
                    "name": "巴黎环城外围酒店",
                    "coords": {"lat": 48.856, "lon": 2.352},
                    "source_id": "src-tripcom-eu-hotel",
                },
                "driving": {"route_id": "route-cdg-paris", "summary": "戴高乐机场取车驶入巴黎酒店车库（35 km）"},
                "energy": {"conclusion": "满油取车，本日仅 35 km 无需加油。", "source_ids": ["src-here-eu"]},
                "timeline": [
                    {
                        "time": "06:30-09:00",
                        "timezone": "Asia/Shanghai",
                        "kind": "buffer",
                        "leg_id": "leg-pvg-cdg",
                        "activity": "浦东机场国际值机与边检",
                        "source_id": "src-kiwi-eu",
                    },
                    {
                        "time": "09:00-15:00",
                        "timezone": "Asia/Shanghai",
                        "end_timezone": "Europe/Paris",
                        "end_day_offset": 0,
                        "kind": "transport",
                        "leg_id": "leg-pvg-cdg",
                        "ticket_id": "tkt-pvg-cdg-out",
                        "activity": "航班 AF117 上海浦东 -> 巴黎戴高乐",
                        "source_id": "src-kiwi-eu",
                    },
                    {
                        "time": "15:00-16:00",
                        "kind": "buffer",
                        "leg_id": "leg-pvg-cdg",
                        "activity": "CDG 申根入境边检与提取行李",
                        "source_id": "src-kiwi-eu",
                    },
                    {
                        "time": "16:00-16:30",
                        "kind": "buffer",
                        "leg_id": "leg-drive-paris",
                        "activity": "机场租车门店办理跨境授权与验车取车",
                        "source_id": "src-tripcom-eu-rental",
                    },
                    {
                        "time": "16:30-17:15",
                        "kind": "transport",
                        "leg_id": "leg-drive-paris",
                        "activity": "驾车前往巴黎外围酒店停车办理入住",
                        "source_id": "src-here-eu",
                    },
                ],
                "food_recommendations": [
                    {
                        "name": "巴黎小酒馆",
                        "local_name": "Bistro Parisien",
                        "category": "法餐",
                        "area_or_address": "Paris, France",
                        "reason": "经典油封鸭与洋葱汤",
                        "source_id": "src-here-eu",
                        "poi_source_id": "src-here-eu",
                    }
                ],
                "notes": ["酒店配地下车库停车，进城避开 Crit'Air 限行区。"],
            },
            {
                "day_index": 2,
                "date": "2026-10-11",
                "timezone": "Europe/Zurich",
                "base_place": zurich,
                "leg_ids": ["leg-drive-fr-ch"],
                "weather": {
                    "forecast_date": "2026-10-11",
                    "coverage_status": "exact",
                    "summary": "晴，9-16°C",
                    "source_id": "src-openmeteo-eu",
                },
                "lodging": {
                    "type": "hotel",
                    "hotel_id": "hotel-zurich-01",
                    "name": "苏黎世湖畔酒店",
                    "coords": {"lat": 47.376, "lon": 8.541},
                    "source_id": "src-tripcom-eu-hotel",
                },
                "driving": {"route_id": "route-paris-zurich", "summary": "巴黎跨境自驾至苏黎世（380 km，已购瑞士电子高速贴）"},
                "energy": {"conclusion": "累计行驶 415 km（续航余量充足），建议次日圣哥达服务区补油。", "source_ids": ["src-here-eu"]},
                "timeline": [
                    {
                        "time": "09:00-13:10",
                        "kind": "transport",
                        "leg_id": "leg-drive-fr-ch",
                        "activity": "自驾巴黎 -> 苏黎世（过境确认 e-Vignette）",
                        "source_id": "src-here-eu",
                    },
                    {
                        "time": "15:00-17:00",
                        "kind": "sightseeing",
                        "area": "Zurich Altstadt",
                        "coords": {"lat": 47.371, "lon": 8.542},
                        "activity": "苏黎世老城与班霍夫大街漫步",
                        "source_id": "src-here-eu",
                    },
                ],
                "food_recommendations": [
                    {
                        "name": "军械库餐厅",
                        "local_name": "Zeughauskeller",
                        "category": "瑞士菜",
                        "area_or_address": "Bahnhofstrasse 28A, Zurich",
                        "reason": "传统苏黎世小牛肉",
                        "source_id": "src-here-eu",
                        "poi_source_id": "src-here-eu",
                    }
                ],
                "notes": ["苏黎世酒店配地下车库停车，老城步行游览。"],
            },
            {
                "day_index": 3,
                "date": "2026-10-12",
                "timezone": "Europe/Rome",
                "base_place": milan,
                "leg_ids": ["leg-drive-ch-it"],
                "weather": {
                    "forecast_date": "2026-10-12",
                    "coverage_status": "exact",
                    "summary": "晴，12-20°C",
                    "source_id": "src-openmeteo-eu",
                },
                "lodging": {
                    "type": "hotel",
                    "hotel_id": "hotel-milan-01",
                    "name": "米兰外环酒店",
                    "coords": {"lat": 45.464, "lon": 9.190},
                    "source_id": "src-tripcom-eu-hotel",
                },
                "driving": {"route_id": "route-zurich-milan", "summary": "苏黎世经圣哥达隧道自驾至米兰（280 km）"},
                "energy": {"conclusion": "途中在圣哥达服务区加油站（Gotthard Raststätte Agrola）满油补给。", "source_ids": ["src-here-eu"]},
                "timeline": [
                    {
                        "time": "09:30-13:00",
                        "kind": "transport",
                        "leg_id": "leg-drive-ch-it",
                        "activity": "自驾苏黎世 -> 米兰（途中圣哥达服务区加油）",
                        "source_id": "src-here-eu",
                    },
                    {
                        "time": "15:00-17:30",
                        "kind": "sightseeing",
                        "area": "Duomo",
                        "coords": {"lat": 45.464, "lon": 9.191},
                        "activity": "米兰大教堂与埃马努埃莱二世长廊",
                        "source_id": "src-here-eu",
                    },
                ],
                "food_recommendations": [
                    {
                        "name": "米兰传统小馆",
                        "local_name": "Trattoria Milanese",
                        "category": "意大利菜",
                        "area_or_address": "Via Santa Marta, Milan",
                        "reason": "招牌藏红花炖饭与炸小牛排",
                        "source_id": "src-here-eu",
                        "poi_source_id": "src-here-eu",
                    }
                ],
                "notes": ["车辆停放外环酒店车库，严禁误入米兰 ZTL / Area C 限行区。"],
            },
            {
                "day_index": 4,
                "date": "2026-10-13",
                "timezone": "Europe/Rome",
                "base_place": milan,
                "leg_ids": ["leg-drive-milan-mxp", "leg-mxp-pvg"],
                "weather": {
                    "forecast_date": "2026-10-13",
                    "coverage_status": "exact",
                    "summary": "多云，12-19°C",
                    "source_id": "src-openmeteo-eu",
                },
                "lodging": {
                    "type": "return_home",
                    "leg_id": "leg-mxp-pvg",
                    "name": "国际夜航返沪",
                    "source_id": "src-kiwi-eu",
                },
                "driving": {"route_id": "route-milan-mxp", "summary": "米兰酒店满油还车至马尔彭萨机场（50 km）"},
                "energy": {"conclusion": "机场外加油站满油还车。", "source_ids": ["src-here-eu"]},
                "timeline": [
                    {
                        "time": "08:30-09:25",
                        "kind": "transport",
                        "leg_id": "leg-drive-milan-mxp",
                        "activity": "驾车前往米兰马尔彭萨机场满油还车",
                        "source_id": "src-here-eu",
                    },
                    {
                        "time": "09:25-09:45",
                        "kind": "buffer",
                        "leg_id": "leg-drive-milan-mxp",
                        "activity": "租车门店验车还车",
                        "source_id": "src-tripcom-eu-rental",
                    },
                    {
                        "time": "09:45-12:30",
                        "kind": "buffer",
                        "leg_id": "leg-mxp-pvg",
                        "activity": "MXP 退税、国际值机与出境边检",
                        "source_id": "src-kiwi-eu",
                    },
                    {
                        "time": "12:30-05:30",
                        "end_timezone": "Asia/Shanghai",
                        "end_day_offset": 1,
                        "kind": "transport",
                        "leg_id": "leg-mxp-pvg",
                        "ticket_id": "tkt-mxp-pvg-ret",
                        "activity": "航班 CA950 米兰马尔彭萨 -> 上海浦东",
                        "source_id": "src-kiwi-eu",
                    },
                    {
                        "time": "05:30-06:30",
                        "timezone": "Asia/Shanghai",
                        "day_offset": 1,
                        "kind": "buffer",
                        "leg_id": "leg-mxp-pvg",
                        "activity": "浦东机场入境边检与提取行李返家",
                        "source_id": "src-kiwi-eu",
                    },
                ],
                "food_recommendations": [],
                "notes": ["满油还车并留存最后一次加油小票。"],
            },
        ],
        "risks": [
            {
                "code": "option_not_applicable",
                "option_id": "opt-flight-transit",
                "severity": "info",
                "title": "高铁对照方案未采纳",
                "details": "本次行程侧重阿尔卑斯公路自驾，高铁方案标记为 not_applicable。",
            },
            {
                "code": "restricted_driving_zone",
                "severity": "high",
                "title": "巴黎 Crit'Air 与米兰 ZTL / Area C 限行区高额罚单风险",
                "details": "进入巴黎前确认环保贴，米兰市区车辆须停在外环车库，切勿驶入 ZTL 与 Area C。",
            },
            {
                "code": "cross_border_rental_authorization",
                "severity": "high",
                "title": "法瑞意跨境租车须提前获取书面跨境授权与异地还车确认",
                "details": "即使在申根区内，租车跨越 FR -> CH -> IT 亦须提前向租车公司申报跨境许可与跨境保险覆盖。",
            },
        ],
        "sources": [
            {
                "id": "src-kiwi-eu",
                "provider": "Kiwi.com MCP",
                "provider_id": "kiwi_flights",
                "label": "Kiwi 欧线开口程直飞报价",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "AF117 PVG->CDG / CA950 MXP->PVG",
            },
            {
                "id": "src-here-eu",
                "provider": "HERE Maps",
                "provider_id": "here_maps",
                "label": "HERE 欧洲路线、过路费与 POI",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "© HERE",
                "details": "Paris/Zurich/Milan routes, tolls and POIs, © HERE",
            },
            {
                "id": "src-fx-frankfurter",
                "provider": "Frankfurter (ECB)",
                "provider_id": "frankfurter",
                "label": "Frankfurter v2 欧元瑞郎汇率快照",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "EUR/CNY=7.8500, CHF/CNY=8.3200",
            },
            {
                "id": "src-tripcom-eu-hotel",
                "provider": "Trip.com snapshot",
                "provider_id": "tripcom_snapshot",
                "label": "法瑞意酒店报价快照",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "Paris/Zurich/Milan hotel quotes",
            },
            {
                "id": "src-tripcom-eu-rental",
                "provider": "Trip.com snapshot",
                "provider_id": "tripcom_snapshot",
                "label": "法瑞意异地租车报价快照",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "CDG pickup -> MXP dropoff SUV 4 days",
            },
            {
                "id": "src-official-eu-fuel",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "欧盟周报油价参考",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://energy.ec.europa.eu/",
                "details": "EU gasoline 1.85 EUR/L",
            },
            {
                "id": "src-openmeteo-eu",
                "provider": "Open-Meteo",
                "provider_id": "open_meteo",
                "label": "Open-Meteo 法瑞意天气预报",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
                "covered_dates": ["2026-10-10", "2026-10-11", "2026-10-12", "2026-10-13"],
                "details": "Weather data by Open-Meteo.com (CC BY 4.0)",
            },
            {
                "id": "src-official-eu-schengen",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "欧盟申根边境与签证官网",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://home-affairs.ec.europa.eu/policies/schengen-borders-and-visa_en",
                "details": "EU Schengen visa official rules",
            },
            {
                "id": "src-official-fr-road",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "法国道路安全官网",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.securite-routiere.gouv.fr/",
                "details": "France mutual recognition and Crit'Air rules",
            },
            {
                "id": "src-official-ch-astra",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "瑞士联邦公路局 ASTRA 官网",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.astra.admin.ch/",
                "details": "Switzerland e-Vignette and driving rules",
            },
            {
                "id": "src-official-it-mit",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "意大利交通部 MIT 官网",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.mit.gov.it/",
                "details": "Italy ZTL and Autostrada driving rules",
            },
            {
                "id": "src-bundled-eu",
                "provider": "Bundled reference",
                "provider_id": "bundled_reference",
                "label": "欧洲申根实用信息基线",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "欧洲支付、漫游、插头与 112 急救信息",
            },
        ],
    }


def _make_jp_drive_bundle(license_jurs: list[str] | None) -> dict[str, Any]:
    """Helper building a CN -> JP flight_rental bundle to test CN redline vs HK/MO IDP pass."""
    b = make_clean_overseas_drive_bundle()
    tokyo = {"name_zh": "东京", "local_name": "Tokyo", "jurisdiction": "JP", "timezone": "Asia/Tokyo"}
    nrt = {"name_zh": "成田国际机场", "local_name": "Narita Intl", "jurisdiction": "JP", "timezone": "Asia/Tokyo", "code": "NRT"}
    pvg = b["tickets"][0]["origin_hub"]
    b["trip"]["destinations"] = [tokyo]
    b["trip"]["destination"] = "东京"
    b["trip"]["start_date"] = "2026-10-10"
    b["trip"]["end_date"] = "2026-10-11"
    b["trip"]["days"] = 2
    b["trip"]["border_crossing"] = {"type": "international", "from_jurisdiction": "CN", "to_jurisdiction": "JP", "override_reason": None}
    if license_jurs is None:
        b["trip"]["traveler_documents"] = {"passport_jurisdictions": ["CN"]}
    else:
        b["trip"]["traveler_documents"] = {
            "passport_jurisdictions": ["CN"],
            "driver_license_jurisdictions": license_jurs,
        }
    b["fx_rates"] = [
        {
            "base": "JPY",
            "quote": "CNY",
            "rate": "0.0472",
            "rate_date": "2026-10-01",
            "rate_type": "reference_mid",
            "retrieved_at": "2026-10-01T08:00:00+08:00",
            "source_id": "src-fx-frankfurter",
            "disclaimer": "参考中间汇率。",
        }
    ]
    b["routes"] = [
        {
            "id": "route-nrt-tokyo",
            "mode": "rental_car",
            "origin": nrt,
            "destination": tokyo,
            "travel_regions": ["overseas"],
            "distance_km": 68,
            "duration_min": 70,
            "toll_status": "provided",
            "toll": {"amount": "2400", "currency": "JPY"},
            "source_id": "src-here-eu",
        },
        {
            "id": "route-tokyo-nrt",
            "mode": "rental_car",
            "origin": tokyo,
            "destination": nrt,
            "travel_regions": ["overseas"],
            "distance_km": 68,
            "duration_min": 70,
            "toll_status": "provided",
            "toll": {"amount": "2400", "currency": "JPY"},
            "source_id": "src-here-eu",
        },
    ]
    b["energy_pois"] = []
    b["tickets"] = [
        {
            "id": "tkt-pvg-nrt",
            "transport_type": "flight",
            "provider": "Kiwi.com MCP",
            "carrier": "ANA",
            "service_no": "NH920",
            "origin_hub": pvg,
            "destination_hub": nrt,
            "depart_at": "2026-10-10T10:00:00+08:00",
            "arrive_at": "2026-10-10T14:00:00+09:00",
            "duration_min": 180,
            "fare_status": "live_exact",
            "fare": {"amount": "1800", "currency": "CNY"},
            "taxes_included": True,
            "count": 2,
            "source_id": "src-kiwi-eu",
            "flight_details": {"stops": 0, "is_self_transfer": False, "refund_change_policy": {"status": "verified", "summary": "可改签"}},
        },
        {
            "id": "tkt-nrt-pvg",
            "transport_type": "flight",
            "provider": "Kiwi.com MCP",
            "carrier": "ANA",
            "service_no": "NH919",
            "origin_hub": nrt,
            "destination_hub": pvg,
            "depart_at": "2026-10-11T16:00:00+09:00",
            "arrive_at": "2026-10-11T18:30:00+08:00",
            "duration_min": 210,
            "fare_status": "live_exact",
            "fare": {"amount": "1800", "currency": "CNY"},
            "taxes_included": True,
            "count": 2,
            "source_id": "src-kiwi-eu",
            "flight_details": {"stops": 0, "is_self_transfer": False, "refund_change_policy": {"status": "verified", "summary": "可改签"}},
        },
    ]
    b["hotels"] = [
        {
            "id": "hotel-tokyo-01",
            "city": "东京",
            "jurisdiction": "JP",
            "name": "东京湾酒店",
            "local_name": "Tokyo Bay Hotel",
            "address": "Tokyo, Japan",
            "check_in": "2026-10-10",
            "check_out": "2026-10-11",
            "nights": 1,
            "rooms": 1,
            "nightly_rate": {"amount": "22000", "currency": "JPY"},
            "coords": {"lat": 35.632, "lon": 139.776},
            "parking_note": "酒店配机械车库 2000 JPY/晚。",
            "source_id": "src-tripcom-eu-hotel",
            "poi_source_id": "src-here-eu",
        }
    ]
    b["transport_options"][0]["passes"] = []
    b["transport_options"][0]["legs"] = [
        {
            "id": "leg-pvg-nrt",
            "role": "outbound",
            "mode": "flight",
            "origin": pvg,
            "destination": nrt,
            "border_crossing": {"type": "international", "from_jurisdiction": "CN", "to_jurisdiction": "JP"},
            "ticket_id": "tkt-pvg-nrt",
            "day_index": 1,
        },
        {
            "id": "leg-nrt-tokyo-drv",
            "role": "airport_transfer",
            "mode": "rental_car",
            "origin": nrt,
            "destination": tokyo,
            "border_crossing": {"type": "none", "from_jurisdiction": "JP", "to_jurisdiction": "JP"},
            "route_id": "route-nrt-tokyo",
            "vehicle_id": "veh-eu-rental-suv",
            "day_index": 1,
        },
        {
            "id": "leg-tokyo-nrt-drv",
            "role": "airport_transfer",
            "mode": "rental_car",
            "origin": tokyo,
            "destination": nrt,
            "border_crossing": {"type": "none", "from_jurisdiction": "JP", "to_jurisdiction": "JP"},
            "route_id": "route-tokyo-nrt",
            "vehicle_id": "veh-eu-rental-suv",
            "day_index": 2,
        },
        {
            "id": "leg-nrt-pvg",
            "role": "return",
            "mode": "flight",
            "origin": nrt,
            "destination": pvg,
            "border_crossing": {"type": "international", "from_jurisdiction": "JP", "to_jurisdiction": "CN"},
            "ticket_id": "tkt-nrt-pvg",
            "day_index": 2,
        },
    ]
    b["sources"].extend(
        [
            {
                "id": "src-official-mofa-jp",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "日本外务省官网",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.mofa.go.jp/j_info/visit/visa/",
                "details": "Japan official visa guidance",
            },
            {
                "id": "src-official-npa-jp",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "日本警察厅驾照官网",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.npa.go.jp/english/index.html",
                "details": "Japan 1949 Geneva IDP driving rules",
            },
        ]
    )
    b["travel_prep"]["entry_advisories"] = [
        {
            "title": "日本旅游签证核验",
            "jurisdictions": ["JP"],
            "scope": "destination",
            "passport_basis": "CN",
            "policy_summary": "中国大陆护照赴日须提前办理日本单次或多次旅游签证并建议填报 Visit Japan Web。",
            "verification_status": "official_source_checked",
            "official_portal_url": "https://www.mofa.go.jp/j_info/visit/visa/",
            "source_id": "src-official-mofa-jp",
            "recheck_before_departure": True,
        }
    ]
    b["travel_prep"]["driving_advisories"] = [
        {
            "jurisdiction": "JP",
            "jurisdiction_name": "日本",
            "license_basis": "HK",
            "eligibility_status": "idp_required",
            "required_documents": ["HK 驾照原件", "HK 签发 1949 日内瓦公约 IDP 原件", "护照原件", "主驾实体信用卡"],
            "traffic_side": "LHT",
            "speed_unit": "kmh",
            "toll_system": {
                "schemes": ["distance_toll", "electronic_toll"],
                "summary": "日本高速公路按里程收费，支持 ETC 卡与一般人工车道。",
                "payment_guidance": "建议向租车门店加租 ETC 卡并走 ETC/一般通用车道。",
            },
            "restricted_zones": {"has_zones": False, "summary": "日本无全国性 ZTL 限行区。"},
            "parking_rules_summary": "严禁路边违停，使用投币停车场或酒店立体车库。",
            "official_portal_url": "https://www.npa.go.jp/english/index.html",
            "source_id": "src-official-npa-jp",
            "recheck_before_departure": True,
        }
    ]
    b["daily_plans"] = [
        {
            "day_index": 1,
            "date": "2026-10-10",
            "timezone": "Asia/Tokyo",
            "base_place": tokyo,
            "leg_ids": ["leg-pvg-nrt", "leg-nrt-tokyo-drv"],
            "weather": {
                "forecast_date": "2026-10-10",
                "coverage_status": "exact",
                "summary": "晴，16-22°C",
                "source_id": "src-openmeteo-eu",
            },
            "lodging": {
                "type": "hotel",
                "hotel_id": "hotel-tokyo-01",
                "name": "东京湾酒店",
                "coords": {"lat": 35.632, "lon": 139.776},
                "source_id": "src-tripcom-eu-hotel",
            },
            "driving": {"route_id": "route-nrt-tokyo", "summary": "成田取车靠左行驶前往东京湾酒店（68 km，注意右舵适应）"},
            "energy": {"conclusion": "满油取车，本日 68 km 无需加油。", "source_ids": ["src-here-eu"]},
            "timeline": [
                {
                    "time": "07:30-10:00",
                    "timezone": "Asia/Shanghai",
                    "kind": "buffer",
                    "leg_id": "leg-pvg-nrt",
                    "activity": "浦东机场国际值机与边检",
                    "source_id": "src-kiwi-eu",
                },
                {
                    "time": "10:00-14:00",
                    "timezone": "Asia/Shanghai",
                    "end_timezone": "Asia/Tokyo",
                    "end_day_offset": 0,
                    "kind": "transport",
                    "leg_id": "leg-pvg-nrt",
                    "ticket_id": "tkt-pvg-nrt",
                    "activity": "航班 NH920 上海浦东 -> 东京成田",
                    "source_id": "src-kiwi-eu",
                },
                {
                    "time": "14:00-15:00",
                    "kind": "buffer",
                    "leg_id": "leg-pvg-nrt",
                    "activity": "成田机场入境通关与提取行李",
                    "source_id": "src-kiwi-eu",
                },
                {
                    "time": "15:00-15:30",
                    "kind": "buffer",
                    "leg_id": "leg-nrt-tokyo-drv",
                    "activity": "门店核验 IDP 并办理取车",
                    "source_id": "src-tripcom-eu-rental",
                },
                {
                    "time": "15:30-16:40",
                    "kind": "transport",
                    "leg_id": "leg-nrt-tokyo-drv",
                    "activity": "自驾成田机场 -> 东京湾酒店车库",
                    "source_id": "src-here-eu",
                },
            ],
            "food_recommendations": [
                {
                    "name": "筑地寿司",
                    "local_name": "Tsukiji Sushi",
                    "category": "日料",
                    "area_or_address": "Tokyo",
                    "reason": "新鲜江户前寿司",
                    "source_id": "src-here-eu",
                    "poi_source_id": "src-here-eu",
                }
            ],
            "notes": ["首次右舵靠左行驶，出机场慢速适应转向灯与雨刮位置；酒店配立体车库停车。"],
        },
        {
            "day_index": 2,
            "date": "2026-10-11",
            "timezone": "Asia/Tokyo",
            "base_place": tokyo,
            "leg_ids": ["leg-tokyo-nrt-drv", "leg-nrt-pvg"],
            "weather": {
                "forecast_date": "2026-10-11",
                "coverage_status": "exact",
                "summary": "多云，15-21°C",
                "source_id": "src-openmeteo-eu",
            },
            "lodging": {
                "type": "return_home",
                "leg_id": "leg-nrt-pvg",
                "name": "当日直飞返沪",
                "source_id": "src-kiwi-eu",
            },
            "driving": {"route_id": "route-tokyo-nrt", "summary": "东京满油还车至成田机场（68 km）"},
            "energy": {"conclusion": "成田机场外加油站满油还车。", "source_ids": ["src-here-eu"]},
            "timeline": [
                {
                    "time": "11:40-12:50",
                    "kind": "transport",
                    "leg_id": "leg-tokyo-nrt-drv",
                    "activity": "驾车前往成田机场满油还车",
                    "source_id": "src-here-eu",
                },
                {
                    "time": "12:50-13:10",
                    "kind": "buffer",
                    "leg_id": "leg-tokyo-nrt-drv",
                    "activity": "租车门店还车",
                    "source_id": "src-tripcom-eu-rental",
                },
                {
                    "time": "13:10-16:00",
                    "kind": "buffer",
                    "leg_id": "leg-nrt-pvg",
                    "activity": "成田机场国际值机与出境边检",
                    "source_id": "src-kiwi-eu",
                },
                {
                    "time": "16:00-18:30",
                    "end_timezone": "Asia/Shanghai",
                    "end_day_offset": 0,
                    "kind": "transport",
                    "leg_id": "leg-nrt-pvg",
                    "ticket_id": "tkt-nrt-pvg",
                    "activity": "航班 NH919 东京成田 -> 上海浦东",
                    "source_id": "src-kiwi-eu",
                },
                {
                    "time": "18:30-19:30",
                    "timezone": "Asia/Shanghai",
                    "kind": "buffer",
                    "leg_id": "leg-nrt-pvg",
                    "activity": "浦东机场入境通关返家",
                    "source_id": "src-kiwi-eu",
                },
            ],
            "food_recommendations": [],
            "notes": ["满油还车。"],
        },
    ]
    b["risks"] = [
        b["risks"][0],
        {
            "code": "traffic_side_switch",
            "severity": "high",
            "title": "右舵左行（LHT）通行方向切换风险",
            "details": "中国内地出发（RHT）前往日本（LHT）驾车，需特别适应靠左行驶与右舵操作。",
        },
    ]
    return b


class TestOverseasDrivingGuardrails(unittest.TestCase):
    def test_clean_schengen_overseas_drive_passes_strict(self) -> None:
        b = make_clean_overseas_drive_bundle()
        rc, data, _o, _e = run_validator(b, strict=True)
        self.assertEqual(rc, 0, data)
        self.assertEqual(data["errors"], [])
        self.assertEqual(data["warnings"], [])

    def test_driver_license_redline_blocks_cn_in_jp_kr_tw_and_allows_hk_idp_or_not_applicable(self) -> None:
        # 1. Declared CN license driving in JP -> HARD ERROR
        b_cn_jp = _make_jp_drive_bundle(["CN"])
        rc1, data1, _o, _e = run_validator(b_cn_jp)
        self.assertNotEqual(rc1, 0, data1)
        self.assertTrue(any("JP" in e and ("redline" in e.lower() or "license" in e.lower()) for e in data1["errors"]), data1["errors"])

        # 2. Omitted driver_license_jurisdictions with CN origin driving in JP -> inferred CN hits redline -> HARD ERROR
        b_inf_jp = _make_jp_drive_bundle(None)
        rc2, data2, _o, _e = run_validator(b_inf_jp)
        self.assertNotEqual(rc2, 0, data2)
        self.assertTrue(any("JP" in e and ("redline" in e.lower() or "license" in e.lower()) for e in data2["errors"]), data2["errors"])

        # 3. Declared CN license hitting KR or TW via routes[].transit_jurisdictions[] -> HARD ERROR
        for redline_jur in ("KR", "TW"):
            b_tr = make_clean_overseas_drive_bundle()
            b_tr["routes"][1]["transit_jurisdictions"] = [redline_jur]
            rc_tr, data_tr, _o, _e = run_validator(b_tr)
            self.assertNotEqual(rc_tr, 0, f"CN license transiting {redline_jur} should be hard-blocked")
            self.assertTrue(
                any(redline_jur in e and ("redline" in e.lower() or "license" in e.lower()) for e in data_tr["errors"]),
                data_tr["errors"],
            )

        # 4. HK or ["CN", "HK"] license with IDP in JP -> ALLOWED and passes --strict
        for allowed_lics in (["HK"], ["MO"], ["CN", "HK"]):
            b_ok = _make_jp_drive_bundle(allowed_lics)
            rc_ok, data_ok, _o, _e = run_validator(b_ok, strict=True)
            self.assertEqual(rc_ok, 0, f"licenses {allowed_lics} in JP should pass: {data_ok}")

        # 4b. CN license in JP when self-drive/rental is properly marked not_applicable -> PASSES --strict
        b_na = make_clean_idl_bundle()
        tokyo = {"name_zh": "东京", "local_name": "Tokyo", "jurisdiction": "JP", "timezone": "Asia/Tokyo"}
        b_na["trip"]["destinations"] = [tokyo]
        b_na["trip"]["traveler_documents"] = {"passport_jurisdictions": ["CN"], "driver_license_jurisdictions": ["CN"]}
        b_na["sources"].append(
            {
                "id": "src-official-mofa-jp-na",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "日本外务省官网",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.mofa.go.jp/j_info/visit/visa/",
                "details": "Japan official visa guidance",
            }
        )
        b_na["travel_prep"]["entry_advisories"] = [
            {
                "title": "日本签证核验",
                "jurisdictions": ["JP"],
                "scope": "destination",
                "passport_basis": "CN",
                "policy_summary": "中国大陆护照赴日须提前办理有效日本旅游签证。",
                "verification_status": "official_source_checked",
                "official_portal_url": "https://www.mofa.go.jp/j_info/visit/visa/",
                "source_id": "src-official-mofa-jp-na",
                "recheck_before_departure": True,
            }
        ]
        b_na["transport_options"][1] = {
            "id": "opt-jp-rental",
            "name": "日本租车自驾",
            "template": "flight_rental",
            "applicability": "not_applicable",
            "not_applicable_reason": "中国大陆驾照在日本无合法驾驶效力（非 1949 日内瓦公约缔约方）。",
            "legs": [],
        }
        b_na["trip"]["preferences"]["compare_modes"] = ["flight_transit", "flight_rental"]
        b_na["cost_comparison"]["options"][1]["option_id"] = "opt-jp-rental"
        b_na["risks"][0] = {
            "code": "driver_license_ineligible",
            "option_id": "opt-jp-rental",
            "severity": "high",
            "title": "中国大陆驾照在日本禁驾红线",
            "details": "CN 驾照及商业翻译件在日本无法律驾驶效力，已将日本租车方案标为 not_applicable。",
        }
        rc_na, data_na, _o, _e = run_validator(b_na, strict=True)
        self.assertEqual(rc_na, 0, data_na)

        # 5. Omitted driver_license_jurisdictions on non-redline FR/CH/IT drive:
        #    without risk -> HARD ERROR; with risk -> passes normal + emits driver_license_jurisdiction_assumed warning
        b_assump_no_risk = make_clean_overseas_drive_bundle()
        b_assump_no_risk["trip"]["traveler_documents"].pop("driver_license_jurisdictions")
        rc_anr, data_anr, _o, _e = run_validator(b_assump_no_risk)
        self.assertNotEqual(rc_anr, 0, data_anr)
        self.assertTrue(any("driver_license_jurisdiction_assumed" in e for e in data_anr["errors"]), data_anr["errors"])

        b_assump_ok = copy.deepcopy(b_assump_no_risk)
        b_assump_ok["risks"].append(
            {
                "code": "driver_license_jurisdiction_assumed",
                "severity": "medium",
                "title": "未声明驾照法域，已按出发地 CN 推定",
                "details": "未填写 driver_license_jurisdictions，已按中国大陆（CN）驾照评估欧洲自驾资格。",
            }
        )
        rc_aok, data_aok, _o, _e = run_validator(b_assump_ok, strict=False)
        self.assertEqual(rc_aok, 0, data_aok)
        self.assertIn("driver_license_jurisdiction_assumed", {w["code"] for w in data_aok["warnings"]})
        rc_as, _d, _o, _e = run_validator(b_assump_ok, strict=True)
        self.assertNotEqual(rc_as, 0)

    def test_driving_advisories_coverage_transit_jurisdictions_ev_guidance_and_energy_poi_local_name(self) -> None:
        # 1. Missing driving_advisories[] entirely -> HARD ERROR
        b_no_da = make_clean_overseas_drive_bundle()
        b_no_da["travel_prep"].pop("driving_advisories")
        rc, data, _o, _e = run_validator(b_no_da)
        self.assertNotEqual(rc, 0, data)
        self.assertTrue(any("driving_advisories" in e for e in data["errors"]), data["errors"])

        # 2. Route transit_jurisdictions=["AT"] uncovered in driving_advisories[] -> HARD ERROR
        b_tr_at = make_clean_overseas_drive_bundle()
        b_tr_at["routes"][1]["transit_jurisdictions"] = ["AT"]
        rc_at, data_at, _o, _e = run_validator(b_tr_at)
        self.assertNotEqual(rc_at, 0, data_at)
        self.assertTrue(any("AT" in e and "driving_advisories" in e for e in data_at["errors"]), data_at["errors"])

        # 3. Missing required fields inside a driving_advisories[] entry -> HARD ERROR
        bad_fields = [
            ("license_basis", ""),
            ("eligibility_status", "invalid_status"),
            ("required_documents", []),
            ("traffic_side", "BOTH"),
            ("speed_unit", "knots"),
            ("toll_system", {"schemes": ["vignette"], "summary": "", "payment_guidance": ""}),
            ("restricted_zones", {"has_zones": "yes", "summary": ""}),
            ("parking_rules_summary", ""),
            ("official_portal_url", "bad-url"),
            ("recheck_before_departure", False),
        ]
        for field, val in bad_fields:
            b_f = make_clean_overseas_drive_bundle()
            b_f["travel_prep"]["driving_advisories"][0][field] = val
            rc_f, data_f, _o, _e = run_validator(b_f)
            self.assertNotEqual(rc_f, 0, f"bad driving_advisories[0].{field}={val!r} should fail")

        # 4. Overseas EV driving without ev_charging_guidance -> HARD ERROR; with ev_charging_guidance -> PASS
        b_ev = make_clean_overseas_drive_bundle()
        b_ev["vehicles"][0]["energy_type"] = "ev"
        b_ev["vehicles"][0]["charge_consumption_kwh_per_100km"] = 18.0
        b_ev["vehicles"][0]["charge_price_per_kwh"] = {"amount": "0.55", "currency": "EUR"}
        b_ev["vehicles"][0]["usable_range_km"] = 500
        b_ev["energy_pois"][0]["kind"] = "charging_station"
        b_ev["energy_pois"][0]["connector_types"] = ["CCS2"]
        b_ev["energy_pois"][0]["max_power_kw"] = 350
        b_ev["energy_pois"].append(
            {
                "id": "epoi-fr-ionity",
                "name_zh": "法国博纳 IONITY 超充站",
                "local_name": "IONITY Aire de Beaune",
                "kind": "charging_station",
                "route_id": "route-paris-zurich",
                "km_marker": 300,
                "coords": {"lat": 47.026, "lon": 4.839},
                "connector_types": ["CCS2"],
                "max_power_kw": 350,
                "source_id": "src-here-eu",
            }
        )
        rc_ev_bad, data_ev_bad, _o, _e = run_validator(b_ev)
        self.assertNotEqual(rc_ev_bad, 0, data_ev_bad)
        self.assertTrue(any("ev_charging_guidance" in e for e in data_ev_bad["errors"]), data_ev_bad["errors"])

        for da in b_ev["travel_prep"]["driving_advisories"]:
            da["ev_charging_guidance"] = "欧洲主流直流快充标准为 CCS2，可使用 IONITY / Shell Recharge App 扫码或实体信用卡刷卡启动。"
        rc_ev_ok, data_ev_ok, _o, _e = run_validator(b_ev, strict=True)
        self.assertEqual(rc_ev_ok, 0, data_ev_ok)

        # 5. Overseas energy_pois[] missing local_name -> HARD ERROR
        b_poi_ln = make_clean_overseas_drive_bundle()
        b_poi_ln["energy_pois"][0].pop("local_name")
        rc_ln, data_ln, _o, _e = run_validator(b_poi_ln)
        self.assertNotEqual(rc_ln, 0, data_ln)
        self.assertTrue(any("local_name" in e for e in data_ln["errors"]), data_ln["errors"])

    def test_four_hard_driving_risk_mirrors_and_two_structured_warnings(self) -> None:
        # Mirror 1: vignette_required — remove CH toll_pass without vignette_required risk -> HARD ERROR
        b_vig = make_clean_overseas_drive_bundle()
        b_vig["transport_options"][0]["passes"] = []
        b_vig["routes"][1]["toll_status"] = "provided"
        b_vig["routes"][1].pop("pass_id", None)
        b_vig["routes"][1]["toll"] = {"amount": "35", "currency": "EUR"}
        rc_v1, data_v1, _o, _e = run_validator(b_vig)
        self.assertNotEqual(rc_v1, 0, data_v1)
        self.assertTrue(any("vignette_required" in e for e in data_v1["errors"]), data_v1["errors"])

        b_vig["risks"].append(
            {
                "code": "vignette_required",
                "severity": "high",
                "title": "进入瑞士高速须提前购买年度电子高速贴 e-Vignette",
                "details": "未绑定瑞士 toll_pass，过境驶入 CH 高速前须线上购买 CHF 40 电子高速贴。",
            }
        )
        rc_v2, data_v2, _o, _e = run_validator(b_vig, strict=True)
        self.assertEqual(rc_v2, 0, data_v2)

        # Mirror 2: restricted_driving_zone — remove risk on FR/IT drive -> HARD ERROR
        b_ztl = make_clean_overseas_drive_bundle()
        b_ztl["risks"] = [r for r in b_ztl["risks"] if r.get("code") != "restricted_driving_zone"]
        rc_z, data_z, _o, _e = run_validator(b_ztl)
        self.assertNotEqual(rc_z, 0, data_z)
        self.assertTrue(any("restricted_driving_zone" in e for e in data_z["errors"]), data_z["errors"])

        # Mirror 3: traffic_side_switch — CN(RHT) -> JP(LHT) with HK license without traffic_side_switch risk -> HARD ERROR
        b_side = _make_jp_drive_bundle(["CN", "HK"])
        b_side["risks"] = [r for r in b_side["risks"] if r.get("code") != "traffic_side_switch"]
        rc_s, data_s, _o, _e = run_validator(b_side)
        self.assertNotEqual(rc_s, 0, data_s)
        self.assertTrue(any("traffic_side_switch" in e for e in data_s["errors"]), data_s["errors"])

        # Mirror 4: cross_border_rental_authorization — remove risk on FR->CH schengen_internal rental -> HARD ERROR
        b_cbr = make_clean_overseas_drive_bundle()
        b_cbr["risks"] = [r for r in b_cbr["risks"] if r.get("code") != "cross_border_rental_authorization"]
        rc_c, data_c, _o, _e = run_validator(b_cbr)
        self.assertNotEqual(rc_c, 0, data_c)
        self.assertTrue(any("cross_border_rental_authorization" in e for e in data_c["errors"]), data_c["errors"])

        # Warning 1: traffic_side_day1_reminder_missing on RHT->LHT first driving day
        b_rem = _make_jp_drive_bundle(["CN", "HK"])
        b_rem["daily_plans"][0]["driving"]["summary"] = "成田机场驾车前往东京湾酒店（68 km）"
        b_rem["daily_plans"][0]["notes"] = ["酒店配立体车库停车。"]
        rc_r1, data_r1, _o, _e = run_validator(b_rem, strict=False)
        self.assertEqual(rc_r1, 0, data_r1)
        self.assertIn("traffic_side_day1_reminder_missing", {w["code"] for w in data_r1["warnings"]})
        rc_r1s, _d, _o, _e = run_validator(b_rem, strict=True)
        self.assertNotEqual(rc_r1s, 0)

        # Warning 2: parking_not_verified when overseas driving hotel day omits parking/restricted-zone & parking=0 & no free-parking disclosure
        b_park = make_clean_overseas_drive_bundle()
        b_park["cost_inputs"] = {}
        b_park["cost_comparison"]["options"][0]["components"]["parking"] = "0.00"
        b_park["hotels"][1].pop("parking_note", None)
        b_park["daily_plans"][1]["notes"] = ["沿苏黎世湖畔漫步。"]
        b_park["daily_plans"][1]["driving"]["summary"] = "巴黎自驾至苏黎世（380 km）"
        rc_p1, data_p1, _o, _e = run_validator(b_park, strict=False)
        self.assertEqual(rc_p1, 0, data_p1)
        park_warns = [w for w in data_p1["warnings"] if w["code"] == "parking_not_verified"]
        self.assertTrue(any(w["day_index"] == 2 for w in park_warns), data_p1["warnings"])
        rc_p1s, _d, _o, _e = run_validator(b_park, strict=True)
        self.assertNotEqual(rc_p1s, 0)

        # Adding free-parking assumption clears parking_not_verified
        b_park_free = copy.deepcopy(b_park)
        b_park_free["cost_comparison"]["assumptions"] = ["苏黎世酒店提供免费停车。"]
        rc_pf, data_pf, _o, _e = run_validator(b_park_free, strict=True)
        self.assertEqual(rc_pf, 0, data_pf)


class TestKeylessDegradationAndNonPricingTolls(unittest.TestCase):
    def test_keyless_overseas_hotel_poi_downgrade_error_warning_and_strict_gate(self) -> None:
        # 1. Overseas hotel omitting poi_source_id WITHOUT overseas_poi_unverified risk -> HARD ERROR
        b_no_risk = make_clean_hmt_bundle()
        b_no_risk["hotels"][0].pop("poi_source_id")
        rc1, data1, _o, _e = run_validator(b_no_risk)
        self.assertNotEqual(rc1, 0, data1)
        self.assertTrue(
            any("overseas_poi_unverified" in e for e in data1["errors"]),
            data1["errors"],
        )

        # 2. Scoped risk targeting a different hotel_id still fails -> HARD ERROR
        b_wrong_scope = copy.deepcopy(b_no_risk)
        b_wrong_scope["risks"].append(
            {
                "code": "overseas_poi_unverified",
                "hotel_id": "hotel-mo-cotai",
                "severity": "medium",
                "title": "仅覆盖澳门酒店",
                "details": "仅针对澳门酒店。",
            }
        )
        rc_ws, data_ws, _o, _e = run_validator(b_wrong_scope)
        self.assertNotEqual(rc_ws, 0, data_ws)

        # 3. Invalid hotel booking source_id (e.g. open_meteo) when omitting poi_source_id -> HARD ERROR
        b_bad_src = copy.deepcopy(b_no_risk)
        b_bad_src["hotels"][0]["source_id"] = "src-openmeteo-hkmo"
        b_bad_src["risks"].append(
            {
                "code": "overseas_poi_unverified",
                "hotel_id": "hotel-hk-tsimshatsui",
                "severity": "medium",
                "title": "无境外地图 Key 降级",
                "details": "依赖快照。",
            }
        )
        rc_bs, data_bs, _o, _e = run_validator(b_bad_src)
        self.assertNotEqual(rc_bs, 0, data_bs)

        # 4. Valid booking/snapshot source_id + overseas_poi_unverified risk -> PASS normal, emit warning, FAIL --strict
        b_ok = copy.deepcopy(b_no_risk)
        b_ok["risks"].append(
            {
                "code": "overseas_poi_unverified",
                "hotel_id": "hotel-hk-tsimshatsui",
                "severity": "medium",
                "title": "香港酒店未做境外地图 POI 二次核验（免 Key 降级）",
                "details": "无境外地图 Key，酒店信息仅凭 Trip.com 快照 src-tripcom-hk-hotel 留痕，出发前请核对精确坐标。",
            }
        )
        rc_norm, data_norm, _o, _e = run_validator(b_ok, strict=False)
        self.assertEqual(rc_norm, 0, data_norm)
        self.assertTrue(data_norm["valid"])
        self.assertIn("overseas_poi_unverified", {w["code"] for w in data_norm["warnings"]})
        rc_strict, data_strict, _o, _e = run_validator(b_ok, strict=True)
        self.assertNotEqual(rc_strict, 0, data_strict)

    def test_non_pricing_map_providers_block_confirmed_zero_and_enforce_toll_estimate_unverified(self) -> None:
        provider_fixtures = [
            ("tomtom_maps", "TomTom Maps MCP", "© TomTom", "Paris-Zurich motorway route with toll roads, © TomTom"),
            ("geoapify", "Geoapify", "Powered by Geoapify | © OpenStreetMap contributors", "Routing via tollways, Powered by Geoapify | © OpenStreetMap contributors"),
            ("openrouteservice", "OpenRouteService", "© openrouteservice.org by HeiGIT | Map data © OpenStreetMap contributors", "Driving route includes tollways, © openrouteservice.org by HeiGIT | Map data © OpenStreetMap contributors"),
            ("mapbox", "Mapbox", "© Mapbox | © OpenStreetMap contributors", "Motorway route with tollways, © Mapbox | © OpenStreetMap contributors"),
        ]

        for pid, pname, attr, details in provider_fixtures:
            # A. Non-pricing provider marking a tolled route as confirmed_zero -> HARD ERROR
            b_zero = make_clean_overseas_drive_bundle()
            sid = f"src-{pid}-route"
            b_zero["sources"].append(
                {
                    "id": sid,
                    "provider": pname,
                    "provider_id": pid,
                    "label": f"{pname} 路线",
                    "retrieved_at": "2026-10-01T08:00:00+08:00",
                    "attribution": attr,
                    "details": details,
                }
            )
            b_zero["routes"][2]["source_id"] = sid
            b_zero["routes"][2]["has_tolls"] = True
            b_zero["routes"][2]["toll_status"] = "confirmed_zero"
            b_zero["routes"][2]["toll"] = {"amount": "0", "currency": "EUR"}
            rc_z, data_z, _o, _e = run_validator(b_zero)
            self.assertNotEqual(rc_z, 0, f"{pid} confirmed_zero on tolled route must fail")
            self.assertTrue(
                any("confirmed_zero" in e and pid in e for e in data_z["errors"]),
                f"{pid} errors: {data_z['errors']}",
            )

            # B. Non-pricing provider with missing_estimate WITHOUT toll_estimate_unverified risk -> HARD ERROR
            b_miss = copy.deepcopy(b_zero)
            b_miss["routes"][2]["toll_status"] = "missing_estimate"
            b_miss["routes"][2]["toll"] = None
            rc_m, data_m, _o, _e = run_validator(b_miss)
            self.assertNotEqual(rc_m, 0, f"{pid} missing_estimate without risk must fail")
            self.assertTrue(
                any("toll_estimate_unverified" in e for e in data_m["errors"]),
                f"{pid} errors: {data_m['errors']}",
            )

            # C. Non-pricing provider with missing_estimate WITH toll_estimate_unverified risk ->
            #    PASS regular, emit exact warning code toll_estimate_unverified, FAIL --strict
            b_doc = copy.deepcopy(b_miss)
            b_doc["risks"].append(
                {
                    "code": "toll_estimate_unverified",
                    "route_id": "route-zurich-milan",
                    "severity": "medium",
                    "title": f"{pname} 非计费源过路费未精确估算",
                    "details": f"该路线含收费高速，{pname} 仅标注收费属性不返回准确金额，按 missing_estimate 降级留痕。",
                }
            )
            rc_ok, data_ok, _o, _e = run_validator(b_doc, strict=False)
            self.assertEqual(rc_ok, 0, f"{pid} documented degradation should pass regular: {data_ok}")
            self.assertIn("toll_estimate_unverified", {w["code"] for w in data_ok["warnings"]})
            rc_s, _ds, _o, _e = run_validator(b_doc, strict=True)
            self.assertNotEqual(rc_s, 0, f"{pid} documented degradation must fail --strict")

        # D. Non-pricing provider with pass_covered on tolled route:
        #    missing risk -> HARD ERROR; with risk -> PASS normal + warning toll_estimate_unverified
        b_pass_no_risk = make_clean_overseas_drive_bundle()
        b_pass_no_risk["sources"].append(
            {
                "id": "src-ors-pass",
                "provider": "OpenRouteService",
                "provider_id": "openrouteservice",
                "label": "ORS 巴黎至苏黎世路线",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "© openrouteservice.org by HeiGIT | Map data © OpenStreetMap contributors",
                "details": "Route crosses French tollways and Swiss vignette motorway, © openrouteservice.org by HeiGIT | Map data © OpenStreetMap contributors",
            }
        )
        b_pass_no_risk["routes"][1]["source_id"] = "src-ors-pass"
        b_pass_no_risk["routes"][1]["has_tolls"] = True
        rc_pnr, data_pnr, _o, _e = run_validator(b_pass_no_risk)
        self.assertNotEqual(rc_pnr, 0, data_pnr)
        self.assertTrue(any("toll_estimate_unverified" in e for e in data_pnr["errors"]), data_pnr["errors"])

        b_pass_ok = copy.deepcopy(b_pass_no_risk)
        b_pass_ok["risks"].append(
            {
                "code": "toll_estimate_unverified",
                "route_id": "route-paris-zurich",
                "severity": "medium",
                "title": "ORS 路线过路费未精确估算（瑞士段已绑通票，法国段需现场核算）",
                "details": "ORS 不提供精确过路费报价，瑞士段绑定 pass-ch-vignette，法国高速收费须行前核对。",
            }
        )
        rc_pok, data_pok, _o, _e = run_validator(b_pass_ok, strict=False)
        self.assertEqual(rc_pok, 0, data_pok)
        self.assertIn("toll_estimate_unverified", {w["code"] for w in data_pok["warnings"]})
        rc_ps, _dps, _o, _e = run_validator(b_pass_ok, strict=True)
        self.assertNotEqual(rc_ps, 0)

        # E. Confirmed toll-free local route (has_tolls=False, confirmed_zero) with non-pricing provider -> PASSES --strict
        b_free = make_clean_overseas_drive_bundle()
        b_free["sources"].append(
            {
                "id": "src-geoapify-free",
                "provider": "Geoapify",
                "provider_id": "geoapify",
                "label": "Geoapify 戴高乐机场至巴黎市区无收费路线",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "Powered by Geoapify | © OpenStreetMap contributors",
                "details": "Toll-free city arterial route, Powered by Geoapify | © OpenStreetMap contributors",
            }
        )
        b_free["routes"][0]["source_id"] = "src-geoapify-free"
        b_free["routes"][0]["has_tolls"] = False
        b_free["routes"][0]["toll_status"] = "confirmed_zero"
        b_free["routes"][0]["toll"] = {"amount": "0", "currency": "EUR"}
        rc_free, data_free, _o, _e = run_validator(b_free, strict=True)
        self.assertEqual(rc_free, 0, data_free)


class TestM2ReviewRegressionAndBypassPaths(unittest.TestCase):
    def test_h1_c1_disallowed_amap_blocked_on_ferry_coach_transit_pass_public_transit_and_c6_google_rail_allowed(
        self,
    ) -> None:
        # H1/C1 + H7.1: amap MUST be hard-blocked on overseas ferry/coach/transit_pass/public_transit tickets
        for t_type in ("ferry", "coach", "transit_pass", "public_transit"):
            with self.subTest(transport_type=t_type):
                b = make_clean_hmt_bundle()
                b["sources"].append(
                    {
                        "id": "src-amap-illegal-tkt",
                        "provider": "Amap MCP",
                        "provider_id": "amap",
                        "label": "非法高德境外票务源",
                        "retrieved_at": "2026-10-01T08:00:00+08:00",
                        "details": "Should be rejected on overseas tickets",
                    }
                )
                target_tkt = next(t for t in b["tickets"] if t["id"] == "tkt-hk-mo-ferry")
                target_tkt["transport_type"] = t_type
                target_tkt["source_id"] = "src-amap-illegal-tkt"
                rc, data, _o, _e = run_validator(b)
                self.assertNotEqual(rc, 0, f"amap must be blocked on overseas {t_type} ticket: {data}")
                self.assertTrue(
                    any("tkt-hk-mo-ferry" in e and ("amap" in e or "overseas" in e) for e in data["errors"]),
                    data["errors"],
                )

        # C6: google_maps rail ticket in Overseas (e.g. Shinkansen / Eurostar) MUST be accepted cleanly
        b_g = make_clean_hmt_bundle()
        b_g["sources"].append(
            {
                "id": "src-google-rail-jp",
                "provider": "Google Maps Experience MCP",
                "provider_id": "google_maps",
                "label": "Google Routes Shinkansen",
                "retrieved_at": "2026-10-01T08:00:00+09:00",
                "attribution": "Map data © Google",
                "details": "Map data © Google",
            }
        )
        b_g["tickets"].append(
            {
                "id": "tkt-jp-shinkansen",
                "transport_type": "rail",
                "provider": "google_maps",
                "service_no": "Nozomi 21",
                "origin_hub": {"name_zh": "东京站", "local_name": "Tokyo Station", "jurisdiction": "JP", "timezone": "Asia/Tokyo"},
                "destination_hub": {"name_zh": "京都站", "local_name": "Kyoto Station", "jurisdiction": "JP", "timezone": "Asia/Tokyo"},
                "depart_at": "2026-10-02T09:00:00+09:00",
                "arrive_at": "2026-10-02T11:15:00+09:00",
                "duration_min": 135,
                "fare_status": "exact",
                "fare": {"amount": "14720", "currency": "JPY"},
                "source_id": "src-google-rail-jp",
            }
        )
        rc_g, data_g, _o, _e = run_validator(b_g, strict=True)
        self.assertEqual(rc_g, 0, data_g)

    def test_h2_a3_ticket_fare_source_id_tracked_and_provider_governed(self) -> None:
        # 1. Nonexistent fare_source_id -> HARD ERROR (dangling source ref)
        b_dangling = make_clean_hmt_bundle()
        b_dangling["tickets"][0]["fare_source_id"] = "src-DOES-NOT-EXIST-999"
        rc1, data1, _o, _e = run_validator(b_dangling)
        self.assertNotEqual(rc1, 0, data1)
        self.assertTrue(any("src-DOES-NOT-EXIST-999" in e for e in data1["errors"]), data1["errors"])

        # 2. Disallowed provider (amap) on overseas ticket fare_source_id -> HARD ERROR
        b_bad_prov = make_clean_hmt_bundle()
        b_bad_prov["sources"].append(
            {
                "id": "src-amap-fare",
                "provider": "Amap MCP",
                "provider_id": "amap",
                "label": "高德非法票价源",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "Disallowed on overseas ticket fare_source_id",
            }
        )
        ferry_tkt = next(t for t in b_bad_prov["tickets"] if t["id"] == "tkt-hk-mo-ferry")
        ferry_tkt["fare_source_id"] = "src-amap-fare"
        rc2, data2, _o, _e = run_validator(b_bad_prov)
        self.assertNotEqual(rc2, 0, data2)
        self.assertTrue(any("fare_source_id" in e for e in data2["errors"]), data2["errors"])

        # 3. Valid overseas rail fare_source_id (hk_mtr) -> PASSES --strict
        b_ok = make_clean_hmt_bundle()
        b_ok["sources"].append(
            {
                "id": "src-hk-mtr-fare",
                "provider": "HK MTR Open Data",
                "provider_id": "hk_mtr",
                "label": "香港港铁官方票价 CSV",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "Official MTR CSV fare",
            }
        )
        ferry_ok = next(t for t in b_ok["tickets"] if t["id"] == "tkt-hk-mo-ferry")
        ferry_ok["fare_source_id"] = "src-hk-mtr-fare"
        rc3, data3, _o, _e = run_validator(b_ok, strict=True)
        self.assertEqual(rc3, 0, data3)

    def test_a2_overseas_hotel_source_id_validated_even_when_poi_source_id_present(self) -> None:
        b = make_clean_hmt_bundle()
        b["sources"].append(
            {
                "id": "src-amap-bad-hotel",
                "provider": "Amap MCP",
                "provider_id": "amap",
                "label": "高德非法境外酒店源",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "Disallowed on Overseas hotel source_id even with valid poi_source_id",
            }
        )
        # Keep valid tomtom_maps poi_source_id intact, corrupt source_id to amap
        self.assertEqual(b["hotels"][0]["poi_source_id"], "src-tomtom-hk")
        b["hotels"][0]["source_id"] = "src-amap-bad-hotel"
        rc, data, _o, _e = run_validator(b)
        self.assertNotEqual(rc, 0, data)
        self.assertTrue(
            any("hotel-hk-tsimshatsui" in e and "source_id" in e for e in data["errors"]),
            data["errors"],
        )

    def test_h3_c2_partial_scope_toll_pass_does_not_waive_uncovered_vignette_jurisdiction(self) -> None:
        # Multi-country route FR -> AT -> CH bound to a CH-only toll_pass MUST still require AT vignette
        b = make_clean_overseas_drive_bundle()
        # Add AT to trip destinations & travel_prep advisories so only vignette coverage is under test
        vienna = {"name_zh": "因斯布鲁克", "local_name": "Innsbruck", "jurisdiction": "AT", "timezone": "Europe/Vienna"}
        b["trip"]["destinations"].append(vienna)
        b["travel_prep"]["entry_advisories"][0]["jurisdictions"].append("AT")
        b["travel_prep"]["driving_advisories"].append(
            {
                "jurisdiction": "AT",
                "license_basis": "CN",
                "eligibility_status": "unilateral_conditional",
                "required_documents": ["CN 有效驾驶证原件", "奥地利官方认可德文翻译件"],
                "traffic_side": "RHT",
                "speed_unit": "kmh",
                "toll_system": {
                    "schemes": ["vignette"],
                    "summary": "奥地利高速强制贴纸/电子通票（ASFINAG Vignette）。",
                    "payment_guidance": "入奥前通过 asfinag.at 购买电子通票。",
                },
                "restricted_zones": {"has_zones": False, "summary": "主要高速无常规 ZTL。"},
                "parking_rules_summary": "城区短停区需购 Kurzparkzone 停车票。",
                "official_portal_url": "https://www.asfinag.at/en/toll/vignette/",
                "source_id": "src-official-ch-astra",
                "recheck_before_departure": True,
            }
        )
        # Route crosses FR -> AT -> CH, bound ONLY to pass-ch-vignette explicitly scoped to ["CH"]
        b["transport_options"][0]["passes"][0]["jurisdictions"] = ["CH"]
        b["routes"][1]["transit_jurisdictions"] = ["AT"]
        rc_fail, data_fail, _o, _e = run_validator(b)
        self.assertNotEqual(rc_fail, 0, f"CH-only pass must not waive AT vignette: {data_fail}")
        self.assertTrue(
            any("AT" in e and "vignette" in e.lower() for e in data_fail["errors"]),
            data_fail["errors"],
        )

        # Adding an AT toll_pass covering AT clears the error cleanly
        b_fixed = copy.deepcopy(b)
        b_fixed["transport_options"][0]["passes"].append(
            {
                "id": "pass-at-vignette",
                "kind": "toll_pass",
                "name": "奥地利 10 日高速电子通票（ASFINAG Vignette）",
                "jurisdictions": ["AT"],
                "cost": {"amount": "12.40", "currency": "EUR"},
                "source_id": "src-official-ch-astra",
            }
        )
        rc_ok, data_ok, _o, _e = run_validator(b_fixed, strict=True)
        self.assertEqual(rc_ok, 0, data_ok)

        # Fallback: when a bound toll_pass declares no jurisdiction scope at all, it covers the leg's overseas_jurs
        b_unscoped = copy.deepcopy(b)
        b_unscoped["transport_options"][0]["passes"][0].pop("jurisdictions", None)
        rc_unscoped, data_unscoped, _o, _e = run_validator(b_unscoped, strict=True)
        self.assertEqual(rc_unscoped, 0, data_unscoped)

    def test_h8_cost_comparison_parking_is_authoritative_over_raw_cost_inputs(self) -> None:
        # When cost_comparison contains the primary option with no/zero parking component,
        # raw cost_inputs.parking_per_day MUST NOT suppress parking_not_verified warning.
        b = make_clean_overseas_drive_bundle()
        b["cost_inputs"] = {"parking_per_day": {"amount": "35", "currency": "EUR"}}
        b["cost_comparison"]["options"][0]["components"].pop("parking", None)
        b["hotels"][1].pop("parking_note", None)
        b["daily_plans"][1]["notes"] = ["沿苏黎世湖畔漫步。"]
        b["daily_plans"][1]["driving"]["summary"] = "巴黎自驾至苏黎世（380 km）"
        rc_norm, data_norm, _o, _e = run_validator(b, strict=False)
        self.assertEqual(rc_norm, 0, data_norm)
        self.assertIn("parking_not_verified", {w["code"] for w in data_norm["warnings"]})
        rc_strict, _ds, _o, _e = run_validator(b, strict=True)
        self.assertNotEqual(rc_strict, 0)

        # When cost_comparison is absent, fallback to cost_inputs.parking_per_day still prevents parking_not_verified
        b_no_cc = copy.deepcopy(b)
        b_no_cc.pop("cost_comparison", None)
        _rc_fb, data_fb, _o, _e = run_validator(b_no_cc, strict=False)
        self.assertNotIn("parking_not_verified", {w["code"] for w in data_fb["warnings"]})

    def test_h7_mixed_region_energy_pois_and_food_without_per_item_jurisdiction(self) -> None:
        # H7.2 + H9.1: Mixed-region (mainland_china + overseas) energy_pois[] & food_recommendations[]
        # omitting per-item jurisdiction MUST still block disallowed providers (amap / wrong capability).
        b_ep = make_clean_hmt_bundle()
        b_ep["sources"].append(
            {
                "id": "src-amap-mixed",
                "provider": "Amap MCP",
                "provider_id": "amap",
                "label": "高德混合区域测试源",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "Mainland-only source",
            }
        )
        b_ep["energy_pois"] = [
            {
                "id": "ep-no-jur",
                "kind": "charging_station",
                "name_zh": "未标注法域充电站",
                "local_name": "Unscoped Supercharger",
                "source_id": "src-amap-mixed",
            }
        ]
        rc_ep, data_ep, _o, _e = run_validator(b_ep)
        self.assertNotEqual(rc_ep, 0, data_ep)
        self.assertTrue(any("ep-no-jur" in e for e in data_ep["errors"]), data_ep["errors"])

        # Food recommendation without per-item jurisdiction on an Overseas day (and even when base_place lacks jurisdiction)
        # using amap on source_id OR non-POI/reference provider open_meteo -> HARD ERROR
        b_food_amap = make_clean_hmt_bundle()
        b_food_amap["sources"].append(
            {
                "id": "src-amap-food-ov",
                "provider": "Amap MCP",
                "provider_id": "amap",
                "label": "高德境外餐厅源",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "Disallowed on overseas food_recommendations.source_id",
            }
        )
        b_food_amap["daily_plans"][0]["food_recommendations"][0].pop("jurisdiction", None)
        b_food_amap["daily_plans"][0]["food_recommendations"][0]["source_id"] = "src-amap-food-ov"
        rc_fa, data_fa, _o, _e = run_validator(b_food_amap)
        self.assertNotEqual(rc_fa, 0, data_fa)
        self.assertTrue(any("food_recommendations[1].source_id" in e for e in data_fa["errors"]), data_fa["errors"])

        # Non-POI/non-reference provider (open_meteo) on food_recommendations[].source_id -> HARD ERROR (H9 declarative check)
        b_food_wx = make_clean_hmt_bundle()
        b_food_wx["daily_plans"][0]["food_recommendations"][0].pop("jurisdiction", None)
        b_food_wx["daily_plans"][0]["food_recommendations"][0]["source_id"] = "src-openmeteo-hkmo"
        rc_fw, data_fw, _o, _e = run_validator(b_food_wx)
        self.assertNotEqual(rc_fw, 0, data_fw)
        self.assertTrue(any("food_recommendations[1].source_id" in e for e in data_fw["errors"]), data_fw["errors"])

    def test_h7_non_pricing_provider_provided_without_toll_source_id_and_omitted_has_tolls_bypass(self) -> None:
        # H7.3a: Non-pricing provider claiming toll_status="provided" without separate pricing toll_source_id -> HARD ERROR
        b_prov = make_clean_overseas_drive_bundle()
        b_prov["sources"].append(
            {
                "id": "src-ors-toll-bypass",
                "provider": "OpenRouteService",
                "provider_id": "openrouteservice",
                "label": "ORS 含收费路段路线",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "© openrouteservice.org by HeiGIT | Map data © OpenStreetMap contributors",
                "details": "Route includes motorway tollways across FR and IT, © openrouteservice.org by HeiGIT | Map data © OpenStreetMap contributors",
            }
        )
        b_prov["routes"][2]["source_id"] = "src-ors-toll-bypass"
        b_prov["routes"][2]["has_tolls"] = True
        b_prov["routes"][2]["toll_status"] = "provided"
        b_prov["routes"][2]["toll"] = {"amount": "28", "currency": "EUR"}
        b_prov["routes"][2].pop("toll_source_id", None)
        rc_p, data_p, _o, _e = run_validator(b_prov)
        self.assertNotEqual(rc_p, 0, data_p)
        self.assertTrue(any("toll_source_id" in e for e in data_p["errors"]), data_p["errors"])

        # H7.3b: Omitting has_tolls while src.details mentions "tollways" -> confirmed_zero STILL blocked
        b_omit_details = copy.deepcopy(b_prov)
        b_omit_details["routes"][2].pop("has_tolls", None)
        b_omit_details["routes"][2]["toll_status"] = "confirmed_zero"
        b_omit_details["routes"][2]["toll"] = {"amount": "0", "currency": "EUR"}
        rc_od, data_od, _o, _e = run_validator(b_omit_details)
        self.assertNotEqual(rc_od, 0, data_od)
        self.assertTrue(any("confirmed_zero" in e for e in data_od["errors"]), data_od["errors"])

        # H7.3c: Omitting has_tolls AND clean details on mandatory-vignette jurisdiction (CH, >=30 km) -> confirmed_zero STILL blocked
        b_omit_vig = make_clean_overseas_drive_bundle()
        b_omit_vig["sources"].append(
            {
                "id": "src-geoapify-ch",
                "provider": "Geoapify",
                "provider_id": "geoapify",
                "label": "Geoapify CH 高速路线",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "Powered by Geoapify | © OpenStreetMap contributors",
                "details": "Motorway route in Switzerland, Powered by Geoapify | © OpenStreetMap contributors",
            }
        )
        b_omit_vig["routes"][1]["source_id"] = "src-geoapify-ch"
        b_omit_vig["routes"][1].pop("has_tolls", None)
        b_omit_vig["routes"][1].pop("pass_id", None)
        b_omit_vig["routes"][1]["toll_status"] = "confirmed_zero"
        b_omit_vig["routes"][1]["toll"] = {"amount": "0", "currency": "CHF"}
        rc_ov, data_ov, _o, _e = run_validator(b_omit_vig)
        self.assertNotEqual(rc_ov, 0, data_ov)
        self.assertTrue(any("confirmed_zero" in e for e in data_ov["errors"]), data_ov["errors"])

    def test_h7_single_sided_disclaimer_and_official_source_checked_omission_or_non_official_url(self) -> None:
        # H7.4a: Single-sided travel_prep.disclaimer (official only without carrier) -> HARD ERROR
        b_off_only = make_clean_hmt_bundle()
        b_off_only["travel_prep"]["disclaimer"] = "行前请以使领馆及出入境官方门户最新规定为准，不构成通关担保。"
        rc1, data1, _o, _e = run_validator(b_off_only)
        self.assertNotEqual(rc1, 0, data1)
        self.assertTrue(any("disclaimer" in e for e in data1["errors"]), data1["errors"])

        # H7.4b: Single-sided travel_prep.disclaimer (carrier only without official) -> HARD ERROR
        b_car_only = make_clean_hmt_bundle()
        b_car_only["travel_prep"]["disclaimer"] = "出发前请向承运航司核验登机证件要求，本表不构成通关担保。"
        rc2, data2, _o, _e = run_validator(b_car_only)
        self.assertNotEqual(rc2, 0, data2)
        self.assertTrue(any("disclaimer" in e for e in data2["errors"]), data2["errors"])

        # H7.4c: official_source_checked omitting source_id -> HARD ERROR
        b_no_sid = make_clean_hmt_bundle()
        b_no_sid["travel_prep"]["entry_advisories"][0].pop("source_id", None)
        rc3, data3, _o, _e = run_validator(b_no_sid)
        self.assertNotEqual(rc3, 0, data3)
        self.assertTrue(any("source_id" in e and "official_source_checked" in e for e in data3["errors"]), data3["errors"])

        # H7.4d: official_source_checked pairing official_portal_url with non-official sources[sid].url -> HARD ERROR
        b_bad_src_url = make_clean_hmt_bundle()
        b_bad_src_url["sources"].append(
            {
                "id": "src-official-spoof-url",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "伪装非官方 URL 的官方源",
                "url": "https://www.reddit.com/r/travel/wiki/hk-entry",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "Non-official URL should be rejected",
            }
        )
        b_bad_src_url["travel_prep"]["entry_advisories"][0]["source_id"] = "src-official-spoof-url"
        rc4, data4, _o, _e = run_validator(b_bad_src_url)
        self.assertNotEqual(rc4, 0, data4)
        self.assertTrue(any("official" in e.lower() and "url" in e.lower() for e in data4["errors"]), data4["errors"])

    def test_overseas_driving_strict_vehicle_resolution_no_unknown_id_fallthrough(self) -> None:
        # 1. Explicit unknown vehicle_id MUST NOT silently fall through to a lone EV in vehicles[]
        #    and spuriously demand ev_charging_guidance.
        b_unknown = make_clean_overseas_drive_bundle()
        b_unknown["vehicles"][0]["energy_type"] = "ev"
        for adv in b_unknown["travel_prep"]["driving_advisories"]:
            adv.pop("ev_charging_guidance", None)
        for leg in b_unknown["transport_options"][0]["legs"]:
            if leg.get("mode") == "rental_car":
                leg["vehicle_id"] = "veh-nonexistent-rental"
        rc_u, data_u, _o, _e = run_validator(b_unknown)
        self.assertNotEqual(rc_u, 0, data_u)
        self.assertTrue(
            any("unknown vehicle_id" in e and "veh-nonexistent-rental" in e for e in data_u["errors"]),
            data_u["errors"],
        )
        self.assertFalse(
            any("ev_charging_guidance" in e for e in data_u["errors"]),
            f"Unknown vehicle_id must not fall through to unrelated EV: {data_u['errors']}",
        )

        # 2. Mixing explicit and omitted vehicle_id on the same unique rental vehicle across jurisdictions
        #    still unifies on resolved vehicle ID and enforces cross_border_rental_authorization.
        b_mixed = make_clean_overseas_drive_bundle()
        b_mixed["risks"] = [
            r for r in b_mixed["risks"] if r.get("code") != "cross_border_rental_authorization"
        ]
        # Keep only the FR intra-country leg (explicit vehicle_id) and IT intra-country leg (omitted vehicle_id)
        legs = b_mixed["transport_options"][0]["legs"]
        b_mixed["transport_options"][0]["legs"] = [
            legs[0],  # outbound flight
            legs[1],  # rental in FR (explicit vehicle_id="veh-eu-rental-suv", border_crossing="none")
            {k: v for k, v in legs[4].items() if k != "vehicle_id"},  # rental in IT (omits vehicle_id)
            legs[5],  # return flight
        ]
        rc_m, data_m, _o, _e = run_validator(b_mixed)
        self.assertNotEqual(rc_m, 0, data_m)
        self.assertTrue(
            any("cross_border_rental_authorization" in e for e in data_m["errors"]),
            data_m["errors"],
        )

    def test_scoped_risks_never_waive_unrelated_option_or_jurisdiction_guardrails(self) -> None:
        import validate_trip_bundle

        # 1. vignette_required scoped to AT / opt_not_applicable MUST NOT waive missing CH vignette
        b_vig = make_clean_overseas_drive_bundle()
        b_vig["transport_options"][0]["passes"] = []
        for route in b_vig["routes"]:
            if route.get("toll_status") == "pass_covered":
                route["toll_status"] = "provided"
                route.pop("pass_id", None)
                route["toll"] = {"amount": "40", "currency": "CHF"}
        b_vig["risks"].append(
            {
                "code": "vignette_required",
                "severity": "high",
                "jurisdiction": "AT",
                "option_id": "opt_not_applicable",
                "title": "Unrelated AT vignette",
                "details": "Should not waive CH on applicable option",
            }
        )
        res_vig = validate_trip_bundle.evaluate_bundle(b_vig)
        self.assertFalse(res_vig.valid)
        self.assertTrue(any("vignette_required" in e for e in res_vig.errors), res_vig.errors)

        # Properly scoped to CH + applicable option -> passes
        b_vig_ok = copy.deepcopy(b_vig)
        b_vig_ok["risks"].append(
            {
                "code": "vignette_required",
                "severity": "high",
                "jurisdiction": "CH",
                "option_id": b_vig_ok["transport_options"][0]["id"],
                "title": "CH vignette required",
                "details": "Buy Swiss e-vignette before crossing into CH.",
            }
        )
        res_vig_ok = validate_trip_bundle.evaluate_bundle(b_vig_ok)
        self.assertFalse(any("vignette_required" in e for e in res_vig_ok.errors), res_vig_ok.errors)

        # 2. restricted_driving_zone scoped to unrelated option/jurisdiction MUST NOT waive FR/IT
        b_rz = make_clean_overseas_drive_bundle()
        b_rz["risks"] = [r for r in b_rz["risks"] if r.get("code") != "restricted_driving_zone"]
        b_rz["risks"].append(
            {
                "code": "restricted_driving_zone",
                "severity": "high",
                "jurisdiction": "DE",
                "option_id": "opt_not_applicable",
                "title": "Unrelated DE zone",
                "details": "Should not waive FR/IT ZTL",
            }
        )
        res_rz = validate_trip_bundle.evaluate_bundle(b_rz)
        self.assertFalse(res_rz.valid)
        self.assertTrue(any("restricted_driving_zone" in e for e in res_rz.errors), res_rz.errors)

        # 3. traffic_side_switch scoped to opt_not_applicable / GB MUST NOT waive CN -> JP switch
        b_side = _make_jp_drive_bundle(["CN", "HK"])
        b_side["risks"] = [r for r in b_side["risks"] if r.get("code") != "traffic_side_switch"]
        b_side["risks"].append(
            {
                "code": "traffic_side_switch",
                "severity": "high",
                "jurisdiction": "GB",
                "option_id": "opt_not_applicable",
                "title": "Unrelated GB switch",
                "details": "Should not waive JP switch",
            }
        )
        res_side = validate_trip_bundle.evaluate_bundle(b_side)
        self.assertFalse(res_side.valid)
        self.assertTrue(any("traffic_side_switch" in e for e in res_side.errors), res_side.errors)

        # 4. cross_border_rental_authorization scoped to opt_not_applicable MUST NOT waive applicable rental
        b_cbr = make_clean_overseas_drive_bundle()
        b_cbr["risks"] = [r for r in b_cbr["risks"] if r.get("code") != "cross_border_rental_authorization"]
        b_cbr["risks"].append(
            {
                "code": "cross_border_rental_authorization",
                "severity": "high",
                "option_id": "opt_not_applicable",
                "title": "Unrelated option cross-border",
                "details": "Should not waive applicable option",
            }
        )
        res_cbr = validate_trip_bundle.evaluate_bundle(b_cbr)
        self.assertFalse(res_cbr.valid)
        self.assertTrue(any("cross_border_rental_authorization" in e for e in res_cbr.errors), res_cbr.errors)

        # 5. self_transfer_tight scoped to unrelated option/leg MUST NOT waive tight multi-segment ticket
        b_st = make_clean_overseas_drive_bundle()
        b_st["tickets"][0]["flight_details"] = {
            "stops": 1,
            "is_self_transfer": True,
            "segments": [
                {
                    "depart_at": "2026-10-01T01:00:00+08:00",
                    "arrive_at": "2026-10-01T07:00:00+04:00",
                    "origin_code": "PVG",
                    "destination_code": "DXB",
                    "destination_jurisdiction": "AE",
                },
                {
                    "depart_at": "2026-10-01T09:15:00+04:00",  # 135 min (< 180 min)
                    "arrive_at": "2026-10-01T14:00:00+02:00",
                    "origin_code": "DXB",
                    "destination_code": "CDG",
                    "origin_jurisdiction": "AE",
                },
            ],
        }
        b_st["risks"].append(
            {
                "code": "self_transfer_tight",
                "severity": "high",
                "option_id": "opt_not_applicable",
                "leg_id": "leg-unrelated",
                "title": "Unrelated self-transfer",
                "details": "自助中转",
            }
        )
        res_st = validate_trip_bundle.evaluate_bundle(b_st)
        self.assertFalse(res_st.valid)
        self.assertTrue(any("self-transfer" in e.lower() for e in res_st.errors), res_st.errors)

        # 6. passport_jurisdiction_assumed / driver_license_jurisdiction_assumed scoped to opt_not_applicable MUST NOT waive
        b_doc = make_clean_overseas_drive_bundle()
        b_doc["trip"].pop("traveler_documents", None)
        b_doc["risks"].extend(
            [
                {
                    "code": "passport_jurisdiction_assumed",
                    "severity": "medium",
                    "option_id": "opt_not_applicable",
                    "title": "Scoped passport assumption",
                    "details": "护照 默认假设",
                },
                {
                    "code": "driver_license_jurisdiction_assumed",
                    "severity": "medium",
                    "option_id": "opt_not_applicable",
                    "title": "Scoped license assumption",
                    "details": "驾照 默认假设",
                },
            ]
        )
        res_doc = validate_trip_bundle.evaluate_bundle(b_doc)
        self.assertFalse(res_doc.valid)
        self.assertTrue(any("passport_jurisdiction_assumed" in e for e in res_doc.errors), res_doc.errors)
        self.assertTrue(any("driver_license_jurisdiction_assumed" in e for e in res_doc.errors), res_doc.errors)

        # 7. toll_estimate_unverified & overseas_poi_unverified scoped to opt_not_applicable MUST NOT waive
        b_deg = make_clean_overseas_drive_bundle()
        b_deg["sources"].append(
            {
                "id": "src-ors-route-scoped",
                "provider_id": "openrouteservice",
                "provider": "OpenRouteService",
                "label": "ORS Route",
                "retrieved_at": "2026-10-01T08:00:00+02:00",
                "attribution": "© openrouteservice.org by HeiGIT | Map data © OpenStreetMap contributors",
                "details": "FR route via ORS",
            }
        )
        r0 = b_deg["routes"][0]
        r0["source_id"] = "src-ors-route-scoped"
        r0["toll_status"] = "missing_estimate"
        r0.pop("toll", None)
        h0 = b_deg["hotels"][0]
        h0.pop("poi_source_id", None)
        b_deg["risks"].extend(
            [
                {
                    "code": "toll_estimate_unverified",
                    "severity": "medium",
                    "route_id": r0["id"],
                    "option_id": "opt_not_applicable",
                    "title": "Unrelated option toll",
                    "details": "Should not waive applicable route toll",
                },
                {
                    "code": "overseas_poi_unverified",
                    "severity": "medium",
                    "hotel_id": h0["id"],
                    "option_id": "opt_not_applicable",
                    "title": "Unrelated option hotel",
                    "details": "Should not waive applicable hotel POI",
                },
            ]
        )
        res_deg = validate_trip_bundle.evaluate_bundle(b_deg)
        self.assertFalse(res_deg.valid)
        self.assertTrue(any("toll_estimate_unverified" in e for e in res_deg.errors), res_deg.errors)
        self.assertTrue(any("overseas_poi_unverified" in e for e in res_deg.errors), res_deg.errors)

    def test_overseas_driving_ignores_ownership_mismatched_vehicle_symmetrically(self) -> None:
        import validate_trip_bundle

        b_mis = make_clean_overseas_drive_bundle()
        b_mis["vehicles"][0]["ownership"] = "owned"
        b_mis["vehicles"][0]["energy_type"] = "ev"
        b_mis["vehicles"][0]["usable_range_km"] = 450
        b_mis["vehicles"][0]["charge_consumption_kwh_per_100km"] = 18.0
        for adv in b_mis["travel_prep"]["driving_advisories"]:
            adv.pop("ev_charging_guidance", None)

        res_mis = validate_trip_bundle.evaluate_bundle(b_mis)
        self.assertFalse(res_mis.valid)
        self.assertTrue(any("requires vehicle ownership='rental'" in e for e in res_mis.errors), res_mis.errors)
        self.assertFalse(
            any("ev_charging_guidance" in e for e in res_mis.errors),
            f"Ownership-mismatched owned EV must not be adopted by overseas driving context: {res_mis.errors}",
        )

    def test_intra_overseas_trip_omitting_travel_regions_still_enforces_travel_prep(self) -> None:
        import validate_trip_bundle

        b_jp = _make_jp_drive_bundle(["JP"])
        # Convert into a pure intra-JP trip (origin=JP, dest=JP, border_crossing=none) and omit trip.travel_regions + travel_prep
        b_jp["trip"]["origin"] = {"name_zh": "东京", "local_name": "東京", "jurisdiction": "JP", "timezone": "Asia/Tokyo"}
        b_jp["trip"]["destinations"] = [{"name_zh": "大阪", "local_name": "大阪", "jurisdiction": "JP", "timezone": "Asia/Tokyo"}]
        b_jp["trip"]["border_crossing"] = {"type": "none"}
        b_jp["trip"].pop("travel_regions", None)
        b_jp.pop("travel_prep", None)
        for opt in b_jp["transport_options"]:
            opt.pop("border_crossing", None)
            for leg in opt.get("legs") or []:
                leg["origin"] = dict(b_jp["trip"]["origin"])
                leg["destination"] = dict(b_jp["trip"]["destinations"][0])
                leg["border_crossing"] = {"type": "none"}

        res = validate_trip_bundle.evaluate_bundle(b_jp)
        self.assertFalse(res.valid)
        self.assertTrue(
            any("travel_prep is required" in e for e in res.errors),
            f"Intra-JP bundle omitting trip.travel_regions must still enforce travel_prep: {res.errors}",
        )


if __name__ == "__main__":
    unittest.main()
