# Cost Model & Multidimensional Recommendation (`cost_comparison.v2`)

All cost totals, FX conversions, metrics, scores, and option rankings MUST be produced deterministically by `scripts/cost_compare.py` (never computed manually in prose).

```bash
python3 scripts/cost_compare.py trip_bundle.json --merge --pretty -o trip_bundle.json
```

## Structural Applicability & Four-State Evaluation

Instead of hardcoding 3 fixed options, v2 evaluates all dynamic `transport_options[]`:

- Require `>= 1` `applicable` **Transport Option**, and `>= 2` distinct templates unless `trip.preferences.compare_modes` explicitly specifies a single template.
- Every excluded option keeps `applicability: "not_applicable"` with an explicit `not_applicable_reason` (and matching disclosure in `risks[]`), such as sea-crossing infeasibility or `CN → JP/KR/TW` overseas driver-license redlines.
- Topology closure: round-trip / open-jaw requires `>= 1` `outbound` and `>= 1` `return` leg; one-way (`return_to: null`) requires `>= 1` `outbound` leg.

| Option `status` | Meaning | Eligible for Recommendation? |
| :--- | :--- | :--- |
| `complete` | All required quotes (`exact` / `live_exact`), taxes, baggage, FX snapshots, energy inputs, and lodging nights are exact/complete | Yes |
| `estimated` | Complete coverage, but contains `reference_range` fares (e.g. Shinkansen / Eurostar official ranges; rolls up `total_range: {min, max}`) | Yes (tie-breaker prefers `complete` over `estimated`) |
| `incomplete` | Missing one or more required inputs (`unavailable_schedule_only` fare, missing flight tax/baggage, missing FX rate, missing energy price; listed in `missing_required[]`) | **Never** — may trigger **Blocked Contender** |
| `not_applicable` | Structurally or legally excluded (`not_applicable_reason` required) | No |

## 13 Canonical Cost Components (Non-Zero Only) & Multi-Currency FX Precision

Each component accumulates full-precision `Decimal` values in original quoted currencies, converts via zero-spread **FX Snapshot** (`fx_rates[]`, direct `orig -> settlement` or exact reciprocal `settlement -> orig` only — **no multi-hop**), rounds each component once (`ROUND_HALF_UP`) to **Settlement Currency** precision BEFORE summing so printed rows reconcile 100% with `total` (also emitting `original_currency_components` and `original_currency_totals` for PDF **Page 2b**):

- **0 decimals**: `JPY`, `KRW`, `VND` (and other ISO zero-decimal currencies in `trip_bundle_v2.ZERO_DECIMAL_CURRENCIES`).
- **3 decimals**: `BHD`, `JOD`, `KWD`, `OMR`, `TND` (`THREE_DECIMAL_CURRENCIES`).
- **2 decimals (default)**: `CNY`, `HKD`, `MOP`, `TWD`, `USD`, `EUR`, `GBP`, `CHF`, `SGD`, `THB`, `MYR`, `AUD`, `CAD`, etc.

1. `tickets` — base ticket fares (`fare * count` for `exact` / `live_exact`; for `reference_range`, point estimate uses explicit `fare` else `(min + max) / 2` while rolling up `total_range`; `unavailable_schedule_only` forces `incomplete`).
2. `ticket_taxes_and_baggage` — flight/rail separate taxes (`taxes_and_fees * count`) plus paid checked baggage (`extra_fee * checked_baggage_count`, defaulting count to `ticket.count`).
3. `hub_transfers` — `airport_transfer` / `station_transfer` legs, priced in priority order: linked `ticket.fare` (when `ticket_id` is priced or `pass_covered`) → `route.fare` → `cost_inputs` fallback (`hub_transfer_fare` / `hub_transfer_per_leg` / `hub_transfer_per_person` / `hub_transfers`).
4. `hotels` — linked hotels (`nightly_rate * nights * rooms`, plus `extra_taxes_per_night` when provided). Multi-day trips (`days > 1`) with 0 linked hotel nights become `incomplete` unless covered by overnight legs or an explicit `lodging_not_required_reason` on `trip` or `transport_options[]`.
5. `rental` — `rental_terms.daily_rate * rental_days + one_way_fee` (falling back to `cost_inputs.rental_per_day` × `rental_days` + `one_way_fee` when `rental_terms` is omitted).
6. `driving_energy` — `distance_km / 100 * consumption * unit_price` (uses ADR-0005 conservative physical presets for unknown-model rentals; NEVER hardcodes fuel/charging unit prices—missing unit price forces `incomplete`).
7. `tolls` — exact `route.toll` (`toll_status: "provided"` or `"confirmed_zero"`), `0` when `pass_covered`, or `distance_km * cost_inputs.toll_per_km` when `missing_estimate` (missing `toll_per_km` on `missing_estimate` forces `incomplete`).
8. `passes` — `transport_options[].passes[]` (`rail_pass` / `transit_pass` default per-person `× travelers`; `toll_pass` such as Swiss/Austrian Vignette default per-vehicle `1`; explicit `quantity` overrides).
9. `parking` — `parking_per_day * parking_days` (priority: `by_option.parking_days` → `rental_terms.rental_days` → distinct driving leg days → `trip.days` fallback for `self_drive`).
10. `local_transit` — explicit `in_destination` non-driving legs (`ticket.fare` or `route.fare`), or `local_transit_per_day * local_transit_days` (default `days`) when an option has no owned/rental driving and no explicit `in_destination` non-driving legs (or when explicitly overridden via `cost_inputs.by_option.<opt>.local_transit_per_day`).
11. `entry_and_option_fees` — `option_fees[]` + applicable top-level `trip_fees[]` (e.g. visa/ETA/cross-border rental authorization fees).
12. `meals` — `meal_per_person_day * travelers * days` (when supplied in `cost_inputs`).
13. `misc` — `cost_inputs.misc` (when supplied).

## Flight Tax & Checked-Baggage Completeness Gates

Bare airfares must never be compared against all-in options:

- **Taxes gate**: on any `flight` ticket, if `taxes_included is None` OR (`taxes_included is False` and `taxes_and_fees is None`) → add to `missing_required[]` and mark option `incomplete`.
- **Checked-baggage gate**: when `trip.preferences.needs_checked_baggage` is `true`, if `flight_details.checked_baggage.included in (False, None)` and `extra_fee is None` → add to `missing_required[]` and mark option `incomplete`.
- **Hotel city taxes**: unknown local city taxes emit assumptions/risks without forcing `incomplete`.

## Symmetry Invariant, Buffers & Driving Fatigue

All option metrics (**Door-to-Door Duration**, transfers, self-transfers, driving fatigue, parking/local-transit days) are computed **solely** from `transport_options[].legs[]`, fact pools, and `cost_inputs` — never from `daily_plans[]`.

- **Default `buffer_min`** (total per leg; decomposed pre/post floors live in `scripts/trip_bundle_v2.py` and `scripts/validate_trip_bundle.py`):
  - Domestic flight: `120` min | Intl/HMT flight: `210` min | Schengen flight: `150` min
  - Domestic/Schengen rail: `40` min | Cross-border rail: `90` min
  - Ferry/coach: `30` min domestic / `75` min cross-border
  - Rental pickup + return: `45` min per distinct rental vehicle
  - Owned driving & local transfer: `0` min
- **Driving fatigue tiers** (`peak_daily_driving_min` / `total_driving_min`):
  `none` (`0`), `low` (peak `<= 240` & total `<= 360`), `moderate` (peak `240–360` or total `> 360`), `high` (peak `360–480`), `extreme` (peak `> 480`).

## Four Preference Profiles & Hybrid Scoring

| `Preference Profile` | Cost | Door-to-Door Duration | Transfers | Driving Comfort |
| :--- | ---: | ---: | ---: | ---: |
| `balanced` (default) | 40% | 30% | 15% | 15% |
| `budget_first` (default for `economy`) | 65% | 15% | 10% | 10% |
| `time_first` | 20% | 55% | 15% | 10% |
| `low_fatigue` | 20% | 20% | 25% | 35% |

- **Sub-scores (`0–100`)** for `complete` / `estimated` options:
  - Cost & **Door-to-Door Duration**: ratio-to-best `100 * (min_val / option_val)`.
  - Transfers: `max(0, 100 - 20 * transfer_count - 25 * self_transfer_count)`.
  - Driving comfort: absolute physical anchors (`0` driving = `100`, peak `<= 2h` → `90–100`, `4h` → `75`, `6h` → `45`, `8h` → `15`, `> 8h` linear to `0`, minus `0–10` penalty when total driving `> 6h`).
- **Tie-break (`score diff <= 2.0`)**: `complete` over `estimated` → lower `total` → shorter `door_to_door_min` → lexicographical `option_id`.

## Blocked Contender & `recommendation_status`

An `incomplete` applicable option becomes a **Blocked Contender** whenever:
1. It lacks a trunk leg, required FX rate, or valid **Door-to-Door Duration** (`not has_valid_duration`), OR
2. Its known lower-bound cost `<=` winner `total`, OR
3. Its valid `door_to_door_min <` winner duration.

- `recommended`: winner is `complete` with no **Blocked Contender**.
- `estimated_recommended`: winner is `estimated` with no **Blocked Contender**.
- `conditional`: winner is `complete` or `estimated`, but `>= 1` **Blocked Contender** exists (must be surfaced in PDF overview banner, cost dashboard, and final answer).
- `blocked_incomplete`: all applicable options are `incomplete` (`recommended_option_id: null`).
