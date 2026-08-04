#!/usr/bin/env python3
"""Plan mandatory refueling or charging stops from route distances and vehicle range."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any


def practical_range(vehicle: dict[str, Any]) -> float:
    usable = float(vehicle.get("usable_range_km") or 0)
    reserve = float(vehicle.get("reserve_ratio", 0.2))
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


def plan(bundle: dict[str, Any]) -> dict[str, Any]:
    vehicle = bundle.get("vehicle") or {}
    max_leg = practical_range(vehicle)
    candidates = bundle.get("energy_pois") or []
    recommendations: list[dict[str, Any]] = []

    for route in bundle.get("routes", []):
        if route.get("mode") not in ("driving", "rental_car"):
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
                    "poi": poi,
                    "status": "poi_selected" if poi else "needs_amap_poi_search",
                }
            )
        recommendations.append(
            {
                "route_id": route.get("id"),
                "kind": poi_kind(vehicle),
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="trip bundle JSON path")
    parser.add_argument("--output", "-o")
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()

    try:
        bundle = json.loads(Path(args.input).read_text(encoding="utf-8"))
        result = plan(bundle)
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1

    text = json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None, sort_keys=True)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
