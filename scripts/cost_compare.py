#!/usr/bin/env python3
"""Compute deterministic v2 multidimensional travel option cost comparisons (with v1 compatibility)."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from trip_bundle_v2 import (  # noqa: E402
    PREFERENCE_PROFILES,
    PREFERENCE_WEIGHTS,
    TRAVEL_REGION_OVERSEAS,
    FxRateMissingError,
    adapt_bundle_v1_to_v2,
    convert_money,
    default_leg_buffer_spec,
    derive_border_crossing,
    format_money_amount,
    is_v1_bundle,
    normalize_energy_bucket,
    parse_decimal,
    parse_iso_to_utc,
    parse_money,
    resolve_vehicle_specs,
    round_money_amount,
    utc_minutes_between,
    validate_currency,
)

SCHEMA_VERSION = "cost_comparison.v2"
OPTION_IDS = ["self_drive", "hsr", "hybrid"]
TOLL_EXACT_STATUSES = {"provided", "confirmed_zero"}
TOLL_ESTIMATE_STATUS = "missing_estimate"

CANONICAL_COMPONENTS = (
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

TRUNK_ROLES = frozenset({"outbound", "intercity", "return"})
HUB_TRANSFER_ROLES = frozenset({"airport_transfer", "station_transfer"})
DRIVING_MODES = frozenset({"driving", "rental_car"})

TIE_BREAK_MARGIN = Decimal("2.0")

PROFILE_LABELS_ZH = {
    "balanced": "均衡优先",
    "budget_first": "省钱优先",
    "time_first": "省时优先",
    "low_fatigue": "低疲劳优先",
}

FATIGUE_LABELS_ZH = {
    "none": "无驾驶",
    "low": "低疲劳",
    "moderate": "中等疲劳",
    "high": "高疲劳",
    "extreme": "极高疲劳",
}


def money(value: Any) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    if isinstance(value, dict):
        return parse_decimal(value.get("amount"), "Money.amount")
    return parse_decimal(value, "amount")


def q2(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _round1(value: float | Decimal) -> float:
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    return float(dec.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _raw_amount_str(value: Any) -> str:
    if isinstance(value, dict) and value.get("amount") not in (None, ""):
        return str(value["amount"])
    return str(value)


def _fmt_duration_zh(minutes: int) -> str:
    total = max(0, int(minutes))
    hours, mins = divmod(total, 60)
    if hours and mins:
        return f"{hours}小时{mins}分钟"
    if hours:
        return f"{hours}小时"
    return f"{mins}分钟"


def applies(item: dict[str, Any], option_id: str) -> bool:
    ids = item.get("option_ids")
    return not ids or option_id in ids


def _get_cost_input(cost_inputs: dict[str, Any], option_id: str, key: str) -> tuple[Any, bool]:
    by_option = cost_inputs.get("by_option")
    if isinstance(by_option, dict):
        opt_ci = by_option.get(option_id)
        if isinstance(opt_ci, dict) and key in opt_ci and opt_ci[key] is not None:
            return opt_ci[key], True
    if key in cost_inputs and cost_inputs[key] is not None:
        return cost_inputs[key], False
    return None, False


def _parse_money_field(value: Any, *, default_currency: str) -> tuple[Decimal, str]:
    if isinstance(value, dict):
        return parse_money(value, default_currency=default_currency)
    return parse_decimal(value, "amount"), validate_currency(default_currency)


class _CostAccumulator:
    """Accumulates per-component Money items and executes zero-spread per-component rounding."""

    def __init__(self) -> None:
        self.point_items: dict[str, list[tuple[Decimal, str]]] = {k: [] for k in CANONICAL_COMPONENTS}
        self.min_items: dict[str, list[tuple[Decimal, str]]] = {k: [] for k in CANONICAL_COMPONENTS}
        self.max_items: dict[str, list[tuple[Decimal, str]]] = {k: [] for k in CANONICAL_COMPONENTS}
        self.orig_totals: dict[str, Decimal] = {}

    def add(
        self,
        component: str,
        amount: Decimal,
        currency: str,
        *,
        min_amount: Decimal | None = None,
        max_amount: Decimal | None = None,
        range_currency: str | None = None,
    ) -> None:
        cur = validate_currency(currency)
        rcur = validate_currency(range_currency or cur)
        lo = amount if min_amount is None else min_amount
        hi = amount if max_amount is None else max_amount

        if amount != 0:
            self.point_items[component].append((amount, cur))
            self.orig_totals[cur] = self.orig_totals.get(cur, Decimal("0")) + amount
        if lo != 0:
            self.min_items[component].append((lo, rcur))
        if hi != 0:
            self.max_items[component].append((hi, rcur))

    def finalize(
        self,
        settlement_currency: str,
        fx_rates: list[dict[str, Any]] | None,
    ) -> dict[str, Any]:
        quote = validate_currency(settlement_currency)
        used_fx: dict[tuple[str, str, str], dict[str, Any]] = {}
        missing_fx_pairs: set[tuple[str, str]] = set()

        def _sum_round(items: list[tuple[Decimal, str]]) -> Decimal:
            subtotal = Decimal("0")
            for amt, cur in items:
                try:
                    converted, snap = convert_money(
                        {"amount": str(amt), "currency": cur},
                        quote,
                        fx_rates,
                        quantize=False,
                    )
                except FxRateMissingError:
                    missing_fx_pairs.add((cur, quote))
                    continue
                subtotal += converted
                if snap is not None:
                    key = (
                        str(snap.get("base") or "").upper(),
                        str(snap.get("quote") or "").upper(),
                        str(snap.get("source_id") or ""),
                    )
                    used_fx.setdefault(key, snap)
            return round_money_amount(subtotal, quote)

        components: dict[str, str] = {}
        total_point = Decimal("0")
        total_min = Decimal("0")
        total_max = Decimal("0")

        for comp in CANONICAL_COMPONENTS:
            p_rounded = _sum_round(self.point_items[comp])
            lo_rounded = _sum_round(self.min_items[comp])
            hi_rounded = _sum_round(self.max_items[comp])
            if p_rounded != 0:
                components[comp] = format_money_amount(p_rounded, quote)
            total_point += p_rounded
            total_min += lo_rounded
            total_max += hi_rounded

        orig_totals_fmt = {
            cur: format_money_amount(val, cur)
            for cur, val in sorted(self.orig_totals.items())
            if val != 0
        }
        return {
            "components": components,
            "total_dec": total_point,
            "total": format_money_amount(total_point, quote),
            "total_min_dec": total_min,
            "total_max_dec": total_max,
            "total_min": format_money_amount(total_min, quote),
            "total_max": format_money_amount(total_max, quote),
            "original_currency_totals": orig_totals_fmt,
            "used_fx": list(used_fx.values()),
            "missing_fx_pairs": sorted(missing_fx_pairs),
        }


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _resolve_leg_border_crossing_type(leg: dict[str, Any]) -> str:
    bc = leg.get("border_crossing")
    if isinstance(bc, dict) and bc.get("type"):
        return str(bc["type"]).strip().lower()
    origin = leg.get("origin")
    dest = leg.get("destination")
    if (
        isinstance(origin, dict)
        and isinstance(dest, dict)
        and origin.get("jurisdiction")
        and dest.get("jurisdiction")
    ):
        return derive_border_crossing(origin, dest)["type"]
    return "none"


def _resolve_leg_duration_min(
    leg: dict[str, Any],
    routes_by_id: dict[str, dict[str, Any]],
    tickets_by_id: dict[str, dict[str, Any]],
) -> int | None:
    ticket_id = leg.get("ticket_id")
    if ticket_id and ticket_id in tickets_by_id:
        dur = tickets_by_id[ticket_id].get("duration_min")
        if dur not in (None, ""):
            val = int(round(float(dur)))
            return val if val > 0 else None
    route_id = leg.get("route_id")
    if route_id and route_id in routes_by_id:
        dur = routes_by_id[route_id].get("duration_min")
        if dur not in (None, ""):
            val = int(round(float(dur)))
            return val if val > 0 else None
    leg_dur = leg.get("duration_min")
    if leg_dur not in (None, ""):
        val = int(round(float(leg_dur)))
        return val if val > 0 else None
    return None


def _connection_wait_min(
    prev_leg: dict[str, Any],
    curr_leg: dict[str, Any],
    tickets_by_id: dict[str, dict[str, Any]],
) -> int | None:
    """Return continuous transfer wait minutes between two consecutive legs, or None if separate journeys."""
    has_conn = isinstance(curr_leg.get("connection"), dict)
    prev_role = str(prev_leg.get("role") or "")
    curr_role = str(curr_leg.get("role") or "")
    same_direction_trunk = (
        prev_role in {"outbound", "return"}
        and curr_role == prev_role
        and prev_leg.get("ticket_id")
        and curr_leg.get("ticket_id")
    )
    if not has_conn and not same_direction_trunk:
        return None

    prev_tkt = tickets_by_id.get(str(prev_leg.get("ticket_id") or ""))
    curr_tkt = tickets_by_id.get(str(curr_leg.get("ticket_id") or ""))
    if (
        prev_tkt
        and curr_tkt
        and prev_tkt.get("arrive_at")
        and curr_tkt.get("depart_at")
    ):
        try:
            arr_utc = parse_iso_to_utc(str(prev_tkt["arrive_at"]))
            dep_utc = parse_iso_to_utc(str(curr_tkt["depart_at"]))
            wait = utc_minutes_between(arr_utc, dep_utc)
            if 0 <= wait <= 1440:
                return wait
            return None
        except ValueError:
            pass

    if has_conn:
        conn = curr_leg["connection"]
        if conn.get("min_connection_min") not in (None, ""):
            return max(0, int(conn["min_connection_min"]))
    return None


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


def _evaluate_option_metrics(
    option: dict[str, Any],
    routes_by_id: dict[str, dict[str, Any]],
    tickets_by_id: dict[str, dict[str, Any]],
    *,
    legacy_v1: bool,
) -> tuple[dict[str, Any], list[str], bool]:
    """Compute objective non-cost metrics solely from option legs & fact pools (never reads daily_plans)."""
    opt_id = str(option.get("id") or "<unknown>")
    legs = option.get("legs") or []
    missing: list[str] = []
    has_valid_duration = True

    door_to_door_min = 0
    in_destination_driving_min = 0
    total_driving_min = 0
    total_driving_km = Decimal("0")
    daily_driving_buckets: dict[tuple[str, Any], int] = {}
    transfer_count = 0
    self_transfer_count = 0

    # Pre-detect continuous connections between consecutive legs to avoid double-counting intermediate buffers
    connected_pairs: dict[int, int] = {}  # index i -> wait_min between legs[i-1] and legs[i]
    for idx in range(1, len(legs)):
        wait = _connection_wait_min(legs[idx - 1], legs[idx], tickets_by_id)
        if wait is not None:
            connected_pairs[idx] = wait

    # Track distinct rental vehicles for 45-min pickup+return handover buffer
    rental_vehicles_needing_default_buffer: set[str] = set()
    rental_vehicles_with_explicit_buffer: set[str] = set()

    for idx, leg in enumerate(legs):
        leg_id = str(leg.get("id") or f"leg-{idx + 1}")
        role = str(leg.get("role") or "")
        mode = str(leg.get("mode") or "")
        is_trunk = role in TRUNK_ROLES
        is_hub_transfer = role in HUB_TRANSFER_ROLES
        is_driving = mode in DRIVING_MODES

        dur = _resolve_leg_duration_min(leg, routes_by_id, tickets_by_id)
        if dur is None:
            if not legacy_v1 and (is_trunk or is_hub_transfer or is_driving):
                missing.append(f"{opt_id} leg {leg_id} duration_min")
                if is_trunk or is_hub_transfer:
                    has_valid_duration = False
        else:
            if is_trunk or is_hub_transfer:
                door_to_door_min += dur
            if is_driving:
                total_driving_min += dur
                if role == "in_destination":
                    in_destination_driving_min += dur
                if leg.get("day_index") not in (None, ""):
                    b_key: tuple[str, Any] = ("day", int(leg["day_index"]))
                elif leg.get("date") not in (None, ""):
                    b_key = ("date", str(leg["date"]))
                else:
                    b_key = ("leg", idx)
                daily_driving_buckets[b_key] = daily_driving_buckets.get(b_key, 0) + dur

        if is_driving:
            route = routes_by_id.get(str(leg.get("route_id") or ""))
            if route is not None and route.get("distance_km") not in (None, ""):
                dist = parse_decimal(route["distance_km"], "route.distance_km")
                if dist > 0:
                    total_driving_km += dist

        # Buffer accounting
        if mode == "rental_car":
            vid = str(leg.get("vehicle_id") or "__default_rental__")
            if leg.get("buffer_min") is not None:
                door_to_door_min += max(0, int(leg["buffer_min"]))
                rental_vehicles_with_explicit_buffer.add(vid)
            else:
                rental_vehicles_needing_default_buffer.add(vid)
        elif is_trunk or is_hub_transfer:
            if leg.get("buffer_min") is not None:
                door_to_door_min += max(0, int(leg["buffer_min"]))
            else:
                bc_type = _resolve_leg_border_crossing_type(leg)
                spec = default_leg_buffer_spec(mode, bc_type)
                connected_from_prev = idx in connected_pairs
                connected_to_next = (idx + 1) in connected_pairs
                if connected_from_prev and connected_to_next:
                    buf = 0
                elif connected_from_prev:
                    buf = int(spec["post_recommended_min"])
                elif connected_to_next:
                    buf = int(spec["pre_recommended_min"])
                else:
                    buf = int(spec["total_min"])
                door_to_door_min += buf

        if idx in connected_pairs:
            door_to_door_min += connected_pairs[idx]

        # Transfers within a single ticket (multi-segment flights)
        tkt = tickets_by_id.get(str(leg.get("ticket_id") or ""))
        if tkt and isinstance(tkt.get("flight_details"), dict):
            fd = tkt["flight_details"]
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

        # Transfers between consecutive legs
        if idx > 0:
            prev_leg = legs[idx - 1]
            conn = leg.get("connection")
            if isinstance(conn, dict):
                transfer_count += 1
                if conn.get("is_self_transfer") is True:
                    self_transfer_count += 1
            else:
                prev_role = str(prev_leg.get("role") or "")
                if prev_role in {"outbound", "return"} and role == prev_role:
                    transfer_count += 1

    # Add 45-min pickup+return handover buffer once per distinct rental vehicle without explicit buffer
    rental_buf = int(default_leg_buffer_spec("rental_car", "none")["total_min"])
    for vid in sorted(rental_vehicles_needing_default_buffer - rental_vehicles_with_explicit_buffer):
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


def _route_fare_multiplier(route: dict[str, Any], mode: str, travelers: int) -> int:
    if route.get("count") not in (None, ""):
        return int(route["count"])
    if route.get("per_person") is True:
        return travelers
    if route.get("per_person") is False:
        return 1
    if mode == "taxi_rideshare":
        return 1
    return travelers


def _price_ticket(
    acc: _CostAccumulator,
    ticket: dict[str, Any],
    *,
    component: str,
    opt_id: str,
    leg_mode: str,
    travelers: int,
    needs_checked_baggage: bool,
    passes_by_id: dict[str, dict[str, Any]],
    missing_required: list[str],
    assumptions: list[str],
    legacy_v1: bool,
) -> bool:
    """Price a ticket into `component` and `ticket_taxes_and_baggage`. Returns True if reference_range used."""
    t_id = str(ticket.get("id") or "<unknown>")
    count = int(ticket.get("count") if ticket.get("count") not in (None, "") else travelers)
    fare_status = str(ticket.get("fare_status") or "live_exact").strip().lower()
    transport_type = str(ticket.get("transport_type") or leg_mode or "").strip().lower()
    used_estimated = False

    if fare_status == "pass_covered":
        pass_id = ticket.get("pass_id")
        if not pass_id or pass_id not in passes_by_id:
            missing_required.append(f"{opt_id} ticket {t_id} pass_id")
    elif fare_status == "reference_range":
        fare_range = ticket.get("fare_range")
        valid_range = False
        if isinstance(fare_range, dict):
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
            if ticket.get("fare") is not None:
                point_amt, point_cur = parse_money(ticket["fare"])
                if point_amt < 0:
                    missing_required.append(f"{opt_id} ticket {t_id} fare")
                else:
                    acc.add(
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
                acc.add(
                    component,
                    midpoint * count,
                    r_cur,
                    min_amount=r_min * count,
                    max_amount=r_max * count,
                    range_currency=r_cur,
                )
                used_estimated = True
            if used_estimated and not legacy_v1:
                assumptions.append(
                    f"票段 {t_id} 采用参考价格区间估算（{r_min}–{r_max} {r_cur}）。"
                )
    elif fare_status == "unavailable_schedule_only":
        missing_required.append(f"{opt_id} ticket {t_id} fare (unavailable_schedule_only)")
    else:
        # live_exact (default)
        if ticket.get("fare") is None:
            missing_required.append(f"{opt_id} ticket {t_id} price")
        else:
            fare_amt, fare_cur = parse_money(ticket["fare"])
            if fare_amt <= 0 and not ticket.get("confirmed_zero_fare"):
                missing_required.append(f"{opt_id} ticket {t_id} price")
            else:
                acc.add(component, fare_amt * count, fare_cur)

    # Taxes gate (strict for flights; honors taxes_included=False on any ticket)
    taxes_included = ticket.get("taxes_included")
    taxes_and_fees = ticket.get("taxes_and_fees")
    if transport_type == "flight" and taxes_included is None:
        missing_required.append(f"{opt_id} flight {t_id} taxes_included")
    elif taxes_included is False:
        if taxes_and_fees is None:
            missing_required.append(f"{opt_id} ticket {t_id} taxes_and_fees")
        else:
            tax_amt, tax_cur = parse_money(taxes_and_fees)
            if tax_amt < 0:
                missing_required.append(f"{opt_id} ticket {t_id} taxes_and_fees")
            elif tax_amt > 0:
                acc.add("ticket_taxes_and_baggage", tax_amt * count, tax_cur)

    # Checked baggage gate for flights
    if transport_type == "flight" and needs_checked_baggage:
        flight_details = ticket.get("flight_details") if isinstance(ticket.get("flight_details"), dict) else {}
        bag = flight_details.get("checked_baggage") if isinstance(flight_details.get("checked_baggage"), dict) else {}
        bag_included = bag.get("included")
        extra_fee = bag.get("extra_fee")
        if bag_included is not True:
            if extra_fee is None:
                missing_required.append(f"{opt_id} flight {t_id} checked_baggage extra_fee")
            else:
                bag_count_raw = (
                    bag.get("count")
                    if bag.get("count") not in (None, "")
                    else ticket.get("checked_baggage_count")
                )
                bag_count = int(bag_count_raw) if bag_count_raw not in (None, "") else count
                bag_amt, bag_cur = parse_money(extra_fee)
                if bag_amt < 0:
                    missing_required.append(f"{opt_id} flight {t_id} checked_baggage extra_fee")
                elif bag_amt > 0 and bag_count > 0:
                    acc.add("ticket_taxes_and_baggage", bag_amt * bag_count, bag_cur)

    return used_estimated


def _overnight_legs_count(legs: list[dict[str, Any]], tickets_by_id: dict[str, dict[str, Any]]) -> int:
    nights = 0
    for leg in legs:
        if leg.get("overnight") is True:
            nights += 1
            continue
        tkt = tickets_by_id.get(str(leg.get("ticket_id") or ""))
        if tkt and tkt.get("depart_at") and tkt.get("arrive_at"):
            dep_date = str(tkt["depart_at"])[:10]
            arr_date = str(tkt["arrive_at"])[:10]
            if len(dep_date) == 10 and len(arr_date) == 10 and arr_date > dep_date:
                nights += 1
    return nights


def _trip_days(trip: dict[str, Any]) -> int:
    if trip.get("days") not in (None, ""):
        return max(1, int(trip["days"]))
    start_raw = trip.get("start_date")
    end_raw = trip.get("end_date")
    if start_raw and end_raw:
        try:
            delta = (date.fromisoformat(str(end_raw)) - date.fromisoformat(str(start_raw))).days + 1
            if delta >= 1:
                return delta
        except ValueError:
            pass
    return 1


def _check_option_topology(
    *,
    opt_id: str,
    template: str,
    trip: dict[str, Any],
    legs: list[dict[str, Any]],
    routes_by_id: dict[str, dict[str, Any]],
    tickets_by_id: dict[str, dict[str, Any]],
    missing_required: list[str],
    legacy_v1: bool,
) -> bool:
    """Validate leg references, route/return closure, and template mode signature. Returns missing_trunk_leg."""
    missing_trunk_leg = False
    if not legs:
        missing_required.append(f"{opt_id} transport legs")
        missing_trunk_leg = True

    for idx, leg in enumerate(legs):
        leg_id = str(leg.get("id") or f"leg-{idx + 1}")
        role = str(leg.get("role") or "")
        r_id = leg.get("route_id")
        t_id = leg.get("ticket_id")
        if not r_id and not t_id:
            missing_required.append(f"{opt_id} leg {leg_id} missing route_id/ticket_id")
            if role in TRUNK_ROLES:
                missing_trunk_leg = True
        if r_id and str(r_id) not in routes_by_id:
            missing_required.append(f"{opt_id} missing route {r_id}")
            if role in TRUNK_ROLES:
                missing_trunk_leg = True
        if t_id and str(t_id) not in tickets_by_id:
            missing_required.append(f"{opt_id} missing ticket {t_id}")
            if role in TRUNK_ROLES:
                missing_trunk_leg = True

    if legacy_v1:
        v1_tickets = [leg for leg in legs if leg.get("ticket_id") and str(leg["ticket_id"]) in tickets_by_id]
        v1_driving = [leg for leg in legs if leg.get("mode") == "driving" and leg.get("route_id") in routes_by_id]
        v1_any_drive = [
            leg for leg in legs if leg.get("mode") in DRIVING_MODES and leg.get("route_id") in routes_by_id
        ]
        if opt_id == "self_drive" and not v1_driving:
            missing_required.append("self_drive driving route")
            missing_trunk_leg = True
        if opt_id == "hsr" and len(v1_tickets) < 2:
            missing_required.append("hsr outbound and return tickets")
            missing_trunk_leg = True
        if opt_id == "hybrid":
            if len(v1_tickets) < 2:
                missing_required.append("hybrid outbound and return HSR tickets")
                missing_trunk_leg = True
            if not v1_any_drive:
                missing_required.append("hybrid rental-car route")
        return missing_trunk_leg

    is_one_way = "return_to" in trip and trip.get("return_to") is None
    if not any(leg.get("role") == "outbound" for leg in legs):
        missing_required.append(f"{opt_id} outbound leg")
        missing_trunk_leg = True
    if not is_one_way and not any(leg.get("role") == "return" for leg in legs):
        missing_required.append(f"{opt_id} return leg")
        missing_trunk_leg = True

    trunk_modes = {str(leg.get("mode") or "") for leg in legs if leg.get("role") in TRUNK_ROLES}
    all_modes = {str(leg.get("mode") or "") for leg in legs}
    if template == "self_drive" and "driving" not in all_modes:
        missing_required.append(f"{opt_id} driving leg")
        missing_trunk_leg = True
    elif template == "hsr" and "rail" not in trunk_modes:
        missing_required.append(f"{opt_id} rail leg")
        missing_trunk_leg = True
    elif template == "hsr_rental":
        if "rail" not in trunk_modes:
            missing_required.append(f"{opt_id} rail leg")
            missing_trunk_leg = True
        if "rental_car" not in all_modes:
            missing_required.append(f"{opt_id} rental_car leg")
    elif template == "flight_transit" and "flight" not in trunk_modes:
        missing_required.append(f"{opt_id} flight leg")
        missing_trunk_leg = True
    elif template == "flight_rental":
        if "flight" not in trunk_modes:
            missing_required.append(f"{opt_id} flight leg")
            missing_trunk_leg = True
        if "rental_car" not in all_modes:
            missing_required.append(f"{opt_id} rental_car leg")
    elif template == "air_rail_mix":
        if "flight" not in trunk_modes:
            missing_required.append(f"{opt_id} flight leg")
            missing_trunk_leg = True
        if "rail" not in trunk_modes:
            missing_required.append(f"{opt_id} rail leg")
            missing_trunk_leg = True
    return missing_trunk_leg


def _price_route_toll(
    acc: _CostAccumulator,
    route: dict[str, Any],
    *,
    opt_id: str,
    r_id: str,
    dist: Decimal,
    cost_inputs: dict[str, Any],
    settlement_currency: str,
    passes_by_id: dict[str, dict[str, Any]],
    missing_required: list[str],
    assumptions: list[str],
    legacy_v1: bool,
) -> None:
    def _apply_toll_estimate() -> None:
        toll_per_km, _ = _get_cost_input(cost_inputs, opt_id, "toll_per_km")
        if toll_per_km is not None:
            rate_amt, rate_cur = _parse_money_field(toll_per_km, default_currency=settlement_currency)
            acc.add("tolls", dist * rate_amt, rate_cur)
            if legacy_v1:
                assumptions.append(
                    f"Toll estimate uses {_raw_amount_str(toll_per_km)} CNY/km where exact toll is missing."
                )
            else:
                assumptions.append(
                    f"缺失精确过路费路段按 {_raw_amount_str(toll_per_km)} {rate_cur}/km 估算。"
                )
        elif dist > 0:
            assumptions.append("Toll cost is missing for at least one driving route.")
            missing_required.append(f"{opt_id} route {r_id} toll")

    toll_status = str(route.get("toll_status") or "").strip()
    if toll_status == "pass_covered":
        pass_id = route.get("pass_id")
        if not pass_id or pass_id not in passes_by_id:
            missing_required.append(f"{opt_id} route {r_id} pass_id")
    elif toll_status in TOLL_EXACT_STATUSES:
        if route.get("toll") is None:
            if toll_status == "provided" or legacy_v1:
                assumptions.append("Toll cost is missing for at least one driving route.")
                missing_required.append(f"{opt_id} route {r_id} toll")
        else:
            toll_amt, toll_cur = parse_money(route["toll"])
            if toll_amt > 0:
                acc.add("tolls", toll_amt, toll_cur)
    elif toll_status == TOLL_ESTIMATE_STATUS:
        _apply_toll_estimate()
    else:
        if route.get("toll") is not None:
            toll_amt, toll_cur = parse_money(route["toll"])
            if toll_amt > 0:
                acc.add("tolls", toll_amt, toll_cur)
        else:
            _apply_toll_estimate()


def _price_driving_energy(
    acc: _CostAccumulator,
    *,
    opt_id: str,
    bundle: dict[str, Any],
    vehicles_by_id: dict[str, dict[str, Any]],
    driving_distance_by_vehicle: dict[str, Decimal],
    missing_required: list[str],
    assumptions: list[str],
    legacy_v1: bool,
) -> None:
    for v_key, total_dist in driving_distance_by_vehicle.items():
        if total_dist <= 0:
            continue
        veh: dict[str, Any] | None = None
        if v_key in vehicles_by_id:
            veh = vehicles_by_id[v_key]
        elif v_key in ("__default_owned__", "__default_rental__"):
            target_own = "rental" if v_key == "__default_rental__" else "owned"
            candidates = [
                v for v in (bundle.get("vehicles") or [])
                if isinstance(v, dict) and str(v.get("ownership") or "owned") == target_own
            ]
            if candidates:
                veh = candidates[0]
            elif len(bundle.get("vehicles") or []) == 1:
                veh = bundle["vehicles"][0]
        else:
            missing_required.append(f"{opt_id} missing vehicle {v_key}")
            continue

        if veh is None:
            assumptions.append("Driving energy cost is incomplete because consumption or unit price is missing.")
            missing_required.append(f"{opt_id} driving energy cost")
            continue

        resolved = resolve_vehicle_specs(veh)
        if (
            not legacy_v1
            and resolved["ownership"] == "rental"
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
                p_amt, p_cur = parse_money(charge_price)
                acc.add("driving_energy", total_dist / Decimal("100") * c_dec * p_amt, p_cur)
                if legacy_v1:
                    assumptions.append(
                        f"Charging cost uses {charge_cons} kWh/100km at {_raw_amount_str(charge_price)} CNY/kWh."
                    )
                else:
                    assumptions.append(
                        f"纯电补能按 {c_dec} kWh/100km、电价 {_raw_amount_str(charge_price)} {p_cur}/kWh 估算。"
                    )
                energy_priced = True
        else:
            if fuel_cons is not None and fuel_price is not None:
                c_dec = parse_decimal(fuel_cons, "fuel_consumption_l_per_100km")
                p_amt, p_cur = parse_money(fuel_price)
                acc.add("driving_energy", total_dist / Decimal("100") * c_dec * p_amt, p_cur)
                if legacy_v1:
                    assumptions.append(
                        f"Fuel cost uses {fuel_cons} L/100km at {_raw_amount_str(fuel_price)} CNY/L."
                    )
                else:
                    assumptions.append(
                        f"燃油费用按 {c_dec} L/100km、油价 {_raw_amount_str(fuel_price)} {p_cur}/L 估算。"
                    )
                energy_priced = True

        if not energy_priced:
            assumptions.append("Driving energy cost is incomplete because consumption or unit price is missing.")
            missing_required.append(f"{opt_id} driving energy cost")


def _price_rental(
    acc: _CostAccumulator,
    *,
    opt_id: str,
    days: int,
    rental_legs: list[dict[str, Any]],
    rental_vehicle_ids: list[str],
    vehicles_by_id: dict[str, dict[str, Any]],
    cost_inputs: dict[str, Any],
    settlement_currency: str,
    missing_required: list[str],
    assumptions: list[str],
    legacy_v1: bool,
) -> int:
    """Price rental daily rates + one_way_fee; returns total rental_days declared in rental_terms."""
    total_rental_days_from_terms = 0
    rental_targets = list(rental_vehicle_ids) if rental_vehicle_ids else [""]
    distinct_rental_leg_days = len(
        {
            ("day", int(lg["day_index"])) if lg.get("day_index") not in (None, "") else ("date", str(lg["date"]))
            for lg in rental_legs
            if lg.get("day_index") not in (None, "") or lg.get("date") not in (None, "")
        }
    )
    for vid in rental_targets:
        veh = vehicles_by_id.get(vid) if vid else None
        terms = veh.get("rental_terms") if isinstance(veh, dict) and isinstance(veh.get("rental_terms"), dict) else None
        ci_rental_days, _ = _get_cost_input(cost_inputs, opt_id, "rental_days")
        if terms and terms.get("daily_rate") is not None:
            rate_amt, rate_cur = parse_money(terms["daily_rate"])
            r_days = int(terms.get("rental_days") or ci_rental_days or distinct_rental_leg_days or days)
            if terms.get("rental_days") not in (None, ""):
                total_rental_days_from_terms += int(terms["rental_days"])
            acc.add("rental", rate_amt * r_days, rate_cur)
            if legacy_v1:
                assumptions.append(f"Rental uses {_raw_amount_str(terms['daily_rate'])} CNY/day for {r_days} days.")
            else:
                assumptions.append(f"租车按 {_raw_amount_str(terms['daily_rate'])} {rate_cur}/天 × {r_days} 天计入。")
            if terms.get("one_way_fee") is not None:
                ow_amt, ow_cur = parse_money(terms["one_way_fee"])
                if ow_amt > 0:
                    acc.add("rental", ow_amt, ow_cur)
                    if not legacy_v1:
                        assumptions.append(f"含异地还车费 {_raw_amount_str(terms['one_way_fee'])} {ow_cur}。")
        else:
            ci_rate, _ = _get_cost_input(cost_inputs, opt_id, "rental_per_day")
            if ci_rate is not None:
                rate_amt, rate_cur = _parse_money_field(ci_rate, default_currency=settlement_currency)
                r_days = int(ci_rental_days or distinct_rental_leg_days or days)
                acc.add("rental", rate_amt * r_days, rate_cur)
                if legacy_v1:
                    assumptions.append(f"Rental uses {_raw_amount_str(ci_rate)} CNY/day for {r_days} days.")
                else:
                    assumptions.append(f"租车按 {_raw_amount_str(ci_rate)} {rate_cur}/天 × {r_days} 天估算。")
                ci_ow, _ = _get_cost_input(cost_inputs, opt_id, "one_way_fee")
                if ci_ow is not None:
                    ow_amt, ow_cur = _parse_money_field(ci_ow, default_currency=settlement_currency)
                    if ow_amt > 0:
                        acc.add("rental", ow_amt, ow_cur)
            else:
                missing_required.append(f"{opt_id} rental daily rate")
    return total_rental_days_from_terms


def _evaluate_option(
    bundle: dict[str, Any],
    option: dict[str, Any],
    *,
    settlement_currency: str,
    fx_rates: list[dict[str, Any]] | None,
    legacy_v1: bool,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Evaluate a single Transport Option into cost_comparison.v2 entry + internal contender metadata."""
    opt_id = str(option.get("id") or "<unknown>")
    opt_name = str(option.get("name") or opt_id)
    template = str(option.get("template") or "custom")
    applicability = str(option.get("applicability") or "applicable").strip().lower()
    na_reason = option.get("not_applicable_reason")

    if applicability == "not_applicable":
        entry = {
            "option_id": opt_id,
            "name": opt_name,
            "template": template,
            "applicability": "not_applicable",
            "not_applicable_reason": na_reason,
            "status": "not_applicable",
            "is_blocked_contender": False,
            "total": None,
            "total_range": None,
            "components": {},
            "original_currency_totals": {},
            "metrics": {},
            "scores": None,
            "missing_required": [],
            "assumptions": [],
        }
        return entry, {"used_fx": [], "missing_trunk_leg": False, "has_missing_fx": False, "has_valid_duration": False}

    trip = bundle.get("trip") or {}
    cost_inputs = bundle.get("cost_inputs") or {}
    prefs = trip.get("preferences") or {}
    travelers = int(trip.get("travelers") or 1)
    days = _trip_days(trip)
    rooms_default = int(trip.get("rooms") or max(1, (travelers + 1) // 2))
    travel_regions = list(trip.get("travel_regions") or [])
    needs_checked_baggage = (
        bool(prefs["needs_checked_baggage"])
        if prefs.get("needs_checked_baggage") is not None
        else (days >= 3 or TRAVEL_REGION_OVERSEAS in travel_regions)
    )

    routes_by_id = {
        str(r["id"]): r for r in (bundle.get("routes") or []) if isinstance(r, dict) and r.get("id")
    }
    tickets_by_id = {
        str(t["id"]): t for t in (bundle.get("tickets") or []) if isinstance(t, dict) and t.get("id")
    }
    vehicles_by_id = {
        str(v["id"]): v for v in (bundle.get("vehicles") or []) if isinstance(v, dict) and v.get("id")
    }
    passes = [p for p in (option.get("passes") or []) if isinstance(p, dict)]
    passes_by_id = {str(p["id"]): p for p in passes if p.get("id")}
    legs = [leg for leg in (option.get("legs") or []) if isinstance(leg, dict)]

    acc = _CostAccumulator()
    assumptions: list[str] = []
    missing_required: list[str] = []
    has_estimated = False

    # 1. Leg reference & topology checks
    missing_trunk_leg = _check_option_topology(
        opt_id=opt_id,
        template=template,
        trip=trip,
        legs=legs,
        routes_by_id=routes_by_id,
        tickets_by_id=tickets_by_id,
        missing_required=missing_required,
        legacy_v1=legacy_v1,
    )

    # 2. Passes (counted once per option; pass_covered legs never double-count)
    for p in passes:
        p_id = str(p.get("id") or "<unknown>")
        p_kind = str(p.get("kind") or "").strip().lower()
        p_cost = p.get("cost")
        if p_cost is None:
            missing_required.append(f"{opt_id} pass {p_id} cost")
            continue
        cost_amt, cost_cur = parse_money(p_cost)
        if p.get("quantity") not in (None, ""):
            qty = int(p["quantity"])
        elif p.get("per_person") is not None:
            qty = travelers if bool(p["per_person"]) else 1
        elif p_kind in ("rail_pass", "transit_pass"):
            qty = travelers
        else:
            qty = 1
        if qty > 0 and cost_amt > 0:
            acc.add("passes", cost_amt * qty, cost_cur)

    # 3. Leg pricing: tickets, ticket_taxes_and_baggage, hub_transfers, tolls, driving distances, local_transit legs
    driving_distance_by_vehicle: dict[str, Decimal] = {}
    driving_legs: list[dict[str, Any]] = []
    rental_legs: list[dict[str, Any]] = []
    rental_vehicle_ids: list[str] = []
    unpriced_hub_transfer_legs: list[dict[str, Any]] = []
    explicit_in_dest_non_driving_legs = 0
    priced_hub_transfer_legs = 0

    for idx, leg in enumerate(legs):
        leg_id = str(leg.get("id") or f"leg-{idx + 1}")
        role = str(leg.get("role") or "")
        mode = str(leg.get("mode") or "")
        t_id = str(leg.get("ticket_id") or "")
        r_id = str(leg.get("route_id") or "")
        ticket = tickets_by_id.get(t_id) if t_id else None
        route = routes_by_id.get(r_id) if r_id else None

        if mode in DRIVING_MODES:
            driving_legs.append(leg)
            vid = str(leg.get("vehicle_id") or "")
            if mode == "rental_car":
                rental_legs.append(leg)
                if vid and vid not in rental_vehicle_ids:
                    rental_vehicle_ids.append(vid)
            if route is not None:
                raw_dist = route.get("distance_km")
                dist = parse_decimal(raw_dist, "route.distance_km") if raw_dist not in (None, "") else Decimal("0")
                if dist <= 0:
                    missing_required.append(f"{opt_id} route {r_id} distance")
                else:
                    v_key = vid or ("__default_rental__" if mode == "rental_car" else "__default_owned__")
                    driving_distance_by_vehicle[v_key] = driving_distance_by_vehicle.get(v_key, Decimal("0")) + dist
                _price_route_toll(
                    acc,
                    route,
                    opt_id=opt_id,
                    r_id=r_id,
                    dist=dist,
                    cost_inputs=cost_inputs,
                    settlement_currency=settlement_currency,
                    passes_by_id=passes_by_id,
                    missing_required=missing_required,
                    assumptions=assumptions,
                    legacy_v1=legacy_v1,
                )

        if role in TRUNK_ROLES and mode not in DRIVING_MODES:
            if ticket is not None:
                if _price_ticket(
                    acc,
                    ticket,
                    component="tickets",
                    opt_id=opt_id,
                    leg_mode=mode,
                    travelers=travelers,
                    needs_checked_baggage=needs_checked_baggage,
                    passes_by_id=passes_by_id,
                    missing_required=missing_required,
                    assumptions=assumptions,
                    legacy_v1=legacy_v1,
                ):
                    has_estimated = True
            elif route is not None:
                if route.get("pass_id") and route["pass_id"] in passes_by_id:
                    pass
                elif route.get("fare") is not None:
                    f_amt, f_cur = parse_money(route["fare"])
                    mult = _route_fare_multiplier(route, mode, travelers)
                    if f_amt > 0:
                        acc.add("tickets", f_amt * mult, f_cur)
                else:
                    missing_required.append(f"{opt_id} trunk leg {leg_id} fare")

        elif role in HUB_TRANSFER_ROLES and mode not in DRIVING_MODES:
            t_status = str(ticket.get("fare_status") or "live_exact").strip().lower() if ticket is not None else ""
            ticket_has_price = (
                ticket is not None
                and (
                    t_status in ("pass_covered", "reference_range")
                    or (t_status != "unavailable_schedule_only" and ticket.get("fare") is not None)
                )
            )
            if ticket_has_price and ticket is not None:
                if _price_ticket(
                    acc,
                    ticket,
                    component="hub_transfers",
                    opt_id=opt_id,
                    leg_mode=mode,
                    travelers=travelers,
                    needs_checked_baggage=needs_checked_baggage,
                    passes_by_id=passes_by_id,
                    missing_required=missing_required,
                    assumptions=assumptions,
                    legacy_v1=legacy_v1,
                ):
                    has_estimated = True
                priced_hub_transfer_legs += 1
            elif route is not None:
                if route.get("pass_id") and route["pass_id"] in passes_by_id:
                    priced_hub_transfer_legs += 1
                elif route.get("toll_status") == "pass_covered":
                    missing_required.append(f"{opt_id} hub_transfer route {r_id} pass_id")
                elif route.get("fare") is not None:
                    f_amt, f_cur = parse_money(route["fare"])
                    mult = _route_fare_multiplier(route, mode, travelers)
                    if f_amt > 0:
                        acc.add("hub_transfers", f_amt * mult, f_cur)
                    priced_hub_transfer_legs += 1
                else:
                    unpriced_hub_transfer_legs.append(leg)
            else:
                unpriced_hub_transfer_legs.append(leg)

        elif role == "in_destination" and mode not in DRIVING_MODES:
            explicit_in_dest_non_driving_legs += 1
            if ticket is not None:
                if _price_ticket(
                    acc,
                    ticket,
                    component="local_transit",
                    opt_id=opt_id,
                    leg_mode=mode,
                    travelers=travelers,
                    needs_checked_baggage=needs_checked_baggage,
                    passes_by_id=passes_by_id,
                    missing_required=missing_required,
                    assumptions=assumptions,
                    legacy_v1=legacy_v1,
                ):
                    has_estimated = True
            elif route is not None:
                if route.get("pass_id") and route["pass_id"] in passes_by_id:
                    pass
                elif route.get("fare") is not None:
                    f_amt, f_cur = parse_money(route["fare"])
                    mult = _route_fare_multiplier(route, mode, travelers)
                    if f_amt > 0:
                        acc.add("local_transit", f_amt * mult, f_cur)

    # Hub transfers fallback via cost_inputs
    if unpriced_hub_transfer_legs:
        ht_per_leg, _ = _get_cost_input(cost_inputs, opt_id, "hub_transfer_fare")
        if ht_per_leg is None:
            ht_per_leg, _ = _get_cost_input(cost_inputs, opt_id, "hub_transfer_per_leg")
        ht_per_person, _ = _get_cost_input(cost_inputs, opt_id, "hub_transfer_per_person")
        ht_lump, _ = _get_cost_input(cost_inputs, opt_id, "hub_transfers")

        if ht_per_leg is not None:
            amt, cur = _parse_money_field(ht_per_leg, default_currency=settlement_currency)
            for _ in unpriced_hub_transfer_legs:
                if amt > 0:
                    acc.add("hub_transfers", amt, cur)
            assumptions.append(
                f"枢纽接驳按 {format_money_amount(amt, cur)} {cur}/段 × {len(unpriced_hub_transfer_legs)} 段估算。"
            )
        elif ht_per_person is not None:
            amt, cur = _parse_money_field(ht_per_person, default_currency=settlement_currency)
            for _ in unpriced_hub_transfer_legs:
                if amt > 0:
                    acc.add("hub_transfers", amt * travelers, cur)
            assumptions.append(f"枢纽接驳按 {format_money_amount(amt, cur)} {cur}/人/段估算。")
        elif ht_lump is not None:
            amt, cur = _parse_money_field(ht_lump, default_currency=settlement_currency)
            if amt > 0:
                acc.add("hub_transfers", amt, cur)
            assumptions.append(f"枢纽接驳按方案预算 {format_money_amount(amt, cur)} {cur} 估算。")
        else:
            for leg in unpriced_hub_transfer_legs:
                missing_required.append(f"{opt_id} hub_transfer leg {leg.get('id', '<unknown>')} fare")
    elif priced_hub_transfer_legs == 0:
        ht_lump, is_opt_override = _get_cost_input(cost_inputs, opt_id, "hub_transfers")
        if is_opt_override and ht_lump is not None:
            amt, cur = _parse_money_field(ht_lump, default_currency=settlement_currency)
            if amt > 0:
                acc.add("hub_transfers", amt, cur)

    # 4. Driving energy (reusing trip_bundle_v2.resolve_vehicle_specs 3x3 presets)
    _price_driving_energy(
        acc,
        opt_id=opt_id,
        bundle=bundle,
        vehicles_by_id=vehicles_by_id,
        driving_distance_by_vehicle=driving_distance_by_vehicle,
        missing_required=missing_required,
        assumptions=assumptions,
        legacy_v1=legacy_v1,
    )

    # 5. Rental
    needs_rental = bool(rental_legs) or template in ("hsr_rental", "flight_rental") or (legacy_v1 and opt_id == "hybrid")
    total_rental_days_from_terms = (
        _price_rental(
            acc,
            opt_id=opt_id,
            days=days,
            rental_legs=rental_legs,
            rental_vehicle_ids=rental_vehicle_ids,
            vehicles_by_id=vehicles_by_id,
            cost_inputs=cost_inputs,
            settlement_currency=settlement_currency,
            missing_required=missing_required,
            assumptions=assumptions,
            legacy_v1=legacy_v1,
        )
        if needs_rental
        else 0
    )

    # 6. Hotels (unknown hotel city taxes emit assumptions without blocking)
    matched_hotels = [h for h in (bundle.get("hotels") or []) if isinstance(h, dict) and applies(h, opt_id)]
    total_hotel_nights = 0
    for hotel in matched_hotels:
        h_id = str(hotel.get("id") or hotel.get("name") or "<unknown>")
        nights = int(hotel.get("nights") if hotel.get("nights") not in (None, "") else 1)
        rooms = int(hotel.get("rooms") if hotel.get("rooms") not in (None, "") else rooms_default)
        total_hotel_nights += nights
        if hotel.get("nightly_rate") is None:
            missing_required.append(f"{opt_id} hotel {h_id} nightly_rate")
            continue
        rate_amt, rate_cur = parse_money(hotel["nightly_rate"])
        if rate_amt > 0 and nights > 0 and rooms > 0:
            acc.add("hotels", rate_amt * nights * rooms, rate_cur)

        extra_taxes = hotel.get("extra_taxes_per_night")
        taxes_included = hotel.get("taxes_included")
        if extra_taxes is not None:
            et_amt, et_cur = parse_money(extra_taxes)
            if et_amt > 0:
                mult = travelers if hotel.get("extra_taxes_per_person") is True else rooms
                acc.add("hotels", et_amt * nights * mult, et_cur)
        elif "taxes_included" in hotel and taxes_included is not True and not legacy_v1:
            assumptions.append(
                f"酒店「{hotel.get('name', h_id)}」城市税/附加税未标明或未包含，不阻断比价，预订前请复核。"
            )

    if days > 1 and total_hotel_nights <= 0:
        exempt = bool(option.get("lodging_not_required_reason") or trip.get("lodging_not_required_reason"))
        if not exempt and _overnight_legs_count(legs, tickets_by_id) >= max(1, days - 1):
            exempt = True
        if not exempt:
            missing_required.append(f"{opt_id} lodging cost")

    # 7. Parking (100% decoupled from daily_plans: by_option.parking_days -> rental_terms.rental_days -> distinct driving leg days -> self_drive fallback trip.days)
    parking_rate, _ = _get_cost_input(cost_inputs, opt_id, "parking_per_day")
    by_opt_parking_days, has_opt_parking_days = _get_cost_input(cost_inputs, opt_id, "parking_days")
    has_driving_or_rental = bool(driving_legs) or (legacy_v1 and opt_id in ("self_drive", "hybrid"))
    if parking_rate is not None and (has_driving_or_rental or (has_opt_parking_days and int(by_opt_parking_days) > 0)):
        rate_amt, rate_cur = _parse_money_field(parking_rate, default_currency=settlement_currency)
        if has_opt_parking_days:
            parking_days = int(by_opt_parking_days)
        elif total_rental_days_from_terms > 0:
            parking_days = total_rental_days_from_terms
        else:
            ci_rental_days, _ = _get_cost_input(cost_inputs, opt_id, "rental_days")
            if rental_legs and ci_rental_days not in (None, ""):
                parking_days = int(ci_rental_days)
            else:
                distinct_driving_days = {
                    ("day", int(lg["day_index"]))
                    if lg.get("day_index") not in (None, "")
                    else ("date", str(lg["date"]))
                    for lg in driving_legs
                    if lg.get("day_index") not in (None, "") or lg.get("date") not in (None, "")
                }
                if distinct_driving_days:
                    parking_days = len(distinct_driving_days)
                elif cost_inputs.get("parking_days") not in (None, ""):
                    parking_days = int(cost_inputs["parking_days"])
                elif cost_inputs.get("driving_days") not in (None, ""):
                    parking_days = int(cost_inputs["driving_days"])
                elif template == "self_drive" or (legacy_v1 and opt_id == "self_drive"):
                    parking_days = days if driving_legs else 0
                elif driving_legs:
                    parking_days = min(days, len(driving_legs))
                else:
                    parking_days = 0

        if parking_days > 0 and rate_amt > 0:
            acc.add("parking", rate_amt * parking_days, rate_cur)
        if has_driving_or_rental or parking_days > 0:
            if legacy_v1:
                assumptions.append(
                    f"Parking uses {_raw_amount_str(parking_rate)} CNY/day for {parking_days} driving day(s)."
                )
            elif parking_days > 0:
                assumptions.append(
                    f"停车按 {_raw_amount_str(parking_rate)} {rate_cur}/天 × {parking_days} 个用车日估算。"
                )

    # 8. Local transit daily budget (only when no explicit in_destination non-driving legs OR explicitly configured per-option)
    lt_rate, lt_is_opt_override = _get_cost_input(cost_inputs, opt_id, "local_transit_per_day")
    if lt_rate is not None:
        should_apply_lt = lt_is_opt_override or (
            not has_driving_or_rental and explicit_in_dest_non_driving_legs == 0
        )
        if should_apply_lt:
            lt_amt, lt_cur = _parse_money_field(lt_rate, default_currency=settlement_currency)
            lt_days_raw, _ = _get_cost_input(cost_inputs, opt_id, "local_transit_days")
            lt_days = int(lt_days_raw) if lt_days_raw not in (None, "") else days
            if lt_amt > 0 and lt_days > 0:
                acc.add("local_transit", lt_amt * lt_days, lt_cur)
                if legacy_v1:
                    assumptions.append(f"Local transit uses {_raw_amount_str(lt_rate)} CNY/day.")
                else:
                    assumptions.append(
                        f"市内交通按 {_raw_amount_str(lt_rate)} {lt_cur}/天 × {lt_days} 天估算。"
                    )

    # 9. Entry & option fees (top-level trip_fees[] + option.option_fees[])
    for fee in bundle.get("trip_fees") or []:
        if not isinstance(fee, dict) or not applies(fee, opt_id):
            continue
        if fee.get("cost") is None:
            missing_required.append(f"{opt_id} trip_fee {fee.get('label', fee.get('kind', '<unknown>'))} cost")
            continue
        f_amt, f_cur = parse_money(fee["cost"])
        if fee.get("quantity") not in (None, ""):
            mult = int(fee["quantity"])
        else:
            mult = travelers if fee.get("per_person") is True else 1
        if f_amt > 0 and mult > 0:
            acc.add("entry_and_option_fees", f_amt * mult, f_cur)

    for fee in option.get("option_fees") or []:
        if not isinstance(fee, dict):
            continue
        if fee.get("cost") is None:
            missing_required.append(f"{opt_id} option_fee {fee.get('label', fee.get('kind', '<unknown>'))} cost")
            continue
        f_amt, f_cur = parse_money(fee["cost"])
        if fee.get("quantity") not in (None, ""):
            mult = int(fee["quantity"])
        else:
            mult = travelers if fee.get("per_person") is True else 1
        if f_amt > 0 and mult > 0:
            acc.add("entry_and_option_fees", f_amt * mult, f_cur)

    # 10. Meals & Misc
    meal_rate, _ = _get_cost_input(cost_inputs, opt_id, "meal_per_person_day")
    if meal_rate is not None:
        m_amt, m_cur = _parse_money_field(meal_rate, default_currency=settlement_currency)
        if m_amt > 0:
            acc.add("meals", m_amt * travelers * days, m_cur)
            if legacy_v1:
                assumptions.append(f"Meals use {_raw_amount_str(meal_rate)} CNY/person/day.")
            else:
                assumptions.append(
                    f"餐饮按 {_raw_amount_str(meal_rate)} {m_cur}/人/天 × {travelers} 人 × {days} 天估算。"
                )

    misc_val, _ = _get_cost_input(cost_inputs, opt_id, "misc")
    if misc_val is not None:
        misc_amt, misc_cur = _parse_money_field(misc_val, default_currency=settlement_currency)
        if misc_amt > 0:
            acc.add("misc", misc_amt, misc_cur)

    # 11. Decoupled metrics & leg duration/distance validation
    metrics, metric_missing, has_valid_duration = _evaluate_option_metrics(
        option, routes_by_id, tickets_by_id, legacy_v1=legacy_v1
    )
    missing_required.extend(metric_missing)

    # 12. Finalize zero-spread per-component FX rounding
    finalized = acc.finalize(settlement_currency, fx_rates)
    has_missing_fx = bool(finalized["missing_fx_pairs"])
    for base_c, quote_c in finalized["missing_fx_pairs"]:
        missing_required.append(f"{opt_id} FX snapshot {base_c}->{quote_c}")

    missing_required = sorted(set(missing_required))
    assumptions = _dedupe_preserve_order(assumptions)

    if missing_required:
        status = "incomplete"
        total_range = None
    elif has_estimated:
        status = "estimated"
        total_range = {"min": finalized["total_min"], "max": finalized["total_max"]}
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
        "total": finalized["total"],
        "total_range": total_range,
        "components": finalized["components"],
        "original_currency_totals": finalized["original_currency_totals"],
        "metrics": metrics,
        "scores": None,
        "missing_required": missing_required,
        "assumptions": sorted(assumptions) if legacy_v1 else assumptions,
    }
    meta = {
        "used_fx": finalized["used_fx"],
        "missing_trunk_leg": missing_trunk_leg,
        "has_missing_fx": has_missing_fx,
        "has_valid_duration": has_valid_duration,
    }
    return entry, meta


def _driving_comfort_score(max_daily_driving_min: int, total_driving_min: int) -> float:
    """Piecewise linear physical anchor for driving comfort (0..100)."""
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


def _score_and_recommend(
    options: list[dict[str, Any]],
    meta_by_id: dict[str, dict[str, Any]],
    *,
    settlement_currency: str,
    priority_profile: str,
    weights: dict[str, int],
) -> tuple[str, str | None, list[dict[str, Any]], dict[str, Any]]:
    scored = [opt for opt in options if opt["status"] in ("complete", "estimated")]
    incomplete_applicable = [opt for opt in options if opt["status"] == "incomplete"]

    if not scored:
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

    # Tie-break band: options within <= 2.0 points of top score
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
    winner_cost = Decimal(winner["total"])
    winner_dur = int(winner["metrics"]["door_to_door_min"])

    # Blocked Contender evaluation across incomplete applicable options
    blocked_contenders = []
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

    if blocked_contenders:
        rec_status = "conditional"
    elif winner["status"] == "estimated":
        rec_status = "estimated_recommended"
    else:
        rec_status = "recommended"

    # Assign badges for all scored options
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

    # Build Chinese recommendation summary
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
    if blocked_contenders:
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

    summary = {
        "headline_zh": headline,
        "reasons_zh": reasons_zh,
        "vs_lowest_cost": vs_lowest_cost,
        "vs_fastest": vs_fastest,
    }
    return rec_status, winner_id, blocked_contenders, summary


def compare(bundle: dict[str, Any]) -> dict[str, Any]:
    """Evaluate all Transport Options and emit canonical cost_comparison.v2 (with v1 parity mirrors when v1 input)."""
    legacy_v1 = is_v1_bundle(bundle)
    working = adapt_bundle_v1_to_v2(bundle)

    trip = working.get("trip") or {}
    settlement_currency = validate_currency(trip.get("currency") or "CNY")
    prefs = trip.get("preferences") or {}
    raw_priority = prefs.get("priority")
    if raw_priority in (None, ""):
        budget_tier = str(prefs.get("budget_tier") or "").strip().lower()
        priority_profile = "budget_first" if budget_tier == "economy" else "balanced"
    else:
        priority_profile = str(raw_priority).strip()
        if priority_profile not in PREFERENCE_PROFILES:
            raise ValueError(f"preferences.priority must be one of {PREFERENCE_PROFILES}, got {priority_profile!r}")
    weights = dict(PREFERENCE_WEIGHTS[priority_profile])
    fx_rates = working.get("fx_rates") or []

    options_out: list[dict[str, Any]] = []
    meta_by_id: dict[str, dict[str, Any]] = {}
    all_used_fx: dict[tuple[str, str, str], dict[str, Any]] = {}

    for opt in working.get("transport_options") or []:
        if not isinstance(opt, dict):
            continue
        entry, meta = _evaluate_option(
            working,
            opt,
            settlement_currency=settlement_currency,
            fx_rates=fx_rates,
            legacy_v1=legacy_v1,
        )
        options_out.append(entry)
        meta_by_id[entry["option_id"]] = meta
        for snap in meta["used_fx"]:
            key = (
                str(snap.get("base") or "").upper(),
                str(snap.get("quote") or "").upper(),
                str(snap.get("source_id") or ""),
            )
            all_used_fx.setdefault(key, snap)

    rec_status, recommended_option_id, blocked_contenders, summary = _score_and_recommend(
        options_out,
        meta_by_id,
        settlement_currency=settlement_currency,
        priority_profile=priority_profile,
        weights=weights,
    )

    result: dict[str, Any] = {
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

    if legacy_v1:
        result["currency"] = settlement_currency
        for opt in options_out:
            opt["total_cny"] = opt["total"]

    return result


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
