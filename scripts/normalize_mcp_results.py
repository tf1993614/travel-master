#!/usr/bin/env python3
"""Normalize gathered MCP scratch data into canonical Trip Bundle v1/v2 fact pools."""

from __future__ import annotations

import argparse
import copy
from dataclasses import dataclass
import json
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from provider_registry import resolve_provider  # noqa: E402


def load_json(path: str) -> Any:
    if path == "-":
        return json.load(sys.stdin)
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _slugify(text: str, limit: int = 80) -> str:
    cleaned = "".join(ch if ch.isalnum() else "-" for ch in text.lower())
    cleaned = re.sub(r"-+", "-", cleaned).strip("-")
    return (cleaned or "source")[:limit].strip("-")


def _place_label(value: Any) -> str:
    if isinstance(value, dict):
        name = str(value.get("name_zh") or value.get("local_name") or value.get("name") or "").strip()
        code = str(value.get("code") or "").strip()
        if name and code:
            return f"{name}({code})"
        return name or code
    return str(value or "").strip()


def _money_label(value: Any, legacy_cny: Any = None) -> str:
    if isinstance(value, dict) and value.get("amount") not in (None, ""):
        return f"{value['amount']} {value.get('currency', '')}".strip()
    if legacy_cny not in (None, ""):
        return f"{legacy_cny} CNY"
    return ""


def normalize_source_entry(
    entry: dict[str, Any],
    warnings: list[dict[str, Any]],
) -> dict[str, Any]:
    src = copy.deepcopy(entry)
    raw_provider = str(src.get("provider_id") or src.get("provider") or "").strip()
    if not raw_provider:
        return src

    resolved = resolve_provider(raw_provider)
    if resolved["status"] == "allowed":
        src["provider_id"] = resolved["provider_id"]
        if not src.get("provider"):
            src["provider"] = resolved["entry"]["display_name"]
        if resolved.get("attribution_required") and not src.get("attribution"):
            src["attribution"] = resolved["attribution_required"]
    elif resolved["status"] == "blacklisted":
        src["provider_id"] = resolved["provider_id"]
        warnings.append(
            {
                "code": "blacklisted_provider",
                "source_id": src.get("id"),
                "provider": src.get("provider") or raw_provider,
                "provider_id": resolved["provider_id"],
                "reason": resolved["reason"],
            }
        )
    return src


def source(
    provider: str,
    label: str,
    details: str,
    retrieved_at: str,
    *,
    url: str | None = None,
) -> dict[str, Any]:
    resolved = resolve_provider(provider)
    prefix = resolved.get("provider_id") or provider
    source_id = _slugify(f"{prefix}-{label}")
    entry: dict[str, Any] = {
        "id": source_id,
        "provider": (
            resolved["entry"]["display_name"]
            if resolved["status"] == "allowed" and resolved["provider_id"] == provider.strip().lower()
            else provider
        ),
        "label": label,
        "retrieved_at": retrieved_at,
        "details": details,
    }
    if resolved.get("provider_id"):
        entry["provider_id"] = resolved["provider_id"]
    if resolved.get("attribution_required"):
        entry["attribution"] = resolved["attribution_required"]
    if url:
        entry["url"] = url
    return entry


def _register_source(
    src: dict[str, Any],
    sources: list[dict[str, Any]],
    source_by_id: dict[str, dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> str:
    normalized = normalize_source_entry(src, warnings)
    base_id = str(normalized["id"])
    candidate_id = base_id
    suffix = 2
    while candidate_id in source_by_id:
        existing = source_by_id[candidate_id]
        if (
            existing.get("provider") == normalized.get("provider")
            and existing.get("label") == normalized.get("label")
            and existing.get("retrieved_at") == normalized.get("retrieved_at")
            and existing.get("details") == normalized.get("details")
        ):
            return candidate_id
        candidate_id = f"{base_id[:74]}-{suffix}"
        suffix += 1
    normalized["id"] = candidate_id
    sources.append(normalized)
    source_by_id[candidate_id] = normalized
    return candidate_id


@dataclass(frozen=True)
class _ScratchSourceMeta:
    provider: str | None
    retrieved_at: str | None
    label: str | None
    details: str | None
    url: str | None


def _pop_scratch_meta(item: dict[str, Any], prefix: str = "") -> _ScratchSourceMeta:
    provider = item.pop(f"{prefix}source_provider", None)
    retrieved_at = item.pop(f"{prefix}retrieved_at", None)
    label = item.pop(f"{prefix}source_label", None)
    details = item.pop(f"{prefix}source_details", None)
    url = item.pop(f"{prefix}source_url", None)
    return _ScratchSourceMeta(
        provider=str(provider) if provider else None,
        retrieved_at=str(retrieved_at) if retrieved_at else None,
        label=str(label) if label else None,
        details=str(details) if details else None,
        url=str(url) if url else None,
    )


def _attach_source(
    item: dict[str, Any],
    *,
    target_key: str,
    default_label: str,
    default_details: str,
    sources: list[dict[str, Any]],
    source_by_id: dict[str, dict[str, Any]],
    warnings: list[dict[str, Any]],
    prefix: str = "",
    missing_warning: dict[str, Any] | None = None,
) -> None:
    if item.get(target_key):
        return
    meta = _pop_scratch_meta(item, prefix=prefix)
    if meta.provider and meta.retrieved_at:
        src = source(
            meta.provider,
            meta.label or default_label,
            meta.details or default_details,
            meta.retrieved_at,
            url=meta.url,
        )
        item[target_key] = _register_source(src, sources, source_by_id, warnings)
    elif missing_warning is not None:
        warnings.append(missing_warning)


def normalize(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize v1 or v2 MCP scratch fact pools and attach registry-backed Source Entries."""
    data = copy.deepcopy(raw)
    warnings: list[dict[str, Any]] = list(data.get("warnings") or [])

    sources: list[dict[str, Any]] = []
    source_by_id: dict[str, dict[str, Any]] = {}
    for raw_src in data.get("sources") or []:
        if isinstance(raw_src, dict):
            norm_src = normalize_source_entry(raw_src, warnings)
            sources.append(norm_src)
            if norm_src.get("id"):
                source_by_id[str(norm_src["id"])] = norm_src

    output: dict[str, Any] = {
        "routes": list(data.get("routes") or []),
        "tickets": list(data.get("tickets") or []),
        "hotels": list(data.get("hotels") or []),
        "vehicles": list(data.get("vehicles") or []),
        "fx_rates": list(data.get("fx_rates") or []),
        "daily_plans": list(data.get("daily_plans") or []),
        "sources": sources,
        "warnings": warnings,
    }
    if "energy_pois" in data:
        output["energy_pois"] = list(data.get("energy_pois") or [])

    # Routes
    for route in output["routes"]:
        origin_lbl = _place_label(route.get("origin"))
        dest_lbl = _place_label(route.get("destination"))
        _attach_source(
            route,
            target_key="source_id",
            default_label=f"route {origin_lbl} to {dest_lbl}".strip(),
            default_details=f"{route.get('distance_km', '')} km, {route.get('duration_min', '')} min",
            sources=sources,
            source_by_id=source_by_id,
            warnings=warnings,
            missing_warning={"code": "route_missing_source_metadata", "id": route.get("id")},
        )

    # Tickets (v2 flights/rail/etc. + v1 rail compat)
    for ticket in output["tickets"]:
        origin_lbl = _place_label(ticket.get("origin_hub") or ticket.get("from_station"))
        dest_lbl = _place_label(ticket.get("destination_hub") or ticket.get("to_station"))
        service_no = str(ticket.get("service_no") or ticket.get("train_no") or "").strip()
        fare_str = _money_label(ticket.get("fare"), ticket.get("price_cny"))
        _attach_source(
            ticket,
            target_key="source_id",
            default_label=f"{ticket.get('transport_type') or 'ticket'} {service_no} {origin_lbl} to {dest_lbl}".strip(),
            default_details=" ".join(part for part in (service_no, fare_str) if part) or "ticket quote",
            sources=sources,
            source_by_id=source_by_id,
            warnings=warnings,
            missing_warning={"code": "ticket_missing_source_metadata", "id": ticket.get("id")},
        )

    # Hotels
    for hotel in output["hotels"]:
        rate_str = _money_label(hotel.get("nightly_rate"), hotel.get("nightly_rate_cny"))
        _attach_source(
            hotel,
            target_key="source_id",
            default_label=f"hotel {hotel.get('name', hotel.get('id', ''))}".strip(),
            default_details=f"{rate_str}/night" if rate_str else "hotel quote",
            sources=sources,
            source_by_id=source_by_id,
            warnings=warnings,
            missing_warning={"code": "hotel_missing_source_metadata", "id": hotel.get("id")},
        )

    # Vehicles (fuel/charge unit price sources & rental_terms source)
    for vehicle in output["vehicles"]:
        fuel_str = _money_label(vehicle.get("fuel_price_per_l"))
        _attach_source(
            vehicle,
            target_key="fuel_price_source_id",
            prefix="fuel_price_",
            default_label=f"fuel price {vehicle.get('id', '')}".strip(),
            default_details=f"fuel unit price {fuel_str}/L" if fuel_str else "fuel unit price",
            sources=sources,
            source_by_id=source_by_id,
            warnings=warnings,
        )
        charge_str = _money_label(vehicle.get("charge_price_per_kwh"))
        _attach_source(
            vehicle,
            target_key="charge_price_source_id",
            prefix="charge_price_",
            default_label=f"charge price {vehicle.get('id', '')}".strip(),
            default_details=f"charging unit price {charge_str}/kWh" if charge_str else "charging unit price",
            sources=sources,
            source_by_id=source_by_id,
            warnings=warnings,
        )
        rental_terms = vehicle.get("rental_terms")
        if isinstance(rental_terms, dict):
            rate_str = _money_label(rental_terms.get("daily_rate"))
            _attach_source(
                rental_terms,
                target_key="source_id",
                default_label=f"rental quote {vehicle.get('id', '')}".strip(),
                default_details=f"rental {rate_str}/day" if rate_str else "rental vehicle quote",
                sources=sources,
                source_by_id=source_by_id,
                warnings=warnings,
            )

    # FX Snapshots
    for fx in output["fx_rates"]:
        pair = f"{fx.get('base', '')}/{fx.get('quote', '')}"
        _attach_source(
            fx,
            target_key="source_id",
            default_label=f"fx {pair} {fx.get('rate_date', '')}".strip(),
            default_details=f"1 {fx.get('base', '')} = {fx.get('rate', '')} {fx.get('quote', '')} ({fx.get('rate_date', '')})",
            sources=sources,
            source_by_id=source_by_id,
            warnings=warnings,
            missing_warning={"code": "fx_missing_source_metadata", "pair": pair},
        )

    # Energy POIs (optional)
    for poi in output.get("energy_pois") or []:
        poi_name = str(poi.get("name_zh") or poi.get("name") or "energy poi")
        _attach_source(
            poi,
            target_key="source_id",
            default_label=f"energy poi {poi_name}",
            default_details=f"{poi.get('kind', 'energy_poi')}: {poi_name}",
            sources=sources,
            source_by_id=source_by_id,
            warnings=warnings,
        )

    return output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="MCP scratch JSON path, or - for stdin")
    parser.add_argument("--output", "-o")
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args(argv)

    try:
        result = normalize(load_json(args.input))
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1

    text = json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None, sort_keys=True)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
