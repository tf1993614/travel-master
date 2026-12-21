"""TDD M2 overseas & cross-border PDF regression tests (Issue #30 / ADR-0006)."""

from __future__ import annotations

import copy
import json
import re
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any

from tests.helpers import (
    PY,
    count_pdf_pages,
    ensure_chrome_or_skip,
    extract_footers,
    extract_sections,
    run_cli,
)

MILESTONE = "m2"


def _merge_cost_and_energy(bundle: dict[str, Any], tmpdir: Path, name: str) -> Path:
    raw_path = tmpdir / f"{name}_raw.json"
    cost_path = tmpdir / f"{name}_cost.json"
    full_path = tmpdir / f"{name}_full.json"
    raw_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    run_cli([PY, "scripts/cost_compare.py", str(raw_path), "--merge", "-o", str(cost_path)])
    run_cli([PY, "scripts/refuel_charge_planner.py", str(cost_path), "--merge", "-o", str(full_path)])
    return full_path


def _render_simple(
    bundle_path: Path,
    tmpdir: Path,
    prefix: str,
    *,
    skip_validation: bool = False,
) -> tuple[str, Path, int]:
    html_path = tmpdir / f"{prefix}.html"
    simple_pdf = tmpdir / f"{prefix}_simple.pdf"
    extra = ["--skip-validation"] if skip_validation else []
    run_cli(
        [
            PY,
            "scripts/render_pdf.py",
            str(bundle_path),
            str(simple_pdf),
            "--html-output",
            str(html_path),
            "--pdf-engine",
            "simple",
            *extra,
        ]
    )
    html_text = html_path.read_text(encoding="utf-8")
    simple_bytes = simple_pdf.read_bytes()
    assert simple_bytes.startswith(b"%PDF")
    simple_pages = count_pdf_pages(simple_bytes)
    return html_text, simple_pdf, simple_pages


def make_hmt_bilingual_bundle() -> dict[str, Any]:
    """HMT cross-border bundle (Shenzhen -> Hong Kong + Macao, 3 days, HKD + MOP, <= 6 components).

    Exercises:
    - Mainland-HMT Travel Region rollup + Border Crossing badge
    - HKD + MOP FX Snapshots with rate_date & provider summary
    - <= 6 non-zero components STILL auto-triggering Page 2b multi-currency audit ledger
    - Canonical Entry Advisories (one intentionally omitting `title` to test `jurisdictions[]` + `scope` fallback)
    - Traditional Chinese / English bilingual food & hotel tables (with city tax & parking notes)
    """
    sz = {"name_zh": "深圳", "local_name": "Shenzhen", "jurisdiction": "CN", "timezone": "Asia/Shanghai"}
    hk = {"name_zh": "香港", "local_name": "香港 · Hong Kong", "jurisdiction": "HK", "timezone": "Asia/Hong_Kong"}
    mo = {"name_zh": "澳门", "local_name": "澳門 · Macao", "jurisdiction": "MO", "timezone": "Asia/Macau"}
    sz_north = {
        "name_zh": "深圳北站",
        "local_name": "Shenzhenbei Station",
        "jurisdiction": "CN",
        "timezone": "Asia/Shanghai",
    }
    hk_wk = {
        "name_zh": "香港西九龙站",
        "local_name": "香港西九龍站 · West Kowloon",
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
                "local_name": "尖沙咀海景酒店 · Tsim Sha Tsui Harbour Hotel",
                "address": "香港九龍尖沙咀彌敦道 118 號",
                "check_in": "2026-10-10",
                "check_out": "2026-10-11",
                "nights": 1,
                "rooms": 1,
                "rating": "4.7",
                "nightly_rate": {"amount": "1200", "currency": "HKD"},
                "taxes_included": False,
                "extra_taxes_per_night": {"amount": "36", "currency": "HKD"},
                "parking_note": "住客泊車 HKD 320/晚，建議乘港鐵出行",
                "coords": {"lat": 22.297, "lon": 114.172},
                "source_id": "src-tripcom-hk-hotel",
                "poi_source_id": "src-tomtom-hk",
            },
            {
                "id": "hotel-mo-cotai",
                "city": "澳门",
                "jurisdiction": "MO",
                "name": "路氹城度假酒店",
                "local_name": "路氹城度假酒店 · Cotai Resort Hotel",
                "address": "澳門路氹連貫公路",
                "check_in": "2026-10-11",
                "check_out": "2026-10-12",
                "nights": 1,
                "rooms": 1,
                "rating": "4.8",
                "nightly_rate": {"amount": "1100", "currency": "MOP"},
                "taxes_included": True,
                "parking_note": "住客免費自助泊車（需前台登記車牌）",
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
                        "border_crossing": {"type": "mainland_hmt", "from_jurisdiction": "CN", "to_jurisdiction": "HK"},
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
                        "border_crossing": {"type": "international", "from_jurisdiction": "HK", "to_jurisdiction": "MO"},
                        "ticket_id": "tkt-hk-mo-ferry",
                        "day_index": 2,
                    },
                    {
                        "id": "leg-ret-hsr",
                        "role": "return",
                        "mode": "rail",
                        "origin": hk_wk,
                        "destination": sz_north,
                        "border_crossing": {"type": "mainland_hmt", "from_jurisdiction": "HK", "to_jurisdiction": "CN"},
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
                "not_applicable_reason": "高铁西九龙一地两检耗时更短且班次更稳。",
                "legs": [],
            },
        ],
        "daily_plan_option_id": "opt-hsr-ferry",
        "cost_inputs": {},
        "travel_prep": {
            "disclaimer": "以上入境、签注与口岸规则仅供参考，出发前请务必向目的地官方出入境网站、中国领事服务网及承运航司/铁路承运方复核最新政策。",
            "entry_advisories": [
                {
                    # Intentionally omit `title` to test canonical jurisdictions[] + scope fallback!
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
                        "local_name": "九記牛腩 · Kau Kee Restaurant",
                        "category": "港式粉面",
                        "area_or_address": "香港中環歌賦街 21 號",
                        "reason": "招牌清汤牛腩伊面，仅收现金",
                        "price_hint": {"min": "80", "max": "120", "currency": "HKD"},
                        "source_id": "src-tomtom-hk",
                        "poi_source_id": "src-tomtom-hk",
                    },
                    {
                        "name": "兰芳园",
                        "local_name": "蘭芳園 · Lan Fong Yuen",
                        "category": "茶餐厅",
                        "area_or_address": "香港中環結志街 2 號",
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
                        "activity": "香港港澳码头办理离境与登船手续",
                        "source_id": "src-official-ferry",
                    },
                    {
                        "time": "10:30-11:30",
                        "kind": "transport",
                        "leg_id": "leg-hk-mo-ferry",
                        "ticket_id": "tkt-hk-mo-ferry",
                        "activity": "喷射飞航 TJ-1030 香港 -> 澳门外港码头",
                        "source_id": "src-official-ferry",
                    },
                    {
                        "time": "14:00-17:30",
                        "kind": "sightseeing",
                        "area": "澳门半岛",
                        "coords": {"lat": 22.197, "lon": 113.541},
                        "activity": "大三巴牌坊与议事亭前地历史城区漫步",
                        "source_id": "src-tomtom-mo",
                    },
                ],
                "food_recommendations": [
                    {
                        "name": "安德鲁饼店",
                        "local_name": "安德魯餅店 · Lord Stow's Bakery",
                        "category": "葡式蛋挞",
                        "area_or_address": "澳門路環市區戴紳禮街 1 號",
                        "reason": "现烤葡式蛋挞焦糖酥脆",
                        "price_hint": {"min": "35", "max": "60", "currency": "MOP"},
                        "source_id": "src-tomtom-mo",
                        "poi_source_id": "src-tomtom-mo",
                    },
                    {
                        "name": "陈光记烧腊",
                        "local_name": "陳光記飯店 · Chan Kong Kei",
                        "category": "粤式烧腊",
                        "area_or_address": "澳門羅保博士街 19 號",
                        "reason": "黑椒烧鸭饭招牌必点",
                        "price_hint": {"min": "65", "max": "100", "currency": "MOP"},
                        "source_id": "src-tomtom-mo",
                        "poi_source_id": "src-tomtom-mo",
                    },
                ],
                "notes": ["港澳码头离境与入境需留足排队缓冲时间。"],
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
                    "summary": "多云，22-27°C",
                    "source_id": "src-openmeteo-hkmo",
                },
                "lodging": {"type": "return_home", "leg_id": "leg-ret-hsr", "name": "返抵深圳"},
                "timeline": [
                    {
                        "time": "16:00-17:00",
                        "kind": "buffer",
                        "leg_id": "leg-ret-hsr",
                        "activity": "香港西九龙站进站一地两检离境候车",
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
                        "activity": "深圳北站出站并乘车返家",
                        "source_id": "src-12306-hmt",
                    },
                ],
                "food_recommendations": [],
                "notes": ["高铁发车前至少提前 60 分钟抵达香港西九龙站办理离境通关。"],
            },
        ],
        "risks": [
            {
                "code": "option_not_applicable",
                "option_id": "opt-custom-ferry-only",
                "severity": "info",
                "title": "纯跨境巴士与轮渡方案未采纳",
                "details": "高铁西九龙一地两检耗时更短且班次更稳。",
            }
        ],
        "sources": [
            {
                "id": "src-12306-hmt",
                "provider": "12306 MCP",
                "provider_id": "12306",
                "label": "广深港高铁跨境车次与票价",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "G5607/G5612 深圳北<->香港西九龙二等座 CNY 75",
            },
            {
                "id": "src-hkmtr-local",
                "provider": "Hong Kong MTR Open Data",
                "provider_id": "hk_mtr",
                "label": "港铁官方票价表",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "西九龙周边港铁八达通票价 HKD 12",
            },
            {
                "id": "src-official-ferry",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "喷射飞航官方航班与票价",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.immd.gov.hk/",
                "details": "香港港澳码头 -> 澳门外港码头经济舱 HKD 175",
            },
            {
                "id": "src-fx-frankfurter",
                "provider": "Frankfurter (ECB)",
                "provider_id": "frankfurter",
                "label": "Frankfurter v2 港澳汇率快照",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "HKD/CNY=0.9200, MOP/CNY=0.8930",
            },
            {
                "id": "src-tomtom-hk",
                "provider": "TomTom Maps MCP",
                "provider_id": "tomtom_maps",
                "label": "TomTom 香港 POI 核验",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "© TomTom",
                "details": "香港酒店与餐饮坐标核验，© TomTom",
            },
            {
                "id": "src-tomtom-mo",
                "provider": "TomTom Maps MCP",
                "provider_id": "tomtom_maps",
                "label": "TomTom 澳门 POI 核验",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "© TomTom",
                "details": "澳门酒店与餐饮坐标核验，© TomTom",
            },
            {
                "id": "src-tripcom-hk-hotel",
                "provider": "Trip.com snapshot",
                "provider_id": "tripcom_snapshot",
                "label": "Trip.com 香港酒店快照",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "尖沙咀海景酒店 HKD 1200/晚 + HKD 36 附加税",
            },
            {
                "id": "src-tripcom-mo-hotel",
                "provider": "Trip.com snapshot",
                "provider_id": "tripcom_snapshot",
                "label": "Trip.com 澳门酒店快照",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "路氹城度假酒店 MOP 1100/晚 含税",
            },
            {
                "id": "src-openmeteo-hkmo",
                "provider": "Open-Meteo",
                "provider_id": "open_meteo",
                "label": "Open-Meteo 港澳天气",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "covered_dates": ["2026-10-10", "2026-10-11", "2026-10-12"],
                "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
                "details": "港澳 2026-10-10..2026-10-12 天气预报，Weather data by Open-Meteo.com (CC BY 4.0)",
            },
            {
                "id": "src-official-immd-hk",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "香港入境事务处官方入口",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.immd.gov.hk/hks/services/visas/visit-transit/visit-visa-entry-permit.html",
                "details": "往来港澳通行证与赴港签注核验",
            },
            {
                "id": "src-official-gov-mo",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "澳门特区政府入境入口",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.gov.mo/zh-hant/services/ps-1474/",
                "details": "往来港澳通行证与赴澳签注核验",
            },
            {
                "id": "src-bundled-essentials",
                "provider": "Bundled reference",
                "provider_id": "bundled_reference",
                "label": "港澳稳定实用基线",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "支付、通讯、电源与紧急电话基线",
            },
        ],
    }


class TestPdfOverseasHmtBilingualAndPage2b(unittest.TestCase):
    def test_hmt_bilingual_left_rail_fx_date_source_page2b_exact_sum_and_entry_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = make_hmt_bilingual_bundle()
            full_path = _merge_cost_and_energy(bundle, tmpdir, "hmt")
            merged = json.loads(full_path.read_text(encoding="utf-8"))

            # Verify bundle passes strict M2 validation first
            val = run_cli([PY, "scripts/validate_trip_bundle.py", str(full_path), "--strict", "--json"])
            val_data = json.loads(val.stdout)
            self.assertEqual(val_data["errors"], [])
            self.assertEqual(val_data["warnings"], [])

            reco_id = merged["cost_comparison"]["recommended_option_id"]
            reco_opt = next(o for o in merged["cost_comparison"]["options"] if o["option_id"] == reco_id)
            self.assertLessEqual(len(reco_opt["components"]), 6)

            html_text, _pdf, total_pages = _render_simple(full_path, tmpdir, "hmt")
            sections = extract_sections(html_text)
            self.assertEqual(total_pages, len(sections))
            self.assertEqual(extract_footers(html_text), [f"第 {i} / {total_pages} 页" for i in range(1, total_pages + 1)])

            # 1. Overview left rail: Travel Region, Border Crossing badge, FX rate + date + source, title-less Entry Advisory tag
            overview_html = next(body for pid, _, body in sections if pid == "overview")
            self.assertIn("大陆 + 境外跨境", overview_html)
            self.assertIn("内地—港澳台跨境", overview_html)
            self.assertIn("HKD 0.9200", overview_html)
            self.assertIn("MOP 0.8930", overview_html)
            self.assertIn("2026-10-01", overview_html)
            self.assertIn("Frankfurter (ECB)", overview_html)
            self.assertIn("HK", overview_html)

            # 2. Page 2b multi-currency audit ledger auto-triggers even with <= 6 components, exact cent reconciliation
            import render_pdf

            doc = render_pdf.plan_document(merged)
            self.assertTrue(doc.gates.is_overseas)
            self.assertTrue(doc.gates.has_fx)
            self.assertTrue(doc.gates.need_ledger)
            self.assertEqual(doc.total_pages, total_pages)
            self.assertEqual(doc.footers(), tuple(extract_footers(html_text)))
            self.assertIsNotNone(doc.ledger)
            assert doc.ledger is not None
            self.assertEqual(sum((r.amount for r in doc.ledger.rows), Decimal("0")), doc.ledger.components_sum)
            self.assertEqual(doc.ledger.components_sum, doc.ledger.total)
            self.assertEqual(doc.ledger.total, Decimal(reco_opt["total"]))
            hotels_row = doc.ledger.row("hotels")
            self.assertIsNotNone(hotels_row)
            assert hotels_row is not None
            self.assertEqual(
                dict((cur, amt) for amt, cur in hotels_row.original_amounts),
                {"HKD": Decimal("1236.00"), "MOP": Decimal("1100.00")},
            )

            self.assertIn("costs-ledger", [pid for pid, _, _ in sections])
            ledger_html = next(body for pid, _, body in sections if pid == "costs-ledger")
            self.assertIn("1 HKD = 0.9200 CNY", ledger_html)
            self.assertIn("1 MOP = 0.8930 CNY", ledger_html)
            self.assertIn("HKD 1,236.00", ledger_html)
            self.assertIn("MOP 1,100.00", ledger_html)
            self.assertIn(doc.ledger.formatted_total, ledger_html)

            # 3. Bilingual food (with reason + price_hint) & hotel (with city/extra tax + parking)
            day1_html = next(body for pid, _, body in sections if pid == "day-1")
            self.assertIn("当地原文与地址", day1_html)
            self.assertIn("九記牛腩 · Kau Kee Restaurant", day1_html)
            self.assertIn("招牌清汤牛腩伊面，仅收现金", day1_html)
            self.assertIn("丝袜奶茶与葱油鸡扒捞丁", day1_html)

            hotel_html = next(body for pid, cls, body in sections if "hotels" in cls)
            self.assertIn("当地原文名与导航地址", hotel_html)
            self.assertIn("Tsim Sha Tsui Harbour Hotel", hotel_html)
            self.assertIn("HKD 36.00/晚", hotel_html)
            self.assertIn("住客泊車 HKD 320/晚", hotel_html)
            self.assertIn("住客免費自助泊車", hotel_html)

            # 4. Page 4.5 single page (<= 4 advisories) with title-less Entry Advisory derived from jurisdictions[] + scope
            tp_pages = [(pid, body) for pid, cls, body in sections if "travel-prep" in cls]
            self.assertEqual(len(tp_pages), 1)
            tp_html = tp_pages[0][1]
            self.assertIn("[ ] ", tp_html)
            self.assertIn("港澳台签注", tp_html)
            self.assertIn("HK", tp_html)
            self.assertNotIn("[ ] 入境核验", tp_html)
            self.assertIn("https://www.immd.gov.hk/", tp_html)
            self.assertIn("支付与货币", tp_html)
            self.assertIn("电源与插头", tp_html)

            # 5. Source Index legal attributions
            src_html = next(body for pid, cls, body in sections if "source-index" in cls)
            self.assertIn("Open-Meteo.com (CC BY 4.0)", src_html)
            self.assertIn("© TomTom", src_html)


def make_japan_jpy_redeye_bundle() -> dict[str, Any]:
    """Japan bundle (Shanghai -> Tokyo + Osaka, 4 days): JPY 0dp, Shinkansen reference_range, red-eye early check-in, CN->JP redline."""
    sh = {"name_zh": "上海", "local_name": "Shanghai", "jurisdiction": "CN", "timezone": "Asia/Shanghai"}
    pvg = {"name_zh": "上海浦东国际机场", "local_name": "Shanghai Pudong Intl", "jurisdiction": "CN", "timezone": "Asia/Shanghai", "code": "PVG", "terminal": "T1"}
    hnd = {"name_zh": "东京羽田机场", "local_name": "東京国際空港（羽田）", "jurisdiction": "JP", "timezone": "Asia/Tokyo", "code": "HND", "terminal": "T3"}
    kix = {"name_zh": "大阪关西机场", "local_name": "関西国際空港", "jurisdiction": "JP", "timezone": "Asia/Tokyo", "code": "KIX", "terminal": "T1"}
    tokyo = {"name_zh": "东京", "local_name": "東京 · Tokyo", "jurisdiction": "JP", "timezone": "Asia/Tokyo"}
    osaka = {"name_zh": "大阪", "local_name": "大阪 · Osaka", "jurisdiction": "JP", "timezone": "Asia/Tokyo"}
    return {
        "schema_version": "trip_bundle.v2",
        "generated_at": "2026-10-01T09:00:00+08:00",
        "trip": {
            "title": "上海至东京大阪4日红眼航班与新干线游",
            "origin": sh,
            "destinations": [tokyo, osaka],
            "destination": "东京、大阪",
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
                "to_jurisdiction": "JP",
                "override_reason": None,
            },
            "traveler_documents": {
                "passport_jurisdictions": ["CN"],
                "driver_license_jurisdictions": ["CN"],
            },
            "preferences": {
                "budget_tier": "comfort",
                "priority": "balanced",
                "compare_modes": ["flight_transit", "flight_rental"],
            },
        },
        "fx_rates": [
            {
                "base": "CNY",
                "quote": "JPY",
                "rate": "21.18",
                "rate_date": "2026-10-01",
                "rate_type": "reference_mid",
                "retrieved_at": "2026-10-01T09:00:00+08:00",
                "source_id": "src-fx-frankfurter-jp",
                "disclaimer": "参考中间汇率，倒数折算零隐性汇差。",
            }
        ],
        "routes": [
            {
                "id": "route-hnd-shinjuku",
                "mode": "public_transit",
                "origin": hnd,
                "destination": tokyo,
                "travel_regions": ["overseas"],
                "distance_km": 22,
                "duration_min": 40,
                "fare": {"amount": "1400", "currency": "JPY"},
                "source_id": "src-transitous-jp",
            },
            {
                "id": "route-osaka-kix",
                "mode": "public_transit",
                "origin": osaka,
                "destination": kix,
                "travel_regions": ["overseas"],
                "distance_km": 48,
                "duration_min": 45,
                "fare": {"amount": "1450", "currency": "JPY"},
                "source_id": "src-transitous-jp",
            },
        ],
        "tickets": [
            {
                "id": "tkt-pvg-hnd-redeye",
                "transport_type": "flight",
                "provider": "Kiwi.com MCP",
                "carrier": "China Eastern",
                "service_no": "MU575",
                "origin_hub": pvg,
                "destination_hub": hnd,
                "depart_at": "2026-10-10T23:55:00+08:00",
                "arrive_at": "2026-10-11T04:05:00+09:00",
                "duration_min": 190,
                "fare_status": "live_exact",
                "fare": {"amount": "1650", "currency": "CNY"},
                "taxes_included": True,
                "count": 2,
                "source_id": "src-kiwi-jp",
                "flight_details": {
                    "stops": 0,
                    "is_self_transfer": False,
                    "checked_baggage": {"included": True, "allowance": "2x23kg", "extra_fee": None},
                    "refund_change_policy": {"status": "verified", "summary": "起飞前可改签"},
                },
            },
            {
                "id": "tkt-shinkansen-tyo-osa",
                "transport_type": "rail",
                "provider": "Official Government / Carrier Portal",
                "carrier": "JR Central",
                "service_no": "Nozomi 27",
                "origin_hub": tokyo,
                "destination_hub": osaka,
                "depart_at": "2026-10-12T10:00:00+09:00",
                "arrive_at": "2026-10-12T12:27:00+09:00",
                "duration_min": 147,
                "fare_status": "reference_range",
                "fare": {"amount": "14720", "currency": "JPY"},
                "fare_range": {"min": "13870", "max": "14920", "currency": "JPY"},
                "taxes_included": True,
                "count": 2,
                "source_id": "src-official-smartex",
            },
            {
                "id": "tkt-kix-pvg-ret",
                "transport_type": "flight",
                "provider": "Kiwi.com MCP",
                "carrier": "China Eastern",
                "service_no": "MU516",
                "origin_hub": kix,
                "destination_hub": pvg,
                "depart_at": "2026-10-13T16:30:00+09:00",
                "arrive_at": "2026-10-13T18:10:00+08:00",
                "duration_min": 160,
                "fare_status": "live_exact",
                "fare": {"amount": "1550", "currency": "CNY"},
                "taxes_included": True,
                "count": 2,
                "source_id": "src-kiwi-jp",
                "flight_details": {
                    "stops": 0,
                    "is_self_transfer": False,
                    "checked_baggage": {"included": True, "allowance": "2x23kg", "extra_fee": None},
                    "refund_change_policy": {"status": "verified", "summary": "起飞前可改签"},
                },
            },
        ],
        "vehicles": [],
        "hotels": [
            {
                "id": "hotel-tokyo-shinjuku",
                "city": "东京",
                "jurisdiction": "JP",
                "name": "东京新宿京王广场酒店",
                "local_name": "京王プラザホテル東京",
                "address": "東京都新宿区西新宿 2-2-1",
                "check_in": "2026-10-10",
                "check_out": "2026-10-12",
                "nights": 2,
                "rooms": 1,
                "rating": "4.6",
                "includes_early_checkin_night": True,
                "nightly_rate": {"amount": "22000", "currency": "JPY"},
                "taxes_included": False,
                "extra_taxes_per_night": {"amount": "200", "currency": "JPY"},
                "parking_note": "住客停车 JPY 2,000/晚，建议乘电车",
                "coords": {"lat": 35.690, "lon": 139.694},
                "source_id": "src-tripcom-jp-hotel",
                "poi_source_id": "src-tomtom-jp",
            },
            {
                "id": "hotel-osaka-namba",
                "city": "大阪",
                "jurisdiction": "JP",
                "name": "大阪难波瑞士南海酒店",
                "local_name": "スイスホテル南海大阪",
                "address": "大阪府大阪市中央区難波 5-1-60",
                "check_in": "2026-10-12",
                "check_out": "2026-10-13",
                "nights": 1,
                "rooms": 1,
                "rating": "4.7",
                "nightly_rate": {"amount": "24000", "currency": "JPY"},
                "taxes_included": False,
                "extra_taxes_per_night": {"amount": "300", "currency": "JPY"},
                "parking_note": "直通南海难波站，无需租车",
                "coords": {"lat": 34.664, "lon": 135.501},
                "source_id": "src-tripcom-jp-hotel",
                "poi_source_id": "src-tomtom-jp",
            },
        ],
        "transport_options": [
            {
                "id": "opt-flight-shinkansen",
                "name": "直飞+东海道新干线（のぞみ）",
                "template": "flight_transit",
                "applicability": "applicable",
                "legs": [
                    {
                        "id": "leg-jp-out",
                        "role": "outbound",
                        "mode": "flight",
                        "origin": pvg,
                        "destination": hnd,
                        "border_crossing": {"type": "international", "from_jurisdiction": "CN", "to_jurisdiction": "JP"},
                        "ticket_id": "tkt-pvg-hnd-redeye",
                        "day_index": 1,
                    },
                    {
                        "id": "leg-hnd-city",
                        "role": "airport_transfer",
                        "mode": "public_transit",
                        "origin": hnd,
                        "destination": tokyo,
                        "border_crossing": {"type": "none", "from_jurisdiction": "JP", "to_jurisdiction": "JP"},
                        "route_id": "route-hnd-shinjuku",
                        "day_index": 2,
                    },
                    {
                        "id": "leg-shinkansen",
                        "role": "intercity",
                        "mode": "rail",
                        "origin": tokyo,
                        "destination": osaka,
                        "border_crossing": {"type": "none", "from_jurisdiction": "JP", "to_jurisdiction": "JP"},
                        "ticket_id": "tkt-shinkansen-tyo-osa",
                        "day_index": 3,
                    },
                    {
                        "id": "leg-osa-kix",
                        "role": "airport_transfer",
                        "mode": "public_transit",
                        "origin": osaka,
                        "destination": kix,
                        "border_crossing": {"type": "none", "from_jurisdiction": "JP", "to_jurisdiction": "JP"},
                        "route_id": "route-osaka-kix",
                        "day_index": 4,
                    },
                    {
                        "id": "leg-jp-ret",
                        "role": "return",
                        "mode": "flight",
                        "origin": kix,
                        "destination": pvg,
                        "border_crossing": {"type": "international", "from_jurisdiction": "JP", "to_jurisdiction": "CN"},
                        "ticket_id": "tkt-kix-pvg-ret",
                        "day_index": 4,
                    },
                ],
            },
            {
                "id": "opt-jp-rental",
                "name": "日本落地租车自驾",
                "template": "flight_rental",
                "applicability": "not_applicable",
                "not_applicable_reason": "持中国大陆驾照在日本无法合法自驾（CN -> JP 驾照红线，商业翻译件无效）。",
                "legs": [],
            },
        ],
        "daily_plan_option_id": "opt-flight-shinkansen",
        "cost_inputs": {},
        "travel_prep": {
            "disclaimer": "以上日本入境签证与 Visit Japan Web 规则仅供参考，出发前请务必通过日本外务省官网及承运航司复核最新要求。",
            "entry_advisories": [
                {
                    "title": "日本短期旅游签证与 Visit Japan Web 核验",
                    "jurisdictions": ["JP"],
                    "scope": "destination",
                    "passport_basis": "CN",
                    "policy_summary": "中国大陆护照须提前办妥有效日本签证；建议出发前在 Visit Japan Web 预填海关与入境申报。",
                    "verification_status": "official_source_checked",
                    "official_portal_url": "https://www.mofa.go.jp/j_info/visit/visa/",
                    "source_id": "src-official-jp-mofa",
                    "recheck_before_departure": True,
                }
            ],
            "practical_essentials": {
                "payments": "大城市支持 Suica/ICOCA 交通卡与 Visa/Mastercard，拉面店与神社建议备少量 JPY 现金。",
                "connectivity": "日本高速 eSIM 或国际漫游流量包。",
                "power_and_plugs": "美标两脚扁插 Type A，电压 100V（手机相机充电器通常宽压兼容）。",
                "emergency_and_local_rules": "报警 110 / 急救 119；电车内保持静音且切勿边走边吃。",
                "source_id": "src-bundled-jp",
            },
        },
        "daily_plans": [
            {
                "day_index": 1,
                "date": "2026-10-10",
                "timezone": "Asia/Shanghai",
                "base_place": sh,
                "leg_ids": ["leg-jp-out"],
                "weather": {
                    "forecast_date": "2026-10-10",
                    "coverage_status": "exact",
                    "summary": "多云，17-23°C",
                    "source_id": "src-openmeteo-jp",
                },
                "lodging": {
                    "type": "in_transit",
                    "leg_id": "leg-jp-out",
                    "name": "红眼航班 MU575 机上过夜",
                    "source_id": "src-kiwi-jp",
                },
                "timeline": [
                    {
                        "time": "21:20-23:55",
                        "kind": "buffer",
                        "leg_id": "leg-jp-out",
                        "activity": "浦东机场 T1 国际航班值机与边检安检",
                        "source_id": "src-kiwi-jp",
                    },
                    {
                        "time": "23:55-04:05",
                        "end_timezone": "Asia/Tokyo",
                        "end_day_offset": 1,
                        "kind": "transport",
                        "leg_id": "leg-jp-out",
                        "ticket_id": "tkt-pvg-hnd-redeye",
                        "activity": "红眼航班 MU575 上海浦东 -> 东京羽田（次日凌晨落地）",
                        "source_id": "src-kiwi-jp",
                    },
                ],
                "food_recommendations": [],
                "notes": ["已提前预订 10 月 10 日起算的早到提前入住夜，凌晨抵达新宿即可直接入住补觉。"],
            },
            {
                "day_index": 2,
                "date": "2026-10-11",
                "timezone": "Asia/Tokyo",
                "base_place": tokyo,
                "leg_ids": ["leg-hnd-city"],
                "weather": {
                    "forecast_date": "2026-10-11",
                    "coverage_status": "exact",
                    "summary": "晴，15-22°C",
                    "source_id": "src-openmeteo-jp",
                },
                "lodging": {
                    "type": "hotel",
                    "hotel_id": "hotel-tokyo-shinjuku",
                    "name": "东京新宿京王广场酒店",
                    "coords": {"lat": 35.690, "lon": 139.694},
                    "source_id": "src-tripcom-jp-hotel",
                },
                "timeline": [
                    {
                        "time": "04:05-05:10",
                        "kind": "buffer",
                        "leg_id": "leg-jp-out",
                        "activity": "羽田机场 T3 入境边检、提取行李与海关通关",
                        "source_id": "src-kiwi-jp",
                    },
                    {
                        "time": "05:30-06:10",
                        "kind": "transport",
                        "leg_id": "leg-hnd-city",
                        "activity": "利木津巴士/电车前往新宿酒店直接办理早到入住",
                        "source_id": "src-transitous-jp",
                    },
                    {
                        "time": "13:30-17:30",
                        "kind": "sightseeing",
                        "area": "新宿/明治神宫",
                        "coords": {"lat": 35.676, "lon": 139.699},
                        "activity": "明治神宫与表参道漫步",
                        "source_id": "src-tomtom-jp",
                    },
                ],
                "food_recommendations": [
                    {
                        "name": "一兰拉面新宿中央东口店",
                        "local_name": "一蘭 新宿中央東口店",
                        "category": "豚骨拉面",
                        "area_or_address": "東京都新宿区新宿 3-34-11 ピースビル B1F",
                        "reason": "24 小时营业，单人隔间点单",
                        "price_hint": {"min": "1500", "max": "2500", "currency": "JPY"},
                        "source_id": "src-tomtom-jp",
                        "poi_source_id": "src-tomtom-jp",
                    },
                    {
                        "name": "叙叙苑新宿西口店",
                        "local_name": "叙々苑 新宿西口ハルク店",
                        "category": "日式烤肉",
                        "area_or_address": "東京都新宿区西新宿 1-5-1",
                        "reason": "午间和牛套餐性价比高",
                        "price_hint": {"min": "4000", "max": "7000", "currency": "JPY"},
                        "source_id": "src-tomtom-jp",
                        "poi_source_id": "src-tomtom-jp",
                    },
                    {
                        "name": "回忆横丁烤串",
                        "local_name": "新宿西口思い出横丁",
                        "category": "居酒屋烧鸟",
                        "area_or_address": "東京都新宿区西新宿 1-2",
                        "reason": "昭和风情炭火烧鸟小巷",
                        "price_hint": {"min": "2000", "max": "3500", "currency": "JPY"},
                        "source_id": "src-tomtom-jp",
                        "poi_source_id": "src-tomtom-jp",
                    },
                ],
                "notes": ["凌晨早到已含提前入住夜，上午休整后再开始市区游览。"],
            },
            {
                "day_index": 3,
                "date": "2026-10-12",
                "timezone": "Asia/Tokyo",
                "base_place": osaka,
                "leg_ids": ["leg-shinkansen"],
                "weather": {
                    "forecast_date": "2026-10-12",
                    "coverage_status": "exact",
                    "summary": "多云，16-24°C",
                    "source_id": "src-openmeteo-jp",
                },
                "lodging": {
                    "type": "hotel",
                    "hotel_id": "hotel-osaka-namba",
                    "name": "大阪难波瑞士南海酒店",
                    "coords": {"lat": 34.664, "lon": 135.501},
                    "source_id": "src-tripcom-jp-hotel",
                },
                "timeline": [
                    {
                        "time": "09:20-10:00",
                        "kind": "buffer",
                        "leg_id": "leg-shinkansen",
                        "activity": "东京站新干线闸机进站候车",
                        "source_id": "src-official-smartex",
                    },
                    {
                        "time": "10:00-12:27",
                        "kind": "transport",
                        "leg_id": "leg-shinkansen",
                        "ticket_id": "tkt-shinkansen-tyo-osa",
                        "activity": "东海道新干线 のぞみ 27 东京 -> 新大阪",
                        "source_id": "src-official-smartex",
                    },
                    {
                        "time": "12:27-12:45",
                        "kind": "buffer",
                        "leg_id": "leg-shinkansen",
                        "activity": "新大阪站出站换乘御堂筋线前往难波",
                        "source_id": "src-official-smartex",
                    },
                    {
                        "time": "15:00-18:00",
                        "kind": "sightseeing",
                        "area": "道顿堀/心斋桥",
                        "coords": {"lat": 34.668, "lon": 135.501},
                        "activity": "道顿堀与心斋桥商业街漫步",
                        "source_id": "src-tomtom-jp",
                    },
                ],
                "food_recommendations": [
                    {
                        "name": "蟹道乐道顿堀本店",
                        "local_name": "かに道楽 道頓堀本店",
                        "category": "怀石蟹料理",
                        "area_or_address": "大阪府大阪市中央区道頓堀 1-6-18",
                        "reason": "大阪地标蟹料理，建议预约",
                        "price_hint": {"min": "6000", "max": "10000", "currency": "JPY"},
                        "source_id": "src-tomtom-jp",
                        "poi_source_id": "src-tomtom-jp",
                    },
                    {
                        "name": "美津のお好み焼き",
                        "local_name": "美津の お好み焼き",
                        "category": "大阪烧",
                        "area_or_address": "大阪府大阪市中央区道頓堀 1-4-15",
                        "reason": "老字号山药烧",
                        "price_hint": {"min": "1800", "max": "2800", "currency": "JPY"},
                        "source_id": "src-tomtom-jp",
                        "poi_source_id": "src-tomtom-jp",
                    },
                ],
                "notes": ["特大件行李（三边和 160-250cm）乘新干线须提前预约行李席。"],
            },
            {
                "day_index": 4,
                "date": "2026-10-13",
                "timezone": "Asia/Tokyo",
                "base_place": osaka,
                "leg_ids": ["leg-osa-kix", "leg-jp-ret"],
                "weather": {
                    "forecast_date": "2026-10-13",
                    "coverage_status": "exact",
                    "summary": "晴，16-23°C",
                    "source_id": "src-openmeteo-jp",
                },
                "lodging": {"type": "return_home", "leg_id": "leg-jp-ret", "name": "返抵上海"},
                "timeline": [
                    {
                        "time": "12:50-13:35",
                        "kind": "transport",
                        "leg_id": "leg-osa-kix",
                        "activity": "南海电铁 Rapi:t 前往关西国际机场 T1",
                        "source_id": "src-transitous-jp",
                    },
                    {
                        "time": "13:45-16:30",
                        "kind": "buffer",
                        "leg_id": "leg-jp-ret",
                        "activity": "关西机场国际值机、退税与出境安检",
                        "source_id": "src-kiwi-jp",
                    },
                    {
                        "time": "16:30-18:10",
                        "end_timezone": "Asia/Shanghai",
                        "end_day_offset": 0,
                        "kind": "transport",
                        "leg_id": "leg-jp-ret",
                        "ticket_id": "tkt-kix-pvg-ret",
                        "activity": "航班 MU516 大阪关西 -> 上海浦东",
                        "source_id": "src-kiwi-jp",
                    },
                    {
                        "time": "18:10-19:15",
                        "timezone": "Asia/Shanghai",
                        "kind": "buffer",
                        "leg_id": "leg-jp-ret",
                        "activity": "浦东机场入境通关与提取行李返家",
                        "source_id": "src-kiwi-jp",
                    },
                ],
                "food_recommendations": [],
                "notes": ["关西机场安检排队较长，务必提前 2.5 小时以上抵达。"],
            },
        ],
        "risks": [
            {
                "code": "driver_license_ineligible",
                "option_id": "opt-jp-rental",
                "severity": "high",
                "title": "日本租车自驾触发驾照红线",
                "details": "中国大陆驾照未加入 1949 日内瓦公约，在日本无法合法自驾，已淘汰该方案。",
            }
        ],
        "sources": [
            {
                "id": "src-kiwi-jp",
                "provider": "Kiwi.com MCP",
                "provider_id": "kiwi_flights",
                "label": "Kiwi 中日往返航班报价",
                "retrieved_at": "2026-10-01T09:00:00+08:00",
                "details": "MU575 PVG->HND, MU516 KIX->PVG 含税含托运行李",
            },
            {
                "id": "src-official-smartex",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "JR Central SmartEX 东海道新干线参考票价",
                "retrieved_at": "2026-10-01T09:00:00+08:00",
                "url": "https://smart-ex.jp/",
                "details": "东京 -> 新大阪 のぞみ 指定席参考区间 JPY 13,870-14,920",
            },
            {
                "id": "src-transitous-jp",
                "provider": "Transitous / MOTIS",
                "provider_id": "transitous",
                "label": "Transitous 日本机场铁路接驳",
                "retrieved_at": "2026-10-01T09:00:00+08:00",
                "attribution": "Routing by Transitous / MOTIS (public GTFS feeds)",
                "details": "羽田/关西机场铁路接驳，Routing by Transitous / MOTIS (public GTFS feeds)",
            },
            {
                "id": "src-fx-frankfurter-jp",
                "provider": "Frankfurter (ECB)",
                "provider_id": "frankfurter",
                "label": "Frankfurter v2 日元倒数汇率快照",
                "retrieved_at": "2026-10-01T09:00:00+08:00",
                "details": "1 CNY = 21.18 JPY",
            },
            {
                "id": "src-tomtom-jp",
                "provider": "TomTom Maps MCP",
                "provider_id": "tomtom_maps",
                "label": "TomTom 东京大阪 POI",
                "retrieved_at": "2026-10-01T09:00:00+08:00",
                "attribution": "© TomTom",
                "details": "新宿/道顿堀 POI 核验，© TomTom",
            },
            {
                "id": "src-tripcom-jp-hotel",
                "provider": "Trip.com snapshot",
                "provider_id": "tripcom_snapshot",
                "label": "Trip.com 日本酒店快照",
                "retrieved_at": "2026-10-01T09:00:00+08:00",
                "details": "新宿京王含早到夜 2 晚 JPY 22,000/晚 + 大阪南海 1 晚 JPY 24,000/晚",
            },
            {
                "id": "src-openmeteo-jp",
                "provider": "Open-Meteo",
                "provider_id": "open_meteo",
                "label": "Open-Meteo 日本天气",
                "retrieved_at": "2026-10-01T09:00:00+08:00",
                "covered_dates": ["2026-10-10", "2026-10-11", "2026-10-12", "2026-10-13"],
                "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
                "details": "2026-10-10..2026-10-13 东京大阪预报，Weather data by Open-Meteo.com (CC BY 4.0)",
            },
            {
                "id": "src-official-jp-mofa",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "日本外务省签证官方入口",
                "retrieved_at": "2026-10-01T09:00:00+08:00",
                "url": "https://www.mofa.go.jp/j_info/visit/visa/",
                "details": "中国大陆护照短期签证要求",
            },
            {
                "id": "src-bundled-jp",
                "provider": "Bundled reference",
                "provider_id": "bundled_reference",
                "label": "日本出行实用基线",
                "retrieved_at": "2026-10-01T09:00:00+08:00",
                "details": "支付、通讯、电源与紧急电话基线",
            },
        ],
    }


class TestPdfOverseasJapanJpyAndRedeye(unittest.TestCase):
    def test_japan_jpy_zero_decimals_estimated_range_reciprocal_fx_and_redeye_early_checkin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = make_japan_jpy_redeye_bundle()
            full_path = _merge_cost_and_energy(bundle, tmpdir, "jp")
            merged = json.loads(full_path.read_text(encoding="utf-8"))

            val = run_cli([PY, "scripts/validate_trip_bundle.py", str(full_path), "--strict", "--json"])
            val_data = json.loads(val.stdout)
            self.assertEqual(val_data["errors"], [])
            self.assertEqual(val_data["warnings"], [])

            reco_id = merged["cost_comparison"]["recommended_option_id"]
            reco_opt = next(o for o in merged["cost_comparison"]["options"] if o["option_id"] == reco_id)
            self.assertEqual(reco_opt["status"], "estimated")
            self.assertIsNotNone(reco_opt["total_range"])

            html_text, _pdf, total_pages = _render_simple(full_path, tmpdir, "jp")
            sections = extract_sections(html_text)
            self.assertEqual(total_pages, len(sections))
            self.assertEqual(extract_footers(html_text), [f"第 {i} / {total_pages} 页" for i in range(1, total_pages + 1)])

            # 1. Overview left rail: UTC+8 -> UTC+9 (+1h), reciprocal FX (1 CNY=21.18 JPY), date + provider, border badge
            overview_html = next(body for pid, _, body in sections if pid == "overview")
            self.assertIn("UTC+8 → UTC+9（+1h）", overview_html)
            self.assertIn("1 CNY=21.18 JPY", overview_html)
            self.assertIn("2026-10-01", overview_html)
            self.assertIn("Frankfurter (ECB)", overview_html)
            self.assertIn("国际跨境", overview_html)
            # Estimated overview banner shows BOTH range AND original currency summary
            self.assertIn("区间", overview_html)
            self.assertIn("JPY ", overview_html)

            # 2. Cost dashboard 2x2 card: estimated range AND original currency JPY 0dp (no .00!), plus redline not_applicable strip
            costs_html = next(body for pid, _, body in sections if pid == "costs-1")
            self.assertIn("估算区间", costs_html)
            self.assertIn("JPY ", costs_html)
            self.assertNotRegex(costs_html, r"JPY\s+[\d,]+\.\d{2}")
            self.assertIn("CN -&gt; JP 驾照红线", costs_html)

            # 3. Page 2b multi-currency ledger: reciprocal FX note, JPY 0dp exact formatting, strict sum == total
            import render_pdf

            doc = render_pdf.plan_document(merged)
            self.assertIsNotNone(doc.ledger)
            assert doc.ledger is not None
            self.assertEqual(sum((r.amount for r in doc.ledger.rows), Decimal("0")), doc.ledger.components_sum)
            self.assertEqual(doc.ledger.components_sum, doc.ledger.total)
            self.assertEqual(doc.ledger.total, Decimal(reco_opt["total"]))
            for row in doc.ledger.rows:
                for amt, cur in row.original_amounts:
                    if cur == "JPY":
                        self.assertEqual(amt.as_tuple().exponent, 0)

            ledger_html = next(body for pid, _, body in sections if pid == "costs-ledger")
            self.assertIn("1 CNY = 21.18 JPY（倒数）", ledger_html)
            self.assertNotRegex(ledger_html, r"JPY\s+[\d,]+\.\d{2}")
            self.assertIn(doc.ledger.formatted_total, ledger_html)

            # 4. Red-eye boarding pass (UTC+8 -> UTC+9, +1天) & early check-in reconciliation + accommodation tax
            day1_html = next(body for pid, _, body in sections if pid == "day-1")
            self.assertIn("MU575", day1_html)
            self.assertIn("+1天", day1_html)
            self.assertIn("UTC+8", day1_html)
            self.assertIn("UTC+9", day1_html)

            day2_html = next(body for pid, _, body in sections if pid == "day-2")
            self.assertIn("含早到提前入住夜", day2_html)
            self.assertIn("一蘭 新宿中央東口店", day2_html)
            self.assertIn("JPY 1,500–2,500", day2_html)

            hotel_html = next(body for pid, cls, body in sections if "hotels" in cls)
            self.assertIn("京王プラザホテル東京", hotel_html)
            self.assertIn("含早到提前入住夜", hotel_html)
            self.assertIn("含提前入住夜 +1 晚", hotel_html)
            self.assertIn("到店城市/附加税 JPY 200/晚", hotel_html)

    def test_jpy_as_settlement_currency_prints_zero_decimal_totals_strictly(self) -> None:
        import render_pdf

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = make_japan_jpy_redeye_bundle()
            bundle["trip"]["currency"] = "JPY"
            full_path = _merge_cost_and_energy(bundle, tmpdir, "jp_settle")
            merged = json.loads(full_path.read_text(encoding="utf-8"))
            reco_id = merged["cost_comparison"]["recommended_option_id"]
            reco_opt = next(o for o in merged["cost_comparison"]["options"] if o["option_id"] == reco_id)

            doc = render_pdf.plan_document(merged)
            self.assertIsNotNone(doc.ledger)
            assert doc.ledger is not None
            self.assertEqual(doc.ledger.settlement_currency, "JPY")
            self.assertEqual(doc.ledger.total.as_tuple().exponent, 0)
            for row in doc.ledger.rows:
                self.assertEqual(row.amount.as_tuple().exponent, 0)
            self.assertEqual(sum((r.amount for r in doc.ledger.rows), Decimal("0")), doc.ledger.components_sum)
            self.assertEqual(doc.ledger.components_sum, doc.ledger.total)
            self.assertEqual(doc.ledger.total, Decimal(reco_opt["total"]))

            html_text, _pdf, _pages = _render_simple(full_path, tmpdir, "jp_settle")
            sections = extract_sections(html_text)
            ledger_html = next(body for pid, _, body in sections if pid == "costs-ledger")
            self.assertNotRegex(ledger_html, r"JPY\s+[\d,]+\.\d{2}")
            self.assertIn(doc.ledger.formatted_total, ledger_html)


def make_schengen_openjaw_ev_drive_bundle() -> dict[str, Any]:
    """Schengen open-jaw EV driving bundle (Shanghai -> Paris -> Zurich -> Milan, 4 days, EUR + CHF, >4 advisories)."""
    sh = {"name_zh": "上海", "local_name": "Shanghai", "jurisdiction": "CN", "timezone": "Asia/Shanghai"}
    pvg = {"name_zh": "上海浦东国际机场", "local_name": "Shanghai Pudong Intl", "jurisdiction": "CN", "timezone": "Asia/Shanghai", "code": "PVG", "terminal": "T2"}
    cdg = {"name_zh": "巴黎戴高乐机场", "local_name": "Paris Charles de Gaulle", "jurisdiction": "FR", "timezone": "Europe/Paris", "code": "CDG", "terminal": "2E"}
    paris = {"name_zh": "巴黎", "local_name": "Paris", "jurisdiction": "FR", "timezone": "Europe/Paris"}
    zurich = {"name_zh": "苏黎世", "local_name": "Zürich", "jurisdiction": "CH", "timezone": "Europe/Zurich"}
    milan = {"name_zh": "米兰", "local_name": "Milano", "jurisdiction": "IT", "timezone": "Europe/Rome"}
    mxp = {"name_zh": "米兰马尔彭萨机场", "local_name": "Milano Malpensa", "jurisdiction": "IT", "timezone": "Europe/Rome", "code": "MXP", "terminal": "T1"}
    return {
        "schema_version": "trip_bundle.v2",
        "generated_at": "2026-10-01T08:00:00+08:00",
        "trip": {
            "title": "上海至法瑞意4日申根开口程纯电自驾方案",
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
                "source_id": "src-fx-open-er",
                "disclaimer": "参考中间汇率，非发卡行实时清算价。",
            },
            {
                "base": "CHF",
                "quote": "CNY",
                "rate": "8.3200",
                "rate_date": "2026-10-01",
                "rate_type": "reference_mid",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "source_id": "src-fx-open-er",
                "disclaimer": "参考中间汇率，非发卡行实时清算价。",
            },
        ],
        "vehicles": [
            {
                "id": "veh-eu-ev-suv",
                "ownership": "rental",
                "model": "Tesla Model Y RWD",
                "vehicle_class": "suv",
                "energy_type": "ev",
                "battery_kwh": 60,
                "usable_range_km": 420,
                "reserve_ratio": 0.2,
                "charge_consumption_kwh_per_100km": 17.5,
                "spec_source": "explicit",
                "charge_price_per_kwh": {"amount": "0.58", "currency": "EUR"},
                "charge_price_source_id": "src-ocm-eu",
                "rental_terms": {
                    "daily_rate": {"amount": "85", "currency": "EUR"},
                    "rental_days": 4,
                    "one_way_fee": {"amount": "240", "currency": "EUR"},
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
                "distance_km": 360,
                "duration_min": 240,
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
                "id": "epoi-fr-beaune",
                "name_zh": "博讷高速 IONITY 超充站",
                "local_name": "IONITY Aire de Beaune-Tailly",
                "kind": "charging_station",
                "route_id": "route-paris-zurich",
                "km_marker": 210,
                "coords": {"lat": 47.001, "lon": 4.828},
                "network": "IONITY",
                "connector_types": ["CCS2"],
                "max_power_kw": 350,
                "availability_note": "24/7 开放 · 支持非接触信用卡刷卡",
                "source_id": "src-ocm-eu",
            },
            {
                "id": "epoi-ch-gotthard",
                "name_zh": "圣哥达服务区 IONITY 超充站",
                "local_name": "IONITY Gotthard Raststätte",
                "kind": "charging_station",
                "route_id": "route-zurich-milan",
                "km_marker": 95,
                "coords": {"lat": 46.842, "lon": 8.634},
                "network": "IONITY",
                "connector_types": ["CCS2"],
                "max_power_kw": 350,
                "availability_note": "24/7 开放 · CCS2 快充",
                "source_id": "src-ocm-eu",
            },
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
                "local_name": "Hôtel Porte de Paris",
                "address": "14 Boulevard Périphérique, Paris, France",
                "check_in": "2026-10-10",
                "check_out": "2026-10-11",
                "nights": 1,
                "rooms": 1,
                "rating": "4.5",
                "nightly_rate": {"amount": "180", "currency": "EUR"},
                "taxes_included": False,
                "extra_taxes_per_night": {"amount": "5.20", "currency": "EUR"},
                "parking_note": "地下付费车库 EUR 25/晚（配 11kW 慢充桩）",
                "coords": {"lat": 48.856, "lon": 2.352},
                "source_id": "src-tripcom-eu-hotel",
                "poi_source_id": "src-here-eu",
            },
            {
                "id": "hotel-zurich-01",
                "city": "苏黎世",
                "jurisdiction": "CH",
                "name": "苏黎世湖畔酒店",
                "local_name": "Hotel Zürichsee",
                "address": "Seefeldstrasse 88, 8008 Zürich",
                "check_in": "2026-10-11",
                "check_out": "2026-10-12",
                "nights": 1,
                "rooms": 1,
                "rating": "4.7",
                "nightly_rate": {"amount": "240", "currency": "CHF"},
                "taxes_included": False,
                "extra_taxes_per_night": {"amount": "3.50", "currency": "CHF"},
                "parking_note": "室内车库 CHF 30/晚（限高 2.0m）",
                "coords": {"lat": 47.376, "lon": 8.541},
                "source_id": "src-tripcom-eu-hotel",
                "poi_source_id": "src-here-eu",
            },
            {
                "id": "hotel-milan-01",
                "city": "米兰",
                "jurisdiction": "IT",
                "name": "米兰外环酒店",
                "local_name": "Hotel Milano Esterno",
                "address": "Via Certosa 90, Milano, Italy",
                "check_in": "2026-10-12",
                "check_out": "2026-10-13",
                "nights": 1,
                "rooms": 1,
                "rating": "4.4",
                "nightly_rate": {"amount": "170", "currency": "EUR"},
                "taxes_included": False,
                "extra_taxes_per_night": {"amount": "5.00", "currency": "EUR"},
                "parking_note": "位于 Area C / ZTL 外围，自带停车位 EUR 20/晚",
                "coords": {"lat": 45.464, "lon": 9.190},
                "source_id": "src-tripcom-eu-hotel",
                "poi_source_id": "src-here-eu",
            },
        ],
        "transport_options": [
            {
                "id": "opt-flight-rental",
                "name": "直飞+法瑞意开口程纯电自驾",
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
                        "vehicle_id": "veh-eu-ev-suv",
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
                        "vehicle_id": "veh-eu-ev-suv",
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
                        "vehicle_id": "veh-eu-ev-suv",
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
                        "vehicle_id": "veh-eu-ev-suv",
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
                },
                {
                    "title": "瑞士非欧盟海关申报与退税口岸核验",
                    "jurisdictions": ["CH"],
                    "scope": "destination",
                    "passport_basis": "CN",
                    "policy_summary": "瑞士属申根区但非欧盟关税同盟，法瑞/瑞意陆路口岸退税盖章与烟酒肉类限额需提前核验。",
                    "verification_status": "official_source_checked",
                    "official_portal_url": "https://www.sem.admin.ch/",
                    "source_id": "src-official-ch-sem",
                    "recheck_before_departure": True,
                },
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
                        "summary": "法国高速公路采用分段计费 Péage 收费站与部分 Flux Libre 自由流。",
                        "payment_guidance": "走绿色箭头/卡片车道刷芯片卡；Flux Libre 72 小时内官网补缴。",
                    },
                    "restricted_zones": {
                        "has_zones": True,
                        "summary": "巴黎等城市设 Crit'Air ZFE 低排放区，须确认车辆已贴有效环保标识。",
                    },
                    "parking_rules_summary": "巴黎市区优先停入地下公共车库或酒店车库，路边 Payant 需购票。",
                    "ev_charging_guidance": "法国高速主流 CCS2 快充（IONITY/Fastned/Tesla），支持芯片卡非接触支付。",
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
                    "ev_charging_guidance": "瑞士高速服务区配 CCS2 超充（IONITY/GOFAST），山区下坡善用动能回收。",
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
                    "ev_charging_guidance": "意大利服务区主推 Free To X / IONITY CCS2 快充，建议备 Enel X 或芯片信用卡。",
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
                "driving": {"route_id": "route-cdg-paris", "summary": "戴高乐机场取纯电车驶入巴黎酒店车库（35 km）"},
                "energy": {"conclusion": "满电取车（约 90%），本日仅 35 km 无需补能。", "source_ids": ["src-ocm-eu"]},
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
                        "activity": "戴高乐机场入境边检与提取行李",
                        "source_id": "src-kiwi-eu",
                    },
                    {
                        "time": "16:00-16:30",
                        "kind": "buffer",
                        "leg_id": "leg-drive-paris",
                        "activity": "机场租车柜台查验驾照/跨境授权与提车交接",
                        "source_id": "src-tripcom-eu-rental",
                    },
                    {
                        "time": "16:30-17:15",
                        "kind": "transport",
                        "leg_id": "leg-drive-paris",
                        "activity": "自驾前往巴黎环城外围酒店停入车库",
                        "source_id": "src-here-eu",
                    },
                ],
                "food_recommendations": [
                    {
                        "name": "巴黎法式小酒馆",
                        "local_name": "Le Bistrot Parisien",
                        "category": "法餐",
                        "area_or_address": "12 Rue de Rivoli, Paris",
                        "reason": "经典油封鸭与洋葱汤",
                        "price_hint": {"min": "30", "max": "50", "currency": "EUR"},
                        "source_id": "src-here-eu",
                        "poi_source_id": "src-here-eu",
                    },
                ],
                "notes": ["取车确认跨境授权书覆盖 FR/CH/IT 且已贴 Crit'Air 环保标识。"],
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
                "driving": {"route_id": "route-paris-zurich", "summary": "巴黎 -> 苏黎世申根跨境驾驶（360 km，约 4h）"},
                "energy": {"conclusion": "途中在博讷 IONITY（km 210）CCS2 快充 25 分钟补能至 85%。", "source_ids": ["src-ocm-eu"]},
                "timeline": [
                    {
                        "time": "08:30-13:00",
                        "kind": "transport",
                        "leg_id": "leg-drive-fr-ch",
                        "activity": "巴黎出发经博讷超充补能驶抵苏黎世（已购瑞士 e-Vignette）",
                        "source_id": "src-here-eu",
                    },
                    {
                        "time": "14:30-17:30",
                        "kind": "sightseeing",
                        "area": "苏黎世老城",
                        "coords": {"lat": 47.372, "lon": 8.542},
                        "activity": "利马特河畔与班霍夫大街步行游览",
                        "source_id": "src-here-eu",
                    },
                ],
                "food_recommendations": [
                    {
                        "name": "军械库地窖餐厅",
                        "local_name": "Zeughauskeller",
                        "category": "瑞士传统菜",
                        "area_or_address": "Bahnhofstrasse 28A, Zürich",
                        "reason": "苏黎世百年老店小牛肉与香肠",
                        "price_hint": {"min": "35", "max": "55", "currency": "CHF"},
                        "source_id": "src-here-eu",
                        "poi_source_id": "src-here-eu",
                    },
                    {
                        "name": "史宾利甜品老店",
                        "local_name": "Confiserie Sprüngli",
                        "category": "瑞士甜点",
                        "area_or_address": "Bahnhofstrasse 21, Zürich",
                        "reason": "经典 Luxemburgerli 马卡龙",
                        "price_hint": {"min": "12", "max": "25", "currency": "CHF"},
                        "source_id": "src-here-eu",
                        "poi_source_id": "src-here-eu",
                    },
                ],
                "notes": ["进入瑞士高速前务必确认车牌已绑定瑞士 e-Vignette；酒店停室内车库 CHF 30/晚。"],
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
                "driving": {"route_id": "route-zurich-milan", "summary": "苏黎世 -> 圣哥达隧道 -> 米兰（280 km，约 3.5h）"},
                "energy": {"conclusion": "途中在圣哥达 IONITY（km 95）快充补能后直抵米兰。", "source_ids": ["src-ocm-eu"]},
                "timeline": [
                    {
                        "time": "09:00-12:45",
                        "kind": "transport",
                        "leg_id": "leg-drive-ch-it",
                        "activity": "苏黎世出发经圣哥达超充站驶抵米兰外环酒店（避开 ZTL/Area C）",
                        "source_id": "src-here-eu",
                    },
                    {
                        "time": "14:30-17:30",
                        "kind": "sightseeing",
                        "area": "米兰大教堂广场",
                        "coords": {"lat": 45.464, "lon": 9.191},
                        "activity": "乘地铁游览米兰大教堂与埃马努埃莱二世长廊",
                        "source_id": "src-here-eu",
                    },
                ],
                "food_recommendations": [
                    {
                        "name": "卢伊尼油炸三明治",
                        "local_name": "Luini Panzerotti",
                        "category": "米兰街头美食",
                        "area_or_address": "Via Santa Radegonda 16, Milano",
                        "reason": "百年手工现炸芝士番茄角",
                        "price_hint": {"min": "6", "max": "12", "currency": "EUR"},
                        "source_id": "src-here-eu",
                        "poi_source_id": "src-here-eu",
                    },
                    {
                        "name": "米兰藏红花炖饭馆",
                        "local_name": "Trattoria Milanese",
                        "category": "意式传统菜",
                        "area_or_address": "Via Santa Marta 11, Milano",
                        "reason": "地道藏红花烩饭与炸小牛排",
                        "price_hint": {"min": "30", "max": "50", "currency": "EUR"},
                        "source_id": "src-here-eu",
                        "poi_source_id": "src-here-eu",
                    },
                ],
                "notes": ["严禁驾车驶入米兰老城 ZTL 限行区及 Area C 拥堵收费区，车辆停放酒店车库后乘地铁进城。"],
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
                    "summary": "多云，11-19°C",
                    "source_id": "src-openmeteo-eu",
                },
                "lodging": {"type": "in_transit", "leg_id": "leg-mxp-pvg", "name": "返程过夜航班 CA950 机上", "source_id": "src-kiwi-eu"},
                "driving": {"route_id": "route-milan-mxp", "summary": "米兰外环酒店 -> 马尔彭萨机场异地还车（50 km）"},
                "energy": {"conclusion": "还车前确认电量符合租车协议要求。", "source_ids": ["src-ocm-eu"]},
                "timeline": [
                    {
                        "time": "08:00-08:55",
                        "kind": "transport",
                        "leg_id": "leg-drive-milan-mxp",
                        "activity": "驾车前往马尔彭萨机场 T1 租车中心办理异地还车",
                        "source_id": "src-here-eu",
                    },
                    {
                        "time": "09:15-12:30",
                        "kind": "buffer",
                        "leg_id": "leg-mxp-pvg",
                        "activity": "马尔彭萨机场还车交接、退税与国际值机安检",
                        "source_id": "src-kiwi-eu",
                    },
                    {
                        "time": "12:30-05:30",
                        "end_timezone": "Asia/Shanghai",
                        "end_day_offset": 1,
                        "kind": "transport",
                        "leg_id": "leg-mxp-pvg",
                        "ticket_id": "tkt-mxp-pvg-ret",
                        "activity": "航班 CA950 米兰马尔彭萨 -> 上海浦东（次日凌晨抵沪）",
                        "source_id": "src-kiwi-eu",
                    },
                    {
                        "time": "05:30-06:30",
                        "timezone": "Asia/Shanghai",
                        "day_offset": 1,
                        "kind": "buffer",
                        "leg_id": "leg-mxp-pvg",
                        "activity": "次日凌晨浦东机场入境通关与提取行李返家",
                        "source_id": "src-kiwi-eu",
                    },
                ],
                "food_recommendations": [],
                "notes": ["异地还车前核验电量与车况拍照留存；航站楼退税预留充足排队时间。"],
            },
        ],
        "risks": [
            {
                "code": "restricted_driving_zone",
                "severity": "high",
                "title": "巴黎 Crit'Air ZFE 与米兰 ZTL / Area C 限行区风险",
                "details": "严禁误入米兰 ZTL 摄像头限行区，进入巴黎须确认 Crit'Air 环保贴。",
            },
            {
                "code": "cross_border_rental_authorization",
                "severity": "high",
                "title": "法瑞意跨境异地还车书面授权核验",
                "details": "在法国取车并跨境驶入瑞士及意大利马尔彭萨异地还车，须提前确认书面跨境授权与保险覆盖。",
            },
            {
                "code": "option_not_applicable",
                "option_id": "opt-flight-transit",
                "severity": "info",
                "title": "欧洲高铁对照方案未采纳",
                "details": "本次聚焦阿尔卑斯公路自驾体验。",
            },
        ],
        "sources": [
            {
                "id": "src-kiwi-eu",
                "provider": "Kiwi.com MCP",
                "provider_id": "kiwi_flights",
                "label": "Kiwi 中欧开口程航班报价",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "AF117 PVG->CDG, CA950 MXP->PVG",
            },
            {
                "id": "src-here-eu",
                "provider": "HERE Maps",
                "provider_id": "here_maps",
                "label": "HERE 欧洲路网与过路费核验",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "© HERE",
                "details": "法瑞意驾驶路径、POI 与高速费核验，© HERE",
            },
            {
                "id": "src-ocm-eu",
                "provider": "OpenChargeMap",
                "provider_id": "openchargemap",
                "label": "OpenChargeMap 欧洲高速超充桩",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "Charging location data © OpenChargeMap (CC BY 4.0)",
                "details": "IONITY CCS2 超充站与参考电价 EUR 0.58/kWh，Charging location data © OpenChargeMap (CC BY 4.0)",
            },
            {
                "id": "src-fx-open-er",
                "provider": "ExchangeRate-API",
                "provider_id": "open_er_api",
                "label": "ExchangeRate-API 欧元与瑞郎参考汇率",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "Rates By Exchange Rate API (https://www.exchangerate-api.com)",
                "details": "EUR/CNY=7.8500, CHF/CNY=8.3200, Rates By Exchange Rate API (https://www.exchangerate-api.com)",
            },
            {
                "id": "src-tripcom-eu-rental",
                "provider": "Trip.com snapshot",
                "provider_id": "tripcom_snapshot",
                "label": "Trip.com 欧洲租车快照",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "Tesla Model Y EUR 85/天 + 异地还车费 EUR 240",
            },
            {
                "id": "src-tripcom-eu-hotel",
                "provider": "Trip.com snapshot",
                "provider_id": "tripcom_snapshot",
                "label": "Trip.com 法瑞意酒店快照",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "巴黎 EUR 180 + 苏黎世 CHF 240 + 米兰 EUR 170",
            },
            {
                "id": "src-openmeteo-eu",
                "provider": "Open-Meteo",
                "provider_id": "open_meteo",
                "label": "Open-Meteo 欧洲天气",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "covered_dates": ["2026-10-10", "2026-10-11", "2026-10-12", "2026-10-13"],
                "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
                "details": "2026-10-10..2026-10-13 法瑞意预报，Weather data by Open-Meteo.com (CC BY 4.0)",
            },
            {
                "id": "src-official-eu-schengen",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "欧盟申根签证官方门户",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://home-affairs.ec.europa.eu/policies/schengen-borders-and-visa_en",
                "details": "申根 C 类签证官方说明",
            },
            {
                "id": "src-official-ch-sem",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "瑞士联邦移民事务秘书处 SEM",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.sem.admin.ch/",
                "details": "瑞士申根入境与海关说明",
            },
            {
                "id": "src-official-fr-road",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "法国道路安全局官网",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.securite-routiere.gouv.fr/",
                "details": "中法驾照互认与 Crit'Air 规定",
            },
            {
                "id": "src-official-ch-astra",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "瑞士联邦公路局 ASTRA",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.astra.admin.ch/",
                "details": "瑞士高速电子贴 e-Vignette CHF 40",
            },
            {
                "id": "src-official-it-mit",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "意大利交通部 MIT",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.mit.gov.it/",
                "details": "意大利自驾与 ZTL 规定",
            },
            {
                "id": "src-bundled-eu",
                "provider": "Bundled reference",
                "provider_id": "bundled_reference",
                "label": "欧洲多国实用基线",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "支付、通讯、电源与紧急电话基线",
            },
        ],
    }


class TestPdfOverseasSchengenAndTravelPrep(unittest.TestCase):
    def test_schengen_multicurrency_ev_drive_and_gt4_travel_prep_two_page_split(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = make_schengen_openjaw_ev_drive_bundle()
            full_path = _merge_cost_and_energy(bundle, tmpdir, "schengen")
            merged = json.loads(full_path.read_text(encoding="utf-8"))

            val = run_cli([PY, "scripts/validate_trip_bundle.py", str(full_path), "--strict", "--json"])
            val_data = json.loads(val.stdout)
            self.assertEqual(val_data["errors"], [])
            self.assertEqual(val_data["warnings"], [])

            reco_id = merged["cost_comparison"]["recommended_option_id"]
            reco_opt = next(o for o in merged["cost_comparison"]["options"] if o["option_id"] == reco_id)

            html_text, _pdf, total_pages = _render_simple(full_path, tmpdir, "schengen")
            sections = extract_sections(html_text)
            self.assertEqual(total_pages, len(sections))
            self.assertEqual(extract_footers(html_text), [f"第 {i} / {total_pages} 页" for i in range(1, total_pages + 1)])

            # 1. Overview left rail: international + schengen_internal badges, -6h offset, EUR+CHF FX + date + source
            overview_html = next(body for pid, _, body in sections if pid == "overview")
            self.assertIn("国际跨境", overview_html)
            self.assertIn("申根区内跨境", overview_html)
            self.assertIn("UTC+8 → UTC+2（-6h）", overview_html)
            self.assertIn("EUR 7.8500", overview_html)
            self.assertIn("CHF 8.3200", overview_html)
            self.assertIn("2026-10-01", overview_html)
            self.assertIn("ExchangeRate-API", overview_html)

            # 2. Page 2b multi-currency audit ledger: mixed EUR + CHF inside hotels row + exact total reconciliation
            import render_pdf

            doc = render_pdf.plan_document(merged)
            self.assertIsNotNone(doc.ledger)
            assert doc.ledger is not None
            hotels_row = doc.ledger.row("hotels")
            self.assertIsNotNone(hotels_row)
            assert hotels_row is not None
            self.assertEqual(
                dict((cur, amt) for amt, cur in hotels_row.original_amounts),
                {"CHF": Decimal("243.50"), "EUR": Decimal("360.20")},
            )
            self.assertEqual(sum((r.amount for r in doc.ledger.rows), Decimal("0")), doc.ledger.components_sum)
            self.assertEqual(doc.ledger.components_sum, doc.ledger.total)
            self.assertEqual(doc.ledger.total, Decimal(reco_opt["total"]))
            self.assertEqual([p.subkind for p in doc.pages_of("travel_prep")], ["entry_and_practical", "driving"])

            ledger_html = next(body for pid, _, body in sections if pid == "costs-ledger")
            self.assertIn("CHF 243.50", ledger_html)
            self.assertIn("EUR 360.20", ledger_html)
            self.assertIn("1 CHF = 8.3200 CNY", ledger_html)
            self.assertIn("1 EUR = 7.8500 CNY", ledger_html)
            self.assertIn(doc.ledger.formatted_total, ledger_html)

            # 3. Page 4.5 (> 4 advisories: 2 entry + 3 driving = 5) -> deterministic 2-page split ("入境与实用" + "境外自驾合规")
            tp_pages = [(pid, body) for pid, cls, body in sections if "travel-prep" in cls]
            self.assertEqual(len(tp_pages), 2)
            tp1_html = tp_pages[0][1]
            tp2_html = tp_pages[1][1]

            self.assertIn("入境与实用", tp1_html)
            self.assertIn("[ ] 申根区多国签证核验", tp1_html)
            self.assertIn("支付与货币", tp1_html)
            self.assertIn("通讯与流量", tp1_html)
            self.assertIn("电源与插头", tp1_html)
            self.assertIn("急救与习俗", tp1_html)
            self.assertNotIn("Driving Advisories", tp1_html)
            self.assertIn("承运航司复核", tp1_html)

            self.assertIn("境外自驾合规", tp2_html)
            self.assertIn("纯电补能", tp2_html)
            self.assertIn("IONITY", tp2_html)
            self.assertIn("停车规范", tp2_html)
            self.assertIn("白线免费、蓝线付费、黄线居民专用禁停", tp2_html)
            self.assertIn("Flux Libre 72 小时内官网补缴", tp2_html)
            self.assertIn("[ ] 中国大陆驾照原件", tp2_html)
            self.assertIn("https://www.securite-routiere.gouv.fr/", tp2_html)
            self.assertIn("https://www.astra.admin.ch/", tp2_html)
            self.assertIn("https://www.mit.gov.it/", tp2_html)
            self.assertIn("承运航司复核", tp2_html)

            # 4. Multi-provider legal attributions in Source Index
            src_html = next(body for pid, cls, body in sections if "source-index" in cls)
            self.assertIn("Open-Meteo.com (CC BY 4.0)", src_html)
            self.assertIn("© HERE", src_html)
            self.assertIn("OpenChargeMap (CC BY 4.0)", src_html)
            self.assertIn("Rates By Exchange Rate API", src_html)

    def test_travel_prep_le4_stays_single_page_and_handles_list_restricted_zones_safely(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = make_schengen_openjaw_ev_drive_bundle()
            # Reduce to 1 entry + 3 driving = 4 (<= 4 -> 1 page) and mutate restricted_zones to list forms
            bundle["travel_prep"]["entry_advisories"] = bundle["travel_prep"]["entry_advisories"][:1]
            bundle["travel_prep"]["driving_advisories"][0]["restricted_zones"] = [
                "巴黎 Crit'Air ZFE 低排放区",
                "里昂 ZFE 限行区",
            ]
            bundle["travel_prep"]["driving_advisories"][2]["restricted_zones"] = [
                {"name": "米兰 Area C", "summary": "工作日 07:30-19:30 拥堵收费"},
                {"name": "历史城区 ZTL", "summary": "摄像头自动抓拍"},
            ]
            full_path = _merge_cost_and_energy(bundle, tmpdir, "schengen4")
            html_text, _pdf, total_pages = _render_simple(full_path, tmpdir, "schengen4", skip_validation=True)
            sections = extract_sections(html_text)
            self.assertEqual(total_pages, len(sections))
            tp_pages = [(pid, body) for pid, cls, body in sections if "travel-prep" in cls]
            self.assertEqual(len(tp_pages), 1)
            tp_html = tp_pages[0][1]
            self.assertIn("巴黎 Crit&#x27;Air ZFE 低排放区；里昂 ZFE 限行区", tp_html)
            self.assertIn("米兰 Area C", tp_html)
            self.assertIn("纯电补能", tp_html)
            self.assertIn("停车规范", tp_html)


def make_idl_blocked_contender_bundle() -> dict[str, Any]:
    """Cross-IDL (PVG <-> LAX) + Self-Transfer + Blocked Contender degraded bundle (USD + CNY)."""
    sh = {"name_zh": "上海", "local_name": "Shanghai", "jurisdiction": "CN", "timezone": "Asia/Shanghai"}
    la = {"name_zh": "洛杉矶", "local_name": "Los Angeles", "jurisdiction": "US", "timezone": "America/Los_Angeles"}
    pvg = {"name_zh": "上海浦东国际机场", "local_name": "Shanghai Pudong Intl", "jurisdiction": "CN", "timezone": "Asia/Shanghai", "code": "PVG", "terminal": "T1"}
    lax = {"name_zh": "洛杉矶国际机场", "local_name": "Los Angeles Intl", "jurisdiction": "US", "timezone": "America/Los_Angeles", "code": "LAX", "terminal": "B"}
    return {
        "schema_version": "trip_bundle.v2",
        "generated_at": "2026-10-01T08:00:00+08:00",
        "trip": {
            "title": "上海至洛杉矶跨日期变更线与降级方案对比",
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
                "driver_license_jurisdictions": ["CN"],
            },
            "preferences": {
                "budget_tier": "comfort",
                "priority": "balanced",
                "compare_modes": ["flight_transit", "flight_rental"],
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
                "source_id": "src-fx-frankfurter-us",
                "disclaimer": "参考中间汇率，非发卡行实时清算价。",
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
                "fare": {"amount": "12", "currency": "USD"},
                "source_id": "src-transitous-la",
            },
            {
                "id": "route-la-drive-ors",
                "mode": "rental_car",
                "origin": lax,
                "destination": la,
                "travel_regions": ["overseas"],
                "distance_km": 40,
                "duration_min": 50,
                "has_tolls": True,
                "toll_status": "missing_estimate",
                "source_id": "src-ors-la",
            },
        ],
        "vehicles": [
            {
                "id": "veh-us-rental",
                "ownership": "rental",
                "model": "Compact Sedan (Unquoted Rate)",
                "vehicle_class": "compact",
                "energy_type": "gasoline",
                "usable_range_km": 600,
                "reserve_ratio": 0.2,
                "fuel_consumption_l_per_100km": 7.0,
                "spec_source": "explicit",
                "fuel_price_per_l": {"amount": "1.15", "currency": "USD"},
                "fuel_price_source_id": "src-bundled-us",
                "rental_terms": {
                    # Intentionally omit daily_rate so opt-flight-rental-degraded is incomplete with a lower known cost -> Blocked Contender!
                    "rental_days": 2,
                    "source_id": "src-tripcom-la-hotel",
                },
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
                "source_id": "src-kiwi-us",
                "flight_details": {
                    "stops": 0,
                    "is_self_transfer": True,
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
                "source_id": "src-kiwi-us",
                "flight_details": {
                    "stops": 0,
                    "is_self_transfer": False,
                    "checked_baggage": {"included": True, "allowance": "2x23kg", "extra_fee": None},
                    "refund_change_policy": {"status": "verified", "summary": "起飞前可改签补差价"},
                },
            },
            {
                "id": "tkt-pvg-lax-cheap-out",
                "transport_type": "flight",
                "provider": "Kiwi.com MCP",
                "carrier": "Budget Air",
                "service_no": "BA901",
                "origin_hub": pvg,
                "destination_hub": lax,
                "depart_at": "2026-10-10T15:00:00+08:00",
                "arrive_at": "2026-10-10T12:00:00-07:00",
                "duration_min": 720,
                "fare_status": "live_exact",
                "fare": {"amount": "2800", "currency": "CNY"},
                "taxes_included": True,
                "count": 2,
                "source_id": "src-kiwi-us",
                "flight_details": {
                    "stops": 0,
                    "is_self_transfer": False,
                    "checked_baggage": {"included": True, "allowance": "23kg", "extra_fee": None},
                    "refund_change_policy": {"status": "verified", "summary": "起飞前可改签"},
                },
            },
            {
                "id": "tkt-lax-pvg-cheap-ret",
                "transport_type": "flight",
                "provider": "Kiwi.com MCP",
                "carrier": "Budget Air",
                "service_no": "BA902",
                "origin_hub": lax,
                "destination_hub": pvg,
                "depart_at": "2026-10-11T23:00:00-07:00",
                "arrive_at": "2026-10-13T04:00:00+08:00",
                "duration_min": 840,
                "fare_status": "live_exact",
                "fare": {"amount": "2900", "currency": "CNY"},
                "taxes_included": True,
                "count": 2,
                "source_id": "src-kiwi-us",
                "flight_details": {
                    "stops": 0,
                    "is_self_transfer": False,
                    "checked_baggage": {"included": True, "allowance": "23kg", "extra_fee": None},
                    "refund_change_policy": {"status": "verified", "summary": "起飞前可改签"},
                },
            },
        ],
        "hotels": [
            {
                "id": "hotel-la-downtown",
                "city": "洛杉矶",
                "jurisdiction": "US",
                "name": "洛杉矶市中心酒店",
                "local_name": "Downtown LA Grand Hotel",
                "address": "400 S Figueroa St, Los Angeles, CA",
                "check_in": "2026-10-10",
                "check_out": "2026-10-11",
                "nights": 1,
                "rooms": 1,
                "rating": "4.5",
                "nightly_rate": {"amount": "220", "currency": "USD"},
                "taxes_included": False,
                "extra_taxes_per_night": {"amount": "35", "currency": "USD"},
                "parking_note": "酒店代客泊车 USD 45/晚",
                "coords": {"lat": 34.052, "lon": -118.243},
                "source_id": "src-tripcom-la-hotel",
                # Intentionally omit poi_source_id to verify keyless Overseas degradation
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
                        "connection": {"is_self_transfer": True, "min_connection_min": 185},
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
                "id": "opt-flight-rental-degraded",
                "name": "特价航班+洛杉矶租车（缺日租报价）",
                "template": "flight_rental",
                "applicability": "applicable",
                "legs": [
                    {
                        "id": "leg-cheap-out",
                        "role": "outbound",
                        "mode": "flight",
                        "origin": pvg,
                        "destination": lax,
                        "border_crossing": {"type": "international", "from_jurisdiction": "CN", "to_jurisdiction": "US"},
                        "ticket_id": "tkt-pvg-lax-cheap-out",
                        "day_index": 1,
                    },
                    {
                        "id": "leg-la-drive",
                        "role": "in_destination",
                        "mode": "rental_car",
                        "origin": lax,
                        "destination": la,
                        "border_crossing": {"type": "none", "from_jurisdiction": "US", "to_jurisdiction": "US"},
                        "route_id": "route-la-drive-ors",
                        "vehicle_id": "veh-us-rental",
                        "day_index": 2,
                    },
                    {
                        "id": "leg-cheap-ret",
                        "role": "return",
                        "mode": "flight",
                        "origin": lax,
                        "destination": pvg,
                        "border_crossing": {"type": "international", "from_jurisdiction": "US", "to_jurisdiction": "CN"},
                        "ticket_id": "tkt-lax-pvg-cheap-ret",
                        "day_index": 3,
                    },
                ],
            },
        ],
        "daily_plan_option_id": "opt-flight-transit",
        "cost_inputs": {},
        "travel_prep": {
            "disclaimer": "以上美国入境签证、EVUS 与自驾交规仅供参考，出发前请务必通过美国官方移民/交通网站及承运航司复核最新要求。",
            "entry_advisories": [
                {
                    "title": "美国 B1/B2 签证与 EVUS 登记核验",
                    "jurisdictions": ["US"],
                    "scope": "destination",
                    "passport_basis": "CN",
                    "policy_summary": "中国大陆护照赴美须持有效十年美签并在出发前完成 EVUS 电子更新登记。",
                    "verification_status": "official_source_checked",
                    "official_portal_url": "https://travel.state.gov/content/travel/en/us-visas.html",
                    "source_id": "src-official-us-state",
                    "recheck_before_departure": True,
                }
            ],
            "driving_advisories": [
                {
                    "jurisdiction": "US",
                    "jurisdiction_name": "美国（加州）",
                    "license_basis": "CN",
                    "eligibility_status": "unilateral_conditional",
                    "required_documents": ["中国大陆驾照原件", "英文翻译件/公证件", "护照原件", "主驾实体国际信用卡"],
                    "traffic_side": "RHT",
                    "speed_unit": "mph",
                    "toll_system": {
                        "schemes": ["electronic_toll"],
                        "summary": "加州部分快速车道与跨湾大桥采用 FasTrak 电子收费。",
                        "payment_guidance": "行前与租车公司确认电子收费绑定或避开 ExpressLanes。",
                    },
                    "restricted_zones": {
                        "has_zones": False,
                        "summary": "洛杉矶无欧洲式 ZTL，但须留意 HOV 拼车车道标识。",
                    },
                    "parking_rules_summary": "红线严禁停放，路边咪表留意清扫时段限停牌。",
                    "official_portal_url": "https://www.usa.gov/non-citizen-driving",
                    "source_id": "src-official-us-drive",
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
                    "coverage_status": "historical_climate",
                    "summary": "历史同期参考：多云，18-24°C",
                    "source_id": "src-openmeteo-us",
                },
                "lodging": {
                    "type": "in_transit",
                    "leg_id": "leg-out-pvg-lax",
                    "name": "东行跨日界线航班机上",
                    "source_id": "src-kiwi-us",
                },
                "timeline": [
                    {
                        "time": "12:00-14:30",
                        "kind": "buffer",
                        "leg_id": "leg-out-pvg-lax",
                        "activity": "浦东机场国际值机、边检与安检",
                        "source_id": "src-kiwi-us",
                    },
                    {
                        "time": "14:30-11:30",
                        "end_timezone": "America/Los_Angeles",
                        "end_day_offset": 0,
                        "kind": "transport",
                        "leg_id": "leg-out-pvg-lax",
                        "ticket_id": "tkt-pvg-lax-eb",
                        "activity": "航班 MU583 上海浦东 -> 洛杉矶（跨国际日期变更线东行）",
                        "source_id": "src-kiwi-us",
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
                    "coverage_status": "historical_climate",
                    "summary": "历史同期参考：晴，16-25°C",
                    "source_id": "src-openmeteo-us",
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
                        "source_id": "src-kiwi-us",
                    },
                    {
                        "time": "12:45-13:30",
                        "kind": "transport",
                        "leg_id": "leg-lax-transit",
                        "activity": "FlyAway 机场巴士前往洛杉矶市中心酒店",
                        "source_id": "src-transitous-la",
                    },
                    {
                        "time": "15:00-17:30",
                        "kind": "sightseeing",
                        "area": "Downtown LA",
                        "coords": {"lat": 34.054, "lon": -118.249},
                        "activity": "华特迪士尼音乐厅与中央市场游览",
                        "source_id": "src-transitous-la",
                    },
                ],
                "food_recommendations": [
                    {
                        "name": "中央市场美食广场",
                        "local_name": "Grand Central Market",
                        "category": "综合市集",
                        "area_or_address": "317 S Broadway, Los Angeles",
                        "reason": "洛杉矶百年多元餐饮地标",
                        "price_hint": {"min": "18", "max": "30", "currency": "USD"},
                        "source_id": "src-bundled-la-food",
                    },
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
                    "coverage_status": "historical_climate",
                    "summary": "历史同期参考：晴，16-24°C",
                    "source_id": "src-openmeteo-us",
                },
                "lodging": {
                    "type": "in_transit",
                    "leg_id": "leg-ret-lax-pvg",
                    "name": "西行跨日界线返程夜航机上",
                    "source_id": "src-kiwi-us",
                },
                "timeline": [
                    {
                        "time": "10:00-13:00",
                        "kind": "sightseeing",
                        "area": "Griffith",
                        "coords": {"lat": 34.118, "lon": -118.300},
                        "activity": "格里菲斯天文台俯瞰洛杉矶",
                        "source_id": "src-transitous-la",
                    },
                    {
                        "time": "21:00-23:30",
                        "kind": "buffer",
                        "leg_id": "leg-ret-lax-pvg",
                        "activity": "LAX 国际航班值机与安检",
                        "source_id": "src-kiwi-us",
                    },
                    {
                        "time": "23:30-04:30",
                        "end_timezone": "Asia/Shanghai",
                        "end_day_offset": 2,
                        "kind": "transport",
                        "leg_id": "leg-ret-lax-pvg",
                        "ticket_id": "tkt-lax-pvg-wb",
                        "activity": "航班 MU586 洛杉矶 -> 上海浦东（西行跨国际日期变更线 +2 日）",
                        "source_id": "src-kiwi-us",
                    },
                ],
                "food_recommendations": [
                    {
                        "name": "In-N-Out 汉堡",
                        "local_name": "In-N-Out Burger",
                        "category": "美式快餐",
                        "area_or_address": "Los Angeles, CA",
                        "reason": "加州经典现做汉堡",
                        "price_hint": {"min": "12", "max": "18", "currency": "USD"},
                        "source_id": "src-bundled-la-food",
                    },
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
                    "coverage_status": "historical_climate",
                    "summary": "历史同期参考：多云，17-23°C",
                    "source_id": "src-openmeteo-us",
                },
                "lodging": {
                    "type": "return_home",
                    "leg_id": "leg-ret-lax-pvg",
                    "name": "凌晨抵沪返家休息",
                    "source_id": "src-kiwi-us",
                },
                "timeline": [
                    {
                        "time": "04:30-05:30",
                        "kind": "buffer",
                        "leg_id": "leg-ret-lax-pvg",
                        "activity": "浦东机场入境边检、提取行李后乘车返家",
                        "source_id": "src-kiwi-us",
                    }
                ],
                "food_recommendations": [],
                "notes": ["西行跨国际日期变更线落地日（跳过 2026-10-12）。"],
            },
        ],
        "risks": [
            {
                "code": "overseas_poi_unverified",
                "hotel_id": "hotel-la-downtown",
                "severity": "medium",
                "title": "无境外地图 Key 降级：酒店 POI 依赖预订快照",
                "details": "洛杉矶酒店未调用付费地图 POI 接口，依赖 Trip.com 快照坐标，出发前请核对导航地址。",
            },
            {
                "code": "toll_estimate_unverified",
                "route_id": "route-la-drive-ors",
                "severity": "medium",
                "title": "非计费地图源过路费估算降级",
                "details": "OpenRouteService 不提供精确过路费报价，已按 missing_estimate 降级留痕。",
            },
            {
                "code": "self_transfer_tight",
                "ticket_id": "tkt-pvg-lax-eb",
                "severity": "high",
                "title": "去程含自助中转/重提行李风险",
                "details": "去程自助衔接需自行提取行李并重新值机，请预留充足时间。",
            },
        ],
        "sources": [
            {
                "id": "src-kiwi-us",
                "provider": "Kiwi.com MCP",
                "provider_id": "kiwi_flights",
                "label": "Kiwi 跨太平洋往返航班",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "MU583/MU586 与特价对比班次",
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
                "id": "src-ors-la",
                "provider": "OpenRouteService",
                "provider_id": "openrouteservice",
                "label": "ORS 洛杉矶驾车路线（含 tollways 标记）",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "© openrouteservice.org by HeiGIT | Map data © OpenStreetMap contributors",
                "details": "含 tollways 路段，© openrouteservice.org by HeiGIT | Map data © OpenStreetMap contributors",
            },
            {
                "id": "src-fx-frankfurter-us",
                "provider": "Frankfurter (ECB)",
                "provider_id": "frankfurter",
                "label": "Frankfurter v2 美元汇率快照",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "USD/CNY=7.1000",
            },
            {
                "id": "src-tripcom-la-hotel",
                "provider": "Trip.com snapshot",
                "provider_id": "tripcom_snapshot",
                "label": "Trip.com 洛杉矶酒店快照",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "Downtown LA Grand Hotel USD 220/晚 + USD 35 税费",
            },
            {
                "id": "src-bundled-la-food",
                "provider": "Bundled reference",
                "provider_id": "bundled_reference",
                "label": "洛杉矶餐饮推荐清单（免 Key 降级参考）",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "Grand Central Market / In-N-Out Burger reference",
            },
            {
                "id": "src-openmeteo-us",
                "provider": "Open-Meteo",
                "provider_id": "open_meteo",
                "label": "Open-Meteo 历史同期气候",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "covered_dates": ["2026-10-10", "2026-10-11", "2026-10-13"],
                "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
                "details": "2026-10-10..2026-10-13 历史同期气候参考，Weather data by Open-Meteo.com (CC BY 4.0)",
            },
            {
                "id": "src-official-us-state",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "美国国务院签证门户",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://travel.state.gov/content/travel/en/us-visas.html",
                "details": "美签与 EVUS 核验",
            },
            {
                "id": "src-official-us-drive",
                "provider": "Official Government / Carrier Portal",
                "provider_id": "official_portal",
                "label": "美国政府非公民驾驶门户",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "url": "https://www.usa.gov/non-citizen-driving",
                "details": "加州非公民自驾要求",
            },
            {
                "id": "src-bundled-us",
                "provider": "Bundled reference",
                "provider_id": "bundled_reference",
                "label": "美国实用基线",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "details": "支付、通讯、电源与参考油价基线",
            },
        ],
    }


class TestPdfOverseasIdlAndBlockedContender(unittest.TestCase):
    def test_idl_crossing_boarding_pass_daily_rail_end_tz_self_transfer_and_blocked_contender(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = make_idl_blocked_contender_bundle()
            full_path = _merge_cost_and_energy(bundle, tmpdir, "idl_bc")
            merged = json.loads(full_path.read_text(encoding="utf-8"))

            # Regular validation passes (degraded warnings allowed, zero errors)
            val = run_cli([PY, "scripts/validate_trip_bundle.py", str(full_path), "--json"])
            val_data = json.loads(val.stdout)
            self.assertEqual(val_data["errors"], [])
            warn_codes = {w["code"] for w in val_data["warnings"]}
            self.assertIn("overseas_poi_unverified", warn_codes)
            self.assertIn("toll_estimate_unverified", warn_codes)

            # Confirm Blocked Contender conditional status from cost_compare
            self.assertEqual(merged["cost_comparison"]["recommendation_status"], "conditional")
            self.assertTrue(merged["cost_comparison"]["blocked_contenders"])

            html_text, _pdf, total_pages = _render_simple(full_path, tmpdir, "idl_bc")
            sections = extract_sections(html_text)
            self.assertEqual(total_pages, len(sections))
            self.assertEqual(extract_footers(html_text), [f"第 {i} / {total_pages} 页" for i in range(1, total_pages + 1)])

            # 1. Overview: left-rail conditional warning + prominent Blocked Contender banner + IDL schedule tags
            overview_html = next(body for pid, _, body in sections if pid == "overview")
            self.assertIn("UTC+8 → UTC-7（-15h）", overview_html)
            self.assertIn("条件推荐预警", overview_html)
            self.assertIn("is-conditional", overview_html)
            self.assertIn("Blocked Contender", overview_html)
            self.assertIn("跨日界线", overview_html)

            # 2. Cost dashboard: Blocked Contender card + known lower bound + original USD summary
            costs_html = next(body for pid, _, body in sections if pid == "costs-1")
            self.assertIn("is-bc", costs_html)
            self.assertIn("Blocked Contender", costs_html)
            self.assertIn("特价航班+洛杉矶租车（缺日租报价）", costs_html)

            # 3. Day 1 eastbound IDL boarding pass + self-transfer alert + end_timezone
            day1_html = next(body for pid, _, body in sections if pid == "day-1")
            self.assertIn("MU583", day1_html)
            self.assertIn("UTC+8", day1_html)
            self.assertIn("UTC-7", day1_html)
            self.assertIn("跨国际日期变更线", day1_html)
            self.assertIn("自助中转警示", day1_html)
            self.assertIn("is-self-transfer", day1_html)
            self.assertIn("历史同期气候参考", day1_html)

            # 4. Day 2 date_repeat_reason IDL badge + America/Los_Angeles timezone
            day2_html = next(body for pid, _, body in sections if pid == "day-2")
            self.assertIn("America/Los_Angeles", day2_html)
            self.assertIn("跨国际日期变更线", day2_html)
            self.assertIn("date_line_crossing", day2_html)

            # 5. Day 3 westbound IDL boarding pass (+2天 + 跨国际日期变更线) + timeline end_timezone/end_day_offset
            day3_html = next(body for pid, _, body in sections if pid == "day-3")
            self.assertIn("MU586", day3_html)
            self.assertIn("+2天", day3_html)
            self.assertIn("跨国际日期变更线", day3_html)
            self.assertIn("→ UTC+8", day3_html)

            # 6. Day 4 date_gap_reason IDL badge
            day4_html = next(body for pid, _, body in sections if pid == "day-4")
            self.assertIn("跨国际日期变更线", day4_html)
            self.assertIn("date_line_crossing", day4_html)

            # 7. Legal attributions for Open-Meteo, Transitous, and OpenRouteService
            src_html = next(body for pid, cls, body in sections if "source-index" in cls)
            self.assertIn("Open-Meteo.com (CC BY 4.0)", src_html)
            self.assertIn("Transitous / MOTIS", src_html)
            self.assertIn("openrouteservice.org", src_html)


class TestPdfOverseasMultiScriptAndSymbols(unittest.TestCase):
    def _make_multiscript_symbol_bundle(self) -> dict[str, Any]:
        bundle = make_japan_jpy_redeye_bundle()
        bundle["trip"]["title"] = "繁中日韓多語種與特殊符號雙引擎驗證"
        bundle["daily_plans"][1]["notes"] = [
            "多語種地名驗證：香港西九龍站・澳門路氹城・臺北車站 / 東京新宿駅・新幹線・大阪難波 / 서울역・명동・인천국제공항。",
            "多幣種與符號驗證：€180 / € 95 / £85 / £ 40 / ₩45,000 / ₩ 12,000 | ✈ ✓ ≥ 120m ≤ 180m ≈ 3h ≠ 0 ⚠ ⚡ © 🛫",
        ]
        bundle["daily_plans"][1]["food_recommendations"].append(
            {
                "name": "明洞参鸡汤（多语种对照示例）",
                "local_name": "명동 토속촌 삼계탕 · 서울 중구",
                "category": "韩式料理",
                "area_or_address": "서울특별시 중구 명동길 25 (₩ 18,000)",
                "reason": "验证韩文地名与 ₩/€ 符号排版",
                "price_hint": {"min": "18000", "max": "25000", "currency": "KRW"},
                "source_id": "src-tomtom-jp",
                "poi_source_id": "src-tomtom-jp",
            }
        )
        return bundle

    def test_simple_engine_maps_non_gb1_symbols_cleanly_without_double_spaces_or_surrogates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = self._make_multiscript_symbol_bundle()
            full_path = _merge_cost_and_energy(bundle, tmpdir, "multi_sym")
            html_text, simple_pdf, simple_pages = _render_simple(full_path, tmpdir, "multi_sym", skip_validation=True)
            sections = extract_sections(html_text)
            self.assertEqual(simple_pages, len(sections))

            # HTML preserves authentic multi-script CJK + symbols and full Noto Sans CJK font stack
            for font in ("Noto Sans CJK SC", "Noto Sans CJK TC", "Noto Sans CJK JP", "Noto Sans CJK KR"):
                self.assertIn(font, html_text)
            for token in ("香港西九龍站", "東京新宿駅", "서울역", "명동", "€180", "£85", "₩45,000", "✈", "✓", "≥"):
                self.assertIn(token, html_text)

            # Decode all UTF-16-BE text objects from `simple` PDF stream
            raw = simple_pdf.read_bytes()
            hex_tokens = re.findall(rb"<([0-9A-F]+)>\s*Tj", raw)
            self.assertTrue(hex_tokens)
            decoded = "\n".join(bytes.fromhex(tok.decode("ascii")).decode("utf-16-be") for tok in hex_tokens)

            # Clean symbol fallbacks with zero double-space regressions
            for expected in ("EUR 180", "EUR 95", "GBP 85", "GBP 40", "KRW 45,000", "KRW 12,000", "[航班]", "[x]", ">=", "<=", "~", "!=", "[!]", "[充]", "(c)"):
                self.assertIn(expected, decoded)
            for bad_spacing in ("EUR  95", "GBP  40", "KRW  12,000", "KRW  18,000"):
                self.assertNotIn(bad_spacing, decoded)
            for forbidden in ("€", "£", "₩", "✈", "✓", "≥", "≤", "≈", "≠", "⚠", "⚡", "©"):
                self.assertNotIn(forbidden, decoded)
            # Zero non-BMP surrogates in UCS-2 PDF stream
            self.assertFalse(any(ord(ch) > 0xFFFF for ch in decoded))
            self.assertEqual(count_pdf_pages(raw), simple_pages)

    def test_chrome_renders_multiscript_cjk_and_symbols_with_1_to_1_parity(self) -> None:
        import shutil
        import subprocess
        from pdf_backend import ChromePdfAdapter

        ensure_chrome_or_skip(self)
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = self._make_multiscript_symbol_bundle()
            full_path = _merge_cost_and_energy(bundle, tmpdir, "multi_chrome")
            html_text, simple_pdf, simple_pages = _render_simple(full_path, tmpdir, "multi_chrome", skip_validation=True)
            html_path = tmpdir / "multi_chrome.html"
            chrome_pdf = tmpdir / "multi_chrome_chrome.pdf"
            self.assertEqual(
                ChromePdfAdapter().render(html_text, chrome_pdf, html_path=html_path),
                chrome_pdf,
            )

            chrome_bytes = chrome_pdf.read_bytes()
            self.assertTrue(chrome_bytes.startswith(b"%PDF"))
            chrome_pages = count_pdf_pages(chrome_bytes)
            self.assertEqual(chrome_pages, simple_pages)
            self.assertEqual(chrome_pages, len(extract_sections(html_text)))

            if shutil.which("pdftotext"):
                proc = subprocess.run(
                    ["pdftotext", str(chrome_pdf), "-"],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                extracted = proc.stdout
                for token in ("香港西九龍站", "東京新宿駅", "新幹線", "서울역", "명동", "€180", "£85", "₩45,000", "✓", "≥"):
                    self.assertIn(token, extracted)


def _make_overseas_overflow_mutated_bundle() -> dict[str, Any]:
    """Overseas multi-currency bundle triggering EVERY overflow threshold simultaneously."""
    bundle = make_schengen_openjaw_ev_drive_bundle()

    # 1. > 4 applicable overseas options (6 applicable + 1 not_applicable)
    base_opt = copy.deepcopy(bundle["transport_options"][0])
    for idx in range(1, 6):
        opt_copy = copy.deepcopy(base_opt)
        opt_copy["id"] = f"opt-flight-rental-alt-{idx}"
        opt_copy["name"] = f"法瑞意开口程纯电自驾备选 {idx}"
        bundle["transport_options"].append(opt_copy)

    # 2. > 5 bilingual overseas hotels (7 hotels with city tax + parking notes)
    base_hotel = copy.deepcopy(bundle["hotels"][0])
    for h_i in range(4, 8):
        h_copy = copy.deepcopy(base_hotel)
        h_copy["id"] = f"hotel-eu-extra-{h_i:02d}"
        h_copy["city"] = f"日内瓦/里昂 {h_i}"
        h_copy["name"] = f"阿尔卑斯湖景精选酒店 {h_i} 号"
        h_copy["local_name"] = f"Grand Hôtel des Alpes #{h_i} · Zürich / Genève"
        h_copy["address"] = f"Rue du Lac {h_i}0, 1201 Genève / 69002 Lyon, Europe"
        h_copy["nightly_rate"] = {"amount": str(190 + h_i * 10), "currency": "EUR" if h_i % 2 else "CHF"}
        h_copy["extra_taxes_per_night"] = {"amount": "4.50", "currency": "EUR" if h_i % 2 else "CHF"}
        h_copy["parking_note"] = f"地下车库 {20 + h_i} EUR/晚（配 CCS2 / Type 2 充电桩）"
        bundle["hotels"].append(h_copy)

    # 3. Extreme-dense Day 1 with international boarding-pass flight + 15 timeline + 5 bilingual restaurants + 8 notes
    day1 = bundle["daily_plans"][0]
    day1["timeline"] = [
        day1["timeline"][0],
        day1["timeline"][1],
        *[
            {
                "time": f"{15 + idx // 2:02d}:{(idx % 2) * 30:02d}",
                "kind": ["buffer", "transport", "sightseeing", "meal", "practical"][idx % 5],
                "activity": (
                    f"第 {idx + 1} 项海外高密度衔接与市区深度游览：核对法瑞意跨境车辆授权书、"
                    "确认巴黎 Crit'Air 环保标识并沿塞纳河左岸步行观景打卡。"
                ),
                "source_id": "src-here-eu",
            }
            for idx in range(13)
        ],
    ]
    day1["food_recommendations"] = [
        {
            "name": f"巴黎左岸精选法餐小馆 {f_i}",
            "local_name": f"Bistrot Rive Gauche #{f_i} · Café de Flore",
            "category": "法式传统菜",
            "area_or_address": f"{10 + f_i} Boulevard Saint-Germain, 75006 Paris, France",
            "reason": f"第 {f_i} 家口碑推荐，油封鸭与法式洋葱汤地道且支持刷芯片卡。",
            "price_hint": {"min": "32", "max": "55", "currency": "EUR"},
            "source_id": "src-here-eu",
            "poi_source_id": "src-here-eu",
        }
        for f_i in range(1, 6)
    ]
    day1["notes"] = [
        f"第 {n_i} 条海外长途自驾深度备忘：务必核对国际驾照/宣誓法语译本、瑞士 e-Vignette 车牌绑定、意大利 ZTL 禁区绕行与 IONITY 超充卡余额。"
        for n_i in range(1, 9)
    ]

    # 4. > 4 Travel Prep advisories (2 entry + 4 rich EV/parking driving = 6 total)
    extra_da = copy.deepcopy(bundle["travel_prep"]["driving_advisories"][1])
    extra_da["jurisdiction"] = "AT"
    extra_da["jurisdiction_name"] = "奥地利（途经备选）"
    extra_da["official_portal_url"] = "https://www.asfinag.at/"
    extra_da["toll_system"]["summary"] = "奥地利高速公路强制要求 1/10 日或年度电子高速贴（ASFINAG Vignette）及部分隧道附加费。"
    extra_da["ev_charging_guidance"] = "奥地利高速沿线配 SMATRICS / IONITY CCS2 快充，支持信用卡非接触结算。"
    bundle["travel_prep"]["driving_advisories"].append(extra_da)

    # 5. Multi-page Risks + Sources
    for r_i in range(1, 16):
        bundle["risks"].append(
            {
                "code": f"overseas_overflow_risk_{r_i:02d}",
                "severity": ["high", "medium", "low", "info"][r_i % 4],
                "title": f"第 {r_i} 项申根跨境纯电自驾专项风险提示",
                "details": (
                    f"第 {r_i} 条详细境外自驾风险说明：跨国还车、高速贴电子核验、老城 ZTL 抓拍及阿尔卑斯隧道限流"
                    "均可能产生高额罚款或延误，出发前请逐项核对官方文档。"
                ),
            }
        )
    for s_i in range(1, 16):
        bundle["sources"].append(
            {
                "id": f"src-eu-overflow-{s_i:02d}",
                "provider": "HERE Maps",
                "provider_id": "here_maps",
                "label": f"欧洲跨境路网与停车场核验记录 {s_i:02d}",
                "retrieved_at": "2026-10-01T08:00:00+08:00",
                "attribution": "© HERE",
                "details": f"第 {s_i} 条欧洲路网、限高车库与 ZTL 边界核验明细，© HERE",
            }
        )
    return bundle


class TestPdfOverseasChromeSimpleParity(unittest.TestCase):
    def _assert_parity(self, bundle: dict[str, Any], tmpdir: Path, prefix: str) -> tuple[str, int]:
        import render_pdf

        doc = render_pdf.plan_document(bundle)
        html_path = tmpdir / f"{prefix}.html"
        simple_pdf = tmpdir / f"{prefix}_simple.pdf"
        chrome_pdf = tmpdir / f"{prefix}_chrome.pdf"

        render_pdf.publish_pdf(bundle, simple_pdf, html_output=html_path, engine="simple", skip_validation=True)
        render_pdf.publish_pdf(bundle, chrome_pdf, html_output=html_path, engine="chrome", skip_validation=True)

        html_text = html_path.read_text(encoding="utf-8")
        simple_bytes = simple_pdf.read_bytes()
        chrome_bytes = chrome_pdf.read_bytes()
        self.assertTrue(simple_bytes.startswith(b"%PDF"))
        self.assertTrue(chrome_bytes.startswith(b"%PDF"))
        simple_pages = count_pdf_pages(simple_bytes)
        chrome_pages = count_pdf_pages(chrome_bytes)
        sections = extract_sections(html_text)
        self.assertEqual(chrome_pages, doc.total_pages)
        self.assertEqual(chrome_pages, len(sections), f"[{prefix}] Chrome page count drifted from HTML sections")
        self.assertEqual(
            chrome_pages,
            simple_pages,
            f"[{prefix}] Chrome ({chrome_pages}p) vs simple ({simple_pages}p) PDF page count mismatch",
        )
        self.assertEqual(tuple(extract_footers(html_text)), doc.footers())
        return html_text, chrome_pages

    def test_chrome_vs_simple_1_to_1_parity_across_all_4_overseas_archetypes(self) -> None:
        import cost_compare
        import refuel_charge_planner

        ensure_chrome_or_skip(self)
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)

            def _prep(b: dict[str, Any]) -> dict[str, Any]:
                b["cost_comparison"] = cost_compare.compare(b)
                b["energy_plan"] = refuel_charge_planner.plan_v2(b)
                return b

            schengen_le4 = make_schengen_openjaw_ev_drive_bundle()
            schengen_le4["travel_prep"]["entry_advisories"] = schengen_le4["travel_prep"]["entry_advisories"][:1]

            cases = [
                ("hmt", _prep(make_hmt_bilingual_bundle())),
                ("jp_redeye", _prep(make_japan_jpy_redeye_bundle())),
                ("schengen_split", _prep(make_schengen_openjaw_ev_drive_bundle())),
                ("schengen_1page_tp", _prep(schengen_le4)),
                ("idl_blocked", _prep(make_idl_blocked_contender_bundle())),
            ]
            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = {name: pool.submit(self._assert_parity, b, tmpdir, name) for name, b in cases}
                for name, fut in futures.items():
                    html_text, pages = fut.result()
                    self.assertGreaterEqual(pages, 10, f"unexpectedly small page count for {name}")
                    if name == "schengen_split":
                        tp_pages = [pid for pid, cls, _ in extract_sections(html_text) if "travel-prep" in cls]
                        self.assertEqual(len(tp_pages), 2)
                    elif name == "schengen_1page_tp":
                        tp_pages = [pid for pid, cls, _ in extract_sections(html_text) if "travel-prep" in cls]
                        self.assertEqual(len(tp_pages), 1)

    def test_chrome_vs_simple_1_to_1_parity_on_overseas_overflow_mutations(self) -> None:
        import cost_compare
        import refuel_charge_planner
        import render_pdf

        ensure_chrome_or_skip(self)
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = _make_overseas_overflow_mutated_bundle()
            bundle["cost_comparison"] = cost_compare.compare(bundle)
            bundle["energy_plan"] = refuel_charge_planner.plan_v2(bundle)

            doc = render_pdf.plan_document(bundle)
            html_text, pages = self._assert_parity(bundle, tmpdir, "overseas_overflow")
            sections = extract_sections(html_text)
            section_by_id = {pid: body for pid, _cls, body in sections}
            self.assertEqual(pages, doc.total_pages)
            self.assertEqual(pages, len(sections))
            self.assertGreaterEqual(pages, 17)

            # 6 applicable options -> 2 cost card pages (4 + 2) + Page 2b ledger
            cost_pages = doc.pages_of("costs")
            self.assertEqual(len(cost_pages), 2)
            self.assertEqual([p.item_count for p in cost_pages], [4, 2])
            self.assertTrue(doc.gates.need_ledger)
            self.assertIsNotNone(doc.ledger)

            # 7 bilingual hotels -> >= 2 hotel pages, each <= 5 rows
            hotel_pages = doc.pages_of("hotels")
            self.assertGreaterEqual(len(hotel_pages), 2)
            self.assertEqual(sum(p.item_count for p in hotel_pages), 7)
            for hp in hotel_pages:
                self.assertLessEqual(hp.item_count, render_pdf.MAX_HOTELS_PER_PAGE)

            # Extreme-dense overseas Day 1 -> splits to D1 + D1 (续)
            day1_pages = doc.day_pages(1)
            self.assertGreaterEqual(len(day1_pages), 2)
            self.assertTrue(day1_pages[0].compact)
            self.assertTrue(day1_pages[1].is_continuation)
            self.assertIn("D1 (续)", section_by_id[day1_pages[1].page_id])

            # 6 Travel Prep advisories (2 entry + 4 EV driving) -> exactly 2 pages ("入境与实用" + "境外自驾合规")
            tp_pages = doc.pages_of("travel_prep")
            self.assertEqual(len(tp_pages), 2)
            self.assertEqual([p.subkind for p in tp_pages], ["entry_and_practical", "driving"])
            self.assertIn("入境与实用", section_by_id[tp_pages[0].page_id])
            self.assertIn("境外自驾合规", section_by_id[tp_pages[1].page_id])


if __name__ == "__main__":
    unittest.main()
