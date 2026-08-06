#!/usr/bin/env python3
"""Validate a travel-master trip bundle before PDF rendering."""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date
from pathlib import Path
from typing import Any


REQUIRED_OPTIONS = {"self_drive", "hsr", "hybrid"}
AMAP_LABEL = "amap"
RAIL_LABEL = "12306"
PRIMARY_WEATHER_LABELS = ("amap", "wttr")
WEB_WEATHER_LABELS = ("web fallback", "web fetch")
WEATHER_LABELS = PRIMARY_WEATHER_LABELS + WEB_WEATHER_LABELS
WEATHER_COVERAGE_STATUSES = {"exact", "fallback_unavailable", "stale_reference"}
FINAL_WEATHER_COVERAGE_STATUSES = {"exact", "fallback_unavailable"}
TOLL_STATUSES = {"provided", "confirmed_zero", "missing_estimate"}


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


def source_provider(source_by_id: dict[str, dict[str, Any]], source_id: str | None) -> str:
    if not source_id:
        return ""
    return str(source_by_id.get(str(source_id), {}).get("provider", "")).lower()


def provider_matches(source_by_id: dict[str, dict[str, Any]], source_id: str | None, labels: tuple[str, ...] | str) -> bool:
    provider = source_provider(source_by_id, source_id)
    if isinstance(labels, str):
        labels = (labels,)
    return any(label.lower() in provider for label in labels)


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


def has_weather_fallback_risk(bundle: dict[str, Any], day: dict[str, Any]) -> bool:
    for risk in bundle.get("risks", []):
        if not isinstance(risk, dict) or risk.get("code") != "weather_web_fallback":
            continue
        risk_date = risk.get("date")
        if risk_date and str(risk_date) != str(day.get("date")):
            continue
        details = str(risk.get("details") or "").lower()
        if "amap" in details and "wttr" in details:
            return True
    return False


def has_weather_failure_attempts(bundle: dict[str, Any], day: dict[str, Any]) -> bool:
    def matches(attempt: dict[str, Any], label: str) -> bool:
        provider = str(attempt.get("provider") or attempt.get("tool") or attempt.get("source") or "").lower()
        if label not in provider:
            return False
        attempt_date = attempt.get("date") or attempt.get("forecast_date")
        if attempt_date and str(attempt_date) != str(day.get("date")):
            return False
        status = str(attempt.get("status") or "").lower()
        return status not in {"", "success", "exact", "ok", "complete"}

    attempts = [item for item in bundle.get("weather_attempts", []) if isinstance(item, dict)]
    return any(matches(item, "amap") for item in attempts) and any(matches(item, "wttr") for item in attempts)


def mandatory_energy_stop_count(route: dict[str, Any], vehicle: dict[str, Any]) -> int:
    usable = vehicle.get("usable_range_km")
    if usable in (None, "", 0):
        return 0
    reserve = float(vehicle.get("reserve_ratio", 0.2))
    practical = float(usable) * (1 - reserve)
    if practical <= 0:
        return 0
    return max(0, math.ceil(float(route.get("distance_km") or 0) / practical) - 1)


def has_vehicle_cost_fallback(vehicle: dict[str, Any]) -> bool:
    has_range = vehicle.get("usable_range_km") not in (None, "", 0)
    has_energy_type = vehicle.get("energy_type") not in (None, "")
    has_fuel = (
        vehicle.get("fuel_consumption_l_per_100km") not in (None, "")
        and vehicle.get("fuel_price_cny_per_l") not in (None, "")
    )
    has_charge = (
        vehicle.get("charge_consumption_kwh_per_100km") not in (None, "")
        and vehicle.get("charge_price_cny_per_kwh") not in (None, "")
    )
    return bool(has_range and has_energy_type and (has_fuel or has_charge))


def validate(bundle: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    trip = bundle.get("trip") or {}
    source_by_id = {str(item.get("id")): item for item in bundle.get("sources", []) if item.get("id")}
    for field in ["title", "origin", "destination", "start_date", "end_date", "travelers", "rooms"]:
        if trip.get(field) in (None, ""):
            errors.append(f"trip.{field} is required")

    try:
        start = parse_date(str(trip.get("start_date")))
        end = parse_date(str(trip.get("end_date")))
        expected_days = (end - start).days + 1
        if expected_days <= 0:
            errors.append("trip.end_date must be on or after start_date")
    except Exception:
        expected_days = None
        errors.append("trip.start_date and trip.end_date must be YYYY-MM-DD")

    daily = bundle.get("daily_plans") or []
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
        if not weather.get("source_id"):
            errors.append(f"{prefix}.weather.source_id is required")
        elif not provider_matches(source_by_id, weather.get("source_id"), WEATHER_LABELS):
            errors.append(f"{prefix}.weather.source_id must point to an Amap, wttr, or web fallback source")
        elif provider_matches(source_by_id, weather.get("source_id"), PRIMARY_WEATHER_LABELS):
            if coverage_status and coverage_status != "exact":
                errors.append(f"{prefix}.weather.coverage_status must be exact for Amap or wttr weather")
            if forecast_date and not source_covers_date(source_by_id, weather.get("source_id"), str(forecast_date)):
                errors.append(f"{prefix}.weather.source_id does not cover {forecast_date}")
        elif provider_matches(source_by_id, weather.get("source_id"), WEB_WEATHER_LABELS) and not has_weather_fallback_risk(bundle, day):
            errors.append(f"{prefix}.weather.source_id uses web fallback but risks lacks weather_web_fallback with Amap and wttr failure details")
        elif provider_matches(source_by_id, weather.get("source_id"), WEB_WEATHER_LABELS) and not has_weather_failure_attempts(bundle, day):
            errors.append(f"{prefix}.weather.source_id uses web fallback but weather_attempts lacks failed Amap and wttr attempts")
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
                    amap_source_id = item.get("amap_source_id")
                    if amap_source_id:
                        if amap_source_id not in source_by_id:
                            errors.append(f"{item_prefix}.amap_source_id is missing from sources")
                        elif not provider_matches(source_by_id, amap_source_id, AMAP_LABEL):
                            errors.append(f"{item_prefix}.amap_source_id must point to an Amap source")

    driving_routes = [
        route for route in bundle.get("routes", []) if route.get("mode") in ("driving", "rental_car")
    ]
    driving_route_ids = {route.get("id") for route in driving_routes if route.get("id")}
    referenced_route_ids = {
        (day.get("driving") or {}).get("route_id")
        for day in daily
        if (day.get("driving") or {}).get("route_id")
    }
    if driving_routes:
        vehicle = bundle.get("vehicle") or {}
        if not vehicle.get("model") and not has_vehicle_cost_fallback(vehicle):
            errors.append(
                "vehicle.model or fallback energy_type/range/consumption/unit-price fields are required when self-drive or rental-car routes exist"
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
            if energy.get("source_ids"):
                for source_id in energy.get("source_ids", []):
                    if not provider_matches(source_by_id, source_id, AMAP_LABEL):
                        errors.append(f"{prefix}.energy.source_ids must point to Amap sources")
        missing_route_refs = sorted(str(route_id) for route_id in driving_route_ids - referenced_route_ids)
        if missing_route_refs:
            errors.append("driving routes not referenced by daily plans: " + ", ".join(missing_route_refs))

    comparison = bundle.get("cost_comparison") or {}
    option_ids = {item.get("option_id") for item in comparison.get("options", [])}
    missing_options = REQUIRED_OPTIONS - option_ids
    if missing_options:
        errors.append("cost_comparison.options missing: " + ", ".join(sorted(missing_options)))

    if not bundle.get("hotels"):
        errors.append("hotels is required for the hotel overview page")
    if not bundle.get("risks"):
        errors.append("risks is required for the final risk appendix")
    if not bundle.get("sources"):
        errors.append("sources is required for the source index")

    source_ids = set(source_by_id)
    source_refs = collect_source_refs(
        {
            "routes": bundle.get("routes"),
            "tickets": bundle.get("tickets"),
            "hotels": bundle.get("hotels"),
            "daily_plans": bundle.get("daily_plans"),
        }
    )
    missing_refs = sorted(ref for ref in source_refs if ref not in source_ids)
    if missing_refs:
        errors.append("source references missing from sources: " + ", ".join(missing_refs))

    for src in bundle.get("sources", []):
        for field in ["id", "provider", "label", "retrieved_at", "details"]:
            if src.get(field) in (None, ""):
                errors.append(f"sources entry missing {field}: {src.get('id', '<unknown>')}")

    for route in bundle.get("routes", []):
        prefix = f"routes[{route.get('id', '<unknown>')}]"
        if route.get("mode") in ("driving", "rental_car", "transit") and not route.get("id"):
            errors.append(f"{prefix}.id is required")
        if route.get("mode") in ("driving", "rental_car", "transit") and not route.get("source_id"):
            errors.append(f"{prefix}.source_id is required")
        if route.get("mode") in ("driving", "rental_car") and route.get("source_id") and not provider_matches(source_by_id, route.get("source_id"), AMAP_LABEL):
            errors.append(f"{prefix}.source_id must point to an Amap source")
        if route.get("mode") in ("driving", "rental_car"):
            toll_status = route.get("toll_status")
            if toll_status not in TOLL_STATUSES:
                errors.append(f"{prefix}.toll_status must be one of: confirmed_zero, missing_estimate, provided")
            elif toll_status in ("provided", "confirmed_zero") and route.get("toll_cny") in (None, ""):
                errors.append(f"{prefix}.toll_cny is required when toll_status is {toll_status}")
            if route.get("toll_cny") in (0, "0", 0.0, "0.0") and toll_status not in ("confirmed_zero", "missing_estimate"):
                details = str(source_by_id.get(str(route.get("source_id")), {}).get("details") or "").lower()
                if any(marker in details for marker in ("did not include toll", "missing toll", "未返回", "未包含", "未提供")):
                    errors.append(f"{prefix}.toll_cny=0 conflicts with missing toll source details; use toll_status missing_estimate or confirmed_zero")

    for ticket in bundle.get("tickets", []):
        prefix = f"tickets[{ticket.get('id', '<unknown>')}]"
        if not ticket.get("source_id"):
            errors.append(f"{prefix}.source_id is required")
        elif not provider_matches(source_by_id, ticket.get("source_id"), RAIL_LABEL):
            errors.append(f"{prefix}.source_id must point to a 12306 source")

    for hotel in bundle.get("hotels", []):
        prefix = f"hotels[{hotel.get('id', '<unknown>')}]"
        if not hotel.get("source_id"):
            errors.append(f"{prefix}.source_id is required for the price or booking source")
        if not hotel.get("amap_source_id"):
            errors.append(f"{prefix}.amap_source_id is required for Amap lodging confirmation")
        elif not provider_matches(source_by_id, hotel.get("amap_source_id"), AMAP_LABEL):
            errors.append(f"{prefix}.amap_source_id must point to an Amap source")

    energy_plan_by_route = {
        item.get("route_id"): item for item in (bundle.get("energy_plan") or [])
    }
    for route in driving_routes:
        required_stops = mandatory_energy_stop_count(route, bundle.get("vehicle") or {})
        if required_stops <= 0:
            continue
        route_id = route.get("id")
        plan = energy_plan_by_route.get(route_id)
        if not plan and not has_risk(bundle, "energy_poi_unavailable", route_id):
            errors.append(f"energy_plan missing mandatory-stop result for route {route_id}")
            continue
        for stop_index, stop in enumerate((plan or {}).get("stops", []), start=1):
            poi = stop.get("poi") or {}
            if stop.get("status") == "needs_amap_poi_search" and not has_risk(bundle, "energy_poi_unavailable", route_id):
                errors.append(f"energy_plan[{route_id}].stops[{stop_index}] needs Amap POI or unavailable-data risk")
            if poi and poi.get("source_id") and not provider_matches(source_by_id, poi.get("source_id"), AMAP_LABEL):
                errors.append(f"energy_plan[{route_id}].stops[{stop_index}].poi.source_id must point to an Amap source")

    inspiration = bundle.get("inspiration_notes") or []
    for index, note in enumerate(inspiration, start=1):
        if not note.get("source_id"):
            errors.append(f"inspiration_notes[{index}].source_id is required")
        elif note.get("source_id") not in source_ids:
            errors.append(f"inspiration_notes[{index}].source_id is missing from sources")
        for verified_id in note.get("verified_source_ids") or []:
            if verified_id not in source_ids:
                errors.append(f"inspiration_notes[{index}].verified_source_ids contains unknown source: {verified_id}")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="trip bundle JSON path")
    parser.add_argument("--json", action="store_true", help="emit validation result as JSON")
    args = parser.parse_args()

    try:
        bundle = json.loads(Path(args.input).read_text(encoding="utf-8"))
        errors = validate(bundle)
    except Exception as exc:  # noqa: BLE001
        errors = [str(exc)]

    if args.json:
        print(json.dumps({"valid": not errors, "errors": errors}, ensure_ascii=False, indent=2))
    elif errors:
        for error in errors:
            print(f"error: {error}", file=sys.stderr)
    else:
        print("Trip bundle is valid.")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
