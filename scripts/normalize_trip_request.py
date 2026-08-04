#!/usr/bin/env python3
"""Normalize a minimal travel request into the travel-master trip shape."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any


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


def normalize(raw: dict[str, Any]) -> dict[str, Any]:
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

    rooms = int(trip.get("rooms") or max(1, (travelers + 1) // 2))
    compare_modes = trip.get("preferences", {}).get("compare_modes") or [
        "self_drive",
        "hsr",
        "hybrid",
    ]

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
            "days": (end - start).days + 1,
            "travelers": travelers,
            "rooms": rooms,
            "currency": trip.get("currency", "CNY"),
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
    return normalized


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="request JSON path, or - for stdin")
    parser.add_argument("--output", "-o", help="write normalized JSON to this path")
    parser.add_argument("--pretty", action="store_true", help="pretty-print JSON")
    args = parser.parse_args()

    try:
        normalized = normalize(load_json(args.input))
    except Exception as exc:  # noqa: BLE001 - CLI should print concise failures.
        print(f"error: {exc}", file=sys.stderr)
        return 1

    text = json.dumps(
        normalized,
        ensure_ascii=False,
        indent=2 if args.pretty else None,
        sort_keys=True,
    )
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

