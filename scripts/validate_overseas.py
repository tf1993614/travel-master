#!/usr/bin/env python3
"""Internal single-context overseas and cross-border validation phases (ADR-0001..0005).

Invoked solely by `scripts/validate_trip_bundle.py`, sharing `_ValidationContext`
and the indexed `TripBundle` so every domain phase stays focused and <= 250 lines.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from driving_rules_registry import (
    SPEED_UNITS,
    TRAFFIC_SIDES,
    evaluate_route_driving,
    is_mandatory_vignette_jurisdiction,
    traffic_side_for_jurisdiction,
)
from provider_registry import (
    NON_PRICING_TOLL_PROVIDERS,
    check_provider,
    is_official_portal_url,
    is_valid_http_url,
    resolve_provider,
)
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
    effective_route_travel_regions,
    extract_route_jurisdictions,
    parse_decimal,
    parse_iso_to_utc,
    parse_money,
    travel_region_for_jurisdiction,
    validate_currency,
    validate_jurisdiction,
    validate_timezone,
)

if TYPE_CHECKING:
    from validate_trip_bundle import _ValidationContext

__all__ = [
    "validate_date_chain",
    "validate_energy_pois_pool",
    "validate_fx_rates",
    "validate_hotels_poi_governance",
    "validate_overseas_driving",
    "validate_routes_governance",
    "validate_tickets_governance",
    "validate_travel_prep",
]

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


def _check_12306_rail_endpoints(
    ctx: _ValidationContext,
    prefix: str,
    src_id: str,
    endpoint_jurs: list[str],
    regions: list[str],
) -> None:
    if ctx.resolved_provider_id(src_id) != "12306":
        return
    if endpoint_jurs:
        if "CN" not in endpoint_jurs:
            ctx.add_error(
                f"{prefix}.source_id ({src_id}): provider '12306' cannot endorse pure-overseas rail "
                f"without a Mainland China (CN) endpoint (got endpoints: {', '.join(endpoint_jurs)})"
            )
    elif TRAVEL_REGION_MAINLAND not in regions:
        ctx.add_error(
            f"{prefix}.source_id ({src_id}): provider '12306' cannot endorse pure-overseas rail "
            f"(travel_regions={regions})"
        )


def _validate_route_toll_structure(
    ctx: _ValidationContext,
    route: Mapping[str, Any],
    rprefix: str,
    r_sid: Any,
) -> None:
    toll_status = str(route.get("toll_status") or "")
    if toll_status not in TOLL_STATUSES_V2:
        ctx.add_error(
            f"{rprefix}.toll_status must be one of: confirmed_zero, missing_estimate, pass_covered, provided"
        )
    elif toll_status == "provided":
        if route.get("toll") is None:
            ctx.add_error(f"{rprefix}.toll is required when toll_status is provided")
        else:
            try:
                t_amt, _t_cur = parse_money(route["toll"])
                if t_amt == 0:
                    src = ctx.source_raw(str(r_sid)) if r_sid else None
                    s_details = str((src or {}).get("details") or "").lower()
                    if any(
                        m in s_details
                        for m in ("did not include toll", "missing toll", "未返回", "未包含", "未提供")
                    ):
                        ctx.add_error(
                            f"{rprefix}.toll=0 conflicts with missing-toll source details; "
                            "use toll_status='missing_estimate' or 'confirmed_zero'"
                        )
            except ValueError as exc:
                ctx.add_error(f"{rprefix}.toll: {exc}")
    elif toll_status == "confirmed_zero" and route.get("toll") is not None:
        try:
            t_amt, _t_cur = parse_money(route["toll"])
            if t_amt != 0:
                ctx.add_error(f"{rprefix}.toll must be 0 when toll_status is confirmed_zero")
        except ValueError as exc:
            ctx.add_error(f"{rprefix}.toll: {exc}")
    elif toll_status == "pass_covered" and not route.get("pass_id"):
        ctx.add_error(f"{rprefix}.pass_id is required when toll_status is pass_covered")


def _route_indicates_tolls(
    route: Mapping[str, Any],
    src: Mapping[str, Any],
    route_jurs: list[str] | None = None,
) -> bool:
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
    ctx: _ValidationContext,
    route: Mapping[str, Any],
    rprefix: str,
    r_id: str,
    r_sid: Any,
    r_jurs: list[str],
) -> None:
    src = ctx.source_raw(str(r_sid)) if r_sid else None
    if src is None:
        return
    r_pid = ctx.resolved_provider_id(str(r_sid))
    if r_pid not in NON_PRICING_TOLL_PROVIDERS:
        return

    has_tolls = _route_indicates_tolls(route, src, route_jurs=r_jurs)
    toll_status = str(route.get("toll_status") or "")

    if has_tolls and toll_status == "confirmed_zero":
        ctx.add_error(
            f"{rprefix} uses non-pricing map provider {r_pid!r} on a tolled route and cannot set "
            f"toll_status='confirmed_zero'; use 'missing_estimate' or 'pass_covered' with risk '{RISK_TOLL_ESTIMATE_UNVERIFIED}'"
        )
        return

    if has_tolls and toll_status == "provided":
        toll_sid = route.get("toll_source_id")
        toll_pid = ctx.resolved_provider_id(str(toll_sid)) if toll_sid else None
        if not toll_sid or toll_pid is None or toll_pid in NON_PRICING_TOLL_PROVIDERS:
            ctx.add_error(
                f"{rprefix} uses non-pricing map provider {r_pid!r} on a tolled route and cannot claim "
                f"toll_status='provided' without a separate pricing/official toll_source_id; use 'missing_estimate' "
                f"or 'pass_covered' with risk '{RISK_TOLL_ESTIMATE_UNVERIFIED}'"
            )
        return

    if toll_status == "missing_estimate" or (has_tolls and toll_status == "pass_covered"):
        linked_opt_ids = list(dict.fromkeys(lg.option_id for lg in ctx.legs_by_route.get(r_id, ()) if lg.option_id))
        target_opts: list[str | None] = linked_opt_ids or [None]
        target_jurs: list[str | None] = r_jurs or [None]
        toll_risk_covered = all(
            ctx.has_risk(RISK_TOLL_ESTIMATE_UNVERIFIED, option_id=oid, route_id=r_id, jurisdiction=jur)
            for oid in target_opts
            for jur in target_jurs
        )
        if not toll_risk_covered:
            ctx.add_error(
                f"{rprefix} uses non-pricing map provider {r_pid!r} (toll_status={toll_status!r}) "
                f"and requires '{RISK_TOLL_ESTIMATE_UNVERIFIED}' in risks[]"
            )
        else:
            ctx.add_warning(
                RISK_TOLL_ESTIMATE_UNVERIFIED,
                f"路线 {r_id} 使用非计费地图源 {r_pid}（toll_status={toll_status}），过路费未由计费源精确核算，"
                f"已按 {RISK_TOLL_ESTIMATE_UNVERIFIED} 降级留痕。",
                day_index=None,
                severity="medium",
            )


def validate_routes_governance(ctx: _ValidationContext) -> None:
    """Validate routes[] provider region/capability/jurisdiction gates and toll_status structure."""
    if not ctx.bundle.routes.is_list:
        if ctx.bundle.routes.present:
            ctx.add_error("routes must be a list")
        return

    for route_obj in ctx.bundle.routes.items:
        route = route_obj.raw
        r_id = str(route.get("id") or "<unknown>")
        rprefix = f"routes[{r_id}]"
        r_mode = route_obj.mode
        if not route.get("id"):
            ctx.add_error(f"{rprefix}.id is required")
        r_sid = route.get("source_id")
        if not r_sid:
            ctx.add_error(f"{rprefix}.source_id is required")

        r_jurs = ctx.route_jurisdictions(route_obj)
        r_regions = ctx.route_travel_regions(route_obj)

        raw_regions = route.get("travel_regions")
        if isinstance(raw_regions, list) and raw_regions and r_jurs:
            derived = [
                r
                for r in TRAVEL_REGIONS
                if r in {travel_region_for_jurisdiction(j) for j in r_jurs}
            ]
            missing = [r for r in derived if r not in raw_regions]
            if missing:
                ctx.add_error(
                    f"{rprefix}.travel_regions is missing derived region(s) from route places: "
                    + ", ".join(missing)
                )

        if r_sid and ctx.source_raw(str(r_sid)) is not None:
            sid_str = str(r_sid)
            if r_mode in ("driving", "rental_car", "walking"):
                ok, reason = ctx.source_allowed_for_regions(
                    sid_str, r_regions, ("maps_routing",), jurisdictions=r_jurs or None
                )
                if not ok:
                    ctx.add_error(f"{rprefix}.source_id ({r_sid}): {reason}")
            elif r_mode in ("public_transit", "transit"):
                ok, reason = ctx.source_allowed_for_regions(
                    sid_str, r_regions, ("transit", "rail", "maps_routing", "reference"), jurisdictions=r_jurs or None
                )
                if not ok:
                    ctx.add_error(f"{rprefix}.source_id ({r_sid}): {reason}")
            elif r_mode == "rail":
                ok, reason = ctx.source_allowed_for_regions(
                    sid_str, r_regions, ("rail", "transit"), jurisdictions=r_jurs or None
                )
                if not ok:
                    ctx.add_error(f"{rprefix}.source_id ({r_sid}): {reason}")
                else:
                    _check_12306_rail_endpoints(ctx, rprefix, sid_str, r_jurs, r_regions)
            elif r_mode in ("taxi_rideshare", "coach", "ferry"):
                ok, reason = ctx.source_allowed_for_regions(
                    sid_str, r_regions, ("maps_routing", "transit", "rail", "reference"), jurisdictions=r_jurs or None
                )
                if not ok:
                    ctx.add_error(f"{rprefix}.source_id ({r_sid}): {reason}")

        if r_mode in DRIVING_MODES:
            _validate_route_toll_structure(ctx, route, rprefix, r_sid)
            _validate_non_pricing_route_tolls(ctx, route, rprefix, r_id, r_sid, r_jurs)


def validate_hotels_poi_governance(ctx: _ValidationContext) -> None:
    """Validate hotels[].poi_source_id across regions plus keyless Overseas hotel POI degradation."""
    for hotel_obj in ctx.bundle.hotels.items:
        hotel = hotel_obj.raw
        h_id = str(hotel.get("id") or "<unknown>")
        hprefix = f"hotels[{h_id}]"
        h_region = ctx.hotel_travel_region(hotel_obj)
        poi_sid = hotel.get("poi_source_id")
        h_sid = hotel.get("source_id")

        if h_region == TRAVEL_REGION_MAINLAND:
            if not poi_sid:
                ctx.add_error(f"{hprefix}.poi_source_id is required for Mainland China lodging POI confirmation")
            elif ctx.source_raw(str(poi_sid)) is not None:
                ok, reason = ctx.source_allowed_for_regions(str(poi_sid), [TRAVEL_REGION_MAINLAND], ("poi",))
                if not ok:
                    ctx.add_error(f"{hprefix}.poi_source_id ({poi_sid}): {reason}")
            continue

        if poi_sid:
            target_regions = [h_region] if h_region else ctx.trip_regions_clean
            if ctx.source_raw(str(poi_sid)) is not None:
                ok, reason = ctx.source_allowed_for_regions(str(poi_sid), target_regions, ("poi",))
                if not ok:
                    ctx.add_error(f"{hprefix}.poi_source_id ({poi_sid}): {reason}")
            if h_sid and ctx.source_raw(str(h_sid)) is not None:
                ok_src, reason_src = ctx.source_allowed_for_regions(
                    str(h_sid), target_regions, ("hotels", "reference")
                )
                if not ok_src:
                    ctx.add_error(f"{hprefix}.source_id ({h_sid}): {reason_src}")
            continue

        # Keyless Overseas hotel omitting poi_source_id
        if h_region == TRAVEL_REGION_OVERSEAS or (h_region is None and TRAVEL_REGION_OVERSEAS in ctx.trip_regions_clean):
            booking_ok = False
            if h_sid and ctx.source_raw(str(h_sid)) is not None:
                booking_ok, reason = ctx.source_allowed_for_regions(
                    str(h_sid), [TRAVEL_REGION_OVERSEAS], ("hotels", "reference")
                )
                if not booking_ok:
                    ctx.add_error(
                        f"{hprefix}.source_id ({h_sid}) cannot back keyless Overseas hotel omitting poi_source_id: {reason}"
                    )
            hotel_target_opts: list[str | None] = [
                opt.id for opt in ctx.applicable_option_views if opt.id and hotel_obj.applies_to(opt.id)
            ] or [None]
            poi_risk_covered = all(
                ctx.has_risk(
                    RISK_OVERSEAS_POI_UNVERIFIED,
                    option_id=oid,
                    hotel_id=h_id,
                    jurisdiction=hotel_obj.jurisdiction,
                )
                for oid in hotel_target_opts
            )
            if not poi_risk_covered:
                ctx.add_error(
                    f"{hprefix} is an Overseas hotel omitting poi_source_id and requires "
                    f"'{RISK_OVERSEAS_POI_UNVERIFIED}' in risks[]"
                )
            elif booking_ok:
                ctx.add_warning(
                    RISK_OVERSEAS_POI_UNVERIFIED,
                    f"境外酒店 {h_id} 在无境外地图 Key 条件下省略 poi_source_id，已凭预订/快照来源 {h_sid} "
                    f"与风险项 {RISK_OVERSEAS_POI_UNVERIFIED} 降级留痕。",
                    day_index=None,
                    severity="medium",
                )


def validate_tickets_governance(ctx: _ValidationContext) -> None:
    """Validate tickets[] provider governance (incl. 12306 pure-overseas rail block) and fare-rule warnings."""
    primary_ticket_to_day: dict[str, int] = {}
    for leg in ctx.primary_legs:
        if leg.ticket_id and leg.local_day_index is not None:
            primary_ticket_to_day.setdefault(leg.ticket_id, leg.local_day_index)

    for tkt_obj in ctx.bundle.tickets.items:
        t_id = tkt_obj.id or f"index-{tkt_obj.index}"
        tkt = tkt_obj.raw
        tprefix = f"tickets[{t_id}]"
        if tkt.get("provider"):
            p_res = resolve_provider(str(tkt["provider"]))
            if p_res["status"] == "blacklisted":
                ctx.add_error(
                    f"{tprefix}.provider uses blacklisted provider {p_res['provider_id']!r}: {p_res['reason']}"
                )

        t_places: list[dict[str, Any]] = [
            dict(p)
            for p in (tkt.get("origin_hub"), tkt.get("destination_hub"))
            if isinstance(p, Mapping) and p.get("jurisdiction")
        ]
        if not t_places and tkt_obj.id:
            for lg in ctx.legs_by_ticket.get(tkt_obj.id, ()):
                for p in (lg.raw.get("origin"), lg.raw.get("destination")):
                    if isinstance(p, Mapping) and p.get("jurisdiction"):
                        t_places.append(dict(p))
        ep_jurs: list[str] = []
        for p in t_places:
            try:
                j = validate_jurisdiction(p["jurisdiction"])
                if j not in ep_jurs:
                    ep_jurs.append(j)
            except ValueError:
                pass
        try:
            t_regions = derive_travel_regions(t_places) if t_places else ctx.trip_regions_clean
        except ValueError:
            t_regions = ctx.trip_regions_clean

        t_sid = tkt.get("source_id")
        t_type = tkt_obj.transport_type
        ticket_caps: tuple[str, ...] | None = None
        if t_type == "flight":
            ticket_caps = ("flights",)
        elif t_type == "rail":
            ticket_caps = ("rail",)
        elif t_type in ("ferry", "coach", "transit_pass", "public_transit"):
            ticket_caps = ("transit", "rail", "reference")

        if not t_sid:
            ctx.add_error(f"{tprefix}.source_id is required")
        elif ctx.source_raw(str(t_sid)) is not None and ticket_caps is not None:
            ok, reason = ctx.source_allowed_for_regions(str(t_sid), t_regions, ticket_caps)
            if not ok:
                ctx.add_error(f"{tprefix} ({t_type}).source_id ({t_sid}): {reason}")
            elif t_type == "rail":
                _check_12306_rail_endpoints(ctx, tprefix, str(t_sid), ep_jurs, t_regions)

        f_sid = tkt.get("fare_source_id")
        if f_sid and ctx.source_raw(str(f_sid)) is not None:
            fare_caps = ticket_caps or ("transit", "rail", "flights", "reference")
            ok_fare, reason_fare = ctx.source_allowed_for_regions(str(f_sid), t_regions, fare_caps)
            if not ok_fare:
                ctx.add_error(f"{tprefix} ({t_type or 'ticket'}).fare_source_id ({f_sid}): {reason_fare}")
            elif t_type == "rail":
                _check_12306_rail_endpoints(ctx, tprefix, str(f_sid), ep_jurs, t_regions)

        if t_type == "rail" and tkt.get("provider"):
            prov_res = resolve_provider(str(tkt["provider"]))
            if prov_res["status"] == "allowed" and prov_res["provider_id"] == "12306":
                if (ep_jurs and "CN" not in ep_jurs) or (not ep_jurs and TRAVEL_REGION_MAINLAND not in t_regions):
                    ctx.add_error(
                        f"{tprefix}.provider ('12306') cannot endorse pure-overseas rail without a Mainland China (CN) endpoint"
                    )

        if t_type == "flight":
            fd = tkt.get("flight_details") if isinstance(tkt.get("flight_details"), Mapping) else {}
            rcp = fd.get("refund_change_policy") if isinstance(fd.get("refund_change_policy"), Mapping) else {}
            if str(rcp.get("status") or "").strip().lower() == "unverified":
                linked_tkt_legs = ctx.legs_by_ticket.get(tkt_obj.id, ()) if tkt_obj.id else ()
                fare_rule_covered = (
                    all(
                        ctx.has_risk(
                            RISK_UNVERIFIED_FARE_RULES,
                            option_id=lg.option_id or None,
                            leg_id=lg.id or None,
                            ticket_id=tkt_obj.id,
                        )
                        for lg in linked_tkt_legs
                    )
                    if linked_tkt_legs
                    else ctx.has_risk(RISK_UNVERIFIED_FARE_RULES, ticket_id=tkt_obj.id or None)
                )
                if not fare_rule_covered:
                    ctx.add_warning(
                        RISK_UNVERIFIED_FARE_RULES,
                        f"航班 {t_id} 退改签规则状态为 unverified，且 risks[] 缺少 {RISK_UNVERIFIED_FARE_RULES} 风险提示。",
                        day_index=primary_ticket_to_day.get(t_id),
                        severity="medium",
                    )


def validate_fx_rates(ctx: _ValidationContext) -> None:
    """Validate fx_rates[] currency codes, positive rate, rate_date, retrieved_at, and FX source."""
    if ctx.raw.get("fx_rates") is None:
        return
    if not ctx.bundle.fx_rates.is_list:
        ctx.add_error("fx_rates must be a list")
        return

    for anomaly in ctx.bundle.fx_rates.anomalies:
        if anomaly.kind == "non_object_entry" and anomaly.index is not None:
            ctx.add_error(f"fx_rates[{anomaly.index + 1}] must be an object")

    for fx_obj in ctx.bundle.fx_rates.items:
        prefix = f"fx_rates[{fx_obj.index + 1}]"
        entry = fx_obj.raw

        base_cur: str | None = None
        quote_cur: str | None = None
        if entry.get("base") in (None, ""):
            ctx.add_error(f"{prefix}.base is required")
        else:
            try:
                base_cur = validate_currency(entry["base"])
            except ValueError as exc:
                ctx.add_error(f"{prefix}.base: {exc}")

        if entry.get("quote") in (None, ""):
            ctx.add_error(f"{prefix}.quote is required")
        else:
            try:
                quote_cur = validate_currency(entry["quote"])
            except ValueError as exc:
                ctx.add_error(f"{prefix}.quote: {exc}")

        if entry.get("rate") in (None, ""):
            ctx.add_error(f"{prefix}.rate is required")
        else:
            try:
                rate_val = parse_decimal(entry["rate"], field=f"{prefix}.rate")
                if rate_val <= 0:
                    ctx.add_error(f"{prefix}.rate must be strictly positive, got {entry['rate']!r}")
                elif base_cur and quote_cur and base_cur == quote_cur and rate_val != Decimal("1"):
                    ctx.add_error(f"{prefix}.rate must be 1 when base == quote ({base_cur})")
            except ValueError as exc:
                ctx.add_error(str(exc))

        raw_date = entry.get("rate_date")
        if raw_date in (None, ""):
            ctx.add_error(f"{prefix}.rate_date is required")
        else:
            try:
                date.fromisoformat(str(raw_date))
            except ValueError:
                ctx.add_error(f"{prefix}.rate_date must be YYYY-MM-DD, got {raw_date!r}")

        raw_ts = entry.get("retrieved_at")
        if raw_ts in (None, ""):
            ctx.add_error(f"{prefix}.retrieved_at is required")
        else:
            try:
                parse_iso_to_utc(str(raw_ts))
            except ValueError as exc:
                ctx.add_error(f"{prefix}.retrieved_at: {exc}")

        fx_sid = entry.get("source_id")
        if not fx_sid:
            ctx.add_error(f"{prefix}.source_id is required")
        else:
            src = ctx.source_raw(str(fx_sid))
            if src is not None:
                res = check_provider(ctx.source_provider_raw(src), capability="fx")
                if not res["allowed"]:
                    ctx.add_error(f"{prefix}.source_id ({fx_sid}): {res.get('reason')}")


def validate_energy_pois_pool(ctx: _ValidationContext) -> None:
    """Validate every top-level energy_pois[] entry against regional provider gates."""
    if ctx.raw.get("energy_pois") is None:
        return
    if not ctx.bundle.energy_pois.is_list:
        ctx.add_error("energy_pois must be a list")
        return

    for anomaly in ctx.bundle.energy_pois.anomalies:
        if anomaly.kind == "non_object_entry" and anomaly.index is not None:
            ctx.add_error(f"energy_pois[{anomaly.index + 1}] must be an object")

    for poi_obj in ctx.bundle.energy_pois.items:
        poi = poi_obj.raw
        pid = str(poi.get("id") or (poi_obj.index + 1))
        prefix = f"energy_pois[{pid}]"

        poi_regions: list[str]
        if poi.get("jurisdiction"):
            try:
                poi_regions = [travel_region_for_jurisdiction(str(poi["jurisdiction"]))]
            except ValueError:
                poi_regions = ctx.trip_regions_clean
        elif poi_obj.route_id and poi_obj.route_id in ctx.bundle.routes:
            poi_regions = ctx.route_travel_regions(poi_obj.route_id)
        else:
            poi_regions = ctx.trip_regions_clean

        poi_sid = poi.get("source_id")
        if TRAVEL_REGION_OVERSEAS in poi_regions and not str(poi.get("local_name") or "").strip():
            ctx.add_error(f"{prefix}.local_name is required for Overseas energy POIs")
        if poi_sid and ctx.source_raw(str(poi_sid)) is not None:
            req_caps = (
                ("ev_charging", "poi", "maps_routing")
                if poi_obj.kind == "charging_station"
                else ("poi", "maps_routing", "ev_charging")
            )
            ok, reason = ctx.source_allowed_for_regions(str(poi_sid), poi_regions, req_caps)
            if not ok:
                ctx.add_error(f"{prefix}.source_id ({poi_sid}): {reason}")


def _has_verified_date_line_ticket(
    ctx: _ValidationContext,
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

    for leg in ctx.primary_legs:
        tkt_obj = leg.ticket
        if tkt_obj is None:
            continue
        if (
            tkt_obj.depart_at_utc is None
            or tkt_obj.arrive_at_utc is None
            or tkt_obj.depart_offset_min is None
            or tkt_obj.arrive_offset_min is None
        ):
            continue
        if tkt_obj.depart_local_date != d_curr or tkt_obj.arrive_local_date != d_next:
            continue
        if tkt_obj.local_day_delta != expected_delta:
            continue
        elapsed_hours = (tkt_obj.arrive_at_utc - tkt_obj.depart_at_utc).total_seconds() / 3600.0
        if not (0.0 < elapsed_hours < 36.0):
            continue
        if expected_delta == 2 and tkt_obj.idl_crossing_direction != "westbound":
            continue
        if expected_delta == 0 and tkt_obj.idl_crossing_direction != "eastbound":
            continue
        if expected_delta not in (0, 2):
            continue

        if curr_zi is not None and next_zi is not None:
            curr_day_off = tkt_obj.depart_at_utc.astimezone(curr_zi).utcoffset()
            next_day_off = tkt_obj.arrive_at_utc.astimezone(next_zi).utcoffset()
            if curr_day_off is None or next_day_off is None:
                continue
            day_tz_delta_hours = (next_day_off - curr_day_off).total_seconds() / 3600.0
            if expected_delta == 2 and day_tz_delta_hours < 12.0:
                continue
            if expected_delta == 0 and day_tz_delta_hours > -12.0:
                continue
            if abs(curr_day_off.total_seconds() - tkt_obj.depart_offset_min * 60) > 4 * 3600:
                continue
            if abs(next_day_off.total_seconds() - tkt_obj.arrive_offset_min * 60) > 4 * 3600:
                continue
        return True
    return False


def validate_date_chain(ctx: _ValidationContext) -> None:
    """Validate daily_plans start/end grounding and strict bidirectional date_line_crossing transitions."""
    daily_plans = ctx.bundle.daily_plans.items
    parsed_day_dates = ctx.parsed_day_dates

    if ctx.start_date is not None and parsed_day_dates and parsed_day_dates[0] is not None:
        if parsed_day_dates[0] != ctx.start_date:
            ctx.add_error(f"daily_plans[1].date ({parsed_day_dates[0]}) must match trip.start_date ({ctx.start_date})")
    if ctx.end_date is not None and parsed_day_dates and parsed_day_dates[-1] is not None:
        if parsed_day_dates[-1] != ctx.end_date:
            ctx.add_error(
                f"daily_plans[{len(daily_plans)}].date ({parsed_day_dates[-1]}) must match trip.end_date ({ctx.end_date})"
            )

    if daily_plans:
        first_day = daily_plans[0].raw
        if first_day.get("date_gap_reason"):
            ctx.add_error("daily_plans[1].date_gap_reason cannot be set on the first itinerary day")
        if first_day.get("date_repeat_reason"):
            ctx.add_error("daily_plans[1].date_repeat_reason cannot be set on the first itinerary day")

    for idx in range(len(daily_plans) - 1):
        curr_day = daily_plans[idx].raw
        next_day = daily_plans[idx + 1].raw
        d_curr = parsed_day_dates[idx]
        d_next = parsed_day_dates[idx + 1]
        day_label = f"daily_plans[{idx + 2}]"
        gap_reason = next_day.get("date_gap_reason")
        repeat_reason = next_day.get("date_repeat_reason")

        if gap_reason and repeat_reason:
            ctx.add_error(f"{day_label} cannot set both date_gap_reason and date_repeat_reason")
            continue
        if gap_reason not in (None, "", "date_line_crossing"):
            ctx.add_error(f"{day_label}.date_gap_reason is invalid: {gap_reason!r}")
            continue
        if repeat_reason not in (None, "", "date_line_crossing"):
            ctx.add_error(f"{day_label}.date_repeat_reason is invalid: {repeat_reason!r}")
            continue
        if d_curr is None or d_next is None:
            continue

        delta_days = (d_next - d_curr).days
        if delta_days == 1:
            if gap_reason:
                ctx.add_error(
                    f"{day_label}.date_gap_reason={gap_reason!r} cannot be used on normal +1 day progression"
                )
            if repeat_reason:
                ctx.add_error(
                    f"{day_label}.date_repeat_reason={repeat_reason!r} cannot be used on normal +1 day progression"
                )
            continue

        if delta_days == 2 and gap_reason == "date_line_crossing" and not repeat_reason:
            if _has_verified_date_line_ticket(
                ctx,
                d_curr,
                d_next,
                expected_delta=2,
                curr_tz=str(curr_day.get("timezone") or ""),
                next_tz=str(next_day.get("timezone") or ""),
            ):
                continue
        if delta_days == 0 and repeat_reason == "date_line_crossing" and not gap_reason:
            if _has_verified_date_line_ticket(
                ctx,
                d_curr,
                d_next,
                expected_delta=0,
                curr_tz=str(curr_day.get("timezone") or ""),
                next_tz=str(next_day.get("timezone") or ""),
            ):
                continue

        ctx.add_error(
            f"{day_label}.date ({d_next}) has invalid date progression from "
            f"daily_plans[{idx + 1}].date ({d_curr}) (delta={delta_days} day(s)); "
            "date_line_crossing requires matching primary-option cross-IDL ticket timestamps and adjacent day timezones"
        )


def _requires_travel_prep(ctx: _ValidationContext) -> bool:
    if TRAVEL_REGION_OVERSEAS in ctx.trip_regions_clean:
        return True
    trip_bc = ctx.trip.get("border_crossing")
    if isinstance(trip_bc, Mapping) and str(trip_bc.get("type") or "none").strip().lower() != "none":
        return True
    for opt_view in ctx.applicable_option_views:
        opt_bc = opt_view.raw.get("border_crossing")
        if isinstance(opt_bc, Mapping) and str(opt_bc.get("type") or "none").strip().lower() != "none":
            return True
        for leg in opt_view.legs.items:
            if leg.geo.border_crossing_type != "none":
                return True
    return False


def _has_passport_assumed_risk(ctx: _ValidationContext) -> bool:
    if ctx.has_risk(RISK_PASSPORT_JURISDICTION_ASSUMED):
        return True
    for risk in ctx.bundle.matching_risks(require_scope_coverage=True):
        text = f"{risk.code} {risk.raw.get('title', '')} {risk.raw.get('details', '')}".lower()
        has_doc = any(k in text for k in ("护照", "passport", "passport_jurisdiction"))
        has_assump = any(k in text for k in ("假设", "推定", "默认", "assumed", "inferred", "出发地"))
        if has_doc and has_assump:
            return True
    return False


def _has_transit_visa_risk(
    ctx: _ValidationContext,
    *,
    option_id: str | None = None,
    jurisdiction: str | None = None,
) -> bool:
    if ctx.has_risk(
        (
            RISK_TRANSIT_VISA_REQUIRED,
            "self_transfer_transit_visa",
            "cross_airport_transit_visa",
            "transit_visa",
        ),
        option_id=option_id,
        jurisdiction=jurisdiction,
    ):
        return True
    for risk in ctx.bundle.matching_risks(
        option_id=option_id,
        jurisdiction=jurisdiction,
        require_scope_coverage=True,
    ):
        text = f"{risk.code} {risk.raw.get('title', '')} {risk.raw.get('details', '')}".lower()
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
        if has_transit_kw and (risk.code in RISK_CODES_SELF_TRANSFER or risk.raw_severity in {"high", "critical"}):
            return True
    return False


def _collect_third_country_transits(
    ctx: _ValidationContext,
    origin_jur: str | None,
    dest_jurs: list[str],
) -> tuple[list[str], list[tuple[str, str, str]]]:
    endpoint_jurs = set(dest_jurs)
    if origin_jur:
        endpoint_jurs.add(origin_jur)
    transit_jurs: list[str] = []
    risky_transits: list[tuple[str, str, str]] = []

    def _record(
        jur_raw: Any,
        *,
        opt_id: str,
        is_self_transfer: bool = False,
        is_cross_airport: bool = False,
    ) -> None:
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
            entry = (opt_id, jur, "self-transfer")
            if entry not in risky_transits:
                risky_transits.append(entry)
        if is_cross_airport:
            entry = (opt_id, jur, "cross-airport")
            if entry not in risky_transits:
                risky_transits.append(entry)

    for opt_view in ctx.applicable_option_views:
        opt_id = opt_view.id or "<unknown>"
        legs = opt_view.legs.items
        conn_map = ctx.option_connected_legs.get(opt_id, {})

        # 1. Connected legs intermediate hubs
        for idx in conn_map:
            if idx <= 0 or idx >= len(legs):
                continue
            prev_leg, curr_leg = legs[idx - 1], legs[idx]
            prev_tkt = prev_leg.ticket.raw if prev_leg.ticket is not None else {}
            curr_tkt = curr_leg.ticket.raw if curr_leg.ticket is not None else {}
            arr_hub = (
                prev_tkt.get("destination_hub")
                if isinstance(prev_tkt.get("destination_hub"), Mapping)
                else prev_leg.raw.get("destination")
            )
            dep_hub = (
                curr_tkt.get("origin_hub")
                if isinstance(curr_tkt.get("origin_hub"), Mapping)
                else curr_leg.raw.get("origin")
            )
            conn = curr_leg.raw.get("connection") if isinstance(curr_leg.raw.get("connection"), Mapping) else {}
            is_st = curr_leg.connection.is_self_transfer if curr_leg.connection is not None else (conn.get("is_self_transfer") is True)
            arr_code = str(arr_hub.get("code") or "").strip().upper() if isinstance(arr_hub, Mapping) else ""
            dep_code = str(dep_hub.get("code") or "").strip().upper() if isinstance(dep_hub, Mapping) else ""
            both_flights = prev_leg.mode == "flight" and curr_leg.mode == "flight"
            is_xa = conn.get("cross_airport") is True or (both_flights and bool(arr_code and dep_code and arr_code != dep_code))
            for hub in (arr_hub, dep_hub):
                if isinstance(hub, Mapping) and hub.get("jurisdiction"):
                    _record(hub["jurisdiction"], opt_id=opt_id, is_self_transfer=is_st, is_cross_airport=is_xa)

        # 2. Multi-segment single tickets
        for leg in legs:
            if leg.ticket is None:
                continue
            tkt = leg.ticket.raw
            fd = tkt.get("flight_details") if isinstance(tkt.get("flight_details"), Mapping) else {}
            is_st = fd.get("is_self_transfer") is True
            fd_xa = fd.get("cross_airport_transfer") is True
            for raw_tj in fd.get("transit_jurisdictions") or []:
                _record(raw_tj, opt_id=opt_id, is_self_transfer=is_st, is_cross_airport=fd_xa)
            segments = fd.get("segments")
            if isinstance(segments, list) and len(segments) >= 2:
                for s_idx in range(len(segments) - 1):
                    s1, s2 = segments[s_idx], segments[s_idx + 1]
                    if not isinstance(s1, Mapping) or not isinstance(s2, Mapping):
                        continue
                    c1 = str(s1.get("destination_code") or "").strip().upper()
                    c2 = str(s2.get("origin_code") or "").strip().upper()
                    seg_xa = fd_xa or bool(c1 and c2 and c1 != c2)
                    mid_jurs = [
                        s1.get("destination_jurisdiction"),
                        s1["destination_hub"].get("jurisdiction") if isinstance(s1.get("destination_hub"), Mapping) else None,
                        s2.get("origin_jurisdiction"),
                        s2["origin_hub"].get("jurisdiction") if isinstance(s2.get("origin_hub"), Mapping) else None,
                    ]
                    for mj in mid_jurs:
                        if mj:
                            _record(mj, opt_id=opt_id, is_self_transfer=is_st, is_cross_airport=seg_xa)

    return transit_jurs, risky_transits


def _validate_entry_advisory_item(
    ctx: _ValidationContext,
    item: Any,
    idx: int,
) -> tuple[str, list[str]]:
    prefix = f"travel_prep.entry_advisories[{idx}]"
    if not isinstance(item, Mapping):
        ctx.add_error(f"{prefix} must be an object")
        return "", []

    raw_jurs = item.get("jurisdictions")
    valid_jurs: list[str] = []
    if not isinstance(raw_jurs, list) or not raw_jurs:
        ctx.add_error(f"{prefix}.jurisdictions must be a non-empty list of ISO-2 jurisdiction codes")
    else:
        for raw_j in raw_jurs:
            try:
                j = validate_jurisdiction(raw_j)
                if j not in valid_jurs:
                    valid_jurs.append(j)
            except ValueError as exc:
                ctx.add_error(f"{prefix}.jurisdictions: {exc}")

    scope = str(item.get("scope") or "").strip()
    if scope not in ENTRY_ADVISORY_SCOPES:
        ctx.add_error(
            f"{prefix}.scope must be one of {', '.join(sorted(ENTRY_ADVISORY_SCOPES))}; got {scope!r}"
        )
    elif scope == "schengen_area":
        non_sch = [j for j in valid_jurs if j not in SCHENGEN_JURISDICTIONS]
        if non_sch:
            ctx.add_error(
                f"{prefix} (scope='schengen_area') contains non-Schengen jurisdiction(s): {', '.join(non_sch)}"
            )

    basis = item.get("passport_basis")
    has_basis = (isinstance(basis, str) and bool(basis.strip())) or (
        isinstance(basis, list) and any(str(x).strip() for x in basis)
    )
    if not has_basis:
        ctx.add_error(f"{prefix}.passport_basis is required")

    policy_summary = str(item.get("policy_summary") or "").strip()
    if not policy_summary:
        ctx.add_error(f"{prefix}.policy_summary is required")

    v_status = str(item.get("verification_status") or "").strip()
    if v_status not in ENTRY_VERIFICATION_STATUSES:
        ctx.add_error(
            f"{prefix}.verification_status must be one of {', '.join(sorted(ENTRY_VERIFICATION_STATUSES))}; got {v_status!r}"
        )

    portal_url = str(item.get("official_portal_url") or "").strip()
    if not is_valid_http_url(portal_url):
        ctx.add_error(f"{prefix}.official_portal_url must be a valid http(s) URL")
    elif resolve_provider(portal_url)["status"] == "blacklisted":
        ctx.add_error(f"{prefix}.official_portal_url references a blacklisted/static dataset source")

    if item.get("recheck_before_departure") is not True:
        ctx.add_error(f"{prefix}.recheck_before_departure must be true")

    sid = item.get("source_id")
    if v_status == "official_source_checked":
        if not sid:
            ctx.add_error(f"{prefix}.source_id is required when verification_status is 'official_source_checked'")
        else:
            src = ctx.source_raw(str(sid))
            if src is not None:
                res = check_provider(ctx.source_provider_raw(src), capability="entry_official")
                if not res["allowed"]:
                    ctx.add_error(
                        f"{prefix}.source_id ({sid}) for official_source_checked must point to an official_portal source: "
                        f"{res.get('reason')}"
                    )
                src_url = src.get("url")
                if src_url and not is_official_portal_url(src_url):
                    ctx.add_error(
                        f"{prefix}.source_id ({sid}) URL {src_url!r} is not a recognized official government/embassy/carrier domain"
                    )
        if is_valid_http_url(portal_url) and not is_official_portal_url(portal_url):
            ctx.add_error(
                f"{prefix}.official_portal_url ({portal_url!r}) for official_source_checked must point to an official "
                "government, embassy, immigration, or carrier portal domain"
            )
    elif v_status == "unverified_requires_check":
        low_summary = policy_summary.lower()
        if any(phrase in low_summary for phrase in _UNCONDITIONAL_VISAFREE_PHRASES):
            ctx.add_error(
                f"{prefix} (unverified_requires_check) cannot assert unconditional visa-free entry without official verification"
            )

    return scope, valid_jurs


def _validate_entry_coverage(
    ctx: _ValidationContext,
    parsed_entries: list[tuple[str, list[str]]],
    origin_jur: str | None,
    dest_jurs: list[str],
) -> None:
    trip_bc = ctx.trip.get("border_crossing") if isinstance(ctx.trip.get("border_crossing"), Mapping) else {}
    has_mainland_hmt = str(trip_bc.get("type") or "") == "mainland_hmt" or (
        origin_jur == "CN" and any(j in HMT_JURISDICTIONS for j in dest_jurs)
    )
    for opt_view in ctx.applicable_option_views:
        for leg in opt_view.legs.items:
            if leg.geo.border_crossing_type == "mainland_hmt":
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
            ctx.add_error(
                "travel_prep.entry_advisories must list each Mainland-HMT jurisdiction (HK/MO/TW) in its own "
                "separate scope='hmt_crossing' entry"
            )
        for hmt_j in hmt_dests:
            if hmt_j not in single_hmt_covered:
                ctx.add_error(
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
            ctx.add_error(
                f"travel_prep.entry_advisories missing destination/schengen_area coverage for {dj}"
            )

    transit_jurs, risky_transits = _collect_third_country_transits(ctx, origin_jur, dest_jurs)
    transit_covered = {j for scope, jurs in parsed_entries if scope == "transit" for j in jurs}
    for tj in transit_jurs:
        if tj not in transit_covered:
            ctx.add_error(
                f"travel_prep.entry_advisories missing scope='transit' entry for third-country transit jurisdiction {tj}"
            )
    uncovered_transits = [
        (oid, j, tag)
        for oid, j, tag in risky_transits
        if not _has_transit_visa_risk(ctx, option_id=oid, jurisdiction=j)
    ]
    if uncovered_transits:
        summary = ", ".join(dict.fromkeys(f"{j} ({tag})" for _oid, j, tag in uncovered_transits))
        ctx.add_error(
            f"third-country {summary} transfer requires a transit-visa / baggage-recheck risk "
            f"('{RISK_TRANSIT_VISA_REQUIRED}') in risks[]"
        )


def validate_travel_prep(ctx: _ValidationContext) -> None:
    """Validate two-layer travel_prep and traveler_documents when overseas or cross-border applies."""
    if not _requires_travel_prep(ctx):
        return

    origin_jur: str | None = None
    origin = ctx.trip.get("origin")
    if isinstance(origin, Mapping) and origin.get("jurisdiction"):
        try:
            origin_jur = validate_jurisdiction(origin["jurisdiction"])
        except ValueError:
            pass

    dest_jurs: list[str] = []
    for place in ctx.trip.get("destinations") or []:
        if isinstance(place, Mapping) and place.get("jurisdiction"):
            try:
                j = validate_jurisdiction(place["jurisdiction"])
                if j not in dest_jurs:
                    dest_jurs.append(j)
            except ValueError:
                pass

    # 1. Traveler documents passport_jurisdictions check
    tdocs = ctx.trip.get("traveler_documents")
    if tdocs is not None and not isinstance(tdocs, Mapping):
        ctx.add_error("trip.traveler_documents must be an object")
        tdocs = {}
    raw_passports = (tdocs or {}).get("passport_jurisdictions")
    valid_passports: list[str] = []
    if isinstance(raw_passports, list):
        for raw_p in raw_passports:
            try:
                valid_passports.append(validate_jurisdiction(raw_p))
            except ValueError as exc:
                ctx.add_error(f"trip.traveler_documents.passport_jurisdictions: {exc}")
    elif raw_passports is not None:
        ctx.add_error("trip.traveler_documents.passport_jurisdictions must be a list")

    if not valid_passports:
        assumed_label = origin_jur or "origin"
        if not _has_passport_assumed_risk(ctx):
            ctx.add_error(
                "trip.traveler_documents.passport_jurisdictions is omitted on a cross-border/overseas trip "
                f"and requires a '{RISK_PASSPORT_JURISDICTION_ASSUMED}' risk entry in risks[] declaring "
                f"origin-based ({assumed_label}) passport assumption"
            )
        else:
            ctx.add_warning(
                RISK_PASSPORT_JURISDICTION_ASSUMED,
                f"跨境/境外行程未声明 trip.traveler_documents.passport_jurisdictions，"
                f"已按出发地法域（{assumed_label}）推定护照/证件口径并在 risks[] 显式留痕。",
                day_index=None,
                severity="medium",
            )

    # 2. Top-level travel_prep & mandatory disclaimer
    tp = ctx.raw.get("travel_prep")
    if not isinstance(tp, Mapping) or not tp:
        ctx.add_error("travel_prep is required when travel_regions includes 'overseas' or border_crossing != 'none'")
        return

    disclaimer = str(tp.get("disclaimer") or "").strip()
    disc_low = disclaimer.lower()
    if not disclaimer:
        ctx.add_error("travel_prep.disclaimer is required")
    elif not (
        any(tok in disc_low for tok in _DISCLAIMER_OFFICIAL_TOKENS)
        and any(tok in disc_low for tok in _DISCLAIMER_CARRIER_TOKENS)
    ):
        ctx.add_error(
            "travel_prep.disclaimer must require pre-departure recheck with BOTH official government/embassy portals "
            "and the operating airline/carrier"
        )

    # 3. Dynamic layer: entry_advisories[] + scenario coverage
    raw_entries = tp.get("entry_advisories")
    if not isinstance(raw_entries, list) or not raw_entries:
        ctx.add_error("travel_prep.entry_advisories must be a non-empty list")
        parsed_entries: list[tuple[str, list[str]]] = []
    else:
        parsed_entries = [
            _validate_entry_advisory_item(ctx, item, idx)
            for idx, item in enumerate(raw_entries, start=1)
        ]

    _validate_entry_coverage(ctx, parsed_entries, origin_jur, dest_jurs)

    # 4. Practical layer: practical_essentials (4 mandatory keys when overseas)
    if TRAVEL_REGION_OVERSEAS in ctx.trip_regions_clean:
        pe = tp.get("practical_essentials")
        if not isinstance(pe, Mapping):
            ctx.add_error("travel_prep.practical_essentials is required when travel_regions includes 'overseas'")
        else:
            for req_key in ("payments", "connectivity", "power_and_plugs", "emergency_and_local_rules"):
                val = pe.get(req_key)
                if not (isinstance(val, str) and val.strip()):
                    ctx.add_error(f"travel_prep.practical_essentials.{req_key} is required for overseas trips")


def _flatten_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(_flatten_text(item) for item in value)
    if isinstance(value, Mapping):
        return " ".join(_flatten_text(v) for v in value.values())
    return str(value)


def _has_driver_license_assumed_risk(
    ctx: _ValidationContext,
    *,
    option_drive_jurs: list[tuple[str, list[str]]] = (),
) -> bool:
    targets: list[tuple[str | None, str | None]] = [
        (opt_id, jur) for opt_id, jurs in option_drive_jurs for jur in jurs
    ] or [(None, None)]

    def _covered(opt_id: str | None, jur: str | None) -> bool:
        if ctx.has_risk(RISK_DRIVER_LICENSE_JURISDICTION_ASSUMED, option_id=opt_id, jurisdiction=jur):
            return True
        for risk in ctx.bundle.matching_risks(
            option_id=opt_id,
            jurisdiction=jur,
            require_scope_coverage=True,
        ):
            text = f"{risk.code} {risk.raw.get('title', '')} {risk.raw.get('details', '')}".lower()
            has_lic = any(k in text for k in ("驾照", "驾驶证", "driver_license", "license"))
            has_assump = any(k in text for k in ("假设", "推定", "默认", "assumed", "inferred", "出发地"))
            if has_lic and has_assump:
                return True
        return False

    return all(_covered(opt_id, jur) for opt_id, jur in targets)


def _collect_overseas_driving_context(ctx: _ValidationContext) -> dict[str, Any]:
    overseas_drive_jurs: list[str] = []
    ev_overseas_jurs: set[str] = set()
    option_drive_jurs: list[tuple[str, list[str]]] = []
    unpassed_vignette_legs: list[tuple[str, str, list[str]]] = []
    cross_border_rentals: list[str] = []
    cross_border_rental_opt_ids: list[str] = []

    fallback_overseas_jurs: list[str] = []
    for dest in ctx.trip.get("destinations") or []:
        if isinstance(dest, Mapping) and dest.get("jurisdiction"):
            try:
                j = validate_jurisdiction(dest["jurisdiction"])
                if travel_region_for_jurisdiction(j) == TRAVEL_REGION_OVERSEAS and j not in fallback_overseas_jurs:
                    fallback_overseas_jurs.append(j)
            except ValueError:
                pass

    for opt_view in ctx.applicable_option_views:
        opt_id = opt_view.id or "<unknown>"
        opt_jurs: list[str] = []
        toll_passes_by_id = {
            p.id: p.raw
            for p in opt_view.passes.items
            if p.id and str(p.raw.get("kind") or "").strip().lower() == "toll_pass"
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

        for leg in opt_view.driving_legs:
            r_id = leg.route_id or ""
            route_raw: Mapping[str, Any] = leg.route.raw if leg.route is not None else {}
            leg_jurs = extract_route_jurisdictions(route_raw, linked_legs=[leg.raw])
            r_regions = effective_route_travel_regions(route_raw, ctx.trip_regions_clean, linked_legs=[leg.raw])
            overseas_jurs = [j for j in leg_jurs if travel_region_for_jurisdiction(j) == TRAVEL_REGION_OVERSEAS]
            if not overseas_jurs and TRAVEL_REGION_OVERSEAS in r_regions:
                overseas_jurs = list(fallback_overseas_jurs)

            for j in overseas_jurs:
                if j not in overseas_drive_jurs:
                    overseas_drive_jurs.append(j)
                if j not in opt_jurs:
                    opt_jurs.append(j)

            # Unified strict-uniqueness vehicle resolution (no unknown-ID or ownership-mismatch fallthrough)
            veh = (
                leg.vehicle.vehicle
                if (leg.vehicle.status == "resolved" and not leg.vehicle.ownership_mismatch)
                else None
            )
            if veh is not None and veh.energy_bucket == "ev":
                ev_overseas_jurs.update(overseas_jurs)

            bound_pass_id = str(route_raw.get("pass_id") or "")
            has_bound_toll_pass = (
                str(route_raw.get("toll_status") or "") == "pass_covered"
                and bound_pass_id in toll_passes_by_id
            )
            if has_bound_toll_pass:
                declared = pass_declared_jurs.get(bound_pass_id) or set()
                if declared:
                    covered_vignette_jurs.update(declared)
                    remaining = [j for j in overseas_jurs if j not in declared]
                    if remaining and route_raw.get("uses_motorway") is not False:
                        opt_motorway_legs.append((r_id or leg.id or "<leg>", remaining))
                else:
                    covered_vignette_jurs.update(overseas_jurs)
            elif overseas_jurs and route_raw.get("uses_motorway") is not False:
                opt_motorway_legs.append((r_id or leg.id or "<leg>", overseas_jurs))

            if leg.mode == "rental_car":
                vk = leg.rental_vehicle_key or "__default_rental__"
                rental_jurs_by_veh.setdefault(vk, set()).update(leg_jurs)
                bc_type = leg.geo.border_crossing_type
                if bc_type != "none" or len(set(leg_jurs)) > 1:
                    cross_border_rentals.append(f"{opt_id}:{leg.id or r_id} ({bc_type})")
                    if opt_id not in cross_border_rental_opt_ids:
                        cross_border_rental_opt_ids.append(opt_id)

        for leg_ref, leg_jurs in opt_motorway_legs:
            uncovered = [j for j in leg_jurs if j not in covered_vignette_jurs]
            if uncovered:
                unpassed_vignette_legs.append((opt_id, leg_ref, uncovered))

        for vk, v_jurs in rental_jurs_by_veh.items():
            if len(v_jurs) > 1:
                cross_border_rentals.append(f"{opt_id}:{vk} ({'/'.join(sorted(v_jurs))})")
                if opt_id not in cross_border_rental_opt_ids:
                    cross_border_rental_opt_ids.append(opt_id)

        if opt_jurs:
            option_drive_jurs.append((opt_id, opt_jurs))

    return {
        "overseas_drive_jurs": overseas_drive_jurs,
        "ev_overseas_jurs": ev_overseas_jurs,
        "option_drive_jurs": option_drive_jurs,
        "unpassed_vignette_legs": unpassed_vignette_legs,
        "cross_border_rentals": cross_border_rentals,
        "cross_border_rental_opt_ids": cross_border_rental_opt_ids,
    }


def _validate_driving_advisory_item(
    ctx: _ValidationContext,
    item: Any,
    idx: int,
    ev_overseas_jurs: set[str],
) -> tuple[str | None, Mapping[str, Any]]:
    prefix = f"travel_prep.driving_advisories[{idx}]"
    if not isinstance(item, Mapping):
        ctx.add_error(f"{prefix} must be an object")
        return None, {}

    jur: str | None = None
    if item.get("jurisdiction") in (None, ""):
        ctx.add_error(f"{prefix}.jurisdiction is required")
    else:
        try:
            jur = validate_jurisdiction(item["jurisdiction"])
        except ValueError as exc:
            ctx.add_error(f"{prefix}.jurisdiction: {exc}")

    if not str(item.get("license_basis") or "").strip():
        ctx.add_error(f"{prefix}.license_basis is required")

    elig = str(item.get("eligibility_status") or "").strip()
    if elig not in DRIVING_ELIGIBILITY_STATUSES:
        ctx.add_error(
            f"{prefix}.eligibility_status must be one of {', '.join(DRIVING_ELIGIBILITY_STATUSES)}; got {elig!r}"
        )

    docs = item.get("required_documents")
    if not isinstance(docs, list) or not [d for d in docs if isinstance(d, str) and d.strip()]:
        ctx.add_error(f"{prefix}.required_documents must be a non-empty list")

    t_side = str(item.get("traffic_side") or "").strip().upper()
    if t_side not in TRAFFIC_SIDES:
        ctx.add_error(f"{prefix}.traffic_side must be one of {', '.join(TRAFFIC_SIDES)}; got {item.get('traffic_side')!r}")

    s_unit = str(item.get("speed_unit") or "").strip().lower()
    if s_unit not in SPEED_UNITS:
        ctx.add_error(f"{prefix}.speed_unit must be one of {', '.join(SPEED_UNITS)}; got {item.get('speed_unit')!r}")

    toll_sys = item.get("toll_system")
    if not isinstance(toll_sys, Mapping):
        ctx.add_error(f"{prefix}.toll_system must be an object with schemes[], summary, and payment_guidance")
    else:
        if not isinstance(toll_sys.get("schemes"), list):
            ctx.add_error(f"{prefix}.toll_system.schemes must be a list")
        if not str(toll_sys.get("summary") or "").strip():
            ctx.add_error(f"{prefix}.toll_system.summary is required")
        if not str(toll_sys.get("payment_guidance") or "").strip():
            ctx.add_error(f"{prefix}.toll_system.payment_guidance is required")

    rz = item.get("restricted_zones")
    if not isinstance(rz, Mapping):
        ctx.add_error(f"{prefix}.restricted_zones must be an object with has_zones (bool) and summary")
    else:
        if not isinstance(rz.get("has_zones"), bool):
            ctx.add_error(f"{prefix}.restricted_zones.has_zones must be a boolean")
        if not str(rz.get("summary") or "").strip():
            ctx.add_error(f"{prefix}.restricted_zones.summary is required")

    if not str(item.get("parking_rules_summary") or "").strip():
        ctx.add_error(f"{prefix}.parking_rules_summary is required")

    if not is_valid_http_url(item.get("official_portal_url")):
        ctx.add_error(f"{prefix}.official_portal_url must be a valid http(s) URL")

    sid = item.get("source_id")
    if not sid:
        ctx.add_error(f"{prefix}.source_id is required")
    elif ctx.source_raw(str(sid)) is not None:
        ok, reason = ctx.source_allowed_for_regions(
            str(sid), [TRAVEL_REGION_OVERSEAS], ("driving_official", "entry_official", "reference")
        )
        if not ok:
            ctx.add_error(f"{prefix}.source_id ({sid}): {reason}")

    if item.get("recheck_before_departure") is not True:
        ctx.add_error(f"{prefix}.recheck_before_departure must be true")

    if jur and jur in ev_overseas_jurs and not str(item.get("ev_charging_guidance") or "").strip():
        ctx.add_error(f"{prefix}.ev_charging_guidance is required for Overseas EV driving in {jur}")

    return jur, item


def _primary_has_parking_budget_or_free_assumption(ctx: _ValidationContext) -> tuple[bool, bool]:
    has_budget = False
    has_free_assumption = False
    cc = ctx.raw.get("cost_comparison") if isinstance(ctx.raw.get("cost_comparison"), Mapping) else {}
    if any(tok in _flatten_text(cc.get("assumptions")).lower() for tok in _FREE_PARKING_TOKENS):
        has_free_assumption = True

    primary_cc_entry: Mapping[str, Any] | None = None
    for opt_cc in cc.get("options") or []:
        if isinstance(opt_cc, Mapping) and str(opt_cc.get("option_id") or "") == ctx.daily_plan_option_id:
            primary_cc_entry = opt_cc
            break

    if primary_cc_entry is not None:
        comps = primary_cc_entry.get("components") if isinstance(primary_cc_entry.get("components"), Mapping) else {}
        if comps.get("parking") not in (None, ""):
            try:
                if parse_decimal(comps["parking"]) > 0:
                    has_budget = True
            except ValueError:
                pass
        if any(tok in _flatten_text(primary_cc_entry.get("assumptions")).lower() for tok in _FREE_PARKING_TOKENS):
            has_free_assumption = True
        return has_budget, has_free_assumption

    candidate, _is_override = ctx.bundle.cost_input(
        "parking_per_day",
        option_id=ctx.daily_plan_option_id or None,
    )
    if candidate is not None:
        try:
            amt, _cur = (
                parse_money(candidate)
                if isinstance(candidate, Mapping)
                else (parse_decimal(candidate), "CNY")
            )
            if amt > 0:
                has_budget = True
        except ValueError:
            pass

    return has_budget, has_free_assumption


def _validate_primary_overseas_driving_warnings(
    ctx: _ValidationContext,
    origin_jur: str | None,
    license_jurs: list[str],
) -> None:
    base_jur = origin_jur or (license_jurs[0] if license_jurs else None)
    base_side = traffic_side_for_jurisdiction(base_jur) if base_jur else None
    checked_day1_side_switch = False
    has_parking_budget, has_free_parking_global = _primary_has_parking_budget_or_free_assumption(ctx)
    primary_view = ctx.primary_option_view

    for d_idx, dp in enumerate(ctx.bundle.daily_plans.items, start=1):
        day = dp.raw
        driving = day.get("driving") if isinstance(day.get("driving"), Mapping) else {}
        day_rids: list[str] = []
        if driving.get("route_id"):
            day_rids.append(str(driving["route_id"]))
        for rid in driving.get("route_ids") or []:
            if rid and str(rid) not in day_rids:
                day_rids.append(str(rid))

        day_overseas_jurs: list[str] = []
        day_has_overseas_drive = False
        day_leg_ids = list(dp.leg_ids) + [str(lid) for lid in (driving.get("leg_ids") or []) if lid]
        for lid in day_leg_ids:
            leg = primary_view.legs.get(lid) if primary_view is not None else None
            if leg is None or not leg.is_driving:
                continue
            r_raw: Mapping[str, Any] = leg.route.raw if leg.route is not None else {}
            jurs = extract_route_jurisdictions(r_raw, linked_legs=[leg.raw])
            regs = effective_route_travel_regions(r_raw, ctx.trip_regions_clean, linked_legs=[leg.raw])
            if TRAVEL_REGION_OVERSEAS in regs:
                day_has_overseas_drive = True
            for j in jurs:
                if travel_region_for_jurisdiction(j) == TRAVEL_REGION_OVERSEAS and j not in day_overseas_jurs:
                    day_overseas_jurs.append(j)
        for rid in day_rids:
            if rid not in ctx.bundle.routes:
                continue
            regs = ctx.route_travel_regions(rid)
            if TRAVEL_REGION_OVERSEAS in regs:
                day_has_overseas_drive = True
            for j in ctx.route_jurisdictions(rid):
                if travel_region_for_jurisdiction(j) == TRAVEL_REGION_OVERSEAS and j not in day_overseas_jurs:
                    day_overseas_jurs.append(j)

        if not day_has_overseas_drive:
            continue

        # Warning 1: traffic_side_day1_reminder_missing on first switched driving day
        if not checked_day1_side_switch and base_side is not None:
            switched_sides = [
                traffic_side_for_jurisdiction(j)
                for j in day_overseas_jurs
                if traffic_side_for_jurisdiction(j) != base_side
            ]
            if switched_sides:
                checked_day1_side_switch = True
                target_side = switched_sides[0]
                tokens = _LHT_REMINDER_TOKENS if target_side == "LHT" else _RHT_REMINDER_TOKENS
                day_drive_text = (
                    f"{_flatten_text(day.get('notes'))} {_flatten_text(driving.get('summary'))} "
                    f"{_flatten_text(driving.get('notes'))}"
                ).lower()
                if not any(tok in day_drive_text for tok in tokens):
                    ctx.add_warning(
                        "traffic_side_day1_reminder_missing",
                        f"第 {d_idx} 天为跨通行方向（{base_side} -> {target_side}）首个境外驾驶日，"
                        "notes 与 driving.summary 缺少左行右舵/靠左(靠右)适应提醒。",
                        day_index=d_idx,
                        severity="medium",
                    )

        # Warning 2: parking_not_verified on overseas driving hotel days
        lodging = day.get("lodging") if isinstance(day.get("lodging"), Mapping) else {}
        if str(lodging.get("type") or "") == "hotel" and not has_parking_budget and not has_free_parking_global:
            hotel_obj = ctx.bundle.hotels.get(str(lodging.get("hotel_id") or ""))
            hotel: Mapping[str, Any] = hotel_obj.raw if hotel_obj is not None else {}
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
                ctx.add_warning(
                    "parking_not_verified",
                    f"第 {d_idx} 天境外自驾入住酒店，但当日笔记与酒店说明未提及停车/限行安排，"
                    "且停车预算为 0 又无免费停车假设。",
                    day_index=d_idx,
                    severity="medium",
                )


def validate_overseas_driving(ctx: _ValidationContext) -> None:
    """Validate overseas driver-license redlines, driving_advisories[], 4 risk mirrors, and 2 warnings."""
    drive_ctx = _collect_overseas_driving_context(ctx)
    overseas_drive_jurs: list[str] = drive_ctx["overseas_drive_jurs"]
    if not overseas_drive_jurs:
        return

    origin_jur: str | None = None
    origin = ctx.trip.get("origin")
    if isinstance(origin, Mapping) and origin.get("jurisdiction"):
        try:
            origin_jur = validate_jurisdiction(origin["jurisdiction"])
        except ValueError:
            pass

    tdocs = ctx.trip.get("traveler_documents") if isinstance(ctx.trip.get("traveler_documents"), Mapping) else {}
    raw_lics = tdocs.get("driver_license_jurisdictions")
    declared_lics: list[str] = []
    if isinstance(raw_lics, list):
        for raw_l in raw_lics:
            try:
                j = validate_jurisdiction(raw_l)
                if j not in declared_lics:
                    declared_lics.append(j)
            except ValueError as exc:
                ctx.add_error(f"trip.traveler_documents.driver_license_jurisdictions: {exc}")
    elif raw_lics is not None:
        ctx.add_error("trip.traveler_documents.driver_license_jurisdictions must be a list")

    license_assumed = not declared_lics
    license_jurs = declared_lics if declared_lics else ([origin_jur] if origin_jur else [])
    route_eval: dict[str, Any] | None = None
    if license_jurs:
        route_eval = evaluate_route_driving(license_jurs, overseas_drive_jurs, origin_jurisdiction=origin_jur)
        if route_eval["is_redline_blocked"]:
            basis_desc = f"inferred origin license {license_jurs}" if license_assumed else f"declared license(s) {license_jurs}"
            for dest_info in route_eval["destinations"]:
                if dest_info["is_redline_blocked"]:
                    ctx.add_error(
                        f"overseas driving license redline blocked for destination {dest_info['destination']} "
                        f"with {basis_desc}: {dest_info['block_reason']} "
                        "(mark affected driving/rental options as applicability='not_applicable')"
                    )
        elif license_assumed:
            if not _has_driver_license_assumed_risk(ctx, option_drive_jurs=drive_ctx["option_drive_jurs"]):
                ctx.add_error(
                    "trip.traveler_documents.driver_license_jurisdictions is omitted for Overseas driving "
                    f"and requires '{RISK_DRIVER_LICENSE_JURISDICTION_ASSUMED}' in risks[] declaring "
                    f"origin-based ({origin_jur}) driver license assumption"
                )
            else:
                ctx.add_warning(
                    RISK_DRIVER_LICENSE_JURISDICTION_ASSUMED,
                    f"涉境外自驾/租车方案未声明 driver_license_jurisdictions，已按出发地法域（{origin_jur}）"
                    "推定持证资格并在 risks[] 显式留痕。",
                    day_index=None,
                    severity="medium",
                )

    # Validate travel_prep.driving_advisories[] coverage & required fields
    tp = ctx.raw.get("travel_prep") if isinstance(ctx.raw.get("travel_prep"), Mapping) else {}
    raw_das = tp.get("driving_advisories")
    advisory_by_jur: dict[str, Mapping[str, Any]] = {}
    if not isinstance(raw_das, list) or not raw_das:
        ctx.add_error(
            "travel_prep.driving_advisories is required when any applicable Transport Option drives Overseas"
        )
    else:
        for idx, item in enumerate(raw_das, start=1):
            jur, adv = _validate_driving_advisory_item(ctx, item, idx, drive_ctx["ev_overseas_jurs"])
            if jur:
                advisory_by_jur[jur] = adv
        for jur in overseas_drive_jurs:
            if jur not in advisory_by_jur:
                ctx.add_error(
                    f"travel_prep.driving_advisories missing coverage for Overseas driving/transit jurisdiction {jur}"
                )

    # 4 High-risk hard mirrors (scoped strictly per affected option & jurisdiction)
    uncovered_vignette_jurs: list[str] = []
    seen_vig_pairs: set[tuple[str, str]] = set()
    for opt_id, _rid, leg_jurs in drive_ctx["unpassed_vignette_legs"]:
        for j in leg_jurs:
            adv_schemes = ((advisory_by_jur.get(j) or {}).get("toll_system") or {}).get("schemes") or []
            if not (is_mandatory_vignette_jurisdiction(j) or "vignette" in adv_schemes):
                continue
            pair = (opt_id, j)
            if pair in seen_vig_pairs:
                continue
            seen_vig_pairs.add(pair)
            if not ctx.has_risk(RISK_VIGNETTE_REQUIRED, option_id=opt_id, jurisdiction=j):
                if j not in uncovered_vignette_jurs:
                    uncovered_vignette_jurs.append(j)
    if uncovered_vignette_jurs:
        ctx.add_error(
            f"Overseas driving in mandatory vignette jurisdiction(s) {', '.join(uncovered_vignette_jurs)} without a bound "
            f"toll_pass requires '{RISK_VIGNETTE_REQUIRED}' in risks[]"
        )

    restricted_jurs_set = set((route_eval or {}).get("restricted_zone_jurisdictions") or [])
    for j in overseas_drive_jurs:
        adv = advisory_by_jur.get(j) or {}
        rz = adv.get("restricted_zones") if isinstance(adv.get("restricted_zones"), Mapping) else {}
        schemes = (adv.get("toll_system") or {}).get("schemes") or []
        if rz.get("has_zones") is True or any(s in ("congestion_charge", "mixed") for s in schemes):
            restricted_jurs_set.add(j)
    uncovered_restricted_jurs: list[str] = []
    for opt_id, opt_jurs in drive_ctx["option_drive_jurs"]:
        for j in opt_jurs:
            if j in restricted_jurs_set and not ctx.has_risk(
                RISK_RESTRICTED_DRIVING_ZONE, option_id=opt_id, jurisdiction=j
            ):
                if j not in uncovered_restricted_jurs:
                    uncovered_restricted_jurs.append(j)
    if uncovered_restricted_jurs:
        ctx.add_error(
            f"Overseas driving in restricted/congestion zone jurisdiction(s) {', '.join(uncovered_restricted_jurs)} "
            f"requires '{RISK_RESTRICTED_DRIVING_ZONE}' in risks[]"
        )

    switched_dest_jurs = {
        str(sw.get("to_jurisdiction") or "")
        for sw in ((route_eval or {}).get("traffic_side_switches") or [])
        if isinstance(sw, Mapping) and sw.get("to_jurisdiction")
    }
    distinct_drive_sides = {traffic_side_for_jurisdiction(j) for j in overseas_drive_jurs}
    side_switch_uncovered = False
    for opt_id, opt_jurs in drive_ctx["option_drive_jurs"]:
        for j in opt_jurs:
            if j in switched_dest_jurs and not ctx.has_risk(
                RISK_TRAFFIC_SIDE_SWITCH, option_id=opt_id, jurisdiction=j
            ):
                side_switch_uncovered = True
        if len({traffic_side_for_jurisdiction(j) for j in opt_jurs}) > 1 and not ctx.has_risk(
            RISK_TRAFFIC_SIDE_SWITCH, option_id=opt_id
        ):
            side_switch_uncovered = True
    if not switched_dest_jurs and len(distinct_drive_sides) > 1 and not ctx.has_risk(RISK_TRAFFIC_SIDE_SWITCH):
        side_switch_uncovered = True
    if side_switch_uncovered:
        ctx.add_error(
            f"Overseas driving involves a traffic-side switch (RHT <-> LHT) and requires '{RISK_TRAFFIC_SIDE_SWITCH}' in risks[]"
        )

    uncovered_cbr_opts = [
        opt_id
        for opt_id in drive_ctx["cross_border_rental_opt_ids"]
        if not ctx.has_risk(RISK_CROSS_BORDER_RENTAL_AUTHORIZATION, option_id=opt_id)
    ]
    if uncovered_cbr_opts:
        ctx.add_error(
            f"Cross-border rental_car ({', '.join(drive_ctx['cross_border_rentals'])}) requires "
            f"'{RISK_CROSS_BORDER_RENTAL_AUTHORIZATION}' in risks[]"
        )

    _validate_primary_overseas_driving_warnings(ctx, origin_jur, license_jurs)
