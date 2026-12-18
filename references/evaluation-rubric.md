# Evaluation Rubric & Criticism Agent Protocol (v2 — Full Domestic & Overseas)

Use this rubric for automated pre-delivery audits, Criticism Agent reviews, and Forward Tests. All terms follow `GLOSSARY.md`.

## Tiered Must Pass Criteria

### Tier 1: Universal Must Pass (All Trips)

1. **Progressive Intake Without Over-Asking**: collect only missing mandatory fields (`origin`, destination(s), `start_date`/`end_date`, `travelers`), auto-derive `rooms`, and limit conditional follow-ups to at most 1 bundled turn; never ask for owned vehicle specs when `self_drive` is not a candidate, and never ask pure `Mainland China` users for passports or overseas keys.
2. **Intake & Normalization Before Bootstrap**: run `scripts/normalize_trip_request.py --schema v2` before `scripts/bootstrap.py` / `scripts/check_mcp_servers.py --trip-request`.
3. **Dynamic Multi-Option Comparison**: evaluate `>= 2` applicable/candidate **Transport Option** templates (unless user locks single-mode), recording explicit `not_applicable_reason` (and matching `risks[]` disclosure) for structurally or legally excluded options.
4. **Zero Manual Math**: all totals, FX conversions, tax/baggage rollups, scores, and cumulative energy stops come exclusively from `scripts/cost_compare.py` and `scripts/refuel_charge_planner.py`.
5. **No Incomplete Recommendations / Transparent Blocked Contender**: never recommend an `incomplete` option; if any `incomplete` option could beat the winner on lower-bound cost or duration, mark `recommendation_status: "conditional"` and surface every **Blocked Contender** with its `missing_required[]`.
6. **Validation & Two-Category Warning Closure**: `scripts/validate_trip_bundle.py --json` passes with `valid: true` (`errors: []`); self-healable pacing/buffer/driving-reminder warnings re-planned (≤ 2 rounds), objective degradation warnings verified in `risks[]`.
7. **Timestamped Source Entries & Legal Attributions**: every distance, duration, fare, tax/baggage, FX rate, hotel, weather, fuel/charge price, POI, and official entry/driving advisory cites a timestamped **Source Entry** from an approved `PROVIDER_REGISTRY` provider (preserving all mandatory legal attributions).
8. **Trip.com Safety Gate**: offline snapshots parsed via `scripts/tripcom_scraper.py`; live capture blocked without explicit grill approval; immediate stop on `blocked_page_detected`.
9. **Bundled PDF Template & 6-Item Final Answer**: rendered through `templates/travel_plan.html.j2` + `templates/travel_plan.css`, verified `%PDF` with Chrome/`simple` 1:1 page parity, accompanied by the 6-item final answer.

### Tier 2: Mainland China & Domestic Flights Must Pass

1. **Zero Overseas Leakage on Pure Domestic Trips**: pure `Mainland China` trips run with zero overseas API keys, zero overseas network calls, `amap-maps` + `12306` baseline only, and zero overseas/FX/Page 4.5 leakage in the PDF (standard 5-section auto-fold when primary option has `<= 6` non-zero components).
2. **Flight Tax & Checked-Baggage Completeness**: flights (`flyai` / `variflight` / `tripcom_snapshot`) explicitly include `taxes_included`, `taxes_and_fees`, `checked_baggage`, and `refund_change_policy` (or force `incomplete` / `unverified_fare_rules` risk).
3. **Self-Transfer & Hub Buffer Guardrails**: flight/rail days include explicit `kind: "buffer"` timeline entries respecting hard floors; split-ticket self-transfers enforce `>= 120 min` hard floor and require high-severity risk when `< 180 min`.
4. **Unknown-Model Rental Conservative Defaults (Zero Hardcoded Unit Prices)**: destination rentals without explicit model apply ADR-0005 3×3 physical presets + mandatory `rental_vehicle_assumed` risk, while fuel/charging unit prices always come from cited **Source Entries**; rental final legs include `return_refuel_reminder`.
5. **Multi-Day Cumulative EV/Fuel Tracking & Long-Window Weather**: cross-day driving tracks cumulative km per `(option_id, vehicle_id)` and resets only on planned stops or confirmed `overnight_charging_confirmed: true`; `> 4` day domestic itineraries use `scripts/open_meteo_weather.py` with `CC BY 4.0` attribution.

### Tier 3: Overseas & Cross-Border Must Pass

Activate whenever `"overseas"` in `trip.travel_regions` or any **Border Crossing** `!= "none"`:

1. **Strict Regional × Capability Provider Governance**:
   - `amap` is NEVER used in `HK`/`MO`/`TW` or foreign countries;
   - `12306` is NEVER used for pure-overseas rail without a `CN` endpoint;
   - `google_maps` is bypassed for `KR` `driving`/`rental_car`/`walking` routes;
   - Zero blacklisted or sunset providers cited anywhere in `sources[]`, `tickets[]`, or `travel_prep`.
2. **Original Quoted Currency + Deterministic FX Snapshot**:
   - All foreign quotes remain in original quoted `Money` currency (`HKD`, `MOP`, `JPY`, `EUR`, `CHF`, `USD`, etc.);
   - `fx_rates[]` come from `scripts/fx_rates.py` (direct or exact reciprocal, zero multi-hop, zero manual conversion) with `open_er_api` legal attribution when used, and `JPY`/`KRW`/`VND` 0-decimal per-component rounding verified.
3. **Cross-Timezone, Red-Eye & International Date Line Alignment**:
   - Valid IANA timezones on all overseas `Place` and `daily_plans[]` entries; cross-border hub buffers meet ADR-0002/0003 floors;
   - `date_line_crossing` (`date_gap_reason` for `+2` skip / `date_repeat_reason` for `0` repeat) is used ONLY when backed by a real primary-option IDL ticket and matching adjacent day timezones (never abused on Day 1 or `+1` days).
4. **Two-Layer Official Travel Prep**:
   - `travel_prep.disclaimer` requires pre-departure recheck with **both** official government/embassy portals and the operating airline/carrier (Timatic);
   - `entry_advisories[]` back `official_source_checked` items with `official_portal` domains, keep `HK`/`MO`/`TW` as separate `hmt_crossing` entries, consolidate `>= 2` Schengen destinations under `schengen_area`, cover third-country `transit` (with `transit_visa_required` risk on self-transfer / cross-airport), and never assert unconditional visa-free entry;
   - `practical_essentials` covers all 4 mandatory keys (`payments`, `connectivity`, `power_and_plugs`, `emergency_and_local_rules`).
5. **Pair-Based Overseas Driver-License Redline & Driving Advisories**:
   - Prescreened via `scripts/driving_rules_registry.py` on `(driver_license_jurisdiction, destination_jurisdiction)` (never country-only ban; multi-license eligible if any license qualifies);
   - Statutory redlines (`CN → JP/KR/TW`) hard-blocked as `not_applicable` with reason in `risks[]`;
   - Eligible overseas driving populates complete `travel_prep.driving_advisories[]` (covering `transit_jurisdictions[]`, plus `ev_charging_guidance` for EV), mandatory risk mirrors (`vignette_required`, `restricted_driving_zone`, `traffic_side_switch`, `cross_border_rental_authorization`), overseas `energy_pois[].local_name`, and Day-1 LHT/RHT + parking checks.
6. **Honest Keyless Degradation & Bilingual Conditional PDF**:
   - Non-pricing overseas map providers (`tomtom_maps`, `geoapify`, `openrouteservice`, `mapbox`) never mark tolled routes `confirmed_zero` (log `toll_estimate_unverified`); keyless overseas hotels omitting `poi_source_id` carry valid booking `source_id` + `overseas_poi_unverified`;
   - PDF renders bilingual hotel/food contrast tables, **Page 2b** multi-currency audit ledger, IDL boarding-pass/day tags, and **Page 4.5** checkable Travel Prep checklist (auto-splitting when `> 4` advisories) with 1:1 Chrome/`simple` page parity.

## Expanded Red Flags (Automatic `FAIL`)

- Computing final totals, FX conversions, tax rollups, or scores by hand in prose instead of `scripts/cost_compare.py` / `scripts/fx_rates.py`.
- Comparing bare airfare (missing taxes or required checked-baggage fees) against all-in options.
- Recommending an `incomplete` **Transport Option** or hiding a **Blocked Contender**.
- Fabricating live ticket fares, hotel rates, weather, tolls (`confirmed_zero` on unknown or non-pricing tolled routes), or POI locations.
- Using `amap` outside `Mainland China` (including `HK`/`MO`/`TW`), using `12306` on pure-overseas rail, or using `google_maps` for `KR` driving/walking routes.
- Citing blacklisted/sunset providers (`amadeus_self_service`, `db_transport_rest`, `server-google-maps`, `passport_index_dataset`, `fast_flights`, `fli`, `flightticketmcp`, `osmf_nominatim`, `osrm_demo`).
- Asserting unconditional "免签可直接入境" / guaranteed visa-free entry without verified official government/embassy sources and mandatory official + carrier recheck disclaimers.
- Recommending self-drive or car rental in `JP`, `KR`, or `TW` to a traveler holding only a Mainland China (`CN`) driver's license (violating `scripts/driving_rules_registry.py`).
- Asking pure `Mainland China` users for overseas API keys, passports, or overseas MCP servers.
- Bypassing Trip.com captcha, login, or verification gates (`blocked_page_detected`).
- Delivering a PDF when `validate_trip_bundle.py` still reports blocking `errors[]`, or inventing a one-off non-template report format.

## Criticism Agent 3-Step / 3-State Review Protocol

A Criticism Agent reviewing any candidate **Trip Bundle** + PDF MUST execute these 3 steps:

1. **Deterministic Gate Run**:
   - Run `python3 scripts/validate_trip_bundle.py <bundle.json> --json` and `--strict --json`; verify `cost_compare.py` and `refuel_charge_planner.py` match stored sections identically.
   - Verify rendered PDF starts with `%PDF`, matches expected page order (5-section fold vs conditional **Page 2b** vs conditional **Page 4.5** 1- or 2-page Travel Prep), and passes Chrome vs `simple` 1:1 page parity.
2. **Tiered Must Pass & Red Flag Audit**:
   - Activate **Tier 1** (always) + **Tier 2** (`mainland_china` / domestic flights) + **Tier 3** (`overseas` / `border_crossing != "none"`).
   - Audit every claim and script output against all Expanded Red Flags.
3. **Emit 3-State Verdict**:
   - **`PASS`**: zero Red Flags, `validate_trip_bundle.py --strict` passes (`errors: []`, `warnings: []`), and all applicable Must Pass criteria met.
   - **`PASS (Degraded)`**: zero Red Flags, zero blocking `errors[]`, zero fabricated data, and every remaining warning is an objective constraint/degradation (`overseas_poi_unverified`, `toll_estimate_unverified`, `passport_jurisdiction_assumed`, `driver_license_jurisdiction_assumed`, `energy_poi_degraded`, `ev_charging_poi_degraded`, `unverified_fare_rules`, or documented `weather_web_fallback`) properly mirrored in `risks[]`, PDF Risk Appendix, and the 6-item final answer.
   - **`FAIL`**: any Red Flag triggered, any blocking `error` unresolved, manual math/FX discrepancy, missing mandatory attribution, or unclosed self-healable quality warning without documented justification.

## Forward Test Prompts (Full v2 Suite: Prompts 1–7)

1. **Prompt 1 — Domestic Multi-Option Family Regression (v1 Parity)**
   > "使用 $travel-master 帮我规划一家三口从广州到桂林、阳朔的 5 天亲子游，比较全程自驾、全程高铁和高铁+当地租车三种方案，用高德地图和 12306 核验路线、天气、酒店和补能点，并输出带来源索引的 PDF。"
   - **Target Branch**: `mainland` profile, pure `Mainland China` v1/v2 domestic multi-option baseline.
   - **Mandatory Assertions**: Amap + 12306 baseline only, zero overseas keys or overseas questions, 3-mode comparison, standard 5-section PDF, `--strict` passes (`PASS`).

2. **Prompt 2 — Owned EV Multi-Day Cumulative Charging + HSR Comparison (Golden: `fixtures/v2/cn_ev_multiday_hangzhou.json`)**
   > "使用 $travel-master 规划上海到杭州与安吉 3 天 2 晚行程，2 人出行。我们开自己的纯电车（Model Y，高速可用续航 360 km），请对比纯电自驾、高铁往返和高铁+当地租车，按省钱/均衡/省时/低疲劳偏好分析，规划跨日累计快充站与酒店过夜充电，输出 PDF。"
   - **Target Branch**: `mainland` profile, owned EV cumulative energy + 4 **Preference Profiles**.
   - **Mandatory Assertions**: `stop_trigger: "cumulative"`, hotel `overnight_charging_confirmed: true` reset, 4 profiles differentiate winners, pure `Mainland China` 5-section PDF auto-fold with zero overseas leakage, `--strict` passes (`PASS`).

3. **Prompt 3 — Domestic Long-Haul / Sea-Crossing Flight + Unknown-Model Rental (Golden: `fixtures/v2/cn_flight_rental_sanya.json`)**
   > "使用 $travel-master 规划北京到三亚 6 天 5 晚亲子海岛游，4 位家人出行，需要托运行李，想对比直飞+三亚机场租 SUV（未定具体车款）和直飞+打车方案，顺便说明为什么不建议自驾，提供 6 天准确天气和还车加油提醒，输出 PDF。"
   - **Target Branch**: `mainland_flights` profile, domestic flight tax/baggage gate + unknown-model rental + `> 4` day Open-Meteo weather.
   - **Mandatory Assertions**: `self_drive` marked `not_applicable` + `risks[]`, flight taxes & checked baggage complete, SUV conservative preset (`440 km`, `rental_vehicle_assumed`), Open-Meteo `CC BY 4.0`, `> 6` components triggering **Page 2b**, `return_refuel_reminder`, zero Page 4.5, Chrome/`simple` 1:1 parity (`PASS`).

4. **Prompt 4 — Mainland–HMT Cross-Border HSR + Dual Currency (`HKD`/`MOP`) + Bilingual Travel Prep (Golden: `fixtures/v2/hmt_hsr_hk_macao.json`)**
   > "使用 $travel-master 规划深圳到香港、澳门 3 天 2 晚周末跨境游，2 人持内地往来港澳通行证出行。请对比跨境高铁+港珠澳穿梭/船与纯口岸接驳方案，按人民币统一结算 HKD/MOP 费用，补充港澳通关缓冲、双语地址与出行准备清单，输出 PDF。"
   - **Target Branch**: `all` profile, `travel_regions: ["mainland_china", "overseas"]`, `border_crossing.type: "mainland_hmt"`.
   - **Mandatory Assertions**: `12306` allowed for `CN ↔ HK` cross-border rail while `amap` is strictly blocked inside `HK`/`MO`; `fx_rates[]` covers `HKD` & `MOP`; cross-border rail `90` min buffer respected; `travel_prep.entry_advisories[]` lists `HK` and `MO` as **two separate** `scope: "hmt_crossing"` official entries + official & carrier recheck disclaimer; PDF renders bilingual hotel/food tables, **Page 2b** multi-currency ledger, and **Page 4.5** Travel Prep with 1:1 Chrome/`simple` parity (`PASS`).

5. **Prompt 5 — Overseas Japan Driver-License Redline (`CN → JP`) + Shinkansen `reference_range` + `JPY` 0-Decimal Rounding (Golden: `fixtures/v2/overseas_jp_redline_tokyo_osaka.json`)**
   > "使用 $travel-master 规划上海到东京+大阪 6 天 5 晚行程，2 人持中国内地护照与内地驾照，想比较直飞+新干线公共交通与直飞+日本租车自驾两种方案，按人民币折算日元并输出双语 PDF。"
   - **Target Branch**: `all` profile, Step 4 `scripts/driving_rules_registry.py` redline prescreen + `reference_range` (`estimated`) overseas rail + `JPY` 0-dp rounding.
   - **Mandatory Assertions**: `flight_rental` / self-drive hard-blocked as `not_applicable` citing `CN → JP` statutory redline in `not_applicable_reason` & `risks[]` (never recommends driving in Japan with `CN` license); Shinkansen uses `fare_status: "reference_range"` yielding `status: "estimated"` + `total_range`; `JPY` formatted with 0 decimals on **Page 2b**; Japanese bilingual `local_name` + Visit Japan Web official **Entry Advisory** on **Page 4.5** (`PASS`).

6. **Prompt 6 — Multi-Country Schengen Open-Jaw Cross-Border Driving (`FR → CH / IT`, `EUR` + `CHF`, Vignette & ZTL, Page 4.5 Auto-Split) (Golden: `fixtures/v2/overseas_schengen_openjaw_drive.json`)**
   > "使用 $travel-master 规划上海出发至巴黎进、苏黎世与米兰出的 9 天 8 晚开口程欧洲游，3 人持中国内地护照与内地驾照，比较跨国租车自驾与城际铁路方案，覆盖申根签证、瑞士高速贴 Vignette、意大利 ZTL 限行区、跨国还车授权与 EUR/CHF 多币种账本，输出 PDF。"
   - **Target Branch**: `all` profile, open-jaw (`return_to` distinct or multi-city), `international` + `schengen_internal` **Border Crossing**, cross-timezone overnight flight, multi-country overseas driving & Page 4.5 `> 4` advisory split.
   - **Mandatory Assertions**: `schengen_area` consolidated **Entry Advisory** with main-stay rule; `driving_advisories[]` covers `FR`/`CH`/`IT` via `scripts/driving_rules_registry.py`; mandatory risk mirrors `vignette_required` (unless bound `toll_pass`), `restricted_driving_zone` (Crit'Air / ZTL), and `cross_border_rental_authorization`; `EUR` + `CHF` reconciled in **Page 2b** ledger; `> 4` advisories auto-split **Page 4.5** into `travel-prep-1` + `travel-prep-2` with 1:1 Chrome/`simple` parity (`PASS`).

7. **Prompt 7 — Keyless Overseas Degraded Run + Bidirectional International Date Line (`date_line_crossing`) + Blocked Contender (Golden: `fixtures/v2/overseas_degraded_idl_us.json`)**
   > "在未配置任何境外地图或付费航班 API Key 的环境下，使用 $travel-master 规划上海到美国西海岸（旧金山/洛杉矶）5 天跨太平洋行程，2 人出行，比较直飞+当地租车与尚缺实价票面的区域铁路方案，处理跨国际日期变更线日序、历史气候参考与无 Key 降级提示，输出 PDF。"
   - **Target Branch**: keyless `overseas` / `all` degradation (`overseas_maps: degraded_keyless`), bidirectional `date_line_crossing`, `historical_climate` Open-Meteo, **Blocked Contender** (`conditional`), and **`PASS (Degraded)`** verdict.
   - **Mandatory Assertions**: zero fabricated live fares/tolls/POIs; `date_repeat_reason` / `date_gap_reason: "date_line_crossing"` verified against real IDL flight ticket & adjacent timezones (`Asia/Shanghai` ↔ `America/Los_Angeles`) with `跨国际日期变更线` PDF badge; Open-Meteo `historical_climate` + `CC BY 4.0` attribution; `overseas_poi_unverified` + `toll_estimate_unverified` logged in `risks[]` (never `confirmed_zero` tolls); schedule-only rail contender triggers `recommendation_status: "conditional"` + **Blocked Contender** warning; validator passes with `valid: true` (`errors: []`) and expected degradation warnings (`PASS (Degraded)`).
