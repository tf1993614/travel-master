#!/usr/bin/env python3
"""Plan mandatory refueling or charging stops from route distances and vehicle range.

Supports:
- `trip_bundle.v2` -> `energy_plan.v2` (option- and vehicle-scoped cumulative planning,
  3x3 conservative rental physical presets, overnight EV charging reset, return-full
  reminders, region-agnostic POI statuses)
- Unversioned / `trip_bundle.v1` -> delegated at top-level entry seam to
  `v1_compat.plan_v1_energy` (with non-destructive `--merge` preserving original v1 fields)
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from trip_bundle_v2 import (  # noqa: E402
    RISK_ENERGY_POI_UNAVAILABLE,
    RISK_EV_CHARGING_POI_UNAVAILABLE,
    OptionView,
    ResolvedEnergyPoi,
    ResolvedLeg,
    ResolvedVehicle,
    TripBundle,
    is_v2_bundle,
    load_trip_bundle,
    normalize_energy_bucket,
    resolve_vehicle_specs,
)
from v1_compat import plan_v1_energy  # noqa: E402

ENERGY_PLAN_SCHEMA_VERSION_V2 = "energy_plan.v2"


def poi_kind(vehicle: Mapping[str, Any]) -> str:
    energy_type = str(vehicle.get("energy_type") or "").lower()
    if energy_type in ("ev", "bev", "electric"):
        return "charging_station"
    if energy_type in ("phev", "hybrid"):
        return "gas_station_or_charging_station"
    return "gas_station"


def _parse_iso_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None


def _resolve_vehicle_for_energy(vehicle: ResolvedVehicle) -> dict[str, Any]:
    if vehicle.specs is not None:
        resolved = copy.deepcopy(dict(vehicle.specs))
    else:
        cleaned = copy.deepcopy(dict(vehicle.raw))
        if vehicle.ownership == "owned" and "reserve_ratio" in cleaned and cleaned["reserve_ratio"] is None:
            cleaned.pop("reserve_ratio")
        resolved = resolve_vehicle_specs(cleaned)

    if resolved["ownership"] == "owned" and resolved.get("effective_safe_range_km") is None:
        vid = resolved.get("id", "<unknown>")
        raise ValueError(
            f"Owned vehicle {vid!r} is missing required usable_range_km for energy planning"
        )
    return resolved


def _resolve_leg_vehicle(leg: ResolvedLeg, opt: OptionView) -> ResolvedVehicle:
    vres = leg.vehicle
    leg_label = leg.id or "<unknown>"
    if vres.status == "resolved" and vres.vehicle is not None:
        return vres.vehicle
    if vres.status == "unknown_id":
        raise ValueError(
            f"Driving leg {leg_label!r} in option {opt.id!r} "
            f"references unknown vehicle_id {vres.requested_id!r}"
        )
    if vres.status == "ambiguous":
        raise ValueError(
            f"Driving leg {leg_label!r} in option {opt.id!r} is missing vehicle_id "
            f"(ambiguous across {list(vres.candidate_ids)})"
        )
    raise ValueError(
        f"Driving leg {leg_label!r} in option {opt.id!r} is missing vehicle_id"
    )


def _select_v2_options(
    tb: TripBundle,
    *,
    all_options: bool,
) -> tuple[str, str | None, list[OptionView]]:
    views = tb.option_views()

    def _opt_applicable(view: OptionView) -> bool:
        return (view.applicability or "applicable").strip().lower() == "applicable"

    raw_cc = tb.raw.get("cost_comparison")
    recommended_id = raw_cc.get("recommended_option_id") if isinstance(raw_cc, Mapping) else None

    if tb.daily_plan_option_id:
        primary_option_id: str | None = tb.daily_plan_option_id
    elif recommended_id:
        primary_option_id = str(recommended_id)
    else:
        first_applicable = next((view for view in views if _opt_applicable(view) and view.id), None)
        primary_option_id = first_applicable.id if first_applicable is not None else None

    if all_options:
        selected = [view for view in views if _opt_applicable(view) and view.has_driving_legs]
        return "all_options", primary_option_id, selected

    if primary_option_id is None:
        return "primary_option", None, []

    primary_view = tb.option_view(primary_option_id)
    if primary_view is None:
        raise ValueError(f"Primary option {primary_option_id!r} not found in transport_options")
    if not _opt_applicable(primary_view):
        raise ValueError(f"Primary option {primary_option_id!r} is not applicable")

    selected = [primary_view] if primary_view.has_driving_legs else []
    return "primary_option", primary_option_id, selected


def _poi_compatible_with_energy(poi: ResolvedEnergyPoi, energy_bucket: str) -> bool:
    kind = poi.kind
    if not kind or kind in ("service_area", "gas_station_or_charging_station"):
        return True
    if energy_bucket == "ev":
        return kind == "charging_station"
    if energy_bucket == "gasoline":
        return kind == "gas_station"
    return kind in ("gas_station", "charging_station")


def _has_overnight_charging_between(
    opt: OptionView,
    *,
    prev_leg: ResolvedLeg,
    prev_day_idx: int | None,
    prev_date_str: str | None,
    curr_day_idx: int | None,
    curr_date_str: str | None,
) -> bool:
    if prev_leg.raw.get("overnight_charging_confirmed") is True:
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

    applicable_hotels = opt.applicable_hotels
    hotels_by_id = {h.id: h for h in applicable_hotels if h.id}
    hotels_by_source = {
        str(h.raw["source_id"]): h for h in applicable_hotels if h.raw.get("source_id")
    }
    hotels_by_name = {h.name: h for h in applicable_hotels if h.name}

    # 1. Check daily_plans when bound to this option (or unpinned)
    dp_opt = opt.bundle.daily_plan_option_id
    if (not dp_opt) or dp_opt == opt.id:
        for day in opt.bundle.daily_plans.items:
            matches_night = (
                day.day_index is not None and day.day_index in intervening_day_indices
            ) or (day.date_str is not None and day.date_str in intervening_dates)
            if not matches_night:
                continue
            if day.raw.get("overnight_charging_confirmed") is True:
                return True
            lodging = day.raw.get("lodging")
            if isinstance(lodging, Mapping) and lodging.get("overnight_charging_confirmed") is True:
                return True
            energy = day.raw.get("energy")
            if isinstance(energy, Mapping) and energy.get("overnight_charging_confirmed") is True:
                return True
            if isinstance(lodging, Mapping):
                linked = (
                    hotels_by_id.get(day.lodging_hotel_id)
                    if day.lodging_hotel_id
                    else None
                )
                if linked is None and lodging.get("source_id"):
                    linked = hotels_by_source.get(str(lodging["source_id"]))
                if linked is None and lodging.get("name"):
                    linked = hotels_by_name.get(str(lodging["name"]))
                if linked is not None and linked.overnight_charging_confirmed:
                    return True

    # 2. Check applicable hotels directly by [check_in, check_out) coverage (works even under --all-options)
    if intervening_dates:
        parsed_nights = [d for d in (_parse_iso_date(s) for s in intervening_dates) if d is not None]
        for hotel in applicable_hotels:
            if not hotel.overnight_charging_confirmed or hotel.check_in is None or hotel.check_out is None:
                continue
            if any(hotel.check_in <= night_d < hotel.check_out for night_d in parsed_nights):
                return True

    return False


def _voluntary_planned_stop_km(
    leg: ResolvedLeg,
    route_id: str,
    distance: float,
    energy_bucket: str,
    candidates: Sequence[ResolvedEnergyPoi],
) -> float | None:
    positions: list[float] = []
    if leg.raw.get("planned_energy_stop") is True:
        raw_km = leg.raw.get("planned_stop_km")
        km = float(raw_km) if raw_km not in (None, "") else distance
        positions.append(max(0.0, min(distance, km)))

    for poi in candidates:
        if not (poi.raw.get("planned") is True or poi.raw.get("planned_stop") is True):
            continue
        if not _poi_compatible_with_energy(poi, energy_bucket):
            continue
        if poi.leg_id:
            if poi.leg_id != leg.id:
                continue
        elif poi.route_id:
            if poi.route_id != route_id:
                continue
        else:
            continue
        km = poi.km_marker if poi.km_marker is not None else distance
        positions.append(max(0.0, min(distance, km)))

    if not positions:
        return None
    return round(max(positions), 1)


def _select_v2_poi(
    candidates: Sequence[ResolvedEnergyPoi],
    *,
    leg_id: str,
    route_id: str,
    target_km: float,
    energy_bucket: str,
) -> dict[str, Any] | None:
    compatible = [poi for poi in candidates if _poi_compatible_with_energy(poi, energy_bucket)]
    if not compatible:
        return None

    leg_scoped = [poi for poi in compatible if leg_id and poi.leg_id == leg_id]
    route_scoped = [poi for poi in compatible if not poi.leg_id and poi.route_id == route_id]
    unscoped = [poi for poi in compatible if not poi.leg_id and not poi.route_id]

    pool = leg_scoped or route_scoped or unscoped
    if not pool:
        return None

    with_marker = [poi for poi in pool if poi.km_marker is not None]
    if with_marker:
        chosen = min(with_marker, key=lambda poi: abs((poi.km_marker or 0.0) - target_km))
    else:
        chosen = pool[0]

    normalized = copy.deepcopy(chosen.raw)
    if "name_zh" not in normalized and normalized.get("name"):
        normalized["name_zh"] = normalized["name"]
    return normalized


def _compute_leg_stops(
    opt: OptionView,
    *,
    vid: str,
    leg: ResolvedLeg,
    route_id: str,
    distance: float,
    cum_before: float,
    safe_range: float,
    energy_bucket: str,
) -> tuple[list[dict[str, Any]], str | None, float | None]:
    if cum_before + distance <= safe_range + 1e-9:
        return [], None, None

    candidates = opt.bundle.energy_pois.items
    expected_risk_code = (
        RISK_EV_CHARGING_POI_UNAVAILABLE if energy_bucket == "ev" else RISK_ENERGY_POI_UNAVAILABLE
    )
    leg_trigger = "single_leg" if distance > safe_range + 1e-9 else "cumulative"
    stops: list[dict[str, Any]] = []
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
        matched_poi = _select_v2_poi(
            candidates,
            leg_id=leg.id,
            route_id=route_id,
            target_km=stop_pos,
            energy_bucket=energy_bucket,
        )
        if matched_poi is not None:
            stop_status = "poi_selected"
        elif opt.has_risk(
            expected_risk_code,
            vehicle_id=vid,
            leg_id=leg.id or "<unnamed>",
            route_id=route_id,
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

    return stops, leg_trigger, pos


def _plan_vehicle_energy(
    opt: OptionView,
    *,
    veh: ResolvedVehicle,
    vehicle_legs: Sequence[ResolvedLeg],
) -> tuple[dict[str, Any], float, int]:
    resolved = _resolve_vehicle_for_energy(veh)
    vid = veh.id
    safe_range = float(resolved["effective_safe_range_km"])
    energy_bucket = normalize_energy_bucket(resolved.get("energy_type"))
    veh_kind = poi_kind(resolved)
    candidates = opt.bundle.energy_pois.items

    leg_entries: list[dict[str, Any]] = []
    vehicle_distance = 0.0
    vehicle_mandatory_stops = 0
    cumulative_km = 0.0
    prev_leg: ResolvedLeg | None = None
    prev_day_idx: int | None = None
    prev_date_str: str | None = None

    last_leg_idx = len(vehicle_legs) - 1
    for leg_idx, leg in enumerate(vehicle_legs):
        route_id = leg.route_id
        if not route_id or leg.route is None:
            raise ValueError(
                f"Driving leg {leg.id or '<unknown>'!r} in option {opt.id!r} "
                f"references missing route_id {route_id!r}"
            )
        distance = float(leg.route.raw.get("distance_km") or 0)
        if distance <= 0:
            raise ValueError(
                f"Driving route {route_id!r} for leg {leg.id or '<unknown>'!r} "
                "must have a positive distance_km"
            )
        day_idx, day_date = opt.resolve_schedule_date(leg)

        overnight_reset = False
        if prev_leg is not None and energy_bucket == "ev":
            if _has_overnight_charging_between(
                opt,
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

        stops, leg_trigger, last_mandatory_pos = _compute_leg_stops(
            opt,
            vid=vid,
            leg=leg,
            route_id=route_id,
            distance=distance,
            cum_before=cum_before,
            safe_range=safe_range,
            energy_bucket=energy_bucket,
        )

        voluntary_pos = _voluntary_planned_stop_km(
            leg,
            route_id,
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
                "leg_id": leg.raw.get("id"),
                "route_id": route_id,
                "role": leg.raw.get("role"),
                "mode": leg.raw.get("mode"),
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
    needs_rental_risk = resolved["ownership"] == "rental" and resolved["spec_source"] != "explicit"
    vehicle_assumptions: list[str] = []
    if needs_rental_risk:
        vehicle_assumptions.append(
            f"Rental vehicle {vid!r} uses {resolved['spec_source']} physical specs "
            f"({resolved.get('vehicle_class')} {energy_bucket}: "
            f"usable_range_km={float(resolved['usable_range_km'])}, "
            f"reserve_ratio={float(resolved['reserve_ratio'])}, "
            f"practical_range_km={safe_range}); requires rental_vehicle_assumed risk disclosure."
        )

    vehicle_plan = {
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
    return vehicle_plan, vehicle_distance, vehicle_mandatory_stops


def _plan_option_energy(opt: OptionView) -> dict[str, Any]:
    legs_by_vehicle: dict[str, list[ResolvedLeg]] = {}
    vehicle_order: list[str] = []
    resolved_vehicles: dict[str, ResolvedVehicle] = {}

    for leg in opt.driving_legs:
        veh = _resolve_leg_vehicle(leg, opt)
        vid = veh.id
        if vid not in legs_by_vehicle:
            legs_by_vehicle[vid] = []
            vehicle_order.append(vid)
            resolved_vehicles[vid] = veh
        legs_by_vehicle[vid].append(leg)

    vehicle_plans: list[dict[str, Any]] = []
    option_total_distance = 0.0
    option_mandatory_stops = 0

    for vid in vehicle_order:
        v_plan, v_dist, v_stops = _plan_vehicle_energy(
            opt,
            veh=resolved_vehicles[vid],
            vehicle_legs=legs_by_vehicle[vid],
        )
        option_total_distance = round(option_total_distance + v_dist, 1)
        option_mandatory_stops += v_stops
        vehicle_plans.append(v_plan)

    return {
        "option_id": opt.id,
        "option_name": opt.raw.get("name"),
        "template": opt.raw.get("template"),
        "total_distance_km": option_total_distance,
        "mandatory_stop_count": option_mandatory_stops,
        "vehicles": vehicle_plans,
    }


def plan_v2(bundle: dict[str, Any] | TripBundle, *, all_options: bool = False) -> dict[str, Any]:
    """Compute canonical energy_plan.v2 from an indexed TripBundle or raw v2 bundle."""
    tb = bundle if isinstance(bundle, TripBundle) else load_trip_bundle(bundle)
    scope, primary_option_id, selected_options = _select_v2_options(tb, all_options=all_options)
    option_plans = [_plan_option_energy(opt) for opt in selected_options]
    return {
        "schema_version": ENERGY_PLAN_SCHEMA_VERSION_V2,
        "scope": scope,
        "primary_option_id": primary_option_id,
        "options": option_plans,
    }


def plan(bundle: dict[str, Any], *, all_options: bool = False) -> dict[str, Any]:
    if is_v2_bundle(bundle):
        return plan_v2(bundle, all_options=all_options)
    return plan_v1_energy(bundle)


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
