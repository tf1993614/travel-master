#!/usr/bin/env python3
"""Validate a travel-master Trip Bundle (v1 & v2 dual-layer errors + warnings) before PDF rendering."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from provider_registry import (  # noqa: E402
    check_provider,
    provider_aliases,
    provider_attribution_matches,
    resolve_provider,
)
from refuel_charge_planner import plan_v2 as plan_energy_v2  # noqa: E402
from trip_bundle_v2 import (  # noqa: E402
    BORDER_CROSSING_TYPES,
    LEG_MODES,
    LEG_ROLES,
    LODGING_TYPES,
    RISK_CODES_NOT_APPLICABLE,
    RISK_CODES_SELF_TRANSFER,
    RISK_ENERGY_POI_UNAVAILABLE,
    RISK_EV_CHARGING_POI_UNAVAILABLE,
    RISK_EXTREME_DRIVING_FATIGUE,
    RISK_RENTAL_VEHICLE_ASSUMED,
    RISK_WEATHER_WEB_FALLBACK,
    SELF_TRANSFER_HARD_FLOOR_MIN,
    SELF_TRANSFER_HIGH_RISK_THRESHOLD_MIN,
    TEMPLATE_MODE_REQUIREMENTS,
    TRANSPORT_TEMPLATES,
    TRAVEL_REGIONS,
    TRAVEL_REGION_MAINLAND,
    TRUNK_ROLES,
    V2_SOURCE_REF_KEYS,
    OptionView,
    ResolvedHotel,
    ResolvedLeg,
    ResolvedRisk,
    ResolvedRoute,
    ResolvedSource,
    TripBundle,
    derive_travel_regions,
    effective_route_travel_regions,
    extract_route_jurisdictions,
    is_v1_bundle,
    is_v2_bundle,
    load_trip_bundle,
    local_time_to_utc,
    parse_iso_to_utc,
    parse_money,
    parse_timeline_window_utc,
    travel_region_for_jurisdiction,
    utc_minutes_between,
    validate_currency,
    validate_jurisdiction,
    validate_timezone,
)
from v1_compat import (  # noqa: E402
    find_legacy_fields_in_v2,
    validate_v1_bundle,
)
from validate_overseas import (  # noqa: E402
    has_verified_date_line_ticket,
    make_warning,
    validate_date_chain,
    validate_energy_pois_pool,
    validate_fx_rates,
    validate_hotels_poi_governance,
    validate_overseas_driving,
    validate_routes_governance,
    validate_tickets_governance,
    validate_travel_prep,
)

__all__ = [
    "V2_SOURCE_REF_KEYS",
    "ValidationResult",
    "evaluate_bundle",
    "main",
    "validate",
    "validate_bundle",
]


WEATHER_COVERAGE_STATUSES_V2 = frozenset(
    {"exact", "historical_climate", "fallback_unavailable", "stale_reference"}
)
FINAL_WEATHER_COVERAGE_STATUSES_V2 = frozenset(
    {"exact", "historical_climate", "fallback_unavailable"}
)
TIMELINE_KINDS = frozenset(
    {"transport", "buffer", "sightseeing", "meal", "lodging", "practical", "free_time"}
)


@dataclass(frozen=True)
class ValidationResult:
    """Structured Trip Bundle validation outcome with explicit strict-mode pass/fail semantics."""

    valid: bool
    errors: tuple[str, ...]
    warnings: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "errors": list(self.errors),
            "warnings": [dict(w) for w in self.warnings],
        }


@dataclass
class _ValidationContext:
    """Private single-context state shared across core and overseas validation phases."""

    bundle: TripBundle
    raw: dict[str, Any]
    errors: list[str] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)

    # Cached phase state populated progressively by internal domain phases
    start_date: date | None = None
    end_date: date | None = None
    expected_days: int | None = None
    trip_days: int = 1
    is_one_way: bool = False
    trip_regions_clean: list[str] = field(default_factory=lambda: [TRAVEL_REGION_MAINLAND])
    seen_option_ids: set[str] = field(default_factory=set)
    applicable_option_views: list[OptionView] = field(default_factory=list)
    daily_plan_option_id: str = ""
    primary_option_view: OptionView | None = None
    ticket_times_utc: dict[str, tuple[datetime | None, datetime | None]] = field(default_factory=dict)
    option_connected_legs: dict[str, dict[int, int | None]] = field(default_factory=dict)
    parsed_day_dates: list[date | None] = field(default_factory=list)
    parsed_day_timelines: list[list[dict[str, Any]]] = field(default_factory=list)
    redeye_early_arrival_days: set[int] = field(default_factory=set)
    hotel_dates_by_id: dict[str, tuple[date, date]] = field(default_factory=dict)
    legs_by_route: dict[str, tuple[ResolvedLeg, ...]] = field(default_factory=dict)
    legs_by_ticket: dict[str, tuple[ResolvedLeg, ...]] = field(default_factory=dict)
    _hotel_region_by_raw_id: dict[int, str | None] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self._hotel_region_by_raw_id = {id(h.raw): h.travel_region for h in self.bundle.hotels.items}

    @property
    def trip(self) -> Mapping[str, Any]:
        return self.bundle.trip_raw

    @property
    def preferences(self) -> Mapping[str, Any]:
        return self.bundle.preferences_raw

    @property
    def risks(self) -> tuple[ResolvedRisk, ...]:
        return self.bundle.risks.items

    @property
    def primary_legs(self) -> tuple[ResolvedLeg, ...]:
        return self.primary_option_view.legs.items if self.primary_option_view is not None else ()

    def add_error(self, message: str) -> None:
        self.errors.append(message)

    def add_warning(
        self,
        code: str,
        details: str,
        *,
        day_index: int | None = None,
        severity: str = "medium",
    ) -> None:
        self.warnings.append(
            make_warning(code, details, day_index=day_index, severity=severity)
        )

    def source_raw(self, source_id: str | None) -> Mapping[str, Any] | None:
        if not source_id:
            return None
        resolved = self.bundle.sources.get(str(source_id))
        return resolved.raw if resolved is not None else None

    def source_provider_raw(self, src_or_id: Mapping[str, Any] | ResolvedSource | str | None) -> str:
        if src_or_id is None:
            return ""
        if isinstance(src_or_id, str):
            raw = self.source_raw(src_or_id)
        elif isinstance(src_or_id, ResolvedSource):
            raw = src_or_id.raw
        elif isinstance(src_or_id, Mapping):
            raw = src_or_id
        else:
            return ""
        if not isinstance(raw, Mapping):
            return ""
        return str(raw.get("provider_id") or raw.get("provider") or "").strip()

    def resolved_provider_id(self, source_id: str | None) -> str | None:
        raw_prov = self.source_provider_raw(source_id)
        if not raw_prov:
            return None
        res = resolve_provider(raw_prov)
        return str(res["provider_id"]) if res["status"] == "allowed" else None

    def source_allowed_for_regions(
        self,
        src_or_id: Mapping[str, Any] | ResolvedSource | str | None,
        regions: Sequence[str],
        capabilities: tuple[str, ...],
        *,
        jurisdictions: Sequence[str] | None = None,
    ) -> tuple[bool, str | None]:
        raw_prov = self.source_provider_raw(src_or_id)
        if not raw_prov:
            return False, "source has empty provider"
        eff_regions = list(regions) or [TRAVEL_REGION_MAINLAND]
        eff_jurs: list[str | None] = list(jurisdictions) if jurisdictions else [None]
        last_reason: str | None = None
        for cap in capabilities:
            cap_ok = True
            for reg in eff_regions:
                for jur in eff_jurs:
                    res = check_provider(raw_prov, region=reg, capability=cap, jurisdiction=jur)
                    if not res["allowed"]:
                        cap_ok = False
                        last_reason = res.get("reason")
                        break
                if not cap_ok:
                    break
            if cap_ok:
                return True, None
        return False, last_reason or f"provider {raw_prov!r} not allowed for {eff_regions} / {capabilities}"

    def source_covers_date(self, source_id: str | None, forecast_date: str | None) -> bool:
        if not source_id or not forecast_date:
            return False
        source = self.source_raw(source_id)
        if not source:
            return False
        covered = source.get("covered_dates")
        if isinstance(covered, list) and str(forecast_date) in {str(item) for item in covered}:
            return True
        for key in ("forecast_date", "date"):
            if source.get(key) and str(source.get(key)) == str(forecast_date):
                return True
        return False

    def has_risk(
        self,
        codes: str | Iterable[str] | None = None,
        *,
        option_id: str | None = None,
        vehicle_id: str | None = None,
        leg_id: str | None = None,
        route_id: str | None = None,
        ticket_id: str | None = None,
        hotel_id: str | None = None,
        day_index: int | None = None,
        date: str | None = None,
        jurisdiction: str | None = None,
        min_severity: str | None = None,
    ) -> bool:
        return self.bundle.has_risk(
            codes,
            option_id=option_id,
            vehicle_id=vehicle_id,
            leg_id=leg_id,
            route_id=route_id,
            ticket_id=ticket_id,
            hotel_id=hotel_id,
            day_index=day_index,
            date=date,
            jurisdiction=jurisdiction,
            min_severity=min_severity,
        )

    def hotel_travel_region(self, hotel: ResolvedHotel | Mapping[str, Any]) -> str | None:
        region: str | None
        if isinstance(hotel, ResolvedHotel):
            region = hotel.travel_region
        elif id(hotel) in self._hotel_region_by_raw_id:
            region = self._hotel_region_by_raw_id[id(hotel)]
        else:
            hid = str(hotel.get("id") or "")
            resolved = self.bundle.hotels.get(hid) if hid else None
            region = resolved.travel_region if resolved is not None else None
        if region is None and len(self.trip_regions_clean) == 1:
            return self.trip_regions_clean[0]
        return region

    def route_jurisdictions(self, route: ResolvedRoute | str) -> list[str]:
        resolved = self.bundle.routes.get(route) if isinstance(route, str) else route
        if resolved is None:
            return []
        linked_raw = [lg.raw for lg in self.legs_by_route.get(resolved.id, ())]
        return extract_route_jurisdictions(resolved.raw, linked_legs=linked_raw or None)

    def route_travel_regions(self, route: ResolvedRoute | str) -> list[str]:
        resolved = self.bundle.routes.get(route) if isinstance(route, str) else route
        if resolved is None:
            return list(self.trip_regions_clean)
        linked_raw = [lg.raw for lg in self.legs_by_route.get(resolved.id, ())]
        return effective_route_travel_regions(
            resolved.raw,
            self.trip_regions_clean,
            linked_legs=linked_raw or None,
        )


def parse_date(value: str) -> date:
    return date.fromisoformat(value)


def _safe_int_or(value: Any, default: int = 0) -> int:
    if value in (None, "") or isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _parse_timeline_item_utc(
    day_date: str,
    day_tz: str,
    item: Mapping[str, Any],
) -> tuple[datetime, datetime, bool]:
    """Parse a timeline item into (start_utc, end_utc, has_explicit_end)."""
    time_expr = str(item.get("time") or "").strip()
    item_tz = item.get("timezone")
    effective_tz = validate_timezone(item_tz or day_tz)
    day_offset = int(item.get("day_offset") or 0)
    end_time = item.get("end_time")
    duration_min = item.get("duration_min")
    end_tz = item.get("end_timezone")
    end_day_offset = item.get("end_day_offset")

    range_parts = re.split(r"\s*[-–]\s*", time_expr)
    if len(range_parts) == 2 and range_parts[0] and range_parts[1]:
        start_utc = local_time_to_utc(day_date, range_parts[0], effective_tz, day_offset=day_offset)
        eff_end_tz = validate_timezone(end_tz or effective_tz)
        eff_end_offset = int(end_day_offset) if end_day_offset is not None else day_offset
        end_utc = local_time_to_utc(day_date, range_parts[1], eff_end_tz, day_offset=eff_end_offset)
        if end_utc < start_utc and end_day_offset is None:
            end_utc = local_time_to_utc(day_date, range_parts[1], eff_end_tz, day_offset=eff_end_offset + 1)
        return start_utc, end_utc, True

    start_utc, end_utc = parse_timeline_window_utc(
        day_date,
        time_expr,
        day_tz,
        item_timezone=item_tz,
        day_offset=day_offset,
        end_time=end_time,
        duration_min=int(duration_min) if duration_min not in (None, "") else None,
    )
    has_explicit_end = bool(end_time) or (duration_min not in (None, ""))
    if has_explicit_end and end_tz and end_time:
        eff_end_offset = int(end_day_offset) if end_day_offset is not None else day_offset
        end_utc = local_time_to_utc(day_date, str(end_time), validate_timezone(end_tz), day_offset=eff_end_offset)
        if end_utc < start_utc and end_day_offset is None:
            end_utc = local_time_to_utc(day_date, str(end_time), validate_timezone(end_tz), day_offset=eff_end_offset + 1)
    return start_utc, end_utc, has_explicit_end


def _has_high_severity_self_transfer_risk(
    ctx: _ValidationContext,
    *,
    option_id: str | None = None,
    leg_id: str | None = None,
) -> bool:
    for risk in ctx.bundle.matching_risks(option_id=option_id, leg_id=leg_id):
        if risk.raw_severity not in {"high", "critical"}:
            continue
        haystack = f"{risk.code} {risk.raw.get('title', '')} {risk.raw.get('details', '')}".lower()
        if risk.code in RISK_CODES_SELF_TRANSFER or any(
            kw in haystack for kw in ("self_transfer", "self-transfer", "self transfer", "自助中转", "非联程")
        ):
            return True
    return False


def _parse_coords(raw: Any) -> tuple[float, float] | None:
    if isinstance(raw, Mapping):
        lat = raw.get("lat") if raw.get("lat") is not None else raw.get("latitude")
        lon = (
            raw.get("lon")
            if raw.get("lon") is not None
            else (raw.get("lng") if raw.get("lng") is not None else raw.get("longitude"))
        )
        if lat is None or lon is None:
            return None
        try:
            return float(lat), float(lon)
        except (TypeError, ValueError):
            return None
    if isinstance(raw, (list, tuple)) and len(raw) == 2:
        try:
            return float(raw[0]), float(raw[1])
        except (TypeError, ValueError):
            return None
    return None


def _haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1 = math.radians(a[0]), math.radians(a[1])
    lat2, lon2 = math.radians(b[0]), math.radians(b[1])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    sin_lat = math.sin(dlat / 2.0)
    sin_lon = math.sin(dlon / 2.0)
    h = sin_lat * sin_lat + math.cos(lat1) * math.cos(lat2) * sin_lon * sin_lon
    return 2.0 * 6371.0 * math.asin(min(1.0, math.sqrt(max(0.0, h))))


def _trip_has_elderly_or_children(trip: Mapping[str, Any], prefs: Mapping[str, Any]) -> bool:
    for container in (trip, prefs):
        for flag in ("has_elderly_or_children", "has_elderly", "has_children", "with_elderly", "with_children"):
            if container.get(flag) is True:
                return True
        for count_key in ("children_count", "elderly_count", "children", "elderly"):
            val = container.get(count_key)
            if isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0:
                return True
        for list_key in ("traveler_groups", "traveler_types", "party_tags"):
            items = container.get(list_key)
            if isinstance(items, list):
                tokens = {str(x).strip().lower() for x in items}
                if tokens & {"elderly", "senior", "children", "child", "kids", "family_kids", "老人", "儿童", "亲子"}:
                    return True
    return False


def _has_extreme_driving_risk(
    ctx: _ValidationContext,
    *,
    day_index: int,
    option_id: str | None = None,
) -> bool:
    if ctx.has_risk(RISK_EXTREME_DRIVING_FATIGUE, day_index=day_index, option_id=option_id):
        return True
    for risk in ctx.bundle.matching_risks(day_index=day_index, option_id=option_id):
        haystack = f"{risk.code} {risk.raw.get('title', '')} {risk.raw.get('details', '')}".lower()
        if risk.raw_severity in {"high", "critical"} and any(
            kw in haystack for kw in ("extreme_driving", "8小时", "480", "极高疲劳", "长途驾驶", "疲劳驾驶")
        ):
            return True
    return False


def _extract_day_driving_info(
    ctx: _ValidationContext,
    day: Mapping[str, Any],
) -> tuple[list[str], list[str], int]:
    """Return (deduped_route_ids, deduped_leg_ids, total_driving_min) for a daily plan."""
    driving = day.get("driving") if isinstance(day.get("driving"), Mapping) else {}
    primary_view = ctx.primary_option_view
    leg_ids: list[str] = []
    route_ids: list[str] = []

    raw_day_legs = day.get("leg_ids") if isinstance(day.get("leg_ids"), list) else []
    raw_drive_legs = driving.get("leg_ids") if isinstance(driving.get("leg_ids"), list) else []
    for lid in [*raw_day_legs, *raw_drive_legs]:
        lid_str = str(lid)
        leg_obj = primary_view.legs.get(lid_str) if primary_view is not None else None
        if leg_obj is not None and leg_obj.is_driving and lid_str not in leg_ids:
            leg_ids.append(lid_str)

    if driving.get("route_id"):
        rid = str(driving["route_id"])
        if rid not in route_ids:
            route_ids.append(rid)
    for rid in (driving.get("route_ids") if isinstance(driving.get("route_ids"), list) else []):
        rid_str = str(rid)
        if rid_str and rid_str not in route_ids:
            route_ids.append(rid_str)

    total_min = 0
    counted_routes_from_legs: set[str] = set()
    for lid in leg_ids:
        leg_obj = primary_view.legs.get(lid) if primary_view is not None else None
        if leg_obj is not None and leg_obj.route is not None:
            if leg_obj.route.duration_min is not None:
                total_min += leg_obj.route.duration_min
            counted_routes_from_legs.add(leg_obj.route.id)
    for rid in route_ids:
        if rid not in counted_routes_from_legs:
            route_obj = ctx.bundle.routes.get(rid)
            if route_obj is not None and route_obj.duration_min is not None:
                total_min += route_obj.duration_min

    return route_ids, leg_ids, total_min


def _source_has_valid_attribution(src: Mapping[str, Any], provider_id: str) -> bool:
    if "attribution" in src:
        raw_attr = str(src.get("attribution") or "").strip()
        return bool(raw_attr) and provider_attribution_matches(provider_id, raw_attr)
    details = str(src.get("details") or "").strip()
    return bool(details) and provider_attribution_matches(provider_id, details)


def _text_mentions_provider(text_lower: str, target_pid: str) -> bool:
    aliases = provider_aliases(target_pid)
    return any(alias in text_lower for alias in aliases if len(alias) >= 2)


def _attempt_matches_provider(attempt: Mapping[str, Any], target_pid: str, day_date_str: str) -> bool:
    raw = str(
        attempt.get("provider_id") or attempt.get("provider") or attempt.get("tool") or attempt.get("source") or ""
    ).strip()
    if not raw:
        return False
    attempt_date = attempt.get("date") or attempt.get("forecast_date")
    if attempt_date and str(attempt_date) != day_date_str:
        return False
    status = str(attempt.get("status") or "").strip().lower()
    if status in {"", "success", "exact", "ok", "complete"}:
        return False
    resolved_pid = resolve_provider(raw).get("provider_id")
    if resolved_pid == target_pid:
        return True
    return _text_mentions_provider(raw.lower(), target_pid)


def _has_v2_weather_fallback_risk(
    ctx: _ValidationContext,
    day_date_str: str,
    required_provider_groups: list[tuple[str, ...]],
) -> bool:
    for risk in ctx.bundle.matching_risks(RISK_WEATHER_WEB_FALLBACK, date=day_date_str or None):
        text = f"{risk.raw.get('title', '')} {risk.raw.get('details', '')}".lower()
        if all(any(_text_mentions_provider(text, pid) for pid in group) for group in required_provider_groups):
            return True
    return False


def _extract_reference_date(src: Mapping[str, Any] | None, bundle_raw: Mapping[str, Any]) -> date | None:
    for raw in ((src or {}).get("retrieved_at"), bundle_raw.get("generated_at")):
        if not raw:
            continue
        text = str(raw).strip()
        if len(text) >= 10:
            try:
                return parse_date(text[:10])
            except ValueError:
                pass
    return None


def _validate_place_obj(place: Any, label: str, ctx: _ValidationContext) -> Mapping[str, Any] | None:
    if not isinstance(place, Mapping):
        ctx.add_error(f"{label} must be a Place object")
        return None
    if not str(place.get("name_zh") or "").strip():
        ctx.add_error(f"{label}.name_zh is required")
    jurisdiction = place.get("jurisdiction")
    valid_jur: str | None = None
    try:
        valid_jur = validate_jurisdiction(jurisdiction)
    except ValueError as exc:
        ctx.add_error(f"{label}: {exc}")
    raw_tz = place.get("timezone")
    if raw_tz in (None, ""):
        if valid_jur and valid_jur != "CN":
            ctx.add_error(f"{label}.timezone is required for non-CN jurisdiction {valid_jur}")
    else:
        try:
            validate_timezone(raw_tz)
        except ValueError as exc:
            ctx.add_error(f"{label}: {exc}")
    return place


def _risk_reflects_not_applicable(ctx: _ValidationContext, opt_view: OptionView) -> bool:
    opt_id = opt_view.id
    opt_name = opt_view.name
    template = opt_view.template
    for risk in ctx.risks:
        if risk.option_id and risk.option_id == opt_id:
            if risk.raw.get("details") or risk.raw.get("title"):
                return True
        if risk.code in RISK_CODES_NOT_APPLICABLE:
            haystack = f"{risk.option_id or ''} {risk.raw.get('title', '')} {risk.raw.get('details', '')}".lower()
            if (
                (opt_id and opt_id.lower() in haystack)
                or (opt_name and opt_name.lower() in haystack)
                or (template and template.lower() in haystack)
            ):
                return True
    return False


def _has_verified_date_line_ticket(
    primary_legs: list[dict[str, Any]],
    tickets_by_id: dict[str, dict[str, Any]],
    d_curr: date,
    d_next: date,
    expected_delta: int,
    *,
    curr_tz: str | None = None,
    next_tz: str | None = None,
) -> bool:
    """Temporary pass-through retained for Issue #40 removal."""
    return has_verified_date_line_ticket(
        primary_legs,
        tickets_by_id,
        d_curr,
        d_next,
        expected_delta,
        curr_tz=curr_tz,
        next_tz=next_tz,
    )


def _resolve_item_leg_id(item: Mapping[str, Any], primary_leg_id_by_ticket: dict[str, str]) -> str:
    lid_val = str(item.get("leg_id") or "")
    if not lid_val and item.get("ticket_id"):
        lid_val = primary_leg_id_by_ticket.get(str(item["ticket_id"]), "")
    return lid_val


def _measure_pre_buffer(
    entries: list[dict[str, Any]],
    transport_idx: int,
    leg_id: str,
    primary_leg_id_by_ticket: dict[str, str],
) -> tuple[int | None, bool]:
    t_start = entries[transport_idx]["start_utc"]
    if t_start is None:
        return None, False
    buf_indices: list[int] = []
    cursor = transport_idx - 1
    while cursor >= 0:
        cand = entries[cursor]["item"]
        if cand.get("kind") != "buffer":
            break
        cand_lid = _resolve_item_leg_id(cand, primary_leg_id_by_ticket)
        if cand_lid and cand_lid != leg_id:
            break
        buf_indices.append(cursor)
        cursor -= 1
    if buf_indices:
        total_min = 0
        all_have_dur = True
        for b_idx in reversed(buf_indices):
            bs = entries[b_idx]["start_utc"]
            be = entries[b_idx]["end_utc"]
            if bs is not None and be is not None and be > bs:
                total_min += utc_minutes_between(bs, be)
            else:
                all_have_dur = False
        if all_have_dur and total_min > 0:
            return total_min, True
        earliest_start = entries[buf_indices[-1]]["start_utc"]
        if earliest_start is not None:
            return utc_minutes_between(earliest_start, t_start), True
        return None, True
    if transport_idx > 0:
        prev_end = entries[transport_idx - 1]["end_utc"]
        if prev_end is not None:
            return utc_minutes_between(prev_end, t_start), False
    return None, False


def _measure_post_buffer(
    entries: list[dict[str, Any]],
    transport_idx: int,
    leg_id: str,
    primary_leg_id_by_ticket: dict[str, str],
    next_day_entries: list[dict[str, Any]] | None = None,
) -> tuple[int | None, bool]:
    t_end = entries[transport_idx]["end_utc"]
    if t_end is None:
        return None, False
    buf_indices: list[int] = []
    cursor = transport_idx + 1
    while cursor < len(entries):
        cand = entries[cursor]["item"]
        if cand.get("kind") != "buffer":
            break
        cand_lid = _resolve_item_leg_id(cand, primary_leg_id_by_ticket)
        if cand_lid and cand_lid != leg_id:
            break
        buf_indices.append(cursor)
        cursor += 1
    if buf_indices:
        total_min = 0
        all_have_dur = True
        for b_idx in buf_indices:
            bs = entries[b_idx]["start_utc"]
            be = entries[b_idx]["end_utc"]
            if bs is not None and be is not None and be > bs:
                total_min += utc_minutes_between(bs, be)
            else:
                all_have_dur = False
        if all_have_dur and total_min > 0:
            return total_min, True
        last_end = entries[buf_indices[-1]]["end_utc"]
        if last_end is not None:
            return utc_minutes_between(t_end, last_end), True
        return None, True
    if transport_idx + 1 < len(entries):
        next_start = entries[transport_idx + 1]["start_utc"]
        if next_start is not None:
            return utc_minutes_between(t_end, next_start), False
    if next_day_entries:
        next_bufs: list[int] = []
        c2 = 0
        while c2 < len(next_day_entries):
            cand = next_day_entries[c2]["item"]
            if cand.get("kind") != "buffer":
                break
            cand_lid = _resolve_item_leg_id(cand, primary_leg_id_by_ticket)
            if cand_lid and cand_lid != leg_id:
                break
            next_bufs.append(c2)
            c2 += 1
        if next_bufs:
            bs0 = next_day_entries[next_bufs[0]]["start_utc"]
            if bs0 is not None and abs(utc_minutes_between(t_end, bs0)) <= 120:
                total_min = sum(
                    utc_minutes_between(next_day_entries[i]["start_utc"], next_day_entries[i]["end_utc"])
                    for i in next_bufs
                    if next_day_entries[i]["start_utc"] and next_day_entries[i]["end_utc"]
                )
                if total_min > 0:
                    return total_min, True
    return None, False


# ---------------------------------------------------------------------------
# Internal single-context v2 domain validation phases
# ---------------------------------------------------------------------------


def _phase_trip_and_sources(ctx: _ValidationContext) -> None:
    """Phase 1: Legacy v1 field prohibition, trip core/Place/region/border checks, sources & risks."""
    for violation in find_legacy_fields_in_v2(ctx.raw):
        ctx.add_error(f"trip_bundle.v2 prohibits legacy field: {violation}")

    raw_trip = ctx.raw.get("trip")
    if not isinstance(raw_trip, dict):
        ctx.add_error("trip must be an object")
        trip: Mapping[str, Any] = {}
    else:
        trip = ctx.trip

    for req_field in ("title", "origin", "destinations", "start_date", "end_date", "travelers", "rooms"):
        if trip.get(req_field) in (None, "", []):
            ctx.add_error(f"trip.{req_field} is required")

    if trip.get("travelers") not in (None, ""):
        try:
            if int(trip["travelers"]) <= 0:
                ctx.add_error("trip.travelers must be positive")
        except (TypeError, ValueError):
            ctx.add_error("trip.travelers must be an integer")

    if trip.get("rooms") not in (None, ""):
        try:
            if int(trip["rooms"]) <= 0:
                ctx.add_error("trip.rooms must be positive")
        except (TypeError, ValueError):
            ctx.add_error("trip.rooms must be an integer")

    if trip.get("currency") not in (None, ""):
        try:
            validate_currency(trip["currency"])
        except ValueError as exc:
            ctx.add_error(f"trip.currency: {exc}")

    origin_place = _validate_place_obj(trip.get("origin"), "trip.origin", ctx) if trip.get("origin") is not None else None
    raw_dests = trip.get("destinations")
    dest_places: list[Mapping[str, Any]] = []
    if isinstance(raw_dests, list):
        for idx, dest in enumerate(raw_dests, start=1):
            p = _validate_place_obj(dest, f"trip.destinations[{idx}]", ctx)
            if p is not None:
                dest_places.append(p)
    elif raw_dests is not None:
        ctx.add_error("trip.destinations must be a list of Place objects")

    return_place = None
    if "return_to" in trip and trip.get("return_to") is not None:
        return_place = _validate_place_obj(trip.get("return_to"), "trip.return_to", ctx)

    ctx.is_one_way = ctx.bundle.is_one_way

    try:
        ctx.start_date = parse_date(str(trip.get("start_date")))
        ctx.end_date = parse_date(str(trip.get("end_date")))
        ctx.expected_days = (ctx.end_date - ctx.start_date).days + 1
        if ctx.expected_days <= 0:
            ctx.add_error("trip.end_date must be on or after start_date")
    except Exception:
        ctx.add_error("trip.start_date and trip.end_date must be YYYY-MM-DD")

    ctx.trip_days = (
        ctx.expected_days
        if ctx.expected_days and ctx.expected_days > 0
        else ctx.bundle.days
    )

    raw_regions = trip.get("travel_regions")
    if raw_regions is not None:
        if not isinstance(raw_regions, list) or not raw_regions:
            ctx.add_error("trip.travel_regions must be a non-empty list")
        else:
            invalid_regions = [r for r in raw_regions if r not in TRAVEL_REGIONS]
            if invalid_regions:
                ctx.add_error(
                    "trip.travel_regions must only contain mainland_china or overseas; got: "
                    + ", ".join(str(r) for r in invalid_regions)
                )
            elif origin_place and dest_places:
                try:
                    derived = derive_travel_regions(
                        [dict(origin_place), *[dict(d) for d in dest_places], *([dict(return_place)] if return_place else [])]
                    )
                    missing_reg = [r for r in derived if r not in raw_regions]
                    if missing_reg:
                        ctx.add_error("trip.travel_regions missing derived region(s): " + ", ".join(missing_reg))
                except ValueError:
                    pass

    ctx.trip_regions_clean = (
        [str(r) for r in raw_regions if r in TRAVEL_REGIONS] if isinstance(raw_regions, list) else []
    ) or [TRAVEL_REGION_MAINLAND]

    raw_bc = trip.get("border_crossing")
    if isinstance(raw_bc, Mapping):
        bc_type = raw_bc.get("type")
        if bc_type not in BORDER_CROSSING_TYPES:
            ctx.add_error(f"trip.border_crossing.type is invalid: {bc_type!r}")
    elif raw_bc is not None:
        ctx.add_error("trip.border_crossing must be an object")

    raw_sources = ctx.raw.get("sources")
    if not ctx.bundle.sources.is_list or not raw_sources:
        ctx.add_error("sources is required for the source index")
    else:
        for anomaly in ctx.bundle.sources.anomalies:
            if anomaly.kind == "non_object_entry":
                ctx.add_error("sources entries must be objects")
        for src in ctx.bundle.sources.items:
            sid = src.raw.get("id")
            for req_f in ("id", "provider", "label", "retrieved_at", "details"):
                if src.raw.get(req_f) in (None, ""):
                    ctx.add_error(f"sources entry missing {req_f}: {sid or '<unknown>'}")

    raw_risks = ctx.raw.get("risks")
    if not ctx.bundle.risks.is_list or not raw_risks:
        ctx.add_error("risks is required for the final risk appendix")

    if ctx.bundle.missing_source_refs:
        ctx.add_error("source references missing from sources: " + ", ".join(ctx.bundle.missing_source_refs))


def _validate_applicable_option(ctx: _ValidationContext, opt_view: OptionView) -> None:
    opt_id = opt_view.id or "<unknown>"
    template = opt_view.template
    prefix = f"transport_options[{opt_id}]"
    raw_legs = opt_view.raw.get("legs")
    if not opt_view.legs.is_list or not raw_legs:
        ctx.add_error(f"{prefix}.legs must be a non-empty list for an applicable option")
        return

    legs = opt_view.legs.items
    seen_leg_ids: set[str] = set()
    for l_idx, leg in enumerate(legs, start=1):
        leg_id = str(leg.raw.get("id") or "")
        lprefix = f"{prefix}.legs[{leg_id or l_idx}]"
        if not leg_id:
            ctx.add_error(f"{lprefix}.id is required")
        elif leg_id in seen_leg_ids:
            ctx.add_error(f"{prefix} has duplicate leg id: {leg_id}")
        else:
            seen_leg_ids.add(leg_id)

        if leg.role not in LEG_ROLES:
            ctx.add_error(f"{lprefix}.role is invalid: {leg.role!r}")
        if leg.mode not in LEG_MODES:
            ctx.add_error(f"{lprefix}.mode is invalid: {leg.mode!r}")

        if not leg.route_id and not leg.ticket_id:
            ctx.add_error(f"{lprefix} must reference at least route_id or ticket_id")
        if leg.route_id and leg.route is None:
            ctx.add_error(f"{lprefix}.route_id {leg.route_id!r} not found in routes[]")
        if leg.ticket_id and leg.ticket is None:
            ctx.add_error(f"{lprefix}.ticket_id {leg.ticket_id!r} not found in tickets[]")

        if leg.is_driving:
            if not leg.route_id:
                ctx.add_error(f"{lprefix} with mode={leg.mode!r} requires route_id")
            vres = leg.vehicle
            if vres.status == "unknown_id":
                ctx.add_error(f"{lprefix} vehicle reference error: unknown vehicle_id {vres.requested_id!r}")
            elif vres.status in ("missing", "ambiguous"):
                ctx.add_error(f"{lprefix} vehicle reference error: missing vehicle_id")
            elif vres.ownership_mismatch and vres.vehicle is not None:
                ctx.add_error(
                    f"{lprefix} mode={leg.mode!r} requires vehicle ownership={vres.required_ownership!r}, "
                    f"got ownership={vres.vehicle.ownership!r} on vehicle {vres.vehicle.id!r}"
                )

    if not any(leg.role == "outbound" for leg in legs):
        ctx.add_error(f"{prefix} is missing required outbound leg")
    if not ctx.is_one_way and not any(leg.role == "return" for leg in legs):
        ctx.add_error(f"{prefix} is missing required return leg for round-trip/open-jaw trip")

    trunk_modes = {leg.mode for leg in legs if leg.role in TRUNK_ROLES}
    all_modes = {leg.mode for leg in legs}
    for req_mode, scope, _blocks_trunk in TEMPLATE_MODE_REQUIREMENTS.get(template, ()):
        mode_pool = trunk_modes if scope == "trunk" else all_modes
        if req_mode not in mode_pool:
            qualifier = "trunk " if scope == "trunk" else ""
            extra = " with an owned vehicle" if template == "self_drive" and req_mode == "driving" else ""
            ctx.add_error(
                f"{prefix} (template={template}) requires at least one {qualifier}{req_mode} leg{extra}"
            )

    if ctx.trip_days > 1:
        linked_nights = sum(_safe_int_or(h.raw.get("nights"), 0) for h in opt_view.applicable_hotels)
        if linked_nights <= 0:
            exempt = bool(
                opt_view.raw.get("lodging_not_required_reason")
                or ctx.trip.get("lodging_not_required_reason")
            )
            if not exempt and opt_view.overnight_legs_count >= max(1, ctx.trip_days - 1):
                exempt = True
            if not exempt:
                ctx.add_error(
                    f"applicable option {opt_id!r} on a {ctx.trip_days}-day trip lacks lodging coverage "
                    "(no linked hotels, insufficient overnight transport legs, and no lodging_not_required_reason)"
                )


def _phase_options_and_costing(ctx: _ValidationContext) -> None:
    """Phase 2: Structural applicability, topology/template gates, unified vehicle checks & cost_comparison."""
    raw_options = ctx.raw.get("transport_options")
    if not ctx.bundle.options.is_list or not raw_options:
        ctx.add_error("transport_options must be a non-empty list")

    option_views = ctx.bundle.option_views()
    seen_templates: set[str] = set()

    for idx, opt_view in enumerate(option_views, start=1):
        opt_id = str(opt_view.raw.get("id") or "")
        prefix = f"transport_options[{opt_id or idx}]"
        if not opt_id:
            ctx.add_error(f"{prefix}.id is required")
        elif opt_id in ctx.seen_option_ids:
            ctx.add_error(f"duplicate transport_options id: {opt_id}")
        else:
            ctx.seen_option_ids.add(opt_id)

        if not opt_view.name.strip():
            ctx.add_error(f"{prefix}.name is required")

        if opt_view.template not in TRANSPORT_TEMPLATES:
            ctx.add_error(
                f"{prefix}.template must be one of {', '.join(TRANSPORT_TEMPLATES)}; got {opt_view.template!r}"
            )
        else:
            seen_templates.add(opt_view.template)

        if opt_view.applicability not in ("applicable", "not_applicable"):
            ctx.add_error(
                f"{prefix}.applicability must be 'applicable' or 'not_applicable'; got {opt_view.applicability!r}"
            )
        elif opt_view.is_applicable:
            ctx.applicable_option_views.append(opt_view)
        else:
            if not (opt_view.not_applicable_reason or "").strip():
                ctx.add_error(f"{prefix} is not_applicable and requires a non-empty not_applicable_reason")
            if not _risk_reflects_not_applicable(ctx, opt_view):
                ctx.add_error(
                    f"not_applicable option {opt_id!r} must be reflected in risks[] with its exclusion reason"
                )

    if option_views and not ctx.applicable_option_views:
        ctx.add_error("transport_options must include at least 1 applicable Transport Option")

    compare_modes_raw = ctx.preferences.get("compare_modes")
    compare_modes = (
        [str(m).strip() for m in compare_modes_raw if str(m).strip()]
        if isinstance(compare_modes_raw, list)
        else []
    )
    if option_views and len(compare_modes) != 1 and len(seen_templates) < 2:
        ctx.add_error(
            "transport_options must evaluate at least 2 distinct templates unless trip.preferences.compare_modes explicitly specifies a single mode"
        )

    if compare_modes:
        covered_modes = seen_templates | ctx.seen_option_ids
        missing_modes = [m for m in compare_modes if m not in covered_modes]
        if missing_modes:
            ctx.add_error(
                "trip.preferences.compare_modes not fully covered by transport_options: "
                + ", ".join(missing_modes)
            )

    legs_by_route: dict[str, list[ResolvedLeg]] = {}
    legs_by_ticket: dict[str, list[ResolvedLeg]] = {}
    for opt_view in ctx.applicable_option_views:
        _validate_applicable_option(ctx, opt_view)
        for leg in opt_view.legs.items:
            if leg.route_id:
                legs_by_route.setdefault(leg.route_id, []).append(leg)
            if leg.ticket_id:
                legs_by_ticket.setdefault(leg.ticket_id, []).append(leg)
    ctx.legs_by_route = {rid: tuple(lgs) for rid, lgs in legs_by_route.items()}
    ctx.legs_by_ticket = {tid: tuple(lgs) for tid, lgs in legs_by_ticket.items()}

    comparison = ctx.raw.get("cost_comparison")
    if not isinstance(comparison, dict) or not isinstance(comparison.get("options"), list) or not comparison.get("options"):
        ctx.add_error("cost_comparison.options is required")
    else:
        cc_by_id = {
            str(item.get("option_id")): item
            for item in comparison["options"]
            if isinstance(item, dict) and item.get("option_id")
        }
        missing_cc = sorted(ctx.seen_option_ids - set(cc_by_id))
        if missing_cc:
            ctx.add_error("cost_comparison.options missing transport options: " + ", ".join(missing_cc))
        rec_id = comparison.get("recommended_option_id")
        if rec_id is not None:
            rec_entry = cc_by_id.get(str(rec_id))
            if rec_entry is None:
                ctx.add_error(f"cost_comparison.recommended_option_id {rec_id!r} not found in cost_comparison.options")
            elif str(rec_entry.get("status") or "") not in ("complete", "estimated"):
                ctx.add_error(
                    f"cost_comparison.recommended_option_id {rec_id!r} cannot recommend option with status "
                    f"{rec_entry.get('status')!r} (never recommend incomplete or not_applicable)"
                )


def _phase_connections_and_buffers(ctx: _ValidationContext) -> None:
    """Phase 3: Ticket UTC timestamps, multi-segment & inter-leg self-transfer rules, explicit buffer_min."""
    for t_id, tkt in ctx.bundle.tickets.by_id.items():
        if tkt.depart_at_error:
            ctx.add_error(f"tickets[{t_id}].depart_at: {tkt.depart_at_error}")
        if tkt.arrive_at_error:
            ctx.add_error(f"tickets[{t_id}].arrive_at: {tkt.arrive_at_error}")
        if tkt.depart_at_utc is not None and tkt.arrive_at_utc is not None and tkt.arrive_at_utc <= tkt.depart_at_utc:
            ctx.add_error(f"tickets[{t_id}].arrive_at must be after depart_at in UTC")
        ctx.ticket_times_utc[t_id] = (tkt.depart_at_utc, tkt.arrive_at_utc)

        fd = tkt.raw.get("flight_details")
        if isinstance(fd, Mapping) and fd.get("is_self_transfer") is True:
            segments = fd.get("segments")
            if isinstance(segments, list) and len(segments) >= 2:
                for seg_idx in range(len(segments) - 1):
                    s1, s2 = segments[seg_idx], segments[seg_idx + 1]
                    if isinstance(s1, Mapping) and isinstance(s2, Mapping) and s1.get("arrive_at") and s2.get("depart_at"):
                        try:
                            gap = utc_minutes_between(
                                parse_iso_to_utc(str(s1["arrive_at"])),
                                parse_iso_to_utc(str(s2["depart_at"])),
                            )
                        except ValueError:
                            continue
                        if gap < SELF_TRANSFER_HARD_FLOOR_MIN:
                            ctx.add_error(
                                f"tickets[{t_id}] self-transfer segment connection {gap} min breaches "
                                f"{SELF_TRANSFER_HARD_FLOOR_MIN} min hard floor"
                            )
                        elif gap < SELF_TRANSFER_HIGH_RISK_THRESHOLD_MIN and not _has_high_severity_self_transfer_risk(ctx):
                            ctx.add_error(
                                f"tickets[{t_id}] self-transfer segment connection {gap} min "
                                f"(< {SELF_TRANSFER_HIGH_RISK_THRESHOLD_MIN} min) requires a high-severity self-transfer risk in risks[]"
                            )

    for opt_view in ctx.applicable_option_views:
        opt_id = opt_view.id or "<unknown>"
        conn_map: dict[int, int | None] = {}
        for pos, leg in enumerate(opt_view.legs.items):
            conn = leg.connection
            if conn is None or not conn.connected_for_validation:
                continue
            conn_map[pos] = conn.actual_wait_min
            leg_id = leg.id or f"leg-{pos + 1}"
            if conn.actual_wait_min is not None:
                if conn.min_connection_min is not None and conn.actual_wait_min < conn.min_connection_min:
                    ctx.add_error(
                        f"transport_options[{opt_id}].legs[{leg_id}] connection {conn.actual_wait_min} min "
                        f"breaches min_connection_min ({conn.min_connection_min} min)"
                    )
                if conn.is_self_transfer:
                    if conn.actual_wait_min < SELF_TRANSFER_HARD_FLOOR_MIN:
                        ctx.add_error(
                            f"transport_options[{opt_id}].legs[{leg_id}] self-transfer connection {conn.actual_wait_min} min "
                            f"breaches {SELF_TRANSFER_HARD_FLOOR_MIN} min hard floor"
                        )
                    elif conn.actual_wait_min < SELF_TRANSFER_HIGH_RISK_THRESHOLD_MIN and not _has_high_severity_self_transfer_risk(
                        ctx, option_id=opt_id, leg_id=leg_id
                    ):
                        ctx.add_error(
                            f"transport_options[{opt_id}].legs[{leg_id}] self-transfer connection {conn.actual_wait_min} min "
                            f"(< {SELF_TRANSFER_HIGH_RISK_THRESHOLD_MIN} min) requires a high-severity self-transfer risk in risks[]"
                        )
        ctx.option_connected_legs[opt_id] = conn_map

        for pos, leg in enumerate(opt_view.legs.items):
            val = leg.buffer.explicit_buffer_min
            if val is None or leg.mode not in ("flight", "rail", "ferry", "coach", "rental_car"):
                continue
            leg_id = leg.id or f"leg-{pos + 1}"
            if val < leg.buffer.effective_floor_min:
                ctx.add_error(
                    f"transport_options[{opt_id}].legs[{leg_id}].buffer_min={val} min breaches "
                    f"{leg.buffer.spec_key} hard floor {leg.buffer.effective_floor_min} min"
                )
            elif val < leg.buffer.effective_recommended_min:
                ctx.add_warning(
                    "buffer_below_recommended",
                    f"方案 {opt_id} 路段 {leg_id}（{leg.buffer.spec_key}）显式 buffer_min={val} 分钟低于推荐值 {leg.buffer.effective_recommended_min} 分钟。",
                    day_index=leg.local_day_index,
                    severity="medium",
                )


def _validate_day_timeline_items(
    ctx: _ValidationContext,
    day_idx: int,
    day: Mapping[str, Any],
    day_date_str: str,
    day_date_obj: date | None,
    day_tz: str | None,
    prev_day_last_end_utc: datetime | None,
) -> tuple[list[dict[str, Any]], datetime | None]:
    prefix = f"daily_plans[{day_idx}]"
    day_parsed_items: list[dict[str, Any]] = []
    raw_timeline = day.get("timeline")
    if not isinstance(raw_timeline, list) or not raw_timeline:
        ctx.add_error(f"{prefix}.timeline must be a non-empty list")
        return day_parsed_items, prev_day_last_end_utc

    primary_view = ctx.primary_option_view
    prev_item_start_utc: datetime | None = None
    prev_item_end_utc: datetime | None = None

    for t_idx, item in enumerate(raw_timeline, start=1):
        iprefix = f"{prefix}.timeline[{t_idx}]"
        if not isinstance(item, Mapping):
            ctx.add_error(f"{iprefix} must be an object")
            continue
        for req_f in ("time", "activity", "source_id"):
            if item.get(req_f) in (None, ""):
                ctx.add_error(f"{iprefix}.{req_f} is required")
        kind = item.get("kind")
        if kind is not None and str(kind) not in TIMELINE_KINDS:
            ctx.add_error(f"{iprefix}.kind is invalid: {kind!r}")

        start_utc: datetime | None = None
        end_utc: datetime | None = None
        has_explicit_end = False
        if day_date_obj is not None and day_tz is not None and item.get("time"):
            try:
                start_utc, end_utc, has_explicit_end = _parse_timeline_item_utc(day_date_str, day_tz, item)
            except ValueError as exc:
                ctx.add_error(f"{iprefix} time/timezone parse error: {exc}")

        if start_utc is not None and end_utc is not None:
            if t_idx == 1 and prev_day_last_end_utc is not None and start_utc < prev_day_last_end_utc:
                ctx.add_error(
                    f"{iprefix} violates cross-day UTC monotonicity "
                    f"(starts {start_utc.isoformat()} before previous day ended {prev_day_last_end_utc.isoformat()})"
                )
            if prev_item_start_utc is not None and start_utc < prev_item_start_utc:
                ctx.add_error(
                    f"{iprefix} violates intra-day UTC monotonicity "
                    f"(starts {start_utc.isoformat()} before previous item started {prev_item_start_utc.isoformat()})"
                )
            elif prev_item_end_utc is not None and start_utc < prev_item_end_utc:
                ctx.add_error(
                    f"{iprefix} violates intra-day UTC monotonicity "
                    f"(starts {start_utc.isoformat()} before previous item ended {prev_item_end_utc.isoformat()})"
                )
            prev_item_start_utc = start_utc
            prev_item_end_utc = end_utc

            item_tkt_id = item.get("ticket_id")
            if not item_tkt_id and str(kind or "") == "transport" and item.get("leg_id") and primary_view is not None:
                linked_leg = primary_view.legs.get(str(item["leg_id"]))
                if linked_leg is not None and linked_leg.ticket_id:
                    item_tkt_id = linked_leg.ticket_id
            if item_tkt_id and str(kind or "") != "buffer":
                tkt_str = str(item_tkt_id)
                if tkt_str not in ctx.bundle.tickets:
                    ctx.add_error(f"{iprefix}.ticket_id {tkt_str!r} not found in tickets[]")
                else:
                    t_dep, t_arr = ctx.ticket_times_utc.get(tkt_str, (None, None))
                    if has_explicit_end:
                        if t_dep is not None and utc_minutes_between(t_dep, start_utc) != 0:
                            ctx.add_error(
                                f"{iprefix} start time ({start_utc.isoformat()}) does not match "
                                f"tickets[{tkt_str}].depart_at ({t_dep.isoformat()})"
                            )
                        if t_arr is not None and utc_minutes_between(t_arr, end_utc) != 0:
                            ctx.add_error(
                                f"{iprefix} end time ({end_utc.isoformat()}) does not match "
                                f"tickets[{tkt_str}].arrive_at ({t_arr.isoformat()})"
                            )
                    else:
                        matches_dep = t_dep is not None and utc_minutes_between(t_dep, start_utc) == 0
                        matches_arr = t_arr is not None and utc_minutes_between(t_arr, start_utc) == 0
                        if t_dep is not None and not matches_dep and not matches_arr:
                            ctx.add_error(
                                f"{iprefix} time ({start_utc.isoformat()}) does not match "
                                f"tickets[{tkt_str}].depart_at ({t_dep.isoformat()})"
                            )

        day_parsed_items.append(
            {
                "item": item,
                "start_utc": start_utc,
                "end_utc": end_utc,
                "has_explicit_end": has_explicit_end,
            }
        )

    return day_parsed_items, (prev_item_end_utc if prev_item_end_utc is not None else prev_day_last_end_utc)


def _phase_daily_timelines(ctx: _ValidationContext) -> None:
    """Phase 4: Primary daily_plan_option_id binding, UTC monotonicity, ticket sync, date chain & leg coverage."""
    ctx.daily_plan_option_id = str(ctx.raw.get("daily_plan_option_id") or "")
    if not ctx.daily_plan_option_id:
        ctx.add_error("daily_plan_option_id is required in trip_bundle.v2")
    else:
        cand = ctx.bundle.option_view(ctx.daily_plan_option_id)
        if cand is None:
            ctx.add_error(f"daily_plan_option_id {ctx.daily_plan_option_id!r} not found in transport_options[]")
        elif not cand.is_applicable:
            ctx.add_error(f"daily_plan_option_id {ctx.daily_plan_option_id!r} must reference an applicable Transport Option")
        else:
            ctx.primary_option_view = cand

    if not ctx.bundle.daily_plans.items:
        ctx.add_error("daily_plans must be a non-empty list")

    covered_primary_leg_ids: set[str] = set()
    prev_day_last_end_utc: datetime | None = None

    for idx, dp in enumerate(ctx.bundle.daily_plans.items, start=1):
        day = dp.raw
        prefix = f"daily_plans[{idx}]"
        if day.get("day_index") not in (idx, str(idx)):
            ctx.add_error(f"{prefix}.day_index must be {idx}")
        for req_f in ("date", "timezone", "weather", "lodging", "timeline", "notes"):
            if day.get(req_f) in (None, "", []):
                ctx.add_error(f"{prefix}.{req_f} is required")

        day_date_str = str(day.get("date") or "")
        day_date_obj: date | None = None
        if day_date_str:
            try:
                day_date_obj = parse_date(day_date_str)
            except ValueError:
                ctx.add_error(f"{prefix}.date must be YYYY-MM-DD, got {day_date_str!r}")
        ctx.parsed_day_dates.append(day_date_obj)

        if day.get("base_place") is not None:
            _validate_place_obj(day.get("base_place"), f"{prefix}.base_place", ctx)
        elif not day.get("location"):
            ctx.add_error(f"{prefix}.base_place is required")

        day_tz: str | None = None
        if day.get("timezone"):
            try:
                day_tz = validate_timezone(day["timezone"])
            except ValueError as exc:
                ctx.add_error(f"{prefix}.timezone: {exc}")

        day_leg_ids_raw = day.get("leg_ids")
        if day_leg_ids_raw is not None:
            if not isinstance(day_leg_ids_raw, list):
                ctx.add_error(f"{prefix}.leg_ids must be a list")
            else:
                for lid in day_leg_ids_raw:
                    lid_str = str(lid)
                    if ctx.primary_option_view is not None and lid_str not in ctx.primary_option_view.legs:
                        ctx.add_error(
                            f"{prefix}.leg_ids references leg {lid_str!r} not belonging to primary option {ctx.daily_plan_option_id!r}"
                        )
                    else:
                        covered_primary_leg_ids.add(lid_str)

        day_parsed_items, prev_day_last_end_utc = _validate_day_timeline_items(
            ctx, idx, day, day_date_str, day_date_obj, day_tz, prev_day_last_end_utc
        )
        ctx.parsed_day_timelines.append(day_parsed_items)

    validate_date_chain(
        [dp.raw for dp in ctx.bundle.daily_plans.items],  # type: ignore[arg-type]
        ctx.parsed_day_dates,
        ctx.start_date,
        ctx.end_date,
        [lg.raw for lg in ctx.primary_legs],  # type: ignore[arg-type]
        {tid: t.raw for tid, t in ctx.bundle.tickets.by_id.items()},  # type: ignore[arg-type]
        ctx.errors,
    )

    if ctx.primary_option_view is not None:
        required_primary_legs = [
            leg.id
            for leg in ctx.primary_legs
            if leg.id and (leg.is_trunk or leg.is_driving)
        ]
        missing_primary_legs = [lid for lid in required_primary_legs if lid not in covered_primary_leg_ids]
        if missing_primary_legs:
            ctx.add_error(
                f"daily_plans[].leg_ids missing primary option {ctx.daily_plan_option_id!r} trunk/driving leg(s): "
                + ", ".join(missing_primary_legs)
            )


def _check_day_timeline_buffers(
    ctx: _ValidationContext,
    d_idx: int,
    day: Mapping[str, Any],
    entries: list[dict[str, Any]],
    next_entries: list[dict[str, Any]] | None,
    primary_leg_index: dict[str, int],
    primary_conn_map: dict[int, int | None],
    primary_leg_id_by_ticket: dict[str, str],
) -> None:
    primary_view = ctx.primary_option_view
    if primary_view is None:
        return

    day_has_buffer_item = any(e["item"].get("kind") == "buffer" for e in entries)
    day_needs_explicit_buffer = False

    for lid in (day.get("leg_ids") if isinstance(day.get("leg_ids"), list) else []):
        leg_obj = primary_view.legs.get(str(lid))
        if leg_obj is None:
            continue
        if leg_obj.mode == "flight" or (
            leg_obj.mode == "rail" and leg_obj.geo.border_crossing_type in ("mainland_hmt", "international")
        ):
            day_needs_explicit_buffer = True

    first_occ_idx: dict[str, int] = {}
    last_occ_idx: dict[str, int] = {}
    for t_idx, entry in enumerate(entries):
        it = entry["item"]
        if it.get("kind") == "buffer":
            continue
        resolved_lid = _resolve_item_leg_id(it, primary_leg_id_by_ticket)
        if resolved_lid and resolved_lid in primary_view.legs:
            first_occ_idx.setdefault(resolved_lid, t_idx)
            last_occ_idx[resolved_lid] = t_idx

    for t_idx, entry in enumerate(entries):
        item = entry["item"]
        if item.get("kind") == "buffer":
            continue
        lid = _resolve_item_leg_id(item, primary_leg_id_by_ticket)
        leg = primary_view.legs.get(lid) if lid else None
        if leg is None:
            continue
        buf = leg.buffer
        opt_leg_pos = primary_leg_index.get(lid, -1)
        connected_from_prev = opt_leg_pos in primary_conn_map
        connected_to_next = (opt_leg_pos + 1) in primary_conn_map

        if leg.mode in ("flight", "rail", "ferry", "coach"):
            if leg.mode == "flight" or (
                leg.mode == "rail" and leg.geo.border_crossing_type in ("mainland_hmt", "international")
            ):
                day_needs_explicit_buffer = True

            if not connected_from_prev and buf.pre_floor_min > 0 and t_idx == first_occ_idx.get(lid):
                pre_min, _ = _measure_pre_buffer(entries, t_idx, lid, primary_leg_id_by_ticket)
                if pre_min is None and entry["start_utc"] is not None:
                    pre_min = 0
                if pre_min is not None:
                    if pre_min < buf.pre_floor_min:
                        ctx.add_error(
                            f"daily_plans[{d_idx}] pre-departure buffer for {buf.spec_key} leg {lid!r} "
                            f"is {pre_min} min, breaching hard floor {buf.pre_floor_min} min"
                        )
                    elif pre_min < buf.pre_recommended_min:
                        ctx.add_warning(
                            "buffer_below_recommended",
                            f"第 {d_idx} 天 {buf.spec_key} 航段/车次 {lid} 出发前缓冲为 {pre_min} 分钟"
                            f"（推荐 ≥ {buf.pre_recommended_min} 分钟，硬底线 {buf.pre_floor_min} 分钟）。",
                            day_index=d_idx,
                            severity="medium",
                        )

            if not connected_to_next and buf.post_floor_min > 0 and t_idx == last_occ_idx.get(lid):
                post_min, _ = _measure_post_buffer(entries, t_idx, lid, primary_leg_id_by_ticket, next_entries)
                if post_min is None and entry["end_utc"] is not None:
                    post_min = 0
                if post_min is not None:
                    if post_min < buf.post_floor_min:
                        ctx.add_error(
                            f"daily_plans[{d_idx}] post-arrival buffer for {buf.spec_key} leg {lid!r} "
                            f"is {post_min} min, breaching hard floor {buf.post_floor_min} min"
                        )
                    elif post_min < buf.post_recommended_min:
                        ctx.add_warning(
                            "buffer_below_recommended",
                            f"第 {d_idx} 天 {buf.spec_key} 航段/车次 {lid} 抵达后缓冲为 {post_min} 分钟"
                            f"（推荐 ≥ {buf.post_recommended_min} 分钟，硬底线 {buf.post_floor_min} 分钟）。",
                            day_index=d_idx,
                            severity="medium",
                        )

        elif leg.mode == "rental_car":
            if lid in primary_view.first_rental_leg_ids and t_idx == first_occ_idx.get(lid):
                pick_min, _ = _measure_pre_buffer(entries, t_idx, lid, primary_leg_id_by_ticket)
                if pick_min is None and entry["start_utc"] is not None:
                    pick_min = 0
                if pick_min is not None:
                    if pick_min < buf.pre_floor_min:
                        ctx.add_error(
                            f"daily_plans[{d_idx}] rental pickup buffer for leg {lid!r} is {pick_min} min, "
                            f"breaching hard floor {buf.pre_floor_min} min"
                        )
                    elif pick_min < buf.pre_recommended_min:
                        ctx.add_warning(
                            "buffer_below_recommended",
                            f"第 {d_idx} 天租车取车缓冲为 {pick_min} 分钟"
                            f"（推荐 ≥ {buf.pre_recommended_min} 分钟，硬底线 {buf.pre_floor_min} 分钟）。",
                            day_index=d_idx,
                            severity="medium",
                        )
            if lid in primary_view.last_rental_leg_ids and t_idx == last_occ_idx.get(lid):
                ret_min, _ = _measure_post_buffer(entries, t_idx, lid, primary_leg_id_by_ticket, next_entries)
                if ret_min is None and entry["end_utc"] is not None:
                    ret_min = 0
                if ret_min is not None:
                    if ret_min < buf.post_floor_min:
                        ctx.add_error(
                            f"daily_plans[{d_idx}] rental return buffer for leg {lid!r} is {ret_min} min, "
                            f"breaching hard floor {buf.post_floor_min} min"
                        )
                    elif ret_min < buf.post_recommended_min:
                        ctx.add_warning(
                            "buffer_below_recommended",
                            f"第 {d_idx} 天租车还车缓冲为 {ret_min} 分钟"
                            f"（推荐 ≥ {buf.post_recommended_min} 分钟，硬底线 {buf.post_floor_min} 分钟）。",
                            day_index=d_idx,
                            severity="medium",
                        )

    if day_needs_explicit_buffer and not day_has_buffer_item:
        ctx.add_warning(
            "missing_buffer_item",
            f"第 {d_idx} 天包含航班或跨境铁路行程，但时间轴缺少显式 kind='buffer' 缓冲条目。",
            day_index=d_idx,
            severity="medium",
        )


def _phase_timeline_buffers(ctx: _ValidationContext) -> None:
    """Phase 5: Decomposed hub/border & rental handover timeline buffer floor checks."""
    primary_leg_index = {leg.id: idx for idx, leg in enumerate(ctx.primary_legs) if leg.id}
    primary_conn_map = ctx.option_connected_legs.get(ctx.daily_plan_option_id, {})
    primary_leg_id_by_ticket = {
        leg.ticket_id: leg.id
        for leg in ctx.primary_legs
        if leg.ticket_id and leg.id
    }

    for d_idx, (dp, entries) in enumerate(
        zip(ctx.bundle.daily_plans.items, ctx.parsed_day_timelines, strict=False), start=1
    ):
        next_entries = ctx.parsed_day_timelines[d_idx] if d_idx < len(ctx.parsed_day_timelines) else None
        _check_day_timeline_buffers(
            ctx,
            d_idx,
            dp.raw,
            entries,
            next_entries,
            primary_leg_index,
            primary_conn_map,
            primary_leg_id_by_ticket,
        )


def _find_prev_night_arrival_local(
    ctx: _ValidationContext,
    prev_day: Mapping[str, Any],
    curr_day_date: date,
    curr_tz: str,
) -> datetime | None:
    prev_lodging = prev_day.get("lodging") if isinstance(prev_day.get("lodging"), Mapping) else {}
    primary_view = ctx.primary_option_view
    cand_ticket_ids: list[str] = []
    if prev_lodging.get("ticket_id"):
        cand_ticket_ids.append(str(prev_lodging["ticket_id"]))
    if prev_lodging.get("leg_id") and primary_view is not None:
        leg_obj = primary_view.legs.get(str(prev_lodging["leg_id"]))
        if leg_obj is not None and leg_obj.ticket_id:
            cand_ticket_ids.append(leg_obj.ticket_id)
    for leg_obj in ctx.primary_legs:
        if leg_obj.ticket_id and leg_obj.ticket_id not in cand_ticket_ids:
            cand_ticket_ids.append(leg_obj.ticket_id)
    tz = ZoneInfo(curr_tz)
    for tid in cand_ticket_ids:
        dep_u, arr_u = ctx.ticket_times_utc.get(tid, (None, None))
        if arr_u is None:
            continue
        arr_local = arr_u.astimezone(tz)
        if arr_local.date() == curr_day_date:
            if dep_u is None or dep_u.astimezone(tz).date() < curr_day_date:
                return arr_local
    return None


def _check_redeye_early_arrival(
    ctx: _ValidationContext,
    d_idx: int,
    day: Mapping[str, Any],
    d_date: date | None,
    entries: list[dict[str, Any]],
    l_type: str,
    lodging: Mapping[str, Any],
) -> None:
    if d_idx < 2 or d_date is None or not day.get("timezone"):
        return
    prev_day = ctx.bundle.daily_plans.items[d_idx - 2].raw
    prev_lodging = prev_day.get("lodging") if isinstance(prev_day.get("lodging"), Mapping) else {}
    if prev_lodging.get("type") != "in_transit":
        return
    try:
        tz_name = validate_timezone(day["timezone"])
        arr_local = _find_prev_night_arrival_local(ctx, prev_day, d_date, tz_name)
    except ValueError:
        arr_local = None
    if arr_local is None or (arr_local.hour, arr_local.minute) >= (9, 0):
        return

    ctx.redeye_early_arrival_days.add(d_idx)
    linked_hotel = ctx.bundle.hotels.get(str(lodging.get("hotel_id") or "")) if l_type == "hotel" else None
    if linked_hotel is not None and linked_hotel.raw.get("includes_early_checkin_night") is True:
        return

    tz_obj = ZoneInfo(tz_name)
    early_direct_checkin = False
    has_luggage_or_rest_before_sight = False
    saw_sightseeing = False
    for entry in entries:
        it = entry["item"]
        it_kind = str(it.get("kind") or "")
        act = str(it.get("activity") or "").lower()
        st_utc = entry["start_utc"]
        st_local = st_utc.astimezone(tz_obj) if st_utc is not None else None

        is_checkin_item = (
            it_kind == "lodging"
            or any(kw in act for kw in ("办理入住", "check-in", "check in"))
        ) and not any(kw in act for kw in ("寄存", "luggage", "drop bag", "存包"))
        if is_checkin_item and st_local is not None and (st_local.hour, st_local.minute) < (12, 0):
            early_direct_checkin = True

        if it_kind == "sightseeing":
            saw_sightseeing = True

        if not saw_sightseeing:
            is_airport_baggage_claim = it_kind == "buffer" and any(
                kw in act for kw in ("提取", "出站", "claim", "值机", "安检", "取车")
            )
            if not is_airport_baggage_claim and (
                any(
                    kw in act
                    for kw in (
                        "寄存",
                        "存包",
                        "休整",
                        "洗漱",
                        "休息",
                        "茶室",
                        "咖啡",
                        "早餐",
                        "luggage",
                        "drop bag",
                        "freshen",
                        "rest",
                        "lounge",
                        "breakfast",
                    )
                )
                or it_kind in ("practical", "free_time")
            ):
                has_luggage_or_rest_before_sight = True

    if early_direct_checkin:
        ctx.add_warning(
            "redeye_early_arrival_logistics",
            f"第 {d_idx} 天为红眼航班早间抵达（{arr_local.strftime('%H:%M')}），"
            "未预订提前入住夜（includes_early_checkin_night: true）却直接安排早间办理入住。",
            day_index=d_idx,
            severity="medium",
        )
    elif saw_sightseeing and not has_luggage_or_rest_before_sight:
        ctx.add_warning(
            "redeye_early_arrival_logistics",
            f"第 {d_idx} 天为红眼航班早间抵达（{arr_local.strftime('%H:%M')}），"
            "进入景点前缺少行李寄存/洗漱休整安排（或未预订提前入住夜）。",
            day_index=d_idx,
            severity="medium",
        )


def _phase_lodging_and_hotels(ctx: _ValidationContext) -> None:
    """Phase 6: Hotels integrity, four-state lodging.type, red-eye early arrival & nights reconciliation."""
    for h_idx, hotel_obj in enumerate(ctx.bundle.hotels.items, start=1):
        hotel = hotel_obj.raw
        h_id = str(hotel.get("id") or "")
        hprefix = f"hotels[{h_id or h_idx}]"
        if not h_id:
            ctx.add_error(f"{hprefix}.id is required")
        if not hotel_obj.name.strip():
            ctx.add_error(f"{hprefix}.name is required")
        if not hotel.get("source_id"):
            ctx.add_error(f"{hprefix}.source_id is required")
        if hotel.get("nightly_rate") is None:
            ctx.add_error(f"{hprefix}.nightly_rate is required")
        else:
            try:
                parse_money(hotel["nightly_rate"])
            except ValueError as exc:
                ctx.add_error(f"{hprefix}.nightly_rate: {exc}")

        ci_raw = hotel.get("check_in")
        co_raw = hotel.get("check_out")
        if not ci_raw or not co_raw:
            ctx.add_error(f"{hprefix}.check_in and check_out are required")
        else:
            try:
                ci_d = parse_date(str(ci_raw))
                co_d = parse_date(str(co_raw))
                span = (co_d - ci_d).days
                if span <= 0:
                    ctx.add_error(f"{hprefix}.check_out ({co_d}) must be after check_in ({ci_d})")
                else:
                    if h_id:
                        ctx.hotel_dates_by_id[h_id] = (ci_d, co_d)
                    raw_nights = hotel.get("nights")
                    if raw_nights in (None, ""):
                        ctx.add_error(f"{hprefix}.nights is required")
                    else:
                        try:
                            nights_val = int(raw_nights)
                        except (TypeError, ValueError):
                            ctx.add_error(f"{hprefix}.nights ({raw_nights}) must be an integer")
                        else:
                            if nights_val != span:
                                ctx.add_error(
                                    f"{hprefix}.nights ({raw_nights}) does not match check_out - check_in ({span} night(s))"
                                )
            except ValueError:
                ctx.add_error(f"{hprefix}.check_in and check_out must be YYYY-MM-DD")

    hotel_days_count = 0
    primary_view = ctx.primary_option_view
    for d_idx, (dp, d_date, entries) in enumerate(
        zip(ctx.bundle.daily_plans.items, ctx.parsed_day_dates, ctx.parsed_day_timelines, strict=False), start=1
    ):
        day = dp.raw
        prefix = f"daily_plans[{d_idx}]"
        lodging = day.get("lodging")
        if not isinstance(lodging, Mapping):
            ctx.add_error(f"{prefix}.lodging must be an object")
            continue

        l_type = str(lodging.get("type") or "")
        if l_type not in LODGING_TYPES:
            ctx.add_error(f"{prefix}.lodging.type must be one of {', '.join(LODGING_TYPES)}; got {l_type!r}")
        elif l_type == "hotel":
            hotel_days_count += 1
            h_id = str(lodging.get("hotel_id") or "")
            if not h_id:
                ctx.add_error(f"{prefix}.lodging.hotel_id is required when lodging.type is 'hotel'")
            elif h_id not in ctx.bundle.hotels:
                ctx.add_error(f"{prefix}.lodging.hotel_id {h_id!r} not found in hotels[]")
            elif d_date is not None and h_id in ctx.hotel_dates_by_id:
                ci_d, co_d = ctx.hotel_dates_by_id[h_id]
                if not (ci_d <= d_date < co_d):
                    ctx.add_error(
                        f"{prefix}.date ({d_date}) falls outside hotel {h_id!r} stay window "
                        f"[{ci_d}, {co_d}) (check_in..check_out)"
                    )
            if not lodging.get("source_id"):
                ctx.add_error(f"{prefix}.lodging.source_id is required when lodging.type is 'hotel'")
        elif l_type == "in_transit":
            leg_ref = lodging.get("leg_id")
            tkt_ref = lodging.get("ticket_id")
            if not leg_ref and not tkt_ref:
                ctx.add_error(f"{prefix}.lodging (in_transit) requires leg_id or ticket_id")
            if leg_ref and primary_view is not None and str(leg_ref) not in primary_view.legs:
                ctx.add_error(f"{prefix}.lodging.leg_id {leg_ref!r} not found in primary option legs")
            if tkt_ref and str(tkt_ref) not in ctx.bundle.tickets:
                ctx.add_error(f"{prefix}.lodging.ticket_id {tkt_ref!r} not found in tickets[]")
            if not lodging.get("source_id"):
                ctx.add_error(f"{prefix}.lodging.source_id is required when lodging.type is 'in_transit'")
        elif l_type == "return_home":
            leg_ref = lodging.get("leg_id")
            tkt_ref = lodging.get("ticket_id")
            route_ref = lodging.get("route_id")
            if not leg_ref and not tkt_ref and not route_ref:
                ctx.add_error(f"{prefix}.lodging (return_home) requires leg_id, ticket_id, or route_id")
            if leg_ref and primary_view is not None and str(leg_ref) not in primary_view.legs:
                ctx.add_error(f"{prefix}.lodging.leg_id {leg_ref!r} not found in primary option legs")
            if tkt_ref and str(tkt_ref) not in ctx.bundle.tickets:
                ctx.add_error(f"{prefix}.lodging.ticket_id {tkt_ref!r} not found in tickets[]")
            if route_ref and str(route_ref) not in ctx.bundle.routes:
                ctx.add_error(f"{prefix}.lodging.route_id {route_ref!r} not found in routes[]")
        elif l_type == "self_arranged":
            if not str(lodging.get("reason") or "").strip():
                ctx.add_error(f"{prefix}.lodging (self_arranged) requires a non-empty reason")

        _check_redeye_early_arrival(ctx, d_idx, day, d_date, entries, l_type, lodging)

    if not ctx.bundle.hotels.items:
        if hotel_days_count > 0:
            ctx.add_error("hotels[] cannot be empty when daily_plans contains lodging.type='hotel' days")
    elif primary_view is not None:
        primary_hotels = primary_view.applicable_hotels
        if hotel_days_count > 0 or primary_hotels:
            sum_nights = sum(_safe_int_or(h.raw.get("nights"), 0) for h in primary_hotels)
            early_offset = sum(1 for h in primary_hotels if h.raw.get("includes_early_checkin_night") is True)
            expected_nights = hotel_days_count + early_offset
            if sum_nights != expected_nights:
                ctx.add_error(
                    f"primary option {ctx.daily_plan_option_id!r} hotel nights reconciliation failed: "
                    f"sum(nights)={sum_nights} != hotel_days({hotel_days_count}) + early_checkin_offset({early_offset})"
                )


def _check_day_route_backtrack(
    ctx: _ValidationContext,
    d_idx: int,
    sightseeing_items: list[Mapping[str, Any]],
) -> None:
    sight_coords: list[tuple[str, tuple[float, float]]] = []
    for s_item in sightseeing_items:
        pt = _parse_coords(s_item.get("coords"))
        if pt is not None:
            sight_coords.append((str(s_item.get("activity") or "景点"), pt))

    if len(sight_coords) >= 3:
        for i in range(len(sight_coords) - 2):
            name_a, pt_a = sight_coords[i]
            name_b, pt_b = sight_coords[i + 1]
            name_c, pt_c = sight_coords[i + 2]
            d_ab = _haversine_km(pt_a, pt_b)
            d_bc = _haversine_km(pt_b, pt_c)
            d_ac = _haversine_km(pt_a, pt_c)
            if d_ab > 5.0 and d_bc > 5.0 and d_ac < 0.4 * (d_ab + d_bc):
                ctx.add_warning(
                    "route_backtrack",
                    f"第 {d_idx} 天景点路线存在明显折返：{name_a} -> {name_b}（{d_ab:.1f} km）-> "
                    f"{name_c}（{d_bc:.1f} km），起终点直线仅 {d_ac:.1f} km。",
                    day_index=d_idx,
                    severity="medium",
                )
                return
        return

    areas: list[str] = []
    for s_item in sightseeing_items:
        area = str(s_item.get("area") or "").strip()
        if area and (not areas or areas[-1] != area):
            areas.append(area)
    seen_areas: set[str] = set()
    for area in areas:
        if area in seen_areas:
            ctx.add_warning(
                "route_backtrack",
                f"第 {d_idx} 天景点片区出现非连续重复折返（片区：{area}，序列：{' -> '.join(areas)}）。",
                day_index=d_idx,
                severity="medium",
            )
            return
        seen_areas.add(area)


def _check_day_lodging_zone_mismatch(
    ctx: _ValidationContext,
    d_idx: int,
    day: Mapping[str, Any],
    entries: list[dict[str, Any]],
    lodging: Mapping[str, Any],
    has_day_driving: bool,
) -> None:
    linked_hotel = ctx.bundle.hotels.get(str(lodging.get("hotel_id") or ""))
    hotel_pt = _parse_coords(lodging.get("coords")) or (
        _parse_coords(linked_hotel.raw.get("coords")) if linked_hotel is not None else None
    )
    if hotel_pt is None:
        return
    last_act_pt: tuple[float, float] | None = None
    last_act_name = ""
    for e in reversed(entries):
        it = e["item"]
        if it.get("kind") in ("sightseeing", "meal"):
            pt = _parse_coords(it.get("coords"))
            if pt is not None:
                last_act_pt = pt
                last_act_name = str(it.get("activity") or "")
                break
    if last_act_pt is None:
        return

    is_rural_loop = bool(day.get("is_rural_loop") is True) or (
        str(day.get("day_type") or day.get("terrain") or day.get("day_style") or "").lower()
        in {"rural", "rural_loop", "scenic_loop"}
    )
    if not is_rural_loop and has_day_driving:
        drive_summary = str((day.get("driving") or {}).get("summary") or "").lower()
        loc_text = str((day.get("base_place") or {}).get("name_zh") or day.get("location") or "").lower()
        if any(
            kw in f"{drive_summary} {loc_text}"
            for kw in ("乡村", "郊野", "草原", "高原", "环湖", "环岛", "rural", "scenic loop")
        ):
            is_rural_loop = True
    threshold_km = 40.0 if is_rural_loop else 25.0
    dist_km = _haversine_km(hotel_pt, last_act_pt)
    if dist_km > threshold_km:
        ctx.add_warning(
            "lodging_zone_mismatch",
            f"第 {d_idx} 天末项景点/晚餐「{last_act_name}」距住宿酒店直线约 {dist_km:.1f} km"
            f"（超出 {'乡村环线 40' if is_rural_loop else '25'} km 阈值）。",
            day_index=d_idx,
            severity="medium",
        )


def _check_day_short_overnight_rest(
    ctx: _ValidationContext,
    d_idx: int,
    day: Mapping[str, Any],
    d_date: date | None,
    entries: list[dict[str, Any]],
) -> None:
    if d_idx < 2:
        return
    prev_day = ctx.bundle.daily_plans.items[d_idx - 2].raw
    prev_lodging = prev_day.get("lodging") if isinstance(prev_day.get("lodging"), Mapping) else {}
    if prev_lodging.get("type") == "in_transit":
        return
    prev_entries = ctx.parsed_day_timelines[d_idx - 2]
    prev_end_u = next((e["end_utc"] for e in reversed(prev_entries) if e["end_utc"] is not None), None)
    curr_start_u = next((e["start_utc"] for e in entries if e["start_utc"] is not None), None)
    if prev_end_u is None or curr_start_u is None:
        return

    rest_min = utc_minutes_between(prev_end_u, curr_start_u)
    late_and_early = False
    prev_d_date = ctx.parsed_day_dates[d_idx - 2]
    if prev_day.get("timezone") and day.get("timezone") and prev_d_date is not None and d_date is not None:
        try:
            prev_end_local = prev_end_u.astimezone(ZoneInfo(validate_timezone(prev_day["timezone"])))
            curr_start_local = curr_start_u.astimezone(ZoneInfo(validate_timezone(day["timezone"])))
            prev_after_23 = (
                prev_end_local.date() > prev_d_date
                or (prev_end_local.hour, prev_end_local.minute) > (23, 0)
            )
            curr_before_08 = (curr_start_local.hour, curr_start_local.minute) < (8, 0)
            late_and_early = prev_after_23 and curr_before_08
        except ValueError:
            pass
    if (0 <= rest_min < 540) or late_and_early:
        ctx.add_warning(
            "short_overnight_rest",
            f"第 {d_idx - 1} 天结束至第 {d_idx} 天开工间隔仅 {rest_min / 60.0:.1f} 小时"
            "（不足 9 小时或超过 23:00 结束且次日早于 08:00 出发）。",
            day_index=d_idx,
            severity="medium",
        )


def _phase_pacing_and_fatigue(ctx: _ValidationContext) -> None:
    """Phase 7: Pacing warnings (backtrack, zone mismatch, density, fatigue escalation, rest, food count)."""
    is_low_fatigue_or_elderly_kids = (
        str(ctx.preferences.get("priority") or "").strip().lower() == "low_fatigue"
        or _trip_has_elderly_or_children(ctx.trip, ctx.preferences)
    )
    primary_view = ctx.primary_option_view

    for d_idx, (dp, d_date, entries) in enumerate(
        zip(ctx.bundle.daily_plans.items, ctx.parsed_day_dates, ctx.parsed_day_timelines, strict=False), start=1
    ):
        day = dp.raw
        prefix = f"daily_plans[{d_idx}]"
        lodging = day.get("lodging") if isinstance(day.get("lodging"), Mapping) else {}
        l_type = str(lodging.get("type") or "")

        day_leg_objs: list[ResolvedLeg] = []
        if primary_view is not None:
            for lid in dp.leg_ids:
                lg = primary_view.legs.get(lid)
                if lg is not None:
                    day_leg_objs.append(lg)
        has_trunk_leg = any(lg.is_trunk for lg in day_leg_objs)
        has_intercity_move = any(
            lg.is_trunk
            and (
                not isinstance(lg.raw.get("origin"), Mapping)
                or not isinstance(lg.raw.get("destination"), Mapping)
                or lg.raw["origin"].get("name_zh") != lg.raw["destination"].get("name_zh")
            )
            for lg in day_leg_objs
        )

        day_drive_rids, day_drive_lids, daily_driving_min = _extract_day_driving_info(ctx, day)
        has_day_driving = bool(day_drive_rids or day_drive_lids)

        sightseeing_items = [
            e["item"]
            for e in entries
            if e["item"].get("kind") == "sightseeing" and e["item"].get("returns_to_hotel") is not True
        ]
        _check_day_route_backtrack(ctx, d_idx, sightseeing_items)

        if l_type == "hotel" and not has_intercity_move:
            _check_day_lodging_zone_mismatch(ctx, d_idx, day, entries, lodging, has_day_driving)

        sight_count = len(sightseeing_items)
        is_redeye_arrival = d_idx in ctx.redeye_early_arrival_days or (day.get("is_redeye_arrival") is True)
        if is_redeye_arrival:
            sight_cap, cap_label = 1, "红眼落地日"
        elif has_trunk_leg or daily_driving_min >= 120 or l_type in ("in_transit", "return_home"):
            sight_cap, cap_label = 2, "移动/抵达/返程日"
        elif is_low_fatigue_or_elderly_kids:
            sight_cap, cap_label = 3, "低疲劳/老幼同行完整日"
        else:
            sight_cap, cap_label = 4, "完整日"
        if sight_count > sight_cap:
            ctx.add_warning(
                "high_sightseeing_density",
                f"第 {d_idx} 天（{cap_label}）安排 {sight_count} 个景点，超出建议上限 {sight_cap} 个。",
                day_index=d_idx,
                severity="medium",
            )

        if daily_driving_min > 480:
            ctx.add_warning(
                "extreme_driving_fatigue",
                f"第 {d_idx} 天累计自驾 {daily_driving_min} 分钟（> 480 分钟 / 8 小时），存在极高驾驶疲劳风险。",
                day_index=d_idx,
                severity="high",
            )
            if not _has_extreme_driving_risk(ctx, day_index=d_idx, option_id=ctx.daily_plan_option_id or None):
                ctx.add_error(
                    f"{prefix} driving duration {daily_driving_min} min (> 480 min) triggers extreme_driving_fatigue "
                    "and requires a corresponding risk entry in risks[]"
                )
        elif daily_driving_min > 360:
            ctx.add_warning(
                "high_driving_fatigue",
                f"第 {d_idx} 天累计自驾 {daily_driving_min} 分钟（> 360 分钟 / 6 小时），驾驶疲劳度偏高。",
                day_index=d_idx,
                severity="medium",
            )

        _check_day_short_overnight_rest(ctx, d_idx, day, d_date, entries)

        food_items_raw = day.get("food_recommendations")
        if food_items_raw is not None and not isinstance(food_items_raw, list):
            ctx.add_error(f"{prefix}.food_recommendations must be a list")
            food_items: list[Any] = []
        else:
            food_items = list(food_items_raw or [])

        for f_idx, f_item in enumerate(food_items, start=1):
            fprefix = f"{prefix}.food_recommendations[{f_idx}]"
            if not isinstance(f_item, Mapping):
                ctx.add_error(f"{fprefix} must be an object")
                continue
            for req_f in ("name", "category", "area_or_address", "reason", "source_id"):
                if f_item.get(req_f) in (None, ""):
                    ctx.add_error(f"{fprefix}.{req_f} is required")

        food_count = len(food_items)
        first_u = next((e["start_utc"] for e in entries if e["start_utc"] is not None), None)
        last_u = next((e["end_utc"] for e in reversed(entries) if e["end_utc"] is not None), None)
        active_span_min = utc_minutes_between(first_u, last_u) if (first_u and last_u) else 0

        if l_type in ("return_home", "in_transit") and sight_count == 0:
            food_min, food_max, food_label = 0, 3, "纯红眼/返家日"
        elif has_trunk_leg or l_type in ("in_transit", "return_home") or is_redeye_arrival or (0 < active_span_min < 360):
            food_min, food_max, food_label = 1, 3, "半日/移动日"
        else:
            food_min, food_max, food_label = 3, 5, "完整日"

        if food_count < food_min or food_count > food_max:
            ctx.add_warning(
                "food_count_out_of_range",
                f"第 {d_idx} 天（{food_label}）推荐餐饮 {food_count} 家，超出建议区间 {food_min}-{food_max} 家。",
                day_index=d_idx,
                severity="medium",
            )


def _validate_applicable_vehicle_specs(ctx: _ValidationContext) -> None:
    checked_pairs: set[tuple[str, str]] = set()
    for opt_view in ctx.applicable_option_views:
        opt_id = opt_view.id or "<unknown>"
        for leg in opt_view.driving_legs:
            veh = leg.vehicle.vehicle
            if leg.vehicle.status != "resolved" or veh is None:
                continue
            vid = veh.id or "<unknown>"
            pair = (opt_id, vid)
            if pair in checked_pairs:
                continue
            checked_pairs.add(pair)
            if veh.specs_error:
                ctx.add_error(f"vehicles[{vid}]: {veh.specs_error}")
                continue
            if veh.specs is None:
                continue
            if veh.specs["ownership"] == "owned" and veh.specs["missing_physical_fields"]:
                ctx.add_error(
                    f"owned vehicle {vid!r} used by option {opt_id!r} is missing required physical fields: "
                    + ", ".join(veh.specs["missing_physical_fields"])
                )
            elif veh.specs["ownership"] == "rental":
                effective_spec_source = str(veh.specs.get("spec_source") or veh.raw.get("spec_source") or "explicit")
                raw_spec_source = str(veh.raw.get("spec_source") or "")
                uses_default = effective_spec_source in ("conservative_default", "partial_default") or raw_spec_source in (
                    "conservative_default",
                    "partial_default",
                )
                if uses_default and not ctx.has_risk(
                    RISK_RENTAL_VEHICLE_ASSUMED,
                    option_id=opt_id,
                    vehicle_id=vid,
                ):
                    ctx.add_error(
                        f"rental vehicle {vid!r} (option {opt_id!r}) uses {effective_spec_source} physical defaults "
                        "and requires a 'rental_vehicle_assumed' risk entry in risks[]"
                    )


def _validate_primary_daily_driving_energy(ctx: _ValidationContext) -> None:
    primary_view = ctx.primary_option_view
    primary_driving_legs = primary_view.driving_legs if primary_view is not None else ()
    primary_driving_route_ids = {leg.route_id for leg in primary_driving_legs if leg.route_id}
    primary_driving_leg_ids = {leg.id for leg in primary_driving_legs if leg.id}
    referenced_primary_driving_routes: set[str] = set()

    for d_idx, dp in enumerate(ctx.bundle.daily_plans.items, start=1):
        day = dp.raw
        prefix = f"daily_plans[{d_idx}]"
        driving = day.get("driving") if isinstance(day.get("driving"), Mapping) else {}
        energy = day.get("energy") if isinstance(day.get("energy"), Mapping) else {}
        if day.get("driving") is not None and not isinstance(day.get("driving"), Mapping):
            ctx.add_error(f"{prefix}.driving must be an object")
        if day.get("energy") is not None and not isinstance(day.get("energy"), Mapping):
            ctx.add_error(f"{prefix}.energy must be an object")

        day_driving_rids: list[str] = []
        if driving.get("route_id"):
            day_driving_rids.append(str(driving["route_id"]))
        for rid in (driving.get("route_ids") if isinstance(driving.get("route_ids"), list) else []):
            rid_str = str(rid)
            if rid_str and rid_str not in day_driving_rids:
                day_driving_rids.append(rid_str)

        day_driving_lids_in_driving = [
            str(lid) for lid in (driving.get("leg_ids") if isinstance(driving.get("leg_ids"), list) else []) if lid
        ]
        day_primary_drive_lids = [lid for lid in dp.leg_ids if lid in primary_driving_leg_ids]

        for rid in day_driving_rids:
            route_obj = ctx.bundle.routes.get(rid)
            if route_obj is None:
                ctx.add_error(f"{prefix}.driving references unknown route_id {rid!r}")
            elif route_obj.mode not in ("driving", "rental_car"):
                ctx.add_error(f"{prefix}.driving route {rid!r} is not a driving/rental_car route")
            elif primary_view is not None and rid not in primary_driving_route_ids:
                ctx.add_error(
                    f"{prefix}.driving route {rid!r} does not belong to primary option {ctx.daily_plan_option_id!r}"
                )
            else:
                referenced_primary_driving_routes.add(rid)

        for lid in day_driving_lids_in_driving:
            if primary_view is not None and lid not in primary_driving_leg_ids:
                ctx.add_error(
                    f"{prefix}.driving.leg_ids references {lid!r} which is not a driving leg of primary option {ctx.daily_plan_option_id!r}"
                )

        day_has_driving = bool(
            day_driving_rids or driving.get("summary") or day_driving_lids_in_driving or day_primary_drive_lids or energy
        )
        if day_has_driving:
            if not str(driving.get("summary") or "").strip():
                ctx.add_error(f"{prefix}.driving.summary is required on primary driving days")
            if not day_driving_rids:
                ctx.add_error(f"{prefix}.driving.route_id or driving.route_ids[] is required on primary driving days")
            if not str(energy.get("conclusion") or "").strip():
                ctx.add_error(f"{prefix}.energy.conclusion is required on primary driving days")
            energy_sids = energy.get("source_ids")
            if not isinstance(energy_sids, list) or not energy_sids:
                ctx.add_error(f"{prefix}.energy.source_ids is required on primary driving days")
            else:
                day_route_regions: set[str] = set()
                for rid in day_driving_rids:
                    if rid in ctx.bundle.routes:
                        day_route_regions.update(ctx.route_travel_regions(rid))
                eff_regions = [r for r in TRAVEL_REGIONS if r in day_route_regions] or ctx.trip_regions_clean
                for sid in energy_sids:
                    src = ctx.source_raw(str(sid))
                    if src is not None:
                        ok, reason = ctx.source_allowed_for_regions(src, eff_regions, ("maps_routing", "poi", "ev_charging"))
                        if not ok:
                            ctx.add_error(f"{prefix}.energy.source_ids[{sid}]: {reason}")

    if primary_driving_route_ids:
        missing_primary_drive_routes = sorted(primary_driving_route_ids - referenced_primary_driving_routes)
        if missing_primary_drive_routes:
            ctx.add_error(
                f"primary option {ctx.daily_plan_option_id!r} driving route(s) not referenced by daily_plans[].driving: "
                + ", ".join(missing_primary_drive_routes)
            )


def _validate_primary_energy_stops(ctx: _ValidationContext) -> None:
    primary_view = ctx.primary_option_view
    if primary_view is None or not primary_view.has_driving_legs:
        return

    try:
        computed_energy = plan_energy_v2(ctx.raw, all_options=False)
    except ValueError as exc:
        ctx.add_error(f"primary option {ctx.daily_plan_option_id!r} energy planning failed: {exc}")
        return

    for opt_plan in computed_energy.get("options") or []:
        for veh_plan in opt_plan.get("vehicles") or []:
            vid = str(veh_plan.get("vehicle_id") or "")
            energy_bucket = str(veh_plan.get("energy_bucket") or "gasoline")
            for leg_entry in veh_plan.get("legs") or []:
                rid = str(leg_entry.get("route_id") or "")
                lid = str(leg_entry.get("leg_id") or "")
                d_idx = leg_entry.get("day_index")
                r_regions = ctx.route_travel_regions(rid)
                degraded_emitted_for_leg = False

                for stop in leg_entry.get("stops") or []:
                    stop_idx = stop.get("stop_index", 1)
                    poi = stop.get("poi")
                    if isinstance(poi, Mapping):
                        poi_sid = poi.get("source_id")
                        if not poi_sid:
                            ctx.add_error(
                                f"energy_pois stop {stop_idx} for primary leg {lid!r} (route {rid!r}) is missing source_id"
                            )
                        elif str(poi_sid) in ctx.bundle.sources:
                            req_caps = ("ev_charging",) if energy_bucket == "ev" else ("poi", "maps_routing")
                            ok, reason = ctx.source_allowed_for_regions(str(poi_sid), r_regions, req_caps)
                            if not ok:
                                ctx.add_error(f"energy POI source {poi_sid!r} for primary leg {lid!r}: {reason}")
                    elif energy_bucket == "ev":
                        if not ctx.has_risk(
                            RISK_EV_CHARGING_POI_UNAVAILABLE,
                            option_id=ctx.daily_plan_option_id,
                            vehicle_id=vid,
                            leg_id=lid,
                            route_id=rid,
                        ):
                            ctx.add_error(
                                f"primary option {ctx.daily_plan_option_id!r} EV leg {lid!r} (route {rid!r}) "
                                f"requires mandatory charging stop #{stop_idx} POI or "
                                f"'{RISK_EV_CHARGING_POI_UNAVAILABLE}' risk in risks[]"
                            )
                        elif not degraded_emitted_for_leg:
                            ctx.add_warning(
                                "ev_charging_poi_degraded",
                                f"主推方案纯电路段 {rid}（leg {lid}）必停充电桩 POI 缺失，"
                                f"已按高危风险 {RISK_EV_CHARGING_POI_UNAVAILABLE} 降级留痕，出发前须核对快充接口与支付 App。",
                                day_index=d_idx,
                                severity="high",
                            )
                            degraded_emitted_for_leg = True
                    else:
                        if not ctx.has_risk(
                            RISK_ENERGY_POI_UNAVAILABLE,
                            option_id=ctx.daily_plan_option_id,
                            vehicle_id=vid,
                            leg_id=lid,
                            route_id=rid,
                        ):
                            ctx.add_error(
                                f"primary option {ctx.daily_plan_option_id!r} leg {lid!r} (route {rid!r}) "
                                f"requires mandatory fuel stop #{stop_idx} POI or "
                                f"'{RISK_ENERGY_POI_UNAVAILABLE}' risk in risks[]"
                            )
                        elif not degraded_emitted_for_leg:
                            ctx.add_warning(
                                "energy_poi_degraded",
                                f"主推方案自驾路段 {rid}（leg {lid}）必停加油站 POI 缺失，"
                                f"已按 {RISK_ENERGY_POI_UNAVAILABLE} 风险降级留痕。",
                                day_index=d_idx,
                                severity="medium",
                            )
                            degraded_emitted_for_leg = True


def _phase_vehicles_and_energy(ctx: _ValidationContext) -> None:
    """Phase 8: Vehicle physical specs, primary daily driving/energy, and cumulative energy stops."""
    _validate_applicable_vehicle_specs(ctx)
    _validate_primary_daily_driving_energy(ctx)
    _validate_primary_energy_stops(ctx)


def _phase_provider_governance(ctx: _ValidationContext) -> None:
    """Phase 9: Source blacklist/attribution checks & orchestration of overseas governance phases."""
    for src_obj in ctx.bundle.sources.items:
        src = src_obj.raw
        sid = src_obj.id or "<unknown>"
        blacklisted_hit = False
        for field_name in ("provider_id", "provider", "url"):
            raw_val = src.get(field_name)
            if not raw_val:
                continue
            res = resolve_provider(str(raw_val))
            if res["status"] == "blacklisted":
                ctx.add_error(
                    f"sources[{sid}].{field_name} uses blacklisted provider {res['provider_id']!r}: {res['reason']}"
                )
                blacklisted_hit = True
                break
        if blacklisted_hit:
            continue

        resolved = resolve_provider(ctx.source_provider_raw(src))
        if resolved["status"] == "allowed" and resolved.get("attribution_required"):
            req_attr = str(resolved["attribution_required"])
            if not _source_has_valid_attribution(src, str(resolved["provider_id"])):
                ctx.add_warning(
                    "missing_attribution",
                    f"来源 {sid}（{resolved['provider_id']}）缺少法定署名：{req_attr}",
                    day_index=None,
                    severity="medium",
                )

    source_by_id: dict[str, Any] = {sid: s.raw for sid, s in ctx.bundle.sources.by_id.items()}
    routes_by_id: dict[str, Any] = {rid: r.raw for rid, r in ctx.bundle.routes.by_id.items()}
    tickets_by_id: dict[str, Any] = {tid: t.raw for tid, t in ctx.bundle.tickets.by_id.items()}
    vehicles_by_id: dict[str, Any] = {vid: v.raw for vid, v in ctx.bundle.vehicles.by_id.items()}
    hotels_by_id: dict[str, Any] = {hid: h.raw for hid, h in ctx.bundle.hotels.by_id.items()}
    hotels_list: list[Any] = [h.raw for h in ctx.bundle.hotels.items]
    daily_plans: list[Any] = [dp.raw for dp in ctx.bundle.daily_plans.items]
    risks: list[Any] = [r.raw for r in ctx.risks]
    applicable_options: list[Any] = [ov.raw for ov in ctx.applicable_option_views]
    primary_legs: list[Any] = [lg.raw for lg in ctx.primary_legs]
    primary_legs_by_id: dict[str, Any] = {lg.id: lg.raw for lg in ctx.primary_legs if lg.id}
    legs_by_route_raw: dict[str, list[Any]] = {
        rid: [lg.raw for lg in lgs] for rid, lgs in ctx.legs_by_route.items()
    }
    legs_by_ticket_raw: dict[str, list[Any]] = {
        tid: [lg.raw for lg in lgs] for tid, lgs in ctx.legs_by_ticket.items()
    }

    if ctx.bundle.routes.is_list:
        validate_routes_governance(
            ctx.raw,
            source_by_id,
            ctx.trip_regions_clean,
            risks,
            ctx.errors,
            ctx.warnings,
            legs_by_route=legs_by_route_raw,
        )
    elif ctx.bundle.routes.present:
        ctx.add_error("routes must be a list")

    validate_tickets_governance(
        tickets_by_id,
        source_by_id,
        ctx.trip_regions_clean,
        primary_legs,
        risks,
        ctx.errors,
        ctx.warnings,
        legs_by_ticket=legs_by_ticket_raw,
    )
    validate_fx_rates(ctx.raw, source_by_id, ctx.errors)
    validate_energy_pois_pool(ctx.raw, routes_by_id, source_by_id, ctx.trip_regions_clean, ctx.errors)
    validate_travel_prep(
        ctx.raw,
        ctx.trip,  # type: ignore[arg-type]
        ctx.trip_regions_clean,
        applicable_options,
        tickets_by_id,
        ctx.option_connected_legs,
        risks,
        source_by_id,
        ctx.errors,
        ctx.warnings,
    )
    validate_overseas_driving(
        ctx.raw,
        ctx.trip,  # type: ignore[arg-type]
        ctx.trip_regions_clean,
        applicable_options,
        routes_by_id,
        vehicles_by_id,
        hotels_by_id,
        daily_plans,
        primary_legs_by_id,
        ctx.daily_plan_option_id,
        risks,
        source_by_id,
        ctx.errors,
        ctx.warnings,
    )
    validate_hotels_poi_governance(
        hotels_list,
        daily_plans,
        ctx.trip,  # type: ignore[arg-type]
        ctx.trip_regions_clean,
        source_by_id,
        risks,
        lambda hotel, *_args: ctx.hotel_travel_region(hotel),
        ctx.errors,
        ctx.warnings,
    )


def _validate_weather_fallback(
    ctx: _ValidationContext,
    prefix: str,
    day: Mapping[str, Any],
    d_date: date | None,
    day_region: str,
    w_src: Mapping[str, Any],
    weather_attempts: list[Mapping[str, Any]],
) -> None:
    day_date_str = str(day.get("date") or "")
    ref_date = _extract_reference_date(w_src, ctx.raw)
    day_ahead: int | None = None
    if ref_date is not None and d_date is not None:
        delta = (d_date - ref_date).days
        if delta >= 0:
            day_ahead = delta + 1

    if day_region == TRAVEL_REGION_MAINLAND:
        if day_ahead is None or day_ahead <= 4:
            has_amap_fail = any(_attempt_matches_provider(a, "amap", day_date_str) for a in weather_attempts)
            has_sec_fail = any(
                _attempt_matches_provider(a, "open_meteo", day_date_str)
                or _attempt_matches_provider(a, "wttr", day_date_str)
                for a in weather_attempts
            )
            if not (has_amap_fail and has_sec_fail):
                ctx.add_error(
                    f"{prefix}.weather uses web fallback in Mainland 1-4d window, "
                    "but weather_attempts lacks failed Amap and Open-Meteo/wttr attempts"
                )
            if not _has_v2_weather_fallback_risk(ctx, day_date_str, [("amap",), ("open_meteo", "wttr")]):
                ctx.add_error(
                    f"{prefix}.weather uses web fallback in Mainland 1-4d window, "
                    "but risks[] lacks weather_web_fallback citing Amap and Open-Meteo/wttr failure details"
                )
        else:
            has_om_fail = any(_attempt_matches_provider(a, "open_meteo", day_date_str) for a in weather_attempts)
            if not has_om_fail:
                ctx.add_error(
                    f"{prefix}.weather uses web fallback in Mainland {day_ahead}d horizon, "
                    "but weather_attempts lacks a failed open_meteo attempt"
                )
            if not _has_v2_weather_fallback_risk(ctx, day_date_str, [("open_meteo",)]):
                ctx.add_error(
                    f"{prefix}.weather uses web fallback in Mainland {day_ahead}d horizon, "
                    "but risks[] lacks weather_web_fallback citing open_meteo failure details"
                )
    else:
        has_om_fail = any(_attempt_matches_provider(a, "open_meteo", day_date_str) for a in weather_attempts)
        needs_wttr = day_ahead is not None and day_ahead <= 3
        has_wttr_fail = (not needs_wttr) or any(
            _attempt_matches_provider(a, "wttr", day_date_str) for a in weather_attempts
        )
        if not (has_om_fail and has_wttr_fail):
            ctx.add_error(
                f"{prefix}.weather uses web fallback in Overseas region, "
                "but weather_attempts lacks required failed open_meteo"
                + (" and wttr" if needs_wttr else "")
                + " attempt(s)"
            )
        req_groups: list[tuple[str, ...]] = [("open_meteo",)] + ([("wttr",)] if needs_wttr else [])
        if not _has_v2_weather_fallback_risk(ctx, day_date_str, req_groups):
            ctx.add_error(
                f"{prefix}.weather uses web fallback in Overseas region, "
                "but risks[] lacks weather_web_fallback citing open_meteo failure details"
            )


def _phase_weather_and_food_governance(ctx: _ValidationContext) -> None:
    """Phase 10: Food POI/source regional checks, daily weather governance & inspiration_notes."""
    raw_attempts = ctx.raw.get("weather_attempts")
    weather_attempts: list[Mapping[str, Any]] = (
        [item for item in raw_attempts if isinstance(item, Mapping)]
        if isinstance(raw_attempts, list)
        else []
    )

    for d_idx, (dp, d_date) in enumerate(
        zip(ctx.bundle.daily_plans.items, ctx.parsed_day_dates, strict=False), start=1
    ):
        day = dp.raw
        prefix = f"daily_plans[{d_idx}]"
        day_region = ctx.trip_regions_clean[0]
        day_region_explicit = False
        bp = day.get("base_place")
        if isinstance(bp, Mapping) and bp.get("jurisdiction"):
            try:
                day_region = travel_region_for_jurisdiction(str(bp["jurisdiction"]))
                day_region_explicit = True
            except ValueError:
                pass

        raw_foods = day.get("food_recommendations")
        if isinstance(raw_foods, list):
            for f_idx, f_item in enumerate(raw_foods, start=1):
                if not isinstance(f_item, Mapping):
                    continue
                f_regions = [day_region] if day_region_explicit else ctx.trip_regions_clean
                if f_item.get("jurisdiction"):
                    try:
                        f_regions = [travel_region_for_jurisdiction(str(f_item["jurisdiction"]))]
                    except ValueError:
                        pass
                f_poi = f_item.get("poi_source_id")
                if f_poi and str(f_poi) in ctx.bundle.sources:
                    ok, reason = ctx.source_allowed_for_regions(str(f_poi), f_regions, ("poi",))
                    if not ok:
                        ctx.add_error(f"{prefix}.food_recommendations[{f_idx}].poi_source_id ({f_poi}): {reason}")
                f_sid = f_item.get("source_id")
                if f_sid and str(f_sid) in ctx.bundle.sources:
                    ok, reason = ctx.source_allowed_for_regions(str(f_sid), f_regions, ("poi", "reference"))
                    if not ok:
                        ctx.add_error(f"{prefix}.food_recommendations[{f_idx}].source_id ({f_sid}): {reason}")

        weather = day.get("weather")
        if not isinstance(weather, Mapping):
            ctx.add_error(f"{prefix}.weather must be an object")
            continue
        if not str(weather.get("summary") or "").strip():
            ctx.add_error(f"{prefix}.weather.summary is required")
        forecast_date = weather.get("forecast_date")
        if not forecast_date:
            ctx.add_error(f"{prefix}.weather.forecast_date is required")
        elif str(forecast_date) != str(day.get("date")):
            ctx.add_error(f"{prefix}.weather.forecast_date ({forecast_date}) must match {prefix}.date ({day.get('date')})")

        coverage_status = str(weather.get("coverage_status") or "")
        if not coverage_status:
            ctx.add_error(f"{prefix}.weather.coverage_status is required")
        elif coverage_status not in WEATHER_COVERAGE_STATUSES_V2:
            ctx.add_error(f"{prefix}.weather.coverage_status is invalid: {coverage_status!r}")
        elif coverage_status not in FINAL_WEATHER_COVERAGE_STATUSES_V2:
            ctx.add_error(f"{prefix}.weather.coverage_status ({coverage_status!r}) cannot be used as final daily weather")

        w_sid = weather.get("source_id")
        if not w_sid:
            ctx.add_error(f"{prefix}.weather.source_id is required")
            continue
        w_src = ctx.source_raw(str(w_sid))
        if w_src is None:
            continue

        if coverage_status == "exact":
            ok, reason = ctx.source_allowed_for_regions(w_src, [day_region], ("weather_forecast",))
            if not ok:
                ctx.add_error(f"{prefix}.weather.source_id ({w_sid}): {reason}")
            elif forecast_date and not ctx.source_covers_date(str(w_sid), str(forecast_date)):
                ctx.add_error(f"{prefix}.weather.source_id does not cover {forecast_date}")

        elif coverage_status == "historical_climate":
            ok, reason = ctx.source_allowed_for_regions(w_src, [day_region], ("weather_climate",))
            if not ok:
                ctx.add_error(f"{prefix}.weather.source_id ({w_sid}) for historical_climate: {reason}")
            elif forecast_date and not ctx.source_covers_date(str(w_sid), str(forecast_date)):
                ctx.add_error(f"{prefix}.weather.source_id does not cover {forecast_date}")
            w_details = weather.get("details") if isinstance(weather.get("details"), Mapping) else {}
            non_forecast_text = (
                f"{weather.get('disclaimer', '')} {weather.get('summary', '')} {w_src.get('details', '')}"
            ).lower()
            has_non_forecast_wording = bool(
                str(weather.get("disclaimer") or "").strip()
                or w_details.get("is_historical_baseline") is True
                or any(tok in non_forecast_text for tok in ("历史", "气候", "非实时", "historical", "climate", "baseline"))
            )
            if not has_non_forecast_wording:
                ctx.add_error(
                    f"{prefix}.weather (historical_climate) must include explicit non-forecast historical climate disclaimer wording"
                )

        elif coverage_status == "fallback_unavailable":
            ok, reason = ctx.source_allowed_for_regions(w_src, [day_region], ("weather_fallback",))
            if not ok:
                ctx.add_error(f"{prefix}.weather.source_id ({w_sid}) for fallback_unavailable: {reason}")
            else:
                _validate_weather_fallback(ctx, prefix, day, d_date, day_region, w_src, weather_attempts)

    raw_notes = ctx.raw.get("inspiration_notes")
    if isinstance(raw_notes, list):
        for n_idx, note in enumerate(raw_notes, start=1):
            if not isinstance(note, Mapping):
                ctx.add_error(f"inspiration_notes[{n_idx}] must be an object")
                continue
            if not note.get("source_id"):
                ctx.add_error(f"inspiration_notes[{n_idx}].source_id is required")


def _validate_v2_bundle(bundle: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    """Validate a canonical trip_bundle.v2 bundle via cohesive single-context domain phases."""
    ctx = _ValidationContext(bundle=load_trip_bundle(bundle), raw=bundle)
    for phase in (
        _phase_trip_and_sources,
        _phase_options_and_costing,
        _phase_connections_and_buffers,
        _phase_daily_timelines,
        _phase_timeline_buffers,
        _phase_lodging_and_hotels,
        _phase_pacing_and_fatigue,
        _phase_vehicles_and_energy,
        _phase_provider_governance,
        _phase_weather_and_food_governance,
    ):
        phase(ctx)
    return ctx.errors, ctx.warnings


def validate_bundle(bundle: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    """Dual-layer validation returning (blocking_errors, structured_warnings)."""
    if not isinstance(bundle, dict):
        return ["trip bundle root must be a JSON object"], []

    if is_v2_bundle(bundle):
        return _validate_v2_bundle(bundle)
    if is_v1_bundle(bundle):
        return validate_v1_bundle(bundle)
    return [f"unsupported schema_version: {bundle.get('schema_version')!r}"], []


def evaluate_bundle(bundle: dict[str, Any], *, strict: bool = False) -> ValidationResult:
    """Evaluate a Trip Bundle into a ValidationResult applying optional strict-warning failure."""
    errors, warnings = validate_bundle(bundle)
    passed = (not errors) and (not strict or not warnings)
    return ValidationResult(
        valid=passed,
        errors=tuple(errors),
        warnings=tuple(dict(w) for w in warnings),
    )


def validate(bundle: dict[str, Any]) -> list[str]:
    """Backward-compatible validator entrypoint returning blocking errors only."""
    errors, _warnings = validate_bundle(bundle)
    return errors


def _load_bundle(path: str) -> dict[str, Any]:
    if path == "-":
        return json.load(sys.stdin)
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="trip bundle JSON path, or - for stdin")
    parser.add_argument("--json", action="store_true", help="emit validation result as JSON")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="fail with non-zero exit code when any structured warning is present",
    )
    args = parser.parse_args(argv)

    try:
        bundle = _load_bundle(args.input)
        result = evaluate_bundle(bundle, strict=args.strict)
    except Exception as exc:  # noqa: BLE001
        result = ValidationResult(valid=False, errors=(str(exc),), warnings=())

    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    else:
        for error in result.errors:
            print(f"error: {error}", file=sys.stderr)
        for warn in result.warnings:
            day_tag = f" [day {warn['day_index']}]" if warn.get("day_index") is not None else ""
            print(
                f"warning ({warn.get('severity', 'medium')}) [{warn.get('code', 'unknown')}]{day_tag}: "
                f"{warn.get('details', '')}",
                file=sys.stderr,
            )
        if result.valid:
            if result.warnings:
                print(f"Trip bundle is valid with {len(result.warnings)} warning(s).")
            else:
                print("Trip bundle is valid.")
        elif not result.errors and args.strict and result.warnings:
            print(f"error: --strict failed due to {len(result.warnings)} warning(s).", file=sys.stderr)

    return 0 if result.valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
