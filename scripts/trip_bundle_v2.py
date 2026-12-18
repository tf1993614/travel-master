#!/usr/bin/env python3
"""Shared domain core for Trip Bundle v2 (ADR-0001, ADR-0002, ADR-0003, ADR-0005).

Provides:
- Non-destructive in-memory v1 -> v2 compatibility adapter (`adapt_bundle_v1_to_v2`)
- Explicit persistent `upgrade <v1.json> -o <v2.json>` CLI
- Inline `Place`, trip topology, strictly two-valued `Travel Region`, and
  orthogonal `Border Crossing` derivation
- Original-currency string-decimal `Money` + `FX Snapshot` deterministic
  conversion (direct or exact reciprocal only; no multi-hop) with currency
  precision and `ROUND_HALF_UP`
- 3x3 conservative rental vehicle physical-spec presets with owned-vehicle guard
- Shared `zoneinfo` UTC conversions and decomposed hub/border buffer tables
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


SCHEMA_VERSION_V1 = "trip_bundle.v1"
SCHEMA_VERSION_V2 = "trip_bundle.v2"

TRAVEL_REGION_MAINLAND = "mainland_china"
TRAVEL_REGION_OVERSEAS = "overseas"
TRAVEL_REGIONS = (TRAVEL_REGION_MAINLAND, TRAVEL_REGION_OVERSEAS)

HMT_JURISDICTIONS = frozenset({"HK", "MO", "TW"})
GREATER_CHINA_JURISDICTIONS = frozenset({"CN", "HK", "MO", "TW"})
SCHENGEN_JURISDICTIONS = frozenset(
    {
        "AT",
        "BE",
        "BG",
        "CH",
        "CZ",
        "DE",
        "DK",
        "EE",
        "ES",
        "FI",
        "FR",
        "GR",
        "HR",
        "HU",
        "IS",
        "IT",
        "LI",
        "LT",
        "LU",
        "LV",
        "MT",
        "NL",
        "NO",
        "PL",
        "PT",
        "RO",
        "SE",
        "SI",
        "SK",
    }
)

BORDER_CROSSING_TYPES = ("none", "mainland_hmt", "international", "schengen_internal")
_BORDER_PRIORITY = {
    "none": 0,
    "schengen_internal": 1,
    "mainland_hmt": 2,
    "international": 3,
}

TRANSPORT_TEMPLATES = (
    "self_drive",
    "hsr",
    "hsr_rental",
    "flight_transit",
    "flight_rental",
    "air_rail_mix",
    "custom",
)
LEG_MODES = (
    "driving",
    "rental_car",
    "flight",
    "rail",
    "public_transit",
    "taxi_rideshare",
    "coach",
    "ferry",
)
LEG_ROLES = (
    "outbound",
    "intercity",
    "in_destination",
    "airport_transfer",
    "station_transfer",
    "return",
)
DRIVING_MODES = frozenset({"driving", "rental_car"})
TOLL_STATUSES_V2 = frozenset({"provided", "confirmed_zero", "missing_estimate", "pass_covered"})
LODGING_TYPES = ("hotel", "in_transit", "return_home", "self_arranged")

# Declarative template -> required leg modes shared by cost_compare.py and validate_trip_bundle.py (ADR-0002)
# Each entry is (required_mode, scope, blocks_trunk_duration) where scope in {"trunk", "any"}.
TEMPLATE_MODE_REQUIREMENTS: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "self_drive": (("driving", "any", True),),
    "hsr": (("rail", "trunk", True),),
    "hsr_rental": (("rail", "trunk", True), ("rental_car", "any", False)),
    "flight_transit": (("flight", "trunk", True),),
    "flight_rental": (("flight", "trunk", True), ("rental_car", "any", False)),
    "air_rail_mix": (("flight", "trunk", True), ("rail", "trunk", True)),
}

# Canonical driving-advisory eligibility enum (ADR-0005 / Issue #9)
DRIVING_ELIGIBILITY_STATUSES = (
    "bilateral_mutual_recognition",
    "unilateral_conditional",
    "idp_required",
    "unverified_requires_check",
)

# Canonical risk codes & default severities shared across validator, planner, and PDF renderer (ADR-0005 / ADR-0006)
RISK_OPTION_NOT_APPLICABLE = "option_not_applicable"
RISK_RENTAL_VEHICLE_ASSUMED = "rental_vehicle_assumed"
RISK_ENERGY_POI_UNAVAILABLE = "energy_poi_unavailable"
RISK_EV_CHARGING_POI_UNAVAILABLE = "ev_charging_poi_unavailable"
RISK_WEATHER_WEB_FALLBACK = "weather_web_fallback"
RISK_EXTREME_DRIVING_FATIGUE = "extreme_driving_fatigue"
RISK_SELF_TRANSFER_TIGHT = "self_transfer_tight"
RISK_DRIVER_LICENSE_INELIGIBLE = "driver_license_ineligible"
RISK_UNVERIFIED_FARE_RULES = "unverified_fare_rules"
RISK_OVERSEAS_POI_UNVERIFIED = "overseas_poi_unverified"
RISK_TOLL_ESTIMATE_UNVERIFIED = "toll_estimate_unverified"
RISK_PASSPORT_JURISDICTION_ASSUMED = "passport_jurisdiction_assumed"
RISK_DRIVER_LICENSE_JURISDICTION_ASSUMED = "driver_license_jurisdiction_assumed"
RISK_TRANSIT_VISA_REQUIRED = "transit_visa_required"
RISK_VIGNETTE_REQUIRED = "vignette_required"
RISK_RESTRICTED_DRIVING_ZONE = "restricted_driving_zone"
RISK_TRAFFIC_SIDE_SWITCH = "traffic_side_switch"
RISK_CROSS_BORDER_RENTAL_AUTHORIZATION = "cross_border_rental_authorization"

RISK_CODES_SELF_TRANSFER = frozenset(
    {
        RISK_SELF_TRANSFER_TIGHT,
        "self_transfer",
        "self_transfer_risk",
        "tight_self_transfer",
        "self_transfer_tight_connection",
    }
)
RISK_CODES_NOT_APPLICABLE = frozenset(
    {
        RISK_OPTION_NOT_APPLICABLE,
        "transport_option_not_applicable",
        RISK_DRIVER_LICENSE_INELIGIBLE,
        "license_redline",
    }
)
RISK_CODE_SEVERITY: dict[str, str] = {
    RISK_EXTREME_DRIVING_FATIGUE: "high",
    RISK_EV_CHARGING_POI_UNAVAILABLE: "high",
    RISK_SELF_TRANSFER_TIGHT: "high",
    "self_transfer": "high",
    "self_transfer_risk": "high",
    "tight_self_transfer": "high",
    "self_transfer_tight_connection": "high",
    RISK_DRIVER_LICENSE_INELIGIBLE: "high",
    "license_redline": "high",
    RISK_TRANSIT_VISA_REQUIRED: "high",
    RISK_VIGNETTE_REQUIRED: "high",
    RISK_RESTRICTED_DRIVING_ZONE: "high",
    RISK_TRAFFIC_SIDE_SWITCH: "high",
    RISK_CROSS_BORDER_RENTAL_AUTHORIZATION: "high",
    RISK_ENERGY_POI_UNAVAILABLE: "medium",
    RISK_WEATHER_WEB_FALLBACK: "medium",
    RISK_UNVERIFIED_FARE_RULES: "medium",
    RISK_OVERSEAS_POI_UNVERIFIED: "medium",
    RISK_TOLL_ESTIMATE_UNVERIFIED: "medium",
    RISK_PASSPORT_JURISDICTION_ASSUMED: "medium",
    RISK_DRIVER_LICENSE_JURISDICTION_ASSUMED: "medium",
    RISK_OPTION_NOT_APPLICABLE: "info",
    "transport_option_not_applicable": "info",
    RISK_RENTAL_VEHICLE_ASSUMED: "info",
}

PREFERENCE_PROFILES = ("balanced", "budget_first", "time_first", "low_fatigue")
PREFERENCE_WEIGHTS: dict[str, dict[str, int]] = {
    "balanced": {"cost": 40, "duration": 30, "transfers": 15, "driving_comfort": 15},
    "budget_first": {"cost": 65, "duration": 15, "transfers": 10, "driving_comfort": 10},
    "time_first": {"cost": 20, "duration": 55, "transfers": 15, "driving_comfort": 10},
    "low_fatigue": {"cost": 20, "duration": 20, "transfers": 25, "driving_comfort": 35},
}

VEHICLE_CLASSES = ("compact", "suv", "mpv")
SPEC_SOURCES = ("explicit", "partial_default", "conservative_default")

# ISO-4217 standard decimal places (ADR-0002 / Issue #6)
ZERO_DECIMAL_CURRENCIES = frozenset(
    {"JPY", "KRW", "VND", "CLP", "ISK", "PYG", "RWF", "UGX", "XAF", "XOF", "XPF"}
)
THREE_DECIMAL_CURRENCIES = frozenset({"BHD", "JOD", "KWD", "OMR", "TND"})

# Conservative physical presets for unknown-model rentals (ADR-0005 / Issue #9)
# NEVER includes fuel or charging unit prices.
RENTAL_PHYSICAL_PRESETS: dict[str, dict[str, dict[str, float]]] = {
    "gasoline": {
        "compact": {"usable_range_km": 550.0, "reserve_ratio": 0.20, "fuel_consumption_l_per_100km": 7.5},
        "suv": {"usable_range_km": 550.0, "reserve_ratio": 0.20, "fuel_consumption_l_per_100km": 9.5},
        "mpv": {"usable_range_km": 550.0, "reserve_ratio": 0.20, "fuel_consumption_l_per_100km": 10.5},
    },
    "hybrid": {
        "compact": {"usable_range_km": 700.0, "reserve_ratio": 0.20, "fuel_consumption_l_per_100km": 5.5},
        "suv": {"usable_range_km": 680.0, "reserve_ratio": 0.20, "fuel_consumption_l_per_100km": 6.8},
        "mpv": {"usable_range_km": 680.0, "reserve_ratio": 0.20, "fuel_consumption_l_per_100km": 7.5},
    },
    "ev": {
        "compact": {"usable_range_km": 320.0, "reserve_ratio": 0.25, "charge_consumption_kwh_per_100km": 17.0},
        "suv": {"usable_range_km": 340.0, "reserve_ratio": 0.25, "charge_consumption_kwh_per_100km": 20.0},
        "mpv": {"usable_range_km": 340.0, "reserve_ratio": 0.25, "charge_consumption_kwh_per_100km": 20.0},
    },
}

# Shared buffer & hard-floor table (ADR-0002 / ADR-0003: 120/210/150/40/90/30/75/45)
BUFFER_SPECS: dict[str, dict[str, Any]] = {
    "domestic_flight": {
        "key": "domestic_flight",
        "total_min": 120,
        "pre_recommended_min": 90,
        "pre_floor_min": 60,
        "post_recommended_min": 30,
        "post_floor_min": 15,
    },
    "international_flight": {
        "key": "international_flight",
        "total_min": 210,
        "pre_recommended_min": 150,
        "pre_floor_min": 90,
        "post_recommended_min": 60,
        "post_floor_min": 30,
    },
    "schengen_flight": {
        "key": "schengen_flight",
        "total_min": 150,
        "pre_recommended_min": 120,
        "pre_floor_min": 75,
        "post_recommended_min": 30,
        "post_floor_min": 15,
    },
    "domestic_rail": {
        "key": "domestic_rail",
        "total_min": 40,
        "pre_recommended_min": 30,
        "pre_floor_min": 15,
        "post_recommended_min": 10,
        "post_floor_min": 5,
    },
    "cross_border_rail": {
        "key": "cross_border_rail",
        "total_min": 90,
        "pre_recommended_min": 60,
        "pre_floor_min": 40,
        "post_recommended_min": 30,
        "post_floor_min": 15,
    },
    "domestic_ferry_coach": {
        "key": "domestic_ferry_coach",
        "total_min": 30,
        "pre_recommended_min": 20,
        "pre_floor_min": 10,
        "post_recommended_min": 10,
        "post_floor_min": 5,
    },
    "cross_border_ferry_coach": {
        "key": "cross_border_ferry_coach",
        "total_min": 75,
        "pre_recommended_min": 50,
        "pre_floor_min": 30,
        "post_recommended_min": 25,
        "post_floor_min": 15,
    },
    "rental_car_handover": {
        "key": "rental_car_handover",
        "total_min": 45,
        "pre_recommended_min": 30,
        "pre_floor_min": 15,
        "post_recommended_min": 15,
        "post_floor_min": 10,
    },
    "self_drive_or_local": {
        "key": "self_drive_or_local",
        "total_min": 0,
        "pre_recommended_min": 0,
        "pre_floor_min": 0,
        "post_recommended_min": 0,
        "post_floor_min": 0,
    },
}

SELF_TRANSFER_HARD_FLOOR_MIN = 120
SELF_TRANSFER_HIGH_RISK_THRESHOLD_MIN = 180

_UNSET = object()


class FxRateMissingError(ValueError):
    """Raised when a required direct or reciprocal FX Snapshot is missing."""


# ---------------------------------------------------------------------------
# Schema detection & legacy field checks
# ---------------------------------------------------------------------------


def is_v2_bundle(bundle: dict[str, Any]) -> bool:
    return isinstance(bundle, dict) and bundle.get("schema_version") == SCHEMA_VERSION_V2


def is_v1_bundle(bundle: dict[str, Any]) -> bool:
    return isinstance(bundle, dict) and bundle.get("schema_version") in (None, "", SCHEMA_VERSION_V1)


def find_legacy_fields_in_v2(bundle: dict[str, Any]) -> list[str]:
    """Return paths of prohibited v1 legacy fields present in a v2 Trip Bundle."""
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


# ---------------------------------------------------------------------------
# Place, Topology, Travel Region & Border Crossing
# ---------------------------------------------------------------------------


def validate_jurisdiction(jurisdiction: Any) -> str:
    code = str(jurisdiction or "").strip().upper()
    if len(code) != 2 or not code.isascii() or not code.isalpha():
        raise ValueError(f"jurisdiction must be an ISO-3166-1 alpha-2 code, got {jurisdiction!r}")
    return code


def validate_timezone(tz_name: Any) -> str:
    text = str(tz_name or "").strip()
    if not text:
        raise ValueError("timezone is required")
    try:
        ZoneInfo(text)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"invalid IANA timezone: {text!r}") from exc
    return text


def normalize_place(
    raw_place: Any,
    *,
    default_jurisdiction: str | None = None,
    default_timezone: str | None = None,
) -> dict[str, Any]:
    """Normalize a Place object (or legacy string when default_jurisdiction is provided)."""
    if isinstance(raw_place, str):
        name_zh = raw_place.strip()
        if not name_zh:
            raise ValueError("Place name cannot be empty")
        jurisdiction = validate_jurisdiction(default_jurisdiction or "CN")
        tz = "Asia/Shanghai" if jurisdiction == "CN" else validate_timezone(default_timezone)
        return {
            "name_zh": name_zh,
            "jurisdiction": jurisdiction,
            "timezone": tz,
        }

    if not isinstance(raw_place, dict):
        raise ValueError(f"Place must be an object or string, got {type(raw_place).__name__}")

    name_zh = str(raw_place.get("name_zh") or raw_place.get("name") or "").strip()
    if not name_zh:
        raise ValueError("Place.name_zh is required")

    raw_jurisdiction = raw_place.get("jurisdiction") or default_jurisdiction
    if not raw_jurisdiction:
        raise ValueError(f"Place {name_zh!r} is missing required jurisdiction")
    jurisdiction = validate_jurisdiction(raw_jurisdiction)

    raw_tz = raw_place.get("timezone")
    if raw_tz in (None, ""):
        if jurisdiction == "CN":
            tz = "Asia/Shanghai"
        elif default_timezone:
            tz = validate_timezone(default_timezone)
        else:
            raise ValueError(f"Place {name_zh!r} ({jurisdiction}) requires an explicit IANA timezone")
    else:
        tz = validate_timezone(raw_tz)

    place: dict[str, Any] = {
        "name_zh": name_zh,
        "jurisdiction": jurisdiction,
        "timezone": tz,
    }
    for opt_key in ("local_name", "code", "terminal", "coords"):
        if raw_place.get(opt_key) not in (None, ""):
            place[opt_key] = copy.deepcopy(raw_place[opt_key])
    return place


def place_jurisdiction(place_or_code: Any) -> str:
    if isinstance(place_or_code, dict):
        return validate_jurisdiction(place_or_code.get("jurisdiction"))
    return validate_jurisdiction(place_or_code)


def travel_region_for_jurisdiction(jurisdiction: str) -> str:
    """Strictly two-valued Travel Region: CN -> mainland_china, all others (incl. HK/MO/TW) -> overseas."""
    code = validate_jurisdiction(jurisdiction)
    return TRAVEL_REGION_MAINLAND if code == "CN" else TRAVEL_REGION_OVERSEAS


def derive_travel_regions(places_or_jurisdictions: Iterable[Any]) -> list[str]:
    """Roll up Travel Regions as an ordered set (strictly mainland_china and/or overseas)."""
    seen: set[str] = set()
    for item in places_or_jurisdictions:
        if item is None:
            continue
        seen.add(travel_region_for_jurisdiction(place_jurisdiction(item)))
    return [region for region in TRAVEL_REGIONS if region in seen]


def derive_border_crossing(
    from_place: Any,
    to_place: Any,
    *,
    override_reason: str | None = None,
) -> dict[str, Any]:
    """Derive orthogonal Border Crossing between two Places or jurisdictions."""
    from_j = place_jurisdiction(from_place)
    to_j = place_jurisdiction(to_place)

    if from_j == to_j:
        crossing_type = "none"
    elif from_j in GREATER_CHINA_JURISDICTIONS and to_j in GREATER_CHINA_JURISDICTIONS:
        crossing_type = "mainland_hmt"
    elif from_j in SCHENGEN_JURISDICTIONS and to_j in SCHENGEN_JURISDICTIONS:
        crossing_type = "schengen_internal"
    else:
        crossing_type = "international"

    return {
        "type": crossing_type,
        "from_jurisdiction": from_j,
        "to_jurisdiction": to_j,
        "override_reason": override_reason,
    }


def _places_equal(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return (
        a.get("jurisdiction") == b.get("jurisdiction")
        and a.get("name_zh") == b.get("name_zh")
        and a.get("code") == b.get("code")
    )


def derive_trip_topology(
    origin: dict[str, Any],
    destinations: list[dict[str, Any]],
    *,
    return_to: Any = _UNSET,
) -> dict[str, Any]:
    """Derive round_trip / one_way / open_jaw and multi-city topology from Places."""
    if not destinations:
        raise ValueError("destinations must contain at least one Place")

    if return_to is _UNSET:
        return_place: dict[str, Any] | None = origin
        trip_type = "round_trip"
    elif return_to is None:
        return_place = None
        trip_type = "one_way"
    else:
        return_place = return_to
        trip_type = "round_trip" if _places_equal(origin, return_place) else "open_jaw"

    ordered_places = [origin, *destinations]
    if return_place is not None:
        ordered_places.append(return_place)

    destination_summary = " / ".join(dest["name_zh"] for dest in destinations)
    return {
        "trip_type": trip_type,
        "is_round_trip": trip_type == "round_trip",
        "is_one_way": trip_type == "one_way",
        "is_open_jaw": trip_type == "open_jaw",
        "is_multi_city": len(destinations) > 1,
        "return_place": return_place,
        "ordered_places": ordered_places,
        "destination_summary": destination_summary,
    }


def derive_trip_border_crossing(
    origin: dict[str, Any],
    destinations: list[dict[str, Any]],
    *,
    return_to: Any = _UNSET,
) -> dict[str, Any]:
    """Roll up the highest-stringency Border Crossing across trip topology segments."""
    topo = derive_trip_topology(origin, destinations, return_to=return_to)
    stops = topo["ordered_places"]
    best = derive_border_crossing(origin, origin)
    for first, second in zip(stops, stops[1:], strict=False):
        candidate = derive_border_crossing(first, second)
        if _BORDER_PRIORITY[candidate["type"]] > _BORDER_PRIORITY[best["type"]]:
            best = candidate
    return best


def resolve_leg_border_crossing_type(leg: dict[str, Any]) -> str:
    """Resolve a Transport Leg's Border Crossing type from explicit metadata or endpoint Places."""
    bc = leg.get("border_crossing")
    explicit = str(bc.get("type") or "").strip().lower() if isinstance(bc, dict) else ""
    if explicit and explicit != "none":
        return explicit
    origin = leg.get("origin")
    dest = leg.get("destination")
    if (
        isinstance(origin, dict)
        and isinstance(dest, dict)
        and origin.get("jurisdiction")
        and dest.get("jurisdiction")
    ):
        try:
            return derive_border_crossing(origin, dest)["type"]
        except ValueError:
            pass
    return explicit or "none"


# ---------------------------------------------------------------------------
# Money & FX Snapshot deterministic arithmetic
# ---------------------------------------------------------------------------


def validate_currency(currency: Any) -> str:
    code = str(currency or "").strip().upper()
    if len(code) != 3 or not code.isascii() or not code.isalpha():
        raise ValueError(f"currency must be an ISO-4217 3-letter code, got {currency!r}")
    return code


def currency_decimals(currency: str) -> int:
    code = validate_currency(currency)
    if code in ZERO_DECIMAL_CURRENCIES:
        return 0
    if code in THREE_DECIMAL_CURRENCIES:
        return 3
    return 2


def parse_decimal(value: Any, field: str = "amount") -> Decimal:
    if isinstance(value, bool) or value in (None, ""):
        raise ValueError(f"{field} must be a valid decimal number, got {value!r}")
    try:
        dec = Decimal(str(value).strip())
    except InvalidOperation as exc:
        raise ValueError(f"{field} must be a valid decimal number, got {value!r}") from exc
    if not dec.is_finite():
        raise ValueError(f"{field} must be finite, got {value!r}")
    return dec


def decimal_to_plain_str(dec: Decimal) -> str:
    # Avoid scientific notation (e.g., 1E+2 -> "100") while preserving explicit decimal places.
    sign, digits, exponent = dec.as_tuple()
    if not isinstance(exponent, int):
        raise ValueError("non-finite Decimal cannot be formatted")
    if exponent >= 0:
        body = "".join(str(d) for d in digits) + ("0" * exponent)
    else:
        digits_str = "".join(str(d) for d in digits)
        pos = len(digits_str) + exponent
        if pos > 0:
            body = digits_str[:pos] + "." + digits_str[pos:]
        else:
            body = "0." + ("0" * (-pos)) + digits_str
    return ("-" if sign else "") + body


_decimal_to_plain_str = decimal_to_plain_str


def make_money(amount: Any, currency: str) -> dict[str, str]:
    dec = parse_decimal(amount, "amount")
    code = validate_currency(currency)
    return {"amount": decimal_to_plain_str(dec), "currency": code}


def parse_money(value: Any, *, default_currency: str | None = None) -> tuple[Decimal, str]:
    if isinstance(value, dict):
        dec = parse_decimal(value.get("amount"), "Money.amount")
        code = validate_currency(value.get("currency") or default_currency)
        return dec, code
    if default_currency is not None:
        return parse_decimal(value, "amount"), validate_currency(default_currency)
    raise ValueError(f"Expected Money object {{amount, currency}}, got {value!r}")


def round_money_amount(amount: Decimal, currency: str) -> Decimal:
    decimals = currency_decimals(currency)
    quant = Decimal("1") if decimals == 0 else Decimal("1").scaleb(-decimals)
    return amount.quantize(quant, rounding=ROUND_HALF_UP)


def format_money_amount(amount: Decimal, currency: str) -> str:
    return decimal_to_plain_str(round_money_amount(amount, currency))


def lookup_fx_rate(
    base_currency: str,
    settlement_currency: str,
    fx_rates: list[dict[str, Any]] | None,
) -> tuple[Decimal, dict[str, Any] | None, str]:
    """Find direct or exact reciprocal FX Snapshot. Strictly prohibits multi-hop chaining."""
    base = validate_currency(base_currency)
    quote = validate_currency(settlement_currency)
    if base == quote:
        return Decimal("1"), None, "identity"

    rates = fx_rates or []
    # 1. Direct lookup: base -> quote
    for entry in rates:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("base") or "").strip().upper() == base and str(entry.get("quote") or "").strip().upper() == quote:
            rate = parse_decimal(entry.get("rate"), "fx_rates.rate")
            if rate <= 0:
                raise ValueError(f"FX rate must be positive for {base}->{quote}")
            return rate, entry, "direct"

    # 2. Exact reciprocal lookup: quote -> base
    for entry in rates:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("base") or "").strip().upper() == quote and str(entry.get("quote") or "").strip().upper() == base:
            rate = parse_decimal(entry.get("rate"), "fx_rates.rate")
            if rate <= 0:
                raise ValueError(f"FX rate must be positive for {quote}->{base}")
            return Decimal("1") / rate, entry, "reciprocal"

    raise FxRateMissingError(
        f"Missing direct or reciprocal FX Snapshot for {base} -> {quote} (multi-hop conversion is prohibited)."
    )


def convert_money(
    money_obj: dict[str, Any],
    settlement_currency: str,
    fx_rates: list[dict[str, Any]] | None,
    *,
    quantize: bool = False,
) -> tuple[Decimal, dict[str, Any] | None]:
    """Convert a Money object into settlement_currency at full precision (or quantized if requested)."""
    amount, base = parse_money(money_obj)
    quote = validate_currency(settlement_currency)
    rate, snapshot, _mode = lookup_fx_rate(base, quote, fx_rates)
    converted = amount * rate
    if quantize:
        converted = round_money_amount(converted, quote)
    return converted, snapshot


def sum_and_round_component(
    money_items: Iterable[dict[str, Any]],
    settlement_currency: str,
    fx_rates: list[dict[str, Any]] | None,
) -> tuple[Decimal, list[dict[str, Any]]]:
    """Sum full-precision converted amounts within a component, then ROUND_HALF_UP once."""
    quote = validate_currency(settlement_currency)
    total = Decimal("0")
    used_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    for item in money_items:
        amt, snap = convert_money(item, quote, fx_rates, quantize=False)
        total += amt
        if snap is not None:
            key = (
                str(snap.get("base") or "").upper(),
                str(snap.get("quote") or "").upper(),
                str(snap.get("source_id") or ""),
            )
            used_by_key.setdefault(key, snap)
    return round_money_amount(total, quote), list(used_by_key.values())


# ---------------------------------------------------------------------------
# Vehicle 3x3 conservative rental physical presets & owned guard (ADR-0005)
# ---------------------------------------------------------------------------


def normalize_energy_bucket(energy_type: str | None) -> str:
    text = str(energy_type or "").strip().lower()
    if text in ("ev", "bev", "electric"):
        return "ev"
    if text in ("hybrid", "phev"):
        return "hybrid"
    return "gasoline"


def infer_rental_vehicle_class(travelers: int, *, bulky_luggage: bool = False) -> str:
    if travelers >= 6:
        return "mpv"
    if travelers >= 4 or bulky_luggage:
        return "suv"
    return "compact"


def resolve_vehicle_specs(vehicle: dict[str, Any]) -> dict[str, Any]:
    """Resolve physical vehicle specs without ever hardcoding local fuel/charging unit prices.

    - ownership == "owned" (default): NEVER applies rental presets; reports missing_physical_fields.
    - ownership == "rental": field-by-field conservative fallback from 3x3 RENTAL_PHYSICAL_PRESETS
      and records spec_source ("explicit" | "partial_default" | "conservative_default").
    """
    resolved = copy.deepcopy(vehicle or {})
    ownership = str(resolved.get("ownership") or "owned").strip().lower()
    if ownership not in ("owned", "rental"):
        raise ValueError(f"vehicle.ownership must be 'owned' or 'rental', got {ownership!r}")
    resolved["ownership"] = ownership

    raw_energy = resolved.get("energy_type")
    if ownership == "owned":
        missing: list[str] = []
        if raw_energy in (None, ""):
            missing.append("energy_type")
            bucket = None
        else:
            bucket = normalize_energy_bucket(str(raw_energy))

        usable = resolved.get("usable_range_km")
        if usable in (None, "") or float(usable) <= 0:
            missing.append("usable_range_km")
            safe_range = None
        else:
            reserve = float(resolved.get("reserve_ratio", 0.20))
            if not 0 <= reserve < 0.8:
                raise ValueError("vehicle.reserve_ratio must be between 0 and 0.8")
            resolved["usable_range_km"] = float(usable)
            resolved["reserve_ratio"] = reserve
            safe_range = round(float(usable) * (1.0 - reserve), 1)

        if bucket == "ev":
            if resolved.get("charge_consumption_kwh_per_100km") in (None, ""):
                missing.append("charge_consumption_kwh_per_100km")
        elif bucket in ("gasoline", "hybrid"):
            if resolved.get("fuel_consumption_l_per_100km") in (None, ""):
                missing.append("fuel_consumption_l_per_100km")

        resolved["spec_source"] = "explicit"
        resolved["applied_defaults"] = []
        resolved["missing_physical_fields"] = missing
        resolved["effective_safe_range_km"] = safe_range
        return resolved

    # Rental vehicle conservative physical fallback
    raw_class = str(resolved.get("vehicle_class") or "").strip().lower()
    vclass = raw_class if raw_class in VEHICLE_CLASSES else "compact"
    resolved["vehicle_class"] = vclass

    bucket = normalize_energy_bucket(str(raw_energy) if raw_energy is not None else None)
    if raw_energy in (None, ""):
        resolved["energy_type"] = bucket

    preset = RENTAL_PHYSICAL_PRESETS[bucket][vclass]
    cons_key = "charge_consumption_kwh_per_100km" if bucket == "ev" else "fuel_consumption_l_per_100km"
    physical_keys = ("usable_range_km", "reserve_ratio", cons_key)

    applied_defaults: list[str] = []
    for key in physical_keys:
        if resolved.get(key) in (None, ""):
            resolved[key] = preset[key]
            applied_defaults.append(key)
        else:
            resolved[key] = float(resolved[key])

    reserve = float(resolved["reserve_ratio"])
    if not 0 <= reserve < 0.8:
        raise ValueError("vehicle.reserve_ratio must be between 0 and 0.8")
    usable = float(resolved["usable_range_km"])
    if usable <= 0:
        raise ValueError("vehicle.usable_range_km must be positive")

    if not applied_defaults:
        spec_source = "explicit"
    elif len(applied_defaults) == len(physical_keys):
        spec_source = "conservative_default"
    else:
        spec_source = "partial_default"

    resolved["spec_source"] = spec_source
    resolved["applied_defaults"] = applied_defaults
    resolved["missing_physical_fields"] = []
    resolved["effective_safe_range_km"] = round(usable * (1.0 - reserve), 1)
    return resolved


def require_vehicle_physical_specs(vehicle: dict[str, Any]) -> dict[str, Any]:
    """Resolve vehicle specs and raise ValueError if an owned vehicle lacks required physical fields."""
    resolved = resolve_vehicle_specs(vehicle)
    if resolved["missing_physical_fields"]:
        vid = resolved.get("id", "<unknown>")
        raise ValueError(
            f"Owned vehicle {vid!r} is missing required physical fields: "
            + ", ".join(resolved["missing_physical_fields"])
        )
    return resolved


# ---------------------------------------------------------------------------
# Shared zoneinfo UTC helpers & hub/border buffer tables (ADR-0002 / ADR-0003)
# ---------------------------------------------------------------------------


def default_leg_buffer_spec(
    mode: str,
    border_crossing_type: str = "none",
) -> dict[str, Any]:
    """Return the shared buffer & hard-floor spec for a Transport Leg."""
    m = str(mode or "").strip().lower()
    bc = str(border_crossing_type or "none").strip().lower()
    if bc not in BORDER_CROSSING_TYPES:
        raise ValueError(f"invalid border_crossing_type: {border_crossing_type!r}")

    if m == "flight":
        if bc == "none":
            return dict(BUFFER_SPECS["domestic_flight"])
        if bc == "schengen_internal":
            return dict(BUFFER_SPECS["schengen_flight"])
        return dict(BUFFER_SPECS["international_flight"])

    if m == "rail":
        if bc in ("mainland_hmt", "international"):
            return dict(BUFFER_SPECS["cross_border_rail"])
        return dict(BUFFER_SPECS["domestic_rail"])

    if m in ("ferry", "coach"):
        if bc in ("mainland_hmt", "international"):
            return dict(BUFFER_SPECS["cross_border_ferry_coach"])
        return dict(BUFFER_SPECS["domestic_ferry_coach"])

    if m == "rental_car":
        return dict(BUFFER_SPECS["rental_car_handover"])

    return dict(BUFFER_SPECS["self_drive_or_local"])


def parse_iso_to_utc(timestamp: str) -> datetime:
    """Parse an offset-aware ISO-8601 timestamp string into UTC."""
    text = str(timestamp or "").strip()
    if not text:
        raise ValueError("ISO timestamp cannot be empty")
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"invalid ISO-8601 timestamp: {timestamp!r}") from exc
    if dt.tzinfo is None:
        raise ValueError(f"ISO-8601 timestamp must include timezone offset: {timestamp!r}")
    return dt.astimezone(timezone.utc)


def _parse_hhmm(time_str: str) -> time:
    text = str(time_str or "").strip()
    match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", text)
    if not match:
        raise ValueError(f"time must be HH:MM or HH:MM:SS, got {time_str!r}")
    hour = int(match.group(1))
    minute = int(match.group(2))
    second = int(match.group(3) or 0)
    return time(hour=hour, minute=minute, second=second)


def local_time_to_utc(
    day_date: str,
    time_str: str,
    tz_name: str,
    *,
    day_offset: int = 0,
) -> datetime:
    """Convert a grounded local day date + HH:MM time in IANA timezone to UTC."""
    base_date = date.fromisoformat(str(day_date)) + timedelta(days=int(day_offset))
    parsed_time = _parse_hhmm(time_str)
    tz = ZoneInfo(validate_timezone(tz_name))
    local_dt = datetime.combine(base_date, parsed_time, tzinfo=tz)
    return local_dt.astimezone(timezone.utc)


def parse_timeline_window_utc(
    day_date: str,
    time_expr: str,
    tz_name: str,
    *,
    item_timezone: str | None = None,
    day_offset: int = 0,
    end_time: str | None = None,
    duration_min: int | None = None,
) -> tuple[datetime, datetime]:
    """Parse a timeline `time` string ('HH:MM' or 'HH:MM-HH:MM') into (start_utc, end_utc)."""
    effective_tz = validate_timezone(item_timezone or tz_name)
    expr = str(time_expr or "").strip()
    range_parts = re.split(r"\s*[-–]\s*", expr)

    if len(range_parts) == 2 and range_parts[0] and range_parts[1]:
        start_utc = local_time_to_utc(day_date, range_parts[0], effective_tz, day_offset=day_offset)
        end_utc = local_time_to_utc(day_date, range_parts[1], effective_tz, day_offset=day_offset)
        if end_utc < start_utc:
            end_utc = local_time_to_utc(day_date, range_parts[1], effective_tz, day_offset=day_offset + 1)
        return start_utc, end_utc

    start_utc = local_time_to_utc(day_date, expr, effective_tz, day_offset=day_offset)
    if end_time:
        end_utc = local_time_to_utc(day_date, end_time, effective_tz, day_offset=day_offset)
        if end_utc < start_utc:
            end_utc = local_time_to_utc(day_date, end_time, effective_tz, day_offset=day_offset + 1)
        return start_utc, end_utc
    if duration_min is not None:
        return start_utc, start_utc + timedelta(minutes=int(duration_min))
    return start_utc, start_utc


def utc_minutes_between(start_utc: datetime, end_utc: datetime) -> int:
    return int(round((end_utc - start_utc).total_seconds() / 60.0))


# ---------------------------------------------------------------------------
# Non-destructive in-memory v1 -> v2 compatibility adapter & upgrade CLI
# ---------------------------------------------------------------------------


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

    # Cost inputs: convert *_cny* to Money
    raw_ci = dict(raw.get("cost_inputs") or {})
    v2_cost_inputs: dict[str, Any] = {}
    ci_money_map = {
        "parking_cny_per_day": "parking_per_day",
        "rental_cny_per_day": "rental_per_day",
        "local_transit_cny_per_day": "local_transit_per_day",
        "toll_cny_per_km": "toll_per_km",
        "meal_cny_per_person_day": "meal_per_person_day",
        "misc_cny": "misc",
    }
    for key, val in raw_ci.items():
        if key in ci_money_map and val not in (None, ""):
            v2_cost_inputs[ci_money_map[key]] = make_money(val, currency)
        elif not key.endswith("_cny") and "_cny_" not in key:
            v2_cost_inputs[key] = val

    # Vehicles: singular vehicle -> vehicles[] (owned + optional synthesized rental)
    raw_vehicle = dict(raw.get("vehicle") or {})
    vehicles: list[dict[str, Any]] = []
    has_rental_route = any(
        isinstance(r, dict) and r.get("mode") == "rental_car" for r in (raw.get("routes") or [])
    )

    def _convert_v1_vehicle(v_src: dict[str, Any], vid: str, ownership: str) -> dict[str, Any]:
        veh: dict[str, Any] = {"id": vid, "ownership": ownership}
        for key, val in v_src.items():
            if key == "fuel_price_cny_per_l":
                if val not in (None, ""):
                    veh["fuel_price_per_l"] = make_money(val, currency)
            elif key == "charge_price_cny_per_kwh":
                if val not in (None, ""):
                    veh["charge_price_per_kwh"] = make_money(val, currency)
            elif not key.endswith("_cny") and "_cny_" not in key:
                veh[key] = val
        if ownership == "rental":
            veh.setdefault("vehicle_class", infer_rental_vehicle_class(travelers))
            if raw_ci.get("rental_cny_per_day") not in (None, ""):
                veh["rental_terms"] = {
                    "daily_rate": make_money(raw_ci["rental_cny_per_day"], currency),
                    "rental_days": int(raw_ci.get("rental_days") or days),
                    "one_way_fee": None,
                }
        return veh

    if raw_vehicle or any(
        isinstance(r, dict) and r.get("mode") == "driving" for r in (raw.get("routes") or [])
    ):
        vehicles.append(_convert_v1_vehicle(raw_vehicle, "default-vehicle", "owned"))
    if has_rental_route:
        vehicles.append(_convert_v1_vehicle(raw_vehicle, "default-rental-vehicle", "rental"))

    # Routes: keep option_ids mapping in memory to synthesize transport_options, strip from v2 routes
    route_option_links: dict[str, list[str]] = {}
    v2_routes: list[dict[str, Any]] = []
    for raw_route in raw.get("routes") or []:
        r_copy = dict(raw_route)
        opt_ids = list(r_copy.pop("option_ids", None) or [])
        r_id = str(r_copy.get("id") or f"route-{len(v2_routes) + 1}")
        r_copy["id"] = r_id
        route_option_links[r_id] = opt_ids

        r_origin = normalize_place(r_copy.get("origin") or origin_place["name_zh"], default_jurisdiction="CN")
        r_dest = normalize_place(r_copy.get("destination") or destinations[0]["name_zh"], default_jurisdiction="CN")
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

    # Tickets: train_no -> service_no, price_cny -> fare, strip option_ids
    ticket_option_links: dict[str, list[str]] = {}
    ticket_is_return: dict[str, bool] = {}
    v2_tickets: list[dict[str, Any]] = []
    start_date_str = str(raw_trip.get("start_date") or "")
    end_date_str = str(raw_trip.get("end_date") or start_date_str)
    for idx, raw_ticket in enumerate(raw.get("tickets") or []):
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
        t_copy.setdefault("fare_status", "live_exact" if t_copy.get("fare") is not None else "unavailable_schedule_only")
        t_copy.setdefault("taxes_included", True)
        t_copy.setdefault("taxes_and_fees", None)
        v2_tickets.append(t_copy)

    # Synthesize transport_options[] from v1 option_ids
    option_defs = [
        ("self_drive", "全程自驾", "self_drive"),
        ("hsr", "全程高铁", "hsr"),
        ("hybrid", "高铁 + 目的地租车", "hsr_rental"),
    ]
    transport_options: list[dict[str, Any]] = []
    for opt_id, opt_name, opt_template in option_defs:
        outbound_legs: list[dict[str, Any]] = []
        mid_legs: list[dict[str, Any]] = []
        return_legs: list[dict[str, Any]] = []

        for ticket in v2_tickets:
            links = ticket_option_links.get(ticket["id"], [])
            if not links or opt_id in links:
                is_ret = ticket_is_return.get(ticket["id"], False)
                t_origin = ticket.get("origin_hub") or origin_place
                t_dest = ticket.get("destination_hub") or destinations[0]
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

    # Hotels: nightly_rate_cny -> nightly_rate, amap_source_id -> poi_source_id
    v2_hotels: list[dict[str, Any]] = []
    for raw_hotel in raw.get("hotels") or []:
        h_copy = dict(raw_hotel)
        nightly = h_copy.pop("nightly_rate_cny", None)
        if nightly not in (None, "") and "nightly_rate" not in h_copy:
            h_copy["nightly_rate"] = make_money(nightly, currency)
        amap_src = h_copy.pop("amap_source_id", None)
        if amap_src and "poi_source_id" not in h_copy:
            h_copy["poi_source_id"] = amap_src
        v2_hotels.append(h_copy)

    # Energy POIs: name -> name_zh
    v2_energy_pois: list[dict[str, Any]] = []
    for raw_poi in raw.get("energy_pois") or []:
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

    # For persistent v1->v2 upgrade, ensure round-trip/open-jaw self_drive closes topology with a mirrored return leg
    is_one_way_v2 = "return_to" in v2_trip and v2_trip.get("return_to") is None
    if persistent_upgrade and not is_one_way_v2:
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
                ret_route["travel_regions"] = derive_travel_regions(
                    [ret_route["origin"], ret_route["destination"]]
                )
                v2_routes.append(ret_route)
                v2_routes_by_id[ret_route_id] = ret_route
                # Mirror corridor energy POIs onto the return route so cumulative range validation matches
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

    # Convert legacy cost_comparison if present so no *_cny leaks into upgraded v2
    raw_cc = raw.get("cost_comparison")
    v2_cost_comparison: dict[str, Any] | None = None
    if isinstance(raw_cc, dict):
        v2_cc = copy.deepcopy(raw_cc)
        if "currency" in v2_cc and "settlement_currency" not in v2_cc:
            v2_cc["settlement_currency"] = v2_cc.pop("currency")
        for opt in v2_cc.get("options") or []:
            if isinstance(opt, dict) and "total_cny" in opt:
                opt["total"] = opt.pop("total_cny")
        v2_cost_comparison = v2_cc

    daily_plan_option_id = (
        raw.get("daily_plan_option_id")
        or (v2_cost_comparison or {}).get("recommended_option_id")
        or (transport_options[0]["id"] if transport_options else None)
    )

    # Daily plans: timezone, base_place, typed lodging, food_recommendations poi_source_id & price_hint
    hotel_by_source = {h.get("source_id"): h for h in v2_hotels if h.get("source_id")}
    hotel_by_name = {h.get("name"): h for h in v2_hotels if h.get("name")}
    v2_daily_plans: list[dict[str, Any]] = []
    for raw_day in raw.get("daily_plans") or []:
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

    # Bind upgraded daily_plans cleanly to the primary option (leg_ids, return_home ref, primary-only driving)
    if persistent_upgrade and daily_plan_option_id and v2_daily_plans:
        primary_opt = next((o for o in transport_options if o.get("id") == daily_plan_option_id), None)
        if primary_opt:
            p_legs = [leg for leg in (primary_opt.get("legs") or []) if isinstance(leg, dict) and leg.get("id")]
            p_legs_by_id = {str(leg["id"]): leg for leg in p_legs}
            p_routes_by_id = {str(r["id"]): r for r in v2_routes if r.get("id")}
            primary_driving_routes = {
                str(leg["route_id"])
                for leg in p_legs
                if leg.get("mode") in DRIVING_MODES and leg.get("route_id")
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
                str(l["id"]) for l in p_legs if l.get("role") in ("outbound", "airport_transfer", "station_transfer")
            ]
            mid_ids = [str(l["id"]) for l in p_legs if l.get("role") in ("in_destination", "intercity")]
            return_ids = [str(l["id"]) for l in p_legs if l.get("role") == "return"]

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
                        ret_candidates = [
                            p_legs_by_id[lid] for lid in deduped if p_legs_by_id[lid].get("role") == "return"
                        ] or [l for l in p_legs if l.get("role") == "return"] or p_legs
                        if ret_candidates:
                            ref_leg = ret_candidates[-1]
                            lodging["leg_id"] = ref_leg["id"]
                            if ref_leg.get("route_id"):
                                lodging["route_id"] = ref_leg["route_id"]
                            elif ref_leg.get("ticket_id"):
                                lodging["ticket_id"] = ref_leg["ticket_id"]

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
    for passthrough in ("inspiration_notes", "weather_attempts", "energy_plan", "trip_fees", "travel_prep", "generated_at"):
        if passthrough in raw:
            adapted[passthrough] = raw[passthrough]
    return adapted


def upgrade_bundle_v1_to_v2(bundle: dict[str, Any]) -> dict[str, Any]:
    """Explicitly convert a v1 Trip Bundle into a schema-valid persisted trip_bundle.v2."""
    return adapt_bundle_v1_to_v2(bundle, persistent_upgrade=True)


def _load_json(path: str) -> dict[str, Any]:
    if path == "-":
        return json.load(sys.stdin)
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    upgrade_cmd = sub.add_parser(
        "upgrade",
        help="Explicitly convert a v1 Trip Bundle JSON into a clean persisted trip_bundle.v2 JSON",
    )
    upgrade_cmd.add_argument("input", help="v1 Trip Bundle JSON path, or - for stdin")
    upgrade_cmd.add_argument("--output", "-o", help="output path for trip_bundle.v2 JSON")
    upgrade_cmd.add_argument("--pretty", action="store_true", help="pretty-print JSON output")

    args = parser.parse_args(argv)

    try:
        if args.command == "upgrade":
            raw = _load_json(args.input)
            upgraded = upgrade_bundle_v1_to_v2(raw)
            legacy_violations = find_legacy_fields_in_v2(upgraded)
            if legacy_violations:
                raise ValueError("upgraded bundle still contains legacy fields: " + ", ".join(legacy_violations))
            text = json.dumps(
                upgraded,
                ensure_ascii=False,
                indent=2 if args.pretty else None,
                sort_keys=True,
            )
            if args.output:
                out = Path(args.output)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(text + "\n", encoding="utf-8")
            else:
                print(text)
            return 0
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
