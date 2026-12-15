#!/usr/bin/env python3
"""Normalize a minimal or structured travel request into a Trip Bundle v1 or v2 skeleton."""

from __future__ import annotations

import argparse
import copy
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from trip_bundle_v2 import (  # noqa: E402
    PREFERENCE_PROFILES,
    SCHEMA_VERSION_V2,
    TRAVEL_REGION_OVERSEAS,
    VEHICLE_CLASSES,
    derive_travel_regions,
    derive_trip_border_crossing,
    derive_trip_topology,
    infer_rental_vehicle_class,
    make_money,
    normalize_place,
    validate_currency,
)


def load_json(path: str) -> dict[str, Any]:
    if path == "-":
        return json.load(sys.stdin)
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def parse_date(value: str, field: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field} must be YYYY-MM-DD, got {value!r}") from exc


def is_v2_request(raw: dict[str, Any], schema: str = "auto") -> bool:
    if schema == "v2":
        return True
    if schema == "v1":
        return False
    trip = raw.get("trip") if isinstance(raw.get("trip"), dict) else raw
    if raw.get("schema_version") == SCHEMA_VERSION_V2:
        return True
    if isinstance(trip, dict):
        if isinstance(trip.get("origin"), dict):
            return True
        if trip.get("destinations") is not None:
            return True
    return False


def _normalize_v1(raw: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    trip = dict(raw.get("trip") or raw)
    required = ["origin", "destination", "start_date", "end_date", "travelers"]
    missing = [key for key in required if trip.get(key) in (None, "")]
    if missing:
        raise ValueError("missing required trip fields: " + ", ".join(missing))

    start = parse_date(str(trip["start_date"]), "start_date")
    end = parse_date(str(trip["end_date"]), "end_date")
    if end < start:
        raise ValueError("end_date must be on or after start_date")

    travelers = int(trip["travelers"])
    if travelers <= 0:
        raise ValueError("travelers must be positive")

    rooms_derived = trip.get("rooms") in (None, "")
    rooms = int(trip.get("rooms") or max(1, (travelers + 1) // 2))
    compare_modes = trip.get("preferences", {}).get("compare_modes") or [
        "self_drive",
        "hsr",
        "hybrid",
    ]
    days = (end - start).days + 1
    currency = trip.get("currency", "CNY")

    normalized = {
        "trip": {
            "title": trip.get(
                "title",
                f"{trip['origin']} to {trip['destination']} travel plan",
            ),
            "origin": trip["origin"],
            "destination": trip["destination"],
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "days": days,
            "travelers": travelers,
            "rooms": rooms,
            "currency": currency,
            "preferences": {
                **dict(trip.get("preferences") or {}),
                "compare_modes": compare_modes,
            },
        },
        "vehicle": raw.get("vehicle") or {},
        "routes": raw.get("routes") or [],
        "tickets": raw.get("tickets") or [],
        "hotels": raw.get("hotels") or [],
        "daily_plans": raw.get("daily_plans") or [],
        "risks": raw.get("risks") or [],
        "sources": raw.get("sources") or [],
        "generated_at": raw.get("generated_at") or datetime.now().astimezone().isoformat(),
    }
    meta = {
        "schema_version": "trip_bundle.v1",
        "days": days,
        "travelers": travelers,
        "rooms": rooms,
        "rooms_derived": rooms_derived,
        "settlement_currency": currency,
    }
    return normalized, meta


def _convert_vehicle_for_v2(raw_vehicle: dict[str, Any], currency: str) -> dict[str, Any]:
    veh: dict[str, Any] = {"id": str(raw_vehicle.get("id") or "default-vehicle")}
    veh["ownership"] = str(raw_vehicle.get("ownership") or "owned")
    for key, val in raw_vehicle.items():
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
    return veh


def _normalize_v2(raw: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    trip = dict(raw.get("trip") or raw)

    missing: list[str] = []
    if trip.get("origin") in (None, ""):
        missing.append("origin")
    has_destinations = isinstance(trip.get("destinations"), list) and len(trip["destinations"]) > 0
    has_destination = trip.get("destination") not in (None, "")
    if not has_destinations and not has_destination:
        missing.append("destinations")
    for key in ("start_date", "end_date", "travelers"):
        if trip.get(key) in (None, ""):
            missing.append(key)
    if missing:
        raise ValueError("missing required trip fields: " + ", ".join(missing))

    start = parse_date(str(trip["start_date"]), "start_date")
    end = parse_date(str(trip["end_date"]), "end_date")
    if end < start:
        raise ValueError("end_date must be on or after start_date")

    travelers = int(trip["travelers"])
    if travelers <= 0:
        raise ValueError("travelers must be positive")

    days = (end - start).days + 1
    rooms_derived = trip.get("rooms") in (None, "")
    rooms = max(1, (travelers + 1) // 2) if rooms_derived else int(trip["rooms"])
    if rooms <= 0:
        raise ValueError("rooms must be positive")

    currency = validate_currency(trip.get("currency") or "CNY")

    auto_filled_timezones: list[str] = []

    raw_origin = trip["origin"]
    if isinstance(raw_origin, str) or (isinstance(raw_origin, dict) and raw_origin.get("timezone") in (None, "")):
        auto_filled_timezones.append("origin")
    origin_place = normalize_place(
        raw_origin,
        default_jurisdiction="CN" if isinstance(raw_origin, str) else None,
        default_timezone="Asia/Shanghai" if isinstance(raw_origin, str) else None,
    )

    raw_dests = trip["destinations"] if has_destinations else [trip["destination"]]
    destinations: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_dests):
        if isinstance(item, str) or (isinstance(item, dict) and item.get("timezone") in (None, "")):
            auto_filled_timezones.append(f"destinations[{idx}]")
        destinations.append(
            normalize_place(
                item,
                default_jurisdiction="CN" if isinstance(item, str) else None,
                default_timezone="Asia/Shanghai" if isinstance(item, str) else None,
            )
        )

    has_return_to_key = "return_to" in trip
    topo_kwargs: dict[str, Any] = {}
    return_place_val: Any = None
    if has_return_to_key:
        raw_return_to = trip.get("return_to")
        if raw_return_to is None:
            return_place_val = None
        else:
            if isinstance(raw_return_to, str) or (
                isinstance(raw_return_to, dict) and raw_return_to.get("timezone") in (None, "")
            ):
                auto_filled_timezones.append("return_to")
            return_place_val = normalize_place(
                raw_return_to,
                default_jurisdiction="CN" if isinstance(raw_return_to, str) else None,
                default_timezone="Asia/Shanghai" if isinstance(raw_return_to, str) else None,
            )
        topo_kwargs["return_to"] = return_place_val

    topology = derive_trip_topology(origin_place, destinations, **topo_kwargs)
    travel_regions = derive_travel_regions(topology["ordered_places"])

    if isinstance(trip.get("border_crossing"), dict) and trip["border_crossing"].get("override_reason"):
        border_crossing = copy.deepcopy(trip["border_crossing"])
    else:
        border_crossing = derive_trip_border_crossing(origin_place, destinations, **topo_kwargs)

    raw_prefs = dict(trip.get("preferences") or {})
    budget_tier = raw_prefs.get("budget_tier")

    priority_derived = raw_prefs.get("priority") in (None, "")
    if priority_derived:
        priority = "budget_first" if str(budget_tier or "").strip().lower() == "economy" else "balanced"
    else:
        priority = str(raw_prefs["priority"]).strip()
        if priority not in PREFERENCE_PROFILES:
            raise ValueError(f"preferences.priority must be one of {PREFERENCE_PROFILES}, got {priority!r}")

    baggage_derived = raw_prefs.get("needs_checked_baggage") is None
    if baggage_derived:
        needs_checked_baggage = bool(days >= 3 or TRAVEL_REGION_OVERSEAS in travel_regions)
    else:
        needs_checked_baggage = bool(raw_prefs["needs_checked_baggage"])

    bulky_luggage = bool(raw_prefs.get("bulky_luggage") or trip.get("bulky_luggage"))
    explicit_vclass = raw_prefs.get("rental_vehicle_class")
    vclass_derived = explicit_vclass in (None, "")
    if vclass_derived:
        rental_vehicle_class = infer_rental_vehicle_class(travelers, bulky_luggage=bulky_luggage)
    else:
        rental_vehicle_class = str(explicit_vclass).strip().lower()
        if rental_vehicle_class not in VEHICLE_CLASSES:
            raise ValueError(
                f"preferences.rental_vehicle_class must be one of {VEHICLE_CLASSES}, got {rental_vehicle_class!r}"
            )

    clean_prefs: dict[str, Any] = {}
    for key, val in raw_prefs.items():
        if key in ("bulky_luggage",):
            continue
        clean_prefs[key] = copy.deepcopy(val)
    clean_prefs["priority"] = priority
    clean_prefs["needs_checked_baggage"] = needs_checked_baggage
    clean_prefs["rental_vehicle_class"] = rental_vehicle_class

    destination_summary = str(trip.get("destination") or topology["destination_summary"])
    title = str(
        trip.get("title") or f"{origin_place['name_zh']}至{destination_summary}{days}日旅行方案"
    )

    v2_trip: dict[str, Any] = {
        "title": title,
        "origin": origin_place,
        "destinations": destinations,
        "destination": destination_summary,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "days": days,
        "travelers": travelers,
        "rooms": rooms,
        "currency": currency,
        "travel_regions": travel_regions,
        "border_crossing": border_crossing,
        "preferences": clean_prefs,
    }
    if has_return_to_key:
        v2_trip["return_to"] = return_place_val
    if isinstance(trip.get("traveler_documents"), dict):
        v2_trip["traveler_documents"] = copy.deepcopy(trip["traveler_documents"])

    vehicles: list[dict[str, Any]] = []
    if isinstance(raw.get("vehicles"), list):
        for veh in raw["vehicles"]:
            if isinstance(veh, dict):
                v_copy = _convert_vehicle_for_v2(veh, currency)
                if v_copy.get("ownership") == "rental" and not v_copy.get("vehicle_class"):
                    v_copy["vehicle_class"] = rental_vehicle_class
                vehicles.append(v_copy)
    elif isinstance(raw.get("vehicle"), dict) and raw["vehicle"]:
        vehicles.append(_convert_vehicle_for_v2(raw["vehicle"], currency))

    skeleton: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION_V2,
        "trip": v2_trip,
        "vehicles": vehicles,
        "routes": copy.deepcopy(raw.get("routes") or []),
        "tickets": copy.deepcopy(raw.get("tickets") or []),
        "hotels": copy.deepcopy(raw.get("hotels") or []),
        "fx_rates": copy.deepcopy(raw.get("fx_rates") or []),
        "transport_options": copy.deepcopy(raw.get("transport_options") or []),
        "daily_plans": copy.deepcopy(raw.get("daily_plans") or []),
        "risks": copy.deepcopy(raw.get("risks") or []),
        "sources": copy.deepcopy(raw.get("sources") or []),
        "generated_at": raw.get("generated_at") or datetime.now().astimezone().isoformat(),
    }
    for optional_key in ("cost_inputs", "trip_fees", "travel_prep", "energy_pois"):
        if raw.get(optional_key) is not None:
            skeleton[optional_key] = copy.deepcopy(raw[optional_key])

    requires_travel_prep = (
        TRAVEL_REGION_OVERSEAS in travel_regions or border_crossing["type"] != "none"
    )
    meta = {
        "schema_version": SCHEMA_VERSION_V2,
        "trip_type": topology["trip_type"],
        "is_multi_city": topology["is_multi_city"],
        "days": days,
        "travelers": travelers,
        "rooms": rooms,
        "rooms_derived": rooms_derived,
        "travel_regions": travel_regions,
        "border_crossing": border_crossing,
        "settlement_currency": currency,
        "priority": priority,
        "priority_derived": priority_derived,
        "needs_checked_baggage": needs_checked_baggage,
        "needs_checked_baggage_derived": baggage_derived,
        "default_rental_vehicle_class": rental_vehicle_class,
        "default_rental_vehicle_class_derived": vclass_derived,
        "auto_filled_timezones": auto_filled_timezones,
        "requires_travel_prep": requires_travel_prep,
    }
    return skeleton, meta


def normalize_with_meta(raw: dict[str, Any], *, schema: str = "auto") -> tuple[dict[str, Any], dict[str, Any]]:
    if is_v2_request(raw, schema=schema):
        return _normalize_v2(raw)
    return _normalize_v1(raw)


def normalize(raw: dict[str, Any], *, schema: str = "auto") -> dict[str, Any]:
    normalized, _meta = normalize_with_meta(raw, schema=schema)
    return normalized


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="request JSON path, or - for stdin")
    parser.add_argument("--output", "-o", help="write normalized JSON to this path")
    parser.add_argument(
        "--schema",
        choices=["auto", "v1", "v2"],
        default="auto",
        help="target schema version (default: auto-detect v2 from structured Place/destinations, else v1)",
    )
    parser.add_argument(
        "--inspect-meta",
        action="store_true",
        help="print derived metadata summary to stdout without adding transient fields to persisted output",
    )
    parser.add_argument("--pretty", action="store_true", help="pretty-print JSON")
    args = parser.parse_args(argv)

    try:
        normalized, meta = normalize_with_meta(load_json(args.input), schema=args.schema)
    except Exception as exc:  # noqa: BLE001 - CLI should print concise failures.
        print(f"error: {exc}", file=sys.stderr)
        return 1

    indent = 2 if args.pretty else None
    if args.output:
        text = json.dumps(normalized, ensure_ascii=False, indent=indent, sort_keys=True)
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
        if args.inspect_meta:
            print(json.dumps(meta, ensure_ascii=False, indent=indent, sort_keys=True))
    else:
        payload = meta if args.inspect_meta else normalized
        print(json.dumps(payload, ensure_ascii=False, indent=indent, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
