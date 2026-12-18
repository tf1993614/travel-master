# Travel Planning Workflow (v2 — Domestic, Flights, Cross-Border & Overseas)

Use this file whenever the user asks for a complete trip plan or PDF deliverable. All domain terms follow `GLOSSARY.md` (**Trip Bundle**, **Place**, **Travel Region**, **Border Crossing**, **Transport Option**, **Transport Leg**, **Settlement Currency**, **FX Snapshot**, **Source Entry**, **Preference Profile**, **Door-to-Door Duration**, **Blocked Contender**, **Daily Plan**, **Entry Advisory**, **Driving Advisory**, **Travel Prep**).

> **Overseas & Cross-Border Branch Pointer**: Whenever `trip.travel_regions` includes `"overseas"` (`HK`, `MO`, `TW`, or foreign countries) or any **Border Crossing** `!= "none"`, also load [overseas-workflow.md](overseas-workflow.md) (and load [travel-prep-portals.md](travel-prep-portals.md) when assembling **Travel Prep**). Pure `Mainland China` trips stay strictly on this file with zero overseas keys or overseas network calls.

## 1. Progressive Intake

Collect only what is missing, without front-loading unnecessary questions:

- **4 Mandatory Fields** (ask only if omitted):
  1. `origin` (city or address; normalized into a structured **Place**)
  2. Destination(s) (`destinations[]`, supporting multi-city routes and optional open-jaw `return_to`)
  3. `start_date` and `end_date` (`YYYY-MM-DD`)
  4. `travelers` (positive integer; auto-derive `rooms = max(1, (travelers + 1) // 2)` and confirm inline on the first turn without blocking)
- **Max 1 Bundled Conditional Follow-Up**:
  - **Owned vehicle specs**: ask ONLY when `self_drive` enters candidate **Transport Options** (never ask for pure flight trips, sea-crossing routes like Beijing → Sanya, overseas flights, or user-excluded `self_drive`).
  - **Destination rentals (`hsr_rental`, `flight_rental`)**: never block on unknown rental car model; infer `vehicle_class` (`1–3` pax → `compact`, `4–5` pax or bulky luggage → `suv`, `6+` pax → `mpv`) and apply ADR-0005 conservative physical presets with a mandatory `rental_vehicle_assumed` entry in `risks[]`.
  - **Overseas / Cross-Border `traveler_documents` & Settlement Currency**: ask `passport_jurisdictions[]` (and `driver_license_jurisdictions[]` ONLY if overseas driving/rental is considered) and confirm **Settlement Currency** ONLY when `"overseas"` or a **Border Crossing** applies — see [overseas-workflow.md](overseas-workflow.md). Never ask pure `Mainland China` users.
- **Soft Preference Defaults**:
  - **Preference Profile** (`trip.preferences.priority`): extract from user intent; default to `budget_first` when `budget_tier == "economy"`, otherwise `balanced`.
  - `needs_checked_baggage`: default `true` when `days >= 3` or `"overseas"` in `travel_regions`, else `false`.
  - `currency` (**Settlement Currency**): defaults to `"CNY"`.

## 2. Normalize Trip Request (Before Bootstrap)

Always normalize the request **before** checking or writing MCP configuration so dependency profiles are derived from the actual trip topology:

```bash
python3 scripts/normalize_trip_request.py request.json --schema v2 --inspect-meta --pretty -o trip_skeleton.json
```

- `--schema v2` emits a clean `schema_version: "trip_bundle.v2"` skeleton with zero transient workflow keys, auto-filling `Asia/Shanghai` for `CN` **Places** and deriving `travel_regions[]`, `border_crossing`, `rooms`, `priority`, `needs_checked_baggage`, and default `rental_vehicle_class`.
- `--inspect-meta` prints derived metadata to stdout without polluting `trip_skeleton.json`.

## 3. Tiered Bootstrap & Static Dependency Check

Run first-run bootstrap and static local dependency inspection using the normalized request:

```bash
python3 scripts/bootstrap.py --trip-request trip_skeleton.json --json
python3 scripts/check_mcp_servers.py --trip-request trip_skeleton.json --json
# Explicit short-timeout connectivity probe (opt-in only; off by default):
python3 scripts/check_mcp_servers.py --trip-request trip_skeleton.json --probe --probe-timeout 4.0 --json
```

- Pure `Mainland China` ground trips resolve to profile `mainland` (`amap-maps` + `12306` only — zero overseas keys or network calls).
- Domestic trips including flight templates (`flight_transit`, `flight_rental`, `air_rail_mix`) resolve to profile `mainland_flights` (adds keyless Fliggy FlyAI CLI check + optional BYOK VariFlight MCP; neither blocks planning if absent). When domestic flights are in scope and `trip.preferences.compare_modes` was not yet populated in Steps 1–2, pass `--profile mainland_flights` explicitly (or set `compare_modes` in `request.json` before running Step 2).
- Pure overseas trips resolve to profile `overseas`; cross-border `CN ↔ overseas` trips resolve to profile `all` (missing overseas BYOK keys degrade gracefully without blocking).
- Checks are 100% static local inspection by default (`probe_mode: "static_local"`). Pass `--probe` only when explicit remote connectivity diagnosis is needed (`probe_mode: "active_probe"`).
- If required servers appear in `missing`, `unready`, or `action_required`, follow [mcp-setup.md](mcp-setup.md), obtain approval before writing `~/.codex/config.toml` via `scripts/configure_mcp.py`, and inform the user when `restart_required` is `true`.

## 4. Select Candidate Transport Options (& Overseas Driving Prescreen)

Evaluate at least 2 distinct **Transport Option** templates (unless the user explicitly locks a single mode in `trip.preferences.compare_modes`). Every excluded option must remain in `transport_options[]` with `applicability: "not_applicable"`, an explicit `not_applicable_reason`, and a corresponding disclosure in `risks[]`.

- **Overseas Driving Redline Prescreen (mandatory before overseas map/rental lookup)**: whenever any candidate involves overseas `driving` or `rental_car`, run `python3 scripts/driving_rules_registry.py --license ... --destination ... --origin ... --json` first. If all declared/inferred licenses hit a legal redline (e.g. `CN → JP/KR/TW`), immediately mark affected driving/rental options `not_applicable` with the statutory reason mirrored in `risks[]`. See [overseas-workflow.md](overseas-workflow.md).

| Scenario | Recommended Candidate Templates | Typical `not_applicable` Handling |
| :--- | :--- | :--- |
| Short/medium Mainland intercity (`<= 500 km`, e.g. Shanghai → Hangzhou/Anji, Guangzhou → Guilin) | `self_drive`, `hsr`, `hsr_rental` | Omit flight templates unless user requests air |
| Long-haul Mainland (`> 800 km` or `> 6h` rail, e.g. Chengdu → Xinjiang) | `flight_rental`, `flight_transit`, `hsr` or `air_rail_mix` | Mark `self_drive` `not_applicable` on short trips where driving eats most days |
| Mainland sea-crossing / island (e.g. Beijing → Sanya) | `flight_rental`, `flight_transit`, plus `self_drive` marked `not_applicable` | Explain sea-crossing ferry + `> 2700 km` infeasibility in `not_applicable_reason` & `risks[]` |
| Mainland–HMT (`mainland_hmt`, e.g. Shenzhen → HK/MO) | `hsr`, `flight_transit` / `custom` (ferry/bus), optional `hsr_rental` | Check `driving_rules_registry.py` before considering HK/MO rental |
| Overseas rail/transit or multi-country open-jaw (e.g. Tokyo+Osaka, Paris→Zurich/Milan) | `flight_transit`, `air_rail_mix`, `flight_rental` | Mark redline-blocked driving (`CN → JP/KR/TW`) `not_applicable` via `driving_rules_registry.py` |

## 5. Gather Region-Scoped Facts & Normalize

Record every non-obvious claim in `sources[]` with an approved `provider_id` from `scripts/provider_registry.py` and ISO-8601 `retrieved_at`.

- **Mainland China (`mainland_china`)**:
  - **Amap MCP (`amap`, Mainland ONLY)**: geocoding, driving/rental routes (`distance_km`, `duration_min`, `toll_status` + `toll`), 1–4 day baseline weather, hotel/restaurant POI verification (`poi_source_id`), gas stations, and EV charging stations (`energy_pois[]`). Never use `amap` for `HK`/`MO`/`TW` or foreign countries.
  - **12306 MCP (`12306`)**: Mainland and Mainland–HMT (`CN ↔ HK/MO/TW`) high-speed-rail train numbers (`service_no`), station pairs, ISO-8601 timestamps with `+08:00`, seat class, and live fares. Never use `12306` for pure-overseas rail.
  - **Domestic Flights (`flyai` / `variflight` / `tripcom_snapshot`)**: query keyless Fliggy FlyAI CLI first, optional BYOK VariFlight MCP when configured, or parse user-saved Trip.com HTML snapshots via `scripts/tripcom_scraper.py parse --kind flight_search --include-flights`. Always collect `taxes_included`, `taxes_and_fees`, `flight_details.checked_baggage`, and `flight_details.refund_change_policy`.
- **Overseas & Cross-Border (`overseas` — full details in [overseas-workflow.md](overseas-workflow.md))**:
  - **FX Snapshots**: `scripts/fx_rates.py` (Frankfurter `/v2/rates` → `open_er_api` fallback).
  - **Overseas Rail & Transit**: `scripts/overseas_transit.py` (`transitous`, `hk_mtr`, `swiss_opendata_transport`, optional BYOK `tdx_taiwan` / `google_maps`).
  - **Overseas Maps & EV POIs**: `tomtom_maps`/`here_maps`/`google_maps` MCP (bypass `google_maps` for `KR` driving/walking) or no-card `scripts/overseas_maps.py` (`geoapify`, `ors`, `ocm`), following honest toll & keyless POI degradation rules.
  - **Overseas Flights**: keyless `kiwi-flights` MCP / `flyai` CLI / optional `serpapi` MCP / offline `scripts/tripcom_scraper.py`.
- **Weather Horizon Chain**:
  - **`Mainland China` 1–4 days**: Amap MCP primary; fallback to `scripts/open_meteo_weather.py` (or `scripts/wttr_weather.py` within 3 days); `web_fallback` only if both fail (must log `weather_attempts[]` + `weather_web_fallback` risk).
  - **`Mainland China` 5–16 days & all `Overseas` 1–16 days**: `scripts/open_meteo_weather.py` primary (`coverage_status: "exact"`, mandatory `CC BY 4.0` attribution).
  - **`> 16` days (any region)**: `scripts/open_meteo_weather.py --mode historical_climate` (`coverage_status: "historical_climate"`, non-forecast climate disclaimer + `CC BY 4.0` attribution).
- **Normalize Scratch Pools**: convert raw tool outputs into canonical fact pools and registry-backed **Source Entries**:

```bash
python3 scripts/normalize_mcp_results.py raw_facts.json --pretty -o normalized_facts.json
```

## 6. Deterministic Cost Comparison & Cumulative Energy Planning

Never calculate totals, FX conversions, tax/baggage rollups, scores, or multi-day charging stops by hand:

```bash
python3 scripts/cost_compare.py trip_bundle.json --merge --pretty -o trip_bundle.json
python3 scripts/refuel_charge_planner.py trip_bundle.json --merge --pretty -o trip_bundle.json
```

- `cost_compare.py` produces `cost_comparison.v2` across all 13 canonical components with zero-spread **FX Snapshot** conversion and per-component rounding, applies the selected **Preference Profile**, and surfaces any **Blocked Contender** (`recommendation_status: "conditional"`). See [cost-model.md](cost-model.md).
- `refuel_charge_planner.py` produces `energy_plan.v2` for `daily_plan_option_id` (or `--all-options`), tracking cross-day cumulative range per `(option_id, vehicle_id)`, overnight EV charging resets (`overnight_charging_confirmed: true`), 3×3 conservative rental presets, and rental final-leg `return_refuel_reminder`.

## 7. Assemble Daily Plans & Conditional Travel Prep

Bind `daily_plans[]` to a single primary **Transport Option** via `daily_plan_option_id`. Every **Daily Plan** must include:

- `day_index`, `date` (grounded to `[start_date, end_date]`; verified `date_line_crossing` skips/repeats only per [overseas-workflow.md](overseas-workflow.md)), `timezone` (IANA), `base_place`, `leg_ids[]`.
- `weather` (`forecast_date == date`, `coverage_status in {"exact", "historical_climate", "fallback_unavailable"}`, valid `source_id`).
- `driving` & `energy` when the primary option drives on that day (including cumulative range / mandatory stop POI or return-full reminder, plus Day-1 traffic-side adaptation note after `RHT ↔ LHT` switch).
- Typed `lodging`: `hotel` (`hotel_id` + `source_id`, date within `[check_in, check_out)` or `includes_early_checkin_night: true`), `in_transit`, `return_home`, or `self_arranged`.
- `food_recommendations[]`: full days `3–5` items; arrival/departure/transit days (`< 6h` ground time) `1–3` items; verified `poi_source_id` in Mainland China (bilingual `local_name` overseas; unverified ideas stay in `inspiration_notes[]`).
- `timeline[]`: monotonic UTC order (item-level `timezone`/`day_offset` on cross-timezone days), explicit `kind` (`transport`, `buffer`, `sightseeing`, `meal`, `lodging`, `practical`, `free_time`), explicit `kind: "buffer"` entries on flight/cross-border rail days meeting pre/post buffer rules, and `coords`/`area` to prevent backtracking and lodging-zone mismatches.
- `notes[]`: concise practical notes and weather/traffic contingencies.
- **Conditional `travel_prep`** (required when `"overseas"` in `travel_regions` or any applicable option has `border_crossing.type != "none"`): assemble `disclaimer`, official-source `entry_advisories[]`, `practical_essentials` (from [travel-prep-portals.md](travel-prep-portals.md)), and conditional `driving_advisories[]` (from `scripts/driving_rules_registry.py`) per [overseas-workflow.md](overseas-workflow.md).

## 8. Validation & Two-Category Warning Closure Loop

Run the dual-layer validator:

```bash
python3 scripts/validate_trip_bundle.py trip_bundle.json --json
# For regression fixtures / clean baselines:
python3 scripts/validate_trip_bundle.py trip_bundle.json --strict --json
```

1. **Hard-Blocking `errors[]`**: delivery is strictly blocked until `valid: true` (`errors: []`). Fix schema, topology, UTC timeline ordering, ticket consistency, hard buffer floors, hotel night coverage, blacklisted/out-of-region providers (`amap` overseas, `12306` pure-overseas, `google_maps` KR driving/walking), `fx_rates[]`, `date_line_crossing`, two-layer `travel_prep`, driver-license redlines, or missing mandatory risk mirrors.
2. **Structured `warnings[]` — Two-Category Closure**:
   - **Category A — Self-Healable Quality & Pacing Warnings (max 2 re-plan rounds)**:
     `route_backtrack`, `lodging_zone_mismatch`, `high_sightseeing_density`, `high_driving_fatigue`, `extreme_driving_fatigue`, `short_overnight_rest`, `food_count_out_of_range`, `buffer_below_recommended`, `missing_buffer_item`, `redeye_early_arrival_logistics`, `missing_attribution`, `traffic_side_day1_reminder_missing`, `parking_not_verified`.
     Re-order stops, adjust buffers/lodging/meals/notes, or add required attribution, then re-validate (up to **2 rounds**). If a user constraint prevents eliminating a warning after 2 rounds, document the trade-off explicitly in `daily_plans[].notes` and `risks[]`.
   - **Category B — Objective Constraint / Degradation Warnings (audit trail & proceed)**:
     `energy_poi_degraded`, `ev_charging_poi_degraded` (`severity: "high"`), `unverified_fare_rules`, `overseas_poi_unverified`, `toll_estimate_unverified`, `passport_jurisdiction_assumed`, `driver_license_jurisdiction_assumed`.
     Verify each warning has a matching entry in `risks[]` (so it renders in the PDF Risk Appendix) and disclose it clearly in the final response.

## 9. Render PDF & Deliver 6-Item Final Answer

Render using the bundled templates (never invent ad-hoc HTML/PDF formats):

```bash
python3 scripts/render_pdf.py trip_bundle.json final_travel_plan.pdf
```

Confirm `final_travel_plan.pdf` exists and begins with `%PDF`, then reply with all **6 required items**:

1. **Deliverable Path & Engine**: exact PDF file path (plus HTML preview path if kept) and render engine used (`chrome` vs `simple`).
2. **Recommendation & Cost Conclusion**: recommended **Transport Option**, **Settlement Currency** total (plus range if `estimated`), **Preference Profile** weights, and `recommendation_status` — if `conditional`, explicitly name every **Blocked Contender** and its `missing_required` fields.
3. **Key Assumptions & Weather/FX Basis**: vehicle specs (`conservative_default` if unknown rental), fuel/charging unit prices, toll/parking/meal rates, weather source horizon (Amap 1–4d vs Open-Meteo 5–16d / `historical_climate`), and **FX Snapshot** `rate_date` + provider + reference-mid disclaimer whenever foreign currencies apply.
4. **Unresolved Warnings & Degradation Notes**: list any remaining `warnings[]` (self-healable trade-offs after ≤ 2 rounds or objective degradations such as `energy_poi_degraded`, `ev_charging_poi_degraded`, `unverified_fare_rules`, `overseas_poi_unverified`, `toll_estimate_unverified`, assumed passport/license).
5. **Pre-Departure Recheck & Operational Notices**: airline baggage/refund rules, rental pickup/return-full check, weather/traffic contingencies, and — whenever `Overseas` or **Border Crossing** applies — mandatory pre-departure recheck of **Entry Advisories** and **Driving Advisories** against **official government/embassy portals and the operating airline/carrier (Timatic)**.
6. **Source Entry Coverage Summary**: count and provider scope of timestamped **Source Entries** (noting all required provider attributions such as Open-Meteo `CC BY 4.0`, ExchangeRate-API, Transitous, Geoapify/ORS/OCM/TomTom/HERE/Google).
