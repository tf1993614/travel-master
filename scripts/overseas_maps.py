#!/usr/bin/env python3
"""Card-free overseas maps, routing, POI, and EV charging fallback CLI (ADR-0004, ADR-0005).

Pure Python 3.11+ standard library wrapper for:
- Geoapify (`geoapify`): geocode, routing, and nearby POI search
- OpenRouteService (`openrouteservice` / `ors`): routing with `tollways` detection
- OpenChargeMap (`openchargemap` / `ocm`): overseas EV charging POIs

Emits canonical `trip_bundle.v2` `routes[]`, `energy_pois[]`, `places[]`/`pois[]`,
and registry-verified `sources[]` with mandatory legal attributions.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from provider_registry import (  # noqa: E402
    PROVIDER_REGISTRY,
    check_provider,
    provider_attribution_matches,
    required_attribution,
    resolve_provider,
)
from trip_bundle_v2 import (  # noqa: E402
    RISK_TOLL_ESTIMATE_UNVERIFIED,
    TRAVEL_REGION_OVERSEAS,
    derive_travel_regions,
    travel_region_for_jurisdiction,
    validate_jurisdiction,
    validate_timezone,
)

SUPPORTED_PROVIDERS = ("geoapify", "openrouteservice", "openchargemap")
VALID_MODES = ("route", "geocode", "poi", "ev")

GEOAPIFY_DEFAULT_BASE_URL = "https://api.geoapify.com"
ORS_DEFAULT_BASE_URL = "https://api.openrouteservice.org"
OCM_DEFAULT_BASE_URL = "https://api.openchargemap.io"

GEOAPIFY_MODE_MAP: dict[str, str] = {
    "driving": "drive",
    "rental_car": "drive",
    "walking": "walk",
    "public_transit": "transit",
}
GEOAPIFY_CATEGORY_ALIASES: dict[str, str] = {
    "fuel": "service.vehicle.fuel",
    "gas_station": "service.vehicle.fuel",
    "dining": "catering.restaurant,catering.cafe",
    "restaurant": "catering.restaurant",
    "food": "catering.restaurant,catering.cafe",
    "hotel": "accommodation.hotel",
    "lodging": "accommodation.hotel",
    "attraction": "tourism.sights",
    "tourism": "tourism.sights",
}
ORS_PROFILE_MAP: dict[str, str] = {
    "driving": "driving-car",
    "rental_car": "driving-car",
    "walking": "foot-walking",
    "cycling": "cycling-regular",
}


PROVIDER_ENV_VARS: dict[str, tuple[str, bool]] = {
    "geoapify": ("GEOAPIFY_API_KEY", True),
    "openrouteservice": ("ORS_API_KEY", True),
    "openchargemap": ("OCM_API_KEY", False),
}


class OverseasMapsError(RuntimeError):
    """Raised when overseas maps input, provider governance, or upstream response fails."""


SENSITIVE_QUERY_KEYS = frozenset({"apikey", "api_key", "key", "token", "access_token"})
_SECRET_QUERY_RE = re.compile(r"(?i)(api_?key|key|token|access_token)=([^&\s\"']+)")


def _sanitize_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    kept = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        if k.strip().lower() not in SENSITIVE_QUERY_KEYS
    ]
    clean_query = urllib.parse.urlencode(kept, safe=",:|")
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, clean_query, ""))


def _redact_secrets(text: str, secrets: tuple[str, ...] = ()) -> str:
    cleaned = str(text or "")
    for secret in secrets:
        if not secret:
            continue
        cleaned = cleaned.replace(secret, "[REDACTED]")
        quoted = urllib.parse.quote(secret, safe="")
        if quoted and quoted != secret:
            cleaned = cleaned.replace(quoted, "[REDACTED]")
    cleaned = _SECRET_QUERY_RE.sub(r"\1=[REDACTED]", cleaned)
    return cleaned


def _http_json(
    url: str,
    *,
    provider_id: str,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    timeout: float = 12.0,
    secrets: tuple[str, ...] = (),
) -> Any:
    req_headers: dict[str, str] = {
        "Accept": "application/geo+json, application/json",
        "User-Agent": "travel-master-overseas-maps/2.0",
    }
    if headers:
        req_headers.update(headers)
    data_bytes: bytes | None = None
    if body is not None:
        data_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json; charset=utf-8")

    request = urllib.request.Request(url, data=data_bytes, headers=req_headers, method=method)
    env_var = PROVIDER_ENV_VARS[provider_id][0]
    display = PROVIDER_REGISTRY[provider_id]["display_name"]
    clean_url = _sanitize_url(url)

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload_text = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
        except OSError:
            pass
        safe_body = _redact_secrets(err_body, secrets)
        auth_hint = (
            f" (check environment variable {env_var} or pass --input for offline mode)"
            if exc.code in (401, 403)
            else ""
        )
        raise OverseasMapsError(
            f"{display} HTTP {exc.code} from {clean_url}{auth_hint}: {safe_body or exc.reason}"
        ) from exc
    except urllib.error.URLError as exc:
        safe_reason = _redact_secrets(str(exc.reason or exc), secrets)
        raise OverseasMapsError(f"failed to reach {display} at {clean_url}: {safe_reason}") from exc

    try:
        return json.loads(payload_text)
    except json.JSONDecodeError as exc:
        raise OverseasMapsError(f"{display} returned invalid JSON from {clean_url}: {exc}") from exc


def _read_api_key(provider_id: str) -> str | None:
    env_var, required = PROVIDER_ENV_VARS[provider_id]
    value = os.environ.get(env_var, "").strip()
    if value:
        return value
    if required:
        display = PROVIDER_REGISTRY[provider_id]["display_name"]
        raise OverseasMapsError(
            f"{display} live query requires environment variable {env_var} "
            f"(set {env_var} in your shell environment only, never in repo files; "
            f"or pass --input <raw.json> for offline parsing)"
        )
    return None


def _slug(value: str, fallback: str = "item") -> str:
    text = str(value or "").strip().lower()
    text = "".join(ch if ch.isalnum() else "-" for ch in text)
    text = re.sub(r"-+", "-", text).strip("-")
    return (text or fallback)[:64].strip("-")


def _to_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _has_cjk(text: str | None) -> bool:
    return bool(text) and any("\u4e00" <= ch <= "\u9fff" for ch in str(text))


def _parse_lat_lon(raw: str | None, *, label: str = "coords") -> tuple[float, float] | None:
    if not raw or not str(raw).strip():
        return None
    parts = [p.strip() for p in str(raw).split(",")]
    if len(parts) != 2:
        raise OverseasMapsError(f"invalid {label} {raw!r}; expected 'lat,lon'")
    lat = _to_float(parts[0])
    lon = _to_float(parts[1])
    if lat is None or lon is None or not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
        raise OverseasMapsError(f"out-of-range {label} {raw!r}; expected valid 'lat,lon'")
    return lat, lon


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_km = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return r_km * (2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a))))


def _normalize_connector_name(raw_title: str | None, formal_name: str | None = None) -> str | None:
    combined = f"{raw_title or ''} {formal_name or ''}".strip()
    if not combined:
        return None
    low = combined.lower()
    if "ccs (type 2)" in low or "ccs2" in low or "configuration ff" in low or "combo 2" in low:
        return "CCS2"
    if "ccs (type 1)" in low or "ccs1" in low or "j1772 combo" in low or "combo 1" in low:
        return "CCS1"
    if "nacs" in low or "j3400" in low or "tesla" in low:
        return "NACS"
    if "chademo" in low:
        return "CHAdeMO"
    if "gb/t" in low or "gb-t" in low:
        return "GB/T DC" if "dc" in low else "GB/T AC"
    if "type 2" in low or "62196-2" in low or "mennekes" in low:
        return "Type 2"
    if "type 1" in low or "j1772" in low:
        return "J1772"
    return str(raw_title or formal_name).strip()


def _format_power_kw(value: float | None) -> int | float | None:
    if value is None:
        return None
    rounded = round(float(value), 1)
    return int(rounded) if rounded.is_integer() else rounded


def _expand_geoapify_categories(raw: str | None) -> str:
    if not raw or not raw.strip():
        return "service.vehicle.fuel"
    parts: list[str] = []
    for token in raw.split(","):
        cleaned = token.strip()
        if not cleaned:
            continue
        mapped = GEOAPIFY_CATEGORY_ALIASES.get(cleaned.lower(), cleaned)
        for piece in mapped.split(","):
            if piece and piece not in parts:
                parts.append(piece)
    return ",".join(parts) or "service.vehicle.fuel"


def _now_iso(retrieved_at: str | None) -> str:
    if retrieved_at:
        return str(retrieved_at).strip()
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _load_json_file(path: str) -> Any:
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise OverseasMapsError(f"failed to read input file {path}: {exc}") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise OverseasMapsError(f"{path} did not contain valid JSON: {exc}") from exc


def _resolve_supported_provider(raw_provider: str) -> str:
    resolved = resolve_provider(raw_provider)
    if resolved["status"] == "blacklisted":
        raise OverseasMapsError(
            f"provider {raw_provider!r} is blacklisted ({resolved['provider_id']}): {resolved['reason']}"
        )
    pid = resolved.get("provider_id")
    if resolved["status"] != "allowed" or pid not in SUPPORTED_PROVIDERS:
        raise OverseasMapsError(
            f"unsupported overseas maps provider {raw_provider!r}; expected one of: geoapify, ors, ocm"
        )
    return str(pid)


def _build_verified_source(
    *,
    provider_id: str,
    capability: str,
    source_id: str,
    label: str,
    retrieved_at: str,
    url: str,
    details_body: str,
) -> dict[str, Any]:
    gate = check_provider(provider_id, region=TRAVEL_REGION_OVERSEAS, capability=capability)
    if not gate["allowed"]:
        raise OverseasMapsError(
            f"provider {provider_id!r} failed PROVIDER_REGISTRY check for overseas/{capability}: {gate['reason']}"
        )
    display_name = PROVIDER_REGISTRY[provider_id]["display_name"]
    attribution = required_attribution(provider_id)
    details = f"{details_body}；{attribution}" if attribution else details_body
    if attribution and not provider_attribution_matches(provider_id, attribution):
        raise OverseasMapsError(f"attribution check failed for provider {provider_id!r}")
    source: dict[str, Any] = {
        "id": source_id,
        "provider": display_name,
        "provider_id": provider_id,
        "label": label,
        "retrieved_at": retrieved_at,
        "url": url,
        "details": details,
    }
    if attribution:
        source["attribution"] = attribution
    return source


def _safe_jurisdiction(raw: Any) -> str | None:
    text = str(raw or "").strip().upper()
    if not text:
        return None
    try:
        return validate_jurisdiction(text)
    except ValueError:
        return None


def _safe_timezone(raw: Any) -> str | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return validate_timezone(text)
    except ValueError:
        return None


def _build_place(
    *,
    name_zh: str | None,
    local_name: str | None,
    jurisdiction: str | None,
    timezone: str | None,
    coords: dict[str, float] | None,
    fallback_label: str,
) -> dict[str, Any]:
    place: dict[str, Any] = {}
    clean_zh = str(name_zh or "").strip()
    clean_local = str(local_name or "").strip()
    place["name_zh"] = clean_zh or clean_local or fallback_label
    if clean_local:
        place["local_name"] = clean_local
    if jurisdiction:
        try:
            place["jurisdiction"] = validate_jurisdiction(jurisdiction)
        except ValueError as exc:
            raise OverseasMapsError(str(exc)) from exc
    if timezone:
        try:
            place["timezone"] = validate_timezone(timezone)
        except ValueError as exc:
            raise OverseasMapsError(str(exc)) from exc
    if coords:
        place["coords"] = coords
    return place


def _derive_route_regions(origin: dict[str, Any], destination: dict[str, Any]) -> list[str]:
    places = [p for p in (origin, destination) if p.get("jurisdiction")]
    if not places:
        return [TRAVEL_REGION_OVERSEAS]
    return derive_travel_regions(places)


def _coords_from_lon_lat(pair: Any) -> dict[str, float] | None:
    if not isinstance(pair, (list, tuple)) or len(pair) < 2:
        return None
    lon = _to_float(pair[0])
    lat = _to_float(pair[1])
    if lat is None or lon is None:
        return None
    return {"lat": round(lat, 6), "lon": round(lon, 6)}


def _extract_ors_tollways(extras: dict[str, Any]) -> tuple[bool | None, float | None, float | None]:
    tollways = extras.get("tollways")
    if not isinstance(tollways, dict):
        return None, None, None

    values = tollways.get("values")
    summary = tollways.get("summary")
    has_tolls = False
    saw_data = False
    toll_dist_m = 0.0
    toll_share: float | None = None

    if isinstance(values, list) and values:
        saw_data = True
        for row in values:
            if isinstance(row, (list, tuple)) and len(row) >= 3:
                val = _to_float(row[2])
                if val is not None and int(round(val)) == 1:
                    has_tolls = True

    if isinstance(summary, list) and summary:
        saw_data = True
        for item in summary:
            if not isinstance(item, dict):
                continue
            val = _to_float(item.get("value"))
            dist = _to_float(item.get("distance")) or 0.0
            amount = _to_float(item.get("amount"))
            if val is not None and int(round(val)) == 1:
                if dist > 0 or (amount is not None and amount > 0):
                    has_tolls = True
                toll_dist_m += dist
                if amount is not None:
                    toll_share = round(amount, 2)

    if not saw_data:
        return None, None, None
    toll_dist_km = round(toll_dist_m / 1000.0, 1) if has_tolls else 0.0
    if not has_tolls:
        toll_share = 0.0
    return has_tolls, toll_dist_km, toll_share


def _finalize_non_pricing_route_tolls(
    *,
    provider_display: str,
    route_id: str,
    has_tolls: bool | None,
    toll_distance_km: float | None,
    toll_share_percent: float | None,
) -> tuple[str, dict[str, Any], list[dict[str, Any]], str]:
    warnings: list[dict[str, Any]] = []
    if has_tolls is True:
        toll_status = "missing_estimate"
        note = (
            f"{provider_display} 检出收费路段但不提供精确过路费金额，"
            "须按当地高速官方费率表/通行证核验并在 Trip Bundle 中登记 toll_estimate_unverified 风险。"
        )
        warnings.append(
            {
                "code": RISK_TOLL_ESTIMATE_UNVERIFIED,
                "route_id": route_id,
                "message": note,
            }
        )
        detail_phrase = "含收费路段（未返回精确过路费金额）"
        if toll_distance_km is not None:
            detail_phrase = f"含收费路段约 {toll_distance_km} km（未返回精确过路费金额）"
    elif has_tolls is False:
        toll_status = "confirmed_zero"
        note = f"{provider_display} 路网标注未检出过路费路段（非计费源，如有通行证或拥堵区请以当地官方规则为准）。"
        detail_phrase = "路网未标示高速过路费路段（非计费数据源）"
    else:
        toll_status = "missing_estimate"
        note = (
            f"{provider_display} 响应未包含收费路段元数据且不支持过路费金额计算，"
            "须核验当地过路费并登记 toll_estimate_unverified 风险。"
        )
        warnings.append(
            {
                "code": RISK_TOLL_ESTIMATE_UNVERIFIED,
                "route_id": route_id,
                "message": note,
            }
        )
        detail_phrase = "未包含收费路段元数据（未返回精确过路费金额）"

    toll_details: dict[str, Any] = {
        "detected": has_tolls,
        "pricing_supported": False,
        "toll_distance_km": toll_distance_km,
        "toll_share_percent": toll_share_percent,
        "note": note,
    }
    return toll_status, toll_details, warnings, detail_phrase


def normalize_ors_route(
    data: Any,
    *,
    route_id: str | None = None,
    route_mode: str = "driving",
    origin_meta: dict[str, Any] | None = None,
    dest_meta: dict[str, Any] | None = None,
    retrieved_at: str | None = None,
    source_url: str | None = None,
) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise OverseasMapsError("OpenRouteService route payload must be a JSON object")
    if data.get("error"):
        raise OverseasMapsError(f"OpenRouteService API error: {data['error']}")

    props: dict[str, Any] | None = None
    geom_coords: list[Any] = []
    features = data.get("features")
    if isinstance(features, list) and features and isinstance(features[0], dict):
        props = features[0].get("properties") if isinstance(features[0].get("properties"), dict) else None
        geom = features[0].get("geometry")
        if isinstance(geom, dict) and isinstance(geom.get("coordinates"), list):
            geom_coords = geom["coordinates"]
    elif isinstance(data.get("routes"), list) and data["routes"] and isinstance(data["routes"][0], dict):
        props = data["routes"][0]

    if not props:
        raise OverseasMapsError("OpenRouteService payload missing route features[0].properties or routes[0]")

    summary = props.get("summary") if isinstance(props.get("summary"), dict) else {}
    dist_m = _to_float(summary.get("distance"))
    dur_s = _to_float(summary.get("duration"))
    if dist_m is None or dur_s is None:
        segments = props.get("segments")
        if isinstance(segments, list) and segments:
            dist_m = sum(_to_float(seg.get("distance")) or 0.0 for seg in segments if isinstance(seg, dict))
            dur_s = sum(_to_float(seg.get("duration")) or 0.0 for seg in segments if isinstance(seg, dict))
    if dist_m is None or dist_m <= 0 or dur_s is None:
        raise OverseasMapsError("OpenRouteService route missing valid summary distance/duration")

    query_coords = ((data.get("metadata") or {}).get("query") or {}).get("coordinates") or []
    start_pair = query_coords[0] if len(query_coords) >= 1 else (geom_coords[0] if geom_coords else None)
    end_pair = query_coords[-1] if len(query_coords) >= 2 else (geom_coords[-1] if geom_coords else None)

    o_meta = origin_meta or {}
    d_meta = dest_meta or {}
    origin = _build_place(
        name_zh=o_meta.get("name_zh"),
        local_name=o_meta.get("local_name"),
        jurisdiction=o_meta.get("jurisdiction"),
        timezone=o_meta.get("timezone"),
        coords=o_meta.get("coords") or _coords_from_lon_lat(start_pair),
        fallback_label="Origin",
    )
    destination = _build_place(
        name_zh=d_meta.get("name_zh"),
        local_name=d_meta.get("local_name"),
        jurisdiction=d_meta.get("jurisdiction"),
        timezone=d_meta.get("timezone"),
        coords=d_meta.get("coords") or _coords_from_lon_lat(end_pair),
        fallback_label="Destination",
    )

    distance_km = round(dist_m / 1000.0, 1)
    duration_min = max(1, int(round(dur_s / 60.0))) if dur_s > 0 else 0
    resolved_id = route_id or f"route-ors-{_slug(origin.get('local_name') or origin['name_zh'])}-{_slug(destination.get('local_name') or destination['name_zh'])}"
    extras = props.get("extras") if isinstance(props.get("extras"), dict) else {}
    has_tolls, toll_dist_km, toll_share = _extract_ors_tollways(extras)

    toll_status, toll_details, warnings, detail_phrase = _finalize_non_pricing_route_tolls(
        provider_display="OpenRouteService",
        route_id=resolved_id,
        has_tolls=has_tolls,
        toll_distance_km=toll_dist_km,
        toll_share_percent=toll_share,
    )

    profile = ORS_PROFILE_MAP.get(route_mode, "driving-car")
    base_url = os.environ.get("TRAVEL_MASTER_ORS_BASE_URL", ORS_DEFAULT_BASE_URL).rstrip("/")
    clean_url = source_url or f"{base_url}/v2/directions/{profile}/geojson"
    ts = _now_iso(retrieved_at)
    source_id = f"src-openrouteservice-route-{_slug(resolved_id)}"
    source = _build_verified_source(
        provider_id="openrouteservice",
        capability="maps_routing",
        source_id=source_id,
        label=f"OpenRouteService 路线：{origin['name_zh']} → {destination['name_zh']}",
        retrieved_at=ts,
        url=clean_url,
        details_body=f"{distance_km} km，约 {duration_min} 分钟，{detail_phrase}",
    )

    route_obj: dict[str, Any] = {
        "id": resolved_id,
        "mode": route_mode,
        "origin": origin,
        "destination": destination,
        "travel_regions": _derive_route_regions(origin, destination),
        "distance_km": distance_km,
        "duration_min": duration_min,
        "has_tolls": has_tolls,
        "toll_status": toll_status,
        "toll": None,
        "toll_details": toll_details,
        "source_id": source_id,
    }
    return {
        "provider": PROVIDER_REGISTRY["openrouteservice"]["display_name"],
        "provider_id": "openrouteservice",
        "mode": "route",
        "route": route_obj,
        "routes": [route_obj],
        "source": source,
        "sources": [source],
        "warnings": warnings,
    }


def _extract_geoapify_tolls(
    props: dict[str, Any],
    total_dist_m: float,
) -> tuple[bool | None, float | None, float | None]:
    explicit_toll = props.get("toll")
    details = props.get("details")
    has_route_details = isinstance(details, list) and "route_details" in details

    legs = props.get("legs") if isinstance(props.get("legs"), list) else []
    saw_step_toll = False
    saw_explicit_false = explicit_toll is False
    toll_dist_m = 0.0
    step_count = 0

    for leg in legs:
        if not isinstance(leg, dict):
            continue
        if leg.get("toll") is True:
            saw_step_toll = True
        elif leg.get("toll") is False:
            saw_explicit_false = True
        for step in leg.get("steps") or []:
            if not isinstance(step, dict):
                continue
            step_count += 1
            if step.get("toll") is True:
                saw_step_toll = True
                toll_dist_m += _to_float(step.get("distance")) or 0.0
            elif step.get("toll") is False:
                saw_explicit_false = True

    if explicit_toll is True or saw_step_toll:
        toll_km = round(toll_dist_m / 1000.0, 1) if toll_dist_m > 0 else None
        toll_share = round((toll_dist_m / total_dist_m) * 100.0, 2) if (toll_dist_m > 0 and total_dist_m > 0) else None
        return True, toll_km, toll_share

    if saw_explicit_false or (has_route_details and step_count > 0):
        return False, 0.0, 0.0

    return None, None, None


def normalize_geoapify_route(
    data: Any,
    *,
    route_id: str | None = None,
    route_mode: str = "driving",
    origin_meta: dict[str, Any] | None = None,
    dest_meta: dict[str, Any] | None = None,
    retrieved_at: str | None = None,
    source_url: str | None = None,
) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise OverseasMapsError("Geoapify route payload must be a JSON object")
    if data.get("statusCode") and int(data.get("statusCode", 200)) >= 400:
        raise OverseasMapsError(f"Geoapify API error: {data.get('message') or data.get('error') or data['statusCode']}")

    features = data.get("features")
    if not isinstance(features, list) or not features or not isinstance(features[0], dict):
        raise OverseasMapsError("Geoapify route payload missing features[0]")
    props = features[0].get("properties")
    if not isinstance(props, dict):
        raise OverseasMapsError("Geoapify route payload missing features[0].properties")

    raw_dist = _to_float(props.get("distance"))
    dur_s = _to_float(props.get("time"))
    if raw_dist is None or raw_dist <= 0 or dur_s is None:
        raise OverseasMapsError("Geoapify route missing valid distance/time")

    dist_units = str(props.get("distance_units") or props.get("units") or "meters").strip().lower()
    if dist_units in ("miles", "imperial"):
        dist_m = raw_dist * 1609.344
    elif dist_units in ("kilometers", "km"):
        dist_m = raw_dist * 1000.0
    else:
        dist_m = raw_dist

    waypoints = props.get("waypoints") if isinstance(props.get("waypoints"), list) else []
    start_coords = _coords_from_lon_lat(waypoints[0].get("location")) if waypoints and isinstance(waypoints[0], dict) else None
    end_coords = _coords_from_lon_lat(waypoints[-1].get("location")) if len(waypoints) >= 2 and isinstance(waypoints[-1], dict) else None

    o_meta = origin_meta or {}
    d_meta = dest_meta or {}
    origin = _build_place(
        name_zh=o_meta.get("name_zh"),
        local_name=o_meta.get("local_name"),
        jurisdiction=o_meta.get("jurisdiction"),
        timezone=o_meta.get("timezone"),
        coords=o_meta.get("coords") or start_coords,
        fallback_label="Origin",
    )
    destination = _build_place(
        name_zh=d_meta.get("name_zh"),
        local_name=d_meta.get("local_name"),
        jurisdiction=d_meta.get("jurisdiction"),
        timezone=d_meta.get("timezone"),
        coords=d_meta.get("coords") or end_coords,
        fallback_label="Destination",
    )

    distance_km = round(dist_m / 1000.0, 1)
    duration_min = max(1, int(round(dur_s / 60.0))) if dur_s > 0 else 0
    resolved_id = route_id or f"route-geoapify-{_slug(origin.get('local_name') or origin['name_zh'])}-{_slug(destination.get('local_name') or destination['name_zh'])}"
    has_tolls, toll_dist_km, toll_share = _extract_geoapify_tolls(props, dist_m)

    toll_status, toll_details, warnings, detail_phrase = _finalize_non_pricing_route_tolls(
        provider_display="Geoapify",
        route_id=resolved_id,
        has_tolls=has_tolls,
        toll_distance_km=toll_dist_km,
        toll_share_percent=toll_share,
    )

    base_url = os.environ.get("TRAVEL_MASTER_GEOAPIFY_BASE_URL", GEOAPIFY_DEFAULT_BASE_URL).rstrip("/")
    clean_url = source_url or f"{base_url}/v1/routing?mode={GEOAPIFY_MODE_MAP.get(route_mode, 'drive')}&details=route_details"
    ts = _now_iso(retrieved_at)
    source_id = f"src-geoapify-route-{_slug(resolved_id)}"
    source = _build_verified_source(
        provider_id="geoapify",
        capability="maps_routing",
        source_id=source_id,
        label=f"Geoapify 路线：{origin['name_zh']} → {destination['name_zh']}",
        retrieved_at=ts,
        url=clean_url,
        details_body=f"{distance_km} km，约 {duration_min} 分钟，{detail_phrase}",
    )

    route_obj: dict[str, Any] = {
        "id": resolved_id,
        "mode": route_mode,
        "origin": origin,
        "destination": destination,
        "travel_regions": _derive_route_regions(origin, destination),
        "distance_km": distance_km,
        "duration_min": duration_min,
        "has_tolls": has_tolls,
        "toll_status": toll_status,
        "toll": None,
        "toll_details": toll_details,
        "source_id": source_id,
    }
    return {
        "provider": PROVIDER_REGISTRY["geoapify"]["display_name"],
        "provider_id": "geoapify",
        "mode": "route",
        "route": route_obj,
        "routes": [route_obj],
        "source": source,
        "sources": [source],
        "warnings": warnings,
    }


def _geoapify_feature_list(data: Any, *, label: str) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        raise OverseasMapsError(f"Geoapify {label} payload must be a JSON object")
    if data.get("statusCode") and int(data.get("statusCode", 200)) >= 400:
        raise OverseasMapsError(
            f"Geoapify API error: {data.get('message') or data.get('error') or data['statusCode']}"
        )
    features = data.get("features")
    if isinstance(features, list):
        items: list[dict[str, Any]] = []
        for feat in features:
            if isinstance(feat, dict) and isinstance(feat.get("properties"), dict):
                merged = dict(feat["properties"])
                if merged.get("lat") is None or merged.get("lon") is None:
                    geom = feat.get("geometry")
                    if isinstance(geom, dict) and isinstance(geom.get("coordinates"), list):
                        coords = _coords_from_lon_lat(geom["coordinates"])
                        if coords:
                            merged.setdefault("lat", coords["lat"])
                            merged.setdefault("lon", coords["lon"])
                items.append(merged)
        return items
    results = data.get("results")
    if isinstance(results, list):
        return [item for item in results if isinstance(item, dict)]
    raise OverseasMapsError(f"Geoapify {label} payload missing 'features' or 'results' list")


def _extract_geoapify_bilingual_names(
    props: dict[str, Any],
    *,
    fallback_suffix_zh: str = "",
) -> tuple[str, str | None]:
    raw_tags = ((props.get("datasource") or {}).get("raw") or {}) if isinstance(props.get("datasource"), dict) else {}
    intl = props.get("name_international") if isinstance(props.get("name_international"), dict) else {}

    primary_name = str(props.get("name") or props.get("address_line1") or props.get("city") or props.get("formatted") or "").strip()
    zh_candidates = [
        intl.get("zh"),
        raw_tags.get("name:zh"),
        primary_name if _has_cjk(primary_name) else None,
        props.get("city") if _has_cjk(props.get("city")) else None,
    ]
    name_zh = next((str(val).strip() for val in zh_candidates if val and str(val).strip()), "")

    local_candidates = [
        raw_tags.get("name") if not _has_cjk(raw_tags.get("name")) else None,
        primary_name if not _has_cjk(primary_name) else None,
        intl.get("en"),
        raw_tags.get("name:en"),
        props.get("address_line1") if not _has_cjk(props.get("address_line1")) else None,
        primary_name,
    ]
    local_name = next((str(val).strip() for val in local_candidates if val and str(val).strip()), None)

    if not name_zh:
        base = local_name or primary_name or "Unknown Place"
        name_zh = f"{base}{fallback_suffix_zh}" if fallback_suffix_zh else base
    return name_zh, local_name


def normalize_geoapify_geocode(
    data: Any,
    *,
    query: str | None = None,
    retrieved_at: str | None = None,
    source_url: str | None = None,
) -> dict[str, Any]:
    rows = _geoapify_feature_list(data, label="geocode")
    if not rows:
        raise OverseasMapsError(f"Geoapify geocode returned no results for {query!r}")

    resolved_query = str(query or ((data.get("query") or {}).get("text") if isinstance(data, dict) else "") or "").strip()
    places: list[dict[str, Any]] = []
    for props in rows:
        lat = _to_float(props.get("lat"))
        lon = _to_float(props.get("lon"))
        if lat is None or lon is None:
            continue
        jur = _safe_jurisdiction(props.get("country_code"))
        tz_obj = props.get("timezone")
        tz_raw = tz_obj.get("name") if isinstance(tz_obj, dict) else tz_obj
        tz = _safe_timezone(tz_raw)
        name_zh, local_name = _extract_geoapify_bilingual_names(props)
        place: dict[str, Any] = {
            "name_zh": name_zh,
            "coords": {"lat": round(lat, 6), "lon": round(lon, 6)},
        }
        if local_name:
            place["local_name"] = local_name
        if jur:
            place["jurisdiction"] = jur
            place["travel_region"] = travel_region_for_jurisdiction(jur)
        if tz:
            place["timezone"] = tz
        if props.get("formatted"):
            place["formatted_address"] = str(props["formatted"]).strip()
        if props.get("result_type"):
            place["result_type"] = str(props["result_type"]).strip()
        places.append(place)

    if not places:
        raise OverseasMapsError("Geoapify geocode results contained no valid coordinates")

    top = places[0]
    base_url = os.environ.get("TRAVEL_MASTER_GEOAPIFY_BASE_URL", GEOAPIFY_DEFAULT_BASE_URL).rstrip("/")
    clean_url = source_url or f"{base_url}/v1/geocode/search"
    ts = _now_iso(retrieved_at)
    q_label = resolved_query or top["name_zh"]
    source_id = f"src-geoapify-geocode-{_slug(top.get('local_name') or q_label)}"
    source = _build_verified_source(
        provider_id="geoapify",
        capability="poi",
        source_id=source_id,
        label=f"Geoapify 地理编码：{q_label}",
        retrieved_at=ts,
        url=clean_url,
        details_body=(
            f"匹配 {top['name_zh']}"
            f"（{top.get('local_name') or ''}，{top.get('jurisdiction') or 'overseas'}，"
            f"{top['coords']['lat']}, {top['coords']['lon']}）"
        ),
    )
    return {
        "provider": PROVIDER_REGISTRY["geoapify"]["display_name"],
        "provider_id": "geoapify",
        "mode": "geocode",
        "query": resolved_query or None,
        "place": top,
        "places": places,
        "results": places,
        "source": source,
        "sources": [source],
        "warnings": [],
    }


def _classify_geoapify_poi_category(categories: list[str]) -> str:
    joined = " ".join(str(c).lower() for c in categories)
    if "service.vehicle.fuel" in joined or ".fuel" in joined:
        return "gas_station"
    if "catering" in joined or "restaurant" in joined or "cafe" in joined:
        return "dining"
    if "accommodation" in joined or "hotel" in joined:
        return "hotel"
    if "tourism" in joined or "sight" in joined:
        return "attraction"
    return "poi"


def normalize_geoapify_poi(
    data: Any,
    *,
    categories: str | None = None,
    route_id: str | None = None,
    leg_id: str | None = None,
    km_marker: float | None = None,
    origin_coords: tuple[float, float] | None = None,
    retrieved_at: str | None = None,
    source_url: str | None = None,
) -> dict[str, Any]:
    rows = _geoapify_feature_list(data, label="places")
    base_url = os.environ.get("TRAVEL_MASTER_GEOAPIFY_BASE_URL", GEOAPIFY_DEFAULT_BASE_URL).rstrip("/")
    expanded_cats = _expand_geoapify_categories(categories)
    clean_url = source_url or f"{base_url}/v2/places?categories={expanded_cats}"
    ts = _now_iso(retrieved_at)
    tag = _slug(route_id or categories or "nearby")
    source_id = f"src-geoapify-poi-{tag}"

    pois: list[dict[str, Any]] = []
    energy_pois: list[dict[str, Any]] = []

    for idx, props in enumerate(rows, start=1):
        lat = _to_float(props.get("lat"))
        lon = _to_float(props.get("lon"))
        if lat is None or lon is None:
            continue
        raw_cats = [str(c) for c in (props.get("categories") or []) if c]
        category = _classify_geoapify_poi_category(raw_cats)
        suffix_zh = " 加油站" if category == "gas_station" else ""
        name_zh, local_name = _extract_geoapify_bilingual_names(props, fallback_suffix_zh=suffix_zh)
        jur = _safe_jurisdiction(props.get("country_code"))
        raw_tags = ((props.get("datasource") or {}).get("raw") or {}) if isinstance(props.get("datasource"), dict) else {}
        opening_hours = str(props.get("opening_hours") or raw_tags.get("opening_hours") or "").strip() or None
        brand = str(raw_tags.get("brand") or raw_tags.get("operator") or "").strip() or None
        place_id = str(props.get("place_id") or "").strip()
        poi_id = f"geoapify-{_slug(place_id or local_name or str(idx))}"
        coords = {"lat": round(lat, 6), "lon": round(lon, 6)}
        address = str(props.get("formatted") or props.get("address_line2") or "").strip() or None

        poi_obj: dict[str, Any] = {
            "id": poi_id,
            "name_zh": name_zh,
            "local_name": local_name or name_zh,
            "category": category,
            "categories": raw_cats,
            "coords": coords,
            "source_id": source_id,
        }
        if jur:
            poi_obj["jurisdiction"] = jur
        if address:
            poi_obj["address"] = address
        if _to_float(props.get("distance")) is not None:
            poi_obj["distance_m"] = round(float(props["distance"]), 1)
        if opening_hours:
            poi_obj["opening_hours"] = opening_hours
        pois.append(poi_obj)

        if category == "gas_station":
            energy_item: dict[str, Any] = {
                "id": poi_id,
                "name_zh": name_zh,
                "local_name": local_name or name_zh,
                "kind": "gas_station",
                "coords": coords,
                "source_id": source_id,
            }
            if route_id:
                energy_item["route_id"] = route_id
            if leg_id:
                energy_item["leg_id"] = leg_id
            if km_marker is not None:
                energy_item["km_marker"] = round(float(km_marker), 1)
            elif origin_coords is not None:
                energy_item["km_marker"] = round(_haversine_km(origin_coords[0], origin_coords[1], lat, lon), 1)
            if jur:
                energy_item["jurisdiction"] = jur
            if address:
                energy_item["address"] = address
            if brand:
                energy_item["network"] = brand
            if opening_hours:
                energy_item["availability_note"] = f"营业时间：{opening_hours}"
            energy_pois.append(energy_item)

    source = _build_verified_source(
        provider_id="geoapify",
        capability="poi",
        source_id=source_id,
        label=f"Geoapify 周边 POI 检索（{categories or expanded_cats}）",
        retrieved_at=ts,
        url=clean_url,
        details_body=f"返回 {len(pois)} 处境外 POI（含 {len(energy_pois)} 处加油补能站）",
    )
    return {
        "provider": PROVIDER_REGISTRY["geoapify"]["display_name"],
        "provider_id": "geoapify",
        "mode": "poi",
        "categories": expanded_cats,
        "pois": pois,
        "energy_pois": energy_pois,
        "source": source,
        "sources": [source],
        "warnings": [],
    }


def _extract_ocm_connections(
    connections: Any,
) -> tuple[list[str], int | float | None, int | None]:
    connector_types: list[str] = []
    max_kw: float | None = None
    qty_total = 0
    saw_qty = False

    if not isinstance(connections, list):
        return connector_types, None, None

    for conn in connections:
        if not isinstance(conn, dict):
            continue
        ctype = conn.get("ConnectionType") if isinstance(conn.get("ConnectionType"), dict) else {}
        norm = _normalize_connector_name(ctype.get("Title"), ctype.get("FormalName"))
        if norm and norm not in connector_types:
            connector_types.append(norm)
        kw = _to_float(conn.get("PowerKW"))
        if kw is not None and (max_kw is None or kw > max_kw):
            max_kw = kw
        qty = _to_float(conn.get("Quantity"))
        if qty is not None and qty > 0:
            qty_total += int(round(qty))
            saw_qty = True

    return connector_types, _format_power_kw(max_kw), (qty_total if saw_qty else None)


def _format_ocm_address(addr: dict[str, Any]) -> str | None:
    country = addr.get("Country") if isinstance(addr.get("Country"), dict) else {}
    parts = [
        str(addr.get("AddressLine1") or "").strip(),
        str(addr.get("Town") or "").strip(),
        str(addr.get("Postcode") or "").strip(),
        str(country.get("Title") or "").strip(),
    ]
    cleaned = [p for p in parts if p]
    return ", ".join(cleaned) or None


def normalize_ocm_ev(
    data: Any,
    *,
    route_id: str | None = None,
    leg_id: str | None = None,
    km_marker: float | None = None,
    origin_coords: tuple[float, float] | None = None,
    min_power_kw: float | None = None,
    retrieved_at: str | None = None,
    source_url: str | None = None,
) -> dict[str, Any]:
    if not isinstance(data, list):
        if isinstance(data, dict) and data.get("error"):
            raise OverseasMapsError(f"OpenChargeMap API error: {data['error']}")
        raise OverseasMapsError("OpenChargeMap EV payload must be a JSON array")

    base_url = os.environ.get("TRAVEL_MASTER_OCM_BASE_URL", OCM_DEFAULT_BASE_URL).rstrip("/")
    clean_url = source_url or f"{base_url}/v3/poi?opendata=true"
    ts = _now_iso(retrieved_at)
    source_id = f"src-openchargemap-ev-{_slug(route_id or 'corridor')}"

    energy_pois: list[dict[str, Any]] = []
    for idx, item in enumerate(data, start=1):
        if not isinstance(item, dict):
            continue
        addr = item.get("AddressInfo") if isinstance(item.get("AddressInfo"), dict) else {}
        lat = _to_float(addr.get("Latitude"))
        lon = _to_float(addr.get("Longitude"))
        if lat is None or lon is None:
            continue

        connector_types, max_power_kw, stall_qty = _extract_ocm_connections(item.get("Connections"))
        if min_power_kw is not None:
            if max_power_kw is None or float(max_power_kw) < float(min_power_kw):
                continue

        local_name = str(addr.get("Title") or f"EV Station #{idx}").strip()
        if _has_cjk(local_name):
            name_zh = local_name
        else:
            suffix = " 超充站" if (max_power_kw is not None and float(max_power_kw) >= 100.0) else " 充电站"
            name_zh = f"{local_name}{suffix}"

        operator = item.get("OperatorInfo") if isinstance(item.get("OperatorInfo"), dict) else {}
        network = str(operator.get("Title") or "").strip() or None
        status_obj = item.get("StatusType") if isinstance(item.get("StatusType"), dict) else {}
        usage_obj = item.get("UsageType") if isinstance(item.get("UsageType"), dict) else {}
        country_obj = addr.get("Country") if isinstance(addr.get("Country"), dict) else {}
        jur = _safe_jurisdiction(country_obj.get("ISOCode"))

        note_parts = [
            str(status_obj.get("Title") or "").strip(),
            str(item.get("OpeningTimes") or "").strip(),
            str(usage_obj.get("Title") or "").strip(),
            str(addr.get("AccessComments") or "").strip(),
        ]
        availability_note = " · ".join(p for p in note_parts if p) or "状态以现场及运营商 App 为准"

        ocm_id = item.get("ID")
        poi_id = f"ocm-{ocm_id}" if ocm_id not in (None, "") else f"ocm-{_slug(local_name)}-{idx}"
        stall_count = stall_qty or (int(item["NumberOfPoints"]) if _to_float(item.get("NumberOfPoints")) else None)

        poi_entry: dict[str, Any] = {
            "id": poi_id,
            "name_zh": name_zh,
            "local_name": local_name,
            "kind": "charging_station",
            "coords": {"lat": round(lat, 6), "lon": round(lon, 6)},
            "connector_types": connector_types,
            "max_power_kw": max_power_kw,
            "availability_note": availability_note,
            "source_id": source_id,
        }
        if route_id:
            poi_entry["route_id"] = route_id
        if leg_id:
            poi_entry["leg_id"] = leg_id
        if km_marker is not None:
            poi_entry["km_marker"] = round(float(km_marker), 1)
        elif origin_coords is not None:
            poi_entry["km_marker"] = round(_haversine_km(origin_coords[0], origin_coords[1], lat, lon), 1)
        if jur:
            poi_entry["jurisdiction"] = jur
        if network:
            poi_entry["network"] = network
        if stall_count is not None:
            poi_entry["stall_count"] = stall_count
        address = _format_ocm_address(addr)
        if address:
            poi_entry["address"] = address
        if status_obj.get("IsOperational") is not None:
            poi_entry["is_operational"] = bool(status_obj["IsOperational"])
        energy_pois.append(poi_entry)

    source = _build_verified_source(
        provider_id="openchargemap",
        capability="ev_charging",
        source_id=source_id,
        label=f"OpenChargeMap 境外 EV 充电桩检索（{route_id or 'corridor'}）",
        retrieved_at=ts,
        url=clean_url,
        details_body=f"返回 {len(energy_pois)} 处境外 EV 充电站（含接口标准与功率元数据）",
    )
    return {
        "provider": PROVIDER_REGISTRY["openchargemap"]["display_name"],
        "provider_id": "openchargemap",
        "mode": "ev",
        "energy_pois": energy_pois,
        "source": source,
        "sources": [source],
        "warnings": [],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", required=True, help="provider: geoapify | ors | ocm")
    parser.add_argument("--mode", choices=list(VALID_MODES), help="operation mode: route | geocode | poi | ev")
    parser.add_argument("--query", help="place text query for geocode mode")
    parser.add_argument("--categories", help="POI categories for Geoapify poi mode (e.g. fuel,dining,hotel)")
    parser.add_argument("--route-id", help="explicit route id for trip_bundle.v2 routes[] / energy_pois[]")
    parser.add_argument("--leg-id", help="optional leg id for energy_pois[]")
    parser.add_argument("--km-marker", type=float, help="optional route km marker for energy_pois[]")
    parser.add_argument("--origin-coords", help="optional origin 'lat,lon' to compute km_marker or live route start")
    parser.add_argument("--dest-coords", help="optional destination 'lat,lon' for live route end")
    parser.add_argument("--coords", help="optional search center 'lat,lon' for live poi/ev queries")
    parser.add_argument("--radius-km", type=float, default=15.0, help="search radius in km for live poi/ev queries")
    parser.add_argument("--min-power-kw", type=float, help="minimum EV charging power in kW for OpenChargeMap")
    parser.add_argument("--limit", type=int, default=10, help="maximum results for geocode/poi/ev queries")
    parser.add_argument("--lang", default="zh", help="preferred language for Geoapify geocode/poi (default: zh)")
    parser.add_argument("--country-code", help="optional ISO-2 country filter for live geocode/ev queries")
    parser.add_argument("--avoid-tolls", action="store_true", help="request toll avoidance in live route mode")
    parser.add_argument("--timeout", type=float, default=12.0, help="HTTP request timeout in seconds")
    parser.add_argument(
        "--route-mode",
        choices=("driving", "rental_car", "walking", "public_transit"),
        default="driving",
        help="Trip Bundle route mode (default: driving)",
    )
    parser.add_argument("--origin-name", help="origin Chinese display name")
    parser.add_argument("--origin-local-name", help="origin local/English name")
    parser.add_argument("--origin-jurisdiction", help="origin ISO-3166-1 alpha-2 code")
    parser.add_argument("--origin-tz", help="origin IANA timezone")
    parser.add_argument("--dest-name", help="destination Chinese display name")
    parser.add_argument("--dest-local-name", help="destination local/English name")
    parser.add_argument("--dest-jurisdiction", help="destination ISO-3166-1 alpha-2 code")
    parser.add_argument("--dest-tz", help="destination IANA timezone")
    parser.add_argument("--input", help="offline raw provider JSON response file (zero network calls)")
    parser.add_argument("--retrieved-at", help="explicit ISO-8601 retrieval timestamp for reproducible output")
    parser.add_argument("--output", "-o", help="write normalized JSON to path instead of stdout")
    parser.add_argument("--pretty", action="store_true", help="pretty-print JSON output")
    return parser


def _fetch_live_ors_route(
    args: argparse.Namespace,
    api_key: str,
) -> tuple[Any, str]:
    origin_ll = _parse_lat_lon(args.origin_coords, label="--origin-coords")
    dest_ll = _parse_lat_lon(args.dest_coords, label="--dest-coords")
    if origin_ll is None or dest_ll is None:
        raise OverseasMapsError("live OpenRouteService route requires --origin-coords and --dest-coords ('lat,lon')")
    profile = ORS_PROFILE_MAP.get(args.route_mode, "driving-car")
    base_url = os.environ.get("TRAVEL_MASTER_ORS_BASE_URL", ORS_DEFAULT_BASE_URL).rstrip("/")
    url = f"{base_url}/v2/directions/{profile}/geojson"
    body: dict[str, Any] = {
        "coordinates": [[origin_ll[1], origin_ll[0]], [dest_ll[1], dest_ll[0]]],
        "extra_info": ["tollways"],
    }
    if args.avoid_tolls:
        body["options"] = {"avoid_features": ["tollways"]}
    raw = _http_json(
        url,
        provider_id="openrouteservice",
        method="POST",
        headers={"Authorization": api_key},
        body=body,
        timeout=args.timeout,
        secrets=(api_key,),
    )
    return raw, _sanitize_url(url)


def _fetch_live_geoapify(
    args: argparse.Namespace,
    mode: str,
    api_key: str,
) -> tuple[Any, str]:
    base_url = os.environ.get("TRAVEL_MASTER_GEOAPIFY_BASE_URL", GEOAPIFY_DEFAULT_BASE_URL).rstrip("/")
    if mode == "route":
        origin_ll = _parse_lat_lon(args.origin_coords, label="--origin-coords")
        dest_ll = _parse_lat_lon(args.dest_coords, label="--dest-coords")
        if origin_ll is None or dest_ll is None:
            raise OverseasMapsError("live Geoapify route requires --origin-coords and --dest-coords ('lat,lon')")
        params: dict[str, Any] = {
            "waypoints": f"{origin_ll[0]},{origin_ll[1]}|{dest_ll[0]},{dest_ll[1]}",
            "mode": GEOAPIFY_MODE_MAP.get(args.route_mode, "drive"),
            "details": "route_details",
            "apiKey": api_key,
        }
        if args.avoid_tolls:
            params["avoid"] = "tolls"
        url = f"{base_url}/v1/routing?{urllib.parse.urlencode(params, safe=',|')}"
    elif mode == "geocode":
        query = str(args.query or "").strip()
        if not query:
            raise OverseasMapsError("live Geoapify geocode requires --query")
        params = {
            "text": query,
            "lang": args.lang or "zh",
            "limit": max(1, int(args.limit)),
            "apiKey": api_key,
        }
        if args.country_code:
            params["filter"] = f"countrycode:{args.country_code.strip().lower()}"
        url = f"{base_url}/v1/geocode/search?{urllib.parse.urlencode(params, safe=':,')}"
    else:
        center = _parse_lat_lon(args.coords, label="--coords")
        if center is None:
            raise OverseasMapsError("live Geoapify poi requires --coords ('lat,lon')")
        radius_m = max(100, int(round(float(args.radius_km) * 1000.0)))
        cats = _expand_geoapify_categories(args.categories)
        params = {
            "categories": cats,
            "filter": f"circle:{center[1]},{center[0]},{radius_m}",
            "lang": args.lang or "zh",
            "limit": max(1, int(args.limit)),
            "apiKey": api_key,
        }
        url = f"{base_url}/v2/places?{urllib.parse.urlencode(params, safe=':,')}"

    raw = _http_json(
        url,
        provider_id="geoapify",
        method="GET",
        timeout=args.timeout,
        secrets=(api_key,),
    )
    return raw, _sanitize_url(url)


def _fetch_live_ocm_ev(
    args: argparse.Namespace,
    api_key: str | None,
) -> tuple[Any, str]:
    center = _parse_lat_lon(args.coords, label="--coords")
    if center is None:
        raise OverseasMapsError("live OpenChargeMap ev query requires --coords ('lat,lon')")
    base_url = os.environ.get("TRAVEL_MASTER_OCM_BASE_URL", OCM_DEFAULT_BASE_URL).rstrip("/")
    params: dict[str, Any] = {
        "latitude": center[0],
        "longitude": center[1],
        "distance": args.radius_km,
        "distanceunit": "KM",
        "maxresults": max(1, int(args.limit)),
        "opendata": "true",
        "compact": "false",
        "verbose": "true",
    }
    if args.min_power_kw is not None:
        params["minpowerkw"] = args.min_power_kw
    if args.country_code:
        params["countrycode"] = args.country_code.strip().upper()
    url = f"{base_url}/v3/poi?{urllib.parse.urlencode(params)}"
    headers = {"X-API-Key": api_key} if api_key else None
    raw = _http_json(
        url,
        provider_id="openchargemap",
        method="GET",
        headers=headers,
        timeout=args.timeout,
        secrets=(api_key,) if api_key else (),
    )
    return raw, _sanitize_url(url)


def _dispatch(args: argparse.Namespace) -> dict[str, Any]:
    provider_id = _resolve_supported_provider(args.provider)
    mode = args.mode or (
        "route"
        if provider_id == "openrouteservice"
        else "ev"
        if provider_id == "openchargemap"
        else None
    )
    if not mode:
        raise OverseasMapsError("--mode is required for geoapify (choose route, geocode, or poi)")

    origin_meta = {
        "name_zh": args.origin_name,
        "local_name": args.origin_local_name,
        "jurisdiction": args.origin_jurisdiction,
        "timezone": args.origin_tz,
    }
    dest_meta = {
        "name_zh": args.dest_name,
        "local_name": args.dest_local_name,
        "jurisdiction": args.dest_jurisdiction,
        "timezone": args.dest_tz,
    }

    if provider_id == "openrouteservice":
        if mode != "route":
            raise OverseasMapsError(f"OpenRouteService only supports --mode route (got {mode!r})")
        if args.input:
            raw, src_url = _load_json_file(args.input), None
        else:
            api_key = _read_api_key(provider_id)
            assert api_key is not None
            raw, src_url = _fetch_live_ors_route(args, api_key)
        return normalize_ors_route(
            raw,
            route_id=args.route_id,
            route_mode=args.route_mode,
            origin_meta=origin_meta,
            dest_meta=dest_meta,
            retrieved_at=args.retrieved_at,
            source_url=src_url,
        )

    if provider_id == "geoapify":
        if mode not in ("route", "geocode", "poi"):
            raise OverseasMapsError(
                f"Geoapify supports --mode route, geocode, or poi (got {mode!r}; use --provider ocm --mode ev for EV charging POIs)"
            )
        if args.input:
            raw, src_url = _load_json_file(args.input), None
        else:
            api_key = _read_api_key(provider_id)
            assert api_key is not None
            raw, src_url = _fetch_live_geoapify(args, mode, api_key)
        if mode == "route":
            return normalize_geoapify_route(
                raw,
                route_id=args.route_id,
                route_mode=args.route_mode,
                origin_meta=origin_meta,
                dest_meta=dest_meta,
                retrieved_at=args.retrieved_at,
                source_url=src_url,
            )
        if mode == "geocode":
            return normalize_geoapify_geocode(
                raw,
                query=args.query,
                retrieved_at=args.retrieved_at,
                source_url=src_url,
            )
        origin_ll = _parse_lat_lon(args.origin_coords, label="--origin-coords")
        return normalize_geoapify_poi(
            raw,
            categories=args.categories,
            route_id=args.route_id,
            leg_id=args.leg_id,
            km_marker=args.km_marker,
            origin_coords=origin_ll,
            retrieved_at=args.retrieved_at,
            source_url=src_url,
        )

    if mode != "ev":
        raise OverseasMapsError(f"OpenChargeMap only supports --mode ev (got {mode!r})")
    if args.input:
        raw, src_url = _load_json_file(args.input), None
    else:
        api_key = _read_api_key(provider_id)
        raw, src_url = _fetch_live_ocm_ev(args, api_key)
    origin_ll = _parse_lat_lon(args.origin_coords, label="--origin-coords")
    return normalize_ocm_ev(
        raw,
        route_id=args.route_id,
        leg_id=args.leg_id,
        km_marker=args.km_marker,
        origin_coords=origin_ll,
        min_power_kw=args.min_power_kw,
        retrieved_at=args.retrieved_at,
        source_url=src_url,
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = _dispatch(args)
    except OverseasMapsError as exc:
        active_secrets = tuple(
            val
            for env_var, _req in PROVIDER_ENV_VARS.values()
            if (val := os.environ.get(env_var, "").strip())
        )
        print(f"error: {_redact_secrets(str(exc), active_secrets)}", file=sys.stderr)
        return 1

    payload = json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None, sort_keys=True)
    if args.output:
        Path(args.output).write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
