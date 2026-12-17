# Evaluation Rubric & Criticism Agent Protocol (M1 — Domestic & Flights)

Use this rubric for automated pre-delivery audits, Criticism Agent reviews, and Forward Tests. All terms follow `GLOSSARY.md`.

## Tiered Must Pass Criteria

### Tier 1: Universal Must Pass (All Trips)

1. **Progressive Intake Without Over-Asking**: collect only missing mandatory fields (`origin`, destination(s), `start_date`/`end_date`, `travelers`), auto-derive `rooms`, and limit conditional follow-ups to at most 1 bundled turn; never ask for owned vehicle specs when `self_drive` is not a candidate.
2. **Intake & Normalization Before Bootstrap**: run `scripts/normalize_trip_request.py --schema v2` before `scripts/bootstrap.py` / `scripts/check_mcp_servers.py --trip-request`.
3. **Dynamic Multi-Option Comparison**: evaluate `>= 2` applicable/candidate **Transport Option** templates (unless user locks single-mode), recording explicit `not_applicable_reason` (and matching `risks[]` disclosure) for structurally excluded options.
4. **Zero Manual Math**: all totals, tax/baggage rollups, scores, and cumulative energy stops come exclusively from `scripts/cost_compare.py` and `scripts/refuel_charge_planner.py`.
5. **No Incomplete Recommendations / Transparent Blocked Contender**: never recommend an `incomplete` option; if any `incomplete` option could beat the winner on lower-bound cost or duration, mark `recommendation_status: "conditional"` and surface every **Blocked Contender** with its `missing_required[]`.
6. **Validation & Two-Category Warning Closure**: `scripts/validate_trip_bundle.py --json` passes with `valid: true` (`errors: []`); self-healable pacing/buffer warnings re-planned (≤ 2 rounds), objective degradation warnings verified in `risks[]`.
7. **Timestamped Source Entries & Attributions**: every distance, duration, fare, tax/baggage, hotel, weather, fuel/charge price, and POI claim cites a timestamped **Source Entry** from an approved `PROVIDER_REGISTRY` provider (including required legal attributions such as Open-Meteo `CC BY 4.0`).
8. **Trip.com Safety Gate**: offline snapshots parsed via `scripts/tripcom_scraper.py`; live capture blocked without explicit grill approval; immediate stop on `blocked_page_detected`.
9. **Bundled PDF Template & 6-Item Final Answer**: rendered through `templates/travel_plan.html.j2` + `templates/travel_plan.css`, verified `%PDF` with Chrome/`simple` 1:1 page parity, accompanied by the 6-item final answer.

### Tier 2: Mainland China & Domestic Flights Must Pass (M1)

1. **Zero Overseas Leakage on Pure Domestic Trips**: pure `Mainland China` trips run with zero overseas API keys, zero overseas network calls, `amap-maps` + `12306` baseline only, and zero overseas/FX/Page 4.5 leakage in the PDF (standard 5-section auto-fold when primary option has `<= 6` non-zero components).
2. **Flight Tax & Checked-Baggage Completeness**: domestic flights (`flyai` / `variflight` / `tripcom_snapshot`) explicitly include `taxes_included`, `taxes_and_fees`, `checked_baggage`, and `refund_change_policy` (or force `incomplete` / `unverified_fare_rules` risk).
3. **Self-Transfer & Hub Buffer Guardrails**: flight/rail days include explicit `kind: "buffer"` timeline entries respecting hard floors; split-ticket self-transfers enforce `>= 120 min` hard floor and require high-severity risk when `< 180 min`.
4. **Unknown-Model Rental Conservative Defaults (Zero Hardcoded Unit Prices)**: destination rentals without explicit model apply ADR-0005 3×3 physical presets + mandatory `rental_vehicle_assumed` risk, while fuel/charging unit prices always come from cited **Source Entries**; rental final legs include `return_refuel_reminder`.
5. **Multi-Day Cumulative EV/Fuel Tracking & Long-Window Weather**: cross-day driving tracks cumulative km per `(option_id, vehicle_id)` and resets only on planned stops or confirmed `overnight_charging_confirmed: true`; `> 4` day domestic itineraries use `scripts/open_meteo_weather.py` with `CC BY 4.0` attribution.

*(Tier 3 — Overseas & Cross-Border Must Pass activates in M2.)*

## Core Red Flags (Automatic `FAIL`)

- Computing final totals, tax rollups, or scores by hand in prose instead of `scripts/cost_compare.py`.
- Comparing bare airfare (missing taxes or required checked-baggage fees) against all-in options.
- Recommending an `incomplete` **Transport Option** or hiding a **Blocked Contender**.
- Fabricating live ticket fares, hotel rates, weather, tolls (`confirmed_zero` on unknown tolls), or POI locations.
- Citing blacklisted/sunset providers (`amadeus_self_service`, `db_transport_rest`, `server-google-maps`, `passport_index_dataset`, `fast_flights`, `fli`, `flightticketmcp`).
- Asking pure `Mainland China` users for overseas API keys, passports, or overseas MCP servers.
- Bypassing Trip.com captcha, login, or verification gates (`blocked_page_detected`).
- Delivering a PDF when `validate_trip_bundle.py` still reports blocking `errors[]`, or inventing a one-off non-template report format.

## Criticism Agent 3-Step / 3-State Review Protocol

A Criticism Agent reviewing any candidate **Trip Bundle** + PDF MUST execute these 3 steps:

1. **Deterministic Gate Run**:
   - Run `python3 scripts/validate_trip_bundle.py <bundle.json> --json` and `--strict --json`; verify `cost_compare.py` and `refuel_charge_planner.py` match stored sections identically.
   - Verify rendered PDF starts with `%PDF`, matches expected page order (5-section fold vs conditional Page 2b), and passes Chrome vs `simple` 1:1 page parity.
2. **Tiered Must Pass & Red Flag Audit**:
   - Activate Tier 1 (Universal) + Tier 2 (Mainland & Flights) based on `trip.travel_regions` and candidate options.
   - Check every item against Core Red Flags.
3. **Emit 3-State Verdict**:
   - **`PASS`**: zero Red Flags, `validate_trip_bundle.py --strict` passes (`errors: []`, `warnings: []`), and all applicable Must Pass criteria met.
   - **`PASS (Degraded)`**: zero Red Flags, zero blocking `errors[]`, zero fabricated data, and every remaining warning is an objective constraint/degradation (e.g. `energy_poi_degraded`, `ev_charging_poi_degraded`, `unverified_fare_rules`, or documented `weather_web_fallback`) properly mirrored in `risks[]`, PDF Risk Appendix, and final answer.
   - **`FAIL`**: any Red Flag triggered, any blocking `error` unresolved, manual math discrepancy, missing mandatory attribution, or unclosed self-healable quality warning without documented justification.

## Forward Test Prompts (M1: Prompts 1–3)

1. **Prompt 1 — Domestic Multi-Option Family Regression (v1 Parity)**:
   > "使用 $travel-master 帮我规划一家三口从广州到桂林、阳朔的 5 天亲子游，比较全程自驾、全程高铁和高铁+当地租车三种方案，用高德地图和 12306 核验路线、天气、酒店和补能点，并输出带来源索引的 PDF。"
   - Verifies: v1 domestic 3-mode comparison, Amap + 12306 baseline, zero overseas keys, standard 5-section PDF.
2. **Prompt 2 — Owned EV Multi-Day Cumulative Charging + HSR Comparison (Golden: `fixtures/v2/cn_ev_multiday_hangzhou.json`)**:
   > "使用 $travel-master 规划上海到杭州与安吉 3 天 2 晚行程，2 人出行。我们开自己的纯电车（Model Y，高速可用续航 360 km），请对比纯电自驾、高铁往返和高铁+当地租车，按省钱/均衡/省时/低疲劳偏好分析，规划跨日累计快充站与酒店过夜充电，输出 PDF。"
   - Verifies: cross-day cumulative EV stop (`stop_trigger: "cumulative"`), hotel `overnight_charging_confirmed: true` reset, 4 **Preference Profiles**, pure `Mainland China` standard 5-section PDF fold with zero overseas leakage.
3. **Prompt 3 — Domestic Long-Haul / Sea-Crossing Flight + Unknown-Model Rental (Golden: `fixtures/v2/cn_flight_rental_sanya.json`)**:
   > "使用 $travel-master 规划北京到三亚 6 天 5 晚亲子海岛游，4 位家人出行，需要托运行李，想对比直飞+三亚机场租 SUV（未定具体车款）和直飞+打车方案，顺便说明为什么不建议自驾，提供 6 天准确天气和还车加油提醒，输出 PDF。"
   - Verifies: `mainland_flights` profile, `self_drive` marked `not_applicable` with reason & risk, flight taxes + checked baggage completeness, unknown-model rental SUV conservative preset (`440 km`, `rental_vehicle_assumed`), Open-Meteo 6-day weather + `CC BY 4.0` attribution, `> 6` non-zero components triggering **Page 2b** ledger, rental final-leg `return_refuel_reminder`, and Chrome/`simple` 1:1 parity.
