---
name: travel-master
description: Create complete source-indexed PDF travel plans when a user provides origin, destination(s), travel dates, and traveler count, or asks for itinerary planning, domestic flights, multi-option transport comparison (self-drive, HSR, HSR+rental, flight+transit, flight+rental, air-rail mix), EV/fuel cumulative energy stops, hotel planning, Trip.com offline snapshot capture, or a reusable travel PDF report. Uses Amap MCP, 12306 MCP, keyless FlyAI/Open-Meteo, deterministic cost/energy/validation scripts, and the bundled PDF v2 template.
---

# Travel Master

## Zero-Fabrication Redlines

- Never invent live fares, flight taxes, checked-baggage fees, train schedules, tolls, route distances, weather, hotel rates, or POI facts; missing data must stay explicitly unavailable or trigger `incomplete`.
- Back every factual claim with a timestamped **Source Entry** from an approved provider in `scripts/provider_registry.py` (with legal attribution when required, e.g. Open-Meteo `CC BY 4.0`); never cite blacklisted/sunset providers or bypass Trip.com anti-bot/captcha gates.
- Never compute final totals manually, compare bare airfare against all-in options, recommend an `incomplete` **Transport Option**, or hide a **Blocked Contender**.

## Progressive Intake

- **4 Mandatory Fields** (ask only if missing): `origin`, destination(s) (supports multi-city `destinations[]` and open-jaw `return_to`), `start_date`/`end_date`, `travelers`. Auto-derive `rooms = max(1, (travelers + 1) // 2)` and confirm inline.
- **Max 1 Bundled Conditional Follow-Up**: ask owned vehicle specs ONLY when `self_drive` is a candidate **Transport Option** (never block destination rentals on unknown model—infer `vehicle_class` and apply conservative physical defaults with `rental_vehicle_assumed` risk).
- **Defaults**: `Preference Profile` defaults to `budget_first` if `budget_tier == "economy"` else `balanced`; `needs_checked_baggage` defaults to `true` when `days >= 3`, else `false`.

## 9-Step Main Workflow

1. **Progressive Intake**: collect the 4 mandatory fields plus at most 1 bundled conditional follow-up.
2. **Normalize Request**: run `python3 scripts/normalize_trip_request.py <req.json> --schema v2 --inspect-meta -o trip_skeleton.json` to build a clean `trip_bundle.v2` skeleton before touching MCP config.
3. **Tiered Bootstrap & Static Check**: run `python3 scripts/bootstrap.py --trip-request trip_skeleton.json --json` and `python3 scripts/check_mcp_servers.py --trip-request trip_skeleton.json --json` (pass `--profile mainland_flights` or populate `preferences.compare_modes` with flight templates when domestic flights are in scope; pure ground trips require only `amap-maps` + `12306`).
4. **Select Candidate Transport Options**: choose applicable templates dynamically; mark infeasible options `not_applicable` with `not_applicable_reason` mirrored in `risks[]`.
5. **Gather & Normalize Facts**: query Amap MCP, 12306 MCP, keyless Fliggy FlyAI CLI (or optional BYOK VariFlight), `scripts/open_meteo_weather.py` (`> 4` days or fallback), and optional user-saved `scripts/tripcom_scraper.py` snapshots; normalize via `scripts/normalize_mcp_results.py`.
6. **Deterministic Cost & Energy Engines**: run `python3 scripts/cost_compare.py <bundle.json> --merge -o <bundle.json>` and `python3 scripts/refuel_charge_planner.py <bundle.json> --merge -o <bundle.json>`.
7. **Assemble Daily Plans**: bind `daily_plans[]` to `daily_plan_option_id` (one primary **Transport Option**) with local timezone, exact/climate weather, typed `lodging`, explicit hub/rental `buffer` items, verified food POIs, and notes.
8. **Validate & Close Warnings**: run `python3 scripts/validate_trip_bundle.py <bundle.json> --json`; fix all blocking `errors` (`valid: true` required), re-plan self-healable quality `warnings` (≤ 2 rounds), and confirm objective degradation warnings are logged in `risks[]`.
9. **Render & Deliver**: run `python3 scripts/render_pdf.py <bundle.json> <output.pdf>` (bundled `templates/` only) and return the 6-item final answer defined in `references/workflow.md`.

## Context Pointers (`references/`)

| Reference | When to Read |
| :--- | :--- |
| [references/workflow.md](references/workflow.md) | Always on planning: full 9-step orchestration, domestic candidate matrix, `errors`/`warnings` loop, 6-item final answer. |
| [references/input-schema.md](references/input-schema.md) | Building or normalizing `trip_bundle.v2` requests, `Place`, `Daily Plan`, and v1 compatibility. |
| [references/cost-model.md](references/cost-model.md) | `cost_comparison.v2` 4-state 13-component costing, flight tax/baggage gates, 4 **Preference Profiles**, **Blocked Contender**. |
| [references/mcp-data-contracts.md](references/mcp-data-contracts.md) | Fact pools, `PROVIDER_REGISTRY` allowlist/blacklist/attributions, `open_meteo_weather.py`, `energy_plan.v2`, validator codes. |
| [references/mcp-setup.md](references/mcp-setup.md) | Whenever `check_mcp_servers.py` reports `missing`/`unready`/`action_required` or configuring `mainland`/`mainland_flights`. |
| [references/pdf-output-spec.md](references/pdf-output-spec.md) | PDF v2 hybrid layout, pre-pagination thresholds, Page 2b trigger, domestic 5-section fold, Chrome/`simple` parity. |
| [references/tripcom-scraper-plan-grill.md](references/tripcom-scraper-plan-grill.md) | Before any Trip.com snapshot parsing or live-capture approval (`blocked_page_detected` stop rule). |
| [references/tripcom_scraper_schema.md](references/tripcom_scraper_schema.md) | Parsing v2 Trip.com hotel/flight snapshots (`taxes_included`, `checked_baggage`, `refund_change_policy`). |
| [references/evaluation-rubric.md](references/evaluation-rubric.md) | Pre-delivery quality check, Criticism Agent 3-state verdict, and Forward Test Prompts 1–3. |

## Delivery Quality Gates

1. `python3 scripts/validate_trip_bundle.py <bundle.json> --json` exits `0` (`valid: true`, zero `errors`; `warnings` resolved or degraded with `risks[]` disclosure).
2. `python3 scripts/render_pdf.py <bundle.json> <output.pdf>` renders cleanly via `templates/travel_plan.html.j2` and `templates/travel_plan.css`.
3. Output PDF exists, begins with `%PDF`, and has continuous `第 X / Y 页` pagination with no missing sections.
4. Every distance, duration, fare, tax/baggage, hotel, weather, fuel/charge price, and POI claim cites a timestamped **Source Entry** (including mandatory provider attributions).
