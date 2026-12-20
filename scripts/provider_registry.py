#!/usr/bin/env python3
"""Declarative provider registry for travel-master v2 (ADR-0004).

Single source of truth for approved providers, alias normalization,
region x capability allowlists, jurisdiction blocks, required legal
attributions, and retired/disallowed provider blacklists.
"""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlparse


VALID_REGIONS = ("mainland_china", "overseas")
NON_PRICING_TOLL_PROVIDERS = frozenset({"tomtom_maps", "geoapify", "openrouteservice", "mapbox"})

_DISALLOWED_PORTAL_HOSTS = (
    "github.com",
    "githubusercontent.com",
    "gitlab.com",
    "kaggle.com",
    "wikipedia.org",
    "reddit.com",
    "zhihu.com",
    "xiaohongshu.com",
    "mafengwo.cn",
    "qyer.com",
    "tripadvisor.com",
    "lonelyplanet.com",
    "medium.com",
    "passportindex.org",
    "visaindex.com",
    "example.com",
    "example.org",
)
_OFFICIAL_HOST_PATTERNS = (
    re.compile(r"(?:^|\.)gov(?:\.[a-z]{2})?$"),
    re.compile(r"(?:^|\.)go\.[a-z]{2}$"),
    re.compile(r"(?:^|\.)gouv\.[a-z]{2}$"),
    re.compile(r"(?:^|\.)govt\.[a-z]{2}$"),
    re.compile(r"(?:^|\.)gob\.[a-z]{2}$"),
    re.compile(r"(?:^|\.)gv\.at$"),
    re.compile(r"(?:^|\.)gc\.ca$"),
    re.compile(r"(?:^|\.)admin\.ch$"),
    re.compile(r"(?:^|\.)europa\.eu$"),
    re.compile(r"(?:^|\.)bund\.de$"),
    re.compile(r"(?:^|\.)belgium\.be$"),
    re.compile(r"(?:^|\.)esteri\.it$"),
    re.compile(r"(?:^|\.)int$"),
)
_OFFICIAL_EXACT_OR_SUFFIX_DOMAINS = (
    "canada.ca",
    "auswaertiges-amt.de",
    "service-public.fr",
    "overheid.nl",
    "government.nl",
    "irishimmigration.ie",
    "dfa.ie",
    "udi.no",
    "regjeringen.no",
    "migrationsverket.se",
    "government.se",
    "nyidanmark.dk",
    "migri.fi",
    "island.is",
    "utl.is",
    "u.ae",
    "rta.ae",
    "asfinag.at",
    "dgt.es",
    "jaf.or.jp",
    "safedriving.or.kr",
    "iatatravelcentre.com",
    "iata.org",
    "airchina.com.cn",
    "airchina.com",
    "ceair.com",
    "csair.com",
    "cathaypacific.com",
    "ana.co.jp",
    "jal.co.jp",
    "singaporeair.com",
    "united.com",
    "delta.com",
    "aa.com",
    "airfrance.com",
    "airfrance.fr",
    "lufthansa.com",
    "swiss.com",
    "britishairways.com",
    "emirates.com",
    "qatarairways.com",
    "koreanair.com",
    "asianaairlines.com",
    "evaair.com",
    "china-airlines.com",
    "qantas.com",
    "airnewzealand.co.nz",
    "aircanada.com",
    "klm.com",
    "ita-airways.com",
    "iberia.com",
    "thaiairways.com",
    "malaysiaairlines.com",
    "hainanairlines.com",
    "xiamenair.com",
    "shenzhenair.com",
    "ch.com",
    "juneyaoair.com",
    "flyscoot.com",
)

PROVIDER_REGISTRY: dict[str, dict[str, Any]] = {
    "amap": {
        "provider_id": "amap",
        "display_name": "Amap MCP",
        "aliases": [
            "amap",
            "amap mcp",
            "amap-maps",
            "amap_maps",
            "gaode",
            "高德",
            "高德地图",
            "高德 mcp",
            "@amap/amap-maps-mcp-server",
        ],
        "regions": ["mainland_china"],
        "capabilities": ["maps_routing", "poi", "weather_forecast", "ev_charging", "transit"],
        "attribution_required": None,
        "blocked_jurisdictions": {},
    },
    "12306": {
        "provider_id": "12306",
        "display_name": "12306 MCP",
        "aliases": [
            "12306",
            "12306 mcp",
            "12306-mcp",
            "12306_mcp",
            "mcp-server-12306",
            "china railway 12306",
            "铁路12306",
        ],
        "regions": ["mainland_china", "overseas"],
        "capabilities": ["rail"],
        "attribution_required": None,
        "blocked_jurisdictions": {},
    },
    "flyai": {
        "provider_id": "flyai",
        "display_name": "Fliggy FlyAI",
        "aliases": [
            "flyai",
            "fliggy flyai",
            "fliggy",
            "flyai cli",
            "飞猪",
            "飞猪 flyai",
        ],
        "regions": ["mainland_china", "overseas"],
        "capabilities": ["flights", "hotels"],
        "attribution_required": None,
        "blocked_jurisdictions": {},
    },
    "variflight": {
        "provider_id": "variflight",
        "display_name": "VariFlight",
        "aliases": [
            "variflight",
            "variflight mcp",
            "飞常准",
            "飞常准 mcp",
        ],
        "regions": ["mainland_china", "overseas"],
        "capabilities": ["flights"],
        "attribution_required": None,
        "blocked_jurisdictions": {},
    },
    "kiwi_flights": {
        "provider_id": "kiwi_flights",
        "display_name": "Kiwi.com MCP",
        "aliases": [
            "kiwi_flights",
            "kiwi-flights",
            "kiwi",
            "kiwi.com",
            "kiwi.com mcp",
            "kiwi mcp",
        ],
        "regions": ["overseas", "mainland_china"],
        "capabilities": ["flights"],
        "attribution_required": None,
        "blocked_jurisdictions": {},
    },
    "serpapi_flights": {
        "provider_id": "serpapi_flights",
        "display_name": "SerpApi Google Flights",
        "aliases": [
            "serpapi_flights",
            "serpapi",
            "serpapi flights",
            "serpapi google flights",
        ],
        "regions": ["mainland_china", "overseas"],
        "capabilities": ["flights"],
        "attribution_required": None,
        "blocked_jurisdictions": {},
    },
    "tripcom_snapshot": {
        "provider_id": "tripcom_snapshot",
        "display_name": "Trip.com snapshot",
        "aliases": [
            "tripcom_snapshot",
            "trip.com",
            "trip.com snapshot",
            "tripcom",
            "ctrip",
            "携程",
            "携程快照",
            "trip.com 离线快照",
        ],
        "regions": ["mainland_china", "overseas"],
        "capabilities": ["hotels", "flights"],
        "attribution_required": None,
        "blocked_jurisdictions": {},
    },
    "open_meteo": {
        "provider_id": "open_meteo",
        "display_name": "Open-Meteo",
        "aliases": [
            "open_meteo",
            "open-meteo",
            "openmeteo",
            "open-meteo api",
            "open-meteo era5",
        ],
        "regions": ["mainland_china", "overseas"],
        "capabilities": ["weather_forecast", "weather_climate"],
        "attribution_required": "Weather data by Open-Meteo.com (CC BY 4.0)",
        "attribution_tokens": [["open-meteo", "open_meteo", "openmeteo"], ["cc by 4.0", "cc-by-4.0"]],
        "blocked_jurisdictions": {},
    },
    "wttr": {
        "provider_id": "wttr",
        "display_name": "wttr.in",
        "aliases": ["wttr", "wttr.in", "wttr.is"],
        "regions": ["mainland_china", "overseas"],
        "capabilities": ["weather_forecast"],
        "attribution_required": None,
        "blocked_jurisdictions": {},
    },
    "web_fallback": {
        "provider_id": "web_fallback",
        "display_name": "Web fallback",
        "aliases": ["web_fallback", "web fallback", "web fetch", "web_fetch"],
        "regions": ["mainland_china", "overseas"],
        "capabilities": ["weather_fallback", "hotels", "flights", "rail", "transit", "reference"],
        "attribution_required": None,
        "blocked_jurisdictions": {},
    },
    "tomtom_maps": {
        "provider_id": "tomtom_maps",
        "display_name": "TomTom Maps MCP",
        "aliases": [
            "tomtom_maps",
            "tomtom-maps",
            "tomtom",
            "tomtom maps",
            "tomtom maps mcp",
        ],
        "regions": ["overseas"],
        "capabilities": ["maps_routing", "poi", "ev_charging"],
        "attribution_required": "© TomTom",
        "attribution_tokens": [["tomtom"]],
        "blocked_jurisdictions": {},
    },
    "geoapify": {
        "provider_id": "geoapify",
        "display_name": "Geoapify",
        "aliases": ["geoapify", "geoapify maps", "geoapify api"],
        "regions": ["overseas"],
        "capabilities": ["maps_routing", "poi"],
        "attribution_required": "Powered by Geoapify | © OpenStreetMap contributors",
        "attribution_tokens": [["geoapify"], ["openstreetmap", "osm"]],
        "blocked_jurisdictions": {},
    },
    "openrouteservice": {
        "provider_id": "openrouteservice",
        "display_name": "OpenRouteService",
        "aliases": ["openrouteservice", "ors", "open route service"],
        "regions": ["overseas"],
        "capabilities": ["maps_routing"],
        "attribution_required": "© openrouteservice.org by HeiGIT | Map data © OpenStreetMap contributors",
        "attribution_tokens": [["openrouteservice", "heigit"], ["openstreetmap", "osm"]],
        "blocked_jurisdictions": {},
    },
    "openchargemap": {
        "provider_id": "openchargemap",
        "display_name": "OpenChargeMap",
        "aliases": ["openchargemap", "ocm", "open charge map"],
        "regions": ["overseas", "mainland_china"],
        "capabilities": ["ev_charging", "poi"],
        "attribution_required": "Charging location data © OpenChargeMap (CC BY 4.0)",
        "attribution_tokens": [["openchargemap", "open charge map"], ["cc by 4.0", "cc-by-4.0"]],
        "blocked_jurisdictions": {},
    },
    "google_maps": {
        "provider_id": "google_maps",
        "display_name": "Google Maps Experience MCP",
        "aliases": [
            "google_maps",
            "google-maps",
            "google maps",
            "google maps experience mcp",
            "google maps api",
            "google transit",
        ],
        "regions": ["overseas"],
        "capabilities": ["maps_routing", "poi", "transit", "rail", "ev_charging"],
        "attribution_required": "Map data © Google",
        "attribution_tokens": [["google"]],
        "blocked_jurisdictions": {"maps_routing": ["KR"]},
    },
    "here_maps": {
        "provider_id": "here_maps",
        "display_name": "HERE Maps",
        "aliases": ["here_maps", "here-maps", "here", "here maps", "here api"],
        "regions": ["overseas"],
        "capabilities": ["maps_routing", "poi", "ev_charging"],
        "attribution_required": "© HERE",
        "attribution_tokens": [["here"]],
        "blocked_jurisdictions": {},
    },
    "mapbox": {
        "provider_id": "mapbox",
        "display_name": "Mapbox",
        "aliases": ["mapbox", "mapbox maps", "mapbox directions", "mapbox api"],
        "regions": ["overseas"],
        "capabilities": ["maps_routing", "poi"],
        "attribution_required": "© Mapbox | © OpenStreetMap contributors",
        "attribution_tokens": [["mapbox"], ["openstreetmap", "osm"]],
        "blocked_jurisdictions": {},
    },
    "frankfurter": {
        "provider_id": "frankfurter",
        "display_name": "Frankfurter (ECB)",
        "aliases": ["frankfurter", "frankfurter api", "frankfurter ecb", "ecb"],
        "regions": ["mainland_china", "overseas"],
        "capabilities": ["fx"],
        "attribution_required": None,
        "blocked_jurisdictions": {},
    },
    "open_er_api": {
        "provider_id": "open_er_api",
        "display_name": "ExchangeRate-API",
        "aliases": [
            "open_er_api",
            "open.er-api.com",
            "exchangerate-api",
            "exchange rate api",
        ],
        "regions": ["mainland_china", "overseas"],
        "capabilities": ["fx"],
        "attribution_required": "Rates By Exchange Rate API (https://www.exchangerate-api.com)",
        "attribution_tokens": [["exchangerate-api", "exchange rate api"]],
        "blocked_jurisdictions": {},
    },
    "fawazahmed0": {
        "provider_id": "fawazahmed0",
        "display_name": "fawazahmed0 Currency API",
        "aliases": [
            "fawazahmed0",
            "fawazahmed0 currency api",
            "fawazahmed0/exchange-api",
            "@fawazahmed0/currency-api",
        ],
        "regions": ["mainland_china", "overseas"],
        "capabilities": ["fx"],
        "attribution_required": None,
        "blocked_jurisdictions": {},
    },
    "transitous": {
        "provider_id": "transitous",
        "display_name": "Transitous / MOTIS",
        "aliases": ["transitous", "motis", "transitous/motis", "transitous motis"],
        "regions": ["overseas"],
        "capabilities": ["rail", "transit"],
        "attribution_required": "Routing by Transitous / MOTIS (public GTFS feeds)",
        "attribution_tokens": [["transitous", "motis"]],
        "blocked_jurisdictions": {},
    },
    "hk_mtr": {
        "provider_id": "hk_mtr",
        "display_name": "HK MTR Open Data",
        "aliases": ["hk_mtr", "hk mtr", "mtr", "data.gov.hk mtr"],
        "regions": ["overseas"],
        "capabilities": ["rail", "transit"],
        "attribution_required": None,
        "blocked_jurisdictions": {},
    },
    "swiss_opendata_transport": {
        "provider_id": "swiss_opendata_transport",
        "display_name": "transport.opendata.ch",
        "aliases": [
            "swiss_opendata_transport",
            "transport.opendata.ch",
            "opendata.ch",
            "sbb opendata",
        ],
        "regions": ["overseas"],
        "capabilities": ["rail", "transit"],
        "attribution_required": None,
        "blocked_jurisdictions": {},
    },
    "tdx_taiwan": {
        "provider_id": "tdx_taiwan",
        "display_name": "Taiwan TDX",
        "aliases": ["tdx_taiwan", "tdx", "taiwan tdx"],
        "regions": ["overseas"],
        "capabilities": ["rail", "transit"],
        "attribution_required": None,
        "blocked_jurisdictions": {},
    },
    "official_portal": {
        "provider_id": "official_portal",
        "display_name": "Official Government / Carrier Portal",
        "aliases": [
            "official_portal",
            "official portal",
            "government portal",
            "embassy",
            "official airline",
            "官方门户",
            "官方发布",
        ],
        "regions": ["mainland_china", "overseas"],
        "capabilities": ["entry_official", "driving_official", "rail", "flights", "transit", "hotels"],
        "attribution_required": None,
        "blocked_jurisdictions": {},
    },
    "bundled_reference": {
        "provider_id": "bundled_reference",
        "display_name": "Bundled reference",
        "aliases": [
            "bundled_reference",
            "bundled reference",
            "travel notes snapshot",
            "external food list snapshot",
            "user_supplied",
            "user supplied",
            "manual quote",
        ],
        "regions": ["mainland_china", "overseas"],
        "capabilities": ["reference", "hotels", "flights", "rail", "transit", "fx"],
        "attribution_required": None,
        "blocked_jurisdictions": {},
    },
}

BLACKLISTED_PROVIDERS: dict[str, dict[str, Any]] = {
    "amadeus_self_service": {
        "provider_id": "amadeus_self_service",
        "aliases": [
            "amadeus_self_service",
            "amadeus-self-service",
            "amadeus self-service",
            "amadeus self service",
            "amadeus",
        ],
        "reason": "Amadeus Self-Service APIs have been sunset/retired and cannot be used.",
        "exact_only": False,
    },
    "db_transport_rest": {
        "provider_id": "db_transport_rest",
        "aliases": [
            "db_transport_rest",
            "db-transport-rest",
            "v6.db.transport.rest",
            "db.transport.rest",
            "db-vendo-client",
            "db_vendo_client",
        ],
        "reason": "Unofficial DB transport REST endpoint and db-vendo-client scraper are sunset/disallowed.",
        "exact_only": False,
    },
    "server-google-maps": {
        "provider_id": "server-google-maps",
        "aliases": [
            "server-google-maps",
            "server_google_maps",
            "@modelcontextprotocol/server-google-maps",
        ],
        "reason": "Archived legacy @modelcontextprotocol/server-google-maps package is disallowed; use official Google Maps Experience MCP (google_maps).",
        "exact_only": False,
    },
    "passport_index_dataset": {
        "provider_id": "passport_index_dataset",
        "aliases": [
            "passport_index_dataset",
            "passport-index-dataset",
            "passport index dataset",
        ],
        "reason": "Static third-party passport-index-dataset is disallowed for immigration or visa advisories; use official portals.",
        "exact_only": False,
    },
    "fast_flights": {
        "provider_id": "fast_flights",
        "aliases": ["fast_flights", "fast-flights"],
        "reason": "Unofficial flight scraping library fast-flights is disallowed under anti-bot guardrails.",
        "exact_only": False,
    },
    "fli": {
        "provider_id": "fli",
        "aliases": ["fli", "flights-cli"],
        "reason": "Unofficial flight scraping CLI fli is disallowed under anti-bot guardrails.",
        "exact_only": True,
    },
    "flightticketmcp": {
        "provider_id": "flightticketmcp",
        "aliases": ["flightticketmcp", "flight-ticket-mcp", "flight_ticket_mcp"],
        "reason": "Unofficial scraping MCP FlightTicketMCP is disallowed under anti-bot guardrails.",
        "exact_only": False,
    },
    "osmf_nominatim": {
        "provider_id": "osmf_nominatim",
        "aliases": ["osmf_nominatim", "nominatim.openstreetmap.org", "osmf nominatim"],
        "reason": "Public OSMF Nominatim prohibits built-in LLM/agent geocoding usage.",
        "exact_only": False,
    },
    "osrm_demo": {
        "provider_id": "osrm_demo",
        "aliases": ["osrm_demo", "router.project-osrm.org", "osrm demo"],
        "reason": "Public OSRM demo server has no SLA and is disallowed for routing.",
        "exact_only": False,
    },
}


def _normalize_token(value: str) -> str:
    return re.sub(r"[\s_./-]+", " ", value.strip().lower()).strip()


def _is_sub_alias(alias: str) -> bool:
    if not alias:
        return False
    if any(ord(ch) > 127 for ch in alias):
        return len(alias) >= 2
    return len(alias) >= 4


def _boundary_match(alias: str, haystack: str) -> bool:
    if not _is_sub_alias(alias):
        return False
    prefix = r"(?<![a-z0-9])" if alias[0].isascii() and alias[0].isalnum() else ""
    suffix = r"(?![a-z0-9])" if alias[-1].isascii() and alias[-1].isalnum() else ""
    pattern = prefix + re.escape(alias) + suffix
    return re.search(pattern, haystack) is not None


def _build_alias_tables() -> tuple[
    dict[str, str],
    dict[str, str],
    list[tuple[str, str]],
    dict[str, str],
    dict[str, str],
    list[tuple[str, str]],
]:
    ban_exact: dict[str, str] = {}
    ban_norm: dict[str, str] = {}
    ban_sub: list[tuple[str, str]] = []
    for pid, meta in BLACKLISTED_PROVIDERS.items():
        terms = [pid, *meta["aliases"]]
        for term in terms:
            raw_lower = term.strip().lower()
            norm = _normalize_token(term)
            ban_exact[raw_lower] = pid
            ban_norm[norm] = pid
            if not meta.get("exact_only", False) and _is_sub_alias(norm):
                ban_sub.append((raw_lower, pid))
                if norm != raw_lower:
                    ban_sub.append((norm, pid))
    ban_sub.sort(key=lambda pair: len(pair[0]), reverse=True)

    allow_exact: dict[str, str] = {}
    allow_norm: dict[str, str] = {}
    allow_sub: list[tuple[str, str]] = []
    for pid, meta in PROVIDER_REGISTRY.items():
        terms = [pid, meta["display_name"], *meta["aliases"]]
        for term in terms:
            raw_lower = term.strip().lower()
            norm = _normalize_token(term)
            allow_exact[raw_lower] = pid
            allow_norm[norm] = pid
            if _is_sub_alias(norm):
                allow_sub.append((raw_lower, pid))
                if norm != raw_lower:
                    allow_sub.append((norm, pid))
    allow_sub.sort(key=lambda pair: len(pair[0]), reverse=True)

    return ban_exact, ban_norm, ban_sub, allow_exact, allow_norm, allow_sub


(
    _BAN_EXACT,
    _BAN_NORM,
    _BAN_SUB,
    _ALLOW_EXACT,
    _ALLOW_NORM,
    _ALLOW_SUB,
) = _build_alias_tables()


def resolve_provider(raw: str) -> dict[str, Any]:
    """Resolve a raw provider name or ID into canonical registry status."""
    query = str(raw or "").strip()
    exact = query.lower()
    norm = _normalize_token(query)
    if not exact:
        return {
            "query": query,
            "status": "unknown",
            "allowed": False,
            "provider_id": None,
            "reason": "Provider name is empty.",
            "attribution_required": None,
        }

    # 1. Exact blacklist match first (takes precedence over everything)
    if exact in _BAN_EXACT or norm in _BAN_NORM:
        pid = _BAN_EXACT.get(exact) or _BAN_NORM[norm]
        meta = BLACKLISTED_PROVIDERS[pid]
        return {
            "query": query,
            "status": "blacklisted",
            "allowed": False,
            "provider_id": pid,
            "reason": meta["reason"],
            "attribution_required": None,
        }

    # 2. Substring/boundary blacklist match (for descriptive strings containing banned package/domain)
    for term, pid in _BAN_SUB:
        if _boundary_match(term, exact) or _boundary_match(term, norm):
            meta = BLACKLISTED_PROVIDERS[pid]
            return {
                "query": query,
                "status": "blacklisted",
                "allowed": False,
                "provider_id": pid,
                "reason": meta["reason"],
                "attribution_required": None,
            }

    # 3. Exact allowlist match
    if exact in _ALLOW_EXACT or norm in _ALLOW_NORM:
        pid = _ALLOW_EXACT.get(exact) or _ALLOW_NORM[norm]
        entry = PROVIDER_REGISTRY[pid]
        return {
            "query": query,
            "status": "allowed",
            "allowed": True,
            "provider_id": pid,
            "entry": entry,
            "reason": None,
            "attribution_required": entry["attribution_required"],
        }

    # 4. Boundary-safe descriptive alias match (e.g. "Amap MCP (driving)")
    for term, pid in _ALLOW_SUB:
        if _boundary_match(term, exact) or _boundary_match(term, norm):
            entry = PROVIDER_REGISTRY[pid]
            return {
                "query": query,
                "status": "allowed",
                "allowed": True,
                "provider_id": pid,
                "entry": entry,
                "reason": None,
                "attribution_required": entry["attribution_required"],
            }

    return {
        "query": query,
        "status": "unknown",
        "allowed": False,
        "provider_id": None,
        "reason": f"Provider {query!r} is not registered in PROVIDER_REGISTRY.",
        "attribution_required": None,
    }


def is_blacklisted(raw: str) -> bool:
    return resolve_provider(raw)["status"] == "blacklisted"


def required_attribution(raw: str) -> str | None:
    return resolve_provider(raw).get("attribution_required")


def is_valid_http_url(raw_url: Any) -> bool:
    """Return True when raw_url is a syntactically valid http(s) URL with a dotted host."""
    text = str(raw_url or "").strip()
    if not text:
        return False
    parsed = urlparse(text)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc) and "." in parsed.netloc


def is_official_portal_url(raw_url: Any) -> bool:
    """Return True when URL points to a recognized official government, embassy, immigration, or carrier portal."""
    text = str(raw_url or "").strip()
    if not is_valid_http_url(text):
        return False
    if resolve_provider(text)["status"] == "blacklisted":
        return False
    parsed = urlparse(text)
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        return False
    if any(host == bad or host.endswith("." + bad) for bad in _DISALLOWED_PORTAL_HOSTS):
        return False
    if any(pat.search(host) for pat in _OFFICIAL_HOST_PATTERNS):
        return True
    return any(host == dom or host.endswith("." + dom) for dom in _OFFICIAL_EXACT_OR_SUFFIX_DOMAINS)


def provider_aliases(provider_id: str) -> tuple[str, ...]:
    """Return canonical lowercase terms (id, display_name, aliases) for a registered provider."""
    entry = PROVIDER_REGISTRY.get(provider_id)
    if not entry:
        return (provider_id.strip().lower(),) if provider_id else ()
    seen: list[str] = []
    for raw_term in (provider_id, entry.get("display_name", ""), *(entry.get("aliases") or ())):
        term = str(raw_term or "").strip().lower()
        if term and term not in seen:
            seen.append(term)
    return tuple(seen)


def provider_attribution_matches(provider_id: str, text: str) -> bool:
    """Verify text satisfies the provider's required legal attribution from PROVIDER_REGISTRY."""
    entry = PROVIDER_REGISTRY.get(provider_id)
    if not entry or not entry.get("attribution_required"):
        return True
    cleaned = str(text or "").strip().lower()
    if not cleaned:
        return False
    req_attr = str(entry["attribution_required"]).strip().lower()
    if req_attr in cleaned:
        return True
    token_groups = entry.get("attribution_tokens")
    if token_groups:
        return all(any(tok in cleaned for tok in group) for group in token_groups)
    return False


def check_provider(
    raw: str,
    *,
    region: str | None = None,
    capability: str | None = None,
    jurisdiction: str | None = None,
) -> dict[str, Any]:
    """Evaluate provider against registry plus optional region/capability/jurisdiction gates."""
    resolved = dict(resolve_provider(raw))
    resolved["region_checked"] = region
    resolved["capability_checked"] = capability
    resolved["jurisdiction_checked"] = jurisdiction.upper() if jurisdiction else None

    if resolved["status"] != "allowed":
        resolved["allowed"] = False
        return resolved

    entry = resolved["entry"]
    reasons: list[str] = []

    if region:
        if region not in VALID_REGIONS:
            reasons.append(f"Invalid travel region {region!r}; expected one of {VALID_REGIONS}.")
        elif region not in entry["regions"]:
            reasons.append(
                f"Provider {entry['provider_id']!r} is not allowed for travel region {region!r} "
                f"(allowed regions: {', '.join(entry['regions'])})."
            )

    if capability and capability not in entry["capabilities"]:
        reasons.append(
            f"Provider {entry['provider_id']!r} does not declare capability {capability!r} "
            f"(allowed capabilities: {', '.join(entry['capabilities'])})."
        )

    if jurisdiction:
        code = jurisdiction.strip().upper()
        blocked_map: dict[str, list[str]] = entry.get("blocked_jurisdictions") or {}
        if capability and code in blocked_map.get(capability, []):
            reasons.append(
                f"Provider {entry['provider_id']!r} is blocked for capability {capability!r} in jurisdiction {code!r}."
            )
        elif not capability:
            for cap, blocked_codes in blocked_map.items():
                if code in blocked_codes:
                    reasons.append(
                        f"Provider {entry['provider_id']!r} is blocked for capability {cap!r} in jurisdiction {code!r}."
                    )

    if reasons:
        resolved["allowed"] = False
        resolved["reason"] = " ".join(reasons)
    else:
        resolved["allowed"] = True

    return resolved


def is_provider_allowed(
    raw: str,
    *,
    region: str | None = None,
    capability: str | None = None,
    jurisdiction: str | None = None,
) -> tuple[bool, str | None]:
    result = check_provider(raw, region=region, capability=capability, jurisdiction=jurisdiction)
    return bool(result["allowed"]), result.get("reason")


def resolve_source_provider_id(source: Mapping[str, Any] | None) -> str | None:
    """Resolve an allowed canonical provider_id from a Source Entry mapping, or None."""
    if not isinstance(source, Mapping):
        return None
    raw = str(source.get("provider_id") or source.get("provider") or "").strip()
    if not raw:
        return None
    res = resolve_provider(raw)
    return str(res["provider_id"]) if res["status"] == "allowed" else None


def source_covers_date(source: Mapping[str, Any] | None, forecast_date: str | None) -> bool:
    """Return True iff a weather Source Entry explicitly covers forecast_date."""
    if not isinstance(source, Mapping) or not forecast_date:
        return False
    target = str(forecast_date)
    covered = source.get("covered_dates")
    if isinstance(covered, (list, tuple)) and target in {str(item) for item in covered}:
        return True
    for key in ("forecast_date", "date"):
        if source.get(key) and str(source.get(key)) == target:
            return True
    return False


def text_mentions_provider(text_lower: str, target_pid: str) -> bool:
    """Return True iff lowercase text mentions any >=2-char alias of target_pid."""
    aliases = provider_aliases(target_pid)
    return any(alias in text_lower for alias in aliases if len(alias) >= 2)


def weather_attempt_matches_failed_provider(
    attempt: Mapping[str, Any],
    target_pid: str,
    day_date_str: str,
) -> bool:
    """Return True iff a weather_attempts entry records a failed attempt for target_pid on day_date_str."""
    raw = str(
        attempt.get("provider_id")
        or attempt.get("provider")
        or attempt.get("tool")
        or attempt.get("source")
        or ""
    ).strip()
    if not raw:
        return False
    attempt_date = attempt.get("date") or attempt.get("forecast_date")
    if attempt_date and str(attempt_date) != day_date_str:
        return False
    status = str(attempt.get("status") or "").strip().lower()
    if status in {"", "success", "exact", "ok", "complete"}:
        return False
    if resolve_provider(raw).get("provider_id") == target_pid:
        return True
    return text_mentions_provider(raw.lower(), target_pid)


def risk_mentions_provider_groups(
    risk: Mapping[str, Any],
    required_provider_groups: Sequence[tuple[str, ...]],
) -> bool:
    """Return True iff a Risk Entry's title/details mentions at least one provider from each required group."""
    text = f"{risk.get('title', '')} {risk.get('details', '')}".lower()
    return all(any(text_mentions_provider(text, pid) for pid in group) for group in required_provider_groups)


def list_providers(
    *,
    region: str | None = None,
    capability: str | None = None,
    include_blacklisted: bool = True,
) -> dict[str, Any]:
    providers = []
    for entry in PROVIDER_REGISTRY.values():
        if region and region not in entry["regions"]:
            continue
        if capability and capability not in entry["capabilities"]:
            continue
        providers.append(entry)

    blacklisted = (
        [
            {
                "provider_id": item["provider_id"],
                "aliases": item["aliases"],
                "reason": item["reason"],
            }
            for item in BLACKLISTED_PROVIDERS.values()
        ]
        if include_blacklisted
        else []
    )
    return {
        "schema_version": "provider_registry.v1",
        "filters": {"region": region, "capability": capability},
        "providers": providers,
        "blacklisted": blacklisted,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list", action="store_true", help="list registered and blacklisted providers")
    mode.add_argument("--check", metavar="PROVIDER", help="check a provider name or ID")
    parser.add_argument("--region", choices=list(VALID_REGIONS), help="filter or validate travel region")
    parser.add_argument("--capability", help="filter or validate provider capability")
    parser.add_argument("--jurisdiction", help="optional ISO-3166-1 alpha-2 jurisdiction for --check")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    args = parser.parse_args(argv)

    if args.list:
        payload = list_providers(region=args.region, capability=args.capability)
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(f"Approved providers ({len(payload['providers'])}):")
            for item in payload["providers"]:
                attr = f" | attribution: {item['attribution_required']}" if item["attribution_required"] else ""
                print(
                    f"  - {item['provider_id']} ({item['display_name']}) "
                    f"[{', '.join(item['regions'])}] ({', '.join(item['capabilities'])}){attr}"
                )
            print(f"\nBlacklisted providers ({len(payload['blacklisted'])}):")
            for item in payload["blacklisted"]:
                print(f"  - {item['provider_id']}: {item['reason']}")
        return 0

    result = check_provider(
        args.check,
        region=args.region,
        capability=args.capability,
        jurisdiction=args.jurisdiction,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        status_label = "ALLOWED" if result["allowed"] else result["status"].upper()
        pid = result.get("provider_id") or "<none>"
        print(f"{args.check} -> {status_label} (provider_id={pid})")
        if result.get("attribution_required"):
            print(f"  attribution_required: {result['attribution_required']}")
        if result.get("reason"):
            print(f"  reason: {result['reason']}")
    return 0 if result["allowed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
