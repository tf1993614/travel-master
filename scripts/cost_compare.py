#!/usr/bin/env python3
"""Compute deterministic travel option cost comparisons."""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any


OPTION_IDS = ["self_drive", "hsr", "hybrid"]
TOLL_EXACT_STATUSES = {"provided", "confirmed_zero"}
TOLL_ESTIMATE_STATUS = "missing_estimate"


def money(value: Any) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    return Decimal(str(value))


def q2(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def applies(item: dict[str, Any], option_id: str) -> bool:
    ids = item.get("option_ids")
    return not ids or option_id in ids


def vehicle_energy_cost(distance_km: Decimal, vehicle: dict[str, Any]) -> tuple[Decimal, list[str], bool]:
    assumptions: list[str] = []
    fuel_consumption = vehicle.get("fuel_consumption_l_per_100km")
    fuel_price = vehicle.get("fuel_price_cny_per_l")
    charge_consumption = vehicle.get("charge_consumption_kwh_per_100km")
    charge_price = vehicle.get("charge_price_cny_per_kwh")

    if fuel_consumption is not None and fuel_price is not None:
        assumptions.append(
            f"Fuel cost uses {fuel_consumption} L/100km at {fuel_price} CNY/L."
        )
        return distance_km / Decimal("100") * money(fuel_consumption) * money(fuel_price), assumptions, True

    if charge_consumption is not None and charge_price is not None:
        assumptions.append(
            f"Charging cost uses {charge_consumption} kWh/100km at {charge_price} CNY/kWh."
        )
        return distance_km / Decimal("100") * money(charge_consumption) * money(charge_price), assumptions, True

    assumptions.append("Driving energy cost is incomplete because consumption or unit price is missing.")
    return Decimal("0"), assumptions, False


def applicable_routes(bundle: dict[str, Any], option_id: str, modes: set[str]) -> list[dict[str, Any]]:
    return [
        route
        for route in bundle.get("routes", [])
        if applies(route, option_id) and route.get("mode") in modes
    ]


def applicable_tickets(bundle: dict[str, Any], option_id: str) -> list[dict[str, Any]]:
    return [ticket for ticket in bundle.get("tickets", []) if applies(ticket, option_id)]


def route_day_count(bundle: dict[str, Any], routes: list[dict[str, Any]]) -> int:
    route_ids = {route.get("id") for route in routes if route.get("id")}
    if not route_ids:
        return 0
    count = 0
    for day in bundle.get("daily_plans", []):
        route_id = (day.get("driving") or {}).get("route_id")
        if route_id in route_ids:
            count += 1
    return count


def route_toll_cost(
    route: dict[str, Any],
    distance: Decimal,
    cost_inputs: dict[str, Any],
) -> tuple[Decimal, list[str], bool]:
    status = str(route.get("toll_status") or "").strip()
    assumptions: list[str] = []

    if status in TOLL_EXACT_STATUSES:
        if route.get("toll_cny") in (None, ""):
            assumptions.append("Toll cost is missing for at least one driving route.")
            return Decimal("0"), assumptions, False
        return money(route.get("toll_cny")), assumptions, True

    if status == TOLL_ESTIMATE_STATUS:
        if cost_inputs.get("toll_cny_per_km") is not None:
            assumptions.append(
                f"Toll estimate uses {cost_inputs.get('toll_cny_per_km')} CNY/km where exact toll is missing."
            )
            return distance * money(cost_inputs.get("toll_cny_per_km")), assumptions, True
        if distance:
            assumptions.append("Toll cost is missing for at least one driving route.")
            return Decimal("0"), assumptions, False
        return Decimal("0"), assumptions, True

    # Backward compatibility for bundles created before toll_status existed.
    if route.get("toll_cny") not in (None, ""):
        return money(route.get("toll_cny")), assumptions, True
    if cost_inputs.get("toll_cny_per_km") is not None:
        assumptions.append(
            f"Toll estimate uses {cost_inputs.get('toll_cny_per_km')} CNY/km where exact toll is missing."
        )
        return distance * money(cost_inputs.get("toll_cny_per_km")), assumptions, True
    if distance:
        assumptions.append("Toll cost is missing for at least one driving route.")
        return Decimal("0"), assumptions, False
    return Decimal("0"), assumptions, True


def compute_option(bundle: dict[str, Any], option_id: str) -> dict[str, Any]:
    trip = bundle.get("trip", {})
    vehicle = bundle.get("vehicle", {})
    cost_inputs = bundle.get("cost_inputs", {})
    travelers = int(trip.get("travelers") or 1)
    days = int(trip.get("days") or max(1, len(bundle.get("daily_plans", [])) or 1))
    components: dict[str, Decimal] = {
        "tickets": Decimal("0"),
        "hotels": Decimal("0"),
        "driving_energy": Decimal("0"),
        "tolls": Decimal("0"),
        "parking": Decimal("0"),
        "rental": Decimal("0"),
        "local_transit": Decimal("0"),
        "meals": Decimal("0"),
        "misc": Decimal("0"),
    }
    assumptions: list[str] = []
    missing_required: list[str] = []
    status = "complete"

    tickets = applicable_tickets(bundle, option_id)
    for ticket in tickets:
        count = int(ticket.get("count") or travelers)
        price = money(ticket.get("price_cny"))
        if price <= 0:
            missing_required.append(f"{option_id} ticket {ticket.get('id', '<unknown>')} price")
        components["tickets"] += price * count

    for hotel in bundle.get("hotels", []):
        if applies(hotel, option_id):
            nights = int(hotel.get("nights") or 1)
            rooms = int(hotel.get("rooms") or trip.get("rooms") or 1)
            components["hotels"] += money(hotel.get("nightly_rate_cny")) * nights * rooms

    route_modes = {"driving", "rental_car"}
    driving_routes = applicable_routes(bundle, option_id, route_modes)
    driving_distance = Decimal("0")
    for route in driving_routes:
        distance = money(route.get("distance_km"))
        if distance <= 0:
            missing_required.append(f"{option_id} route {route.get('id', '<unknown>')} distance")
        driving_distance += distance
        toll_cost, toll_assumptions, toll_complete = route_toll_cost(route, distance, cost_inputs)
        components["tolls"] += toll_cost
        assumptions.extend(toll_assumptions)
        if not toll_complete:
            missing_required.append(f"{option_id} route {route.get('id', '<unknown>')} toll")

    if driving_distance:
        energy_cost, energy_assumptions, energy_complete = vehicle_energy_cost(driving_distance, vehicle)
        components["driving_energy"] += energy_cost
        assumptions.extend(energy_assumptions)
        if not energy_complete:
            missing_required.append(f"{option_id} driving energy cost")

    if option_id in ("self_drive", "hybrid") and cost_inputs.get("parking_cny_per_day") is not None:
        driving_days = route_day_count(bundle, driving_routes) or (int(cost_inputs.get("driving_days") or 0))
        if not driving_days and driving_routes:
            driving_days = days if option_id == "self_drive" else int(cost_inputs.get("rental_days") or 0)
        components["parking"] = money(cost_inputs.get("parking_cny_per_day")) * driving_days
        assumptions.append(f"Parking uses {cost_inputs.get('parking_cny_per_day')} CNY/day for {driving_days} driving day(s).")

    if option_id == "hybrid" and cost_inputs.get("rental_cny_per_day") is not None:
        rental_days = int(cost_inputs.get("rental_days") or days)
        components["rental"] = money(cost_inputs.get("rental_cny_per_day")) * rental_days
        assumptions.append(f"Rental uses {cost_inputs.get('rental_cny_per_day')} CNY/day for {rental_days} days.")
    elif option_id == "hybrid":
        missing_required.append("hybrid rental daily rate")

    if option_id == "hsr" and cost_inputs.get("local_transit_cny_per_day") is not None:
        components["local_transit"] = money(cost_inputs.get("local_transit_cny_per_day")) * days
        assumptions.append(
            f"Local transit uses {cost_inputs.get('local_transit_cny_per_day')} CNY/day."
        )

    if cost_inputs.get("meal_cny_per_person_day") is not None:
        components["meals"] = money(cost_inputs.get("meal_cny_per_person_day")) * travelers * days
        assumptions.append(
            f"Meals use {cost_inputs.get('meal_cny_per_person_day')} CNY/person/day."
        )

    if cost_inputs.get("misc_cny") is not None:
        components["misc"] = money(cost_inputs.get("misc_cny"))

    if option_id == "self_drive" and not applicable_routes(bundle, "self_drive", {"driving"}):
        missing_required.append("self_drive driving route")
    if option_id == "hsr" and len(tickets) < 2:
        missing_required.append("hsr outbound and return tickets")
    if option_id == "hybrid":
        if len(tickets) < 2:
            missing_required.append("hybrid outbound and return HSR tickets")
        if not applicable_routes(bundle, "hybrid", {"driving", "rental_car"}):
            missing_required.append("hybrid rental-car route")
    if days > 1 and components["hotels"] <= 0:
        missing_required.append(f"{option_id} lodging cost")

    if missing_required:
        status = "incomplete"

    total = sum(components.values(), Decimal("0"))
    return {
        "option_id": option_id,
        "status": status,
        "components": {key: q2(value) for key, value in components.items() if value != 0},
        "total_cny": q2(total),
        "missing_required": sorted(set(missing_required)),
        "assumptions": sorted(set(assumptions)),
    }


def compare(bundle: dict[str, Any]) -> dict[str, Any]:
    options = [compute_option(bundle, option_id) for option_id in OPTION_IDS]
    complete = [item for item in options if item["status"] == "complete"]
    recommended = None
    if complete:
        recommended = min(complete, key=lambda item: money(item["total_cny"]))["option_id"]
    return {
        "currency": bundle.get("trip", {}).get("currency", "CNY"),
        "options": options,
        "recommended_option_id": recommended,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="trip bundle JSON path")
    parser.add_argument("--output", "-o", help="write comparison JSON to this path")
    parser.add_argument("--merge", action="store_true", help="write the full bundle with cost_comparison merged")
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()

    try:
        bundle = json.loads(Path(args.input).read_text(encoding="utf-8"))
        result = compare(bundle)
        output: dict[str, Any] = {**bundle, "cost_comparison": result} if args.merge else result
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1

    text = json.dumps(output, ensure_ascii=False, indent=2 if args.pretty else None, sort_keys=True)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
