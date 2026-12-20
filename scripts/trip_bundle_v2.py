#!/usr/bin/env python3
"""Shared domain core for Trip Bundle v2 (ADR-0001, ADR-0002, ADR-0003, ADR-0005).

Provides:
- Immutable, crash-proof single-pass indexed `TripBundle` (`load_trip_bundle` /
  `TripBundle.from_raw`) with bound `OptionView` handles, uniform `IndexedPool`
  anomaly capture, read-only `.raw` visibility, unified strict-uniqueness
  Transport Leg vehicle resolution, explicit scoped Risk Entry matching, and
  deterministic per-bucket FX Snapshot settlement
- Centralized single-source catalogs (`V2_SOURCE_REF_KEYS`, `CANONICAL_COMPONENTS`,
  `COMPONENT_LABELS_ZH`, `PROFILE_LABELS_ZH`, `FATIGUE_LABELS_ZH`,
  `FATIGUE_SHORT_LABELS_ZH`, `TRUNK_ROLES`, `HUB_TRANSFER_ROLES`)
- Thin `upgrade <v1.json> -o <v2.json>` CLI delegating to `scripts/v1_compat.py`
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
import math
import re
import sys
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from types import MappingProxyType
from typing import Any, Generic, TypeVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


SCHEMA_VERSION_V1 = "trip_bundle.v1"
SCHEMA_VERSION_V2 = "trip_bundle.v2"
COST_COMPARISON_SCHEMA_VERSION = "cost_comparison.v2"
TIE_BREAK_MARGIN = Decimal("2.0")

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
TRUNK_ROLES = frozenset({"outbound", "intercity", "return"})
HUB_TRANSFER_ROLES = frozenset({"airport_transfer", "station_transfer"})
TOLL_STATUSES_V2 = frozenset({"provided", "confirmed_zero", "missing_estimate", "pass_covered"})
LODGING_TYPES = ("hotel", "in_transit", "return_home", "self_arranged")

V2_SOURCE_REF_KEYS: tuple[str, ...] = (
    "source_id",
    "poi_source_id",
    "toll_source_id",
    "fare_source_id",
    "fuel_price_source_id",
    "charge_price_source_id",
)

CANONICAL_COMPONENTS: tuple[str, ...] = (
    "tickets",
    "ticket_taxes_and_baggage",
    "hub_transfers",
    "hotels",
    "rental",
    "driving_energy",
    "tolls",
    "passes",
    "parking",
    "local_transit",
    "entry_and_option_fees",
    "meals",
    "misc",
)

COMPONENT_LABELS_ZH: dict[str, str] = {
    "tickets": "票务（机票/火车）",
    "ticket_taxes_and_baggage": "税费与托运行李",
    "hub_transfers": "枢纽接驳",
    "hotels": "住宿",
    "rental": "目的地租车",
    "driving_energy": "燃油 / 补能",
    "tolls": "高速 / 过路费",
    "passes": "通票 / 高速贴",
    "parking": "停车",
    "local_transit": "市内交通",
    "entry_and_option_fees": "签证与方案附加费",
    "meals": "餐饮估算",
    "misc": "杂项备用",
}

PROFILE_LABELS_ZH: dict[str, str] = {
    "balanced": "均衡优先",
    "budget_first": "省钱优先",
    "time_first": "省时优先",
    "low_fatigue": "低疲劳优先",
}

FATIGUE_LABELS_ZH: dict[str, str] = {
    "none": "无驾驶",
    "low": "低疲劳",
    "moderate": "中等疲劳",
    "high": "高疲劳",
    "extreme": "极高疲劳",
}

FATIGUE_SHORT_LABELS_ZH: dict[str, str] = {
    "none": "无驾驶",
    "low": "低",
    "moderate": "中",
    "high": "高",
    "extreme": "极高",
}

RISK_SEVERITY_RANK: dict[str, int] = {
    "info": 0,
    "low": 1,
    "medium": 2,
    "high": 3,
    "critical": 4,
}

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


def collect_v2_source_refs(value: Any) -> set[str]:
    """Recursively collect every Source Entry ID referenced inside a v2 structure."""
    refs: set[str] = set()
    if isinstance(value, Mapping):
        for key, child in value.items():
            if key in V2_SOURCE_REF_KEYS and child:
                refs.add(str(child))
            elif key in ("source_ids", "verified_source_ids") and isinstance(child, (list, tuple)):
                refs.update(str(item) for item in child if item)
            else:
                refs.update(collect_v2_source_refs(child))
    elif isinstance(value, (list, tuple)):
        for item in value:
            refs.update(collect_v2_source_refs(item))
    return refs


def normalize_risk_severity(
    risk_or_severity: Any,
    *,
    code: str | None = None,
) -> str:
    """Normalize a Risk Entry's severity to canonical display levels ('high'|'medium'|'low'|'info').

    Maps 'critical' -> 'high' for display while preserving 'critical' >= 'high' in severity ranking.
    """
    if isinstance(risk_or_severity, Mapping):
        raw_sev = str(risk_or_severity.get("severity") or "").strip().lower()
        raw_code = str(risk_or_severity.get("code") or code or "").strip().lower()
    elif hasattr(risk_or_severity, "severity") and hasattr(risk_or_severity, "code"):
        return str(risk_or_severity.severity)
    else:
        raw_sev = str(risk_or_severity or "").strip().lower()
        raw_code = str(code or "").strip().lower()

    if raw_sev == "critical":
        return "high"
    if raw_sev in ("high", "medium", "low", "info"):
        return raw_sev
    return RISK_CODE_SEVERITY.get(raw_code, "medium")


def is_v2_bundle(bundle: dict[str, Any]) -> bool:
    return isinstance(bundle, dict) and bundle.get("schema_version") == SCHEMA_VERSION_V2


def is_v1_bundle(bundle: dict[str, Any]) -> bool:
    return isinstance(bundle, dict) and bundle.get("schema_version") in (None, "", SCHEMA_VERSION_V1)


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

    destination_summary = " / ".join(str(dest.get("name_zh") or "") for dest in destinations)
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


def fx_snapshot_key(snap: Mapping[str, Any]) -> tuple[str, str, str]:
    """Canonical deduplication key for an FX Snapshot record."""
    return (
        str(snap.get("base") or "").upper(),
        str(snap.get("quote") or "").upper(),
        str(snap.get("source_id") or ""),
    )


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
            used_by_key.setdefault(fx_snapshot_key(snap), snap)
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


def energy_poi_kind_for_vehicle(vehicle: Mapping[str, Any] | ResolvedVehicle | None) -> str:
    """Return canonical energy POI kind ('charging_station', 'gas_station_or_charging_station', or 'gas_station')."""
    if isinstance(vehicle, ResolvedVehicle):
        raw_energy: Any = vehicle.energy_type
    elif isinstance(vehicle, Mapping):
        raw_energy = vehicle.get("energy_type")
    else:
        raw_energy = None
    bucket = normalize_energy_bucket(str(raw_energy) if raw_energy is not None else None)
    if bucket == "ev":
        return "charging_station"
    if bucket == "hybrid":
        return "gas_station_or_charging_station"
    return "gas_station"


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
            raw_reserve = resolved.get("reserve_ratio")
            reserve = 0.20 if raw_reserve in (None, "") else float(raw_reserve)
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
# Immutable read-only raw wrappers & indexed Trip Bundle query core
# ---------------------------------------------------------------------------

T = TypeVar("T")

POOL_ANOMALY_KINDS: tuple[str, ...] = (
    "non_object_root",
    "non_list_pool",
    "non_object_entry",
    "missing_id",
    "non_string_id",
    "duplicate_id",
)

VEHICLE_RESOLUTION_STATUSES: tuple[str, ...] = (
    "resolved",
    "missing",
    "unknown_id",
    "ambiguous",
)


class _ReadOnlyDict(dict[str, Any]):
    """Read-only dict subclass preserving isinstance(..., dict) and json/deepcopy ergonomics."""

    def _readonly(self, *_args: Any, **_kwargs: Any) -> Any:
        raise TypeError("TripBundle raw records are read-only")

    __setitem__ = _readonly
    __delitem__ = _readonly
    pop = _readonly
    popitem = _readonly
    clear = _readonly
    update = _readonly
    setdefault = _readonly
    __ior__ = _readonly

    def __copy__(self) -> dict[str, Any]:
        return dict(self)

    def __deepcopy__(self, memo: dict[int, Any]) -> dict[str, Any]:
        return {copy.deepcopy(k, memo): copy.deepcopy(v, memo) for k, v in self.items()}


class _ReadOnlyList(list[Any]):
    """Read-only list subclass preserving isinstance(..., list) and json/deepcopy ergonomics."""

    def _readonly(self, *_args: Any, **_kwargs: Any) -> Any:
        raise TypeError("TripBundle raw records are read-only")

    __setitem__ = _readonly
    __delitem__ = _readonly
    append = _readonly
    extend = _readonly
    insert = _readonly
    pop = _readonly
    remove = _readonly
    clear = _readonly
    reverse = _readonly
    sort = _readonly
    __iadd__ = _readonly
    __imul__ = _readonly

    def __copy__(self) -> list[Any]:
        return list(self)

    def __deepcopy__(self, memo: dict[int, Any]) -> list[Any]:
        return [copy.deepcopy(v, memo) for v in self]


def _freeze_raw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return _ReadOnlyDict({str(k): _freeze_raw(v) for k, v in value.items()})
    if isinstance(value, list):
        return _ReadOnlyList([_freeze_raw(v) for v in value])
    if isinstance(value, tuple):
        return tuple(_freeze_raw(v) for v in value)
    return value


def _opt_str(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip()
        return text or None
    text = str(value).strip()
    return text or None


def _safe_int(value: Any) -> int | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if isinstance(value, Decimal) and not value.is_finite():
        return None
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _safe_float(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num or num in (float("inf"), float("-inf")):
        return None
    return num


def _safe_decimal(value: Any) -> Decimal | None:
    try:
        return parse_decimal(value)
    except (TypeError, ValueError):
        return None


def parse_iso_date(value: Any) -> date | None:
    """Safely parse a YYYY-MM-DD string into a date object, returning None on invalid/missing values."""
    text = _opt_str(value)
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


_safe_iso_date = parse_iso_date


def parse_iso_offset_minutes(iso_ts: Any) -> int | None:
    """Parse an ISO-8601 timestamp's UTC offset in minutes, or None when naive/invalid."""
    text = _opt_str(iso_ts)
    if not text:
        return None
    normalized = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        match = re.search(r"([+-])(\d{2}):(\d{2})$", text)
        if not match:
            return None
        sign, hh, mm = match.groups()
        total = int(hh) * 60 + int(mm)
        return -total if sign == "-" else total
    off = dt.utcoffset()
    if off is None:
        return None
    return int(off.total_seconds() // 60)


def _safe_iso_utc(value: Any) -> tuple[datetime | None, str | None]:
    if value in (None, ""):
        return None, None
    try:
        return parse_iso_to_utc(str(value)), None
    except ValueError as exc:
        return None, str(exc)


def _safe_jurisdiction(value: Any) -> str | None:
    if value in (None, ""):
        return None
    try:
        return validate_jurisdiction(value)
    except ValueError:
        return None


def _safe_timezone(value: Any) -> str | None:
    if value in (None, ""):
        return None
    try:
        return validate_timezone(value)
    except ValueError:
        return None


def _safe_duration_int(value: Any) -> int | None:
    num = _safe_float(value)
    if num is None:
        return None
    return int(round(num))


@dataclass(frozen=True)
class PoolAnomaly:
    pool: str
    kind: str
    index: int | None = None
    item_id: str | None = None
    detail: str = ""


@dataclass(frozen=True)
class IndexedPool(Generic[T]):
    name: str
    present: bool
    is_list: bool
    items: tuple[T, ...]
    by_id: Mapping[str, T]
    anomalies: tuple[PoolAnomaly, ...]

    def get(self, item_id: str | None, default: T | None = None) -> T | None:
        if not item_id or not isinstance(item_id, str):
            return default
        return self.by_id.get(item_id, default)

    def __len__(self) -> int:
        return len(self.items)

    def __iter__(self) -> Iterator[T]:
        return iter(self.items)

    def __contains__(self, item_id: object) -> bool:
        return isinstance(item_id, str) and item_id in self.by_id

    def __bool__(self) -> bool:
        return bool(self.items)


def _build_indexed_pool(
    parent: Mapping[str, Any],
    key: str,
    pool_name: str,
    builder: Any,
    *,
    require_id: bool = True,
    id_field: str = "id",
) -> IndexedPool[Any]:
    present = key in parent
    if not present:
        return IndexedPool(
            name=pool_name,
            present=False,
            is_list=False,
            items=(),
            by_id=MappingProxyType({}),
            anomalies=(),
        )

    raw_pool = parent.get(key)
    if not isinstance(raw_pool, list):
        return IndexedPool(
            name=pool_name,
            present=True,
            is_list=False,
            items=(),
            by_id=MappingProxyType({}),
            anomalies=(
                PoolAnomaly(
                    pool=pool_name,
                    kind="non_list_pool",
                    index=None,
                    item_id=None,
                    detail=f"{pool_name} must be a list, got {type(raw_pool).__name__}",
                ),
            ),
        )

    items: list[Any] = []
    by_id: dict[str, Any] = {}
    anomalies: list[PoolAnomaly] = []

    for idx, entry in enumerate(raw_pool):
        if not isinstance(entry, Mapping):
            anomalies.append(
                PoolAnomaly(
                    pool=pool_name,
                    kind="non_object_entry",
                    index=idx,
                    item_id=None,
                    detail=f"{pool_name}[{idx}] must be an object, got {type(entry).__name__}",
                )
            )
            continue

        raw_id = entry.get(id_field)
        resolved_id = ""
        if raw_id is None or (isinstance(raw_id, str) and not raw_id.strip()):
            if require_id:
                anomalies.append(
                    PoolAnomaly(
                        pool=pool_name,
                        kind="missing_id",
                        index=idx,
                        item_id=None,
                        detail=f"{pool_name}[{idx}].{id_field} is missing",
                    )
                )
        elif not isinstance(raw_id, str):
            anomalies.append(
                PoolAnomaly(
                    pool=pool_name,
                    kind="non_string_id",
                    index=idx,
                    item_id=None,
                    detail=f"{pool_name}[{idx}].{id_field} must be a string, got {type(raw_id).__name__}",
                )
            )
        else:
            resolved_id = raw_id

        built = builder(entry, idx, resolved_id)
        items.append(built)

        if resolved_id:
            if resolved_id in by_id:
                anomalies.append(
                    PoolAnomaly(
                        pool=pool_name,
                        kind="duplicate_id",
                        index=idx,
                        item_id=resolved_id,
                        detail=f"duplicate {pool_name} {id_field}: {resolved_id}",
                    )
                )
            else:
                by_id[resolved_id] = built

    return IndexedPool(
        name=pool_name,
        present=True,
        is_list=True,
        items=tuple(items),
        by_id=MappingProxyType(by_id),
        anomalies=tuple(anomalies),
    )


@dataclass(frozen=True)
class ResolvedSource:
    id: str
    index: int
    provider: str
    label: str
    retrieved_at: str
    details: str
    attribution: str | None
    raw: Mapping[str, Any]


@dataclass(frozen=True)
class ResolvedVehicle:
    id: str
    index: int
    ownership: str
    energy_type: str | None
    energy_bucket: str | None
    vehicle_class: str | None
    specs: Mapping[str, Any] | None
    specs_error: str | None
    raw: Mapping[str, Any]


@dataclass(frozen=True)
class ResolvedRoute:
    id: str
    index: int
    mode: str
    distance_km: Decimal | None
    duration_min: int | None
    toll_status: str
    jurisdictions: tuple[str, ...]
    travel_regions: tuple[str, ...]
    raw: Mapping[str, Any]


@dataclass(frozen=True)
class ResolvedTicket:
    id: str
    index: int
    transport_type: str
    duration_min: int | None
    depart_at_utc: datetime | None
    arrive_at_utc: datetime | None
    depart_at_error: str | None
    arrive_at_error: str | None
    is_overnight: bool
    depart_local_date: date | None
    arrive_local_date: date | None
    local_day_delta: int | None
    depart_offset_min: int | None
    arrive_offset_min: int | None
    utc_offset_delta_hours: float | None
    idl_crossing_direction: str | None
    raw: Mapping[str, Any]


@dataclass(frozen=True)
class ResolvedHotel:
    id: str
    index: int
    name: str
    option_ids: tuple[str, ...]
    travel_region: str | None
    jurisdiction: str | None
    check_in: date | None
    check_out: date | None
    overnight_charging_confirmed: bool
    raw: Mapping[str, Any]

    def applies_to(self, option_id: str) -> bool:
        return (not self.option_ids) or (bool(option_id) and option_id in self.option_ids)


@dataclass(frozen=True)
class ResolvedRisk:
    index: int
    code: str
    severity: str
    raw_severity: str
    severity_rank: int
    option_id: str | None
    vehicle_id: str | None
    leg_id: str | None
    route_id: str | None
    ticket_id: str | None
    hotel_id: str | None
    day_index: int | None
    date: str | None
    jurisdiction: str | None
    raw: Mapping[str, Any]


@dataclass(frozen=True)
class ResolvedDailyPlan:
    index: int
    day_index: int | None
    date_str: str | None
    parsed_date: date | None
    timezone: str | None
    leg_ids: tuple[str, ...]
    lodging_type: str | None
    lodging_hotel_id: str | None
    raw: Mapping[str, Any]


@dataclass(frozen=True)
class ResolvedPass:
    id: str
    index: int
    pass_type: str
    raw: Mapping[str, Any]


@dataclass(frozen=True)
class ResolvedTripFee:
    id: str
    index: int
    option_ids: tuple[str, ...]
    raw: Mapping[str, Any]

    def applies_to(self, option_id: str) -> bool:
        return (not self.option_ids) or (bool(option_id) and option_id in self.option_ids)


@dataclass(frozen=True)
class ResolvedFxRate:
    index: int
    base: str | None
    quote: str | None
    rate: Decimal | None
    source_id: str | None
    raw: Mapping[str, Any]


@dataclass(frozen=True)
class ResolvedEnergyPoi:
    id: str
    index: int
    route_id: str | None
    leg_id: str | None
    kind: str
    km_marker: float | None
    raw: Mapping[str, Any]


@dataclass(frozen=True)
class VehicleResolution:
    status: str
    vehicle: ResolvedVehicle | None = None
    requested_id: str | None = None
    required_ownership: str | None = None
    ownership_mismatch: bool = False
    candidate_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class LegGeo:
    origin_jurisdiction: str | None
    destination_jurisdiction: str | None
    jurisdictions: tuple[str, ...]
    travel_regions: tuple[str, ...]
    border_crossing_type: str
    border_crossing: Mapping[str, Any]


@dataclass(frozen=True)
class LegConnection:
    prev_leg_index: int
    prev_leg_id: str
    curr_leg_index: int
    curr_leg_id: str
    is_explicit: bool
    is_same_direction_trunk: bool
    is_self_transfer: bool
    actual_wait_min: int | None
    effective_wait_min: int | None
    min_connection_min: int | None
    connected_for_validation: bool
    connected_for_costing: bool
    raw: Mapping[str, Any] | None


@dataclass(frozen=True)
class LegBuffer:
    spec_key: str
    total_min: int
    pre_recommended_min: int
    pre_floor_min: int
    post_recommended_min: int
    post_floor_min: int
    explicit_buffer_min: int | None
    effective_floor_min: int
    effective_recommended_min: int
    default_costing_buffer_min: int


@dataclass(frozen=True)
class SettlementItem:
    amount: Decimal
    currency: str
    min_amount: Decimal | None = None
    max_amount: Decimal | None = None
    range_currency: str | None = None


@dataclass(frozen=True)
class SettlementResult:
    settlement_currency: str
    components: Mapping[str, str]
    component_decimals: Mapping[str, Decimal]
    original_currency_components: Mapping[str, Mapping[str, str]]
    original_currency_totals: Mapping[str, str]
    total_dec: Decimal
    total: str
    total_min_dec: Decimal
    total_min: str
    total_max_dec: Decimal
    total_max: str
    used_fx: tuple[Mapping[str, Any], ...]
    missing_fx_pairs: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class ResolvedLeg:
    id: str
    index: int
    option_id: str
    role: str
    mode: str
    route_id: str | None
    ticket_id: str | None
    vehicle_id: str | None
    pass_id: str | None
    route: ResolvedRoute | None
    ticket: ResolvedTicket | None
    vehicle: VehicleResolution
    geo: LegGeo
    connection: LegConnection | None
    buffer: LegBuffer
    duration_min: int | None
    local_day_index: int | None
    local_date: str | None
    is_overnight: bool
    is_driving: bool
    is_trunk: bool
    is_hub_transfer: bool
    rental_vehicle_key: str | None
    raw: Mapping[str, Any]


@dataclass(frozen=True)
class ResolvedOption:
    id: str
    index: int
    name: str
    template: str
    applicability: str
    not_applicable_reason: str | None
    legs: IndexedPool[ResolvedLeg]
    passes: IndexedPool[ResolvedPass]
    connections: Mapping[int, LegConnection]
    rental_handover_bounds: Mapping[str, tuple[str, str]]
    first_rental_leg_ids: frozenset[str]
    last_rental_leg_ids: frozenset[str]
    overnight_legs_count: int
    applicable_hotels: tuple[ResolvedHotel, ...]
    applicable_trip_fees: tuple[ResolvedTripFee, ...]
    raw: Mapping[str, Any]

    @property
    def is_applicable(self) -> bool:
        return self.applicability == "applicable"


@dataclass(frozen=True)
class OptionView:
    """Option-scoped handle binding a ResolvedOption to its TripBundle."""

    bundle: TripBundle
    option: ResolvedOption

    @property
    def id(self) -> str:
        return self.option.id

    @property
    def index(self) -> int:
        return self.option.index

    @property
    def name(self) -> str:
        return self.option.name

    @property
    def template(self) -> str:
        return self.option.template

    @property
    def applicability(self) -> str:
        return self.option.applicability

    @property
    def is_applicable(self) -> bool:
        return self.option.is_applicable

    @property
    def not_applicable_reason(self) -> str | None:
        return self.option.not_applicable_reason

    @property
    def legs(self) -> IndexedPool[ResolvedLeg]:
        return self.option.legs

    @property
    def passes(self) -> IndexedPool[ResolvedPass]:
        return self.option.passes

    @property
    def raw(self) -> Mapping[str, Any]:
        return self.option.raw

    @property
    def connections(self) -> Mapping[int, LegConnection]:
        return self.option.connections

    @property
    def rental_handover_bounds(self) -> Mapping[str, tuple[str, str]]:
        return self.option.rental_handover_bounds

    @property
    def first_rental_leg_ids(self) -> frozenset[str]:
        return self.option.first_rental_leg_ids

    @property
    def last_rental_leg_ids(self) -> frozenset[str]:
        return self.option.last_rental_leg_ids

    @property
    def overnight_legs_count(self) -> int:
        return self.option.overnight_legs_count

    @property
    def applicable_hotels(self) -> tuple[ResolvedHotel, ...]:
        return self.option.applicable_hotels

    @property
    def applicable_trip_fees(self) -> tuple[ResolvedTripFee, ...]:
        return self.option.applicable_trip_fees

    @property
    def driving_legs(self) -> tuple[ResolvedLeg, ...]:
        return tuple(leg for leg in self.option.legs.items if leg.is_driving)

    @property
    def rental_legs(self) -> tuple[ResolvedLeg, ...]:
        return tuple(leg for leg in self.option.legs.items if leg.mode == "rental_car")

    @property
    def trunk_legs(self) -> tuple[ResolvedLeg, ...]:
        return tuple(leg for leg in self.option.legs.items if leg.is_trunk)

    @property
    def hub_transfer_legs(self) -> tuple[ResolvedLeg, ...]:
        return tuple(leg for leg in self.option.legs.items if leg.is_hub_transfer)

    @property
    def has_driving_legs(self) -> bool:
        return any(leg.is_driving for leg in self.option.legs.items)

    def cost_input(self, key: str, default: Any = None) -> tuple[Any, bool]:
        """Resolve a cost_inputs value with per-option override, returning (value, is_override)."""
        return self.bundle.cost_input(key, option_id=self.id, default=default)

    def matching_risks(
        self,
        codes: str | Iterable[str] | None = None,
        *,
        vehicle_id: str | None = None,
        leg_id: str | None = None,
        route_id: str | None = None,
        ticket_id: str | None = None,
        hotel_id: str | None = None,
        day_index: int | None = None,
        date: str | None = None,
        jurisdiction: str | None = None,
        min_severity: str | None = None,
        require_scope_coverage: bool = False,
    ) -> tuple[ResolvedRisk, ...]:
        return self.bundle.matching_risks(
            codes,
            option_id=self.id,
            vehicle_id=vehicle_id,
            leg_id=leg_id,
            route_id=route_id,
            ticket_id=ticket_id,
            hotel_id=hotel_id,
            day_index=day_index,
            date=date,
            jurisdiction=jurisdiction,
            min_severity=min_severity,
            require_scope_coverage=require_scope_coverage,
        )

    def has_risk(
        self,
        codes: str | Iterable[str] | None = None,
        *,
        vehicle_id: str | None = None,
        leg_id: str | None = None,
        route_id: str | None = None,
        ticket_id: str | None = None,
        hotel_id: str | None = None,
        day_index: int | None = None,
        date: str | None = None,
        jurisdiction: str | None = None,
        min_severity: str | None = None,
        require_scope_coverage: bool = True,
    ) -> bool:
        return bool(
            self.matching_risks(
                codes,
                vehicle_id=vehicle_id,
                leg_id=leg_id,
                route_id=route_id,
                ticket_id=ticket_id,
                hotel_id=hotel_id,
                day_index=day_index,
                date=date,
                jurisdiction=jurisdiction,
                min_severity=min_severity,
                require_scope_coverage=require_scope_coverage,
            )
        )

    def resolve_schedule_date(self, leg: ResolvedLeg | str) -> tuple[int | None, str | None]:
        """Resolve (day_index, ISO date) for a leg, consulting daily_plans ONLY when bound to this option.

        Strictly preserves ADR-0002 separation: leg.local_day_index / leg.local_date never touch daily_plans,
        and unchosen options never inherit daily_plans links or IDL dates from the primary option.
        """
        target = self.legs.get(leg) if isinstance(leg, str) else leg
        if target is None:
            return None, None

        day_idx = target.local_day_index
        day_date = target.local_date
        trip_start = self.bundle.start_date

        dp_opt = self.bundle.daily_plan_option_id
        use_daily_links = (not dp_opt) or (dp_opt == self.id)

        day_index_to_date: dict[int, str] = {}
        date_to_day_index: dict[str, int] = {}
        if use_daily_links:
            leg_to_day: dict[str, tuple[int | None, str | None]] = {}
            route_to_day: dict[str, tuple[int | None, str | None]] = {}
            for dp in self.bundle.daily_plans.items:
                if dp.day_index is not None and dp.date_str:
                    day_index_to_date[dp.day_index] = dp.date_str
                    date_to_day_index[dp.date_str] = dp.day_index
                for lid in dp.leg_ids:
                    leg_to_day.setdefault(lid, (dp.day_index, dp.date_str))
                driving = dp.raw.get("driving")
                if isinstance(driving, Mapping):
                    raw_d_legs = driving.get("leg_ids")
                    if isinstance(raw_d_legs, (list, tuple)):
                        for lid in raw_d_legs:
                            if lid:
                                leg_to_day.setdefault(str(lid), (dp.day_index, dp.date_str))
                    if driving.get("route_id"):
                        route_to_day.setdefault(str(driving["route_id"]), (dp.day_index, dp.date_str))
                    raw_d_routes = driving.get("route_ids")
                    if isinstance(raw_d_routes, (list, tuple)):
                        for rid in raw_d_routes:
                            if rid:
                                route_to_day.setdefault(str(rid), (dp.day_index, dp.date_str))

            if day_idx is None or day_date is None:
                inferred = (
                    leg_to_day.get(target.id)
                    if target.id
                    else None
                ) or (
                    route_to_day.get(target.route_id)
                    if target.route_id
                    else None
                )
                if inferred:
                    if day_idx is None:
                        day_idx = inferred[0]
                    if day_date is None:
                        day_date = inferred[1]

        if day_idx is not None and day_date is None:
            if day_idx in day_index_to_date:
                day_date = day_index_to_date[day_idx]
            elif trip_start is not None:
                day_date = (trip_start + timedelta(days=day_idx - 1)).isoformat()

        if day_date is not None and day_idx is None:
            if day_date in date_to_day_index:
                day_idx = date_to_day_index[day_date]
            elif trip_start is not None:
                parsed = _safe_iso_date(day_date)
                if parsed is not None:
                    day_idx = (parsed - trip_start).days + 1

        return day_idx, day_date


def _parse_option_ids(raw: Mapping[str, Any]) -> tuple[str, ...]:
    raw_ids = raw.get("option_ids")
    if not isinstance(raw_ids, list):
        return ()
    return tuple(str(item).strip() for item in raw_ids if item not in (None, "") and str(item).strip())


def _build_source(entry: Mapping[str, Any], idx: int, sid: str) -> ResolvedSource:
    return ResolvedSource(
        id=sid,
        index=idx,
        provider=str(entry.get("provider") or ""),
        label=str(entry.get("label") or ""),
        retrieved_at=str(entry.get("retrieved_at") or ""),
        details=str(entry.get("details") or ""),
        attribution=_opt_str(entry.get("attribution")),
        raw=entry,
    )


def _build_vehicle(entry: Mapping[str, Any], idx: int, vid: str) -> ResolvedVehicle:
    raw_own = str(entry.get("ownership") or "owned").strip().lower()
    raw_energy = _opt_str(entry.get("energy_type"))
    energy_type = raw_energy.lower() if raw_energy else None
    vclass = _opt_str(entry.get("vehicle_class"))
    specs: Mapping[str, Any] | None = None
    specs_error: str | None = None
    try:
        specs = _freeze_raw(resolve_vehicle_specs(entry))
    except (TypeError, ValueError) as exc:
        specs_error = str(exc)

    if energy_type:
        bucket: str | None = normalize_energy_bucket(energy_type)
    elif raw_own == "rental":
        bucket = "gasoline"
    else:
        bucket = None

    return ResolvedVehicle(
        id=vid,
        index=idx,
        ownership=raw_own,
        energy_type=energy_type,
        energy_bucket=bucket,
        vehicle_class=vclass.lower() if vclass else None,
        specs=specs,
        specs_error=specs_error,
        raw=entry,
    )


def _build_ticket(entry: Mapping[str, Any], idx: int, tid: str) -> ResolvedTicket:
    dep_utc, dep_err = _safe_iso_utc(entry.get("depart_at"))
    arr_utc, arr_err = _safe_iso_utc(entry.get("arrive_at"))
    dep_str = str(entry.get("depart_at") or "").strip()
    arr_str = str(entry.get("arrive_at") or "").strip()
    is_overnight = len(dep_str) >= 10 and len(arr_str) >= 10 and arr_str[:10] > dep_str[:10]
    dep_local_date = parse_iso_date(dep_str[:10]) if len(dep_str) >= 10 else None
    arr_local_date = parse_iso_date(arr_str[:10]) if len(arr_str) >= 10 else None
    local_day_delta = (
        (arr_local_date - dep_local_date).days
        if (dep_local_date is not None and arr_local_date is not None)
        else None
    )
    dep_off_min = parse_iso_offset_minutes(dep_str)
    arr_off_min = parse_iso_offset_minutes(arr_str)
    utc_offset_delta_hours: float | None = None
    idl_direction: str | None = None
    if dep_off_min is not None and arr_off_min is not None:
        utc_offset_delta_hours = (arr_off_min - dep_off_min) / 60.0
        if utc_offset_delta_hours >= 12.0:
            idl_direction = "westbound"
        elif utc_offset_delta_hours <= -12.0:
            idl_direction = "eastbound"
    dur = _safe_duration_int(entry.get("duration_min"))
    return ResolvedTicket(
        id=tid,
        index=idx,
        transport_type=str(entry.get("transport_type") or "").strip().lower(),
        duration_min=dur,
        depart_at_utc=dep_utc,
        arrive_at_utc=arr_utc,
        depart_at_error=dep_err,
        arrive_at_error=arr_err,
        is_overnight=is_overnight,
        depart_local_date=dep_local_date,
        arrive_local_date=arr_local_date,
        local_day_delta=local_day_delta,
        depart_offset_min=dep_off_min,
        arrive_offset_min=arr_off_min,
        utc_offset_delta_hours=utc_offset_delta_hours,
        idl_crossing_direction=idl_direction,
        raw=entry,
    )


def _build_daily_plan(entry: Mapping[str, Any], idx: int, _did: str) -> ResolvedDailyPlan:
    raw_legs = entry.get("leg_ids")
    leg_ids = (
        tuple(str(item) for item in raw_legs if isinstance(item, str) and item.strip())
        if isinstance(raw_legs, list)
        else ()
    )
    lodging = entry.get("lodging") if isinstance(entry.get("lodging"), Mapping) else None
    lodging_type = _opt_str(lodging.get("type")) if lodging else None
    lodging_hotel_id = _opt_str(lodging.get("hotel_id")) if lodging else None
    date_str = _opt_str(entry.get("date"))
    return ResolvedDailyPlan(
        index=idx,
        day_index=_safe_int(entry.get("day_index")),
        date_str=date_str,
        parsed_date=_safe_iso_date(date_str),
        timezone=_safe_timezone(entry.get("timezone")),
        leg_ids=leg_ids,
        lodging_type=lodging_type.lower() if lodging_type else None,
        lodging_hotel_id=lodging_hotel_id,
        raw=entry,
    )


def _build_risk(entry: Mapping[str, Any], idx: int, _rid: str) -> ResolvedRisk:
    raw_code = str(entry.get("code") or "").strip().lower()
    raw_sev = str(entry.get("severity") or "").strip().lower()
    norm_sev = normalize_risk_severity(entry)
    rank = RISK_SEVERITY_RANK[raw_sev] if raw_sev in RISK_SEVERITY_RANK else RISK_SEVERITY_RANK[norm_sev]
    jur = _safe_jurisdiction(entry.get("jurisdiction"))
    return ResolvedRisk(
        index=idx,
        code=raw_code,
        severity=norm_sev,
        raw_severity=raw_sev,
        severity_rank=rank,
        option_id=_opt_str(entry.get("option_id")),
        vehicle_id=_opt_str(entry.get("vehicle_id")),
        leg_id=_opt_str(entry.get("leg_id")),
        route_id=_opt_str(entry.get("route_id")),
        ticket_id=_opt_str(entry.get("ticket_id")),
        hotel_id=_opt_str(entry.get("hotel_id")),
        day_index=_safe_int(entry.get("day_index")),
        date=_opt_str(entry.get("date")),
        jurisdiction=jur,
        raw=entry,
    )


def _build_fx_rate(entry: Mapping[str, Any], idx: int, _fid: str) -> ResolvedFxRate:
    base = None
    quote = None
    if entry.get("base") not in (None, ""):
        try:
            base = validate_currency(entry.get("base"))
        except ValueError:
            base = None
    if entry.get("quote") not in (None, ""):
        try:
            quote = validate_currency(entry.get("quote"))
        except ValueError:
            quote = None
    rate = _safe_decimal(entry.get("rate"))
    if rate is not None and rate <= 0:
        rate = None
    return ResolvedFxRate(
        index=idx,
        base=base,
        quote=quote,
        rate=rate,
        source_id=_opt_str(entry.get("source_id")),
        raw=entry,
    )


def _build_energy_poi(entry: Mapping[str, Any], idx: int, pid: str) -> ResolvedEnergyPoi:
    return ResolvedEnergyPoi(
        id=pid,
        index=idx,
        route_id=_opt_str(entry.get("route_id")),
        leg_id=_opt_str(entry.get("leg_id")),
        kind=str(entry.get("kind") or "").strip().lower(),
        km_marker=_safe_float(entry.get("km_marker")),
        raw=entry,
    )


def _build_trip_fee(entry: Mapping[str, Any], idx: int, fid: str) -> ResolvedTripFee:
    return ResolvedTripFee(
        id=fid,
        index=idx,
        option_ids=_parse_option_ids(entry),
        raw=entry,
    )


def _build_pass(entry: Mapping[str, Any], idx: int, pid: str) -> ResolvedPass:
    return ResolvedPass(
        id=pid,
        index=idx,
        pass_type=str(entry.get("type") or "").strip().lower(),
        raw=entry,
    )


def extract_route_jurisdictions(
    route: Mapping[str, Any],
    linked_legs: Iterable[Mapping[str, Any]] | None = None,
) -> list[str]:
    """Collect ordered unique ISO-3166-1 alpha-2 jurisdictions from a route and its linked legs."""
    jurs: list[str] = []

    def _add(raw_jur: Any) -> None:
        code = _safe_jurisdiction(raw_jur)
        if code and code not in jurs:
            jurs.append(code)

    for place in (route.get("origin"), route.get("destination")):
        if isinstance(place, Mapping):
            _add(place.get("jurisdiction"))
    raw_transit = route.get("transit_jurisdictions")
    if isinstance(raw_transit, (list, tuple)):
        for raw_extra in raw_transit:
            _add(raw_extra)
    for leg in linked_legs or ():
        if not isinstance(leg, Mapping):
            continue
        for place in (leg.get("origin"), leg.get("destination")):
            if isinstance(place, Mapping):
                _add(place.get("jurisdiction"))
    return jurs


def effective_route_travel_regions(
    route: Mapping[str, Any],
    default_regions: Iterable[str] | None = None,
    linked_legs: Iterable[Mapping[str, Any]] | None = None,
) -> list[str]:
    """Derive route Travel Regions, unioning explicit travel_regions with place/transit jurisdictions."""
    regions_set: set[str] = set()
    raw = route.get("travel_regions")
    if isinstance(raw, (list, tuple)):
        for item in raw:
            if item in TRAVEL_REGIONS:
                regions_set.add(str(item))
    for jur in extract_route_jurisdictions(route, linked_legs=linked_legs):
        regions_set.add(travel_region_for_jurisdiction(jur))
    if regions_set:
        return [r for r in TRAVEL_REGIONS if r in regions_set]
    fallback = [str(r) for r in (default_regions or ()) if r in TRAVEL_REGIONS]
    return fallback or [TRAVEL_REGION_MAINLAND]


def infer_hotel_travel_region(
    hotel: Mapping[str, Any],
    *,
    daily_plans: Iterable[Mapping[str, Any]] = (),
    trip: Mapping[str, Any] | None = None,
    trip_regions: Iterable[str] = (),
) -> str | None:
    """Infer hotel Travel Region using the canonical 5-step priority order without guessing mixed regions."""
    # Step 1: explicit hotel.jurisdiction
    jur = _safe_jurisdiction(hotel.get("jurisdiction"))
    if jur:
        return travel_region_for_jurisdiction(jur)

    # Step 2: explicit valid hotel.travel_region
    raw_tr = str(hotel.get("travel_region") or "").strip()
    if raw_tr in TRAVEL_REGIONS:
        return raw_tr

    # Step 3: matched daily_plans[] lodging -> day.base_place.jurisdiction
    h_id = str(hotel.get("id") or "")
    h_sid = str(hotel.get("source_id") or "")
    for day in daily_plans:
        if not isinstance(day, Mapping):
            continue
        lodging = day.get("lodging")
        if not isinstance(lodging, Mapping):
            continue
        matched = (bool(h_id) and str(lodging.get("hotel_id") or "") == h_id) or (
            bool(h_sid) and str(lodging.get("source_id") or "") == h_sid
        )
        if matched:
            bp = day.get("base_place")
            bp_jur = _safe_jurisdiction(bp.get("jurisdiction")) if isinstance(bp, Mapping) else None
            if bp_jur:
                return travel_region_for_jurisdiction(bp_jur)

    # Step 4: substring match of trip destinations / origin / return_to names in hotel text
    trip_map = trip if isinstance(trip, Mapping) else {}
    city_text = f"{hotel.get('city') or ''} {hotel.get('address') or ''} {hotel.get('name') or ''}".strip().lower()
    places_to_check: list[Mapping[str, Any]] = []
    raw_dests = trip_map.get("destinations")
    if isinstance(raw_dests, (list, tuple)):
        places_to_check.extend(d for d in raw_dests if isinstance(d, Mapping))
    for key in ("origin", "return_to"):
        val = trip_map.get(key)
        if isinstance(val, Mapping):
            places_to_check.append(val)

    if city_text:
        for place in places_to_check:
            p_jur = _safe_jurisdiction(place.get("jurisdiction"))
            if not p_jur:
                continue
            for token in (place.get("name_zh"), place.get("local_name")):
                tok = str(token or "").strip().lower()
                if tok and tok in city_text:
                    return travel_region_for_jurisdiction(p_jur)

    # Step 5: single unique region across trip.destinations[], else single unique trip_region, else None
    dest_regions: set[str] = set()
    if isinstance(raw_dests, (list, tuple)):
        for dest in raw_dests:
            if isinstance(dest, Mapping):
                d_jur = _safe_jurisdiction(dest.get("jurisdiction"))
                if d_jur:
                    dest_regions.add(travel_region_for_jurisdiction(d_jur))
    if len(dest_regions) == 1:
        return next(iter(dest_regions))

    clean_trip_regions = [r for r in TRAVEL_REGIONS if r in set(trip_regions)]
    if len(clean_trip_regions) == 1:
        return clean_trip_regions[0]
    return None


def _derive_trip_regions_safe(trip: Mapping[str, Any]) -> tuple[str, ...]:
    raw_regions = trip.get("travel_regions")
    regions_set: set[str] = set()
    if isinstance(raw_regions, list):
        for item in raw_regions:
            if item in TRAVEL_REGIONS:
                regions_set.add(str(item))
    if not regions_set:
        places: list[Any] = []
        if isinstance(trip.get("origin"), Mapping):
            places.append(trip["origin"])
        if isinstance(trip.get("destinations"), list):
            places.extend(p for p in trip["destinations"] if isinstance(p, Mapping))
        if isinstance(trip.get("return_to"), Mapping):
            places.append(trip["return_to"])
        for place in places:
            jur = _safe_jurisdiction(place.get("jurisdiction"))
            if jur:
                regions_set.add(travel_region_for_jurisdiction(jur))
    return tuple(r for r in TRAVEL_REGIONS if r in regions_set)


def _sanitize_place_for_border(place: Mapping[str, Any]) -> dict[str, Any]:
    raw_name = place.get("name_zh")
    return {
        "jurisdiction": place.get("jurisdiction"),
        "name_zh": raw_name if isinstance(raw_name, str) else str(raw_name or ""),
        "code": place.get("code"),
    }


def _derive_trip_border_crossing_type_safe(trip: Mapping[str, Any]) -> str:
    raw_bc = trip.get("border_crossing")
    if isinstance(raw_bc, Mapping):
        bc_type = str(raw_bc.get("type") or "").strip().lower()
        if bc_type in BORDER_CROSSING_TYPES:
            return bc_type
    origin = trip.get("origin")
    dests = trip.get("destinations")
    if isinstance(origin, Mapping) and isinstance(dests, list) and dests:
        valid_dests = [d for d in dests if isinstance(d, Mapping) and _safe_jurisdiction(d.get("jurisdiction"))]
        if _safe_jurisdiction(origin.get("jurisdiction")) and valid_dests:
            return_to_arg: Any = _UNSET
            if "return_to" in trip:
                ret = trip.get("return_to")
                if ret is None:
                    return_to_arg = None
                elif isinstance(ret, Mapping) and _safe_jurisdiction(ret.get("jurisdiction")):
                    return_to_arg = _sanitize_place_for_border(ret)
            try:
                return derive_trip_border_crossing(
                    _sanitize_place_for_border(origin),
                    [_sanitize_place_for_border(d) for d in valid_dests],
                    return_to=return_to_arg,
                )["type"]
            except (ValueError, KeyError, TypeError):
                pass
    return "none"


def _resolve_leg_vehicle_strict(
    mode: str,
    requested_id: str | None,
    vehicles: IndexedPool[ResolvedVehicle],
) -> VehicleResolution:
    """Unified strict-uniqueness Transport Leg vehicle resolution."""
    is_driving = mode in DRIVING_MODES
    required: str | None = ("rental" if mode == "rental_car" else "owned") if is_driving else None

    if requested_id:
        found = vehicles.get(requested_id)
        if found is None:
            return VehicleResolution(
                status="unknown_id",
                vehicle=None,
                requested_id=requested_id,
                required_ownership=required,
                ownership_mismatch=False,
                candidate_ids=(),
            )
        mismatch = (required is not None) and (found.ownership != required)
        return VehicleResolution(
            status="resolved",
            vehicle=found,
            requested_id=requested_id,
            required_ownership=required,
            ownership_mismatch=mismatch,
            candidate_ids=(found.id,),
        )

    if required is None:
        return VehicleResolution(
            status="missing",
            vehicle=None,
            requested_id=None,
            required_ownership=None,
            ownership_mismatch=False,
            candidate_ids=(),
        )

    matching = [v for v in vehicles.items if v.ownership == required]
    if len(matching) == 1:
        chosen = matching[0]
        return VehicleResolution(
            status="resolved",
            vehicle=chosen,
            requested_id=None,
            required_ownership=required,
            ownership_mismatch=False,
            candidate_ids=(chosen.id,),
        )
    if len(matching) > 1:
        return VehicleResolution(
            status="ambiguous",
            vehicle=None,
            requested_id=None,
            required_ownership=required,
            ownership_mismatch=False,
            candidate_ids=tuple(v.id for v in matching),
        )
    if len(vehicles.items) == 1:
        sole = vehicles.items[0]
        return VehicleResolution(
            status="resolved",
            vehicle=sole,
            requested_id=None,
            required_ownership=required,
            ownership_mismatch=(sole.ownership != required),
            candidate_ids=(sole.id,),
        )
    return VehicleResolution(
        status="missing",
        vehicle=None,
        requested_id=None,
        required_ownership=required,
        ownership_mismatch=False,
        candidate_ids=(),
    )


def _compute_option_connections(
    raw_legs: Sequence[tuple[int, str, Mapping[str, Any]]],
    tickets: IndexedPool[ResolvedTicket],
) -> dict[int, LegConnection]:
    """Compute consecutive leg connections preserving both validator and costing wait semantics."""
    connections: dict[int, LegConnection] = {}
    for pos in range(1, len(raw_legs)):
        prev_idx, prev_id, prev_raw = raw_legs[pos - 1]
        curr_idx, curr_id, curr_raw = raw_legs[pos]

        raw_conn = curr_raw.get("connection")
        is_explicit = isinstance(raw_conn, Mapping)
        prev_role = str(prev_raw.get("role") or "")
        curr_role = str(curr_raw.get("role") or "")
        is_same_dir = (
            prev_role in {"outbound", "return"}
            and curr_role == prev_role
            and bool(_opt_str(prev_raw.get("ticket_id")))
            and bool(_opt_str(curr_raw.get("ticket_id")))
        )
        if not is_explicit and not is_same_dir:
            continue

        prev_tkt = tickets.get(_opt_str(prev_raw.get("ticket_id")))
        curr_tkt = tickets.get(_opt_str(curr_raw.get("ticket_id")))

        actual_wait: int | None = None
        effective_wait: int | None = None
        parsed_ticket_wait = False

        if (
            prev_tkt is not None
            and curr_tkt is not None
            and prev_tkt.arrive_at_utc is not None
            and curr_tkt.depart_at_utc is not None
        ):
            wait = utc_minutes_between(prev_tkt.arrive_at_utc, curr_tkt.depart_at_utc)
            parsed_ticket_wait = True
            if -1440 <= wait <= 1440:
                actual_wait = wait
            if 0 <= wait <= 1440:
                effective_wait = wait

        min_conn_min = _safe_int(raw_conn.get("min_connection_min")) if is_explicit else None
        if actual_wait is None and is_explicit:
            actual_wait = _safe_int(raw_conn.get("actual_connection_min"))
        if not parsed_ticket_wait and is_explicit and min_conn_min is not None:
            effective_wait = max(0, min_conn_min)

        connected_for_val = is_explicit or (actual_wait is not None and 0 <= actual_wait <= 1440)
        connected_for_cost = effective_wait is not None
        if not connected_for_val and not connected_for_cost:
            continue

        connections[curr_idx] = LegConnection(
            prev_leg_index=prev_idx,
            prev_leg_id=prev_id,
            curr_leg_index=curr_idx,
            curr_leg_id=curr_id,
            is_explicit=is_explicit,
            is_same_direction_trunk=is_same_dir,
            is_self_transfer=bool(is_explicit and raw_conn.get("is_self_transfer") is True),
            actual_wait_min=actual_wait,
            effective_wait_min=effective_wait,
            min_connection_min=min_conn_min,
            connected_for_validation=connected_for_val,
            connected_for_costing=connected_for_cost,
            raw=raw_conn if is_explicit else None,
        )
    return connections


def _build_leg_buffer(
    mode: str,
    bc_type: str,
    explicit_buffer_min: int | None,
    *,
    is_first_rental: bool,
    is_last_rental: bool,
    from_prev_val: bool,
    to_next_val: bool,
    from_prev_cost: bool,
    to_next_cost: bool,
) -> LegBuffer:
    spec = default_leg_buffer_spec(mode, bc_type)
    pre_rec = int(spec["pre_recommended_min"])
    pre_floor = int(spec["pre_floor_min"])
    post_rec = int(spec["post_recommended_min"])
    post_floor = int(spec["post_floor_min"])
    total_min = int(spec["total_min"])

    if mode == "rental_car":
        eff_floor = (pre_floor if is_first_rental else 0) + (post_floor if is_last_rental else 0)
        eff_rec = (pre_rec if is_first_rental else 0) + (post_rec if is_last_rental else 0)
        default_cost_buf = eff_rec
    else:
        if from_prev_val and to_next_val:
            eff_floor, eff_rec = 0, 0
        elif from_prev_val:
            eff_floor, eff_rec = post_floor, post_rec
        elif to_next_val:
            eff_floor, eff_rec = pre_floor, pre_rec
        else:
            eff_floor, eff_rec = pre_floor + post_floor, pre_rec + post_rec

        if from_prev_cost and to_next_cost:
            default_cost_buf = 0
        elif from_prev_cost:
            default_cost_buf = post_rec
        elif to_next_cost:
            default_cost_buf = pre_rec
        else:
            default_cost_buf = total_min

    return LegBuffer(
        spec_key=str(spec["key"]),
        total_min=total_min,
        pre_recommended_min=pre_rec,
        pre_floor_min=pre_floor,
        post_recommended_min=post_rec,
        post_floor_min=post_floor,
        explicit_buffer_min=explicit_buffer_min,
        effective_floor_min=eff_floor,
        effective_recommended_min=eff_rec,
        default_costing_buffer_min=default_cost_buf,
    )


def _build_leg_geo(
    entry: Mapping[str, Any],
    route: ResolvedRoute | None,
) -> LegGeo:
    bc_type = resolve_leg_border_crossing_type(entry)
    if bc_type not in BORDER_CROSSING_TYPES:
        bc_type = "none"

    origin = entry.get("origin")
    dest = entry.get("destination")
    o_jur = _safe_jurisdiction(origin.get("jurisdiction")) if isinstance(origin, Mapping) else None
    d_jur = _safe_jurisdiction(dest.get("jurisdiction")) if isinstance(dest, Mapping) else None

    jurs: list[str] = []
    for j in (o_jur, d_jur):
        if j and j not in jurs:
            jurs.append(j)
    if route is not None:
        for r_jur in route.jurisdictions:
            if r_jur not in jurs:
                jurs.append(r_jur)
    regs: set[str] = set()
    if isinstance(entry.get("travel_regions"), (list, tuple)):
        for r in entry["travel_regions"]:
            if r in TRAVEL_REGIONS:
                regs.add(str(r))
    for j in jurs:
        regs.add(travel_region_for_jurisdiction(j))
    if not regs and route is not None:
        regs.update(route.travel_regions)

    raw_bc = entry.get("border_crossing")
    override_reason = _opt_str(raw_bc.get("override_reason")) if isinstance(raw_bc, Mapping) else None
    from_j = (
        _safe_jurisdiction(raw_bc.get("from_jurisdiction")) if isinstance(raw_bc, Mapping) else None
    ) or o_jur
    to_j = (
        _safe_jurisdiction(raw_bc.get("to_jurisdiction")) if isinstance(raw_bc, Mapping) else None
    ) or d_jur

    return LegGeo(
        origin_jurisdiction=o_jur,
        destination_jurisdiction=d_jur,
        jurisdictions=tuple(jurs),
        travel_regions=tuple(r for r in TRAVEL_REGIONS if r in regs),
        border_crossing_type=bc_type,
        border_crossing=_ReadOnlyDict(
            {
                "type": bc_type,
                "from_jurisdiction": from_j,
                "to_jurisdiction": to_j,
                "override_reason": override_reason,
            }
        ),
    )


def _rental_vehicle_key(mode: str, vres: VehicleResolution, req_vid: str | None) -> str | None:
    if mode != "rental_car":
        return None
    if vres.status == "resolved" and not vres.ownership_mismatch and vres.vehicle is not None and vres.vehicle.id:
        return vres.vehicle.id
    return req_vid or "__default_rental__"


def _resolve_basic_leg(
    entry: Mapping[str, Any],
    idx: int,
    lid: str,
    *,
    opt_id: str,
    routes: IndexedPool[ResolvedRoute],
    tickets: IndexedPool[ResolvedTicket],
    vehicle_res: VehicleResolution,
    rental_vehicle_key: str | None,
    connection: LegConnection | None,
    buffer: LegBuffer,
    geo: LegGeo,
) -> ResolvedLeg:
    role = str(entry.get("role") or "").strip()
    mode = str(entry.get("mode") or "").strip()
    route_id = _opt_str(entry.get("route_id"))
    ticket_id = _opt_str(entry.get("ticket_id"))
    vehicle_id = _opt_str(entry.get("vehicle_id"))
    pass_id = _opt_str(entry.get("pass_id"))
    route = routes.get(route_id)
    ticket = tickets.get(ticket_id)

    dur: int | None = None
    if ticket is not None and ticket.raw.get("duration_min") not in (None, ""):
        dur = ticket.duration_min if (ticket.duration_min is not None and ticket.duration_min > 0) else None
    elif route is not None and route.raw.get("duration_min") not in (None, ""):
        dur = route.duration_min if (route.duration_min is not None and route.duration_min > 0) else None
    else:
        leg_dur = _safe_duration_int(entry.get("duration_min"))
        dur = leg_dur if (leg_dur is not None and leg_dur > 0) else None

    is_overnight = (entry.get("overnight") is True) or (ticket is not None and ticket.is_overnight)
    return ResolvedLeg(
        id=lid,
        index=idx,
        option_id=opt_id,
        role=role,
        mode=mode,
        route_id=route_id,
        ticket_id=ticket_id,
        vehicle_id=vehicle_id,
        pass_id=pass_id,
        route=route,
        ticket=ticket,
        vehicle=vehicle_res,
        geo=geo,
        connection=connection,
        buffer=buffer,
        duration_min=dur,
        local_day_index=_safe_int(entry.get("day_index")),
        local_date=_opt_str(entry.get("date")),
        is_overnight=is_overnight,
        is_driving=mode in DRIVING_MODES,
        is_trunk=role in TRUNK_ROLES,
        is_hub_transfer=role in HUB_TRANSFER_ROLES,
        rental_vehicle_key=rental_vehicle_key,
        raw=entry,
    )


def _build_option(
    entry: Mapping[str, Any],
    idx: int,
    oid: str,
    *,
    routes: IndexedPool[ResolvedRoute],
    tickets: IndexedPool[ResolvedTicket],
    vehicles: IndexedPool[ResolvedVehicle],
    hotels: IndexedPool[ResolvedHotel],
    trip_fees: IndexedPool[ResolvedTripFee],
) -> ResolvedOption:
    opt_label = oid or str(idx)
    raw_legs_pool = _build_indexed_pool(
        entry,
        "legs",
        f"transport_options[{opt_label}].legs",
        lambda leg_raw, l_idx, lid: (l_idx, lid, leg_raw),
        require_id=True,
    )

    raw_leg_tuples: tuple[tuple[int, str, Mapping[str, Any]], ...] = raw_legs_pool.items
    connections = _compute_option_connections(raw_leg_tuples, tickets)
    val_connected = {i for i, c in connections.items() if c.connected_for_validation}
    cost_connected = {i for i, c in connections.items() if c.connected_for_costing}

    # Pre-resolve vehicle per leg and group rental_car handover bounds by resolved vehicle key
    veh_resolutions: list[VehicleResolution] = []
    rental_vkeys: list[str | None] = []
    rental_by_vkey: dict[str, list[tuple[int, str]]] = {}
    for pos, (l_idx, lid, leg_raw) in enumerate(raw_leg_tuples):
        mode = str(leg_raw.get("mode") or "").strip()
        req_vid = _opt_str(leg_raw.get("vehicle_id"))
        vres = _resolve_leg_vehicle_strict(mode, req_vid, vehicles)
        veh_resolutions.append(vres)
        vkey = _rental_vehicle_key(mode, vres, req_vid)
        rental_vkeys.append(vkey)
        if vkey is not None:
            eff_lid = lid or f"leg-{l_idx + 1}"
            rental_by_vkey.setdefault(vkey, []).append((pos, eff_lid))

    rental_bounds: dict[str, tuple[str, str]] = {}
    first_rental_ids: set[str] = set()
    last_rental_ids: set[str] = set()
    first_rental_positions: set[int] = set()
    last_rental_positions: set[int] = set()
    for vkey, pairs in rental_by_vkey.items():
        first_pos, first_id = pairs[0]
        last_pos, last_id = pairs[-1]
        rental_bounds[vkey] = (first_id, last_id)
        first_rental_ids.add(first_id)
        last_rental_ids.add(last_id)
        first_rental_positions.add(first_pos)
        last_rental_positions.add(last_pos)

    resolved_legs: list[ResolvedLeg] = []
    legs_by_id: dict[str, ResolvedLeg] = {}
    for pos, (l_idx, lid, leg_raw) in enumerate(raw_leg_tuples):
        mode = str(leg_raw.get("mode") or "").strip()
        route = routes.get(_opt_str(leg_raw.get("route_id")))
        geo = _build_leg_geo(leg_raw, route)
        next_idx = raw_leg_tuples[pos + 1][0] if pos + 1 < len(raw_leg_tuples) else -1
        buf = _build_leg_buffer(
            mode,
            geo.border_crossing_type,
            _safe_int(leg_raw.get("buffer_min")),
            is_first_rental=pos in first_rental_positions,
            is_last_rental=pos in last_rental_positions,
            from_prev_val=l_idx in val_connected,
            to_next_val=next_idx in val_connected,
            from_prev_cost=l_idx in cost_connected,
            to_next_cost=next_idx in cost_connected,
        )
        leg_obj = _resolve_basic_leg(
            leg_raw,
            l_idx,
            lid,
            opt_id=oid,
            routes=routes,
            tickets=tickets,
            vehicle_res=veh_resolutions[pos],
            rental_vehicle_key=rental_vkeys[pos],
            connection=connections.get(l_idx),
            buffer=buf,
            geo=geo,
        )
        resolved_legs.append(leg_obj)
        if lid and lid not in legs_by_id:
            legs_by_id[lid] = leg_obj

    legs_pool = IndexedPool(
        name=raw_legs_pool.name,
        present=raw_legs_pool.present,
        is_list=raw_legs_pool.is_list,
        items=tuple(resolved_legs),
        by_id=MappingProxyType(legs_by_id),
        anomalies=raw_legs_pool.anomalies,
    )
    passes_pool = _build_indexed_pool(
        entry,
        "passes",
        f"transport_options[{opt_label}].passes",
        _build_pass,
        require_id=True,
    )
    app_hotels = tuple(h for h in hotels.items if h.applies_to(oid))
    app_fees = tuple(f for f in trip_fees.items if f.applies_to(oid))
    overnight_count = sum(1 for lg in legs_pool.items if lg.is_overnight)
    norm_applicability = str(entry.get("applicability") or "").strip().lower() or "applicable"
    return ResolvedOption(
        id=oid,
        index=idx,
        name=str(entry.get("name") or ""),
        template=str(entry.get("template") or ""),
        applicability=norm_applicability,
        not_applicable_reason=_opt_str(entry.get("not_applicable_reason")),
        legs=legs_pool,
        passes=passes_pool,
        connections=MappingProxyType(connections),
        rental_handover_bounds=MappingProxyType(rental_bounds),
        first_rental_leg_ids=frozenset(first_rental_ids),
        last_rental_leg_ids=frozenset(last_rental_ids),
        overnight_legs_count=overnight_count,
        applicable_hotels=app_hotels,
        applicable_trip_fees=app_fees,
        raw=entry,
    )


@dataclass(frozen=True)
class TripBundle:
    """Immutable, crash-proof single-pass indexed view of a Trip Bundle."""

    raw: Mapping[str, Any]
    root_valid: bool
    schema_version: str | None
    is_v2: bool
    is_v1: bool
    trip_raw: Mapping[str, Any]
    preferences_raw: Mapping[str, Any]
    cost_inputs_raw: Mapping[str, Any]
    settlement_currency: str
    travel_regions: tuple[str, ...]
    start_date: date | None
    end_date: date | None
    days: int
    travelers: int
    rooms: int
    is_one_way: bool
    border_crossing_type: str
    daily_plan_option_id: str | None
    sources: IndexedPool[ResolvedSource]
    vehicles: IndexedPool[ResolvedVehicle]
    routes: IndexedPool[ResolvedRoute]
    tickets: IndexedPool[ResolvedTicket]
    hotels: IndexedPool[ResolvedHotel]
    options: IndexedPool[ResolvedOption]
    daily_plans: IndexedPool[ResolvedDailyPlan]
    risks: IndexedPool[ResolvedRisk]
    fx_rates: IndexedPool[ResolvedFxRate]
    energy_pois: IndexedPool[ResolvedEnergyPoi]
    trip_fees: IndexedPool[ResolvedTripFee]
    root_anomalies: tuple[PoolAnomaly, ...]
    source_refs: frozenset[str]

    @property
    def missing_source_refs(self) -> tuple[str, ...]:
        """Return sorted Source Entry IDs referenced in the bundle but absent from sources[]."""
        return tuple(sorted(ref for ref in self.source_refs if ref not in self.sources))

    @property
    def anomalies(self) -> tuple[PoolAnomaly, ...]:
        result: list[PoolAnomaly] = list(self.root_anomalies)
        for pool in (
            self.sources,
            self.vehicles,
            self.routes,
            self.tickets,
            self.hotels,
            self.options,
            self.daily_plans,
            self.risks,
            self.fx_rates,
            self.energy_pois,
            self.trip_fees,
        ):
            result.extend(pool.anomalies)
        for opt in self.options.items:
            result.extend(opt.legs.anomalies)
            result.extend(opt.passes.anomalies)
        return tuple(result)

    def option_view(self, option_id: str | None) -> OptionView | None:
        opt = self.options.get(option_id)
        return OptionView(bundle=self, option=opt) if opt is not None else None

    def option_views(self) -> tuple[OptionView, ...]:
        return tuple(OptionView(bundle=self, option=opt) for opt in self.options.items)

    def applicable_options(self) -> tuple[OptionView, ...]:
        return tuple(OptionView(bundle=self, option=opt) for opt in self.options.items if opt.is_applicable)

    def not_applicable_options(self) -> tuple[OptionView, ...]:
        return tuple(
            OptionView(bundle=self, option=opt)
            for opt in self.options.items
            if opt.applicability == "not_applicable"
        )

    def primary_option(self) -> OptionView | None:
        return self.option_view(self.daily_plan_option_id)

    def cost_input(
        self,
        key: str,
        *,
        option_id: str | None = None,
        default: Any = None,
    ) -> tuple[Any, bool]:
        """Resolve cost_inputs with optional by_option[option_id] override, returning (value, is_override)."""
        ci = self.cost_inputs_raw
        if option_id:
            by_option = ci.get("by_option")
            if isinstance(by_option, Mapping):
                opt_ci = by_option.get(option_id)
                if isinstance(opt_ci, Mapping) and key in opt_ci and opt_ci[key] is not None:
                    return opt_ci[key], True
        if key in ci and ci[key] is not None:
            return ci[key], False
        return default, False

    def matching_risks(
        self,
        codes: str | Iterable[str] | None = None,
        *,
        option_id: str | None = None,
        vehicle_id: str | None = None,
        leg_id: str | None = None,
        route_id: str | None = None,
        ticket_id: str | None = None,
        hotel_id: str | None = None,
        day_index: int | None = None,
        date: str | None = None,
        jurisdiction: str | None = None,
        min_severity: str | None = None,
        require_scope_coverage: bool = False,
    ) -> tuple[ResolvedRisk, ...]:
        """Return Risk Entries matching explicit canonical code(s), scopes, and min_severity.

        When `require_scope_coverage=True` (default for waiver checks via `has_risk`), an unscoped
        field on a Risk Entry (`None`) acts as a wildcard covering any target, whereas an explicitly
        scoped field on a Risk Entry NEVER widens to cover an unscoped (`None`) or mismatched query.
        """
        wanted_codes: set[str] | None = None
        if codes is not None:
            if isinstance(codes, str):
                text = codes.strip().lower()
                wanted_codes = {text} if text else set()
            else:
                wanted_codes = {str(c).strip().lower() for c in codes if str(c).strip()}
            if not wanted_codes:
                return ()

        min_rank: int | None = None
        if min_severity is not None:
            sev_key = str(min_severity).strip().lower()
            if sev_key not in RISK_SEVERITY_RANK:
                raise ValueError(f"invalid min_severity: {min_severity!r}")
            min_rank = RISK_SEVERITY_RANK[sev_key]

        wanted_jur: str | None = None
        if jurisdiction is not None:
            wanted_jur = _safe_jurisdiction(jurisdiction)
            if wanted_jur is None:
                raise ValueError(f"invalid jurisdiction filter: {jurisdiction!r}")
        wanted_day = int(day_index) if day_index is not None else None

        scope_targets: tuple[tuple[Any, str], ...] = (
            (option_id or None, "option_id"),
            (vehicle_id or None, "vehicle_id"),
            (leg_id or None, "leg_id"),
            (route_id or None, "route_id"),
            (ticket_id or None, "ticket_id"),
            (hotel_id or None, "hotel_id"),
            (wanted_day, "day_index"),
            (date or None, "date"),
            (wanted_jur, "jurisdiction"),
        )

        matched: list[ResolvedRisk] = []
        for risk in self.risks.items:
            if wanted_codes is not None and risk.code not in wanted_codes:
                continue
            if min_rank is not None and risk.severity_rank < min_rank:
                continue
            scope_ok = True
            for query_val, attr in scope_targets:
                risk_val = getattr(risk, attr)
                if require_scope_coverage:
                    if risk_val is not None and risk_val != query_val:
                        scope_ok = False
                        break
                else:
                    if query_val is not None and risk_val is not None and risk_val != query_val:
                        scope_ok = False
                        break
            if scope_ok:
                matched.append(risk)
        return tuple(matched)

    def has_risk(
        self,
        codes: str | Iterable[str] | None = None,
        *,
        option_id: str | None = None,
        vehicle_id: str | None = None,
        leg_id: str | None = None,
        route_id: str | None = None,
        ticket_id: str | None = None,
        hotel_id: str | None = None,
        day_index: int | None = None,
        date: str | None = None,
        jurisdiction: str | None = None,
        min_severity: str | None = None,
        require_scope_coverage: bool = True,
    ) -> bool:
        """Return True iff a Risk Entry covers the target scope with the required code and severity."""
        return bool(
            self.matching_risks(
                codes,
                option_id=option_id,
                vehicle_id=vehicle_id,
                leg_id=leg_id,
                route_id=route_id,
                ticket_id=ticket_id,
                hotel_id=hotel_id,
                day_index=day_index,
                date=date,
                jurisdiction=jurisdiction,
                min_severity=min_severity,
                require_scope_coverage=require_scope_coverage,
            )
        )

    def lookup_fx_rate(
        self,
        base_currency: str,
        settlement_currency: str | None = None,
    ) -> tuple[Decimal, Mapping[str, Any] | None, str]:
        """Lookup direct or exact reciprocal FX Snapshot on this Trip Bundle (never multi-hop)."""
        quote = validate_currency(settlement_currency or self.settlement_currency)
        raw_rates = [fx.raw for fx in self.fx_rates.items]
        return lookup_fx_rate(base_currency, quote, raw_rates)

    def convert_money(
        self,
        money_obj: Mapping[str, Any],
        *,
        settlement_currency: str | None = None,
        quantize: bool = False,
    ) -> tuple[Decimal, Mapping[str, Any] | None]:
        """Convert a Money object using this Trip Bundle's FX Snapshots."""
        quote = validate_currency(settlement_currency or self.settlement_currency)
        raw_rates = [fx.raw for fx in self.fx_rates.items]
        return convert_money(dict(money_obj), quote, raw_rates, quantize=quantize)

    def settle_buckets(
        self,
        bucket_items: Mapping[str, Iterable[SettlementItem | Mapping[str, Any]]],
        *,
        settlement_currency: str | None = None,
        bucket_order: Sequence[str] = CANONICAL_COMPONENTS,
        strict_fx: bool = False,
    ) -> SettlementResult:
        """Accumulate multi-currency items per bucket at full precision and ROUND_HALF_UP once per bucket."""
        quote = validate_currency(settlement_currency or self.settlement_currency)
        raw_rates = [fx.raw for fx in self.fx_rates.items]

        ordered_buckets: list[str] = list(bucket_order)
        for key in bucket_items:
            if key not in ordered_buckets:
                ordered_buckets.append(key)

        used_fx: dict[tuple[str, str, str], Mapping[str, Any]] = {}
        missing_fx_pairs: set[tuple[str, str]] = set()
        orig_totals: dict[str, Decimal] = {}

        def _sum_round(items: list[tuple[Decimal, str]]) -> Decimal:
            subtotal = Decimal("0")
            for amt, cur in items:
                try:
                    converted, snap = convert_money(
                        {"amount": decimal_to_plain_str(amt), "currency": cur},
                        quote,
                        raw_rates,
                        quantize=False,
                    )
                except FxRateMissingError:
                    missing_fx_pairs.add((cur, quote))
                    continue
                subtotal += converted
                if snap is not None:
                    used_fx.setdefault(fx_snapshot_key(snap), snap)
            return round_money_amount(subtotal, quote)

        components: dict[str, str] = {}
        component_decimals: dict[str, Decimal] = {}
        orig_components_fmt: dict[str, Mapping[str, str]] = {}
        total_point = Decimal("0")
        total_min = Decimal("0")
        total_max = Decimal("0")

        for bucket in ordered_buckets:
            point_entries: list[tuple[Decimal, str]] = []
            min_entries: list[tuple[Decimal, str]] = []
            max_entries: list[tuple[Decimal, str]] = []
            comp_by_cur: dict[str, Decimal] = {}

            for raw_item in bucket_items.get(bucket) or ():
                if isinstance(raw_item, SettlementItem):
                    amt = parse_decimal(raw_item.amount, "amount")
                    cur = validate_currency(raw_item.currency)
                    rcur = validate_currency(raw_item.range_currency or cur)
                    lo = amt if raw_item.min_amount is None else parse_decimal(raw_item.min_amount, "min_amount")
                    hi = amt if raw_item.max_amount is None else parse_decimal(raw_item.max_amount, "max_amount")
                else:
                    amt, cur = parse_money(raw_item)
                    rcur = cur
                    lo = amt
                    hi = amt

                if amt != 0:
                    point_entries.append((amt, cur))
                    comp_by_cur[cur] = comp_by_cur.get(cur, Decimal("0")) + amt
                    orig_totals[cur] = orig_totals.get(cur, Decimal("0")) + amt
                if lo != 0:
                    min_entries.append((lo, rcur))
                if hi != 0:
                    max_entries.append((hi, rcur))

            p_rounded = _sum_round(point_entries)
            lo_rounded = _sum_round(min_entries)
            hi_rounded = _sum_round(max_entries)

            if p_rounded != 0:
                components[bucket] = format_money_amount(p_rounded, quote)
                component_decimals[bucket] = p_rounded
            non_zero_orig = {
                cur: format_money_amount(val, cur)
                for cur, val in sorted(comp_by_cur.items())
                if val != 0
            }
            if non_zero_orig:
                orig_components_fmt[bucket] = MappingProxyType(non_zero_orig)

            total_point += p_rounded
            total_min += lo_rounded
            total_max += hi_rounded

        sorted_missing = tuple(sorted(missing_fx_pairs))
        if strict_fx and sorted_missing:
            pairs_text = ", ".join(f"{base}->{q}" for base, q in sorted_missing)
            raise FxRateMissingError(
                f"Missing direct or reciprocal FX Snapshot for {pairs_text} (multi-hop conversion is prohibited)."
            )

        orig_totals_fmt = {
            cur: format_money_amount(val, cur)
            for cur, val in sorted(orig_totals.items())
            if val != 0
        }
        return SettlementResult(
            settlement_currency=quote,
            components=MappingProxyType(components),
            component_decimals=MappingProxyType(component_decimals),
            original_currency_components=MappingProxyType(orig_components_fmt),
            original_currency_totals=MappingProxyType(orig_totals_fmt),
            total_dec=total_point,
            total=format_money_amount(total_point, quote),
            total_min_dec=total_min,
            total_min=format_money_amount(total_min, quote),
            total_max_dec=total_max,
            total_max=format_money_amount(total_max, quote),
            used_fx=tuple(used_fx.values()),
            missing_fx_pairs=sorted_missing,
        )

    @classmethod
    def from_raw(cls, raw: Any) -> TripBundle:
        root_anomalies: list[PoolAnomaly] = []
        if isinstance(raw, Mapping):
            root_valid = True
            frozen_root: Mapping[str, Any] = _freeze_raw(raw)
        else:
            root_valid = False
            frozen_root = _ReadOnlyDict()
            root_anomalies.append(
                PoolAnomaly(
                    pool="root",
                    kind="non_object_root",
                    index=None,
                    item_id=None,
                    detail=f"Trip Bundle root must be an object, got {type(raw).__name__}",
                )
            )

        schema_ver = _opt_str(frozen_root.get("schema_version"))
        is_v2_flag = root_valid and frozen_root.get("schema_version") == SCHEMA_VERSION_V2
        is_v1_flag = root_valid and frozen_root.get("schema_version") in (None, "", SCHEMA_VERSION_V1)

        raw_trip = frozen_root.get("trip")
        trip_raw: Mapping[str, Any] = raw_trip if isinstance(raw_trip, Mapping) else _ReadOnlyDict()
        raw_prefs = trip_raw.get("preferences")
        prefs_raw: Mapping[str, Any] = raw_prefs if isinstance(raw_prefs, Mapping) else _ReadOnlyDict()
        raw_ci = frozen_root.get("cost_inputs")
        ci_raw: Mapping[str, Any] = raw_ci if isinstance(raw_ci, Mapping) else _ReadOnlyDict()

        try:
            settlement_currency = validate_currency(trip_raw.get("currency") or "CNY")
        except ValueError:
            settlement_currency = "CNY"

        trip_regions = _derive_trip_regions_safe(trip_raw)
        start_d = _safe_iso_date(trip_raw.get("start_date"))
        end_d = _safe_iso_date(trip_raw.get("end_date"))

        sources = _build_indexed_pool(frozen_root, "sources", "sources", _build_source, require_id=True)
        vehicles = _build_indexed_pool(frozen_root, "vehicles", "vehicles", _build_vehicle, require_id=True)
        tickets = _build_indexed_pool(frozen_root, "tickets", "tickets", _build_ticket, require_id=True)
        daily_plans = _build_indexed_pool(frozen_root, "daily_plans", "daily_plans", _build_daily_plan, require_id=False)
        risks = _build_indexed_pool(frozen_root, "risks", "risks", _build_risk, require_id=False)
        fx_rates = _build_indexed_pool(frozen_root, "fx_rates", "fx_rates", _build_fx_rate, require_id=False)
        energy_pois = _build_indexed_pool(frozen_root, "energy_pois", "energy_pois", _build_energy_poi, require_id=False)
        trip_fees = _build_indexed_pool(frozen_root, "trip_fees", "trip_fees", _build_trip_fee, require_id=False)

        legs_by_route_id: dict[str, list[Mapping[str, Any]]] = {}
        raw_opts = frozen_root.get("transport_options")
        if isinstance(raw_opts, list):
            for opt_raw in raw_opts:
                if not isinstance(opt_raw, Mapping):
                    continue
                opt_app = str(opt_raw.get("applicability") or "").strip().lower() or "applicable"
                if opt_app != "applicable":
                    continue
                opt_legs = opt_raw.get("legs")
                if not isinstance(opt_legs, list):
                    continue
                for leg_raw in opt_legs:
                    if isinstance(leg_raw, Mapping):
                        rid = _opt_str(leg_raw.get("route_id"))
                        if rid:
                            legs_by_route_id.setdefault(rid, []).append(leg_raw)

        routes = _build_indexed_pool(
            frozen_root,
            "routes",
            "routes",
            lambda e, i, rid: ResolvedRoute(
                id=rid,
                index=i,
                mode=str(e.get("mode") or "").strip(),
                distance_km=_safe_decimal(e.get("distance_km")),
                duration_min=_safe_duration_int(e.get("duration_min")),
                toll_status=str(e.get("toll_status") or "").strip(),
                jurisdictions=tuple(extract_route_jurisdictions(e, legs_by_route_id.get(rid))),
                travel_regions=tuple(
                    effective_route_travel_regions(e, trip_regions, legs_by_route_id.get(rid))
                ),
                raw=e,
            ),
            require_id=True,
        )
        raw_daily_plan_dicts = tuple(dp.raw for dp in daily_plans.items)
        hotels = _build_indexed_pool(
            frozen_root,
            "hotels",
            "hotels",
            lambda e, i, hid: ResolvedHotel(
                id=hid,
                index=i,
                name=str(e.get("name") or ""),
                option_ids=_parse_option_ids(e),
                travel_region=infer_hotel_travel_region(
                    e,
                    daily_plans=raw_daily_plan_dicts,
                    trip=trip_raw,
                    trip_regions=trip_regions,
                ),
                jurisdiction=_safe_jurisdiction(e.get("jurisdiction")),
                check_in=_safe_iso_date(e.get("check_in")),
                check_out=_safe_iso_date(e.get("check_out")),
                overnight_charging_confirmed=e.get("overnight_charging_confirmed") is True,
                raw=e,
            ),
            require_id=True,
        )
        options = _build_indexed_pool(
            frozen_root,
            "transport_options",
            "transport_options",
            lambda e, i, oid: _build_option(
                e,
                i,
                oid,
                routes=routes,
                tickets=tickets,
                vehicles=vehicles,
                hotels=hotels,
                trip_fees=trip_fees,
            ),
            require_id=True,
        )

        raw_days = _safe_int(trip_raw.get("days"))
        if raw_days is not None and raw_days > 0:
            days = raw_days
        elif start_d is not None and end_d is not None and end_d >= start_d:
            days = (end_d - start_d).days + 1
        elif len(daily_plans) > 0:
            days = len(daily_plans)
        else:
            days = 1

        raw_travelers = _safe_int(trip_raw.get("travelers"))
        travelers = raw_travelers if (raw_travelers is not None and raw_travelers > 0) else 1
        raw_rooms = _safe_int(trip_raw.get("rooms"))
        rooms = raw_rooms if (raw_rooms is not None and raw_rooms > 0) else max(1, (travelers + 1) // 2)

        source_refs = frozenset(
            collect_v2_source_refs({k: v for k, v in frozen_root.items() if k != "sources"})
        )

        return cls(
            raw=frozen_root,
            root_valid=root_valid,
            schema_version=schema_ver,
            is_v2=is_v2_flag,
            is_v1=is_v1_flag,
            trip_raw=trip_raw,
            preferences_raw=prefs_raw,
            cost_inputs_raw=ci_raw,
            settlement_currency=settlement_currency,
            travel_regions=trip_regions,
            start_date=start_d,
            end_date=end_d,
            days=days,
            travelers=travelers,
            rooms=rooms,
            is_one_way=("return_to" in trip_raw and trip_raw.get("return_to") is None),
            border_crossing_type=_derive_trip_border_crossing_type_safe(trip_raw),
            daily_plan_option_id=_opt_str(frozen_root.get("daily_plan_option_id")),
            sources=sources,
            vehicles=vehicles,
            routes=routes,
            tickets=tickets,
            hotels=hotels,
            options=options,
            daily_plans=daily_plans,
            risks=risks,
            fx_rates=fx_rates,
            energy_pois=energy_pois,
            trip_fees=trip_fees,
            root_anomalies=tuple(root_anomalies),
            source_refs=source_refs,
        )


def load_trip_bundle(raw: Any) -> TripBundle:
    """Crash-proof entry point returning an immutable single-pass indexed TripBundle."""
    return TripBundle.from_raw(raw)


# ---------------------------------------------------------------------------
# Shared Preference Profile, Option Metrics & Multidimensional Scoring (ADR-0002)
# ---------------------------------------------------------------------------


def _round1(value: float | Decimal) -> float:
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    return float(dec.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _fmt_duration_zh(minutes: int) -> str:
    total = max(0, int(minutes))
    hours, mins = divmod(total, 60)
    if hours and mins:
        return f"{hours}小时{mins}分钟"
    if hours:
        return f"{hours}小时"
    return f"{mins}分钟"


def _dedupe_preserve_order(items: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def resolve_priority_profile(tb: TripBundle) -> tuple[str, dict[str, int]]:
    """Resolve the active Preference Profile and its weights from TripBundle preferences."""
    prefs = tb.preferences_raw
    raw_priority = prefs.get("priority")
    if raw_priority in (None, ""):
        budget_tier = str(prefs.get("budget_tier") or "").strip().lower()
        priority_profile = "budget_first" if budget_tier == "economy" else "balanced"
    else:
        priority_profile = str(raw_priority).strip()
        if priority_profile not in PREFERENCE_PROFILES:
            raise ValueError(
                f"preferences.priority must be one of {PREFERENCE_PROFILES}, got {priority_profile!r}"
            )
    return priority_profile, dict(PREFERENCE_WEIGHTS[priority_profile])


def _driving_fatigue_tier(max_daily_driving_min: int, total_driving_min: int, total_driving_km: Decimal) -> str:
    if total_driving_min <= 0 and total_driving_km <= 0:
        return "none"
    if max_daily_driving_min > 480:
        return "extreme"
    if max_daily_driving_min > 360:
        return "high"
    if max_daily_driving_min > 240 or total_driving_min > 360:
        return "moderate"
    return "low"


def evaluate_option_metrics(opt: OptionView) -> tuple[dict[str, Any], list[str], bool]:
    """Compute objective non-cost metrics solely from option legs & fact pools (never reads daily_plans)."""
    opt_id = opt.id or "<unknown>"
    legs = opt.legs.items
    missing: list[str] = []
    has_valid_duration = True

    door_to_door_min = 0
    in_destination_driving_min = 0
    total_driving_min = 0
    total_driving_km = Decimal("0")
    daily_driving_buckets: dict[tuple[str, Any], int] = {}
    transfer_count = 0
    self_transfer_count = 0
    rental_vkeys_with_explicit_buffer: set[str] = set()

    for idx, leg in enumerate(legs):
        leg_id = leg.id or f"leg-{leg.index + 1}"
        dur = leg.duration_min
        if dur is None:
            if leg.is_trunk or leg.is_hub_transfer or leg.is_driving:
                missing.append(f"{opt_id} leg {leg_id} duration_min")
                if leg.is_trunk or leg.is_hub_transfer:
                    has_valid_duration = False
        else:
            if leg.is_trunk or leg.is_hub_transfer:
                door_to_door_min += dur
            if leg.is_driving:
                total_driving_min += dur
                if leg.role == "in_destination":
                    in_destination_driving_min += dur
                if leg.local_day_index is not None:
                    b_key: tuple[str, Any] = ("day", leg.local_day_index)
                elif leg.local_date is not None:
                    b_key = ("date", leg.local_date)
                else:
                    b_key = ("leg", idx)
                daily_driving_buckets[b_key] = daily_driving_buckets.get(b_key, 0) + dur

        if leg.is_driving and leg.route is not None and leg.route.distance_km is not None:
            if leg.route.distance_km > 0:
                total_driving_km += leg.route.distance_km

        if leg.mode == "rental_car":
            if leg.buffer.explicit_buffer_min is not None:
                door_to_door_min += max(0, leg.buffer.explicit_buffer_min)
                if leg.rental_vehicle_key is not None:
                    rental_vkeys_with_explicit_buffer.add(leg.rental_vehicle_key)
        elif leg.is_trunk or leg.is_hub_transfer:
            if leg.buffer.explicit_buffer_min is not None:
                door_to_door_min += max(0, leg.buffer.explicit_buffer_min)
            else:
                door_to_door_min += leg.buffer.default_costing_buffer_min

        if leg.connection is not None and leg.connection.effective_wait_min is not None:
            door_to_door_min += leg.connection.effective_wait_min

        if leg.ticket is not None and isinstance(leg.ticket.raw.get("flight_details"), Mapping):
            fd = leg.ticket.raw["flight_details"]
            stops = int(fd.get("stops") or 0)
            segments = fd.get("segments")
            if stops == 0 and isinstance(segments, list) and len(segments) > 1:
                stops = len(segments) - 1
            if stops > 0:
                transfer_count += stops
            if fd.get("is_self_transfer") is True:
                if stops > 0:
                    self_transfer_count += stops
                else:
                    transfer_count += 1
                    self_transfer_count += 1

        if idx > 0:
            if leg.connection is not None and leg.connection.is_explicit:
                transfer_count += 1
                if leg.connection.is_self_transfer:
                    self_transfer_count += 1
            else:
                prev_leg = legs[idx - 1]
                if prev_leg.role in {"outbound", "return"} and leg.role == prev_leg.role:
                    transfer_count += 1

    rental_buf = int(default_leg_buffer_spec("rental_car", "none")["total_min"])
    for _vkey in sorted(set(opt.rental_handover_bounds) - rental_vkeys_with_explicit_buffer):
        door_to_door_min += rental_buf

    max_daily_driving_min = max(daily_driving_buckets.values(), default=0)
    fatigue = _driving_fatigue_tier(max_daily_driving_min, total_driving_min, total_driving_km)

    metrics = {
        "door_to_door_min": door_to_door_min,
        "in_destination_driving_min": in_destination_driving_min,
        "transfer_count": transfer_count,
        "self_transfer_count": self_transfer_count,
        "total_driving_min": total_driving_min,
        "total_driving_km": float(round(total_driving_km, 1)),
        "max_daily_driving_min": max_daily_driving_min,
        "driving_fatigue": fatigue,
    }
    return metrics, missing, has_valid_duration


def _driving_comfort_score(max_daily_driving_min: int, total_driving_min: int) -> float:
    peak = float(max_daily_driving_min)
    total = float(total_driving_min)
    if total <= 0.0:
        return 100.0
    if peak <= 120.0:
        base = 100.0 - (peak / 120.0) * 10.0
    elif peak <= 240.0:
        base = 90.0 - ((peak - 120.0) / 120.0) * 15.0
    elif peak <= 360.0:
        base = 75.0 - ((peak - 240.0) / 120.0) * 30.0
    elif peak <= 480.0:
        base = 45.0 - ((peak - 360.0) / 120.0) * 30.0
    else:
        base = max(0.0, 15.0 - ((peak - 480.0) / 120.0) * 15.0)
    cum_penalty = min(10.0, max(0.0, (total - 360.0) / 60.0))
    return max(0.0, base - cum_penalty)


def _build_all_incomplete_outcome(
    incomplete_applicable: list[dict[str, Any]],
    meta_by_id: dict[str, dict[str, Any]],
) -> tuple[str, None, list[dict[str, Any]], dict[str, Any]]:
    blocked_contenders: list[dict[str, Any]] = []
    reasons: list[str] = []
    for inc in incomplete_applicable:
        inc["is_blocked_contender"] = True
        meta = meta_by_id[inc["option_id"]]
        no_lower_bound = meta["missing_trunk_leg"] or meta["has_missing_fx"]
        blocked_contenders.append(
            {
                "option_id": inc["option_id"],
                "name": inc["name"],
                "known_lower_bound": None if no_lower_bound else inc["total"],
                "door_to_door_min": inc["metrics"]["door_to_door_min"] if meta["has_valid_duration"] else None,
                "triggers": ["all_incomplete"],
                "missing_required": inc["missing_required"],
                "reason": f"缺失必选项：{'、'.join(inc['missing_required'])}，无法参与正式推荐。",
            }
        )
        reasons.append(f"「{inc['name']}」缺失：{'、'.join(inc['missing_required'])}。")

    headline = (
        "当前无完整可推荐方案（所有适用方案均存在缺失必选费用或关键参数），请补齐缺项后再做正式推荐。"
        if incomplete_applicable
        else "当前无适用交通方案。"
    )
    summary = {
        "headline_zh": headline,
        "reasons_zh": reasons,
        "vs_lowest_cost": None,
        "vs_fastest": None,
    }
    return "blocked_incomplete", None, blocked_contenders, summary


def _evaluate_blocked_contenders(
    incomplete_applicable: list[dict[str, Any]],
    meta_by_id: dict[str, dict[str, Any]],
    winner: dict[str, Any],
    settlement_currency: str,
) -> list[dict[str, Any]]:
    winner_cost = Decimal(winner["total"])
    winner_dur = int(winner["metrics"]["door_to_door_min"])
    blocked_contenders: list[dict[str, Any]] = []

    for inc in incomplete_applicable:
        meta = meta_by_id[inc["option_id"]]
        no_lower_bound = meta["missing_trunk_leg"] or meta["has_missing_fx"]
        inc_cost = Decimal(inc["total"])
        inc_dur = int(inc["metrics"]["door_to_door_min"])

        triggers: list[str] = []
        reason_parts: list[str] = []
        if no_lower_bound or not meta["has_valid_duration"]:
            triggers.append("missing_lower_bound")
            reason_parts.append("缺少关键干线、时长或汇率快照，无法建立有效下界")
        if not no_lower_bound and inc_cost <= winner_cost:
            triggers.append("lower_bound_cost")
            reason_parts.append(
                f"已知下界成本（{inc['total']} {settlement_currency}）不高于主推方案（{winner['total']} {settlement_currency}）"
            )
        if meta["has_valid_duration"] and inc_dur < winner_dur:
            triggers.append("faster_duration")
            reason_parts.append(
                f"已知门到门耗时（{_fmt_duration_zh(inc_dur)}）短于主推方案（{_fmt_duration_zh(winner_dur)}）"
            )

        if triggers:
            inc["is_blocked_contender"] = True
            reason_zh = "；".join(reason_parts) + f"；缺失：{'、'.join(inc['missing_required'])}。"
            blocked_contenders.append(
                {
                    "option_id": inc["option_id"],
                    "name": inc["name"],
                    "known_lower_bound": None if no_lower_bound else inc["total"],
                    "door_to_door_min": inc_dur if meta["has_valid_duration"] else None,
                    "triggers": triggers,
                    "missing_required": inc["missing_required"],
                    "reason": reason_zh,
                }
            )
    return blocked_contenders


def _assign_option_badges(
    scored: list[dict[str, Any]],
    *,
    winner_id: str,
    rec_status: str,
    min_cost: Decimal,
    min_dur: int,
) -> None:
    for opt in scored:
        badges: list[str] = []
        if opt["option_id"] == winner_id:
            if rec_status == "conditional":
                badges.append("条件推荐")
            elif rec_status == "estimated_recommended":
                badges.append("估算推荐")
            else:
                badges.append("综合推荐")
        if Decimal(opt["total"]) == min_cost:
            badges.append("最低总价")
        if int(opt["metrics"]["door_to_door_min"]) == min_dur:
            badges.append("最快门到门")
        if opt["metrics"]["driving_fatigue"] == "none":
            badges.append("免驾车")
        if opt["metrics"]["transfer_count"] == 0 and opt["metrics"]["self_transfer_count"] == 0:
            badges.append("零中转")
        if opt["status"] == "estimated":
            badges.append("区间估算")
        opt["scores"]["badges"] = _dedupe_preserve_order(badges)


def _build_recommendation_summary(
    scored: list[dict[str, Any]],
    winner: dict[str, Any],
    tie_band: list[dict[str, Any]],
    blocked_contenders: list[dict[str, Any]],
    *,
    rec_status: str,
    priority_profile: str,
    settlement_currency: str,
) -> dict[str, Any]:
    winner_id = winner["option_id"]
    winner_cost = Decimal(winner["total"])
    winner_dur = int(winner["metrics"]["door_to_door_min"])
    profile_zh = PROFILE_LABELS_ZH.get(priority_profile, priority_profile)
    status_prefix = {
        "conditional": "条件推荐",
        "estimated_recommended": "区间估算推荐",
        "recommended": "综合推荐",
    }[rec_status]

    total_disp = f"{winner['total']} {settlement_currency}"
    if winner.get("total_range"):
        tr = winner["total_range"]
        total_disp += f"（区间 {tr['min']}–{tr['max']} {settlement_currency}）"

    headline = (
        f"{status_prefix}「{winner['name']}」（{profile_zh}，综合分 {winner['scores']['total']:.1f}，"
        f"估算总额 {total_disp}）"
    )
    if blocked_contenders:
        bc_names = "、".join(bc["name"] for bc in blocked_contenders)
        headline += f"；存在 {len(blocked_contenders)} 个未补全潜在竞争方案（{bc_names}）。"
    else:
        headline += "。"

    w_sc = winner["scores"]
    w_m = winner["metrics"]
    reasons_zh = [
        (
            f"在「{profile_zh}」权重下综合得分 {w_sc['total']:.1f}（成本 {w_sc['cost']:.1f} / "
            f"耗时 {w_sc['duration']:.1f} / 中转 {w_sc['transfers']:.1f} / 驾驶轻松度 {w_sc['driving_comfort']:.1f}）。"
        ),
        (
            f"门到门耗时约 {_fmt_duration_zh(winner_dur)}，中转 {w_m['transfer_count']} 次"
            f"（自助中转 {w_m['self_transfer_count']} 次），驾驶疲劳等级为{FATIGUE_LABELS_ZH.get(w_m['driving_fatigue'], w_m['driving_fatigue'])}。"
        ),
    ]
    if len(tie_band) > 1:
        reasons_zh.append(
            f"前 {len(tie_band)} 名分差在 2.0 分以内，按「完整优先 > 更低总成本 > 更短门到门耗时 > 字典序」确定胜出。"
        )
    for bc in blocked_contenders:
        reasons_zh.append(f"条件提醒：潜在竞争方案「{bc['name']}」{bc['reason']}")

    cheapest = min(scored, key=lambda o: (Decimal(o["total"]), o["option_id"]))
    if cheapest["option_id"] == winner_id or Decimal(cheapest["total"]) == winner_cost:
        vs_lowest_cost = f"为当前全部可比方案中总价最低方案（{winner['total']} {settlement_currency}）。"
    else:
        diff_cost = format_money_amount(winner_cost - Decimal(cheapest["total"]), settlement_currency)
        vs_lowest_cost = (
            f"比最低总价方案「{cheapest['name']}」（{cheapest['total']} {settlement_currency}）高 {diff_cost} {settlement_currency}。"
        )

    fastest = min(scored, key=lambda o: (int(o["metrics"]["door_to_door_min"]), o["option_id"]))
    fastest_dur = int(fastest["metrics"]["door_to_door_min"])
    if fastest["option_id"] == winner_id or fastest_dur == winner_dur:
        vs_fastest = f"为当前全部可比方案中门到门耗时最短方案（{_fmt_duration_zh(winner_dur)}）。"
    else:
        vs_fastest = (
            f"比最快门到门方案「{fastest['name']}」（{_fmt_duration_zh(fastest_dur)}）多耗时 {_fmt_duration_zh(winner_dur - fastest_dur)}。"
        )

    return {
        "headline_zh": headline,
        "reasons_zh": reasons_zh,
        "vs_lowest_cost": vs_lowest_cost,
        "vs_fastest": vs_fastest,
    }


def score_and_recommend(
    options: list[dict[str, Any]],
    meta_by_id: dict[str, dict[str, Any]],
    *,
    settlement_currency: str,
    priority_profile: str,
    weights: dict[str, int],
) -> tuple[str, str | None, list[dict[str, Any]], dict[str, Any]]:
    """Score complete/estimated options, evaluate Blocked Contenders, and build Chinese recommendation summary."""
    scored = [opt for opt in options if opt["status"] in ("complete", "estimated")]
    incomplete_applicable = [opt for opt in options if opt["status"] == "incomplete"]

    if not scored:
        return _build_all_incomplete_outcome(incomplete_applicable, meta_by_id)

    min_cost = min(Decimal(opt["total"]) for opt in scored)
    min_dur = min(int(opt["metrics"]["door_to_door_min"]) for opt in scored)

    w_cost = Decimal(weights["cost"])
    w_dur = Decimal(weights["duration"])
    w_tr = Decimal(weights["transfers"])
    w_drv = Decimal(weights["driving_comfort"])

    for opt in scored:
        opt_cost = Decimal(opt["total"])
        opt_dur = int(opt["metrics"]["door_to_door_min"])
        if opt_cost <= 0:
            cost_raw = Decimal("100")
        elif min_cost <= 0:
            cost_raw = Decimal("0")
        else:
            cost_raw = Decimal("100") * min_cost / opt_cost

        if opt_dur <= 0:
            dur_raw = Decimal("100")
        elif min_dur <= 0:
            dur_raw = Decimal("0")
        else:
            dur_raw = Decimal("100") * Decimal(min_dur) / Decimal(opt_dur)

        tr_count = int(opt["metrics"]["transfer_count"])
        self_tr_count = int(opt["metrics"]["self_transfer_count"])
        tr_raw = Decimal(max(0, 100 - 20 * tr_count - 25 * self_tr_count))
        drv_raw = Decimal(
            str(
                _driving_comfort_score(
                    int(opt["metrics"]["max_daily_driving_min"]),
                    int(opt["metrics"]["total_driving_min"]),
                )
            )
        )
        total_raw = (w_cost * cost_raw + w_dur * dur_raw + w_tr * tr_raw + w_drv * drv_raw) / Decimal("100")
        opt["scores"] = {
            "total": _round1(total_raw),
            "cost": _round1(cost_raw),
            "duration": _round1(dur_raw),
            "transfers": _round1(tr_raw),
            "driving_comfort": _round1(drv_raw),
            "badges": [],
        }

    top_score = max(Decimal(str(opt["scores"]["total"])) for opt in scored)
    tie_band = [
        opt for opt in scored if (top_score - Decimal(str(opt["scores"]["total"]))) <= TIE_BREAK_MARGIN
    ]

    def _tie_break_key(opt: dict[str, Any]) -> tuple[int, Decimal, int, str]:
        status_rank = 0 if opt["status"] == "complete" else 1
        return (
            status_rank,
            Decimal(opt["total"]),
            int(opt["metrics"]["door_to_door_min"]),
            str(opt["option_id"]),
        )

    winner = min(tie_band, key=_tie_break_key)
    winner_id = winner["option_id"]
    blocked_contenders = _evaluate_blocked_contenders(
        incomplete_applicable,
        meta_by_id,
        winner,
        settlement_currency,
    )

    if blocked_contenders:
        rec_status = "conditional"
    elif winner["status"] == "estimated":
        rec_status = "estimated_recommended"
    else:
        rec_status = "recommended"

    _assign_option_badges(
        scored,
        winner_id=winner_id,
        rec_status=rec_status,
        min_cost=min_cost,
        min_dur=min_dur,
    )
    summary = _build_recommendation_summary(
        scored,
        winner,
        tie_band,
        blocked_contenders,
        rec_status=rec_status,
        priority_profile=priority_profile,
        settlement_currency=settlement_currency,
    )
    return rec_status, winner_id, blocked_contenders, summary


# ---------------------------------------------------------------------------
# Thin upgrade CLI (delegates to scripts/v1_compat.py)
# ---------------------------------------------------------------------------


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
            script_dir = str(Path(__file__).resolve().parent)
            if script_dir not in sys.path:
                sys.path.insert(0, script_dir)
            import v1_compat

            raw = _load_json(args.input)
            upgraded = v1_compat.upgrade_bundle_v1_to_v2(raw)
            legacy_violations = v1_compat.find_legacy_fields_in_v2(upgraded)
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
