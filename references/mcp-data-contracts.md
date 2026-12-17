# MCP Data Contracts, Provider Registry & Validation Rules (v2)

Normalize raw MCP/CLI tool results into canonical `trip_bundle.v2` fact pools using `scripts/normalize_mcp_results.py`. Every factual claim must cite a timestamped **Source Entry** validated against `scripts/provider_registry.py`.

## Declarative `PROVIDER_REGISTRY` (`scripts/provider_registry.py`)

Single source of truth for approved `provider_id` normalization, region × capability allowlists, jurisdiction blocks, mandatory legal attributions, and hard-blocked providers:

```bash
python3 scripts/provider_registry.py --list
python3 scripts/provider_registry.py --check open-meteo --region mainland_china --capability weather_forecast
python3 scripts/provider_registry.py --check google_maps --region overseas --capability maps_routing --jurisdiction KR
```

### Approved Providers (`26` Registered `provider_id`s)

- **Mainland & Shared Core**:
  - `amap` (`mainland_china` **only**: `maps_routing`, `poi`, `weather_forecast`, `ev_charging`, `transit`) — hard-blocked in `HK`/`MO`/`TW` and foreign countries.
  - `12306` (`mainland_china`, `overseas`: `rail`) — validator enforces at least one `CN` endpoint (`CN ↔ CN` or `CN ↔ HK/MO/TW`); hard-blocked on pure-overseas rail.
  - `flyai` (`mainland_china`, `overseas`: `flights`, `hotels`)
  - `variflight` (`mainland_china`, `overseas`: `flights`)
  - `kiwi_flights` (`overseas`, `mainland_china`: `flights`)
  - `serpapi_flights` (`mainland_china`, `overseas`: `flights`)
  - `tripcom_snapshot` (`mainland_china`, `overseas`: `hotels`, `flights`)
  - `open_meteo` (`mainland_china`, `overseas`: `weather_forecast`, `weather_climate`; **mandatory attribution**: `Weather data by Open-Meteo.com (CC BY 4.0)`)
  - `wttr` (`mainland_china`, `overseas`: `weather_forecast`)
  - `web_fallback` (`mainland_china`, `overseas`: `weather_fallback`, `hotels`, `flights`, `rail`, `transit`, `reference`)
  - `official_portal` (`mainland_china`, `overseas`: `entry_official`, `driving_official`, `rail`, `flights`, `transit`, `hotels`)
  - `bundled_reference` (`mainland_china`, `overseas`: `reference`, `hotels`, `flights`, `rail`, `transit`, `fx`)
- **Multi-Currency FX**:
  - `frankfurter` (`mainland_china`, `overseas`: `fx` — primary `/v2/rates`, no attribution required)
  - `open_er_api` (`mainland_china`, `overseas`: `fx` — **mandatory attribution**: `Rates By Exchange Rate API (https://www.exchangerate-api.com)`)
  - `fawazahmed0` (`mainland_china`, `overseas`: `fx` — opt-in tier-3 overseas-network fallback)
- **Overseas Rail & Regional Transit**:
  - `transitous` (`overseas`: `rail`, `transit` — **mandatory attribution**: `Routing by Transitous / MOTIS (public GTFS feeds)`)
  - `hk_mtr` (`overseas`: `rail`, `transit`)
  - `swiss_opendata_transport` (`overseas`: `rail`, `transit`)
  - `tdx_taiwan` (`overseas`: `rail`, `transit`)
- **Overseas Maps, Routing, POI & EV Charging**:
  - `tomtom_maps` (`overseas`: `maps_routing`, `poi`, `ev_charging` — **mandatory attribution**: `© TomTom`)
  - `here_maps` (`overseas`: `maps_routing`, `poi`, `ev_charging` — **mandatory attribution**: `© HERE`)
  - `google_maps` (`overseas`: `maps_routing`, `poi`, `transit`, `ev_charging` — **mandatory attribution**: `Map data © Google`; **blocked jurisdiction**: `maps_routing` in `KR` for `driving`/`rental_car`/`walking`)
  - `geoapify` (`overseas`: `maps_routing`, `poi` — **mandatory attribution**: `Powered by Geoapify | © OpenStreetMap contributors`)
  - `openrouteservice` (`overseas`: `maps_routing` — **mandatory attribution**: `© openrouteservice.org by HeiGIT | Map data © OpenStreetMap contributors`)
  - `mapbox` (`overseas`: `maps_routing`, `poi` — **mandatory attribution**: `© Mapbox | © OpenStreetMap contributors`)
  - `openchargemap` (`overseas`, `mainland_china`: `ev_charging`, `poi` — **mandatory attribution**: `Charging location data © OpenChargeMap (CC BY 4.0)`)

### Hard-Blocked Blacklist (Validator `error`)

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

- `toll_status` for `driving` / `rental_car`: `provided` (exact `toll`), `confirmed_zero` (verified toll-free such as Hainan expressways; `toll.amount == "0"`), `missing_estimate` (requires `cost_inputs.toll_per_km`), or `pass_covered` (references `pass_id`).
- **Non-pricing overseas map providers** (`tomtom_maps`, `geoapify`, `openrouteservice`, `mapbox`): NEVER encode tolled routes (`has_tolls: true` / `tollways`) as `confirmed_zero` (or `provided` without an independent official/pricing `toll_source_id`); use `missing_estimate` or `pass_covered` + scoped risk `toll_estimate_unverified`.
- Cross-border driving routes traversing intermediate countries MUST list `transit_jurisdictions[]` (ISO-2) so driver-license and vignette checks cover transit states.

### Ticket (`tickets[]` — Flight, Domestic HSR & Overseas Rail/Transit)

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

- `fare_status`: `exact` / `live_exact`, `reference_range` (with `fare_range: {min, max, currency}` → `estimated`), `unavailable_schedule_only` (`fare: null` + official booking URL → `incomplete`), or `pass_covered` (`pass_id`).
- If `flight_details.refund_change_policy.status == "unverified"`, log an `unverified_fare_rules` risk or expect a validator warning.

### Hotel (`hotels[]`), Food (`food_recommendations[]`) & FX Snapshot (`fx_rates[]`)

- **Hotel**: `nightly_rate: Money`, `poi_source_id` (mandatory Amap POI in `Mainland China`; overseas keyless runs may omit `poi_source_id` ONLY with valid overseas booking/snapshot `source_id` + scoped risk `overseas_poi_unverified`), `source_id`, optional `local_name`, `address`, `parking_note`, `free_parking`, `coords`, `overnight_charging_confirmed`, `includes_early_checkin_night`, `extra_taxes_per_night`.
- **Food**: `name`, optional `local_name` (overseas), `category`, `area_or_address`, `reason`, `price_hint: {min, max, currency}`, `source_id`, and `poi_source_id`. Unverified leads stay in `inspiration_notes[]`.
- **FX Snapshot (`fx_rates[]`)**: `{base, quote, rate (positive decimal string), rate_date (YYYY-MM-DD), rate_type ("reference_mid"), retrieved_at (ISO-8601), source_id (provider with capability "fx"), disclaimer}`.

## Deterministic External Data & Compliance Scripts (Pure Python 3.11+ Stdlib)

All offline-testable scripts share `--input` + `--retrieved-at` + `--output`/`-o` + `--pretty` conventions and zero secret leakage:

1. **Keyless Long-Window Weather (`scripts/open_meteo_weather.py`)**:
   - Covers Mainland China `> 4` days and all `Overseas` trips (`1–16` days `exact`; `> 16` days `--mode historical_climate` 5-year ERA5 baseline), emitting `provider_id: "open_meteo"` and `attribution: "Weather data by Open-Meteo.com (CC BY 4.0)"`.
   ```bash
   python3 scripts/open_meteo_weather.py "三亚" --start-date 2026-10-01 --end-date 2026-10-06 --pretty
   ```
2. **Keyless Multi-Currency FX Snapshot & Daily Cache (`scripts/fx_rates.py`)**:
   - Primary Frankfurter `/v2/rates` (16 core currencies incl. `TWD`/`VND`/`MOP`) → fallback 1 `open_er_api` (mandatory attribution) → opt-in `--enable-overseas-fallback` (`fawazahmed0`); supports `--base`, `--quotes`, `--date`, `--invert`, `--cache-dir`, `--no-cache`, `--input`, `--fallback-input`.
   ```bash
   python3 scripts/fx_rates.py --base CNY --quotes HKD,MOP,JPY,EUR,CHF --pretty
   ```
3. **Overseas Rail & Regional Transit (`scripts/overseas_transit.py`)**:
   - Keyless `transitous`, `hk_mtr` (`--fare-input` / official MTR CSVs → `exact`), `swiss_opendata_transport`, plus optional BYOK `tdx_taiwan` (`TDX_CLIENT_ID`/`TDX_CLIENT_SECRET`) and `google_maps` (`GOOGLE_MAPS_API_KEY`); supports `--reference-fare-min`/`--reference-fare-max`/`--reference-currency` and `--booking-url`.
   ```bash
   python3 scripts/overseas_transit.py --provider hk_mtr --line AEL --origin HOK --destination AIR --pretty
   ```
4. **No-Card Overseas Maps, Tolls & EV Charging Fallback (`scripts/overseas_maps.py`)**:
   - `--provider geoapify` (`--mode route|geocode|poi`, `GEOAPIFY_API_KEY`), `--provider ors` (`--mode route`, `ORS_API_KEY`, `tollways` → `missing_estimate` + `has_tolls: true`), `--provider ocm` (`--mode ev`, optional `OCM_API_KEY` → canonical `energy_pois[]` with `local_name`, `network`, `connector_types[]`, `max_power_kw`).
   ```bash
   python3 scripts/overseas_maps.py --provider ocm --mode ev --coords "46.842,8.634" --route-id route-zrh-mil --pretty
   ```
5. **Overseas Driving Rules Single-Source Registry (`scripts/driving_rules_registry.py`)**:
   - Single declarative source of truth for `(driver_license_jurisdiction, destination_jurisdiction)` eligibility (`CN → JP/KR/TW` redline vs multi-license allowance, bilateral mutual recognition, unilateral/IDP jurisdictions, long-tail `unverified_requires_check`), traffic side, speed unit, vignette/restricted-zone metadata, and official portals.
   ```bash
   python3 scripts/driving_rules_registry.py --license CN --destination FR,CH,IT --origin CN --json
   ```

## Cumulative Energy Planning (`energy_plan.v2`) & 3×3 Rental Presets

`scripts/refuel_charge_planner.py` emits `schema_version: "energy_plan.v2"` scoped to `daily_plan_option_id` (or `--all-options`):

- **3×3 Conservative Rental Physical Presets** (`ownership == "rental"`, unknown model; **never** hardcodes fuel or charging unit prices):

| `energy_type` | `vehicle_class` | `usable_range_km` | `reserve_ratio` | Safe Range | Consumption |
| :--- | :--- | ---: | ---: | ---: | :--- |
| `gasoline` | `compact` (default) / `suv` / `mpv` | 550 / 550 / 550 | 0.20 | 440 km | 7.5 / 9.5 / 10.5 L/100km |
| `hybrid` / `phev` | `compact` / `suv` / `mpv` | 700 / 680 / 680 | 0.20 | 560 / 544 / 544 km | 5.5 / 6.8 / 7.5 L/100km |
| `ev` / `bev` | `compact` / `suv` / `mpv` | 320 / 340 / 340 | 0.25 | 240 / 255 / 255 km | 17.0 / 20.0 / 20.0 kWh/100km |

- **Mandatory Disclosures & Tracking**:
  - Rental defaults (`conservative_default` / `partial_default`) require a `rental_vehicle_assumed` risk in `risks[]`; owned vehicles never fall back to presets.
  - Tracks `cumulative_km_before` / `cumulative_km_after` per `(option_id, vehicle_id)` (`stop_trigger: "single_leg"` | `"cumulative"`), resets on planned stops or confirmed hotel `overnight_charging_confirmed: true` (`overnight_charging_reset: true`), and sets `return_refuel_reminder: true` on the final leg of every rental vehicle.
  - Overseas `energy_pois[]` MUST carry non-empty `local_name`; missing POIs degrade to `poi_unavailable_risk_noted` (`energy_poi_unavailable` for ICE/hybrid; high-severity `ev_charging_poi_unavailable` + mandatory `ev_charging_guidance` for EV).

## Dual-Layer Validator (`scripts/validate_trip_bundle.py` & `scripts/validate_overseas.py`)

Returns `{"valid": bool, "errors": [...], "warnings": [{"code", "day_index", "severity", "details"}]}`. Passing `--strict` fails with exit code `1` if **any** warning is present (mandatory gate for clean Golden fixtures).

- **Blocking `errors`**:
  - **Core / Domestic**: legacy v1 fields inside v2; structural applicability/topology/template mismatches; UTC timeline non-monotonicity or ticket timestamp conflicts; breaching hard hub/border buffer floors (domestic flight pre `< 60` / post `< 15`, intl/HMT flight pre `< 90` / post `< 30`, Schengen flight pre `< 75` / post `< 15`, domestic/Schengen rail pre `< 15` / post `< 5`, cross-border rail pre `< 40` / post `< 15`, rental pickup `< 15` / return `< 10`, self-transfer `< 120` min); tight self-transfer `< 180` min without high-severity risk; `extreme_driving_fatigue` (`> 480 min`/day) without risk; missing `rental_vehicle_assumed`; invalid `lodging.type` or hotel night mismatch; blacklisted providers; invalid weather coverage/fallback trail.
  - **Overseas / Cross-Border (`scripts/validate_overseas.py`)**: `amap` used overseas/HMT; `12306` endorsing pure-overseas rail without `CN` endpoint; `google_maps` used for `KR` `driving`/`rental_car`/`walking`; invalid `fx_rates[]`; unbacked or abused `date_line_crossing`; missing/invalid two-layer `travel_prep` (`disclaimer` missing official OR carrier recheck, merged `hmt_crossing` entries, missing destination/transit coverage, non-official portal URL on `official_source_checked`, unconditional visa-free claim on `unverified_requires_check`, missing 4 `practical_essentials` keys); `CN → JP/KR/TW` or other driver-license redline violations; missing `driving_advisories[]`, missing overseas `energy_pois[].local_name`, or missing `ev_charging_guidance` on overseas EV; missing hard risk mirrors (`vignette_required`, `restricted_driving_zone`, `traffic_side_switch`, `cross_border_rental_authorization`, `transit_visa_required`, `passport_jurisdiction_assumed`, `driver_license_jurisdiction_assumed`, `overseas_poi_unverified`, `toll_estimate_unverified`); non-pricing map provider claiming `toll_status: "confirmed_zero"` on tolled routes.
- **Structured `warnings` (Canonical Codes)**:
  - **Pacing, buffers & driving reminders**: `buffer_below_recommended`, `missing_buffer_item`, `redeye_early_arrival_logistics`, `route_backtrack`, `lodging_zone_mismatch`, `high_sightseeing_density`, `high_driving_fatigue`, `extreme_driving_fatigue`, `short_overnight_rest`, `food_count_out_of_range`, `traffic_side_day1_reminder_missing`, `parking_not_verified`.
  - **Attribution & objective degradation**: `missing_attribution`, `energy_poi_degraded`, `ev_charging_poi_degraded`, `unverified_fare_rules`, `overseas_poi_unverified`, `toll_estimate_unverified`, `passport_jurisdiction_assumed`, `driver_license_jurisdiction_assumed`.
