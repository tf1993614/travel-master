#!/usr/bin/env python3
"""Normalize gathered MCP scratch data into a trip bundle section."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def load_json(path: str) -> Any:
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def source(provider: str, label: str, details: str, retrieved_at: str) -> dict[str, str]:
    base = f"{provider}-{label}".lower()
    source_id = "".join(ch if ch.isalnum() else "-" for ch in base).strip("-")[:80]
    return {
        "id": source_id,
        "provider": provider,
        "label": label,
        "retrieved_at": retrieved_at,
        "details": details,
    }


def normalize(raw: dict[str, Any]) -> dict[str, Any]:
    """Accept already-canonical fields and attach source IDs where simple."""
    output: dict[str, Any] = {
        "routes": list(raw.get("routes") or []),
        "tickets": list(raw.get("tickets") or []),
        "hotels": list(raw.get("hotels") or []),
        "daily_plans": list(raw.get("daily_plans") or []),
        "sources": list(raw.get("sources") or []),
        "warnings": list(raw.get("warnings") or []),
    }

    for route in output["routes"]:
        if not route.get("source_id"):
            provider = route.get("source_provider")
            retrieved_at = route.get("retrieved_at")
            if provider and retrieved_at:
                src = source(
                    str(provider),
                    str(route.get("source_label") or f"route {route.get('origin', '')} to {route.get('destination', '')}"),
                    str(route.get("source_details") or f"{route.get('distance_km', '')} km, {route.get('duration_min', '')} min"),
                    str(retrieved_at),
                )
                route["source_id"] = src["id"]
                output["sources"].append(src)
            else:
                output["warnings"].append({"code": "route_missing_source_metadata", "id": route.get("id")})

    for ticket in output["tickets"]:
        if not ticket.get("source_id"):
            provider = ticket.get("source_provider")
            retrieved_at = ticket.get("retrieved_at")
            if provider and retrieved_at:
                src = source(
                    str(provider),
                    str(ticket.get("source_label") or f"ticket {ticket.get('from_station', '')} to {ticket.get('to_station', '')}"),
                    str(ticket.get("source_details") or f"{ticket.get('train_no', '')} {ticket.get('price_cny', '')} CNY"),
                    str(retrieved_at),
                )
                ticket["source_id"] = src["id"]
                output["sources"].append(src)
            else:
                output["warnings"].append({"code": "ticket_missing_source_metadata", "id": ticket.get("id")})

    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="MCP scratch JSON path")
    parser.add_argument("--output", "-o")
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()

    try:
        result = normalize(load_json(args.input))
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
