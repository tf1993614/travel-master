#!/usr/bin/env python3
"""Deterministic overseas rail and regional public transit collector (Issue #25, ADR-0002/0004).

Pure Python 3.11+ standard library CLI emitting canonical `trip_bundle.v2` `tickets[]` and
`sources[]` entries backed by `PROVIDER_REGISTRY`.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from provider_registry import (  # noqa: E402
    PROVIDER_REGISTRY,
    check_provider,
    required_attribution,
    resolve_provider,
)
from trip_bundle_v2 import (  # noqa: E402
    TRAVEL_REGION_OVERSEAS,
    format_money_amount,
    make_money,
    normalize_place,
    parse_decimal,
    parse_iso_to_utc,
    utc_minutes_between,
    validate_currency,
    validate_jurisdiction,
    validate_timezone,
)

SCHEMA_VERSION = "overseas_transit.v1"

TRANSITOUS_PLAN_URL = "https://api.transitous.org/api/v1/plan"
SWISS_CONNECTIONS_URL = "https://transport.opendata.ch/v1/connections"
HK_MTR_SCHEDULE_URL = "https://rt.data.gov.hk/v1/transport/mtr/getSchedule.php"
HK_MTR_LINES_FARES_URL = "https://opendata.mtr.com.hk/data/mtr_lines_fares.csv"
HK_MTR_AEL_FARES_URL = "https://opendata.mtr.com.hk/data/airport_express_fares.csv"
TDX_TOKEN_URL = "https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token"
TDX_API_BASE_URL = "https://tdx.transportdata.tw/api/basic"
GOOGLE_ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
GOOGLE_ROUTES_FIELD_MASK = (
    "routes.duration,routes.distanceMeters,routes.legs.duration,routes.legs.steps,"
    "routes.travelAdvisory.transitFare,routes.localizedValues"
)

HK_MTR_VALID_LINES = ("AEL", "TCL", "TML", "TKL", "EAL", "SIL", "TWL", "ISL", "KTL", "DRL")

HK_MTR_STATIONS: dict[str, dict[str, str]] = {
    "HOK": {"en": "Hong Kong", "zh": "香港站"},
    "KOW": {"en": "Kowloon", "zh": "九龙站"},
    "TSY": {"en": "Tsing Yi", "zh": "青衣站"},
    "AIR": {"en": "Airport", "zh": "机场站"},
    "AWE": {"en": "AsiaWorld-Expo", "zh": "博览馆站"},
    "CEN": {"en": "Central", "zh": "中环站"},
    "ADM": {"en": "Admiralty", "zh": "金钟站"},
    "TST": {"en": "Tsim Sha Tsui", "zh": "尖沙咀站"},
    "JOR": {"en": "Jordan", "zh": "佐敦站"},
    "YMT": {"en": "Yau Ma Tei", "zh": "油麻地站"},
    "MOK": {"en": "Mong Kok", "zh": "旺角站"},
    "MKK": {"en": "Mong Kok East", "zh": "旺角东站"},
    "HUH": {"en": "Hung Hom", "zh": "红磡站"},
    "EXC": {"en": "Exhibition Centre", "zh": "会展站"},
    "WAC": {"en": "Wan Chai", "zh": "湾仔站"},
    "CAB": {"en": "Causeway Bay", "zh": "铜锣湾站"},
    "CHW": {"en": "Chai Wan", "zh": "柴湾站"},
    "KET": {"en": "Kennedy Town", "zh": "坚尼地城站"},
    "LOW": {"en": "Lo Wu", "zh": "罗湖站"},
    "LMC": {"en": "Lok Ma Chau", "zh": "落马洲站"},
    "TUC": {"en": "Tung Chung", "zh": "东涌站"},
    "SUN": {"en": "Sunny Bay", "zh": "欣澳站"},
    "DIS": {"en": "Disneyland Resort", "zh": "迪士尼站"},
}

HK_MTR_LINE_NAMES: dict[str, str] = {
    "AEL": "Airport Express 机场快线",
    "TCL": "Tung Chung Line 东涌线",
    "TML": "Tuen Ma Line 屯马线",
    "TKL": "Tseung Kwan O Line 将军澳线",
    "EAL": "East Rail Line 东铁线",
    "SIL": "South Island Line 南港岛线",
    "TWL": "Tsuen Wan Line 荃湾线",
    "ISL": "Island Line 港岛线",
    "KTL": "Kwun Tong Line 观塘线",
    "DRL": "Disneyland Resort Line 迪士尼线",
}

# Published standard MTR inter-station running times (minutes) for key airport & urban links.
HK_MTR_PUBLISHED_RUN_MIN: dict[tuple[str, str], int] = {
    ("HOK", "AIR"): 24,
    ("KOW", "AIR"): 22,
    ("TSY", "AIR"): 14,
    ("HOK", "AWE"): 28,
    ("KOW", "AWE"): 26,
    ("TSY", "AWE"): 18,
    ("AIR", "AWE"): 1,
    ("CEN", "ADM"): 2,
    ("ADM", "TST"): 3,
    ("CEN", "TST"): 5,
    ("ADM", "WAC"): 2,
    ("WAC", "CAB"): 2,
    ("CEN", "CAB"): 6,
}

SUPPORTED_PROVIDERS = frozenset(
    {
        "transitous",
        "hk_mtr",
        "swiss_opendata_transport",
        "tdx_taiwan",
        "google_maps",
    }
)

PROVIDER_DEFAULT_CAPABILITY: dict[str, str] = {
    "transitous": "rail",
    "hk_mtr": "rail",
    "swiss_opendata_transport": "rail",
    "tdx_taiwan": "rail",
    "google_maps": "transit",
}

DEFAULT_TIMEZONE_BY_JURISDICTION: dict[str, str] = {
    "AT": "Europe/Vienna",
    "AU": "Australia/Sydney",
    "BE": "Europe/Brussels",
    "CA": "America/Toronto",
    "CH": "Europe/Zurich",
    "DE": "Europe/Berlin",
    "ES": "Europe/Madrid",
    "FR": "Europe/Paris",
    "GB": "Europe/London",
    "HK": "Asia/Hong_Kong",
    "IT": "Europe/Rome",
    "JP": "Asia/Tokyo",
    "KR": "Asia/Seoul",
    "MO": "Asia/Macau",
    "MY": "Asia/Kuala_Lumpur",
    "NL": "Europe/Amsterdam",
    "NZ": "Pacific/Auckland",
    "SG": "Asia/Singapore",
    "TH": "Asia/Bangkok",
    "TW": "Asia/Taipei",
    "US": "America/New_York",
}

OFFICIAL_BOOKING_URL_BY_KEYWORD: tuple[tuple[str, str], ...] = (
    ("sbb", "https://www.sbb.ch/"),
    ("cff", "https://www.sbb.ch/"),
    ("ffs", "https://www.sbb.ch/"),
    ("db ", "https://www.bahn.de/"),
    ("deutsche bahn", "https://www.bahn.de/"),
    ("sncf", "https://www.sncf-connect.com/"),
    ("eurostar", "https://www.eurostar.com/"),
    ("obb", "https://www.oebb.at/"),
    ("öbb", "https://www.oebb.at/"),
    ("trenitalia", "https://www.trenitalia.com/"),
    ("italo", "https://www.italotreno.com/"),
    ("renfe", "https://www.renfe.com/"),
    ("jr central", "https://smart-ex.jp/"),
    ("shinkansen", "https://smart-ex.jp/"),
    ("jr east", "https://www.eki-net.com/"),
    ("jr west", "https://www.westjr.co.jp/global/en/"),
    ("mtr", "https://www.mtr.com.hk/"),
    ("thsr", "https://www.thsrc.com.tw/"),
    ("taiwan high speed rail", "https://www.thsrc.com.tw/"),
    ("taiwan railways", "https://www.railway.gov.tw/"),
)

OFFICIAL_BOOKING_URL_BY_JURISDICTION: dict[str, str] = {
    "AT": "https://www.oebb.at/",
    "CH": "https://www.sbb.ch/",
    "DE": "https://www.bahn.de/",
    "ES": "https://www.renfe.com/",
    "FR": "https://www.sncf-connect.com/",
    "GB": "https://www.nationalrail.co.uk/",
    "HK": "https://www.mtr.com.hk/",
    "IT": "https://www.trenitalia.com/",
    "JP": "https://smart-ex.jp/",
    "TW": "https://www.thsrc.com.tw/",
}


class OverseasTransitError(RuntimeError):
    """Raised when overseas transit data cannot be fetched or normalized."""


def slug(value: str, *, limit: int = 64) -> str:
    text = str(value or "").strip().lower()
    text = "".join(ch if ch.isalnum() else "-" for ch in text)
    text = re.sub(r"-+", "-", text).strip("-")
    return (text or "transit")[:limit].strip("-")


def to_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def resolve_retrieved_at(value: str | None) -> str:
    if value:
        text = str(value).strip()
        parse_iso_to_utc(text)
        return text
    return datetime.now().astimezone().isoformat(timespec="seconds")


def guard_url_not_blacklisted(url: str | None, *, label: str = "URL") -> str | None:
    if not url:
        return None
    cleaned = str(url).strip()
    if not cleaned:
        return None
    resolved = resolve_provider(cleaned)
    if resolved["status"] == "blacklisted":
        raise OverseasTransitError(
            f"{label} references blacklisted provider {resolved['provider_id']!r}: {resolved['reason']}"
        )
    return cleaned


def resolve_transit_provider(raw_provider: str) -> str:
    resolved = resolve_provider(raw_provider)
    if resolved["status"] == "blacklisted":
        raise OverseasTransitError(
            f"provider {raw_provider!r} is blacklisted ({resolved['provider_id']}): {resolved['reason']}"
        )
    if resolved["status"] != "allowed" or not resolved.get("provider_id"):
        raise OverseasTransitError(
            f"provider {raw_provider!r} is not registered in PROVIDER_REGISTRY: {resolved.get('reason')}"
        )
    provider_id = str(resolved["provider_id"])
    if provider_id not in SUPPORTED_PROVIDERS:
        raise OverseasTransitError(
            f"provider {provider_id!r} is not supported by overseas_transit.py "
            f"(supported: {', '.join(sorted(SUPPORTED_PROVIDERS))})"
        )
    capability = PROVIDER_DEFAULT_CAPABILITY[provider_id]
    gate = check_provider(provider_id, region=TRAVEL_REGION_OVERSEAS, capability=capability)
    if not gate["allowed"]:
        raise OverseasTransitError(f"provider {provider_id!r} failed registry check: {gate.get('reason')}")
    return provider_id


def infer_official_booking_url(
    *,
    explicit_url: str | None = None,
    agency_url: str | None = None,
    carrier: str | None = None,
    jurisdiction: str | None = None,
) -> str | None:
    for candidate, lbl in ((explicit_url, "booking_url"), (agency_url, "agency_url")):
        guarded = guard_url_not_blacklisted(candidate, label=lbl)
        if guarded:
            return guarded
    haystack = str(carrier or "").strip().lower()
    if haystack:
        for keyword, url in OFFICIAL_BOOKING_URL_BY_KEYWORD:
            if keyword in haystack:
                return url
    if jurisdiction:
        code = str(jurisdiction).strip().upper()
        if code in OFFICIAL_BOOKING_URL_BY_JURISDICTION:
            return OFFICIAL_BOOKING_URL_BY_JURISDICTION[code]
    return None


def _default_tz_for_jurisdiction(jurisdiction: str | None) -> str | None:
    if not jurisdiction:
        return None
    return DEFAULT_TIMEZONE_BY_JURISDICTION.get(jurisdiction.strip().upper())


def _infer_jurisdiction_from_stop_id(stop_id: str | None) -> str | None:
    text = str(stop_id or "").strip()
    match = re.match(r"^([A-Za-z]{2})[_:-]", text)
    if not match:
        return None
    code = match.group(1).upper()
    if code in DEFAULT_TIMEZONE_BY_JURISDICTION:
        return code
    return None


def build_place(
    *,
    local_name: str | None,
    name_zh: str | None = None,
    jurisdiction: str | None = None,
    tz_name: str | None = None,
    lat: float | None = None,
    lon: float | None = None,
    code: str | None = None,
    terminal: str | None = None,
) -> dict[str, Any]:
    resolved_jur = validate_jurisdiction(jurisdiction) if jurisdiction else None
    resolved_tz = validate_timezone(tz_name) if tz_name else _default_tz_for_jurisdiction(resolved_jur)
    display_zh = (name_zh or local_name or code or "").strip()
    if not display_zh:
        raise OverseasTransitError("hub place name cannot be empty")
    raw: dict[str, Any] = {"name_zh": display_zh}
    if local_name and local_name.strip():
        raw["local_name"] = local_name.strip()
    if code and code.strip():
        raw["code"] = code.strip()
    if terminal and terminal.strip():
        raw["terminal"] = terminal.strip()
    if lat is not None and lon is not None:
        raw["coords"] = {"lat": lat, "lon": lon}

    if resolved_jur and resolved_tz:
        raw["jurisdiction"] = resolved_jur
        raw["timezone"] = resolved_tz
        return normalize_place(raw)

    if resolved_jur:
        raw["jurisdiction"] = resolved_jur
    if resolved_tz:
        raw["timezone"] = resolved_tz
    return raw


def format_iso_in_tz(raw_ts: Any, tz_name: str | None = None) -> str:
    """Normalize an ISO-8601 timestamp or epoch ms into offset-aware ISO-8601."""
    if isinstance(raw_ts, (int, float)) and not isinstance(raw_ts, bool):
        secs = float(raw_ts) / 1000.0 if abs(float(raw_ts)) > 1e11 else float(raw_ts)
        dt = datetime.fromtimestamp(secs, tz=timezone.utc)
        if tz_name:
            dt = dt.astimezone(ZoneInfo(validate_timezone(tz_name)))
        return dt.isoformat(timespec="seconds")

    text = str(raw_ts or "").strip()
    if not text:
        raise OverseasTransitError("timestamp is empty")
    # Normalize compact offsets like +0200 / -0500 into +02:00 / -05:00
    text = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", text)
    if text.endswith(("Z", "z")):
        dt = parse_iso_to_utc(text)
        if tz_name:
            dt = dt.astimezone(ZoneInfo(validate_timezone(tz_name)))
        return dt.isoformat(timespec="seconds")

    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        if not tz_name:
            raise OverseasTransitError(f"timestamp {raw_ts!r} lacks timezone offset and no timezone was supplied")
        dt = dt.replace(tzinfo=ZoneInfo(validate_timezone(tz_name)))
    return dt.isoformat(timespec="seconds")


def build_source_entry(
    *,
    source_id: str,
    provider_id: str,
    label: str,
    retrieved_at: str,
    details: str,
    url: str | None = None,
) -> dict[str, Any]:
    entry_meta = PROVIDER_REGISTRY[provider_id]
    attr = required_attribution(provider_id)
    final_details = details
    if attr and attr.lower() not in final_details.lower():
        final_details = f"{final_details}；{attr}"
    src: dict[str, Any] = {
        "id": source_id,
        "provider": entry_meta["display_name"],
        "provider_id": provider_id,
        "label": label,
        "retrieved_at": retrieved_at,
        "details": final_details,
    }
    if attr:
        src["attribution"] = attr
    guarded_url = guard_url_not_blacklisted(url, label="source.url")
    if guarded_url:
        src["url"] = guarded_url
    return src


def load_json_file(path: str) -> Any:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise OverseasTransitError(f"failed to read input file {path}: {exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise OverseasTransitError(f"{path} did not contain valid JSON: {exc}") from exc


def fetch_json(
    url: str,
    *,
    timeout: float = 12.0,
    headers: dict[str, str] | None = None,
    method: str = "GET",
    body: bytes | None = None,
) -> Any:
    guard_url_not_blacklisted(url, label="request URL")
    req_headers = {
        "Accept": "application/json",
        "Accept-Encoding": "gzip",
        "User-Agent": "travel-master-overseas-transit/2.0",
    }
    if headers:
        req_headers.update(headers)
    request = urllib.request.Request(url, data=body, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw_bytes = response.read()
            if str(response.headers.get("Content-Encoding") or "").lower() == "gzip":
                raw_bytes = gzip.decompress(raw_bytes)
            payload = raw_bytes.decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise OverseasTransitError(f"upstream HTTP {exc.code} error for {url.split('?', 1)[0]}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", None) or exc
        raise OverseasTransitError(f"network error fetching {url.split('?', 1)[0]}: {reason}") from exc
    try:
        return json.loads(payload)
    except json.JSONDecodeError as exc:
        raise OverseasTransitError(f"upstream response was not valid JSON: {exc}") from exc


def load_text_file(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise OverseasTransitError(f"failed to read input file {path}: {exc}") from exc


def fetch_text(url: str, *, timeout: float = 12.0, headers: dict[str, str] | None = None) -> str:
    guard_url_not_blacklisted(url, label="request URL")
    req_headers = {"User-Agent": "travel-master-overseas-transit/2.0"}
    if headers:
        req_headers.update(headers)
    request = urllib.request.Request(url, headers=req_headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read().decode("utf-8-sig")
    except urllib.error.HTTPError as exc:
        raise OverseasTransitError(f"upstream HTTP {exc.code} error for {url.split('?', 1)[0]}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", None) or exc
        raise OverseasTransitError(f"network error fetching {url.split('?', 1)[0]}: {reason}") from exc


def build_hk_mtr_schedule_url(line: str, station: str, *, base_url: str | None = None) -> str:
    line_code = str(line or "").strip().upper()
    if line_code not in HK_MTR_VALID_LINES:
        raise OverseasTransitError(
            f"invalid HK MTR line {line!r}; expected one of {', '.join(HK_MTR_VALID_LINES)}"
        )
    sta_code = _resolve_hk_mtr_station_code(station)
    endpoint = guard_url_not_blacklisted(base_url, label="--base-url") or HK_MTR_SCHEDULE_URL
    return f"{endpoint}?{urllib.parse.urlencode({'line': line_code, 'sta': sta_code})}"


def _resolve_hk_mtr_station_code(raw: str | None) -> str:
    token = str(raw or "").strip()
    if not token:
        raise OverseasTransitError("HK MTR station code or name is required")
    upper = token.upper()
    if upper in HK_MTR_STATIONS:
        return upper
    lower = token.lower()
    for code, meta in HK_MTR_STATIONS.items():
        if lower == meta["en"].lower() or token == meta["zh"] or token == meta["zh"].rstrip("站"):
            return code
    return upper


def _hk_mtr_station_names(code_or_name: str) -> tuple[str | None, str, str]:
    token = str(code_or_name or "").strip()
    upper = token.upper()
    if upper in HK_MTR_STATIONS:
        meta = HK_MTR_STATIONS[upper]
        return upper, meta["en"], meta["zh"]
    lower = token.lower()
    for code, meta in HK_MTR_STATIONS.items():
        if lower == meta["en"].lower() or token == meta["zh"] or token == meta["zh"].rstrip("站"):
            return code, meta["en"], meta["zh"]
    return (upper if len(upper) == 3 and upper.isalpha() else None), token, token


def _lookup_hk_mtr_run_min(origin_code: str | None, dest_code: str | None, explicit_min: int | None) -> int | None:
    if explicit_min is not None:
        if explicit_min <= 0:
            raise OverseasTransitError("--duration-min must be a positive integer")
        return int(explicit_min)
    if origin_code and dest_code:
        if (origin_code, dest_code) in HK_MTR_PUBLISHED_RUN_MIN:
            return HK_MTR_PUBLISHED_RUN_MIN[(origin_code, dest_code)]
        if (dest_code, origin_code) in HK_MTR_PUBLISHED_RUN_MIN:
            return HK_MTR_PUBLISHED_RUN_MIN[(dest_code, origin_code)]
    return None


def parse_hk_mtr_fare_csv(
    csv_text: str,
    *,
    origin: str,
    destination: str,
    fare_type: str = "octopus",
) -> dict[str, Any] | None:
    o_code, o_en, o_zh = _hk_mtr_station_names(origin)
    d_code, d_en, d_zh = _hk_mtr_station_names(destination)
    o_targets = {s.lower() for s in (origin, o_code or "", o_en, o_zh) if s}
    d_targets = {s.lower() for s in (destination, d_code or "", d_en, d_zh) if s}

    reader = csv.DictReader(io.StringIO(csv_text))
    if not reader.fieldnames:
        raise OverseasTransitError("HK MTR fare CSV is empty or missing header row")

    fare_cols = (
        ("OCT_ADT_FARE", "FARES_ADT_OCTOPUS", "OCTOPUS_ADT_FARE")
        if fare_type == "octopus"
        else ("SINGLE_ADT_FARE", "FARES_ADT_SINGLE", "SINGLE_JOURNEY_ADT_FARE")
    )
    for row in reader:
        cleaned = {str(k or "").strip().upper(): str(v or "").strip() for k, v in row.items() if k is not None}
        src_vals = {
            cleaned.get("SRC_STATION_NAME", "").lower(),
            cleaned.get("SRC_STATION_ID", "").lower(),
        }
        dst_vals = {
            cleaned.get("DEST_STATION_NAME", "").lower(),
            cleaned.get("DEST_STATION_ID", "").lower(),
        }
        if not (src_vals & o_targets and dst_vals & d_targets):
            continue
        for col in fare_cols:
            raw_val = cleaned.get(col)
            if raw_val not in (None, "", "-", "N/A"):
                money = make_money(raw_val, "HKD")
                return {
                    "fare": money,
                    "fare_column": col,
                    "src_name": cleaned.get("SRC_STATION_NAME") or o_en,
                    "dest_name": cleaned.get("DEST_STATION_NAME") or d_en,
                }
    return None


def normalize_hk_mtr(
    data: Any,
    *,
    retrieved_at: str,
    line: str | None = None,
    origin: str | None = None,
    destination: str | None = None,
    direction: str | None = None,
    fare_type: str = "octopus",
    fare_csv_text: str | None = None,
    duration_min: int | None = None,
    origin_name_zh: str | None = None,
    destination_name_zh: str | None = None,
    booking_url: str | None = None,
    schedule_url: str | None = None,
    fare_url: str | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise OverseasTransitError("HK MTR response must be a JSON object")
    if data.get("status") not in (1, "1", True):
        msg = data.get("message") or "HK MTR API reported service unavailable or invalid line/station"
        raise OverseasTransitError(f"HK MTR schedule error: {msg}")
    payload_data = data.get("data")
    if not isinstance(payload_data, dict) or not payload_data:
        raise OverseasTransitError("HK MTR response contains no station schedule data")

    pair_key = f"{str(line or '').strip().upper()}-{_resolve_hk_mtr_station_code(origin)}" if line and origin else None
    if pair_key and pair_key in payload_data:
        selected_key = pair_key
    else:
        selected_key = next(iter(payload_data.keys()))
    key_parts = selected_key.split("-", 1)
    resolved_line = (line or (key_parts[0] if len(key_parts) == 2 else "MTR")).strip().upper()
    resolved_origin = origin or (key_parts[1] if len(key_parts) == 2 else "")
    station_block = payload_data[selected_key]
    if not isinstance(station_block, dict):
        raise OverseasTransitError(f"HK MTR data[{selected_key!r}] must be an object")

    directions = [direction.strip().upper()] if direction else ["UP", "DOWN"]
    trains: list[tuple[str, dict[str, Any]]] = []
    for dir_name in directions:
        entries = station_block.get(dir_name)
        if isinstance(entries, list):
            for entry in entries:
                if isinstance(entry, dict) and str(entry.get("valid", "Y")).upper() != "N":
                    trains.append((dir_name, entry))
    if not trains:
        raise OverseasTransitError(f"HK MTR schedule for {selected_key} contains no upcoming trains")

    o_code, o_en, o_zh = _hk_mtr_station_names(resolved_origin)
    resolved_dest_raw = destination or str(trains[0][1].get("dest") or "")
    d_code, d_en, d_zh = _hk_mtr_station_names(resolved_dest_raw)

    origin_hub = build_place(
        local_name=o_en,
        name_zh=origin_name_zh or o_zh,
        jurisdiction="HK",
        tz_name="Asia/Hong_Kong",
        code=o_code,
    )
    destination_hub = build_place(
        local_name=d_en,
        name_zh=destination_name_zh or d_zh,
        jurisdiction="HK",
        tz_name="Asia/Hong_Kong",
        code=d_code,
    )

    warnings: list[dict[str, Any]] = []
    fare_match: dict[str, Any] | None = None
    if fare_csv_text is not None:
        fare_match = parse_hk_mtr_fare_csv(
            fare_csv_text,
            origin=o_code or o_en,
            destination=d_code or d_en,
            fare_type=fare_type,
        )
        if fare_match is None:
            warnings.append(
                {
                    "code": "hk_mtr_fare_od_not_found",
                    "message": f"官方 MTR 票价 CSV 未匹配到 {o_en} -> {d_en}，已诚实降级为 unavailable_schedule_only。",
                }
            )
    else:
        warnings.append(
            {
                "code": "hk_mtr_fare_csv_not_supplied",
                "message": "未提供港铁官方票价 CSV，仅返回实时班次时刻，票价状态标为 unavailable_schedule_only。",
            }
        )

    run_min = _lookup_hk_mtr_run_min(o_code, d_code, duration_min)
    if run_min is None:
        warnings.append(
            {
                "code": "hk_mtr_duration_unspecified",
                "message": f"港铁实时下班车接口不返回站间历时且未配置 {o_en} -> {d_en} 标准运行时间，可通过 --duration-min 补充。",
            }
        )

    sched_source_id = f"src-overseas-transit-hk-mtr-sched-{slug(selected_key, limit=24)}"
    resolved_sched_url = schedule_url or (
        build_hk_mtr_schedule_url(resolved_line, o_code or resolved_origin)
        if resolved_line in HK_MTR_VALID_LINES and (o_code or resolved_origin)
        else HK_MTR_SCHEDULE_URL
    )
    sources = [
        build_source_entry(
            source_id=sched_source_id,
            provider_id="hk_mtr",
            label=f"香港港铁实时班次：{resolved_line} {origin_hub['name_zh']} → {destination_hub['name_zh']}",
            retrieved_at=retrieved_at,
            url=resolved_sched_url,
            details=f"DATA.GOV.HK 实时港铁接口（{selected_key}），返回 {min(len(trains), max(1, limit))} 班次",
        )
    ]

    fare_source_id: str | None = None
    if fare_match is not None:
        fare_source_id = f"src-overseas-transit-hk-mtr-fare-{slug(o_en, limit=16)}-{slug(d_en, limit=16)}"
        default_fare_url = HK_MTR_AEL_FARES_URL if resolved_line == "AEL" else HK_MTR_LINES_FARES_URL
        fare_label_tier = "八达通成人" if fare_type == "octopus" else "单程票成人"
        sources.append(
            build_source_entry(
                source_id=fare_source_id,
                provider_id="hk_mtr",
                label=f"香港港铁官方票价 CSV：{origin_hub['name_zh']} → {destination_hub['name_zh']}",
                retrieved_at=retrieved_at,
                url=fare_url or default_fare_url,
                details=(
                    f"官方标准固定票价（{fare_label_tier} / {fare_match['fare_column']}）："
                    f"{fare_match['fare']['amount']} {fare_match['fare']['currency']}"
                ),
            )
        )

    resolved_booking_url = infer_official_booking_url(
        explicit_url=booking_url,
        carrier="MTR",
        jurisdiction="HK",
    )
    line_label = HK_MTR_LINE_NAMES.get(resolved_line, resolved_line)

    tickets: list[dict[str, Any]] = []
    for idx, (dir_name, train) in enumerate(trains[: max(1, limit)], start=1):
        raw_time = str(train.get("time") or "").strip()
        if not raw_time:
            continue
        dep_iso = format_iso_in_tz(raw_time.replace(" ", "T"), "Asia/Hong_Kong")
        arr_iso: str | None = None
        if run_min is not None:
            dep_dt = datetime.fromisoformat(dep_iso)
            arr_iso = (dep_dt + timedelta(minutes=run_min)).isoformat(timespec="seconds")

        terminus_code = str(train.get("dest") or "").strip().upper()
        plat = str(train.get("plat") or "").strip() or None
        ttnt = str(train.get("ttnt") or "").strip() or None
        ticket: dict[str, Any] = {
            "id": f"ticket-hk-mtr-{slug(resolved_line)}-{slug(o_code or o_en)}-{slug(d_code or d_en)}-{idx}",
            "transport_type": "rail",
            "provider": PROVIDER_REGISTRY["hk_mtr"]["display_name"],
            "provider_id": "hk_mtr",
            "carrier": f"MTR {line_label}",
            "service_no": f"{resolved_line}-{dir_name}#{train.get('seq', idx)}",
            "origin_hub": origin_hub,
            "destination_hub": destination_hub,
            "depart_at": dep_iso,
            "arrive_at": arr_iso,
            "duration_min": run_min,
            "transfers": 0,
            "fare_status": "exact" if fare_match is not None else "unavailable_schedule_only",
            "fare": fare_match["fare"] if fare_match is not None else None,
            "taxes_included": True,
            "taxes_and_fees": None,
            "booking_url": resolved_booking_url,
            "source_id": sched_source_id,
            "platform": plat,
            "ttnt_min": int(ttnt) if ttnt and ttnt.isdigit() else None,
            "terminus_code": terminus_code or None,
        }
        if fare_source_id:
            ticket["fare_source_id"] = fare_source_id
            ticket["fare_type"] = fare_type
        else:
            ticket["fare_note"] = "缺少港铁官方票价 CSV 匹配记录，请以港铁官网查询为准。"
        tickets.append(ticket)

    if not tickets:
        raise OverseasTransitError("HK MTR schedule produced no valid departure tickets")

    return {
        "schema_version": SCHEMA_VERSION,
        "provider_id": "hk_mtr",
        "provider": PROVIDER_REGISTRY["hk_mtr"]["display_name"],
        "travel_region": TRAVEL_REGION_OVERSEAS,
        "retrieved_at": retrieved_at,
        "query": {
            "line": resolved_line,
            "origin": o_code or resolved_origin,
            "destination": d_code or resolved_dest_raw,
            "fare_type": fare_type,
        },
        "tickets": tickets,
        "sources": sources,
        "warnings": warnings,
    }


def parse_reference_fare_range(
    min_raw: str | None,
    max_raw: str | None,
    currency_raw: str | None,
) -> dict[str, str] | None:
    provided = [val is not None for val in (min_raw, max_raw, currency_raw)]
    if not any(provided):
        return None
    if not all(provided):
        raise OverseasTransitError(
            "--reference-fare-min, --reference-fare-max, and --reference-currency must all be supplied together"
        )
    try:
        min_dec = parse_decimal(min_raw, "--reference-fare-min")
        max_dec = parse_decimal(max_raw, "--reference-fare-max")
        currency = validate_currency(currency_raw)
    except ValueError as exc:
        raise OverseasTransitError(f"invalid --reference-fare parameters: {exc}") from exc
    if min_dec < 0 or max_dec < min_dec:
        raise OverseasTransitError(
            f"invalid --reference-fare range: min ({min_dec}) must be >= 0 and <= max ({max_dec})"
        )
    return {
        "min": make_money(min_dec, currency)["amount"],
        "max": make_money(max_dec, currency)["amount"],
        "currency": currency,
    }


def apply_reference_fare_range(
    result: dict[str, Any],
    ref_range: dict[str, str] | None,
) -> dict[str, Any]:
    if not ref_range:
        return result
    updated_count = 0
    for ticket in result.get("tickets") or []:
        if not isinstance(ticket, dict):
            continue
        if ticket.get("fare_status") == "unavailable_schedule_only":
            ticket["fare_status"] = "reference_range"
            ticket["fare"] = None
            ticket["fare_range"] = dict(ref_range)
            ticket["fare_note"] = (
                f"官网参考票价区间：{ref_range['min']}–{ref_range['max']} {ref_range['currency']}"
                "（用于估算比较，最终以承运商官网实时核价为准）。"
            )
            updated_count += 1
    if updated_count and result.get("sources"):
        src0 = result["sources"][0]
        src0["details"] = (
            f"{src0['details']}；附官网参考票价区间 "
            f"{ref_range['min']}–{ref_range['max']} {ref_range['currency']}"
        )
    return result


def build_swiss_url(
    *,
    origin: str,
    destination: str,
    travel_date: str | None = None,
    travel_time: str | None = None,
    base_url: str | None = None,
    limit: int = 5,
) -> str:
    endpoint = guard_url_not_blacklisted(base_url, label="--base-url") or SWISS_CONNECTIONS_URL
    params: dict[str, Any] = {
        "from": origin,
        "to": destination,
        "limit": max(1, limit),
    }
    if travel_date:
        params["date"] = travel_date
    if travel_time:
        params["time"] = travel_time
    return f"{endpoint}?{urllib.parse.urlencode(params)}"


def _parse_swiss_duration_min(raw_duration: Any) -> int | None:
    text = str(raw_duration or "").strip()
    if not text:
        return None
    match = re.fullmatch(r"(?:(\d+)d)?(\d{1,2}):(\d{2})(?::(\d{2}))?", text)
    if not match:
        return None
    days = int(match.group(1) or 0)
    hours = int(match.group(2))
    minutes = int(match.group(3))
    seconds = int(match.group(4) or 0)
    total_sec = ((days * 24 + hours) * 60 + minutes) * 60 + seconds
    return int(round(total_sec / 60.0))


def normalize_swiss_opendata(
    data: Any,
    *,
    retrieved_at: str,
    origin_name_zh: str | None = None,
    destination_name_zh: str | None = None,
    origin_jurisdiction: str | None = None,
    destination_jurisdiction: str | None = None,
    origin_tz: str | None = None,
    destination_tz: str | None = None,
    booking_url: str | None = None,
    source_url: str | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise OverseasTransitError("Swiss transport.opendata.ch response must be a JSON object")
    connections = data.get("connections")
    if not isinstance(connections, list) or not connections:
        raise OverseasTransitError("Swiss transport.opendata.ch response contains no connections")

    first_from_name = str((((connections[0].get("from") or {}).get("station") or {}).get("name")) or "origin")
    first_to_name = str((((connections[0].get("to") or {}).get("station") or {}).get("name")) or "destination")
    source_id = f"src-overseas-transit-swiss-{slug(first_from_name, limit=24)}-{slug(first_to_name, limit=24)}"
    resolved_url = source_url or SWISS_CONNECTIONS_URL

    o_jur = origin_jurisdiction or "CH"
    d_jur = destination_jurisdiction or "CH"
    o_tz = origin_tz or _default_tz_for_jurisdiction(o_jur) or "Europe/Zurich"
    d_tz = destination_tz or _default_tz_for_jurisdiction(d_jur) or "Europe/Zurich"

    tickets: list[dict[str, Any]] = []
    for idx, conn in enumerate(connections[: max(1, limit)], start=1):
        if not isinstance(conn, dict):
            continue
        from_blk = conn.get("from") if isinstance(conn.get("from"), dict) else {}
        to_blk = conn.get("to") if isinstance(conn.get("to"), dict) else {}
        from_sta = from_blk.get("station") if isinstance(from_blk.get("station"), dict) else {}
        to_sta = to_blk.get("station") if isinstance(to_blk.get("station"), dict) else {}
        from_coord = from_sta.get("coordinate") if isinstance(from_sta.get("coordinate"), dict) else {}
        to_coord = to_sta.get("coordinate") if isinstance(to_sta.get("coordinate"), dict) else {}

        origin_hub = build_place(
            local_name=str(from_sta.get("name") or first_from_name),
            name_zh=origin_name_zh,
            jurisdiction=o_jur,
            tz_name=o_tz,
            lat=to_float(from_coord.get("x")),
            lon=to_float(from_coord.get("y")),
            code=str(from_sta.get("id")) if from_sta.get("id") not in (None, "") else None,
        )
        destination_hub = build_place(
            local_name=str(to_sta.get("name") or first_to_name),
            name_zh=destination_name_zh,
            jurisdiction=d_jur,
            tz_name=d_tz,
            lat=to_float(to_coord.get("x")),
            lon=to_float(to_coord.get("y")),
            code=str(to_sta.get("id")) if to_sta.get("id") not in (None, "") else None,
        )

        dep_raw = from_blk.get("departure") or from_blk.get("departureTimestamp")
        arr_raw = to_blk.get("arrival") or to_blk.get("arrivalTimestamp")
        depart_at = format_iso_in_tz(dep_raw, o_tz)
        arrive_at = format_iso_in_tz(arr_raw, d_tz)
        duration_min = _parse_swiss_duration_min(conn.get("duration"))
        if duration_min is None:
            duration_min = utc_minutes_between(parse_iso_to_utc(depart_at), parse_iso_to_utc(arrive_at))

        raw_products = [str(p).strip() for p in (conn.get("products") or []) if str(p).strip()]
        operators: list[str] = []
        segments: list[dict[str, Any]] = []
        for sec in conn.get("sections") or []:
            if not isinstance(sec, dict):
                continue
            journey = sec.get("journey") if isinstance(sec.get("journey"), dict) else None
            if not journey:
                continue
            op = str(journey.get("operator") or "").strip()
            if op and op not in operators:
                operators.append(op)
            sec_dep = sec.get("departure") if isinstance(sec.get("departure"), dict) else {}
            sec_arr = sec.get("arrival") if isinstance(sec.get("arrival"), dict) else {}
            svc = str(journey.get("name") or "").strip() or (
                f"{journey.get('category', '')} {journey.get('number', '')}".strip()
            )
            segments.append(
                {
                    "mode": "rail",
                    "carrier": op or "SBB",
                    "service_no": svc or None,
                    "from_name": str((sec_dep.get("station") or {}).get("name") or ""),
                    "to_name": str((sec_arr.get("station") or {}).get("name") or ""),
                    "depart_at": format_iso_in_tz(sec_dep.get("departure"), o_tz) if sec_dep.get("departure") else None,
                    "arrive_at": format_iso_in_tz(sec_arr.get("arrival"), d_tz) if sec_arr.get("arrival") else None,
                    "platform": str(sec_dep.get("platform")) if sec_dep.get("platform") not in (None, "") else None,
                }
            )

        carrier_str = " / ".join(operators) if operators else "SBB"
        service_no = " / ".join(raw_products) if raw_products else f"SBB-{idx}"
        transfers = int(conn["transfers"]) if conn.get("transfers") not in (None, "") else max(0, len(segments) - 1)
        resolved_booking_url = infer_official_booking_url(
            explicit_url=booking_url,
            carrier=carrier_str,
            jurisdiction=o_jur,
        ) or "https://www.sbb.ch/"

        tickets.append(
            {
                "id": f"ticket-swiss-{slug(first_from_name, limit=18)}-{slug(first_to_name, limit=18)}-{idx}",
                "transport_type": "rail",
                "provider": PROVIDER_REGISTRY["swiss_opendata_transport"]["display_name"],
                "provider_id": "swiss_opendata_transport",
                "carrier": carrier_str,
                "service_no": service_no,
                "origin_hub": origin_hub,
                "destination_hub": destination_hub,
                "depart_at": depart_at,
                "arrive_at": arrive_at,
                "duration_min": duration_min,
                "transfers": transfers,
                "fare_status": "unavailable_schedule_only",
                "fare": None,
                "taxes_included": True,
                "taxes_and_fees": None,
                "booking_url": resolved_booking_url,
                "fare_note": "transport.opendata.ch 仅提供瑞士铁路/公交时刻表，无实时票价，请以 SBB 官网核价为准。",
                "platform": str(from_blk.get("platform")) if from_blk.get("platform") not in (None, "") else None,
                "source_id": source_id,
                "segments": segments,
            }
        )

    if not tickets:
        raise OverseasTransitError("Swiss transport.opendata.ch produced no valid connections")

    source = build_source_entry(
        source_id=source_id,
        provider_id="swiss_opendata_transport",
        label=f"瑞士铁路时刻（transport.opendata.ch）：{first_from_name} → {first_to_name}",
        retrieved_at=retrieved_at,
        url=resolved_url,
        details=f"返回 {len(tickets)} 条瑞士铁路/公交班次（仅时刻表无票价，需 SBB 官网核价）",
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "provider_id": "swiss_opendata_transport",
        "provider": PROVIDER_REGISTRY["swiss_opendata_transport"]["display_name"],
        "travel_region": TRAVEL_REGION_OVERSEAS,
        "retrieved_at": retrieved_at,
        "query": {"origin": first_from_name, "destination": first_to_name},
        "tickets": tickets,
        "sources": [source],
        "warnings": [],
    }


def _tdx_token_cache_path(cache_dir: Path, token_url: str, client_id: str) -> Path:
    digest = hashlib.sha256(f"{token_url}\0{client_id}".encode("utf-8")).hexdigest()[:16]
    return cache_dir / f"tdx_token_{digest}.json"


def obtain_tdx_access_token(
    *,
    token_url: str | None = None,
    cache_dir: str | None = None,
    no_cache: bool = False,
    timeout: float = 12.0,
) -> str:
    client_id = str(os.environ.get("TDX_CLIENT_ID") or "").strip()
    client_secret = str(os.environ.get("TDX_CLIENT_SECRET") or "").strip()
    if not client_id or not client_secret:
        raise OverseasTransitError(
            "Taiwan TDX live mode requires both TDX_CLIENT_ID and TDX_CLIENT_SECRET environment variables. "
            "Use --input for offline parsing, or choose keyless alternatives "
            "(transitous, hk_mtr, swiss_opendata_transport) or official THSR/TRA portals."
        )
    endpoint = guard_url_not_blacklisted(token_url, label="--token-url") or TDX_TOKEN_URL
    cache_path: Path | None = None
    if not no_cache:
        resolved_dir = Path(cache_dir) if cache_dir else (Path.home() / ".cache" / "travel-master" / "tdx")
        cache_path = _tdx_token_cache_path(resolved_dir, endpoint, client_id)
        if cache_path.exists():
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                if float(cached.get("expires_at") or 0) > time.time() + 60 and cached.get("access_token"):
                    return str(cached["access_token"])
            except (OSError, ValueError, TypeError):
                pass

    form_body = urllib.parse.urlencode(
        {
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
        }
    ).encode("utf-8")
    token_resp = fetch_json(
        endpoint,
        timeout=timeout,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        body=form_body,
    )
    if not isinstance(token_resp, dict) or not token_resp.get("access_token"):
        raise OverseasTransitError("TDX OAuth2 token response missing access_token")
    access_token = str(token_resp["access_token"])
    expires_in = int(to_float(token_resp.get("expires_in")) or 86400)

    if cache_path is not None:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(
                json.dumps({"access_token": access_token, "expires_at": time.time() + expires_in}),
                encoding="utf-8",
            )
            os.chmod(cache_path, 0o600)
        except OSError:
            pass
    return access_token


def build_tdx_urls(
    *,
    system: str,
    origin: str,
    destination: str,
    travel_date: str,
    base_url: str | None = None,
    fare_url: str | None = None,
) -> tuple[str, str]:
    root = (guard_url_not_blacklisted(base_url, label="--base-url") or TDX_API_BASE_URL).rstrip("/")
    o_id = urllib.parse.quote(str(origin).strip(), safe="")
    d_id = urllib.parse.quote(str(destination).strip(), safe="")
    d_str = urllib.parse.quote(str(travel_date).strip(), safe="")
    if system == "tra":
        tt_url = f"{root}/v3/Rail/TRA/DailyTrainTimetable/OD/{o_id}/to/{d_id}/{d_str}?$format=JSON"
        default_fare = f"{root}/v3/Rail/TRA/ODFare/{o_id}/to/{d_id}?$format=JSON"
    else:
        tt_url = f"{root}/v2/Rail/THSR/DailyTimetable/OD/{o_id}/to/{d_id}/{d_str}?$format=JSON"
        default_fare = f"{root}/v2/Rail/THSR/ODFare/{o_id}/to/{d_id}?$format=JSON"
    resolved_fare = guard_url_not_blacklisted(fare_url, label="--fare-url") or default_fare
    return tt_url, resolved_fare


def _tdx_station_name(name_obj: Any, fallback: str) -> tuple[str, str]:
    if isinstance(name_obj, dict):
        zh = str(name_obj.get("Zh_tw") or name_obj.get("Zh") or name_obj.get("En") or fallback).strip()
        en = str(name_obj.get("En") or zh).strip()
        return zh, en
    text = str(name_obj or fallback).strip()
    return text, text


def _select_tdx_fare(
    fare_payload: Any,
    *,
    cabin_class: str = "standard",
) -> dict[str, str] | None:
    if fare_payload is None:
        return None
    if isinstance(fare_payload, dict):
        records = fare_payload.get("ODFares") or fare_payload.get("Fares") or []
    elif isinstance(fare_payload, list):
        records = fare_payload
    else:
        return None

    desired_cabin = 2 if cabin_class == "business" else 1
    candidates: list[dict[str, Any]] = []
    for rec in records:
        if isinstance(rec, dict) and isinstance(rec.get("Fares"), list):
            candidates.extend(item for item in rec["Fares"] if isinstance(item, dict))
        elif isinstance(rec, dict) and rec.get("Price") is not None:
            candidates.append(rec)

    if not candidates:
        return None

    def _fare_rank(item: dict[str, Any]) -> tuple[int, int, int]:
        tt = item.get("TicketType")
        fc = item.get("FareClass")
        cc = item.get("CabinClass")
        return (
            0 if cc == desired_cabin else (1 if cc is None else 2),
            0 if fc == 1 else (1 if fc is None else 2),
            0 if tt == 1 else (1 if tt is None else 2),
        )

    valid = [c for c in candidates if c.get("Price") not in (None, "")]
    if not valid:
        return None
    best = min(valid, key=_fare_rank)
    return make_money(best["Price"], "TWD")


def _tdx_iso_pair(train_date: str, dep_hhmm: str, arr_hhmm: str) -> tuple[str, str, int]:
    base_day = date.fromisoformat(train_date)
    dep_parts = [int(p) for p in dep_hhmm.strip().split(":")]
    arr_parts = [int(p) for p in arr_hhmm.strip().split(":")]
    tz = ZoneInfo("Asia/Taipei")
    dep_dt = datetime(
        base_day.year,
        base_day.month,
        base_day.day,
        dep_parts[0],
        dep_parts[1],
        dep_parts[2] if len(dep_parts) > 2 else 0,
        tzinfo=tz,
    )
    arr_dt = datetime(
        base_day.year,
        base_day.month,
        base_day.day,
        arr_parts[0],
        arr_parts[1],
        arr_parts[2] if len(arr_parts) > 2 else 0,
        tzinfo=tz,
    )
    if arr_dt <= dep_dt:
        arr_dt += timedelta(days=1)
    dur_min = utc_minutes_between(dep_dt.astimezone(timezone.utc), arr_dt.astimezone(timezone.utc))
    return dep_dt.isoformat(timespec="seconds"), arr_dt.isoformat(timespec="seconds"), dur_min


def normalize_tdx(
    data: Any,
    *,
    retrieved_at: str,
    system: str = "thsr",
    fare_data: Any = None,
    cabin_class: str = "standard",
    travel_date: str | None = None,
    origin_name_zh: str | None = None,
    destination_name_zh: str | None = None,
    booking_url: str | None = None,
    source_url: str | None = None,
    fare_url: str | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    resolved_system = system.strip().lower()
    embedded_fare: Any = None
    if isinstance(data, dict):
        if "TrainTimetables" in data:
            resolved_system = "tra"
            entries = data.get("TrainTimetables") or []
            embedded_fare = data.get("ODFares")
            default_date = str(data.get("TrainDate") or travel_date or retrieved_at[:10])
        elif "timetables" in data:
            entries = data.get("timetables") or []
            embedded_fare = data.get("fares") or data.get("ODFares")
            default_date = str(data.get("TrainDate") or travel_date or retrieved_at[:10])
        else:
            raise OverseasTransitError("Taiwan TDX response object missing TrainTimetables or timetables")
    elif isinstance(data, list):
        entries = data
        default_date = str(travel_date or retrieved_at[:10])
    else:
        raise OverseasTransitError("Taiwan TDX response must be a JSON array or object")

    if not entries:
        raise OverseasTransitError("Taiwan TDX response contains no timetable entries")

    effective_fare_data = fare_data if fare_data is not None else embedded_fare
    fare_money = _select_tdx_fare(effective_fare_data, cabin_class=cabin_class)
    sys_upper = "TRA" if resolved_system == "tra" else "THSR"
    carrier_name = "Taiwan Railways (TRA)" if sys_upper == "TRA" else "Taiwan High Speed Rail (THSR)"
    default_portal = "https://www.railway.gov.tw/" if sys_upper == "TRA" else "https://www.thsrc.com.tw/"
    resolved_booking_url = infer_official_booking_url(explicit_url=booking_url) or default_portal

    source_id = f"src-overseas-transit-tdx-{resolved_system}-{slug(default_date, limit=16)}"
    sources = [
        build_source_entry(
            source_id=source_id,
            provider_id="tdx_taiwan",
            label=f"台湾 TDX {sys_upper} 时刻表（{default_date}）",
            retrieved_at=retrieved_at,
            url=source_url or TDX_API_BASE_URL,
            details=f"TDX {sys_upper} 官方开放接口，返回 {min(len(entries), max(1, limit))} 班次",
        )
    ]
    fare_source_id: str | None = None
    warnings: list[dict[str, Any]] = []
    if fare_money is not None:
        fare_source_id = f"src-overseas-transit-tdx-{resolved_system}-fare"
        sources.append(
            build_source_entry(
                source_id=fare_source_id,
                provider_id="tdx_taiwan",
                label=f"台湾 TDX {sys_upper} 官方票价（{cabin_class}）",
                retrieved_at=retrieved_at,
                url=fare_url or source_url or TDX_API_BASE_URL,
                details=f"官方标准票价（{cabin_class}）：{fare_money['amount']} {fare_money['currency']}",
            )
        )
    else:
        warnings.append(
            {
                "code": "tdx_fare_not_supplied",
                "message": f"未提供 TDX {sys_upper} 票价响应，票价状态已诚实标为 unavailable_schedule_only。",
            }
        )

    tickets: list[dict[str, Any]] = []
    for idx, item in enumerate(entries[: max(1, limit)], start=1):
        if not isinstance(item, dict):
            continue
        if resolved_system == "tra" and "StopTimes" in item:
            t_info = item.get("TrainInfo") if isinstance(item.get("TrainInfo"), dict) else {}
            stops = [s for s in (item.get("StopTimes") or []) if isinstance(s, dict)]
            if len(stops) < 2:
                continue
            orig_stop, dest_stop = stops[0], stops[-1]
            t_date = str(item.get("TrainDate") or default_date)
            t_code = str(t_info.get("TrainNo") or idx)
            type_name = _tdx_station_name(t_info.get("TrainTypeName"), "")[0]
            service_label = f"TRA {t_code}"
            cabin_label = type_name or cabin_class
        else:
            t_info = item.get("DailyTrainInfo") if isinstance(item.get("DailyTrainInfo"), dict) else {}
            orig_stop = item.get("OriginStopTime") if isinstance(item.get("OriginStopTime"), dict) else {}
            dest_stop = item.get("DestinationStopTime") if isinstance(item.get("DestinationStopTime"), dict) else {}
            t_date = str(item.get("TrainDate") or default_date)
            t_code = str(t_info.get("TrainNo") or idx)
            service_label = f"THSR {t_code}"
            cabin_label = cabin_class

        o_zh, o_en = _tdx_station_name(orig_stop.get("StationName"), str(orig_stop.get("StationID") or "origin"))
        d_zh, d_en = _tdx_station_name(dest_stop.get("StationName"), str(dest_stop.get("StationID") or "destination"))
        dep_hhmm = str(orig_stop.get("DepartureTime") or orig_stop.get("ArrivalTime") or "").strip()
        arr_hhmm = str(dest_stop.get("ArrivalTime") or dest_stop.get("DepartureTime") or "").strip()
        if not dep_hhmm or not arr_hhmm:
            continue

        depart_at, arrive_at, duration_min = _tdx_iso_pair(t_date, dep_hhmm, arr_hhmm)
        origin_hub = build_place(
            local_name=o_en,
            name_zh=origin_name_zh or o_zh,
            jurisdiction="TW",
            tz_name="Asia/Taipei",
            code=str(orig_stop.get("StationID")) if orig_stop.get("StationID") not in (None, "") else None,
        )
        destination_hub = build_place(
            local_name=d_en,
            name_zh=destination_name_zh or d_zh,
            jurisdiction="TW",
            tz_name="Asia/Taipei",
            code=str(dest_stop.get("StationID")) if dest_stop.get("StationID") not in (None, "") else None,
        )
        tkt: dict[str, Any] = {
            "id": f"ticket-tdx-{resolved_system}-{slug(t_code)}-{idx}",
            "transport_type": "rail",
            "provider": PROVIDER_REGISTRY["tdx_taiwan"]["display_name"],
            "provider_id": "tdx_taiwan",
            "carrier": carrier_name,
            "service_no": service_label,
            "origin_hub": origin_hub,
            "destination_hub": destination_hub,
            "depart_at": depart_at,
            "arrive_at": arrive_at,
            "duration_min": duration_min,
            "transfers": 0,
            "fare_status": "exact" if fare_money is not None else "unavailable_schedule_only",
            "fare": fare_money,
            "taxes_included": True,
            "taxes_and_fees": None,
            "cabin_or_class": cabin_label,
            "booking_url": resolved_booking_url,
            "source_id": source_id,
        }
        if fare_source_id:
            tkt["fare_source_id"] = fare_source_id
        tickets.append(tkt)

    if not tickets:
        raise OverseasTransitError("Taiwan TDX response yielded no valid train tickets")

    return {
        "schema_version": SCHEMA_VERSION,
        "provider_id": "tdx_taiwan",
        "provider": PROVIDER_REGISTRY["tdx_taiwan"]["display_name"],
        "travel_region": TRAVEL_REGION_OVERSEAS,
        "retrieved_at": retrieved_at,
        "query": {"system": resolved_system, "date": default_date, "cabin_class": cabin_class},
        "tickets": tickets,
        "sources": sources,
        "warnings": warnings,
    }


def _google_waypoint(raw: str) -> dict[str, Any]:
    text = str(raw or "").strip()
    coord_match = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*", text)
    if coord_match:
        return {
            "location": {
                "latLng": {
                    "latitude": float(coord_match.group(1)),
                    "longitude": float(coord_match.group(2)),
                }
            }
        }
    return {"address": text}


def _parse_google_duration_min(raw: Any) -> int | None:
    text = str(raw or "").strip()
    match = re.fullmatch(r"(\d+(?:\.\d+)?)s", text)
    if not match:
        return None
    return int(round(float(match.group(1)) / 60.0))


def _parse_google_money(money_obj: Any) -> dict[str, str] | None:
    if not isinstance(money_obj, dict):
        return None
    raw_cur = money_obj.get("currencyCode")
    if not raw_cur:
        return None
    currency = validate_currency(raw_cur)
    units_raw = money_obj.get("units")
    nanos_raw = money_obj.get("nanos")
    if units_raw in (None, "") and nanos_raw in (None, ""):
        return None
    units_dec = parse_decimal(units_raw if units_raw not in (None, "") else "0", "transitFare.units")
    nanos_dec = parse_decimal(nanos_raw if nanos_raw not in (None, "") else "0", "transitFare.nanos")
    total = units_dec + (nanos_dec / Decimal("1000000000"))
    if total < 0:
        return None
    return {"amount": format_money_amount(total, currency), "currency": currency}


_GOOGLE_RAIL_VEHICLE_TYPES = frozenset(
    {"HIGH_SPEED_TRAIN", "HEAVY_RAIL", "RAIL", "LONG_DISTANCE_TRAIN", "COMMUTER_TRAIN"}
)


def _classify_google_transit_type(transit_steps: list[dict[str, Any]]) -> str:
    vehicle_types = {
        str((((step.get("transitDetails") or {}).get("transitLine") or {}).get("vehicle") or {}).get("type") or "")
        .strip()
        .upper()
        for step in transit_steps
    }
    vehicle_types.discard("")
    if vehicle_types & _GOOGLE_RAIL_VEHICLE_TYPES:
        return "rail"
    if vehicle_types == {"FERRY"}:
        return "ferry"
    if vehicle_types <= {"BUS", "INTERCITY_BUS", "TROLLEYBUS"} and vehicle_types:
        return "coach"
    return "public_transit"


def normalize_google_transit(
    data: Any,
    *,
    retrieved_at: str,
    origin_name_zh: str | None = None,
    destination_name_zh: str | None = None,
    origin_jurisdiction: str | None = None,
    destination_jurisdiction: str | None = None,
    origin_tz: str | None = None,
    destination_tz: str | None = None,
    booking_url: str | None = None,
    source_url: str | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise OverseasTransitError("Google Routes TRANSIT response must be a JSON object")
    if isinstance(data.get("error"), dict):
        msg = data["error"].get("message") or "Google Routes API error"
        raise OverseasTransitError(f"Google Routes API error: {msg}")
    routes = data.get("routes")
    if not isinstance(routes, list) or not routes:
        raise OverseasTransitError("Google Routes TRANSIT response contains no routes")

    o_tz = origin_tz or _default_tz_for_jurisdiction(origin_jurisdiction)
    d_tz = destination_tz or _default_tz_for_jurisdiction(destination_jurisdiction)
    resolved_url = (source_url or GOOGLE_ROUTES_URL).split("?", 1)[0]

    tickets: list[dict[str, Any]] = []
    first_from_label = "origin"
    first_to_label = "destination"
    source_id = "src-overseas-transit-google-maps"

    for idx, route in enumerate(routes[: max(1, limit)], start=1):
        if not isinstance(route, dict):
            continue
        legs = [leg for leg in (route.get("legs") or []) if isinstance(leg, dict)]
        steps = [
            step
            for leg in legs
            for step in (leg.get("steps") or [])
            if isinstance(step, dict)
        ]
        transit_steps = [
            step
            for step in steps
            if str(step.get("travelMode") or "").upper() == "TRANSIT"
            and isinstance(step.get("transitDetails"), dict)
        ]
        if not transit_steps:
            continue

        first_td = transit_steps[0]["transitDetails"]
        last_td = transit_steps[-1]["transitDetails"]
        first_stops = first_td.get("stopDetails") if isinstance(first_td.get("stopDetails"), dict) else {}
        last_stops = last_td.get("stopDetails") if isinstance(last_td.get("stopDetails"), dict) else {}
        dep_stop = first_stops.get("departureStop") if isinstance(first_stops.get("departureStop"), dict) else {}
        arr_stop = last_stops.get("arrivalStop") if isinstance(last_stops.get("arrivalStop"), dict) else {}
        dep_ll = ((dep_stop.get("location") or {}).get("latLng") or {}) if isinstance(dep_stop.get("location"), dict) else {}
        arr_ll = ((arr_stop.get("location") or {}).get("latLng") or {}) if isinstance(arr_stop.get("location"), dict) else {}

        from_local = str(dep_stop.get("name") or "Origin")
        to_local = str(arr_stop.get("name") or "Destination")
        if idx == 1:
            first_from_label = from_local
            first_to_label = to_local
            source_id = f"src-overseas-transit-google-{slug(from_local, limit=20)}-{slug(to_local, limit=20)}"

        origin_hub = build_place(
            local_name=from_local,
            name_zh=origin_name_zh,
            jurisdiction=origin_jurisdiction,
            tz_name=o_tz,
            lat=to_float(dep_ll.get("latitude")),
            lon=to_float(dep_ll.get("longitude")),
        )
        destination_hub = build_place(
            local_name=to_local,
            name_zh=destination_name_zh,
            jurisdiction=destination_jurisdiction,
            tz_name=d_tz,
            lat=to_float(arr_ll.get("latitude")),
            lon=to_float(arr_ll.get("longitude")),
        )

        dep_raw = first_stops.get("departureTime")
        arr_raw = last_stops.get("arrivalTime")
        depart_at = format_iso_in_tz(dep_raw, o_tz) if dep_raw else None
        arrive_at = format_iso_in_tz(arr_raw, d_tz) if arr_raw else None
        duration_min = _parse_google_duration_min(route.get("duration"))
        if duration_min is None and depart_at and arrive_at:
            duration_min = utc_minutes_between(parse_iso_to_utc(depart_at), parse_iso_to_utc(arrive_at))

        services: list[str] = []
        carriers: list[str] = []
        agency_url: str | None = None
        segments: list[dict[str, Any]] = []
        for step in transit_steps:
            td = step["transitDetails"]
            sd = td.get("stopDetails") if isinstance(td.get("stopDetails"), dict) else {}
            line_obj = td.get("transitLine") if isinstance(td.get("transitLine"), dict) else {}
            svc = str(line_obj.get("nameShort") or line_obj.get("name") or "").strip()
            if svc and svc not in services:
                services.append(svc)
            agencies = [a for a in (line_obj.get("agencies") or []) if isinstance(a, dict)]
            ag_name = str(agencies[0].get("name") or "").strip() if agencies else ""
            if ag_name and ag_name not in carriers:
                carriers.append(ag_name)
            if not agency_url and agencies and agencies[0].get("uri"):
                agency_url = str(agencies[0]["uri"]).strip()
            segments.append(
                {
                    "mode": str(((line_obj.get("vehicle") or {}).get("type") or "transit")).lower(),
                    "carrier": ag_name or None,
                    "service_no": svc or None,
                    "from_name": str((sd.get("departureStop") or {}).get("name") or ""),
                    "to_name": str((sd.get("arrivalStop") or {}).get("name") or ""),
                    "depart_at": format_iso_in_tz(sd["departureTime"], o_tz) if sd.get("departureTime") else None,
                    "arrive_at": format_iso_in_tz(sd["arrivalTime"], d_tz) if sd.get("arrivalTime") else None,
                }
            )

        advisory = route.get("travelAdvisory") if isinstance(route.get("travelAdvisory"), dict) else {}
        fare_money = _parse_google_money(advisory.get("transitFare"))
        carrier_str = " / ".join(carriers) if carriers else "Google Transit Carrier"
        service_no = " / ".join(services) if services else f"TRANSIT-{idx}"
        resolved_booking_url = infer_official_booking_url(
            explicit_url=booking_url,
            agency_url=agency_url,
            carrier=carrier_str,
            jurisdiction=origin_jurisdiction or destination_jurisdiction,
        )

        ticket: dict[str, Any] = {
            "id": f"ticket-google-transit-{slug(from_local, limit=18)}-{slug(to_local, limit=18)}-{idx}",
            "transport_type": _classify_google_transit_type(transit_steps),
            "provider": PROVIDER_REGISTRY["google_maps"]["display_name"],
            "provider_id": "google_maps",
            "carrier": carrier_str,
            "service_no": service_no,
            "origin_hub": origin_hub,
            "destination_hub": destination_hub,
            "depart_at": depart_at,
            "arrive_at": arrive_at,
            "duration_min": duration_min,
            "transfers": max(0, len(transit_steps) - 1),
            "fare_status": "exact" if fare_money is not None else "unavailable_schedule_only",
            "fare": fare_money,
            "taxes_included": True,
            "taxes_and_fees": None,
            "booking_url": resolved_booking_url,
            "source_id": source_id,
            "segments": segments,
        }
        if fare_money is None:
            ticket["fare_note"] = "Google Routes API 未返回 transitFare（动态铁路常见），请以承运商官网核价为准。"
        tickets.append(ticket)

    if not tickets:
        raise OverseasTransitError("Google Routes TRANSIT response yielded no transit steps")

    for tkt in tickets:
        tkt["source_id"] = source_id

    exact_count = sum(1 for tkt in tickets if tkt["fare_status"] == "exact")
    details_note = (
        f"返回 {len(tickets)} 条公共交通方案（含 {exact_count} 条完整 transitFare）"
        if exact_count
        else f"返回 {len(tickets)} 条公共交通时刻方案（未返回 transitFare，需官网核价）"
    )
    source = build_source_entry(
        source_id=source_id,
        provider_id="google_maps",
        label=f"Google Routes TRANSIT：{first_from_label} → {first_to_label}",
        retrieved_at=retrieved_at,
        url=resolved_url,
        details=details_note,
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "provider_id": "google_maps",
        "provider": PROVIDER_REGISTRY["google_maps"]["display_name"],
        "travel_region": TRAVEL_REGION_OVERSEAS,
        "retrieved_at": retrieved_at,
        "query": {"origin": first_from_label, "destination": first_to_label},
        "tickets": tickets,
        "sources": [source],
        "warnings": [],
    }


def build_transitous_url(
    *,
    origin: str,
    destination: str,
    departure_time: str | None = None,
    base_url: str | None = None,
    limit: int = 5,
) -> str:
    endpoint = guard_url_not_blacklisted(base_url, label="--base-url") or TRANSITOUS_PLAN_URL
    params: dict[str, Any] = {
        "fromPlace": origin,
        "toPlace": destination,
        "numItineraries": max(1, limit),
    }
    if departure_time:
        params["time"] = departure_time
    return f"{endpoint}?{urllib.parse.urlencode(params)}"


def _classify_transitous_transport_type(transit_legs: list[dict[str, Any]]) -> str:
    modes = {str(leg.get("mode") or "").strip().upper() for leg in transit_legs}
    rail_modes = {"RAIL", "REGIONAL_RAIL", "HIGHSPEED_RAIL", "LONG_DISTANCE", "SUBWAY", "METRO", "TRAM", "SUBURBAN"}
    if modes & rail_modes:
        return "rail"
    if modes == {"FERRY"}:
        return "ferry"
    if modes <= {"BUS", "COACH"}:
        return "coach"
    return "public_transit"


def normalize_transitous(
    data: Any,
    *,
    retrieved_at: str,
    origin_name_zh: str | None = None,
    destination_name_zh: str | None = None,
    origin_jurisdiction: str | None = None,
    destination_jurisdiction: str | None = None,
    origin_tz: str | None = None,
    destination_tz: str | None = None,
    booking_url: str | None = None,
    source_url: str | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise OverseasTransitError("Transitous response must be a JSON object")
    itineraries = data.get("itineraries")
    if not isinstance(itineraries, list) or not itineraries:
        raise OverseasTransitError("Transitous response contains no itineraries")

    req_params = data.get("requestParameters") if isinstance(data.get("requestParameters"), dict) else {}
    resolved_url = source_url or TRANSITOUS_PLAN_URL
    first_leg = ((itineraries[0].get("legs") or [{}])[0]) if isinstance(itineraries[0], dict) else {}
    last_leg = ((itineraries[0].get("legs") or [{}])[-1]) if isinstance(itineraries[0], dict) else {}
    first_from_name = str(((first_leg.get("from") or {}).get("name")) or req_params.get("fromPlace") or "origin")
    last_to_name = str(((last_leg.get("to") or {}).get("name")) or req_params.get("toPlace") or "destination")
    source_id = f"src-overseas-transit-transitous-{slug(first_from_name, limit=24)}-{slug(last_to_name, limit=24)}"

    tickets: list[dict[str, Any]] = []
    for idx, itin in enumerate(itineraries[: max(1, limit)], start=1):
        if not isinstance(itin, dict):
            continue
        legs = [leg for leg in (itin.get("legs") or []) if isinstance(leg, dict)]
        if not legs:
            continue
        transit_legs = [leg for leg in legs if str(leg.get("mode") or "").upper() != "WALK"]
        active_legs = transit_legs or legs

        from_node = active_legs[0].get("from") if isinstance(active_legs[0].get("from"), dict) else {}
        to_node = active_legs[-1].get("to") if isinstance(active_legs[-1].get("to"), dict) else {}

        o_jur = origin_jurisdiction or _infer_jurisdiction_from_stop_id(from_node.get("stopId"))
        d_jur = destination_jurisdiction or _infer_jurisdiction_from_stop_id(to_node.get("stopId"))
        o_tz = origin_tz or _default_tz_for_jurisdiction(o_jur)
        d_tz = destination_tz or _default_tz_for_jurisdiction(d_jur)

        origin_hub = build_place(
            local_name=str(from_node.get("name") or first_from_name),
            name_zh=origin_name_zh,
            jurisdiction=o_jur,
            tz_name=o_tz,
            lat=to_float(from_node.get("lat")),
            lon=to_float(from_node.get("lon")),
        )
        destination_hub = build_place(
            local_name=str(to_node.get("name") or last_to_name),
            name_zh=destination_name_zh,
            jurisdiction=d_jur,
            tz_name=d_tz,
            lat=to_float(to_node.get("lat")),
            lon=to_float(to_node.get("lon")),
        )

        dep_raw = from_node.get("departure") or from_node.get("scheduledDeparture") or itin.get("startTime")
        arr_raw = to_node.get("arrival") or to_node.get("scheduledArrival") or itin.get("endTime")
        depart_at = format_iso_in_tz(dep_raw, o_tz)
        arrive_at = format_iso_in_tz(arr_raw, d_tz)

        raw_dur_sec = to_float(itin.get("duration"))
        if raw_dur_sec is not None and raw_dur_sec > 0:
            duration_min = int(round(raw_dur_sec / 60.0))
        else:
            duration_min = utc_minutes_between(parse_iso_to_utc(depart_at), parse_iso_to_utc(arrive_at))

        services: list[str] = []
        carriers: list[str] = []
        agency_url: str | None = None
        segments: list[dict[str, Any]] = []
        for leg in active_legs:
            svc = str(leg.get("routeShortName") or leg.get("routeLongName") or leg.get("mode") or "").strip()
            if svc and svc not in services:
                services.append(svc)
            ag = str(leg.get("agencyName") or "").strip()
            if ag and ag not in carriers:
                carriers.append(ag)
            if not agency_url and leg.get("agencyUrl"):
                agency_url = str(leg["agencyUrl"]).strip()
            lf = leg.get("from") if isinstance(leg.get("from"), dict) else {}
            lt = leg.get("to") if isinstance(leg.get("to"), dict) else {}
            seg_dep = lf.get("departure") or lf.get("scheduledDeparture")
            seg_arr = lt.get("arrival") or lt.get("scheduledArrival")
            segments.append(
                {
                    "mode": str(leg.get("mode") or "").lower(),
                    "carrier": ag or None,
                    "service_no": svc or None,
                    "from_name": str(lf.get("name") or ""),
                    "to_name": str(lt.get("name") or ""),
                    "depart_at": format_iso_in_tz(seg_dep, o_tz) if seg_dep else None,
                    "arrive_at": format_iso_in_tz(seg_arr, d_tz) if seg_arr else None,
                    "platform": str(lf.get("track")) if lf.get("track") not in (None, "") else None,
                }
            )

        carrier_str = " / ".join(carriers) if carriers else "Transitous GTFS Carrier"
        service_no = " / ".join(services) if services else f"ITIN-{idx}"
        resolved_booking_url = infer_official_booking_url(
            explicit_url=booking_url,
            agency_url=agency_url,
            carrier=carrier_str,
            jurisdiction=o_jur or d_jur,
        )
        transfers = int(itin["transfers"]) if itin.get("transfers") not in (None, "") else max(0, len(transit_legs) - 1)
        ticket_id = f"ticket-transitous-{slug(first_from_name, limit=18)}-{slug(last_to_name, limit=18)}-{idx}"

        tickets.append(
            {
                "id": ticket_id,
                "transport_type": _classify_transitous_transport_type(active_legs),
                "provider": PROVIDER_REGISTRY["transitous"]["display_name"],
                "provider_id": "transitous",
                "carrier": carrier_str,
                "service_no": service_no,
                "origin_hub": origin_hub,
                "destination_hub": destination_hub,
                "depart_at": depart_at,
                "arrive_at": arrive_at,
                "duration_min": duration_min,
                "transfers": transfers,
                "fare_status": "unavailable_schedule_only",
                "fare": None,
                "taxes_included": True,
                "taxes_and_fees": None,
                "booking_url": resolved_booking_url,
                "fare_note": "Transitous/MOTIS 仅提供公开 GTFS 时刻表，无实时票价，请以承运商官网核价为准。",
                "source_id": source_id,
                "segments": segments,
            }
        )

    if not tickets:
        raise OverseasTransitError("Transitous response yielded no valid ticket itineraries")

    source = build_source_entry(
        source_id=source_id,
        provider_id="transitous",
        label=f"Transitous/MOTIS 境外铁路时刻：{first_from_name} → {last_to_name}",
        retrieved_at=retrieved_at,
        url=resolved_url,
        details=f"返回 {len(tickets)} 条时刻方案（仅时刻表无实时票价，需官网核价）",
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "provider_id": "transitous",
        "provider": PROVIDER_REGISTRY["transitous"]["display_name"],
        "travel_region": TRAVEL_REGION_OVERSEAS,
        "retrieved_at": retrieved_at,
        "query": {
            "origin": req_params.get("fromPlace") or first_from_name,
            "destination": req_params.get("toPlace") or last_to_name,
        },
        "tickets": tickets,
        "sources": [source],
        "warnings": [],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", required=True, help="overseas transit provider ID or alias")
    parser.add_argument("--input", help="offline raw upstream JSON response file")
    parser.add_argument("--fare-input", help="optional offline fare file (HK MTR CSV or TDX fare JSON)")
    parser.add_argument("--origin", help="origin station/place name, station code, or lat,lon")
    parser.add_argument("--destination", help="destination station/place name, station code, or lat,lon")
    parser.add_argument("--origin-name-zh", help="Chinese display name override for origin Place")
    parser.add_argument("--destination-name-zh", help="Chinese display name override for destination Place")
    parser.add_argument("--origin-jurisdiction", help="ISO-3166-1 alpha-2 jurisdiction override for origin Place")
    parser.add_argument("--destination-jurisdiction", help="ISO-3166-1 alpha-2 jurisdiction override for destination Place")
    parser.add_argument("--origin-tz", help="IANA timezone override for origin Place")
    parser.add_argument("--destination-tz", help="IANA timezone override for destination Place")
    parser.add_argument("--date", help="target travel date YYYY-MM-DD")
    parser.add_argument("--time", help="target departure time HH:MM")
    parser.add_argument("--departure-time", help="ISO-8601 departure timestamp for live query")
    parser.add_argument("--line", help="HK MTR line code (e.g. AEL, ISL, TWL, EAL)")
    parser.add_argument("--direction", choices=["UP", "DOWN"], help="HK MTR train direction filter")
    parser.add_argument(
        "--fare-type",
        choices=["octopus", "single"],
        default="octopus",
        help="HK MTR official fare column selector (default: octopus)",
    )
    parser.add_argument("--duration-min", type=int, help="explicit journey duration in minutes (e.g. HK MTR)")
    parser.add_argument(
        "--tdx-system",
        choices=["thsr", "tra"],
        default="thsr",
        help="Taiwan TDX rail system selector (default: thsr)",
    )
    parser.add_argument(
        "--cabin-class",
        choices=["standard", "business"],
        default="standard",
        help="Taiwan TDX cabin class selector (default: standard)",
    )
    parser.add_argument("--token-url", help="optional OAuth2 token URL override for TDX live mode")
    parser.add_argument("--token-cache-dir", help="optional directory for caching TDX OAuth2 token")
    parser.add_argument("--no-cache", action="store_true", help="disable local OAuth2 token caching")
    parser.add_argument("--reference-fare-min", help="optional official reference fare lower bound")
    parser.add_argument("--reference-fare-max", help="optional official reference fare upper bound")
    parser.add_argument("--reference-currency", help="ISO-4217 currency code for --reference-fare-min/max")
    parser.add_argument("--booking-url", help="explicit official carrier booking/pricing portal URL")
    parser.add_argument("--base-url", help="optional endpoint base URL override")
    parser.add_argument("--fare-url", help="optional fare endpoint URL override")
    parser.add_argument("--limit", type=int, default=5, help="maximum tickets to output (default: 5)")
    parser.add_argument("--timeout", type=float, default=12.0, help="HTTP timeout in seconds (default: 12.0)")
    parser.add_argument("--retrieved-at", help="override ISO-8601 retrieval timestamp")
    parser.add_argument("--output", "-o", help="write JSON output to path instead of stdout")
    parser.add_argument("--pretty", action="store_true", help="pretty-print JSON output")
    return parser


def _resolve_departure_time(args: argparse.Namespace) -> str | None:
    if args.departure_time:
        return str(args.departure_time).strip()
    raw_date = str(args.date or "").strip()
    raw_time = str(args.time or "").strip()
    if not raw_date:
        if raw_time:
            raise OverseasTransitError("--time requires --date (or specify --departure-time)")
        return None
    try:
        d = date.fromisoformat(raw_date)
    except ValueError as exc:
        raise OverseasTransitError(f"invalid --date {raw_date!r}; expected YYYY-MM-DD") from exc
    if raw_time:
        parts = raw_time.split(":")
        if len(parts) not in (2, 3) or not all(p.isdigit() for p in parts):
            raise OverseasTransitError(f"invalid --time {raw_time!r}; expected HH:MM or HH:MM:SS")
        hh, mm = int(parts[0]), int(parts[1])
        ss = int(parts[2]) if len(parts) == 3 else 0
        if not (0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59):
            raise OverseasTransitError(f"invalid --time {raw_time!r}; out of range")
    else:
        hh, mm, ss = 8, 0, 0

    tz_name = args.origin_tz or (
        _default_tz_for_jurisdiction(args.origin_jurisdiction) if args.origin_jurisdiction else None
    )
    if tz_name:
        tzinfo = ZoneInfo(validate_timezone(tz_name))
        return datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=tzinfo).isoformat()
    return datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _handle_transitous(args: argparse.Namespace, retrieved_at: str) -> dict[str, Any]:
    if args.input:
        raw_data = load_json_file(args.input)
        src_url = args.base_url or TRANSITOUS_PLAN_URL
    else:
        if not args.origin or not args.destination:
            raise OverseasTransitError("live Transitous query requires --origin and --destination (lat,lon)")
        src_url = build_transitous_url(
            origin=args.origin,
            destination=args.destination,
            departure_time=_resolve_departure_time(args),
            base_url=args.base_url,
            limit=args.limit,
        )
        raw_data = fetch_json(src_url, timeout=args.timeout)
    return normalize_transitous(
        raw_data,
        retrieved_at=retrieved_at,
        origin_name_zh=args.origin_name_zh,
        destination_name_zh=args.destination_name_zh,
        origin_jurisdiction=args.origin_jurisdiction,
        destination_jurisdiction=args.destination_jurisdiction,
        origin_tz=args.origin_tz,
        destination_tz=args.destination_tz,
        booking_url=args.booking_url,
        source_url=src_url,
        limit=args.limit,
    )


def _handle_hk_mtr(args: argparse.Namespace, retrieved_at: str) -> dict[str, Any]:
    if args.input:
        raw_data = load_json_file(args.input)
        sched_url = args.base_url
    else:
        if not args.line or not args.origin:
            raise OverseasTransitError("live HK MTR query requires --line and --origin station code")
        sched_url = build_hk_mtr_schedule_url(args.line, args.origin, base_url=args.base_url)
        raw_data = fetch_json(sched_url, timeout=args.timeout)

    fare_csv_text: str | None = None
    resolved_fare_url = args.fare_url
    if args.fare_input:
        fare_csv_text = load_text_file(args.fare_input)
    elif not args.input and args.destination:
        line_code = str(args.line or "").strip().upper()
        resolved_fare_url = resolved_fare_url or (
            HK_MTR_AEL_FARES_URL if line_code == "AEL" else HK_MTR_LINES_FARES_URL
        )
        fare_csv_text = fetch_text(resolved_fare_url, timeout=args.timeout)

    return normalize_hk_mtr(
        raw_data,
        retrieved_at=retrieved_at,
        line=args.line,
        origin=args.origin,
        destination=args.destination,
        direction=args.direction,
        fare_type=args.fare_type,
        fare_csv_text=fare_csv_text,
        duration_min=args.duration_min,
        origin_name_zh=args.origin_name_zh,
        destination_name_zh=args.destination_name_zh,
        booking_url=args.booking_url,
        schedule_url=sched_url,
        fare_url=resolved_fare_url,
        limit=args.limit,
    )


def _handle_swiss(args: argparse.Namespace, retrieved_at: str) -> dict[str, Any]:
    if args.input:
        raw_data = load_json_file(args.input)
        src_url = args.base_url or SWISS_CONNECTIONS_URL
    else:
        if not args.origin or not args.destination:
            raise OverseasTransitError("live Swiss transport.opendata.ch query requires --origin and --destination")
        src_url = build_swiss_url(
            origin=args.origin,
            destination=args.destination,
            travel_date=args.date,
            travel_time=args.time,
            base_url=args.base_url,
            limit=args.limit,
        )
        raw_data = fetch_json(src_url, timeout=args.timeout)
    return normalize_swiss_opendata(
        raw_data,
        retrieved_at=retrieved_at,
        origin_name_zh=args.origin_name_zh,
        destination_name_zh=args.destination_name_zh,
        origin_jurisdiction=args.origin_jurisdiction,
        destination_jurisdiction=args.destination_jurisdiction,
        origin_tz=args.origin_tz,
        destination_tz=args.destination_tz,
        booking_url=args.booking_url,
        source_url=src_url,
        limit=args.limit,
    )


def _handle_tdx(args: argparse.Namespace, retrieved_at: str) -> dict[str, Any]:
    if args.input:
        raw_data = load_json_file(args.input)
        fare_data = load_json_file(args.fare_input) if args.fare_input else None
        src_url = args.base_url or TDX_API_BASE_URL
        resolved_fare_url = args.fare_url
    else:
        token = obtain_tdx_access_token(
            token_url=args.token_url,
            cache_dir=args.token_cache_dir,
            no_cache=args.no_cache,
            timeout=args.timeout,
        )
        if not args.origin or not args.destination:
            raise OverseasTransitError("live Taiwan TDX query requires --origin and --destination station IDs")
        travel_date = args.date or retrieved_at[:10]
        src_url, resolved_fare_url = build_tdx_urls(
            system=args.tdx_system,
            origin=args.origin,
            destination=args.destination,
            travel_date=travel_date,
            base_url=args.base_url,
            fare_url=args.fare_url,
        )
        auth_headers = {"Authorization": f"Bearer {token}"}
        raw_data = fetch_json(src_url, timeout=args.timeout, headers=auth_headers)
        fare_data = fetch_json(resolved_fare_url, timeout=args.timeout, headers=auth_headers)

    return normalize_tdx(
        raw_data,
        retrieved_at=retrieved_at,
        system=args.tdx_system,
        fare_data=fare_data,
        cabin_class=args.cabin_class,
        travel_date=args.date,
        origin_name_zh=args.origin_name_zh,
        destination_name_zh=args.destination_name_zh,
        booking_url=args.booking_url,
        source_url=src_url,
        fare_url=resolved_fare_url,
        limit=args.limit,
    )


def _handle_google_transit(args: argparse.Namespace, retrieved_at: str) -> dict[str, Any]:
    endpoint = guard_url_not_blacklisted(args.base_url, label="--base-url") or GOOGLE_ROUTES_URL
    if args.input:
        raw_data = load_json_file(args.input)
    else:
        api_key = str(os.environ.get("GOOGLE_MAPS_API_KEY") or "").strip()
        if not api_key:
            raise OverseasTransitError(
                "Google Routes TRANSIT live mode requires GOOGLE_MAPS_API_KEY environment variable. "
                "Use --input for offline parsing, or choose keyless alternatives "
                "(transitous, hk_mtr, swiss_opendata_transport)."
            )
        if not args.origin or not args.destination:
            raise OverseasTransitError("live Google Routes TRANSIT query requires --origin and --destination")
        payload: dict[str, Any] = {
            "origin": _google_waypoint(args.origin),
            "destination": _google_waypoint(args.destination),
            "travelMode": "TRANSIT",
            "computeAlternativeRoutes": args.limit > 1,
        }
        departure_time = _resolve_departure_time(args)
        if departure_time:
            payload["departureTime"] = departure_time
        raw_data = fetch_json(
            endpoint,
            timeout=args.timeout,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": api_key,
                "X-Goog-FieldMask": GOOGLE_ROUTES_FIELD_MASK,
            },
            body=json.dumps(payload).encode("utf-8"),
        )
    return normalize_google_transit(
        raw_data,
        retrieved_at=retrieved_at,
        origin_name_zh=args.origin_name_zh,
        destination_name_zh=args.destination_name_zh,
        origin_jurisdiction=args.origin_jurisdiction,
        destination_jurisdiction=args.destination_jurisdiction,
        origin_tz=args.origin_tz,
        destination_tz=args.destination_tz,
        booking_url=args.booking_url,
        source_url=endpoint,
        limit=args.limit,
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        provider_id = resolve_transit_provider(args.provider)
        guard_url_not_blacklisted(args.base_url, label="--base-url")
        guard_url_not_blacklisted(args.fare_url, label="--fare-url")
        guard_url_not_blacklisted(args.token_url, label="--token-url")
        guard_url_not_blacklisted(args.booking_url, label="--booking-url")
        retrieved_at = resolve_retrieved_at(args.retrieved_at)
        ref_range = parse_reference_fare_range(
            args.reference_fare_min,
            args.reference_fare_max,
            args.reference_currency,
        )

        handlers = {
            "transitous": _handle_transitous,
            "hk_mtr": _handle_hk_mtr,
            "swiss_opendata_transport": _handle_swiss,
            "tdx_taiwan": _handle_tdx,
            "google_maps": _handle_google_transit,
        }
        handler = handlers.get(provider_id)
        if handler is None:
            raise OverseasTransitError(f"provider {provider_id!r} not yet implemented")
        result = apply_reference_fare_range(handler(args, retrieved_at), ref_range)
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
