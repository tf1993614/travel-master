#!/usr/bin/env python3
"""Modular M2 overseas and cross-border validation helpers (ADR-0001..0005 / Issue #29).

Imported by `scripts/validate_trip_bundle.py` to keep every validation routine
focused, single-responsibility, and well under the repository function-length ratchet.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
import re
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from driving_rules_registry import (
    SPEED_UNITS,
    TRAFFIC_SIDES,
    evaluate_route_driving,
    is_mandatory_vignette_jurisdiction,
    traffic_side_for_jurisdiction,
)
from provider_registry import check_provider, resolve_provider
from trip_bundle_v2 import (
    DRIVING_ELIGIBILITY_STATUSES,
    DRIVING_MODES,
    HMT_JURISDICTIONS,
    RISK_CODES_SELF_TRANSFER,
    RISK_CROSS_BORDER_RENTAL_AUTHORIZATION,
    RISK_DRIVER_LICENSE_JURISDICTION_ASSUMED,
    RISK_OVERSEAS_POI_UNVERIFIED,
    RISK_PASSPORT_JURISDICTION_ASSUMED,
    RISK_RESTRICTED_DRIVING_ZONE,
    RISK_TOLL_ESTIMATE_UNVERIFIED,
    RISK_TRAFFIC_SIDE_SWITCH,
    RISK_TRANSIT_VISA_REQUIRED,
    RISK_UNVERIFIED_FARE_RULES,
    RISK_VIGNETTE_REQUIRED,
    SCHENGEN_JURISDICTIONS,
    TOLL_STATUSES_V2,
    TRAVEL_REGIONS,
    TRAVEL_REGION_MAINLAND,
    TRAVEL_REGION_OVERSEAS,
    derive_travel_regions,
    parse_decimal,
    parse_iso_to_utc,
    parse_money,
    resolve_leg_border_crossing_type,
    travel_region_for_jurisdiction,
    validate_currency,
    validate_jurisdiction,
    validate_timezone,
)

NON_PRICING_TOLL_PROVIDERS = frozenset({"tomtom_maps", "geoapify", "openrouteservice", "mapbox"})
_TOLL_POSITIVE_MARKERS = (
    "tollway",
    "tollways",
    "toll road",
    "toll_road",
    "has_tolls",
    "péage",
    "peage",
    "autostrada",
    "autopista",
    "收费公路",
    "收费高速",
    "含收费路段",
    "经过收费",
    "高速收费",
    "vignette",
)
_TOLL_NEGATIVE_MARKERS = (
    "no toll",
    "no_tolls",
    "toll-free",
    "toll free",
    "无收费",
    "不收费",
    "免过路费",
    "免费高速",
)
ENTRY_ADVISORY_SCOPES = frozenset({"destination", "hmt_crossing", "schengen_area", "transit"})
ENTRY_VERIFICATION_STATUSES = frozenset({"official_source_checked", "unverified_requires_check"})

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
_DISCLAIMER_OFFICIAL_TOKENS = (
    "官网",
    "官方",
    "使领馆",
    "大使馆",
    "领事馆",
    "移民局",
    "出入境",
    "领事",
    "official",
    "embassy",
    "consulate",
    "immigration",
    "government",
    "portal",
)
_DISCLAIMER_CARRIER_TOKENS = (
    "航司",
    "承运",
    "航空公司",
    "airline",
    "carrier",
    "timatic",
)
_UNCONDITIONAL_VISAFREE_PHRASES = (
    "免签可直接入境",
    "免签直接入境",
    "可直接免签入境",
    "直接免签入境",
    "免签直入",
    "保证免签",
    "确保免签",
    "无需提前核验",
    "guaranteed visa-free",
    "visa-free entry guaranteed",
)


def make_warning(
    code: str,
    details: str,
    *,
    day_index: int | None = None,
    severity: str = "medium",
) -> dict[str, Any]:
    return {
        "code": code,
        "day_index": day_index,
        "severity": severity,
        "details": details,
    }


def source_provider_raw(src: dict[str, Any] | None) -> str:
    if not isinstance(src, dict):
        return ""
    return str(src.get("provider_id") or src.get("provider") or "").strip()


def resolved_provider_id(source_by_id: dict[str, dict[str, Any]], source_id: str | None) -> str | None:
    if not source_id:
        return None
    src = source_by_id.get(str(source_id))
    raw = source_provider_raw(src)
    if not raw:
        return None
    res = resolve_provider(raw)
    return str(res["provider_id"]) if res["status"] == "allowed" else None


def source_allowed_for_regions(
    src: dict[str, Any] | None,
    regions: list[str],
    capabilities: tuple[str, ...],
    *,
    jurisdictions: list[str] | None = None,
) -> tuple[bool, str | None]:
    raw_prov = source_provider_raw(src)
    if not raw_prov:
        return False, "source has empty provider"
    eff_regions = regions or [TRAVEL_REGION_MAINLAND]
    eff_jurs = jurisdictions or [None]
    last_reason: str | None = None
    for cap in capabilities:
        cap_ok = True
        for reg in eff_regions:
            for jur in eff_jurs:
                res = check_provider(raw_prov, region=reg, capability=cap, jurisdiction=jur)
                if not res["allowed"]:
                    cap_ok = False
                    last_reason = res.get("reason")
                    break
            if not cap_ok:
                break
        if cap_ok:
            return True, None
    return False, last_reason or f"provider {raw_prov!r} not allowed for {eff_regions} / {capabilities}"


def has_scoped_risk(
    risks: list[dict[str, Any]],
    code: str,
    *,
    option_id: str | None = None,
    vehicle_id: str | None = None,
    leg_id: str | None = None,
    route_id: str | None = None,
    ticket_id: str | None = None,
    hotel_id: str | None = None,
) -> bool:
    for risk in risks:
        if not isinstance(risk, dict):
            continue
        if risk.get("code") != code:
            continue
        if option_id and risk.get("option_id") and str(risk["option_id"]) != option_id:
            continue
        if vehicle_id and risk.get("vehicle_id") and str(risk["vehicle_id"]) != vehicle_id:
            continue
        if leg_id and risk.get("leg_id") and str(risk["leg_id"]) != leg_id:
            continue
        if route_id and risk.get("route_id") and str(risk["route_id"]) != route_id:
            continue
        if ticket_id and risk.get("ticket_id") and str(risk["ticket_id"]) != ticket_id:
            continue
        if hotel_id and risk.get("hotel_id") and str(risk["hotel_id"]) != hotel_id:
            continue
        return True
    return False


def extract_route_jurisdictions(
    route: dict[str, Any],
    linked_legs: list[dict[str, Any]] | None = None,
) -> list[str]:
    jurs: list[str] = []

    def _add(raw_jur: Any) -> None:
        if not raw_jur:
            return
        try:
            code = validate_jurisdiction(raw_jur)
        except ValueError:
            return
        if code not in jurs:
            jurs.append(code)

    for place in (route.get("origin"), route.get("destination")):
        if isinstance(place, dict):
            _add(place.get("jurisdiction"))
    for raw_extra in route.get("transit_jurisdictions") or []:
        _add(raw_extra)
    for leg in linked_legs or []:
        if not isinstance(leg, dict):
            continue
        for place in (leg.get("origin"), leg.get("destination")):
            if isinstance(place, dict):
                _add(place.get("jurisdiction"))
    return jurs


def effective_route_travel_regions(
    route: dict[str, Any],
    default_regions: list[str],
    linked_legs: list[dict[str, Any]] | None = None,
) -> list[str]:
    """Derive route Travel Regions, unioning explicit travel_regions with place/transit jurisdictions."""
    regions_set: set[str] = set()
    raw = route.get("travel_regions")
    if isinstance(raw, list):
        for item in raw:
            if item in TRAVEL_REGIONS:
                regions_set.add(str(item))
    for jur in extract_route_jurisdictions(route, linked_legs=linked_legs):
        regions_set.add(travel_region_for_jurisdiction(jur))
    if regions_set:
        return [r for r in TRAVEL_REGIONS if r in regions_set]
    return default_regions or [TRAVEL_REGION_MAINLAND]


def _check_12306_rail_endpoints(
    prefix: str,
    src_id: str,
    src: dict[str, Any],
    endpoint_jurs: list[str],
    regions: list[str],
    errors: list[str],
) -> None:
    res = resolve_provider(source_provider_raw(src))
    if res["status"] != "allowed" or res["provider_id"] != "12306":
        return
    if endpoint_jurs:
        if "CN" not in endpoint_jurs:
            errors.append(
                f"{prefix}.source_id ({src_id}): provider '12306' cannot endorse pure-overseas rail "
                f"without a Mainland China (CN) endpoint (got endpoints: {', '.join(endpoint_jurs)})"
            )
    elif "mainland_china" not in regions:
        errors.append(
            f"{prefix}.source_id ({src_id}): provider '12306' cannot endorse pure-overseas rail "
            f"(travel_regions={regions})"
        )


def validate_routes_governance(
    bundle: dict[str, Any],
    source_by_id: dict[str, dict[str, Any]],
    trip_regions_clean: list[str],
    risks: list[dict[str, Any]],
    errors: list[str],
    warnings: list[dict[str, Any]],
    *,
    legs_by_route: dict[str, list[dict[str, Any]]] | None = None,
) -> None:
    """Validate routes[] provider region/capability/jurisdiction gates and toll_status structure."""
    for route in bundle.get("routes") or []:
        if not isinstance(route, dict):
            continue
        r_id = str(route.get("id") or "<unknown>")
        rprefix = f"routes[{r_id}]"
        r_mode = str(route.get("mode") or "")
        if not route.get("id"):
            errors.append(f"{rprefix}.id is required")
        r_sid = route.get("source_id")
        if not r_sid:
            errors.append(f"{rprefix}.source_id is required")

        linked_legs = (legs_by_route or {}).get(r_id)
        r_jurs = extract_route_jurisdictions(route, linked_legs=linked_legs)
        r_regions = effective_route_travel_regions(route, trip_regions_clean, linked_legs=linked_legs)

        raw_regions = route.get("travel_regions")
        if isinstance(raw_regions, list) and raw_regions and r_jurs:
            derived = [
                r
                for r in TRAVEL_REGIONS
                if r in {travel_region_for_jurisdiction(j) for j in r_jurs}
            ]
            missing = [r for r in derived if r not in raw_regions]
            if missing:
                errors.append(
                    f"{rprefix}.travel_regions is missing derived region(s) from route places: "
                    + ", ".join(missing)
                )

        if r_sid and str(r_sid) in source_by_id:
            src = source_by_id[str(r_sid)]
            if r_mode in ("driving", "rental_car", "walking"):
                ok, reason = source_allowed_for_regions(
                    src, r_regions, ("maps_routing",), jurisdictions=r_jurs or None
                )
                if not ok:
                    errors.append(f"{rprefix}.source_id ({r_sid}): {reason}")
            elif r_mode in ("public_transit", "transit"):
                ok, reason = source_allowed_for_regions(
                    src, r_regions, ("transit", "rail", "maps_routing", "reference"), jurisdictions=r_jurs or None
                )
                if not ok:
                    errors.append(f"{rprefix}.source_id ({r_sid}): {reason}")
            elif r_mode == "rail":
                ok, reason = source_allowed_for_regions(
                    src, r_regions, ("rail", "transit"), jurisdictions=r_jurs or None
                )
                if not ok:
                    errors.append(f"{rprefix}.source_id ({r_sid}): {reason}")
                else:
                    _check_12306_rail_endpoints(rprefix, str(r_sid), src, r_jurs, r_regions, errors)
            elif r_mode in ("taxi_rideshare", "coach", "ferry"):
                ok, reason = source_allowed_for_regions(
                    src, r_regions, ("maps_routing", "transit", "rail", "reference"), jurisdictions=r_jurs or None
                )
                if not ok:
                    errors.append(f"{rprefix}.source_id ({r_sid}): {reason}")

        if r_mode in DRIVING_MODES:
            _validate_route_toll_structure(route, rprefix, r_sid, source_by_id, errors)
            _validate_non_pricing_route_tolls(route, rprefix, r_id, r_sid, r_jurs, source_by_id, risks, errors, warnings)


def _validate_route_toll_structure(
    route: dict[str, Any],
    rprefix: str,
    r_sid: Any,
    source_by_id: dict[str, dict[str, Any]],
    errors: list[str],
) -> None:
    toll_status = str(route.get("toll_status") or "")
    if toll_status not in TOLL_STATUSES_V2:
        errors.append(
            f"{rprefix}.toll_status must be one of: confirmed_zero, missing_estimate, pass_covered, provided"
        )
    elif toll_status == "provided":
        if route.get("toll") is None:
            errors.append(f"{rprefix}.toll is required when toll_status is provided")
        else:
            try:
                t_amt, _t_cur = parse_money(route["toll"])
                if t_amt == 0:
                    s_details = str(source_by_id.get(str(r_sid), {}).get("details") or "").lower()
                    if any(
                        m in s_details
                        for m in ("did not include toll", "missing toll", "未返回", "未包含", "未提供")
                    ):
                        errors.append(
                            f"{rprefix}.toll=0 conflicts with missing-toll source details; "
                            "use toll_status='missing_estimate' or 'confirmed_zero'"
                        )
            except ValueError as exc:
                errors.append(f"{rprefix}.toll: {exc}")
    elif toll_status == "confirmed_zero" and route.get("toll") is not None:
        try:
            t_amt, _t_cur = parse_money(route["toll"])
            if t_amt != 0:
                errors.append(f"{rprefix}.toll must be 0 when toll_status is confirmed_zero")
        except ValueError as exc:
            errors.append(f"{rprefix}.toll: {exc}")
    elif toll_status == "pass_covered" and not route.get("pass_id"):
        errors.append(f"{rprefix}.pass_id is required when toll_status is pass_covered")


def _route_indicates_tolls(route: dict[str, Any], src: dict[str, Any], route_jurs: list[str] | None = None) -> bool:
    if route.get("has_tolls") is True:
        return True
    if route.get("has_tolls") is False:
        return False
    if route.get("toll_roads") is True or bool(route.get("tollways")):
        return True
    text = f"{src.get('details', '')} {route.get('summary', '')} {route.get('notes', '')}".lower()
    has_pos = any(tok in text for tok in _TOLL_POSITIVE_MARKERS)
    has_neg = any(tok in text for tok in _TOLL_NEGATIVE_MARKERS)
    if has_neg and not has_pos:
        return False
    if has_pos:
        return True
    if route.get("uses_motorway") is not False and route_jurs:
        dist = float(route.get("distance_km") or 0)
        if dist >= 30 and any(is_mandatory_vignette_jurisdiction(j) for j in route_jurs):
            return True
    return False


def _validate_non_pricing_route_tolls(
    route: dict[str, Any],
    rprefix: str,
    r_id: str,
    r_sid: Any,
    r_jurs: list[str],
    source_by_id: dict[str, dict[str, Any]],
    risks: list[dict[str, Any]],
    errors: list[str],
    warnings: list[dict[str, Any]],
) -> None:
    if not r_sid or str(r_sid) not in source_by_id:
        return
    r_pid = resolved_provider_id(source_by_id, str(r_sid))
    if r_pid not in NON_PRICING_TOLL_PROVIDERS:
        return

    src = source_by_id[str(r_sid)]
    has_tolls = _route_indicates_tolls(route, src, route_jurs=r_jurs)
    toll_status = str(route.get("toll_status") or "")

    if has_tolls and toll_status == "confirmed_zero":
        errors.append(
            f"{rprefix} uses non-pricing map provider {r_pid!r} on a tolled route and cannot set "
            f"toll_status='confirmed_zero'; use 'missing_estimate' or 'pass_covered' with risk '{RISK_TOLL_ESTIMATE_UNVERIFIED}'"
        )
        return

    if has_tolls and toll_status == "provided":
        toll_sid = route.get("toll_source_id")
        toll_pid = resolved_provider_id(source_by_id, str(toll_sid)) if toll_sid else None
        if not toll_sid or toll_pid is None or toll_pid in NON_PRICING_TOLL_PROVIDERS:
            errors.append(
                f"{rprefix} uses non-pricing map provider {r_pid!r} on a tolled route and cannot claim "
                f"toll_status='provided' without a separate pricing/official toll_source_id; use 'missing_estimate' "
                f"or 'pass_covered' with risk '{RISK_TOLL_ESTIMATE_UNVERIFIED}'"
            )
        return

    if toll_status == "missing_estimate" or (has_tolls and toll_status == "pass_covered"):
        if not has_scoped_risk(risks, RISK_TOLL_ESTIMATE_UNVERIFIED, route_id=r_id):
            errors.append(
                f"{rprefix} uses non-pricing map provider {r_pid!r} (toll_status={toll_status!r}) "
                f"and requires '{RISK_TOLL_ESTIMATE_UNVERIFIED}' in risks[]"
            )
        else:
            warnings.append(
                make_warning(
                    RISK_TOLL_ESTIMATE_UNVERIFIED,
                    f"路线 {r_id} 使用非计费地图源 {r_pid}（toll_status={toll_status}），过路费未由计费源精确核算，"
                    f"已按 {RISK_TOLL_ESTIMATE_UNVERIFIED} 降级留痕。",
                    day_index=None,
                    severity="medium",
                )
            )


def validate_hotels_poi_governance(
    hotels_list: list[dict[str, Any]],
    daily_plans: list[dict[str, Any]],
    trip: dict[str, Any],
    trip_regions_clean: list[str],
    source_by_id: dict[str, dict[str, Any]],
    risks: list[dict[str, Any]],
    infer_hotel_region_fn: Any,
    errors: list[str],
    warnings: list[dict[str, Any]],
) -> None:
    """Validate hotels[].poi_source_id across regions plus keyless Overseas hotel POI degradation."""
    for hotel in hotels_list:
        h_id = str(hotel.get("id") or "<unknown>")
        hprefix = f"hotels[{h_id}]"
        h_region = infer_hotel_region_fn(hotel, daily_plans, trip, trip_regions_clean)
        poi_sid = hotel.get("poi_source_id")
        h_sid = hotel.get("source_id")

        if h_region == TRAVEL_REGION_MAINLAND:
            if not poi_sid:
                errors.append(f"{hprefix}.poi_source_id is required for Mainland China lodging POI confirmation")
            elif str(poi_sid) in source_by_id:
                ok, reason = source_allowed_for_regions(source_by_id[str(poi_sid)], [TRAVEL_REGION_MAINLAND], ("poi",))
                if not ok:
                    errors.append(f"{hprefix}.poi_source_id ({poi_sid}): {reason}")
            continue

        if poi_sid:
            target_regions = [h_region] if h_region else trip_regions_clean
            if str(poi_sid) in source_by_id:
                ok, reason = source_allowed_for_regions(source_by_id[str(poi_sid)], target_regions, ("poi",))
                if not ok:
                    errors.append(f"{hprefix}.poi_source_id ({poi_sid}): {reason}")
            if h_sid and str(h_sid) in source_by_id:
                ok_src, reason_src = source_allowed_for_regions(
                    source_by_id[str(h_sid)], target_regions, ("hotels", "reference")
                )
                if not ok_src:
                    errors.append(f"{hprefix}.source_id ({h_sid}): {reason_src}")
            continue

        # Keyless Overseas hotel omitting poi_source_id
        if h_region == TRAVEL_REGION_OVERSEAS or (h_region is None and TRAVEL_REGION_OVERSEAS in trip_regions_clean):
            booking_ok = False
            if h_sid and str(h_sid) in source_by_id:
                booking_ok, reason = source_allowed_for_regions(
                    source_by_id[str(h_sid)], [TRAVEL_REGION_OVERSEAS], ("hotels", "reference")
                )
                if not booking_ok:
                    errors.append(
                        f"{hprefix}.source_id ({h_sid}) cannot back keyless Overseas hotel omitting poi_source_id: {reason}"
                    )
            if not has_scoped_risk(risks, RISK_OVERSEAS_POI_UNVERIFIED, hotel_id=h_id):
                errors.append(
                    f"{hprefix} is an Overseas hotel omitting poi_source_id and requires "
                    f"'{RISK_OVERSEAS_POI_UNVERIFIED}' in risks[]"
                )
            elif booking_ok:
                warnings.append(
                    make_warning(
                        RISK_OVERSEAS_POI_UNVERIFIED,
                        f"境外酒店 {h_id} 在无境外地图 Key 条件下省略 poi_source_id，已凭预订/快照来源 {h_sid} "
                        f"与风险项 {RISK_OVERSEAS_POI_UNVERIFIED} 降级留痕。",
                        day_index=None,
                        severity="medium",
                    )
                )


def validate_tickets_governance(
    tickets_by_id: dict[str, dict[str, Any]],
    source_by_id: dict[str, dict[str, Any]],
    trip_regions_clean: list[str],
    primary_legs: list[dict[str, Any]],
    risks: list[dict[str, Any]],
    errors: list[str],
    warnings: list[dict[str, Any]],
    *,
    legs_by_ticket: dict[str, list[dict[str, Any]]] | None = None,
) -> None:
    """Validate tickets[] provider governance (incl. 12306 pure-overseas rail block) and fare-rule warnings."""
    primary_ticket_to_day: dict[str, int] = {}
    for leg in primary_legs:
        if leg.get("ticket_id") and leg.get("day_index") not in (None, ""):
            primary_ticket_to_day.setdefault(str(leg["ticket_id"]), int(leg["day_index"]))

    for t_id, tkt in tickets_by_id.items():
        tprefix = f"tickets[{t_id}]"
        if tkt.get("provider"):
            p_res = resolve_provider(str(tkt["provider"]))
            if p_res["status"] == "blacklisted":
                errors.append(
                    f"{tprefix}.provider uses blacklisted provider {p_res['provider_id']!r}: {p_res['reason']}"
                )

        t_places = [
            p
            for p in (tkt.get("origin_hub"), tkt.get("destination_hub"))
            if isinstance(p, dict) and p.get("jurisdiction")
        ]
        if not t_places:
            for lg in (legs_by_ticket or {}).get(t_id, []):
                for p in (lg.get("origin"), lg.get("destination")):
                    if isinstance(p, dict) and p.get("jurisdiction"):
                        t_places.append(p)
        ep_jurs: list[str] = []
        for p in t_places:
            try:
                j = validate_jurisdiction(p["jurisdiction"])
                if j not in ep_jurs:
                    ep_jurs.append(j)
            except ValueError:
                pass
        try:
            t_regions = derive_travel_regions(t_places) if t_places else trip_regions_clean
        except ValueError:
            t_regions = trip_regions_clean

        t_sid = tkt.get("source_id")
        t_type = str(tkt.get("transport_type") or "").strip().lower()
        ticket_caps: tuple[str, ...] | None = None
        if t_type == "flight":
            ticket_caps = ("flights",)
        elif t_type == "rail":
            ticket_caps = ("rail",)
        elif t_type in ("ferry", "coach", "transit_pass", "public_transit"):
            ticket_caps = ("transit", "rail", "reference")

        if not t_sid:
            errors.append(f"{tprefix}.source_id is required")
        elif str(t_sid) in source_by_id and ticket_caps is not None:
            src = source_by_id[str(t_sid)]
            ok, reason = source_allowed_for_regions(src, t_regions, ticket_caps)
            if not ok:
                errors.append(f"{tprefix} ({t_type}).source_id ({t_sid}): {reason}")
            elif t_type == "rail":
                _check_12306_rail_endpoints(tprefix, str(t_sid), src, ep_jurs, t_regions, errors)

        f_sid = tkt.get("fare_source_id")
        if f_sid and str(f_sid) in source_by_id:
            fare_src = source_by_id[str(f_sid)]
            fare_caps = ticket_caps or ("transit", "rail", "flights", "reference")
            ok_fare, reason_fare = source_allowed_for_regions(fare_src, t_regions, fare_caps)
            if not ok_fare:
                errors.append(f"{tprefix} ({t_type or 'ticket'}).fare_source_id ({f_sid}): {reason_fare}")
            elif t_type == "rail":
                _check_12306_rail_endpoints(tprefix, str(f_sid), fare_src, ep_jurs, t_regions, errors)

        if t_type == "rail" and tkt.get("provider"):
            prov_res = resolve_provider(str(tkt["provider"]))
            if prov_res["status"] == "allowed" and prov_res["provider_id"] == "12306":
                if (ep_jurs and "CN" not in ep_jurs) or (not ep_jurs and "mainland_china" not in t_regions):
                    errors.append(
                        f"{tprefix}.provider ('12306') cannot endorse pure-overseas rail without a Mainland China (CN) endpoint"
                    )

        if t_type == "flight":
            fd = tkt.get("flight_details") if isinstance(tkt.get("flight_details"), dict) else {}
            rcp = fd.get("refund_change_policy") if isinstance(fd.get("refund_change_policy"), dict) else {}
            if str(rcp.get("status") or "").strip().lower() == "unverified":
                if not has_scoped_risk(risks, RISK_UNVERIFIED_FARE_RULES, ticket_id=t_id):
                    warnings.append(
                        make_warning(
                            RISK_UNVERIFIED_FARE_RULES,
                            f"航班 {t_id} 退改签规则状态为 unverified，且 risks[] 缺少 {RISK_UNVERIFIED_FARE_RULES} 风险提示。",
                            day_index=primary_ticket_to_day.get(t_id),
                            severity="medium",
                        )
                    )


def validate_fx_rates(
    bundle: dict[str, Any],
    source_by_id: dict[str, dict[str, Any]],
    errors: list[str],
) -> None:
    """Validate fx_rates[] currency codes, positive rate, rate_date, retrieved_at, and FX source."""
    raw_fx = bundle.get("fx_rates")
    if raw_fx is None:
        return
    if not isinstance(raw_fx, list):
        errors.append("fx_rates must be a list")
        return

    for idx, entry in enumerate(raw_fx, start=1):
        prefix = f"fx_rates[{idx}]"
        if not isinstance(entry, dict):
            errors.append(f"{prefix} must be an object")
            continue

        base_cur: str | None = None
        quote_cur: str | None = None
        if entry.get("base") in (None, ""):
            errors.append(f"{prefix}.base is required")
        else:
            try:
                base_cur = validate_currency(entry["base"])
            except ValueError as exc:
                errors.append(f"{prefix}.base: {exc}")

        if entry.get("quote") in (None, ""):
            errors.append(f"{prefix}.quote is required")
        else:
            try:
                quote_cur = validate_currency(entry["quote"])
            except ValueError as exc:
                errors.append(f"{prefix}.quote: {exc}")

        if entry.get("rate") in (None, ""):
            errors.append(f"{prefix}.rate is required")
        else:
            try:
                rate_val = parse_decimal(entry["rate"], field=f"{prefix}.rate")
                if rate_val <= 0:
                    errors.append(f"{prefix}.rate must be strictly positive, got {entry['rate']!r}")
                elif base_cur and quote_cur and base_cur == quote_cur and rate_val != Decimal("1"):
                    errors.append(f"{prefix}.rate must be 1 when base == quote ({base_cur})")
            except ValueError as exc:
                errors.append(str(exc))

        raw_date = entry.get("rate_date")
        if raw_date in (None, ""):
            errors.append(f"{prefix}.rate_date is required")
        else:
            try:
                date.fromisoformat(str(raw_date))
            except ValueError:
                errors.append(f"{prefix}.rate_date must be YYYY-MM-DD, got {raw_date!r}")

        raw_ts = entry.get("retrieved_at")
        if raw_ts in (None, ""):
            errors.append(f"{prefix}.retrieved_at is required")
        else:
            try:
                parse_iso_to_utc(str(raw_ts))
            except ValueError as exc:
                errors.append(f"{prefix}.retrieved_at: {exc}")

        fx_sid = entry.get("source_id")
        if not fx_sid:
            errors.append(f"{prefix}.source_id is required")
        elif str(fx_sid) in source_by_id:
            src = source_by_id[str(fx_sid)]
            res = check_provider(source_provider_raw(src), capability="fx")
            if not res["allowed"]:
                errors.append(f"{prefix}.source_id ({fx_sid}): {res.get('reason')}")


def validate_energy_pois_pool(
    bundle: dict[str, Any],
    routes_by_id: dict[str, dict[str, Any]],
    source_by_id: dict[str, dict[str, Any]],
    trip_regions_clean: list[str],
    errors: list[str],
) -> None:
    """Validate every top-level energy_pois[] entry against regional provider gates."""
    raw_pois = bundle.get("energy_pois")
    if raw_pois is None:
        return
    if not isinstance(raw_pois, list):
        errors.append("energy_pois must be a list")
        return

    for idx, poi in enumerate(raw_pois, start=1):
        if not isinstance(poi, dict):
            errors.append(f"energy_pois[{idx}] must be an object")
            continue
        pid = str(poi.get("id") or idx)
        prefix = f"energy_pois[{pid}]"

        poi_regions: list[str]
        if poi.get("jurisdiction"):
            try:
                poi_regions = [travel_region_for_jurisdiction(str(poi["jurisdiction"]))]
            except ValueError:
                poi_regions = trip_regions_clean
        elif poi.get("route_id") and str(poi["route_id"]) in routes_by_id:
            poi_regions = effective_route_travel_regions(routes_by_id[str(poi["route_id"])], trip_regions_clean)
        else:
            poi_regions = trip_regions_clean

        poi_sid = poi.get("source_id")
        if TRAVEL_REGION_OVERSEAS in poi_regions and not str(poi.get("local_name") or "").strip():
            errors.append(f"{prefix}.local_name is required for Overseas energy POIs")
        if poi_sid and str(poi_sid) in source_by_id:
            kind = str(poi.get("kind") or "").strip().lower()
            req_caps = ("ev_charging", "poi", "maps_routing") if kind == "charging_station" else ("poi", "maps_routing", "ev_charging")
            ok, reason = source_allowed_for_regions(source_by_id[str(poi_sid)], poi_regions, req_caps)
            if not ok:
                errors.append(f"{prefix}.source_id ({poi_sid}): {reason}")


def has_verified_date_line_ticket(
    primary_legs: list[dict[str, Any]],
    tickets_by_id: dict[str, dict[str, Any]],
    d_curr: date,
    d_next: date,
    expected_delta: int,
    *,
    curr_tz: str | None = None,
    next_tz: str | None = None,
) -> bool:
    """Verify date_line_crossing skip (+2) or repeat (0) against a real primary-option IDL ticket and day TZs."""
    curr_zi: ZoneInfo | None = None
    next_zi: ZoneInfo | None = None
    if curr_tz is not None or next_tz is not None:
        if not curr_tz or not next_tz:
            return False
        try:
            curr_zi = ZoneInfo(validate_timezone(curr_tz))
            next_zi = ZoneInfo(validate_timezone(next_tz))
        except ValueError:
            return False

    for leg in primary_legs:
        t_id = str(leg.get("ticket_id") or "")
        if not t_id:
            continue
        tkt = tickets_by_id.get(t_id)
        if not isinstance(tkt, dict):
            continue
        raw_dep = str(tkt.get("depart_at") or "").strip()
        raw_arr = str(tkt.get("arrive_at") or "").strip()
        if not raw_dep or not raw_arr:
            continue
        try:
            dep_dt = datetime.fromisoformat(raw_dep.replace("Z", "+00:00"))
            arr_dt = datetime.fromisoformat(raw_arr.replace("Z", "+00:00"))
        except ValueError:
            continue
        dep_off = dep_dt.utcoffset()
        arr_off = arr_dt.utcoffset()
        if dep_off is None or arr_off is None:
            continue
        if dep_dt.date() != d_curr or arr_dt.date() != d_next:
            continue
        if (arr_dt.date() - dep_dt.date()).days != expected_delta:
            continue
        elapsed_hours = (arr_dt.astimezone(ZoneInfo("UTC")) - dep_dt.astimezone(ZoneInfo("UTC"))).total_seconds() / 3600.0
        if not (0.0 < elapsed_hours < 36.0):
            continue
        offset_delta_hours = (arr_off - dep_off).total_seconds() / 3600.0
        if expected_delta == 2 and offset_delta_hours < 12.0:
            continue
        if expected_delta == 0 and offset_delta_hours > -12.0:
            continue
        if expected_delta not in (0, 2):
            continue

        if curr_zi is not None and next_zi is not None:
            curr_day_off = dep_dt.astimezone(curr_zi).utcoffset()
            next_day_off = arr_dt.astimezone(next_zi).utcoffset()
            if curr_day_off is None or next_day_off is None:
                continue
            day_tz_delta_hours = (next_day_off - curr_day_off).total_seconds() / 3600.0
            if expected_delta == 2 and day_tz_delta_hours < 12.0:
                continue
            if expected_delta == 0 and day_tz_delta_hours > -12.0:
                continue
            if abs((curr_day_off - dep_off).total_seconds()) > 4 * 3600:
                continue
            if abs((next_day_off - arr_off).total_seconds()) > 4 * 3600:
                continue
        return True
    return False


def validate_date_chain(
    daily_plans: list[dict[str, Any]],
    parsed_day_dates: list[date | None],
    start_date: date | None,
    end_date: date | None,
    primary_legs: list[dict[str, Any]],
    tickets_by_id: dict[str, dict[str, Any]],
    errors: list[str],
) -> None:
    """Validate daily_plans start/end grounding and strict bidirectional date_line_crossing transitions."""
    if start_date is not None and parsed_day_dates and parsed_day_dates[0] is not None:
        if parsed_day_dates[0] != start_date:
            errors.append(f"daily_plans[1].date ({parsed_day_dates[0]}) must match trip.start_date ({start_date})")
    if end_date is not None and parsed_day_dates and parsed_day_dates[-1] is not None:
        if parsed_day_dates[-1] != end_date:
            errors.append(
                f"daily_plans[{len(daily_plans)}].date ({parsed_day_dates[-1]}) must match trip.end_date ({end_date})"
            )

    if daily_plans:
        first_day = daily_plans[0]
        if first_day.get("date_gap_reason"):
            errors.append("daily_plans[1].date_gap_reason cannot be set on the first itinerary day")
        if first_day.get("date_repeat_reason"):
            errors.append("daily_plans[1].date_repeat_reason cannot be set on the first itinerary day")

    for idx in range(len(daily_plans) - 1):
        curr_day = daily_plans[idx]
        next_day = daily_plans[idx + 1]
        d_curr = parsed_day_dates[idx]
        d_next = parsed_day_dates[idx + 1]
        day_label = f"daily_plans[{idx + 2}]"
        gap_reason = next_day.get("date_gap_reason")
        repeat_reason = next_day.get("date_repeat_reason")

        if gap_reason and repeat_reason:
            errors.append(f"{day_label} cannot set both date_gap_reason and date_repeat_reason")
            continue
        if gap_reason not in (None, "", "date_line_crossing"):
            errors.append(f"{day_label}.date_gap_reason is invalid: {gap_reason!r}")
            continue
        if repeat_reason not in (None, "", "date_line_crossing"):
            errors.append(f"{day_label}.date_repeat_reason is invalid: {repeat_reason!r}")
            continue
        if d_curr is None or d_next is None:
            continue

        delta_days = (d_next - d_curr).days
        if delta_days == 1:
            if gap_reason:
                errors.append(
                    f"{day_label}.date_gap_reason={gap_reason!r} cannot be used on normal +1 day progression"
                )
            if repeat_reason:
                errors.append(
                    f"{day_label}.date_repeat_reason={repeat_reason!r} cannot be used on normal +1 day progression"
                )
            continue

        if delta_days == 2 and gap_reason == "date_line_crossing" and not repeat_reason:
            if has_verified_date_line_ticket(
                primary_legs,
                tickets_by_id,
                d_curr,
                d_next,
                expected_delta=2,
                curr_tz=str(curr_day.get("timezone") or ""),
                next_tz=str(next_day.get("timezone") or ""),
            ):
                continue
        if delta_days == 0 and repeat_reason == "date_line_crossing" and not gap_reason:
            if has_verified_date_line_ticket(
                primary_legs,
                tickets_by_id,
                d_curr,
                d_next,
                expected_delta=0,
                curr_tz=str(curr_day.get("timezone") or ""),
                next_tz=str(next_day.get("timezone") or ""),
            ):
                continue

        errors.append(
            f"{day_label}.date ({d_next}) has invalid date progression from "
            f"daily_plans[{idx + 1}].date ({d_curr}) (delta={delta_days} day(s)); "
            "date_line_crossing requires matching primary-option cross-IDL ticket timestamps and adjacent day timezones"
        )


def _is_valid_http_url(raw_url: Any) -> bool:
    text = str(raw_url or "").strip()
    if not text:
        return False
    parsed = urlparse(text)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc) and "." in parsed.netloc


def is_official_portal_url(raw_url: Any) -> bool:
    """Return True when URL points to a recognized official government, embassy, immigration, or carrier portal."""
    text = str(raw_url or "").strip()
    if not _is_valid_http_url(text):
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


def _requires_travel_prep(
    trip: dict[str, Any],
    trip_regions_clean: list[str],
    applicable_options: list[dict[str, Any]],
) -> bool:
    if TRAVEL_REGION_OVERSEAS in trip_regions_clean:
        return True
    trip_bc = trip.get("border_crossing")
    if isinstance(trip_bc, dict) and str(trip_bc.get("type") or "none").strip().lower() != "none":
        return True
    for opt in applicable_options:
        opt_bc = opt.get("border_crossing")
        if isinstance(opt_bc, dict) and str(opt_bc.get("type") or "none").strip().lower() != "none":
            return True
        for leg in opt.get("legs") or []:
            if isinstance(leg, dict) and resolve_leg_border_crossing_type(leg) != "none":
                return True
    return False


def _has_passport_assumed_risk(risks: list[dict[str, Any]]) -> bool:
    for risk in risks:
        if not isinstance(risk, dict):
            continue
        code = str(risk.get("code") or "").strip().lower()
        if code == RISK_PASSPORT_JURISDICTION_ASSUMED:
            return True
        text = f"{code} {risk.get('title', '')} {risk.get('details', '')}".lower()
        has_doc = any(k in text for k in ("护照", "passport", "passport_jurisdiction"))
        has_assump = any(k in text for k in ("假设", "推定", "默认", "assumed", "inferred", "出发地"))
        if has_doc and has_assump:
            return True
    return False


def _has_transit_visa_risk(risks: list[dict[str, Any]]) -> bool:
    for risk in risks:
        if not isinstance(risk, dict):
            continue
        code = str(risk.get("code") or "").strip().lower()
        if code in {
            RISK_TRANSIT_VISA_REQUIRED,
            "self_transfer_transit_visa",
            "cross_airport_transit_visa",
            "transit_visa",
        }:
            return True
        sev = str(risk.get("severity") or "").strip().lower()
        text = f"{code} {risk.get('title', '')} {risk.get('details', '')}".lower()
        has_transit_kw = any(
            kw in text
            for kw in (
                "过境签",
                "中转签",
                "提行李入境",
                "入境提取",
                "跨机场",
                "transit visa",
                "cross-airport",
                "cross airport",
                "re-check",
                "recheck baggage",
                "immigration clearance",
            )
        )
        if has_transit_kw and (code in RISK_CODES_SELF_TRANSFER or sev in {"high", "critical"}):
            return True
    return False


def _collect_third_country_transits(
    applicable_options: list[dict[str, Any]],
    tickets_by_id: dict[str, dict[str, Any]],
    option_connected_legs: dict[str, dict[int, int | None]],
    origin_jur: str | None,
    dest_jurs: list[str],
) -> tuple[list[str], list[tuple[str, str]]]:
    endpoint_jurs = set(dest_jurs)
    if origin_jur:
        endpoint_jurs.add(origin_jur)
    transit_jurs: list[str] = []
    risky_transits: list[tuple[str, str]] = []

    def _record(jur_raw: Any, *, is_self_transfer: bool = False, is_cross_airport: bool = False) -> None:
        if not jur_raw:
            return
        try:
            jur = validate_jurisdiction(jur_raw)
        except ValueError:
            return
        if jur in endpoint_jurs:
            return
        if jur not in transit_jurs:
            transit_jurs.append(jur)
        if is_self_transfer:
            pair = (jur, "self-transfer")
            if pair not in risky_transits:
                risky_transits.append(pair)
        if is_cross_airport:
            pair = (jur, "cross-airport")
            if pair not in risky_transits:
                risky_transits.append(pair)

    for opt in applicable_options:
        opt_id = str(opt.get("id") or "")
        legs = [lg for lg in (opt.get("legs") or []) if isinstance(lg, dict)]
        conn_map = option_connected_legs.get(opt_id, {})

        # 1. Connected legs intermediate hubs
        for idx in conn_map:
            if idx <= 0 or idx >= len(legs):
                continue
            prev_leg, curr_leg = legs[idx - 1], legs[idx]
            prev_tkt = tickets_by_id.get(str(prev_leg.get("ticket_id") or "")) or {}
            curr_tkt = tickets_by_id.get(str(curr_leg.get("ticket_id") or "")) or {}
            arr_hub = prev_tkt.get("destination_hub") if isinstance(prev_tkt.get("destination_hub"), dict) else prev_leg.get("destination")
            dep_hub = curr_tkt.get("origin_hub") if isinstance(curr_tkt.get("origin_hub"), dict) else curr_leg.get("origin")
            conn = curr_leg.get("connection") if isinstance(curr_leg.get("connection"), dict) else {}
            is_st = conn.get("is_self_transfer") is True
            arr_code = str((arr_hub or {}).get("code") or "").strip().upper() if isinstance(arr_hub, dict) else ""
            dep_code = str((dep_hub or {}).get("code") or "").strip().upper() if isinstance(dep_hub, dict) else ""
            both_flights = str(prev_leg.get("mode") or "") == "flight" and str(curr_leg.get("mode") or "") == "flight"
            is_xa = conn.get("cross_airport") is True or (both_flights and bool(arr_code and dep_code and arr_code != dep_code))
            for hub in (arr_hub, dep_hub):
                if isinstance(hub, dict) and hub.get("jurisdiction"):
                    _record(hub["jurisdiction"], is_self_transfer=is_st, is_cross_airport=is_xa)

        # 2. Multi-segment single tickets
        for leg in legs:
            tkt = tickets_by_id.get(str(leg.get("ticket_id") or ""))
            if not isinstance(tkt, dict):
                continue
            fd = tkt.get("flight_details") if isinstance(tkt.get("flight_details"), dict) else {}
            is_st = fd.get("is_self_transfer") is True
            fd_xa = fd.get("cross_airport_transfer") is True
            for raw_tj in fd.get("transit_jurisdictions") or []:
                _record(raw_tj, is_self_transfer=is_st, is_cross_airport=fd_xa)
            segments = fd.get("segments")
            if isinstance(segments, list) and len(segments) >= 2:
                for s_idx in range(len(segments) - 1):
                    s1, s2 = segments[s_idx], segments[s_idx + 1]
                    if not isinstance(s1, dict) or not isinstance(s2, dict):
                        continue
                    c1 = str(s1.get("destination_code") or "").strip().upper()
                    c2 = str(s2.get("origin_code") or "").strip().upper()
                    seg_xa = fd_xa or bool(c1 and c2 and c1 != c2)
                    mid_jurs = [
                        s1.get("destination_jurisdiction"),
                        (s1.get("destination_hub") or {}).get("jurisdiction") if isinstance(s1.get("destination_hub"), dict) else None,
                        s2.get("origin_jurisdiction"),
                        (s2.get("origin_hub") or {}).get("jurisdiction") if isinstance(s2.get("origin_hub"), dict) else None,
                    ]
                    for mj in mid_jurs:
                        if mj:
                            _record(mj, is_self_transfer=is_st, is_cross_airport=seg_xa)

    return transit_jurs, risky_transits


def _validate_entry_advisory_item(
    item: Any,
    idx: int,
    source_by_id: dict[str, dict[str, Any]],
    errors: list[str],
) -> tuple[str, list[str]]:
    prefix = f"travel_prep.entry_advisories[{idx}]"
    if not isinstance(item, dict):
        errors.append(f"{prefix} must be an object")
        return "", []

    raw_jurs = item.get("jurisdictions")
    valid_jurs: list[str] = []
    if not isinstance(raw_jurs, list) or not raw_jurs:
        errors.append(f"{prefix}.jurisdictions must be a non-empty list of ISO-2 jurisdiction codes")
    else:
        for raw_j in raw_jurs:
            try:
                j = validate_jurisdiction(raw_j)
                if j not in valid_jurs:
                    valid_jurs.append(j)
            except ValueError as exc:
                errors.append(f"{prefix}.jurisdictions: {exc}")

    scope = str(item.get("scope") or "").strip()
    if scope not in ENTRY_ADVISORY_SCOPES:
        errors.append(
            f"{prefix}.scope must be one of {', '.join(sorted(ENTRY_ADVISORY_SCOPES))}; got {scope!r}"
        )
    elif scope == "schengen_area":
        non_sch = [j for j in valid_jurs if j not in SCHENGEN_JURISDICTIONS]
        if non_sch:
            errors.append(
                f"{prefix} (scope='schengen_area') contains non-Schengen jurisdiction(s): {', '.join(non_sch)}"
            )

    basis = item.get("passport_basis")
    has_basis = (isinstance(basis, str) and bool(basis.strip())) or (
        isinstance(basis, list) and any(str(x).strip() for x in basis)
    )
    if not has_basis:
        errors.append(f"{prefix}.passport_basis is required")

    policy_summary = str(item.get("policy_summary") or "").strip()
    if not policy_summary:
        errors.append(f"{prefix}.policy_summary is required")

    v_status = str(item.get("verification_status") or "").strip()
    if v_status not in ENTRY_VERIFICATION_STATUSES:
        errors.append(
            f"{prefix}.verification_status must be one of {', '.join(sorted(ENTRY_VERIFICATION_STATUSES))}; got {v_status!r}"
        )

    portal_url = str(item.get("official_portal_url") or "").strip()
    if not _is_valid_http_url(portal_url):
        errors.append(f"{prefix}.official_portal_url must be a valid http(s) URL")
    elif resolve_provider(portal_url)["status"] == "blacklisted":
        errors.append(f"{prefix}.official_portal_url references a blacklisted/static dataset source")

    if item.get("recheck_before_departure") is not True:
        errors.append(f"{prefix}.recheck_before_departure must be true")

    sid = item.get("source_id")
    if v_status == "official_source_checked":
        if not sid:
            errors.append(f"{prefix}.source_id is required when verification_status is 'official_source_checked'")
        elif str(sid) in source_by_id:
            src = source_by_id[str(sid)]
            res = check_provider(source_provider_raw(src), capability="entry_official")
            if not res["allowed"]:
                errors.append(
                    f"{prefix}.source_id ({sid}) for official_source_checked must point to an official_portal source: "
                    f"{res.get('reason')}"
                )
            src_url = src.get("url")
            if src_url and not is_official_portal_url(src_url):
                errors.append(
                    f"{prefix}.source_id ({sid}) URL {src_url!r} is not a recognized official government/embassy/carrier domain"
                )
        if _is_valid_http_url(portal_url) and not is_official_portal_url(portal_url):
            errors.append(
                f"{prefix}.official_portal_url ({portal_url!r}) for official_source_checked must point to an official "
                "government, embassy, immigration, or carrier portal domain"
            )
    elif v_status == "unverified_requires_check":
        low_summary = policy_summary.lower()
        if any(phrase in low_summary for phrase in _UNCONDITIONAL_VISAFREE_PHRASES):
            errors.append(
                f"{prefix} (unverified_requires_check) cannot assert unconditional visa-free entry without official verification"
            )

    return scope, valid_jurs


def validate_travel_prep(
    bundle: dict[str, Any],
    trip: dict[str, Any],
    trip_regions_clean: list[str],
    applicable_options: list[dict[str, Any]],
    tickets_by_id: dict[str, dict[str, Any]],
    option_connected_legs: dict[str, dict[int, int | None]],
    risks: list[dict[str, Any]],
    source_by_id: dict[str, dict[str, Any]],
    errors: list[str],
    warnings: list[dict[str, Any]],
) -> None:
    """Validate two-layer travel_prep and traveler_documents when overseas or cross-border applies."""
    if not _requires_travel_prep(trip, trip_regions_clean, applicable_options):
        return

    origin_jur: str | None = None
    if isinstance(trip.get("origin"), dict) and trip["origin"].get("jurisdiction"):
        try:
            origin_jur = validate_jurisdiction(trip["origin"]["jurisdiction"])
        except ValueError:
            pass

    dest_jurs: list[str] = []
    for place in trip.get("destinations") or []:
        if isinstance(place, dict) and place.get("jurisdiction"):
            try:
                j = validate_jurisdiction(place["jurisdiction"])
                if j not in dest_jurs:
                    dest_jurs.append(j)
            except ValueError:
                pass

    # 1. Traveler documents passport_jurisdictions check
    tdocs = trip.get("traveler_documents")
    if tdocs is not None and not isinstance(tdocs, dict):
        errors.append("trip.traveler_documents must be an object")
        tdocs = {}
    raw_passports = (tdocs or {}).get("passport_jurisdictions")
    valid_passports: list[str] = []
    if isinstance(raw_passports, list):
        for raw_p in raw_passports:
            try:
                valid_passports.append(validate_jurisdiction(raw_p))
            except ValueError as exc:
                errors.append(f"trip.traveler_documents.passport_jurisdictions: {exc}")
    elif raw_passports is not None:
        errors.append("trip.traveler_documents.passport_jurisdictions must be a list")

    if not valid_passports:
        assumed_label = origin_jur or "origin"
        if not _has_passport_assumed_risk(risks):
            errors.append(
                "trip.traveler_documents.passport_jurisdictions is omitted on a cross-border/overseas trip "
                f"and requires a '{RISK_PASSPORT_JURISDICTION_ASSUMED}' risk entry in risks[] declaring "
                f"origin-based ({assumed_label}) passport assumption"
            )
        else:
            warnings.append(
                make_warning(
                    RISK_PASSPORT_JURISDICTION_ASSUMED,
                    f"跨境/境外行程未声明 trip.traveler_documents.passport_jurisdictions，"
                    f"已按出发地法域（{assumed_label}）推定护照/证件口径并在 risks[] 显式留痕。",
                    day_index=None,
                    severity="medium",
                )
            )

    # 2. Top-level travel_prep & mandatory disclaimer
    tp = bundle.get("travel_prep")
    if not isinstance(tp, dict) or not tp:
        errors.append("travel_prep is required when travel_regions includes 'overseas' or border_crossing != 'none'")
        return

    disclaimer = str(tp.get("disclaimer") or "").strip()
    disc_low = disclaimer.lower()
    if not disclaimer:
        errors.append("travel_prep.disclaimer is required")
    elif not (
        any(tok in disc_low for tok in _DISCLAIMER_OFFICIAL_TOKENS)
        and any(tok in disc_low for tok in _DISCLAIMER_CARRIER_TOKENS)
    ):
        errors.append(
            "travel_prep.disclaimer must require pre-departure recheck with BOTH official government/embassy portals "
            "and the operating airline/carrier"
        )

    # 3. Dynamic layer: entry_advisories[] + scenario coverage
    raw_entries = tp.get("entry_advisories")
    if not isinstance(raw_entries, list) or not raw_entries:
        errors.append("travel_prep.entry_advisories must be a non-empty list")
        parsed_entries: list[tuple[str, list[str]]] = []
    else:
        parsed_entries = [
            _validate_entry_advisory_item(item, idx, source_by_id, errors)
            for idx, item in enumerate(raw_entries, start=1)
        ]

    _validate_entry_coverage(
        parsed_entries,
        trip,
        origin_jur,
        dest_jurs,
        applicable_options,
        tickets_by_id,
        option_connected_legs,
        risks,
        errors,
    )

    # 4. Practical layer: practical_essentials (4 mandatory keys when overseas)
    if TRAVEL_REGION_OVERSEAS in trip_regions_clean:
        pe = tp.get("practical_essentials")
        if not isinstance(pe, dict):
            errors.append("travel_prep.practical_essentials is required when travel_regions includes 'overseas'")
        else:
            for req_key in ("payments", "connectivity", "power_and_plugs", "emergency_and_local_rules"):
                val = pe.get(req_key)
                if not (isinstance(val, str) and val.strip()):
                    errors.append(f"travel_prep.practical_essentials.{req_key} is required for overseas trips")


def _validate_entry_coverage(
    parsed_entries: list[tuple[str, list[str]]],
    trip: dict[str, Any],
    origin_jur: str | None,
    dest_jurs: list[str],
    applicable_options: list[dict[str, Any]],
    tickets_by_id: dict[str, dict[str, Any]],
    option_connected_legs: dict[str, dict[int, int | None]],
    risks: list[dict[str, Any]],
    errors: list[str],
) -> None:
    trip_bc = trip.get("border_crossing") if isinstance(trip.get("border_crossing"), dict) else {}
    has_mainland_hmt = str(trip_bc.get("type") or "") == "mainland_hmt" or (
        origin_jur == "CN" and any(j in HMT_JURISDICTIONS for j in dest_jurs)
    )
    for opt in applicable_options:
        for leg in opt.get("legs") or []:
            if isinstance(leg, dict) and resolve_leg_border_crossing_type(leg) == "mainland_hmt":
                has_mainland_hmt = True

    hmt_dests = [j for j in dest_jurs if j in HMT_JURISDICTIONS]
    if has_mainland_hmt and hmt_dests:
        single_hmt_covered = {
            jurs[0]
            for scope, jurs in parsed_entries
            if scope == "hmt_crossing" and len(jurs) == 1
        }
        merged_hmt = [jurs for scope, jurs in parsed_entries if scope == "hmt_crossing" and len(jurs) > 1]
        if merged_hmt:
            errors.append(
                "travel_prep.entry_advisories must list each Mainland-HMT jurisdiction (HK/MO/TW) in its own "
                "separate scope='hmt_crossing' entry"
            )
        for hmt_j in hmt_dests:
            if hmt_j not in single_hmt_covered:
                errors.append(
                    f"travel_prep.entry_advisories missing dedicated scope='hmt_crossing' entry for {hmt_j}"
                )

    dest_covered = {
        j
        for scope, jurs in parsed_entries
        if scope in ("destination", "schengen_area", "hmt_crossing")
        for j in jurs
    }
    for dj in dest_jurs:
        if dj == origin_jur:
            continue
        if has_mainland_hmt and dj in HMT_JURISDICTIONS:
            continue
        if dj not in dest_covered:
            errors.append(
                f"travel_prep.entry_advisories missing destination/schengen_area coverage for {dj}"
            )

    transit_jurs, risky_transits = _collect_third_country_transits(
        applicable_options, tickets_by_id, option_connected_legs, origin_jur, dest_jurs
    )
    transit_covered = {j for scope, jurs in parsed_entries if scope == "transit" for j in jurs}
    for tj in transit_jurs:
        if tj not in transit_covered:
            errors.append(
                f"travel_prep.entry_advisories missing scope='transit' entry for third-country transit jurisdiction {tj}"
            )
    if risky_transits and not _has_transit_visa_risk(risks):
        summary = ", ".join(f"{j} ({tag})" for j, tag in risky_transits)
        errors.append(
            f"third-country {summary} transfer requires a transit-visa / baggage-recheck risk "
            f"('{RISK_TRANSIT_VISA_REQUIRED}') in risks[]"
        )


_LHT_REMINDER_TOKENS = (
    "靠左",
    "左行",
    "右舵",
    "右侧驾驶",
    "右侧方向盘",
    "lht",
    "left-hand",
    "left hand",
    "right-hand drive",
    "right hand drive",
    "keep left",
    "drive on the left",
)
_RHT_REMINDER_TOKENS = (
    "靠右",
    "右行",
    "左舵",
    "左侧驾驶",
    "左侧方向盘",
    "rht",
    "right-hand traffic",
    "right hand traffic",
    "left-hand drive",
    "left hand drive",
    "keep right",
    "drive on the right",
)
_PARKING_MENTION_TOKENS = (
    "停车",
    "车位",
    "车库",
    "泊车",
    "限行",
    "ztl",
    "lez",
    "zfe",
    "ulez",
    "area c",
    "parking",
    "garage",
    "valet",
    "car park",
)
_FREE_PARKING_TOKENS = (
    "免费停车",
    "含停车",
    "含免费泊车",
    "停车免费",
    "free parking",
    "parking included",
    "complimentary parking",
)


def _flatten_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(_flatten_text(item) for item in value)
    if isinstance(value, dict):
        return " ".join(_flatten_text(v) for v in value.values())
    return str(value)


def _has_driver_license_assumed_risk(risks: list[dict[str, Any]]) -> bool:
    for risk in risks:
        if not isinstance(risk, dict):
            continue
        code = str(risk.get("code") or "").strip().lower()
        if code == RISK_DRIVER_LICENSE_JURISDICTION_ASSUMED:
            return True
        text = f"{code} {risk.get('title', '')} {risk.get('details', '')}".lower()
        has_lic = any(k in text for k in ("驾照", "驾驶证", "driver_license", "license"))
        has_assump = any(k in text for k in ("假设", "推定", "默认", "assumed", "inferred", "出发地"))
        if has_lic and has_assump:
            return True
    return False


def _resolve_vehicle_for_leg(
    leg: dict[str, Any],
    vehicles_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    vid = leg.get("vehicle_id")
    if vid and str(vid) in vehicles_by_id:
        return vehicles_by_id[str(vid)]
    desired = "rental" if leg.get("mode") == "rental_car" else "owned"
    matching = [v for v in vehicles_by_id.values() if str(v.get("ownership") or "owned").strip().lower() == desired]
    if len(matching) == 1:
        return matching[0]
    if len(vehicles_by_id) == 1:
        return next(iter(vehicles_by_id.values()))
    return None


def _collect_overseas_driving_context(
    applicable_options: list[dict[str, Any]],
    routes_by_id: dict[str, dict[str, Any]],
    vehicles_by_id: dict[str, dict[str, Any]],
    trip_regions_clean: list[str],
    trip: dict[str, Any],
) -> dict[str, Any]:
    overseas_drive_jurs: list[str] = []
    ev_overseas_jurs: set[str] = set()
    option_drive_jurs: list[tuple[str, list[str]]] = []
    unpassed_vignette_legs: list[tuple[str, str, list[str]]] = []
    cross_border_rentals: list[str] = []

    fallback_overseas_jurs: list[str] = []
    for dest in trip.get("destinations") or []:
        if isinstance(dest, dict) and dest.get("jurisdiction"):
            try:
                j = validate_jurisdiction(dest["jurisdiction"])
                if travel_region_for_jurisdiction(j) == TRAVEL_REGION_OVERSEAS and j not in fallback_overseas_jurs:
                    fallback_overseas_jurs.append(j)
            except ValueError:
                pass

    for opt in applicable_options:
        opt_id = str(opt.get("id") or "<unknown>")
        opt_jurs: list[str] = []
        toll_passes_by_id = {
            str(p["id"]): p
            for p in (opt.get("passes") or [])
            if isinstance(p, dict) and p.get("id") and str(p.get("kind") or "").strip().lower() == "toll_pass"
        }
        covered_vignette_jurs: set[str] = set()
        pass_declared_jurs: dict[str, set[str]] = {}
        for tp_id, tp_obj in toll_passes_by_id.items():
            raw_tp_jurs = tp_obj.get("jurisdictions") or ([tp_obj["jurisdiction"]] if tp_obj.get("jurisdiction") else [])
            declared_jurs: set[str] = set()
            for raw_j in raw_tp_jurs:
                try:
                    declared_jurs.add(validate_jurisdiction(raw_j))
                except ValueError:
                    pass
            pass_declared_jurs[tp_id] = declared_jurs
            covered_vignette_jurs.update(declared_jurs)
        rental_jurs_by_veh: dict[str, set[str]] = {}
        opt_motorway_legs: list[tuple[str, list[str]]] = []

        for leg in opt.get("legs") or []:
            if not isinstance(leg, dict) or str(leg.get("mode") or "") not in DRIVING_MODES:
                continue
            r_id = str(leg.get("route_id") or "")
            route = routes_by_id.get(r_id) or {}
            leg_jurs = extract_route_jurisdictions(route, linked_legs=[leg])
            r_regions = effective_route_travel_regions(route, trip_regions_clean, linked_legs=[leg])
            overseas_jurs = [j for j in leg_jurs if travel_region_for_jurisdiction(j) == TRAVEL_REGION_OVERSEAS]
            if not overseas_jurs and TRAVEL_REGION_OVERSEAS in r_regions:
                overseas_jurs = list(fallback_overseas_jurs)

            for j in overseas_jurs:
                if j not in overseas_drive_jurs:
                    overseas_drive_jurs.append(j)
                if j not in opt_jurs:
                    opt_jurs.append(j)

            veh = _resolve_vehicle_for_leg(leg, vehicles_by_id)
            if veh and str(veh.get("energy_type") or "").strip().lower() in {"ev", "bev", "electric"}:
                ev_overseas_jurs.update(overseas_jurs)

            bound_pass_id = str(route.get("pass_id") or "")
            has_bound_toll_pass = (
                str(route.get("toll_status") or "") == "pass_covered"
                and bound_pass_id in toll_passes_by_id
            )
            if has_bound_toll_pass:
                declared = pass_declared_jurs.get(bound_pass_id) or set()
                if declared:
                    covered_vignette_jurs.update(declared)
                    remaining = [j for j in overseas_jurs if j not in declared]
                    if remaining and route.get("uses_motorway") is not False:
                        opt_motorway_legs.append((r_id or str(leg.get("id") or "<leg>"), remaining))
                else:
                    covered_vignette_jurs.update(overseas_jurs)
            elif overseas_jurs and route.get("uses_motorway") is not False:
                opt_motorway_legs.append((r_id or str(leg.get("id") or "<leg>"), overseas_jurs))

            if str(leg.get("mode") or "") == "rental_car":
                vk = str(leg.get("vehicle_id") or "__default_rental__")
                rental_jurs_by_veh.setdefault(vk, set()).update(leg_jurs)
                bc_type = resolve_leg_border_crossing_type(leg)
                if bc_type != "none" or len(set(leg_jurs)) > 1:
                    cross_border_rentals.append(f"{opt_id}:{leg.get('id') or r_id} ({bc_type})")

        for leg_ref, leg_jurs in opt_motorway_legs:
            uncovered = [j for j in leg_jurs if j not in covered_vignette_jurs]
            if uncovered:
                unpassed_vignette_legs.append((opt_id, leg_ref, uncovered))

        for vk, v_jurs in rental_jurs_by_veh.items():
            if len(v_jurs) > 1:
                cross_border_rentals.append(f"{opt_id}:{vk} ({'/'.join(sorted(v_jurs))})")

        if opt_jurs:
            option_drive_jurs.append((opt_id, opt_jurs))

    return {
        "overseas_drive_jurs": overseas_drive_jurs,
        "ev_overseas_jurs": ev_overseas_jurs,
        "option_drive_jurs": option_drive_jurs,
        "unpassed_vignette_legs": unpassed_vignette_legs,
        "cross_border_rentals": cross_border_rentals,
    }


def _validate_driving_advisory_item(
    item: Any,
    idx: int,
    source_by_id: dict[str, dict[str, Any]],
    ev_overseas_jurs: set[str],
    errors: list[str],
) -> tuple[str | None, dict[str, Any]]:
    prefix = f"travel_prep.driving_advisories[{idx}]"
    if not isinstance(item, dict):
        errors.append(f"{prefix} must be an object")
        return None, {}

    jur: str | None = None
    if item.get("jurisdiction") in (None, ""):
        errors.append(f"{prefix}.jurisdiction is required")
    else:
        try:
            jur = validate_jurisdiction(item["jurisdiction"])
        except ValueError as exc:
            errors.append(f"{prefix}.jurisdiction: {exc}")

    if not str(item.get("license_basis") or "").strip():
        errors.append(f"{prefix}.license_basis is required")

    elig = str(item.get("eligibility_status") or "").strip()
    if elig not in DRIVING_ELIGIBILITY_STATUSES:
        errors.append(
            f"{prefix}.eligibility_status must be one of {', '.join(DRIVING_ELIGIBILITY_STATUSES)}; got {elig!r}"
        )

    docs = item.get("required_documents")
    if not isinstance(docs, list) or not [d for d in docs if isinstance(d, str) and d.strip()]:
        errors.append(f"{prefix}.required_documents must be a non-empty list")

    t_side = str(item.get("traffic_side") or "").strip().upper()
    if t_side not in TRAFFIC_SIDES:
        errors.append(f"{prefix}.traffic_side must be one of {', '.join(TRAFFIC_SIDES)}; got {item.get('traffic_side')!r}")

    s_unit = str(item.get("speed_unit") or "").strip().lower()
    if s_unit not in SPEED_UNITS:
        errors.append(f"{prefix}.speed_unit must be one of {', '.join(SPEED_UNITS)}; got {item.get('speed_unit')!r}")

    toll_sys = item.get("toll_system")
    if not isinstance(toll_sys, dict):
        errors.append(f"{prefix}.toll_system must be an object with schemes[], summary, and payment_guidance")
    else:
        if not isinstance(toll_sys.get("schemes"), list):
            errors.append(f"{prefix}.toll_system.schemes must be a list")
        if not str(toll_sys.get("summary") or "").strip():
            errors.append(f"{prefix}.toll_system.summary is required")
        if not str(toll_sys.get("payment_guidance") or "").strip():
            errors.append(f"{prefix}.toll_system.payment_guidance is required")

    rz = item.get("restricted_zones")
    if not isinstance(rz, dict):
        errors.append(f"{prefix}.restricted_zones must be an object with has_zones (bool) and summary")
    else:
        if not isinstance(rz.get("has_zones"), bool):
            errors.append(f"{prefix}.restricted_zones.has_zones must be a boolean")
        if not str(rz.get("summary") or "").strip():
            errors.append(f"{prefix}.restricted_zones.summary is required")

    if not str(item.get("parking_rules_summary") or "").strip():
        errors.append(f"{prefix}.parking_rules_summary is required")

    if not _is_valid_http_url(item.get("official_portal_url")):
        errors.append(f"{prefix}.official_portal_url must be a valid http(s) URL")

    sid = item.get("source_id")
    if not sid:
        errors.append(f"{prefix}.source_id is required")
    elif str(sid) in source_by_id:
        src = source_by_id[str(sid)]
        ok, reason = source_allowed_for_regions(
            src, [TRAVEL_REGION_OVERSEAS], ("driving_official", "entry_official", "reference")
        )
        if not ok:
            errors.append(f"{prefix}.source_id ({sid}): {reason}")

    if item.get("recheck_before_departure") is not True:
        errors.append(f"{prefix}.recheck_before_departure must be true")

    if jur and jur in ev_overseas_jurs and not str(item.get("ev_charging_guidance") or "").strip():
        errors.append(f"{prefix}.ev_charging_guidance is required for Overseas EV driving in {jur}")

    return jur, item


def _primary_has_parking_budget_or_free_assumption(
    bundle: dict[str, Any],
    daily_plan_option_id: str,
) -> tuple[bool, bool]:
    has_budget = False
    has_free_assumption = False
    cc = bundle.get("cost_comparison") if isinstance(bundle.get("cost_comparison"), dict) else {}
    if any(tok in _flatten_text(cc.get("assumptions")).lower() for tok in _FREE_PARKING_TOKENS):
        has_free_assumption = True

    primary_cc_entry: dict[str, Any] | None = None
    for opt_cc in cc.get("options") or []:
        if isinstance(opt_cc, dict) and str(opt_cc.get("option_id") or "") == daily_plan_option_id:
            primary_cc_entry = opt_cc
            break

    if primary_cc_entry is not None:
        comps = primary_cc_entry.get("components") if isinstance(primary_cc_entry.get("components"), dict) else {}
        if comps.get("parking") not in (None, ""):
            try:
                if parse_decimal(comps["parking"]) > 0:
                    has_budget = True
            except ValueError:
                pass
        if any(tok in _flatten_text(primary_cc_entry.get("assumptions")).lower() for tok in _FREE_PARKING_TOKENS):
            has_free_assumption = True
        return has_budget, has_free_assumption

    cost_inputs = bundle.get("cost_inputs") if isinstance(bundle.get("cost_inputs"), dict) else {}
    by_opt = cost_inputs.get("by_option") if isinstance(cost_inputs.get("by_option"), dict) else {}
    opt_ci = by_opt.get(daily_plan_option_id) if isinstance(by_opt.get(daily_plan_option_id), dict) else {}
    for candidate in (opt_ci.get("parking_per_day"), cost_inputs.get("parking_per_day")):
        if candidate is None:
            continue
        try:
            amt, _cur = parse_money(candidate) if isinstance(candidate, dict) else (parse_decimal(candidate), "CNY")
            if amt > 0:
                has_budget = True
        except ValueError:
            pass

    return has_budget, has_free_assumption


def _validate_primary_overseas_driving_warnings(
    bundle: dict[str, Any],
    daily_plans: list[dict[str, Any]],
    primary_legs_by_id: dict[str, dict[str, Any]],
    routes_by_id: dict[str, dict[str, Any]],
    hotels_by_id: dict[str, dict[str, Any]],
    daily_plan_option_id: str,
    origin_jur: str | None,
    license_jurs: list[str],
    trip_regions_clean: list[str],
    warnings: list[dict[str, Any]],
) -> None:
    base_jur = origin_jur or (license_jurs[0] if license_jurs else None)
    base_side = traffic_side_for_jurisdiction(base_jur) if base_jur else None
    checked_day1_side_switch = False
    has_parking_budget, has_free_parking_global = _primary_has_parking_budget_or_free_assumption(
        bundle, daily_plan_option_id
    )

    for d_idx, day in enumerate(daily_plans, start=1):
        driving = day.get("driving") if isinstance(day.get("driving"), dict) else {}
        day_rids: list[str] = []
        if driving.get("route_id"):
            day_rids.append(str(driving["route_id"]))
        for rid in driving.get("route_ids") or []:
            if rid and str(rid) not in day_rids:
                day_rids.append(str(rid))

        day_overseas_jurs: list[str] = []
        day_has_overseas_drive = False
        for lid in list(day.get("leg_ids") or []) + list(driving.get("leg_ids") or []):
            leg = primary_legs_by_id.get(str(lid))
            if not leg or str(leg.get("mode") or "") not in DRIVING_MODES:
                continue
            r_obj = routes_by_id.get(str(leg.get("route_id") or "")) or {}
            jurs = extract_route_jurisdictions(r_obj, linked_legs=[leg])
            regs = effective_route_travel_regions(r_obj, trip_regions_clean, linked_legs=[leg])
            if TRAVEL_REGION_OVERSEAS in regs:
                day_has_overseas_drive = True
            for j in jurs:
                if travel_region_for_jurisdiction(j) == TRAVEL_REGION_OVERSEAS and j not in day_overseas_jurs:
                    day_overseas_jurs.append(j)
        for rid in day_rids:
            r_obj = routes_by_id.get(rid)
            if not r_obj:
                continue
            regs = effective_route_travel_regions(r_obj, trip_regions_clean)
            if TRAVEL_REGION_OVERSEAS in regs:
                day_has_overseas_drive = True
            for j in extract_route_jurisdictions(r_obj):
                if travel_region_for_jurisdiction(j) == TRAVEL_REGION_OVERSEAS and j not in day_overseas_jurs:
                    day_overseas_jurs.append(j)

        if not day_has_overseas_drive:
            continue

        # Warning 1: traffic_side_day1_reminder_missing on first switched driving day
        if not checked_day1_side_switch and base_side is not None:
            switched_sides = [traffic_side_for_jurisdiction(j) for j in day_overseas_jurs if traffic_side_for_jurisdiction(j) != base_side]
            if switched_sides:
                checked_day1_side_switch = True
                target_side = switched_sides[0]
                tokens = _LHT_REMINDER_TOKENS if target_side == "LHT" else _RHT_REMINDER_TOKENS
                day_drive_text = f"{_flatten_text(day.get('notes'))} {_flatten_text(driving.get('summary'))} {_flatten_text(driving.get('notes'))}".lower()
                if not any(tok in day_drive_text for tok in tokens):
                    warnings.append(
                        make_warning(
                            "traffic_side_day1_reminder_missing",
                            f"第 {d_idx} 天为跨通行方向（{base_side} -> {target_side}）首个境外驾驶日，"
                            "notes 与 driving.summary 缺少左行右舵/靠左(靠右)适应提醒。",
                            day_index=d_idx,
                            severity="medium",
                        )
                    )

        # Warning 2: parking_not_verified on overseas driving hotel days
        lodging = day.get("lodging") if isinstance(day.get("lodging"), dict) else {}
        if str(lodging.get("type") or "") == "hotel" and not has_parking_budget and not has_free_parking_global:
            hotel = hotels_by_id.get(str(lodging.get("hotel_id") or "")) or {}
            if hotel.get("free_parking") is True or hotel.get("parking_included") is True:
                continue
            park_haystack = " ".join(
                [
                    _flatten_text(day.get("notes")),
                    _flatten_text(driving.get("summary")),
                    _flatten_text(lodging.get("notes")),
                    _flatten_text(hotel.get("parking_note")),
                    _flatten_text(hotel.get("parking")),
                    _flatten_text(hotel.get("notes")),
                ]
            ).lower()
            if not any(tok in park_haystack for tok in _PARKING_MENTION_TOKENS):
                warnings.append(
                    make_warning(
                        "parking_not_verified",
                        f"第 {d_idx} 天境外自驾入住酒店，但当日笔记与酒店说明未提及停车/限行安排，"
                        "且停车预算为 0 又无免费停车假设。",
                        day_index=d_idx,
                        severity="medium",
                    )
                )


def validate_overseas_driving(
    bundle: dict[str, Any],
    trip: dict[str, Any],
    trip_regions_clean: list[str],
    applicable_options: list[dict[str, Any]],
    routes_by_id: dict[str, dict[str, Any]],
    vehicles_by_id: dict[str, dict[str, Any]],
    hotels_by_id: dict[str, dict[str, Any]],
    daily_plans: list[dict[str, Any]],
    primary_legs_by_id: dict[str, dict[str, Any]],
    daily_plan_option_id: str,
    risks: list[dict[str, Any]],
    source_by_id: dict[str, dict[str, Any]],
    errors: list[str],
    warnings: list[dict[str, Any]],
) -> None:
    """Validate overseas driver-license redlines, driving_advisories[], 4 risk mirrors, and 2 warnings."""
    ctx = _collect_overseas_driving_context(
        applicable_options, routes_by_id, vehicles_by_id, trip_regions_clean, trip
    )
    overseas_drive_jurs: list[str] = ctx["overseas_drive_jurs"]
    if not overseas_drive_jurs:
        return

    origin_jur: str | None = None
    if isinstance(trip.get("origin"), dict) and trip["origin"].get("jurisdiction"):
        try:
            origin_jur = validate_jurisdiction(trip["origin"]["jurisdiction"])
        except ValueError:
            pass

    tdocs = trip.get("traveler_documents") if isinstance(trip.get("traveler_documents"), dict) else {}
    raw_lics = tdocs.get("driver_license_jurisdictions")
    declared_lics: list[str] = []
    if isinstance(raw_lics, list):
        for raw_l in raw_lics:
            try:
                j = validate_jurisdiction(raw_l)
                if j not in declared_lics:
                    declared_lics.append(j)
            except ValueError as exc:
                errors.append(f"trip.traveler_documents.driver_license_jurisdictions: {exc}")
    elif raw_lics is not None:
        errors.append("trip.traveler_documents.driver_license_jurisdictions must be a list")

    license_assumed = not declared_lics
    license_jurs = declared_lics if declared_lics else ([origin_jur] if origin_jur else [])
    route_eval: dict[str, Any] | None = None
    if license_jurs:
        route_eval = evaluate_route_driving(license_jurs, overseas_drive_jurs, origin_jurisdiction=origin_jur)
        if route_eval["is_redline_blocked"]:
            basis_desc = f"inferred origin license {license_jurs}" if license_assumed else f"declared license(s) {license_jurs}"
            for dest_info in route_eval["destinations"]:
                if dest_info["is_redline_blocked"]:
                    errors.append(
                        f"overseas driving license redline blocked for destination {dest_info['destination']} "
                        f"with {basis_desc}: {dest_info['block_reason']} "
                        "(mark affected driving/rental options as applicability='not_applicable')"
                    )
        elif license_assumed:
            if not _has_driver_license_assumed_risk(risks):
                errors.append(
                    "trip.traveler_documents.driver_license_jurisdictions is omitted for Overseas driving "
                    f"and requires '{RISK_DRIVER_LICENSE_JURISDICTION_ASSUMED}' in risks[] declaring "
                    f"origin-based ({origin_jur}) driver license assumption"
                )
            else:
                warnings.append(
                    make_warning(
                        RISK_DRIVER_LICENSE_JURISDICTION_ASSUMED,
                        f"涉境外自驾/租车方案未声明 driver_license_jurisdictions，已按出发地法域（{origin_jur}）"
                        "推定持证资格并在 risks[] 显式留痕。",
                        day_index=None,
                        severity="medium",
                    )
                )

    # Validate travel_prep.driving_advisories[] coverage & required fields
    tp = bundle.get("travel_prep") if isinstance(bundle.get("travel_prep"), dict) else {}
    raw_das = tp.get("driving_advisories")
    advisory_by_jur: dict[str, dict[str, Any]] = {}
    if not isinstance(raw_das, list) or not raw_das:
        errors.append(
            "travel_prep.driving_advisories is required when any applicable Transport Option drives Overseas"
        )
    else:
        for idx, item in enumerate(raw_das, start=1):
            jur, adv = _validate_driving_advisory_item(item, idx, source_by_id, ctx["ev_overseas_jurs"], errors)
            if jur:
                advisory_by_jur[jur] = adv
        for jur in overseas_drive_jurs:
            if jur not in advisory_by_jur:
                errors.append(
                    f"travel_prep.driving_advisories missing coverage for Overseas driving/transit jurisdiction {jur}"
                )

    # 4 High-risk hard mirrors
    vignette_jurs_needed: list[str] = []
    for _opt_id, _rid, leg_jurs in ctx["unpassed_vignette_legs"]:
        for j in leg_jurs:
            adv_schemes = ((advisory_by_jur.get(j) or {}).get("toll_system") or {}).get("schemes") or []
            if is_mandatory_vignette_jurisdiction(j) or "vignette" in adv_schemes:
                if j not in vignette_jurs_needed:
                    vignette_jurs_needed.append(j)
    if vignette_jurs_needed and not has_scoped_risk(risks, RISK_VIGNETTE_REQUIRED):
        errors.append(
            f"Overseas driving in mandatory vignette jurisdiction(s) {', '.join(vignette_jurs_needed)} without a bound "
            f"toll_pass requires '{RISK_VIGNETTE_REQUIRED}' in risks[]"
        )

    restricted_jurs = list((route_eval or {}).get("restricted_zone_jurisdictions") or [])
    for j in overseas_drive_jurs:
        adv = advisory_by_jur.get(j) or {}
        rz = adv.get("restricted_zones") if isinstance(adv.get("restricted_zones"), dict) else {}
        schemes = (adv.get("toll_system") or {}).get("schemes") or []
        if rz.get("has_zones") is True or any(s in ("congestion_charge", "mixed") for s in schemes):
            if j not in restricted_jurs:
                restricted_jurs.append(j)
    if restricted_jurs and not has_scoped_risk(risks, RISK_RESTRICTED_DRIVING_ZONE):
        errors.append(
            f"Overseas driving in restricted/congestion zone jurisdiction(s) {', '.join(restricted_jurs)} "
            f"requires '{RISK_RESTRICTED_DRIVING_ZONE}' in risks[]"
        )

    side_switches = list((route_eval or {}).get("traffic_side_switches") or [])
    distinct_drive_sides = {traffic_side_for_jurisdiction(j) for j in overseas_drive_jurs}
    if (side_switches or len(distinct_drive_sides) > 1) and not has_scoped_risk(risks, RISK_TRAFFIC_SIDE_SWITCH):
        errors.append(
            f"Overseas driving involves a traffic-side switch (RHT <-> LHT) and requires '{RISK_TRAFFIC_SIDE_SWITCH}' in risks[]"
        )

    if ctx["cross_border_rentals"] and not has_scoped_risk(risks, RISK_CROSS_BORDER_RENTAL_AUTHORIZATION):
        errors.append(
            f"Cross-border rental_car ({', '.join(ctx['cross_border_rentals'])}) requires "
            f"'{RISK_CROSS_BORDER_RENTAL_AUTHORIZATION}' in risks[]"
        )

    _validate_primary_overseas_driving_warnings(
        bundle,
        daily_plans,
        primary_legs_by_id,
        routes_by_id,
        hotels_by_id,
        daily_plan_option_id,
        origin_jur,
        license_jurs,
        trip_regions_clean,
        warnings,
    )
