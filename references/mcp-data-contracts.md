# MCP Data Contracts, Provider Registry & Validation Rules (M1)

Normalize raw MCP/CLI tool results into canonical `trip_bundle.v2` fact pools using `scripts/normalize_mcp_results.py`. Every factual claim must cite a timestamped **Source Entry** validated against `scripts/provider_registry.py`.

## Declarative `PROVIDER_REGISTRY` (`scripts/provider_registry.py`)

Single source of truth for approved `provider_id` normalization, region × capability allowlists, mandatory legal attributions, and hard-blocked providers:

```bash
python3 scripts/provider_registry.py --list
python3 scripts/provider_registry.py --check open-meteo --region mainland_china --capability weather_forecast
```

- **M1 Approved Mainland & Flight Providers**:
  - `amap` (`Amap MCP`, `mainland_china` only: `maps_routing`, `poi`, `weather_forecast`, `ev_charging`, `transit`)
  - `12306` (`12306 MCP`: `rail`)
  - `flyai` (`Fliggy FlyAI`: `flights`, `hotels`)
  - `variflight` (`VariFlight`: `flights`)
  - `tripcom_snapshot` (`Trip.com snapshot`: `hotels`, `flights`)
  - `open_meteo` (`Open-Meteo`: `weather_forecast`, `weather_climate`; **mandatory attribution**: `Weather data by Open-Meteo.com (CC BY 4.0)`)
  - `wttr` (`wttr.in`: `weather_forecast`)
  - `web_fallback` (`Web fallback`: weather fallback & documented references)
  - `official_portal` (`Official Government / Carrier Portal`: fuel/charge guidance prices, carrier rules, official notices)
  - `bundled_reference` (`Bundled reference`: food lists / travel notes inspiration)
- **Hard-Blocked Blacklist (Validator `error`)**:
  `amadeus_self_service`, `db_transport_rest` (`v6.db.transport.rest` / `db-vendo-client`), `server-google-maps` (`@modelcontextprotocol/server-google-maps`), `passport_index_dataset`, `fast_flights`, `fli`, `flightticketmcp`, `osmf_nominatim`, `osrm_demo`.

## Canonical Fact Pool Shapes (`trip_bundle.v2`)

### Route (`routes[]`)

```json
{
  "id": "route-sh-hz-d1",
  "mode": "driving",
  "origin": {"name_zh": "上海", "jurisdiction": "CN", "timezone": "Asia/Shanghai", "code": "SHA"},
  "destination": {"name_zh": "杭州西湖片区", "jurisdiction": "CN", "timezone": "Asia/Shanghai"},
  "travel_regions": ["mainland_china"],
  "distance_km": 175,
  "duration_min": 165,
  "toll_status": "provided",
  "toll": {"amount": "75", "currency": "CNY"},
  "source_id": "src-amap-route-sh-hz"
}
```

- `toll_status` for `driving` / `rental_car`: `provided` (exact `toll`), `confirmed_zero` (verified toll-free such as Hainan expressways; `toll.amount == "0"`), `missing_estimate` (requires `cost_inputs.toll_per_km`), or `pass_covered` (references `pass_id`). Never encode an unknown toll as `confirmed_zero`.

### Ticket (`tickets[]` — Flight & Rail)

```json
{
  "id": "ticket-pek-syx-out",
  "transport_type": "flight",
  "provider": "Fliggy FlyAI",
  "carrier": "中国国际航空",
  "service_no": "CA1353",
  "origin_hub": {"name_zh": "北京首都国际机场", "jurisdiction": "CN", "timezone": "Asia/Shanghai", "code": "PEK", "terminal": "T3"},
  "destination_hub": {"name_zh": "三亚凤凰国际机场", "jurisdiction": "CN", "timezone": "Asia/Shanghai", "code": "SYX", "terminal": "T1"},
  "depart_at": "2026-10-01T08:30:00+08:00",
  "arrive_at": "2026-10-01T12:35:00+08:00",
  "duration_min": 245,
  "fare_status": "live_exact",
  "fare": {"amount": "1280", "currency": "CNY"},
  "taxes_included": false,
  "taxes_and_fees": {"amount": "120", "currency": "CNY"},
  "count": 4,
  "cabin_or_class": "economy",
  "source_id": "src-flyai-out",
  "flight_details": {
    "stops": 0,
    "segments": [
      {"carrier": "中国国际航空", "service_no": "CA1353", "origin_code": "PEK", "destination_code": "SYX", "depart_at": "2026-10-01T08:30:00+08:00", "arrive_at": "2026-10-01T12:35:00+08:00"}
    ],
    "is_self_transfer": false,
    "checked_baggage": {"included": true, "allowance": "20kg", "extra_fee": null},
    "refund_change_policy": {"status": "verified", "summary": "起飞前4小时外退票扣20%，改签扣10%加差价"}
  }
}
```

- `fare_status`: `live_exact`, `reference_range` (with `fare_range: {min, max, currency}`), `unavailable_schedule_only`, or `pass_covered`.
- If `flight_details.refund_change_policy.status == "unverified"`, log an `unverified_fare_rules` risk or expect a validator warning.

### Hotel (`hotels[]`) & Food (`daily_plans[].food_recommendations[]`)

- Hotel: `nightly_rate: Money`, `poi_source_id` (Amap POI verification in Mainland China), `source_id` (price/booking source such as `tripcom_snapshot`), optional `coords`, `overnight_charging_confirmed` (boolean for EV overnight reset), `includes_early_checkin_night`.
- Food: `name`, `category`, `area_or_address`, `reason`, `price_hint: {min, max, currency}`, `source_id`, and Amap `poi_source_id`. Unverified leads stay in `inspiration_notes[]`.

### Keyless Long-Window Weather (`scripts/open_meteo_weather.py`)

Covers Mainland China `> 4` days (5–16 day exact forecasts) and `> 16` days (`historical_climate` 5-year ERA5 baseline) with zero API key:

```bash
python3 scripts/open_meteo_weather.py "三亚" --start-date 2026-10-01 --end-date 2026-10-06 --pretty
# Offline regression seam:
python3 scripts/open_meteo_weather.py "三亚" --start-date 2026-10-01 --end-date 2026-10-06 \
  --input fixtures/v2/open_meteo/forecast_sanya_16d.json \
  --geocode-input fixtures/v2/open_meteo/geocode_sanya.json \
  --retrieved-at "2026-09-25T10:00:00+08:00" --pretty
```

- Outputs canonical `daily_weather[]` + `source` with `provider_id: "open_meteo"`, `covered_dates[]`, and `attribution: "Weather data by Open-Meteo.com (CC BY 4.0)"`.
- Modes: `auto` (default), `geocode`, `forecast` (`coverage_status: "exact"`), `historical_climate` (`coverage_status: "historical_climate"`, explicitly labeled `历史同期气候参考，非实时预报`).

## Cumulative Energy Planning (`energy_plan.v2`) & 3×3 Rental Presets

`scripts/refuel_charge_planner.py` emits `schema_version: "energy_plan.v2"` scoped to `daily_plan_option_id` (or `--all-options`):

- **3×3 Conservative Rental Physical Presets** (`ownership == "rental"`, unknown model; **never** hardcodes fuel or charging unit prices):

| `energy_type` | `vehicle_class` | `usable_range_km` | `reserve_ratio` | Safe Range | Consumption |
| :--- | :--- | ---: | ---: | ---: | :--- |
| `gasoline` | `compact` (default) / `suv` / `mpv` | 550 / 550 / 550 | 0.20 | 440 km | 7.5 / 9.5 / 10.5 L/100km |
| `hybrid` / `phev` | `compact` / `suv` / `mpv` | 700 / 680 / 680 | 0.20 | 560 / 544 / 544 km | 5.5 / 6.8 / 7.5 L/100km |
| `ev` / `bev` | `compact` / `suv` / `mpv` | 320 / 340 / 340 | 0.25 | 240 / 255 / 255 km | 17.0 / 20.0 / 20.0 kWh/100km |

- **Mandatory Disclosures & Tracking**:
  - Any rental vehicle using defaults sets `spec_source` to `"conservative_default"` or `"partial_default"` and **requires** a `rental_vehicle_assumed` risk in `risks[]`.
  - Owned vehicles (`ownership: "owned"`) never fall back to presets—missing `usable_range_km` or consumption fails validation.
  - Tracks `cumulative_km_before` / `cumulative_km_after` per `(option_id, vehicle_id)` across days (`stop_trigger: "single_leg"` | `"cumulative"`), resets to `0` on planned stops or confirmed hotel `overnight_charging_confirmed: true` (`overnight_charging_reset: true`), and sets `return_refuel_reminder: true` on the final leg of every rental vehicle.
  - Stop `status`: `poi_selected` (matched from `energy_pois[]`), `needs_poi_search`, or `poi_unavailable_risk_noted` (ICE/hybrid requires `energy_poi_unavailable` risk; EV requires high-severity `ev_charging_poi_unavailable` risk + connector/payment-app guidance).

## Dual-Layer Validator (`scripts/validate_trip_bundle.py --strict --json`)

Returns `{"valid": bool, "errors": [...], "warnings": [{"code", "day_index", "severity", "details"}]}`. Passing `--strict` fails with exit code `1` if **any** warning is present (mandatory gate for Golden fixtures and regression baselines).

- **Blocking `errors`**: legacy v1 fields inside v2; structural applicability/topology/template mismatches; UTC timeline non-monotonicity or ticket timestamp conflicts; breaching hard hub/border buffer floors (domestic flight pre `< 60` / post `< 15` min, domestic rail pre `< 15` / post `< 5` min, rental pickup `< 15` / return `< 10` min, self-transfer `< 120` min); tight self-transfer `< 180` min without high-severity risk; `extreme_driving_fatigue` (`> 480 min`/day) without matching risk; missing `rental_vehicle_assumed` risk; missing primary-option energy POI without degradation risk; invalid `lodging.type` or hotel night mismatch; blacklisted providers; invalid weather coverage/fallback trail.
- **Structured `warnings` (M1 canonical codes)**:
  - Pacing & buffers: `buffer_below_recommended`, `missing_buffer_item`, `redeye_early_arrival_logistics`, `route_backtrack`, `lodging_zone_mismatch`, `high_sightseeing_density`, `high_driving_fatigue`, `extreme_driving_fatigue`, `short_overnight_rest`, `food_count_out_of_range`.
  - Attribution & degradation: `missing_attribution`, `energy_poi_degraded`, `ev_charging_poi_degraded`, `unverified_fare_rules`.
