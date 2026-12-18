---
name: travel-master
description: Create complete source-indexed PDF travel plans for Mainland China, Hong Kong/Macao/Taiwan, and overseas cross-border trips when a user provides origin, destination(s), travel dates, and traveler count, or asks for multi-option transport comparison (flights, HSR, overseas rail, self-drive, rentals, air-rail mix), multi-currency FX costing, cross-timezone / date-line itineraries, EV/fuel cumulative energy stops, official entry & driving Travel Prep, Trip.com offline snapshot capture, or a reusable bilingual travel PDF report. Uses Amap MCP, 12306 MCP, keyless FlyAI/Kiwi/Open-Meteo/FX/Transitous, optional overseas BYOK maps, deterministic cost/energy/driving/validation scripts, and the bundled PDF v2 template.
---

# Travel Master

## Zero-Fabrication Redlines

- Never invent live fares, flight taxes, checked-baggage fees, train schedules, tolls, route distances, FX rates, weather, hotel rates, entry clearance, or POI facts; missing facts stay explicitly unavailable or trigger `incomplete`.
- Back every factual claim with a timestamped **Source Entry** from an approved `scripts/provider_registry.py` provider (preserving legal attributions such as Open-Meteo `CC BY 4.0`, ExchangeRate-API, Transitous, Geoapify/ORS/OCM/TomTom/HERE/Google); never cite blacklisted/sunset providers, never bypass Trip.com anti-bot/captcha gates, and never assert unconditional "visa-free entry" without official portal verification + carrier recheck.
- Never compute final totals or FX conversions manually, compare bare airfare against all-in options, recommend an `incomplete` **Transport Option**, hide a **Blocked Contender**, or recommend illegal overseas self-drive (always prescreen `(driver_license_jurisdiction, destination_jurisdiction)` via `scripts/driving_rules_registry.py`).

## Progressive Intake

- **4 Mandatory Fields** (ask only if missing): `origin`, destination(s) (supports multi-city `destinations[]` and open-jaw `return_to`), `start_date`/`end_date`, `travelers`. Auto-derive `rooms = max(1, (travelers + 1) // 2)` and confirm inline.
- **Max 1 Bundled Conditional Follow-Up**:
  - Ask owned vehicle specs ONLY when `self_drive` is a candidate (never block destination rentals on unknown model—infer `vehicle_class` and apply ADR-0005 physical presets with `rental_vehicle_assumed`).
  - Ask `traveler_documents` (`passport_jurisdictions[]`, plus `driver_license_jurisdictions[]` only if overseas driving/rental is considered) and confirm **Settlement Currency** ONLY when `Overseas` or a **Border Crossing** applies (never ask pure `Mainland China` users).
- **Defaults**: `Preference Profile` defaults to `budget_first` if `budget_tier == "economy"` else `balanced`; `needs_checked_baggage` defaults to `true` when `days >= 3` or `overseas` in `travel_regions`, else `false`; `currency` defaults to `"CNY"`.

## 9-Step Main Workflow

1. **Progressive Intake**: collect the 4 mandatory fields plus at most 1 bundled conditional follow-up.
2. **Normalize Request**: run `python3 scripts/normalize_trip_request.py <req.json> --schema v2 --inspect-meta -o trip_skeleton.json` before touching MCP config.
3. **Tiered Bootstrap & Static Check**: run `python3 scripts/bootstrap.py --trip-request trip_skeleton.json --json` and `python3 scripts/check_mcp_servers.py --trip-request trip_skeleton.json --json` (pure domestic ground uses only `amap-maps` + `12306`; domestic flights derive `mainland_flights`; overseas/cross-border derive `overseas` / `all`; pass `--probe` only when explicit connectivity checks are needed).
4. **Select Candidate Options & Prescreen Driving Redlines**: choose applicable templates dynamically; when overseas driving/rental is a candidate, run `python3 scripts/driving_rules_registry.py --license ... --destination ... --json` first and mark redline-blocked options `not_applicable` with statutory reason in `risks[]`.
5. **Gather Region-Scoped Facts & Normalize**: query Mainland (`amap`, `12306`, `flyai`/`variflight`), Overseas (`kiwi-flights`/`serpapi`, `scripts/fx_rates.py`, `scripts/overseas_transit.py`, `scripts/overseas_maps.py`), shared `scripts/open_meteo_weather.py`, and optional user-saved `scripts/tripcom_scraper.py` snapshots; normalize via `scripts/normalize_mcp_results.py`. Never use `amap` overseas/HMT, `12306` on pure-overseas rail, or `google_maps` for `KR` driving/walking.
6. **Deterministic Cost & Energy Engines**: run `python3 scripts/cost_compare.py <bundle.json> --merge -o <bundle.json>` and `python3 scripts/refuel_charge_planner.py <bundle.json> --merge -o <bundle.json>`.
7. **Assemble Daily Plans & Conditional Travel Prep**: bind `daily_plans[]` to `daily_plan_option_id` (local IANA timezone, IDL `date_line_crossing` when backed by primary ticket, weather, typed `lodging`, explicit buffers, verified/degraded POIs); when `Overseas` or **Border Crossing** applies, assemble two-layer `travel_prep` using `references/travel-prep-portals.md` and `scripts/driving_rules_registry.py`.
8. **Validate & Close Warnings**: run `python3 scripts/validate_trip_bundle.py <bundle.json> --json`; fix all blocking `errors` (`valid: true` required), re-plan self-healable `warnings` (≤ 2 rounds), and confirm objective degradation warnings are mirrored in `risks[]`.
9. **Render & Deliver**: run `python3 scripts/render_pdf.py <bundle.json> <output.pdf>` (bundled `templates/` only) and return the 6-item final answer (including official + carrier recheck and **FX Snapshot** date when cross-border).

## Context Pointers (`references/`)

| Reference | When to Read |
| :--- | :--- |
| [references/workflow.md](references/workflow.md) | Always on planning: full 9-step orchestration, candidate matrix, `errors`/`warnings` loop, 6-item final answer. |
| [references/overseas-workflow.md](references/overseas-workflow.md) | **Only when `Overseas` or Border Crossing applies**: overseas intake, driving prescreen, FX/transit/maps scripts, `KR` bypass, IDL timezones, POI/toll/EV degradation, overseas warning closure. |
| [references/travel-prep-portals.md](references/travel-prep-portals.md) | **Only when assembling `Travel Prep`**: official entry/e-arrival portals (China anchors + 15 jurisdiction groups), `Bundled reference` practical baselines, long-tail fallback, pointer to `driving_rules_registry.py`. |
| [references/input-schema.md](references/input-schema.md) | Building or normalizing `trip_bundle.v2` requests, `Place`, `Daily Plan`, `Travel Prep`, and v1 compatibility. |
| [references/cost-model.md](references/cost-model.md) | `cost_comparison.v2` 4-state 13-component costing, zero-spread FX rounding, flight tax/baggage gates, 4 **Preference Profiles**, **Blocked Contender**. |
| [references/mcp-data-contracts.md](references/mcp-data-contracts.md) | Fact pools, `PROVIDER_REGISTRY`, M1+M2 script CLI contracts (`open_meteo_weather.py`, `fx_rates.py`, `overseas_transit.py`, `overseas_maps.py`, `driving_rules_registry.py`), `energy_plan.v2`, validator codes. |
| [references/mcp-setup.md](references/mcp-setup.md) | Whenever `check_mcp_servers.py` reports `missing`/`unready`/`action_required`, activating `overseas`/`all` profiles, running `--probe`, or configuring BYOK env vars. |
| [references/pdf-output-spec.md](references/pdf-output-spec.md) | PDF v2 hybrid layout, Page 2b multi-currency ledger, Page 4.5 Travel Prep checklist & split, domestic 5-section fold, Chrome/`simple` 1:1 parity. |
| [references/tripcom-scraper-plan-grill.md](references/tripcom-scraper-plan-grill.md) | Before any Trip.com snapshot parsing or live-capture approval (`blocked_page_detected` stop rule). |
| [references/tripcom_scraper_schema.md](references/tripcom_scraper_schema.md) | Parsing v2 Trip.com hotel/flight snapshots (`taxes_included`, `checked_baggage`, `refund_change_policy`). |
| [references/evaluation-rubric.md](references/evaluation-rubric.md) | Pre-delivery quality check: 3-tier Must Pass, full Red Flags, Criticism Agent 3-state verdict, Forward Test Prompts 1–7. |

## Delivery Quality Gates

1. `python3 scripts/validate_trip_bundle.py <bundle.json> --json` exits `0` (`valid: true`, zero `errors`; `warnings` resolved or degraded with `risks[]` disclosure).
2. `python3 scripts/render_pdf.py <bundle.json> <output.pdf>` renders cleanly via `templates/travel_plan.html.j2` and `templates/travel_plan.css`.
3. Output PDF exists, begins with `%PDF`, and has continuous `第 X / Y 页` pagination with zero missing sections and Chrome/`simple` 1:1 parity.
4. Every factual claim (routes, fares, taxes/baggage, FX, hotels, weather, energy prices, POIs, and official entry/driving advisories) cites a timestamped **Source Entry** with mandatory provider attributions.
