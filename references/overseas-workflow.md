# Overseas & Cross-Border Planning Workflow

> **Load Condition**: Read this file **only** when `trip.travel_regions` includes `"overseas"` (`HK`, `MO`, `TW`, or foreign countries) OR any **Transport Option** / **Transport Leg** has `border_crossing.type != "none"` (`mainland_hmt`, `international`, `schengen_internal`). Pure `Mainland China` trips stay strictly on [workflow.md](workflow.md).

All terms follow `GLOSSARY.md` (**Trip Bundle**, **Place**, **Travel Region**, **Border Crossing**, **Transport Option**, **Transport Leg**, **Settlement Currency**, **FX Snapshot**, **Source Entry**, **Blocked Contender**, **Daily Plan**, **Entry Advisory**, **Driving Advisory**, **Travel Prep**).

---

## 1. Progressive Overseas Intake (Max 1 Bundled Conditional Follow-Up)

Collect overseas-only fields **only** after detecting `"overseas"` or a non-`none` **Border Crossing** (never ask pure domestic users):

- **`trip.traveler_documents.passport_jurisdictions[]`**: ask passport/permit issuing jurisdiction(s) (ISO-2, e.g. `["CN"]` or `["CN", "HK"]`).
  - If omitted in single-shot execution or unanswered after 1 follow-up, infer `[trip.origin.jurisdiction]`, record risk `passport_jurisdiction_assumed` in `risks[]`, and expect validator warning `passport_jurisdiction_assumed`.
- **`trip.traveler_documents.driver_license_jurisdictions[]`**: ask **only** when an overseas `driving` or `rental_car` option is in scope.
  - If omitted/unanswered, infer `[trip.origin.jurisdiction]`: if the inferred license hits a legal redline (e.g. `CN → JP/KR/TW`), hard-block overseas driving as `not_applicable`; otherwise record risk `driver_license_jurisdiction_assumed` in `risks[]` (validator emits warning `driver_license_jurisdiction_assumed`).
- **`trip.currency` (Settlement Currency)**: defaults to `"CNY"`. Confirm inline when departing from an overseas origin (e.g. `HKD`, `USD`, `EUR`, `JPY`).
- **`trip.preferences.needs_checked_baggage`**: automatically defaults to `true` whenever `"overseas"` is in `travel_regions`.

### Step 3 Profile Resolution (`overseas` / `all`)

Run `normalize_trip_request.py --schema v2` first, then run static dependency checks:

```bash
python3 scripts/bootstrap.py --trip-request trip_skeleton.json --json
python3 scripts/check_mcp_servers.py --trip-request trip_skeleton.json --json
# Optional explicit connectivity check (off by default):
python3 scripts/check_mcp_servers.py --trip-request trip_skeleton.json --probe --probe-timeout 4.0 --json
```

- Pure overseas trips derive `--profile overseas`; cross-border `CN ↔ overseas` trips derive `--profile all`.
- Inspect the 5 overseas `capability_slots` (`overseas_maps`, `overseas_flights`, `overseas_weather`, `overseas_fx`, `overseas_transit`). Missing optional BYOK keys (`degraded_keyless` / `snapshot_only`) NEVER block planning — follow the degradation rules below or see [mcp-setup.md](mcp-setup.md).

---

## 2. Step 4 Prescreen: Driver-License Redline Check (`scripts/driving_rules_registry.py`)

Whenever any candidate **Transport Option** involves overseas `driving` or `rental_car`, run the single-source driving rules registry **before** querying overseas maps or rental rates:

```bash
python3 scripts/driving_rules_registry.py \
  --license CN \
  --destination JP \
  --origin CN --json

# Multi-license or multi-country route example:
python3 scripts/driving_rules_registry.py \
  --license CN,HK \
  --destination FR,CH,IT \
  --origin CN --json
```

- **Pair-Based Evaluation `(driver_license_jurisdiction, destination_jurisdiction)`**: never hard-block by destination alone. Multi-license travelers (`--license CN,HK --destination JP`) are **eligible** if ANY declared license is legal (recording the winning `license_basis`).
- **Redline Block Handling (exit code `1`)**: when ALL declared/inferred licenses hit a statutory redline (such as Mainland China `CN` license in `JP`, `KR`, or `TW`, where commercial translations / IAA / IDL have zero legal validity):
  - Immediately keep the driving/rental option in `transport_options[]` with `applicability: "not_applicable"` and the statutory `not_applicable_reason`;
  - Mirror the explanation in `risks[]` (`driver_license_ineligible` / `option_not_applicable`);
  - Skip overseas driving-route and rental-price lookups for that blocked option.
- **Long-Tail Unlisted Jurisdictions**: unlisted destinations (e.g. `IS`, `PT`, `ZA`) return `eligibility_status: "unverified_requires_check"` (exit code `0`) and are never falsely blocked; verify via official transport portals before departure.

---

## 3. Step 5 Overseas Fact Collection, Guardrails & Deterministic Scripts

### Strict Regional & Provider Guardrails (`scripts/provider_registry.py`)

- **Amap (`amap`) is `mainland_china` ONLY**: NEVER use `amap` for `HK`, `MO`, `TW`, or foreign routes, hotels, food POIs, weather, or energy POIs.
- **12306 (`12306`) is Mainland & Mainland–HMT Cross-Border Rail ONLY**: allowed when at least one endpoint is `CN` (`CN ↔ CN`, `CN ↔ HK/MO/TW`); NEVER endorse pure-overseas rail (e.g. Tokyo–Osaka or Zurich–Milan) with `12306`.
- **South Korea (`KR`) Google Maps Bypass**: `google_maps` is hard-blocked for `maps_routing` (`driving`, `rental_car`, `walking`) in `KR`. Bypass using `tomtom_maps`, `here_maps`, `geoapify`, or `openrouteservice` (`ors`).
- **Hard-Blocked Blacklist**: NEVER cite `amadeus_self_service`, `db_transport_rest` (`v6.db.transport.rest` / `db-vendo-client`), `server-google-maps`, `passport_index_dataset`, `fast_flights`, `fli`, `flightticketmcp`, `osmf_nominatim`, or `osrm_demo`.

### Deterministic Overseas CLI Toolchain

1. **Multi-Currency FX Snapshots (`scripts/fx_rates.py`)** — Keyless daily-cached FX snapshots (never calculate exchange rates by hand):
   ```bash
   # Primary Frankfurter /v2/rates (full 16 core travel currencies incl. TWD/VND/MOP)
   # Automatic fallback to open_er_api (with mandatory legal attribution)
   python3 scripts/fx_rates.py --base CNY --quotes HKD,MOP,JPY,EUR,CHF --pretty -o fx_snapshot.json

   # Optional overseas-network tier-3 fallback (opt-in only; off by default):
   python3 scripts/fx_rates.py --base CNY --quotes core16 --enable-overseas-fallback --no-cache --pretty

   # Offline regression / isolated cache:
   python3 scripts/fx_rates.py --base CNY --quotes JPY,EUR --input raw_fx.json --cache-dir /tmp/fx-cache --pretty
   ```
   - Store every quote in its **original quoted currency** as string-decimal `Money` (`{"amount": "14800", "currency": "JPY"}`).
   - `scripts/cost_compare.py` performs deterministic zero-spread conversion via direct or exact reciprocal `fx_rates[]` (no multi-hop), rounding each component (`ROUND_HALF_UP`: 0 dp for `JPY`/`KRW`/`VND`, 3 dp for `BHD`/`JOD`/`KWD`/`OMR`/`TND`, 2 dp default) before summing.
   - Preserve required attribution whenever `open_er_api` is used (`"Rates By Exchange Rate API (https://www.exchangerate-api.com)"`).

2. **Overseas Rail & Regional Public Transit (`scripts/overseas_transit.py`)**:
   ```bash
   # Keyless Transitous / MOTIS (schedule-only -> unavailable_schedule_only + official booking URL)
   # Accepts --date + --time (synthesizes ISO-8601 departure time) or explicit --departure-time
   python3 scripts/overseas_transit.py --provider transitous \
     --origin "47.3779,8.5402" --destination "46.9488,7.4391" \
     --date 2026-10-02 --time 08:00 --origin-jurisdiction CH --pretty

   # Keyless Hong Kong MTR schedule + official HKD fare CSV (fare_status: "exact")
   python3 scripts/overseas_transit.py --provider hk_mtr \
     --line AEL --origin HOK --destination AIR \
     --fare-input fixtures/v2/overseas_transit/hk_mtr_airport_express_fares.csv --pretty

   # Keyless Swiss transport.opendata.ch (SBB schedule + official booking URL)
   python3 scripts/overseas_transit.py --provider swiss_opendata_transport \
     --origin "Zürich HB" --destination "Genève" --date 2026-10-02 --time 08:00 --pretty

   # Official reference range (e.g. Shinkansen / Eurostar) -> fare_status: "reference_range" (estimated)
   python3 scripts/overseas_transit.py --provider transitous \
     --origin "35.6812,139.7671" --destination "34.7335,135.5003" \
     --reference-fare-min 13870 --reference-fare-max 14920 --reference-currency JPY \
     --booking-url "https://smart-ex.jp/" --pretty

   # Optional BYOK: Taiwan TDX (TDX_CLIENT_ID + TDX_CLIENT_SECRET; numeric StationIDs, e.g. 1000=Taipei -> 1070=Zuoying)
   # or Google Routes TRANSIT (GOOGLE_MAPS_API_KEY)
   python3 scripts/overseas_transit.py --provider tdx_taiwan --tdx-system thsr --origin 1000 --destination 1070 --date 2026-10-02 --pretty
   ```
   - Honestly preserve `fare_status`: `exact` (MTR CSV / TDX / Google `transitFare`), `reference_range` (`estimated` comparable option with `fare_range`), or `unavailable_schedule_only` (`fare: null` + official booking URL — NEVER `0`, triggers `incomplete` / **Blocked Contender**).
   - Preserve mandatory attributions (`transitous`: `"Routing by Transitous / MOTIS (public GTFS feeds)"`; `google_maps`: `"Map data © Google"`).

3. **Overseas Flights (`kiwi_flights`, `flyai`, `serpapi_flights`, `tripcom_snapshot`)**:
   - Prefer keyless remote `kiwi-flights` MCP (`https://mcp.kiwi.com`), local `flyai` CLI, or optional BYOK `serpapi` MCP (`SERPAPI_API_KEY`).
   - Verify taxes, checked baggage, and refund/change rules via user-saved offline snapshots (`scripts/tripcom_scraper.py parse --kind flight_search --include-flights`); obey [tripcom-scraper-plan-grill.md](tripcom-scraper-plan-grill.md) (`blocked_page_detected` stop rule).

4. **Overseas Weather (`scripts/open_meteo_weather.py`)**:
   - Primary keyless weather source for all `Overseas` destinations (`1–16` days exact forecast; `> 16` days `--mode historical_climate` 5-year ERA5 baseline).
   - Always carry mandatory attribution `"Weather data by Open-Meteo.com (CC BY 4.0)"`.

5. **Overseas Maps, Tolls & EV Charging (`tomtom_maps`/`here_maps`/`google_maps` MCP + `scripts/overseas_maps.py`)**:
   ```bash
   # Geoapify (no-card BYOK: GEOAPIFY_API_KEY) — route / geocode / poi
   python3 scripts/overseas_maps.py --provider geoapify --mode route \
     --origin-coords "48.8566,2.3522" --dest-coords "45.7640,4.8357" \
     --origin-jurisdiction FR --dest-jurisdiction FR --pretty

   # OpenRouteService (no-card BYOK: ORS_API_KEY) — route with tollways flag
   python3 scripts/overseas_maps.py --provider ors --mode route \
     --origin-coords "47.3769,8.5417" --dest-coords "45.4642,9.1900" \
     --origin-jurisdiction CH --dest-jurisdiction IT --pretty

   # OpenChargeMap (optional OCM_API_KEY) — overseas EV charging POIs
   python3 scripts/overseas_maps.py --provider ocm --mode ev \
     --coords "46.842,8.634" --radius-km 25 --min-power-kw 150 --route-id route-zrh-mil --pretty
   ```

### Honest Overseas Maps, Tolls & Keyless POI Degradation

- **Non-Pricing Toll Providers (`tomtom_maps`, `geoapify`, `openrouteservice`, `mapbox`)**:
  - None of these providers calculate exact toll prices. On any tolled route (`has_tolls: true`, `tollways` present, or motorway toll context), **NEVER** set `toll_status: "confirmed_zero"`, and do not claim `toll_status: "provided"` without a separate official/pricing `toll_source_id`.
  - Set `toll_status: "missing_estimate"` (with `cost_inputs.toll_per_km`) or `toll_status: "pass_covered"` (with a bound `toll_pass` `pass_id`) AND add scoped risk `toll_estimate_unverified` in `risks[]` (validator emits structured warning `toll_estimate_unverified`).
- **Keyless Overseas POI Degradation**:
  - When no overseas maps key/MCP is available (`overseas_maps.status == "degraded_keyless"`), overseas `hotels[]` may omit `poi_source_id` **only** when backed by a valid overseas booking/snapshot `source_id` (`tripcom_snapshot` / `hotels` / `reference`) AND a scoped risk `overseas_poi_unverified` in `risks[]` (validator emits structured warning `overseas_poi_unverified`).
  - Every overseas `Place`, `hotels[]`, `food_recommendations[]`, and `energy_pois[]` entry MUST retain bilingual `local_name` (and local navigation address where applicable) for PDF contrast tables.

---

## 4. Step 6–7: Cross-Timezone, International Date Line & Overseas EV Planning

### Cross-Timezone & Buffer Alignment

- Populate valid IANA `timezone` on every `Place` and every `daily_plans[]` item (e.g. `Asia/Tokyo`, `Europe/Paris`, `Europe/Zurich`, `America/Los_Angeles`).
- On cross-timezone flight/rail days, keep `timeline[]` in monotonic UTC order using item-level `timezone`, `end_timezone`, `day_offset`, and `end_day_offset` overrides where local clock crosses midnight or switches zones.
- Apply ADR-0002/0003 cross-border buffer defaults (and respect hard floors):
  - **International / HMT flight**: `210` min total — pre `150` (hard floor `90`) / post `60` (hard floor `30`).
  - **Schengen-internal flight**: `150` min total — pre `120` (hard floor `75`) / post `30` (hard floor `15`).
  - **Cross-border rail (e.g. HK West Kowloon / Eurostar)**: `90` min total — pre `60` (hard floor `40`) / post `30` (hard floor `15`).
  - **Cross-border ferry/coach**: `75` min total.
  - **Self-transfer (split ticket)**: hard floor `120` min; `< 180` min requires high-severity self-transfer risk; third-country self-transfer or cross-airport transfer additionally requires `transit_visa_required` risk.
- **Red-Eye & Early Arrival Lodging**: mark airborne nights `lodging.type: "in_transit"` (linked to `leg_id`/`ticket_id` + `source_id`); when pre-booking the prior hotel night for early morning check-in, set `hotels[].includes_early_checkin_night: true`.

### Bidirectional International Date Line (`date_line_crossing`)

- Grounded-day alignment requires `daily_plans[0].date == trip.start_date` and `daily_plans[-1].date == trip.end_date`.
- Normal consecutive days advance by `+1` day — **never** set `date_gap_reason` or `date_repeat_reason` on Day 1 or normal `+1` transitions.
- Only when backed by a real primary-option IDL-crossing ticket (`|arr_offset - dep_offset| >= 12h`) AND matching adjacent day `timezone` UTC offsets:
  - **Westbound skip (`delta == +2` days, e.g. `America/Los_Angeles` → `Asia/Shanghai`)**: set `date_gap_reason: "date_line_crossing"` on the arrival day.
  - **Eastbound repeat (`delta == 0` days, e.g. `Asia/Shanghai` → `America/Los_Angeles`)**: set `date_repeat_reason: "date_line_crossing"` on the arrival day.

### Overseas EV Charging POI & Degradation

- Every overseas `energy_pois[]` entry MUST include non-empty `local_name` (alongside `name_zh`, `network`, `connector_types[]`, `max_power_kw`, `availability_note` from `overseas_maps.py --provider ocm --mode ev` or `tomtom_maps`/`here_maps`).
- When automated EV charging POIs are unavailable along an overseas route corridor, **never fabricate stations**:
  - Keep `energy_plan.v2` stop status as `poi_unavailable_risk_noted`;
  - Add high-severity risk `ev_charging_poi_unavailable` in `risks[]` (ICE/hybrid uses `energy_poi_unavailable`);
  - Populate `travel_prep.driving_advisories[].ev_charging_guidance` (mandatory for **all** overseas EV driving, covering local connector standards such as `CCS2`/`NACS`/`CHAdeMO`, RFID/roaming cards, and payment apps).

---

## 5. Step 7: Two-Layer Travel Prep Assembly (`travel_prep`)

Read [travel-prep-portals.md](travel-prep-portals.md) before populating `travel_prep`:

1. **`travel_prep.disclaimer` (Required)**: must explicitly instruct the traveler to recheck latest entry/transit/driving rules before departure with **both** official government/embassy/immigration portals **and** the operating airline/carrier (Timatic).
2. **Layer 1 — Dynamic Official `entry_advisories[]`**:
   - Every entry requires: `jurisdictions[]`, `scope` (`"destination"` | `"hmt_crossing"` | `"schengen_area"` | `"transit"`), `passport_basis`, `policy_summary`, `verification_status` (`"official_source_checked"` | `"unverified_requires_check"`), `official_portal_url`, `recheck_before_departure: true`.
   - When `verification_status == "official_source_checked"`, attach `source_id` pointing to a `provider_id: "official_portal"` **Source Entry** whose URL and `official_portal_url` resolve to official government/embassy/immigration/carrier domains.
   - **Coverage rules**:
     - `mainland_hmt`: list **each** touched HMT jurisdiction (`HK`, `MO`, `TW`) in its **own separate** `scope: "hmt_crossing"` entry (never merge `HK` and `MO`).
     - `schengen_area`: trips visiting `>= 2` Schengen destinations may consolidate them into one `scope: "schengen_area"` entry (all codes must belong to `SCHENGEN_JURISDICTIONS`; highlight main-stay country & 90/180 rule).
     - `transit`: every third-country transit/stopover jurisdiction requires a `scope: "transit"` entry; if self-transfer or cross-airport, ALSO add `transit_visa_required` in `risks[]`.
3. **Layer 1b — Conditional `driving_advisories[]`** (required whenever ANY applicable option drives overseas; must cover every touched overseas driving jurisdiction including `routes[].transit_jurisdictions[]`):
   - Source directly from `scripts/driving_rules_registry.py --license ... --destination ... --json`.
   - Required fields: `jurisdiction`, `license_basis`, `eligibility_status`, `required_documents[]`, `traffic_side` (`LHT`/`RHT`), `speed_unit` (`kmh`/`mph`), `toll_system` (`{schemes[], summary, payment_guidance}`), `restricted_zones` (`{has_zones, summary}`), `parking_rules_summary`, `official_portal_url`, `source_id`, `recheck_before_departure: true`, plus `ev_charging_guidance` whenever overseas EV driving applies.
4. **Layer 2 — Stable `practical_essentials`** (required when `"overseas"` in `travel_regions`):
   - Populate all 4 non-empty strings from [travel-prep-portals.md](travel-prep-portals.md) (`Bundled reference`): `payments`, `connectivity`, `power_and_plugs`, `emergency_and_local_rules`.

---

## 6. Step 8–9: Overseas Validation Closure & 6-Item Final Answer

### Overseas Mandatory Risk Mirrors (Blocking `errors` if Missing)

| Trigger Condition | Required `risks[].code` |
| :--- | :--- |
| Mandatory vignette jurisdiction (`CH`/`AT`/`CZ`/`SI`/`HU`/`SK`/`BG`/`RO`) or `vignette` scheme without bound `toll_pass` | `vignette_required` (`high`) |
| `restricted_zones.has_zones == true` or `congestion_charge` / `mixed` toll scheme (e.g. Italy ZTL, London ULEZ, France Crit'Air) | `restricted_driving_zone` (`high`) |
| Origin/license traffic side differs from destination (`RHT ↔ LHT`, e.g. `CN → HK/MO/GB/AU/NZ/SG/MY/TH`) | `traffic_side_switch` (`high`) |
| Any applicable `rental_car` leg with `border_crossing.type != "none"` (explicitly including `schengen_internal`) | `cross_border_rental_authorization` (`high`) |
| Third-country self-transfer or cross-airport transfer | `transit_visa_required` (`high`) |
| Cross-border/overseas trip omitting `passport_jurisdictions` | `passport_jurisdiction_assumed` (`medium`) |
| Overseas driving omitting `driver_license_jurisdictions` (non-redline) | `driver_license_jurisdiction_assumed` (`medium`) |
| Keyless overseas hotel omitting `poi_source_id` | `overseas_poi_unverified` (`medium`) |
| Non-pricing map provider on tolled route (`missing_estimate` / `pass_covered`) | `toll_estimate_unverified` (`medium`) |
| Overseas EV corridor lacking verified charging POI | `ev_charging_poi_unavailable` (`high`) |

### Overseas Warning Closure

- **Category A — Self-Healable (re-plan ≤ 2 rounds)**:
  - `traffic_side_day1_reminder_missing`: add an explicit `靠左/右舵` (or `靠右/左舵`) adaptation reminder to `notes[]` or `driving.summary` on the first switched driving day.
  - `parking_not_verified`: confirm hotel parking/restricted-zone guidance in `daily_plans[].notes` / `hotels[].parking_note` or set explicit parking budget / free-parking disclosure.
  - `missing_attribution`: add the exact legal attribution required by `scripts/provider_registry.py` to `sources[].attribution`.
- **Category B — Objective Constraint / Degradation (verify in `risks[]`, PDF Risk Appendix & final answer)**:
  - `overseas_poi_unverified`, `toll_estimate_unverified`, `passport_jurisdiction_assumed`, `driver_license_jurisdiction_assumed`, `ev_charging_poi_degraded`, `energy_poi_degraded`, `unverified_fare_rules`.

### Overseas 6-Item Final Response Additions

When delivering the 6-item final answer defined in [workflow.md](workflow.md), ensure:
- **Item 2 (Recommendation & Cost)**: state **Settlement Currency** total (and range if `estimated`) plus every **Blocked Contender** (e.g. schedule-only overseas rail missing fares).
- **Item 3 (Key Assumptions & FX Basis)**: explicitly state the **FX Snapshot** `rate_date`, provider (`frankfurter` / `open_er_api`), and reference-mid disclaimer (non-bank settlement rate).
- **Item 4 (Warnings & Degradation)**: disclose keyless overseas degradations (`overseas_poi_unverified`, `toll_estimate_unverified`, `ev_charging_poi_degraded`, assumed passport/license).
- **Item 5 (Pre-Departure Official & Carrier Recheck)**: explicitly remind the traveler to recheck **Entry Advisories** (visa/permit/e-arrival/transit) and **Driving Advisories** (IDP/translation/vignette/ZTL/cross-border rental authorization) against official portals and carrier **Timatic** rules before booking and before departure.
- **Item 6 (Source Entries & Attributions)**: note mandatory legal attributions (`Open-Meteo CC BY 4.0`, `ExchangeRate-API`, `Transitous / MOTIS`, `TomTom` / `Geoapify` / `ORS` / `OpenChargeMap` / `Google` / `HERE` as used).
