#!/usr/bin/env python3
"""Compute deterministic v2 multidimensional Transport Option cost comparisons."""

from __future__ import annotations

import argparse
import copy
import json
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from trip_bundle_v2 import (  # noqa: E402
    CANONICAL_COMPONENTS,
    COST_COMPARISON_SCHEMA_VERSION as SCHEMA_VERSION,
    TEMPLATE_MODE_REQUIREMENTS,
    TRAVEL_REGION_OVERSEAS,
    OptionView,
    ResolvedLeg,
    ResolvedRoute,
    ResolvedTicket,
    ResolvedVehicle,
    SettlementItem,
    TripBundle,
    evaluate_option_metrics,
    format_money_amount,
    fx_snapshot_key,
    is_v1_bundle,
    load_trip_bundle,
    normalize_energy_bucket,
    parse_decimal,
    parse_money,
    resolve_priority_profile,
    score_and_recommend,
    validate_currency,
)
from v1_compat import compare_v1_bundle  # noqa: E402

TOLL_EXACT_STATUSES = {"provided", "confirmed_zero"}
TOLL_ESTIMATE_STATUS = "missing_estimate"


@dataclass
class _LegPricingState:
    driving_distance_by_veh_idx: dict[int, Decimal] = field(default_factory=dict)
    resolved_vehicles_by_idx: dict[int, ResolvedVehicle] = field(default_factory=dict)
    rental_vehicles: list[ResolvedVehicle] = field(default_factory=list)
    seen_rental_veh_indices: set[int] = field(default_factory=set)
    ambiguous_rental_legs: list[str] = field(default_factory=list)
    unknown_rental_legs: list[str] = field(default_factory=list)
    mismatched_rental_legs: list[str] = field(default_factory=list)
    unpriced_hub_transfer_legs: list[ResolvedLeg] = field(default_factory=list)
    priced_hub_transfer_legs: int = 0
    explicit_in_dest_non_driving_legs: int = 0
    has_estimated: bool = False


def _raw_amount_str(value: Any) -> str:
    if isinstance(value, Mapping) and value.get("amount") not in (None, ""):
        return str(value["amount"])
    return str(value)


def _parse_money_field(value: Any, *, default_currency: str) -> tuple[Decimal, str]:
    if isinstance(value, Mapping):
        return parse_money(dict(value), default_currency=default_currency)
    return parse_decimal(value, "amount"), validate_currency(default_currency)


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _new_buckets() -> dict[str, list[SettlementItem]]:
    return {comp: [] for comp in CANONICAL_COMPONENTS}


def _add_bucket_item(
    buckets: dict[str, list[SettlementItem]],
    component: str,
    amount: Decimal,
    currency: str,
    *,
    min_amount: Decimal | None = None,
    max_amount: Decimal | None = None,
    range_currency: str | None = None,
) -> None:
    buckets[component].append(
        SettlementItem(
            amount=amount,
            currency=validate_currency(currency),
            min_amount=min_amount,
            max_amount=max_amount,
            range_currency=validate_currency(range_currency) if range_currency else None,
        )
    )


def _trip_days(tb: TripBundle) -> int:
    """Resolve trip days strictly from trip fields (never reads daily_plans per ADR-0002)."""
    raw_days = tb.trip_raw.get("days")
    if raw_days not in (None, ""):
        return max(1, int(raw_days))
    if tb.start_date is not None and tb.end_date is not None:
        delta = (tb.end_date - tb.start_date).days + 1
        if delta >= 1:
            return delta
    return 1


def _route_fare_multiplier(route_raw: Mapping[str, Any], mode: str, travelers: int) -> int:
    if route_raw.get("count") not in (None, ""):
        return int(route_raw["count"])
    if route_raw.get("per_person") is True:
        return travelers
    if route_raw.get("per_person") is False:
        return 1
    if mode == "taxi_rideshare":
        return 1
    return travelers


def _check_option_topology(opt: OptionView, missing_required: list[str]) -> bool:
    """Validate leg references, outbound/return closure, and template mode signature."""
    opt_id = opt.id or "<unknown>"
    legs = opt.legs.items
    missing_trunk_leg = False
    if not legs:
        missing_required.append(f"{opt_id} transport legs")
        missing_trunk_leg = True

    for leg in legs:
        leg_id = leg.id or f"leg-{leg.index + 1}"
        if not leg.route_id and not leg.ticket_id:
            missing_required.append(f"{opt_id} leg {leg_id} missing route_id/ticket_id")
            if leg.is_trunk:
                missing_trunk_leg = True
        if leg.route_id and leg.route is None:
            missing_required.append(f"{opt_id} missing route {leg.route_id}")
            if leg.is_trunk:
                missing_trunk_leg = True
        if leg.ticket_id and leg.ticket is None:
            missing_required.append(f"{opt_id} missing ticket {leg.ticket_id}")
            if leg.is_trunk:
                missing_trunk_leg = True

    if not any(leg.role == "outbound" for leg in legs):
        missing_required.append(f"{opt_id} outbound leg")
        missing_trunk_leg = True
    if not opt.bundle.is_one_way and not any(leg.role == "return" for leg in legs):
        missing_required.append(f"{opt_id} return leg")
        missing_trunk_leg = True

    trunk_modes = {leg.mode for leg in legs if leg.is_trunk}
    all_modes = {leg.mode for leg in legs}
    template = opt.template or "custom"
    for req_mode, scope, blocks_trunk in TEMPLATE_MODE_REQUIREMENTS.get(template, ()):
        mode_pool = trunk_modes if scope == "trunk" else all_modes
        if req_mode not in mode_pool:
            missing_required.append(f"{opt_id} {req_mode} leg")
            if blocks_trunk:
                missing_trunk_leg = True
    return missing_trunk_leg


def price_option_passes(
    opt: OptionView,
    buckets: dict[str, list[SettlementItem]],
    missing_required: list[str],
) -> None:
    """Price option-level passes once per option (pass_covered legs never double-count)."""
    opt_id = opt.id or "<unknown>"
    travelers = opt.bundle.travelers
    for p in opt.passes.items:
        p_id = p.id or "<unknown>"
        p_kind = str(p.raw.get("kind") or "").strip().lower()
        p_cost = p.raw.get("cost")
        if p_cost is None:
            missing_required.append(f"{opt_id} pass {p_id} cost")
            continue
        cost_amt, cost_cur = parse_money(dict(p_cost))
        if p.raw.get("quantity") not in (None, ""):
            qty = int(p.raw["quantity"])
        elif p.raw.get("per_person") is not None:
            qty = travelers if bool(p.raw["per_person"]) else 1
        elif p_kind in ("rail_pass", "transit_pass"):
            qty = travelers
        else:
            qty = 1
        if qty > 0 and cost_amt > 0:
            _add_bucket_item(buckets, "passes", cost_amt * qty, cost_cur)


def price_option_fees(
    opt: OptionView,
    buckets: dict[str, list[SettlementItem]],
    missing_required: list[str],
) -> None:
    """Price applicable top-level trip_fees[] and option-scoped option_fees[]."""
    opt_id = opt.id or "<unknown>"
    travelers = opt.bundle.travelers

    for fee in opt.applicable_trip_fees:
        f_raw = fee.raw
        if f_raw.get("cost") is None:
            missing_required.append(
                f"{opt_id} trip_fee {f_raw.get('label', f_raw.get('kind', '<unknown>'))} cost"
            )
            continue
        f_amt, f_cur = parse_money(dict(f_raw["cost"]))
        if f_raw.get("quantity") not in (None, ""):
            mult = int(f_raw["quantity"])
        else:
            mult = travelers if f_raw.get("per_person") is True else 1
        if f_amt > 0 and mult > 0:
            _add_bucket_item(buckets, "entry_and_option_fees", f_amt * mult, f_cur)

    for raw_fee in opt.raw.get("option_fees") or ():
        if not isinstance(raw_fee, Mapping):
            continue
        if raw_fee.get("cost") is None:
            missing_required.append(
                f"{opt_id} option_fee {raw_fee.get('label', raw_fee.get('kind', '<unknown>'))} cost"
            )
            continue
        f_amt, f_cur = parse_money(dict(raw_fee["cost"]))
        if raw_fee.get("quantity") not in (None, ""):
            mult = int(raw_fee["quantity"])
        else:
            mult = travelers if raw_fee.get("per_person") is True else 1
        if f_amt > 0 and mult > 0:
            _add_bucket_item(buckets, "entry_and_option_fees", f_amt * mult, f_cur)


def _price_ticket(
    opt: OptionView,
    buckets: dict[str, list[SettlementItem]],
    ticket: ResolvedTicket,
    *,
    component: str,
    leg_mode: str,
    needs_checked_baggage: bool,
    missing_required: list[str],
    assumptions: list[str],
) -> bool:
    """Price a ticket into `component` and `ticket_taxes_and_baggage`. Returns True if reference_range used."""
    opt_id = opt.id or "<unknown>"
    t_raw = ticket.raw
    t_id = ticket.id or "<unknown>"
    travelers = opt.bundle.travelers
    count = int(t_raw["count"]) if t_raw.get("count") not in (None, "") else travelers
    fare_status = str(t_raw.get("fare_status") or "live_exact").strip().lower()
    transport_type = ticket.transport_type or leg_mode.strip().lower()
    used_estimated = False

    if fare_status == "pass_covered":
        pass_id = t_raw.get("pass_id")
        if not pass_id or str(pass_id) not in opt.passes:
            missing_required.append(f"{opt_id} ticket {t_id} pass_id")
    elif fare_status == "reference_range":
        fare_range = t_raw.get("fare_range")
        valid_range = False
        r_min = Decimal("0")
        r_max = Decimal("0")
        r_cur = opt.bundle.settlement_currency
        if isinstance(fare_range, Mapping):
            try:
                r_min = parse_decimal(fare_range.get("min"), "fare_range.min")
                r_max = parse_decimal(fare_range.get("max"), "fare_range.max")
                r_cur = validate_currency(fare_range.get("currency"))
                if r_min >= 0 and r_max >= r_min:
                    valid_range = True
            except ValueError:
                valid_range = False
        if not valid_range:
            missing_required.append(f"{opt_id} ticket {t_id} fare_range")
        else:
            if t_raw.get("fare") is not None:
                point_amt, point_cur = parse_money(dict(t_raw["fare"]))
                if point_amt < 0:
                    missing_required.append(f"{opt_id} ticket {t_id} fare")
                else:
                    _add_bucket_item(
                        buckets,
                        component,
                        point_amt * count,
                        point_cur,
                        min_amount=r_min * count,
                        max_amount=r_max * count,
                        range_currency=r_cur,
                    )
                    used_estimated = True
            else:
                midpoint = (r_min + r_max) / Decimal("2")
                _add_bucket_item(
                    buckets,
                    component,
                    midpoint * count,
                    r_cur,
                    min_amount=r_min * count,
                    max_amount=r_max * count,
                    range_currency=r_cur,
                )
                used_estimated = True
            if used_estimated:
                assumptions.append(
                    f"票段 {t_id} 采用参考价格区间估算（{r_min}–{r_max} {r_cur}）。"
                )
    elif fare_status == "unavailable_schedule_only":
        missing_required.append(f"{opt_id} ticket {t_id} fare (unavailable_schedule_only)")
    else:
        if t_raw.get("fare") is None:
            missing_required.append(f"{opt_id} ticket {t_id} price")
        else:
            fare_amt, fare_cur = parse_money(dict(t_raw["fare"]))
            if fare_amt <= 0 and not t_raw.get("confirmed_zero_fare"):
                missing_required.append(f"{opt_id} ticket {t_id} price")
            else:
                _add_bucket_item(buckets, component, fare_amt * count, fare_cur)

    # Taxes gate (strict for flights; honors taxes_included=False on any ticket)
    taxes_included = t_raw.get("taxes_included")
    taxes_and_fees = t_raw.get("taxes_and_fees")
    if transport_type == "flight" and taxes_included is None:
        missing_required.append(f"{opt_id} flight {t_id} taxes_included")
    elif taxes_included is False:
        if taxes_and_fees is None:
            missing_required.append(f"{opt_id} ticket {t_id} taxes_and_fees")
        else:
            tax_amt, tax_cur = parse_money(dict(taxes_and_fees))
            if tax_amt < 0:
                missing_required.append(f"{opt_id} ticket {t_id} taxes_and_fees")
            elif tax_amt > 0:
                _add_bucket_item(buckets, "ticket_taxes_and_baggage", tax_amt * count, tax_cur)

    # Checked baggage gate for flights
    if transport_type == "flight" and needs_checked_baggage:
        fd = t_raw.get("flight_details") if isinstance(t_raw.get("flight_details"), Mapping) else {}
        bag = fd.get("checked_baggage") if isinstance(fd.get("checked_baggage"), Mapping) else {}
        if bag.get("included") is not True:
            extra_fee = bag.get("extra_fee")
            if extra_fee is None:
                missing_required.append(f"{opt_id} flight {t_id} checked_baggage extra_fee")
            else:
                bag_count_raw = (
                    bag.get("count")
                    if bag.get("count") not in (None, "")
                    else t_raw.get("checked_baggage_count")
                )
                bag_count = int(bag_count_raw) if bag_count_raw not in (None, "") else count
                bag_amt, bag_cur = parse_money(dict(extra_fee))
                if bag_amt < 0:
                    missing_required.append(f"{opt_id} flight {t_id} checked_baggage extra_fee")
                elif bag_amt > 0 and bag_count > 0:
                    _add_bucket_item(buckets, "ticket_taxes_and_baggage", bag_amt * bag_count, bag_cur)

    return used_estimated


def _price_route_toll(
    opt: OptionView,
    buckets: dict[str, list[SettlementItem]],
    route: ResolvedRoute,
    *,
    dist: Decimal,
    settlement_currency: str,
    missing_required: list[str],
    assumptions: list[str],
) -> None:
    opt_id = opt.id or "<unknown>"
    r_id = route.id or "<unknown>"
    r_raw = route.raw

    def _apply_toll_estimate() -> None:
        toll_per_km, _ = opt.cost_input("toll_per_km")
        if toll_per_km is not None:
            rate_amt, rate_cur = _parse_money_field(toll_per_km, default_currency=settlement_currency)
            _add_bucket_item(buckets, "tolls", dist * rate_amt, rate_cur)
            assumptions.append(
                f"缺失精确过路费路段按 {_raw_amount_str(toll_per_km)} {rate_cur}/km 估算。"
            )
        elif dist > 0:
            assumptions.append("Toll cost is missing for at least one driving route.")
            missing_required.append(f"{opt_id} route {r_id} toll")

    toll_status = route.toll_status
    if toll_status == "pass_covered":
        pass_id = r_raw.get("pass_id")
        if not pass_id or str(pass_id) not in opt.passes:
            missing_required.append(f"{opt_id} route {r_id} pass_id")
    elif toll_status in TOLL_EXACT_STATUSES:
        if r_raw.get("toll") is None:
            if toll_status == "provided":
                assumptions.append("Toll cost is missing for at least one driving route.")
                missing_required.append(f"{opt_id} route {r_id} toll")
        else:
            toll_amt, toll_cur = parse_money(dict(r_raw["toll"]))
            if toll_amt > 0:
                _add_bucket_item(buckets, "tolls", toll_amt, toll_cur)
    elif toll_status == TOLL_ESTIMATE_STATUS:
        _apply_toll_estimate()
    else:
        if r_raw.get("toll") is not None:
            toll_amt, toll_cur = parse_money(dict(r_raw["toll"]))
            if toll_amt > 0:
                _add_bucket_item(buckets, "tolls", toll_amt, toll_cur)
        else:
            _apply_toll_estimate()


def _record_driving_leg(
    opt: OptionView,
    leg: ResolvedLeg,
    state: _LegPricingState,
    buckets: dict[str, list[SettlementItem]],
    *,
    settlement_currency: str,
    missing_required: list[str],
    assumptions: list[str],
) -> None:
    opt_id = opt.id or "<unknown>"
    leg_id = leg.id or f"leg-{leg.index + 1}"
    vres = leg.vehicle

    if leg.mode == "rental_car":
        if vres.status == "resolved" and vres.vehicle is not None:
            if vres.ownership_mismatch:
                state.mismatched_rental_legs.append(leg_id)
            elif vres.vehicle.index not in state.seen_rental_veh_indices:
                state.seen_rental_veh_indices.add(vres.vehicle.index)
                state.rental_vehicles.append(vres.vehicle)
        elif vres.status == "ambiguous":
            state.ambiguous_rental_legs.append(leg_id)
        elif vres.status == "unknown_id":
            state.unknown_rental_legs.append(leg_id)

    if vres.ownership_mismatch and vres.vehicle is not None:
        assumptions.append(
            f"Driving energy cost is incomplete because leg mode={leg.mode!r} requires "
            f"ownership={vres.required_ownership!r} (got {vres.vehicle.ownership!r} on {vres.vehicle.id!r})."
        )
        missing_required.append(
            f"{opt_id} leg {leg_id} vehicle ownership mismatch ({vres.vehicle.id or '<unknown>'})"
        )

    if leg.route is None:
        return

    r_id = leg.route.id or leg.route_id or "<unknown>"
    dist = leg.route.distance_km if leg.route.distance_km is not None else Decimal("0")
    if dist <= 0:
        missing_required.append(f"{opt_id} route {r_id} distance")
    elif vres.ownership_mismatch:
        pass
    elif vres.status == "resolved" and vres.vehicle is not None:
        veh = vres.vehicle
        state.resolved_vehicles_by_idx[veh.index] = veh
        state.driving_distance_by_veh_idx[veh.index] = (
            state.driving_distance_by_veh_idx.get(veh.index, Decimal("0")) + dist
        )
    elif vres.status == "unknown_id":
        missing_required.append(f"{opt_id} missing vehicle {vres.requested_id}")
    elif vres.status == "ambiguous":
        assumptions.append(
            "Driving energy cost is incomplete because multiple vehicles match and vehicle_id is omitted."
        )
        missing_required.append(f"{opt_id} leg {leg_id} ambiguous vehicle_id")
    else:
        assumptions.append("Driving energy cost is incomplete because consumption or unit price is missing.")
        missing_required.append(f"{opt_id} driving energy cost")

    _price_route_toll(
        opt,
        buckets,
        leg.route,
        dist=dist,
        settlement_currency=settlement_currency,
        missing_required=missing_required,
        assumptions=assumptions,
    )


def _price_legs(
    opt: OptionView,
    buckets: dict[str, list[SettlementItem]],
    *,
    settlement_currency: str,
    needs_checked_baggage: bool,
    missing_required: list[str],
    assumptions: list[str],
) -> _LegPricingState:
    opt_id = opt.id or "<unknown>"
    travelers = opt.bundle.travelers
    state = _LegPricingState()

    for leg in opt.legs.items:
        leg_id = leg.id or f"leg-{leg.index + 1}"
        ticket = leg.ticket
        route = leg.route

        if leg.is_driving:
            _record_driving_leg(
                opt,
                leg,
                state,
                buckets,
                settlement_currency=settlement_currency,
                missing_required=missing_required,
                assumptions=assumptions,
            )
            continue

        if route is not None and (leg.is_trunk or leg.is_hub_transfer):
            dist = route.distance_km if route.distance_km is not None else Decimal("0")
            if dist <= 0:
                missing_required.append(f"{opt_id} route {route.id or leg.route_id} distance_km")

        if leg.is_trunk:
            if ticket is not None:
                if _price_ticket(
                    opt,
                    buckets,
                    ticket,
                    component="tickets",
                    leg_mode=leg.mode,
                    needs_checked_baggage=needs_checked_baggage,
                    missing_required=missing_required,
                    assumptions=assumptions,
                ):
                    state.has_estimated = True
            elif route is not None:
                if route.raw.get("pass_id") and str(route.raw["pass_id"]) in opt.passes:
                    pass
                elif route.raw.get("fare") is not None:
                    f_amt, f_cur = parse_money(dict(route.raw["fare"]))
                    mult = _route_fare_multiplier(route.raw, leg.mode, travelers)
                    if f_amt > 0:
                        _add_bucket_item(buckets, "tickets", f_amt * mult, f_cur)
                else:
                    missing_required.append(f"{opt_id} trunk leg {leg_id} fare")

        elif leg.is_hub_transfer:
            t_status = str(ticket.raw.get("fare_status") or "live_exact").strip().lower() if ticket is not None else ""
            ticket_has_price = ticket is not None and (
                t_status in ("pass_covered", "reference_range")
                or (t_status != "unavailable_schedule_only" and ticket.raw.get("fare") is not None)
            )
            if ticket_has_price and ticket is not None:
                if _price_ticket(
                    opt,
                    buckets,
                    ticket,
                    component="hub_transfers",
                    leg_mode=leg.mode,
                    needs_checked_baggage=needs_checked_baggage,
                    missing_required=missing_required,
                    assumptions=assumptions,
                ):
                    state.has_estimated = True
                state.priced_hub_transfer_legs += 1
            elif route is not None:
                if route.raw.get("pass_id") and str(route.raw["pass_id"]) in opt.passes:
                    state.priced_hub_transfer_legs += 1
                elif route.toll_status == "pass_covered":
                    missing_required.append(f"{opt_id} hub_transfer route {route.id or leg.route_id} pass_id")
                elif route.raw.get("fare") is not None:
                    f_amt, f_cur = parse_money(dict(route.raw["fare"]))
                    mult = _route_fare_multiplier(route.raw, leg.mode, travelers)
                    if f_amt > 0:
                        _add_bucket_item(buckets, "hub_transfers", f_amt * mult, f_cur)
                    state.priced_hub_transfer_legs += 1
                else:
                    state.unpriced_hub_transfer_legs.append(leg)
            else:
                state.unpriced_hub_transfer_legs.append(leg)

        elif leg.role == "in_destination":
            state.explicit_in_dest_non_driving_legs += 1
            if ticket is not None:
                if _price_ticket(
                    opt,
                    buckets,
                    ticket,
                    component="local_transit",
                    leg_mode=leg.mode,
                    needs_checked_baggage=needs_checked_baggage,
                    missing_required=missing_required,
                    assumptions=assumptions,
                ):
                    state.has_estimated = True
            elif route is not None:
                if route.raw.get("pass_id") and str(route.raw["pass_id"]) in opt.passes:
                    pass
                elif route.raw.get("fare") is not None:
                    f_amt, f_cur = parse_money(dict(route.raw["fare"]))
                    mult = _route_fare_multiplier(route.raw, leg.mode, travelers)
                    if f_amt > 0:
                        _add_bucket_item(buckets, "local_transit", f_amt * mult, f_cur)

    return state


def _price_hub_transfer_fallbacks(
    opt: OptionView,
    buckets: dict[str, list[SettlementItem]],
    *,
    state: _LegPricingState,
    settlement_currency: str,
    missing_required: list[str],
    assumptions: list[str],
) -> None:
    opt_id = opt.id or "<unknown>"
    travelers = opt.bundle.travelers

    if state.unpriced_hub_transfer_legs:
        ht_per_leg, _ = opt.cost_input("hub_transfer_fare")
        if ht_per_leg is None:
            ht_per_leg, _ = opt.cost_input("hub_transfer_per_leg")
        ht_per_person, _ = opt.cost_input("hub_transfer_per_person")
        ht_lump, _ = opt.cost_input("hub_transfers")

        if ht_per_leg is not None:
            amt, cur = _parse_money_field(ht_per_leg, default_currency=settlement_currency)
            for _ in state.unpriced_hub_transfer_legs:
                if amt > 0:
                    _add_bucket_item(buckets, "hub_transfers", amt, cur)
            assumptions.append(
                f"枢纽接驳按 {format_money_amount(amt, cur)} {cur}/段 × {len(state.unpriced_hub_transfer_legs)} 段估算。"
            )
        elif ht_per_person is not None:
            amt, cur = _parse_money_field(ht_per_person, default_currency=settlement_currency)
            for _ in state.unpriced_hub_transfer_legs:
                if amt > 0:
                    _add_bucket_item(buckets, "hub_transfers", amt * travelers, cur)
            assumptions.append(f"枢纽接驳按 {format_money_amount(amt, cur)} {cur}/人/段估算。")
        elif ht_lump is not None:
            amt, cur = _parse_money_field(ht_lump, default_currency=settlement_currency)
            if amt > 0:
                _add_bucket_item(buckets, "hub_transfers", amt, cur)
            assumptions.append(f"枢纽接驳按方案预算 {format_money_amount(amt, cur)} {cur} 估算。")
        else:
            for leg in state.unpriced_hub_transfer_legs:
                missing_required.append(f"{opt_id} hub_transfer leg {leg.id or '<unknown>'} fare")
    elif state.priced_hub_transfer_legs == 0:
        ht_lump, is_opt_override = opt.cost_input("hub_transfers")
        if is_opt_override and ht_lump is not None:
            amt, cur = _parse_money_field(ht_lump, default_currency=settlement_currency)
            if amt > 0:
                _add_bucket_item(buckets, "hub_transfers", amt, cur)


def _price_driving_energy(
    opt: OptionView,
    buckets: dict[str, list[SettlementItem]],
    *,
    state: _LegPricingState,
    missing_required: list[str],
    assumptions: list[str],
) -> None:
    opt_id = opt.id or "<unknown>"
    for veh_idx, total_dist in state.driving_distance_by_veh_idx.items():
        if total_dist <= 0:
            continue
        veh = state.resolved_vehicles_by_idx[veh_idx]
        if veh.specs_error or veh.specs is None:
            assumptions.append(
                f"Driving energy cost is incomplete because vehicle {veh.id or '<unknown>'} specs are invalid"
                + (f" ({veh.specs_error})." if veh.specs_error else ".")
            )
            missing_required.append(f"{opt_id} driving energy cost")
            continue
        resolved = dict(veh.specs)

        if (
            resolved["ownership"] == "rental"
            and resolved["spec_source"] in ("conservative_default", "partial_default")
        ):
            assumptions.append(
                f"租车（{resolved['vehicle_class']} / {resolved['energy_type']}）按保守物理预设估算"
                f"（spec_source={resolved['spec_source']}，安全续航 {resolved['effective_safe_range_km']} km）。"
            )

        raw_energy = resolved.get("energy_type")
        bucket = normalize_energy_bucket(str(raw_energy)) if raw_energy not in (None, "") else None
        fuel_cons = resolved.get("fuel_consumption_l_per_100km")
        fuel_price = resolved.get("fuel_price_per_l")
        charge_cons = resolved.get("charge_consumption_kwh_per_100km")
        charge_price = resolved.get("charge_price_per_kwh")

        energy_priced = False
        if bucket == "ev" or (bucket is None and charge_cons is not None and charge_price is not None and fuel_cons is None):
            if charge_cons is not None and charge_price is not None:
                c_dec = parse_decimal(charge_cons, "charge_consumption_kwh_per_100km")
                p_amt, p_cur = parse_money(dict(charge_price))
                _add_bucket_item(buckets, "driving_energy", total_dist / Decimal("100") * c_dec * p_amt, p_cur)
                assumptions.append(
                    f"纯电补能按 {c_dec} kWh/100km、电价 {_raw_amount_str(charge_price)} {p_cur}/kWh 估算。"
                )
                energy_priced = True
        else:
            if fuel_cons is not None and fuel_price is not None:
                c_dec = parse_decimal(fuel_cons, "fuel_consumption_l_per_100km")
                p_amt, p_cur = parse_money(dict(fuel_price))
                _add_bucket_item(buckets, "driving_energy", total_dist / Decimal("100") * c_dec * p_amt, p_cur)
                assumptions.append(
                    f"燃油费用按 {c_dec} L/100km、油价 {_raw_amount_str(fuel_price)} {p_cur}/L 估算。"
                )
                energy_priced = True

        if not energy_priced:
            assumptions.append("Driving energy cost is incomplete because consumption or unit price is missing.")
            missing_required.append(f"{opt_id} driving energy cost")


def _price_rental(
    opt: OptionView,
    buckets: dict[str, list[SettlementItem]],
    *,
    days: int,
    state: _LegPricingState,
    settlement_currency: str,
    missing_required: list[str],
    assumptions: list[str],
) -> int:
    """Price rental daily rates + one_way_fee; returns total rental_days declared in rental_terms."""
    opt_id = opt.id or "<unknown>"
    total_rental_days_from_terms = 0
    rental_legs = opt.rental_legs
    distinct_rental_leg_days = len(
        {
            ("day", lg.local_day_index) if lg.local_day_index is not None else ("date", lg.local_date)
            for lg in rental_legs
            if lg.local_day_index is not None or lg.local_date is not None
        }
    )

    if state.ambiguous_rental_legs:
        for leg_id in state.ambiguous_rental_legs:
            missing_required.append(f"{opt_id} leg {leg_id} ambiguous vehicle_id")
        if not state.rental_vehicles:
            return 0

    if state.rental_vehicles:
        targets: list[ResolvedVehicle | None] = list(state.rental_vehicles)
    elif state.unknown_rental_legs or state.mismatched_rental_legs:
        return 0
    else:
        targets = [None]

    ci_rental_days, _ = opt.cost_input("rental_days")
    for veh in targets:
        terms = (
            veh.raw.get("rental_terms")
            if veh is not None and isinstance(veh.raw.get("rental_terms"), Mapping)
            else None
        )
        if terms and terms.get("daily_rate") is not None:
            rate_amt, rate_cur = parse_money(dict(terms["daily_rate"]))
            r_days = int(terms.get("rental_days") or ci_rental_days or distinct_rental_leg_days or days)
            if terms.get("rental_days") not in (None, ""):
                total_rental_days_from_terms += int(terms["rental_days"])
            _add_bucket_item(buckets, "rental", rate_amt * r_days, rate_cur)
            assumptions.append(f"租车按 {_raw_amount_str(terms['daily_rate'])} {rate_cur}/天 × {r_days} 天计入。")
            if terms.get("one_way_fee") is not None:
                ow_amt, ow_cur = parse_money(dict(terms["one_way_fee"]))
                if ow_amt > 0:
                    _add_bucket_item(buckets, "rental", ow_amt, ow_cur)
                    assumptions.append(f"含异地还车费 {_raw_amount_str(terms['one_way_fee'])} {ow_cur}。")
        else:
            ci_rate, _ = opt.cost_input("rental_per_day")
            if ci_rate is not None:
                rate_amt, rate_cur = _parse_money_field(ci_rate, default_currency=settlement_currency)
                r_days = int(ci_rental_days or distinct_rental_leg_days or days)
                _add_bucket_item(buckets, "rental", rate_amt * r_days, rate_cur)
                assumptions.append(f"租车按 {_raw_amount_str(ci_rate)} {rate_cur}/天 × {r_days} 天估算。")
                ci_ow, _ = opt.cost_input("one_way_fee")
                if ci_ow is not None:
                    ow_amt, ow_cur = _parse_money_field(ci_ow, default_currency=settlement_currency)
                    if ow_amt > 0:
                        _add_bucket_item(buckets, "rental", ow_amt, ow_cur)
            else:
                missing_required.append(f"{opt_id} rental daily rate")
    return total_rental_days_from_terms


def _price_hotels(
    opt: OptionView,
    buckets: dict[str, list[SettlementItem]],
    *,
    days: int,
    missing_required: list[str],
    assumptions: list[str],
) -> None:
    opt_id = opt.id or "<unknown>"
    travelers = opt.bundle.travelers
    rooms_default = opt.bundle.rooms
    total_hotel_nights = 0

    for hotel in opt.applicable_hotels:
        h_raw = hotel.raw
        h_id = hotel.id or hotel.name or "<unknown>"
        nights = int(h_raw["nights"]) if h_raw.get("nights") not in (None, "") else 1
        rooms = int(h_raw["rooms"]) if h_raw.get("rooms") not in (None, "") else rooms_default
        total_hotel_nights += nights
        if h_raw.get("nightly_rate") is None:
            missing_required.append(f"{opt_id} hotel {h_id} nightly_rate")
            continue
        rate_amt, rate_cur = parse_money(dict(h_raw["nightly_rate"]))
        if rate_amt > 0 and nights > 0 and rooms > 0:
            _add_bucket_item(buckets, "hotels", rate_amt * nights * rooms, rate_cur)

        extra_taxes = h_raw.get("extra_taxes_per_night")
        if extra_taxes is not None:
            et_amt, et_cur = parse_money(dict(extra_taxes))
            if et_amt > 0:
                mult = travelers if h_raw.get("extra_taxes_per_person") is True else rooms
                _add_bucket_item(buckets, "hotels", et_amt * nights * mult, et_cur)
        elif "taxes_included" in h_raw and h_raw.get("taxes_included") is not True:
            assumptions.append(
                f"酒店「{h_raw.get('name', h_id)}」城市税/附加税未标明或未包含，不阻断比价，预订前请复核。"
            )

    if days > 1 and total_hotel_nights <= 0:
        exempt = bool(
            opt.raw.get("lodging_not_required_reason") or opt.bundle.trip_raw.get("lodging_not_required_reason")
        )
        if not exempt and opt.overnight_legs_count >= max(1, days - 1):
            exempt = True
        if not exempt:
            missing_required.append(f"{opt_id} lodging cost")


def _price_parking_and_local_transit(
    opt: OptionView,
    buckets: dict[str, list[SettlementItem]],
    *,
    days: int,
    total_rental_days_from_terms: int,
    explicit_in_dest_non_driving_legs: int,
    settlement_currency: str,
    assumptions: list[str],
) -> None:
    driving_legs = opt.driving_legs
    rental_legs = opt.rental_legs
    has_driving_or_rental = bool(driving_legs)
    ci_raw = opt.bundle.cost_inputs_raw

    # Parking (100% decoupled from daily_plans)
    parking_rate, _ = opt.cost_input("parking_per_day")
    by_opt_parking_days, has_opt_parking_days = opt.cost_input("parking_days")
    if parking_rate is not None and (has_driving_or_rental or (has_opt_parking_days and int(by_opt_parking_days) > 0)):
        rate_amt, rate_cur = _parse_money_field(parking_rate, default_currency=settlement_currency)
        if has_opt_parking_days:
            parking_days = int(by_opt_parking_days)
        elif total_rental_days_from_terms > 0:
            parking_days = total_rental_days_from_terms
        else:
            ci_rental_days, _ = opt.cost_input("rental_days")
            if rental_legs and ci_rental_days not in (None, ""):
                parking_days = int(ci_rental_days)
            else:
                distinct_driving_days = {
                    ("day", lg.local_day_index) if lg.local_day_index is not None else ("date", lg.local_date)
                    for lg in driving_legs
                    if lg.local_day_index is not None or lg.local_date is not None
                }
                if distinct_driving_days:
                    parking_days = len(distinct_driving_days)
                elif ci_raw.get("parking_days") not in (None, ""):
                    parking_days = int(ci_raw["parking_days"])
                elif ci_raw.get("driving_days") not in (None, ""):
                    parking_days = int(ci_raw["driving_days"])
                elif opt.template == "self_drive":
                    parking_days = days if driving_legs else 0
                elif driving_legs:
                    parking_days = min(days, len(driving_legs))
                else:
                    parking_days = 0

        if parking_days > 0 and rate_amt > 0:
            _add_bucket_item(buckets, "parking", rate_amt * parking_days, rate_cur)
        if parking_days > 0:
            assumptions.append(
                f"停车按 {_raw_amount_str(parking_rate)} {rate_cur}/天 × {parking_days} 个用车日估算。"
            )

    # Local transit daily budget
    lt_rate, lt_is_opt_override = opt.cost_input("local_transit_per_day")
    if lt_rate is not None:
        should_apply_lt = lt_is_opt_override or (
            not has_driving_or_rental and explicit_in_dest_non_driving_legs == 0
        )
        if should_apply_lt:
            lt_amt, lt_cur = _parse_money_field(lt_rate, default_currency=settlement_currency)
            lt_days_raw, _ = opt.cost_input("local_transit_days")
            lt_days = int(lt_days_raw) if lt_days_raw not in (None, "") else days
            if lt_amt > 0 and lt_days > 0:
                _add_bucket_item(buckets, "local_transit", lt_amt * lt_days, lt_cur)
                assumptions.append(
                    f"市内交通按 {_raw_amount_str(lt_rate)} {lt_cur}/天 × {lt_days} 天估算。"
                )


def _price_meals_and_misc(
    opt: OptionView,
    buckets: dict[str, list[SettlementItem]],
    *,
    days: int,
    settlement_currency: str,
    assumptions: list[str],
) -> None:
    travelers = opt.bundle.travelers
    meal_rate, _ = opt.cost_input("meal_per_person_day")
    if meal_rate is not None:
        m_amt, m_cur = _parse_money_field(meal_rate, default_currency=settlement_currency)
        if m_amt > 0:
            _add_bucket_item(buckets, "meals", m_amt * travelers * days, m_cur)
            assumptions.append(
                f"餐饮按 {_raw_amount_str(meal_rate)} {m_cur}/人/天 × {travelers} 人 × {days} 天估算。"
            )

    misc_val, _ = opt.cost_input("misc")
    if misc_val is not None:
        misc_amt, misc_cur = _parse_money_field(misc_val, default_currency=settlement_currency)
        if misc_amt > 0:
            _add_bucket_item(buckets, "misc", misc_amt, misc_cur)


def _evaluate_option(
    opt: OptionView,
    *,
    settlement_currency: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Evaluate a single Transport Option into a cost_comparison.v2 entry + internal contender metadata."""
    opt_id = opt.id or "<unknown>"
    opt_name = opt.name or opt_id
    template = opt.template or "custom"

    if opt.applicability == "not_applicable":
        entry = {
            "option_id": opt_id,
            "name": opt_name,
            "template": template,
            "applicability": "not_applicable",
            "not_applicable_reason": opt.raw.get("not_applicable_reason"),
            "status": "not_applicable",
            "is_blocked_contender": False,
            "total": None,
            "total_range": None,
            "components": {},
            "original_currency_components": {},
            "original_currency_totals": {},
            "metrics": {},
            "scores": None,
            "missing_required": [],
            "assumptions": [],
        }
        return entry, {"used_fx": [], "missing_trunk_leg": False, "has_missing_fx": False, "has_valid_duration": False}

    tb = opt.bundle
    days = _trip_days(tb)
    prefs = tb.preferences_raw
    needs_checked_baggage = (
        bool(prefs["needs_checked_baggage"])
        if prefs.get("needs_checked_baggage") is not None
        else (days >= 3 or TRAVEL_REGION_OVERSEAS in tb.travel_regions)
    )

    buckets = _new_buckets()
    assumptions: list[str] = []
    missing_required: list[str] = []

    missing_trunk_leg = _check_option_topology(opt, missing_required)
    price_option_passes(opt, buckets, missing_required)
    leg_state = _price_legs(
        opt,
        buckets,
        settlement_currency=settlement_currency,
        needs_checked_baggage=needs_checked_baggage,
        missing_required=missing_required,
        assumptions=assumptions,
    )
    _price_hub_transfer_fallbacks(
        opt,
        buckets,
        state=leg_state,
        settlement_currency=settlement_currency,
        missing_required=missing_required,
        assumptions=assumptions,
    )
    _price_driving_energy(
        opt,
        buckets,
        state=leg_state,
        missing_required=missing_required,
        assumptions=assumptions,
    )

    needs_rental = bool(opt.rental_legs) or template in ("hsr_rental", "flight_rental")
    total_rental_days = (
        _price_rental(
            opt,
            buckets,
            days=days,
            state=leg_state,
            settlement_currency=settlement_currency,
            missing_required=missing_required,
            assumptions=assumptions,
        )
        if needs_rental
        else 0
    )

    _price_hotels(opt, buckets, days=days, missing_required=missing_required, assumptions=assumptions)
    _price_parking_and_local_transit(
        opt,
        buckets,
        days=days,
        total_rental_days_from_terms=total_rental_days,
        explicit_in_dest_non_driving_legs=leg_state.explicit_in_dest_non_driving_legs,
        settlement_currency=settlement_currency,
        assumptions=assumptions,
    )
    price_option_fees(opt, buckets, missing_required)
    _price_meals_and_misc(opt, buckets, days=days, settlement_currency=settlement_currency, assumptions=assumptions)

    metrics, metric_missing, has_valid_duration = evaluate_option_metrics(opt)
    missing_required.extend(metric_missing)

    settled = tb.settle_buckets(buckets, settlement_currency=settlement_currency)
    has_missing_fx = bool(settled.missing_fx_pairs)
    for base_c, quote_c in settled.missing_fx_pairs:
        missing_required.append(f"{opt_id} FX snapshot {base_c}->{quote_c}")

    missing_required = sorted(set(missing_required))
    assumptions = _dedupe_preserve_order(assumptions)

    if missing_required:
        status = "incomplete"
        total_range = None
    elif leg_state.has_estimated:
        status = "estimated"
        total_range = {"min": settled.total_min, "max": settled.total_max}
    else:
        status = "complete"
        total_range = None

    entry = {
        "option_id": opt_id,
        "name": opt_name,
        "template": template,
        "applicability": "applicable",
        "not_applicable_reason": None,
        "status": status,
        "is_blocked_contender": False,
        "total": settled.total,
        "total_range": total_range,
        "components": dict(settled.components),
        "original_currency_components": {k: dict(v) for k, v in settled.original_currency_components.items()},
        "original_currency_totals": dict(settled.original_currency_totals),
        "metrics": metrics,
        "scores": None,
        "missing_required": missing_required,
        "assumptions": assumptions,
    }
    meta = {
        "used_fx": [copy.deepcopy(snap) for snap in settled.used_fx],
        "missing_trunk_leg": missing_trunk_leg,
        "has_missing_fx": has_missing_fx,
        "has_valid_duration": has_valid_duration,
    }
    return entry, meta


def compare(bundle: dict[str, Any]) -> dict[str, Any]:
    """Evaluate all Transport Options and emit canonical cost_comparison.v2 (delegating v1 at entry seam)."""
    if is_v1_bundle(bundle):
        return compare_v1_bundle(bundle)

    tb = load_trip_bundle(bundle)
    settlement_currency = validate_currency(tb.trip_raw.get("currency") or "CNY")
    priority_profile, weights = resolve_priority_profile(tb)

    options_out: list[dict[str, Any]] = []
    meta_by_id: dict[str, dict[str, Any]] = {}
    all_used_fx: dict[tuple[str, str, str], dict[str, Any]] = {}

    for opt in tb.option_views():
        entry, meta = _evaluate_option(opt, settlement_currency=settlement_currency)
        options_out.append(entry)
        meta_by_id[entry["option_id"]] = meta
        for snap in meta["used_fx"]:
            all_used_fx.setdefault(fx_snapshot_key(snap), snap)

    rec_status, recommended_option_id, blocked_contenders, summary = score_and_recommend(
        options_out,
        meta_by_id,
        settlement_currency=settlement_currency,
        priority_profile=priority_profile,
        weights=weights,
    )

    return {
        "schema_version": SCHEMA_VERSION,
        "settlement_currency": settlement_currency,
        "priority_profile": priority_profile,
        "weights": weights,
        "recommendation_status": rec_status,
        "recommended_option_id": recommended_option_id,
        "recommendation_summary": summary,
        "blocked_contenders": blocked_contenders,
        "fx_rates_used": list(all_used_fx.values()),
        "options": options_out,
    }


def _load_json(path: str) -> dict[str, Any]:
    if path == "-":
        return json.load(sys.stdin)
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="trip bundle JSON path, or - for stdin")
    parser.add_argument("--output", "-o", help="write comparison JSON to this path")
    parser.add_argument("--merge", action="store_true", help="write the full bundle with cost_comparison merged")
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args(argv)

    try:
        bundle = _load_json(args.input)
        result = compare(bundle)
        output: dict[str, Any] = {**bundle, "cost_comparison": result} if args.merge else result
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1

    text = json.dumps(output, ensure_ascii=False, indent=2 if args.pretty else None, sort_keys=True)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
