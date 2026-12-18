#!/usr/bin/env python3
"""Dedicated legacy v1 compatibility adapter for Trip Bundle v2 (ADR-0001 / Spec #34).

Quarantines legacy v1 field detection, v1 vehicle field conversion, non-destructive
in-memory v1 -> v2 adaptation, and persistent v1 -> v2 upgrade behind one stdlib-only
compatibility seam so v2 core modules stay free of legacy fields and branching.
"""

from __future__ import annotations

import copy
import math
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from provider_registry import provider_aliases, resolve_provider  # noqa: E402
from trip_bundle_v2 import (  # noqa: E402
    DRIVING_MODES,
    RISK_ENERGY_POI_UNAVAILABLE,
    RISK_WEATHER_WEB_FALLBACK,
    SCHEMA_VERSION_V2,
    TRAVEL_REGION_OVERSEAS,
    collect_v2_source_refs,
    derive_border_crossing,
    derive_travel_regions,
    derive_trip_border_crossing,
    infer_rental_vehicle_class,
    is_v2_bundle,
    make_money,
    normalize_place,
    parse_money,
    validate_currency,
)

__all__ = [
    "adapt_bundle_v1_to_v2",
    "convert_v1_vehicle_to_v2",
    "find_legacy_fields_in_v2",
    "upgrade_bundle_v1_to_v2",
    "validate_v1_bundle",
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

    raw_routes = bundle.get("routes")
    if isinstance(raw_routes, list):
        for idx, route in enumerate(raw_routes):
            if isinstance(route, dict) and "option_ids" in route:
                violations.append(f"routes[{idx}].option_ids")

    raw_tickets = bundle.get("tickets")
    if isinstance(raw_tickets, list):
        for idx, ticket in enumerate(raw_tickets):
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


# ===========================================================================
# Legacy v1 Trip Bundle validation (Issue #39 — quarantined from core v2)
# ===========================================================================

_V1_WEATHER_COVERAGE_STATUSES: frozenset[str] = frozenset({"exact", "fallback_unavailable", "stale_reference"})
_V1_FINAL_WEATHER_COVERAGE_STATUSES: frozenset[str] = frozenset({"exact", "fallback_unavailable"})
_V1_TOLL_STATUSES: frozenset[str] = frozenset({"provided", "confirmed_zero", "missing_estimate"})


def _v1_resolved_provider_id(source_by_id: dict[str, dict[str, Any]], source_id: str | None) -> str | None:
    if not source_id:
        return None
    src = source_by_id.get(str(source_id))
    if not isinstance(src, dict):
        return None
    raw = str(src.get("provider_id") or src.get("provider") or "").strip()
    if not raw:
        return None
    res = resolve_provider(raw)
    return str(res["provider_id"]) if res["status"] == "allowed" else None


def _v1_source_covers_date(
    source_by_id: dict[str, dict[str, Any]],
    source_id: str | None,
    forecast_date: str | None,
) -> bool:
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


def _v1_text_mentions_provider(text_lower: str, target_pid: str) -> bool:
    aliases = provider_aliases(target_pid)
    return any(alias in text_lower for alias in aliases if len(alias) >= 2)


def _v1_attempt_matches_provider(attempt: dict[str, Any], target_pid: str, day_date_str: str) -> bool:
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
    if resolve_provider(raw).get("provider_id") == target_pid:
        return True
    return _v1_text_mentions_provider(raw.lower(), target_pid)


def _v1_has_weather_fallback_risk(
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
        if all(any(_v1_text_mentions_provider(text, pid) for pid in group) for group in required_provider_groups):
            return True
    return False


def _v1_has_risk(adapted: dict[str, Any], code: str, route_id: str | None = None) -> bool:
    for risk in adapted.get("risks", []):
        if not isinstance(risk, dict):
            continue
        if risk.get("code") != code:
            continue
        if route_id is None or risk.get("route_id") == route_id:
            return True
    return False


def _v1_mandatory_energy_stop_count(route: dict[str, Any], vehicle: dict[str, Any]) -> int:
    usable = vehicle.get("usable_range_km")
    if usable in (None, "", 0):
        return 0
    reserve = float(vehicle.get("reserve_ratio", 0.2))
    practical = float(usable) * (1 - reserve)
    if practical <= 0:
        return 0
    return max(0, math.ceil(float(route.get("distance_km") or 0) / practical) - 1)


def _v1_vehicle_has_cost_fallback(vehicle: dict[str, Any]) -> bool:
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


def _validate_v1_daily_plans(
    daily: list[dict[str, Any]],
    expected_days: int | None,
    source_by_id: dict[str, dict[str, Any]],
    risks: list[dict[str, Any]],
    weather_attempts: list[dict[str, Any]],
    errors: list[str],
) -> None:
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
        elif coverage_status not in _V1_WEATHER_COVERAGE_STATUSES:
            errors.append(f"{prefix}.weather.coverage_status is invalid")
        elif coverage_status not in _V1_FINAL_WEATHER_COVERAGE_STATUSES:
            errors.append(f"{prefix}.weather.coverage_status cannot be used as final daily weather")

        w_sid = weather.get("source_id")
        w_pid = _v1_resolved_provider_id(source_by_id, w_sid)
        day_date_str = str(day.get("date") or "")
        if not w_sid:
            errors.append(f"{prefix}.weather.source_id is required")
        elif w_pid not in {"amap", "wttr", "web_fallback"}:
            errors.append(f"{prefix}.weather.source_id must point to an Amap, wttr, or web fallback source")
        elif w_pid in {"amap", "wttr"}:
            if coverage_status and coverage_status != "exact":
                errors.append(f"{prefix}.weather.coverage_status must be exact for Amap or wttr weather")
            if forecast_date and not _v1_source_covers_date(source_by_id, w_sid, str(forecast_date)):
                errors.append(f"{prefix}.weather.source_id does not cover {forecast_date}")
        elif w_pid == "web_fallback":
            if not _v1_has_weather_fallback_risk(risks, day_date_str, [("amap",), ("wttr",)]):
                errors.append(
                    f"{prefix}.weather.source_id uses web fallback but risks lacks {RISK_WEATHER_WEB_FALLBACK} "
                    "with Amap and wttr failure details"
                )
            elif not (
                any(_v1_attempt_matches_provider(att, "amap", day_date_str) for att in weather_attempts)
                and any(_v1_attempt_matches_provider(att, "wttr", day_date_str) for att in weather_attempts)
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
                        elif _v1_resolved_provider_id(source_by_id, poi_sid) != "amap":
                            errors.append(f"{item_prefix}.amap_source_id must point to an Amap source")


def _validate_v1_driving_and_energy(
    adapted: dict[str, Any],
    daily: list[dict[str, Any]],
    adapted_routes: list[dict[str, Any]],
    source_by_id: dict[str, dict[str, Any]],
    errors: list[str],
) -> None:
    driving_routes = [r for r in adapted_routes if r.get("mode") in DRIVING_MODES]
    driving_route_ids = {r.get("id") for r in driving_routes if r.get("id")}
    referenced_route_ids = {
        (day.get("driving") or {}).get("route_id")
        for day in daily
        if (day.get("driving") or {}).get("route_id")
    }
    primary_vehicle = (adapted.get("vehicles") or [{}])[0] if adapted.get("vehicles") else {}

    if driving_routes:
        if not primary_vehicle.get("model") and not _v1_vehicle_has_cost_fallback(primary_vehicle):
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
                if _v1_resolved_provider_id(source_by_id, sid) != "amap":
                    errors.append(f"{prefix}.energy.source_ids must point to Amap sources")
        missing_route_refs = sorted(str(rid) for rid in driving_route_ids - referenced_route_ids)
        if missing_route_refs:
            errors.append("driving routes not referenced by daily plans: " + ", ".join(missing_route_refs))

    energy_plan_by_route = {
        item.get("route_id"): item
        for item in (adapted.get("energy_plan") or [])
        if isinstance(item, dict)
    }
    for route in driving_routes:
        required_stops = _v1_mandatory_energy_stop_count(route, primary_vehicle)
        if required_stops <= 0:
            continue
        route_id = route.get("id")
        plan = energy_plan_by_route.get(route_id)
        if not plan and not _v1_has_risk(adapted, RISK_ENERGY_POI_UNAVAILABLE, route_id):
            errors.append(f"energy_plan missing mandatory-stop result for route {route_id}")
            continue
        for stop_index, stop in enumerate((plan or {}).get("stops", []), start=1):
            poi = stop.get("poi") or {}
            if stop.get("status") == "needs_amap_poi_search" and not _v1_has_risk(
                adapted, RISK_ENERGY_POI_UNAVAILABLE, route_id
            ):
                errors.append(f"energy_plan[{route_id}].stops[{stop_index}] needs Amap POI or unavailable-data risk")
            if poi and poi.get("source_id") and _v1_resolved_provider_id(source_by_id, poi.get("source_id")) != "amap":
                errors.append(f"energy_plan[{route_id}].stops[{stop_index}].poi.source_id must point to an Amap source")


def _validate_v1_facts_and_sources(
    adapted: dict[str, Any],
    daily: list[dict[str, Any]],
    adapted_routes: list[dict[str, Any]],
    source_by_id: dict[str, dict[str, Any]],
    risks: list[dict[str, Any]],
    errors: list[str],
) -> None:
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
            if _v1_resolved_provider_id(source_by_id, route.get("source_id")) != "amap":
                errors.append(f"{prefix}.source_id must point to an Amap source")
        if r_mode in DRIVING_MODES:
            toll_status = route.get("toll_status")
            toll_obj = route.get("toll")
            if toll_status not in _V1_TOLL_STATUSES:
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
        elif _v1_resolved_provider_id(source_by_id, ticket.get("source_id")) != "12306":
            errors.append(f"{prefix}.source_id must point to a 12306 source")

    for hotel in adapted_hotels:
        prefix = f"hotels[{hotel.get('id', '<unknown>')}]"
        if not hotel.get("source_id"):
            errors.append(f"{prefix}.source_id is required for the price or booking source")
        poi_sid = hotel.get("poi_source_id")
        if not poi_sid:
            errors.append(f"{prefix}.amap_source_id is required for Amap lodging confirmation")
        elif _v1_resolved_provider_id(source_by_id, poi_sid) != "amap":
            errors.append(f"{prefix}.amap_source_id must point to an Amap source")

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


def validate_v1_bundle(bundle: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    """Validate an unversioned or trip_bundle.v1 bundle non-destructively via adapt_bundle_v1_to_v2."""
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
        start = date.fromisoformat(str(trip.get("start_date")))
        end = date.fromisoformat(str(trip.get("end_date")))
        expected_days = (end - start).days + 1
        if expected_days <= 0:
            errors.append("trip.end_date must be on or after start_date")
    except Exception:
        expected_days = None
        errors.append("trip.start_date and trip.end_date must be YYYY-MM-DD")

    daily = adapted.get("daily_plans") or []
    adapted_routes = [r for r in (adapted.get("routes") or []) if isinstance(r, dict)]

    _validate_v1_daily_plans(daily, expected_days, source_by_id, risks, weather_attempts, errors)
    _validate_v1_driving_and_energy(adapted, daily, adapted_routes, source_by_id, errors)
    _validate_v1_facts_and_sources(adapted, daily, adapted_routes, source_by_id, risks, errors)
    return errors, []
