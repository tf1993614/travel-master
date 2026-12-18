#!/usr/bin/env python3
"""Publish a travel-master Trip Bundle (v1 or v2) via pure planning, HTML projection, and PDF engines.

Implements the ADR-0006 hybrid v2 layout in three explicit stages:
1. Pure `in-process` `plan_document(bundle) -> PlannedDocument` (layout gates,
   deterministic pagination, quantized ledger rows, canonical risk severities,
   legal attributions; zero disk I/O and zero mid-render `cost_compare` calls).
2. Pure `in-process` `render_html(source, *, template_text=None, css_text=None) -> str`
   projecting either a `PlannedDocument` or raw Trip Bundle with optional overrides.
3. Cross-seam `publish_pdf(bundle, output, *, html_output=None, engine="auto",
   skip_validation=False)` validating before any disk write, hoisting fallback FX
   reconciliation once on a working copy, projecting HTML, writing optional HTML
   preview, and delegating PDF creation to a `PdfEnginePort` adapter from `pdf_backend`.
"""

from __future__ import annotations

import argparse
import copy
import html
import json
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from pdf_backend import PdfEnginePort, resolve_pdf_engine  # noqa: E402
from provider_registry import required_attribution  # noqa: E402
from trip_bundle_v2 import (  # noqa: E402
    CANONICAL_COMPONENTS,
    COMPONENT_LABELS_ZH,
    FATIGUE_SHORT_LABELS_ZH,
    PREFERENCE_WEIGHTS,
    PROFILE_LABELS_ZH,
    TRAVEL_REGION_MAINLAND,
    TRAVEL_REGION_OVERSEAS,
    FxRateMissingError,
    OptionView,
    ResolvedDailyPlan,
    ResolvedLeg,
    ResolvedTicket,
    TripBundle,
    convert_money,
    currency_decimals,
    format_money_amount,
    is_v2_bundle,
    load_trip_bundle,
    normalize_risk_severity,
    parse_decimal,
    parse_money,
    round_money_amount,
    validate_currency,
)
from v1_compat import adapt_bundle_v1_to_v2  # noqa: E402
from validate_trip_bundle import validate_bundle  # noqa: E402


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

PLANNED_SECTIONS: tuple[str, ...] = (
    "overview",
    "costs",
    "ledger",
    "daily",
    "hotels",
    "travel_prep",
    "risks",
    "sources",
)

__all__ = [
    "BundleValidationError",
    "DAILY_COMPACT_PAGE_MM",
    "DAILY_COMPACT_SCALE",
    "DAILY_NORMAL_MAX_MM",
    "HOTEL_TABLE_MAX_LINES",
    "LayoutGates",
    "MAX_APPLICABLE_CARDS_PER_PAGE",
    "MAX_HOTELS_PER_PAGE",
    "PLANNED_SECTIONS",
    "PlannedDocument",
    "PlannedLedger",
    "PlannedLedgerRow",
    "PlannedPage",
    "PlannedRisk",
    "RISK_PAGE_MAX_MM",
    "SOURCE_TABLE_MAX_LINES",
    "TRAVEL_PREP_SPLIT_THRESHOLD",
    "main",
    "plan_document",
    "publish_pdf",
    "render_html",
    "render_pages",
]

STATUS_LABELS: dict[str, tuple[str, str]] = {
    "complete": ("完整", "st-complete"),
    "estimated": ("区间估算", "st-estimated"),
    "incomplete": ("缺数据", "st-incomplete"),
    "not_applicable": ("不适用", "st-na"),
    "unavailable": ("不可用", "st-na"),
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

ENTRY_SCOPE_LABELS: dict[str, str] = {
    "hmt_crossing": "港澳台签注",
    "schengen_area": "申根区入境",
    "transit": "第三国过境",
    "destination": "目的地入境",
}

ELIGIBILITY_LABELS: dict[str, str] = {
    "bilateral_mutual_recognition": "双边互认（可合法自驾）",
    "unilateral_conditional": "单方有条件认可（须持指定翻译件/认证件）",
    "idp_required": "须持合法国际驾照 (IDP)",
    "unverified_requires_check": "待官方复核",
}

TRAFFIC_SIDE_LABELS: dict[str, str] = {
    "LHT": "靠左行驶 (LHT)",
    "RHT": "靠右行驶 (RHT)",
}


# ---------------------------------------------------------------------------
# Public structured view-model & exceptions
# ---------------------------------------------------------------------------


class BundleValidationError(ValueError):
    """Raised by `publish_pdf` when pre-render Trip Bundle validation finds blocking errors."""

    def __init__(
        self,
        errors: Sequence[str],
        warnings: Sequence[Mapping[str, Any]] = (),
    ) -> None:
        self.errors: tuple[str, ...] = tuple(str(err) for err in errors)
        self.warnings: tuple[dict[str, Any], ...] = tuple(dict(warn) for warn in warnings)
        super().__init__("bundle validation failed: " + "; ".join(self.errors))


@dataclass(frozen=True)
class LayoutGates:
    """Conditional ADR-0006 layout switches derived from a Trip Bundle."""

    is_overseas: bool
    has_border_crossing: bool
    has_fx: bool
    multi_tz: bool
    need_ledger: bool
    has_travel_prep: bool
    is_five_section_layout: bool
    travel_regions: tuple[str, ...] = ()
    border_crossing_types: tuple[str, ...] = ()

    @property
    def overseas(self) -> bool:
        return self.is_overseas


@dataclass(frozen=True)
class PlannedLedgerRow:
    """Single quantized component row in the conditional Page 2b audit ledger."""

    component: str
    label: str
    amount: Decimal
    settlement_currency: str
    formatted_amount: str
    original_amounts: tuple[tuple[Decimal, str], ...] = ()
    original_display: str = "—"
    fx_rate_display: str = ""
    share_pct: Decimal = Decimal("0")


@dataclass(frozen=True)
class PlannedLedger:
    """Primary-option quantized audit ledger for conditional Page 2b."""

    option_id: str
    option_name: str
    settlement_currency: str
    has_fx: bool
    rows: tuple[PlannedLedgerRow, ...]
    components_sum: Decimal
    total: Decimal
    formatted_total: str
    original_currency_totals: Mapping[str, Decimal]
    formatted_original_totals: str
    fx_summary: str
    is_split: bool

    def row(self, component: str) -> PlannedLedgerRow | None:
        return next((item for item in self.rows if item.component == component), None)


@dataclass(frozen=True)
class PlannedRisk:
    """Resolved Risk Entry for Section 5a appendix with canonical severity."""

    code: str
    severity: str
    title: str
    details: str
    option_id: str | None = None
    day_index: int | None = None
    date: str | None = None
    meta_bits: tuple[str, ...] = ()


@dataclass(frozen=True)
class PlannedPage:
    """Deterministic pre-paginated A4 page descriptor."""

    section: str
    page_id: str
    css_class: str
    page_number: int
    total_pages: int
    footer: str
    compact: bool = False
    is_continuation: bool = False
    item_count: int = 0
    day_index: int | None = None
    subkind: str = ""


@dataclass(frozen=True)
class _PageSpec:
    section: str
    page_id: str
    css_class: str
    payload: Any
    compact: bool = False
    is_continuation: bool = False
    item_count: int = 0
    day_index: int | None = None
    subkind: str = ""


@dataclass(frozen=True)
class _PlanContext:
    bundle: TripBundle
    trip: Mapping[str, Any]
    cc: dict[str, Any]
    settlement: str
    gates: LayoutGates
    daily_plans: tuple[ResolvedDailyPlan, ...]
    travel_prep: Mapping[str, Any] | None
    primary_option_id: str | None
    primary_option: OptionView | None
    all_legs_by_id: Mapping[str, ResolvedLeg]
    energy_leg_by_id: Mapping[str, Mapping[str, Any]]
    energy_leg_by_route: Mapping[str, Mapping[str, Any]]
    energy_legs_by_day: Mapping[int, tuple[Mapping[str, Any], ...]]
    last_rental_leg_ids: frozenset[str]
    last_rental_route_ids: frozenset[str]


@dataclass(frozen=True)
class _RenderState:
    ctx: _PlanContext
    page_specs: tuple[_PageSpec, ...]


@dataclass(frozen=True)
class PlannedDocument:
    """Immutable Stage-1 document plan consumed by `render_html` and direct pagination tests."""

    title: str
    footer_title: str
    settlement_currency: str
    gates: LayoutGates
    pages: tuple[PlannedPage, ...]
    ledger: PlannedLedger | None
    risks: tuple[PlannedRisk, ...]
    legal_attributions: tuple[str, ...]
    recommended_option_id: str | None
    recommendation_status: str
    primary_option_id: str | None
    _render_state: _RenderState | None = field(default=None, repr=False, compare=False)

    @property
    def total_pages(self) -> int:
        return len(self.pages)

    @property
    def is_five_section_layout(self) -> bool:
        return self.gates.is_five_section_layout

    def pages_of(self, section: str) -> tuple[PlannedPage, ...]:
        return tuple(page for page in self.pages if page.section == section)

    def day_pages(self, day_index: int | None = None) -> tuple[PlannedPage, ...]:
        if day_index is None:
            return self.pages_of("daily")
        return tuple(page for page in self.pages if page.section == "daily" and page.day_index == day_index)

    def footers(self) -> tuple[str, ...]:
        return tuple(page.footer for page in self.pages)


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
    return COMPONENT_LABELS_ZH.get(component, component)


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


def fmt_orig_totals(orig: Mapping[str, Any] | None) -> str:
    if not orig:
        return "—"
    return " + ".join(fmt_orig_money(amt, cur) for cur, amt in orig.items())


def fmt_price_hint(hint: Any, default_currency: str = "CNY") -> str:
    if hint in (None, ""):
        return "—"
    if isinstance(hint, Mapping):
        cur = str(hint.get("currency") or default_currency).upper()
        if hint.get("min") not in (None, "") and hint.get("max") not in (None, ""):
            prefix = "¥" if cur == "CNY" else f"{cur} "
            try:
                lo = parse_decimal(hint["min"])
                hi = parse_decimal(hint["max"])
                places = currency_decimals(cur)
                lo_s = f"{lo:,.0f}" if (places == 0 or lo == lo.to_integral_value()) else f"{lo:,.{places}f}"
                hi_s = f"{hi:,.0f}" if (places == 0 or hi == hi.to_integral_value()) else f"{hi:,.{places}f}"
                return f"{prefix}{lo_s}–{hi_s}"
            except ValueError:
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


def _parse_iso_offset_minutes(iso_ts: str | None) -> int | None:
    if not iso_ts:
        return None
    text = str(iso_ts).strip()
    if text.endswith(("Z", "z")):
        return 0
    match = re.search(r"([+-])(\d{2}):(\d{2})$", text)
    if not match:
        return None
    sign, hh, mm = match.groups()
    total = int(hh) * 60 + int(mm)
    return -total if sign == "-" else total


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
    hrs, mins = divmod(abs(total_min), 60)
    label = f"UTC{sign}{hrs}:{mins:02d}" if mins else f"UTC{sign}{hrs}"
    return label, total_min


def iso_utc_offset_label(iso_ts: str | None, fallback_tz: str | None = None) -> str:
    offset_min = _parse_iso_offset_minutes(iso_ts)
    if offset_min is not None:
        sign = "+" if offset_min >= 0 else "-"
        hrs, mins = divmod(abs(offset_min), 60)
        return f"UTC{sign}{hrs}:{mins:02d}" if mins else f"UTC{sign}{hrs}"
    if fallback_tz:
        return tz_utc_offset(fallback_tz, str(iso_ts)[:10] if iso_ts else None)[0]
    return ""


def place_name_zh(place: Any) -> str:
    if isinstance(place, Mapping):
        return display(place.get("name_zh") or place.get("name"), "")
    return display(place, "")


def place_local_name(place: Any) -> str:
    if isinstance(place, Mapping):
        return display(place.get("local_name"), "")
    return ""


def trip_footer(trip: Mapping[str, Any]) -> str:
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


def table(headers: Sequence[str], rows: Sequence[Sequence[Any]], class_name: str = "") -> str:
    if not rows:
        return '<p class="empty">暂无记录。</p>'
    class_attr = f' class="{esc(class_name)}"' if class_name else ""
    head = "".join(f"<th>{esc(header)}</th>" for header in headers)
    body = "\n".join(
        "<tr>" + "".join(f"<td>{esc(display(cell, ''))}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    return f"<table{class_attr}><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def list_html(items: Sequence[Any], class_name: str = "lead-list") -> str:
    rendered = [f"<li>{esc(item)}</li>" for item in items if display(item, "")]
    if not rendered:
        return '<p class="empty">暂无备注。</p>'
    return f'<ul class="{esc(class_name)}">' + "".join(rendered) + "</ul>"


def estimated_table_row_lines(row: Sequence[Any], column_widths: Sequence[int]) -> int:
    counts = [est_lines(value, width) for value, width in zip(row, column_widths, strict=False)]
    return max(counts or [1])


def chunk_rows_by_estimated_height(
    rows: Sequence[Sequence[Any]],
    column_widths: Sequence[int],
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
        current.append(list(row))
        current_lines += row_lines
    if current:
        chunks.append(current)
    return chunks or [[]]


# ---------------------------------------------------------------------------
# Context derivation from indexed TripBundle (pure, zero I/O, zero cost_compare)
# ---------------------------------------------------------------------------


def _load_canonical_trip_bundle(source: TripBundle | Mapping[str, Any]) -> TripBundle:
    if isinstance(source, TripBundle):
        if source.is_v2:
            return source
        return load_trip_bundle(adapt_bundle_v1_to_v2(copy.deepcopy(source.raw)))
    if isinstance(source, Mapping):
        raw_dict = dict(source)
        working = raw_dict if is_v2_bundle(raw_dict) else adapt_bundle_v1_to_v2(raw_dict)
        return load_trip_bundle(working)
    return load_trip_bundle(source)


def _normalize_cc(bundle: TripBundle) -> dict[str, Any]:
    """Normalize cost_comparison into a safe canonical v2 view using indexed TripBundle options."""
    raw_cc = bundle.raw.get("cost_comparison")
    cc = dict(raw_cc) if isinstance(raw_cc, Mapping) else {}
    raw_settlement = cc.get("settlement_currency") or cc.get("currency") or bundle.settlement_currency or "CNY"
    try:
        settlement = validate_currency(raw_settlement)
    except ValueError:
        settlement = "CNY"

    priority = str(cc.get("priority_profile") or bundle.preferences_raw.get("priority") or "balanced")
    if priority not in PREFERENCE_WEIGHTS:
        priority = "balanced"
    weights = dict(cc["weights"]) if isinstance(cc.get("weights"), Mapping) else dict(PREFERENCE_WEIGHTS[priority])

    norm_options: list[dict[str, Any]] = []
    for raw_opt in cc.get("options") or ():
        if not isinstance(raw_opt, Mapping):
            continue
        opt_id = str(raw_opt.get("option_id") or raw_opt.get("id") or "")
        indexed_opt = bundle.options.get(opt_id)
        src_opt = indexed_opt.raw if indexed_opt is not None else {}
        status = str(
            raw_opt.get("status")
            or ("not_applicable" if src_opt.get("applicability") == "not_applicable" else "complete")
        )
        applicability = str(
            raw_opt.get("applicability")
            or src_opt.get("applicability")
            or ("not_applicable" if status == "not_applicable" else "applicable")
        )
        total = raw_opt.get("total")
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
                "original_currency_components": dict(raw_opt.get("original_currency_components") or {}),
                "original_currency_totals": dict(raw_opt.get("original_currency_totals") or {}),
                "metrics": dict(raw_opt.get("metrics") or {}),
                "scores": raw_opt.get("scores"),
                "missing_required": list(raw_opt.get("missing_required") or ()),
                "assumptions": list(raw_opt.get("assumptions") or ()),
            }
        )

    seen_ids = {o["option_id"] for o in norm_options}
    for opt_view in bundle.not_applicable_options():
        if opt_view.id not in seen_ids:
            norm_options.append(
                {
                    "option_id": opt_view.id,
                    "name": str(opt_view.name or option_label(opt_view.id)),
                    "template": str(opt_view.template or opt_view.id),
                    "applicability": "not_applicable",
                    "not_applicable_reason": opt_view.not_applicable_reason or "不适用",
                    "status": "not_applicable",
                    "is_blocked_contender": False,
                    "total": None,
                    "total_range": None,
                    "components": {},
                    "original_currency_components": {},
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
            else (
                "conditional"
                if cc.get("blocked_contenders")
                else ("estimated_recommended" if reco["status"] == "estimated" else "recommended")
            )
        )
    )

    summary = dict(cc.get("recommendation_summary") or {})
    if not summary.get("headline_zh"):
        if reco is not None:
            summary["headline_zh"] = (
                f"推荐方案「{reco['name']}」，估算总额 {fmt_settlement_money(reco['total'], settlement)}。"
            )
        else:
            summary["headline_zh"] = (
                "当前无完整可推荐方案（blocked_incomplete），所有适用方案均存在缺失必选费用或参数，请补全后再做正式推荐。"
            )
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
        "blocked_contenders": list(cc.get("blocked_contenders") or ()),
        "fx_rates_used": list(cc.get("fx_rates_used") or ()),
        "options": norm_options,
        "applicable": applicable,
        "not_applicable": [o for o in norm_options if o["applicability"] != "applicable"],
        "reco": reco,
    }


def _index_primary_energy_legs(
    bundle: TripBundle,
    primary_option_id: str | None,
) -> tuple[dict[str, Mapping[str, Any]], dict[str, Mapping[str, Any]], dict[int, tuple[Mapping[str, Any], ...]]]:
    by_id: dict[str, Mapping[str, Any]] = {}
    by_route: dict[str, Mapping[str, Any]] = {}
    by_day_lists: dict[int, list[Mapping[str, Any]]] = {}
    raw_ep = bundle.raw.get("energy_plan")
    if isinstance(raw_ep, Mapping) and raw_ep.get("schema_version") == "energy_plan.v2":
        for opt_ep in raw_ep.get("options") or ():
            if not isinstance(opt_ep, Mapping):
                continue
            if primary_option_id and str(opt_ep.get("option_id")) != str(primary_option_id):
                continue
            for veh_ep in opt_ep.get("vehicles") or ():
                if not isinstance(veh_ep, Mapping):
                    continue
                for leg_ep in veh_ep.get("legs") or ():
                    if not isinstance(leg_ep, Mapping):
                        continue
                    if leg_ep.get("leg_id"):
                        by_id[str(leg_ep["leg_id"])] = leg_ep
                    if leg_ep.get("route_id"):
                        by_route[str(leg_ep["route_id"])] = leg_ep
                    if leg_ep.get("day_index") not in (None, ""):
                        by_day_lists.setdefault(int(leg_ep["day_index"]), []).append(leg_ep)
    by_day = {day_i: tuple(items) for day_i, items in by_day_lists.items()}
    return by_id, by_route, by_day


def _build_plan_context(bundle: TripBundle) -> _PlanContext:
    trip = bundle.trip_raw
    cc = _normalize_cc(bundle)
    settlement = cc["settlement_currency"]
    daily_plans = bundle.daily_plans.items

    travel_regions = bundle.travel_regions or (TRAVEL_REGION_MAINLAND,)
    border_crossing_types: list[str] = []
    if bundle.border_crossing_type and bundle.border_crossing_type != "none":
        border_crossing_types.append(bundle.border_crossing_type)
    for opt_view in bundle.applicable_options():
        for leg in opt_view.legs:
            lbc = leg.geo.border_crossing_type
            if lbc and lbc != "none" and lbc not in border_crossing_types:
                border_crossing_types.append(lbc)
    has_border_crossing = bool(border_crossing_types)
    is_overseas = (TRAVEL_REGION_OVERSEAS in travel_regions) or has_border_crossing

    has_fx = bool(cc["fx_rates_used"]) or any(
        any(cur != settlement for cur in (opt.get("original_currency_totals") or {}))
        for opt in cc["applicable"]
    )

    day_tzs = {
        str(day.timezone or day.raw.get("timezone"))
        for day in daily_plans
        if (day.timezone or day.raw.get("timezone"))
    }
    item_tz_override = any(
        isinstance(it, Mapping)
        and it.get("timezone")
        and it.get("timezone") != (day.timezone or day.raw.get("timezone"))
        for day in daily_plans
        for it in (day.raw.get("timeline") or ())
    )
    multi_tz = len(day_tzs) > 1 or is_overseas or item_tz_override

    reco = cc["reco"]
    need_ledger = (reco is not None) and (has_fx or len(reco.get("components") or {}) > 6)

    tp_raw = bundle.raw.get("travel_prep")
    travel_prep = tp_raw if isinstance(tp_raw, Mapping) and bool(tp_raw) else None
    has_travel_prep = travel_prep is not None
    is_five_section_layout = (not is_overseas) and (not need_ledger) and (not has_travel_prep)

    gates = LayoutGates(
        is_overseas=is_overseas,
        has_border_crossing=has_border_crossing,
        has_fx=has_fx,
        multi_tz=multi_tz,
        need_ledger=need_ledger,
        has_travel_prep=has_travel_prep,
        is_five_section_layout=is_five_section_layout,
        travel_regions=travel_regions,
        border_crossing_types=tuple(border_crossing_types),
    )

    primary_option_id = bundle.daily_plan_option_id or cc["recommended_option_id"]
    primary_option = bundle.option_view(primary_option_id) if primary_option_id else None

    all_legs_by_id: dict[str, ResolvedLeg] = {}
    for opt in bundle.options.items:
        for leg in opt.legs:
            if leg.id and leg.id not in all_legs_by_id:
                all_legs_by_id[leg.id] = leg

    energy_by_id, energy_by_route, energy_by_day = _index_primary_energy_legs(bundle, primary_option_id)

    last_rental_leg_ids = primary_option.last_rental_leg_ids if primary_option is not None else frozenset()
    last_rental_route_ids_set: set[str] = set()
    if primary_option is not None:
        for leg in primary_option.rental_legs:
            if leg.id in last_rental_leg_ids and leg.route_id:
                last_rental_route_ids_set.add(leg.route_id)
        if not last_rental_route_ids_set and primary_option.rental_legs:
            tail_route = primary_option.rental_legs[-1].route_id
            if tail_route:
                last_rental_route_ids_set.add(tail_route)

    return _PlanContext(
        bundle=bundle,
        trip=trip,
        cc=cc,
        settlement=settlement,
        gates=gates,
        daily_plans=daily_plans,
        travel_prep=travel_prep,
        primary_option_id=primary_option_id,
        primary_option=primary_option,
        all_legs_by_id=MappingProxyType(all_legs_by_id),
        energy_leg_by_id=MappingProxyType(energy_by_id),
        energy_leg_by_route=MappingProxyType(energy_by_route),
        energy_legs_by_day=MappingProxyType(energy_by_day),
        last_rental_leg_ids=last_rental_leg_ids,
        last_rental_route_ids=frozenset(last_rental_route_ids_set),
    )


def _lookup_leg(ctx: _PlanContext, leg_id: str) -> ResolvedLeg | None:
    if ctx.primary_option is not None:
        leg = ctx.primary_option.legs.get(leg_id)
        if leg is not None:
            return leg
    return ctx.all_legs_by_id.get(leg_id)


def _lodging_display(day: ResolvedDailyPlan, ctx: _PlanContext) -> tuple[str, str, str, str]:
    """Return (type_label, name_zh, local_name, address_note) for a day's lodging."""
    lg = day.raw.get("lodging") if isinstance(day.raw.get("lodging"), Mapping) else {}
    ltype = str(lg.get("type") or "")
    type_label = LODGING_TYPE_LABELS.get(ltype, "住宿")

    if ltype == "hotel":
        hotel_rec = ctx.bundle.hotels.get(str(lg.get("hotel_id") or ""))
        hotel = hotel_rec.raw if hotel_rec is not None else {}
        name_zh = display(lg.get("name") or hotel.get("name_zh") or hotel.get("name"), "已选酒店")
        local_name = display(lg.get("local_name") or hotel.get("local_name"), "") if ctx.gates.is_overseas else ""
        addr = display(lg.get("address") or hotel.get("address"), "")
        if hotel.get("includes_early_checkin_night") is True:
            addr = (f"{addr} · " if addr else "") + "含早到提前入住夜"
        return type_label, name_zh, local_name, addr

    if ltype == "in_transit":
        tkt_id = lg.get("ticket_id")
        if not tkt_id and lg.get("leg_id"):
            leg = _lookup_leg(ctx, str(lg["leg_id"]))
            if leg is not None:
                tkt_id = leg.ticket_id
        tkt_rec = ctx.bundle.tickets.get(str(tkt_id or ""))
        tkt = tkt_rec.raw if tkt_rec is not None else {}
        fallback = f"过夜班次 {tkt.get('service_no')}" if tkt.get("service_no") else "过夜交通途中"
        name_zh = display(lg.get("name") or lg.get("reason"), fallback)
        return type_label, name_zh, "", display(lg.get("notes"), "")

    if ltype == "return_home":
        return type_label, display(lg.get("name"), "当日返程抵家（无需酒店）"), "", ""

    if ltype == "self_arranged":
        return type_label, display(lg.get("name"), "自行安排住宿"), "", display(lg.get("reason"), "")

    return type_label, display(lg.get("name"), "待定"), "", display(lg.get("address"), "")


# ---------------------------------------------------------------------------
# Section 1: Dual-Column Editorial Overview (Plan + Project)
# ---------------------------------------------------------------------------


def _entry_advisory_jurisdictions(item: Mapping[str, Any]) -> list[str]:
    raw_list = item.get("jurisdictions")
    if isinstance(raw_list, (list, tuple)) and raw_list:
        return [str(x).strip().upper() for x in raw_list if str(x).strip()]
    single = str(item.get("jurisdiction") or "").strip().upper()
    return [single] if single else []


def _entry_advisory_title(item: Mapping[str, Any]) -> str:
    explicit = display(item.get("title"), "")
    if explicit:
        return explicit
    jurs_txt = "/".join(_entry_advisory_jurisdictions(item))
    scope_lbl = ENTRY_SCOPE_LABELS.get(str(item.get("scope") or "").strip(), "")
    if scope_lbl and jurs_txt:
        return f"{scope_lbl}核验（{jurs_txt}）"
    if jurs_txt:
        return f"{jurs_txt} 入境核验"
    if scope_lbl:
        return f"{scope_lbl}核验"
    return "入境核验"


def _entry_advisory_short_tag(item: Mapping[str, Any]) -> str:
    jurs_txt = "/".join(_entry_advisory_jurisdictions(item))
    scope_lbl = ENTRY_SCOPE_LABELS.get(str(item.get("scope") or "").strip(), "")
    if jurs_txt and scope_lbl:
        return f"{jurs_txt} {scope_lbl}"
    if jurs_txt:
        return f"{jurs_txt} 入境核验"
    return truncate_visual(_entry_advisory_title(item), 18)


def _fx_snapshots_for_display(ctx: _PlanContext) -> list[Mapping[str, Any]]:
    used = [f for f in (ctx.cc.get("fx_rates_used") or ()) if isinstance(f, Mapping)]
    if used:
        return used
    return [fx.raw for fx in ctx.bundle.fx_rates.items]


def _format_rail_fx_summary(ctx: _PlanContext) -> tuple[str, str]:
    settlement = ctx.settlement
    snaps = _fx_snapshots_for_display(ctx)

    pairs: list[str] = []
    dates: list[str] = []
    providers: list[str] = []
    for snap in snaps[:4]:
        b = str(snap.get("base") or "").strip().upper()
        q = str(snap.get("quote") or "").strip().upper()
        rate = snap.get("rate")
        if b and rate is not None:
            if q == settlement or not q:
                pairs.append(f"{b} {rate}")
            elif b == settlement:
                pairs.append(f"1 {b}={rate} {q}")
            else:
                pairs.append(f"{b}/{q} {rate}")
        r_date = str(snap.get("rate_date") or "").strip()
        if r_date and r_date not in dates:
            dates.append(r_date)
        src_rec = ctx.bundle.sources.get(str(snap.get("source_id") or ""))
        prov = str(src_rec.raw.get("provider") or "").strip() if src_rec is not None else ""
        if prov and prov not in providers:
            providers.append(prov)

    rate_line = " · ".join(pairs) if pairs else "按 FX Snapshot 折算"
    meta_line = " · ".join([*dates[:1], *providers[:2]])
    return rate_line, meta_line


def _build_overview_rail_html(ctx: _PlanContext) -> str:
    trip = ctx.trip
    cc = ctx.cc
    settlement = ctx.settlement
    reco = cc["reco"]
    gates = ctx.gates
    travel_prep = ctx.travel_prep

    rail_extra = ""
    if gates.is_overseas:
        regions = gates.travel_regions
        region_val = "大陆 + 境外跨境" if ("mainland_china" in regions and "overseas" in regions) else "境外行程"
        bc_types = gates.border_crossing_types
        primary_bc = bc_types[0] if bc_types else ctx.bundle.border_crossing_type
        bc_lbl = BORDER_CROSSING_LABELS.get(primary_bc, primary_bc)
        origin_tz = trip.get("origin", {}).get("timezone") if isinstance(trip.get("origin"), Mapping) else None
        dests = trip.get("destinations") or ()
        dest_tz = dests[0].get("timezone") if (dests and isinstance(dests[0], Mapping)) else None
        tz_sub = bc_lbl
        if origin_tz and dest_tz:
            o_lbl, o_min = tz_utc_offset(origin_tz, trip.get("start_date"))
            d_lbl, d_min = tz_utc_offset(dest_tz, trip.get("start_date"))
            if o_min is not None and d_min is not None:
                if d_min == o_min:
                    tz_sub = f"{o_lbl} → {d_lbl}（无时差）"
                else:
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
        if gates.has_fx:
            fx_rates_line, fx_meta_line = _format_rail_fx_summary(ctx)
            fx_meta_html = f'\n            <div class="c-rail-sub">{esc(fx_meta_line)}</div>' if fx_meta_line else ""
            rail_extra += (
                f'          <div class="c-rail-block">\n'
                f'            <label>结算币与参考汇率</label>\n'
                f'            <div class="c-rail-val">{esc(settlement)}</div>\n'
                f'            <div class="c-rail-sub">{esc(fx_rates_line)}</div>{fx_meta_html}\n'
                f'          </div>\n'
            )
        tags: list[str] = []
        for bct in bc_types[:2]:
            lbl = BORDER_CROSSING_LABELS.get(bct, bct)
            if lbl not in tags:
                tags.append(lbl)
        if travel_prep:
            for ea in (travel_prep.get("entry_advisories") or ())[:2]:
                if isinstance(ea, Mapping):
                    tag = _entry_advisory_short_tag(ea)
                    if tag and tag not in tags:
                        tags.append(tag)
            for da in (travel_prep.get("driving_advisories") or ())[:2]:
                if isinstance(da, Mapping):
                    j = str(da.get("jurisdiction_name") or da.get("jurisdiction") or "")
                    if j:
                        dtag = f"{j}自驾核验"
                        if dtag not in tags:
                            tags.append(dtag)
        if tags:
            tag_spans = "".join(f"<span>{esc(t)}</span>" for t in tags[:5])
            rail_extra += (
                f'          <div class="c-rail-block">\n'
                f'            <label>跨境核验标签</label>\n'
                f'            <div class="c-rail-tags">{tag_spans}</div>\n'
                f'          </div>\n'
            )
    else:
        mode_note = "纯国内行程 · 含条件分项账本" if gates.need_ledger else "纯国内 5 段标准版式"
        rail_extra += (
            f'          <div class="c-rail-block">\n'
            f'            <label>行程区域与币种</label>\n'
            f'            <div class="c-rail-val">中国大陆 · {esc(settlement)}</div>\n'
            f'            <div class="c-rail-sub">{esc(mode_note)}</div>\n'
            f'          </div>\n'
        )

    w = cc["weights"]
    prof_zh = PROFILE_LABELS_ZH.get(cc["priority_profile"], cc["priority_profile"])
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
    return rail_extra


def _plan_overview_pages(ctx: _PlanContext) -> list[_PageSpec]:
    cc = ctx.cc
    reco = cc["reco"]
    max_first_page_days = 9 if (reco is not None and cc["blocked_contenders"]) else 10
    first_days = ctx.daily_plans[:max_first_page_days]
    overflow_days = ctx.daily_plans[max_first_page_days:]

    specs = [
        _PageSpec(
            section="overview",
            page_id="overview",
            css_class="overview",
            payload={"kind": "main", "days": first_days},
            is_continuation=False,
            item_count=len(first_days),
            subkind="main",
        )
    ]
    for idx in range(0, len(overflow_days), 16):
        chunk = overflow_days[idx : idx + 16]
        c_num = (idx // 16) + 2
        specs.append(
            _PageSpec(
                section="overview",
                page_id=f"overview-cont-{c_num}",
                css_class="overview",
                payload={"kind": "continuation", "cont_num": c_num, "days": chunk},
                is_continuation=True,
                item_count=len(chunk),
                subkind="continuation",
            )
        )
    return specs


def _render_overview_schedule_rows(days: Sequence[ResolvedDailyPlan], ctx: _PlanContext) -> str:
    rows: list[str] = []
    for day in days:
        raw_day = day.raw
        bp = raw_day.get("base_place") if isinstance(raw_day.get("base_place"), Mapping) else {}
        bp_zh = display(bp.get("name_zh") or raw_day.get("location"), "待定")
        bp_local = place_local_name(bp) if ctx.gates.is_overseas else ""
        local_line = f"<div class='sub-local'>{esc(bp_local)}</div>" if bp_local else ""
        d_date = display(raw_day.get("date"), "")
        d_mmdd = d_date[5:] if len(d_date) >= 10 else d_date
        day_tz = day.timezone or raw_day.get("timezone")
        tz_line = ""
        if ctx.gates.multi_tz and day_tz:
            tz_short, _ = tz_utc_offset(day_tz, d_date)
            tz_line = f"<div class='sub-local'>{esc(tz_short)}</div>"
        idl_line = ""
        if raw_day.get("date_repeat_reason") == "date_line_crossing":
            idl_line = "<div class='sub-local warn-text'>跨日界线(同日)</div>"
        elif raw_day.get("date_gap_reason") == "date_line_crossing":
            idl_line = "<div class='sub-local warn-text'>跨日界线(+2日)</div>"
        lg_type_lbl, lg_name, _, _ = _lodging_display(day, ctx)
        rows.append(
            f"<tr><td><strong>D{esc(display(raw_day.get('day_index'), ''))}</strong>"
            f"<div class='sub-local'>{esc(d_mmdd)}</div>{tz_line}{idl_line}</td>"
            f"<td><strong>{esc(bp_zh)}</strong>{local_line}</td>"
            f"<td><span class='pill-muted'>{esc(lg_type_lbl)}</span> {esc(lg_name)}</td></tr>"
        )
    return "".join(rows)


def _project_overview_page(spec: _PageSpec, ctx: _PlanContext) -> str:
    payload = spec.payload
    region_col = "核心地区（双语）" if ctx.gates.is_overseas else "当日地区"
    rows_html = _render_overview_schedule_rows(payload["days"], ctx)
    if payload["kind"] == "continuation":
        c_num = payload["cont_num"]
        return f"""      <h1 class="page-title">日程骨架（续 {c_num}）</h1>
      <table class="compact-table">
        <thead><tr><th style="width:18%">日程</th><th style="width:42%">{region_col}</th><th style="width:40%">晚间住宿状态</th></tr></thead>
        <tbody>{rows_html}</tbody>
      </table>"""

    trip = ctx.trip
    cc = ctx.cc
    settlement = ctx.settlement
    reco = cc["reco"]
    gates = ctx.gates
    rail_extra = _build_overview_rail_html(ctx)

    days_cnt = int(trip.get("days") or len(ctx.daily_plans) or 1)
    nights_cnt = max(0, days_cnt - 1)
    origin_zh = place_name_zh(trip.get("origin"))
    dest_summary = display(
        trip.get("destination")
        or " / ".join(place_name_zh(d) for d in (trip.get("destinations") or ()) if place_name_zh(d)),
        "目的地",
    )
    start_date = display(trip.get("start_date"), "")
    end_date = display(trip.get("end_date"), "")
    end_short = end_date[5:] if len(end_date) >= 10 else end_date

    if reco is not None:
        reco_tag = {
            "conditional": "条件推荐",
            "estimated_recommended": "区间估算推荐",
            "recommended": "综合推荐",
        }.get(cc["recommendation_status"], "综合推荐")
        sc = reco.get("scores")
        score_txt = f" · {float(sc['total']):.1f} 分" if isinstance(sc, Mapping) and sc.get("total") is not None else ""
        if reco.get("total_range"):
            tr = reco["total_range"]
            orig_span = (
                f"<span>区间 {esc(fmt_settlement_money(tr.get('min'), settlement))}–"
                f"{esc(fmt_settlement_money(tr.get('max'), settlement))}</span>"
            )
            if gates.has_fx and reco.get("original_currency_totals"):
                orig_span += f"<span>{esc(fmt_orig_totals(reco['original_currency_totals']))}</span>"
        elif gates.has_fx and reco.get("original_currency_totals"):
            orig_span = f"<span>{esc(fmt_orig_totals(reco['original_currency_totals']))}</span>"
        else:
            orig_span = f"<span>{esc(settlement)} 单币种结算</span>"
        is_conditional = cc["recommendation_status"] == "conditional" or bool(cc["blocked_contenders"])
        banner_cls = "c-reco-banner is-conditional" if is_conditional else "c-reco-banner"
        banner_html = (
            f'          <div class="{banner_cls}">\n'
            f'            <div><label>主推方案（{esc(reco_tag)}{esc(score_txt)}）</label><strong>{esc(reco["name"])}</strong></div>\n'
            f'            <div class="c-reco-amt"><label>估算总额</label><strong>{esc(fmt_settlement_money(reco["total"], settlement))}</strong>{orig_span}</div>\n'
            f'          </div>'
        )
        if cc["blocked_contenders"]:
            bc_names = "、".join(
                str(b.get("name") or b.get("option_id") or "")
                for b in cc["blocked_contenders"][:2]
                if isinstance(b, Mapping)
            )
            banner_html += (
                f'\n          <div class="alert-warn" style="margin-bottom:2.4mm">'
                f'<strong>Blocked Contender 条件推荐预警：</strong>存在 {len(cc["blocked_contenders"])} 个未补全潜在竞争方案'
                f'（{esc(bc_names)}），补齐缺失报价或参数后可能改变最终推荐。</div>'
            )
    else:
        banner_html = (
            f'          <div class="c-reco-banner is-blocked">\n'
            f'            <div><label>推荐状态（blocked_incomplete）</label><strong>暂无可正式推荐方案 — 请补全缺失必选数据</strong></div>\n'
            f'            <div class="c-reco-amt"><label>适用方案</label><strong>{len(cc["applicable"])} 项待补齐</strong><span>详见成本对比看板</span></div>\n'
            f'          </div>'
        )

    reasons = list(cc["recommendation_summary"].get("reasons_zh") or ())
    if reco is not None:
        vs_cost = cc["recommendation_summary"].get("vs_lowest_cost")
        if vs_cost and len(reasons) < 3:
            reasons.append(str(vs_cost))
    lead_html = list_html(reasons[:4], "lead-list")

    toc_parts = ["总览", "2×2 成本看板" + ("（+ 主推方案分项账本）" if gates.need_ledger else ""), "双栏每日计划", "住宿总览"]
    if gates.has_travel_prep:
        toc_parts.append("出发前跨境核对清单（条件页）")
    toc_parts.append("风险与来源索引")
    toc_prefix = "页序（标准 5 段）：" if gates.is_five_section_layout else "页序："
    toc_note = toc_prefix + " → ".join(toc_parts) + "。"

    return f"""      <div class="c-split-overview">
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
            <tbody>{rows_html}</tbody>
          </table>
          <p class="source-note">{esc(toc_note)}</p>
        </div>
      </div>"""


# ---------------------------------------------------------------------------
# Section 2a: 2x2 Transport Option Comparison Dashboard (Plan + Project)
# ---------------------------------------------------------------------------


def _fx_source_summary(ctx: _PlanContext) -> str:
    fx_used = ctx.cc["fx_rates_used"]
    if not fx_used:
        return ""
    dates = sorted({str(f.get("rate_date")) for f in fx_used if isinstance(f, Mapping) and f.get("rate_date")})
    providers = sorted(
        {
            str(src.raw.get("provider") or "")
            for f in fx_used
            if isinstance(f, Mapping)
            for src in (ctx.bundle.sources.get(str(f.get("source_id") or "")),)
            if src is not None
        }
        - {""}
    )
    meta_parts = [*dates[:1], *providers[:2]]
    meta_label = f"（{' · '.join(meta_parts)}）" if meta_parts else ""
    pairs = "，".join(
        f"1 {f.get('base')} = {f.get('rate')} {f.get('quote')}"
        for f in fx_used
        if isinstance(f, Mapping) and f.get("base") and f.get("quote") and f.get("rate") is not None
    )
    return f"FX Snapshot 参考汇率{meta_label}：{pairs}（零隐性汇差，先科目舍入后累加）。"


def _plan_cost_dashboard_pages(ctx: _PlanContext) -> list[_PageSpec]:
    applicable = ctx.cc["applicable"]
    not_app = ctx.cc["not_applicable"]
    card_chunks = [
        applicable[i : i + MAX_APPLICABLE_CARDS_PER_PAGE]
        for i in range(0, len(applicable), MAX_APPLICABLE_CARDS_PER_PAGE)
    ] or [[]]

    specs: list[_PageSpec] = []
    total_chunks = len(card_chunks)
    for c_idx, chunk in enumerate(card_chunks, start=1):
        specs.append(
            _PageSpec(
                section="costs",
                page_id=f"costs-{c_idx}",
                css_class="costs",
                payload={
                    "chunk_idx": c_idx,
                    "total_chunks": total_chunks,
                    "options": tuple(chunk),
                    "include_not_applicable": bool(not_app) and c_idx == total_chunks,
                },
                is_continuation=c_idx > 1,
                item_count=len(chunk),
                subkind="dashboard",
            )
        )
    return specs


def _render_option_card(opt: Mapping[str, Any], ctx: _PlanContext) -> str:
    settlement = ctx.settlement
    reco = ctx.cc["reco"]
    has_fx = ctx.gates.has_fx
    need_ledger = ctx.gates.need_ledger

    st_lbl, st_cls = STATUS_LABELS.get(opt["status"], (opt["status"], "st-na"))
    m = opt.get("metrics") or {}
    sc = opt.get("scores")
    is_reco = reco is not None and opt["option_id"] == reco["option_id"]
    is_bc = bool(opt.get("is_blocked_contender"))
    card_cls = "b-opt-card is-reco" if is_reco else ("b-opt-card is-bc" if is_bc else "b-opt-card")

    if isinstance(sc, Mapping) and sc.get("badges"):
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
        sub_price_html = (
            f"<span>估算区间 {esc(fmt_settlement_money(tr.get('min'), settlement))}–"
            f"{esc(fmt_settlement_money(tr.get('max'), settlement))}</span>"
        )
        if has_fx and opt.get("original_currency_totals"):
            sub_price_html += f"<span>{esc(fmt_orig_totals(opt['original_currency_totals']))}</span>"
    elif opt["status"] == "incomplete":
        sub_price_html = "<span>仅已知下界（含缺失必选费用）</span>"
        if has_fx and opt.get("original_currency_totals"):
            sub_price_html += f"<span>已知原币：{esc(fmt_orig_totals(opt['original_currency_totals']))}</span>"
    elif has_fx and opt.get("original_currency_totals"):
        sub_price_html = f"<span>{esc(fmt_orig_totals(opt['original_currency_totals']))}</span>"
    else:
        sub_price_html = f"<span>{esc(settlement)} 单币种估算</span>"

    if isinstance(sc, Mapping) and sc.get("total") is not None:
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
    fat_key = str(m.get("driving_fatigue") or "none")
    fat_txt = FATIGUE_SHORT_LABELS_ZH.get(fat_key, str(m.get("driving_fatigue") or "—"))

    return (
        f"<div class='{card_cls}'>"
        f"<div class='b-card-top'>"
        f"  <div><span class='st-pill {st_cls}'>{esc(st_lbl)}</span> {badges_html}</div>"
        f"  <div class='b-card-score'>{score_bar}</div>"
        f"</div>"
        f"<div class='b-card-title'>{esc(opt['name'])}</div>"
        f"<div class='b-card-price'>{esc(price_line)}{sub_price_html}</div>"
        f"<div class='b-card-metrics'>"
        f"  <div><label>门到门</label><b>{esc(d2d)}</b></div>"
        f"  <div><label>中转</label><b>{esc(tr_txt)}</b></div>"
        f"  <div><label>驾驶疲劳</label><b>{esc(fat_txt)}</b></div>"
        f"</div>"
        f"<div class='b-card-comps'>{comp_lines}</div>"
        f"{miss_html}"
        f"</div>"
    )


def _project_cost_dashboard_page(spec: _PageSpec, ctx: _PlanContext) -> str:
    payload = spec.payload
    cc = ctx.cc
    reco = cc["reco"]
    settlement = ctx.settlement
    has_fx = ctx.gates.has_fx
    need_ledger = ctx.gates.need_ledger
    c_idx = payload["chunk_idx"]
    total_chunks = payload["total_chunks"]

    cards_html = [_render_option_card(opt, ctx) for opt in payload["options"]]

    na_block = ""
    if payload["include_not_applicable"]:
        na_strip = "；".join(
            f"「{o['name']}」（{display(o.get('not_applicable_reason'), '不适用')}）"
            for o in cc["not_applicable"]
        )
        na_block = f"<div class='b-na-strip'><strong>已淘汰方案（not_applicable）：</strong>{esc(na_strip)}</div>"

    if has_fx:
        note_txt = _fx_source_summary(ctx)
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
        alert_html = f'<div class="alert-danger"><strong>推荐阻断（blocked_incomplete）：</strong>{esc(headline)}</div>'
    elif cc["recommendation_status"] == "conditional":
        alert_html = f'<div class="alert-warn"><strong>条件推荐结论：</strong>{esc(headline)}</div>'
    else:
        alert_html = f'<div class="alert-info"><strong>核心结论：</strong>{esc(headline)}</div>'

    suffix = f" ({c_idx}/{total_chunks})" if total_chunks > 1 else ""
    grid_html = (
        f'<div class="b-card-grid">{"".join(cards_html)}</div>'
        if cards_html
        else '<p class="empty">暂无适用交通方案。</p>'
    )
    return f"""      <h1 class="page-title">交通与成本对比看板{suffix}</h1>
      {alert_html}
      {grid_html}
      {na_block}
      <p class="source-note">{esc(note_txt)}</p>"""


# ---------------------------------------------------------------------------
# Section 2b: Conditional Audit Ledger (Pure Plan + Project, zero cost_compare)
# ---------------------------------------------------------------------------


def _parse_original_currency_components(reco: Mapping[str, Any]) -> dict[str, tuple[tuple[Decimal, str], ...]]:
    """Parse already-present original_currency_components purely without invoking cost_compare."""
    raw_orig = reco.get("original_currency_components")
    if not isinstance(raw_orig, Mapping):
        return {}
    parsed: dict[str, tuple[tuple[Decimal, str], ...]] = {}
    for comp, items in raw_orig.items():
        rows: list[tuple[Decimal, str]] = []
        if isinstance(items, (list, tuple)):
            for entry in items:
                if isinstance(entry, (list, tuple)) and len(entry) == 2:
                    try:
                        cur = validate_currency(entry[1])
                        amt = round_money_amount(parse_decimal(entry[0]), cur)
                        rows.append((amt, cur))
                    except ValueError:
                        continue
        elif isinstance(items, Mapping):
            for cur_raw, amt_raw in sorted(items.items()):
                try:
                    cur = validate_currency(cur_raw)
                    amt = round_money_amount(parse_decimal(amt_raw), cur)
                    rows.append((amt, cur))
                except ValueError:
                    continue
        if rows:
            parsed[str(comp)] = tuple(rows)
    return parsed


def _build_ledger_deltas(ctx: _PlanContext, reco: Mapping[str, Any], reco_total_dec: Decimal) -> tuple[dict[str, str], ...]:
    settlement = ctx.settlement
    reco_min = int((reco.get("metrics") or {}).get("door_to_door_min") or 0)
    deltas: list[dict[str, str]] = []
    for opt in ctx.cc["applicable"]:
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
        deltas.append(
            {
                "name": opt["name"],
                "st_lbl": st_lbl,
                "st_cls": st_cls,
                "diff_money": diff_money,
                "diff_dur": diff_dur,
                "note": note,
            }
        )
    return tuple(deltas)


def _plan_ledger_section(ctx: _PlanContext) -> tuple[PlannedLedger | None, list[_PageSpec]]:
    if not ctx.gates.need_ledger or ctx.cc["reco"] is None:
        return None, []

    reco = ctx.cc["reco"]
    settlement = ctx.settlement
    has_fx = ctx.gates.has_fx
    components = reco.get("components") or {}

    ordered_keys = [k for k in CANONICAL_COMPONENTS if k in components]
    for k in components:
        if k not in ordered_keys:
            ordered_keys.append(k)

    quantized_vals = {k: round_money_amount(parse_decimal(components[k]), settlement) for k in ordered_keys}
    comp_sum = sum(quantized_vals.values(), Decimal("0"))
    reco_total_dec = (
        round_money_amount(parse_decimal(reco["total"]), settlement)
        if reco.get("total") not in (None, "")
        else comp_sum
    )

    fx_rate_by_cur: dict[str, str] = {}
    for snap in ctx.cc["fx_rates_used"]:
        if isinstance(snap, Mapping) and snap.get("base") and snap.get("quote") and snap.get("rate") is not None:
            b = str(snap["base"]).upper()
            q = str(snap["quote"]).upper()
            if q == settlement:
                fx_rate_by_cur[b] = f"1 {b} = {snap['rate']} {q}"
            elif b == settlement:
                fx_rate_by_cur[q] = f"1 {b} = {snap['rate']} {q}（倒数）"

    parsed_orig = _parse_original_currency_components(reco) if has_fx else {}
    rows: list[PlannedLedgerRow] = []
    for k in ordered_keys:
        val_dec = quantized_vals[k]
        pct = (val_dec / reco_total_dec * Decimal("100")) if reco_total_dec > 0 else Decimal("0")
        orig_amounts = parsed_orig.get(k, ())
        if has_fx:
            if orig_amounts:
                orig_disp = " + ".join(fmt_orig_money(amt, cur) for amt, cur in orig_amounts)
                rate_parts = sorted(
                    {fx_rate_by_cur.get(cur, f"{cur}→{settlement}") for _, cur in orig_amounts if cur != settlement}
                )
                rates_disp = " / ".join(rate_parts) if rate_parts else f"原币 {settlement}"
            else:
                orig_disp = "—"
                rates_disp = "见汇率快照"
        else:
            orig_disp = "—"
            rates_disp = ""
        rows.append(
            PlannedLedgerRow(
                component=k,
                label=component_label(k),
                amount=val_dec,
                settlement_currency=settlement,
                formatted_amount=fmt_settlement_money(val_dec, settlement),
                original_amounts=orig_amounts,
                original_display=orig_disp,
                fx_rate_display=rates_disp,
                share_pct=pct,
            )
        )

    orig_totals_dict: dict[str, Decimal] = {}
    for cur_raw, amt_raw in (reco.get("original_currency_totals") or {}).items():
        try:
            cur = validate_currency(cur_raw)
            orig_totals_dict[cur] = round_money_amount(parse_decimal(amt_raw), cur)
        except ValueError:
            continue

    deltas = _build_ledger_deltas(ctx, reco, reco_total_dec)
    assump_list = tuple(zh_assumption(a) for a in (reco.get("assumptions") or ()))

    est_height_mm = (
        28.0
        + (len(ordered_keys) + 2) * 6.5
        + (16.0 + len(deltas) * 9.5 if deltas else 0.0)
        + (12.0 + sum(est_lines(a, 78) * 4.5 + 1.5 for a in assump_list) if assump_list else 0.0)
    )
    is_split = est_height_mm > 246.0
    fx_summary = _fx_source_summary(ctx) if has_fx else ""

    ledger = PlannedLedger(
        option_id=str(reco["option_id"]),
        option_name=str(reco["name"]),
        settlement_currency=settlement,
        has_fx=has_fx,
        rows=tuple(rows),
        components_sum=comp_sum,
        total=reco_total_dec,
        formatted_total=fmt_settlement_money(reco_total_dec, settlement),
        original_currency_totals=MappingProxyType(orig_totals_dict),
        formatted_original_totals=fmt_orig_totals(reco.get("original_currency_totals")),
        fx_summary=fx_summary,
        is_split=is_split,
    )

    subkind = "multicurrency" if has_fx else "single_currency"
    if not is_split:
        return ledger, [
            _PageSpec(
                section="ledger",
                page_id="costs-ledger",
                css_class="costs costs-ledger",
                payload={"part": "single", "ledger": ledger, "deltas": deltas, "assumptions": assump_list},
                is_continuation=False,
                item_count=len(ledger.rows),
                subkind=subkind,
            )
        ]

    return ledger, [
        _PageSpec(
            section="ledger",
            page_id="costs-ledger",
            css_class="costs costs-ledger",
            payload={"part": "first", "ledger": ledger, "deltas": deltas, "assumptions": assump_list},
            is_continuation=False,
            item_count=len(ledger.rows),
            subkind=subkind,
        ),
        _PageSpec(
            section="ledger",
            page_id="costs-ledger-2",
            css_class="costs costs-ledger",
            payload={"part": "second", "ledger": ledger, "deltas": deltas, "assumptions": assump_list},
            is_continuation=True,
            item_count=len(deltas),
            subkind="continuation",
        ),
    ]


def _project_ledger_page(spec: _PageSpec, _ctx: _PlanContext) -> str:
    payload = spec.payload
    ledger: PlannedLedger = payload["ledger"]
    deltas: tuple[dict[str, str], ...] = payload["deltas"]
    assump_list: tuple[str, ...] = payload["assumptions"]
    settlement = ledger.settlement_currency

    if ledger.has_fx:
        row_html = "".join(
            f"<tr><td><strong>{esc(r.label)}</strong></td>"
            f"<td class='num'>{esc(r.original_display)}</td>"
            f"<td class='num muted'>{esc(r.fx_rate_display)}</td>"
            f"<td class='num'><strong>{esc(r.formatted_amount)}</strong></td></tr>"
            for r in ledger.rows
        )
        ledger_table = f"""      <table class="cost-table">
        <thead><tr><th style="width:27%">规范成本科目（13 科目体系）</th><th style="width:29%">原始币种报价</th><th style="width:22%">FX Snapshot 参考汇率</th><th style="width:22%">折算结算币（{esc(settlement)}）</th></tr></thead>
        <tbody>
          {row_html}
          <tr class="row-total"><td><strong>主推方案合计（先科目舍入后累加）</strong></td><td class="num"><strong>{esc(ledger.formatted_original_totals)}</strong></td><td class="num muted">零隐性汇差</td><td class="num"><strong>{esc(ledger.formatted_total)}</strong></td></tr>
        </tbody>
      </table>"""
        page_title = "主推方案多币种分项审计账本（条件审计页）"
        intro_note = (
            "本页因涉及多币种折算或主推方案非零科目超过 6 项而自动展开，"
            "所有科目先按 FX Snapshot 全精度折算后舍入，再逐项累加，分项之和严格等于总额。"
        )
    else:
        row_html = "".join(
            f"<tr><td><strong>{esc(r.label)}</strong></td>"
            f"<td class='num'><strong>{esc(r.formatted_amount)}</strong></td>"
            f"<td class='num muted'>{r.share_pct:.1f}%</td></tr>"
            for r in ledger.rows
        )
        ledger_table = f"""      <table class="cost-table">
        <thead><tr><th style="width:46%">规范成本科目（13 科目体系）</th><th style="width:30%">结算币金额（{esc(settlement)}）</th><th style="width:24%">占总额比例</th></tr></thead>
        <tbody>
          {row_html}
          <tr class="row-total"><td><strong>主推方案合计（分项求和严格对账）</strong></td><td class="num"><strong>{esc(ledger.formatted_total)}</strong></td><td class="num"><strong>100.0%</strong></td></tr>
        </tbody>
      </table>"""
        page_title = "主推方案分项审计账本（条件审计页）"
        intro_note = (
            f"本页因主推方案非零科目超过 6 项（共 {len(ledger.rows)} 项）而自动展开，"
            "确保每一笔非零成本科目完整可审计，且分项金额之和严格等于打印总价。"
        )

    delta_section = ""
    if deltas:
        delta_rows = "".join(
            f"<tr><td><strong>{esc(d['name'])}</strong> <span class='st-pill {d['st_cls']}'>{esc(d['st_lbl'])}</span></td>"
            f"<td class='num'>{esc(d['diff_money'])}</td>"
            f"<td class='num'>{esc(d['diff_dur'])}</td>"
            f"<td>{esc(d['note'])}</td></tr>"
            for d in deltas
        )
        delta_section = f"""      <h2 class="section-title">2. 备选方案相对主推差额与缺项备忘</h2>
      <table class="cost-table">
        <thead><tr><th style="width:30%">备选方案</th><th style="width:15%">费用差额</th><th style="width:13%">耗时差额</th><th style="width:42%">区间 / 缺项 / 关键假设</th></tr></thead>
        <tbody>{delta_rows}</tbody>
      </table>"""

    assump_section = ""
    if assump_list:
        assump_section = (
            f'      <h2 class="section-title">{"3" if deltas else "2"}. 主推方案估算假设</h2>\n'
            f"      {list_html(assump_list, 'notes-list')}"
        )

    fx_footer_note = f'<p class="source-note">{esc(ledger.fx_summary)}</p>' if ledger.has_fx else ""

    if payload["part"] == "single":
        return f"""      <h1 class="page-title">{page_title}</h1>
      <p class="source-note">{esc(intro_note)}</p>
      <h2 class="section-title" style="margin-top:2mm">1. 主推方案逐项对账：{esc(ledger.option_name)}</h2>
{ledger_table}
{delta_section}
{assump_section}
      {fx_footer_note}"""
    if payload["part"] == "first":
        return f"""      <h1 class="page-title">{page_title} (1/2)</h1>
      <p class="source-note">{esc(intro_note)}</p>
      <h2 class="section-title" style="margin-top:2mm">1. 主推方案逐项对账：{esc(ledger.option_name)}</h2>
{ledger_table}
      {fx_footer_note}"""
    return f"""      <h1 class="page-title">{page_title} (2/2)</h1>
{delta_section}
{assump_section}"""


# ---------------------------------------------------------------------------
# Section 3: Daily Plans (Plan + Project, Boarding Pass + Compact / D{n} (续))
# ---------------------------------------------------------------------------


def _build_flight_card(tkt_rec: ResolvedTicket, leg: ResolvedLeg | None, ctx: _PlanContext) -> dict[str, Any]:
    tkt = tkt_rec.raw
    orig_hub = tkt.get("origin_hub") if isinstance(tkt.get("origin_hub"), Mapping) else {}
    dest_hub = tkt.get("destination_hub") if isinstance(tkt.get("destination_hub"), Mapping) else {}
    fd = tkt.get("flight_details") if isinstance(tkt.get("flight_details"), Mapping) else {}
    segments = fd.get("segments") if isinstance(fd.get("segments"), (list, tuple)) else ()

    first_seg = segments[0] if segments and isinstance(segments[0], Mapping) else {}
    last_seg = segments[-1] if segments and isinstance(segments[-1], Mapping) else {}

    orig_iata = str(orig_hub.get("code") or first_seg.get("origin_code") or "").strip()
    orig_term = str(orig_hub.get("terminal") or "").strip()
    from_code = f"{orig_iata} {orig_term}".strip() or place_name_zh(orig_hub)[:4] or "出发"

    dest_iata = str(dest_hub.get("code") or last_seg.get("destination_code") or "").strip()
    dest_term = str(dest_hub.get("terminal") or "").strip()
    to_code = f"{dest_iata} {dest_term}".strip() or place_name_zh(dest_hub)[:4] or "抵达"

    dep_at = str(tkt.get("depart_at") or "")
    arr_at = str(tkt.get("arrive_at") or "")
    dep_hhmm = dep_at[11:16] if len(dep_at) >= 16 else ""
    arr_hhmm = arr_at[11:16] if len(arr_at) >= 16 else ""

    day_delta: int | None = None
    arrive_offset = ""
    if len(dep_at) >= 10 and len(arr_at) >= 10:
        try:
            day_delta = (date.fromisoformat(arr_at[:10]) - date.fromisoformat(dep_at[:10])).days
            if day_delta > 0:
                arrive_offset = f"+{day_delta}天"
            elif day_delta < 0:
                arrive_offset = f"{day_delta}天"
        except ValueError:
            day_delta = None

    dep_tz_lbl = iso_utc_offset_label(dep_at, orig_hub.get("timezone"))
    arr_tz_lbl = iso_utc_offset_label(arr_at, dest_hub.get("timezone"))
    show_tz = ctx.gates.multi_tz or (bool(dep_tz_lbl and arr_tz_lbl) and dep_tz_lbl != arr_tz_lbl)

    dep_off_min = _parse_iso_offset_minutes(dep_at)
    arr_off_min = _parse_iso_offset_minutes(arr_at)
    idl_note = ""
    if dep_off_min is not None and arr_off_min is not None and day_delta is not None:
        offset_delta_h = (arr_off_min - dep_off_min) / 60.0
        if offset_delta_h >= 12.0:
            idl_note = f"跨国际日期变更线 · 西行+{day_delta}天" if day_delta > 0 else "跨国际日期变更线 · 西行"
        elif offset_delta_h <= -12.0:
            idl_note = f"跨国际日期变更线 · 东行{day_delta}天" if day_delta < 0 else "跨国际日期变更线 · 东行同日"
    if not idl_note and fd.get("date_line_crossing") is True:
        idl_note = "跨国际日期变更线"

    stops = int(fd.get("stops") or (max(0, len(segments) - 1) if segments else 0))
    stops_lbl = "直飞" if stops == 0 else f"经停/中转 {stops} 次"
    dur_lbl = fmt_min(tkt_rec.duration_min if tkt_rec.duration_min is not None else tkt.get("duration_min"))
    service_no = display(tkt.get("service_no"), "航班")
    carrier = str(tkt.get("carrier") or "").strip()
    fno_line = f"{service_no} · {stops_lbl} · {dur_lbl}"

    bag = fd.get("checked_baggage") if isinstance(fd.get("checked_baggage"), Mapping) else {}
    if bag.get("included") is True:
        allow = str(bag.get("allowance") or "").strip()
        bag_line = f"含托运 {allow}".strip() if allow else "含托运行李"
    elif bag.get("included") is False:
        ef = bag.get("extra_fee")
        if isinstance(ef, Mapping) and ef.get("amount") not in (None, ""):
            bag_line = f"不含托运 · 加购 {fmt_orig_money(ef['amount'], str(ef.get('currency') or ctx.settlement))}"
        else:
            bag_line = "不含托运行李"
    else:
        bag_line = "托运行李待核验"
    if carrier:
        bag_line = f"{carrier} · {bag_line}"

    raw_conn = leg.raw.get("connection") if (leg is not None and isinstance(leg.raw.get("connection"), Mapping)) else {}
    is_self_transfer = bool(fd.get("is_self_transfer") is True or raw_conn.get("is_self_transfer") is True)
    self_transfer_note = ""
    if is_self_transfer:
        min_conn = raw_conn.get("min_connection_min")
        self_transfer_note = (
            f"自助中转警示 · 需重提行李与值机（间隔 {min_conn}m）"
            if min_conn not in (None, "")
            else "自助中转警示 · 需重提行李与值机"
        )

    from_name = place_name_zh(orig_hub)
    if ctx.gates.is_overseas and place_local_name(orig_hub):
        from_name = f"{from_name} · {place_local_name(orig_hub)}"
    to_name = place_name_zh(dest_hub)
    if ctx.gates.is_overseas and place_local_name(dest_hub):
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
        "idl_note": idl_note,
        "is_self_transfer": is_self_transfer,
        "self_transfer_note": self_transfer_note,
    }


def _extract_day_flights(day: ResolvedDailyPlan, ctx: _PlanContext) -> tuple[dict[str, Any], ...]:
    """Derive boarding-pass flight card descriptors from canonical indexed tickets and legs."""
    seen_tickets: set[str] = set()
    flights: list[dict[str, Any]] = []
    candidate_legs: list[ResolvedLeg] = []
    seen_leg_ids: set[str] = set()

    def _add_leg_id(lid: Any) -> None:
        if not lid:
            return
        lid_s = str(lid)
        if lid_s in seen_leg_ids:
            return
        leg = _lookup_leg(ctx, lid_s)
        if leg is not None:
            seen_leg_ids.add(lid_s)
            candidate_legs.append(leg)

    for lid in day.leg_ids:
        _add_leg_id(lid)
    for item in day.raw.get("timeline") or ():
        if isinstance(item, Mapping):
            _add_leg_id(item.get("leg_id"))

    for leg in candidate_legs:
        t_id = leg.ticket_id
        if not t_id or t_id in seen_tickets:
            continue
        tkt = leg.ticket or ctx.bundle.tickets.get(t_id)
        if tkt is None:
            continue
        if leg.mode == "flight" or tkt.transport_type == "flight":
            seen_tickets.add(t_id)
            flights.append(_build_flight_card(tkt, leg, ctx))

    for item in day.raw.get("timeline") or ():
        if not isinstance(item, Mapping):
            continue
        t_id = item.get("ticket_id")
        if not t_id or str(t_id) in seen_tickets:
            continue
        tkt = ctx.bundle.tickets.get(str(t_id))
        if tkt is not None and tkt.transport_type == "flight":
            seen_tickets.add(str(t_id))
            flights.append(_build_flight_card(tkt, None, ctx))

    return tuple(flights)


def _render_boarding_strip(fc: Mapping[str, Any]) -> str:
    cls = "f-boarding is-self-transfer" if fc["is_self_transfer"] else "f-boarding"
    dep_tz_html = f" <em>{esc(fc['depart_tz'])}</em>" if fc["depart_tz"] else ""
    arr_tz_html = f" <em>{esc(fc['arrive_tz'])}</em>" if fc["arrive_tz"] else ""
    arr_off_html = f"<b>{esc(fc['arrive_offset'])}</b>" if fc["arrive_offset"] else ""
    idl_badge = (
        f"<div class='f-bp-idl'><span class='badge-idl'>{esc(fc['idl_note'])}</span></div>"
        if fc.get("idl_note")
        else ""
    )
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
        f"              {idl_badge}\n"
        f"              {st_alert}\n"
        f"            </div>\n"
        f'            <div class="f-bp-end right">\n'
        f'              <div class="f-bp-code">{esc(fc["to_code"])} <span>{esc(fc["arrive_time"])}{arr_off_html}</span>{arr_tz_html}</div>\n'
        f'              <div class="f-bp-name">{esc(fc["to_name"])}</div>\n'
        f"            </div>\n"
        f"          </div>"
    )


def _day_energy_display(day: ResolvedDailyPlan, ctx: _PlanContext) -> tuple[str, str]:
    raw_day = day.raw
    energy = raw_day.get("energy") if isinstance(raw_day.get("energy"), Mapping) else {}
    driving = raw_day.get("driving") if isinstance(raw_day.get("driving"), Mapping) else {}
    conclusion = display(energy.get("conclusion"), "不适用（无自驾段）")

    matched_ep_legs: list[Mapping[str, Any]] = []
    seen_ep: set[int] = set()
    for lid in [*day.leg_ids, *(driving.get("leg_ids") or ())]:
        ep = ctx.energy_leg_by_id.get(str(lid))
        if ep is not None and id(ep) not in seen_ep:
            seen_ep.add(id(ep))
            matched_ep_legs.append(ep)
    for rid in [driving.get("route_id"), *(driving.get("route_ids") or ())]:
        if rid:
            ep = ctx.energy_leg_by_route.get(str(rid))
            if ep is not None and id(ep) not in seen_ep:
                seen_ep.add(id(ep))
                matched_ep_legs.append(ep)
    if day.day_index is not None:
        for ep in ctx.energy_legs_by_day.get(day.day_index, ()):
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
    if not reminder and (ctx.last_rental_leg_ids or ctx.last_rental_route_ids):
        day_lids = {str(x) for x in [*day.leg_ids, *(driving.get("leg_ids") or ())] if x}
        day_rids = {str(x) for x in [driving.get("route_id"), *(driving.get("route_ids") or ())] if x}
        if (ctx.last_rental_leg_ids & day_lids) or (ctx.last_rental_route_ids & day_rids):
            reminder = "还车满油/满电提醒：末段租车行程，还车前请核验满油/满电政策并补能。"

    return conclusion, reminder


def _timeline_item_plan(item: Mapping[str, Any], day: ResolvedDailyPlan, ctx: _PlanContext) -> tuple[dict[str, Any], float]:
    raw_day = day.raw
    time_str = display(item.get("time"), "")
    tz_sub_text = ""
    if ctx.gates.multi_tz:
        parts: list[str] = []
        base_tz = day.timezone or raw_day.get("timezone")
        item_tz = item.get("timezone")
        if item_tz and item_tz != base_tz:
            tz_short, _ = tz_utc_offset(item_tz, raw_day.get("date"))
            parts.append(tz_short)
        end_tz = item.get("end_timezone")
        ref_start_tz = item_tz or base_tz
        if end_tz and end_tz != ref_start_tz:
            end_tz_short, _ = tz_utc_offset(end_tz, raw_day.get("date"))
            parts.append(f"→ {end_tz_short}")
        day_off = item.get("day_offset")
        if day_off in (None, "", 0):
            day_off = item.get("end_day_offset")
        if day_off not in (None, "", 0):
            d_int = int(day_off)
            parts.append(f"+{d_int}天" if d_int > 0 else f"{d_int}天")
        if parts:
            tz_sub_text = " ".join(parts)

    kind = str(item.get("kind") or "")
    extra_units = 6 if kind in TIMELINE_KIND_LABELS else 0
    act = display(item.get("activity"), "")
    lines = max(1, (visual_width(act) + extra_units + 43) // 44)
    if tz_sub_text:
        lines = max(lines, 2)
    return {"time": time_str, "tz_sub": tz_sub_text, "kind": kind, "activity": act}, lines * 4.4 + 2.6


def _render_timeline_item(entry: Mapping[str, Any]) -> str:
    tz_sub = f"<span>{esc(entry['tz_sub'])}</span>" if entry["tz_sub"] else ""
    pill_html = ""
    if entry["kind"] in TIMELINE_KIND_LABELS:
        k_lbl, k_cls = TIMELINE_KIND_LABELS[entry["kind"]]
        pill_html = f"<span class='kind-pill {k_cls}'>{esc(k_lbl)}</span> "
    return (
        f"<div class='c-tl-item'>"
        f"<div class='c-tl-time'><strong>{esc(entry['time'])}</strong>{tz_sub}</div>"
        f"<div class='c-tl-body'>{pill_html}{esc(entry['activity'])}</div>"
        f"</div>"
    )


def _food_row_plan(food: Mapping[str, Any], ctx: _PlanContext) -> tuple[dict[str, Any], float]:
    name_zh = display(food.get("name") or food.get("name_zh"), "")
    category = display(food.get("category"), "")
    local_name = display(food.get("local_name"), "")
    addr = display(food.get("area_or_address") or food.get("address"), "")
    reason = display(food.get("reason"), "")
    price_txt = fmt_price_hint(food.get("price_hint"), ctx.settlement)

    if ctx.gates.is_overseas:
        has_price = price_txt != "—"
        if has_price and reason:
            attr_lines = est_lines(price_txt, 14) + est_lines(reason, 16)
        elif has_price:
            attr_lines = est_lines(price_txt, 14)
        elif reason:
            attr_lines = est_lines(reason, 16)
        else:
            attr_lines = 1
        row_lines = max(
            est_lines(name_zh, 14) + (1 if category else 0),
            est_lines(local_name or name_zh, 26) + est_lines(addr, 28),
            attr_lines,
        )
    else:
        row_lines = max(
            est_lines(name_zh, 12) + (1 if category else 0),
            est_lines(addr, 12),
            est_lines(reason, 18),
            est_lines(price_txt, 10),
        )

    entry = {
        "name_zh": name_zh,
        "category": category,
        "local_name": local_name,
        "addr": addr,
        "reason": reason,
        "price_txt": price_txt,
    }
    return entry, row_lines * 4.2 + 3.2


def _render_food_row(entry: Mapping[str, Any], is_overseas: bool) -> str:
    name_zh = entry["name_zh"]
    category = entry["category"]
    local_name = entry["local_name"]
    addr = entry["addr"]
    reason = entry["reason"]
    price_txt = entry["price_txt"]

    if is_overseas:
        has_price = price_txt != "—"
        if has_price and reason:
            attr_cell = f"<strong>{esc(price_txt)}</strong><div class='sub-local'>{esc(reason)}</div>"
        elif has_price:
            attr_cell = f"<strong>{esc(price_txt)}</strong>"
        elif reason:
            attr_cell = esc(reason)
        else:
            attr_cell = "—"
        return (
            f"<tr><td><strong>{esc(name_zh)}</strong>"
            + (f"<div class='sub-local'>{esc(category)}</div>" if category else "")
            + f"</td><td>{esc(local_name or name_zh)}<div class='sub-local'>{esc(addr)}</div></td>"
            f"<td>{attr_cell}</td></tr>"
        )
    return (
        f"<tr><td><strong>{esc(name_zh)}</strong>"
        + (f"<div class='sub-local'>{esc(category)}</div>" if category else "")
        + f"</td><td>{esc(addr)}</td><td>{esc(reason)}</td><td class='num'>{esc(price_txt)}</td></tr>"
    )


def _pack_daily_overflow(
    *,
    bp_zh: str,
    bp_local: str,
    d_idx_str: str,
    flights: tuple[dict[str, Any], ...],
    tl_entries: list[tuple[dict[str, Any], float]],
    food_entries: list[tuple[dict[str, Any], float]],
    note_entries: list[tuple[str, float]],
    title_mm: float,
    flights_mm: float,
    tl_title: str,
    food_title: str,
) -> list[list[tuple[str, Any]]]:
    """Pack extreme-overflow day sections into compact subpages (`D{n}` + `D{n} (续)`)."""
    scale = DAILY_COMPACT_SCALE
    subpages: list[list[tuple[str, Any]]] = [[("title", (bp_zh, bp_local))]]
    if flights:
        subpages[0].append(("flights", flights))
    cur_mm = (title_mm + flights_mm) * scale

    def _start_cont_page() -> None:
        nonlocal cur_mm
        subpages.append([("cont_title", (bp_zh, d_idx_str))])
        cur_mm = 11.0

    def _pack_section(
        kind: str,
        entries: Sequence[tuple[Any, float]],
        title: str,
        *,
        min_start_mm: float,
        header_mm: float,
        guard_non_empty_first_page: bool = False,
    ) -> None:
        nonlocal cur_mm
        if not entries:
            return
        buf: list[Any] = []
        continued = False
        if cur_mm + min_start_mm > DAILY_COMPACT_PAGE_MM and (
            not guard_non_empty_first_page or len(subpages[-1]) > 1
        ):
            _start_cont_page()
        cur_mm += header_mm
        for item, item_mm in entries:
            c_mm = item_mm * scale
            if buf and (cur_mm + c_mm > DAILY_COMPACT_PAGE_MM):
                heading = f"{title}（续）" if continued else title
                subpages[-1].append((kind, (heading, tuple(buf))))
                buf = []
                continued = True
                _start_cont_page()
                cur_mm += header_mm
            buf.append(item)
            cur_mm += c_mm
        if buf:
            heading = f"{title}（续）" if continued else title
            subpages[-1].append((kind, (heading, tuple(buf))))

    _pack_section("timeline", tl_entries, tl_title, min_start_mm=16.0, header_mm=7.0, guard_non_empty_first_page=True)
    _pack_section("food", food_entries, food_title, min_start_mm=20.0, header_mm=13.0)
    _pack_section("notes", note_entries, "备注", min_start_mm=16.0, header_mm=7.0)
    return subpages


def _plan_daily_pages(ctx: _PlanContext) -> list[_PageSpec]:
    specs: list[_PageSpec] = []
    is_overseas = ctx.gates.is_overseas
    food_title = "美食双语对照" if is_overseas else "美食推荐"
    tl_title = "中文主线时间轴" if is_overseas else "当日时间轴"

    for day in ctx.daily_plans:
        raw_day = day.raw
        d_idx_str = display(raw_day.get("day_index"), "")
        d_idx_int = day.day_index
        bp = raw_day.get("base_place") if isinstance(raw_day.get("base_place"), Mapping) else {}
        bp_zh = display(bp.get("name_zh") or raw_day.get("location"), "当日行程")
        bp_local = place_local_name(bp) if is_overseas else ""

        flights = _extract_day_flights(day, ctx)
        flights_mm = sum(
            22.0 + (5.0 if fc["is_self_transfer"] else 0.0) + (4.5 if fc.get("idl_note") else 0.0)
            for fc in flights
        )
        tl_entries = [
            _timeline_item_plan(it, day, ctx)
            for it in (raw_day.get("timeline") or ())
            if isinstance(it, Mapping)
        ]
        food_entries = [
            _food_row_plan(f, ctx)
            for f in (raw_day.get("food_recommendations") or ())
            if isinstance(f, Mapping)
        ]
        note_entries = [
            (str(n), est_lines(n, 56) * 4.3 + 1.8)
            for n in (raw_day.get("notes") or ())
            if display(n, "")
        ]

        title_mm = 11.5 + (4.0 if bp_local else 0.0)
        tl_total_mm = (8.0 + sum(h for _, h in tl_entries)) if tl_entries else 8.0
        food_total_mm = (15.5 + sum(h for _, h in food_entries)) if food_entries else 10.0
        notes_total_mm = (8.0 + sum(h for _, h in note_entries)) if note_entries else 0.0
        total_normal_mm = title_mm + flights_mm + tl_total_mm + food_total_mm + notes_total_mm

        if total_normal_mm <= DAILY_NORMAL_MAX_MM or (total_normal_mm * DAILY_COMPACT_SCALE <= DAILY_NORMAL_MAX_MM):
            compact = total_normal_mm > DAILY_NORMAL_MAX_MM
            specs.append(
                _PageSpec(
                    section="daily",
                    page_id=f"day-{d_idx_str}",
                    css_class="daily daily-compact" if compact else "daily",
                    payload={
                        "mode": "single",
                        "day": day,
                        "d_idx_str": d_idx_str,
                        "bp_zh": bp_zh,
                        "bp_local": bp_local,
                        "flights": flights,
                        "timeline": tuple(item for item, _ in tl_entries),
                        "food": tuple(item for item, _ in food_entries),
                        "notes": tuple(item for item, _ in note_entries),
                    },
                    compact=compact,
                    is_continuation=False,
                    item_count=len(tl_entries) + len(food_entries) + len(note_entries),
                    day_index=d_idx_int,
                    subkind="compact" if compact else "normal",
                )
            )
            continue

        subpages = _pack_daily_overflow(
            bp_zh=bp_zh,
            bp_local=bp_local,
            d_idx_str=d_idx_str,
            flights=flights,
            tl_entries=tl_entries,
            food_entries=food_entries,
            note_entries=note_entries,
            title_mm=title_mm,
            flights_mm=flights_mm,
            tl_title=tl_title,
            food_title=food_title,
        )
        for sp_idx, fragments in enumerate(subpages, start=1):
            is_cont = sp_idx > 1
            pid = f"day-{d_idx_str}" if not is_cont else f"day-{d_idx_str}-cont-{sp_idx - 1}"
            sp_items = sum(len(data[1]) for kind, data in fragments if kind in ("timeline", "food", "notes"))
            specs.append(
                _PageSpec(
                    section="daily",
                    page_id=pid,
                    css_class="daily daily-compact",
                    payload={
                        "mode": "overflow",
                        "day": day,
                        "d_idx_str": d_idx_str,
                        "sp_idx": sp_idx,
                        "bp_zh": bp_zh,
                        "fragments": tuple(fragments),
                    },
                    compact=True,
                    is_continuation=is_cont,
                    item_count=sp_items,
                    day_index=d_idx_int,
                    subkind="continuation" if is_cont else "compact",
                )
            )
    return specs


def _build_day_rail_html(day: ResolvedDailyPlan, ctx: _PlanContext, d_idx_str: str) -> str:
    raw_day = day.raw
    d_date = display(raw_day.get("date"), "")
    day_tz = day.timezone or raw_day.get("timezone")
    tz_rail = ""
    if ctx.gates.multi_tz and day_tz:
        tz_short, _ = tz_utc_offset(day_tz, d_date)
        tz_rail = f"<div class='c-day-tz'>{esc(day_tz)}<br>({esc(tz_short)})</div>"

    idl_rail = ""
    if raw_day.get("date_repeat_reason") == "date_line_crossing":
        idl_rail = "<div class='c-day-idl'>跨国际日期变更线 · 同日重复<br><span class='mono'>date_line_crossing</span></div>"
    elif raw_day.get("date_gap_reason") == "date_line_crossing":
        idl_rail = "<div class='c-day-idl'>跨国际日期变更线 · 跳日衔接<br><span class='mono'>date_line_crossing</span></div>"

    weather = raw_day.get("weather") if isinstance(raw_day.get("weather"), Mapping) else {}
    weather_tag = ""
    if weather.get("coverage_status") == "historical_climate":
        weather_tag = "<div class='sub-local'><span class='pill-muted'>历史同期气候参考</span></div>"
    elif weather.get("coverage_status") == "fallback_unavailable":
        weather_tag = "<div class='sub-local'><span class='pill-muted'>兜底天气参考</span></div>"

    lg_type_lbl, lg_name, lg_local, lg_addr = _lodging_display(day, ctx)
    lg_local_html = f"<div class='sub-local'>{esc(lg_local)}</div>" if lg_local else ""
    lg_addr_html = f"<div class='sub-local'>{esc(lg_addr)}</div>" if lg_addr else ""

    driving = raw_day.get("driving") if isinstance(raw_day.get("driving"), Mapping) else {}
    driving_summary = display(driving.get("summary"), "不适用（无自驾段）")

    energy_conclusion, refuel_reminder = _day_energy_display(day, ctx)
    reminder_html = f"<div class='rail-reminder'>{esc(refuel_reminder)}</div>" if refuel_reminder else ""

    return f"""        <aside class="c-day-rail">
          <div class="c-day-badge">DAY {esc(d_idx_str)}</div>
          <div class="c-day-date">{esc(d_date)}</div>
          {tz_rail}
          {idl_rail}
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


def _project_daily_page(spec: _PageSpec, ctx: _PlanContext) -> str:
    payload = spec.payload
    is_overseas = ctx.gates.is_overseas
    day: ResolvedDailyPlan = payload["day"]
    d_idx_str: str = payload["d_idx_str"]
    food_head = (
        '<thead><tr><th style="width:24%">中文名称</th><th style="width:48%">当地原文与地址（导航用）</th><th style="width:28%">人均与特色</th></tr></thead>'
        if is_overseas
        else '<thead><tr><th style="width:24%">名称</th><th style="width:23%">区域 / 地址</th><th style="width:35%">推荐理由</th><th style="width:18%">参考人均</th></tr></thead>'
    )
    food_title = "美食双语对照" if is_overseas else "美食推荐"
    tl_title = "中文主线时间轴" if is_overseas else "当日时间轴"

    if payload["mode"] == "single":
        full_rail = _build_day_rail_html(day, ctx, d_idx_str)
        bp_local_html = f"<span>{esc(payload['bp_local'])}</span>" if payload["bp_local"] else ""
        flights_html = "\n".join(_render_boarding_strip(fc) for fc in payload["flights"])
        tl_items = payload["timeline"]
        tl_block = (
            f'<div class="c-tl-list">{"".join(_render_timeline_item(it) for it in tl_items)}</div>'
            if tl_items
            else '<p class="empty">暂无时间轴安排。</p>'
        )
        food_items = payload["food"]
        food_block = (
            f'<table class="compact-table">{food_head}<tbody>{"".join(_render_food_row(f, is_overseas) for f in food_items)}</tbody></table>'
            if food_items
            else '<p class="empty">当日无推荐餐饮（纯移动/返程日）。</p>'
        )
        notes = payload["notes"]
        notes_block = (
            f'<h2 class="section-title">备注</h2><ul class="notes-list">{"".join(f"<li>{esc(n)}</li>" for n in notes)}</ul>'
            if notes
            else ""
        )
        return f"""      <div class="c-day-split">
{full_rail}
        <div class="c-day-main">
          <h1 class="c-day-title">{esc(payload['bp_zh'])} {bp_local_html}</h1>
{flights_html}
          <h2 class="section-title" style="margin-top:2.2mm">{tl_title}</h2>
          {tl_block}
          <h2 class="section-title">{food_title}</h2>
          {food_block}
          {notes_block}
        </div>
      </div>"""

    sp_idx: int = payload["sp_idx"]
    if sp_idx == 1:
        rail_html = _build_day_rail_html(day, ctx, d_idx_str)
    else:
        d_date = display(day.raw.get("date"), "")
        lg_type_lbl, lg_name, _, _ = _lodging_display(day, ctx)
        cont_tag = f"DAY {d_idx_str} (续)" if sp_idx == 2 else f"DAY {d_idx_str} (续 {sp_idx - 1})"
        rail_html = f"""        <aside class="c-day-rail">
          <div class="c-day-badge">{esc(cont_tag)}</div>
          <div class="c-day-date">{esc(d_date)}</div>
          <div class="c-rail-card">
            <label>续页说明</label>
            <div>接上页 {esc(payload['bp_zh'])} 当日行程安排。</div>
          </div>
          <div class="c-rail-card">
            <label>住宿 · {esc(lg_type_lbl)}</label>
            <div><strong>{esc(lg_name)}</strong></div>
          </div>
        </aside>"""

    rendered_frags: list[str] = []
    for kind, data in payload["fragments"]:
        if kind == "title":
            bp_zh, bp_local = data
            bp_local_html = f"<span>{esc(bp_local)}</span>" if bp_local else ""
            rendered_frags.append(f'<h1 class="c-day-title">{esc(bp_zh)} {bp_local_html}</h1>')
        elif kind == "cont_title":
            bp_zh, d_idx_s = data
            rendered_frags.append(f'<h1 class="c-day-title">{esc(bp_zh)} · D{esc(d_idx_s)} (续)</h1>')
        elif kind == "flights":
            rendered_frags.append("\n".join(_render_boarding_strip(fc) for fc in data))
        elif kind == "timeline":
            heading, items = data
            inner = "".join(_render_timeline_item(it) for it in items)
            rendered_frags.append(f'<h2 class="section-title">{heading}</h2><div class="c-tl-list">{inner}</div>')
        elif kind == "food":
            heading, items = data
            inner = "".join(_render_food_row(f, is_overseas) for f in items)
            rendered_frags.append(
                f'<h2 class="section-title">{heading}</h2><table class="compact-table">{food_head}<tbody>{inner}</tbody></table>'
            )
        elif kind == "notes":
            heading, items = data
            inner = "".join(f"<li>{esc(n)}</li>" for n in items)
            rendered_frags.append(f'<h2 class="section-title">{heading}</h2><ul class="notes-list">{inner}</ul>')

    return f"""      <div class="c-day-split">
{rail_html}
        <div class="c-day-main">
          {''.join(rendered_frags)}
        </div>
      </div>"""


# ---------------------------------------------------------------------------
# Section 4: Hotel Overview (Plan + Project, <= 5 hotels/page)
# ---------------------------------------------------------------------------


def _lodging_reconciliation_text(ctx: _PlanContext) -> str:
    parts: list[str] = []
    hotel_days = 0
    for day in ctx.daily_plans:
        d_idx = display(day.raw.get("day_index"), "")
        lg = day.raw.get("lodging") if isinstance(day.raw.get("lodging"), Mapping) else {}
        ltype = str(lg.get("type") or "")
        lbl = LODGING_TYPE_LABELS.get(ltype, "住宿")
        if ltype == "hotel":
            hotel_days += 1
            parts.append(f"D{d_idx} {lbl}(1晚)")
        else:
            parts.append(f"D{d_idx} {lbl}(0晚)")

    if ctx.primary_option is not None:
        primary_hotels = ctx.primary_option.applicable_hotels
    else:
        primary_hotels = tuple(
            h for h in ctx.bundle.hotels.items if (not ctx.primary_option_id) or h.applies_to(ctx.primary_option_id)
        )
    total_nights = sum(int(h.raw.get("nights") or 0) for h in primary_hotels)
    early_nights = sum(1 for h in primary_hotels if h.raw.get("includes_early_checkin_night") is True)
    extra_early = f"（含提前入住夜 +{early_nights} 晚）" if early_nights else ""
    summary = " + ".join(parts) if parts else "无住宿记录"
    return f"房晚对账：{summary} = 共 {total_nights if primary_hotels else hotel_days} 晚酒店{extra_early}。"


def _build_hotel_row_plan(h: Mapping[str, Any], ctx: _PlanContext) -> tuple[dict[str, str], list[str]]:
    is_overseas = ctx.gates.is_overseas
    settlement = ctx.settlement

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
    if not parking and (h.get("free_parking") is True or h.get("parking_included") is True):
        parking = "含免费停车"
    early_flag = " · 含早到提前入住夜" if h.get("includes_early_checkin_night") is True else ""

    tax_parts: list[str] = []
    if h.get("taxes_included") is True:
        tax_parts.append("含税")
    elif h.get("taxes_included") is False:
        tax_parts.append("不含税/到店另付")
    if h.get("extra_taxes_per_night") is not None:
        ea, ec = parse_money(h["extra_taxes_per_night"])
        tax_parts.append(f"到店城市/附加税 {fmt_orig_money(ea, ec)}/晚")
    city_tax_extra = display(h.get("city_tax_note") or h.get("tax_note"), "")
    if city_tax_extra and city_tax_extra not in " ".join(tax_parts):
        tax_parts.append(city_tax_extra)
    tax_note = " · ".join(tax_parts)

    nr = h.get("nightly_rate")
    if nr is not None:
        try:
            rate_amt, rate_cur = parse_money(nr, default_currency=settlement)
            orig_rate = fmt_settlement_money(rate_amt, rate_cur) if rate_cur == settlement else fmt_orig_money(rate_amt, rate_cur)
            conv_note = ""
            if is_overseas and rate_cur != settlement:
                try:
                    money_payload = {"amount": str(rate_amt), "currency": rate_cur}
                    if ctx.bundle.fx_rates:
                        conv_dec, _ = ctx.bundle.convert_money(
                            money_payload,
                            settlement_currency=settlement,
                            quantize=True,
                        )
                    else:
                        conv_dec, _ = convert_money(money_payload, settlement, ctx.cc["fx_rates_used"], quantize=True)
                    conv_note = f"（≈ {fmt_settlement_money(conv_dec, settlement)}）"
                except FxRateMissingError:
                    pass
        except ValueError:
            orig_rate, conv_note = display(nr, "—"), ""
    else:
        orig_rate, conv_note = "—", ""

    spec = {
        "city": city,
        "name_zh": name_zh,
        "local_name": local_name,
        "addr": addr,
        "check_in": check_in,
        "check_out": check_out,
        "nights_txt": nights_txt,
        "rating": rating,
        "parking": parking,
        "early_flag": early_flag,
        "tax_note": tax_note,
        "orig_rate": orig_rate,
        "conv_note": conv_note,
    }
    if is_overseas:
        row_cells = [
            f"{city + ' · ' if city else ''}{name_zh}\n{check_in} 至 {check_out}{nights_txt} · 评分 {rating}{early_flag}",
            f"{local_name or name_zh}\n{addr}",
            "\n".join(p for p in (f"{orig_rate}{conv_note}", tax_note, f"停车：{parking}" if parking else "") if p),
        ]
    else:
        row_cells = [f"{city} {name_zh}", f"{addr} {parking}", f"{check_in} 至 {check_out}", f"{orig_rate} {rating}"]
    return spec, row_cells


def _plan_hotel_pages(ctx: _PlanContext) -> list[_PageSpec]:
    reconcile = _lodging_reconciliation_text(ctx)
    is_overseas = ctx.gates.is_overseas
    hotels = [h.raw for h in ctx.bundle.hotels.items]
    if not hotels:
        return [
            _PageSpec(
                section="hotels",
                page_id="hotels-1",
                css_class="hotels",
                payload={"empty": True, "reconcile": reconcile},
                is_continuation=False,
                item_count=0,
                subkind="empty",
            )
        ]

    row_plans = [_build_hotel_row_plan(h, ctx) for h in hotels]
    col_widths = [28, 34, 30] if is_overseas else [24, 34, 22, 18]
    chunks: list[list[dict[str, str]]] = []
    cur_chunk: list[dict[str, str]] = []
    cur_lines = 0
    for row_spec, row_cells in row_plans:
        r_lines = estimated_table_row_lines(row_cells, col_widths) + 2
        if cur_chunk and (len(cur_chunk) >= MAX_HOTELS_PER_PAGE or cur_lines + r_lines > HOTEL_TABLE_MAX_LINES):
            chunks.append(cur_chunk)
            cur_chunk = []
            cur_lines = 0
        cur_chunk.append(row_spec)
        cur_lines += r_lines
    if cur_chunk:
        chunks.append(cur_chunk)

    total_chunks = len(chunks)
    subkind = "bilingual" if is_overseas else "standard"
    return [
        _PageSpec(
            section="hotels",
            page_id=f"hotels-{idx}",
            css_class="hotels",
            payload={
                "empty": False,
                "idx": idx,
                "total_chunks": total_chunks,
                "reconcile": reconcile,
                "rows": tuple(chunk),
            },
            is_continuation=idx > 1,
            item_count=len(chunk),
            subkind=subkind,
        )
        for idx, chunk in enumerate(chunks, start=1)
    ]


def _render_hotel_row(row: Mapping[str, str], is_overseas: bool) -> str:
    city_prefix = f"{row['city']} · " if row["city"] else ""
    if is_overseas:
        return (
            f"<tr>"
            f"<td><strong>{esc(city_prefix)}{esc(row['name_zh'])}</strong>"
            f"<div class='sub-local'>{esc(row['check_in'])} 至 {esc(row['check_out'])}{esc(row['nights_txt'])} · 评分 {esc(row['rating'])}{esc(row['early_flag'])}</div></td>"
            f"<td><strong>{esc(row['local_name'] or row['name_zh'])}</strong><div class='sub-local'>{esc(row['addr'])}</div></td>"
            f"<td><strong>{esc(row['orig_rate'])}</strong>{esc(row['conv_note'])}"
            + (f"<div class='sub-local'>{esc(row['tax_note'])}</div>" if row["tax_note"] else "")
            + (f"<div class='sub-local'>停车：{esc(row['parking'])}</div>" if row["parking"] else "")
            + "</td></tr>"
        )
    return (
        f"<tr>"
        f"<td><strong>{esc(city_prefix)}{esc(row['name_zh'])}</strong></td>"
        f"<td>{esc(row['addr'])}"
        + (f"<div class='sub-local'>停车：{esc(row['parking'])}</div>" if row["parking"] else "")
        + "</td>"
        f"<td>{esc(row['check_in'])} 至 {esc(row['check_out'])}{esc(row['nights_txt'])}{esc(row['early_flag'])}</td>"
        f"<td class='num'><strong>{esc(row['orig_rate'])}</strong><div class='sub-local'>评分 {esc(row['rating'])}"
        + (f" · {esc(row['tax_note'])}" if row["tax_note"] else "")
        + "</div></td></tr>"
    )


def _project_hotel_page(spec: _PageSpec, ctx: _PlanContext) -> str:
    payload = spec.payload
    is_overseas = ctx.gates.is_overseas
    title_base = "住宿总览（中 / 当地原名对照表）" if is_overseas else "住宿总览"
    if payload["empty"]:
        return f"""      <h1 class="page-title">{title_base}</h1>
      <div class="b-lodging-reconcile">{esc(payload['reconcile'])}</div>
      <div class="alert-info">本行程无需酒店预订（单日行程或所有晚间均为途中过夜 / 返程抵家 / 自行安排）。</div>"""

    idx = payload["idx"]
    total_chunks = payload["total_chunks"]
    suffix = f" ({idx}/{total_chunks})" if total_chunks > 1 else ""
    reconcile_html = f'<div class="b-lodging-reconcile">{esc(payload["reconcile"])}</div>' if idx == 1 else ""
    h_head = (
        '<thead><tr><th style="width:30%">中文名与入住日期</th><th style="width:37%">当地原文名与导航地址</th><th style="width:33%">价格、税费与停车说明</th></tr></thead>'
        if is_overseas
        else '<thead><tr><th style="width:26%">城市与酒店</th><th style="width:34%">地址与停车依据</th><th style="width:22%">入住日期</th><th style="width:18%">每晚价格 / 评分</th></tr></thead>'
    )
    tail_html = ""
    if idx == total_chunks:
        tail_html = (
            '<h2 class="section-title">预订核对项</h2>'
            + list_html(
                [
                    "预订前按实际出行日期复核免费取消截止时间与含税总价。",
                    "确认停车位归属（酒店自有或公共车位）、是否免费过夜及限高要求。",
                    "如涉及新能源车，提前核实充电桩可用性、计费方式与所需 App。",
                ]
            )
        )
    rows_html = "".join(_render_hotel_row(row, is_overseas) for row in payload["rows"])
    return f"""      <h1 class="page-title">{title_base}{suffix}</h1>
      {reconcile_html}
      <table class="compact-table">
        {h_head}
        <tbody>{rows_html}</tbody>
      </table>
      {tail_html}"""


# ---------------------------------------------------------------------------
# Conditional Section 4.5: Travel Prep Checklist Skeleton (Plan + Project)
# ---------------------------------------------------------------------------


def _render_entry_advisory(item: Mapping[str, Any]) -> str:
    title = _entry_advisory_title(item)
    jurs_txt = "/".join(_entry_advisory_jurisdictions(item))
    scope_lbl = ENTRY_SCOPE_LABELS.get(str(item.get("scope") or "").strip(), "")

    basis_raw = item.get("passport_basis") or item.get("passport_jurisdictions")
    basis = "/".join(str(x) for x in basis_raw) if isinstance(basis_raw, (list, tuple)) else display(basis_raw, "")

    meta_bits: list[str] = []
    if scope_lbl and scope_lbl not in title:
        meta_bits.append(scope_lbl)
    if jurs_txt and jurs_txt not in title:
        meta_bits.append(jurs_txt)
    if basis:
        meta_bits.append(basis)
    meta_txt = f"（{' · '.join(meta_bits)}）" if meta_bits else ""

    v_status = str(item.get("verification_status") or "").strip()
    status_badge = " <span class='st-pill st-incomplete'>待官网复核</span>" if v_status == "unverified_requires_check" else ""
    summary = display(item.get("policy_summary") or item.get("summary"), "")
    portal = display(item.get("official_portal_url"), "")
    portal_html = f" <span class='mono muted'>[{esc(portal)}]</span>" if portal else ""
    return f"<li><strong>[ ] {esc(title)}{esc(meta_txt)}：</strong>{status_badge}{esc(summary)}{portal_html}</li>"


def _format_restricted_zones(zone_raw: Any) -> str:
    if zone_raw is None:
        return ""
    if isinstance(zone_raw, Mapping):
        summary = display(zone_raw.get("summary"), "")
        if summary:
            return summary
        zones = zone_raw.get("zones")
        return _format_restricted_zones(zones) if isinstance(zones, (list, tuple)) else ""
    if isinstance(zone_raw, (list, tuple)):
        parts: list[str] = []
        for item in zone_raw:
            if isinstance(item, Mapping):
                name = display(item.get("name") or item.get("zone"), "")
                summary = display(item.get("summary") or item.get("details"), "")
                if name and summary:
                    parts.append(f"{name}（{summary}）")
                elif name or summary:
                    parts.append(name or summary)
            else:
                text = display(item, "")
                if text:
                    parts.append(text)
        return "；".join(parts)
    return display(zone_raw, "")


def _format_toll_system(da: Mapping[str, Any]) -> str:
    toll_raw = da.get("toll_system")
    if isinstance(toll_raw, Mapping):
        summary = display(toll_raw.get("summary"), "")
        guidance = display(toll_raw.get("payment_guidance"), "")
        if summary and guidance and guidance not in summary:
            return f"{summary} {guidance}"
        return summary or guidance
    return display(toll_raw or da.get("tolling_notes"), "")


def _render_driving_advisory(da: Mapping[str, Any]) -> str:
    j_name = display(da.get("jurisdiction_name") or da.get("jurisdiction"), "目的地")
    side = TRAFFIC_SIDE_LABELS.get(str(da.get("traffic_side") or ""), display(da.get("traffic_side"), ""))
    raw_speed = display(da.get("speed_unit"), "")
    speed = {"kmh": "km/h", "mph": "mph"}.get(raw_speed.lower(), raw_speed)
    head_parts = [p for p in (j_name, side, speed) if p]

    elig = display(
        da.get("eligibility_label")
        or ELIGIBILITY_LABELS.get(str(da.get("eligibility_status") or ""), da.get("eligibility_status")),
        "",
    )
    lic_basis = display(da.get("license_basis"), "")
    elig_line = f"持 {lic_basis} 驾照 · {elig}" if (lic_basis and elig) else (elig or (f"持 {lic_basis} 驾照" if lic_basis else ""))

    docs = [str(d) for d in (da.get("required_documents") or ()) if d]
    docs_html = f"<ul>{''.join(f'<li>[ ] {esc(d)}</li>' for d in docs)}</ul>" if docs else ""

    rules_txt = " ".join(p for p in (_format_toll_system(da), _format_restricted_zones(da.get("restricted_zones"))) if p)
    rules_html = f"<p><b>收费/限行：</b>{esc(rules_txt)}</p>" if rules_txt else ""
    parking_rules = display(da.get("parking_rules_summary"), "")
    parking_html = f"<p><b>停车规范：</b>{esc(parking_rules)}</p>" if parking_rules else ""
    ev_guidance = display(da.get("ev_charging_guidance"), "")
    ev_html = f"<p><b>纯电补能：</b>{esc(ev_guidance)}</p>" if ev_guidance else ""
    portal = display(da.get("official_portal_url"), "")
    portal_html = f"<div class='mono sub-local'>{esc(portal)}</div>" if portal else ""

    return (
        f"<div class='c-check-card'>"
        f"<div class='c-check-title'>{esc(' · '.join(head_parts))}</div>"
        + (f"<div class='sub-local'>{esc(elig_line)}</div>" if elig_line else "")
        + docs_html
        + rules_html
        + parking_html
        + ev_html
        + portal_html
        + "</div>"
    )


def _render_practical_essentials(pe: Any) -> str:
    if not isinstance(pe, Mapping) or not pe:
        return ""
    return f"""      <table class="compact-table">
        <tbody>
          <tr><th style="width:18%">支付与货币</th><td>{esc(display(pe.get('payments'), '—'))}</td><th style="width:18%">通讯与流量</th><td>{esc(display(pe.get('connectivity'), '—'))}</td></tr>
          <tr><th>电源与插头</th><td>{esc(display(pe.get('power_and_plugs'), '—'))}</td><th>急救与习俗</th><td>{esc(display(pe.get('emergency_and_local_rules'), '—'))}</td></tr>
        </tbody>
      </table>"""


def _plan_travel_prep_pages(ctx: _PlanContext) -> list[_PageSpec]:
    tp = ctx.travel_prep
    if not tp:
        return []

    entry_advs = tuple(e for e in (tp.get("entry_advisories") or ()) if isinstance(e, Mapping))
    driving_advs = tuple(d for d in (tp.get("driving_advisories") or ()) if isinstance(d, Mapping))
    pe = tp.get("practical_essentials") if isinstance(tp.get("practical_essentials"), Mapping) else {}
    disclaimer = display(
        tp.get("disclaimer"),
        "以上入境与自驾信息仅供参考，出发前请务必通过目的地使领馆、官方出入境网站及承运航司复核最新要求。",
    )
    total_advisories = len(entry_advs) + len(driving_advs)

    if total_advisories <= TRAVEL_PREP_SPLIT_THRESHOLD:
        has_rich_driving = len(driving_advs) >= 3 or (
            len(driving_advs) >= 2 and any(d.get("ev_charging_guidance") for d in driving_advs)
        )
        compact = has_rich_driving and bool(entry_advs or pe)
        return [
            _PageSpec(
                section="travel_prep",
                page_id="travel-prep-1",
                css_class="travel-prep travel-prep-compact" if compact else "travel-prep",
                payload={
                    "kind": "combined",
                    "entry_advisories": entry_advs,
                    "driving_advisories": driving_advs,
                    "practical_essentials": pe,
                    "disclaimer": disclaimer,
                },
                compact=compact,
                is_continuation=False,
                item_count=total_advisories,
                subkind="combined",
            )
        ]

    if entry_advs and driving_advs:
        p2_compact = len(driving_advs) >= 4
        return [
            _PageSpec(
                section="travel_prep",
                page_id="travel-prep-1",
                css_class="travel-prep",
                payload={
                    "kind": "entry_and_practical",
                    "entry_advisories": entry_advs,
                    "practical_essentials": pe,
                    "disclaimer": disclaimer,
                },
                compact=False,
                is_continuation=False,
                item_count=len(entry_advs),
                subkind="entry_and_practical",
            ),
            _PageSpec(
                section="travel_prep",
                page_id="travel-prep-2",
                css_class="travel-prep travel-prep-compact" if p2_compact else "travel-prep",
                payload={
                    "kind": "driving",
                    "driving_advisories": driving_advs,
                    "disclaimer": disclaimer,
                },
                compact=p2_compact,
                is_continuation=True,
                item_count=len(driving_advs),
                subkind="driving",
            ),
        ]

    if entry_advs:
        mid = (len(entry_advs) + 1) // 2
        return [
            _PageSpec(
                section="travel_prep",
                page_id="travel-prep-1",
                css_class="travel-prep",
                payload={"kind": "entry_part_1", "entry_advisories": entry_advs[:mid]},
                is_continuation=False,
                item_count=mid,
                subkind="entry_part_1",
            ),
            _PageSpec(
                section="travel_prep",
                page_id="travel-prep-2",
                css_class="travel-prep",
                payload={
                    "kind": "entry_part_2",
                    "entry_advisories": entry_advs[mid:],
                    "practical_essentials": pe,
                    "disclaimer": disclaimer,
                },
                is_continuation=True,
                item_count=len(entry_advs) - mid,
                subkind="entry_part_2",
            ),
        ]

    mid = (len(driving_advs) + 1) // 2
    return [
        _PageSpec(
            section="travel_prep",
            page_id="travel-prep-1",
            css_class="travel-prep",
            payload={"kind": "driving_part_1", "driving_advisories": driving_advs[:mid]},
            is_continuation=False,
            item_count=mid,
            subkind="driving_part_1",
        ),
        _PageSpec(
            section="travel_prep",
            page_id="travel-prep-2",
            css_class="travel-prep",
            payload={
                "kind": "driving_part_2",
                "driving_advisories": driving_advs[mid:],
                "practical_essentials": pe,
                "disclaimer": disclaimer,
            },
            is_continuation=True,
            item_count=len(driving_advs) - mid,
            subkind="driving_part_2",
        ),
    ]


def _project_travel_prep_page(spec: _PageSpec, _ctx: _PlanContext) -> str:
    payload = spec.payload
    kind = payload["kind"]
    pe_html = _render_practical_essentials(payload.get("practical_essentials"))
    disclaimer = payload.get("disclaimer", "")

    if kind == "combined":
        sec_idx = 1
        blocks: list[str] = []
        if payload["entry_advisories"]:
            blocks.append(
                f'<h2 class="section-title" style="margin-top:2mm">{sec_idx}. 签证与过境核对（Entry Advisories）</h2>'
                f'<ul class="c-checklist">{"".join(_render_entry_advisory(e) for e in payload["entry_advisories"])}</ul>'
            )
            sec_idx += 1
        if payload["driving_advisories"]:
            blocks.append(
                f'<h2 class="section-title">{sec_idx}. 境外自驾证件与法规核对（Driving Advisories）</h2>'
                f'<div class="b-two-col">{"".join(_render_driving_advisory(d) for d in payload["driving_advisories"])}</div>'
            )
            sec_idx += 1
        if pe_html:
            blocks.append(f'<h2 class="section-title">{sec_idx}. 支付、通讯、电源与紧急备忘</h2>{pe_html}')
        return f"""      <h1 class="page-title">出发前跨境核对清单（Travel Prep · 条件页）</h1>
      {''.join(blocks)}
      <div class="alert-warn" style="margin-top:2.5mm">{esc(disclaimer)}</div>"""

    if kind == "entry_and_practical":
        p1_blocks = [
            '<h2 class="section-title" style="margin-top:2mm">1. 签证与过境核对（Entry Advisories）</h2>',
            f'<ul class="c-checklist">{"".join(_render_entry_advisory(e) for e in payload["entry_advisories"])}</ul>',
        ]
        if pe_html:
            p1_blocks.append('<h2 class="section-title">2. 支付、通讯、电源与紧急备忘</h2>')
            p1_blocks.append(pe_html)
        return f"""      <h1 class="page-title">出发前跨境核对清单 · 入境与实用（Travel Prep · 1/2）</h1>
      {''.join(p1_blocks)}
      <div class="alert-warn" style="margin-top:3mm">{esc(disclaimer)}</div>"""

    if kind == "driving":
        return f"""      <h1 class="page-title">出发前跨境核对清单 · 境外自驾合规（Travel Prep · 2/2）</h1>
      <h2 class="section-title" style="margin-top:2mm">境外自驾证件与法规核对（Driving Advisories）</h2>
      <div class="b-two-col">{"".join(_render_driving_advisory(d) for d in payload["driving_advisories"])}</div>
      <div class="alert-warn" style="margin-top:2.5mm">{esc(disclaimer)}</div>"""

    if kind == "entry_part_1":
        return f"""      <h1 class="page-title">出发前跨境核对清单（Travel Prep · 1/2）</h1>
      <h2 class="section-title" style="margin-top:2mm">1. 签证与过境核对（Entry Advisories · 上）</h2>
      <ul class="c-checklist">{"".join(_render_entry_advisory(e) for e in payload["entry_advisories"])}</ul>"""

    if kind == "entry_part_2":
        return f"""      <h1 class="page-title">出发前跨境核对清单（Travel Prep · 2/2）</h1>
      <h2 class="section-title" style="margin-top:2mm">1. 签证与过境核对（Entry Advisories · 下）</h2>
      <ul class="c-checklist">{"".join(_render_entry_advisory(e) for e in payload["entry_advisories"])}</ul>
      {('<h2 class="section-title">2. 支付、通讯、电源与紧急备忘</h2>' + pe_html) if pe_html else ''}
      <div class="alert-warn" style="margin-top:3mm">{esc(disclaimer)}</div>"""

    if kind == "driving_part_1":
        return f"""      <h1 class="page-title">出发前跨境核对清单（Travel Prep · 1/2）</h1>
      <h2 class="section-title" style="margin-top:2mm">境外自驾证件与法规核对（上）</h2>
      <div class="b-two-col">{"".join(_render_driving_advisory(d) for d in payload["driving_advisories"])}</div>"""

    return f"""      <h1 class="page-title">出发前跨境核对清单（Travel Prep · 2/2）</h1>
      <h2 class="section-title" style="margin-top:2mm">境外自驾证件与法规核对（下）</h2>
      <div class="b-two-col">{"".join(_render_driving_advisory(d) for d in payload["driving_advisories"])}</div>
      {('<h2 class="section-title">支付、通讯、电源与紧急备忘</h2>' + pe_html) if pe_html else ''}
      <div class="alert-warn" style="margin-top:3mm">{esc(disclaimer)}</div>"""


# ---------------------------------------------------------------------------
# Section 5a: Tiered Risk Appendix (Plan + Project)
# ---------------------------------------------------------------------------


def _resolve_planned_risks(ctx: _PlanContext) -> tuple[PlannedRisk, ...]:
    resolved_by_idx = {r.index: r for r in ctx.bundle.risks.items}
    raw_risks = ctx.bundle.raw.get("risks")
    if not isinstance(raw_risks, (list, tuple)):
        return ()

    planned: list[PlannedRisk] = []
    for idx, raw_item in enumerate(raw_risks):
        resolved = resolved_by_idx.get(idx)
        if resolved is not None:
            raw_map = resolved.raw
            sev = normalize_risk_severity(resolved)
            title = display(raw_map.get("title") or raw_map.get("code") or raw_map.get("option_id"), "风险提示")
            details = display(raw_map.get("details"), "")
            meta_bits: list[str] = []
            if raw_map.get("code"):
                meta_bits.append(str(raw_map["code"]))
            if raw_map.get("date"):
                meta_bits.append(str(raw_map["date"]))
            elif raw_map.get("day_index") is not None:
                meta_bits.append(f"D{raw_map['day_index']}")
            if raw_map.get("option_id"):
                meta_bits.append(str(raw_map["option_id"]))
            planned.append(
                PlannedRisk(
                    code=resolved.code,
                    severity=sev,
                    title=title,
                    details=details,
                    option_id=resolved.option_id,
                    day_index=resolved.day_index,
                    date=resolved.date,
                    meta_bits=tuple(meta_bits),
                )
            )
        elif not isinstance(raw_item, Mapping) and display(raw_item, ""):
            planned.append(
                PlannedRisk(
                    code="",
                    severity="medium",
                    title="风险提示",
                    details=str(raw_item),
                )
            )
    return tuple(planned)


def _plan_risk_appendix_pages(ctx: _PlanContext) -> tuple[tuple[PlannedRisk, ...], list[_PageSpec]]:
    planned_risks = _resolve_planned_risks(ctx)
    not_app = ctx.cc["not_applicable"]
    blocks: list[tuple[tuple[str, Any], float]] = []

    for risk in planned_risks:
        mm = 8.0 + est_lines(risk.details, 84) * 4.2 + 3.0
        blocks.append((("risk", risk), mm))

    if not_app:
        na_items = tuple(
            f"「{o['name']}」：{display(o.get('not_applicable_reason'), '不适用')}"
            for o in not_app
        )
        na_mm = 9.0 + sum(est_lines(t, 82) * 4.3 + 1.8 for t in na_items)
        blocks.append((("not_applicable", na_items), na_mm))

    inspiration_rows = [
        [
            item.get("theme"),
            item.get("summary"),
            item.get("source_id"),
            ", ".join(item.get("verified_source_ids") or ()),
        ]
        for item in (ctx.bundle.raw.get("inspiration_notes") or ())
        if isinstance(item, Mapping)
    ]
    if inspiration_rows:
        insp_chunks = chunk_rows_by_estimated_height(inspiration_rows, [18, 40, 18, 20], 24)
        for i_idx, i_chunk in enumerate(insp_chunks, start=1):
            sub_t = "灵感记录" if i_idx == 1 else f"灵感记录（续 {i_idx}）"
            insp_mm = 16.0 + sum((estimated_table_row_lines(r, [18, 40, 18, 20]) + 1) * 4.5 for r in i_chunk)
            blocks.append((("inspiration", (sub_t, tuple(tuple(r) for r in i_chunk))), insp_mm))

    if not blocks:
        return planned_risks, [
            _PageSpec(
                section="risks",
                page_id="risk-appendix-1",
                css_class="appendix",
                payload={"idx": 1, "total": 1, "blocks": (), "empty": True},
                is_continuation=False,
                item_count=0,
                subkind="empty",
            )
        ]

    page_groups: list[list[tuple[str, Any]]] = []
    cur_group: list[tuple[str, Any]] = []
    cur_mm = 0.0
    for block_spec, mm in blocks:
        if cur_group and cur_mm + mm > RISK_PAGE_MAX_MM:
            page_groups.append(cur_group)
            cur_group = []
            cur_mm = 0.0
        cur_group.append(block_spec)
        cur_mm += mm
    if cur_group:
        page_groups.append(cur_group)

    total = len(page_groups)
    specs = [
        _PageSpec(
            section="risks",
            page_id=f"risk-appendix-{idx}",
            css_class="appendix",
            payload={"idx": idx, "total": total, "blocks": tuple(group), "empty": False},
            is_continuation=idx > 1,
            item_count=len(group),
            subkind="appendix",
        )
        for idx, group in enumerate(page_groups, start=1)
    ]
    return planned_risks, specs


def _project_risk_appendix_page(spec: _PageSpec, _ctx: _PlanContext) -> str:
    payload = spec.payload
    idx = payload["idx"]
    total = payload["total"]
    suffix = f" ({idx}/{total})" if total > 1 else ""
    if payload["empty"]:
        return f"""      <h1 class="page-title">风险附录与未采纳方案{suffix}</h1>
      <p class="empty">暂无风险记录。</p>"""

    snippets: list[str] = []
    for kind, data in payload["blocks"]:
        if kind == "risk":
            risk: PlannedRisk = data
            meta_span = f" <span class='mono muted'>[{esc(' · '.join(risk.meta_bits))}]</span>" if risk.meta_bits else ""
            snippets.append(
                f"<div class='b-risk-row sev-border-{esc(risk.severity)}'>"
                f"<div class='b-risk-head'><span class='sev-{esc(risk.severity)}'>{esc(risk.severity.upper())}</span> "
                f"<strong>{esc(risk.title)}</strong>{meta_span}</div>"
                f"<p>{esc(risk.details)}</p>"
                f"</div>"
            )
        elif kind == "not_applicable":
            snippets.append(
                '<h2 class="section-title">未采纳方案淘汰理由（not_applicable）</h2>'
                + list_html(data, "notes-list")
            )
        elif kind == "inspiration":
            sub_t, rows = data
            snippets.append(
                f'<h2 class="section-title">{sub_t}</h2>'
                + table(["主题", "摘要", "来源", "核验来源"], rows, "compact-table")
            )

    return f"""      <h1 class="page-title">风险附录与未采纳方案{suffix}</h1>
      {''.join(snippets)}"""


# ---------------------------------------------------------------------------
# Section 5b: Source Index & Legal Attributions (Plan + Project)
# ---------------------------------------------------------------------------


def _collect_legal_attributions(ctx: _PlanContext) -> tuple[str, ...]:
    attrs: list[str] = []
    seen: set[str] = set()
    for src_rec in ctx.bundle.sources.items:
        src = src_rec.raw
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
    return tuple(attrs)


def _plan_source_index_pages(ctx: _PlanContext) -> tuple[tuple[str, ...], list[_PageSpec]]:
    attributions = _collect_legal_attributions(ctx)
    rows: list[list[Any]] = []
    for src_rec in ctx.bundle.sources.items:
        src = src_rec.raw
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
    attr_lines = (est_lines("；".join(attributions), 86) + 2) if attributions else 0
    max_lines = SOURCE_TABLE_MAX_LINES - attr_lines
    chunks = chunk_rows_by_estimated_height(rows, col_widths, max(14, max_lines))

    total = len(chunks)
    specs = [
        _PageSpec(
            section="sources",
            page_id=f"source-index-{idx}",
            css_class="appendix source-index",
            payload={
                "idx": idx,
                "total": total,
                "rows": tuple(tuple(r) for r in chunk),
                "attributions": attributions,
            },
            is_continuation=idx > 1,
            item_count=len(chunk),
            subkind="empty" if not chunk else "index",
        )
        for idx, chunk in enumerate(chunks, start=1)
    ]
    return attributions, specs


def _project_source_index_page(spec: _PageSpec, _ctx: _PlanContext) -> str:
    payload = spec.payload
    idx = payload["idx"]
    total = payload["total"]
    rows = payload["rows"]
    attributions = payload["attributions"]
    suffix = f" ({idx}/{total})" if total > 1 else ""

    attr_html = ""
    if attributions and idx == 1:
        attr_html = (
            '<div class="attr-box"><strong>数据许可与法定署名：</strong>'
            + esc("；".join(attributions))
            + "</div>"
        )

    row_html = "".join(
        f"<tr><td class='mono'>{esc(display(r[0], ''))}</td>"
        f"<td>{esc(display(r[1], ''))}</td>"
        f"<td>{esc(display(r[2], ''))}</td>"
        f"<td class='mono'>{esc(display(r[3], ''))}</td>"
        f"<td>{esc(display(r[4], ''))}</td></tr>"
        for r in rows
    )
    tbl = (
        f'<table class="source-table">'
        f'<thead><tr><th style="width:19%">ID</th><th style="width:15%">数据来源</th>'
        f'<th style="width:22%">标签</th><th style="width:16%">检索时间</th>'
        f'<th style="width:28%">详情与署名</th></tr></thead>'
        f"<tbody>{row_html}</tbody></table>"
        if rows
        else '<p class="empty">暂无来源记录。</p>'
    )
    return f"""      <h1 class="page-title">来源索引{suffix}</h1>
      <p class="source-note">每条路线、票务、住宿、天气、价格、POI 和灵感事实均对应下列可审计 Source Entry。</p>
      {attr_html}
      {tbl}"""


# ---------------------------------------------------------------------------
# Stage 1 (plan_document), Stage 2 (render_html), Stage 3 (publish_pdf) & CLI
# ---------------------------------------------------------------------------


def plan_document(bundle: TripBundle | Mapping[str, Any]) -> PlannedDocument:
    """Pure in-process Stage-1 document planner (zero disk I/O, zero `cost_compare` calls)."""
    tb = _load_canonical_trip_bundle(bundle)
    ctx = _build_plan_context(tb)

    page_specs: list[_PageSpec] = []
    page_specs.extend(_plan_overview_pages(ctx))
    page_specs.extend(_plan_cost_dashboard_pages(ctx))
    ledger, ledger_specs = _plan_ledger_section(ctx)
    page_specs.extend(ledger_specs)
    page_specs.extend(_plan_daily_pages(ctx))
    page_specs.extend(_plan_hotel_pages(ctx))
    page_specs.extend(_plan_travel_prep_pages(ctx))
    risks, risk_specs = _plan_risk_appendix_pages(ctx)
    page_specs.extend(risk_specs)
    attributions, source_specs = _plan_source_index_pages(ctx)
    page_specs.extend(source_specs)

    total_pages = len(page_specs)
    pages = tuple(
        PlannedPage(
            section=spec.section,
            page_id=spec.page_id,
            css_class=spec.css_class,
            page_number=page_no,
            total_pages=total_pages,
            footer=f"第 {page_no} / {total_pages} 页",
            compact=spec.compact,
            is_continuation=spec.is_continuation,
            item_count=spec.item_count,
            day_index=spec.day_index,
            subkind=spec.subkind,
        )
        for page_no, spec in enumerate(page_specs, start=1)
    )

    return PlannedDocument(
        title=display(ctx.trip.get("title"), "旅行方案"),
        footer_title=trip_footer(ctx.trip),
        settlement_currency=ctx.settlement,
        gates=ctx.gates,
        pages=pages,
        ledger=ledger,
        risks=risks,
        legal_attributions=attributions,
        recommended_option_id=ctx.cc["recommended_option_id"],
        recommendation_status=ctx.cc["recommendation_status"],
        primary_option_id=ctx.primary_option_id,
        _render_state=_RenderState(ctx=ctx, page_specs=tuple(page_specs)),
    )


def _project_page_body(spec: _PageSpec, ctx: _PlanContext) -> str:
    if spec.section == "overview":
        return _project_overview_page(spec, ctx)
    if spec.section == "costs":
        return _project_cost_dashboard_page(spec, ctx)
    if spec.section == "ledger":
        return _project_ledger_page(spec, ctx)
    if spec.section == "daily":
        return _project_daily_page(spec, ctx)
    if spec.section == "hotels":
        return _project_hotel_page(spec, ctx)
    if spec.section == "travel_prep":
        return _project_travel_prep_page(spec, ctx)
    if spec.section == "risks":
        return _project_risk_appendix_page(spec, ctx)
    if spec.section == "sources":
        return _project_source_index_page(spec, ctx)
    raise ValueError(f"unknown planned section: {spec.section!r}")


def render_pages(source: PlannedDocument | TripBundle | Mapping[str, Any]) -> str:
    """Pure Stage-2 HTML `<section>` pages projection from a `PlannedDocument` or Trip Bundle."""
    doc = source if isinstance(source, PlannedDocument) else plan_document(source)
    state = doc._render_state
    if state is None:
        raise ValueError("PlannedDocument is missing internal render state")
    return "\n".join(
        page_shell(
            page.page_id,
            _project_page_body(spec, state.ctx),
            doc.footer_title,
            page.page_number,
            page.total_pages,
            page.css_class,
        )
        for page, spec in zip(doc.pages, state.page_specs, strict=True)
    )


def render_html(
    source: PlannedDocument | TripBundle | Mapping[str, Any],
    *,
    template_text: str | None = None,
    css_text: str | None = None,
) -> str:
    """Pure Stage-2 full HTML projection with optional zero-I/O template and CSS overrides."""
    doc = source if isinstance(source, PlannedDocument) else plan_document(source)
    template = TEMPLATE.read_text(encoding="utf-8") if template_text is None else template_text
    css = CSS.read_text(encoding="utf-8") if css_text is None else css_text
    replacements = {
        "{{ trip.title }}": esc(doc.title),
        "{{ css }}": css,
        "{{ pages }}": render_pages(doc),
    }
    for token, value in replacements.items():
        template = template.replace(token, value)
    return template


def _hoist_fx_component_breakdown(working: dict[str, Any]) -> None:
    """Hoist fallback multi-currency `original_currency_components` reconciliation once before planning."""
    cc = working.get("cost_comparison")
    if not isinstance(cc, dict):
        return
    reco_id = cc.get("recommended_option_id")
    if not reco_id:
        return
    options = cc.get("options")
    if not isinstance(options, list):
        return
    reco = next(
        (opt for opt in options if isinstance(opt, dict) and (opt.get("option_id") or opt.get("id")) == reco_id),
        None,
    )
    if reco is None:
        return
    existing_orig = reco.get("original_currency_components")
    if isinstance(existing_orig, dict) and existing_orig:
        return

    trip = working.get("trip") if isinstance(working.get("trip"), dict) else {}
    try:
        settlement = validate_currency(
            cc.get("settlement_currency") or cc.get("currency") or trip.get("currency") or "CNY"
        )
    except ValueError:
        settlement = "CNY"
    has_fx = bool(cc.get("fx_rates_used")) or any(
        isinstance(opt, dict)
        and opt.get("applicability", "applicable") == "applicable"
        and any(cur != settlement for cur in (opt.get("original_currency_totals") or {}))
        for opt in options
    )
    if not has_fx:
        return

    import cost_compare

    try:
        recomputed = cost_compare.compare(working)
    except Exception:  # noqa: BLE001
        return
    matched = next(
        (
            opt
            for opt in (recomputed.get("options") or ())
            if isinstance(opt, Mapping) and opt.get("option_id") == reco_id
        ),
        None,
    )
    if isinstance(matched, Mapping) and isinstance(matched.get("original_currency_components"), Mapping):
        reco["original_currency_components"] = dict(matched["original_currency_components"])


def publish_pdf(
    bundle: Mapping[str, Any],
    output: str | Path,
    *,
    html_output: str | Path | None = None,
    engine: str | PdfEnginePort = "auto",
    skip_validation: bool = False,
    on_warning: Callable[[dict[str, Any]], None] | None = None,
) -> Path:
    """Cross-seam Stage-3 PDF publication orchestrator.

    Execution order:
    1. Optional validation raising `BundleValidationError` BEFORE any disk write.
    2. Resolve PDF backend adapter (`auto` / `chrome` / `simple` or `PdfEnginePort`).
    3. Adapt to a non-destructive v2 working copy and hoist fallback FX breakdown once if needed.
    4. Run pure `plan_document` -> pure `render_html`.
    5. Write optional HTML preview (`html_output`).
    6. Delegate PDF emission to `adapter.render(html_text, output, html_path=html_path)`.
    """
    raw_bundle = dict(bundle)
    if not skip_validation:
        errors, warnings = validate_bundle(raw_bundle)
        if errors:
            raise BundleValidationError(errors, warnings)
        if on_warning is not None:
            for warn in warnings:
                on_warning(warn)

    adapter = resolve_pdf_engine(engine)
    working = adapt_bundle_v1_to_v2(raw_bundle)
    _hoist_fx_component_breakdown(working)

    doc = plan_document(working)
    html_text = render_html(doc)

    html_path: Path | None = None
    if html_output is not None:
        html_path = Path(html_output)
        html_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_text(html_text, encoding="utf-8")

    out_path = Path(output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    return Path(adapter.render(html_text, out_path, html_path=html_path))


def _format_warning_line(warn: Mapping[str, Any]) -> str:
    day_tag = f" [day {warn['day_index']}]" if warn.get("day_index") is not None else ""
    return (
        f"warning ({warn.get('severity', 'medium')}) [{warn.get('code', 'unknown')}]{day_tag}: "
        f"{warn.get('details', '')}"
    )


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
        output = Path(args.output)
        html_output = Path(args.html_output) if args.html_output else output.with_suffix(".html")
        publish_pdf(
            bundle,
            output,
            html_output=html_output,
            engine=args.pdf_engine,
            skip_validation=args.skip_validation,
            on_warning=lambda warn: print(_format_warning_line(warn), file=sys.stderr),
        )
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(str(Path(args.output)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
