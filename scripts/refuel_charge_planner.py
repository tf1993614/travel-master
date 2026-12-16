#!/usr/bin/env python3
"""Plan mandatory refueling or charging stops from route distances and vehicle range.

Supports:
- `trip_bundle.v2` -> `energy_plan.v2` (option- and vehicle-scoped cumulative planning,
  3x3 conservative rental physical presets, overnight EV charging reset, return-full
  reminders, region-agnostic POI statuses)
- Unversioned / `trip_bundle.v1` -> legacy `{"energy_plan": [...]}` output (and
  non-destructive `--merge` preserving original v1 fields on disk)
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from trip_bundle_v2 import (  # noqa: E402
    DRIVING_MODES,
    RISK_ENERGY_POI_UNAVAILABLE,
    RISK_EV_CHARGING_POI_UNAVAILABLE,
    adapt_bundle_v1_to_v2,
    is_v2_bundle,
    normalize_energy_bucket,
    resolve_vehicle_specs,
)

ENERGY_PLAN_SCHEMA_VERSION_V2 = "energy_plan.v2"


def practical_range(vehicle: dict[str, Any]) -> float:
    usable = float(vehicle.get("usable_range_km") or 0)
    raw_reserve = vehicle.get("reserve_ratio")
    reserve = 0.2 if raw_reserve in (None, "") else float(raw_reserve)
    if usable <= 0:
        raise ValueError("vehicle.usable_range_km is required for energy planning")
    if not 0 <= reserve < 0.8:
        raise ValueError("vehicle.reserve_ratio must be between 0 and 0.8")
    return usable * (1 - reserve)


def poi_kind(vehicle: dict[str, Any]) -> str:
    energy_type = str(vehicle.get("energy_type") or "").lower()
    if energy_type in ("ev", "bev", "electric"):
        return "charging_station"
    if energy_type in ("phev", "hybrid"):
        return "gas_station_or_charging_station"
    return "gas_station"


def nearest_poi(candidates: list[dict[str, Any]], route_id: str, target_km: float) -> dict[str, Any] | None:
    scoped = [poi for poi in candidates if not poi.get("route_id") or poi.get("route_id") == route_id]
    if not scoped:
        return None
    return min(scoped, key=lambda poi: abs(float(poi.get("km_marker", target_km)) - target_km))


def _resolve_vehicle_for_energy(vehicle: dict[str, Any]) -> dict[str, Any]:
    cleaned = copy.deepcopy(vehicle or {})
    if str(cleaned.get("ownership") or "owned").strip().lower() == "owned":
        if "reserve_ratio" in cleaned and cleaned["reserve_ratio"] is None:
            cleaned.pop("reserve_ratio")
    resolved = resolve_vehicle_specs(cleaned)
    if resolved["ownership"] == "owned" and resolved.get("effective_safe_range_km") is None:
        vid = resolved.get("id", "<unknown>")
        raise ValueError(
            f"Owned vehicle {vid!r} is missing required usable_range_km for energy planning"
        )
    return resolved


def _resolve_leg_vehicle(
    leg: dict[str, Any],
    option_id: str,
    vehicles_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    vid = leg.get("vehicle_id")
    if vid:
        if str(vid) not in vehicles_by_id:
            raise ValueError(
                f"Driving leg {leg.get('id', '<unknown>')!r} in option {option_id!r} "
                f"references unknown vehicle_id {vid!r}"
            )
        return vehicles_by_id[str(vid)]

    desired_ownership = "rental" if leg.get("mode") == "rental_car" else "owned"
    matching = [
        veh
        for veh in vehicles_by_id.values()
        if str(veh.get("ownership") or "owned").strip().lower() == desired_ownership
    ]
    if len(matching) == 1:
        return matching[0]
    if len(vehicles_by_id) == 1:
        return next(iter(vehicles_by_id.values()))
    raise ValueError(
        f"Driving leg {leg.get('id', '<unknown>')!r} in option {option_id!r} is missing vehicle_id"
    )


def _select_v2_options(
    bundle: dict[str, Any],
    *,
    all_options: bool,
) -> tuple[str, str | None, list[dict[str, Any]]]:
    transport_options = [opt for opt in (bundle.get("transport_options") or []) if isinstance(opt, dict)]
    by_id = {str(opt.get("id")): opt for opt in transport_options if opt.get("id")}

    explicit_primary = bundle.get("daily_plan_option_id")
    recommended_id = (bundle.get("cost_comparison") or {}).get("recommended_option_id")

    if explicit_primary:
        primary_option_id: str | None = str(explicit_primary)
    elif recommended_id:
        primary_option_id = str(recommended_id)
    else:
        first_applicable = next(
            (opt for opt in transport_options if str(opt.get("applicability") or "applicable") == "applicable"),
            None,
        )
        primary_option_id = str(first_applicable["id"]) if first_applicable and first_applicable.get("id") else None

    def _has_driving_legs(opt: dict[str, Any]) -> bool:
        return any(
            isinstance(leg, dict) and leg.get("mode") in DRIVING_MODES
            for leg in (opt.get("legs") or [])
        )

    if all_options:
        selected = [
            opt
            for opt in transport_options
            if str(opt.get("applicability") or "applicable") == "applicable" and _has_driving_legs(opt)
        ]
        return "all_options", primary_option_id, selected

    if primary_option_id is None:
        return "primary_option", None, []

    if primary_option_id not in by_id:
        raise ValueError(f"Primary option {primary_option_id!r} not found in transport_options")

    primary_opt = by_id[primary_option_id]
    if str(primary_opt.get("applicability") or "applicable") != "applicable":
        raise ValueError(f"Primary option {primary_option_id!r} is not applicable")

    selected = [primary_opt] if _has_driving_legs(primary_opt) else []
    return "primary_option", primary_option_id, selected


def _parse_iso_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None


def _poi_compatible_with_energy(poi: dict[str, Any], energy_bucket: str) -> bool:
    kind = str(poi.get("kind") or "").strip().lower()
    if not kind or kind in ("service_area", "gas_station_or_charging_station"):
        return True
    if energy_bucket == "ev":
        return kind == "charging_station"
    if energy_bucket == "gasoline":
        return kind == "gas_station"
    # hybrid/phev can use gas or charging stations
    return kind in ("gas_station", "charging_station")


def _build_day_lookup(bundle: dict[str, Any], option_id: str) -> tuple[dict[str, tuple[int | None, str | None]], dict[str, tuple[int | None, str | None]], dict[int, str], dict[str, int]]:
    leg_to_day: dict[str, tuple[int | None, str | None]] = {}
    route_to_day: dict[str, tuple[int | None, str | None]] = {}
    day_index_to_date: dict[int, str] = {}
    date_to_day_index: dict[str, int] = {}

    daily_plan_opt = bundle.get("daily_plan_option_id")
    use_daily_links = (not daily_plan_opt) or str(daily_plan_opt) == option_id

    for day in bundle.get("daily_plans") or []:
        if not isinstance(day, dict):
            continue
        raw_idx = day.get("day_index")
        day_idx = int(raw_idx) if raw_idx not in (None, "") else None
        day_date = str(day.get("date")).strip() if day.get("date") else None
        if day_idx is not None and day_date:
            day_index_to_date[day_idx] = day_date
            date_to_day_index[day_date] = day_idx
        if not use_daily_links:
            continue
        for lid in day.get("leg_ids") or []:
            if lid:
                leg_to_day.setdefault(str(lid), (day_idx, day_date))
        driving = day.get("driving") or {}
        for lid in driving.get("leg_ids") or []:
            if lid:
                leg_to_day.setdefault(str(lid), (day_idx, day_date))
        if driving.get("route_id"):
            route_to_day.setdefault(str(driving["route_id"]), (day_idx, day_date))
        for rid in driving.get("route_ids") or []:
            if rid:
                route_to_day.setdefault(str(rid), (day_idx, day_date))

    return leg_to_day, route_to_day, day_index_to_date, date_to_day_index


def _resolve_leg_schedule(
    leg: dict[str, Any],
    trip_start: date | None,
    leg_to_day: dict[str, tuple[int | None, str | None]],
    route_to_day: dict[str, tuple[int | None, str | None]],
    day_index_to_date: dict[int, str],
    date_to_day_index: dict[str, int],
) -> tuple[int | None, str | None]:
    raw_idx = leg.get("day_index")
    day_idx = int(raw_idx) if raw_idx not in (None, "") else None
    day_date = str(leg.get("date")).strip() if leg.get("date") else None

    leg_id = str(leg.get("id")) if leg.get("id") else ""
    route_id = str(leg.get("route_id")) if leg.get("route_id") else ""

    if day_idx is None or day_date is None:
        inferred = leg_to_day.get(leg_id) or route_to_day.get(route_id)
        if inferred:
            if day_idx is None:
                day_idx = inferred[0]
            if day_date is None:
                day_date = inferred[1]

    if day_idx is not None and day_date is None:
        if day_idx in day_index_to_date:
            day_date = day_index_to_date[day_idx]
        elif trip_start is not None:
            day_date = (trip_start + timedelta(days=day_idx - 1)).isoformat()

    if day_date is not None and day_idx is None:
        if day_date in date_to_day_index:
            day_idx = date_to_day_index[day_date]
        elif trip_start is not None:
            parsed = _parse_iso_date(day_date)
            if parsed is not None:
                day_idx = (parsed - trip_start).days + 1

    return day_idx, day_date


def _has_overnight_charging_between(
    bundle: dict[str, Any],
    *,
    option_id: str,
    prev_leg: dict[str, Any],
    prev_day_idx: int | None,
    prev_date_str: str | None,
    curr_day_idx: int | None,
    curr_date_str: str | None,
) -> bool:
    if prev_leg.get("overnight_charging_confirmed") is True:
        return True

    prev_d = _parse_iso_date(prev_date_str)
    curr_d = _parse_iso_date(curr_date_str)

    intervening_dates: set[str] = set()
    if prev_d is not None and curr_d is not None:
        if curr_d <= prev_d:
            return False
        cursor = prev_d
        while cursor < curr_d:
            intervening_dates.add(cursor.isoformat())
            cursor += timedelta(days=1)

    intervening_day_indices: set[int] = set()
    if prev_day_idx is not None and curr_day_idx is not None:
        if curr_day_idx <= prev_day_idx:
            return False
        intervening_day_indices.update(range(prev_day_idx, curr_day_idx))

    if not intervening_dates and not intervening_day_indices:
        return False

    hotels = [h for h in (bundle.get("hotels") or []) if isinstance(h, dict)]
    hotels_by_id = {str(h["id"]): h for h in hotels if h.get("id")}
    hotels_by_source = {str(h["source_id"]): h for h in hotels if h.get("source_id")}
    hotels_by_name = {str(h["name"]): h for h in hotels if h.get("name")}

    def _hotel_applies(hotel: dict[str, Any]) -> bool:
        opt_ids = hotel.get("option_ids")
        return not opt_ids or option_id in opt_ids

    # 1. Check daily_plans when bound to this option (or unpinned)
    daily_plan_opt = bundle.get("daily_plan_option_id")
    if (not daily_plan_opt) or str(daily_plan_opt) == option_id:
        for day in bundle.get("daily_plans") or []:
            if not isinstance(day, dict):
                continue
            d_idx = int(day["day_index"]) if day.get("day_index") not in (None, "") else None
            d_date = str(day.get("date")).strip() if day.get("date") else None
            matches_night = (d_idx is not None and d_idx in intervening_day_indices) or (
                d_date is not None and d_date in intervening_dates
            )
            if not matches_night:
                continue
            if day.get("overnight_charging_confirmed") is True:
                return True
            lodging = day.get("lodging") or {}
            if isinstance(lodging, dict) and lodging.get("overnight_charging_confirmed") is True:
                return True
            energy = day.get("energy") or {}
            if isinstance(energy, dict) and energy.get("overnight_charging_confirmed") is True:
                return True
            if isinstance(lodging, dict):
                linked = None
                if lodging.get("hotel_id") and str(lodging["hotel_id"]) in hotels_by_id:
                    linked = hotels_by_id[str(lodging["hotel_id"])]
                elif lodging.get("source_id") and str(lodging["source_id"]) in hotels_by_source:
                    linked = hotels_by_source[str(lodging["source_id"])]
                elif lodging.get("name") and str(lodging["name"]) in hotels_by_name:
                    linked = hotels_by_name[str(lodging["name"])]
                if linked and _hotel_applies(linked) and linked.get("overnight_charging_confirmed") is True:
                    return True

    # 2. Check hotels[] directly by [check_in, check_out) coverage (works even under --all-options)
    if intervening_dates:
        for hotel in hotels:
            if not _hotel_applies(hotel) or hotel.get("overnight_charging_confirmed") is not True:
                continue
            check_in = _parse_iso_date(hotel.get("check_in"))
            check_out = _parse_iso_date(hotel.get("check_out"))
            if check_in is None or check_out is None:
                continue
            for night_str in intervening_dates:
                night_d = _parse_iso_date(night_str)
                if night_d is not None and check_in <= night_d < check_out:
                    return True

    return False


def _voluntary_planned_stop_km(
    leg: dict[str, Any],
    route_id: str,
    distance: float,
    energy_bucket: str,
    candidates: list[dict[str, Any]],
) -> float | None:
    positions: list[float] = []
    if leg.get("planned_energy_stop") is True:
        raw_km = leg.get("planned_stop_km")
        km = float(raw_km) if raw_km not in (None, "") else distance
        positions.append(max(0.0, min(distance, km)))

    leg_id = str(leg.get("id")) if leg.get("id") else ""
    for poi in candidates:
        if not isinstance(poi, dict):
            continue
        if not (poi.get("planned") is True or poi.get("planned_stop") is True):
            continue
        if not _poi_compatible_with_energy(poi, energy_bucket):
            continue
        poi_leg = poi.get("leg_id")
        poi_route = poi.get("route_id")
        if poi_leg:
            if str(poi_leg) != leg_id:
                continue
        elif poi_route:
            if str(poi_route) != route_id:
                continue
        else:
            continue
        raw_marker = poi.get("km_marker")
        km = float(raw_marker) if raw_marker not in (None, "") else distance
        positions.append(max(0.0, min(distance, km)))

    if not positions:
        return None
    return round(max(positions), 1)


def _select_v2_poi(
    candidates: list[dict[str, Any]],
    *,
    leg_id: str,
    route_id: str,
    target_km: float,
    energy_bucket: str,
) -> dict[str, Any] | None:
    compatible = [
        poi
        for poi in candidates
        if isinstance(poi, dict) and _poi_compatible_with_energy(poi, energy_bucket)
    ]
    if not compatible:
        return None

    leg_scoped = [poi for poi in compatible if leg_id and str(poi.get("leg_id") or "") == leg_id]
    route_scoped = [
        poi
        for poi in compatible
        if not poi.get("leg_id") and str(poi.get("route_id") or "") == route_id
    ]
    unscoped = [poi for poi in compatible if not poi.get("leg_id") and not poi.get("route_id")]

    pool = leg_scoped or route_scoped or unscoped
    if not pool:
        return None

    with_marker = [poi for poi in pool if poi.get("km_marker") not in (None, "")]
    if with_marker:
        chosen = min(with_marker, key=lambda poi: abs(float(poi["km_marker"]) - target_km))
    else:
        chosen = pool[0]

    normalized = copy.deepcopy(chosen)
    if "name_zh" not in normalized and normalized.get("name"):
        normalized["name_zh"] = normalized["name"]
    return normalized


def _has_poi_unavailable_risk(
    bundle: dict[str, Any],
    *,
    option_id: str,
    vehicle_id: str,
    leg_id: str,
    route_id: str,
    energy_bucket: str,
) -> bool:
    expected_code = RISK_EV_CHARGING_POI_UNAVAILABLE if energy_bucket == "ev" else RISK_ENERGY_POI_UNAVAILABLE
    for risk in bundle.get("risks") or []:
        if not isinstance(risk, dict):
            continue
        if risk.get("code") != expected_code:
            continue
        if risk.get("option_id") and str(risk["option_id"]) != option_id:
            continue
        if risk.get("vehicle_id") and str(risk["vehicle_id"]) != vehicle_id:
            continue
        if risk.get("leg_id") and str(risk["leg_id"]) != leg_id:
            continue
        if risk.get("route_id") and str(risk["route_id"]) != route_id:
            continue
        return True
    return False


def plan_v2(bundle: dict[str, Any], *, all_options: bool = False) -> dict[str, Any]:
    scope, primary_option_id, selected_options = _select_v2_options(bundle, all_options=all_options)
    routes_by_id = {
        str(route.get("id")): route
        for route in (bundle.get("routes") or [])
        if isinstance(route, dict) and route.get("id")
    }
    vehicles_by_id = {
        str(veh.get("id")): veh
        for veh in (bundle.get("vehicles") or [])
        if isinstance(veh, dict) and veh.get("id")
    }
    candidates = [poi for poi in (bundle.get("energy_pois") or []) if isinstance(poi, dict)]
    trip_start = _parse_iso_date((bundle.get("trip") or {}).get("start_date"))

    option_plans: list[dict[str, Any]] = []
    for opt in selected_options:
        option_id = str(opt.get("id"))
        leg_to_day, route_to_day, day_index_to_date, date_to_day_index = _build_day_lookup(bundle, option_id)
        driving_legs = [
            leg
            for leg in (opt.get("legs") or [])
            if isinstance(leg, dict) and leg.get("mode") in DRIVING_MODES
        ]
        legs_by_vehicle: dict[str, list[dict[str, Any]]] = {}
        vehicle_order: list[str] = []
        raw_vehicles: dict[str, dict[str, Any]] = {}

        for leg in driving_legs:
            raw_veh = _resolve_leg_vehicle(leg, option_id, vehicles_by_id)
            vid = str(raw_veh["id"])
            if vid not in legs_by_vehicle:
                legs_by_vehicle[vid] = []
                vehicle_order.append(vid)
                raw_vehicles[vid] = raw_veh
            legs_by_vehicle[vid].append(leg)

        vehicle_plans: list[dict[str, Any]] = []
        option_total_distance = 0.0
        option_mandatory_stops = 0

        for vid in vehicle_order:
            resolved = _resolve_vehicle_for_energy(raw_vehicles[vid])
            safe_range = float(resolved["effective_safe_range_km"])
            energy_bucket = normalize_energy_bucket(resolved.get("energy_type"))
            veh_kind = poi_kind(resolved)
            leg_entries: list[dict[str, Any]] = []
            vehicle_distance = 0.0
            vehicle_mandatory_stops = 0
            cumulative_km = 0.0
            prev_leg: dict[str, Any] | None = None
            prev_day_idx: int | None = None
            prev_date_str: str | None = None

            vehicle_legs = legs_by_vehicle[vid]
            last_leg_idx = len(vehicle_legs) - 1
            for leg_idx, leg in enumerate(vehicle_legs):
                route_id = leg.get("route_id")
                if not route_id or str(route_id) not in routes_by_id:
                    raise ValueError(
                        f"Driving leg {leg.get('id', '<unknown>')!r} in option {option_id!r} "
                        f"references missing route_id {route_id!r}"
                    )
                route = routes_by_id[str(route_id)]
                distance = float(route.get("distance_km") or 0)
                if distance <= 0:
                    raise ValueError(
                        f"Driving route {route_id!r} for leg {leg.get('id', '<unknown>')!r} "
                        "must have a positive distance_km"
                    )
                day_idx, day_date = _resolve_leg_schedule(
                    leg,
                    trip_start,
                    leg_to_day,
                    route_to_day,
                    day_index_to_date,
                    date_to_day_index,
                )

                overnight_reset = False
                if prev_leg is not None and energy_bucket == "ev":
                    if _has_overnight_charging_between(
                        bundle,
                        option_id=option_id,
                        prev_leg=prev_leg,
                        prev_day_idx=prev_day_idx,
                        prev_date_str=prev_date_str,
                        curr_day_idx=day_idx,
                        curr_date_str=day_date,
                    ):
                        cumulative_km = 0.0
                        overnight_reset = True

                vehicle_distance = round(vehicle_distance + distance, 1)
                cum_before = round(cumulative_km, 1)

                stops: list[dict[str, Any]] = []
                leg_trigger: str | None = None
                last_mandatory_pos: float | None = None
                if cum_before + distance > safe_range + 1e-9:
                    leg_trigger = "single_leg" if distance > safe_range + 1e-9 else "cumulative"
                    pos = 0.0
                    remaining_range = max(0.0, safe_range - cum_before)
                    while (distance - pos) > remaining_range + 1e-9:
                        target_pos = pos + remaining_range
                        if target_pos >= distance - 1.0 and (distance - 1.0) > pos:
                            stop_pos = round(distance - 1.0, 1)
                        else:
                            stop_pos = round(min(target_pos, distance), 1)
                        cum_at_stop = round(
                            (cum_before if not stops else 0.0) + (stop_pos - pos),
                            1,
                        )
                        leg_id_str = str(leg.get("id")) if leg.get("id") else ""
                        matched_poi = _select_v2_poi(
                            candidates,
                            leg_id=leg_id_str,
                            route_id=str(route_id),
                            target_km=stop_pos,
                            energy_bucket=energy_bucket,
                        )
                        if matched_poi is not None:
                            stop_status = "poi_selected"
                        elif _has_poi_unavailable_risk(
                            bundle,
                            option_id=option_id,
                            vehicle_id=vid,
                            leg_id=leg_id_str,
                            route_id=str(route_id),
                            energy_bucket=energy_bucket,
                        ):
                            stop_status = "poi_unavailable_risk_noted"
                        else:
                            stop_status = "needs_poi_search"
                        stops.append(
                            {
                                "stop_index": len(stops) + 1,
                                "stop_trigger": leg_trigger,
                                "target_km": stop_pos,
                                "cumulative_km_at_stop": cum_at_stop,
                                "poi": matched_poi,
                                "status": stop_status,
                            }
                        )
                        pos = stop_pos
                        remaining_range = safe_range
                    last_mandatory_pos = pos

                voluntary_pos = _voluntary_planned_stop_km(
                    leg,
                    str(route_id),
                    distance,
                    energy_bucket,
                    candidates,
                )
                effective_reset_pos: float | None = None
                if last_mandatory_pos is not None and voluntary_pos is not None:
                    effective_reset_pos = max(last_mandatory_pos, voluntary_pos)
                elif last_mandatory_pos is not None:
                    effective_reset_pos = last_mandatory_pos
                elif voluntary_pos is not None:
                    effective_reset_pos = voluntary_pos

                planned_stop_reset = effective_reset_pos is not None
                if effective_reset_pos is not None:
                    cum_after = round(distance - effective_reset_pos, 1)
                else:
                    cum_after = round(cum_before + distance, 1)

                cumulative_km = cum_after
                prev_leg = leg
                prev_day_idx = day_idx
                prev_date_str = day_date

                return_refuel_reminder = (
                    resolved["ownership"] == "rental" and leg_idx == last_leg_idx
                )
                return_refuel_note: str | None = None
                if return_refuel_reminder:
                    if energy_bucket == "ev":
                        return_refuel_note = (
                            "Rental EV final leg: verify return state-of-charge policy and recharge before drop-off."
                        )
                    else:
                        return_refuel_note = (
                            "Rental vehicle final leg: verify full-to-full fuel policy and refuel before drop-off."
                        )

                vehicle_mandatory_stops += len(stops)
                trigger_label = (
                    "single-leg range limit" if leg_trigger == "single_leg" else "cumulative range limit"
                )
                if not stops:
                    conclusion = "No mandatory energy stop based on range reserve."
                else:
                    conclusion = f"{len(stops)} mandatory energy stop(s) recommended ({trigger_label})."
                if return_refuel_reminder:
                    conclusion += " Return-full energy check required before rental drop-off."

                leg_entries.append(
                    {
                        "leg_id": leg.get("id"),
                        "route_id": str(route_id),
                        "role": leg.get("role"),
                        "mode": leg.get("mode"),
                        "day_index": day_idx,
                        "date": day_date,
                        "kind": veh_kind,
                        "distance_km": distance,
                        "practical_range_km": safe_range,
                        "cumulative_km_before": cum_before,
                        "cumulative_km_after": cum_after,
                        "overnight_charging_reset": overnight_reset,
                        "planned_stop_reset": planned_stop_reset,
                        "stop_trigger": leg_trigger,
                        "mandatory_stop_count": len(stops),
                        "return_refuel_reminder": return_refuel_reminder,
                        "return_refuel_note": return_refuel_note,
                        "conclusion": conclusion,
                        "stops": stops,
                    }
                )

            applied_defaults = list(resolved.get("applied_defaults") or [])
            needs_rental_risk = (
                resolved["ownership"] == "rental" and resolved["spec_source"] != "explicit"
            )
            vehicle_assumptions: list[str] = []
            if needs_rental_risk:
                vehicle_assumptions.append(
                    f"Rental vehicle {vid!r} uses {resolved['spec_source']} physical specs "
                    f"({resolved.get('vehicle_class')} {energy_bucket}: "
                    f"usable_range_km={float(resolved['usable_range_km'])}, "
                    f"reserve_ratio={float(resolved['reserve_ratio'])}, "
                    f"practical_range_km={safe_range}); requires rental_vehicle_assumed risk disclosure."
                )

            option_total_distance = round(option_total_distance + vehicle_distance, 1)
            option_mandatory_stops += vehicle_mandatory_stops
            vehicle_plans.append(
                {
                    "vehicle_id": vid,
                    "ownership": resolved["ownership"],
                    "model": resolved.get("model"),
                    "vehicle_class": resolved.get("vehicle_class"),
                    "energy_type": resolved.get("energy_type"),
                    "energy_bucket": energy_bucket,
                    "kind": veh_kind,
                    "spec_source": resolved["spec_source"],
                    "applied_defaults": applied_defaults,
                    "usable_range_km": float(resolved["usable_range_km"]),
                    "reserve_ratio": float(resolved["reserve_ratio"]),
                    "practical_range_km": safe_range,
                    "total_distance_km": vehicle_distance,
                    "mandatory_stop_count": vehicle_mandatory_stops,
                    "needs_rental_vehicle_assumed_risk": needs_rental_risk,
                    "assumptions": vehicle_assumptions,
                    "legs": leg_entries,
                }
            )

        option_plans.append(
            {
                "option_id": option_id,
                "option_name": opt.get("name"),
                "template": opt.get("template"),
                "total_distance_km": option_total_distance,
                "mandatory_stop_count": option_mandatory_stops,
                "vehicles": vehicle_plans,
            }
        )

    return {
        "schema_version": ENERGY_PLAN_SCHEMA_VERSION_V2,
        "scope": scope,
        "primary_option_id": primary_option_id,
        "options": option_plans,
    }


def plan_v1(bundle: dict[str, Any]) -> dict[str, Any]:
    # Pass through the shared non-destructive v1->v2 adapter in memory while preserving
    # the exact legacy {"energy_plan": [...]} contract for unversioned v1 bundles.
    adapted = adapt_bundle_v1_to_v2(bundle)
    raw_vehicle = bundle.get("vehicle") or {}
    adapted_owned = next(
        (v for v in adapted.get("vehicles") or [] if v.get("ownership") == "owned"),
        raw_vehicle,
    )
    max_leg = practical_range(adapted_owned)
    candidates = bundle.get("energy_pois") or []
    recommendations: list[dict[str, Any]] = []

    for route in adapted.get("routes", []):
        if route.get("mode") not in DRIVING_MODES:
            continue
        distance = float(route.get("distance_km") or 0)
        if distance <= 0:
            continue
        mandatory_count = max(0, math.ceil(distance / max_leg) - 1)
        stops = []
        for index in range(mandatory_count):
            target = min(distance - 1, max_leg * (index + 1))
            poi = nearest_poi(candidates, route.get("id", ""), target)
            stops.append(
                {
                    "target_km": round(target, 1),
                    "poi": copy.deepcopy(poi) if poi is not None else None,
                    "status": "poi_selected" if poi else "needs_amap_poi_search",
                }
            )
        recommendations.append(
            {
                "route_id": route.get("id"),
                "kind": poi_kind(adapted_owned),
                "distance_km": distance,
                "practical_range_km": round(max_leg, 1),
                "mandatory_stop_count": len(stops),
                "conclusion": (
                    "No mandatory energy stop based on range reserve."
                    if not stops
                    else f"{len(stops)} mandatory energy stop(s) recommended."
                ),
                "stops": stops,
            }
        )

    return {"energy_plan": recommendations}


def plan(bundle: dict[str, Any], *, all_options: bool = False) -> dict[str, Any]:
    if is_v2_bundle(bundle):
        return plan_v2(bundle, all_options=all_options)
    return plan_v1(bundle)


def _load_json(path: str) -> dict[str, Any]:
    if path == "-":
        return json.load(sys.stdin)
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="trip bundle JSON path, or - for stdin")
    parser.add_argument("--output", "-o", help="write energy plan JSON to this path")
    parser.add_argument(
        "--all-options",
        action="store_true",
        help="for trip_bundle.v2, plan all applicable options containing driving legs instead of only the primary option",
    )
    parser.add_argument(
        "--merge",
        action="store_true",
        help="non-destructively write the full bundle with energy_plan merged",
    )
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args(argv)

    try:
        bundle = _load_json(args.input)
        result = plan(bundle, all_options=args.all_options)
        if args.merge:
            if is_v2_bundle(bundle):
                output: dict[str, Any] = {**bundle, "energy_plan": result}
            else:
                output = {**bundle, "energy_plan": result["energy_plan"]}
        else:
            output = result
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1

    text = json.dumps(output, ensure_ascii=False, indent=2 if args.pretty else None, sort_keys=True)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
