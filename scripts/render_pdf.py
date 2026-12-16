#!/usr/bin/env python3
"""Render a validated travel-master Trip Bundle (v1 or v2) to HTML and PDF.

Implements the ADR-0006 hybrid v2 layout (Variant C editorial dual-column backbone
+ Variant B 2x2 Transport Option comparison dashboard + compact boarding-pass
flight strip + conditional Page 2b audit ledger + conditional Page 4.5 Travel Prep
skeleton + height-chunked Risk Appendix & Source Index with legal attributions),
with deterministic pre-pagination and 1:1 Chrome vs `simple` PDF page-count parity.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shlex
import shutil
import subprocess
import sys
import textwrap
import zlib
from datetime import date, datetime
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from provider_registry import required_attribution  # noqa: E402
from trip_bundle_v2 import (  # noqa: E402
    PREFERENCE_WEIGHTS,
    TRAVEL_REGION_OVERSEAS,
    FxRateMissingError,
    adapt_bundle_v1_to_v2,
    convert_money,
    currency_decimals,
    derive_border_crossing,
    derive_travel_regions,
    format_money_amount,
    normalize_energy_bucket,
    parse_decimal,
    parse_money,
    resolve_vehicle_specs,
    round_money_amount,
    validate_currency,
)
from validate_trip_bundle import validate, validate_bundle  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "templates" / "travel_plan.html.j2"
CSS = ROOT / "templates" / "travel_plan.css"

# Deterministic pre-pagination capacity constants (ADR-0006)
MAX_APPLICABLE_CARDS_PER_PAGE = 4
MAX_HOTELS_PER_PAGE = 5
TRAVEL_PREP_SPLIT_THRESHOLD = 4
DAILY_NORMAL_MAX_MM = 246.0
DAILY_COMPACT_SCALE = 0.78
DAILY_COMPACT_PAGE_MM = 242.0
RISK_PAGE_MAX_MM = 232.0
SOURCE_TABLE_MAX_LINES = 30
HOTEL_TABLE_MAX_LINES = 26

CANONICAL_COMPONENTS: tuple[str, ...] = (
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
)

COMPONENT_LABELS: dict[str, str] = {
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

STATUS_LABELS: dict[str, tuple[str, str]] = {
    "complete": ("完整", "st-complete"),
    "estimated": ("区间估算", "st-estimated"),
    "incomplete": ("缺数据", "st-incomplete"),
    "not_applicable": ("不适用", "st-na"),
    "unavailable": ("不可用", "st-na"),
}

FATIGUE_LABELS: dict[str, str] = {
    "none": "无驾驶",
    "low": "低",
    "moderate": "中",
    "high": "高",
    "extreme": "极高",
}

PROFILE_LABELS: dict[str, str] = {
    "balanced": "均衡优先",
    "budget_first": "省钱优先",
    "time_first": "省时优先",
    "low_fatigue": "低疲劳优先",
}

LODGING_TYPE_LABELS: dict[str, str] = {
    "hotel": "酒店",
    "in_transit": "途中过夜",
    "return_home": "返程抵家",
    "self_arranged": "自行安排",
}

TIMELINE_KIND_LABELS: dict[str, tuple[str, str]] = {
    "transport": ("交通", "k-transport"),
    "buffer": ("缓冲", "k-buffer"),
    "sightseeing": ("游览", "k-sightseeing"),
    "meal": ("餐饮", "k-meal"),
    "lodging": ("住宿", "k-lodging"),
    "practical": ("实用", "k-practical"),
    "free_time": ("自由", "k-free_time"),
}

BORDER_CROSSING_LABELS: dict[str, str] = {
    "none": "无跨境",
    "mainland_hmt": "内地—港澳台跨境",
    "international": "国际跨境",
    "schengen_internal": "申根区内跨境",
}

ELIGIBILITY_LABELS: dict[str, str] = {
    "permitted_mutual_recognition": "驾照互认（可合法自驾）",
    "permitted_with_translation": "需认证译本 / 翻译件",
    "permitted_with_idp": "需合法国际驾照 (IDP)",
    "prohibited_redline": "红线禁驾（不可自驾）",
    "unverified_requires_check": "待官方复核",
}

TRAFFIC_SIDE_LABELS: dict[str, str] = {
    "LHT": "靠左行驶 (LHT)",
    "RHT": "靠右行驶 (RHT)",
}

# Safe symbol fallbacks for Adobe-GB1-2 (/STSong-Light /UniGB-UCS2-H) in `simple` PDF mode
SIMPLE_PDF_SYMBOL_FALLBACKS: dict[str, str] = {
    "✈️": "[航班]",
    "✈": "[航班]",
    "✓": "[x]",
    "✔": "[x]",
    "✗": "[!]",
    "✘": "[!]",
    "☑": "[x]",
    "☐": "[ ]",
    "≥": ">=",
    "≤": "<=",
    "≈": "~",
    "≠": "!=",
    "▪": "-",
    "•": "-",
    "–": "-",
    "↔": "<->",
    "★": "*",
    "☆": "*",
    "⚠": "[!]",
    "⚡": "[充]",
    "©": "(c)",
    "®": "(R)",
    "™": "(TM)",
    "€": "EUR ",
    "£": "GBP ",
    "₩": "KRW ",
    "\ufe0e": "",
    "\ufe0f": "",
}


class ChromeRenderError(RuntimeError):
    """Raised when an installed Chrome/Chromium renderer fails."""


# ---------------------------------------------------------------------------
# Formatting & domain derivation helpers
# ---------------------------------------------------------------------------


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def display(value: Any, default: str = "暂无数据") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text if text else default


def visual_width(text: str) -> int:
    """Estimate terminal/print column width (wide CJK/fullwidth chars = 2, ASCII = 1)."""
    width = 0
    for ch in text:
        width += 2 if ord(ch) > 0x7F else 1
    return width


def est_lines(text: Any, col_units: int) -> int:
    clean = display(text, "")
    if not clean:
        return 1
    cap = max(4, int(col_units))
    lines = 0
    for segment in clean.splitlines() or [""]:
        w = visual_width(segment)
        lines += max(1, (w + cap - 1) // cap)
    return max(1, lines)


def truncate_visual(text: str, max_units: int) -> str:
    if visual_width(text) <= max_units:
        return text
    out: list[str] = []
    acc = 0
    limit = max(6, max_units - 3)
    for ch in text:
        w = 2 if ord(ch) > 0x7F else 1
        if acc + w > limit:
            break
        out.append(ch)
        acc += w
    return "".join(out).rstrip() + "..."


def option_label(option_id: str | None) -> str:
    return {
        "self_drive": "全程自驾",
        "hsr": "全程高铁",
        "hybrid": "高铁 + 目的地租车",
        "hsr_rental": "高铁 + 目的地租车",
        "flight_transit": "航班 + 当地交通",
        "flight_rental": "航班 + 目的地租车",
        "air_rail_mix": "空铁联运",
    }.get(option_id or "", option_id or "待定")


def status_label(status: Any) -> str:
    return STATUS_LABELS.get(display(status, ""), (display(status), "st-na"))[0]


def component_label(component: str) -> str:
    return COMPONENT_LABELS.get(component, component)


def missing_required_label(item: Any) -> str:
    return {
        "self_drive driving route": "全程自驾路线",
    }.get(display(item, ""), display(item))


def zh_assumption(item: Any) -> str:
    text = display(item, "")
    patterns = [
        (r"Meals use ([\d.]+) CNY/person/day\.", "餐饮按 {0} CNY/人/天估算"),
        (r"Parking uses ([\d.]+) CNY/day for ([\d.]+) driving day\(s\)\.", "停车按 {0} CNY/天估算，共 {1} 个用车日"),
        (r"Fuel cost uses ([\d.]+) L/100km at ([\d.]+) CNY/L\.", "油耗按 {0} L/100km、油价 {1} CNY/L 估算"),
        (r"Charging cost uses ([\d.]+) kWh/100km at ([\d.]+) CNY/kWh\.", "电耗按 {0} kWh/100km、电价 {1} CNY/kWh 估算"),
        (r"Rental uses ([\d.]+) CNY/day for ([\d.]+) days\.", "租车按 {0} CNY/天估算，共 {1} 天"),
        (r"Toll estimate uses ([\d.]+) CNY/km where exact toll is missing\.", "缺少精确高速费时按 {0} CNY/km 估算"),
        (r"Local transit uses ([\d.]+) CNY/day\.", "市内交通按 {0} CNY/天估算"),
    ]
    for pattern, template in patterns:
        match = re.fullmatch(pattern, text)
        if match:
            return template.format(*match.groups())
    return text


def fmt_min(minutes: int | None) -> str:
    if minutes is None:
        return "—"
    m_int = int(minutes)
    if m_int == 0:
        return "0m"
    h, m = divmod(abs(m_int), 60)
    sign = "-" if m_int < 0 else ""
    return f"{sign}{h}h {m:02d}m" if h else f"{sign}{m}m"


def fmt_settlement_money(val: Any, currency: str) -> str:
    if val in (None, ""):
        return "—"
    try:
        dec = parse_decimal(val)
        cur = validate_currency(currency)
    except ValueError:
        return display(val, "—")
    places = currency_decimals(cur)
    num_str = f"{dec:,.{places}f}"
    if cur == "CNY":
        return f"¥{num_str}"
    return f"{cur} {num_str}"


def fmt_signed_money(diff: Decimal, currency: str) -> str:
    cur = validate_currency(currency)
    places = currency_decimals(cur)
    sign = "+" if diff > 0 else ("-" if diff < 0 else "")
    num_str = f"{abs(diff):,.{places}f}"
    if cur == "CNY":
        return f"{sign}¥{num_str}"
    return f"{sign}{cur} {num_str}"


def fmt_orig_money(val: Any, currency: str) -> str:
    if val in (None, ""):
        return "—"
    try:
        dec = parse_decimal(val)
        cur = validate_currency(currency)
    except ValueError:
        return f"{currency} {display(val, '')}".strip()
    places = currency_decimals(cur)
    return f"{cur} {dec:,.{places}f}"


def fmt_orig_totals(orig: dict[str, Any] | None) -> str:
    if not orig:
        return "—"
    return " + ".join(fmt_orig_money(amt, cur) for cur, amt in orig.items())


def fmt_price_hint(hint: Any, default_currency: str = "CNY") -> str:
    if hint in (None, ""):
        return "—"
    if isinstance(hint, dict):
        cur = str(hint.get("currency") or default_currency).upper()
        if hint.get("min") not in (None, "") and hint.get("max") not in (None, ""):
            prefix = "¥" if cur == "CNY" else f"{cur} "
            return f"{prefix}{hint['min']}–{hint['max']}"
        if hint.get("amount") not in (None, ""):
            return fmt_settlement_money(hint["amount"], cur)
        if hint.get("text"):
            text = str(hint["text"]).strip()
            if cur == "CNY" and not text.startswith(("¥", "CNY")):
                return f"¥{text}"
            return f"{cur} {text}" if cur not in text else text
        return "—"
    text = str(hint).strip()
    if default_currency == "CNY" and re.fullmatch(r"\d+(?:\.\d+)?(?:\s*[-–~]\s*\d+(?:\.\d+)?)?", text):
        return f"¥{text}"
    return text


def tz_utc_offset(tz_name: str | None, iso_date: str | None = None) -> tuple[str, int | None]:
    """Return ('UTC+8', offset_minutes) for an IANA timezone on iso_date."""
    if not tz_name:
        return "", None
    try:
        tz = ZoneInfo(str(tz_name))
    except ZoneInfoNotFoundError:
        return str(tz_name), None
    try:
        ref_d = date.fromisoformat(str(iso_date)[:10]) if iso_date else date(2026, 6, 1)
    except ValueError:
        ref_d = date(2026, 6, 1)
    dt = datetime(ref_d.year, ref_d.month, ref_d.day, 12, 0, tzinfo=tz)
    offset = dt.utcoffset()
    if offset is None:
        return "UTC+0", 0
    total_min = int(offset.total_seconds() // 60)
    sign = "+" if total_min >= 0 else "-"
    abs_min = abs(total_min)
    hrs, mins = divmod(abs_min, 60)
    label = f"UTC{sign}{hrs}:{mins:02d}" if mins else f"UTC{sign}{hrs}"
    return label, total_min


def iso_utc_offset_label(iso_ts: str | None, fallback_tz: str | None = None) -> str:
    if iso_ts:
        text = str(iso_ts).strip()
        if text.endswith(("Z", "z")):
            return "UTC+0"
        match = re.search(r"([+-])(\d{2}):(\d{2})$", text)
        if match:
            sign, hh, mm = match.groups()
            h_int, m_int = int(hh), int(mm)
            return f"UTC{sign}{h_int}:{m_int:02d}" if m_int else f"UTC{sign}{h_int}"
    if fallback_tz:
        return tz_utc_offset(fallback_tz, str(iso_ts)[:10] if iso_ts else None)[0]
    return ""


def place_name_zh(place: Any) -> str:
    if isinstance(place, dict):
        return display(place.get("name_zh") or place.get("name"), "")
    return display(place, "")


def place_local_name(place: Any) -> str:
    if isinstance(place, dict):
        return display(place.get("local_name"), "")
    return ""


def trip_footer(trip: dict[str, Any]) -> str:
    return (
        f"{display(trip.get('title'), '旅行方案')} | "
        f"{display(trip.get('start_date'), '')} 至 {display(trip.get('end_date'), '')}"
    )


def page_shell(
    page_id: str,
    body: str,
    footer_title: str,
    page_number: int,
    total_pages: int | None = None,
    class_name: str = "",
) -> str:
    classes = "page page-shell" + (f" {class_name}" if class_name else "")
    page_tag = f"第 {page_number} / {total_pages} 页" if total_pages is not None else f"第 {page_number} 页"
    return (
        f'  <section class="{esc(classes)}" id="{esc(page_id)}">\n'
        f'    <div class="page-body">\n'
        f"{body}\n"
        f"    </div>\n"
        f'    <footer class="page-footer">\n'
        f'      <span class="footer-title">{esc(footer_title)}</span>\n'
        f'      <span class="footer-page">{esc(page_tag)}</span>\n'
        f"    </footer>\n"
        f"  </section>"
    )


def table(headers: list[str], rows: list[list[Any]], class_name: str = "") -> str:
    if not rows:
        return '<p class="empty">暂无记录。</p>'
    class_attr = f' class="{esc(class_name)}"' if class_name else ""
    head = "".join(f"<th>{esc(header)}</th>" for header in headers)
    body = "\n".join(
        "<tr>" + "".join(f"<td>{esc(display(cell, ''))}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    return f"<table{class_attr}><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def list_html(items: list[Any], class_name: str = "lead-list") -> str:
    rendered = [f"<li>{esc(item)}</li>" for item in items if display(item, "")]
    if not rendered:
        return '<p class="empty">暂无备注。</p>'
    return f'<ul class="{esc(class_name)}">' + "".join(rendered) + "</ul>"


def estimated_table_row_lines(row: list[Any], column_widths: list[int]) -> int:
    counts = [est_lines(value, width) for value, width in zip(row, column_widths)]
    return max(counts or [1])


def chunk_rows_by_estimated_height(
    rows: list[list[Any]],
    column_widths: list[int],
    max_lines: int,
    *,
    max_rows: int | None = None,
) -> list[list[list[Any]]]:
    chunks: list[list[list[Any]]] = []
    current: list[list[Any]] = []
    current_lines = 0
    for row in rows:
        row_lines = estimated_table_row_lines(row, column_widths) + 1
        hits_line_cap = bool(current) and (current_lines + row_lines > max_lines)
        hits_row_cap = bool(current) and (max_rows is not None and len(current) >= max_rows)
        if hits_line_cap or hits_row_cap:
            chunks.append(current)
            current = []
            current_lines = 0
        current.append(row)
        current_lines += row_lines
    if current:
        chunks.append(current)
    return chunks or [[]]


# ---------------------------------------------------------------------------
# Context derivation from canonical trip_bundle.v2
# ---------------------------------------------------------------------------


def _normalize_cc(working: dict[str, Any]) -> dict[str, Any]:
    """Normalize cost_comparison into a safe canonical v2 view (handles legacy/partial v1 too)."""
    trip = working.get("trip") or {}
    raw_cc = working.get("cost_comparison")
    cc = dict(raw_cc) if isinstance(raw_cc, dict) else {}
    settlement = validate_currency(cc.get("settlement_currency") or cc.get("currency") or trip.get("currency") or "CNY")
    prefs = trip.get("preferences") or {}
    priority = str(cc.get("priority_profile") or prefs.get("priority") or "balanced")
    if priority not in PREFERENCE_WEIGHTS:
        priority = "balanced"
    weights = cc.get("weights") if isinstance(cc.get("weights"), dict) else dict(PREFERENCE_WEIGHTS[priority])

    opt_meta_by_id = {
        str(opt.get("id")): opt
        for opt in (working.get("transport_options") or [])
        if isinstance(opt, dict) and opt.get("id")
    }

    norm_options: list[dict[str, Any]] = []
    for raw_opt in cc.get("options") or []:
        if not isinstance(raw_opt, dict):
            continue
        opt_id = str(raw_opt.get("option_id") or raw_opt.get("id") or "")
        src_opt = opt_meta_by_id.get(opt_id, {})
        status = str(raw_opt.get("status") or ("not_applicable" if src_opt.get("applicability") == "not_applicable" else "complete"))
        applicability = str(
            raw_opt.get("applicability")
            or src_opt.get("applicability")
            or ("not_applicable" if status == "not_applicable" else "applicable")
        )
        total = raw_opt.get("total") if raw_opt.get("total") is not None else raw_opt.get("total_cny")
        components = dict(raw_opt.get("components") or {})
        if total is None and components:
            comp_sum = sum((parse_decimal(v) for v in components.values()), Decimal("0"))
            total = format_money_amount(comp_sum, settlement)
        norm_options.append(
            {
                "option_id": opt_id,
                "name": str(raw_opt.get("name") or src_opt.get("name") or option_label(opt_id)),
                "template": str(raw_opt.get("template") or src_opt.get("template") or opt_id),
                "applicability": applicability,
                "not_applicable_reason": raw_opt.get("not_applicable_reason") or src_opt.get("not_applicable_reason"),
                "status": status,
                "is_blocked_contender": bool(raw_opt.get("is_blocked_contender", False)),
                "total": total,
                "total_range": raw_opt.get("total_range"),
                "components": components,
                "original_currency_totals": dict(raw_opt.get("original_currency_totals") or {}),
                "metrics": dict(raw_opt.get("metrics") or {}),
                "scores": raw_opt.get("scores"),
                "missing_required": list(raw_opt.get("missing_required") or []),
                "assumptions": list(raw_opt.get("assumptions") or []),
            }
        )

    # Also include any not_applicable options declared in transport_options[] but missing from cost_comparison.options
    seen_ids = {o["option_id"] for o in norm_options}
    for opt_id, src_opt in opt_meta_by_id.items():
        if opt_id not in seen_ids and src_opt.get("applicability") == "not_applicable":
            norm_options.append(
                {
                    "option_id": opt_id,
                    "name": str(src_opt.get("name") or option_label(opt_id)),
                    "template": str(src_opt.get("template") or opt_id),
                    "applicability": "not_applicable",
                    "not_applicable_reason": src_opt.get("not_applicable_reason") or "不适用",
                    "status": "not_applicable",
                    "is_blocked_contender": False,
                    "total": None,
                    "total_range": None,
                    "components": {},
                    "original_currency_totals": {},
                    "metrics": {},
                    "scores": None,
                    "missing_required": [],
                    "assumptions": [],
                }
            )

    reco_id = cc.get("recommended_option_id")
    applicable = [o for o in norm_options if o["applicability"] == "applicable"]
    reco = next((o for o in applicable if o["option_id"] == reco_id), None) if reco_id else None

    rec_status = str(
        cc.get("recommendation_status")
        or (
            "blocked_incomplete"
            if reco is None
            else ("conditional" if cc.get("blocked_contenders") else ("estimated_recommended" if reco["status"] == "estimated" else "recommended"))
        )
    )

    summary = dict(cc.get("recommendation_summary") or {})
    if not summary.get("headline_zh"):
        if reco is not None:
            summary["headline_zh"] = (
                f"推荐方案「{reco['name']}」，估算总额 {fmt_settlement_money(reco['total'], settlement)}。"
            )
        else:
            summary["headline_zh"] = "当前无完整可推荐方案（blocked_incomplete），所有适用方案均存在缺失必选费用或参数，请补全后再做正式推荐。"
    if not summary.get("reasons_zh"):
        if reco is not None and reco.get("assumptions"):
            summary["reasons_zh"] = [zh_assumption(a) for a in reco["assumptions"][:3]]
        elif reco is None:
            summary["reasons_zh"] = [
                f"「{o['name']}」缺失：{'、'.join(missing_required_label(m) for m in o['missing_required'])}"
                for o in applicable
                if o.get("missing_required")
            ]

    return {
        "settlement_currency": settlement,
        "priority_profile": priority,
        "weights": weights,
        "recommendation_status": rec_status,
        "recommended_option_id": reco_id if reco is not None else None,
        "recommendation_summary": summary,
        "blocked_contenders": list(cc.get("blocked_contenders") or []),
        "fx_rates_used": list(cc.get("fx_rates_used") or []),
        "options": norm_options,
        "applicable": applicable,
        "not_applicable": [o for o in norm_options if o["applicability"] != "applicable"],
        "reco": reco,
    }


def _build_render_context(bundle: dict[str, Any]) -> dict[str, Any]:
    working = adapt_bundle_v1_to_v2(bundle)
    trip = working.get("trip") or {}
    cc = _normalize_cc(working)
    settlement = cc["settlement_currency"]
    daily_plans = [d for d in (working.get("daily_plans") or []) if isinstance(d, dict)]

    # Travel regions & border crossing gates
    travel_regions = list(trip.get("travel_regions") or [])
    if not travel_regions:
        places = [trip.get("origin"), *(trip.get("destinations") or [])]
        valid_places = [p for p in places if isinstance(p, dict) and p.get("jurisdiction")]
        travel_regions = derive_travel_regions(valid_places) if valid_places else ["mainland_china"]

    bc_trip = trip.get("border_crossing") if isinstance(trip.get("border_crossing"), dict) else {}
    has_border_crossing = str(bc_trip.get("type") or "none") != "none"
    if not has_border_crossing:
        for opt in working.get("transport_options") or []:
            if not isinstance(opt, dict) or opt.get("applicability") == "not_applicable":
                continue
            for leg in opt.get("legs") or []:
                if not isinstance(leg, dict):
                    continue
                lbc = leg.get("border_crossing")
                if isinstance(lbc, dict) and str(lbc.get("type") or "none") != "none":
                    has_border_crossing = True
                    break
                if (
                    isinstance(leg.get("origin"), dict)
                    and isinstance(leg.get("destination"), dict)
                    and leg["origin"].get("jurisdiction")
                    and leg["destination"].get("jurisdiction")
                    and derive_border_crossing(leg["origin"], leg["destination"])["type"] != "none"
                ):
                    has_border_crossing = True
                    break

    is_overseas = (TRAVEL_REGION_OVERSEAS in travel_regions) or has_border_crossing

    # Multi-currency FX gate
    has_fx = bool(cc["fx_rates_used"]) or any(
        any(cur != settlement for cur in (o.get("original_currency_totals") or {}))
        for o in cc["applicable"]
    )

    # Multi-timezone gate
    day_tzs = {str(d.get("timezone")) for d in daily_plans if d.get("timezone")}
    item_tz_override = any(
        isinstance(it, dict) and it.get("timezone") and it.get("timezone") != d.get("timezone")
        for d in daily_plans
        for it in (d.get("timeline") or [])
    )
    multi_tz = len(day_tzs) > 1 or is_overseas or item_tz_override

    # Conditional Page 2b gate: append ONLY IF reco exists AND (has_fx OR len(reco.components) > 6)
    reco = cc["reco"]
    need_ledger = (reco is not None) and (has_fx or len(reco.get("components") or {}) > 6)

    # Conditional Page 4.5 gate: append ONLY IF travel_prep present and non-empty
    tp_raw = working.get("travel_prep")
    travel_prep = tp_raw if isinstance(tp_raw, dict) and bool(tp_raw) else None

    # Fact pool lookup maps
    sources_by_id = {
        str(s.get("id")): s
        for s in (working.get("sources") or [])
        if isinstance(s, dict) and s.get("id")
    }
    hotels_by_id = {
        str(h.get("id")): h
        for h in (working.get("hotels") or [])
        if isinstance(h, dict) and h.get("id")
    }
    tickets_by_id = {
        str(t.get("id")): t
        for t in (working.get("tickets") or [])
        if isinstance(t, dict) and t.get("id")
    }
    routes_by_id = {
        str(r.get("id")): r
        for r in (working.get("routes") or [])
        if isinstance(r, dict) and r.get("id")
    }
    vehicles_by_id = {
        str(v.get("id")): v
        for v in (working.get("vehicles") or [])
        if isinstance(v, dict) and v.get("id")
    }
    options_by_id = {
        str(o.get("id")): o
        for o in (working.get("transport_options") or [])
        if isinstance(o, dict) and o.get("id")
    }

    primary_option_id = working.get("daily_plan_option_id") or cc["recommended_option_id"]
    primary_option = options_by_id.get(str(primary_option_id)) if primary_option_id else None
    primary_legs = list((primary_option or {}).get("legs") or [])
    primary_legs_by_id = {
        str(lg.get("id")): lg
        for lg in primary_legs
        if isinstance(lg, dict) and lg.get("id")
    }
    all_legs_by_id = {
        str(lg.get("id")): lg
        for opt in options_by_id.values()
        for lg in (opt.get("legs") or [])
        if isinstance(lg, dict) and lg.get("id")
    }

    # Index energy_plan.v2 leg entries by day_index, leg_id, route_id
    energy_leg_by_id: dict[str, dict[str, Any]] = {}
    energy_leg_by_route: dict[str, dict[str, Any]] = {}
    energy_legs_by_day: dict[int, list[dict[str, Any]]] = {}
    raw_ep = working.get("energy_plan")
    if isinstance(raw_ep, dict) and raw_ep.get("schema_version") == "energy_plan.v2":
        for opt_ep in raw_ep.get("options") or []:
            if not isinstance(opt_ep, dict):
                continue
            if primary_option_id and str(opt_ep.get("option_id")) != str(primary_option_id):
                continue
            for veh_ep in opt_ep.get("vehicles") or []:
                if not isinstance(veh_ep, dict):
                    continue
                for leg_ep in veh_ep.get("legs") or []:
                    if not isinstance(leg_ep, dict):
                        continue
                    if leg_ep.get("leg_id"):
                        energy_leg_by_id[str(leg_ep["leg_id"])] = leg_ep
                    if leg_ep.get("route_id"):
                        energy_leg_by_route[str(leg_ep["route_id"])] = leg_ep
                    if leg_ep.get("day_index") not in (None, ""):
                        energy_legs_by_day.setdefault(int(leg_ep["day_index"]), []).append(leg_ep)

    # Identify final rental leg of primary option (for return-refuel reminder fallback)
    last_rental_leg_id: str | None = None
    last_rental_route_id: str | None = None
    for lg in primary_legs:
        if isinstance(lg, dict) and lg.get("mode") == "rental_car":
            last_rental_leg_id = str(lg.get("id") or "") or last_rental_leg_id
            last_rental_route_id = str(lg.get("route_id") or "") or last_rental_route_id

    return {
        "working": working,
        "trip": trip,
        "cc": cc,
        "settlement": settlement,
        "daily_plans": daily_plans,
        "travel_regions": travel_regions,
        "border_crossing": bc_trip,
        "has_border_crossing": has_border_crossing,
        "is_overseas": is_overseas,
        "has_fx": has_fx,
        "multi_tz": multi_tz,
        "need_ledger": need_ledger,
        "travel_prep": travel_prep,
        "sources_by_id": sources_by_id,
        "hotels_by_id": hotels_by_id,
        "tickets_by_id": tickets_by_id,
        "routes_by_id": routes_by_id,
        "vehicles_by_id": vehicles_by_id,
        "options_by_id": options_by_id,
        "primary_option_id": primary_option_id,
        "primary_option": primary_option,
        "primary_legs": primary_legs,
        "primary_legs_by_id": primary_legs_by_id,
        "all_legs_by_id": all_legs_by_id,
        "energy_leg_by_id": energy_leg_by_id,
        "energy_leg_by_route": energy_leg_by_route,
        "energy_legs_by_day": energy_legs_by_day,
        "last_rental_leg_id": last_rental_leg_id,
        "last_rental_route_id": last_rental_route_id,
    }


def _lodging_display(day: dict[str, Any], ctx: dict[str, Any]) -> tuple[str, str, str, str]:
    """Return (type_label, name_zh, local_name, address_note) for a day's lodging."""
    lg = day.get("lodging") if isinstance(day.get("lodging"), dict) else {}
    ltype = str(lg.get("type") or "")
    type_label = LODGING_TYPE_LABELS.get(ltype, "住宿")

    if ltype == "hotel":
        hotel = ctx["hotels_by_id"].get(str(lg.get("hotel_id") or ""))
        name_zh = display(
            lg.get("name") or (hotel or {}).get("name_zh") or (hotel or {}).get("name"),
            "已选酒店",
        )
        local_name = display(lg.get("local_name") or (hotel or {}).get("local_name"), "") if ctx["is_overseas"] else ""
        addr = display(lg.get("address") or (hotel or {}).get("address"), "")
        if hotel and hotel.get("includes_early_checkin_night") is True:
            addr = (f"{addr} · " if addr else "") + "含早到提前入住夜"
        return type_label, name_zh, local_name, addr

    if ltype == "in_transit":
        tkt_id = lg.get("ticket_id")
        if not tkt_id and lg.get("leg_id"):
            leg = ctx["primary_legs_by_id"].get(str(lg["leg_id"])) or ctx["all_legs_by_id"].get(str(lg["leg_id"]))
            if leg:
                tkt_id = leg.get("ticket_id")
        tkt = ctx["tickets_by_id"].get(str(tkt_id or ""))
        fallback = f"过夜班次 {tkt.get('service_no')}" if tkt and tkt.get("service_no") else "过夜交通途中"
        name_zh = display(lg.get("name") or lg.get("reason"), fallback)
        return type_label, name_zh, "", display(lg.get("notes"), "")

    if ltype == "return_home":
        name_zh = display(lg.get("name"), "当日返程抵家（无需酒店）")
        return type_label, name_zh, "", ""

    if ltype == "self_arranged":
        name_zh = display(lg.get("name"), "自行安排住宿")
        reason = display(lg.get("reason"), "")
        return type_label, name_zh, "", reason

    return type_label, display(lg.get("name"), "待定"), "", display(lg.get("address"), "")


# ---------------------------------------------------------------------------
# Section 1: Dual-Column Editorial Overview
# ---------------------------------------------------------------------------


def _overview_pages(ctx: dict[str, Any]) -> list[tuple[str, str, str]]:
    trip = ctx["trip"]
    cc = ctx["cc"]
    settlement = ctx["settlement"]
    reco = cc["reco"]
    is_overseas = ctx["is_overseas"]
    has_fx = ctx["has_fx"]
    multi_tz = ctx["multi_tz"]
    need_ledger = ctx["need_ledger"]
    travel_prep = ctx["travel_prep"]
    daily_plans = ctx["daily_plans"]

    # Build left rail dynamic blocks
    rail_extra = ""
    if is_overseas:
        regions = ctx["travel_regions"]
        region_val = "大陆 + 境外跨境" if ("mainland_china" in regions and "overseas" in regions) else "境外行程"
        bc_type = str(ctx["border_crossing"].get("type") or "none")
        bc_lbl = BORDER_CROSSING_LABELS.get(bc_type, bc_type)
        origin_tz = (trip.get("origin") or {}).get("timezone") if isinstance(trip.get("origin"), dict) else None
        dests = trip.get("destinations") or []
        dest_tz = dests[0].get("timezone") if (dests and isinstance(dests[0], dict)) else None
        tz_sub = bc_lbl
        if origin_tz and dest_tz and origin_tz != dest_tz:
            o_lbl, o_min = tz_utc_offset(origin_tz, trip.get("start_date"))
            d_lbl, d_min = tz_utc_offset(dest_tz, trip.get("start_date"))
            if o_min is not None and d_min is not None:
                diff_h = (d_min - o_min) / 60.0
                diff_str = f"{diff_h:+.0f}h" if diff_h.is_integer() else f"{diff_h:+.1f}h"
                tz_sub = f"{o_lbl} → {d_lbl}（{diff_str}）"
        rail_extra += (
            f'          <div class="c-rail-block">\n'
            f'            <label>区域与时差</label>\n'
            f'            <div class="c-rail-val">{esc(region_val)}</div>\n'
            f'            <div class="c-rail-sub">{esc(tz_sub)}</div>\n'
            f'          </div>\n'
        )
        if has_fx:
            fx_brief = " · ".join(
                f"{f.get('base')} {f.get('rate')}"
                for f in cc["fx_rates_used"][:4]
                if isinstance(f, dict) and f.get("base") and f.get("rate") is not None
            )
            rail_extra += (
                f'          <div class="c-rail-block">\n'
                f'            <label>结算币与参考汇率</label>\n'
                f'            <div class="c-rail-val">{esc(settlement)}</div>\n'
                f'            <div class="c-rail-sub">{esc(fx_brief or "按 FX Snapshot 折算")}</div>\n'
                f'          </div>\n'
            )
        # Dynamic cross-border tags derived from travel_prep / border_crossing (zero hardcoding)
        tags: list[str] = []
        if bc_type != "none":
            tags.append(bc_lbl)
        if travel_prep:
            for ea in (travel_prep.get("entry_advisories") or [])[:2]:
                if isinstance(ea, dict) and ea.get("title"):
                    tags.append(str(ea["title"])[:12])
            for da in (travel_prep.get("driving_advisories") or [])[:2]:
                if isinstance(da, dict):
                    j = str(da.get("jurisdiction_name") or da.get("jurisdiction") or "")
                    if j:
                        tags.append(f"{j}自驾核验")
        if tags:
            tag_spans = "".join(f"<span>{esc(t)}</span>" for t in tags[:4])
            rail_extra += (
                f'          <div class="c-rail-block">\n'
                f'            <label>跨境核验标签</label>\n'
                f'            <div class="c-rail-tags">{tag_spans}</div>\n'
                f'          </div>\n'
            )
    else:
        mode_note = "纯国内行程 · 含条件分项账本" if need_ledger else "纯国内 5 段标准版式"
        rail_extra += (
            f'          <div class="c-rail-block">\n'
            f'            <label>行程区域与币种</label>\n'
            f'            <div class="c-rail-val">中国大陆 · {esc(settlement)}</div>\n'
            f'            <div class="c-rail-sub">{esc(mode_note)}</div>\n'
            f'          </div>\n'
        )

    w = cc["weights"]
    prof_zh = PROFILE_LABELS.get(cc["priority_profile"], cc["priority_profile"])
    rail_extra += (
        f'          <div class="c-rail-block">\n'
        f'            <label>推荐偏好（{esc(prof_zh)}）</label>\n'
        f'            <div class="c-rail-sub">成本 {w.get("cost", 40)} / 耗时 {w.get("duration", 30)}<br>'
        f'中转 {w.get("transfers", 15)} / 驾驶 {w.get("driving_comfort", 15)}</div>\n'
        f'          </div>\n'
    )

    if reco is None:
        rail_extra += (
            f'          <div class="c-rail-block c-rail-warn">\n'
            f'            <label>推荐阻断预警</label>\n'
            f'            <div>全部 {len(cc["applicable"])} 个适用方案均缺少必选数据，暂无法正式推荐，详见成本看板。</div>\n'
            f'          </div>\n'
        )
    elif cc["blocked_contenders"]:
        first_bc = str(cc["blocked_contenders"][0].get("name") or cc["blocked_contenders"][0].get("option_id") or "")
        rail_extra += (
            f'          <div class="c-rail-block c-rail-warn">\n'
            f'            <label>条件推荐预警</label>\n'
            f'            <div>存在 {len(cc["blocked_contenders"])} 个未补全潜在竞争方案（{esc(truncate_visual(first_bc, 18))}），详见成本看板。</div>\n'
            f'          </div>\n'
        )

    days_cnt = int(trip.get("days") or len(daily_plans) or 1)
    nights_cnt = max(0, days_cnt - 1)
    origin_zh = place_name_zh(trip.get("origin"))
    dest_summary = display(
        trip.get("destination")
        or " / ".join(place_name_zh(d) for d in (trip.get("destinations") or []) if place_name_zh(d)),
        "目的地",
    )
    start_date = display(trip.get("start_date"), "")
    end_date = display(trip.get("end_date"), "")
    end_short = end_date[5:] if len(end_date) >= 10 else end_date

    # Recommendation banner
    if reco is not None:
        reco_tag = {
            "conditional": "条件推荐",
            "estimated_recommended": "区间估算推荐",
            "recommended": "综合推荐",
        }.get(cc["recommendation_status"], "综合推荐")
        sc = reco.get("scores")
        score_txt = f" · {float(sc['total']):.1f} 分" if isinstance(sc, dict) and sc.get("total") is not None else ""
        if reco.get("total_range"):
            tr = reco["total_range"]
            orig_span = (
                f"<span>区间 {esc(fmt_settlement_money(tr.get('min'), settlement))}–"
                f"{esc(fmt_settlement_money(tr.get('max'), settlement))}</span>"
            )
        elif has_fx and reco.get("original_currency_totals"):
            orig_span = f"<span>{esc(fmt_orig_totals(reco['original_currency_totals']))}</span>"
        else:
            orig_span = f"<span>{esc(settlement)} 单币种结算</span>"
        banner_html = (
            f'          <div class="c-reco-banner">\n'
            f'            <div><label>主推方案（{esc(reco_tag)}{esc(score_txt)}）</label><strong>{esc(reco["name"])}</strong></div>\n'
            f'            <div class="c-reco-amt"><label>估算总额</label><strong>{esc(fmt_settlement_money(reco["total"], settlement))}</strong>{orig_span}</div>\n'
            f'          </div>'
        )
    else:
        banner_html = (
            f'          <div class="c-reco-banner is-blocked">\n'
            f'            <div><label>推荐状态（blocked_incomplete）</label><strong>暂无可正式推荐方案 — 请补全缺失必选数据</strong></div>\n'
            f'            <div class="c-reco-amt"><label>适用方案</label><strong>{len(cc["applicable"])} 项待补齐</strong><span>详见成本对比看板</span></div>\n'
            f'          </div>'
        )

    reasons = list(cc["recommendation_summary"].get("reasons_zh") or [])
    if reco is not None:
        vs_cost = cc["recommendation_summary"].get("vs_lowest_cost")
        if vs_cost and len(reasons) < 3:
            reasons.append(str(vs_cost))
    lead_html = list_html(reasons[:4], "lead-list")

    # Schedule skeleton rows
    sched_rows: list[str] = []
    for day in daily_plans:
        bp = day.get("base_place") if isinstance(day.get("base_place"), dict) else {}
        bp_zh = display(bp.get("name_zh") or day.get("location"), "待定")
        bp_local = place_local_name(bp) if is_overseas else ""
        local_line = f"<div class='sub-local'>{esc(bp_local)}</div>" if bp_local else ""
        d_date = display(day.get("date"), "")
        d_mmdd = d_date[5:] if len(d_date) >= 10 else d_date
        tz_line = ""
        if multi_tz and day.get("timezone"):
            tz_short, _ = tz_utc_offset(day.get("timezone"), d_date)
            tz_line = f"<div class='sub-local'>{esc(tz_short)}</div>"
        lg_type_lbl, lg_name, _, _ = _lodging_display(day, ctx)
        sched_rows.append(
            f"<tr><td><strong>D{esc(display(day.get('day_index'), ''))}</strong>"
            f"<div class='sub-local'>{esc(d_mmdd)}</div>{tz_line}</td>"
            f"<td><strong>{esc(bp_zh)}</strong>{local_line}</td>"
            f"<td><span class='pill-muted'>{esc(lg_type_lbl)}</span> {esc(lg_name)}</td></tr>"
        )

    # Dynamic TOC note (zero overseas/FX/Travel Prep leakage on pure Mainland China)
    toc_parts = ["总览", "2×2 成本看板" + ("（+ 主推方案分项账本）" if need_ledger else ""), "双栏每日计划", "住宿总览"]
    if travel_prep:
        toc_parts.append("出发前跨境核对清单（条件页）")
    toc_parts.append("风险与来源索引")
    toc_prefix = "页序（标准 5 段）：" if (not is_overseas and not need_ledger and not travel_prep) else "页序："
    toc_note = toc_prefix + " → ".join(toc_parts) + "。"

    # Split schedule table onto a continuation page only if trip has > 10 days
    max_first_page_days = 10
    first_rows = sched_rows[:max_first_page_days]
    overflow_rows = sched_rows[max_first_page_days:]

    region_col = "核心地区（双语）" if is_overseas else "当日地区"
    overview_body = f"""      <div class="c-split-overview">
        <aside class="c-rail">
          <div class="c-rail-brand">TRAVEL MASTER v2</div>
          <div class="c-rail-block">
            <label>行程周期</label>
            <div class="c-rail-big">{days_cnt} 天 {nights_cnt} 晚</div>
            <div class="c-rail-sub">{esc(start_date)} 至 {esc(end_short)}</div>
          </div>
          <div class="c-rail-block">
            <label>同行与房间</label>
            <div class="c-rail-val">{esc(display(trip.get('travelers'), '1'))} 人 · {esc(display(trip.get('rooms'), '1'))} 间房</div>
          </div>
{rail_extra}        </aside>
        <div class="c-main">
          <h1 class="c-title">{esc(display(trip.get('title'), '旅行方案'))}</h1>
          <div class="c-subtitle">{esc(origin_zh)} → {esc(dest_summary)} | {esc(start_date)} 至 {esc(end_date)}</div>
{banner_html}
          {lead_html}
          <h2 class="section-title">日程骨架</h2>
          <table class="compact-table">
            <thead><tr><th style="width:18%">日程</th><th style="width:42%">{region_col}</th><th style="width:40%">晚间住宿状态</th></tr></thead>
            <tbody>{''.join(first_rows)}</tbody>
          </table>
          <p class="source-note">{esc(toc_note)}</p>
        </div>
      </div>"""

    pages: list[tuple[str, str, str]] = [("overview", overview_body, "overview")]
    for idx in range(0, len(overflow_rows), 16):
        chunk = overflow_rows[idx : idx + 16]
        c_num = (idx // 16) + 2
        cont_body = f"""      <h1 class="page-title">日程骨架（续 {c_num}）</h1>
      <table class="compact-table">
        <thead><tr><th style="width:18%">日程</th><th style="width:42%">{region_col}</th><th style="width:40%">晚间住宿状态</th></tr></thead>
        <tbody>{''.join(chunk)}</tbody>
      </table>"""
        pages.append((f"overview-cont-{c_num}", cont_body, "overview"))
    return pages


# ---------------------------------------------------------------------------
# Section 2: 2x2 Transport Option Comparison Dashboard + Conditional Page 2b
# ---------------------------------------------------------------------------


def _fx_source_summary(cc: dict[str, Any], sources_by_id: dict[str, dict[str, Any]]) -> str:
    fx_used = cc["fx_rates_used"]
    if not fx_used:
        return ""
    dates = sorted({str(f.get("rate_date")) for f in fx_used if isinstance(f, dict) and f.get("rate_date")})
    providers = sorted(
        {
            str((sources_by_id.get(str(f.get("source_id") or "")) or {}).get("provider") or "")
            for f in fx_used
            if isinstance(f, dict)
        }
        - {""}
    )
    meta_parts = [*dates[:1], *providers[:2]]
    meta_label = f"（{' · '.join(meta_parts)}）" if meta_parts else ""
    pairs = "，".join(
        f"1 {f.get('base')} = {f.get('rate')} {f.get('quote')}"
        for f in fx_used
        if isinstance(f, dict) and f.get("base") and f.get("quote") and f.get("rate") is not None
    )
    return f"FX Snapshot 参考汇率{meta_label}：{pairs}（零隐性汇差，先科目舍入后累加）。"


def _cost_dashboard_pages(ctx: dict[str, Any]) -> list[tuple[str, str, str]]:
    cc = ctx["cc"]
    settlement = ctx["settlement"]
    applicable = cc["applicable"]
    not_app = cc["not_applicable"]
    reco = cc["reco"]
    has_fx = ctx["has_fx"]
    need_ledger = ctx["need_ledger"]

    pages: list[tuple[str, str, str]] = []
    card_chunks = [
        applicable[i : i + MAX_APPLICABLE_CARDS_PER_PAGE]
        for i in range(0, len(applicable), MAX_APPLICABLE_CARDS_PER_PAGE)
    ] or [[]]

    for c_idx, chunk in enumerate(card_chunks, start=1):
        cards_html: list[str] = []
        for opt in chunk:
            st_lbl, st_cls = STATUS_LABELS.get(opt["status"], (opt["status"], "st-na"))
            m = opt.get("metrics") or {}
            sc = opt.get("scores")
            is_reco = reco is not None and opt["option_id"] == reco["option_id"]
            is_bc = bool(opt.get("is_blocked_contender"))
            card_cls = "b-opt-card is-reco" if is_reco else ("b-opt-card is-bc" if is_bc else "b-opt-card")

            if isinstance(sc, dict) and sc.get("badges"):
                badge_list = list(sc["badges"])[:3]
            elif is_bc:
                badge_list = ["Blocked Contender"]
            else:
                badge_list = []
            badges_html = "".join(f"<span class='tag-mini'>{esc(b)}</span>" for b in badge_list)

            comp_order = {k: idx for idx, k in enumerate(CANONICAL_COMPONENTS)}
            sorted_comp = sorted(
                (opt.get("components") or {}).items(),
                key=lambda kv: (-parse_decimal(kv[1]), comp_order.get(kv[0], 99)),
            )
            top_items = sorted_comp[:6]
            rest = sorted_comp[6:]
            comp_lines = "".join(
                f"<div class='b-kv'><span>{esc(component_label(k))}</span><b>{esc(fmt_settlement_money(v, settlement))}</b></div>"
                for k, v in top_items
            )
            if rest:
                rest_sum = sum((parse_decimal(v) for _, v in rest), Decimal("0"))
                ledger_hint = "（详见下页主推账本）" if (is_reco and need_ledger) else ""
                comp_lines += (
                    f"<div class='b-kv muted'><span>其余 {len(rest)} 项{ledger_hint}</span>"
                    f"<b>{esc(fmt_settlement_money(rest_sum, settlement))}</b></div>"
                )
            if not comp_lines:
                comp_lines = "<div class='b-kv muted'><span>暂无已核算费用科目</span><b>—</b></div>"

            if opt["status"] != "incomplete":
                price_line = fmt_settlement_money(opt["total"], settlement)
            elif opt["total"] not in (None, ""):
                price_line = f"≥ {fmt_settlement_money(opt['total'], settlement)}"
            else:
                price_line = "待补全"

            if opt.get("total_range"):
                tr = opt["total_range"]
                sub_price = (
                    f"估算区间 {fmt_settlement_money(tr.get('min'), settlement)}–"
                    f"{fmt_settlement_money(tr.get('max'), settlement)}"
                )
            elif opt["status"] == "incomplete":
                sub_price = "仅已知下界（含缺失必选费用）"
            elif has_fx and opt.get("original_currency_totals"):
                sub_price = fmt_orig_totals(opt["original_currency_totals"])
            else:
                sub_price = f"{settlement} 单币种估算"

            if isinstance(sc, dict) and sc.get("total") is not None:
                sc_val = max(0.0, min(100.0, float(sc["total"])))
                score_bar = (
                    f"<div class='b-score-bar'><div style='width:{sc_val:.1f}%'></div></div>"
                    f"<span class='b-score-num'>{sc_val:.1f}分</span>"
                )
            else:
                score_bar = "<span class='warn-text' style='font-size:7.6pt;font-weight:600'>不参与正式评分</span>"

            if opt.get("missing_required"):
                miss_text = "；".join(missing_required_label(x) for x in opt["missing_required"])
                miss_html = f"<div class='b-card-warn'><b>缺项：</b>{esc(truncate_visual(miss_text, 96))}</div>"
            elif opt.get("assumptions"):
                first_assump = zh_assumption(opt["assumptions"][0])
                miss_html = f"<div class='b-card-note'>{esc(truncate_visual(first_assump, 102))}</div>"
            else:
                miss_html = ""

            d2d = fmt_min(m.get("door_to_door_min"))
            tr_cnt = int(m.get("transfer_count") or 0)
            self_tr = int(m.get("self_transfer_count") or 0)
            tr_txt = f"{tr_cnt}次" + ("(含自助)" if self_tr else "")
            fat_txt = FATIGUE_LABELS.get(str(m.get("driving_fatigue") or "none"), str(m.get("driving_fatigue") or "—"))

            cards_html.append(
                f"<div class='{card_cls}'>"
                f"<div class='b-card-top'>"
                f"  <div><span class='st-pill {st_cls}'>{esc(st_lbl)}</span> {badges_html}</div>"
                f"  <div class='b-card-score'>{score_bar}</div>"
                f"</div>"
                f"<div class='b-card-title'>{esc(opt['name'])}</div>"
                f"<div class='b-card-price'>{esc(price_line)}<span>{esc(sub_price)}</span></div>"
                f"<div class='b-card-metrics'>"
                f"  <div><label>门到门</label><b>{esc(d2d)}</b></div>"
                f"  <div><label>中转</label><b>{esc(tr_txt)}</b></div>"
                f"  <div><label>驾驶疲劳</label><b>{esc(fat_txt)}</b></div>"
                f"</div>"
                f"<div class='b-card-comps'>{comp_lines}</div>"
                f"{miss_html}"
                f"</div>"
            )

        na_block = ""
        if not_app and c_idx == len(card_chunks):
            na_strip = "；".join(
                f"「{o['name']}」（{display(o.get('not_applicable_reason'), '不适用')}）"
                for o in not_app
            )
            na_block = f"<div class='b-na-strip'><strong>已淘汰方案（not_applicable）：</strong>{esc(na_strip)}</div>"

        if has_fx:
            note_txt = _fx_source_summary(cc, ctx["sources_by_id"])
            if need_ledger:
                note_txt += " 主推方案完整分项多币种账本见下一页。"
        elif need_ledger and reco is not None:
            note_txt = (
                f"单币种 {settlement} 确定性计价（主推方案含 {len(reco['components'])} 项非零科目，"
                "完整分项审计账本见下一页）。"
            )
        else:
            note_txt = f"单币种 {settlement} 确定性计价（全部非零科目已完整展示于上方对比卡片）。"

        headline = cc["recommendation_summary"]["headline_zh"]
        if reco is None:
            alert_html = (
                f'<div class="alert-danger"><strong>推荐阻断（blocked_incomplete）：</strong>{esc(headline)}</div>'
            )
        elif cc["recommendation_status"] == "conditional":
            alert_html = f'<div class="alert-warn"><strong>条件推荐结论：</strong>{esc(headline)}</div>'
        else:
            alert_html = f'<div class="alert-info"><strong>核心结论：</strong>{esc(headline)}</div>'

        suffix = f" ({c_idx}/{len(card_chunks)})" if len(card_chunks) > 1 else ""
        grid_html = (
            f'<div class="b-card-grid">{"".join(cards_html)}</div>'
            if cards_html
            else '<p class="empty">暂无适用交通方案。</p>'
        )
        body = f"""      <h1 class="page-title">交通与成本对比看板{suffix}</h1>
      {alert_html}
      {grid_html}
      {na_block}
      <p class="source-note">{esc(note_txt)}</p>"""
        pages.append((f"costs-{c_idx}", body, "costs"))

    return pages


def _derive_fx_component_orig(
    ctx: dict[str, Any],
    reco: dict[str, Any],
) -> dict[str, list[tuple[Decimal, str]]]:
    """Best-effort derivation of per-component original currency amounts for Page 2b FX audit ledger."""
    # Optional direct hook if provided by caller
    raw_override = reco.get("original_currency_components")
    if isinstance(raw_override, dict):
        parsed: dict[str, list[tuple[Decimal, str]]] = {}
        for comp, items in raw_override.items():
            if isinstance(items, list):
                parsed[comp] = [(parse_decimal(a), validate_currency(c)) for a, c in items]
            elif isinstance(items, dict):
                parsed[comp] = [(parse_decimal(a), validate_currency(c)) for c, a in items.items()]
        return parsed

    working = ctx["working"]
    opt = ctx["options_by_id"].get(reco["option_id"])
    if not isinstance(opt, dict):
        return {}

    trip = ctx["trip"]
    travelers = int(trip.get("travelers") or 1)
    rooms_default = int(trip.get("rooms") or 1)
    days = int(trip.get("days") or len(ctx["daily_plans"]) or 1)
    settlement = ctx["settlement"]
    cost_inputs = working.get("cost_inputs") or {}

    def _ci_get(key: str) -> Any:
        by_opt = cost_inputs.get("by_option")
        if isinstance(by_opt, dict) and isinstance(by_opt.get(reco["option_id"]), dict):
            if cost_inputs["by_option"][reco["option_id"]].get(key) is not None:
                return cost_inputs["by_option"][reco["option_id"]][key]
        return cost_inputs.get(key)

    buckets: dict[str, dict[str, Decimal]] = {}

    def _add(comp: str, amt: Decimal, cur: str) -> None:
        if amt == 0:
            return
        cur_u = validate_currency(cur)
        buckets.setdefault(comp, {})
        buckets[comp][cur_u] = buckets[comp].get(cur_u, Decimal("0")) + amt

    # Tickets & routes from legs + driving distance tracking
    driving_dist_by_veh: dict[str, Decimal] = {}
    rental_veh_ids: set[str] = set()
    driving_legs: list[dict[str, Any]] = []
    rental_legs: list[dict[str, Any]] = []
    unpriced_hub_legs = 0
    explicit_in_dest_non_driving = 0

    for leg in opt.get("legs") or []:
        if not isinstance(leg, dict):
            continue
        role = str(leg.get("role") or "")
        mode = str(leg.get("mode") or "")
        comp_target = "hub_transfers" if role in ("airport_transfer", "station_transfer") else (
            "local_transit" if role == "in_destination" else "tickets"
        )
        t_id = leg.get("ticket_id")
        r_id = leg.get("route_id")
        leg_priced = False
        if t_id and str(t_id) in ctx["tickets_by_id"]:
            tkt = ctx["tickets_by_id"][str(t_id)]
            cnt = int(tkt.get("count") if tkt.get("count") not in (None, "") else travelers)
            if tkt.get("fare_status") == "reference_range" and isinstance(tkt.get("fare_range"), dict):
                if tkt.get("fare") is not None:
                    a, c = parse_money(tkt["fare"])
                    _add(comp_target, a * cnt, c)
                else:
                    fr = tkt["fare_range"]
                    mid = (parse_decimal(fr["min"]) + parse_decimal(fr["max"])) / Decimal("2")
                    _add(comp_target, mid * cnt, str(fr["currency"]))
                leg_priced = True
            elif tkt.get("fare_status") != "pass_covered" and tkt.get("fare") is not None:
                a, c = parse_money(tkt["fare"])
                _add(comp_target, a * cnt, c)
                leg_priced = True
            elif tkt.get("fare_status") == "pass_covered":
                leg_priced = True
            if tkt.get("taxes_included") is False and tkt.get("taxes_and_fees") is not None:
                ta, tc = parse_money(tkt["taxes_and_fees"])
                _add("ticket_taxes_and_baggage", ta * cnt, tc)
            fd = tkt.get("flight_details") if isinstance(tkt.get("flight_details"), dict) else {}
            bag = fd.get("checked_baggage") if isinstance(fd.get("checked_baggage"), dict) else {}
            if bag.get("included") is not True and bag.get("extra_fee") is not None:
                ba, bc = parse_money(bag["extra_fee"])
                bcnt = int(bag.get("count") if bag.get("count") not in (None, "") else cnt)
                _add("ticket_taxes_and_baggage", ba * bcnt, bc)

        if r_id and str(r_id) in ctx["routes_by_id"]:
            rt = ctx["routes_by_id"][str(r_id)]
            if mode in ("driving", "rental_car"):
                driving_legs.append(leg)
                if mode == "rental_car":
                    rental_legs.append(leg)
                dist = parse_decimal(rt.get("distance_km") or 0)
                vid = str(leg.get("vehicle_id") or "")
                if not vid and len(ctx["vehicles_by_id"]) == 1:
                    vid = next(iter(ctx["vehicles_by_id"]))
                if vid:
                    driving_dist_by_veh[vid] = driving_dist_by_veh.get(vid, Decimal("0")) + dist
                    if mode == "rental_car":
                        rental_veh_ids.add(vid)
                ts = str(rt.get("toll_status") or "")
                if ts in ("provided", "confirmed_zero") and rt.get("toll") is not None:
                    ta, tc = parse_money(rt["toll"])
                    _add("tolls", ta, tc)
                elif ts == "missing_estimate" and dist > 0:
                    tpk = _ci_get("toll_per_km")
                    if tpk is not None:
                        ra, rc = parse_money(tpk, default_currency=settlement)
                        _add("tolls", dist * ra, rc)
            else:
                if rt.get("fare") is not None:
                    fa, fc = parse_money(rt["fare"])
                    mult = int(rt["count"]) if rt.get("count") not in (None, "") else (
                        1 if (rt.get("per_person") is False or mode == "taxi_rideshare") else travelers
                    )
                    _add(comp_target, fa * mult, fc)
                    leg_priced = True

        if role in ("airport_transfer", "station_transfer") and not leg_priced:
            unpriced_hub_legs += 1
        if role == "in_destination" and mode not in ("driving", "rental_car"):
            explicit_in_dest_non_driving += 1

    # Unpriced hub transfer cost_inputs fallback
    if unpriced_hub_legs > 0:
        ht_leg = _ci_get("hub_transfer_per_leg") or _ci_get("airport_transfer_per_leg")
        ht_pp = _ci_get("hub_transfer_per_person")
        ht_lump = _ci_get("hub_transfers")
        if ht_leg is not None:
            a, c = parse_money(ht_leg, default_currency=settlement)
            _add("hub_transfers", a * unpriced_hub_legs, c)
        elif ht_pp is not None:
            a, c = parse_money(ht_pp, default_currency=settlement)
            _add("hub_transfers", a * travelers * unpriced_hub_legs, c)
        elif ht_lump is not None:
            a, c = parse_money(ht_lump, default_currency=settlement)
            _add("hub_transfers", a, c)

    # Driving energy
    for vid, dist in driving_dist_by_veh.items():
        veh = ctx["vehicles_by_id"].get(vid)
        if not veh or dist <= 0:
            continue
        try:
            resolved = resolve_vehicle_specs(veh)
            bucket = normalize_energy_bucket(resolved.get("energy_type"))
            if bucket == "ev" and resolved.get("charge_consumption_kwh_per_100km") and veh.get("charge_price_per_kwh"):
                cons = parse_decimal(resolved["charge_consumption_kwh_per_100km"])
                pa, pc = parse_money(veh["charge_price_per_kwh"], default_currency=settlement)
                _add("driving_energy", (dist / Decimal("100")) * cons * pa, pc)
            elif bucket != "ev" and resolved.get("fuel_consumption_l_per_100km") and veh.get("fuel_price_per_l"):
                cons = parse_decimal(resolved["fuel_consumption_l_per_100km"])
                pa, pc = parse_money(veh["fuel_price_per_l"], default_currency=settlement)
                _add("driving_energy", (dist / Decimal("100")) * cons * pa, pc)
        except ValueError:
            continue

    # Rental
    rental_days_from_terms = 0
    priced_rental = False
    for vid in sorted(rental_veh_ids):
        veh = ctx["vehicles_by_id"].get(vid)
        rt = (veh or {}).get("rental_terms") if isinstance(veh, dict) else None
        if isinstance(rt, dict) and rt.get("daily_rate") is not None:
            ra, rc = parse_money(rt["daily_rate"], default_currency=settlement)
            rdays = int(rt.get("rental_days") or _ci_get("rental_days") or days)
            rental_days_from_terms += rdays
            _add("rental", ra * rdays, rc)
            if rt.get("one_way_fee") is not None:
                oa, oc = parse_money(rt["one_way_fee"], default_currency=settlement)
                _add("rental", oa, oc)
            priced_rental = True
    if not priced_rental and (rental_legs or opt.get("template") in ("hsr_rental", "flight_rental")):
        r_rate = _ci_get("rental_per_day")
        if r_rate is not None:
            ra, rc = parse_money(r_rate, default_currency=settlement)
            rdays = int(_ci_get("rental_days") or days)
            _add("rental", ra * rdays, rc)

    # Hotels
    for hotel in working.get("hotels") or []:
        if not isinstance(hotel, dict):
            continue
        opt_ids = hotel.get("option_ids")
        if opt_ids and reco["option_id"] not in opt_ids:
            continue
        if hotel.get("nightly_rate") is not None:
            ha, hc = parse_money(hotel["nightly_rate"])
            nights = int(hotel.get("nights") or 1)
            rooms = int(hotel.get("rooms") or rooms_default)
            _add("hotels", ha * nights * rooms, hc)
        if hotel.get("extra_taxes_per_night") is not None:
            ea, ec = parse_money(hotel["extra_taxes_per_night"])
            nights = int(hotel.get("nights") or 1)
            mult = travelers if hotel.get("extra_taxes_per_person") is True else int(hotel.get("rooms") or rooms_default)
            _add("hotels", ea * nights * mult, ec)

    # Parking & Local transit
    p_rate = _ci_get("parking_per_day")
    if p_rate is not None and driving_legs:
        pa, pc = parse_money(p_rate, default_currency=settlement)
        p_days = _ci_get("parking_days")
        if p_days is None:
            if rental_days_from_terms > 0:
                p_days = rental_days_from_terms
            else:
                d_set = {lg.get("day_index") or lg.get("date") for lg in driving_legs if lg.get("day_index") or lg.get("date")}
                p_days = len(d_set) or len(driving_legs)
        _add("parking", pa * int(p_days), pc)

    lt_rate = _ci_get("local_transit_per_day")
    if lt_rate is not None and (not driving_legs and explicit_in_dest_non_driving == 0):
        la, lc = parse_money(lt_rate, default_currency=settlement)
        lt_days = int(_ci_get("local_transit_days") or days)
        _add("local_transit", la * lt_days, lc)

    # Passes & Fees
    for p in opt.get("passes") or []:
        if isinstance(p, dict) and p.get("cost") is not None:
            pa, pc = parse_money(p["cost"])
            qty = int(p["quantity"]) if p.get("quantity") not in (None, "") else (
                1 if p.get("kind") == "toll_pass" else travelers
            )
            _add("passes", pa * qty, pc)
    for fee in [*(working.get("trip_fees") or []), *(opt.get("option_fees") or [])]:
        if not isinstance(fee, dict) or fee.get("cost") is None:
            continue
        opt_ids = fee.get("option_ids")
        if opt_ids and reco["option_id"] not in opt_ids:
            continue
        fa, fc = parse_money(fee["cost"])
        mult = int(fee["quantity"]) if fee.get("quantity") not in (None, "") else (travelers if fee.get("per_person") else 1)
        _add("entry_and_option_fees", fa * mult, fc)

    # Meals & Misc
    meal_ci = _ci_get("meal_per_person_day")
    if meal_ci is not None:
        ma, mc = parse_money(meal_ci, default_currency=settlement)
        _add("meals", ma * travelers * days, mc)
    misc_ci = _ci_get("misc")
    if misc_ci is not None:
        xa, xc = parse_money(misc_ci, default_currency=settlement)
        _add("misc", xa, xc)

    # Verify each derived bucket converts to reco["components"][comp] cleanly
    fx_rates = working.get("fx_rates") or ctx["cc"]["fx_rates_used"]
    verified: dict[str, list[tuple[Decimal, str]]] = {}
    for comp, cur_map in buckets.items():
        if comp not in reco["components"]:
            continue
        expected = parse_decimal(reco["components"][comp])
        try:
            converted_sum = Decimal("0")
            for cur, amt in cur_map.items():
                conv, _ = convert_money({"amount": str(amt), "currency": cur}, settlement, fx_rates, quantize=False)
                converted_sum += conv
            if round_money_amount(converted_sum, settlement) == expected:
                verified[comp] = [(amt, cur) for cur, amt in sorted(cur_map.items())]
        except (FxRateMissingError, ValueError):
            continue
    return verified


def _ledger_pages(ctx: dict[str, Any]) -> list[tuple[str, str, str]]:
    if not ctx["need_ledger"]:
        return []
    cc = ctx["cc"]
    reco = cc["reco"]
    if reco is None:
        return []

    settlement = ctx["settlement"]
    has_fx = ctx["has_fx"]
    components = reco.get("components") or {}

    ordered_keys = [k for k in CANONICAL_COMPONENTS if k in components]
    for k in components:
        if k not in ordered_keys:
            ordered_keys.append(k)

    comp_sum = sum((parse_decimal(components[k]) for k in ordered_keys), Decimal("0"))
    reco_total_dec = parse_decimal(reco["total"]) if reco.get("total") not in (None, "") else comp_sum

    fx_rate_by_cur: dict[str, str] = {}
    for snap in cc["fx_rates_used"]:
        if isinstance(snap, dict) and snap.get("base") and snap.get("quote") and snap.get("rate") is not None:
            b = str(snap["base"]).upper()
            q = str(snap["quote"]).upper()
            if q == settlement:
                fx_rate_by_cur[b] = f"1 {b} = {snap['rate']} {q}"
            elif b == settlement:
                fx_rate_by_cur[q] = f"1 {b} = {snap['rate']} {q}（倒数）"

    ledger_rows: list[str] = []
    if has_fx:
        derived_orig = _derive_fx_component_orig(ctx, reco)
        for k in ordered_keys:
            val_str = components[k]
            raw_list = derived_orig.get(k)
            if raw_list:
                orig_disp = " + ".join(fmt_orig_money(amt, cur) for amt, cur in raw_list)
                rate_parts = sorted(
                    {fx_rate_by_cur.get(cur, f"{cur}→{settlement}") for _, cur in raw_list if cur != settlement}
                )
                rates_disp = " / ".join(rate_parts) if rate_parts else f"原币 {settlement}"
            else:
                orig_disp = "—"
                rates_disp = "见汇率快照"
            ledger_rows.append(
                f"<tr><td><strong>{esc(component_label(k))}</strong></td>"
                f"<td class='num'>{esc(orig_disp)}</td>"
                f"<td class='num muted'>{esc(rates_disp)}</td>"
                f"<td class='num'><strong>{esc(fmt_settlement_money(val_str, settlement))}</strong></td></tr>"
            )
        ledger_table = f"""      <table class="cost-table">
        <thead><tr><th style="width:27%">规范成本科目（13 科目体系）</th><th style="width:29%">原始币种报价</th><th style="width:22%">FX Snapshot 参考汇率</th><th style="width:22%">折算结算币（{esc(settlement)}）</th></tr></thead>
        <tbody>
          {''.join(ledger_rows)}
          <tr class="row-total"><td><strong>主推方案合计（先科目舍入后累加）</strong></td><td class="num"><strong>{esc(fmt_orig_totals(reco.get('original_currency_totals')))}</strong></td><td class="num muted">零隐性汇差</td><td class="num"><strong>{esc(fmt_settlement_money(reco_total_dec, settlement))}</strong></td></tr>
        </tbody>
      </table>"""
        page_title = "主推方案多币种分项审计账本（条件审计页）"
        intro_note = (
            "本页因涉及多币种折算或主推方案非零科目超过 6 项而自动展开，"
            "所有科目先按 FX Snapshot 全精度折算后舍入，再逐项累加，分项之和严格等于总额。"
        )
    else:
        for k in ordered_keys:
            val_dec = parse_decimal(components[k])
            pct = (val_dec / reco_total_dec * Decimal("100")) if reco_total_dec > 0 else Decimal("0")
            ledger_rows.append(
                f"<tr><td><strong>{esc(component_label(k))}</strong></td>"
                f"<td class='num'><strong>{esc(fmt_settlement_money(val_dec, settlement))}</strong></td>"
                f"<td class='num muted'>{pct:.1f}%</td></tr>"
            )
        ledger_table = f"""      <table class="cost-table">
        <thead><tr><th style="width:46%">规范成本科目（13 科目体系）</th><th style="width:30%">结算币金额（{esc(settlement)}）</th><th style="width:24%">占总额比例</th></tr></thead>
        <tbody>
          {''.join(ledger_rows)}
          <tr class="row-total"><td><strong>主推方案合计（分项求和严格对账）</strong></td><td class="num"><strong>{esc(fmt_settlement_money(reco_total_dec, settlement))}</strong></td><td class="num"><strong>100.0%</strong></td></tr>
        </tbody>
      </table>"""
        page_title = "主推方案分项审计账本（条件审计页）"
        intro_note = (
            f"本页因主推方案非零科目超过 6 项（共 {len(ordered_keys)} 项）而自动展开，"
            "确保每一笔非零成本科目完整可审计，且分项金额之和严格等于打印总价。"
        )

    # Runner-up deltas
    reco_min = int((reco.get("metrics") or {}).get("door_to_door_min") or 0)
    delta_rows: list[str] = []
    for opt in cc["applicable"]:
        if opt["option_id"] == reco["option_id"]:
            continue
        st_lbl, st_cls = STATUS_LABELS.get(opt["status"], (opt["status"], "st-na"))
        if opt.get("total") not in (None, ""):
            diff_dec = parse_decimal(opt["total"]) - reco_total_dec
            diff_money = fmt_signed_money(diff_dec, settlement)
        else:
            diff_money = "—"
        opt_min = (opt.get("metrics") or {}).get("door_to_door_min")
        if opt_min is not None:
            diff_m = int(opt_min) - reco_min
            diff_dur = f"+{fmt_min(diff_m)}" if diff_m > 0 else fmt_min(diff_m)
        else:
            diff_dur = "—"
        if opt.get("missing_required"):
            note = "缺项：" + "；".join(missing_required_label(x) for x in opt["missing_required"])
        elif opt.get("total_range"):
            tr = opt["total_range"]
            note = (
                f"区间 {fmt_settlement_money(tr.get('min'), settlement)}–"
                f"{fmt_settlement_money(tr.get('max'), settlement)}"
            )
        elif opt.get("assumptions"):
            note = zh_assumption(opt["assumptions"][0])
        else:
            note = "—"
        delta_rows.append(
            f"<tr><td><strong>{esc(opt['name'])}</strong> <span class='st-pill {st_cls}'>{esc(st_lbl)}</span></td>"
            f"<td class='num'>{esc(diff_money)}</td>"
            f"<td class='num'>{esc(diff_dur)}</td>"
            f"<td>{esc(note)}</td></tr>"
        )

    delta_section = ""
    if delta_rows:
        delta_section = f"""      <h2 class="section-title">2. 备选方案相对主推差额与缺项备忘</h2>
      <table class="cost-table">
        <thead><tr><th style="width:30%">备选方案</th><th style="width:15%">费用差额</th><th style="width:13%">耗时差额</th><th style="width:42%">区间 / 缺项 / 关键假设</th></tr></thead>
        <tbody>{''.join(delta_rows)}</tbody>
      </table>"""

    assump_list = [zh_assumption(a) for a in (reco.get("assumptions") or [])]
    assump_section = ""
    if assump_list:
        assump_section = (
            f'      <h2 class="section-title">{"3" if delta_rows else "2"}. 主推方案估算假设</h2>\n'
            f"      {list_html(assump_list, 'notes-list')}"
        )

    fx_footer_note = f'<p class="source-note">{esc(_fx_source_summary(cc, ctx["sources_by_id"]))}</p>' if has_fx else ""

    # Defensive pagination if runner-up deltas + assumptions are huge
    est_height_mm = (
        28.0
        + (len(ordered_keys) + 2) * 6.5
        + (16.0 + len(delta_rows) * 9.5 if delta_rows else 0.0)
        + (12.0 + sum(est_lines(a, 78) * 4.5 + 1.5 for a in assump_list) if assump_list else 0.0)
    )
    if est_height_mm <= 246.0:
        body = f"""      <h1 class="page-title">{page_title}</h1>
      <p class="source-note">{esc(intro_note)}</p>
      <h2 class="section-title" style="margin-top:2mm">1. 主推方案逐项对账：{esc(reco['name'])}</h2>
{ledger_table}
{delta_section}
{assump_section}
      {fx_footer_note}"""
        return [("costs-ledger", body, "costs costs-ledger")]

    # Split Section 2 & 3 onto continuation ledger page
    page1_body = f"""      <h1 class="page-title">{page_title} (1/2)</h1>
      <p class="source-note">{esc(intro_note)}</p>
      <h2 class="section-title" style="margin-top:2mm">1. 主推方案逐项对账：{esc(reco['name'])}</h2>
{ledger_table}
      {fx_footer_note}"""
    page2_body = f"""      <h1 class="page-title">{page_title} (2/2)</h1>
{delta_section}
{assump_section}"""
    return [
        ("costs-ledger", page1_body, "costs costs-ledger"),
        ("costs-ledger-2", page2_body, "costs costs-ledger"),
    ]


# ---------------------------------------------------------------------------
# Section 3: Daily Plans (Dual-Column + Boarding Pass + Compact / D{n} (续))
# ---------------------------------------------------------------------------


def _extract_day_flights(day: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
    """Derive boarding-pass flight card descriptors from canonical tickets[] and legs[]."""
    seen_tickets: set[str] = set()
    flights: list[dict[str, Any]] = []

    candidate_legs: list[dict[str, Any]] = []
    seen_leg_ids: set[str] = set()

    def _add_leg_id(lid: Any) -> None:
        if not lid:
            return
        lid_s = str(lid)
        if lid_s in seen_leg_ids:
            return
        leg = ctx["primary_legs_by_id"].get(lid_s) or ctx["all_legs_by_id"].get(lid_s)
        if leg:
            seen_leg_ids.add(lid_s)
            candidate_legs.append(leg)

    for lid in day.get("leg_ids") or []:
        _add_leg_id(lid)
    for item in day.get("timeline") or []:
        if isinstance(item, dict):
            _add_leg_id(item.get("leg_id"))

    def _build_card(tkt: dict[str, Any], leg: dict[str, Any] | None) -> dict[str, Any]:
        orig_hub = tkt.get("origin_hub") if isinstance(tkt.get("origin_hub"), dict) else {}
        dest_hub = tkt.get("destination_hub") if isinstance(tkt.get("destination_hub"), dict) else {}
        fd = tkt.get("flight_details") if isinstance(tkt.get("flight_details"), dict) else {}
        segments = fd.get("segments") if isinstance(fd.get("segments"), list) else []

        orig_iata = str(orig_hub.get("code") or (segments[0].get("origin_code") if segments and isinstance(segments[0], dict) else "") or "").strip()
        orig_term = str(orig_hub.get("terminal") or "").strip()
        from_code = f"{orig_iata} {orig_term}".strip() or place_name_zh(orig_hub)[:4] or "出发"

        dest_iata = str(dest_hub.get("code") or (segments[-1].get("destination_code") if segments and isinstance(segments[-1], dict) else "") or "").strip()
        dest_term = str(dest_hub.get("terminal") or "").strip()
        to_code = f"{dest_iata} {dest_term}".strip() or place_name_zh(dest_hub)[:4] or "抵达"

        dep_at = str(tkt.get("depart_at") or "")
        arr_at = str(tkt.get("arrive_at") or "")
        dep_hhmm = dep_at[11:16] if len(dep_at) >= 16 else ""
        arr_hhmm = arr_at[11:16] if len(arr_at) >= 16 else ""

        arrive_offset = ""
        if len(dep_at) >= 10 and len(arr_at) >= 10:
            try:
                delta = (date.fromisoformat(arr_at[:10]) - date.fromisoformat(dep_at[:10])).days
                if delta > 0:
                    arrive_offset = f"+{delta}天"
                elif delta < 0:
                    arrive_offset = f"{delta}天"
            except ValueError:
                pass

        dep_tz_lbl = iso_utc_offset_label(dep_at, orig_hub.get("timezone"))
        arr_tz_lbl = iso_utc_offset_label(arr_at, dest_hub.get("timezone"))
        show_tz = ctx["multi_tz"] or (bool(dep_tz_lbl and arr_tz_lbl) and dep_tz_lbl != arr_tz_lbl)

        stops = int(fd.get("stops") or (max(0, len(segments) - 1) if segments else 0))
        stops_lbl = "直飞" if stops == 0 else f"经停/中转 {stops} 次"
        dur_lbl = fmt_min(tkt.get("duration_min"))
        service_no = display(tkt.get("service_no"), "航班")
        carrier = str(tkt.get("carrier") or "").strip()
        fno_line = f"{service_no} · {stops_lbl} · {dur_lbl}"

        bag = fd.get("checked_baggage") if isinstance(fd.get("checked_baggage"), dict) else {}
        if bag.get("included") is True:
            allow = str(bag.get("allowance") or "").strip()
            bag_line = f"含托运 {allow}".strip() if allow else "含托运行李"
        elif bag.get("included") is False:
            ef = bag.get("extra_fee")
            if isinstance(ef, dict) and ef.get("amount") not in (None, ""):
                bag_line = f"不含托运 · 加购 {fmt_orig_money(ef['amount'], str(ef.get('currency') or ctx['settlement']))}"
            else:
                bag_line = "不含托运行李"
        else:
            bag_line = "托运行李待核验"
        if carrier:
            bag_line = f"{carrier} · {bag_line}"

        conn = leg.get("connection") if (isinstance(leg, dict) and isinstance(leg.get("connection"), dict)) else {}
        is_self_transfer = bool(fd.get("is_self_transfer") is True or conn.get("is_self_transfer") is True)
        self_transfer_note = ""
        if is_self_transfer:
            min_conn = conn.get("min_connection_min")
            self_transfer_note = (
                f"自助中转警示 · 需重提行李与值机（间隔 {min_conn}m）"
                if min_conn not in (None, "")
                else "自助中转警示 · 需重提行李与值机"
            )

        from_name = place_name_zh(orig_hub)
        if ctx["is_overseas"] and place_local_name(orig_hub):
            from_name = f"{from_name} · {place_local_name(orig_hub)}"
        to_name = place_name_zh(dest_hub)
        if ctx["is_overseas"] and place_local_name(dest_hub):
            to_name = f"{to_name} · {place_local_name(dest_hub)}"

        return {
            "from_code": from_code,
            "to_code": to_code,
            "depart_time": dep_hhmm,
            "arrive_time": arr_hhmm,
            "arrive_offset": arrive_offset,
            "depart_tz": dep_tz_lbl if show_tz else "",
            "arrive_tz": arr_tz_lbl if show_tz else "",
            "from_name": from_name,
            "to_name": to_name,
            "fno_line": fno_line,
            "bag_line": bag_line,
            "is_self_transfer": is_self_transfer,
            "self_transfer_note": self_transfer_note,
        }

    for leg in candidate_legs:
        t_id = leg.get("ticket_id")
        if not t_id or str(t_id) in seen_tickets:
            continue
        tkt = ctx["tickets_by_id"].get(str(t_id))
        if not tkt:
            continue
        if leg.get("mode") == "flight" or tkt.get("transport_type") == "flight":
            seen_tickets.add(str(t_id))
            flights.append(_build_card(tkt, leg))

    # Also check direct timeline ticket_ids in case a day didn't list leg_ids
    for item in day.get("timeline") or []:
        if not isinstance(item, dict):
            continue
        t_id = item.get("ticket_id")
        if not t_id or str(t_id) in seen_tickets:
            continue
        tkt = ctx["tickets_by_id"].get(str(t_id))
        if tkt and tkt.get("transport_type") == "flight":
            seen_tickets.add(str(t_id))
            flights.append(_build_card(tkt, None))

    return flights


def _render_boarding_strip(fc: dict[str, Any]) -> str:
    cls = "f-boarding is-self-transfer" if fc["is_self_transfer"] else "f-boarding"
    dep_tz_html = f" <em>{esc(fc['depart_tz'])}</em>" if fc["depart_tz"] else ""
    arr_tz_html = f" <em>{esc(fc['arrive_tz'])}</em>" if fc["arrive_tz"] else ""
    arr_off_html = f"<b>{esc(fc['arrive_offset'])}</b>" if fc["arrive_offset"] else ""
    st_alert = (
        f"<div class='f-bp-alert'><span class='badge-danger'>{esc(fc['self_transfer_note'])}</span></div>"
        if fc["is_self_transfer"]
        else ""
    )
    return (
        f'          <div class="{cls}">\n'
        f'            <div class="f-bp-end">\n'
        f'              <div class="f-bp-code">{esc(fc["from_code"])} <span>{esc(fc["depart_time"])}</span>{dep_tz_html}</div>\n'
        f'              <div class="f-bp-name">{esc(fc["from_name"])}</div>\n'
        f"            </div>\n"
        f'            <div class="f-bp-mid">\n'
        f'              <div class="f-bp-fno">{esc(fc["fno_line"])}</div>\n'
        f'              <div class="f-bp-line">───── ✈ ─────</div>\n'
        f'              <div class="f-bp-bag">{esc(fc["bag_line"])}</div>\n'
        f"              {st_alert}\n"
        f"            </div>\n"
        f'            <div class="f-bp-end right">\n'
        f'              <div class="f-bp-code">{esc(fc["to_code"])} <span>{esc(fc["arrive_time"])}{arr_off_html}</span>{arr_tz_html}</div>\n'
        f'              <div class="f-bp-name">{esc(fc["to_name"])}</div>\n'
        f"            </div>\n"
        f"          </div>"
    )


def _day_energy_display(day: dict[str, Any], ctx: dict[str, Any]) -> tuple[str, str]:
    """Return (energy_conclusion_text, optional_return_refuel_reminder_text) for a day's left rail."""
    energy = day.get("energy") if isinstance(day.get("energy"), dict) else {}
    driving = day.get("driving") if isinstance(day.get("driving"), dict) else {}
    conclusion = display(energy.get("conclusion"), "不适用（无自驾段）")

    # Find matching energy_plan.v2 legs for this day
    day_idx = day.get("day_index")
    matched_ep_legs: list[dict[str, Any]] = []
    seen_ep: set[int] = set()
    for lid in [*(day.get("leg_ids") or []), *(driving.get("leg_ids") or [])]:
        ep = ctx["energy_leg_by_id"].get(str(lid))
        if ep is not None and id(ep) not in seen_ep:
            seen_ep.add(id(ep))
            matched_ep_legs.append(ep)
    for rid in [driving.get("route_id"), *(driving.get("route_ids") or [])]:
        if rid:
            ep = ctx["energy_leg_by_route"].get(str(rid))
            if ep is not None and id(ep) not in seen_ep:
                seen_ep.add(id(ep))
                matched_ep_legs.append(ep)
    if day_idx not in (None, ""):
        for ep in ctx["energy_legs_by_day"].get(int(day_idx), []):
            if id(ep) not in seen_ep:
                seen_ep.add(id(ep))
                matched_ep_legs.append(ep)

    reminder = ""
    for ep in matched_ep_legs:
        if ep.get("return_refuel_reminder") is True:
            reminder = "还车满油/满电提醒：还车前请核验油量/电量政策并完成补能。"
            break
    if not reminder and energy.get("return_refuel_reminder") is True:
        reminder = "还车满油/满电提醒：还车前请核验油量/电量政策并完成补能。"
    if not reminder and (ctx["last_rental_leg_id"] or ctx["last_rental_route_id"]):
        day_lids = {str(x) for x in [*(day.get("leg_ids") or []), *(driving.get("leg_ids") or [])] if x}
        day_rids = {str(x) for x in [driving.get("route_id"), *(driving.get("route_ids") or [])] if x}
        if (ctx["last_rental_leg_id"] and ctx["last_rental_leg_id"] in day_lids) or (
            ctx["last_rental_route_id"] and ctx["last_rental_route_id"] in day_rids
        ):
            reminder = "还车满油/满电提醒：末段租车行程，还车前请核验满油/满电政策并补能。"

    return conclusion, reminder


def _render_timeline_item(item: dict[str, Any], day: dict[str, Any], ctx: dict[str, Any]) -> tuple[str, float]:
    time_str = display(item.get("time"), "")
    tz_sub = ""
    if ctx["multi_tz"]:
        parts: list[str] = []
        item_tz = item.get("timezone")
        if item_tz and item_tz != day.get("timezone"):
            tz_short, _ = tz_utc_offset(item_tz, day.get("date"))
            parts.append(tz_short)
        day_off = item.get("day_offset")
        if day_off not in (None, "", 0):
            d_int = int(day_off)
            parts.append(f"+{d_int}天" if d_int > 0 else f"{d_int}天")
        if parts:
            tz_sub = f"<span>{esc(' '.join(parts))}</span>"

    kind = str(item.get("kind") or "")
    pill_html = ""
    extra_units = 0
    if kind in TIMELINE_KIND_LABELS:
        k_lbl, k_cls = TIMELINE_KIND_LABELS[kind]
        pill_html = f"<span class='kind-pill {k_cls}'>{esc(k_lbl)}</span> "
        extra_units = 6

    act = display(item.get("activity"), "")
    html_str = (
        f"<div class='c-tl-item'>"
        f"<div class='c-tl-time'><strong>{esc(time_str)}</strong>{tz_sub}</div>"
        f"<div class='c-tl-body'>{pill_html}{esc(act)}</div>"
        f"</div>"
    )
    lines = max(1, (visual_width(act) + extra_units + 43) // 44)
    if tz_sub:
        lines = max(lines, 2)
    return html_str, lines * 4.4 + 2.6


def _render_food_row(food: dict[str, Any], ctx: dict[str, Any]) -> tuple[str, float]:
    name_zh = display(food.get("name") or food.get("name_zh"), "")
    category = display(food.get("category"), "")
    local_name = display(food.get("local_name"), "")
    addr = display(food.get("area_or_address") or food.get("address"), "")
    reason = display(food.get("reason"), "")
    price_txt = fmt_price_hint(food.get("price_hint") or food.get("price_hint_cny"), ctx["settlement"])

    if ctx["is_overseas"]:
        row_html = (
            f"<tr><td><strong>{esc(name_zh)}</strong>"
            + (f"<div class='sub-local'>{esc(category)}</div>" if category else "")
            + f"</td><td>{esc(local_name or name_zh)}<div class='sub-local'>{esc(addr)}</div></td>"
            f"<td class='num'>{esc(price_txt)}</td></tr>"
        )
        row_lines = max(
            est_lines(name_zh, 14) + (1 if category else 0),
            est_lines(local_name or name_zh, 28) + est_lines(addr, 30),
            est_lines(price_txt, 10),
        )
    else:
        row_html = (
            f"<tr><td><strong>{esc(name_zh)}</strong>"
            + (f"<div class='sub-local'>{esc(category)}</div>" if category else "")
            + f"</td><td>{esc(addr)}</td><td>{esc(reason)}</td><td class='num'>{esc(price_txt)}</td></tr>"
        )
        row_lines = max(
            est_lines(name_zh, 12) + (1 if category else 0),
            est_lines(addr, 12),
            est_lines(reason, 18),
            est_lines(price_txt, 10),
        )
    return row_html, row_lines * 4.2 + 3.2


def _daily_pages(ctx: dict[str, Any]) -> list[tuple[str, str, str]]:
    pages: list[tuple[str, str, str]] = []
    is_overseas = ctx["is_overseas"]
    multi_tz = ctx["multi_tz"]

    food_head = (
        '<thead><tr><th style="width:27%">中文名称</th><th style="width:53%">当地原文与地址（导航用）</th><th style="width:20%">参考人均</th></tr></thead>'
        if is_overseas
        else '<thead><tr><th style="width:24%">名称</th><th style="width:23%">区域 / 地址</th><th style="width:35%">推荐理由</th><th style="width:18%">参考人均</th></tr></thead>'
    )
    food_title = "美食双语对照" if is_overseas else "美食推荐"
    tl_title = "中文主线时间轴" if is_overseas else "当日时间轴"

    for day in ctx["daily_plans"]:
        d_idx = display(day.get("day_index"), "")
        d_date = display(day.get("date"), "")
        bp = day.get("base_place") if isinstance(day.get("base_place"), dict) else {}
        bp_zh = display(bp.get("name_zh") or day.get("location"), "当日行程")
        bp_local = place_local_name(bp) if is_overseas else ""
        bp_local_html = f"<span>{esc(bp_local)}</span>" if bp_local else ""

        # Left rail
        tz_rail = ""
        if multi_tz and day.get("timezone"):
            tz_short, _ = tz_utc_offset(day.get("timezone"), d_date)
            tz_rail = f"<div class='c-day-tz'>{esc(day['timezone'])}<br>({esc(tz_short)})</div>"

        weather = day.get("weather") if isinstance(day.get("weather"), dict) else {}
        weather_tag = ""
        if weather.get("coverage_status") == "historical_climate":
            weather_tag = "<div class='sub-local'><span class='pill-muted'>历史同期气候参考</span></div>"
        elif weather.get("coverage_status") == "fallback_unavailable":
            weather_tag = "<div class='sub-local'><span class='pill-muted'>兜底天气参考</span></div>"

        lg_type_lbl, lg_name, lg_local, lg_addr = _lodging_display(day, ctx)
        lg_local_html = f"<div class='sub-local'>{esc(lg_local)}</div>" if lg_local else ""
        lg_addr_html = f"<div class='sub-local'>{esc(lg_addr)}</div>" if lg_addr else ""

        driving = day.get("driving") if isinstance(day.get("driving"), dict) else {}
        driving_summary = display(driving.get("summary"), "不适用（无自驾段）")

        energy_conclusion, refuel_reminder = _day_energy_display(day, ctx)
        reminder_html = f"<div class='rail-reminder'>{esc(refuel_reminder)}</div>" if refuel_reminder else ""

        full_rail = f"""        <aside class="c-day-rail">
          <div class="c-day-badge">DAY {esc(d_idx)}</div>
          <div class="c-day-date">{esc(d_date)}</div>
          {tz_rail}
          <div class="c-rail-card">
            <label>当日天气</label>
            <div>{esc(display(weather.get('summary')))}</div>
            {weather_tag}
          </div>
          <div class="c-rail-card">
            <label>住宿 · {esc(lg_type_lbl)}</label>
            <div><strong>{esc(lg_name)}</strong></div>
            {lg_local_html}
            {lg_addr_html}
          </div>
          <div class="c-rail-card">
            <label>交通 / 自驾</label>
            <div>{esc(driving_summary)}</div>
          </div>
          <div class="c-rail-card">
            <label>补能与还车</label>
            <div>{esc(energy_conclusion)}</div>
            {reminder_html}
          </div>
        </aside>"""

        # Right column pieces & height estimate
        flights = _extract_day_flights(day, ctx)
        flights_html = "\n".join(_render_boarding_strip(fc) for fc in flights)
        flights_mm = sum(27.0 if fc["is_self_transfer"] else 22.0 for fc in flights)

        tl_entries = [
            _render_timeline_item(it, day, ctx)
            for it in (day.get("timeline") or [])
            if isinstance(it, dict)
        ]
        food_entries = [
            _render_food_row(f, ctx)
            for f in (day.get("food_recommendations") or [])
            if isinstance(f, dict)
        ]
        note_entries = [
            (f"<li>{esc(n)}</li>", est_lines(n, 56) * 4.3 + 1.8)
            for n in (day.get("notes") or [])
            if display(n, "")
        ]

        title_mm = 11.5 + (4.0 if bp_local else 0.0)
        tl_total_mm = (8.0 + sum(h for _, h in tl_entries)) if tl_entries else 8.0
        food_total_mm = (15.5 + sum(h for _, h in food_entries)) if food_entries else 10.0
        notes_total_mm = (8.0 + sum(h for _, h in note_entries)) if note_entries else 0.0
        total_normal_mm = title_mm + flights_mm + tl_total_mm + food_total_mm + notes_total_mm

        # Tier 1: Normal 1-page day; Tier 2: Compact density 1-page day
        if total_normal_mm <= DAILY_NORMAL_MAX_MM or (total_normal_mm * DAILY_COMPACT_SCALE <= DAILY_NORMAL_MAX_MM):
            page_cls = "daily" if total_normal_mm <= DAILY_NORMAL_MAX_MM else "daily daily-compact"
            tl_block = (
                f'<div class="c-tl-list">{"".join(h for h, _ in tl_entries)}</div>'
                if tl_entries
                else '<p class="empty">暂无时间轴安排。</p>'
            )
            food_block = (
                f'<table class="compact-table">{food_head}<tbody>{"".join(h for h, _ in food_entries)}</tbody></table>'
                if food_entries
                else '<p class="empty">当日无推荐餐饮（纯移动/返程日）。</p>'
            )
            notes_block = (
                f'<h2 class="section-title">备注</h2><ul class="notes-list">{"".join(h for h, _ in note_entries)}</ul>'
                if note_entries
                else ""
            )
            body = f"""      <div class="c-day-split">
{full_rail}
        <div class="c-day-main">
          <h1 class="c-day-title">{esc(bp_zh)} {bp_local_html}</h1>
{flights_html}
          <h2 class="section-title" style="margin-top:2.2mm">{tl_title}</h2>
          {tl_block}
          <h2 class="section-title">{food_title}</h2>
          {food_block}
          {notes_block}
        </div>
      </div>"""
            pages.append((f"day-{d_idx}", body, page_cls))
            continue

        # Tier 3: Extreme overflow -> compact density + deterministic split into D{n} & D{n} (续)
        scale = DAILY_COMPACT_SCALE
        subpages: list[list[str]] = [[]]
        cur_mm = (title_mm + flights_mm) * scale
        subpages[0].append(f'<h1 class="c-day-title">{esc(bp_zh)} {bp_local_html}</h1>')
        if flights_html:
            subpages[0].append(flights_html)

        def _start_cont_page() -> None:
            nonlocal cur_mm
            subpages.append([f'<h1 class="c-day-title">{esc(bp_zh)} · D{esc(d_idx)} (续)</h1>'])
            cur_mm = 11.0

        # Pack timeline items
        if tl_entries:
            tl_buf: list[str] = []
            tl_continued = False
            if cur_mm + 16.0 > DAILY_COMPACT_PAGE_MM and len(subpages[-1]) > 1:
                _start_cont_page()
            cur_mm += 7.0
            for item_html, item_mm in tl_entries:
                c_mm = item_mm * scale
                if tl_buf and (cur_mm + c_mm > DAILY_COMPACT_PAGE_MM):
                    heading = f"{tl_title}（续）" if tl_continued else tl_title
                    subpages[-1].append(
                        f'<h2 class="section-title">{heading}</h2><div class="c-tl-list">{"".join(tl_buf)}</div>'
                    )
                    tl_buf = []
                    tl_continued = True
                    _start_cont_page()
                    cur_mm += 7.0
                tl_buf.append(item_html)
                cur_mm += c_mm
            if tl_buf:
                heading = f"{tl_title}（续）" if tl_continued else tl_title
                subpages[-1].append(
                    f'<h2 class="section-title">{heading}</h2><div class="c-tl-list">{"".join(tl_buf)}</div>'
                )

        # Pack food rows
        if food_entries:
            food_buf: list[str] = []
            food_continued = False
            if cur_mm + 20.0 > DAILY_COMPACT_PAGE_MM:
                _start_cont_page()
            cur_mm += 13.0
            for row_html, row_mm in food_entries:
                c_mm = row_mm * scale
                if food_buf and (cur_mm + c_mm > DAILY_COMPACT_PAGE_MM):
                    heading = f"{food_title}（续）" if food_continued else food_title
                    subpages[-1].append(
                        f'<h2 class="section-title">{heading}</h2>'
                        f'<table class="compact-table">{food_head}<tbody>{"".join(food_buf)}</tbody></table>'
                    )
                    food_buf = []
                    food_continued = True
                    _start_cont_page()
                    cur_mm += 13.0
                food_buf.append(row_html)
                cur_mm += c_mm
            if food_buf:
                heading = f"{food_title}（续）" if food_continued else food_title
                subpages[-1].append(
                    f'<h2 class="section-title">{heading}</h2>'
                    f'<table class="compact-table">{food_head}<tbody>{"".join(food_buf)}</tbody></table>'
                )

        # Pack notes
        if note_entries:
            note_buf: list[str] = []
            note_continued = False
            if cur_mm + 16.0 > DAILY_COMPACT_PAGE_MM:
                _start_cont_page()
            cur_mm += 7.0
            for n_html, n_mm in note_entries:
                c_mm = n_mm * scale
                if note_buf and (cur_mm + c_mm > DAILY_COMPACT_PAGE_MM):
                    heading = "备注（续）" if note_continued else "备注"
                    subpages[-1].append(
                        f'<h2 class="section-title">{heading}</h2><ul class="notes-list">{"".join(note_buf)}</ul>'
                    )
                    note_buf = []
                    note_continued = True
                    _start_cont_page()
                    cur_mm += 7.0
                note_buf.append(n_html)
                cur_mm += c_mm
            if note_buf:
                heading = "备注（续）" if note_continued else "备注"
                subpages[-1].append(
                    f'<h2 class="section-title">{heading}</h2><ul class="notes-list">{"".join(note_buf)}</ul>'
                )

        for sp_idx, fragments in enumerate(subpages, start=1):
            if sp_idx == 1:
                rail_html = full_rail
                pid = f"day-{d_idx}"
            else:
                cont_tag = f"DAY {d_idx} (续)" if sp_idx == 2 else f"DAY {d_idx} (续 {sp_idx - 1})"
                rail_html = f"""        <aside class="c-day-rail">
          <div class="c-day-badge">{esc(cont_tag)}</div>
          <div class="c-day-date">{esc(d_date)}</div>
          <div class="c-rail-card">
            <label>续页说明</label>
            <div>接上页 {esc(bp_zh)} 当日行程安排。</div>
          </div>
          <div class="c-rail-card">
            <label>住宿 · {esc(lg_type_lbl)}</label>
            <div><strong>{esc(lg_name)}</strong></div>
          </div>
        </aside>"""
                pid = f"day-{d_idx}-cont-{sp_idx - 1}"
            body = f"""      <div class="c-day-split">
{rail_html}
        <div class="c-day-main">
          {''.join(fragments)}
        </div>
      </div>"""
            pages.append((pid, body, "daily daily-compact"))

    return pages


# ---------------------------------------------------------------------------
# Section 4: Hotel Overview (<= 5 hotels/page, friendly empty hotels[])
# ---------------------------------------------------------------------------


def _lodging_reconciliation_text(ctx: dict[str, Any]) -> str:
    parts: list[str] = []
    hotel_days = 0
    for day in ctx["daily_plans"]:
        d_idx = display(day.get("day_index"), "")
        lg = day.get("lodging") if isinstance(day.get("lodging"), dict) else {}
        ltype = str(lg.get("type") or "")
        lbl = LODGING_TYPE_LABELS.get(ltype, "住宿")
        if ltype == "hotel":
            hotel_days += 1
            parts.append(f"D{d_idx} {lbl}(1晚)")
        else:
            parts.append(f"D{d_idx} {lbl}(0晚)")

    primary_opt_id = ctx["primary_option_id"]
    primary_hotels = [
        h
        for h in (ctx["working"].get("hotels") or [])
        if isinstance(h, dict) and (not h.get("option_ids") or not primary_opt_id or primary_opt_id in h["option_ids"])
    ]
    total_nights = sum(int(h.get("nights") or 0) for h in primary_hotels)
    early_nights = sum(1 for h in primary_hotels if h.get("includes_early_checkin_night") is True)
    extra_early = f"（含提前入住夜 +{early_nights} 晚）" if early_nights else ""
    summary = " + ".join(parts) if parts else "无住宿记录"
    return f"房晚对账：{summary} = 共 {total_nights if primary_hotels else hotel_days} 晚酒店{extra_early}。"


def _hotel_pages(ctx: dict[str, Any]) -> list[tuple[str, str, str]]:
    working = ctx["working"]
    hotels = [h for h in (working.get("hotels") or []) if isinstance(h, dict)]
    is_overseas = ctx["is_overseas"]
    settlement = ctx["settlement"]
    fx_rates = working.get("fx_rates") or ctx["cc"]["fx_rates_used"]
    reconcile = _lodging_reconciliation_text(ctx)
    title_base = "住宿总览（中 / 当地原名对照表）" if is_overseas else "住宿总览"

    if not hotels:
        body = f"""      <h1 class="page-title">{title_base}</h1>
      <div class="b-lodging-reconcile">{esc(reconcile)}</div>
      <div class="alert-info">本行程无需酒店预订（单日行程或所有晚间均为途中过夜 / 返程抵家 / 自行安排）。</div>"""
        return [("hotels-1", body, "hotels")]

    # Build normalized hotel row tuples + estimated lines
    row_specs: list[tuple[str, list[Any]]] = []
    for h in hotels:
        city = display(h.get("city") or h.get("city_zh"), "")
        name_zh = display(h.get("name") or h.get("name_zh"), "酒店")
        local_name = display(h.get("local_name"), "")
        addr = display(h.get("address"), "见来源记录")
        check_in = display(h.get("check_in"), "")
        check_out = display(h.get("check_out"), "")
        nights = h.get("nights")
        nights_txt = f"（{nights}晚）" if nights not in (None, "") else ""
        rating = display(h.get("rating"), "—")
        parking = display(h.get("parking_note") or h.get("parking"), "")
        early_flag = " · 含早到提前入住夜" if h.get("includes_early_checkin_night") is True else ""

        tax_parts: list[str] = []
        if h.get("taxes_included") is True:
            tax_parts.append("含税")
        elif h.get("taxes_included") is False:
            tax_parts.append("不含税/到店另付")
        if h.get("extra_taxes_per_night") is not None:
            ea, ec = parse_money(h["extra_taxes_per_night"])
            tax_parts.append(f"附加税 {fmt_orig_money(ea, ec)}/晚")
        tax_note = " · ".join(tax_parts)

        nr = h.get("nightly_rate")
        if nr is not None:
            try:
                rate_amt, rate_cur = parse_money(nr, default_currency=settlement)
                orig_rate = fmt_settlement_money(rate_amt, rate_cur) if rate_cur == settlement else fmt_orig_money(rate_amt, rate_cur)
                conv_note = ""
                if is_overseas and rate_cur != settlement:
                    try:
                        conv_dec, _ = convert_money({"amount": str(rate_amt), "currency": rate_cur}, settlement, fx_rates, quantize=True)
                        conv_note = f"（≈ {fmt_settlement_money(conv_dec, settlement)}）"
                    except FxRateMissingError:
                        pass
            except ValueError:
                orig_rate, conv_note = display(nr, "—"), ""
        else:
            orig_rate, conv_note = "—", ""

        if is_overseas:
            row_html = (
                f"<tr>"
                f"<td><strong>{esc(city + ' · ' if city else '')}{esc(name_zh)}</strong>"
                f"<div class='sub-local'>{esc(check_in)} 至 {esc(check_out)}{esc(nights_txt)} · 评分 {esc(rating)}{esc(early_flag)}</div></td>"
                f"<td><strong>{esc(local_name or name_zh)}</strong><div class='sub-local'>{esc(addr)}</div></td>"
                f"<td><strong>{esc(orig_rate)}</strong>{esc(conv_note)}"
                + (f"<div class='sub-local'>{esc(tax_note)}</div>" if tax_note else "")
                + (f"<div class='sub-local'>停车：{esc(parking)}</div>" if parking else "")
                + "</td></tr>"
            )
            row_cells = [f"{city} {name_zh} {check_in} {check_out}", f"{local_name} {addr}", f"{orig_rate} {tax_note} {parking}"]
        else:
            row_html = (
                f"<tr>"
                f"<td><strong>{esc(city + ' · ' if city else '')}{esc(name_zh)}</strong></td>"
                f"<td>{esc(addr)}"
                + (f"<div class='sub-local'>停车：{esc(parking)}</div>" if parking else "")
                + f"</td>"
                f"<td>{esc(check_in)} 至 {esc(check_out)}{esc(nights_txt)}{esc(early_flag)}</td>"
                f"<td class='num'><strong>{esc(orig_rate)}</strong><div class='sub-local'>评分 {esc(rating)}"
                + (f" · {esc(tax_note)}" if tax_note else "")
                + "</div></td></tr>"
            )
            row_cells = [f"{city} {name_zh}", f"{addr} {parking}", f"{check_in} 至 {check_out}", f"{orig_rate} {rating}"]
        row_specs.append((row_html, row_cells))

    col_widths = [28, 34, 30] if is_overseas else [24, 34, 22, 18]
    # Pack chunks respecting BOTH MAX_HOTELS_PER_PAGE = 5 and HOTEL_TABLE_MAX_LINES
    chunks: list[list[str]] = []
    cur_chunk: list[str] = []
    cur_lines = 0
    for row_html, row_cells in row_specs:
        r_lines = estimated_table_row_lines(row_cells, col_widths) + 2
        if cur_chunk and (len(cur_chunk) >= MAX_HOTELS_PER_PAGE or cur_lines + r_lines > HOTEL_TABLE_MAX_LINES):
            chunks.append(cur_chunk)
            cur_chunk = []
            cur_lines = 0
        cur_chunk.append(row_html)
        cur_lines += r_lines
    if cur_chunk:
        chunks.append(cur_chunk)

    h_head = (
        '<thead><tr><th style="width:30%">中文名与入住日期</th><th style="width:37%">当地原文名与导航地址</th><th style="width:33%">价格、税费与停车说明</th></tr></thead>'
        if is_overseas
        else '<thead><tr><th style="width:26%">城市与酒店</th><th style="width:34%">地址与停车依据</th><th style="width:22%">入住日期</th><th style="width:18%">每晚价格 / 评分</th></tr></thead>'
    )

    checklist_html = (
        '<h2 class="section-title">预订核对项</h2>'
        + list_html(
            [
                "预订前按实际出行日期复核免费取消截止时间与含税总价。",
                "确认停车位归属（酒店自有或公共车位）、是否免费过夜及限高要求。",
                "如涉及新能源车，提前核实充电桩可用性、计费方式与所需 App。",
            ]
        )
    )

    pages: list[tuple[str, str, str]] = []
    total_chunks = len(chunks)
    for idx, chunk in enumerate(chunks, start=1):
        suffix = f" ({idx}/{total_chunks})" if total_chunks > 1 else ""
        reconcile_html = f'<div class="b-lodging-reconcile">{esc(reconcile)}</div>' if idx == 1 else ""
        tail_html = checklist_html if idx == total_chunks else ""
        body = f"""      <h1 class="page-title">{title_base}{suffix}</h1>
      {reconcile_html}
      <table class="compact-table">
        {h_head}
        <tbody>{''.join(chunk)}</tbody>
      </table>
      {tail_html}"""
        pages.append((f"hotels-{idx}", body, "hotels"))
    return pages


# ---------------------------------------------------------------------------
# Conditional Section 4.5: Travel Prep Checklist Skeleton (split if > 4)
# ---------------------------------------------------------------------------


def _render_entry_advisory(item: dict[str, Any]) -> str:
    title = display(item.get("title") or item.get("jurisdiction"), "入境核验")
    basis_raw = item.get("passport_basis") or item.get("passport_jurisdictions")
    if isinstance(basis_raw, list):
        basis = "/".join(str(x) for x in basis_raw)
    else:
        basis = display(basis_raw, "")
    basis_txt = f"（{basis}）" if basis else ""
    summary = display(item.get("policy_summary") or item.get("summary"), "")
    portal = display(item.get("official_portal_url"), "")
    portal_html = f" <span class='mono muted'>[{esc(portal)}]</span>" if portal else ""
    return f"<li><strong>[ ] {esc(title)}{esc(basis_txt)}：</strong>{esc(summary)}{portal_html}</li>"


def _render_driving_advisory(da: dict[str, Any]) -> str:
    j_name = display(da.get("jurisdiction_name") or da.get("jurisdiction"), "目的地")
    side = TRAFFIC_SIDE_LABELS.get(str(da.get("traffic_side") or ""), display(da.get("traffic_side"), ""))
    speed = display(da.get("speed_unit"), "")
    head_parts = [p for p in (j_name, side, speed) if p]

    elig = display(
        da.get("eligibility_label")
        or ELIGIBILITY_LABELS.get(str(da.get("eligibility_status") or ""), da.get("eligibility_status")),
        "",
    )
    docs = [str(d) for d in (da.get("required_documents") or []) if d]
    docs_html = f"<ul>{''.join(f'<li>[ ] {esc(d)}</li>' for d in docs)}</ul>" if docs else ""

    toll_raw = da.get("toll_system")
    toll_txt = display(toll_raw.get("summary") if isinstance(toll_raw, dict) else toll_raw, "")
    zone_raw = da.get("restricted_zones")
    zone_txt = display(zone_raw.get("summary") if isinstance(zone_raw, dict) else zone_raw, "")
    rules_txt = " ".join(p for p in (toll_txt, zone_txt) if p)
    rules_html = f"<p><b>收费/限行：</b>{esc(rules_txt)}</p>" if rules_txt else ""
    portal = display(da.get("official_portal_url"), "")
    portal_html = f"<div class='mono sub-local'>{esc(portal)}</div>" if portal else ""

    return (
        f"<div class='c-check-card'>"
        f"<div class='c-check-title'>{esc(' · '.join(head_parts))}</div>"
        + (f"<div class='sub-local'>{esc(elig)}</div>" if elig else "")
        + docs_html
        + rules_html
        + portal_html
        + "</div>"
    )


def _render_practical_essentials(pe: Any) -> str:
    if not isinstance(pe, dict) or not pe:
        return ""
    payments = display(pe.get("payments"), "—")
    connectivity = display(pe.get("connectivity"), "—")
    power = display(pe.get("power_and_plugs"), "—")
    emergency = display(pe.get("emergency_and_local_rules"), "—")
    return f"""      <table class="compact-table">
        <tbody>
          <tr><th style="width:18%">支付与货币</th><td>{esc(payments)}</td><th style="width:18%">通讯与流量</th><td>{esc(connectivity)}</td></tr>
          <tr><th>电源与插头</th><td>{esc(power)}</td><th>急救与习俗</th><td>{esc(emergency)}</td></tr>
        </tbody>
      </table>"""


def _travel_prep_pages(ctx: dict[str, Any]) -> list[tuple[str, str, str]]:
    tp = ctx["travel_prep"]
    if not tp:
        return []

    entry_advisories = [e for e in (tp.get("entry_advisories") or []) if isinstance(e, dict)]
    driving_advisories = [d for d in (tp.get("driving_advisories") or []) if isinstance(d, dict)]
    pe = tp.get("practical_essentials") or {}
    disclaimer = display(
        tp.get("disclaimer"),
        "以上入境与自驾信息仅供参考，出发前请务必通过目的地使领馆、官方出入境网站及承运航司复核最新要求。",
    )
    pe_html = _render_practical_essentials(pe)

    total_advisories = len(entry_advisories) + len(driving_advisories)
    if total_advisories <= TRAVEL_PREP_SPLIT_THRESHOLD:
        sec_idx = 1
        blocks: list[str] = []
        if entry_advisories:
            blocks.append(
                f'<h2 class="section-title" style="margin-top:2mm">{sec_idx}. 签证与过境核对（Entry Advisories）</h2>'
                f'<ul class="c-checklist">{"".join(_render_entry_advisory(e) for e in entry_advisories)}</ul>'
            )
            sec_idx += 1
        if driving_advisories:
            blocks.append(
                f'<h2 class="section-title">{sec_idx}. 境外自驾证件与法规核对（Driving Advisories）</h2>'
                f'<div class="b-two-col">{"".join(_render_driving_advisory(d) for d in driving_advisories)}</div>'
            )
            sec_idx += 1
        if pe_html:
            blocks.append(
                f'<h2 class="section-title">{sec_idx}. 支付、通讯、电源与紧急备忘</h2>{pe_html}'
            )
        body = f"""      <h1 class="page-title">出发前跨境核对清单（Travel Prep · 条件页）</h1>
      {''.join(blocks)}
      <div class="alert-warn" style="margin-top:3mm">{esc(disclaimer)}</div>"""
        return [("travel-prep-1", body, "travel-prep")]

    # Split into 2 pages when len(entry_advisories) + len(driving_advisories) > 4
    if entry_advisories and driving_advisories:
        # Canonical ADR-0006 split: Page 1 = Entry Advisories + Practical Essentials; Page 2 = Driving Advisories
        p1_blocks = [
            '<h2 class="section-title" style="margin-top:2mm">1. 签证与过境核对（Entry Advisories）</h2>',
            f'<ul class="c-checklist">{"".join(_render_entry_advisory(e) for e in entry_advisories)}</ul>',
        ]
        if pe_html:
            p1_blocks.append('<h2 class="section-title">2. 支付、通讯、电源与紧急备忘</h2>')
            p1_blocks.append(pe_html)
        p1_body = f"""      <h1 class="page-title">出发前跨境核对清单（Travel Prep · 1/2）</h1>
      {''.join(p1_blocks)}
      <div class="alert-warn" style="margin-top:3mm">{esc(disclaimer)}</div>"""

        p2_body = f"""      <h1 class="page-title">出发前跨境核对清单 · 境外自驾核对（Travel Prep · 2/2）</h1>
      <h2 class="section-title" style="margin-top:2mm">境外自驾证件与法规核对（Driving Advisories）</h2>
      <div class="b-two-col">{"".join(_render_driving_advisory(d) for d in driving_advisories)}</div>
      <div class="alert-warn" style="margin-top:3mm">{esc(disclaimer)}</div>"""
        return [
            ("travel-prep-1", p1_body, "travel-prep"),
            ("travel-prep-2", p2_body, "travel-prep"),
        ]

    # Single-type overflow (>4 entries of one kind) -> split cleanly across 2 pages
    if entry_advisories:
        mid = (len(entry_advisories) + 1) // 2
        p1_body = f"""      <h1 class="page-title">出发前跨境核对清单（Travel Prep · 1/2）</h1>
      <h2 class="section-title" style="margin-top:2mm">1. 签证与过境核对（Entry Advisories · 上）</h2>
      <ul class="c-checklist">{"".join(_render_entry_advisory(e) for e in entry_advisories[:mid])}</ul>"""
        p2_body = f"""      <h1 class="page-title">出发前跨境核对清单（Travel Prep · 2/2）</h1>
      <h2 class="section-title" style="margin-top:2mm">1. 签证与过境核对（Entry Advisories · 下）</h2>
      <ul class="c-checklist">{"".join(_render_entry_advisory(e) for e in entry_advisories[mid:])}</ul>
      {('<h2 class="section-title">2. 支付、通讯、电源与紧急备忘</h2>' + pe_html) if pe_html else ''}
      <div class="alert-warn" style="margin-top:3mm">{esc(disclaimer)}</div>"""
        return [
            ("travel-prep-1", p1_body, "travel-prep"),
            ("travel-prep-2", p2_body, "travel-prep"),
        ]

    mid = (len(driving_advisories) + 1) // 2
    p1_body = f"""      <h1 class="page-title">出发前跨境核对清单（Travel Prep · 1/2）</h1>
      <h2 class="section-title" style="margin-top:2mm">境外自驾证件与法规核对（上）</h2>
      <div class="b-two-col">{"".join(_render_driving_advisory(d) for d in driving_advisories[:mid])}</div>"""
    p2_body = f"""      <h1 class="page-title">出发前跨境核对清单（Travel Prep · 2/2）</h1>
      <h2 class="section-title" style="margin-top:2mm">境外自驾证件与法规核对（下）</h2>
      <div class="b-two-col">{"".join(_render_driving_advisory(d) for d in driving_advisories[mid:])}</div>
      {('<h2 class="section-title">支付、通讯、电源与紧急备忘</h2>' + pe_html) if pe_html else ''}
      <div class="alert-warn" style="margin-top:3mm">{esc(disclaimer)}</div>"""
    return [
        ("travel-prep-1", p1_body, "travel-prep"),
        ("travel-prep-2", p2_body, "travel-prep"),
    ]


# ---------------------------------------------------------------------------
# Section 5a: Tiered Risk Appendix (Height-Chunked + not_applicable + inspiration)
# ---------------------------------------------------------------------------


def _infer_risk_severity(risk: dict[str, Any]) -> str:
    raw = str(risk.get("severity") or "").strip().lower()
    if raw in ("high", "medium", "low", "info"):
        return raw
    code = str(risk.get("code") or "").strip().lower()
    if code in {
        "extreme_driving_fatigue",
        "ev_charging_poi_unavailable",
        "self_transfer_tight_connection",
        "driver_license_redline",
    }:
        return "high"
    if code in {"not_applicable_option", "rental_vehicle_assumed"}:
        return "info"
    return "medium"


def _risk_appendix_pages(ctx: dict[str, Any]) -> list[tuple[str, str, str]]:
    working = ctx["working"]
    not_app = ctx["cc"]["not_applicable"]

    # Build height-estimated blocks: list[(html_snippet, est_mm)]
    blocks: list[tuple[str, float]] = []

    for item in working.get("risks") or []:
        if isinstance(item, dict):
            sev = _infer_risk_severity(item)
            title = display(item.get("title") or item.get("code") or item.get("option_id"), "风险提示")
            details = display(item.get("details"), "")
            meta_bits = []
            if item.get("code"):
                meta_bits.append(str(item["code"]))
            if item.get("date"):
                meta_bits.append(str(item["date"]))
            elif item.get("day_index") is not None:
                meta_bits.append(f"D{item['day_index']}")
            if item.get("option_id"):
                meta_bits.append(str(item["option_id"]))
            meta_span = f" <span class='mono muted'>[{esc(' · '.join(meta_bits))}]</span>" if meta_bits else ""
            card_html = (
                f"<div class='b-risk-row sev-border-{esc(sev)}'>"
                f"<div class='b-risk-head'><span class='sev-{esc(sev)}'>{esc(sev.upper())}</span> "
                f"<strong>{esc(title)}</strong>{meta_span}</div>"
                f"<p>{esc(details)}</p>"
                f"</div>"
            )
            mm = 8.0 + est_lines(details, 84) * 4.2 + 3.0
            blocks.append((card_html, mm))
        elif display(item, ""):
            text = str(item)
            card_html = (
                f"<div class='b-risk-row sev-border-medium'>"
                f"<div class='b-risk-head'><span class='sev-medium'>MEDIUM</span> <strong>风险提示</strong></div>"
                f"<p>{esc(text)}</p>"
                f"</div>"
            )
            mm = 8.0 + est_lines(text, 84) * 4.2 + 3.0
            blocks.append((card_html, mm))

    if not_app:
        na_items = [
            f"「{o['name']}」：{display(o.get('not_applicable_reason'), '不适用')}"
            for o in not_app
        ]
        na_html = (
            '<h2 class="section-title">未采纳方案淘汰理由（not_applicable）</h2>'
            + list_html(na_items, "notes-list")
        )
        na_mm = 9.0 + sum(est_lines(t, 82) * 4.3 + 1.8 for t in na_items)
        blocks.append((na_html, na_mm))

    inspiration_rows = [
        [
            item.get("theme"),
            item.get("summary"),
            item.get("source_id"),
            ", ".join(item.get("verified_source_ids") or []),
        ]
        for item in (working.get("inspiration_notes") or [])
        if isinstance(item, dict)
    ]
    if inspiration_rows:
        insp_chunks = chunk_rows_by_estimated_height(inspiration_rows, [18, 40, 18, 20], 24)
        for i_idx, i_chunk in enumerate(insp_chunks, start=1):
            sub_t = "灵感记录" if i_idx == 1 else f"灵感记录（续 {i_idx}）"
            insp_html = (
                f'<h2 class="section-title">{sub_t}</h2>'
                + table(["主题", "摘要", "来源", "核验来源"], i_chunk, "compact-table")
            )
            insp_mm = 16.0 + sum((estimated_table_row_lines(r, [18, 40, 18, 20]) + 1) * 4.5 for r in i_chunk)
            blocks.append((insp_html, insp_mm))

    if not blocks:
        blocks.append(('<p class="empty">暂无风险记录。</p>', 10.0))

    # Chunk blocks deterministically by RISK_PAGE_MAX_MM
    page_groups: list[list[str]] = []
    cur_group: list[str] = []
    cur_mm = 0.0
    for snippet, mm in blocks:
        if cur_group and cur_mm + mm > RISK_PAGE_MAX_MM:
            page_groups.append(cur_group)
            cur_group = []
            cur_mm = 0.0
        cur_group.append(snippet)
        cur_mm += mm
    if cur_group:
        page_groups.append(cur_group)

    pages: list[tuple[str, str, str]] = []
    total = len(page_groups)
    for idx, group in enumerate(page_groups, start=1):
        suffix = f" ({idx}/{total})" if total > 1 else ""
        body = f"""      <h1 class="page-title">风险附录与未采纳方案{suffix}</h1>
      {''.join(group)}"""
        pages.append((f"risk-appendix-{idx}", body, "appendix"))
    return pages


# ---------------------------------------------------------------------------
# Section 5b: Source Index & Dynamic Required Legal Attributions
# ---------------------------------------------------------------------------


def _collect_legal_attributions(sources: list[dict[str, Any]]) -> list[str]:
    attrs: list[str] = []
    seen: set[str] = set()
    for src in sources:
        if not isinstance(src, dict):
            continue
        explicit = str(src.get("attribution") or "").strip()
        if explicit and explicit not in seen:
            seen.add(explicit)
            attrs.append(explicit)
        for cand in (src.get("provider_id"), src.get("provider")):
            if not cand:
                continue
            req = required_attribution(str(cand))
            if req and req not in seen:
                seen.add(req)
                attrs.append(req)
    return attrs


def _source_index_pages(ctx: dict[str, Any]) -> list[tuple[str, str, str]]:
    sources = [s for s in (ctx["working"].get("sources") or []) if isinstance(s, dict)]
    attributions = _collect_legal_attributions(sources)

    rows: list[list[Any]] = []
    for src in sources:
        details = display(src.get("details"), "")
        attr = str(src.get("attribution") or "").strip()
        if attr and attr not in details:
            details = f"{details} | 署名：{attr}" if details else f"署名：{attr}"
        rows.append(
            [
                src.get("id"),
                src.get("provider"),
                src.get("label"),
                src.get("retrieved_at"),
                details,
            ]
        )

    col_widths = [20, 15, 24, 20, 36]
    max_lines = SOURCE_TABLE_MAX_LINES - (3 if attributions else 0)
    chunks = chunk_rows_by_estimated_height(rows, col_widths, max(16, max_lines))

    attr_html = ""
    if attributions:
        attr_html = (
            '<div class="attr-box"><strong>数据许可与法定署名：</strong>'
            + esc("；".join(attributions))
            + "</div>"
        )

    total = len(chunks)
    pages: list[tuple[str, str, str]] = []
    for index, chunk in enumerate(chunks, start=1):
        suffix = f" ({index}/{total})" if total > 1 else ""
        row_html = "".join(
            f"<tr><td class='mono'>{esc(display(r[0], ''))}</td>"
            f"<td>{esc(display(r[1], ''))}</td>"
            f"<td>{esc(display(r[2], ''))}</td>"
            f"<td class='mono'>{esc(display(r[3], ''))}</td>"
            f"<td>{esc(display(r[4], ''))}</td></tr>"
            for r in chunk
        )
        tbl = (
            f'<table class="source-table">'
            f'<thead><tr><th style="width:19%">ID</th><th style="width:15%">数据来源</th>'
            f'<th style="width:22%">标签</th><th style="width:16%">检索时间</th>'
            f'<th style="width:28%">详情与署名</th></tr></thead>'
            f"<tbody>{row_html}</tbody></table>"
            if chunk
            else '<p class="empty">暂无来源记录。</p>'
        )
        body = f"""      <h1 class="page-title">来源索引{suffix}</h1>
      <p class="source-note">每条路线、票务、住宿、天气、价格、POI 和灵感事实均对应下列可审计 Source Entry。</p>
      {attr_html if index == 1 else ''}
      {tbl}"""
        pages.append((f"source-index-{index}", body, "appendix source-index"))
    return pages


# ---------------------------------------------------------------------------
# Two-pass deterministic page assembly
# ---------------------------------------------------------------------------


def render_pages(bundle: dict[str, Any]) -> str:
    ctx = _build_render_context(bundle)
    footer = trip_footer(ctx["trip"])

    page_specs: list[tuple[str, str, str]] = []
    page_specs.extend(_overview_pages(ctx))
    page_specs.extend(_cost_dashboard_pages(ctx))
    page_specs.extend(_ledger_pages(ctx))
    page_specs.extend(_daily_pages(ctx))
    page_specs.extend(_hotel_pages(ctx))
    page_specs.extend(_travel_prep_pages(ctx))
    page_specs.extend(_risk_appendix_pages(ctx))
    page_specs.extend(_source_index_pages(ctx))

    total_pages = len(page_specs)
    return "\n".join(
        page_shell(pid, body, footer, page_no, total_pages, css_cls)
        for page_no, (pid, body, css_cls) in enumerate(page_specs, start=1)
    )


def render_html(bundle: dict[str, Any]) -> str:
    template = TEMPLATE.read_text(encoding="utf-8")
    css = CSS.read_text(encoding="utf-8")
    trip = (bundle.get("trip") or {}) if isinstance(bundle, dict) else {}
    replacements = {
        "{{ trip.title }}": esc(trip.get("title") or "旅行方案"),
        "{{ css }}": css,
        "{{ pages }}": render_pages(bundle),
    }
    for token, value in replacements.items():
        template = template.replace(token, value)
    return template


# ---------------------------------------------------------------------------
# Upgraded TemplateTextParser, Adobe-GB1-2 simple PDF writer & PDF page counter
# ---------------------------------------------------------------------------


class TemplateTextParser(HTMLParser):
    """HTML-to-lines parser preserving 1:1 `<section class='page'>` boundaries without text gluing."""

    BLOCK_TAGS = frozenset(
        {
            "h1",
            "h2",
            "h3",
            "h4",
            "p",
            "tr",
            "li",
            "table",
            "ul",
            "ol",
            "div",
            "aside",
            "header",
            "footer",
            "article",
            "nav",
            "section",
            "br",
        }
    )
    INLINE_SEP_TAGS = frozenset({"span", "b", "strong", "em", "i", "label", "a", "code", "small"})
    SKIP_TAGS = frozenset({"head", "style", "script"})

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []
        self.current: list[str] = []
        self.section_breaks: list[int] = []
        self.pages: list[list[str]] = []
        self._in_page_section = False
        self._skip_depth = 0

    def _append_space_if_needed(self) -> None:
        if self.current and not self.current[-1].endswith((" ", "\t")):
            self.current.append(" ")

    def flush(self) -> None:
        text = " ".join("".join(self.current).split())
        if text:
            self.lines.append(text)
            if self._in_page_section and self.pages:
                self.pages[-1].append(text)
        self.current = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in self.SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return

        if tag == "section":
            attrs_dict = {key: value or "" for key, value in attrs}
            classes = attrs_dict.get("class", "").split()
            if "page" in classes:
                self.flush()
                self.section_breaks.append(len(self.lines))
                self.pages.append([])
                self._in_page_section = True
                return

        if tag in self.BLOCK_TAGS:
            self.flush()
        if tag == "li":
            self.current.append("- ")
        elif tag in ("td", "th"):
            if self.current:
                self.current.append(" | ")
        elif tag in self.INLINE_SEP_TAGS:
            self._append_space_if_needed()

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self.SKIP_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return

        if tag in self.BLOCK_TAGS:
            self.flush()
        elif tag in self.INLINE_SEP_TAGS:
            self._append_space_if_needed()

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if data.strip():
            self.current.append(data)

    def close(self) -> None:
        super().close()
        self.flush()


def sanitize_simple_pdf_text(text: str) -> str:
    """Normalize Unicode symbols outside Adobe-GB1-2 to safe ASCII/Chinese fallbacks."""
    cleaned = text
    for symbol, replacement in SIMPLE_PDF_SYMBOL_FALLBACKS.items():
        if symbol in cleaned:
            cleaned = cleaned.replace(symbol, replacement)
    # Strip/replace any remaining non-BMP characters (surrogate pairs break UCS-2 /UniGB-UCS2-H)
    if any(ord(ch) > 0xFFFF for ch in cleaned):
        cleaned = "".join("?" if ord(ch) > 0xFFFF else ch for ch in cleaned)
    return cleaned


def html_to_text_pages(html_text: str) -> list[list[str]]:
    """Convert pre-paginated HTML into 1:1 text pages (one page per `<section class='page'>`)."""
    parser = TemplateTextParser()
    parser.feed(html_text)
    parser.close()

    if parser.pages:
        pages: list[list[str]] = []
        for raw_section_lines in parser.pages:
            wrapped: list[str] = []
            for line in raw_section_lines:
                wrapped.extend(textwrap.wrap(sanitize_simple_pdf_text(line), width=86) or [""])
            pages.append(wrapped or [""])
        return pages

    # Fallback when given plain HTML fragment without <section class="page">
    fallback_lines: list[str] = []
    for line in parser.lines:
        fallback_lines.extend(textwrap.wrap(sanitize_simple_pdf_text(line), width=86) or [""])
    if not fallback_lines:
        return [["Travel plan"]]
    return [fallback_lines[i : i + 58] for i in range(0, len(fallback_lines), 58)]


def pdf_hex(text: str) -> str:
    return sanitize_simple_pdf_text(text).encode("utf-16-be", errors="replace").hex().upper()


def write_simple_pdf(pages: list[list[str]], output: Path) -> None:
    """Write a valid PDF-1.4 document with 1 PDF page per entry in `pages` and GB1-2 safe symbols."""
    objects: list[bytes] = []
    page_object_ids: list[int] = []
    font_id = 3
    next_id = 5

    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"")  # filled after page objects are assembled
    objects.append(
        b"<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light "
        b"/Encoding /UniGB-UCS2-H /DescendantFonts [4 0 R] >>"
    )
    objects.append(
        b"<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light "
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 2 >> >>"
    )

    for raw_lines in pages:
        lines = [sanitize_simple_pdf_text(line) for line in raw_lines]
        line_count = max(1, len(lines))
        if line_count <= 58:
            font_pt = 9.5
            leading = 13.0
            start_y = 795
        else:
            leading = max(6.0, 780.0 / line_count)
            font_pt = max(5.2, min(9.5, leading * 0.78))
            start_y = 808

        content_lines = ["BT", f"/F1 {font_pt:.2f} Tf", f"42 {start_y} Td", f"{leading:.2f} TL"]
        for line in lines:
            content_lines.append(f"<{pdf_hex(line)}> Tj")
            content_lines.append("T*")
        content_lines.append("ET")
        stream = "\n".join(content_lines).encode("ascii")
        content_id = next_id
        next_id += 1
        page_id = next_id
        next_id += 1
        objects.append(
            b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream"
        )
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>"
            ).encode("ascii")
        )
        page_object_ids.append(page_id)

    kids = " ".join(f"{page_id} 0 R" for page_id in page_object_ids)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_object_ids)} >>".encode("ascii")

    data = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj_id, obj in enumerate(objects, start=1):
        offsets.append(len(data))
        data.extend(f"{obj_id} 0 obj\n".encode("ascii"))
        data.extend(obj)
        data.extend(b"\nendobj\n")
    xref_offset = len(data)
    data.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    data.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        data.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    data.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    output.write_bytes(bytes(data))


def _extract_pages_count(blob: bytes) -> int | None:
    patterns = (
        rb"/Type\s*/Pages\b[^>]{0,400}?/Count\s+(\d+)",
        rb"/Count\s+(\d+)[^>]{0,400}?/Type\s*/Pages\b",
    )
    counts: list[int] = []
    for pattern in patterns:
        for match in re.finditer(pattern, blob, re.S):
            counts.append(int(match.group(1)))
    if counts:
        return max(counts)
    leaf_pages = re.findall(rb"/Type\s*/Page\b(?!s)", blob)
    if leaf_pages:
        return len(leaf_pages)
    return None


def count_pdf_pages(pdf_bytes: bytes) -> int:
    """Pure-Python PDF page count parser supporting uncompressed and FlateDecode object streams."""
    if not pdf_bytes.startswith(b"%PDF"):
        raise ValueError("input does not start with %PDF header")

    direct = _extract_pages_count(pdf_bytes)
    if direct is not None:
        return direct

    decompressed_chunks: list[bytes] = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf_bytes, re.S):
        raw = match.group(1)
        try:
            decompressed_chunks.append(zlib.decompress(raw))
        except zlib.error:
            continue
    if decompressed_chunks:
        from_streams = _extract_pages_count(b"\n".join(decompressed_chunks))
        if from_streams is not None:
            return from_streams

    raise ValueError("could not determine PDF page count")


# ---------------------------------------------------------------------------
# Chrome engine & CLI entrypoint
# ---------------------------------------------------------------------------


def command_output(completed: subprocess.CompletedProcess[bytes], limit: int = 2000) -> str:
    stdout = completed.stdout.decode("utf-8", errors="replace").strip()
    stderr = completed.stderr.decode("utf-8", errors="replace").strip()
    combined = "\n".join(part for part in (stdout, stderr) if part)
    if not combined:
        return "no stdout/stderr"
    if len(combined) > limit:
        return combined[-limit:]
    return combined


def render_with_chrome(html_path: Path, output: Path) -> bool:
    browser = (
        shutil.which("google-chrome")
        or shutil.which("chromium")
        or shutil.which("chromium-browser")
    )
    if not browser:
        return False
    output = output.resolve()
    if output.exists():
        output.unlink()
    command = [
        browser,
        "--headless",
        "--disable-gpu",
        "--no-sandbox",
        "--disable-dev-shm-usage",
        f"--print-to-pdf={output}",
        html_path.resolve().as_uri(),
    ]
    try:
        completed = subprocess.run(command, check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    except subprocess.TimeoutExpired as exc:
        raise ChromeRenderError("Chrome/Chromium PDF rendering timed out after 60s") from exc
    except OSError as exc:
        raise ChromeRenderError(f"Chrome/Chromium PDF rendering could not start: {exc}") from exc
    if completed.returncode != 0:
        command_text = " ".join(shlex.quote(part) for part in command)
        raise ChromeRenderError(
            f"Chrome/Chromium exited with code {completed.returncode}. "
            f"Command: {command_text}. Output: {command_output(completed)}"
        )
    if not output.exists() or not output.read_bytes().startswith(b"%PDF"):
        raise ChromeRenderError("Chrome/Chromium finished but did not create a valid PDF")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="trip bundle JSON path")
    parser.add_argument("output", help="PDF output path")
    parser.add_argument("--html-output", help="optional HTML preview output path")
    parser.add_argument("--pdf-engine", choices=["auto", "chrome", "simple"], default="auto")
    parser.add_argument("--skip-validation", action="store_true")
    args = parser.parse_args(argv)

    try:
        bundle = json.loads(Path(args.input).read_text(encoding="utf-8"))
        if not args.skip_validation:
            errors, warnings = validate_bundle(bundle)
            if errors:
                raise ValueError("bundle validation failed: " + "; ".join(errors))
            for warn in warnings:
                day_tag = f" [day {warn['day_index']}]" if warn.get("day_index") is not None else ""
                print(
                    f"warning ({warn.get('severity', 'medium')}) [{warn.get('code', 'unknown')}]{day_tag}: "
                    f"{warn.get('details', '')}",
                    file=sys.stderr,
                )
        html_text = render_html(bundle)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        html_output = Path(args.html_output) if args.html_output else output.with_suffix(".html")
        html_output.parent.mkdir(parents=True, exist_ok=True)
        html_output.write_text(html_text, encoding="utf-8")

        rendered = False
        if args.pdf_engine in ("auto", "chrome"):
            try:
                rendered = render_with_chrome(html_output, output)
            except ChromeRenderError as exc:
                if args.pdf_engine == "chrome":
                    raise
                raise RuntimeError(
                    "Chrome/Chromium is installed but PDF rendering failed; refusing to use "
                    f"the text-only fallback for final layout. Use --pdf-engine simple only "
                    f"when a degraded PDF is acceptable. {exc}"
                ) from exc
            if args.pdf_engine == "chrome" and not rendered:
                raise RuntimeError("Chrome/Chromium is unavailable")
        if not rendered:
            write_simple_pdf(html_to_text_pages(html_text), output)
        if not output.exists() or not output.read_bytes().startswith(b"%PDF"):
            raise RuntimeError("PDF output was not created correctly")
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(str(Path(args.output)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
