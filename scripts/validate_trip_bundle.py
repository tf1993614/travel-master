#!/usr/bin/env python3
"""Validate a travel-master Trip Bundle (v1 & v2 dual-layer errors + warnings) before PDF rendering."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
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
    DRIVING_MODES,
    LEG_MODES,
    LEG_ROLES,
    LODGING_TYPES,
    RISK_CODES_NOT_APPLICABLE,
    RISK_CODES_SELF_TRANSFER,
    RISK_ENERGY_POI_UNAVAILABLE,
    RISK_EV_CHARGING_POI_UNAVAILABLE,
    RISK_EXTREME_DRIVING_FATIGUE,
    RISK_RENTAL_VEHICLE_ASSUMED,
    RISK_UNVERIFIED_FARE_RULES,
    RISK_WEATHER_WEB_FALLBACK,
    SELF_TRANSFER_HARD_FLOOR_MIN,
    SELF_TRANSFER_HIGH_RISK_THRESHOLD_MIN,
    TEMPLATE_MODE_REQUIREMENTS,
    TRANSPORT_TEMPLATES,
    TRAVEL_REGIONS,
    TRAVEL_REGION_MAINLAND,
    adapt_bundle_v1_to_v2,
    default_leg_buffer_spec,
    derive_border_crossing,
    derive_travel_regions,
    find_legacy_fields_in_v2,
    is_v1_bundle,
    is_v2_bundle,
    local_time_to_utc,
    parse_iso_to_utc,
    parse_money,
    parse_timeline_window_utc,
    resolve_vehicle_specs,
    travel_region_for_jurisdiction,
    utc_minutes_between,
    validate_currency,
    validate_jurisdiction,
    validate_timezone,
)


WEATHER_COVERAGE_STATUSES = {"exact", "fallback_unavailable", "stale_reference"}
FINAL_WEATHER_COVERAGE_STATUSES = {"exact", "fallback_unavailable"}
WEATHER_COVERAGE_STATUSES_V2 = {"exact", "historical_climate", "fallback_unavailable", "stale_reference"}
FINAL_WEATHER_COVERAGE_STATUSES_V2 = {"exact", "historical_climate", "fallback_unavailable"}
TOLL_STATUSES = {"provided", "confirmed_zero", "missing_estimate"}
TOLL_STATUSES_V2 = {"provided", "confirmed_zero", "missing_estimate", "pass_covered"}


def parse_date(value: str) -> date:
    return date.fromisoformat(value)


def collect_source_refs(value: Any) -> set[str]:
    refs: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "source_id" and child:
                refs.add(str(child))
            elif key == "source_ids" and isinstance(child, list):
                refs.update(str(item) for item in child if item)
            else:
                refs.update(collect_source_refs(child))
    elif isinstance(value, list):
        for item in value:
            refs.update(collect_source_refs(item))
    return refs


def collect_v2_source_refs(value: Any) -> set[str]:
    refs: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            if key in (
                "source_id",
                "poi_source_id",
                "fuel_price_source_id",
                "charge_price_source_id",
            ) and child:
                refs.add(str(child))
            elif key in ("source_ids", "verified_source_ids") and isinstance(child, list):
                refs.update(str(item) for item in child if item)
            else:
                refs.update(collect_v2_source_refs(child))
    elif isinstance(value, list):
        for item in value:
            refs.update(collect_v2_source_refs(item))
    return refs


def _resolved_provider_id(source_by_id: dict[str, dict[str, Any]], source_id: str | None) -> str | None:
    if not source_id:
        return None
    src = source_by_id.get(str(source_id))
    if not isinstance(src, dict):
        return None
    raw = str(src.get("provider_id") or src.get("provider") or "").strip()
    if not raw:
        return None
    res = resolve_provider(raw)
    if res["status"] == "allowed":
        return str(res["provider_id"])
    return None


def source_covers_date(source_by_id: dict[str, dict[str, Any]], source_id: str | None, forecast_date: str | None) -> bool:
    if not source_id or not forecast_date:
        return False
    source = source_by_id.get(str(source_id)) or {}
    covered = source.get("covered_dates")
    if isinstance(covered, list) and str(forecast_date) in {str(item) for item in covered}:
        return True
    for key in ("forecast_date", "date"):
        if source.get(key) and str(source.get(key)) == str(forecast_date):
            return True
    return False


def has_risk(bundle: dict[str, Any], code: str, route_id: str | None = None) -> bool:
    for risk in bundle.get("risks", []):
        if not isinstance(risk, dict):
            continue
        if risk.get("code") != code:
            continue
        if route_id is None or risk.get("route_id") == route_id:
            return True
    return False


def mandatory_energy_stop_count(route: dict[str, Any], vehicle: dict[str, Any]) -> int:
    usable = vehicle.get("usable_range_km")
    if usable in (None, "", 0):
        return 0
    reserve = float(vehicle.get("reserve_ratio", 0.2))
    practical = float(usable) * (1 - reserve)
    if practical <= 0:
        return 0
    return max(0, math.ceil(float(route.get("distance_km") or 0) / practical) - 1)


def _v2_vehicle_has_cost_fallback(vehicle: dict[str, Any]) -> bool:
    has_range = vehicle.get("usable_range_km") not in (None, "", 0)
    has_energy_type = vehicle.get("energy_type") not in (None, "")
    has_fuel = (
        vehicle.get("fuel_consumption_l_per_100km") not in (None, "")
        and vehicle.get("fuel_price_per_l") is not None
    )
    has_charge = (
        vehicle.get("charge_consumption_kwh_per_100km") not in (None, "")
        and vehicle.get("charge_price_per_kwh") is not None
    )
    return bool(has_range and has_energy_type and (has_fuel or has_charge))


def _make_warning(
    code: str,
    details: str,
    *,
    day_index: int | None = None,
    severity: str = "medium",
) -> dict[str, Any]:
    return {
        "code": code,
        "day_index": day_index,
        "severity": severity,
        "details": details,
    }


def _validate_v1_bundle(bundle: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    """Validate an unversioned or trip_bundle.v1 bundle through adapt_bundle_v1_to_v2 + PROVIDER_REGISTRY."""
    errors: list[str] = []

    try:
        adapted = adapt_bundle_v1_to_v2(bundle)
    except Exception as exc:  # noqa: BLE001
        return [f"v1 compatibility adapter failed: {exc}"], []

    raw_trip = bundle.get("trip") or {}
    for field in ["title", "origin", "destination", "start_date", "end_date", "travelers", "rooms"]:
        if raw_trip.get(field) in (None, ""):
            errors.append(f"trip.{field} is required")

    trip = adapted.get("trip") or {}
    source_by_id = {
        str(item.get("id")): item
        for item in (adapted.get("sources") or [])
        if isinstance(item, dict) and item.get("id")
    }
    risks = [r for r in (adapted.get("risks") or []) if isinstance(r, dict)]
    weather_attempts = [a for a in (adapted.get("weather_attempts") or []) if isinstance(a, dict)]

    try:
        start = parse_date(str(trip.get("start_date")))
        end = parse_date(str(trip.get("end_date")))
        expected_days = (end - start).days + 1
        if expected_days <= 0:
            errors.append("trip.end_date must be on or after start_date")
    except Exception:
        expected_days = None
        errors.append("trip.start_date and trip.end_date must be YYYY-MM-DD")

    daily = adapted.get("daily_plans") or []
    if expected_days is not None and len(daily) != expected_days:
        errors.append(f"daily_plans must contain exactly {expected_days} day(s)")

    for index, day in enumerate(daily, start=1):
        prefix = f"daily_plans[{index}]"
        for field in ["day_index", "date", "location", "weather", "lodging", "timeline", "notes"]:
            if day.get(field) in (None, "", []):
                errors.append(f"{prefix}.{field} is required")
        if day.get("day_index") not in (index, str(index)):
            errors.append(f"{prefix}.day_index must be {index}")

        weather = day.get("weather") or {}
        if not weather.get("summary"):
            errors.append(f"{prefix}.weather.summary is required")
        forecast_date = weather.get("forecast_date")
        coverage_status = weather.get("coverage_status")
        if not forecast_date:
            errors.append(f"{prefix}.weather.forecast_date is required")
        elif str(forecast_date) != str(day.get("date")):
            errors.append(f"{prefix}.weather.forecast_date must match {prefix}.date")
        if not coverage_status:
            errors.append(f"{prefix}.weather.coverage_status is required")
        elif coverage_status not in WEATHER_COVERAGE_STATUSES:
            errors.append(f"{prefix}.weather.coverage_status is invalid")
        elif coverage_status not in FINAL_WEATHER_COVERAGE_STATUSES:
            errors.append(f"{prefix}.weather.coverage_status cannot be used as final daily weather")

        w_sid = weather.get("source_id")
        w_pid = _resolved_provider_id(source_by_id, w_sid)
        day_date_str = str(day.get("date") or "")
        if not w_sid:
            errors.append(f"{prefix}.weather.source_id is required")
        elif w_pid not in {"amap", "wttr", "web_fallback"}:
            errors.append(f"{prefix}.weather.source_id must point to an Amap, wttr, or web fallback source")
        elif w_pid in {"amap", "wttr"}:
            if coverage_status and coverage_status != "exact":
                errors.append(f"{prefix}.weather.coverage_status must be exact for Amap or wttr weather")
            if forecast_date and not source_covers_date(source_by_id, w_sid, str(forecast_date)):
                errors.append(f"{prefix}.weather.source_id does not cover {forecast_date}")
        elif w_pid == "web_fallback":
            if not _has_v2_weather_fallback_risk(risks, day_date_str, [("amap",), ("wttr",)]):
                errors.append(
                    f"{prefix}.weather.source_id uses web fallback but risks lacks {RISK_WEATHER_WEB_FALLBACK} "
                    "with Amap and wttr failure details"
                )
            elif not (
                any(_attempt_matches_provider(att, "amap", day_date_str) for att in weather_attempts)
                and any(_attempt_matches_provider(att, "wttr", day_date_str) for att in weather_attempts)
            ):
                errors.append(
                    f"{prefix}.weather.source_id uses web fallback but weather_attempts lacks failed Amap and wttr attempts"
                )

        lodging = day.get("lodging") or {}
        if not lodging.get("name"):
            errors.append(f"{prefix}.lodging.name is required")
        if not lodging.get("source_id"):
            errors.append(f"{prefix}.lodging.source_id is required")

        if not isinstance(day.get("timeline"), list) or not day.get("timeline"):
            errors.append(f"{prefix}.timeline must be a non-empty list")
        else:
            for item_index, item in enumerate(day["timeline"], start=1):
                item_prefix = f"{prefix}.timeline[{item_index}]"
                for field in ["time", "activity", "source_id"]:
                    if item.get(field) in (None, ""):
                        errors.append(f"{item_prefix}.{field} is required")

        if "food_recommendations" in day:
            food_items = day.get("food_recommendations")
            if not isinstance(food_items, list):
                errors.append(f"{prefix}.food_recommendations must be a list")
            else:
                for food_index, item in enumerate(food_items, start=1):
                    item_prefix = f"{prefix}.food_recommendations[{food_index}]"
                    if not isinstance(item, dict):
                        errors.append(f"{item_prefix} must be an object")
                        continue
                    for field in ["name", "category", "area_or_address", "reason", "source_id"]:
                        if item.get(field) in (None, ""):
                            errors.append(f"{item_prefix}.{field} is required")
                    if item.get("source_id") and item.get("source_id") not in source_by_id:
                        errors.append(f"{item_prefix}.source_id is missing from sources")
                    poi_sid = item.get("poi_source_id")
                    if poi_sid:
                        if poi_sid not in source_by_id:
                            errors.append(f"{item_prefix}.amap_source_id is missing from sources")
                        elif _resolved_provider_id(source_by_id, poi_sid) != "amap":
                            errors.append(f"{item_prefix}.amap_source_id must point to an Amap source")

    adapted_routes = [r for r in (adapted.get("routes") or []) if isinstance(r, dict)]
    driving_routes = [r for r in adapted_routes if r.get("mode") in DRIVING_MODES]
    driving_route_ids = {r.get("id") for r in driving_routes if r.get("id")}
    referenced_route_ids = {
        (day.get("driving") or {}).get("route_id")
        for day in daily
        if (day.get("driving") or {}).get("route_id")
    }
    primary_vehicle = (adapted.get("vehicles") or [{}])[0] if adapted.get("vehicles") else {}
    if driving_routes:
        if not primary_vehicle.get("model") and not _v2_vehicle_has_cost_fallback(primary_vehicle):
            errors.append(
                "vehicle.model or fallback energy_type/range/consumption/unit-price fields are required "
                "when self-drive or rental-car routes exist"
            )
        for index, day in enumerate(daily, start=1):
            prefix = f"daily_plans[{index}]"
            driving = day.get("driving") or {}
            energy = day.get("energy") or {}
            day_has_driving = bool(driving.get("route_id") or driving.get("summary") or energy)
            if driving.get("route_id") and driving.get("route_id") not in driving_route_ids:
                errors.append(f"{prefix}.driving.route_id does not match a driving route")
            if day_has_driving:
                if not driving.get("summary"):
                    errors.append(f"{prefix}.driving.summary is required on driving or rental-car days")
                if not driving.get("route_id"):
                    errors.append(f"{prefix}.driving.route_id is required on driving or rental-car days")
                if not energy.get("conclusion"):
                    errors.append(f"{prefix}.energy.conclusion is required on driving or rental-car days")
                if not energy.get("source_ids"):
                    errors.append(f"{prefix}.energy.source_ids is required on driving or rental-car days")
            for sid in energy.get("source_ids") or []:
                if _resolved_provider_id(source_by_id, sid) != "amap":
                    errors.append(f"{prefix}.energy.source_ids must point to Amap sources")
        missing_route_refs = sorted(str(rid) for rid in driving_route_ids - referenced_route_ids)
        if missing_route_refs:
            errors.append("driving routes not referenced by daily plans: " + ", ".join(missing_route_refs))

    required_opt_ids = {
        str(opt.get("id")) for opt in (adapted.get("transport_options") or []) if isinstance(opt, dict) and opt.get("id")
    }
    comparison = adapted.get("cost_comparison") or {}
    option_ids = {item.get("option_id") for item in (comparison.get("options") or []) if isinstance(item, dict)}
    missing_options = required_opt_ids - option_ids
    if missing_options:
        errors.append("cost_comparison.options missing: " + ", ".join(sorted(missing_options)))

    adapted_hotels = [h for h in (adapted.get("hotels") or []) if isinstance(h, dict)]
    if not adapted_hotels:
        errors.append("hotels is required for the hotel overview page")
    if not risks:
        errors.append("risks is required for the final risk appendix")
    if not adapted.get("sources"):
        errors.append("sources is required for the source index")

    source_ids = set(source_by_id)
    source_refs = collect_v2_source_refs(
        {
            "routes": adapted_routes,
            "tickets": adapted.get("tickets"),
            "hotels": adapted_hotels,
            "daily_plans": daily,
        }
    )
    missing_refs = sorted(ref for ref in source_refs if ref not in source_ids)
    if missing_refs:
        errors.append("source references missing from sources: " + ", ".join(missing_refs))

    for src in adapted.get("sources") or []:
        if not isinstance(src, dict):
            continue
        for field in ["id", "provider", "label", "retrieved_at", "details"]:
            if src.get(field) in (None, ""):
                errors.append(f"sources entry missing {field}: {src.get('id', '<unknown>')}")

    for route in adapted_routes:
        r_id = route.get("id", "<unknown>")
        prefix = f"routes[{r_id}]"
        r_mode = route.get("mode")
        if r_mode in ("driving", "rental_car", "transit") and not route.get("id"):
            errors.append(f"{prefix}.id is required")
        if r_mode in ("driving", "rental_car", "transit") and not route.get("source_id"):
            errors.append(f"{prefix}.source_id is required")
        if r_mode in DRIVING_MODES and route.get("source_id"):
            if _resolved_provider_id(source_by_id, route.get("source_id")) != "amap":
                errors.append(f"{prefix}.source_id must point to an Amap source")
        if r_mode in DRIVING_MODES:
            toll_status = route.get("toll_status")
            toll_obj = route.get("toll")
            if toll_status not in TOLL_STATUSES:
                errors.append(f"{prefix}.toll_status must be one of: confirmed_zero, missing_estimate, provided")
            elif toll_status in ("provided", "confirmed_zero") and toll_obj is None:
                errors.append(f"{prefix}.toll_cny is required when toll_status is {toll_status}")
            if toll_obj is not None and toll_status not in ("confirmed_zero", "missing_estimate"):
                try:
                    toll_amt, _cur = parse_money(toll_obj)
                except ValueError:
                    toll_amt = None
                if toll_amt == 0:
                    details = str((source_by_id.get(str(route.get("source_id"))) or {}).get("details") or "").lower()
                    if any(marker in details for marker in ("did not include toll", "missing toll", "未返回", "未包含", "未提供")):
                        errors.append(
                            f"{prefix}.toll_cny=0 conflicts with missing toll source details; "
                            "use toll_status missing_estimate or confirmed_zero"
                        )

    for ticket in adapted.get("tickets") or []:
        if not isinstance(ticket, dict):
            continue
        prefix = f"tickets[{ticket.get('id', '<unknown>')}]"
        if not ticket.get("source_id"):
            errors.append(f"{prefix}.source_id is required")
        elif _resolved_provider_id(source_by_id, ticket.get("source_id")) != "12306":
            errors.append(f"{prefix}.source_id must point to a 12306 source")

    for hotel in adapted_hotels:
        prefix = f"hotels[{hotel.get('id', '<unknown>')}]"
        if not hotel.get("source_id"):
            errors.append(f"{prefix}.source_id is required for the price or booking source")
        poi_sid = hotel.get("poi_source_id")
        if not poi_sid:
            errors.append(f"{prefix}.amap_source_id is required for Amap lodging confirmation")
        elif _resolved_provider_id(source_by_id, poi_sid) != "amap":
            errors.append(f"{prefix}.amap_source_id must point to an Amap source")

    energy_plan_by_route = {
        item.get("route_id"): item
        for item in (adapted.get("energy_plan") or [])
        if isinstance(item, dict)
    }
    for route in driving_routes:
        required_stops = mandatory_energy_stop_count(route, primary_vehicle)
        if required_stops <= 0:
            continue
        route_id = route.get("id")
        plan = energy_plan_by_route.get(route_id)
        if not plan and not has_risk(adapted, RISK_ENERGY_POI_UNAVAILABLE, route_id):
            errors.append(f"energy_plan missing mandatory-stop result for route {route_id}")
            continue
        for stop_index, stop in enumerate((plan or {}).get("stops", []), start=1):
            poi = stop.get("poi") or {}
            if stop.get("status") == "needs_amap_poi_search" and not has_risk(
                adapted, RISK_ENERGY_POI_UNAVAILABLE, route_id
            ):
                errors.append(f"energy_plan[{route_id}].stops[{stop_index}] needs Amap POI or unavailable-data risk")
            if poi and poi.get("source_id") and _resolved_provider_id(source_by_id, poi.get("source_id")) != "amap":
                errors.append(f"energy_plan[{route_id}].stops[{stop_index}].poi.source_id must point to an Amap source")

    for index, note in enumerate(adapted.get("inspiration_notes") or [], start=1):
        if not isinstance(note, dict):
            continue
        if not note.get("source_id"):
            errors.append(f"inspiration_notes[{index}].source_id is required")
        elif note.get("source_id") not in source_ids:
            errors.append(f"inspiration_notes[{index}].source_id is missing from sources")
        for verified_id in note.get("verified_source_ids") or []:
            if verified_id not in source_ids:
                errors.append(f"inspiration_notes[{index}].verified_source_ids contains unknown source: {verified_id}")

    return errors, []


TIMELINE_KINDS = frozenset(
    {"transport", "buffer", "sightseeing", "meal", "lodging", "practical", "free_time"}
)


def _resolve_leg_bc_type(leg: dict[str, Any]) -> str:
    bc = leg.get("border_crossing")
    if isinstance(bc, dict) and bc.get("type"):
        return str(bc["type"]).strip().lower()
    origin = leg.get("origin")
    dest = leg.get("destination")
    if (
        isinstance(origin, dict)
        and isinstance(dest, dict)
        and origin.get("jurisdiction")
        and dest.get("jurisdiction")
    ):
        try:
            return derive_border_crossing(origin, dest)["type"]
        except ValueError:
            pass
    return "none"


def _parse_timeline_item_utc(
    day_date: str,
    day_tz: str,
    item: dict[str, Any],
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
    risks: list[dict[str, Any]],
    *,
    option_id: str | None = None,
    leg_id: str | None = None,
) -> bool:
    for risk in risks:
        if not isinstance(risk, dict):
            continue
        severity = str(risk.get("severity") or "").strip().lower()
        if severity not in {"high", "critical"}:
            continue
        if option_id and risk.get("option_id") and str(risk["option_id"]) != option_id:
            continue
        if leg_id and risk.get("leg_id") and str(risk["leg_id"]) != leg_id:
            continue
        code = str(risk.get("code") or "").lower()
        haystack = f"{code} {risk.get('title', '')} {risk.get('details', '')}".lower()
        if code in RISK_CODES_SELF_TRANSFER or any(
            kw in haystack for kw in ("self_transfer", "self-transfer", "self transfer", "自助中转", "非联程")
        ):
            return True
    return False


def _detect_connected_leg_indices(
    legs: list[dict[str, Any]],
    tickets_by_id: dict[str, dict[str, Any]],
) -> dict[int, int | None]:
    """Return mapping of onward leg index -> connection minutes (or None if unmeasurable) for connected legs."""
    connected: dict[int, int | None] = {}
    for idx in range(1, len(legs)):
        prev_leg = legs[idx - 1]
        curr_leg = legs[idx]
        conn = curr_leg.get("connection")
        has_conn = isinstance(conn, dict)
        prev_role = str(prev_leg.get("role") or "")
        curr_role = str(curr_leg.get("role") or "")
        same_dir_trunk = (
            prev_role in {"outbound", "return"}
            and curr_role == prev_role
            and bool(prev_leg.get("ticket_id"))
            and bool(curr_leg.get("ticket_id"))
        )
        if not has_conn and not same_dir_trunk:
            continue
        conn_min: int | None = None
        prev_tkt = tickets_by_id.get(str(prev_leg.get("ticket_id") or ""))
        curr_tkt = tickets_by_id.get(str(curr_leg.get("ticket_id") or ""))
        if prev_tkt and curr_tkt and prev_tkt.get("arrive_at") and curr_tkt.get("depart_at"):
            try:
                arr_utc = parse_iso_to_utc(str(prev_tkt["arrive_at"]))
                dep_utc = parse_iso_to_utc(str(curr_tkt["depart_at"]))
                wait = utc_minutes_between(arr_utc, dep_utc)
                if -1440 <= wait <= 1440:
                    conn_min = wait
            except ValueError:
                pass
        if conn_min is None and has_conn and conn.get("actual_connection_min") not in (None, ""):
            conn_min = int(conn["actual_connection_min"])
        if has_conn or (conn_min is not None and 0 <= conn_min <= 1440):
            connected[idx] = conn_min
    return connected


def _parse_coords(raw: Any) -> tuple[float, float] | None:
    if isinstance(raw, dict):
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


def _trip_has_elderly_or_children(trip: dict[str, Any], prefs: dict[str, Any]) -> bool:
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
    risks: list[dict[str, Any]],
    *,
    day_index: int,
    option_id: str | None = None,
) -> bool:
    for risk in risks:
        if not isinstance(risk, dict):
            continue
        if risk.get("day_index") not in (None, "") and int(risk["day_index"]) != day_index:
            continue
        if option_id and risk.get("option_id") and str(risk["option_id"]) != option_id:
            continue
        code = str(risk.get("code") or "").strip().lower()
        if code == RISK_EXTREME_DRIVING_FATIGUE:
            return True
        severity = str(risk.get("severity") or "").strip().lower()
        haystack = f"{code} {risk.get('title', '')} {risk.get('details', '')}".lower()
        if severity in {"high", "critical"} and any(
            kw in haystack for kw in ("extreme_driving", "8小时", "480", "极高疲劳", "长途驾驶", "疲劳驾驶")
        ):
            return True
    return False


def _extract_day_driving_info(
    day: dict[str, Any],
    primary_legs_by_id: dict[str, dict[str, Any]],
    routes_by_id: dict[str, dict[str, Any]],
) -> tuple[list[str], list[str], int]:
    """Return (deduped_route_ids, deduped_leg_ids, total_driving_min) for a daily plan."""
    driving = day.get("driving") if isinstance(day.get("driving"), dict) else {}
    leg_ids: list[str] = []
    route_ids: list[str] = []

    for lid in list(day.get("leg_ids") or []) + list(driving.get("leg_ids") or []):
        lid_str = str(lid)
        leg_obj = primary_legs_by_id.get(lid_str)
        if leg_obj and str(leg_obj.get("mode") or "") in ("driving", "rental_car"):
            if lid_str not in leg_ids:
                leg_ids.append(lid_str)

    if driving.get("route_id"):
        rid = str(driving["route_id"])
        if rid not in route_ids:
            route_ids.append(rid)
    for rid in driving.get("route_ids") or []:
        rid_str = str(rid)
        if rid_str and rid_str not in route_ids:
            route_ids.append(rid_str)

    total_min = 0
    counted_routes_from_legs: set[str] = set()
    for lid in leg_ids:
        leg_obj = primary_legs_by_id.get(lid)
        rid = str(leg_obj.get("route_id") or "") if leg_obj else ""
        if rid and rid in routes_by_id:
            dur = routes_by_id[rid].get("duration_min")
            if dur not in (None, ""):
                total_min += int(round(float(dur)))
            counted_routes_from_legs.add(rid)
    for rid in route_ids:
        if rid not in counted_routes_from_legs and rid in routes_by_id:
            dur = routes_by_id[rid].get("duration_min")
            if dur not in (None, ""):
                total_min += int(round(float(dur)))

    return route_ids, leg_ids, total_min


def _source_provider_raw(src: dict[str, Any] | None) -> str:
    if not isinstance(src, dict):
        return ""
    return str(src.get("provider_id") or src.get("provider") or "").strip()


def _source_allowed_for_regions(
    src: dict[str, Any] | None,
    regions: list[str],
    capabilities: tuple[str, ...],
    *,
    jurisdictions: list[str] | None = None,
) -> tuple[bool, str | None]:
    raw_prov = _source_provider_raw(src)
    if not raw_prov:
        return False, "source has empty provider"
    eff_regions = regions or [TRAVEL_REGION_MAINLAND]
    eff_jurs = jurisdictions or [None]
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


def _has_scoped_risk(
    risks: list[dict[str, Any]],
    code: str,
    *,
    option_id: str | None = None,
    vehicle_id: str | None = None,
    leg_id: str | None = None,
    route_id: str | None = None,
    ticket_id: str | None = None,
) -> bool:
    for risk in risks:
        if not isinstance(risk, dict):
            continue
        if risk.get("code") != code:
            continue
        if option_id and risk.get("option_id") and str(risk["option_id"]) != option_id:
            continue
        if vehicle_id and risk.get("vehicle_id") and str(risk["vehicle_id"]) != vehicle_id:
            continue
        if leg_id and risk.get("leg_id") and str(risk["leg_id"]) != leg_id:
            continue
        if route_id and risk.get("route_id") and str(risk["route_id"]) != route_id:
            continue
        if ticket_id and risk.get("ticket_id") and str(risk["ticket_id"]) != ticket_id:
            continue
        return True
    return False


def _source_has_valid_attribution(src: dict[str, Any], provider_id: str) -> bool:
    if "attribution" in src:
        raw_attr = str(src.get("attribution") or "").strip()
        return bool(raw_attr) and provider_attribution_matches(provider_id, raw_attr)
    details = str(src.get("details") or "").strip()
    return bool(details) and provider_attribution_matches(provider_id, details)


def _text_mentions_provider(text_lower: str, target_pid: str) -> bool:
    aliases = provider_aliases(target_pid)
    return any(alias in text_lower for alias in aliases if len(alias) >= 2)


def _attempt_matches_provider(attempt: dict[str, Any], target_pid: str, day_date_str: str) -> bool:
    raw = str(attempt.get("provider_id") or attempt.get("provider") or attempt.get("tool") or attempt.get("source") or "").strip()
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
    risks: list[dict[str, Any]],
    day_date_str: str,
    required_provider_groups: list[tuple[str, ...]],
) -> bool:
    for risk in risks:
        if not isinstance(risk, dict) or risk.get("code") != RISK_WEATHER_WEB_FALLBACK:
            continue
        risk_date = risk.get("date")
        if risk_date and str(risk_date) != day_date_str:
            continue
        text = f"{risk.get('title', '')} {risk.get('details', '')}".lower()
        if all(any(_text_mentions_provider(text, pid) for pid in group) for group in required_provider_groups):
            return True
    return False


def _extract_reference_date(src: dict[str, Any] | None, bundle: dict[str, Any]) -> date | None:
    candidates = [
        (src or {}).get("retrieved_at"),
        bundle.get("generated_at"),
    ]
    for raw in candidates:
        if not raw:
            continue
        text = str(raw).strip()
        if len(text) >= 10:
            try:
                return parse_date(text[:10])
            except ValueError:
                pass
    return None


def _route_travel_regions(route: dict[str, Any], default_regions: list[str]) -> list[str]:
    raw = route.get("travel_regions")
    if isinstance(raw, list) and raw:
        valid = [str(r) for r in raw if r in TRAVEL_REGIONS]
        if valid:
            return valid
    places = [p for p in (route.get("origin"), route.get("destination")) if isinstance(p, dict) and p.get("jurisdiction")]
    if places:
        try:
            return derive_travel_regions(places)
        except ValueError:
            pass
    return default_regions or [TRAVEL_REGION_MAINLAND]


def _validate_place_obj(place: Any, label: str, errors: list[str]) -> dict[str, Any] | None:
    if not isinstance(place, dict):
        errors.append(f"{label} must be a Place object")
        return None
    if not str(place.get("name_zh") or "").strip():
        errors.append(f"{label}.name_zh is required")
    jurisdiction = place.get("jurisdiction")
    valid_jur: str | None = None
    try:
        valid_jur = validate_jurisdiction(jurisdiction)
    except ValueError as exc:
        errors.append(f"{label}: {exc}")
    raw_tz = place.get("timezone")
    if raw_tz in (None, ""):
        if valid_jur and valid_jur != "CN":
            errors.append(f"{label}.timezone is required for non-CN jurisdiction {valid_jur}")
    else:
        try:
            validate_timezone(raw_tz)
        except ValueError as exc:
            errors.append(f"{label}: {exc}")
    return place


def _risk_reflects_not_applicable(risks: list[dict[str, Any]], opt: dict[str, Any]) -> bool:
    opt_id = str(opt.get("id") or "")
    opt_name = str(opt.get("name") or "")
    template = str(opt.get("template") or "")
    for risk in risks:
        if not isinstance(risk, dict):
            continue
        if risk.get("option_id") and str(risk["option_id"]) == opt_id:
            if risk.get("details") or risk.get("title"):
                return True
        code = str(risk.get("code") or "").lower()
        if code in RISK_CODES_NOT_APPLICABLE:
            haystack = f"{risk.get('option_id', '')} {risk.get('title', '')} {risk.get('details', '')}".lower()
            if opt_id.lower() in haystack or (opt_name and opt_name.lower() in haystack) or (template and template.lower() in haystack):
                return True
    return False


def _overnight_legs_count(legs: list[dict[str, Any]], tickets_by_id: dict[str, dict[str, Any]]) -> int:
    nights = 0
    for leg in legs:
        if leg.get("overnight") is True:
            nights += 1
            continue
        tkt = tickets_by_id.get(str(leg.get("ticket_id") or ""))
        if tkt and tkt.get("depart_at") and tkt.get("arrive_at"):
            try:
                dep_date = str(tkt["depart_at"])[:10]
                arr_date = str(tkt["arrive_at"])[:10]
                if len(dep_date) == 10 and len(arr_date) == 10 and arr_date > dep_date:
                    nights += 1
            except Exception:
                pass
    return nights


def _hotel_applies_to_option(hotel: dict[str, Any], option_id: str) -> bool:
    opt_ids = hotel.get("option_ids")
    return not opt_ids or option_id in opt_ids


def _resolve_leg_vehicle_v2(
    leg: dict[str, Any],
    vehicles_by_id: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any] | None, str | None]:
    vid = leg.get("vehicle_id")
    if vid:
        veh = vehicles_by_id.get(str(vid))
        if veh is None:
            return None, f"unknown vehicle_id {vid!r}"
        return veh, None
    desired = "rental" if leg.get("mode") == "rental_car" else "owned"
    matching = [
        v for v in vehicles_by_id.values()
        if str(v.get("ownership") or "owned").strip().lower() == desired
    ]
    if len(matching) == 1:
        return matching[0], None
    if len(vehicles_by_id) == 1:
        return next(iter(vehicles_by_id.values())), None
    return None, "missing vehicle_id"


def _has_verified_date_line_ticket(
    primary_legs: list[dict[str, Any]],
    tickets_by_id: dict[str, dict[str, Any]],
    d_curr: date,
    d_next: date,
    expected_delta: int,
) -> bool:
    """Verify date_line_crossing skip (+2) or repeat (0) against an actual primary-option IDL-crossing ticket."""
    for leg in primary_legs:
        t_id = str(leg.get("ticket_id") or "")
        if not t_id:
            continue
        tkt = tickets_by_id.get(t_id)
        if not isinstance(tkt, dict):
            continue
        raw_dep = str(tkt.get("depart_at") or "").strip()
        raw_arr = str(tkt.get("arrive_at") or "").strip()
        if not raw_dep or not raw_arr:
            continue
        try:
            dep_dt = datetime.fromisoformat(raw_dep.replace("Z", "+00:00"))
            arr_dt = datetime.fromisoformat(raw_arr.replace("Z", "+00:00"))
        except ValueError:
            continue
        dep_off = dep_dt.utcoffset()
        arr_off = arr_dt.utcoffset()
        if dep_off is None or arr_off is None:
            continue
        if dep_dt.date() != d_curr or arr_dt.date() != d_next:
            continue
        if (arr_dt.date() - dep_dt.date()).days != expected_delta:
            continue
        elapsed_hours = (arr_dt.astimezone(ZoneInfo("UTC")) - dep_dt.astimezone(ZoneInfo("UTC"))).total_seconds() / 3600.0
        if not (0.0 < elapsed_hours < 36.0):
            continue
        offset_delta_hours = (arr_off - dep_off).total_seconds() / 3600.0
        if expected_delta == 2 and offset_delta_hours >= 12.0:
            return True
        if expected_delta == 0 and offset_delta_hours <= -12.0:
            return True
    return False


def _infer_hotel_region(
    hotel: dict[str, Any],
    daily_plans: list[dict[str, Any]],
    trip: dict[str, Any],
    trip_regions_clean: list[str],
) -> str | None:
    """Infer hotel Travel Region without blindly defaulting mixed-region hotels to mainland_china."""
    if hotel.get("jurisdiction"):
        try:
            return travel_region_for_jurisdiction(str(hotel["jurisdiction"]))
        except ValueError:
            pass
    raw_tr = str(hotel.get("travel_region") or "").strip()
    if raw_tr in TRAVEL_REGIONS:
        return raw_tr

    h_id = str(hotel.get("id") or "")
    h_sid = str(hotel.get("source_id") or "")
    for day in daily_plans:
        if not isinstance(day, dict):
            continue
        lodging = day.get("lodging")
        if not isinstance(lodging, dict):
            continue
        matched = (h_id and str(lodging.get("hotel_id") or "") == h_id) or (
            h_sid and str(lodging.get("source_id") or "") == h_sid
        )
        if matched:
            bp = day.get("base_place")
            if isinstance(bp, dict) and bp.get("jurisdiction"):
                try:
                    return travel_region_for_jurisdiction(str(bp["jurisdiction"]))
                except ValueError:
                    pass

    city_text = f"{hotel.get('city') or ''} {hotel.get('address') or ''} {hotel.get('name') or ''}".strip().lower()
    places_to_check: list[dict[str, Any]] = []
    for dest in trip.get("destinations") or []:
        if isinstance(dest, dict):
            places_to_check.append(dest)
    for key in ("origin", "return_to"):
        if isinstance(trip.get(key), dict):
            places_to_check.append(trip[key])
    if city_text:
        for place in places_to_check:
            jur = place.get("jurisdiction")
            if not jur:
                continue
            for token in (place.get("name_zh"), place.get("local_name")):
                tok = str(token or "").strip().lower()
                if tok and tok in city_text:
                    try:
                        return travel_region_for_jurisdiction(str(jur))
                    except ValueError:
                        pass

    dest_regions: set[str] = set()
    for dest in trip.get("destinations") or []:
        if isinstance(dest, dict) and dest.get("jurisdiction"):
            try:
                dest_regions.add(travel_region_for_jurisdiction(str(dest["jurisdiction"])))
            except ValueError:
                pass
    if len(dest_regions) == 1:
        return next(iter(dest_regions))
    if len(trip_regions_clean) == 1:
        return trip_regions_clean[0]
    return None


def _validate_v2_bundle(bundle: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    """Validate a canonical trip_bundle.v2 bundle into (errors, structured_warnings)."""
    errors: list[str] = []
    warnings: list[dict[str, Any]] = []

    # 1. Hard-block prohibited v1 legacy fields in v2 bundles
    for violation in find_legacy_fields_in_v2(bundle):
        errors.append(f"trip_bundle.v2 prohibits legacy field: {violation}")

    # 2. Core trip fields, Places, topology, travel_regions, border_crossing
    trip = bundle.get("trip")
    if not isinstance(trip, dict):
        errors.append("trip must be an object")
        trip = {}

    for field in ("title", "origin", "destinations", "start_date", "end_date", "travelers", "rooms"):
        if trip.get(field) in (None, "", []):
            errors.append(f"trip.{field} is required")

    if trip.get("travelers") not in (None, ""):
        try:
            if int(trip["travelers"]) <= 0:
                errors.append("trip.travelers must be positive")
        except (TypeError, ValueError):
            errors.append("trip.travelers must be an integer")

    if trip.get("rooms") not in (None, ""):
        try:
            if int(trip["rooms"]) <= 0:
                errors.append("trip.rooms must be positive")
        except (TypeError, ValueError):
            errors.append("trip.rooms must be an integer")

    if trip.get("currency") not in (None, ""):
        try:
            validate_currency(trip["currency"])
        except ValueError as exc:
            errors.append(f"trip.currency: {exc}")

    origin_place = _validate_place_obj(trip.get("origin"), "trip.origin", errors) if trip.get("origin") is not None else None
    raw_dests = trip.get("destinations")
    dest_places: list[dict[str, Any]] = []
    if isinstance(raw_dests, list):
        for idx, dest in enumerate(raw_dests, start=1):
            p = _validate_place_obj(dest, f"trip.destinations[{idx}]", errors)
            if p is not None:
                dest_places.append(p)
    elif raw_dests is not None:
        errors.append("trip.destinations must be a list of Place objects")

    return_to = trip.get("return_to") if "return_to" in trip else None
    return_place = None
    if "return_to" in trip and return_to is not None:
        return_place = _validate_place_obj(return_to, "trip.return_to", errors)

    is_one_way = "return_to" in trip and trip.get("return_to") is None

    start_date: date | None = None
    end_date: date | None = None
    expected_days: int | None = None
    try:
        start_date = parse_date(str(trip.get("start_date")))
        end_date = parse_date(str(trip.get("end_date")))
        expected_days = (end_date - start_date).days + 1
        if expected_days <= 0:
            errors.append("trip.end_date must be on or after start_date")
    except Exception:
        errors.append("trip.start_date and trip.end_date must be YYYY-MM-DD")

    trip_days = expected_days if expected_days and expected_days > 0 else int(trip.get("days") or len(bundle.get("daily_plans") or []) or 1)

    raw_regions = trip.get("travel_regions")
    if raw_regions is not None:
        if not isinstance(raw_regions, list) or not raw_regions:
            errors.append("trip.travel_regions must be a non-empty list")
        else:
            invalid_regions = [r for r in raw_regions if r not in TRAVEL_REGIONS]
            if invalid_regions:
                errors.append(
                    "trip.travel_regions must only contain mainland_china or overseas; got: "
                    + ", ".join(str(r) for r in invalid_regions)
                )
            elif origin_place and dest_places:
                try:
                    derived = derive_travel_regions([origin_place, *dest_places, *([return_place] if return_place else [])])
                    missing_reg = [r for r in derived if r not in raw_regions]
                    if missing_reg:
                        errors.append("trip.travel_regions missing derived region(s): " + ", ".join(missing_reg))
                except ValueError:
                    pass

    raw_bc = trip.get("border_crossing")
    if isinstance(raw_bc, dict):
        bc_type = raw_bc.get("type")
        if bc_type not in BORDER_CROSSING_TYPES:
            errors.append(f"trip.border_crossing.type is invalid: {bc_type!r}")
    elif raw_bc is not None:
        errors.append("trip.border_crossing must be an object")

    # 3. Fact pools, sources & risks
    sources = bundle.get("sources")
    if not isinstance(sources, list) or not sources:
        errors.append("sources is required for the source index")
        sources = []

    source_by_id: dict[str, dict[str, Any]] = {}
    for src in sources:
        if not isinstance(src, dict):
            errors.append("sources entries must be objects")
            continue
        sid = src.get("id")
        for field in ("id", "provider", "label", "retrieved_at", "details"):
            if src.get(field) in (None, ""):
                errors.append(f"sources entry missing {field}: {sid or '<unknown>'}")
        if sid:
            source_by_id[str(sid)] = src

    risks_raw = bundle.get("risks")
    if not isinstance(risks_raw, list) or not risks_raw:
        errors.append("risks is required for the final risk appendix")
        risks: list[dict[str, Any]] = []
    else:
        risks = [r for r in risks_raw if isinstance(r, dict)]

    source_ids = set(source_by_id)
    source_refs = collect_v2_source_refs({k: v for k, v in bundle.items() if k != "sources"})
    missing_refs = sorted(ref for ref in source_refs if ref not in source_ids)
    if missing_refs:
        errors.append("source references missing from sources: " + ", ".join(missing_refs))

    routes_by_id = {
        str(r["id"]): r for r in (bundle.get("routes") or []) if isinstance(r, dict) and r.get("id")
    }
    tickets_by_id = {
        str(t["id"]): t for t in (bundle.get("tickets") or []) if isinstance(t, dict) and t.get("id")
    }
    vehicles_by_id = {
        str(v["id"]): v for v in (bundle.get("vehicles") or []) if isinstance(v, dict) and v.get("id")
    }
    hotels_list = [h for h in (bundle.get("hotels") or []) if isinstance(h, dict)]
    daily_plans = [d for d in (bundle.get("daily_plans") or []) if isinstance(d, dict)]

    # 4. Structural applicability & topology / template gates
    raw_options = bundle.get("transport_options")
    if not isinstance(raw_options, list) or not raw_options:
        errors.append("transport_options must be a non-empty list")
        transport_options: list[dict[str, Any]] = []
    else:
        transport_options = [o for o in raw_options if isinstance(o, dict)]

    options_by_id: dict[str, dict[str, Any]] = {}
    applicable_options: list[dict[str, Any]] = []
    seen_templates: set[str] = set()
    seen_option_ids: set[str] = set()

    for idx, opt in enumerate(transport_options, start=1):
        opt_id = str(opt.get("id") or "")
        prefix = f"transport_options[{opt_id or idx}]"
        if not opt_id:
            errors.append(f"{prefix}.id is required")
        elif opt_id in seen_option_ids:
            errors.append(f"duplicate transport_options id: {opt_id}")
        else:
            seen_option_ids.add(opt_id)
            options_by_id[opt_id] = opt

        if not str(opt.get("name") or "").strip():
            errors.append(f"{prefix}.name is required")

        template = str(opt.get("template") or "")
        if template not in TRANSPORT_TEMPLATES:
            errors.append(f"{prefix}.template must be one of {', '.join(TRANSPORT_TEMPLATES)}; got {template!r}")
        else:
            seen_templates.add(template)

        applicability = str(opt.get("applicability") or "")
        if applicability not in ("applicable", "not_applicable"):
            errors.append(f"{prefix}.applicability must be 'applicable' or 'not_applicable'; got {applicability!r}")
        elif applicability == "applicable":
            applicable_options.append(opt)
        else:
            if not str(opt.get("not_applicable_reason") or "").strip():
                errors.append(f"{prefix} is not_applicable and requires a non-empty not_applicable_reason")
            if not _risk_reflects_not_applicable(risks, opt):
                errors.append(
                    f"not_applicable option {opt_id!r} must be reflected in risks[] with its exclusion reason"
                )

    if transport_options and not applicable_options:
        errors.append("transport_options must include at least 1 applicable Transport Option")

    prefs = trip.get("preferences") if isinstance(trip.get("preferences"), dict) else {}
    compare_modes_raw = prefs.get("compare_modes")
    compare_modes: list[str] = (
        [str(m).strip() for m in compare_modes_raw if str(m).strip()]
        if isinstance(compare_modes_raw, list)
        else []
    )
    is_explicit_single_mode = len(compare_modes) == 1

    if transport_options and not is_explicit_single_mode and len(seen_templates) < 2:
        errors.append(
            "transport_options must evaluate at least 2 distinct templates unless trip.preferences.compare_modes explicitly specifies a single mode"
        )

    if compare_modes:
        covered_modes = seen_templates | seen_option_ids
        missing_modes = [m for m in compare_modes if m not in covered_modes]
        if missing_modes:
            errors.append(
                "trip.preferences.compare_modes not fully covered by transport_options: "
                + ", ".join(missing_modes)
            )

    daily_plan_option_id = str(bundle.get("daily_plan_option_id") or "")

    trunk_roles = {"outbound", "intercity", "return"}
    for opt in applicable_options:
        opt_id = str(opt.get("id") or "<unknown>")
        template = str(opt.get("template") or "")
        prefix = f"transport_options[{opt_id}]"
        raw_legs = opt.get("legs")
        if not isinstance(raw_legs, list) or not raw_legs:
            errors.append(f"{prefix}.legs must be a non-empty list for an applicable option")
            continue
        legs = [leg for leg in raw_legs if isinstance(leg, dict)]

        seen_leg_ids: set[str] = set()
        for l_idx, leg in enumerate(legs, start=1):
            leg_id = str(leg.get("id") or "")
            lprefix = f"{prefix}.legs[{leg_id or l_idx}]"
            if not leg_id:
                errors.append(f"{lprefix}.id is required")
            elif leg_id in seen_leg_ids:
                errors.append(f"{prefix} has duplicate leg id: {leg_id}")
            else:
                seen_leg_ids.add(leg_id)

            role = str(leg.get("role") or "")
            mode = str(leg.get("mode") or "")
            if role not in LEG_ROLES:
                errors.append(f"{lprefix}.role is invalid: {role!r}")
            if mode not in LEG_MODES:
                errors.append(f"{lprefix}.mode is invalid: {mode!r}")

            r_id = leg.get("route_id")
            t_id = leg.get("ticket_id")
            if not r_id and not t_id:
                errors.append(f"{lprefix} must reference at least route_id or ticket_id")
            if r_id and str(r_id) not in routes_by_id:
                errors.append(f"{lprefix}.route_id {r_id!r} not found in routes[]")
            if t_id and str(t_id) not in tickets_by_id:
                errors.append(f"{lprefix}.ticket_id {t_id!r} not found in tickets[]")

            if mode in ("driving", "rental_car"):
                if not r_id:
                    errors.append(f"{lprefix} with mode={mode!r} requires route_id")
                veh, veh_err = _resolve_leg_vehicle_v2(leg, vehicles_by_id)
                if veh_err:
                    errors.append(f"{lprefix} vehicle reference error: {veh_err}")
                elif veh is not None:
                    actual_ownership = str(veh.get("ownership") or "owned").strip().lower()
                    expected_ownership = "rental" if mode == "rental_car" else "owned"
                    if actual_ownership != expected_ownership:
                        errors.append(
                            f"{lprefix} mode={mode!r} requires vehicle ownership={expected_ownership!r}, "
                            f"got ownership={actual_ownership!r} on vehicle {veh.get('id')!r}"
                        )

        # Topology closure: outbound required; return required unless one-way (return_to is explicitly null)
        if not any(leg.get("role") == "outbound" for leg in legs):
            errors.append(f"{prefix} is missing required outbound leg")
        if not is_one_way and not any(leg.get("role") == "return" for leg in legs):
            errors.append(f"{prefix} is missing required return leg for round-trip/open-jaw trip")

        # Template mode & vehicle signature checks (shared declarative TEMPLATE_MODE_REQUIREMENTS)
        trunk_modes = {str(leg.get("mode") or "") for leg in legs if leg.get("role") in trunk_roles}
        all_modes = {str(leg.get("mode") or "") for leg in legs}
        for req_mode, scope, _blocks_trunk in TEMPLATE_MODE_REQUIREMENTS.get(template, ()):
            mode_pool = trunk_modes if scope == "trunk" else all_modes
            if req_mode not in mode_pool:
                qualifier = "trunk " if scope == "trunk" else ""
                extra = " with an owned vehicle" if template == "self_drive" and req_mode == "driving" else ""
                errors.append(
                    f"{prefix} (template={template}) requires at least one {qualifier}{req_mode} leg{extra}"
                )

        # Multi-day lodging coverage across applicable options (strictly aligned with cost_compare.py)
        if trip_days > 1:
            linked_hotels = [h for h in hotels_list if _hotel_applies_to_option(h, opt_id)]
            linked_nights = sum(int(h.get("nights") or 0) for h in linked_hotels)
            if linked_nights <= 0:
                exempt = bool(opt.get("lodging_not_required_reason") or trip.get("lodging_not_required_reason"))
                if not exempt and _overnight_legs_count(legs, tickets_by_id) >= max(1, trip_days - 1):
                    exempt = True
                if not exempt:
                    errors.append(
                        f"applicable option {opt_id!r} on a {trip_days}-day trip lacks lodging coverage "
                        f"(no linked hotels, insufficient overnight transport legs, and no lodging_not_required_reason)"
                    )

    # 5. cost_comparison consistency
    comparison = bundle.get("cost_comparison")
    if not isinstance(comparison, dict) or not isinstance(comparison.get("options"), list) or not comparison.get("options"):
        errors.append("cost_comparison.options is required")
    else:
        cc_by_id = {
            str(item.get("option_id")): item
            for item in comparison["options"]
            if isinstance(item, dict) and item.get("option_id")
        }
        missing_cc = sorted(seen_option_ids - set(cc_by_id))
        if missing_cc:
            errors.append("cost_comparison.options missing transport options: " + ", ".join(missing_cc))
        rec_id = comparison.get("recommended_option_id")
        if rec_id is not None:
            rec_entry = cc_by_id.get(str(rec_id))
            if rec_entry is None:
                errors.append(f"cost_comparison.recommended_option_id {rec_id!r} not found in cost_comparison.options")
            elif str(rec_entry.get("status") or "") not in ("complete", "estimated"):
                errors.append(
                    f"cost_comparison.recommended_option_id {rec_id!r} cannot recommend option with status "
                    f"{rec_entry.get('status')!r} (never recommend incomplete or not_applicable)"
                )

    # 6. Ticket ISO timestamps & cross-option connection / self-transfer checks
    ticket_times_utc: dict[str, tuple[datetime | None, datetime | None]] = {}
    for t_id, tkt in tickets_by_id.items():
        dep_utc: datetime | None = None
        arr_utc: datetime | None = None
        if tkt.get("depart_at"):
            try:
                dep_utc = parse_iso_to_utc(str(tkt["depart_at"]))
            except ValueError as exc:
                errors.append(f"tickets[{t_id}].depart_at: {exc}")
        if tkt.get("arrive_at"):
            try:
                arr_utc = parse_iso_to_utc(str(tkt["arrive_at"]))
            except ValueError as exc:
                errors.append(f"tickets[{t_id}].arrive_at: {exc}")
        if dep_utc is not None and arr_utc is not None and arr_utc <= dep_utc:
            errors.append(f"tickets[{t_id}].arrive_at must be after depart_at in UTC")
        ticket_times_utc[t_id] = (dep_utc, arr_utc)

        # Multi-segment single-ticket self-transfer checks
        fd = tkt.get("flight_details")
        if isinstance(fd, dict) and fd.get("is_self_transfer") is True:
            segments = fd.get("segments")
            if isinstance(segments, list) and len(segments) >= 2:
                for seg_idx in range(len(segments) - 1):
                    s1, s2 = segments[seg_idx], segments[seg_idx + 1]
                    if isinstance(s1, dict) and isinstance(s2, dict) and s1.get("arrive_at") and s2.get("depart_at"):
                        try:
                            gap = utc_minutes_between(
                                parse_iso_to_utc(str(s1["arrive_at"])),
                                parse_iso_to_utc(str(s2["depart_at"])),
                            )
                        except ValueError:
                            continue
                        if gap < SELF_TRANSFER_HARD_FLOOR_MIN:
                            errors.append(
                                f"tickets[{t_id}] self-transfer segment connection {gap} min breaches "
                                f"{SELF_TRANSFER_HARD_FLOOR_MIN} min hard floor"
                            )
                        elif gap < SELF_TRANSFER_HIGH_RISK_THRESHOLD_MIN and not _has_high_severity_self_transfer_risk(risks):
                            errors.append(
                                f"tickets[{t_id}] self-transfer segment connection {gap} min "
                                f"(< {SELF_TRANSFER_HIGH_RISK_THRESHOLD_MIN} min) requires a high-severity self-transfer risk in risks[]"
                            )

    option_connected_legs: dict[str, dict[int, int | None]] = {}
    for opt in applicable_options:
        opt_id = str(opt.get("id") or "<unknown>")
        legs = [leg for leg in (opt.get("legs") or []) if isinstance(leg, dict)]
        conn_map = _detect_connected_leg_indices(legs, tickets_by_id)
        option_connected_legs[opt_id] = conn_map

        for idx, conn_min in conn_map.items():
            leg = legs[idx]
            leg_id = str(leg.get("id") or f"leg-{idx + 1}")
            conn = leg.get("connection") if isinstance(leg.get("connection"), dict) else {}
            min_conn = conn.get("min_connection_min")
            is_st = conn.get("is_self_transfer") is True

            if conn_min is not None:
                if min_conn not in (None, "") and conn_min < int(min_conn):
                    errors.append(
                        f"transport_options[{opt_id}].legs[{leg_id}] connection {conn_min} min "
                        f"breaches min_connection_min ({int(min_conn)} min)"
                    )
                if is_st:
                    if conn_min < SELF_TRANSFER_HARD_FLOOR_MIN:
                        errors.append(
                            f"transport_options[{opt_id}].legs[{leg_id}] self-transfer connection {conn_min} min "
                            f"breaches {SELF_TRANSFER_HARD_FLOOR_MIN} min hard floor"
                        )
                    elif conn_min < SELF_TRANSFER_HIGH_RISK_THRESHOLD_MIN and not _has_high_severity_self_transfer_risk(
                        risks, option_id=opt_id, leg_id=leg_id
                    ):
                        errors.append(
                            f"transport_options[{opt_id}].legs[{leg_id}] self-transfer connection {conn_min} min "
                            f"(< {SELF_TRANSFER_HIGH_RISK_THRESHOLD_MIN} min) requires a high-severity self-transfer risk in risks[]"
                        )

        # Explicit leg.buffer_min floor check on trunk/ferry/coach/rail/flight/rental_car legs
        opt_rental_by_veh: dict[str, list[str]] = {}
        for l_idx, lg in enumerate(legs):
            if lg.get("mode") == "rental_car":
                lg_id = str(lg.get("id") or f"leg-{l_idx + 1}")
                vid = str(lg.get("vehicle_id") or "__default_rental__")
                opt_rental_by_veh.setdefault(vid, []).append(lg_id)
        opt_first_rental = {lids[0] for lids in opt_rental_by_veh.values() if lids}
        opt_last_rental = {lids[-1] for lids in opt_rental_by_veh.values() if lids}

        for idx, leg in enumerate(legs):
            if leg.get("buffer_min") is None:
                continue
            mode = str(leg.get("mode") or "")
            if mode not in ("flight", "rail", "ferry", "coach", "rental_car"):
                continue
            leg_id = str(leg.get("id") or f"leg-{idx + 1}")
            spec = default_leg_buffer_spec(mode, _resolve_leg_bc_type(leg))
            if mode == "rental_car":
                is_first = leg_id in opt_first_rental
                is_last = leg_id in opt_last_rental
                floor_min = (int(spec["pre_floor_min"]) if is_first else 0) + (
                    int(spec["post_floor_min"]) if is_last else 0
                )
                rec_min = (int(spec["pre_recommended_min"]) if is_first else 0) + (
                    int(spec["post_recommended_min"]) if is_last else 0
                )
            else:
                from_prev = idx in conn_map
                to_next = (idx + 1) in conn_map
                if from_prev and to_next:
                    floor_min, rec_min = 0, 0
                elif from_prev:
                    floor_min, rec_min = int(spec["post_floor_min"]), int(spec["post_recommended_min"])
                elif to_next:
                    floor_min, rec_min = int(spec["pre_floor_min"]), int(spec["pre_recommended_min"])
                else:
                    floor_min = int(spec["pre_floor_min"]) + int(spec["post_floor_min"])
                    rec_min = int(spec["pre_recommended_min"]) + int(spec["post_recommended_min"])
            val = int(leg["buffer_min"])
            if val < floor_min:
                errors.append(
                    f"transport_options[{opt_id}].legs[{leg_id}].buffer_min={val} min breaches "
                    f"{spec['key']} hard floor {floor_min} min"
                )
            elif val < rec_min:
                d_idx_val = int(leg["day_index"]) if leg.get("day_index") not in (None, "") else None
                warnings.append(
                    _make_warning(
                        "buffer_below_recommended",
                        f"方案 {opt_id} 路段 {leg_id}（{spec['key']}）显式 buffer_min={val} 分钟低于推荐值 {rec_min} 分钟。",
                        day_index=d_idx_val,
                        severity="medium",
                    )
                )

    # 7. Primary daily_plans binding, date progression, UTC monotonicity, ticket consistency & buffer floors
    primary_option: dict[str, Any] | None = None
    if not daily_plan_option_id:
        errors.append("daily_plan_option_id is required in trip_bundle.v2")
    elif daily_plan_option_id not in options_by_id:
        errors.append(f"daily_plan_option_id {daily_plan_option_id!r} not found in transport_options[]")
    elif str(options_by_id[daily_plan_option_id].get("applicability") or "") != "applicable":
        errors.append(f"daily_plan_option_id {daily_plan_option_id!r} must reference an applicable Transport Option")
    else:
        primary_option = options_by_id[daily_plan_option_id]

    primary_legs: list[dict[str, Any]] = (
        [leg for leg in (primary_option.get("legs") or []) if isinstance(leg, dict)]
        if primary_option
        else []
    )
    primary_legs_by_id = {str(leg["id"]): leg for leg in primary_legs if leg.get("id")}
    primary_leg_index = {str(leg["id"]): idx for idx, leg in enumerate(primary_legs) if leg.get("id")}
    primary_conn_map = option_connected_legs.get(daily_plan_option_id, {})

    # Identify first and last rental_car leg per rental vehicle for handover pickup/return buffer checks
    rental_legs_by_veh: dict[str, list[str]] = {}
    for leg in primary_legs:
        if leg.get("mode") == "rental_car" and leg.get("id"):
            vk = str(leg.get("vehicle_id") or "__default_rental__")
            rental_legs_by_veh.setdefault(vk, []).append(str(leg["id"]))
    first_rental_leg_ids = {lids[0] for lids in rental_legs_by_veh.values() if lids}
    last_rental_leg_ids = {lids[-1] for lids in rental_legs_by_veh.values() if lids}

    if not daily_plans:
        errors.append("daily_plans must be a non-empty list")

    covered_primary_leg_ids: set[str] = set()
    parsed_day_timelines: list[list[dict[str, Any]]] = []
    parsed_day_dates: list[date | None] = []
    prev_day_last_end_utc: datetime | None = None

    for idx, day in enumerate(daily_plans, start=1):
        prefix = f"daily_plans[{idx}]"
        if day.get("day_index") not in (idx, str(idx)):
            errors.append(f"{prefix}.day_index must be {idx}")
        for field in ("date", "timezone", "weather", "lodging", "timeline", "notes"):
            if day.get(field) in (None, "", []):
                errors.append(f"{prefix}.{field} is required")

        day_date_str = str(day.get("date") or "")
        day_date_obj: date | None = None
        if day_date_str:
            try:
                day_date_obj = parse_date(day_date_str)
            except ValueError:
                errors.append(f"{prefix}.date must be YYYY-MM-DD, got {day_date_str!r}")
        parsed_day_dates.append(day_date_obj)

        if day.get("base_place") is not None:
            _validate_place_obj(day.get("base_place"), f"{prefix}.base_place", errors)
        elif not day.get("location"):
            errors.append(f"{prefix}.base_place is required")

        day_tz: str | None = None
        if day.get("timezone"):
            try:
                day_tz = validate_timezone(day["timezone"])
            except ValueError as exc:
                errors.append(f"{prefix}.timezone: {exc}")

        # Primary leg_ids coverage & membership
        day_leg_ids_raw = day.get("leg_ids")
        if day_leg_ids_raw is not None:
            if not isinstance(day_leg_ids_raw, list):
                errors.append(f"{prefix}.leg_ids must be a list")
            else:
                for lid in day_leg_ids_raw:
                    lid_str = str(lid)
                    if primary_option is not None and lid_str not in primary_legs_by_id:
                        errors.append(
                            f"{prefix}.leg_ids references leg {lid_str!r} not belonging to primary option {daily_plan_option_id!r}"
                        )
                    else:
                        covered_primary_leg_ids.add(lid_str)

        # Parse timeline items in UTC & check intra-day + cross-day monotonicity + ticket consistency
        day_parsed_items: list[dict[str, Any]] = []
        raw_timeline = day.get("timeline")
        if not isinstance(raw_timeline, list) or not raw_timeline:
            errors.append(f"{prefix}.timeline must be a non-empty list")
        else:
            prev_item_start_utc: datetime | None = None
            prev_item_end_utc: datetime | None = None
            for t_idx, item in enumerate(raw_timeline, start=1):
                iprefix = f"{prefix}.timeline[{t_idx}]"
                if not isinstance(item, dict):
                    errors.append(f"{iprefix} must be an object")
                    continue
                for field in ("time", "activity", "source_id"):
                    if item.get(field) in (None, ""):
                        errors.append(f"{iprefix}.{field} is required")
                kind = item.get("kind")
                if kind is not None and str(kind) not in TIMELINE_KINDS:
                    errors.append(f"{iprefix}.kind is invalid: {kind!r}")

                start_utc: datetime | None = None
                end_utc: datetime | None = None
                has_explicit_end = False
                if day_date_obj is not None and day_tz is not None and item.get("time"):
                    try:
                        start_utc, end_utc, has_explicit_end = _parse_timeline_item_utc(
                            day_date_str, day_tz, item
                        )
                    except ValueError as exc:
                        errors.append(f"{iprefix} time/timezone parse error: {exc}")

                if start_utc is not None and end_utc is not None:
                    # Cross-day UTC monotonicity (first item of day vs previous day's last item)
                    if t_idx == 1 and prev_day_last_end_utc is not None and start_utc < prev_day_last_end_utc:
                        errors.append(
                            f"{iprefix} violates cross-day UTC monotonicity "
                            f"(starts {start_utc.isoformat()} before previous day ended {prev_day_last_end_utc.isoformat()})"
                        )
                    # Intra-day UTC monotonicity
                    if prev_item_start_utc is not None and start_utc < prev_item_start_utc:
                        errors.append(
                            f"{iprefix} violates intra-day UTC monotonicity "
                            f"(starts {start_utc.isoformat()} before previous item started {prev_item_start_utc.isoformat()})"
                        )
                    elif prev_item_end_utc is not None and start_utc < prev_item_end_utc:
                        errors.append(
                            f"{iprefix} violates intra-day UTC monotonicity "
                            f"(starts {start_utc.isoformat()} before previous item ended {prev_item_end_utc.isoformat()})"
                        )
                    prev_item_start_utc = start_utc
                    prev_item_end_utc = end_utc

                    # Ticket depart_at / arrive_at consistency for non-buffer transport items
                    item_tkt_id = item.get("ticket_id")
                    if not item_tkt_id and str(kind or "") == "transport" and item.get("leg_id"):
                        linked_leg = primary_legs_by_id.get(str(item["leg_id"]))
                        if linked_leg and linked_leg.get("ticket_id"):
                            item_tkt_id = linked_leg["ticket_id"]
                    if item_tkt_id and str(kind or "") != "buffer":
                        tkt_str = str(item_tkt_id)
                        if tkt_str not in tickets_by_id:
                            errors.append(f"{iprefix}.ticket_id {tkt_str!r} not found in tickets[]")
                        else:
                            t_dep, t_arr = ticket_times_utc.get(tkt_str, (None, None))
                            if has_explicit_end:
                                if t_dep is not None and utc_minutes_between(t_dep, start_utc) != 0:
                                    errors.append(
                                        f"{iprefix} start time ({start_utc.isoformat()}) does not match "
                                        f"tickets[{tkt_str}].depart_at ({t_dep.isoformat()})"
                                    )
                                if t_arr is not None and utc_minutes_between(t_arr, end_utc) != 0:
                                    errors.append(
                                        f"{iprefix} end time ({end_utc.isoformat()}) does not match "
                                        f"tickets[{tkt_str}].arrive_at ({t_arr.isoformat()})"
                                    )
                            else:
                                matches_dep = t_dep is not None and utc_minutes_between(t_dep, start_utc) == 0
                                matches_arr = t_arr is not None and utc_minutes_between(t_arr, start_utc) == 0
                                if t_dep is not None and not matches_dep and not matches_arr:
                                    errors.append(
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
            if prev_item_end_utc is not None:
                prev_day_last_end_utc = prev_item_end_utc
        parsed_day_timelines.append(day_parsed_items)

    # Date chain checks across daily_plans
    if start_date is not None and parsed_day_dates and parsed_day_dates[0] is not None:
        if parsed_day_dates[0] != start_date:
            errors.append(f"daily_plans[1].date ({parsed_day_dates[0]}) must match trip.start_date ({start_date})")
    if end_date is not None and parsed_day_dates and parsed_day_dates[-1] is not None:
        if parsed_day_dates[-1] != end_date:
            errors.append(f"daily_plans[{len(daily_plans)}].date ({parsed_day_dates[-1]}) must match trip.end_date ({end_date})")
    for idx in range(len(daily_plans) - 1):
        d_curr = parsed_day_dates[idx]
        d_next = parsed_day_dates[idx + 1]
        if d_curr is None or d_next is None:
            continue
        delta_days = (d_next - d_curr).days
        next_day = daily_plans[idx + 1]
        if delta_days == 1:
            continue
        if delta_days == 2 and next_day.get("date_gap_reason") == "date_line_crossing":
            if _has_verified_date_line_ticket(primary_legs, tickets_by_id, d_curr, d_next, expected_delta=2):
                continue
        if delta_days == 0 and next_day.get("date_repeat_reason") == "date_line_crossing":
            if _has_verified_date_line_ticket(primary_legs, tickets_by_id, d_curr, d_next, expected_delta=0):
                continue
        errors.append(
            f"daily_plans[{idx + 2}].date ({d_next}) has invalid date progression from "
            f"daily_plans[{idx + 1}].date ({d_curr}) (delta={delta_days} day(s))"
        )

    # Check primary option trunk & driving leg_ids[] coverage
    if primary_option is not None:
        required_primary_legs = [
            str(leg["id"])
            for leg in primary_legs
            if leg.get("id")
            and (
                str(leg.get("role") or "") in trunk_roles
                or str(leg.get("mode") or "") in ("driving", "rental_car")
            )
        ]
        missing_primary_legs = [lid for lid in required_primary_legs if lid not in covered_primary_leg_ids]
        if missing_primary_legs:
            errors.append(
                f"daily_plans[].leg_ids missing primary option {daily_plan_option_id!r} trunk/driving leg(s): "
                + ", ".join(missing_primary_legs)
            )

    # Decomposed hub/border & rental handover buffer checks on primary option daily timelines
    primary_leg_id_by_ticket: dict[str, str] = {
        str(leg["ticket_id"]): str(leg["id"])
        for leg in primary_legs
        if leg.get("ticket_id") and leg.get("id")
    }

    def _resolve_item_leg_id(item: dict[str, Any]) -> str:
        lid_val = str(item.get("leg_id") or "")
        if not lid_val and item.get("ticket_id"):
            lid_val = primary_leg_id_by_ticket.get(str(item["ticket_id"]), "")
        return lid_val

    def _measure_pre_buffer(entries: list[dict[str, Any]], transport_idx: int, leg_id: str) -> tuple[int | None, bool]:
        t_start = entries[transport_idx]["start_utc"]
        if t_start is None:
            return None, False
        buf_indices: list[int] = []
        cursor = transport_idx - 1
        while cursor >= 0:
            cand = entries[cursor]["item"]
            if cand.get("kind") != "buffer":
                break
            cand_lid = _resolve_item_leg_id(cand)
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
            cand_lid = _resolve_item_leg_id(cand)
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
        # Overnight arrival: check start of next day if arrival landed on next day
        if next_day_entries:
            next_bufs: list[int] = []
            c2 = 0
            while c2 < len(next_day_entries):
                cand = next_day_entries[c2]["item"]
                if cand.get("kind") != "buffer":
                    break
                cand_lid = _resolve_item_leg_id(cand)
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

    for d_idx, (day, entries) in enumerate(zip(daily_plans, parsed_day_timelines), start=1):
        day_has_buffer_item = any(e["item"].get("kind") == "buffer" for e in entries)
        day_needs_explicit_buffer = False
        next_entries = parsed_day_timelines[d_idx] if d_idx < len(parsed_day_timelines) else None

        # Also check day.leg_ids in case a flight/cross-border rail leg has no buffer item on the day
        for lid in day.get("leg_ids") or []:
            leg_obj = primary_legs_by_id.get(str(lid))
            if not leg_obj:
                continue
            l_mode = str(leg_obj.get("mode") or "")
            l_bc = _resolve_leg_bc_type(leg_obj)
            if l_mode == "flight" or (l_mode == "rail" and l_bc in ("mainland_hmt", "international")):
                day_needs_explicit_buffer = True

        first_occ_idx: dict[str, int] = {}
        last_occ_idx: dict[str, int] = {}
        for t_idx, entry in enumerate(entries):
            it = entry["item"]
            if it.get("kind") == "buffer":
                continue
            resolved_lid = _resolve_item_leg_id(it)
            if resolved_lid and resolved_lid in primary_legs_by_id:
                first_occ_idx.setdefault(resolved_lid, t_idx)
                last_occ_idx[resolved_lid] = t_idx

        for t_idx, entry in enumerate(entries):
            item = entry["item"]
            if item.get("kind") == "buffer":
                continue
            lid = _resolve_item_leg_id(item)
            if not lid or lid not in primary_legs_by_id:
                continue
            leg = primary_legs_by_id[lid]
            mode = str(leg.get("mode") or "")
            bc_type = _resolve_leg_bc_type(leg)
            spec = default_leg_buffer_spec(mode, bc_type)
            opt_leg_pos = primary_leg_index.get(lid, -1)
            connected_from_prev = opt_leg_pos in primary_conn_map
            connected_to_next = (opt_leg_pos + 1) in primary_conn_map

            if mode in ("flight", "rail", "ferry", "coach"):
                if mode == "flight" or (mode == "rail" and bc_type in ("mainland_hmt", "international")):
                    day_needs_explicit_buffer = True

                if not connected_from_prev and spec["pre_floor_min"] > 0 and t_idx == first_occ_idx.get(lid):
                    pre_min, _has_pre_buf = _measure_pre_buffer(entries, t_idx, lid)
                    if pre_min is None and entry["start_utc"] is not None:
                        pre_min = 0
                    if pre_min is not None:
                        if pre_min < spec["pre_floor_min"]:
                            errors.append(
                                f"daily_plans[{d_idx}] pre-departure buffer for {spec['key']} leg {lid!r} "
                                f"is {pre_min} min, breaching hard floor {spec['pre_floor_min']} min"
                            )
                        elif pre_min < spec["pre_recommended_min"]:
                            warnings.append(
                                _make_warning(
                                    "buffer_below_recommended",
                                    f"第 {d_idx} 天 {spec['key']} 航段/车次 {lid} 出发前缓冲为 {pre_min} 分钟"
                                    f"（推荐 ≥ {spec['pre_recommended_min']} 分钟，硬底线 {spec['pre_floor_min']} 分钟）。",
                                    day_index=d_idx,
                                    severity="medium",
                                )
                            )

                if not connected_to_next and spec["post_floor_min"] > 0 and t_idx == last_occ_idx.get(lid):
                    post_min, _has_post_buf = _measure_post_buffer(entries, t_idx, lid, next_entries)
                    if post_min is None and entry["end_utc"] is not None:
                        post_min = 0
                    if post_min is not None:
                        if post_min < spec["post_floor_min"]:
                            errors.append(
                                f"daily_plans[{d_idx}] post-arrival buffer for {spec['key']} leg {lid!r} "
                                f"is {post_min} min, breaching hard floor {spec['post_floor_min']} min"
                            )
                        elif post_min < spec["post_recommended_min"]:
                            warnings.append(
                                _make_warning(
                                    "buffer_below_recommended",
                                    f"第 {d_idx} 天 {spec['key']} 航段/车次 {lid} 抵达后缓冲为 {post_min} 分钟"
                                    f"（推荐 ≥ {spec['post_recommended_min']} 分钟，硬底线 {spec['post_floor_min']} 分钟）。",
                                    day_index=d_idx,
                                    severity="medium",
                                )
                            )

            elif mode == "rental_car":
                # Check pickup buffer on first rental leg and return buffer on last rental leg
                if lid in first_rental_leg_ids and t_idx == first_occ_idx.get(lid):
                    pick_min, _has_pick = _measure_pre_buffer(entries, t_idx, lid)
                    if pick_min is None and entry["start_utc"] is not None:
                        pick_min = 0
                    if pick_min is not None:
                        if pick_min < spec["pre_floor_min"]:
                            errors.append(
                                f"daily_plans[{d_idx}] rental pickup buffer for leg {lid!r} is {pick_min} min, "
                                f"breaching hard floor {spec['pre_floor_min']} min"
                            )
                        elif pick_min < spec["pre_recommended_min"]:
                            warnings.append(
                                _make_warning(
                                    "buffer_below_recommended",
                                    f"第 {d_idx} 天租车取车缓冲为 {pick_min} 分钟"
                                    f"（推荐 ≥ {spec['pre_recommended_min']} 分钟，硬底线 {spec['pre_floor_min']} 分钟）。",
                                    day_index=d_idx,
                                    severity="medium",
                                )
                            )
                if lid in last_rental_leg_ids and t_idx == last_occ_idx.get(lid):
                    ret_min, _has_ret = _measure_post_buffer(entries, t_idx, lid, next_entries)
                    if ret_min is None and entry["end_utc"] is not None:
                        ret_min = 0
                    if ret_min is not None:
                        if ret_min < spec["post_floor_min"]:
                            errors.append(
                                f"daily_plans[{d_idx}] rental return buffer for leg {lid!r} is {ret_min} min, "
                                f"breaching hard floor {spec['post_floor_min']} min"
                            )
                        elif ret_min < spec["post_recommended_min"]:
                            warnings.append(
                                _make_warning(
                                    "buffer_below_recommended",
                                    f"第 {d_idx} 天租车还车缓冲为 {ret_min} 分钟"
                                    f"（推荐 ≥ {spec['post_recommended_min']} 分钟，硬底线 {spec['post_floor_min']} 分钟）。",
                                    day_index=d_idx,
                                    severity="medium",
                                )
                            )

        if day_needs_explicit_buffer and not day_has_buffer_item:
            warnings.append(
                _make_warning(
                    "missing_buffer_item",
                    f"第 {d_idx} 天包含航班或跨境铁路行程，但时间轴缺少显式 kind='buffer' 缓冲条目。",
                    day_index=d_idx,
                    severity="medium",
                )
            )

    # 8. Hotels integrity, four-state lodging.type, nights reconciliation & red-eye early arrival logistics
    hotels_by_id: dict[str, dict[str, Any]] = {}
    hotel_dates_by_id: dict[str, tuple[date, date]] = {}
    for h_idx, hotel in enumerate(hotels_list, start=1):
        h_id = str(hotel.get("id") or "")
        hprefix = f"hotels[{h_id or h_idx}]"
        if not h_id:
            errors.append(f"{hprefix}.id is required")
        else:
            hotels_by_id[h_id] = hotel
        if not str(hotel.get("name") or "").strip():
            errors.append(f"{hprefix}.name is required")
        if not hotel.get("source_id"):
            errors.append(f"{hprefix}.source_id is required")
        if hotel.get("nightly_rate") is None:
            errors.append(f"{hprefix}.nightly_rate is required")
        else:
            try:
                parse_money(hotel["nightly_rate"])
            except ValueError as exc:
                errors.append(f"{hprefix}.nightly_rate: {exc}")

        ci_raw = hotel.get("check_in")
        co_raw = hotel.get("check_out")
        if not ci_raw or not co_raw:
            errors.append(f"{hprefix}.check_in and check_out are required")
        else:
            try:
                ci_d = parse_date(str(ci_raw))
                co_d = parse_date(str(co_raw))
                span = (co_d - ci_d).days
                if span <= 0:
                    errors.append(f"{hprefix}.check_out ({co_d}) must be after check_in ({ci_d})")
                else:
                    if h_id:
                        hotel_dates_by_id[h_id] = (ci_d, co_d)
                    raw_nights = hotel.get("nights")
                    if raw_nights in (None, ""):
                        errors.append(f"{hprefix}.nights is required")
                    elif int(raw_nights) != span:
                        errors.append(
                            f"{hprefix}.nights ({raw_nights}) does not match check_out - check_in ({span} night(s))"
                        )
            except ValueError:
                errors.append(f"{hprefix}.check_in and check_out must be YYYY-MM-DD")

    hotel_days_count = 0
    redeye_early_arrival_days: set[int] = set()

    def _find_prev_night_arrival_local(prev_day: dict[str, Any], curr_day_date: date, curr_tz: str) -> datetime | None:
        prev_lodging = prev_day.get("lodging") if isinstance(prev_day.get("lodging"), dict) else {}
        cand_ticket_ids: list[str] = []
        if prev_lodging.get("ticket_id"):
            cand_ticket_ids.append(str(prev_lodging["ticket_id"]))
        if prev_lodging.get("leg_id"):
            leg_obj = primary_legs_by_id.get(str(prev_lodging["leg_id"]))
            if leg_obj and leg_obj.get("ticket_id"):
                cand_ticket_ids.append(str(leg_obj["ticket_id"]))
        # Also scan primary option tickets arriving on curr_day_date
        for leg_obj in primary_legs:
            if leg_obj.get("ticket_id"):
                tid = str(leg_obj["ticket_id"])
                if tid not in cand_ticket_ids:
                    cand_ticket_ids.append(tid)
        tz = ZoneInfo(curr_tz)
        for tid in cand_ticket_ids:
            dep_u, arr_u = ticket_times_utc.get(tid, (None, None))
            if arr_u is None:
                continue
            arr_local = arr_u.astimezone(tz)
            if arr_local.date() == curr_day_date:
                if dep_u is None or dep_u.astimezone(tz).date() < curr_day_date:
                    return arr_local
        return None

    for d_idx, (day, d_date, entries) in enumerate(zip(daily_plans, parsed_day_dates, parsed_day_timelines), start=1):
        prefix = f"daily_plans[{d_idx}]"
        lodging = day.get("lodging")
        if not isinstance(lodging, dict):
            errors.append(f"{prefix}.lodging must be an object")
            continue

        l_type = str(lodging.get("type") or "")
        if l_type not in LODGING_TYPES:
            errors.append(
                f"{prefix}.lodging.type must be one of {', '.join(LODGING_TYPES)}; got {l_type!r}"
            )
        elif l_type == "hotel":
            hotel_days_count += 1
            h_id = str(lodging.get("hotel_id") or "")
            if not h_id:
                errors.append(f"{prefix}.lodging.hotel_id is required when lodging.type is 'hotel'")
            elif h_id not in hotels_by_id:
                errors.append(f"{prefix}.lodging.hotel_id {h_id!r} not found in hotels[]")
            elif d_date is not None and h_id in hotel_dates_by_id:
                ci_d, co_d = hotel_dates_by_id[h_id]
                if not (ci_d <= d_date < co_d):
                    errors.append(
                        f"{prefix}.date ({d_date}) falls outside hotel {h_id!r} stay window "
                        f"[{ci_d}, {co_d}) (check_in..check_out)"
                    )
            if not lodging.get("source_id"):
                errors.append(f"{prefix}.lodging.source_id is required when lodging.type is 'hotel'")
        elif l_type == "in_transit":
            leg_ref = lodging.get("leg_id")
            tkt_ref = lodging.get("ticket_id")
            if not leg_ref and not tkt_ref:
                errors.append(f"{prefix}.lodging (in_transit) requires leg_id or ticket_id")
            if leg_ref and primary_option is not None and str(leg_ref) not in primary_legs_by_id:
                errors.append(f"{prefix}.lodging.leg_id {leg_ref!r} not found in primary option legs")
            if tkt_ref and str(tkt_ref) not in tickets_by_id:
                errors.append(f"{prefix}.lodging.ticket_id {tkt_ref!r} not found in tickets[]")
            if not lodging.get("source_id"):
                errors.append(f"{prefix}.lodging.source_id is required when lodging.type is 'in_transit'")
        elif l_type == "return_home":
            leg_ref = lodging.get("leg_id")
            tkt_ref = lodging.get("ticket_id")
            route_ref = lodging.get("route_id")
            if not leg_ref and not tkt_ref and not route_ref:
                errors.append(f"{prefix}.lodging (return_home) requires leg_id, ticket_id, or route_id")
            if leg_ref and primary_option is not None and str(leg_ref) not in primary_legs_by_id:
                errors.append(f"{prefix}.lodging.leg_id {leg_ref!r} not found in primary option legs")
            if tkt_ref and str(tkt_ref) not in tickets_by_id:
                errors.append(f"{prefix}.lodging.ticket_id {tkt_ref!r} not found in tickets[]")
            if route_ref and str(route_ref) not in routes_by_id:
                errors.append(f"{prefix}.lodging.route_id {route_ref!r} not found in routes[]")
        elif l_type == "self_arranged":
            if not str(lodging.get("reason") or "").strip():
                errors.append(f"{prefix}.lodging (self_arranged) requires a non-empty reason")

        # Red-eye early arrival logistics check (< 09:00 landing after previous night in_transit)
        if d_idx >= 2 and d_date is not None and day.get("timezone"):
            prev_day = daily_plans[d_idx - 2]
            prev_lodging = prev_day.get("lodging") if isinstance(prev_day.get("lodging"), dict) else {}
            if prev_lodging.get("type") == "in_transit":
                try:
                    tz_name = validate_timezone(day["timezone"])
                    arr_local = _find_prev_night_arrival_local(prev_day, d_date, tz_name)
                except ValueError:
                    arr_local = None
                if arr_local is not None and (arr_local.hour, arr_local.minute) < (9, 0):
                    redeye_early_arrival_days.add(d_idx)
                    linked_hotel = hotels_by_id.get(str(lodging.get("hotel_id") or "")) if l_type == "hotel" else None
                    has_early_checkin_night = bool(linked_hotel and linked_hotel.get("includes_early_checkin_night") is True)
                    if not has_early_checkin_night:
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
                            warnings.append(
                                _make_warning(
                                    "redeye_early_arrival_logistics",
                                    f"第 {d_idx} 天为红眼航班早间抵达（{arr_local.strftime('%H:%M')}），"
                                    "未预订提前入住夜（includes_early_checkin_night: true）却直接安排早间办理入住。",
                                    day_index=d_idx,
                                    severity="medium",
                                )
                            )
                        elif saw_sightseeing and not has_luggage_or_rest_before_sight:
                            warnings.append(
                                _make_warning(
                                    "redeye_early_arrival_logistics",
                                    f"第 {d_idx} 天为红眼航班早间抵达（{arr_local.strftime('%H:%M')}），"
                                    "进入景点前缺少行李寄存/洗漱休整安排（或未预订提前入住夜）。",
                                    day_index=d_idx,
                                    severity="medium",
                                )
                            )

    # Legal empty hotels[] & hotel nights reconciliation for primary option
    if not hotels_list:
        if hotel_days_count > 0:
            errors.append("hotels[] cannot be empty when daily_plans contains lodging.type='hotel' days")
    elif primary_option is not None:
        primary_hotels = [h for h in hotels_list if _hotel_applies_to_option(h, daily_plan_option_id)]
        if hotel_days_count > 0 or primary_hotels:
            sum_nights = sum(int(h.get("nights") or 0) for h in primary_hotels)
            early_offset = sum(1 for h in primary_hotels if h.get("includes_early_checkin_night") is True)
            expected_nights = hotel_days_count + early_offset
            if sum_nights != expected_nights:
                errors.append(
                    f"primary option {daily_plan_option_id!r} hotel nights reconciliation failed: "
                    f"sum(nights)={sum_nights} != hotel_days({hotel_days_count}) + early_checkin_offset({early_offset})"
                )

    # 9. Domestic pacing & schedule quality guardrails (warnings + extreme driving escalation)
    is_low_fatigue_or_elderly_kids = (
        str(prefs.get("priority") or "").strip().lower() == "low_fatigue"
        or _trip_has_elderly_or_children(trip, prefs)
    )

    for d_idx, (day, d_date, entries) in enumerate(zip(daily_plans, parsed_day_dates, parsed_day_timelines), start=1):
        prefix = f"daily_plans[{d_idx}]"
        lodging = day.get("lodging") if isinstance(day.get("lodging"), dict) else {}
        l_type = str(lodging.get("type") or "")

        day_leg_objs = [
            primary_legs_by_id[str(lid)]
            for lid in (day.get("leg_ids") or [])
            if str(lid) in primary_legs_by_id
        ]
        has_trunk_leg = any(str(lg.get("role") or "") in trunk_roles for lg in day_leg_objs)
        has_intercity_move = any(
            str(lg.get("role") or "") in trunk_roles
            and (
                not isinstance(lg.get("origin"), dict)
                or not isinstance(lg.get("destination"), dict)
                or lg["origin"].get("name_zh") != lg["destination"].get("name_zh")
            )
            for lg in day_leg_objs
        )

        day_drive_rids, day_drive_lids, daily_driving_min = _extract_day_driving_info(
            day, primary_legs_by_id, routes_by_id
        )
        has_day_driving = bool(day_drive_rids or day_drive_lids)

        # 9a. route_backtrack (>=3 sightseeing coords triangle, excluding hotel return; fallback to non-contiguous area repeat)
        sightseeing_items = [
            e["item"]
            for e in entries
            if e["item"].get("kind") == "sightseeing" and e["item"].get("returns_to_hotel") is not True
        ]
        sight_coords: list[tuple[str, tuple[float, float]]] = []
        for s_item in sightseeing_items:
            pt = _parse_coords(s_item.get("coords"))
            if pt is not None:
                sight_coords.append((str(s_item.get("activity") or "景点"), pt))

        backtrack_found = False
        if len(sight_coords) >= 3:
            for i in range(len(sight_coords) - 2):
                name_a, pt_a = sight_coords[i]
                name_b, pt_b = sight_coords[i + 1]
                name_c, pt_c = sight_coords[i + 2]
                d_ab = _haversine_km(pt_a, pt_b)
                d_bc = _haversine_km(pt_b, pt_c)
                d_ac = _haversine_km(pt_a, pt_c)
                if d_ab > 5.0 and d_bc > 5.0 and d_ac < 0.4 * (d_ab + d_bc):
                    warnings.append(
                        _make_warning(
                            "route_backtrack",
                            f"第 {d_idx} 天景点路线存在明显折返：{name_a} -> {name_b}（{d_ab:.1f} km）-> "
                            f"{name_c}（{d_bc:.1f} km），起终点直线仅 {d_ac:.1f} km。",
                            day_index=d_idx,
                            severity="medium",
                        )
                    )
                    backtrack_found = True
                    break
        if not backtrack_found and len(sight_coords) < 3:
            areas: list[str] = []
            for s_item in sightseeing_items:
                area = str(s_item.get("area") or "").strip()
                if area and (not areas or areas[-1] != area):
                    areas.append(area)
            seen_areas: set[str] = set()
            for area in areas:
                if area in seen_areas:
                    warnings.append(
                        _make_warning(
                            "route_backtrack",
                            f"第 {d_idx} 天景点片区出现非连续重复折返（片区：{area}，序列：{' -> '.join(areas)}）。",
                            day_index=d_idx,
                            severity="medium",
                        )
                    )
                    break
                seen_areas.add(area)

        # 9b. lodging_zone_mismatch (> 25 km city / > 40 km rural loop self-drive on non-intercity hotel days)
        if l_type == "hotel" and not has_intercity_move:
            linked_hotel = hotels_by_id.get(str(lodging.get("hotel_id") or ""))
            hotel_pt = _parse_coords(lodging.get("coords")) or (
                _parse_coords(linked_hotel.get("coords")) if linked_hotel else None
            )
            if hotel_pt is not None:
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
                if last_act_pt is not None:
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
                        warnings.append(
                            _make_warning(
                                "lodging_zone_mismatch",
                                f"第 {d_idx} 天末项景点/晚餐「{last_act_name}」距住宿酒店直线约 {dist_km:.1f} km"
                                f"（超出 {'乡村环线 40' if is_rural_loop else '25'} km 阈值）。",
                                day_index=d_idx,
                                severity="medium",
                            )
                        )

        # 9c. high_sightseeing_density (red-eye > 1, transit/move >=120m drive > 2, low_fatigue/elderly/kids > 3, full > 4)
        sight_count = len(sightseeing_items)
        is_redeye_arrival = d_idx in redeye_early_arrival_days or (day.get("is_redeye_arrival") is True)
        if is_redeye_arrival:
            sight_cap = 1
            cap_label = "红眼落地日"
        elif has_trunk_leg or daily_driving_min >= 120 or l_type in ("in_transit", "return_home"):
            sight_cap = 2
            cap_label = "移动/抵达/返程日"
        elif is_low_fatigue_or_elderly_kids:
            sight_cap = 3
            cap_label = "低疲劳/老幼同行完整日"
        else:
            sight_cap = 4
            cap_label = "完整日"
        if sight_count > sight_cap:
            warnings.append(
                _make_warning(
                    "high_sightseeing_density",
                    f"第 {d_idx} 天（{cap_label}）安排 {sight_count} 个景点，超出建议上限 {sight_cap} 个。",
                    day_index=d_idx,
                    severity="medium",
                )
            )

        # 9d. high_driving_fatigue (> 360 min) & extreme_driving_fatigue (> 480 min; error if missing risk)
        if daily_driving_min > 480:
            warnings.append(
                _make_warning(
                    "extreme_driving_fatigue",
                    f"第 {d_idx} 天累计自驾 {daily_driving_min} 分钟（> 480 分钟 / 8 小时），存在极高驾驶疲劳风险。",
                    day_index=d_idx,
                    severity="high",
                )
            )
            if not _has_extreme_driving_risk(risks, day_index=d_idx, option_id=daily_plan_option_id or None):
                errors.append(
                    f"{prefix} driving duration {daily_driving_min} min (> 480 min) triggers extreme_driving_fatigue "
                    "and requires a corresponding risk entry in risks[]"
                )
        elif daily_driving_min > 360:
            warnings.append(
                _make_warning(
                    "high_driving_fatigue",
                    f"第 {d_idx} 天累计自驾 {daily_driving_min} 分钟（> 360 分钟 / 6 小时），驾驶疲劳度偏高。",
                    day_index=d_idx,
                    severity="medium",
                )
            )

        # 9e. short_overnight_rest (< 9h gap OR prev > 23:00 and curr < 08:00, excluding prev night in_transit)
        if d_idx >= 2:
            prev_day = daily_plans[d_idx - 2]
            prev_lodging = prev_day.get("lodging") if isinstance(prev_day.get("lodging"), dict) else {}
            if prev_lodging.get("type") != "in_transit":
                prev_entries = parsed_day_timelines[d_idx - 2]
                prev_end_u = next((e["end_utc"] for e in reversed(prev_entries) if e["end_utc"] is not None), None)
                curr_start_u = next((e["start_utc"] for e in entries if e["start_utc"] is not None), None)
                if prev_end_u is not None and curr_start_u is not None:
                    rest_min = utc_minutes_between(prev_end_u, curr_start_u)
                    late_and_early = False
                    prev_d_date = parsed_day_dates[d_idx - 2]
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
                        warnings.append(
                            _make_warning(
                                "short_overnight_rest",
                                f"第 {d_idx - 1} 天结束至第 {d_idx} 天开工间隔仅 {rest_min / 60.0:.1f} 小时"
                                "（不足 9 小时或超过 23:00 结束且次日早于 08:00 出发）。",
                                day_index=d_idx,
                                severity="medium",
                            )
                        )

        # 9f. food_recommendations integrity & food_count_out_of_range
        food_items_raw = day.get("food_recommendations")
        if food_items_raw is not None and not isinstance(food_items_raw, list):
            errors.append(f"{prefix}.food_recommendations must be a list")
            food_items: list[Any] = []
        else:
            food_items = list(food_items_raw or [])

        for f_idx, f_item in enumerate(food_items, start=1):
            fprefix = f"{prefix}.food_recommendations[{f_idx}]"
            if not isinstance(f_item, dict):
                errors.append(f"{fprefix} must be an object")
                continue
            for req_f in ("name", "category", "area_or_address", "reason", "source_id"):
                if f_item.get(req_f) in (None, ""):
                    errors.append(f"{fprefix}.{req_f} is required")

        food_count = len(food_items)
        # Compute ground active window to distinguish half-days (< 6h ground activity)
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
            warnings.append(
                _make_warning(
                    "food_count_out_of_range",
                    f"第 {d_idx} 天（{food_label}）推荐餐饮 {food_count} 家，超出建议区间 {food_min}-{food_max} 家。",
                    day_index=d_idx,
                    severity="medium",
                )
            )

    # 10. Vehicle specs / rental_vehicle_assumed across applicable options & primary-option-only energy POI checks
    trip_regions_clean = [
        str(r) for r in (trip.get("travel_regions") or []) if r in TRAVEL_REGIONS
    ] or [TRAVEL_REGION_MAINLAND]

    checked_vehicle_pairs: set[tuple[str, str]] = set()
    for opt in applicable_options:
        opt_id = str(opt.get("id") or "<unknown>")
        for leg in opt.get("legs") or []:
            if not isinstance(leg, dict) or leg.get("mode") not in ("driving", "rental_car"):
                continue
            veh, veh_err = _resolve_leg_vehicle_v2(leg, vehicles_by_id)
            if veh_err or veh is None:
                continue
            vid = str(veh.get("id") or "<unknown>")
            pair = (opt_id, vid)
            if pair in checked_vehicle_pairs:
                continue
            checked_vehicle_pairs.add(pair)
            try:
                resolved = resolve_vehicle_specs(veh)
            except ValueError as exc:
                errors.append(f"vehicles[{vid}]: {exc}")
                continue
            if resolved["ownership"] == "owned" and resolved["missing_physical_fields"]:
                errors.append(
                    f"owned vehicle {vid!r} used by option {opt_id!r} is missing required physical fields: "
                    + ", ".join(resolved["missing_physical_fields"])
                )
            elif resolved["ownership"] == "rental":
                effective_spec_source = str(resolved.get("spec_source") or veh.get("spec_source") or "explicit")
                raw_spec_source = str(veh.get("spec_source") or "")
                uses_default = effective_spec_source in ("conservative_default", "partial_default") or raw_spec_source in (
                    "conservative_default",
                    "partial_default",
                )
                if uses_default and not _has_scoped_risk(
                    risks,
                    RISK_RENTAL_VEHICLE_ASSUMED,
                    option_id=opt_id,
                    vehicle_id=vid,
                ):
                    errors.append(
                        f"rental vehicle {vid!r} (option {opt_id!r}) uses {effective_spec_source} physical defaults "
                        "and requires a 'rental_vehicle_assumed' risk entry in risks[]"
                    )

    # Primary-option-only daily_plans[].driving & daily_plans[].energy validation
    primary_driving_legs = [
        leg for leg in primary_legs if str(leg.get("mode") or "") in ("driving", "rental_car")
    ]
    primary_driving_route_ids = {
        str(leg["route_id"]) for leg in primary_driving_legs if leg.get("route_id")
    }
    primary_driving_leg_ids = {
        str(leg["id"]) for leg in primary_driving_legs if leg.get("id")
    }
    referenced_primary_driving_routes: set[str] = set()

    for d_idx, day in enumerate(daily_plans, start=1):
        prefix = f"daily_plans[{d_idx}]"
        driving = day.get("driving") if isinstance(day.get("driving"), dict) else {}
        energy = day.get("energy") if isinstance(day.get("energy"), dict) else {}
        if day.get("driving") is not None and not isinstance(day.get("driving"), dict):
            errors.append(f"{prefix}.driving must be an object")
        if day.get("energy") is not None and not isinstance(day.get("energy"), dict):
            errors.append(f"{prefix}.energy must be an object")

        day_driving_rids: list[str] = []
        if driving.get("route_id"):
            day_driving_rids.append(str(driving["route_id"]))
        for rid in driving.get("route_ids") or []:
            rid_str = str(rid)
            if rid_str and rid_str not in day_driving_rids:
                day_driving_rids.append(rid_str)

        day_driving_lids_in_driving = [str(lid) for lid in (driving.get("leg_ids") or []) if lid]
        day_primary_drive_lids = [
            str(lid) for lid in (day.get("leg_ids") or []) if str(lid) in primary_driving_leg_ids
        ]

        for rid in day_driving_rids:
            if rid not in routes_by_id:
                errors.append(f"{prefix}.driving references unknown route_id {rid!r}")
            elif str(routes_by_id[rid].get("mode") or "") not in ("driving", "rental_car"):
                errors.append(f"{prefix}.driving route {rid!r} is not a driving/rental_car route")
            elif primary_option is not None and rid not in primary_driving_route_ids:
                errors.append(
                    f"{prefix}.driving route {rid!r} does not belong to primary option {daily_plan_option_id!r}"
                )
            else:
                referenced_primary_driving_routes.add(rid)

        for lid in day_driving_lids_in_driving:
            if primary_option is not None and lid not in primary_driving_leg_ids:
                errors.append(
                    f"{prefix}.driving.leg_ids references {lid!r} which is not a driving leg of primary option {daily_plan_option_id!r}"
                )

        day_has_driving = bool(day_driving_rids or driving.get("summary") or day_driving_lids_in_driving or day_primary_drive_lids or energy)
        if day_has_driving:
            if not str(driving.get("summary") or "").strip():
                errors.append(f"{prefix}.driving.summary is required on primary driving days")
            if not day_driving_rids:
                errors.append(f"{prefix}.driving.route_id or driving.route_ids[] is required on primary driving days")
            if not str(energy.get("conclusion") or "").strip():
                errors.append(f"{prefix}.energy.conclusion is required on primary driving days")
            energy_sids = energy.get("source_ids")
            if not isinstance(energy_sids, list) or not energy_sids:
                errors.append(f"{prefix}.energy.source_ids is required on primary driving days")
            else:
                day_route_regions: set[str] = set()
                for rid in day_driving_rids:
                    if rid in routes_by_id:
                        day_route_regions.update(_route_travel_regions(routes_by_id[rid], trip_regions_clean))
                eff_regions = [r for r in TRAVEL_REGIONS if r in day_route_regions] or trip_regions_clean
                for sid in energy_sids:
                    src = source_by_id.get(str(sid))
                    if src is not None:
                        ok, reason = _source_allowed_for_regions(
                            src, eff_regions, ("maps_routing", "poi", "ev_charging")
                        )
                        if not ok:
                            errors.append(f"{prefix}.energy.source_ids[{sid}]: {reason}")

    if primary_driving_route_ids:
        missing_primary_drive_routes = sorted(primary_driving_route_ids - referenced_primary_driving_routes)
        if missing_primary_drive_routes:
            errors.append(
                f"primary option {daily_plan_option_id!r} driving route(s) not referenced by daily_plans[].driving: "
                + ", ".join(missing_primary_drive_routes)
            )

    # Primary-option-only cumulative mandatory energy stop & tiered ICE vs EV POI degradation
    if primary_option is not None and primary_driving_legs:
        try:
            computed_energy = plan_energy_v2(bundle, all_options=False)
        except ValueError as exc:
            errors.append(f"primary option {daily_plan_option_id!r} energy planning failed: {exc}")
            computed_energy = None

        if computed_energy is not None:
            for opt_plan in computed_energy.get("options") or []:
                for veh_plan in opt_plan.get("vehicles") or []:
                    vid = str(veh_plan.get("vehicle_id") or "")
                    energy_bucket = str(veh_plan.get("energy_bucket") or "gasoline")
                    for leg_entry in veh_plan.get("legs") or []:
                        rid = str(leg_entry.get("route_id") or "")
                        lid = str(leg_entry.get("leg_id") or "")
                        d_idx = leg_entry.get("day_index")
                        route_obj = routes_by_id.get(rid) or {}
                        r_regions = _route_travel_regions(route_obj, trip_regions_clean)
                        degraded_emitted_for_leg = False

                        for stop in leg_entry.get("stops") or []:
                            stop_idx = stop.get("stop_index", 1)
                            poi = stop.get("poi")
                            if isinstance(poi, dict):
                                poi_sid = poi.get("source_id")
                                if not poi_sid:
                                    errors.append(
                                        f"energy_pois stop {stop_idx} for primary leg {lid!r} (route {rid!r}) is missing source_id"
                                    )
                                elif str(poi_sid) in source_by_id:
                                    req_caps = ("ev_charging",) if energy_bucket == "ev" else ("poi", "maps_routing")
                                    ok, reason = _source_allowed_for_regions(
                                        source_by_id[str(poi_sid)], r_regions, req_caps
                                    )
                                    if not ok:
                                        errors.append(
                                            f"energy POI source {poi_sid!r} for primary leg {lid!r}: {reason}"
                                        )
                            else:
                                # Mandatory stop without matched POI -> tiered ICE vs EV degradation
                                if energy_bucket == "ev":
                                    if not _has_scoped_risk(
                                        risks,
                                        RISK_EV_CHARGING_POI_UNAVAILABLE,
                                        option_id=daily_plan_option_id,
                                        vehicle_id=vid,
                                        leg_id=lid,
                                        route_id=rid,
                                    ):
                                        errors.append(
                                            f"primary option {daily_plan_option_id!r} EV leg {lid!r} (route {rid!r}) "
                                            f"requires mandatory charging stop #{stop_idx} POI or "
                                            f"'{RISK_EV_CHARGING_POI_UNAVAILABLE}' risk in risks[]"
                                        )
                                    elif not degraded_emitted_for_leg:
                                        warnings.append(
                                            _make_warning(
                                                "ev_charging_poi_degraded",
                                                f"主推方案纯电路段 {rid}（leg {lid}）必停充电桩 POI 缺失，"
                                                f"已按高危风险 {RISK_EV_CHARGING_POI_UNAVAILABLE} 降级留痕，出发前须核对快充接口与支付 App。",
                                                day_index=d_idx,
                                                severity="high",
                                            )
                                        )
                                        degraded_emitted_for_leg = True
                                else:
                                    if not _has_scoped_risk(
                                        risks,
                                        RISK_ENERGY_POI_UNAVAILABLE,
                                        option_id=daily_plan_option_id,
                                        vehicle_id=vid,
                                        leg_id=lid,
                                        route_id=rid,
                                    ):
                                        errors.append(
                                            f"primary option {daily_plan_option_id!r} leg {lid!r} (route {rid!r}) "
                                            f"requires mandatory fuel stop #{stop_idx} POI or "
                                            f"'{RISK_ENERGY_POI_UNAVAILABLE}' risk in risks[]"
                                        )
                                    elif not degraded_emitted_for_leg:
                                        warnings.append(
                                            _make_warning(
                                                "energy_poi_degraded",
                                                f"主推方案自驾路段 {rid}（leg {lid}）必停加油站 POI 缺失，"
                                                f"已按 {RISK_ENERGY_POI_UNAVAILABLE} 风险降级留痕。",
                                                day_index=d_idx,
                                                severity="medium",
                                            )
                                        )
                                        degraded_emitted_for_leg = True

    # 11. Declarative PROVIDER_REGISTRY governance: blacklist, attributions, fact-pool capabilities, weather & fare rules
    # 11a. Hard-block blacklisted providers across all sources[] and emit missing_attribution warnings
    for src in sources:
        if not isinstance(src, dict):
            continue
        sid = str(src.get("id") or "<unknown>")
        checks_to_run = [
            ("provider_id", src.get("provider_id")),
            ("provider", src.get("provider")),
            ("url", src.get("url")),
        ]
        blacklisted_hit = False
        for field_name, raw_val in checks_to_run:
            if not raw_val:
                continue
            res = resolve_provider(str(raw_val))
            if res["status"] == "blacklisted":
                errors.append(
                    f"sources[{sid}].{field_name} uses blacklisted provider {res['provider_id']!r}: {res['reason']}"
                )
                blacklisted_hit = True
                break
        if blacklisted_hit:
            continue

        resolved = resolve_provider(_source_provider_raw(src))
        if resolved["status"] == "allowed" and resolved.get("attribution_required"):
            req_attr = str(resolved["attribution_required"])
            if not _source_has_valid_attribution(src, str(resolved["provider_id"])):
                warnings.append(
                    _make_warning(
                        "missing_attribution",
                        f"来源 {sid}（{resolved['provider_id']}）缺少法定署名：{req_attr}",
                        day_index=None,
                        severity="medium",
                    )
                )

    # 11b. Routes provider & toll_status governance
    for route in bundle.get("routes") or []:
        if not isinstance(route, dict):
            continue
        r_id = str(route.get("id") or "<unknown>")
        rprefix = f"routes[{r_id}]"
        r_mode = str(route.get("mode") or "")
        if not route.get("id"):
            errors.append(f"{rprefix}.id is required")
        r_sid = route.get("source_id")
        if not r_sid:
            errors.append(f"{rprefix}.source_id is required")
        r_regions = _route_travel_regions(route, trip_regions_clean)
        r_jurs: list[str] = []
        for p in (route.get("origin"), route.get("destination")):
            if isinstance(p, dict) and p.get("jurisdiction"):
                try:
                    j = validate_jurisdiction(p["jurisdiction"])
                    if j not in r_jurs:
                        r_jurs.append(j)
                except ValueError:
                    pass
        for j_extra in route.get("transit_jurisdictions") or []:
            try:
                j = validate_jurisdiction(j_extra)
                if j not in r_jurs:
                    r_jurs.append(j)
            except ValueError:
                pass

        if r_mode in ("driving", "rental_car"):
            if r_sid and str(r_sid) in source_by_id:
                ok, reason = _source_allowed_for_regions(
                    source_by_id[str(r_sid)],
                    r_regions,
                    ("maps_routing",),
                    jurisdictions=r_jurs or None,
                )
                if not ok:
                    errors.append(f"{rprefix}.source_id ({r_sid}): {reason}")

            toll_status = str(route.get("toll_status") or "")
            if toll_status not in TOLL_STATUSES_V2:
                errors.append(
                    f"{rprefix}.toll_status must be one of: confirmed_zero, missing_estimate, pass_covered, provided"
                )
            elif toll_status == "provided":
                if route.get("toll") is None:
                    errors.append(f"{rprefix}.toll is required when toll_status is provided")
                else:
                    try:
                        t_amt, _t_cur = parse_money(route["toll"])
                        if t_amt == 0:
                            s_details = str(source_by_id.get(str(r_sid), {}).get("details") or "").lower()
                            if any(
                                m in s_details
                                for m in ("did not include toll", "missing toll", "未返回", "未包含", "未提供")
                            ):
                                errors.append(
                                    f"{rprefix}.toll=0 conflicts with missing-toll source details; "
                                    "use toll_status='missing_estimate' or 'confirmed_zero'"
                                )
                    except ValueError as exc:
                        errors.append(f"{rprefix}.toll: {exc}")
            elif toll_status == "confirmed_zero" and route.get("toll") is not None:
                try:
                    t_amt, _t_cur = parse_money(route["toll"])
                    if t_amt != 0:
                        errors.append(f"{rprefix}.toll must be 0 when toll_status is confirmed_zero")
                except ValueError as exc:
                    errors.append(f"{rprefix}.toll: {exc}")
            elif toll_status == "pass_covered" and not route.get("pass_id"):
                errors.append(f"{rprefix}.pass_id is required when toll_status is pass_covered")

    # 11c. Tickets provider governance & flight unverified refund_change_policy warning
    primary_ticket_to_day: dict[str, int] = {}
    for leg in primary_legs:
        if leg.get("ticket_id") and leg.get("day_index") not in (None, ""):
            primary_ticket_to_day.setdefault(str(leg["ticket_id"]), int(leg["day_index"]))

    for t_id, tkt in tickets_by_id.items():
        tprefix = f"tickets[{t_id}]"
        if tkt.get("provider"):
            p_res = resolve_provider(str(tkt["provider"]))
            if p_res["status"] == "blacklisted":
                errors.append(
                    f"{tprefix}.provider uses blacklisted provider {p_res['provider_id']!r}: {p_res['reason']}"
                )
        t_sid = tkt.get("source_id")
        if not t_sid:
            errors.append(f"{tprefix}.source_id is required")
        else:
            t_places = [
                p for p in (tkt.get("origin_hub"), tkt.get("destination_hub"))
                if isinstance(p, dict) and p.get("jurisdiction")
            ]
            try:
                t_regions = derive_travel_regions(t_places) if t_places else trip_regions_clean
            except ValueError:
                t_regions = trip_regions_clean
            t_type = str(tkt.get("transport_type") or "").strip().lower()
            if str(t_sid) in source_by_id:
                src = source_by_id[str(t_sid)]
                if t_type == "flight":
                    ok, reason = _source_allowed_for_regions(src, t_regions, ("flights",))
                    if not ok:
                        errors.append(f"{tprefix} (flight).source_id ({t_sid}): {reason}")
                elif t_type == "rail":
                    ok, reason = _source_allowed_for_regions(src, t_regions, ("rail",))
                    if not ok:
                        errors.append(f"{tprefix} (rail).source_id ({t_sid}): {reason}")
                elif t_type in ("ferry", "coach", "transit_pass"):
                    ok, reason = _source_allowed_for_regions(src, t_regions, ("transit", "rail", "reference"))
                    if not ok:
                        errors.append(f"{tprefix} ({t_type}).source_id ({t_sid}): {reason}")

        if str(tkt.get("transport_type") or "").strip().lower() == "flight":
            fd = tkt.get("flight_details") if isinstance(tkt.get("flight_details"), dict) else {}
            rcp = fd.get("refund_change_policy") if isinstance(fd.get("refund_change_policy"), dict) else {}
            if str(rcp.get("status") or "").strip().lower() == "unverified":
                if not _has_scoped_risk(risks, RISK_UNVERIFIED_FARE_RULES, ticket_id=t_id):
                    warnings.append(
                        _make_warning(
                            RISK_UNVERIFIED_FARE_RULES,
                            f"航班 {t_id} 退改签规则状态为 unverified，且 risks[] 缺少 {RISK_UNVERIFIED_FARE_RULES} 风险提示。",
                            day_index=primary_ticket_to_day.get(t_id),
                            severity="medium",
                        )
                    )

    # 11d. Hotels & food POI source governance
    for hotel in hotels_list:
        h_id = str(hotel.get("id") or "<unknown>")
        hprefix = f"hotels[{h_id}]"
        h_region = _infer_hotel_region(hotel, daily_plans, trip, trip_regions_clean)
        poi_sid = hotel.get("poi_source_id")
        if h_region == TRAVEL_REGION_MAINLAND:
            if not poi_sid:
                errors.append(f"{hprefix}.poi_source_id is required for Mainland China lodging POI confirmation")
            elif str(poi_sid) in source_by_id:
                ok, reason = _source_allowed_for_regions(source_by_id[str(poi_sid)], [TRAVEL_REGION_MAINLAND], ("poi",))
                if not ok:
                    errors.append(f"{hprefix}.poi_source_id ({poi_sid}): {reason}")
        elif poi_sid and str(poi_sid) in source_by_id:
            target_regions = [h_region] if h_region else trip_regions_clean
            ok, reason = _source_allowed_for_regions(source_by_id[str(poi_sid)], target_regions, ("poi",))
            if not ok:
                errors.append(f"{hprefix}.poi_source_id ({poi_sid}): {reason}")

    # 11e. Daily weather provider, forecast_date, historical_climate & generalized Mainland 1-4d / 5-16d degradation trail
    weather_attempts = [item for item in (bundle.get("weather_attempts") or []) if isinstance(item, dict)]

    for d_idx, (day, d_date) in enumerate(zip(daily_plans, parsed_day_dates), start=1):
        prefix = f"daily_plans[{d_idx}]"
        day_region = trip_regions_clean[0]
        bp = day.get("base_place")
        if isinstance(bp, dict) and bp.get("jurisdiction"):
            try:
                day_region = travel_region_for_jurisdiction(str(bp["jurisdiction"]))
            except ValueError:
                pass

        # Validate food_recommendations[].poi_source_id
        for f_idx, f_item in enumerate(day.get("food_recommendations") or [], start=1):
            if not isinstance(f_item, dict):
                continue
            f_poi = f_item.get("poi_source_id")
            if f_poi and str(f_poi) in source_by_id:
                ok, reason = _source_allowed_for_regions(source_by_id[str(f_poi)], [day_region], ("poi",))
                if not ok:
                    errors.append(f"{prefix}.food_recommendations[{f_idx}].poi_source_id ({f_poi}): {reason}")

        weather = day.get("weather")
        if not isinstance(weather, dict):
            errors.append(f"{prefix}.weather must be an object")
            continue
        if not str(weather.get("summary") or "").strip():
            errors.append(f"{prefix}.weather.summary is required")
        forecast_date = weather.get("forecast_date")
        if not forecast_date:
            errors.append(f"{prefix}.weather.forecast_date is required")
        elif str(forecast_date) != str(day.get("date")):
            errors.append(f"{prefix}.weather.forecast_date ({forecast_date}) must match {prefix}.date ({day.get('date')})")

        coverage_status = str(weather.get("coverage_status") or "")
        if not coverage_status:
            errors.append(f"{prefix}.weather.coverage_status is required")
        elif coverage_status not in WEATHER_COVERAGE_STATUSES_V2:
            errors.append(f"{prefix}.weather.coverage_status is invalid: {coverage_status!r}")
        elif coverage_status not in FINAL_WEATHER_COVERAGE_STATUSES_V2:
            errors.append(f"{prefix}.weather.coverage_status ({coverage_status!r}) cannot be used as final daily weather")

        w_sid = weather.get("source_id")
        if not w_sid:
            errors.append(f"{prefix}.weather.source_id is required")
            continue
        w_src = source_by_id.get(str(w_sid))
        if w_src is None:
            continue

        if coverage_status == "exact":
            ok, reason = _source_allowed_for_regions(w_src, [day_region], ("weather_forecast",))
            if not ok:
                errors.append(f"{prefix}.weather.source_id ({w_sid}): {reason}")
            elif forecast_date and not source_covers_date(source_by_id, str(w_sid), str(forecast_date)):
                errors.append(f"{prefix}.weather.source_id does not cover {forecast_date}")

        elif coverage_status == "historical_climate":
            ok, reason = _source_allowed_for_regions(w_src, [day_region], ("weather_climate",))
            if not ok:
                errors.append(f"{prefix}.weather.source_id ({w_sid}) for historical_climate: {reason}")
            elif forecast_date and not source_covers_date(source_by_id, str(w_sid), str(forecast_date)):
                errors.append(f"{prefix}.weather.source_id does not cover {forecast_date}")
            w_details = weather.get("details") if isinstance(weather.get("details"), dict) else {}
            non_forecast_text = (
                f"{weather.get('disclaimer', '')} {weather.get('summary', '')} {w_src.get('details', '')}"
            ).lower()
            has_non_forecast_wording = bool(
                str(weather.get("disclaimer") or "").strip()
                or w_details.get("is_historical_baseline") is True
                or any(tok in non_forecast_text for tok in ("历史", "气候", "非实时", "historical", "climate", "baseline"))
            )
            if not has_non_forecast_wording:
                errors.append(
                    f"{prefix}.weather (historical_climate) must include explicit non-forecast historical climate disclaimer wording"
                )

        elif coverage_status == "fallback_unavailable":
            ok, reason = _source_allowed_for_regions(w_src, [day_region], ("weather_fallback",))
            if not ok:
                errors.append(f"{prefix}.weather.source_id ({w_sid}) for fallback_unavailable: {reason}")
            else:
                day_date_str = str(day.get("date") or "")
                ref_date = _extract_reference_date(w_src, bundle)
                day_ahead: int | None = None
                if ref_date is not None and d_date is not None:
                    delta = (d_date - ref_date).days
                    if delta >= 0:
                        day_ahead = delta + 1

                if day_region == TRAVEL_REGION_MAINLAND:
                    if day_ahead is None or day_ahead <= 4:
                        # Mainland 1-4d: requires failed amap AND failed (open_meteo or wttr)
                        has_amap_fail = any(_attempt_matches_provider(a, "amap", day_date_str) for a in weather_attempts)
                        has_sec_fail = any(
                            _attempt_matches_provider(a, "open_meteo", day_date_str)
                            or _attempt_matches_provider(a, "wttr", day_date_str)
                            for a in weather_attempts
                        )
                        if not (has_amap_fail and has_sec_fail):
                            errors.append(
                                f"{prefix}.weather uses web fallback in Mainland 1-4d window, "
                                "but weather_attempts lacks failed Amap and Open-Meteo/wttr attempts"
                            )
                        if not _has_v2_weather_fallback_risk(risks, day_date_str, [("amap",), ("open_meteo", "wttr")]):
                            errors.append(
                                f"{prefix}.weather uses web fallback in Mainland 1-4d window, "
                                "but risks[] lacks weather_web_fallback citing Amap and Open-Meteo/wttr failure details"
                            )
                    else:
                        # Mainland 5-16d (or >16d): requires failed open_meteo ONLY (no amap/wttr required)
                        has_om_fail = any(_attempt_matches_provider(a, "open_meteo", day_date_str) for a in weather_attempts)
                        if not has_om_fail:
                            errors.append(
                                f"{prefix}.weather uses web fallback in Mainland {day_ahead}d horizon, "
                                "but weather_attempts lacks a failed open_meteo attempt"
                            )
                        if not _has_v2_weather_fallback_risk(risks, day_date_str, [("open_meteo",)]):
                            errors.append(
                                f"{prefix}.weather uses web fallback in Mainland {day_ahead}d horizon, "
                                "but risks[] lacks weather_web_fallback citing open_meteo failure details"
                            )
                else:
                    # Overseas 1-16d / >16d: requires failed open_meteo (+ wttr if <=3d), never amap
                    has_om_fail = any(_attempt_matches_provider(a, "open_meteo", day_date_str) for a in weather_attempts)
                    needs_wttr = day_ahead is not None and day_ahead <= 3
                    has_wttr_fail = (not needs_wttr) or any(
                        _attempt_matches_provider(a, "wttr", day_date_str) for a in weather_attempts
                    )
                    if not (has_om_fail and has_wttr_fail):
                        errors.append(
                            f"{prefix}.weather uses web fallback in Overseas region, "
                            "but weather_attempts lacks required failed open_meteo"
                            + (" and wttr" if needs_wttr else "")
                            + " attempt(s)"
                        )
                    req_groups: list[tuple[str, ...]] = [("open_meteo",)] + ([("wttr",)] if needs_wttr else [])
                    if not _has_v2_weather_fallback_risk(risks, day_date_str, req_groups):
                        errors.append(
                            f"{prefix}.weather uses web fallback in Overseas region, "
                            "but risks[] lacks weather_web_fallback citing open_meteo failure details"
                        )

    # 11f. inspiration_notes checks (if present)
    for n_idx, note in enumerate(bundle.get("inspiration_notes") or [], start=1):
        if not isinstance(note, dict):
            errors.append(f"inspiration_notes[{n_idx}] must be an object")
            continue
        if not note.get("source_id"):
            errors.append(f"inspiration_notes[{n_idx}].source_id is required")

    return errors, warnings


def validate_bundle(bundle: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    """Dual-layer validation returning (blocking_errors, structured_warnings)."""
    if not isinstance(bundle, dict):
        return ["trip bundle root must be a JSON object"], []

    if is_v2_bundle(bundle):
        return _validate_v2_bundle(bundle)
    if is_v1_bundle(bundle):
        return _validate_v1_bundle(bundle)
    return [f"unsupported schema_version: {bundle.get('schema_version')!r}"], []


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

    warnings: list[dict[str, Any]] = []
    try:
        bundle = _load_bundle(args.input)
        errors, warnings = validate_bundle(bundle)
    except Exception as exc:  # noqa: BLE001
        errors = [str(exc)]
        warnings = []

    passed = (not errors) and (not args.strict or not warnings)

    if args.json:
        print(
            json.dumps(
                {"valid": passed, "errors": errors, "warnings": warnings},
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        for error in errors:
            print(f"error: {error}", file=sys.stderr)
        for warn in warnings:
            day_tag = f" [day {warn['day_index']}]" if warn.get("day_index") is not None else ""
            print(
                f"warning ({warn.get('severity', 'medium')}) [{warn.get('code', 'unknown')}]{day_tag}: "
                f"{warn.get('details', '')}",
                file=sys.stderr,
            )
        if passed:
            if warnings:
                print(f"Trip bundle is valid with {len(warnings)} warning(s).")
            else:
                print("Trip bundle is valid.")
        elif not errors and args.strict and warnings:
            print(f"error: --strict failed due to {len(warnings)} warning(s).", file=sys.stderr)

    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
