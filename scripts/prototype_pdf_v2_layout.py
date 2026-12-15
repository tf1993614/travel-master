#!/usr/bin/env python3
"""PROTOTYPE (throwaway): Three structurally different PDF v2 layout variants.

Plan: Three variants (A, B, C) of the travel-master v2 A4 PDF layout, switchable
via ?variant=A|B|C (and floating bottom switcher with arrow keys) on one HTML
preview, plus deterministic single-variant Chrome print-to-PDF & simple-engine
export for print verification.

Throwaway prototype for issue #10:
"确定 PDF 固定模板的航空、多币种与境外双语扩展方案"
Do NOT promote this file directly to production.

Usage:
  python3 scripts/prototype_pdf_v2_layout.py --serve
  python3 scripts/prototype_pdf_v2_layout.py --out templates/prototype_pdf_v2_preview.html
  python3 scripts/prototype_pdf_v2_layout.py --export-pdfs /tmp/pdf-proto
"""

from __future__ import annotations

import argparse
import functools
import html
import http.server
import json
import socketserver
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import render_pdf as v1_render  # noqa: E402


# ---------------------------------------------------------------------------
# Realistic PROTOTYPE SAMPLE DATA following trip_bundle.v2 & cost_comparison.v2
# ---------------------------------------------------------------------------

FX = {
    "CNY": Decimal("1"),
    "CHF": Decimal("8.15"),
    "EUR": Decimal("7.82"),
}


def q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def cny_of(amount: str, currency: str) -> Decimal:
    return q2(Decimal(amount) * FX[currency])


def build_sample_v2_bundle() -> dict[str, Any]:
    """Deterministic sample v2 bundle with reconciled multi-currency totals."""
    # Option 1: flight_rental (complete, recommended conditional due to blocked contender)
    opt1_comp_raw = {
        "tickets": [("11800.00", "CNY")],
        "ticket_taxes_and_baggage": [("2420.00", "CNY")],
        "hotels": [("455.00", "EUR")],  # Bellagio 210 + Milan 245
        "rental": [("290.00", "EUR")],  # 3 days compact rental + cross-border fee
        "driving_energy": [("56.00", "EUR")],  # ~367 km @ 7.5L/100km, ~2.03 EUR/L
        "tolls": [("18.00", "EUR")],  # Italian motorway tolls
        "passes": [("40.00", "CHF")],  # Swiss e-Vignette
        "parking": [("26.00", "EUR")],  # Milan P+R + stopover parking
        "entry_and_option_fees": [("1600.00", "CNY"), ("85.00", "EUR")],  # 2x Schengen visa + one-way drop fee
        "meals": [("190.00", "CHF"), ("240.00", "EUR")],
        "misc": [("400.00", "CNY")],
    }

    # Option 2: air_rail_mix (estimated, reference_range on Zurich-Milan EuroCity)
    opt2_comp_raw = {
        "tickets": [("11800.00", "CNY"), ("168.00", "CHF"), ("64.00", "EUR")],
        "ticket_taxes_and_baggage": [("2420.00", "CNY")],
        "hub_transfers": [("14.00", "CHF"), ("26.00", "EUR")],
        "hotels": [("455.00", "EUR")],
        "passes": [("240.00", "CHF")],  # 2x Swiss Half Fare Card
        "local_transit": [("36.00", "EUR")],
        "entry_and_option_fees": [("1600.00", "CNY")],
        "meals": [("190.00", "CHF"), ("240.00", "EUR")],
        "misc": [("400.00", "CNY")],
    }

    # Option 3: flight_transit_1stop (complete, lowest total cost)
    opt3_comp_raw = {
        "tickets": [("9480.00", "CNY"), ("168.00", "CHF"), ("64.00", "EUR")],
        "ticket_taxes_and_baggage": [("2280.00", "CNY")],
        "hub_transfers": [("14.00", "CHF"), ("26.00", "EUR")],
        "hotels": [("455.00", "EUR")],
        "passes": [("240.00", "CHF")],
        "local_transit": [("36.00", "EUR")],
        "entry_and_option_fees": [("1600.00", "CNY")],
        "meals": [("190.00", "CHF"), ("240.00", "EUR")],
        "misc": [("400.00", "CNY")],
    }

    # Option 4: flight_self_transfer (incomplete, Blocked Contender!)
    opt4_comp_raw = {
        "tickets": [("7640.00", "CNY"), ("168.00", "CHF"), ("64.00", "EUR")],
        "hub_transfers": [("14.00", "CHF"), ("26.00", "EUR")],
        "hotels": [("455.00", "EUR")],
        "local_transit": [("36.00", "EUR")],
        "entry_and_option_fees": [("1600.00", "CNY")],
        "meals": [("190.00", "CHF"), ("240.00", "EUR")],
    }

    def summarize_option_costs(comp_raw: dict[str, list[tuple[str, str]]]) -> tuple[dict[str, str], dict[str, str], str]:
        comp_cny: dict[str, str] = {}
        orig_totals: dict[str, Decimal] = {}
        total = Decimal("0.00")
        for key, items in comp_raw.items():
            sub = Decimal("0.00")
            for amt, cur in items:
                dec = Decimal(amt)
                orig_totals[cur] = orig_totals.get(cur, Decimal("0.00")) + dec
                sub += dec * FX[cur]
            rounded = q2(sub)
            comp_cny[key] = f"{rounded:.2f}"
            total += rounded
        orig_str = {cur: f"{q2(val):.2f}" for cur, val in orig_totals.items()}
        return comp_cny, orig_str, f"{total:.2f}"

    o1_comp, o1_orig, o1_tot = summarize_option_costs(opt1_comp_raw)
    o2_comp, o2_orig, o2_tot = summarize_option_costs(opt2_comp_raw)
    o3_comp, o3_orig, o3_tot = summarize_option_costs(opt3_comp_raw)
    o4_comp, o4_orig, o4_tot = summarize_option_costs(opt4_comp_raw)

    o2_min = f"{Decimal(o2_tot) - Decimal('540.00'):.2f}"
    o2_max = f"{Decimal(o2_tot) + Decimal('540.00'):.2f}"

    return {
        "schema_version": "trip_bundle.v2",
        "trip": {
            "title": "上海 → 苏黎世 & 科莫湖 / 米兰 4日春季跨境行程（原型样本）",
            "origin": {
                "name_zh": "上海",
                "local_name": "Shanghai",
                "jurisdiction": "CN",
                "timezone": "Asia/Shanghai",
                "code": "PVG",
            },
            "destinations": [
                {"name_zh": "苏黎世", "local_name": "Zürich", "jurisdiction": "CH", "timezone": "Europe/Zurich", "code": "ZRH"},
                {"name_zh": "科莫湖贝拉焦", "local_name": "Bellagio, Lago di Como", "jurisdiction": "IT", "timezone": "Europe/Rome"},
                {"name_zh": "米兰", "local_name": "Milano", "jurisdiction": "IT", "timezone": "Europe/Rome", "code": "MXP"},
            ],
            "return_to": {
                "name_zh": "上海",
                "local_name": "Shanghai",
                "jurisdiction": "CN",
                "timezone": "Asia/Shanghai",
                "code": "PVG",
            },
            "destination": "苏黎世 / 科莫湖 / 米兰（开口程）",
            "start_date": "2026-05-01",
            "end_date": "2026-05-04",
            "days": 4,
            "travelers": 2,
            "rooms": 1,
            "currency": "CNY",
            "travel_regions": ["mainland_china", "overseas"],
            "border_crossings": ["international (CN→CH)", "schengen_internal (CH→IT)", "international (IT→CN)"],
            "traveler_documents": {
                "passport_jurisdictions": ["CN"],
                "driver_license_jurisdictions": ["CN"],
            },
            "preferences": {
                "priority": "balanced",
                "budget_tier": "comfort",
                "needs_checked_baggage": True,
            },
        },
        "daily_plan_option_id": "flight_rental",
        "cost_comparison": {
            "schema_version": "cost_comparison.v2",
            "settlement_currency": "CNY",
            "priority_profile": "balanced",
            "weights": {"cost": 40, "duration": 30, "transfers": 15, "driving_comfort": 15},
            "recommendation_status": "conditional",
            "recommended_option_id": "flight_rental",
            "recommendation_summary": {
                "headline_zh": f"条件推荐「直飞苏黎世 + 跨国租车 + 米兰直飞返程」（综合分 85.6，估算总额 ¥{Decimal(o1_tot):,.2f}）；存在 1 个未补全潜在竞争方案（香港自助中转拆票）。",
                "reasons_zh": [
                    "双开口直飞比多哈中转联程往返节省 11h 50m 门到门耗时，极大保护 4 日短途有效游玩时间。",
                    "阿尔卑斯—科莫湖段租车衔接行李与湖区景点最顺畅，峰值单日仅 225 km / 3h 20m（低疲劳）。",
                    f"次优方案「直飞 + 瑞意城际铁路」零驾驶，但折算总额略高 ¥{Decimal(o2_tot) - Decimal(o1_tot):,.2f} 且意铁为参考区间价。",
                ],
                "vs_lowest_cost": f"比最低完整总价方案（多哈中转联程 ¥{Decimal(o3_tot):,.2f}）高 ¥{Decimal(o1_tot) - Decimal(o3_tot):,.2f}，但缩短 11h 50m 耗时并减少 3 次中转。",
                "vs_fastest": "为当前全部完整/估算方案中门到门耗时最短方案（32h 50m）。",
            },
            "blocked_contenders": [
                {
                    "option_id": "flight_self_transfer",
                    "name": "香港自助中转拆票航班 + 城际铁路",
                    "known_lower_bound": o4_tot,
                    "reason": "已知下界成本低于主推方案，但缺失第2段托运行李费与税费明细（taxes_included=null），无法正式比较。",
                }
            ],
            "fx_rates_used": [
                {"base": "CHF", "quote": "CNY", "rate": "8.15", "rate_date": "2026-04-28", "rate_type": "reference_mid", "source_id": "src-fx-chf-cny"},
                {"base": "EUR", "quote": "CNY", "rate": "7.82", "rate_date": "2026-04-28", "rate_type": "reference_mid", "source_id": "src-fx-eur-cny"},
            ],
            "options": [
                {
                    "option_id": "flight_rental",
                    "name": "直飞苏黎世 + 跨国租车 + 米兰直飞",
                    "template": "flight_rental",
                    "applicability": "applicable",
                    "status": "complete",
                    "total": o1_tot,
                    "total_range": None,
                    "components": o1_comp,
                    "components_raw": opt1_comp_raw,
                    "original_currency_totals": o1_orig,
                    "metrics": {
                        "door_to_door_min": 1970,
                        "in_destination_driving_min": 295,
                        "transfer_count": 1,
                        "self_transfer_count": 0,
                        "total_driving_km": 367,
                        "max_daily_driving_min": 200,
                        "driving_fatigue": "low",
                    },
                    "scores": {
                        "total": 85.6,
                        "cost": 85.7,
                        "duration": 100.0,
                        "transfers": 80.0,
                        "driving_comfort": 81.5,
                        "badges": ["条件推荐", "最快门到门"],
                    },
                    "missing_required": [],
                    "assumptions": [
                        "租车按紧凑型燃油车保守默认规格估算（安全续航 440 km，油耗 7.5 L/100km）；",
                        "瑞士高速年票 e-Vignette CHF 40 归入通票科目，不重复计入过路费；",
                        "参考中间汇率不含银行结售汇点差与信用卡外币手续费。",
                    ],
                },
                {
                    "option_id": "air_rail_mix",
                    "name": "直飞苏黎世 + 瑞意城际铁路 + 米兰直飞",
                    "template": "air_rail_mix",
                    "applicability": "applicable",
                    "status": "estimated",
                    "total": o2_tot,
                    "total_range": {"min": o2_min, "max": o2_max},
                    "components": o2_comp,
                    "components_raw": opt2_comp_raw,
                    "original_currency_totals": o2_orig,
                    "metrics": {
                        "door_to_door_min": 2055,
                        "in_destination_driving_min": 0,
                        "transfer_count": 2,
                        "self_transfer_count": 0,
                        "total_driving_km": 0,
                        "max_daily_driving_min": 0,
                        "driving_fatigue": "none",
                    },
                    "scores": {
                        "total": 83.9,
                        "cost": 88.2,
                        "duration": 95.9,
                        "transfers": 60.0,
                        "driving_comfort": 100.0,
                        "badges": ["免驾车", "低体力"],
                    },
                    "missing_required": [],
                    "assumptions": [
                        "苏黎世—科莫—米兰 EuroCity 票价采官网参考区间中位数（±540 CNY 波动）；",
                        "瑞士半价卡按每人 1 份（CHF 120 × 2）计入通票科目。",
                    ],
                },
                {
                    "option_id": "flight_transit_1stop",
                    "name": "多哈中转联程航班 + 城际铁路",
                    "template": "flight_transit",
                    "applicability": "applicable",
                    "status": "complete",
                    "total": o3_tot,
                    "total_range": None,
                    "components": o3_comp,
                    "components_raw": opt3_comp_raw,
                    "original_currency_totals": o3_orig,
                    "metrics": {
                        "door_to_door_min": 2680,
                        "in_destination_driving_min": 0,
                        "transfer_count": 4,
                        "self_transfer_count": 0,
                        "total_driving_km": 0,
                        "max_daily_driving_min": 0,
                        "driving_fatigue": "none",
                    },
                    "scores": {
                        "total": 78.4,
                        "cost": 100.0,
                        "duration": 73.5,
                        "transfers": 20.0,
                        "driving_comfort": 100.0,
                        "badges": ["最低总价"],
                    },
                    "missing_required": [],
                    "assumptions": [
                        "多哈联程直挂行李按航司含 23kg 托运计入，单程多哈中转候机约 3h 20m。",
                    ],
                },
                {
                    "option_id": "flight_self_transfer",
                    "name": "香港自助中转拆票航班 + 城际铁路",
                    "template": "custom",
                    "applicability": "applicable",
                    "status": "incomplete",
                    "is_blocked_contender": True,
                    "total": o4_tot,
                    "total_range": None,
                    "components": o4_comp,
                    "components_raw": opt4_comp_raw,
                    "original_currency_totals": o4_orig,
                    "metrics": {
                        "door_to_door_min": 2510,
                        "in_destination_driving_min": 0,
                        "transfer_count": 4,
                        "self_transfer_count": 2,
                        "total_driving_km": 0,
                        "max_daily_driving_min": 0,
                        "driving_fatigue": "none",
                    },
                    "scores": None,
                    "missing_required": [
                        "香港—苏黎世段托运行李费（需托运但未标明）",
                        "香港—苏黎世段机场税费（taxes_included=null）",
                    ],
                    "assumptions": ["Kiwi 拆票自助中转需入境提取行李并重新值机，缺口费用未计入下界。"],
                },
                {
                    "option_id": "self_drive",
                    "name": "上海全程自有车自驾",
                    "template": "self_drive",
                    "applicability": "not_applicable",
                    "not_applicable_reason": "跨欧亚大陆单程超 9,000 km 且涉及多国过境签与车辆 ATA 单证册，4 日短途行程不可行。",
                    "status": "not_applicable",
                    "total": None,
                    "components": {},
                    "original_currency_totals": {},
                    "metrics": {},
                    "scores": None,
                    "missing_required": [],
                    "assumptions": [],
                },
            ],
        },
        "travel_prep": {
            "disclaimer": "重要免责声明：签证、签注、过境及境外自驾法规随时可能调整，以下信息仅作规划参考，绝不构成官方通关或驾驶许可保证。出行前请务必通过目的地使领馆/移民局官网、交通管理部门官网及承运航司二次复核最新政策。",
            "entry_advisories": [
                {
                    "scope": "schengen_area",
                    "jurisdictions": ["CH", "IT"],
                    "title": "申根区多国联游入境（瑞士 CH + 意大利 IT）",
                    "passport_basis": "中国内地普通护照（CN）",
                    "verification_status": "official_source_checked",
                    "policy_summary": "须提前办理申根 C 类短期旅游签证；瑞士与意大利停留晚数相同且首入国为瑞士，应向瑞士使领馆/签证中心递交。瑞意陆路跨境属申根内部无常态边检，但须全程随身携带护照原件、有效签证及申根医疗保险单（保额 ≥ 3 万欧元）。",
                    "official_portal_url": "https://www.sem.admin.ch/sem/en/home/themen/einreise.html",
                    "source_id": "src-official-ch-sem",
                    "recheck_before_departure": True,
                },
                {
                    "scope": "transit",
                    "jurisdictions": ["QA", "HK"],
                    "title": "备选中转方案过境提示（多哈 QA / 香港 HK）",
                    "passport_basis": "中国内地普通护照（CN）",
                    "verification_status": "official_source_checked",
                    "policy_summary": "若改选多哈联程直挂航班，在哈马德国际机场禁区内 24 小时转机无需过境签；若改选香港自助中转拆票方案，须提行李入境再值机，持护照+联程机票通常可获 7 天过境逗留但须留足 ≥ 180 分钟衔接并核实无行李延误风险。",
                    "official_portal_url": "https://www.immd.gov.hk/eng/services/visas/visit-transit/",
                    "source_id": "src-official-hk-immd",
                    "recheck_before_departure": True,
                },
            ],
            "driving_advisories": [
                {
                    "jurisdiction": "CH",
                    "jurisdiction_name": "瑞士 Switzerland",
                    "license_basis": "中国内地驾照（CN）",
                    "eligibility_status": "unilateral_conditional",
                    "eligibility_label": "单边有条件认可（入境 12 个月内）",
                    "required_documents": ["中国内地驾照原件", "英文公证件 / 官方认可翻译件", "护照原件", "主驾名下国际实体信用卡（租车押金）"],
                    "traffic_side": "RHT",
                    "traffic_side_label": "右行左舵（与中国大陆一致）",
                    "speed_unit": "km/h",
                    "toll_system": {
                        "schemes": ["vignette"],
                        "summary": "全国高速公路强制购买年度高速贴（e-Vignette CHF 40），无按次收费站。",
                        "payment_guidance": "取车时核对车行是否已绑定电子年票，否则须在 Via 官网提前购票（未购罚款 CHF 200）。",
                    },
                    "restricted_zones": {"has_zones": False, "summary": "无米兰式 ZTL，但老城步行区禁止驶入，请停入带 P 标识公共车库。"},
                    "parking_rules_summary": "白线付费计时，蓝线需配合蓝色停车盘（Parkscheibe）限停 1 小时，黄线私用禁停。",
                    "official_portal_url": "https://www.astra.admin.ch/",
                    "source_id": "src-official-ch-astra",
                    "recheck_before_departure": True,
                },
                {
                    "jurisdiction": "IT",
                    "jurisdiction_name": "意大利 Italy",
                    "license_basis": "中国内地驾照（CN）",
                    "eligibility_status": "unilateral_conditional",
                    "eligibility_label": "单边有条件认可（须认证译本）",
                    "required_documents": ["中国内地驾照原件", "使领馆认证/宣誓意大利语翻译件", "租车行书面跨国行驶授权函（CH→IT）", "主驾实体信用卡"],
                    "traffic_side": "RHT",
                    "traffic_side_label": "右行左舵（与中国大陆一致）",
                    "speed_unit": "km/h",
                    "toll_system": {
                        "schemes": ["distance_based", "congestion_charge"],
                        "summary": "Autostrada 按里程取卡缴费（走白/蓝 Cash/Card 通道，勿误入黄色 Telepass 道）；米兰工作日有 Area C 拥堵费。",
                        "payment_guidance": "建议芯片信用卡拍卡缴费，备少量欧元现金兜底。",
                    },
                    "restricted_zones": {"has_zones": True, "summary": "高危：米兰市中心及历史老城设 ZTL 限行区与 Area C，摄像头自动抓拍罚款（EUR 80+），本行程已安排停外围 P+R 换乘地铁。"},
                    "parking_rules_summary": "白线免费、蓝线付费计时、黄线居民/残疾人专用严禁停放；科莫湖老城泊位紧张优先用酒店车位。",
                    "official_portal_url": "https://www.mit.gov.it/",
                    "source_id": "src-official-it-mit",
                    "recheck_before_departure": True,
                },
            ],
            "practical_essentials": {
                "payments": "瑞士使用瑞郎 CHF、意大利使用欧元 EUR；Visa/Mastercard 芯片卡与非接支付极普及，建议备 CHF 40 + EUR 50 零钱用于停车与城市税。",
                "connectivity": "欧洲漫游 eSIM/流量包需特别确认覆盖非欧盟成员国瑞士（CH），避免入境瑞士触发高额漫游费。",
                "power_and_plugs": "230V / 50Hz；瑞士为 Type J 三圆孔，意大利为 Type L/F，带欧标双细圆脚（Type C）转换头可通用多数小功率设备。",
                "emergency_and_local_rules": "欧盟与瑞士统一紧急电话 112；瑞士周日多数商超关闭；意大利餐厅常收桌位费 Coperto（EUR 2–4/人），离境机场退税需留足排队时间。",
            },
        },
        "daily_plans": [
            {
                "day_index": 1,
                "date": "2026-05-01",
                "timezone": "Asia/Shanghai",
                "tz_short": "UTC+8",
                "base_place": {"name_zh": "上海 → 飞往苏黎世", "local_name": "Shanghai → Flight to Zürich"},
                "weather": {"coverage_status": "exact", "summary": "上海：晴转多云 17–24°C（出发地）", "source_id": "src-amap-weather-sh-d1"},
                "flight_card": {
                    "service_no": "LX189",
                    "carrier": "瑞士国际航空 SWISS",
                    "from_zh": "上海浦东国际机场",
                    "from_local": "Shanghai Pudong Intl",
                    "from_code": "PVG T2",
                    "depart_time": "23:45",
                    "depart_tz": "UTC+8",
                    "to_zh": "苏黎世机场",
                    "to_local": "Zürich Airport",
                    "to_code": "ZRH",
                    "arrive_time": "06:15",
                    "arrive_offset": "+1天",
                    "arrive_tz": "UTC+2",
                    "duration": "12h 30m · 直飞",
                    "baggage": "含 1×23kg 托运 · 经济舱含税",
                    "buffer_note": "国际出境建议提前 150 min 抵达值机",
                },
                "driving": {"summary": "当日无自驾段（市内打车/磁悬浮赴浦东机场）"},
                "lodging": {
                    "type": "in_transit",
                    "type_label": "机上过夜",
                    "name_zh": "瑞航 LX189 跨洲际红眼航班",
                    "local_name": "SWISS LX189 Overnight Flight (PVG → ZRH)",
                    "address": "无酒店房晚，次日 06:15 当地时间落地苏黎世",
                },
                "energy": {"conclusion": "不适用（当日无自驾）"},
                "timeline": [
                    {"time": "19:30-20:45", "kind": "transport", "kind_label": "接驳", "activity": "上海市区出发前往上海浦东国际机场 T2 航站楼（Shanghai Pudong Intl, PVG T2）。"},
                    {"time": "21:00-23:15", "kind": "buffer", "kind_label": "缓冲", "activity": "办理瑞航 LX189 国际值机、行李托运、出境边检及安检（满足 150 min 国际出发推荐缓冲）。"},
                    {"time": "23:45 → 06:15+1", "tz_override": "UTC+8 → UTC+2", "kind": "transport", "kind_label": "航班", "activity": "搭乘 LX189 直飞苏黎世机场（Zürich Airport, ZRH），航程 12h 30m，机上过夜（时差 -6 小时）。"},
                ],
                "food_recommendations": [
                    {
                        "name_zh": "浦东机场 T2 国际出发区餐饮简餐",
                        "local_name": "PVG Terminal 2 Airside Dining",
                        "category": "出发前简餐",
                        "address": "浦东机场 T2 国际安检后候机区",
                        "reason": "红眼航班登机前垫餐，避免过晚进食影响机上睡眠。",
                        "price_hint": "CNY 60–110 / 人",
                    }
                ],
                "notes": [
                    "随身登机包备好护照、申根险打印件、酒店预订单、驾照原件及认证翻译件，切勿托运。",
                    "苏黎世次日清晨约 9°C，随身带一件轻便防风外套，落地即可穿着。",
                ],
            },
            {
                "day_index": 2,
                "date": "2026-05-02",
                "timezone": "Europe/Zurich",
                "tz_short": "UTC+2",
                "base_place": {"name_zh": "苏黎世 → 科莫湖贝拉焦", "local_name": "Zürich → Bellagio, Lago di Como"},
                "weather": {"coverage_status": "exact", "summary": "苏黎世/湖区：多云间晴 9–18°C（Open-Meteo）", "source_id": "src-om-weather-zrh-d2"},
                "flight_card": None,
                "driving": {
                    "summary": "苏黎世机场 → 圣哥达隧道 → 卢加诺 → 贝拉焦，约 225 km / 3h 20m（跨申根内境 CH→IT，需瑞士 e-Vignette）。",
                },
                "lodging": {
                    "type": "hotel",
                    "type_label": "酒店入住",
                    "name_zh": "贝拉焦观景酒店",
                    "local_name": "Hotel Belvedere Bellagio",
                    "address": "Via Valassina 31, 22021 Bellagio CO, Italy",
                },
                "energy": {
                    "conclusion": "单日 225 km / 紧凑燃油车安全续航 440 km（累计 225 km），无需必停；沿途卢加诺 Agrola 加油站可随时补油。",
                },
                "timeline": [
                    {"time": "06:15-07:30", "tz_override": "UTC+2", "kind": "buffer", "kind_label": "通关", "activity": "抵达苏黎世机场（ZRH），办理申根入境边检、提取托运行李并稍作洗漱休整（60+ min 缓冲）。"},
                    {"time": "07:45-08:30", "kind": "practical", "kind_label": "取车", "activity": "机场租车中心取车，现场核验：瑞士电子高速年票、CH→IT 书面跨国授权函、车况拍照。"},
                    {"time": "09:00-11:00", "kind": "sightseeing", "kind_label": "游览", "activity": "苏黎世老城轻散步：班霍夫大街（Bahnhofstrasse）→ 林登霍夫山丘（Lindenhof）→ 利马特河畔，缓解红眼倒时差。"},
                    {"time": "12:15-16:00", "kind": "transport", "kind_label": "自驾", "activity": "沿 A2 高速经圣哥达隧道（Gotthard-Strassentunnel）南下，途径卢加诺（Lugano）短休后进入意大利科莫湖区（225 km / 约 3h 20m）。"},
                    {"time": "16:30-18:30", "kind": "lodging", "kind_label": "入住", "activity": "抵达贝拉焦观景酒店办理入住并停妥车辆，傍晚漫步贝拉焦湖畔阶梯老街（Salita Serbelloni）。"},
                ],
                "food_recommendations": [
                    {
                        "name_zh": "斯普林利百年甜品早午餐",
                        "local_name": "Confiserie Sprüngli (Paradeplatz)",
                        "category": "瑞士早午餐",
                        "address": "Bahnhofstrasse 21, 8001 Zürich",
                        "reason": "落地后醒神热饮与招牌马卡龙 Luxemburgerli，步行可达老城景点。",
                        "price_hint": "CHF 22–35 / 人",
                    },
                    {
                        "name_zh": "卢加诺老城湖畔小馆",
                        "local_name": "Ristorante Grand Café Al Porto",
                        "category": "瑞意融合简餐",
                        "address": "Via Pessina 3, 6900 Lugano",
                        "reason": "长途跨阿尔卑斯中段休息点，提神意式咖啡与轻食午餐。",
                        "price_hint": "CHF 28–42 / 人",
                    },
                    {
                        "name_zh": "贝拉焦比利海鲜湖鱼馆",
                        "local_name": "Ristorante Bilacus",
                        "category": "科莫湖传统菜",
                        "address": "Salita Serbelloni 32, 22021 Bellagio CO",
                        "reason": "高分湖鱼烩饭与露台用餐体验，步行距酒店 8 分钟。",
                        "price_hint": "EUR 35–55 / 人",
                    },
                ],
                "notes": [
                    "红眼落地首日故意控低景点密度（≤ 2 处核心区），切勿疲劳驾驶；圣哥达隧道节假日易拥堵，出发前查看实时路况。",
                    "意大利科莫湖沿岸弯道偏窄，谨慎错车并提前确认酒店免费停车位。",
                ],
            },
            {
                "day_index": 3,
                "date": "2026-05-03",
                "timezone": "Europe/Rome",
                "tz_short": "UTC+2",
                "base_place": {"name_zh": "科莫湖 → 米兰市中心", "local_name": "Bellagio → Milano"},
                "weather": {"coverage_status": "exact", "summary": "米兰：晴 13–23°C（Open-Meteo）", "source_id": "src-om-weather-mil-d3"},
                "flight_card": None,
                "driving": {
                    "summary": "贝拉焦 → 米兰外围 P+R 停车场（Lampugnano），约 90 km / 1h 35m；规避米兰 Area C / ZTL 限行区，换乘地铁 M1 入城。",
                },
                "lodging": {
                    "type": "hotel",
                    "type_label": "酒店入住",
                    "name_zh": "米兰大教堂斯帕达里酒店",
                    "local_name": "Hotel Spadari al Duomo",
                    "address": "Via Spadari 11, 20123 Milano MI, Italy",
                },
                "energy": {
                    "conclusion": "两日累计 315 km / 安全续航 440 km（剩余余量 125 km）；次日赴机场前须在 A8 高速加油站加满油箱以便满油还车。",
                },
                "timeline": [
                    {"time": "09:00-10:45", "kind": "sightseeing", "kind_label": "游览", "activity": "梅尔齐别墅湖滨花园（Giardini di Villa Melzi）晨游，避开午后团客高峰。"},
                    {"time": "11:00-12:45", "kind": "transport", "kind_label": "自驾", "activity": "退房驾车前往米兰西郊 P+R 停车场（ATM Parcheggio Lampugnano，90 km / 1h 35m），切勿驶入市中心 ZTL / Area C。"},
                    {"time": "13:00-13:45", "kind": "lodging", "kind_label": "入住", "activity": "乘地铁 M1 红线至 Duomo 站，步行 3 分钟至米兰大教堂斯帕达里酒店寄存/入住。"},
                    {"time": "14:30-17:30", "kind": "sightseeing", "kind_label": "游览", "activity": "米兰大教堂（Duomo di Milano）登顶 + 埃马努埃莱二世长廊（Galleria Vittorio Emanuele II）+ 斯卡拉广场步行游览。"},
                    {"time": "18:00-20:00", "kind": "sightseeing", "kind_label": "漫步", "activity": "布雷拉艺术区（Brera）街区散步与晚餐，步行回酒店休息。"},
                ],
                "food_recommendations": [
                    {
                        "name_zh": "卢伊尼百年油炸披萨饺",
                        "local_name": "Luini Panzerotti",
                        "category": "米兰经典小吃",
                        "address": "Via Santa Radegonda 16, 20121 Milano MI",
                        "reason": "大教堂旁必吃平价手工油炸披萨饺，适合午后快餐。",
                        "price_hint": "EUR 6–12 / 人",
                    },
                    {
                        "name_zh": "布雷拉传统伦巴第小馆",
                        "local_name": "Trattoria Torre di Pisa",
                        "category": "传统米兰菜",
                        "address": "Via Fiori Chiari 21/5, 20121 Milano MI",
                        "reason": "招牌米兰藏红花烩饭（Risotto alla Milanese）与小牛排。",
                        "price_hint": "EUR 35–50 / 人",
                    },
                    {
                        "name_zh": "克莱奥拉手工意式冰淇淋",
                        "local_name": "Cioccolatitaliani (Via Torino)",
                        "category": "甜品 / Gelato",
                        "address": "Via Torino 21, 20123 Milano MI",
                        "reason": "距酒店步行 4 分钟，现淋热巧克力蛋筒口碑稳定。",
                        "price_hint": "EUR 5–9 / 人",
                    },
                ],
                "notes": [
                    "米兰大教堂登顶电梯票建议提前官网预约，避免现场排队超过 45 分钟。",
                    "意大利酒店现场另收米兰市政府城市税（约 EUR 5/人/晚，不在预付房费内）。",
                ],
            },
            {
                "day_index": 4,
                "date": "2026-05-04",
                "timezone": "Europe/Rome",
                "tz_short": "UTC+2",
                "base_place": {"name_zh": "米兰 → 返程抵上海", "local_name": "Milano → Return to Shanghai"},
                "weather": {"coverage_status": "exact", "summary": "米兰：多云 14–22°C（Open-Meteo）", "source_id": "src-om-weather-mil-d4"},
                "flight_card": {
                    "service_no": "CA968",
                    "carrier": "中国国际航空 Air China",
                    "from_zh": "米兰马尔彭萨机场",
                    "from_local": "Milano Malpensa Airport",
                    "from_code": "MXP T1",
                    "depart_time": "13:30",
                    "depart_tz": "UTC+2",
                    "to_zh": "上海浦东国际机场",
                    "to_local": "Shanghai Pudong Intl",
                    "to_code": "PVG T2",
                    "arrive_time": "06:40",
                    "arrive_offset": "+1天",
                    "arrive_tz": "UTC+8",
                    "duration": "11h 10m · 直飞",
                    "baggage": "含 2×23kg 托运 · 经济舱含税",
                    "buffer_note": "满油还车 + 机场退税 + 国际值机建议提前 180 min",
                },
                "driving": {
                    "summary": "米兰外围 P+R 车库 → 马尔彭萨机场 T1 还车点，约 52 km / 50 min（含沿途加油补满）。",
                },
                "lodging": {
                    "type": "return_home",
                    "type_label": "返程抵家",
                    "name_zh": "国航 CA968 跨夜返程航班（次日 06:40 抵沪）",
                    "local_name": "Air China CA968 Return Flight (MXP → PVG)",
                    "address": "无酒店住宿，抵达浦东后返回住所",
                },
                "energy": {
                    "conclusion": "累计总里程 367 km（触达还车满油提醒）；在距机场 6 km 处 Q8 加油站（SS336）加满油并保留小票备查。",
                },
                "timeline": [
                    {"time": "08:30-09:15", "kind": "transport", "kind_label": "接驳", "activity": "退房乘地铁 M1 返回 Lampugnano 停车场取车。"},
                    {"time": "09:15-10:25", "kind": "transport", "kind_label": "自驾/补能", "activity": "驾车 52 km 前往马尔彭萨机场（MXP T1），机场前 Q8 加油站加满油箱并留存收据，完成还车验收（15 min）。"},
                    {"time": "10:30-13:00", "kind": "buffer", "kind_label": "退税/值机", "activity": "办理欧盟离境退税盖章（Global Blue / Planet）、CA968 托运值机、出境边检及安检（满足 150 min 国际缓冲）。"},
                    {"time": "13:30 → 06:40+1", "tz_override": "UTC+2 → UTC+8", "kind": "transport", "kind_label": "航班", "activity": "搭乘 CA968 直飞返回上海浦东国际机场（PVG T2），航程 11h 10m，次日 06:40 当地时间抵达。"},
                ],
                "food_recommendations": [
                    {
                        "name_zh": "马尔彭萨 T1 意式咖啡与帕尼尼吧",
                        "local_name": "Ferrari Spazio Bollicine / Panino Giusto (MXP T1)",
                        "category": "候机简餐",
                        "address": "Milano Malpensa Airport Terminal 1, Airside",
                        "reason": "过关后轻松解决午餐，品尝返程前最后一杯意式浓缩。",
                        "price_hint": "EUR 14–24 / 人",
                    }
                ],
                "notes": [
                    "若需托运行李内商品退税，务必先在值机前持未封箱商品至海关柜台验货盖章，再办理托运。",
                    "租车还车时拍摄仪表盘油表、里程数与车身四角留档，防止异地/跨国还车争议。",
                ],
            },
        ],
        "hotels": [
            {
                "id": "hotel-bellagio-01",
                "city_zh": "科莫湖贝拉焦",
                "city_local": "Bellagio (IT)",
                "name_zh": "贝拉焦观景酒店",
                "local_name": "Hotel Belvedere Bellagio",
                "address": "Via Valassina 31, 22021 Bellagio CO, Italy",
                "check_in": "2026-05-02",
                "check_out": "2026-05-03",
                "nights": 1,
                "orig_rate": "EUR 210.00",
                "cny_rate": f"{cny_of('210.00', 'EUR'):.2f}",
                "rating": "4.7",
                "parking_note": "住客免费露天车位（建议预订时备注车牌）",
                "tax_note": "不含当地城市税约 EUR 3/人/晚（到店现付）",
            },
            {
                "id": "hotel-milan-02",
                "city_zh": "米兰",
                "city_local": "Milano (IT)",
                "name_zh": "米兰大教堂斯帕达里酒店",
                "local_name": "Hotel Spadari al Duomo",
                "address": "Via Spadari 11, 20123 Milano MI, Italy",
                "check_in": "2026-05-03",
                "check_out": "2026-05-04",
                "nights": 1,
                "orig_rate": "EUR 245.00",
                "cny_rate": f"{cny_of('245.00', 'EUR'):.2f}",
                "rating": "4.8",
                "parking_note": "位于 ZTL 限行区内，自驾须停外围 P+R 车库（Lampugnano）乘 M1 入城",
                "tax_note": "不含米兰城市税约 EUR 5/人/晚（到店现付）",
            },
        ],
        "risks": [
            {"code": "blocked_contender", "severity": "high", "title": "条件推荐预警（Blocked Contender）", "details": "「香港自助中转拆票航班」已知下界低于主推方案，因缺失第 2 段税费及托运行李费而标记为 incomplete；如用户倾向低价且可接受自助中转风险，须补齐票规后重算。"},
            {"code": "cross_border_rental_authorization", "severity": "high", "title": "跨国租车书面授权与异地还车", "details": "瑞士取车、意大利行驶及还车（CH → IT）必须提前获租车行书面跨国许可，并确认已含异地还车费（当前按 EUR 85 计入）。"},
            {"code": "restricted_driving_zone", "severity": "high", "title": "米兰 ZTL / Area C 自动抓拍限行", "details": "米兰市中心酒店位于历史限行区内，自驾车误入将产生 EUR 80+ 罚单及车行代缴手续费；务必按行程停放于外围 P+R 车库。"},
            {"code": "rental_vehicle_assumed", "severity": "medium", "title": "租车车款按保守默认物理规格估算", "details": "目的地紧凑型燃油车未锁定具体车款，续航与油耗按保守默认档位（440 km / 7.5 L/100km）测算，实际取车后以实车为准。"},
            {"code": "fx_reference_rate", "severity": "medium", "title": "汇率基准与刷卡点差", "details": "多币种折算采用 2026-04-28 央行参考中间价（CHF=8.15 / EUR=7.82 CNY），不含银行购汇点差与外币交易费。"},
            {"code": "hotel_city_tax", "severity": "low", "title": "意大利酒店到店现付城市税", "details": "科莫湖及米兰酒店报价通常不含当地城市税（EUR 3–5/人/晚），需入住时另行支付。"},
            {"code": "not_applicable_self_drive", "severity": "info", "title": "未采纳方案：上海全程自有车自驾", "details": "跨欧亚大陆单程超 9,000 km 且需多国过境签与车辆 ATA 单证册，4 日短途行程不可行，标为 not_applicable。"},
        ],
        "sources": [
            {"id": "src-flyai-lx189", "provider": "Fliggy FlyAI MCP", "label": "航班 LX189 PVG→ZRH 经济舱含税报价", "retrieved_at": "2026-04-28T10:15+08:00", "details": "直飞 12h30m，含 23kg 托运，CNY 5,900+税 1,210/人"},
            {"id": "src-flyai-ca968", "provider": "Fliggy FlyAI MCP", "label": "航班 CA968 MXP→PVG 经济舱含税报价", "retrieved_at": "2026-04-28T10:18+08:00", "details": "直飞 11h10m，含 2×23kg 托运"},
            {"id": "src-kiwi-1stop", "provider": "Kiwi.com MCP", "label": "多哈中转联程及香港自助中转候选", "retrieved_at": "2026-04-28T10:22+08:00", "details": "联程总价 CNY 11,760；香港拆票缺第 2 段行李及税费"},
            {"id": "src-tomtom-ch-it", "provider": "TomTom Maps MCP", "label": "苏黎世→贝拉焦→米兰→MXP 路由", "retrieved_at": "2026-04-28T10:30+08:00", "details": "225 km (200m) + 90 km (95m) + 52 km (50m)；含卢加诺/Q8 加油 POI"},
            {"id": "src-rail-sbb-ti", "provider": "Overseas Rail Portal", "label": "SBB / Trenitalia EuroCity 参考票价区间", "retrieved_at": "2026-04-28T10:35+08:00", "details": "ZRH–Como–Milano 参考区间，含瑞士半价卡 CHF 120/人"},
            {"id": "src-fx-chf-cny", "provider": "Frankfurter v2 (ECB)", "label": "FX Snapshot: CHF → CNY", "retrieved_at": "2026-04-28T09:00+08:00", "details": "1 CHF = 8.15 CNY (reference_mid, 2026-04-28)"},
            {"id": "src-fx-eur-cny", "provider": "Frankfurter v2 (ECB)", "label": "FX Snapshot: EUR → CNY", "retrieved_at": "2026-04-28T09:00+08:00", "details": "1 EUR = 7.82 CNY (reference_mid, 2026-04-28)"},
            {"id": "src-tripcom-hotels", "provider": "Trip.com snapshot", "label": "贝拉焦与米兰酒店含税前报价快照", "retrieved_at": "2026-04-28T10:40+08:00", "details": "Belvedere EUR 210/晚 (4.7)；Spadari EUR 245/晚 (4.8)"},
            {"id": "src-amap-weather-sh-d1", "provider": "Amap MCP", "label": "上海 2026-05-01 天气预报", "retrieved_at": "2026-04-28T10:45+08:00", "details": "晴转多云 17–24°C (exact)"},
            {"id": "src-om-weather-zrh-d2", "provider": "Open-Meteo (CC BY 4.0)", "label": "苏黎世/科莫湖/米兰 05-02~04 天气预报", "retrieved_at": "2026-04-28T10:46+08:00", "details": "Weather data by Open-Meteo.com (CC BY 4.0); exact 3-day window"},
            {"id": "src-official-ch-sem", "provider": "Official Portal (SEM)", "label": "瑞士联邦移民局申根入境指南", "retrieved_at": "2026-04-28T10:50+08:00", "details": "sem.admin.ch — 申根 C 类签与首入国递交规则"},
            {"id": "src-official-hk-immd", "provider": "Official Portal (ImmD)", "label": "香港入境事务处过境逗留说明", "retrieved_at": "2026-04-28T10:52+08:00", "details": "immd.gov.hk — 持中国护照过境香港 7 天条件"},
            {"id": "src-official-ch-astra", "provider": "Official Portal (ASTRA)", "label": "瑞士联邦公路局外国驾照与 e-Vignette 规则", "retrieved_at": "2026-04-28T10:55+08:00", "details": "astra.admin.ch — 12 个月内认证译本驾驶与 CHF 40 年票"},
            {"id": "src-official-it-mit", "provider": "Official Portal (MIT)", "label": "意大利交通部外籍驾驶与米兰 Area C / ZTL 说明", "retrieved_at": "2026-04-28T10:56+08:00", "details": "mit.gov.it & comune.milano.it — 译本要求与限行区规定"},
        ],
    }


# ---------------------------------------------------------------------------
# Shared formatting helpers (minimal, throwaway)
# ---------------------------------------------------------------------------

COMPONENT_LABELS = {
    "tickets": "票务（机票/火车）",
    "ticket_taxes_and_baggage": "税费与托运行李",
    "hub_transfers": "枢纽接驳",
    "hotels": "住宿",
    "rental": "目的地租车",
    "driving_energy": "燃油 / 补能",
    "tolls": "高速 / 过路费",
    "passes": "通票 / 高速贴",
    "parking": "停车",
    "local_transit": "市内交通",
    "entry_and_option_fees": "签证与方案附加费",
    "meals": "餐饮估算",
    "misc": "杂项备用",
}

STATUS_LABELS = {
    "complete": ("完整", "st-complete"),
    "estimated": ("区间估算", "st-estimated"),
    "incomplete": ("缺数据", "st-incomplete"),
    "not_applicable": ("不适用", "st-na"),
}

FATIGUE_LABELS = {
    "none": "无驾驶",
    "low": "低",
    "moderate": "中",
    "high": "高",
    "extreme": "极高",
}


def esc(v: Any) -> str:
    return html.escape("" if v is None else str(v))


def fmt_min(minutes: int | None) -> str:
    if not minutes:
        return "—"
    h, m = divmod(int(minutes), 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"


def fmt_money_cny(val: str | None) -> str:
    if not val:
        return "—"
    return f"¥{Decimal(val):,.2f}"


def fmt_orig_totals(orig: dict[str, str]) -> str:
    if not orig:
        return "—"
    return " + ".join(f"{cur} {Decimal(amt):,.0f}" for cur, amt in orig.items())


def page_shell(page_id: str, body: str, footer_title: str, page_no: int, total_pages: int, cls: str = "") -> str:
    classes = f"page page-shell {cls}".strip()
    return f"""
  <section class="{esc(classes)}" id="{esc(page_id)}">
    <div class="page-body">
      {body}
    </div>
    <footer class="page-footer">
      <span class="footer-title">{esc(footer_title)}</span>
      <span class="footer-page">第 {page_no} / {total_pages} 页</span>
    </footer>
  </section>"""


def render_source_pages(bundle: dict[str, Any], footer: str, variant_prefix: str) -> list[tuple[str, str, str]]:
    """Shared deterministic paginated source index (chunked to prevent A4 overflow)."""
    sources = bundle["sources"]
    chunks = [sources[i : i + 10] for i in range(0, len(sources), 10)]
    out = []
    for idx, chunk in enumerate(chunks, start=1):
        suffix = f" ({idx}/{len(chunks)})" if len(chunks) > 1 else ""
        rows = "".join(
            f"<tr><td class='mono'>{esc(s['id'])}</td><td>{esc(s['provider'])}</td>"
            f"<td>{esc(s['label'])}</td><td class='mono'>{esc(s['retrieved_at'])}</td>"
            f"<td>{esc(s['details'])}</td></tr>"
            for s in chunk
        )
        body = f"""
      <h1 class="page-title">来源索引{suffix}</h1>
      <p class="source-note">本方案所有航班、路线、汇率、酒店、天气与官方入境/自驾信息均对应下列可审计 Source Entry；Open-Meteo 天气数据遵循 CC BY 4.0 许可。</p>
      <table class="source-table">
        <thead><tr><th style="width:19%">ID</th><th style="width:16%">数据来源</th><th style="width:22%">标签</th><th style="width:16%">检索时间</th><th style="width:27%">详情与署名</th></tr></thead>
        <tbody>{rows}</tbody>
      </table>"""
        out.append((f"{variant_prefix}-src-{idx}", body, "appendix source-index"))
    return out


# ===========================================================================
# VARIANT A: 经典报表扩展 · 严守 5 段骨干 + 转置成本矩阵 + 双行双语 + 嵌入附录
# ===========================================================================

def render_variant_a(bundle: dict[str, Any]) -> tuple[list[tuple[str, str, str]], dict[str, Any]]:
    trip = bundle["trip"]
    cc = bundle["cost_comparison"]
    applicable = [o for o in cc["options"] if o["applicability"] == "applicable"]
    not_app = [o for o in cc["options"] if o["applicability"] != "applicable"]
    reco = next(o for o in applicable if o["option_id"] == cc["recommended_option_id"])
    tp = bundle["travel_prep"]

    pages: list[tuple[str, str, str]] = []

    # --- Page 1: Overview (Tightened Classic v1 Backbone) ---
    sched_rows = []
    for d in bundle["daily_plans"]:
        bp = d["base_place"]
        lg = d["lodging"]
        sched_rows.append(
            f"<tr>"
            f"<td><strong>D{d['day_index']}</strong> · {esc(d['date'])}<div class='sub-local'>{esc(d['tz_short'])}</div></td>"
            f"<td><strong>{esc(bp['name_zh'])}</strong><div class='sub-local'>{esc(bp['local_name'])}</div></td>"
            f"<td>{esc(d['driving']['summary'])}</td>"
            f"<td><span class='pill-muted'>{esc(lg['type_label'])}</span> {esc(lg['name_zh'])}<div class='sub-local'>{esc(lg['local_name'])}</div></td>"
            f"</tr>"
        )
    fx_text = "；".join(f"1 {f['base']} = {f['rate']} {f['quote']}（{f['rate_date']}）" for f in cc["fx_rates_used"])
    pages.append((
        "a-overview",
        f"""
      <div class="a-badge-bar">方案形态：跨境双语 · 严守 5 段固定骨干（Travel Prep 融入第 5 段附录）</div>
      <h1 class="cover-title">{esc(trip['title'])}</h1>
      <p class="cover-meta">上海 Shanghai (PVG) → 苏黎世 Zürich (ZRH) → 科莫湖 Bellagio → 米兰 Milano (MXP) → 上海 | {esc(trip['start_date'])} 至 {esc(trip['end_date'])}</p>
      <div class="route-statement">推荐主线：上海 → 苏黎世 → 科莫湖贝拉焦 → 米兰 → 上海（开口程直飞 + 跨国自驾）。</div>
      <div class="summary-grid">
        <div class="summary-cell"><div class="summary-label">行程日期 / 天数</div><div class="summary-value">05-01 至 05-04（4天）</div></div>
        <div class="summary-cell"><div class="summary-label">人数 / 房间</div><div class="summary-value">{trip['travelers']} 人 · {trip['rooms']} 间房</div></div>
        <div class="summary-cell"><div class="summary-label">主推方案（条件推荐）</div><div class="summary-value">{esc(reco['name'][:14])}…</div></div>
        <div class="summary-cell"><div class="summary-label">估算总额（{esc(cc['settlement_currency'])}）</div><div class="summary-value">{fmt_money_cny(reco['total'])}</div></div>
      </div>
      <div class="alert-warn">
        <strong>条件推荐提示（Blocked Contender）：</strong>「{esc(cc['blocked_contenders'][0]['name'])}」已知下界（{fmt_money_cny(cc['blocked_contenders'][0]['known_lower_bound'])}）低于主推方案，因缺税费与行李费暂不参与排名。
      </div>
      <ul class="lead-list">
        <li><strong>区域与跨境：</strong>涉中国大陆 + 境外（申根区 CH/IT），跨时区 <strong>-6 小时</strong>，第 1/4 晚为跨夜直飞航班。</li>
        <li><strong>原币汇总与参考汇率：</strong>{esc(fmt_orig_totals(reco['original_currency_totals']))}；汇率基准：{esc(fx_text)}。</li>
        <li><strong>偏好权重（均衡 balanced）：</strong>成本 40% · 门到门耗时 30% · 中转 15% · 驾驶轻松度 15%。</li>
      </ul>
      <h2 class="section-title">日程总览（主推方案）</h2>
      <table class="compact-table">
        <thead><tr><th style="width:20%">日期 / 时区</th><th style="width:25%">地区（中 / 原文）</th><th style="width:27%">当日主线</th><th style="width:28%">住宿状态</th></tr></thead>
        <tbody>{''.join(sched_rows)}</tbody>
      </table>
      <p class="source-note">注：境外入境与自驾合规要求见末尾「第 5 段 · 风险、跨境准备与来源索引」；所有事实均带可审计 Source Entry。</p>
        """,
        "overview",
    ))

    # --- Page 2a: Costs KPI Summary Table (All 5 Options, Clean Widths) ---
    kpi_rows = []
    for o in applicable:
        st_lbl, st_cls = STATUS_LABELS[o["status"]]
        m = o["metrics"]
        sc = o["scores"]
        tot_html = f"<strong>{fmt_money_cny(o['total'])}</strong>"
        if o.get("total_range"):
            tot_html += f"<div class='sub-local'>区间 {fmt_money_cny(o['total_range']['min'])}–{fmt_money_cny(o['total_range']['max'])}</div>"
        elif o["status"] == "incomplete":
            tot_html = f"<strong class='warn-text'>≥ {fmt_money_cny(o['total'])}</strong><div class='sub-local'>仅已知下界</div>"
        badges = "".join(f"<span class='tag-mini'>{esc(b)}</span>" for b in (sc["badges"] if sc else ["Blocked Contender"]))
        score_str = f"<strong>{sc['total']:.1f}</strong>" if sc else "<span class='warn-text'>待补全</span>"
        tr_str = f"{m['transfer_count']} 次" + (f"<div class='sub-local warn-text'>含 {m['self_transfer_count']} 自助</div>" if m["self_transfer_count"] else "")
        fat_str = FATIGUE_LABELS[m["driving_fatigue"]] + (f"<div class='sub-local'>{m['total_driving_km']} km</div>" if m["total_driving_km"] else "")
        kpi_rows.append(
            f"<tr class='{'row-reco' if o['option_id']==cc['recommended_option_id'] else ''}'>"
            f"<td><strong>{esc(o['name'])}</strong><div>{badges}</div></td>"
            f"<td><span class='st-pill {st_cls}'>{st_lbl}</span></td>"
            f"<td class='num'>{tot_html}<div class='sub-local'>{esc(fmt_orig_totals(o['original_currency_totals']))}</div></td>"
            f"<td class='num'>{fmt_min(m['door_to_door_min'])}</td>"
            f"<td class='num'>{tr_str}</td>"
            f"<td class='num'>{fat_str}</td>"
            f"<td class='num'>{score_str}</td>"
            f"</tr>"
        )
    na_html = "".join(
        f"<li><strong>{esc(o['name'])}</strong>（<code>{esc(o['template'])}</code> · 不适用）：{esc(o['not_applicable_reason'])}</li>"
        for o in not_app
    )
    pages.append((
        "a-costs-1",
        f"""
      <h1 class="page-title">交通与成本结论（1/2：多维方案总览）</h1>
      <div class="alert-info">
        <strong>核心结论：</strong>{esc(cc['recommendation_summary']['headline_zh'])}
      </div>
      <ul class="lead-list">
        {''.join(f'<li>{esc(r)}</li>' for r in cc['recommendation_summary']['reasons_zh'])}
      </ul>
      <h2 class="section-title">适用方案多维对比（权重：成本40 / 耗时30 / 中转15 / 驾驶15）</h2>
      <table class="cost-table">
        <thead>
          <tr>
            <th style="width:27%">交通方案</th>
            <th style="width:10%">状态</th>
            <th style="width:23%">结算总额（CNY）与原币</th>
            <th style="width:11%">门到门</th>
            <th style="width:10%">中转</th>
            <th style="width:10%">驾驶疲劳</th>
            <th style="width:9%">综合分</th>
          </tr>
        </thead>
        <tbody>{''.join(kpi_rows)}</tbody>
      </table>
      <h2 class="section-title">已评估但不适用方案（not_applicable）</h2>
      <ul class="notes-list">{na_html}</ul>
      <p class="source-note">FX Snapshot：{esc(fx_text)}（零隐性汇差，先科目舍入后累加；分项成本与缺失项明细见下一页 2/2）。</p>
        """,
        "costs",
    ))

    # --- Page 2b: Transposed Financial-Statement 13-Component Matrix ---
    active_keys = [k for k in COMPONENT_LABELS if any(k in o["components"] for o in applicable)]
    th_opts = "".join(f"<th style='width:18%'>{esc(o['name'][:11])}{'…' if len(o['name'])>11 else ''}</th>" for o in applicable)
    matrix_rows = []
    for k in active_keys:
        cells = []
        for o in applicable:
            v = o["components"].get(k)
            if v:
                raw_parts = [f"{cur} {Decimal(amt):,.0f}" for amt, cur in o["components_raw"].get(k, []) if cur != "CNY"]
                sub = f"<div class='sub-local'>{' + '.join(raw_parts)}</div>" if raw_parts else ""
                cells.append(f"<td class='num'>{fmt_money_cny(v)}{sub}</td>")
            else:
                cells.append("<td class='num muted'>—</td>")
        matrix_rows.append(f"<tr><td><strong>{esc(COMPONENT_LABELS[k])}</strong></td>{''.join(cells)}</tr>")
    # Totals & original currency rows
    tot_cells = "".join(
        f"<td class='num'><strong>{('≥ ' if o['status']=='incomplete' else '')}{fmt_money_cny(o['total'])}</strong></td>"
        for o in applicable
    )
    orig_cells = "".join(f"<td class='sub-cell'>{esc(fmt_orig_totals(o['original_currency_totals']))}</td>" for o in applicable)
    miss_cells = "".join(
        f"<td class='sub-cell {'warn-text' if o['missing_required'] else 'muted'}'>{esc('；'.join(o['missing_required'])) if o['missing_required'] else '无'}</td>"
        for o in applicable
    )
    assump_list = []
    for o in applicable:
        if o["assumptions"]:
            assump_list.append(f"<li><strong>{esc(o['name'])}：</strong>{esc(' '.join(o['assumptions']))}</li>")
    pages.append((
        "a-costs-2",
        f"""
      <h1 class="page-title">交通与成本结论（2/2：转置分项成本矩阵）</h1>
      <p class="source-note">为避免 4–5 个方案横向表格过窄，本页以「科目为行、方案为列」展示各适用方案的结算币（CNY）分项及外币原价，确保分项之和严格等于总额。</p>
      <table class="cost-table matrix-table">
        <thead><tr><th style="width:28%">成本科目（仅展示非零项）</th>{th_opts}</tr></thead>
        <tbody>
          {''.join(matrix_rows)}
          <tr class="row-total"><td><strong>合计（结算币 CNY）</strong></td>{tot_cells}</tr>
          <tr><td><strong>原币报价汇总</strong></td>{orig_cells}</tr>
          <tr><td><strong>缺失必选数据</strong></td>{miss_cells}</tr>
        </tbody>
      </table>
      <h2 class="section-title">关键估算假设与口径说明</h2>
      <ul class="notes-list">{''.join(assump_list)}</ul>
        """,
        "costs",
    ))

    # --- Pages 3..6: Daily Plans (Classic .facts + Stacked Bilingual) ---
    for d in bundle["daily_plans"]:
        bp = d["base_place"]
        lg = d["lodging"]
        fc = d["flight_card"]
        fact_rows = [
            ("当地时区", f"{d['timezone']}（{d['tz_short']}）"),
            ("当日天气", d["weather"]["summary"]),
        ]
        if fc:
            fact_rows.append((
                "航班班次",
                f"{fc['service_no']}（{fc['carrier']}）{fc['from_zh']} {fc['from_code']} {fc['depart_time']} {fc['depart_tz']} → {fc['to_zh']} {fc['to_code']} {fc['arrive_time']}{fc['arrive_offset']} {fc['arrive_tz']} | {fc['duration']} | {fc['baggage']}",
            ))
        fact_rows.extend([
            ("交通 / 自驾", d["driving"]["summary"]),
            ("住宿状态", f"[{lg['type_label']}] {lg['name_zh']}（{lg['local_name']}）— {lg['address']}"),
            ("补能结论", d["energy"]["conclusion"]),
        ])
        facts_html = '<div class="facts">' + "".join(
            f'<div class="fact-row"><div class="fact-label">{esc(k)}</div><div class="fact-value">{esc(v)}</div></div>'
            for k, v in fact_rows
        ) + "</div>"
        tl_rows = "".join(
            f"<tr><td><strong>{esc(t['time'])}</strong>"
            + (f"<div class='sub-local'>{esc(t['tz_override'])}</div>" if t.get("tz_override") else "")
            + f"</td><td><span class='pill-muted'>{esc(t['kind_label'])}</span> {esc(t['activity'])}</td></tr>"
            for t in d["timeline"]
        )
        food_rows = "".join(
            f"<tr><td><strong>{esc(f['name_zh'])}</strong><div class='sub-local'>{esc(f['local_name'])}</div></td>"
            f"<td>{esc(f['category'])}</td>"
            f"<td>{esc(f['address'])}</td>"
            f"<td>{esc(f['reason'])}</td>"
            f"<td class='num'>{esc(f['price_hint'])}</td></tr>"
            for f in d["food_recommendations"]
        )
        pages.append((
            f"a-day-{d['day_index']}",
            f"""
      <h1 class="page-title">D{d['day_index']} | {esc(d['date'])} | {esc(bp['name_zh'])} <span class="title-local">{esc(bp['local_name'])}</span></h1>
      {facts_html}
      <h2 class="section-title">时间轴（默认 {esc(d['tz_short'])}，跨时区项单独标出）</h2>
      <table class="timeline-table compact-table">
        <thead><tr><th style="width:22%">当地时间</th><th>行程安排</th></tr></thead>
        <tbody>{tl_rows}</tbody>
      </table>
      <h2 class="section-title">美食推荐（双语标注）</h2>
      <table class="compact-table">
        <thead><tr><th style="width:24%">名称（中 / 原文）</th><th style="width:14%">类型</th><th style="width:23%">当地地址</th><th style="width:25%">推荐理由</th><th style="width:14%">参考人均</th></tr></thead>
        <tbody>{food_rows}</tbody>
      </table>
      <h2 class="section-title">当日备注</h2>
      <ul class="notes-list">{''.join(f'<li>{esc(n)}</li>' for n in d['notes'])}</ul>
            """,
            "daily",
        ))

    # --- Hotel Overview ---
    hotel_rows = "".join(
        f"<tr>"
        f"<td><strong>{esc(h['city_zh'])}</strong><div class='sub-local'>{esc(h['city_local'])}</div></td>"
        f"<td><strong>{esc(h['name_zh'])}</strong><div class='sub-local'>{esc(h['local_name'])}</div></td>"
        f"<td>{esc(h['address'])}<div class='sub-local'>停车：{esc(h['parking_note'])}</div></td>"
        f"<td>{esc(h['check_in'])}<br>至 {esc(h['check_out'])}（{h['nights']}晚）</td>"
        f"<td class='num'><strong>{esc(h['orig_rate'])}</strong><div class='sub-local'>≈ ¥{esc(h['cny_rate'])}</div><div class='sub-local'>{esc(h['tax_note'])}</div></td>"
        f"<td class='num'>{esc(h['rating'])}</td>"
        f"</tr>"
        for h in bundle["hotels"]
    )
    pages.append((
        "a-hotels",
        f"""
      <h1 class="page-title">住宿总览</h1>
      <p class="source-note">主推方案共 4 天 3 晚：D1 机上过夜（in_transit），D2–D3 酒店 2 晚（已对账），D4 返程航班抵家（return_home）。</p>
      <table class="compact-table">
        <thead><tr><th style="width:13%">城市</th><th style="width:19%">酒店（中 / 原文）</th><th style="width:29%">当地地址与停车依据</th><th style="width:14%">入住日期</th><th style="width:18%">每晚原价 / 折算</th><th style="width:7%">评分</th></tr></thead>
        <tbody>{hotel_rows}</tbody>
      </table>
      <h2 class="section-title">跨境预订核对项</h2>
      <ul class="lead-list">
        <li>入住前以酒店原名与当地地址核对导航位置，确认米兰酒店位于 ZTL 限行区内须停外围车库。</li>
        <li>核实酒店免费取消截止时间（按酒店当地时区 UTC+2 计算）及到店现付城市税标准。</li>
        <li>申根签证递签前确保酒店预订单覆盖全部陆地住宿晚数且入住人姓名与护照拼音一致。</li>
      </ul>
        """,
        "hotels",
    ))

    # --- Section 5a: Embedded Travel Prep (Inside Appendix Section 5) ---
    ea_rows = "".join(
        f"<tr><td><strong>{esc(e['title'])}</strong><div class='sub-local'>护照口径：{esc(e['passport_basis'])}</div></td>"
        f"<td>{esc(e['policy_summary'])}<div class='sub-local mono'>{esc(e['official_portal_url'])}</div></td></tr>"
        for e in tp["entry_advisories"]
    )
    da_rows = "".join(
        f"<tr><td><strong>{esc(da['jurisdiction_name'])}</strong><div class='sub-local'>{esc(da['eligibility_label'])}</div><div class='sub-local'>{esc(da['traffic_side_label'])} · {esc(da['speed_unit'])}</div></td>"
        f"<td><strong>必带证件：</strong>{esc('、'.join(da['required_documents']))}<br>"
        f"<strong>收费与限行：</strong>{esc(da['toll_system']['summary'])} {esc(da['restricted_zones']['summary'])}<br>"
        f"<strong>停车：</strong>{esc(da['parking_rules_summary'])}<div class='sub-local mono'>{esc(da['official_portal_url'])}</div></td></tr>"
        for da in tp["driving_advisories"]
    )
    pe = tp["practical_essentials"]
    pages.append((
        "a-appendix-prep",
        f"""
      <h1 class="page-title">附录 1：跨境行前准备与自驾合规（Travel Prep）</h1>
      <div class="alert-warn">{esc(tp['disclaimer'])}</div>
      <h2 class="section-title">入境与过境政策指引（Entry Advisories）</h2>
      <table class="compact-table">
        <thead><tr><th style="width:28%">适用范围与证件口径</th><th>政策要点与官方核验入口</th></tr></thead>
        <tbody>{ea_rows}</tbody>
      </table>
      <h2 class="section-title">境外自驾合规指引（Driving Advisories）</h2>
      <table class="compact-table">
        <thead><tr><th style="width:28%">法域与通行方向</th><th>证件、收费、限行区与停车规范</th></tr></thead>
        <tbody>{da_rows}</tbody>
      </table>
      <h2 class="section-title">目的地通用实用信息（Practical Essentials）</h2>
      <div class="facts">
        <div class="fact-row"><div class="fact-label">支付与货币</div><div class="fact-value">{esc(pe['payments'])}</div></div>
        <div class="fact-row"><div class="fact-label">通讯与流量</div><div class="fact-value">{esc(pe['connectivity'])}</div></div>
        <div class="fact-row"><div class="fact-label">电源与插头</div><div class="fact-value">{esc(pe['power_and_plugs'])}</div></div>
        <div class="fact-row"><div class="fact-label">急救与习俗</div><div class="fact-value">{esc(pe['emergency_and_local_rules'])}</div></div>
      </div>
        """,
        "appendix",
    ))

    # --- Section 5b: Risk Appendix ---
    risk_rows = "".join(
        f"<tr><td><span class='sev-{esc(r['severity'])}'>{esc(r['severity'].upper())}</span></td>"
        f"<td><strong>{esc(r['title'])}</strong></td><td>{esc(r['details'])}</td></tr>"
        for r in bundle["risks"]
    )
    pages.append((
        "a-appendix-risks",
        f"""
      <h1 class="page-title">附录 2：风险与未采纳方案</h1>
      <table class="compact-table">
        <thead><tr><th style="width:11%">级别</th><th style="width:26%">风险项 / 淘汰方案</th><th>详细说明与应对建议</th></tr></thead>
        <tbody>{risk_rows}</tbody>
      </table>
        """,
        "appendix",
    ))

    # --- Section 5c: Source Index ---
    pages.extend(render_source_pages(bundle, "", "a"))

    meta = {
        "key": "A",
        "name": "经典报表扩展 · 嵌入附录",
        "summary": "严守 5 段骨干；成本页拆 2a 总表 + 2b 转置 13 科目矩阵；表格内双行双语；Travel Prep 嵌入第 5 段附录",
        "pages": len(pages),
        "structure": "1 总览 → 2a/2b 成本矩阵 → 3 每日(4页) → 4 酒店 → 5a 行前准备 → 5b 风险 → 5c 来源(2页)",
    }
    return pages, meta


# ===========================================================================
# VARIANT B: 现代卡片看板 · 独立条件行前页 + 登机牌航班头卡 + 导航地址条
# ===========================================================================

def render_variant_b(bundle: dict[str, Any]) -> tuple[list[tuple[str, str, str]], dict[str, Any]]:
    trip = bundle["trip"]
    cc = bundle["cost_comparison"]
    applicable = [o for o in cc["options"] if o["applicability"] == "applicable"]
    not_app = [o for o in cc["options"] if o["applicability"] != "applicable"]
    reco = next(o for o in applicable if o["option_id"] == cc["recommended_option_id"])
    tp = bundle["travel_prep"]

    pages: list[tuple[str, str, str]] = []

    # --- Page 1: Executive Cover ---
    day_cards = "".join(
        f"<div class='b-day-strip'>"
        f"<div class='b-day-num'>D{d['day_index']}<span>{esc(d['date'][5:])}</span></div>"
        f"<div class='b-day-main'>"
        f"<div class='b-day-loc'><strong>{esc(d['base_place']['name_zh'])}</strong> <span class='b-local-inline'>{esc(d['base_place']['local_name'])}</span> <span class='b-tz-chip'>{esc(d['tz_short'])}</span></div>"
        f"<div class='b-day-sub'>{esc(d['driving']['summary'])}</div>"
        f"</div>"
        f"<div class='b-day-lodging'><span class='pill-muted'>{esc(d['lodging']['type_label'])}</span><div>{esc(d['lodging']['name_zh'])}</div></div>"
        f"</div>"
        for d in bundle["daily_plans"]
    )
    pages.append((
        "b-overview",
        f"""
      <div class="b-hero">
        <div class="b-hero-kicker">TRAVEL MASTER v2 · 跨境开口程方案（条件插入独立行前页）</div>
        <h1 class="b-hero-title">{esc(trip['title'])}</h1>
        <div class="b-hero-route">
          <span>上海 <b>PVG</b></span><i>→</i><span>苏黎世 <b>ZRH</b></span><i>→</i><span>科莫湖 <b>Bellagio</b></span><i>→</i><span>米兰 <b>MXP</b></span><i>→</i><span>上海 <b>PVG</b></span>
        </div>
        <div class="b-hero-kpis">
          <div><label>日期</label><strong>05-01 ~ 05-04 (4天)</strong></div>
          <div><label>人数 / 房间</label><strong>2人 · 1间</strong></div>
          <div><label>跨时区</label><strong>UTC+8 → UTC+2 (-6h)</strong></div>
          <div><label>主推总额 (CNY)</label><strong>{fmt_money_cny(reco['total'])}</strong></div>
        </div>
      </div>
      <div class="alert-warn">
        <strong>条件推荐（Conditional）：</strong>主推「{esc(reco['name'])}」（综合分 85.6）；另有 1 个缺数据竞争方案「{esc(cc['blocked_contenders'][0]['name'])}」下界更低，详见成本看板页。
      </div>
      <div class="b-pill-strip">
        <span><b>偏好：</b>均衡 (40/30/15/15)</span>
        <span><b>原币：</b>{esc(fmt_orig_totals(reco['original_currency_totals']))}</span>
        <span><b>汇率：</b>1 CHF=8.15 / 1 EUR=7.82 CNY</span>
      </div>
      <h2 class="section-title">主推日程速览</h2>
      <div class="b-day-list">{day_cards}</div>
      <div class="b-toc-bar">
        <span><b>导读页序：</b></span>
        <span>① 总览</span> → <span>② 交通方案卡片看板</span> → <span class="b-toc-cond">★ 跨境行前准备（条件页）</span> → <span>③ 每日计划 (D1–D4)</span> → <span>④ 酒店总览</span> → <span>⑤ 风险与来源</span>
      </div>
        """,
        "overview",
    ))

    # --- Page 2: Executive Option Dossier Cards (2x2 Grid for 4 Applicable Options) ---
    cards_html = []
    for o in applicable:
        st_lbl, st_cls = STATUS_LABELS[o["status"]]
        m = o["metrics"]
        sc = o["scores"]
        is_reco = o["option_id"] == cc["recommended_option_id"]
        is_bc = o.get("is_blocked_contender", False)
        cls = "b-opt-card is-reco" if is_reco else ("b-opt-card is-bc" if is_bc else "b-opt-card")
        badges = "".join(f"<span class='tag-mini'>{esc(b)}</span>" for b in (sc["badges"] if sc else ["Blocked Contender"]))
        # Top 5 cost items + others collapsed so card fits cleanly inside 1 A4 page!
        sorted_comp = sorted(o["components"].items(), key=lambda kv: Decimal(kv[1]), reverse=True)
        top_items = sorted_comp[:6]
        rest = sorted_comp[6:]
        comp_lines = "".join(
            f"<div class='b-kv'><span>{esc(COMPONENT_LABELS[k])}</span><b>{fmt_money_cny(v)}</b></div>"
            for k, v in top_items
        )
        if rest:
            rest_sum = sum(Decimal(v) for _, v in rest)
            comp_lines += f"<div class='b-kv muted'><span>其余 {len(rest)} 项（停车/过路/杂项等）</span><b>¥{rest_sum:,.2f}</b></div>"
        price_line = f"{fmt_money_cny(o['total'])}" if o["status"] != "incomplete" else f"≥ {fmt_money_cny(o['total'])}"
        sub_price = (
            f"估算区间 {fmt_money_cny(o['total_range']['min'])}–{fmt_money_cny(o['total_range']['max'])}"
            if o.get("total_range")
            else ("仅已知下界（含缺失必选费用）" if o["status"] == "incomplete" else fmt_orig_totals(o["original_currency_totals"]))
        )
        score_bar = (
            f"<div class='b-score-bar'><div style='width:{sc['total']}%'></div></div><span class='b-score-num'>{sc['total']:.1f}分</span>"
            if sc
            else "<span class='warn-text' style='font-size:8pt;font-weight:600'>不参与正式评分</span>"
        )
        miss_html = (
            f"<div class='b-card-warn'><b>缺项：</b>{esc('；'.join(o['missing_required']))}</div>"
            if o["missing_required"]
            else f"<div class='b-card-note'>{esc(o['assumptions'][0])}</div>"
        )
        cards_html.append(
            f"<div class='{cls}'>"
            f"<div class='b-card-top'>"
            f"  <div><span class='st-pill {st_cls}'>{st_lbl}</span> {badges}</div>"
            f"  <div class='b-card-score'>{score_bar}</div>"
            f"</div>"
            f"<div class='b-card-title'>{esc(o['name'])}</div>"
            f"<div class='b-card-price'>{price_line}<span>{esc(sub_price)}</span></div>"
            f"<div class='b-card-metrics'>"
            f"  <div><label>门到门</label><b>{fmt_min(m['door_to_door_min'])}</b></div>"
            f"  <div><label>中转</label><b>{m['transfer_count']}次{'(含自助)' if m['self_transfer_count'] else ''}</b></div>"
            f"  <div><label>驾驶疲劳</label><b>{FATIGUE_LABELS[m['driving_fatigue']]}</b></div>"
            f"</div>"
            f"<div class='b-card-comps'>{comp_lines}</div>"
            f"{miss_html}"
            f"</div>"
        )
    na_strip = "；".join(f"「{o['name']}」({o['not_applicable_reason']})" for o in not_app)
    pages.append((
        "b-costs",
        f"""
      <h1 class="page-title">交通与成本对比看板（1页总览 5 方案）</h1>
      <div class="alert-info">
        <strong>推荐理由：</strong>{esc(cc['recommendation_summary']['reasons_zh'][0])} {esc(cc['recommendation_summary']['reasons_zh'][1])}
      </div>
      <div class="b-card-grid">{''.join(cards_html)}</div>
      <div class="b-na-strip">
        <strong>已淘汰方案（not_applicable）：</strong>{esc(na_strip)}
      </div>
      <p class="source-note">汇率快照（2026-04-28 Frankfurter v2）：1 CHF = 8.15 CNY，1 EUR = 7.82 CNY（参考中间价，不含刷卡点差）；若适用方案超过 4 个，卡片自动按每页 4 张分页。</p>
        """,
        "costs",
    ))

    # --- Conditional Page 2.5: Dedicated Travel Prep Page (Right before Daily Plans!) ---
    ea_cards = "".join(
        f"<div class='b-prep-card'>"
        f"<div class='b-prep-head'><strong>{esc(e['title'])}</strong><span class='b-code-badge'>{esc(' / '.join(e['jurisdictions']))}</span></div>"
        f"<div class='b-prep-meta'>证件口径：{esc(e['passport_basis'])} · 状态：已核对官方门户</div>"
        f"<p>{esc(e['policy_summary'])}</p>"
        f"<div class='b-prep-url'>官方复核：{esc(e['official_portal_url'])}</div>"
        f"</div>"
        for e in tp["entry_advisories"]
    )
    da_cards = "".join(
        f"<div class='b-prep-card'>"
        f"<div class='b-prep-head'><strong>{esc(da['jurisdiction_name'])}</strong><span class='b-code-badge'>{esc(da['traffic_side'])} · {esc(da['speed_unit'])}</span></div>"
        f"<div class='b-prep-meta'>{esc(da['eligibility_label'])}</div>"
        f"<div class='b-doc-chips'>{''.join(f'<span>✓ {esc(doc)}</span>' for doc in da['required_documents'])}</div>"
        f"<p><b>收费/限行：</b>{esc(da['toll_system']['summary'])} {esc(da['restricted_zones']['summary'])}</p>"
        f"<p><b>停车：</b>{esc(da['parking_rules_summary'])}</p>"
        f"<div class='b-prep-url'>交通局官网：{esc(da['official_portal_url'])}</div>"
        f"</div>"
        for da in tp["driving_advisories"]
    )
    pe = tp["practical_essentials"]
    pages.append((
        "b-travel-prep",
        f"""
      <h1 class="page-title">行前跨境准备（Travel Prep · 条件插页）</h1>
      <div class="alert-warn">{esc(tp['disclaimer'])}</div>
      <h2 class="section-title">入境与过境政策（Entry Advisories）</h2>
      <div class="b-two-col">{ea_cards}</div>
      <h2 class="section-title">境外自驾合规护栏（Driving Advisories）</h2>
      <div class="b-two-col">{da_cards}</div>
      <h2 class="section-title">目的地实用速查（Practical Essentials）</h2>
      <div class="b-ess-grid">
        <div><label>支付 / 货币</label><p>{esc(pe['payments'])}</p></div>
        <div><label>通讯 / 漫游</label><p>{esc(pe['connectivity'])}</p></div>
        <div><label>电源 / 插头</label><p>{esc(pe['power_and_plugs'])}</p></div>
        <div><label>紧急 / 习俗</label><p>{esc(pe['emergency_and_local_rules'])}</p></div>
      </div>
        """,
        "travel-prep",
    ))

    # --- Daily Pages with Boarding-Pass Flight Strip + Nav Address Bar ---
    for d in bundle["daily_plans"]:
        bp = d["base_place"]
        lg = d["lodging"]
        fc = d["flight_card"]
        flight_html = ""
        if fc:
            flight_html = f"""
      <div class="b-boarding">
        <div class="b-bp-end">
          <div class="b-bp-code">{esc(fc['from_code'])}</div>
          <div class="b-bp-time">{esc(fc['depart_time'])} <span>{esc(fc['depart_tz'])}</span></div>
          <div class="b-bp-name">{esc(fc['from_zh'])} · {esc(fc['from_local'])}</div>
        </div>
        <div class="b-bp-mid">
          <div class="b-bp-fno">{esc(fc['service_no'])} · {esc(fc['carrier'])}</div>
          <div class="b-bp-line">──────── ✈ ────────</div>
          <div class="b-bp-dur">{esc(fc['duration'])}</div>
          <div class="b-bp-bag">{esc(fc['baggage'])}</div>
        </div>
        <div class="b-bp-end right">
          <div class="b-bp-code">{esc(fc['to_code'])}</div>
          <div class="b-bp-time">{esc(fc['arrive_time'])}<em>{esc(fc['arrive_offset'])}</em> <span>{esc(fc['arrive_tz'])}</span></div>
          <div class="b-bp-name">{esc(fc['to_zh'])} · {esc(fc['to_local'])}</div>
        </div>
      </div>"""

        tl_rows = "".join(
            f"<tr>"
            f"<td><strong>{esc(t['time'])}</strong>"
            + (f" <span class='b-tz-chip'>{esc(t['tz_override'])}</span>" if t.get("tz_override") else "")
            + f"</td>"
            f"<td><span class='kind-pill k-{esc(t['kind'])}'>{esc(t['kind_label'])}</span></td>"
            f"<td>{esc(t['activity'])}</td>"
            f"</tr>"
            for t in d["timeline"]
        )
        food_cards = "".join(
            f"<div class='b-food-item'>"
            f"<div class='b-food-top'><strong>{esc(f['name_zh'])}</strong> <span class='b-local-inline'>{esc(f['local_name'])}</span> <span class='b-price-chip'>{esc(f['price_hint'])}</span></div>"
            f"<div class='b-food-desc'>{esc(f['category'])} · {esc(f['reason'])}</div>"
            f"<div class='b-nav-strip'>NAV / 导航地址：{esc(f['address'])}</div>"
            f"</div>"
            for f in d["food_recommendations"]
        )
        pages.append((
            f"b-day-{d['day_index']}",
            f"""
      <div class="b-day-header">
        <div>
          <h1 class="page-title" style="margin:0">D{d['day_index']} · {esc(d['date'])} · {esc(bp['name_zh'])}</h1>
          <div class="b-sub-headline">{esc(bp['local_name'])}</div>
        </div>
        <div class="b-day-badges">
          <span class="b-tz-chip dark">{esc(d['timezone'])} ({esc(d['tz_short'])})</span>
          <span class="b-weather-chip">{esc(d['weather']['summary'])}</span>
        </div>
      </div>
      {flight_html}
      <div class="b-meta-boxes">
        <div class="b-meta-box">
          <label>住宿 · {esc(lg['type_label'])}</label>
          <div class="b-meta-title">{esc(lg['name_zh'])} <span class="b-local-inline">{esc(lg['local_name'])}</span></div>
          <div class="b-nav-strip">NAV：{esc(lg['address'])}</div>
        </div>
        <div class="b-meta-box">
          <label>交通与补能</label>
          <div class="b-meta-text">{esc(d['driving']['summary'])}</div>
          <div class="b-meta-energy">补能：{esc(d['energy']['conclusion'])}</div>
        </div>
      </div>
      <h2 class="section-title">当日时间轴</h2>
      <table class="compact-table">
        <thead><tr><th style="width:22%">当地时间</th><th style="width:11%">类别</th><th>行程安排</th></tr></thead>
        <tbody>{tl_rows}</tbody>
      </table>
      <h2 class="section-title">双语美食与导航卡</h2>
      <div class="b-food-list">{food_cards}</div>
      <h2 class="section-title">备注</h2>
      <ul class="notes-list">{''.join(f'<li>{esc(n)}</li>' for n in d['notes'])}</ul>
            """,
            "daily",
        ))

    # --- Hotel Overview (Card + Copy-Ready Taxi/Nav Strip) ---
    h_cards = "".join(
        f"<div class='b-hotel-card'>"
        f"<div class='b-hotel-top'>"
        f"  <div><span class='b-code-badge'>{esc(h['city_zh'])} · {esc(h['city_local'])}</span> <strong>{esc(h['name_zh'])}</strong> <span class='b-local-inline'>{esc(h['local_name'])}</span></div>"
        f"  <div class='b-hotel-price'><strong>{esc(h['orig_rate'])}/晚</strong> <span>≈ ¥{esc(h['cny_rate'])} · 评分 {esc(h['rating'])}</span></div>"
        f"</div>"
        f"<div class='b-nav-strip'>出租车/地图导航地址：{esc(h['local_name'])}, {esc(h['address'])}</div>"
        f"<div class='b-hotel-meta'>"
        f"  <span><b>入住：</b>{esc(h['check_in'])} → {esc(h['check_out'])}（{h['nights']}晚）</span>"
        f"  <span><b>停车：</b>{esc(h['parking_note'])}</span>"
        f"  <span><b>税费：</b>{esc(h['tax_note'])}</span>"
        f"</div>"
        f"</div>"
        for h in bundle["hotels"]
    )
    pages.append((
        "b-hotels",
        f"""
      <h1 class="page-title">住宿总览与导航卡</h1>
      <div class="b-lodging-reconcile">
        <span>D1：机上过夜 (LX189)</span> · <span>D2：贝拉焦酒店 (1晚)</span> · <span>D3：米兰酒店 (1晚)</span> · <span>D4：返程抵家 (CA968)</span>
      </div>
      {h_cards}
      <h2 class="section-title">预订前核对</h2>
      <ul class="lead-list">
        <li>直接出示灰色 NAV 栏内的酒店原名与当地街区地址给司机或粘贴进导航软件。</li>
        <li>复核免费取消截止时区（UTC+2）、到店城市税及米兰 ZTL 限行区外围停车方案。</li>
      </ul>
        """,
        "hotels",
    ))

    # --- Risk Appendix ---
    r_cards = "".join(
        f"<div class='b-risk-row sev-border-{esc(r['severity'])}'>"
        f"<div class='b-risk-head'><span class='sev-{esc(r['severity'])}'>{esc(r['severity'].upper())}</span> <strong>{esc(r['title'])}</strong></div>"
        f"<p>{esc(r['details'])}</p>"
        f"</div>"
        for r in bundle["risks"]
    )
    pages.append((
        "b-risks",
        f"""
      <h1 class="page-title">风险与未采纳方案</h1>
      {r_cards}
        """,
        "appendix",
    ))

    pages.extend(render_source_pages(bundle, "", "b"))

    meta = {
        "key": "B",
        "name": "现代卡片看板 · 独立行前页",
        "summary": "2×2 方案对比卡片；成本后条件插入独立 Travel Prep 页；每日页配登机牌航班头卡、语义徽章与灰色 NAV 导航地址条",
        "pages": len(pages),
        "structure": "1 封面总览 → 2 卡片成本看板 → ★ 独立行前准备 → 3 每日(4页) → 4 酒店导航卡 → 5 风险 + 来源(2页)",
    }
    return pages, meta


# ===========================================================================
# VARIANT C: 双栏旅行手账 · 主推账本+差额对比 + 左轨信息栏 + 酒店后核对清单
# ===========================================================================

def render_variant_c(bundle: dict[str, Any]) -> tuple[list[tuple[str, str, str]], dict[str, Any]]:
    trip = bundle["trip"]
    cc = bundle["cost_comparison"]
    applicable = [o for o in cc["options"] if o["applicability"] == "applicable"]
    not_app = [o for o in cc["options"] if o["applicability"] != "applicable"]
    reco = next(o for o in applicable if o["option_id"] == cc["recommended_option_id"])
    tp = bundle["travel_prep"]

    pages: list[tuple[str, str, str]] = []

    # --- Page 1: Editorial Two-Column Overview ---
    sched_rows = "".join(
        f"<tr><td><strong>D{d['day_index']}</strong><div class='sub-local'>{esc(d['date'][5:])}</div></td>"
        f"<td><strong>{esc(d['base_place']['name_zh'])}</strong><div class='sub-local'>{esc(d['base_place']['local_name'])}</div></td>"
        f"<td>{esc(d['lodging']['type_label'])} · {esc(d['lodging']['name_zh'])}</td></tr>"
        for d in bundle["daily_plans"]
    )
    pages.append((
        "c-overview",
        f"""
      <div class="c-split-overview">
        <aside class="c-rail">
          <div class="c-rail-brand">TRAVEL MASTER v2</div>
          <div class="c-rail-block">
            <label>行程周期</label>
            <div class="c-rail-big">4 天 3 晚</div>
            <div class="c-rail-sub">2026-05-01 至 05-04</div>
          </div>
          <div class="c-rail-block">
            <label>同行与房间</label>
            <div class="c-rail-val">2 人 · 1 间房</div>
          </div>
          <div class="c-rail-block">
            <label>区域与时差</label>
            <div class="c-rail-val">大陆 + 申根境外</div>
            <div class="c-rail-sub">UTC+8 → UTC+2（-6h）</div>
          </div>
          <div class="c-rail-block">
            <label>结算币与汇率</label>
            <div class="c-rail-val">CNY（人民币）</div>
            <div class="c-rail-sub">CHF 8.15 · EUR 7.82</div>
          </div>
          <div class="c-rail-block">
            <label>跨境必备标签</label>
            <div class="c-rail-tags">
              <span>申根签证</span><span>驾照认证译本</span><span>瑞士高速贴</span><span>米兰 ZTL 规避</span>
            </div>
          </div>
          <div class="c-rail-block c-rail-warn">
            <label>条件推荐预警</label>
            <div>存在 1 个未补全低价竞争方案（香港自助中转），详见成本页。</div>
          </div>
        </aside>
        <div class="c-main">
          <h1 class="c-title">{esc(trip['title'])}</h1>
          <div class="c-subtitle">开口程路线：上海 PVG → 苏黎世 ZRH → 科莫湖 Bellagio → 米兰 MXP → 上海 PVG</div>
          <div class="c-reco-banner">
            <div><label>主推方案（条件推荐 · 85.6 分）</label><strong>{esc(reco['name'])}</strong></div>
            <div class="c-reco-amt"><label>估算总额</label><strong>{fmt_money_cny(reco['total'])}</strong><span>{esc(fmt_orig_totals(reco['original_currency_totals']))}</span></div>
          </div>
          <ul class="lead-list">
            {''.join(f'<li>{esc(r)}</li>' for r in cc['recommendation_summary']['reasons_zh'])}
          </ul>
          <h2 class="section-title">日程骨架</h2>
          <table class="compact-table">
            <thead><tr><th style="width:16%">日程</th><th style="width:44%">核心地区（双语）</th><th style="width:40%">晚间住宿状态</th></tr></thead>
            <tbody>{sched_rows}</tbody>
          </table>
          <p class="source-note">行前合规与实用核对清单置于第 4 段「住宿总览」之后、第 5 段「风险与来源索引」之前，顺应「看行程 → 核预订 → 出发前打包核对」阅读习惯。</p>
        </div>
      </div>
        """,
        "overview",
    ))

    # --- Page 2: Master-Detail Cost Ledger (Winner Full Audit + Runner-up Deltas) ---
    # Visual horizontal bar strip across applicable options
    max_cost = max(Decimal(o["total"]) for o in applicable)
    rank_bars = []
    for o in applicable:
        pct = float(Decimal(o["total"]) / max_cost * 100)
        sc = o["scores"]
        st_lbl, st_cls = STATUS_LABELS[o["status"]]
        score_txt = f"{sc['total']:.1f}分" if sc else "待补全"
        rank_bars.append(
            f"<div class='c-bar-row'>"
            f"<div class='c-bar-label'><strong>{esc(o['name'])}</strong> <span class='st-pill {st_cls}'>{st_lbl}</span></div>"
            f"<div class='c-bar-track'><div class='c-bar-fill {'is-reco' if o['option_id']==reco['option_id'] else ('is-bc' if o.get('is_blocked_contender') else '')}' style='width:{pct:.1f}%'></div></div>"
            f"<div class='c-bar-val'><b>{('≥ ' if o['status']=='incomplete' else '')}{fmt_money_cny(o['total'])}</b> · {fmt_min(o['metrics']['door_to_door_min'])} · {score_txt}</div>"
            f"</div>"
        )
    # Master ledger for Winner
    ledger_rows = []
    for k, cny_val in reco["components"].items():
        raw_list = reco["components_raw"][k]
        orig_disp = " + ".join(f"{cur} {Decimal(amt):,.2f}" for amt, cur in raw_list)
        rates_disp = " / ".join(sorted({f"{cur}×{FX[cur]}" for _, cur in raw_list if cur != "CNY"})) or "原币 CNY"
        ledger_rows.append(
            f"<tr><td>{esc(COMPONENT_LABELS[k])}</td><td class='num'>{esc(orig_disp)}</td><td class='num muted'>{esc(rates_disp)}</td><td class='num'><strong>{fmt_money_cny(cny_val)}</strong></td></tr>"
        )
    # Right rail: Runner-up deltas vs winner
    reco_tot = Decimal(reco["total"])
    reco_min = reco["metrics"]["door_to_door_min"]
    delta_cards = []
    for o in applicable:
        if o["option_id"] == reco["option_id"]:
            continue
        diff_cny = Decimal(o["total"]) - reco_tot
        diff_min = o["metrics"]["door_to_door_min"] - reco_min
        sign_cny = "+" if diff_cny > 0 else ""
        sign_min = "+" if diff_min > 0 else ""
        st_lbl, st_cls = STATUS_LABELS[o["status"]]
        extra = (
            f"<div class='warn-text' style='font-size:7.6pt;margin-top:1mm'>缺项：{esc('；'.join(o['missing_required']))}</div>"
            if o["missing_required"]
            else (f"<div class='muted' style='font-size:7.6pt;margin-top:1mm'>区间：{fmt_money_cny(o['total_range']['min'])}–{fmt_money_cny(o['total_range']['max'])}</div>" if o.get("total_range") else "")
        )
        delta_cards.append(
            f"<div class='c-delta-card'>"
            f"<div class='c-delta-head'><strong>{esc(o['name'])}</strong> <span class='st-pill {st_cls}'>{st_lbl}</span></div>"
            f"<div class='c-delta-nums'>"
            f"<span>费用差：<b>{sign_cny}¥{diff_cny:,.0f}</b></span>"
            f"<span>耗时差：<b>{sign_min}{fmt_min(abs(diff_min))}</b></span>"
            f"</div>"
            f"<div class='c-delta-sub'>中转 {o['metrics']['transfer_count']} 次 · 疲劳 {FATIGUE_LABELS[o['metrics']['driving_fatigue']]}</div>"
            f"{extra}"
            f"</div>"
        )
    na_note = "；".join(f"{o['name']}（{o['not_applicable_reason']}）" for o in not_app)
    pages.append((
        "c-costs",
        f"""
      <h1 class="page-title">交通方案比选与主推多币种账本</h1>
      <div class="c-rank-box">
        <div class="c-box-title">全方案总成本与门到门耗时横评（均衡权重：成本40 / 耗时30 / 中转15 / 驾驶15）</div>
        {''.join(rank_bars)}
      </div>
      <div class="c-master-detail">
        <div class="c-md-main">
          <h2 class="section-title" style="margin-top:0">主推方案分项账本：{esc(reco['name'])}</h2>
          <table class="cost-table">
            <thead><tr><th style="width:30%">规范科目</th><th style="width:28%">原始报价</th><th style="width:20%">汇率</th><th style="width:22%">折算 CNY</th></tr></thead>
            <tbody>
              {''.join(ledger_rows)}
              <tr class="row-total"><td colspan="3"><strong>主推方案折算总额（先科目舍入后累加）</strong></td><td class="num"><strong>{fmt_money_cny(reco['total'])}</strong></td></tr>
            </tbody>
          </table>
          <p class="source-note">主推假设：{esc(' '.join(reco['assumptions']))}</p>
        </div>
        <div class="c-md-rail">
          <h2 class="section-title" style="margin-top:0">备选方案差额对比（相对主推）</h2>
          {''.join(delta_cards)}
          <div class="c-na-box"><strong>不适用方案：</strong>{esc(na_note)}</div>
        </div>
      </div>
        """,
        "costs",
    ))

    # --- Daily Pages: Asymmetric Left-Rail Day Card + Right Narrative Stream ---
    for d in bundle["daily_plans"]:
        bp = d["base_place"]
        lg = d["lodging"]
        fc = d["flight_card"]
        flight_callout = ""
        if fc:
            flight_callout = f"""
          <div class="c-flight-inline">
            <span class="c-fl-no">{esc(fc['service_no'])}</span>
            <strong>{esc(fc['from_code'])} {esc(fc['depart_time'])} ({esc(fc['depart_tz'])}) → {esc(fc['to_code'])} {esc(fc['arrive_time'])}{esc(fc['arrive_offset'])} ({esc(fc['arrive_tz'])})</strong>
            <div class="sub-local">{esc(fc['carrier'])} · {esc(fc['duration'])} · {esc(fc['baggage'])}</div>
          </div>"""

        tl_stream = "".join(
            f"<div class='c-tl-item'>"
            f"<div class='c-tl-time'><strong>{esc(t['time'])}</strong>"
            + (f"<span>{esc(t['tz_override'])}</span>" if t.get("tz_override") else "")
            + f"</div>"
            f"<div class='c-tl-body'><span class='kind-pill k-{esc(t['kind'])}'>{esc(t['kind_label'])}</span> {esc(t['activity'])}</div>"
            f"</div>"
            for t in d["timeline"]
        )
        food_rows = "".join(
            f"<tr><td><strong>{esc(f['name_zh'])}</strong></td><td>{esc(f['local_name'])}<div class='sub-local'>{esc(f['address'])}</div></td><td class='num'>{esc(f['price_hint'])}</td></tr>"
            for f in d["food_recommendations"]
        )
        pages.append((
            f"c-day-{d['day_index']}",
            f"""
      <div class="c-day-split">
        <aside class="c-day-rail">
          <div class="c-day-badge">DAY {d['day_index']}</div>
          <div class="c-day-date">{esc(d['date'])}</div>
          <div class="c-day-tz">{esc(d['timezone'])}<br>({esc(d['tz_short'])})</div>
          <div class="c-rail-card">
            <label>当日天气</label>
            <div>{esc(d['weather']['summary'])}</div>
          </div>
          <div class="c-rail-card">
            <label>住宿 · {esc(lg['type_label'])}</label>
            <div><strong>{esc(lg['name_zh'])}</strong></div>
            <div class="sub-local">{esc(lg['local_name'])}</div>
            <div class="sub-local">{esc(lg['address'])}</div>
          </div>
          <div class="c-rail-card">
            <label>交通 / 自驾</label>
            <div>{esc(d['driving']['summary'])}</div>
          </div>
          <div class="c-rail-card">
            <label>补能与还车</label>
            <div>{esc(d['energy']['conclusion'])}</div>
          </div>
        </aside>
        <div class="c-day-main">
          <h1 class="c-day-title">{esc(bp['name_zh'])} <span>{esc(bp['local_name'])}</span></h1>
          {flight_callout}
          <h2 class="section-title" style="margin-top:3mm">中文主线时间轴</h2>
          <div class="c-tl-list">{tl_stream}</div>
          <h2 class="section-title">美食双语对照</h2>
          <table class="compact-table">
            <thead><tr><th style="width:28%">中文名称</th><th style="width:52%">当地原文与地址（导航用）</th><th style="width:20%">参考人均</th></tr></thead>
            <tbody>{food_rows}</tbody>
          </table>
          <h2 class="section-title">备注</h2>
          <ul class="notes-list">{''.join(f'<li>{esc(n)}</li>' for n in d['notes'])}</ul>
        </div>
      </div>
            """,
            "daily",
        ))

    # --- Hotel Overview (Dual-Column Chinese vs Local Reference Table) ---
    h_rows = "".join(
        f"<tr>"
        f"<td><strong>{esc(h['city_zh'])} · {esc(h['name_zh'])}</strong><div class='sub-local'>{esc(h['check_in'])} 至 {esc(h['check_out'])}（{h['nights']}晚） · 评分 {esc(h['rating'])}</div></td>"
        f"<td><strong>{esc(h['local_name'])}</strong><div class='sub-local'>{esc(h['address'])}</div></td>"
        f"<td><strong>{esc(h['orig_rate'])}</strong>（≈ ¥{esc(h['cny_rate'])}）<div class='sub-local'>{esc(h['tax_note'])}</div><div class='sub-local'>停车：{esc(h['parking_note'])}</div></td>"
        f"</tr>"
        for h in bundle["hotels"]
    )
    pages.append((
        "c-hotels",
        f"""
      <h1 class="page-title">住宿总览（中 / 当地原名对照表）</h1>
      <p class="source-note">房晚对账：D1 机上过夜（0晚酒店）+ D2 贝拉焦（1晚）+ D3 米兰（1晚）+ D4 返程抵家（0晚）= 共 2 晚酒店。</p>
      <table class="compact-table">
        <thead><tr><th style="width:30%">中文名与入住日期</th><th style="width:37%">当地原文名与导航地址</th><th style="width:33%">价格、税费与停车说明</th></tr></thead>
        <tbody>{h_rows}</tbody>
      </table>
        """,
        "hotels",
    ))

    # --- Conditional Page 4.5: Actionable Pre-Departure Checklist (Between Hotels & Risks) ---
    ea_items = "".join(
        f"<li><strong>[ ] {esc(e['title'])}（{esc(e['passport_basis'])}）：</strong>{esc(e['policy_summary'])} <span class='mono muted'>[{esc(e['official_portal_url'])}]</span></li>"
        for e in tp["entry_advisories"]
    )
    da_cols = "".join(
        f"<div class='c-check-card'>"
        f"<div class='c-check-title'>{esc(da['jurisdiction_name'])} · {esc(da['traffic_side'])} · {esc(da['speed_unit'])}</div>"
        f"<div class='sub-local'>{esc(da['eligibility_label'])}</div>"
        f"<ul>{''.join(f'<li>[ ] {esc(doc)}</li>' for doc in da['required_documents'])}</ul>"
        f"<p><b>收费/限行：</b>{esc(da['toll_system']['summary'])} {esc(da['restricted_zones']['summary'])}</p>"
        f"<div class='mono sub-local'>{esc(da['official_portal_url'])}</div>"
        f"</div>"
        for da in tp["driving_advisories"]
    )
    pe = tp["practical_essentials"]
    pages.append((
        "c-checklist",
        f"""
      <h1 class="page-title">出发前跨境核对清单（Travel Prep · 酒店后条件页）</h1>
      <h2 class="section-title" style="margin-top:2mm">1. 签证与过境核对（Entry Advisories）</h2>
      <ul class="c-checklist">{ea_items}</ul>
      <h2 class="section-title">2. 境外自驾证件与法规核对（Driving Advisories）</h2>
      <div class="b-two-col">{da_cols}</div>
      <h2 class="section-title">3. 支付、通讯、电源与紧急备忘</h2>
      <table class="compact-table">
        <tbody>
          <tr><th style="width:18%">支付与货币</th><td>{esc(pe['payments'])}</td><th style="width:18%">通讯与流量</th><td>{esc(pe['connectivity'])}</td></tr>
          <tr><th>电源与插头</th><td>{esc(pe['power_and_plugs'])}</td><th>急救与习俗</th><td>{esc(pe['emergency_and_local_rules'])}</td></tr>
        </tbody>
      </table>
      <div class="alert-warn" style="margin-top:4mm">{esc(tp['disclaimer'])}</div>
        """,
        "travel-prep",
    ))

    # --- Risk Appendix ---
    risk_items = "".join(
        f"<li><span class='sev-{esc(r['severity'])}'>{esc(r['severity'].upper())}</span> <strong>{esc(r['title'])}：</strong>{esc(r['details'])}</li>"
        for r in bundle["risks"]
    )
    pages.append((
        "c-risks",
        f"""
      <h1 class="page-title">风险与未采纳方案</h1>
      <ul class="notes-list">{risk_items}</ul>
        """,
        "appendix",
    ))

    pages.extend(render_source_pages(bundle, "", "c"))

    meta = {
        "key": "C",
        "name": "双栏旅行手账 · 核对清单",
        "summary": "双栏主副布局；成本页用主推完整多币种账本+备选差额对比；中/原文分栏对照；酒店后插可勾选出发前核对清单",
        "pages": len(pages),
        "structure": "1 双栏总览 → 2 主推账本+差额 → 3 双栏每日(4页) → 4 双语酒店表 → ★ 出发前核对清单 → 5 风险 + 来源(2页)",
    }
    return pages, meta


# ===========================================================================
# FINAL HYBRID (C 主体 + B 2×2 成本看板 + 条件账本 + 紧凑登机牌 + 纯国内条件精简)
# ===========================================================================

def build_sample_domestic_bundle() -> dict[str, Any]:
    """Pure Mainland China sample verifying Q3 conditional simplification (5-section backbone)."""
    o1_comp = {
        "tickets": "660.00",
        "hotels": "420.00",
        "rental": "260.00",
        "driving_energy": "48.00",
        "tolls": "42.50",
        "meals": "720.00",
    }
    o2_comp = {
        "tickets": "660.00",
        "hotels": "420.00",
        "local_transit": "240.00",
        "meals": "720.00",
    }
    o3_comp = {
        "hotels": "420.00",
        "driving_energy": "528.00",
        "tolls": "440.00",
        "parking": "80.00",
        "meals": "720.00",
    }
    return {
        "schema_version": "trip_bundle.v2",
        "trip": {
            "title": "广州 → 桂林 / 阳朔 2日周末行程（纯大陆精简校验样本）",
            "origin": {"name_zh": "广州", "jurisdiction": "CN", "timezone": "Asia/Shanghai"},
            "destinations": [{"name_zh": "桂林", "jurisdiction": "CN", "timezone": "Asia/Shanghai"}],
            "destination": "桂林 / 阳朔",
            "start_date": "2026-10-01",
            "end_date": "2026-10-02",
            "days": 2,
            "travelers": 2,
            "rooms": 1,
            "currency": "CNY",
            "travel_regions": ["mainland_china"],
            "border_crossings": [],
            "preferences": {"priority": "balanced", "budget_tier": "comfort"},
        },
        "daily_plan_option_id": "hsr_rental",
        "cost_comparison": {
            "schema_version": "cost_comparison.v2",
            "settlement_currency": "CNY",
            "priority_profile": "balanced",
            "weights": {"cost": 40, "duration": 30, "transfers": 15, "driving_comfort": 15},
            "recommendation_status": "recommended",
            "recommended_option_id": "hsr_rental",
            "recommendation_summary": {
                "headline_zh": "推荐「高铁 + 桂林落地租车」（综合分 91.2，估算总额 ¥2,150.50）；兼顾高铁效率与阳朔景区自由度。",
                "reasons_zh": [
                    "较全程自驾往返节省约 4h 30m 干线驾驶并显著降低长途高速疲劳（峰值单日仅 85 km）。",
                    "较全程高铁仅多 ¥110.50，即可在阳朔喀斯特景区随停随拍，免去多次打车排队。",
                ],
            },
            "blocked_contenders": [],
            "fx_rates_used": [],
            "options": [
                {
                    "option_id": "hsr_rental",
                    "name": "高铁 + 桂林落地租车",
                    "template": "hsr_rental",
                    "applicability": "applicable",
                    "status": "complete",
                    "total": "2150.50",
                    "total_range": None,
                    "components": o1_comp,
                    "components_raw": {k: [(v, "CNY")] for k, v in o1_comp.items()},
                    "original_currency_totals": {"CNY": "2150.50"},
                    "metrics": {"door_to_door_min": 467, "transfer_count": 1, "self_transfer_count": 0, "total_driving_km": 85, "driving_fatigue": "low"},
                    "scores": {"total": 91.2, "badges": ["综合推荐", "景区灵活"]},
                    "missing_required": [],
                    "assumptions": ["高铁二等座按 12306 实查价计；阳朔段高速费按 0.5 CNY/km 估算。"],
                },
                {
                    "option_id": "hsr",
                    "name": "全程高铁 + 市内打车",
                    "template": "hsr",
                    "applicability": "applicable",
                    "status": "complete",
                    "total": "2040.00",
                    "total_range": None,
                    "components": o2_comp,
                    "components_raw": {k: [(v, "CNY")] for k, v in o2_comp.items()},
                    "original_currency_totals": {"CNY": "2040.00"},
                    "metrics": {"door_to_door_min": 422, "transfer_count": 0, "self_transfer_count": 0, "total_driving_km": 0, "driving_fatigue": "none"},
                    "scores": {"total": 90.4, "badges": ["最低总价", "免驾车"]},
                    "missing_required": [],
                    "assumptions": ["市内及景区接驳按 120 CNY/天估算。"],
                },
                {
                    "option_id": "self_drive",
                    "name": "广州全程自有车自驾",
                    "template": "self_drive",
                    "applicability": "applicable",
                    "status": "complete",
                    "total": "2188.00",
                    "total_range": None,
                    "components": o3_comp,
                    "components_raw": {k: [(v, "CNY")] for k, v in o3_comp.items()},
                    "original_currency_totals": {"CNY": "2188.00"},
                    "metrics": {"door_to_door_min": 720, "transfer_count": 0, "self_transfer_count": 0, "total_driving_km": 940, "driving_fatigue": "high"},
                    "scores": {"total": 75.8, "badges": ["门到门直达"]},
                    "missing_required": [],
                    "assumptions": ["油耗按 7.2 L/100km、油价 7.8 CNY/L、停车 40 CNY/天估算。"],
                },
            ],
        },
        "travel_prep": None,
        "daily_plans": [
            {
                "day_index": 1,
                "date": "2026-10-01",
                "timezone": "Asia/Shanghai",
                "tz_short": "UTC+8",
                "base_place": {"name_zh": "广州 → 桂林市区", "local_name": ""},
                "weather": {"coverage_status": "exact", "summary": "多云，23–30°C（高德实查）"},
                "flight_card": None,
                "driving": {"summary": "高铁 G2906（广州南 08:00 → 桂林北 10:52，2h 52m），当日市区步行/打车。"},
                "lodging": {"type": "hotel", "type_label": "酒店入住", "name_zh": "桂林漓江岸景酒店", "local_name": "", "address": "桂林市秀峰区两江四湖核心区"},
                "energy": {"conclusion": "当日无自驾段，次日桂林北站取车。"},
                "timeline": [
                    {"time": "07:20-08:00", "kind": "buffer", "kind_label": "候车", "activity": "抵达广州南站完成实名核验与安检候车（满足国内铁路 30 min 推荐缓冲）。"},
                    {"time": "08:00-10:52", "kind": "transport", "kind_label": "高铁", "activity": "搭乘 G2906 二等座前往桂林北站（172 分钟）。"},
                    {"time": "14:00-17:30", "kind": "sightseeing", "kind_label": "游览", "activity": "象鼻山公园与东西巷步行游览，傍晚漫步两江四湖夜景。"},
                ],
                "food_recommendations": [
                    {"name_zh": "崇善米粉（中心店）", "local_name": "", "category": "桂林米粉", "address": "桂林市秀峰区依仁路附近", "reason": "本地口碑老字号，距酒店步行可达。", "price_hint": "¥15–30 / 人"},
                    {"name_zh": "漓江岸啤酒鱼小馆", "local_name": "", "category": "桂北家常菜", "address": "两江四湖步行区", "reason": "适合抵达当晚就近品尝招牌漓江啤酒鱼。", "price_hint": "¥70–120 / 人"},
                ],
                "notes": ["国庆假期客流偏大，建议提前 40 分钟到达广州南站安检。"],
            },
            {
                "day_index": 2,
                "date": "2026-10-02",
                "timezone": "Asia/Shanghai",
                "tz_short": "UTC+8",
                "base_place": {"name_zh": "桂林 → 阳朔 → 返程抵广州", "local_name": ""},
                "weather": {"coverage_status": "exact", "summary": "局部阵雨，22–29°C（高德实查）"},
                "flight_card": None,
                "driving": {"summary": "桂林北租车往返阳朔遇龙河，单程 85 km / 95 min，下午还车后乘 G2961 返穗。"},
                "lodging": {"type": "return_home", "type_label": "返程抵家", "name_zh": "高铁 G2961 晚间返抵广州南站", "local_name": "", "address": "无过夜住宿"},
                "energy": {"conclusion": "当日用车 85 km，无需途中补能，还车前按油表补满即可。"},
                "timeline": [
                    {"time": "08:30-10:15", "kind": "transport", "kind_label": "自驾", "activity": "桂林市区取租车驾车前往阳朔遇龙河景区（85 km / 95 分钟）。"},
                    {"time": "10:30-14:30", "kind": "sightseeing", "kind_label": "游览", "activity": "遇龙河竹筏/十里画廊沿线骑行与观景台打卡。"},
                    {"time": "17:00-19:50", "kind": "transport", "kind_label": "高铁", "activity": "桂林北站还车后搭乘 G2961 返程，19:50 抵达广州南站。"},
                ],
                "food_recommendations": [
                    {"name_zh": "阳朔西街啤酒鱼", "local_name": "", "category": "地方特色菜", "address": "阳朔西街商圈", "reason": "顺路午饭安排，上菜快便于赶下午返程。", "price_hint": "¥90–160 / 人"},
                    {"name_zh": "恭城油茶与田螺酿", "local_name": "", "category": "桂北小吃", "address": "阳朔县城中心", "reason": "返程前高性价比地道风味加餐。", "price_hint": "¥25–60 / 人"},
                ],
                "notes": ["阵雨可能影响遇龙河竹筏开放，保留银子岩溶洞室内备选。"],
            },
        ],
        "hotels": [
            {
                "id": "hotel-gl-001",
                "city_zh": "桂林",
                "city_local": "",
                "name_zh": "桂林漓江岸景酒店",
                "local_name": "",
                "address": "桂林市秀峰区两江四湖核心区",
                "check_in": "2026-10-01",
                "check_out": "2026-10-02",
                "nights": 1,
                "orig_rate": "¥420.00",
                "cny_rate": "420.00",
                "rating": "4.6",
                "parking_note": "酒店自有地面免费停车位（含次日临时停靠）",
                "tax_note": "含税价",
            }
        ],
        "risks": [
            {"code": "self_drive_fatigue", "severity": "medium", "title": "全程自驾长途疲劳风险", "details": "广州至桂林单程 470 km（约 6 小时），节假日广贺高速易缓行。"},
            {"code": "hsr_local_mobility", "severity": "low", "title": "全程高铁景区接驳依赖打车", "details": "阳朔十里画廊与遇龙河分散，未租车时节假日网约车等待时间较长。"},
        ],
        "sources": [
            {"id": "src-12306-gz-gl", "provider": "12306 MCP", "label": "G2906 / G2961 广州南↔桂林北", "retrieved_at": "2026-08-04T12:15+08:00", "details": "172/170 min，二等座 ¥165/人"},
            {"id": "src-amap-gl-ys", "provider": "Amap MCP", "label": "桂林→阳朔自驾路线与高德天气", "retrieved_at": "2026-08-04T12:05+08:00", "details": "85 km, 95 min；多云 23–30°C"},
            {"id": "src-tripcom-gl-hotel", "provider": "Trip.com snapshot", "label": "桂林漓江岸景酒店快照", "retrieved_at": "2026-08-04T12:25+08:00", "details": "¥420/晚，评分 4.6"},
        ],
    }


def render_variant_final(bundle: dict[str, Any]) -> tuple[list[tuple[str, str, str]], dict[str, Any]]:
    """Final agreed hybrid layout: C editorial dual-column backbone + B 2x2 cost cards + Q1-Q4 rules."""
    trip = bundle["trip"]
    cc = bundle["cost_comparison"]
    applicable = [o for o in cc["options"] if o["applicability"] == "applicable"]
    not_app = [o for o in cc["options"] if o["applicability"] != "applicable"]
    reco = next(o for o in applicable if o["option_id"] == cc["recommended_option_id"])
    tp = bundle.get("travel_prep")
    is_overseas = "overseas" in (trip.get("travel_regions") or [])
    has_fx = bool(cc.get("fx_rates_used"))
    multi_tz = len({d.get("timezone") for d in bundle["daily_plans"] if d.get("timezone")}) > 1 or is_overseas

    pages: list[tuple[str, str, str]] = []

    # --- Page 1: C Dual-Column Overview (with Q3 domestic conditional simplification) ---
    sched_rows = []
    for d in bundle["daily_plans"]:
        bp = d["base_place"]
        local_line = f"<div class='sub-local'>{esc(bp['local_name'])}</div>" if bp.get("local_name") else ""
        tz_line = f"<div class='sub-local'>{esc(d['tz_short'])}</div>" if multi_tz else ""
        sched_rows.append(
            f"<tr><td><strong>D{d['day_index']}</strong><div class='sub-local'>{esc(d['date'][5:])}</div>{tz_line}</td>"
            f"<td><strong>{esc(bp['name_zh'])}</strong>{local_line}</td>"
            f"<td><span class='pill-muted'>{esc(d['lodging']['type_label'])}</span> {esc(d['lodging']['name_zh'])}</td></tr>"
        )

    rail_extra = ""
    if is_overseas:
        fx_brief = " · ".join(f"{f['base']} {f['rate']}" for f in cc["fx_rates_used"])
        rail_extra += f"""
          <div class="c-rail-block">
            <label>区域与时差</label>
            <div class="c-rail-val">大陆 + 境外跨境</div>
            <div class="c-rail-sub">UTC+8 → UTC+2（-6h）</div>
          </div>
          <div class="c-rail-block">
            <label>结算币与参考汇率</label>
            <div class="c-rail-val">{esc(cc['settlement_currency'])}（人民币）</div>
            <div class="c-rail-sub">{esc(fx_brief)}</div>
          </div>
          <div class="c-rail-block">
            <label>跨境必备标签</label>
            <div class="c-rail-tags">
              <span>申根签证</span><span>驾照认证译本</span><span>瑞士高速贴</span><span>米兰 ZTL 规避</span>
            </div>
          </div>"""
    else:
        rail_extra += """
          <div class="c-rail-block">
            <label>行程区域与币种</label>
            <div class="c-rail-val">中国大陆 · CNY</div>
            <div class="c-rail-sub">纯国内 5 段标准模板</div>
          </div>"""

    w = cc["weights"]
    rail_extra += f"""
          <div class="c-rail-block">
            <label>推荐偏好（{esc(cc['priority_profile'])}）</label>
            <div class="c-rail-sub">成本 {w['cost']} / 耗时 {w['duration']}<br>中转 {w['transfers']} / 驾驶 {w['driving_comfort']}</div>
          </div>"""

    if cc.get("blocked_contenders"):
        rail_extra += f"""
          <div class="c-rail-block c-rail-warn">
            <label>条件推荐预警</label>
            <div>存在 {len(cc['blocked_contenders'])} 个未补全低价竞争方案（{esc(cc['blocked_contenders'][0]['name'][:10])}…），详见成本看板。</div>
          </div>"""

    orig_span = f"<span>{esc(fmt_orig_totals(reco['original_currency_totals']))}</span>" if has_fx else "<span>人民币单一币种结算</span>"
    reco_tag = "条件推荐" if cc["recommendation_status"] == "conditional" else "综合推荐"
    nights_cnt = max(0, trip["days"] - 1)
    toc_note = (
        "页序：总览 → 2×2 成本看板（+ 主推多币种账本）→ 双栏每日计划 → 双语住宿总览 → 出发前跨境核对清单（条件页）→ 风险与来源索引。"
        if is_overseas
        else "页序（标准 5 段）：总览 → 2×2 成本看板 → 双栏每日计划 → 住宿总览 → 风险与来源索引（纯国内行程不插境外页）。"
    )
    pages.append((
        "f-overview",
        f"""
      <div class="c-split-overview">
        <aside class="c-rail">
          <div class="c-rail-brand">TRAVEL MASTER v2</div>
          <div class="c-rail-block">
            <label>行程周期</label>
            <div class="c-rail-big">{trip['days']} 天 {nights_cnt} 晚</div>
            <div class="c-rail-sub">{esc(trip['start_date'])} 至 {esc(trip['end_date'][5:])}</div>
          </div>
          <div class="c-rail-block">
            <label>同行与房间</label>
            <div class="c-rail-val">{trip['travelers']} 人 · {trip['rooms']} 间房</div>
          </div>
          {rail_extra}
        </aside>
        <div class="c-main">
          <h1 class="c-title">{esc(trip['title'])}</h1>
          <div class="c-subtitle">{esc(trip['origin']['name_zh'])} → {esc(trip['destination'])} | {esc(trip['start_date'])} 至 {esc(trip['end_date'])}</div>
          <div class="c-reco-banner">
            <div><label>主推方案（{reco_tag} · {reco['scores']['total']:.1f} 分）</label><strong>{esc(reco['name'])}</strong></div>
            <div class="c-reco-amt"><label>估算总额</label><strong>{fmt_money_cny(reco['total'])}</strong>{orig_span}</div>
          </div>
          <ul class="lead-list">
            {''.join(f'<li>{esc(r)}</li>' for r in cc['recommendation_summary']['reasons_zh'])}
          </ul>
          <h2 class="section-title">日程骨架</h2>
          <table class="compact-table">
            <thead><tr><th style="width:18%">日程</th><th style="width:42%">{'核心地区（双语）' if is_overseas else '当日地区'}</th><th style="width:40%">晚间住宿状态</th></tr></thead>
            <tbody>{''.join(sched_rows)}</tbody>
          </table>
          <p class="source-note">{esc(toc_note)}</p>
        </div>
      </div>
        """,
        "overview",
    ))

    # --- Page 2: B 2×2 Option Comparison Cards (paginated <= 4 cards/page) ---
    card_chunks = [applicable[i : i + 4] for i in range(0, len(applicable), 4)]
    for c_idx, chunk in enumerate(card_chunks, start=1):
        cards_html = []
        for o in chunk:
            st_lbl, st_cls = STATUS_LABELS[o["status"]]
            m = o["metrics"]
            sc = o["scores"]
            is_reco = o["option_id"] == cc["recommended_option_id"]
            is_bc = o.get("is_blocked_contender", False)
            cls = "b-opt-card is-reco" if is_reco else ("b-opt-card is-bc" if is_bc else "b-opt-card")
            badges = "".join(f"<span class='tag-mini'>{esc(b)}</span>" for b in (sc["badges"] if sc else ["Blocked Contender"]))
            sorted_comp = sorted(o["components"].items(), key=lambda kv: Decimal(kv[1]), reverse=True)
            top_items = sorted_comp[:6]
            rest = sorted_comp[6:]
            comp_lines = "".join(
                f"<div class='b-kv'><span>{esc(COMPONENT_LABELS[k])}</span><b>{fmt_money_cny(v)}</b></div>"
                for k, v in top_items
            )
            if rest:
                rest_sum = sum(Decimal(v) for _, v in rest)
                comp_lines += f"<div class='b-kv muted'><span>其余 {len(rest)} 项（详见下页主推账本）</span><b>¥{rest_sum:,.2f}</b></div>"
            price_line = f"{fmt_money_cny(o['total'])}" if o["status"] != "incomplete" else f"≥ {fmt_money_cny(o['total'])}"
            if o.get("total_range"):
                sub_price = f"估算区间 {fmt_money_cny(o['total_range']['min'])}–{fmt_money_cny(o['total_range']['max'])}"
            elif o["status"] == "incomplete":
                sub_price = "仅已知下界（含缺失必选费用）"
            elif has_fx:
                sub_price = fmt_orig_totals(o["original_currency_totals"])
            else:
                sub_price = "人民币单币种全项估算"
            score_bar = (
                f"<div class='b-score-bar'><div style='width:{sc['total']}%'></div></div><span class='b-score-num'>{sc['total']:.1f}分</span>"
                if sc
                else "<span class='warn-text' style='font-size:8pt;font-weight:600'>不参与正式评分</span>"
            )
            miss_html = (
                f"<div class='b-card-warn'><b>缺项：</b>{esc('；'.join(o['missing_required']))}</div>"
                if o["missing_required"]
                else (f"<div class='b-card-note'>{esc(o['assumptions'][0])}</div>" if o["assumptions"] else "")
            )
            cards_html.append(
                f"<div class='{cls}'>"
                f"<div class='b-card-top'>"
                f"  <div><span class='st-pill {st_cls}'>{st_lbl}</span> {badges}</div>"
                f"  <div class='b-card-score'>{score_bar}</div>"
                f"</div>"
                f"<div class='b-card-title'>{esc(o['name'])}</div>"
                f"<div class='b-card-price'>{price_line}<span>{esc(sub_price)}</span></div>"
                f"<div class='b-card-metrics'>"
                f"  <div><label>门到门</label><b>{fmt_min(m['door_to_door_min'])}</b></div>"
                f"  <div><label>中转</label><b>{m['transfer_count']}次{'(含自助)' if m['self_transfer_count'] else ''}</b></div>"
                f"  <div><label>驾驶疲劳</label><b>{FATIGUE_LABELS[m['driving_fatigue']]}</b></div>"
                f"</div>"
                f"<div class='b-card-comps'>{comp_lines}</div>"
                f"{miss_html}"
                f"</div>"
            )
        na_block = ""
        if not_app and c_idx == len(card_chunks):
            na_strip = "；".join(f"「{o['name']}」({o['not_applicable_reason']})" for o in not_app)
            na_block = f"<div class='b-na-strip'><strong>已淘汰方案（not_applicable）：</strong>{esc(na_strip)}</div>"
        fx_note = (
            "汇率快照（2026-04-28 Frankfurter v2）："
            + "，".join(f"1 {f['base']} = {f['rate']} {f['quote']}" for f in cc["fx_rates_used"])
            + "（零隐性汇差，先科目舍入后累加；主推方案完整 13 科目多币种账本见下一页）。"
            if has_fx
            else "单币种 CNY 确定性计价（全部非零科目已完整展示于上方卡片，无需追加分项账本页）。"
        )
        suffix = f" ({c_idx}/{len(card_chunks)})" if len(card_chunks) > 1 else ""
        pages.append((
            f"f-costs-{c_idx}",
            f"""
      <h1 class="page-title">交通与成本对比看板{suffix}</h1>
      <div class="alert-info">
        <strong>核心结论：</strong>{esc(cc['recommendation_summary']['headline_zh'])}
      </div>
      <div class="b-card-grid">{''.join(cards_html)}</div>
      {na_block}
      <p class="source-note">{esc(fx_note)}</p>
            """,
            "costs",
        ))

    # --- Conditional Page 2b (Q1): Full Multi-Currency Audit Ledger ONLY when multi-currency or >6 components ---
    need_ledger = has_fx or len(reco["components"]) > 6
    if need_ledger:
        ledger_rows = []
        for k, cny_val in reco["components"].items():
            raw_list = reco["components_raw"][k]
            orig_disp = " + ".join(f"{cur} {Decimal(amt):,.2f}" for amt, cur in raw_list)
            rates_disp = " / ".join(sorted({f"{cur}×{FX[cur]}" for _, cur in raw_list if cur != "CNY"})) or "原币 CNY"
            ledger_rows.append(
                f"<tr><td><strong>{esc(COMPONENT_LABELS[k])}</strong></td>"
                f"<td class='num'>{esc(orig_disp)}</td>"
                f"<td class='num muted'>{esc(rates_disp)}</td>"
                f"<td class='num'><strong>{fmt_money_cny(cny_val)}</strong></td></tr>"
            )
        reco_tot = Decimal(reco["total"])
        reco_min = reco["metrics"]["door_to_door_min"]
        delta_rows = []
        for o in applicable:
            if o["option_id"] == reco["option_id"]:
                continue
            diff_cny = Decimal(o["total"]) - reco_tot
            diff_min = o["metrics"]["door_to_door_min"] - reco_min
            sign_cny = "+" if diff_cny > 0 else ""
            sign_min = "+" if diff_min > 0 else ""
            st_lbl, st_cls = STATUS_LABELS[o["status"]]
            note = (
                f"缺项：{'；'.join(o['missing_required'])}"
                if o["missing_required"]
                else (f"区间 {fmt_money_cny(o['total_range']['min'])}–{fmt_money_cny(o['total_range']['max'])}" if o.get("total_range") else (o["assumptions"][0] if o["assumptions"] else "—"))
            )
            delta_rows.append(
                f"<tr><td><strong>{esc(o['name'])}</strong> <span class='st-pill {st_cls}'>{st_lbl}</span></td>"
                f"<td class='num'>{sign_cny}¥{diff_cny:,.2f}</td>"
                f"<td class='num'>{sign_min}{fmt_min(abs(diff_min))}</td>"
                f"<td>{esc(note)}</td></tr>"
            )
        pages.append((
            "f-costs-ledger",
            f"""
      <h1 class="page-title">主推方案多币种分项账本（条件审计页）</h1>
      <p class="source-note">本页仅在涉多币种折算或主推方案非零科目超过 6 项时自动展开，确保每笔外币报价与参考汇率均可逐项审计且分项之和严格等于总额。</p>
      <h2 class="section-title" style="margin-top:2mm">1. 主推方案逐项折算：{esc(reco['name'])}</h2>
      <table class="cost-table">
        <thead><tr><th style="width:28%">规范成本科目（13 科目体系）</th><th style="width:30%">原始币种报价</th><th style="width:20%">FX Snapshot 汇率</th><th style="width:22%">折算结算币（CNY）</th></tr></thead>
        <tbody>
          {''.join(ledger_rows)}
          <tr class="row-total"><td><strong>主推方案合计（先科目舍入后累加）</strong></td><td class="num"><strong>{esc(fmt_orig_totals(reco['original_currency_totals']))}</strong></td><td class="num muted">零隐性汇差</td><td class="num"><strong>{fmt_money_cny(reco['total'])}</strong></td></tr>
        </tbody>
      </table>
      <h2 class="section-title">2. 备选方案相对主推差额与缺项备忘</h2>
      <table class="cost-table">
        <thead><tr><th style="width:30%">备选方案</th><th style="width:14%">费用差额</th><th style="width:13%">耗时差额</th><th style="width:43%">区间 / 缺项 / 关键假设</th></tr></thead>
        <tbody>{''.join(delta_rows)}</tbody>
      </table>
      <h2 class="section-title">3. 主推方案估算假设</h2>
      <ul class="notes-list">{''.join(f'<li>{esc(a)}</li>' for a in reco['assumptions'])}</ul>
            """,
            "costs",
        ))

    # --- Daily Pages: C Dual-Column + Q2 Compact Boarding-Pass Flight Card + Q3 Domestic Simplification ---
    for d in bundle["daily_plans"]:
        bp = d["base_place"]
        lg = d["lodging"]
        fc = d.get("flight_card")
        flight_html = ""
        if fc:
            flight_html = f"""
          <div class="f-boarding">
            <div class="f-bp-end">
              <div class="f-bp-code">{esc(fc['from_code'])} <span>{esc(fc['depart_time'])}</span> <em>{esc(fc['depart_tz'])}</em></div>
              <div class="f-bp-name">{esc(fc['from_zh'])} · {esc(fc['from_local'])}</div>
            </div>
            <div class="f-bp-mid">
              <div class="f-bp-fno">{esc(fc['service_no'])} · {esc(fc['duration'])}</div>
              <div class="f-bp-line">───── ✈ ─────</div>
              <div class="f-bp-bag">{esc(fc['baggage'])}</div>
            </div>
            <div class="f-bp-end right">
              <div class="f-bp-code">{esc(fc['to_code'])} <span>{esc(fc['arrive_time'])}<b>{esc(fc['arrive_offset'])}</b></span> <em>{esc(fc['arrive_tz'])}</em></div>
              <div class="f-bp-name">{esc(fc['to_zh'])} · {esc(fc['to_local'])}</div>
            </div>
          </div>"""

        tl_stream = "".join(
            f"<div class='c-tl-item'>"
            f"<div class='c-tl-time'><strong>{esc(t['time'])}</strong>"
            + (f"<span>{esc(t['tz_override'])}</span>" if t.get("tz_override") else "")
            + f"</div>"
            f"<div class='c-tl-body'><span class='kind-pill k-{esc(t['kind'])}'>{esc(t['kind_label'])}</span> {esc(t['activity'])}</div>"
            f"</div>"
            for t in d["timeline"]
        )
        if is_overseas:
            food_head = '<thead><tr><th style="width:27%">中文名称</th><th style="width:53%">当地原文与地址（导航用）</th><th style="width:20%">参考人均</th></tr></thead>'
            food_rows = "".join(
                f"<tr><td><strong>{esc(f['name_zh'])}</strong></td><td>{esc(f['local_name'])}<div class='sub-local'>{esc(f['address'])}</div></td><td class='num'>{esc(f['price_hint'])}</td></tr>"
                for f in d["food_recommendations"]
            )
            food_title = "美食双语对照"
        else:
            food_head = '<thead><tr><th style="width:24%">名称</th><th style="width:24%">区域 / 地址</th><th style="width:34%">推荐理由</th><th style="width:18%">参考人均</th></tr></thead>'
            food_rows = "".join(
                f"<tr><td><strong>{esc(f['name_zh'])}</strong><div class='sub-local'>{esc(f['category'])}</div></td><td>{esc(f['address'])}</td><td>{esc(f['reason'])}</td><td class='num'>{esc(f['price_hint'])}</td></tr>"
                for f in d["food_recommendations"]
            )
            food_title = "美食推荐"

        tz_rail = f"<div class='c-day-tz'>{esc(d['timezone'])}<br>({esc(d['tz_short'])})</div>" if multi_tz else "<div class='c-day-tz'>中国大陆时间</div>"
        lg_local = f"<div class='sub-local'>{esc(lg['local_name'])}</div>" if lg.get("local_name") else ""
        bp_local = f"<span>{esc(bp['local_name'])}</span>" if bp.get("local_name") else ""

        pages.append((
            f"f-day-{d['day_index']}",
            f"""
      <div class="c-day-split">
        <aside class="c-day-rail">
          <div class="c-day-badge">DAY {d['day_index']}</div>
          <div class="c-day-date">{esc(d['date'])}</div>
          {tz_rail}
          <div class="c-rail-card">
            <label>当日天气</label>
            <div>{esc(d['weather']['summary'])}</div>
          </div>
          <div class="c-rail-card">
            <label>住宿 · {esc(lg['type_label'])}</label>
            <div><strong>{esc(lg['name_zh'])}</strong></div>
            {lg_local}
            <div class="sub-local">{esc(lg['address'])}</div>
          </div>
          <div class="c-rail-card">
            <label>交通 / 自驾</label>
            <div>{esc(d['driving']['summary'])}</div>
          </div>
          <div class="c-rail-card">
            <label>补能与还车</label>
            <div>{esc(d['energy']['conclusion'])}</div>
          </div>
        </aside>
        <div class="c-day-main">
          <h1 class="c-day-title">{esc(bp['name_zh'])} {bp_local}</h1>
          {flight_html}
          <h2 class="section-title" style="margin-top:2.5mm">{'中文主线时间轴' if is_overseas else '当日时间轴'}</h2>
          <div class="c-tl-list">{tl_stream}</div>
          <h2 class="section-title">{food_title}</h2>
          <table class="compact-table">
            {food_head}
            <tbody>{food_rows}</tbody>
          </table>
          <h2 class="section-title">备注</h2>
          <ul class="notes-list">{''.join(f'<li>{esc(n)}</li>' for n in d['notes'])}</ul>
        </div>
      </div>
            """,
            "daily",
        ))

    # --- Hotel Overview (Q3 bilingual when overseas, clean domestic when CN) ---
    if is_overseas:
        h_head = '<thead><tr><th style="width:30%">中文名与入住日期</th><th style="width:37%">当地原文名与导航地址</th><th style="width:33%">价格、税费与停车说明</th></tr></thead>'
        h_rows = "".join(
            f"<tr>"
            f"<td><strong>{esc(h['city_zh'])} · {esc(h['name_zh'])}</strong><div class='sub-local'>{esc(h['check_in'])} 至 {esc(h['check_out'])}（{h['nights']}晚） · 评分 {esc(h['rating'])}</div></td>"
            f"<td><strong>{esc(h['local_name'])}</strong><div class='sub-local'>{esc(h['address'])}</div></td>"
            f"<td><strong>{esc(h['orig_rate'])}</strong>（≈ ¥{esc(h['cny_rate'])}）<div class='sub-local'>{esc(h['tax_note'])}</div><div class='sub-local'>停车：{esc(h['parking_note'])}</div></td>"
            f"</tr>"
            for h in bundle["hotels"]
        )
        reconcile = "房晚对账：D1 机上过夜（0晚酒店）+ D2 贝拉焦（1晚）+ D3 米兰（1晚）+ D4 返程抵家（0晚）= 共 2 晚酒店。"
        h_title = "住宿总览（中 / 当地原名对照表）"
    else:
        h_head = '<thead><tr><th style="width:26%">城市与酒店</th><th style="width:34%">地址与停车依据</th><th style="width:22%">入住日期</th><th style="width:18%">每晚价格 / 评分</th></tr></thead>'
        h_rows = "".join(
            f"<tr>"
            f"<td><strong>{esc(h['city_zh'])} · {esc(h['name_zh'])}</strong></td>"
            f"<td>{esc(h['address'])}<div class='sub-local'>停车：{esc(h['parking_note'])}</div></td>"
            f"<td>{esc(h['check_in'])} 至 {esc(h['check_out'])}（{h['nights']}晚）</td>"
            f"<td class='num'><strong>{esc(h['orig_rate'])}</strong><div class='sub-local'>评分 {esc(h['rating'])} · {esc(h['tax_note'])}</div></td>"
            f"</tr>"
            for h in bundle["hotels"]
        )
        reconcile = "房晚对账：D1 桂林酒店（1晚）+ D2 返程抵家（0晚）= 共 1 晚酒店。"
        h_title = "住宿总览"
    pages.append((
        "f-hotels",
        f"""
      <h1 class="page-title">{h_title}</h1>
      <div class="b-lodging-reconcile">{esc(reconcile)}</div>
      <table class="compact-table">
        {h_head}
        <tbody>{h_rows}</tbody>
      </table>
      <h2 class="section-title">预订核对项</h2>
      <ul class="lead-list">
        <li>预订前按实际出行日期复核免费取消截止时间（注意酒店所在当地时区）与含税总价。</li>
        <li>核实酒店停车位归属、是否需提前报备车牌及限行区限制；新能源车另核充电条件。</li>
      </ul>
        """,
        "hotels",
    ))

    # --- Conditional Page 4.5: Actionable Pre-Departure Checklist (ONLY when travel_prep is present) ---
    if tp:
        ea_items = "".join(
            f"<li><strong>[ ] {esc(e['title'])}（{esc(e['passport_basis'])}）：</strong>{esc(e['policy_summary'])} <span class='mono muted'>[{esc(e['official_portal_url'])}]</span></li>"
            for e in tp["entry_advisories"]
        )
        da_cols = "".join(
            f"<div class='c-check-card'>"
            f"<div class='c-check-title'>{esc(da['jurisdiction_name'])} · {esc(da['traffic_side'])} · {esc(da['speed_unit'])}</div>"
            f"<div class='sub-local'>{esc(da['eligibility_label'])}</div>"
            f"<ul>{''.join(f'<li>[ ] {esc(doc)}</li>' for doc in da['required_documents'])}</ul>"
            f"<p><b>收费/限行：</b>{esc(da['toll_system']['summary'])} {esc(da['restricted_zones']['summary'])}</p>"
            f"<div class='mono sub-local'>{esc(da['official_portal_url'])}</div>"
            f"</div>"
            for da in tp["driving_advisories"]
        )
        pe = tp["practical_essentials"]
        pages.append((
            "f-checklist",
            f"""
      <h1 class="page-title">出发前跨境核对清单（Travel Prep · 条件页）</h1>
      <h2 class="section-title" style="margin-top:2mm">1. 签证与过境核对（Entry Advisories）</h2>
      <ul class="c-checklist">{ea_items}</ul>
      <h2 class="section-title">2. 境外自驾证件与法规核对（Driving Advisories）</h2>
      <div class="b-two-col">{da_cols}</div>
      <h2 class="section-title">3. 支付、通讯、电源与紧急备忘</h2>
      <table class="compact-table">
        <tbody>
          <tr><th style="width:18%">支付与货币</th><td>{esc(pe['payments'])}</td><th style="width:18%">通讯与流量</th><td>{esc(pe['connectivity'])}</td></tr>
          <tr><th>电源与插头</th><td>{esc(pe['power_and_plugs'])}</td><th>急救与习俗</th><td>{esc(pe['emergency_and_local_rules'])}</td></tr>
        </tbody>
      </table>
      <div class="alert-warn" style="margin-top:4mm">{esc(tp['disclaimer'])}</div>
            """,
            "travel-prep",
        ))

    # --- Risk Appendix ---
    risk_items = "".join(
        f"<div class='b-risk-row sev-border-{esc(r['severity'])}'>"
        f"<div class='b-risk-head'><span class='sev-{esc(r['severity'])}'>{esc(r['severity'].upper())}</span> <strong>{esc(r['title'])}</strong></div>"
        f"<p>{esc(r['details'])}</p>"
        f"</div>"
        for r in bundle["risks"]
    )
    pages.append((
        "f-risks",
        f"""
      <h1 class="page-title">风险与未采纳方案</h1>
      {risk_items}
        """,
        "appendix",
    ))

    pages.extend(render_source_pages(bundle, "", "f"))

    meta = {
        "key": "FINAL",
        "name": "融合定案版（C 主体 + B 成本看板）",
        "summary": "C 双栏手账骨干 + B 2×2 卡片成本看板 + 条件多币种审计账本 + 右栏紧凑登机牌 + 酒店后核对清单（纯国内自动回归 5 段）",
        "pages": len(pages),
        "structure": "1 双栏总览 → 2 卡片看板 (+2b 多币种账本) → 3 双栏每日(含紧凑登机牌) → 4 双语酒店 → ★ 核对清单 → 5 风险 + 来源",
    }
    return pages, meta


# ---------------------------------------------------------------------------
# CSS (Base v1 tokens + Variant A/B/C/FINAL layout rules + Floating Switcher)
# ---------------------------------------------------------------------------

PROTOTYPE_CSS = """
@page { size: A4; margin: 0; }
:root {
  --ink: #1a1a1a;
  --muted: #5a6a70;
  --faint: #eef2f2;
  --line: #a0b0b5;
  --line-soft: #d0dadc;
  --panel: #f0f3f3;
  --panel-strong: #e5ecee;
  --accent: #1a4d5c;
  --accent-dark: #143a47;
  --accent-soft: #e9f1f2;
  --warn: #a45b18;
  --warn-bg: #fdf5ec;
  --warn-border: #e5b787;
  --ok: #1f6b47;
  --ok-bg: #ebf6f0;
  --danger: #9f2d2d;
  --danger-bg: #fdf0f0;
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body {
  background: #fff;
  color: var(--ink);
  font-family: "Noto Sans CJK SC", "Noto Sans CJK TC", "Noto Sans CJK JP", "Noto Sans CJK KR", "Source Han Sans SC", "PingFang SC", sans-serif;
  font-size: 9.5pt;
  line-height: 1.38;
}
.page { break-after: page; }
.page-shell {
  width: 210mm;
  height: 297mm;
  padding: 12mm 13mm 11mm;
  position: relative;
  overflow: hidden;
  background: #fff;
}
.page-body { padding-bottom: 8mm; }
.page-footer {
  align-items: center;
  border-top: 0.3pt solid var(--line-soft);
  bottom: 6mm;
  color: var(--muted);
  display: flex;
  font-size: 7.8pt;
  justify-content: space-between;
  left: 13mm;
  position: absolute;
  right: 13mm;
}
.footer-title { max-width: 145mm; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.footer-page { white-space: nowrap; }

.cover-title { color: var(--accent-dark); font-size: 18pt; font-weight: 700; line-height: 1.25; margin: 2mm 0 2mm; text-align: center; }
.cover-meta { color: var(--muted); font-size: 9.5pt; margin: 0 0 4mm; text-align: center; }
.route-statement { color: var(--accent-dark); font-size: 12.5pt; font-weight: 600; margin: 0 0 4mm; }
.page-title { color: var(--accent-dark); font-size: 15.5pt; font-weight: 700; line-height: 1.22; margin: 0 0 3.5mm; }
.title-local { color: var(--muted); font-size: 10pt; font-weight: 400; margin-left: 2mm; }
.section-title { color: var(--accent); font-size: 11pt; font-weight: 700; margin: 4mm 0 2mm; }

.lead-list, .notes-list { list-style: none; margin: 0 0 3.5mm; padding: 0; }
.lead-list li, .notes-list li { margin: 0 0 1.4mm; padding-left: 3.2mm; position: relative; font-size: 8.8pt; }
.lead-list li::before, .notes-list li::before { color: var(--accent); content: "▪"; left: 0; position: absolute; font-size: 7pt; top: 0.5pt; }

.summary-grid { display: grid; gap: 2.5mm; grid-template-columns: repeat(4, 1fr); margin: 0 0 3.5mm; }
.summary-cell { border-top: 1.8pt solid var(--accent); padding: 1.6mm 0 0; }
.summary-label { color: var(--muted); font-size: 7.8pt; margin-bottom: 0.6mm; }
.summary-value { color: var(--ink); font-size: 10pt; font-weight: 700; }

table { border: 0.3pt solid var(--line); border-collapse: collapse; margin: 1.8mm 0 3.5mm; table-layout: fixed; width: 100%; }
th, td { border: 0.3pt solid var(--line); padding: 1.5mm 1.9mm; text-align: left; vertical-align: top; word-break: break-word; }
th { background: var(--accent); color: #fff; font-weight: 600; font-size: 8.2pt; }
tbody tr:nth-child(even) td { background: var(--panel); }
.compact-table td { font-size: 8.3pt; }
.cost-table th, .cost-table td, .source-table th, .source-table td { font-size: 7.8pt; padding: 1.3mm 1.5mm; }
.num { text-align: right; font-variant-numeric: tabular-nums; }
.mono { font-family: "SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace; font-size: 7.4pt; }
.muted, .source-note { color: var(--muted); }
.source-note { font-size: 8pt; margin: 1.5mm 0 2mm; }
.sub-local { color: var(--muted); font-size: 7.4pt; line-height: 1.28; margin-top: 0.5mm; }
.sub-cell { font-size: 7.4pt; }
.warn-text { color: var(--warn); }

.facts { border-top: 1.2pt solid var(--accent); margin: 0 0 3.5mm; }
.fact-row { border-bottom: 0.3pt solid var(--line-soft); display: grid; grid-template-columns: 23mm 1fr; padding: 1.2mm 0; font-size: 8.5pt; }
.fact-label { color: var(--accent); font-weight: 700; font-size: 8pt; }

.alert-warn { background: var(--warn-bg); border-left: 2.5pt solid var(--warn); color: #6e3b0d; font-size: 8.2pt; padding: 2mm 2.8mm; margin: 0 0 3.2mm; }
.alert-info { background: var(--accent-soft); border-left: 2.5pt solid var(--accent); color: var(--accent-dark); font-size: 8.4pt; padding: 2mm 2.8mm; margin: 0 0 3.2mm; }

.st-pill, .pill-muted, .tag-mini, .kind-pill {
  display: inline-block; border-radius: 2pt; font-size: 7pt; font-weight: 600; padding: 0.4mm 1.3mm; line-height: 1.2;
}
.st-complete { background: var(--ok-bg); color: var(--ok); }
.st-estimated { background: #eef3fb; color: #24518c; }
.st-incomplete { background: var(--warn-bg); color: var(--warn); }
.st-na { background: var(--panel-strong); color: var(--muted); }
.pill-muted { background: var(--panel-strong); color: var(--accent-dark); }
.tag-mini { background: var(--accent-soft); color: var(--accent); margin-right: 1mm; margin-top: 0.6mm; }
.row-reco td { background: #f2f8f9 !important; }
.row-total td { background: var(--panel-strong) !important; border-top: 1pt solid var(--accent); }

.sev-high { background: var(--danger-bg); color: var(--danger); font-weight: 700; font-size: 7pt; padding: 0.4mm 1.3mm; border-radius: 2pt; }
.sev-medium { background: var(--warn-bg); color: var(--warn); font-weight: 700; font-size: 7pt; padding: 0.4mm 1.3mm; border-radius: 2pt; }
.sev-low { background: var(--accent-soft); color: var(--accent); font-weight: 700; font-size: 7pt; padding: 0.4mm 1.3mm; border-radius: 2pt; }
.sev-info { background: var(--panel-strong); color: var(--muted); font-weight: 700; font-size: 7pt; padding: 0.4mm 1.3mm; border-radius: 2pt; }

.a-badge-bar { background: var(--accent-soft); color: var(--accent-dark); font-size: 7.8pt; font-weight: 600; padding: 1.2mm 2.5mm; text-align: center; margin-bottom: 2mm; }

/* ---- VARIANT B STYLES ---- */
.b-hero { background: linear-gradient(135deg, #143a47 0%, #1d596a 100%); color: #fff; padding: 5.5mm 6mm; border-radius: 2.5mm; margin-bottom: 3.8mm; }
.b-hero-kicker { font-size: 7.5pt; letter-spacing: 0.08em; opacity: 0.85; margin-bottom: 1.5mm; }
.b-hero-title { font-size: 17pt; margin: 0 0 2.5mm; line-height: 1.25; }
.b-hero-route { display: flex; flex-wrap: wrap; gap: 1.8mm; align-items: center; font-size: 9pt; margin-bottom: 4mm; }
.b-hero-route span { background: rgba(255,255,255,0.14); padding: 0.8mm 2mm; border-radius: 1.5mm; }
.b-hero-route i { font-style: normal; opacity: 0.7; }
.b-hero-kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 2.5mm; border-top: 0.4pt solid rgba(255,255,255,0.25); padding-top: 2.8mm; }
.b-hero-kpis label { display: block; font-size: 7.3pt; opacity: 0.8; }
.b-hero-kpis strong { font-size: 10.5pt; }
.b-pill-strip { display: flex; justify-content: space-between; background: var(--panel); border: 0.3pt solid var(--line-soft); padding: 1.8mm 3mm; font-size: 8pt; margin-bottom: 3mm; border-radius: 1.5mm; }
.b-day-list { display: flex; flex-direction: column; gap: 2.2mm; margin-bottom: 4mm; }
.b-day-strip { display: grid; grid-template-columns: 18mm 1fr 48mm; gap: 2.5mm; align-items: center; border: 0.4pt solid var(--line-soft); border-left: 2.5pt solid var(--accent); padding: 2mm 2.5mm; border-radius: 1.2mm; }
.b-day-num { font-size: 12pt; font-weight: 700; color: var(--accent-dark); line-height: 1.1; }
.b-day-num span { display: block; font-size: 7.5pt; color: var(--muted); font-weight: 400; }
.b-day-loc { font-size: 9pt; }
.b-day-sub { font-size: 7.8pt; color: var(--muted); margin-top: 0.6mm; }
.b-day-lodging { font-size: 7.8pt; text-align: right; }
.b-local-inline { color: var(--muted); font-size: 8pt; font-weight: 400; }
.b-tz-chip { background: var(--accent-soft); color: var(--accent-dark); font-size: 7.2pt; font-weight: 600; padding: 0.4mm 1.5mm; border-radius: 1.5mm; }
.b-tz-chip.dark { background: var(--accent); color: #fff; }
.b-weather-chip { background: var(--panel); color: var(--ink); font-size: 7.6pt; padding: 0.5mm 1.8mm; border-radius: 1.5mm; border: 0.3pt solid var(--line-soft); }
.b-toc-bar { background: var(--accent-soft); padding: 2mm 3mm; font-size: 7.8pt; border-radius: 1.5mm; color: var(--accent-dark); }
.b-toc-cond { background: var(--accent); color: #fff; padding: 0.4mm 1.5mm; border-radius: 1.5mm; font-weight: 600; }

.b-card-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 3mm; margin-bottom: 3mm; }
.b-opt-card { border: 0.5pt solid var(--line); border-radius: 2mm; padding: 2.8mm 3mm; background: #fff; display: flex; flex-direction: column; }
.b-opt-card.is-reco { border: 1.4pt solid var(--accent); background: #f8fcfc; }
.b-opt-card.is-bc { border: 1pt dashed var(--warn); background: #fffdf9; }
.b-card-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 1.2mm; }
.b-card-score { display: flex; align-items: center; gap: 1.5mm; }
.b-score-bar { width: 18mm; height: 2mm; background: var(--panel-strong); border-radius: 1mm; overflow: hidden; }
.b-score-bar div { height: 100%; background: var(--accent); }
.b-score-num { font-size: 8pt; font-weight: 700; color: var(--accent-dark); }
.b-card-title { font-size: 9.6pt; font-weight: 700; color: var(--accent-dark); margin-bottom: 1.2mm; }
.b-card-price { font-size: 13pt; font-weight: 700; color: var(--ink); margin-bottom: 2mm; }
.b-card-price span { display: block; font-size: 7.4pt; font-weight: 400; color: var(--muted); }
.b-card-metrics { display: grid; grid-template-columns: repeat(3, 1fr); gap: 1.5mm; background: var(--panel); padding: 1.5mm 2mm; border-radius: 1.2mm; margin-bottom: 2mm; text-align: center; }
.b-card-metrics label { display: block; font-size: 7pt; color: var(--muted); }
.b-card-metrics b { font-size: 8.2pt; }
.b-card-comps { font-size: 7.7pt; border-top: 0.3pt solid var(--line-soft); padding-top: 1.4mm; margin-bottom: 1.6mm; flex: 1; }
.b-kv { display: flex; justify-content: space-between; padding: 0.5mm 0; border-bottom: 0.2pt dotted var(--line-soft); }
.b-card-note { font-size: 7.2pt; color: var(--muted); background: var(--faint); padding: 1.2mm 1.8mm; border-radius: 1mm; }
.b-card-warn { font-size: 7.2pt; color: var(--warn); background: var(--warn-bg); padding: 1.2mm 1.8mm; border-radius: 1mm; }
.b-na-strip { background: var(--panel); border-left: 2pt solid var(--muted); padding: 1.8mm 2.6mm; font-size: 7.8pt; margin-bottom: 2mm; }

.b-two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 2.8mm; margin-bottom: 2.5mm; }
.b-prep-card { border: 0.4pt solid var(--line); border-top: 2pt solid var(--accent); border-radius: 1.5mm; padding: 2.2mm 2.6mm; font-size: 7.8pt; }
.b-prep-card p { margin: 1.2mm 0; }
.b-prep-head { display: flex; justify-content: space-between; align-items: center; gap: 1mm; margin-bottom: 0.8mm; }
.b-prep-meta { font-size: 7.3pt; color: var(--muted); margin-bottom: 1mm; }
.b-prep-url { font-family: monospace; font-size: 7pt; color: var(--accent); word-break: break-all; margin-top: 1mm; }
.b-code-badge { background: var(--accent); color: #fff; font-size: 7pt; font-weight: 700; padding: 0.4mm 1.4mm; border-radius: 1.2mm; white-space: nowrap; }
.b-doc-chips { display: flex; flex-wrap: wrap; gap: 1mm; margin: 1.2mm 0; }
.b-doc-chips span { background: var(--ok-bg); color: var(--ok); font-size: 7pt; padding: 0.4mm 1.3mm; border-radius: 1mm; }
.b-ess-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 2.2mm; }
.b-ess-grid > div { background: var(--panel); padding: 2mm 2.5mm; border-radius: 1.2mm; font-size: 7.7pt; }
.b-ess-grid label { display: block; font-weight: 700; color: var(--accent-dark); margin-bottom: 0.6mm; }
.b-ess-grid p { margin: 0; }

.b-day-header { display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 1.5pt solid var(--accent); padding-bottom: 2mm; margin-bottom: 2.8mm; }
.b-sub-headline { color: var(--muted); font-size: 8.6pt; margin-top: 0.5mm; }
.b-day-badges { display: flex; flex-direction: column; align-items: flex-end; gap: 1mm; }
.b-boarding { display: grid; grid-template-columns: 1fr 56mm 1fr; gap: 2mm; align-items: center; background: #f2f8f9; border: 0.6pt solid var(--accent); border-radius: 2mm; padding: 2.4mm 3mm; margin-bottom: 2.8mm; }
.b-bp-end.right { text-align: right; }
.b-bp-code { font-size: 13pt; font-weight: 800; color: var(--accent-dark); letter-spacing: 0.03em; }
.b-bp-time { font-size: 11pt; font-weight: 700; }
.b-bp-time em { font-style: normal; color: var(--warn); font-size: 8pt; margin-left: 0.6mm; }
.b-bp-time span { font-size: 7.5pt; color: var(--muted); font-weight: 400; }
.b-bp-name { font-size: 7.4pt; color: var(--muted); }
.b-bp-mid { text-align: center; }
.b-bp-fno { font-size: 8.4pt; font-weight: 700; color: var(--accent-dark); }
.b-bp-line { color: var(--accent); font-size: 8pt; margin: 0.5mm 0; }
.b-bp-dur { font-size: 8pt; font-weight: 600; }
.b-bp-bag { font-size: 7.2pt; color: var(--muted); }

.b-meta-boxes { display: grid; grid-template-columns: 1fr 1fr; gap: 2.5mm; margin-bottom: 2.8mm; }
.b-meta-box { border: 0.4pt solid var(--line-soft); border-radius: 1.5mm; padding: 2mm 2.4mm; font-size: 8pt; }
.b-meta-box label { display: block; font-size: 7.3pt; font-weight: 700; color: var(--accent); margin-bottom: 0.6mm; }
.b-meta-title { font-weight: 700; margin-bottom: 1mm; }
.b-meta-energy { color: var(--muted); font-size: 7.5pt; margin-top: 1mm; }
.b-nav-strip { background: var(--faint); border-left: 2pt solid var(--accent); font-family: "SFMono-Regular", Consolas, monospace; font-size: 7.3pt; padding: 0.9mm 1.8mm; color: #2a3a40; margin-top: 1mm; }
.kind-pill.k-transport { background: #e3f0f5; color: #144a5c; }
.kind-pill.k-buffer { background: #fdf3e3; color: #9a5412; }
.kind-pill.k-sightseeing { background: #e8f5ed; color: #1e6340; }
.kind-pill.k-lodging { background: #efeaf8; color: #4f3585; }
.kind-pill.k-practical { background: #eceff1; color: #3c4d54; }
.b-food-list { display: flex; flex-direction: column; gap: 1.8mm; margin-bottom: 2.5mm; }
.b-food-item { border: 0.4pt solid var(--line-soft); border-radius: 1.5mm; padding: 1.7mm 2.3mm; font-size: 8pt; }
.b-food-top { display: flex; align-items: baseline; gap: 1.5mm; flex-wrap: wrap; }
.b-price-chip { margin-left: auto; background: var(--panel-strong); color: var(--accent-dark); font-size: 7.4pt; font-weight: 700; padding: 0.3mm 1.4mm; border-radius: 1mm; }
.b-food-desc { font-size: 7.6pt; color: var(--muted); margin-top: 0.5mm; }
.b-lodging-reconcile { background: var(--accent-soft); padding: 1.8mm 2.8mm; border-radius: 1.5mm; font-size: 8.2pt; font-weight: 600; color: var(--accent-dark); margin-bottom: 3mm; }
.b-hotel-card { border: 0.5pt solid var(--line); border-radius: 2mm; padding: 2.8mm 3mm; margin-bottom: 3mm; }
.b-hotel-top { display: flex; justify-content: space-between; align-items: baseline; gap: 2mm; margin-bottom: 1.5mm; }
.b-hotel-price { text-align: right; font-size: 10pt; color: var(--accent-dark); }
.b-hotel-price span { display: block; font-size: 7.4pt; color: var(--muted); font-weight: 400; }
.b-hotel-meta { display: flex; flex-direction: column; gap: 0.8mm; font-size: 8pt; margin-top: 1.6mm; color: #2d383c; }
.b-risk-row { border: 0.4pt solid var(--line-soft); border-left: 3pt solid var(--accent); padding: 2mm 2.8mm; margin-bottom: 2.2mm; border-radius: 1mm; font-size: 8.2pt; }
.b-risk-row p { margin: 1mm 0 0; color: #333; }
.sev-border-high { border-left-color: var(--danger); }
.sev-border-medium { border-left-color: var(--warn); }
.sev-border-low { border-left-color: var(--accent); }
.sev-border-info { border-left-color: var(--muted); }

/* ---- VARIANT C STYLES (Asymmetric Editorial Rail + Main) ---- */
.c-split-overview { display: grid; grid-template-columns: 52mm 1fr; gap: 5mm; min-height: 265mm; }
.c-rail { background: var(--accent-dark); color: #fff; padding: 4.5mm 4mm; border-radius: 2mm; display: flex; flex-direction: column; gap: 3mm; }
.c-rail-brand { font-size: 8pt; letter-spacing: 0.12em; opacity: 0.75; border-bottom: 0.4pt solid rgba(255,255,255,0.25); padding-bottom: 2mm; }
.c-rail-block label { display: block; font-size: 7pt; opacity: 0.72; margin-bottom: 0.5mm; }
.c-rail-big { font-size: 15pt; font-weight: 700; }
.c-rail-val { font-size: 9.5pt; font-weight: 600; }
.c-rail-sub { font-size: 7.5pt; opacity: 0.82; }
.c-rail-tags { display: flex; flex-wrap: wrap; gap: 1mm; margin-top: 0.8mm; }
.c-rail-tags span { background: rgba(255,255,255,0.16); padding: 0.5mm 1.5mm; border-radius: 1mm; font-size: 7.2pt; }
.c-rail-warn { background: rgba(229, 183, 135, 0.2); border-left: 2pt solid #f0b875; padding: 2mm; border-radius: 1mm; font-size: 7.6pt; margin-top: auto; }
.c-title { color: var(--accent-dark); font-size: 16.5pt; margin: 0 0 1.8mm; line-height: 1.25; }
.c-subtitle { color: var(--muted); font-size: 8.6pt; margin-bottom: 3.5mm; }
.c-reco-banner { display: flex; justify-content: space-between; align-items: center; background: var(--accent-soft); border-left: 3pt solid var(--accent); padding: 2.5mm 3mm; margin-bottom: 3.5mm; }
.c-reco-banner label { display: block; font-size: 7.3pt; color: var(--muted); }
.c-reco-banner strong { font-size: 10.5pt; color: var(--accent-dark); }
.c-reco-amt { text-align: right; }
.c-reco-amt strong { font-size: 13pt; display: block; }
.c-reco-amt span { font-size: 7.2pt; color: var(--muted); }

.c-rank-box { background: var(--panel); border: 0.4pt solid var(--line-soft); padding: 2.5mm 3mm; border-radius: 1.5mm; margin-bottom: 3.5mm; }
.c-box-title { font-size: 8.2pt; font-weight: 700; color: var(--accent-dark); margin-bottom: 2mm; }
.c-bar-row { display: grid; grid-template-columns: 58mm 1fr 48mm; gap: 2mm; align-items: center; margin-bottom: 1.5mm; font-size: 7.6pt; }
.c-bar-track { background: #dfe7e9; height: 3.2mm; border-radius: 1mm; overflow: hidden; }
.c-bar-fill { height: 100%; background: #6b8e99; }
.c-bar-fill.is-reco { background: var(--accent); }
.c-bar-fill.is-bc { background: var(--warn); }
.c-bar-val { text-align: right; font-variant-numeric: tabular-nums; }
.c-master-detail { display: grid; grid-template-columns: 1.38fr 1fr; gap: 4mm; }
.c-delta-card { border: 0.4pt solid var(--line); border-radius: 1.5mm; padding: 2mm 2.4mm; margin-bottom: 2.2mm; font-size: 7.8pt; }
.c-delta-head { margin-bottom: 1mm; }
.c-delta-nums { display: flex; justify-content: space-between; background: var(--panel); padding: 1mm 1.5mm; border-radius: 1mm; margin-bottom: 0.8mm; }
.c-delta-sub { font-size: 7.3pt; color: var(--muted); }
.c-na-box { background: var(--faint); border-left: 2pt solid var(--muted); padding: 1.8mm 2.2mm; font-size: 7.4pt; color: var(--muted); }

.c-day-split { display: grid; grid-template-columns: 52mm 1fr; gap: 4.5mm; min-height: 265mm; }
.c-day-rail { background: var(--panel); border-right: 1pt solid var(--line-soft); padding: 3.5mm 3mm; display: flex; flex-direction: column; gap: 2.5mm; }
.c-day-badge { background: var(--accent); color: #fff; font-weight: 800; font-size: 11pt; padding: 1mm 2.2mm; display: inline-block; align-self: flex-start; border-radius: 1mm; }
.c-day-date { font-size: 11pt; font-weight: 700; color: var(--accent-dark); }
.c-day-tz { font-size: 7.6pt; color: var(--muted); border-bottom: 0.4pt solid var(--line); padding-bottom: 2mm; }
.c-rail-card { border-bottom: 0.3pt solid var(--line-soft); padding-bottom: 2mm; font-size: 7.8pt; }
.c-rail-card label { display: block; font-size: 7pt; font-weight: 700; color: var(--accent); text-transform: uppercase; margin-bottom: 0.6mm; }
.c-day-title { font-size: 14.5pt; color: var(--accent-dark); margin: 0 0 2mm; }
.c-day-title span { display: block; font-size: 8.6pt; font-weight: 400; color: var(--muted); }
.c-flight-inline { background: #f2f8f9; border-left: 2.5pt solid var(--accent); padding: 1.8mm 2.5mm; margin-bottom: 2.5mm; font-size: 8.3pt; }
.c-fl-no { background: var(--accent); color: #fff; font-weight: 700; padding: 0.3mm 1.5mm; border-radius: 1mm; margin-right: 1.5mm; font-size: 7.6pt; }
.c-tl-list { border-left: 1.2pt solid var(--line); margin-left: 2mm; padding-left: 3mm; }
.c-tl-item { display: grid; grid-template-columns: 24mm 1fr; gap: 2mm; margin-bottom: 2.2mm; font-size: 8.2pt; position: relative; }
.c-tl-item::before { content: ""; position: absolute; left: -4.1mm; top: 1.8mm; width: 2mm; height: 2mm; border-radius: 50%; background: var(--accent); }
.c-tl-time span { display: block; font-size: 7pt; color: var(--muted); }
.c-checklist { list-style: none; padding: 0; margin: 0 0 3mm; font-size: 8.1pt; }
.c-checklist li { padding: 1.4mm 0; border-bottom: 0.3pt dotted var(--line-soft); }
.c-check-card { border: 0.4pt solid var(--line); border-radius: 1.5mm; padding: 2.2mm 2.6mm; font-size: 7.8pt; }
.c-check-title { font-weight: 700; color: var(--accent-dark); font-size: 8.8pt; }
.c-check-card ul { list-style: none; padding: 0; margin: 1.5mm 0; }
.c-check-card li { margin-bottom: 0.6mm; }
.c-check-card p { margin: 1.2mm 0; }

/* ---- FINAL HYBRID COMPACT BOARDING CARD (inside C right column ~126mm) ---- */
.f-boarding {
  display: grid; grid-template-columns: 1fr 40mm 1fr; gap: 1.8mm; align-items: center;
  background: #f2f8f9; border: 0.6pt solid var(--accent); border-left: 2.8pt solid var(--accent);
  border-radius: 1.6mm; padding: 1.8mm 2.4mm; margin-bottom: 2.4mm;
}
.f-bp-end.right { text-align: right; }
.f-bp-code { font-size: 9.8pt; font-weight: 800; color: var(--accent-dark); line-height: 1.2; }
.f-bp-code span { font-size: 9.2pt; font-weight: 700; color: var(--ink); margin-left: 0.8mm; }
.f-bp-code b { color: var(--warn); font-size: 7.4pt; margin-left: 0.4mm; }
.f-bp-code em { font-style: normal; font-size: 6.8pt; color: var(--muted); font-weight: 500; margin-left: 0.5mm; }
.f-bp-name { font-size: 6.9pt; color: var(--muted); margin-top: 0.4mm; }
.f-bp-mid { text-align: center; }
.f-bp-fno { font-size: 7.4pt; font-weight: 700; color: var(--accent-dark); }
.f-bp-line { color: var(--accent); font-size: 7pt; line-height: 1.1; }
.f-bp-bag { font-size: 6.6pt; color: var(--muted); }

/* ---- SCREEN VIEWPORT & FLOATING PROTOTYPE SWITCHER ---- */
@media screen {
  body { background: #e6ecee; padding: 8mm 0 24mm; }
  .page-shell { box-shadow: 0 2.5mm 10mm rgba(20, 45, 50, 0.14); margin: 0 auto 7mm; }
  .proto-banner {
    width: 210mm; margin: 0 auto 5mm; background: #14262e; color: #e8f3f5;
    padding: 3mm 4.5mm; border-radius: 2mm; font-size: 8.5pt; display: flex; justify-content: space-between; align-items: center; gap: 4mm;
  }
  .proto-banner strong { color: #7be0c3; }
  .proto-banner .proto-struct { font-size: 7.8pt; color: #b9d2d8; margin-top: 0.8mm; }
  .proto-switcher {
    position: fixed; bottom: 16px; left: 50%; transform: translateX(-50%);
    background: #102027; color: #fff; border: 1px solid rgba(255,255,255,0.18);
    box-shadow: 0 8px 28px rgba(0,0,0,0.35); border-radius: 999px;
    display: flex; align-items: center; gap: 12px; padding: 8px 14px; z-index: 9999;
    font-family: system-ui, -apple-system, sans-serif; font-size: 13px;
  }
  .proto-switcher button {
    background: rgba(255,255,255,0.12); border: none; color: #fff; width: 32px; height: 32px;
    border-radius: 50%; cursor: pointer; font-size: 16px; display: grid; place-items: center;
  }
  .proto-switcher button:hover { background: rgba(255,255,255,0.25); }
  .proto-label { text-align: center; min-width: 240px; }
  .proto-label .p-name { font-weight: 700; color: #7be0c3; }
  .proto-label .p-hint { font-size: 11px; color: #b8ced4; }
}
@media print {
  body { background: #fff !important; padding: 0 !important; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  .page-shell { box-shadow: none !important; margin: 0 auto !important; }
  .proto-switcher, .proto-banner { display: none !important; }
  th { background: var(--accent) !important; color: #fff !important; }
  tbody tr:nth-child(even) td { background: var(--panel) !important; }
}
.variant-container { display: none; }
.variant-container.active { display: block; }
"""


def build_variant_pages_html(pages: list[tuple[str, str, str]], footer: str) -> str:
    total = len(pages)
    return "\n".join(
        page_shell(pid, body, footer, idx, total, cls)
        for idx, (pid, body, cls) in enumerate(pages, start=1)
    )


def render_single_variant_html(bundle: dict[str, Any], variant_key: str) -> str:
    label = "Final Hybrid" if variant_key == "FINAL" else f"Variant {variant_key}"
    footer = f"{bundle['trip']['title']} | {bundle['trip']['start_date']} 至 {bundle['trip']['end_date']} | {label}"
    builders = {"A": render_variant_a, "B": render_variant_b, "C": render_variant_c, "FINAL": render_variant_final}
    pages, _ = builders[variant_key](bundle)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>PROTOTYPE {label} - {esc(bundle['trip']['title'])}</title>
  <style>{PROTOTYPE_CSS}</style>
</head>
<body>
{build_variant_pages_html(pages, footer)}
</body>
</html>"""


def render_interactive_html(bundle: dict[str, Any]) -> str:
    footer_base = f"{bundle['trip']['title']} | {bundle['trip']['start_date']} 至 {bundle['trip']['end_date']}"
    pa, ma = render_variant_a(bundle)
    pb, mb = render_variant_b(bundle)
    pc, mc = render_variant_c(bundle)
    pf, mf = render_variant_final(bundle)
    metas = {"A": ma, "B": mb, "C": mc, "FINAL": mf}

    def wrap(key: str, pages: list[tuple[str, str, str]], meta: dict[str, Any]) -> str:
        return f"""
  <div class="variant-container" id="variant-{key}" data-variant="{key}">
    <div class="proto-banner">
      <div>
        <div><strong>PROTOTYPE Variant {key} — {esc(meta['name'])}</strong>（共 {meta['pages']} 页 A4）</div>
        <div class="proto-struct">设计特征：{esc(meta['summary'])}</div>
        <div class="proto-struct">页序骨架：{esc(meta['structure'])}</div>
      </div>
      <div style="font-size:7.6pt;color:#9cc;white-space:nowrap">← / → 切换方案<br>Ctrl+P 预览打印</div>
    </div>
    {build_variant_pages_html(pages, f"{footer_base} | {key}")}
  </div>"""

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>PROTOTYPE: Travel Master v2 PDF Layout Variants (A / B / C / FINAL)</title>
  <style>{PROTOTYPE_CSS}</style>
</head>
<body>
  {wrap("A", pa, ma)}
  {wrap("B", pb, mb)}
  {wrap("C", pc, mc)}
  {wrap("FINAL", pf, mf)}

  <div class="proto-switcher" role="region" aria-label="Prototype variant switcher">
    <button id="proto-prev" title="上一方案 (←)">&#8592;</button>
    <div class="proto-label">
      <div class="p-name" id="proto-name">FINAL (融合定案版)</div>
      <div class="p-hint" id="proto-hint">?variant=FINAL · 键盘 ← / → 切换</div>
    </div>
    <button id="proto-next" title="下一方案 (→)">&#8594;</button>
  </div>

  <script>
  (function() {{
    const ORDER = ["A", "B", "C", "FINAL"];
    const META = {json.dumps(metas, ensure_ascii=False)};

    function readInitialVariant() {{
      const qs = new URLSearchParams(window.location.search).get("variant");
      if (qs && ORDER.includes(qs.toUpperCase())) return qs.toUpperCase();
      const hashMatch = (window.location.hash || "").match(/variant=(A|B|C|FINAL)/i);
      if (hashMatch) return hashMatch[1].toUpperCase();
      return "FINAL";
    }}

    let current = readInitialVariant();

    function applyVariant(key, syncUrl) {{
      current = ORDER.includes(key) ? key : "FINAL";
      ORDER.forEach(k => {{
        const el = document.getElementById("variant-" + k);
        if (el) el.classList.toggle("active", k === current);
      }});
      const m = META[current];
      document.getElementById("proto-name").textContent = current + " (" + m.name + ")";
      document.getElementById("proto-hint").textContent = "?variant=" + current + " · " + m.pages + " 页 A4 · 键盘 ← / → 切换";
      if (syncUrl) {{
        try {{
          const url = new URL(window.location.href);
          url.searchParams.set("variant", current);
          window.history.replaceState(null, "", url.toString());
        }} catch (_e) {{
          window.location.hash = "variant=" + current;
        }}
      }}
      window.scrollTo({{ top: 0, behavior: "instant" }});
    }}

    function step(delta) {{
      const idx = (ORDER.indexOf(current) + delta + ORDER.length) % ORDER.length;
      applyVariant(ORDER[idx], true);
    }}

    document.getElementById("proto-prev").addEventListener("click", () => step(-1));
    document.getElementById("proto-next").addEventListener("click", () => step(1));
    document.addEventListener("keydown", (e) => {{
      const tag = (e.target && e.target.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea" || (e.target && e.target.isContentEditable)) return;
      if (e.key === "ArrowLeft") {{ e.preventDefault(); step(-1); }}
      if (e.key === "ArrowRight") {{ e.preventDefault(); step(1); }}
    }});

    applyVariant(current, false);
  }})();
  </script>
</body>
</html>"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(ROOT / "templates" / "prototype_pdf_v2_preview.html"), help="interactive HTML output path")
    parser.add_argument("--export-pdfs", help="directory to render static HTML, Chrome PDFs, and simple fallback PDFs for A/B/C/FINAL + domestic")
    parser.add_argument("--serve", action="store_true", help="serve the interactive HTML locally")
    parser.add_argument("--port", type=int, default=8765, help="port for --serve")
    args = parser.parse_args()

    bundle = build_sample_v2_bundle()
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_interactive_html(bundle), encoding="utf-8")
    print(f"Wrote interactive prototype: {out_path}")

    if args.export_pdfs:
        pdf_dir = Path(args.export_pdfs)
        pdf_dir.mkdir(parents=True, exist_ok=True)
        for key in ("A", "B", "C", "FINAL"):
            prefix = "final-hybrid-overseas" if key == "FINAL" else f"variant-{key}"
            h_path = pdf_dir / f"{prefix}.html"
            c_pdf = pdf_dir / f"{prefix}-chrome.pdf"
            s_pdf = pdf_dir / f"{prefix}-simple.pdf"
            html_text = render_single_variant_html(bundle, key)
            h_path.write_text(html_text, encoding="utf-8")
            ok = v1_render.render_with_chrome(h_path, c_pdf)
            text_pages = v1_render.html_to_text_pages(html_text)
            v1_render.write_simple_pdf(text_pages, s_pdf)
            print(f"{prefix}: chrome={'OK' if ok else 'SKIP'} ({c_pdf}), simple={len(text_pages)} pages ({s_pdf})")

        # Also export pure Mainland China domestic sample using FINAL template
        dom_bundle = build_sample_domestic_bundle()
        dh = pdf_dir / "final-hybrid-domestic.html"
        dc = pdf_dir / "final-hybrid-domestic-chrome.pdf"
        ds = pdf_dir / "final-hybrid-domestic-simple.pdf"
        d_html = render_single_variant_html(dom_bundle, "FINAL")
        dh.write_text(d_html, encoding="utf-8")
        ok_d = v1_render.render_with_chrome(dh, dc)
        d_pages = v1_render.html_to_text_pages(d_html)
        v1_render.write_simple_pdf(d_pages, ds)
        print(f"final-hybrid-domestic: chrome={'OK' if ok_d else 'SKIP'} ({dc}), simple={len(d_pages)} pages ({ds})")

    if args.serve:
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(out_path.parent))
        with socketserver.TCPServer(("127.0.0.1", args.port), handler) as httpd:
            print(f"Open: http://127.0.0.1:{args.port}/{out_path.name}?variant=FINAL")
            print("Press Ctrl+C to stop.")
            try:
                httpd.serve_forever()
            except KeyboardInterrupt:
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
