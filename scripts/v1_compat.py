#!/usr/bin/env python3
"""Dedicated legacy v1 compatibility adapter for Trip Bundle v2 (ADR-0001 / Spec #34).

Quarantines legacy v1 field detection, v1 vehicle field conversion, non-destructive
in-memory v1 -> v2 adaptation, and persistent v1 -> v2 upgrade behind one stdlib-only
compatibility seam so v2 core modules stay free of legacy fields and branching.
"""

from __future__ import annotations

import copy
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from trip_bundle_v2 import (  # noqa: E402
    DRIVING_MODES,
    SCHEMA_VERSION_V2,
    TRAVEL_REGION_OVERSEAS,
    derive_border_crossing,
    derive_travel_regions,
    derive_trip_border_crossing,
    infer_rental_vehicle_class,
    is_v2_bundle,
    make_money,
    normalize_place,
    validate_currency,
)

__all__ = [
    "adapt_bundle_v1_to_v2",
    "convert_v1_vehicle_to_v2",
    "find_legacy_fields_in_v2",
    "upgrade_bundle_v1_to_v2",
]

_V1_COST_INPUT_MONEY_MAP: dict[str, str] = {
    "parking_cny_per_day": "parking_per_day",
    "rental_cny_per_day": "rental_per_day",
    "local_transit_cny_per_day": "local_transit_per_day",
    "toll_cny_per_km": "toll_per_km",
    "meal_cny_per_person_day": "meal_per_person_day",
    "misc_cny": "misc",
}

_V1_OPTION_DEFS: tuple[tuple[str, str, str], ...] = (
    ("self_drive", "全程自驾", "self_drive"),
    ("hsr", "全程高铁", "hsr"),
    ("hybrid", "高铁 + 目的地租车", "hsr_rental"),
)

_V1_PASSTHROUGH_KEYS: tuple[str, ...] = (
    "inspiration_notes",
    "weather_attempts",
    "energy_plan",
    "trip_fees",
    "travel_prep",
    "generated_at",
)


def find_legacy_fields_in_v2(bundle: dict[str, Any]) -> list[str]:
    """Return paths of prohibited v1 legacy fields present in a v2 Trip Bundle."""
    if not isinstance(bundle, dict):
        return []

    violations: list[str] = []

    if "vehicle" in bundle:
        violations.append("vehicle (singular legacy field; use vehicles[])")

    for idx, route in enumerate(bundle.get("routes") or []):
        if isinstance(route, dict) and "option_ids" in route:
            violations.append(f"routes[{idx}].option_ids")

    for idx, ticket in enumerate(bundle.get("tickets") or []):
        if isinstance(ticket, dict):
            if "option_ids" in ticket:
                violations.append(f"tickets[{idx}].option_ids")
            if "train_no" in ticket:
                violations.append(f"tickets[{idx}].train_no")

    def _walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for key, val in node.items():
                child_path = f"{path}.{key}" if path else key
                if key == "amap_source_id":
                    violations.append(child_path)
                if key.endswith("_cny") or "_cny_" in key:
                    violations.append(child_path)
                _walk(val, child_path)
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                _walk(item, f"{path}[{idx}]")

    _walk(bundle, "")
    return sorted(set(violations))


def convert_v1_vehicle_to_v2(
    raw_vehicle: dict[str, Any] | None,
    currency: str = "CNY",
    *,
    vehicle_id: str | None = None,
    default_id: str = "default-vehicle",
    ownership: str | None = None,
    default_ownership: str = "owned",
    default_rental_vehicle_class: str | None = None,
    travelers: int | None = None,
    days: int | None = None,
    raw_cost_inputs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Convert a legacy v1 vehicle dict into a canonical v2 vehicles[] entry without mutating input."""
    src = raw_vehicle if isinstance(raw_vehicle, dict) else {}
    resolved_id = str(vehicle_id) if vehicle_id else str(src.get("id") or default_id)
    resolved_ownership = str(ownership) if ownership else str(src.get("ownership") or default_ownership)

    veh: dict[str, Any] = {"id": resolved_id, "ownership": resolved_ownership}
    for key, val in src.items():
        if key in ("id", "ownership"):
            continue
        if key == "fuel_price_cny_per_l":
            if val not in (None, ""):
                veh["fuel_price_per_l"] = make_money(val, currency)
        elif key == "charge_price_cny_per_kwh":
            if val not in (None, ""):
                veh["charge_price_per_kwh"] = make_money(val, currency)
        elif not key.endswith("_cny") and "_cny_" not in key:
            veh[key] = copy.deepcopy(val)

    if resolved_ownership == "rental":
        if not veh.get("vehicle_class"):
            if default_rental_vehicle_class:
                veh["vehicle_class"] = default_rental_vehicle_class
            elif travelers is not None:
                veh["vehicle_class"] = infer_rental_vehicle_class(travelers)
        if isinstance(raw_cost_inputs, dict) and raw_cost_inputs.get("rental_cny_per_day") not in (None, ""):
            veh["rental_terms"] = {
                "daily_rate": make_money(raw_cost_inputs["rental_cny_per_day"], currency),
                "rental_days": int(raw_cost_inputs.get("rental_days") or days or 1),
                "one_way_fee": None,
            }

    return veh


def _v1_price_hint_to_v2(value: Any, currency: str) -> dict[str, str]:
    text = str(value).strip()
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*[-–~]\s*(\d+(?:\.\d+)?)", text)
    if match:
        return {"min": match.group(1), "max": match.group(2), "currency": currency}
    return {"text": text, "currency": currency}


def _v1_ticket_is_return(ticket: dict[str, Any], index: int, origin_name: str) -> bool:
    tid = str(ticket.get("id") or "").lower()
    if any(token in tid for token in ("return", "back", "ret", "inbound")):
        return True
    if any(token in tid for token in ("out", "depart", "go")):
        return False
    to_station = str(ticket.get("to_station") or "")
    if origin_name and origin_name.lower() in to_station.lower() and index > 0:
        return True
    return index > 0


def _adapt_v1_trip(
    raw: dict[str, Any],
) -> tuple[dict[str, Any], str, dict[str, Any], list[dict[str, Any]], int, int]:
    raw_trip = dict(raw.get("trip") or {})
    currency = validate_currency(raw_trip.get("currency") or "CNY")

    origin_raw = raw_trip.get("origin") or "Unknown"
    dest_raw = raw_trip.get("destination") or "Unknown"
    origin_place = normalize_place(origin_raw, default_jurisdiction="CN", default_timezone="Asia/Shanghai")

    if isinstance(raw_trip.get("destinations"), list) and raw_trip["destinations"]:
        destinations = [
            normalize_place(item, default_jurisdiction="CN", default_timezone="Asia/Shanghai")
            for item in raw_trip["destinations"]
        ]
    else:
        destinations = [normalize_place(dest_raw, default_jurisdiction="CN", default_timezone="Asia/Shanghai")]

    travel_regions = derive_travel_regions([origin_place, *destinations])
    border_crossing = derive_trip_border_crossing(origin_place, destinations)

    raw_prefs = dict(raw_trip.get("preferences") or {})
    raw_compare = list(raw_prefs.get("compare_modes") or ["self_drive", "hsr", "hybrid"])
    template_map = {"hybrid": "hsr_rental"}
    v2_compare_modes: list[str] = []
    for mode in raw_compare:
        mapped = template_map.get(str(mode), str(mode))
        if mapped not in v2_compare_modes:
            v2_compare_modes.append(mapped)

    days = int(raw_trip.get("days") or len(raw.get("daily_plans") or []) or 1)
    travelers = int(raw_trip.get("travelers") or 1)
    budget_tier = raw_prefs.get("budget_tier")
    priority = raw_prefs.get("priority") or ("budget_first" if budget_tier == "economy" else "balanced")
    needs_checked_baggage = (
        bool(raw_prefs["needs_checked_baggage"])
        if raw_prefs.get("needs_checked_baggage") is not None
        else (days >= 3 or TRAVEL_REGION_OVERSEAS in travel_regions)
    )

    v2_trip = {
        **raw_trip,
        "origin": origin_place,
        "destinations": destinations,
        "destination": str(dest_raw) if isinstance(dest_raw, str) else " / ".join(d["name_zh"] for d in destinations),
        "days": days,
        "travelers": travelers,
        "rooms": int(raw_trip.get("rooms") or max(1, (travelers + 1) // 2)),
        "currency": currency,
        "travel_regions": travel_regions,
        "border_crossing": border_crossing,
        "preferences": {
            **raw_prefs,
            "compare_modes": v2_compare_modes,
            "priority": priority,
            "needs_checked_baggage": needs_checked_baggage,
        },
    }
    return v2_trip, currency, origin_place, destinations, days, travelers


def _adapt_v1_cost_inputs(raw_cost_inputs: dict[str, Any], currency: str) -> dict[str, Any]:
    v2_cost_inputs: dict[str, Any] = {}
    for key, val in raw_cost_inputs.items():
        if key in _V1_COST_INPUT_MONEY_MAP and val not in (None, ""):
            v2_cost_inputs[_V1_COST_INPUT_MONEY_MAP[key]] = make_money(val, currency)
        elif not key.endswith("_cny") and "_cny_" not in key:
            v2_cost_inputs[key] = val
    return v2_cost_inputs


def _adapt_v1_vehicles(
    raw: dict[str, Any],
    currency: str,
    *,
    travelers: int,
    days: int,
    raw_cost_inputs: dict[str, Any],
) -> list[dict[str, Any]]:
    raw_vehicle = dict(raw.get("vehicle") or {})
    routes = raw.get("routes") or []
    vehicles: list[dict[str, Any]] = []
    has_driving_route = any(isinstance(r, dict) and r.get("mode") == "driving" for r in routes)
    has_rental_route = any(isinstance(r, dict) and r.get("mode") == "rental_car" for r in routes)

    if raw_vehicle or has_driving_route:
        vehicles.append(
            convert_v1_vehicle_to_v2(
                raw_vehicle,
                currency,
                vehicle_id="default-vehicle",
                ownership="owned",
            )
        )
    if has_rental_route:
        vehicles.append(
            convert_v1_vehicle_to_v2(
                raw_vehicle,
                currency,
                vehicle_id="default-rental-vehicle",
                ownership="rental",
                travelers=travelers,
                days=days,
                raw_cost_inputs=raw_cost_inputs,
            )
        )
    return vehicles


def _adapt_v1_routes(
    raw_routes: list[Any],
    origin_place: dict[str, Any],
    first_destination: dict[str, Any],
    currency: str,
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    route_option_links: dict[str, list[str]] = {}
    v2_routes: list[dict[str, Any]] = []
    for raw_route in raw_routes:
        r_copy = dict(raw_route)
        opt_ids = list(r_copy.pop("option_ids", None) or [])
        r_id = str(r_copy.get("id") or f"route-{len(v2_routes) + 1}")
        r_copy["id"] = r_id
        route_option_links[r_id] = opt_ids

        r_origin = normalize_place(r_copy.get("origin") or origin_place["name_zh"], default_jurisdiction="CN")
        r_dest = normalize_place(r_copy.get("destination") or first_destination["name_zh"], default_jurisdiction="CN")
        r_copy["origin"] = r_origin
        r_copy["destination"] = r_dest
        r_copy["travel_regions"] = derive_travel_regions([r_origin, r_dest])

        toll_status = r_copy.get("toll_status")
        toll_cny = r_copy.pop("toll_cny", None)
        if toll_status == "missing_estimate":
            r_copy["toll"] = None
        elif toll_cny not in (None, ""):
            r_copy["toll"] = make_money(toll_cny, currency)
        else:
            r_copy.setdefault("toll", None)
        v2_routes.append(r_copy)
    return v2_routes, route_option_links


def _adapt_v1_tickets(
    raw_tickets: list[Any],
    origin_place: dict[str, Any],
    start_date_str: str,
    end_date_str: str,
    currency: str,
) -> tuple[list[dict[str, Any]], dict[str, list[str]], dict[str, bool]]:
    ticket_option_links: dict[str, list[str]] = {}
    ticket_is_return: dict[str, bool] = {}
    v2_tickets: list[dict[str, Any]] = []

    for idx, raw_ticket in enumerate(raw_tickets):
        t_copy = dict(raw_ticket)
        opt_ids = list(t_copy.pop("option_ids", None) or [])
        t_id = str(t_copy.get("id") or f"ticket-{idx + 1}")
        t_copy["id"] = t_id
        ticket_option_links[t_id] = opt_ids
        is_ret = _v1_ticket_is_return(t_copy, idx, origin_place["name_zh"])
        ticket_is_return[t_id] = is_ret

        if "train_no" in t_copy:
            t_copy["service_no"] = t_copy.pop("train_no")
        t_copy.setdefault("transport_type", "rail")

        from_st = t_copy.pop("from_station", None)
        to_st = t_copy.pop("to_station", None)
        if from_st and "origin_hub" not in t_copy:
            t_copy["origin_hub"] = normalize_place(from_st, default_jurisdiction="CN")
        if to_st and "destination_hub" not in t_copy:
            t_copy["destination_hub"] = normalize_place(to_st, default_jurisdiction="CN")

        depart_time = t_copy.pop("depart_time", None)
        arrive_time = t_copy.pop("arrive_time", None)
        ticket_date = end_date_str if is_ret else start_date_str
        if depart_time and ticket_date and "depart_at" not in t_copy:
            t_copy["depart_at"] = f"{ticket_date}T{depart_time}:00+08:00"
        if arrive_time and ticket_date and "arrive_at" not in t_copy:
            t_copy["arrive_at"] = f"{ticket_date}T{arrive_time}:00+08:00"

        if "seat_class" in t_copy and "cabin_or_class" not in t_copy:
            t_copy["cabin_or_class"] = t_copy.pop("seat_class")

        price_cny = t_copy.pop("price_cny", None)
        if price_cny not in (None, "") and "fare" not in t_copy:
            t_copy["fare"] = make_money(price_cny, currency)
        t_copy.setdefault(
            "fare_status",
            "live_exact" if t_copy.get("fare") is not None else "unavailable_schedule_only",
        )
        t_copy.setdefault("taxes_included", True)
        t_copy.setdefault("taxes_and_fees", None)
        v2_tickets.append(t_copy)

    return v2_tickets, ticket_option_links, ticket_is_return


def _synthesize_v1_transport_options(
    v2_tickets: list[dict[str, Any]],
    ticket_option_links: dict[str, list[str]],
    ticket_is_return: dict[str, bool],
    v2_routes: list[dict[str, Any]],
    route_option_links: dict[str, list[str]],
    origin_place: dict[str, Any],
    first_destination: dict[str, Any],
) -> list[dict[str, Any]]:
    transport_options: list[dict[str, Any]] = []
    for opt_id, opt_name, opt_template in _V1_OPTION_DEFS:
        outbound_legs: list[dict[str, Any]] = []
        mid_legs: list[dict[str, Any]] = []
        return_legs: list[dict[str, Any]] = []

        for ticket in v2_tickets:
            links = ticket_option_links.get(ticket["id"], [])
            if not links or opt_id in links:
                is_ret = ticket_is_return.get(ticket["id"], False)
                t_origin = ticket.get("origin_hub") or origin_place
                t_dest = ticket.get("destination_hub") or first_destination
                leg = {
                    "id": f"leg-{opt_id}-{ticket['id']}",
                    "role": "return" if is_ret else "outbound",
                    "mode": "flight" if ticket.get("transport_type") == "flight" else "rail",
                    "origin": t_origin,
                    "destination": t_dest,
                    "travel_regions": derive_travel_regions([t_origin, t_dest]),
                    "border_crossing": derive_border_crossing(t_origin, t_dest),
                    "ticket_id": ticket["id"],
                }
                (return_legs if is_ret else outbound_legs).append(leg)

        for route in v2_routes:
            links = route_option_links.get(route["id"], [])
            if not links or opt_id in links:
                is_rental = route.get("mode") == "rental_car"
                leg = {
                    "id": f"leg-{opt_id}-{route['id']}",
                    "role": "in_destination" if is_rental else "outbound",
                    "mode": route.get("mode") or "driving",
                    "origin": route["origin"],
                    "destination": route["destination"],
                    "travel_regions": route["travel_regions"],
                    "border_crossing": derive_border_crossing(route["origin"], route["destination"]),
                    "route_id": route["id"],
                    "vehicle_id": "default-rental-vehicle" if is_rental else "default-vehicle",
                }
                (mid_legs if is_rental else outbound_legs).append(leg)

        transport_options.append(
            {
                "id": opt_id,
                "name": opt_name,
                "template": opt_template,
                "applicability": "applicable",
                "legs": [*outbound_legs, *mid_legs, *return_legs],
            }
        )
    return transport_options


def _adapt_v1_hotels(raw_hotels: list[Any], currency: str) -> list[dict[str, Any]]:
    v2_hotels: list[dict[str, Any]] = []
    for raw_hotel in raw_hotels:
        h_copy = dict(raw_hotel)
        nightly = h_copy.pop("nightly_rate_cny", None)
        if nightly not in (None, "") and "nightly_rate" not in h_copy:
            h_copy["nightly_rate"] = make_money(nightly, currency)
        amap_src = h_copy.pop("amap_source_id", None)
        if amap_src and "poi_source_id" not in h_copy:
            h_copy["poi_source_id"] = amap_src
        v2_hotels.append(h_copy)
    return v2_hotels


def _adapt_v1_energy_pois(raw_pois: list[Any]) -> list[dict[str, Any]]:
    v2_energy_pois: list[dict[str, Any]] = []
    for raw_poi in raw_pois:
        p_copy = dict(raw_poi)
        if "name" in p_copy and "name_zh" not in p_copy:
            p_copy["name_zh"] = p_copy.pop("name")
        if "kind" not in p_copy:
            label_lower = str(p_copy.get("name_zh") or "").lower()
            if "charg" in label_lower or "充电" in label_lower:
                p_copy["kind"] = "charging_station"
            elif "gas" in label_lower or "加油" in label_lower:
                p_copy["kind"] = "gas_station"
            else:
                p_copy["kind"] = "service_area"
        v2_energy_pois.append(p_copy)
    return v2_energy_pois


def _append_persistent_self_drive_return(
    v2_trip: dict[str, Any],
    transport_options: list[dict[str, Any]],
    v2_routes: list[dict[str, Any]],
    v2_energy_pois: list[dict[str, Any]],
) -> None:
    is_one_way_v2 = "return_to" in v2_trip and v2_trip.get("return_to") is None
    if is_one_way_v2:
        return

    v2_routes_by_id = {str(r["id"]): r for r in v2_routes if r.get("id")}
    for opt in transport_options:
        if opt.get("template") != "self_drive":
            continue
        opt_legs = opt.get("legs") or []
        if any(leg.get("role") == "return" for leg in opt_legs):
            continue
        outbound_drive_legs = [
            leg
            for leg in opt_legs
            if leg.get("role") == "outbound" and leg.get("mode") in DRIVING_MODES and leg.get("route_id")
        ]
        if not outbound_drive_legs:
            continue
        base_leg = outbound_drive_legs[-1]
        base_route = v2_routes_by_id.get(str(base_leg["route_id"]))
        if not base_route:
            continue

        ret_route_id = f"{base_route['id']}-return"
        if ret_route_id not in v2_routes_by_id:
            ret_route = copy.deepcopy(base_route)
            ret_route["id"] = ret_route_id
            ret_route["origin"] = copy.deepcopy(base_route["destination"])
            ret_route["destination"] = copy.deepcopy(base_route["origin"])
            ret_route["travel_regions"] = derive_travel_regions([ret_route["origin"], ret_route["destination"]])
            v2_routes.append(ret_route)
            v2_routes_by_id[ret_route_id] = ret_route
            for poi in list(v2_energy_pois):
                if poi.get("route_id") == base_route["id"]:
                    poi_ret = copy.deepcopy(poi)
                    poi_ret["route_id"] = ret_route_id
                    v2_energy_pois.append(poi_ret)

        ret_route = v2_routes_by_id[ret_route_id]
        opt_legs.append(
            {
                "id": f"leg-{opt['id']}-{ret_route_id}",
                "role": "return",
                "mode": base_leg.get("mode") or "driving",
                "origin": copy.deepcopy(ret_route["origin"]),
                "destination": copy.deepcopy(ret_route["destination"]),
                "travel_regions": list(ret_route["travel_regions"]),
                "border_crossing": derive_border_crossing(ret_route["origin"], ret_route["destination"]),
                "route_id": ret_route_id,
                "vehicle_id": base_leg.get("vehicle_id") or "default-vehicle",
            }
        )


def _adapt_v1_cost_comparison(raw_cc: Any) -> dict[str, Any] | None:
    if not isinstance(raw_cc, dict):
        return None
    v2_cc = copy.deepcopy(raw_cc)
    if "currency" in v2_cc and "settlement_currency" not in v2_cc:
        v2_cc["settlement_currency"] = v2_cc.pop("currency")
    for opt in v2_cc.get("options") or []:
        if isinstance(opt, dict) and "total_cny" in opt:
            opt["total"] = opt.pop("total_cny")
    return v2_cc


def _adapt_v1_daily_plans(
    raw_daily_plans: list[Any],
    v2_hotels: list[dict[str, Any]],
    currency: str,
) -> list[dict[str, Any]]:
    hotel_by_source = {h.get("source_id"): h for h in v2_hotels if h.get("source_id")}
    hotel_by_name = {h.get("name"): h for h in v2_hotels if h.get("name")}
    v2_daily_plans: list[dict[str, Any]] = []

    for raw_day in raw_daily_plans:
        d_copy = dict(raw_day)
        d_copy.setdefault("timezone", "Asia/Shanghai")
        if "base_place" not in d_copy and d_copy.get("location"):
            d_copy["base_place"] = normalize_place(str(d_copy["location"]), default_jurisdiction="CN")

        lodging = dict(d_copy.get("lodging") or {})
        if lodging and "type" not in lodging:
            matched_hotel = hotel_by_source.get(lodging.get("source_id")) or hotel_by_name.get(lodging.get("name"))
            lname = str(lodging.get("name") or "").lower()
            if matched_hotel:
                lodging["type"] = "hotel"
                lodging["hotel_id"] = matched_hotel.get("id")
            elif any(tok in lname for tok in ("no overnight", "return", "返程", "返家")):
                lodging["type"] = "return_home"
            else:
                lodging["type"] = "self_arranged"
                lodging.setdefault("reason", str(lodging.get("name") or "Self arranged"))
        if lodging:
            d_copy["lodging"] = lodging

        v2_foods = []
        for raw_food in d_copy.get("food_recommendations") or []:
            f_copy = dict(raw_food)
            amap_src = f_copy.pop("amap_source_id", None)
            if amap_src and "poi_source_id" not in f_copy:
                f_copy["poi_source_id"] = amap_src
            hint_cny = f_copy.pop("price_hint_cny", None)
            if hint_cny not in (None, "") and "price_hint" not in f_copy:
                f_copy["price_hint"] = _v1_price_hint_to_v2(hint_cny, currency)
            v2_foods.append(f_copy)
        if "food_recommendations" in d_copy:
            d_copy["food_recommendations"] = v2_foods

        v2_daily_plans.append(d_copy)
    return v2_daily_plans


def _bind_persistent_primary_daily_plans(
    daily_plan_option_id: str | None,
    transport_options: list[dict[str, Any]],
    v2_routes: list[dict[str, Any]],
    v2_energy_pois: list[dict[str, Any]],
    v2_daily_plans: list[dict[str, Any]],
) -> None:
    if not daily_plan_option_id or not v2_daily_plans:
        return

    primary_opt = next((o for o in transport_options if o.get("id") == daily_plan_option_id), None)
    if not primary_opt:
        return

    p_legs = [leg for leg in (primary_opt.get("legs") or []) if isinstance(leg, dict) and leg.get("id")]
    p_legs_by_id = {str(leg["id"]): leg for leg in p_legs}
    p_routes_by_id = {str(r["id"]): r for r in v2_routes if r.get("id")}
    primary_driving_routes = {
        str(leg["route_id"]) for leg in p_legs if leg.get("mode") in DRIVING_MODES and leg.get("route_id")
    }
    poi_sources_by_route: dict[str, list[str]] = {}
    for poi in v2_energy_pois:
        rid = str(poi.get("route_id") or "")
        sid = str(poi.get("source_id") or "")
        if rid and sid:
            poi_sources_by_route.setdefault(rid, [])
            if sid not in poi_sources_by_route[rid]:
                poi_sources_by_route[rid].append(sid)

    outbound_ids = [
        str(leg["id"]) for leg in p_legs if leg.get("role") in ("outbound", "airport_transfer", "station_transfer")
    ]
    mid_ids = [str(leg["id"]) for leg in p_legs if leg.get("role") in ("in_destination", "intercity")]
    return_ids = [str(leg["id"]) for leg in p_legs if leg.get("role") == "return"]

    n_days = len(v2_daily_plans)
    for idx, d_copy in enumerate(v2_daily_plans):
        existing = [str(x) for x in (d_copy.get("leg_ids") or []) if str(x) in p_legs_by_id]
        assigned: list[str] = list(existing)
        if idx == 0:
            assigned.extend(outbound_ids)
        if n_days <= 2 and idx == 0:
            assigned.extend(mid_ids)
        elif n_days > 2 and idx == 1:
            assigned.extend(mid_ids)
        if idx == n_days - 1:
            assigned.extend(return_ids)
        deduped: list[str] = []
        for lid in assigned:
            if lid not in deduped:
                deduped.append(lid)
        d_copy["leg_ids"] = deduped

        day_drive_legs = [
            p_legs_by_id[lid]
            for lid in deduped
            if p_legs_by_id[lid].get("mode") in DRIVING_MODES and p_legs_by_id[lid].get("route_id")
        ]
        raw_driving = d_copy.get("driving")
        if day_drive_legs:
            target_leg = day_drive_legs[0]
            target_rid = str(target_leg["route_id"])
            target_route = p_routes_by_id.get(target_rid) or {}
            cur_rid = str(raw_driving.get("route_id") or "") if isinstance(raw_driving, dict) else ""
            if cur_rid not in primary_driving_routes:
                orig_name = (target_route.get("origin") or {}).get("name_zh", "")
                dest_name = (target_route.get("destination") or {}).get("name_zh", "")
                dist_km = target_route.get("distance_km", "")
                dur_min = target_route.get("duration_min", "")
                d_copy["driving"] = {
                    "summary": f"{orig_name} to {dest_name}, {dist_km} km, about {dur_min} min.",
                    "route_id": target_rid,
                }
                e_sources = poi_sources_by_route.get(target_rid) or (
                    [str(target_route["source_id"])] if target_route.get("source_id") else []
                )
                if isinstance(d_copy.get("energy"), dict):
                    d_copy["energy"] = {
                        **d_copy["energy"],
                        "source_ids": e_sources or list(d_copy["energy"].get("source_ids") or []),
                    }
        elif isinstance(raw_driving, dict):
            cur_rid = str(raw_driving.get("route_id") or "")
            if cur_rid and cur_rid not in primary_driving_routes:
                d_copy.pop("driving", None)
                d_copy.pop("energy", None)

        lodging = d_copy.get("lodging")
        if isinstance(lodging, dict) and lodging.get("type") == "return_home":
            if not (lodging.get("leg_id") or lodging.get("ticket_id") or lodging.get("route_id")):
                ret_candidates = (
                    [p_legs_by_id[lid] for lid in deduped if p_legs_by_id[lid].get("role") == "return"]
                    or [leg for leg in p_legs if leg.get("role") == "return"]
                    or p_legs
                )
                if ret_candidates:
                    ref_leg = ret_candidates[-1]
                    lodging["leg_id"] = ref_leg["id"]
                    if ref_leg.get("route_id"):
                        lodging["route_id"] = ref_leg["route_id"]
                    elif ref_leg.get("ticket_id"):
                        lodging["ticket_id"] = ref_leg["ticket_id"]


def adapt_bundle_v1_to_v2(
    bundle: dict[str, Any],
    *,
    persistent_upgrade: bool = False,
) -> dict[str, Any]:
    """Non-destructively adapt an unversioned/v1 Trip Bundle into canonical trip_bundle.v2 in memory.

    Never mutates the input dictionary. If already `trip_bundle.v2`, returns a deep copy.
    """
    if is_v2_bundle(bundle):
        return copy.deepcopy(bundle)

    raw = copy.deepcopy(bundle)
    raw_trip = dict(raw.get("trip") or {})
    v2_trip, currency, origin_place, destinations, days, travelers = _adapt_v1_trip(raw)

    raw_cost_inputs = dict(raw.get("cost_inputs") or {})
    v2_cost_inputs = _adapt_v1_cost_inputs(raw_cost_inputs, currency)
    vehicles = _adapt_v1_vehicles(
        raw,
        currency,
        travelers=travelers,
        days=days,
        raw_cost_inputs=raw_cost_inputs,
    )
    v2_routes, route_option_links = _adapt_v1_routes(
        list(raw.get("routes") or []),
        origin_place,
        destinations[0],
        currency,
    )
    start_date_str = str(raw_trip.get("start_date") or "")
    end_date_str = str(raw_trip.get("end_date") or start_date_str)
    v2_tickets, ticket_option_links, ticket_is_return = _adapt_v1_tickets(
        list(raw.get("tickets") or []),
        origin_place,
        start_date_str,
        end_date_str,
        currency,
    )
    transport_options = _synthesize_v1_transport_options(
        v2_tickets,
        ticket_option_links,
        ticket_is_return,
        v2_routes,
        route_option_links,
        origin_place,
        destinations[0],
    )
    v2_hotels = _adapt_v1_hotels(list(raw.get("hotels") or []), currency)
    v2_energy_pois = _adapt_v1_energy_pois(list(raw.get("energy_pois") or []))

    if persistent_upgrade:
        _append_persistent_self_drive_return(v2_trip, transport_options, v2_routes, v2_energy_pois)

    v2_cost_comparison = _adapt_v1_cost_comparison(raw.get("cost_comparison"))
    daily_plan_option_id = (
        raw.get("daily_plan_option_id")
        or (v2_cost_comparison or {}).get("recommended_option_id")
        or (transport_options[0]["id"] if transport_options else None)
    )
    v2_daily_plans = _adapt_v1_daily_plans(list(raw.get("daily_plans") or []), v2_hotels, currency)

    if persistent_upgrade:
        _bind_persistent_primary_daily_plans(
            daily_plan_option_id,
            transport_options,
            v2_routes,
            v2_energy_pois,
            v2_daily_plans,
        )

    adapted: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION_V2,
        "trip": v2_trip,
        "vehicles": vehicles,
        "routes": v2_routes,
        "tickets": v2_tickets,
        "hotels": v2_hotels,
        "fx_rates": list(raw.get("fx_rates") or []),
        "transport_options": transport_options,
        "daily_plan_option_id": daily_plan_option_id,
        "daily_plans": v2_daily_plans,
        "risks": list(raw.get("risks") or []),
        "sources": list(raw.get("sources") or []),
    }
    if v2_cost_inputs:
        adapted["cost_inputs"] = v2_cost_inputs
    if v2_energy_pois:
        adapted["energy_pois"] = v2_energy_pois
    if v2_cost_comparison is not None:
        adapted["cost_comparison"] = v2_cost_comparison
    for passthrough in _V1_PASSTHROUGH_KEYS:
        if passthrough in raw:
            adapted[passthrough] = raw[passthrough]
    return adapted


def upgrade_bundle_v1_to_v2(bundle: dict[str, Any]) -> dict[str, Any]:
    """Explicitly convert a v1 Trip Bundle into a schema-valid persisted trip_bundle.v2."""
    return adapt_bundle_v1_to_v2(bundle, persistent_upgrade=True)
