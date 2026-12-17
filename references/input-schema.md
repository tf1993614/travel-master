# Input Schema & Trip Bundle v2 Contract

Use one canonical **Trip Bundle** JSON file as the single source of truth for normalization, cost comparison, energy planning, validation, and PDF rendering.

## Progressive Intake Tiers

| Tier | Fields | Collection Policy |
| :--- | :--- | :--- |
| **Mandatory (ask only if missing)** | `origin`, `destinations[]` (or `destination`), `start_date`, `end_date`, `travelers` | `rooms` auto-derived as `max(1, (travelers + 1) // 2)` and confirmed inline (non-blocking). |
| **Conditional (max 1 bundled follow-up)** | Owned vehicle specs (`model`, `energy_type`, `usable_range_km`, `reserve_ratio`, consumption) | Ask ONLY when `self_drive` is a candidate. Destination rentals never block on unknown model; infer `vehicle_class` (`compact` / `suv` / `mpv`) and apply ADR-0005 conservative physical defaults. |
| **Soft Defaults** | `preferences.priority`, `preferences.needs_checked_baggage`, `preferences.rental_vehicle_class`, `currency` | `priority`: `budget_first` if `budget_tier == "economy"` else `balanced`; `needs_checked_baggage`: `true` if `days >= 3` or `overseas` in `travel_regions`, else `false`; `currency`: `"CNY"`. |

## Request Normalization CLI (`scripts/normalize_trip_request.py`)

```bash
# Produce clean trip_bundle.v2 skeleton + print derived metadata summary to stdout
python3 scripts/normalize_trip_request.py request.json --schema v2 --inspect-meta --pretty -o trip_skeleton.json
```

- `--schema auto` (default) auto-detects v2 whenever `schema_version == "trip_bundle.v2"`, `trip.origin` is an inline **Place** object, or `trip.destinations` is present; flat-string v1 requests remain 100% backward compatible.
- `--schema v2` emits a clean `trip_bundle.v2` skeleton (no transient workflow keys), auto-fills `timezone: "Asia/Shanghai"` for `jurisdiction: "CN"`, and deterministically derives `travel_regions[]`, `border_crossing`, `rooms`, `priority`, `needs_checked_baggage`, and `rental_vehicle_class`.
- `--inspect-meta` prints derived metadata (`trip_type`, `travel_regions`, `border_crossing`, `rooms_derived`, `priority_derived`, `default_rental_vehicle_class`, `requires_travel_prep`) to stdout without polluting the saved file.

### Minimal v2 Request Example

```json
{
  "trip": {
    "title": "北京至三亚6日亲子海岛航空租车方案",
    "origin": {"name_zh": "北京", "jurisdiction": "CN", "code": "BJS"},
    "destinations": [{"name_zh": "三亚", "jurisdiction": "CN", "code": "SYX"}],
    "start_date": "2026-10-01",
    "end_date": "2026-10-06",
    "travelers": 4,
    "currency": "CNY",
    "preferences": {
      "budget_tier": "comfort",
      "compare_modes": ["flight_rental", "flight_transit", "self_drive"]
    }
  }
}
```

## Core `trip_bundle.v2` Schema

### Inline `Place`, `Travel Region` & `Border Crossing`

- **`Place`**: `{name_zh (req), local_name (req if jurisdiction != "CN"), jurisdiction (ISO-3166-1 alpha-2), timezone (IANA; auto Asia/Shanghai for CN), code?, terminal?, coords?: {lat, lon}}`.
- **`trip` topology**: `origin: Place`, `destinations: Place[]`, `return_to?: Place | null` (omitted = round-trip back to `origin`; `null` = one-way; distinct `Place` = open-jaw), `destination` (display summary string), `currency` (**Settlement Currency**, default `"CNY"`).
- **`travel_regions[]`** (strictly 2 values, never a third `cross_region`): `"mainland_china"` (`jurisdiction == "CN"`) and `"overseas"` (`HK`/`MO`/`TW` and foreign countries).
- **`border_crossing`** (orthogonal to `travel_regions`): `{"type": "none" | "mainland_hmt" | "international" | "schengen_internal", "from_jurisdiction": "CN", "to_jurisdiction": "CN", "override_reason": null}`.

### Top-Level Sections & Normalized Fact Pools

- `schema_version`: `"trip_bundle.v2"`.
- `trip`: canonical trip metadata & `preferences` (plus optional `lodging_not_required_reason` for multi-day trips with `hotels: []` such as staying with friends/family).
- `vehicles[]`: owned (`ownership: "owned"`) and rental (`ownership: "rental"`) vehicles with string-decimal `Money` unit prices (`fuel_price_per_l`, `charge_price_per_kwh`), price `source_id`, and `rental_terms`.
- `routes[]`: normalized ground segments referenced by ID from `transport_options[].legs[]`.
- `tickets[]`: normalized flight/rail/ferry/coach/transit-pass quotes with `service_no`, ISO-8601 `depart_at`/`arrive_at` with offsets, `fare_status`, `Money` fares, `taxes_included`, `taxes_and_fees`, and `flight_details`.
- `hotels[]`: lodging quotes (`nightly_rate: Money`, `poi_source_id`, `source_id`, optional `overnight_charging_confirmed`, `includes_early_checkin_night`, `option_ids[]`). May be empty when `days == 1`, or on multi-day trips when all nights are covered by overnight transport legs or an explicit `lodging_not_required_reason` is declared on `trip` or `transport_options[]` (keeping `cost_compare.py` decoupled from `daily_plans[]`).
- `energy_pois[]`: optional verified gas/charging station POIs (`name_zh`, `kind`, `route_id`, `km_marker`, `coords`, EV metadata, `source_id`).
- `fx_rates[]`: dated **FX Snapshots** (`[]` for pure single-currency domestic trips).
- `cost_inputs`: `Money` assumptions (`parking_per_day`, `local_transit_per_day`, `toll_per_km`, `meal_per_person_day`, `misc`) + optional `by_option` overrides.
- `trip_fees[]`: optional shared fees across options.
- `transport_options[]`: compositional **Transport Options** using the 7 canonical templates:
  `self_drive`, `hsr`, `hsr_rental` (v1 `hybrid`), `flight_transit`, `flight_rental`, `air_rail_mix`, `custom`.
  Each option has `{id, name, template, applicability: "applicable" | "not_applicable", not_applicable_reason?, lodging_not_required_reason?, legs[], passes[]?, option_fees[]?}`.
  Each **Transport Leg** has `{id, role, mode, origin, destination, travel_regions[], border_crossing?, route_id?, ticket_id?, vehicle_id?, day_index?, date?, buffer_min?, connection?}` and must reference at least `route_id` or `ticket_id`.
- `daily_plan_option_id`: binds `daily_plans[]` to one primary **Transport Option**.
- `daily_plans[]`: grounded itinerary days (see below).
- `cost_comparison`: deterministic output of `scripts/cost_compare.py` (`cost_comparison.v2`).
- `energy_plan`: deterministic output of `scripts/refuel_charge_planner.py` (`energy_plan.v2`).
- `risks[]`: structured risk entries (`code`, `severity`, `title`, `details`, optional scope keys `option_id`, `vehicle_id`, `route_id`, `leg_id`, `ticket_id`, `date`).
- `sources[]`: timestamped **Source Entries** (`id`, `provider`, `provider_id?`, `label`, `retrieved_at`, `details`, optional `url`, `attribution`, `covered_dates`, `coverage_status`).

### `Money` Object

All monetary quotes store original quoted currency as string-decimal `Money` objects (never pre-converted settlement amounts):

```json
{"amount": "1280", "currency": "CNY"}
```

## `daily_plans[]` Shape (v2)

```json
{
  "day_index": 1,
  "date": "2026-10-01",
  "timezone": "Asia/Shanghai",
  "base_place": {"name_zh": "三亚亚龙湾度假区", "jurisdiction": "CN", "timezone": "Asia/Shanghai"},
  "leg_ids": ["leg-fr-out", "leg-fr-drive-d1"],
  "weather": {
    "forecast_date": "2026-10-01",
    "coverage_status": "exact",
    "summary": "晴间多云，25.1-31.2°C，降水概率 20%",
    "source_id": "src-open-meteo-weather-三亚-2026-10-01-to-2026-10-06"
  },
  "driving": {
    "summary": "三亚凤凰机场至亚龙湾，38 km，约 50 分钟。",
    "route_id": "route-syx-yalong-d1"
  },
  "energy": {
    "conclusion": "当日行驶 38 km，累计 38 km（安全续航 440 km），无需中途加油。",
    "source_ids": ["src-amap-route-d1"]
  },
  "lodging": {
    "type": "hotel",
    "hotel_id": "hotel-sanya-yalong-01",
    "name": "亚龙湾海景度假酒店",
    "source_id": "src-tripcom-hotel-yalong"
  },
  "food_recommendations": [
    {
      "name": "萌哒哒椰子鸡（亚龙湾百花谷店）",
      "category": "海南椰子鸡",
      "area_or_address": "亚龙湾百花谷商业街",
      "reason": "抵达首日晚餐就近选择，清爽适合亲子。",
      "price_hint": {"min": "95", "max": "135", "currency": "CNY"},
      "source_id": "src-food-sanya",
      "poi_source_id": "src-amap-food-yalong-1"
    }
  ],
  "timeline": [
    {"time": "07:00-08:30", "kind": "buffer", "activity": "值机安检候机（90 分钟）", "leg_id": "leg-fr-out", "source_id": "src-flyai-out"},
    {"time": "08:30-12:35", "kind": "transport", "activity": "CA1353 PEK->SYX", "leg_id": "leg-fr-out", "ticket_id": "ticket-pek-syx-out", "source_id": "src-flyai-out"}
  ],
  "notes": ["核对租车初始满油刻度。"]
}
```

- **Four-state `lodging.type`**:
  - `hotel`: requires `hotel_id` + `source_id`, and `day.date` inside `[check_in, check_out)` (unless reconciled via `includes_early_checkin_night: true` for red-eye early check-in).
  - `in_transit`: overnight flight/train; requires `leg_id` or `ticket_id` + `source_id`.
  - `return_home`: final return day arriving home; requires `leg_id`, `ticket_id`, or `route_id`.
  - `self_arranged`: friend's house / self-booked stay; requires non-empty `reason`.
- **`timeline[].kind`**: `transport`, `buffer`, `sightseeing`, `meal`, `lodging`, `practical`, `free_time`. Optional `timezone` and `day_offset` support cross-timezone legs.

## v1 Compatibility & Strict Non-Mixing Boundary

- **Zero-modification v1 compatibility**: unversioned v1 bundles (`fixtures/sample_mcp_bundle.json`, `fixtures/sample_request.json`) are adapted purely in memory via `scripts/trip_bundle_v2.py:adapt_bundle_v1_to_v2()`; `--merge` on v1 files preserves original v1 business fields on disk without rewriting them.
- **Explicit persistent migration**: convert a v1 bundle to `trip_bundle.v2` on disk only via:
  ```bash
  python3 scripts/trip_bundle_v2.py upgrade old_v1_bundle.json --pretty -o new_v2_bundle.json
  ```
- **Forbidden mixing in v2**: when `schema_version == "trip_bundle.v2"`, legacy fields (`*_cny`, `amap_source_id`, `train_no`, singular `vehicle`, `routes[].option_ids`, `tickets[].option_ids`) are hard validation errors.
