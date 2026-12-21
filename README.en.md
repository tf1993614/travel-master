<a id="english"></a>

<div align="center">

# Travel Master

**A full-spectrum AI-agent travel planning skill (v2) covering Mainland China, Hong Kong/Macao/Taiwan, and overseas cross-border trips—turning origin, destinations, dates, and traveler count into deterministic multi-option, multi-currency comparisons, compliance checks, and source-indexed bilingual PDF itineraries.**

<p>
  <a href="README.md"><img alt="中文" src="https://img.shields.io/badge/Language-中文-0f766e?style=for-the-badge"></a>
  <a href="README.en.md"><img alt="English" src="https://img.shields.io/badge/Language-English-334155?style=for-the-badge"></a>
</p>

![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![Codex Skill](https://img.shields.io/badge/Codex%20Skill-travel--master-0f766e)
![MCP](https://img.shields.io/badge/MCP-Amap%20%7C%2012306%20%7C%20FlyAI%20%7C%20Kiwi%20%7C%20TomTom-purple)
![PDF](https://img.shields.io/badge/Output-PDF%20v2-orange)
![Selftest](https://img.shields.io/badge/selftest-v2%20passing-brightgreen)
![License](https://img.shields.io/badge/license-not%20specified-lightgrey)

</div>

Travel Master is a stdlib-only Python 3.11+ Codex skill repository (optional `cryptography` is used solely by the legacy `amap_keyring.py` cache). It enforces strict **separation of concerns**: MCP servers, keyless public endpoints, and user-saved snapshots supply timestamped facts; deterministic Python scripts execute multi-currency costing, energy planning, driver-license compliance checks, and dual-layer validation; and the bundled hybrid PDF v2 template publishes consistent bilingual reports without hallucinated fares, FX rates, tolls, or visa claims.

> **Travel Master v2 (Domestic Enhancement + Full Overseas & Cross-Border Support)**: delivers `trip_bundle.v2`, domestic & international flight tax/baggage completeness gates, 16-currency zero-spread **FX Snapshots**, 4-state 13-component multidimensional costing, cross-day cumulative EV/fuel planning with unknown-model rental presets, a single-source overseas driving-rules registry (`CN → JP/KR/TW` redline gate), keyless Open-Meteo / Frankfurter v2 / Transitous / HK MTR / Swiss rail and card-free overseas maps scripts, activated `mainland` / `mainland_flights` / `overseas` / `all` MCP profiles with `--probe`, dual-layer `--strict` validation, and 1:1 Chrome/`simple` bilingual PDF v2 rendering (including conditional **Page 2b** multi-currency audit ledger and **Page 4.5** Travel Prep checklist)—while preserving 100% untouched v1 compatibility and zero-overseas-key domestic execution.

## Contents

- [Features](#features)
- [Quick Start](#quick-start)
- [Installation And Integration](#installation-and-integration)
- [Repository Structure](#repository-structure)
- [Star History](#star-history)
- [Security And Keys](#security-and-keys)
- [License](#license)
- [中文 README](README.md)

## Features

- **Dynamic Multi-Option 4-State Multi-Currency Costing (`cost_comparison.v2`)**:
  - Evaluates 7 **Transport Option** templates (`self_drive`, `hsr`, `hsr_rental`, `flight_transit`, `flight_rental`, `air_rail_mix`, `custom`) with explicit `not_applicable_reason` for structurally or legally excluded options (sea-crossing drives, `CN → JP/KR/TW` license redlines).
  - 13 canonical components with strict flight tax and checked-baggage completeness gates, original-currency `Money` preservation, and zero-spread **FX Snapshot** conversion rounded per component (`JPY`/`KRW`/`VND` 0 dp, `BHD`/`JOD`/`KWD`/`OMR`/`TND` 3 dp, 2 dp default) before summing.
  - 4 **Preference Profiles** (`balanced`, `budget_first`, `time_first`, `low_fatigue`), `<= 2.0` tie-break rules, zero `incomplete` recommendations, and **Blocked Contender** (`conditional`) protection.
- **Keyless & Card-Free Overseas Data Scripts (Pure Python 3.11+ Stdlib)**:
  - **`scripts/fx_rates.py`**: primary Frankfurter `/v2/rates` (16 core travel currencies incl. `TWD`/`VND`/`MOP`) → fallback `open.er-api.com` (auto legal attribution) → opt-in overseas `fawazahmed0`, with daily local cache.
  - **`scripts/overseas_transit.py`**: keyless Transitous/MOTIS, Hong Kong MTR live schedules + official fare CSVs (`fare_status: "exact"`), Swiss `transport.opendata.ch`, plus optional BYOK Taiwan TDX and Google Routes `TRANSIT`, honestly preserving `exact`, `reference_range`, and `unavailable_schedule_only`.
  - **`scripts/overseas_maps.py`**: card-free Geoapify (geocode/route/POI), OpenRouteService (`tollways` detection), and OpenChargeMap overseas EV charging POIs.
  - **`scripts/open_meteo_weather.py`**: keyless 5–16 day domestic and 1–16 day overseas forecasts plus `> 16` day 5-year ERA5 `historical_climate` baselines with automatic `CC BY 4.0` attribution.
- **Cross-Day Cumulative Energy & Single-Source Overseas Driving Registry (`energy_plan.v2` & `scripts/driving_rules_registry.py`)**:
  - Tracks cumulative driving range per `(option_id, vehicle_id)` across multi-day legs (`stop_trigger: "cumulative"`), resets on planned stops or confirmed hotel `overnight_charging_confirmed: true`, applies ADR-0005 3×3 conservative presets for unknown-model rentals (`rental_vehicle_assumed`, never hardcoding fuel/charge prices), and appends rental final-leg `return_refuel_reminder`.
  - `scripts/driving_rules_registry.py` is the single declarative source of truth for `(driver_license_jurisdiction, destination_jurisdiction)` eligibility, redlines, mutual recognition, traffic side, vignettes, restricted zones, and official transport portals (never duplicated in Markdown).
- **Activated Tiered MCP Profiles, `--probe` & Declarative `PROVIDER_REGISTRY`**:
  - Pure `Mainland China` planning requires only `amap-maps` + `12306` (zero overseas keys or network probes). Domestic flight trips derive `mainland_flights` (keyless Fliggy FlyAI CLI + optional BYOK VariFlight MCP); pure overseas derives `overseas` and cross-border derives `all` (5 overseas capability slots, non-blocking keyless degradation, and explicit `--probe` short-timeout connectivity checks).
  - `scripts/provider_registry.py` enforces 26 registered `provider_id`s, region × capability allowlists, `KR` Google routing blocks, hard-blocked sunset/scraping providers, and legal attributions.
- **Dual-Layer Validator (`scripts/validate_trip_bundle.py` & `scripts/validate_overseas.py`)**:
  - Blocking `errors` cover topology, UTC timeline monotonicity, hard hub/border buffers, out-of-region/blacklisted providers (`amap` blocked overseas/HMT, `12306` blocked on pure-overseas rail, `google_maps` blocked for `KR` driving/walking), `fx_rates[]`, bidirectional `date_line_crossing`, two-layer **Travel Prep** (official portals + anti-visa-free-assertion redline), driver-license redlines, and 4 high-risk overseas driving risk mirrors.
  - Structured `warnings` separate self-healable pacing/driving reminders (≤ 2 rounds) from objective degradation trails (`overseas_poi_unverified`, `toll_estimate_unverified`, etc.).
- **Bilingual Hybrid PDF v2 Engine with 1:1 Chrome/`simple` Parity (`scripts/render_pdf.py`)**:
  - Dual-column editorial backbone + 2×2 option cards + compact boarding-pass flight strip (with `跨国际日期变更线` IDL pill) + conditional **Page 2b** multi-currency audit ledger + overseas bilingual hotel/food contrast tables + conditional **Page 4.5** checkable **Travel Prep** checklist (auto-splitting into 2 pages when `> 4` advisories).
  - Pure `Mainland China` (`<= 6` components) and v1 bundles auto-fold into the clean 5-section layout with zero overseas leakage. Multi-script CJK fonts and Adobe-GB1-2 safe fallbacks guarantee Chrome/`simple` 1:1 page parity.
- **On-Demand Overseas Docs & Trip.com Safety Model**:
  - `references/overseas-workflow.md` and `references/travel-prep-portals.md` load on demand only for overseas/cross-border trips while `SKILL.md` stays `<= 110` lines; Trip.com snapshot parsing stops immediately on `blocked_page_detected` with zero anti-bot bypass.

## Quick Start

Example prompts:

```text
Use $travel-master to plan a 6-day Beijing to Sanya family trip for 4 travelers needing checked baggage.
Compare direct flight + unknown-model airport SUV rental vs direct flight + local taxi, explain why self-drive is not applicable, include 6-day Open-Meteo weather and return-refuel reminders, and output the PDF.
```

```text
Use $travel-master to plan a 3-day Shanghai to Hangzhou and Anji trip for 2 travelers driving an owned EV (Model Y, 360 km usable range).
Compare EV self-drive, HSR, and HSR + Hangzhou East rental across Preference Profiles, include cross-day cumulative charging and hotel overnight charging reset, and output the standard 5-section PDF.
```

```text
Use $travel-master to plan a 9-day open-jaw trip from Shanghai into Paris and out of Zurich/Milan for 3 travelers holding CN passports and CN driver's licenses.
Compare cross-border car rental vs intercity rail, cover Schengen entry prep, Swiss Vignette, Italian ZTL zones, EUR/CHF multi-currency ledger, and bilingual PDF output.
```

Run local verification and setup commands:

```bash
# 1. Full v2 offline regression suite (M1 + M2) + Chrome/simple 1:1 PDF page parity gate
PYTHONDONTWRITEBYTECODE=1 python3 scripts/selftest.py --milestone all --require-chrome -v

# Run M1 domestic baseline gate only
PYTHONDONTWRITEBYTECODE=1 python3 scripts/selftest.py --milestone m1 --require-chrome -v

# 2. Strict validation on M1 + M2 Golden fixtures (degraded US IDL passes regular validation and fails --strict)
python3 scripts/validate_trip_bundle.py fixtures/v2/cn_flight_rental_sanya.json --strict --json
python3 scripts/validate_trip_bundle.py fixtures/v2/cn_ev_multiday_hangzhou.json --strict --json
python3 scripts/validate_trip_bundle.py fixtures/v2/hmt_hsr_hk_macao.json --strict --json
python3 scripts/validate_trip_bundle.py fixtures/v2/overseas_jp_redline_tokyo_osaka.json --strict --json
python3 scripts/validate_trip_bundle.py fixtures/v2/overseas_schengen_openjaw_drive.json --strict --json
python3 scripts/validate_trip_bundle.py fixtures/v2/overseas_degraded_idl_us.json --json

# Optional opt-in live connectivity smoke check (NEVER run by selftest.py or CI)
python3 scripts/smoke_live_sources.py --format markdown

# 3. Normalize request -> derive profile -> static local check (or explicit --probe)
python3 scripts/normalize_trip_request.py fixtures/v2/sample_request_v2.json --schema v2 --inspect-meta --pretty -o /tmp/trip_skeleton.json
python3 scripts/bootstrap.py --trip-request /tmp/trip_skeleton.json --json
python3 scripts/check_mcp_servers.py --trip-request /tmp/trip_skeleton.json --json
python3 scripts/check_mcp_servers.py --profile overseas --probe --probe-timeout 4.0 --json

# 4. Deterministic overseas collectors & single-source driving rules prescreen
python3 scripts/driving_rules_registry.py --license CN --destination JP --json
python3 scripts/driving_rules_registry.py --license CN --destination FR,CH,IT --origin CN --json
python3 scripts/fx_rates.py --base CNY --quotes HKD,MOP,JPY,EUR,CHF --pretty
python3 scripts/overseas_transit.py --provider hk_mtr --line AEL --origin HOK --destination AIR --pretty
python3 scripts/overseas_maps.py --provider ocm --mode ev --coords "46.842,8.634" --route-id route-zrh-mil --pretty

# 5. Profile-isolated non-destructive Codex MCP config
python3 scripts/configure_mcp.py --profile mainland --json
python3 scripts/configure_mcp.py --profile mainland_flights --json
python3 scripts/configure_mcp.py --profile overseas --json
python3 scripts/configure_mcp.py --profile all --json

# 6. Generic non-Codex MCP JSON (never writes raw BYOK keys)
python3 scripts/check_mcp_servers.py --write-config .mcp.json

# 7. Explicitly upgrade a legacy v1 bundle to v2 on disk
python3 scripts/trip_bundle_v2.py upgrade fixtures/sample_mcp_bundle.json --pretty -o /tmp/upgraded_v2.json
```

If `assets/amap_key.enc.json` can be decrypted locally, domestic setup uses it; otherwise it refuses to write a placeholder and directs you to register an Amap key at <https://lbs.amap.com/> or set `TRAVEL_MASTER_AMAP_MCP_URL`. When `restart_required: true` is returned, restart the current Codex agent/session before running live MCP queries.

## Installation And Integration

### Get The Repository

```bash
git clone https://github.com/tf1993614/travel-master.git
cd travel-master
PYTHONDONTWRITEBYTECODE=1 python3 scripts/selftest.py --milestone all --require-chrome
```

### Requirements

Keep `SKILL.md`, `GLOSSARY.md`, `agents/openai.yaml`, `references/`, `scripts/`, `templates/`, `fixtures/`, and `tests/` together.

- **Python 3.11+**: stdlib-only runtime for all planning, FX, transit, maps, driving, validation, and PDF scripts (optional `pip install cryptography` only for `scripts/amap_keyring.py`).
- **Chrome / Chromium** (recommended): exact HTML/CSS print-to-PDF; falls back cleanly to 1:1 page-matched `simple` PDF when absent.
- **Node.js (`npx`) & `uvx`**: required for Amap MCP, 12306 MCP, and optional TomTom/VariFlight MCPs; see [references/mcp-setup.md](references/mcp-setup.md) for optional overseas BYOK environment variables.

### Codex

```bash
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
cp -R /path/to/travel-master "${CODEX_HOME:-$HOME/.codex}/skills/travel-master"
python3 "${CODEX_HOME:-$HOME/.codex}/skills/travel-master/scripts/configure_mcp.py" --json
```

`agents/openai.yaml` strictly keeps the domestic two-tool baseline (`amap-maps` and `12306`) so host clients never prompt domestic users for overseas credentials.

### Claude Code

```bash
claude mcp add amap-maps --env AMAP_MAPS_API_KEY="$AMAP_MAPS_API_KEY" -- npx -y @amap/amap-maps-mcp-server
claude mcp add 12306 -- uvx --with 'mcp<2' mcp-server-12306
claude mcp list
```

Prompt Claude Code: `Use the travel-master skill in this repository. Read SKILL.md first, follow references/workflow.md, and load references/overseas-workflow.md and references/travel-prep-portals.md on demand when overseas or cross-border rules apply.`

### opencode

```json
{
  "mcp": {
    "servers": {
      "amap-maps": {
        "type": "local",
        "command": ["npx", "-y", "@amap/amap-maps-mcp-server"],
        "environment": { "AMAP_MAPS_API_KEY": "{env:AMAP_MAPS_API_KEY}" }
      },
      "12306": {
        "type": "local",
        "command": ["uvx", "--with", "mcp<2", "mcp-server-12306"]
      }
    }
  }
}
```

## Repository Structure

```text
travel-master/
├── SKILL.md                        # Slim entry router (<= 110 lines, overseas routing active)
├── GLOSSARY.md                     # 17 canonical domain terms
├── README.md / README.en.md
├── agents/openai.yaml              # Domestic baseline (strictly amap-maps + 12306)
├── docs/adr/0001..0006-*.md        # v2 Architecture Decision Records
├── fixtures/
│   ├── sample_mcp_bundle.json      # Untouched v1 compatibility baseline (SHA-256 locked)
│   ├── sample_request.json / sample_tripcom_snapshot.json / wttr/ / tripcom/
│   └── v2/
│       ├── cn_flight_rental_sanya.json            # M1 Golden 1: Beijing -> Sanya 6d flight + rental SUV
│       ├── cn_ev_multiday_hangzhou.json           # M1 Golden 2: Shanghai -> Hangzhou/Anji 3d EV + HSR
│       ├── hmt_hsr_hk_macao.json                  # M2 Golden 1: Shenzhen -> HK/Macao 3d HSR + HKD/MOP
│       ├── overseas_jp_redline_tokyo_osaka.json   # M2 Golden 2: Shanghai -> Tokyo/Osaka 6d license redline + Shinkansen
│       ├── overseas_schengen_openjaw_drive.json   # M2 Golden 3: Shanghai -> Paris/Zurich/Milan 9d open-jaw drive
│       ├── overseas_degraded_idl_us.json          # M2 Golden 4: Shanghai -> US West Coast 5d IDL + degraded keyless
│       ├── open_meteo/                            # Offline geocode / 16d forecast / ERA5 samples
│       ├── fx/                           # Frankfurter v2 / ExchangeRate-API / fawazahmed0 fixtures
│       ├── overseas_transit/             # Transitous / HK MTR / Swiss SBB / TDX / Google fixtures
│       ├── overseas_maps/                # Geoapify / ORS / OpenChargeMap fixtures
│       └── sample_request_v2.json / sample_mcp_results_v2.json
├── references/                     # 11 core & on-demand docs (incl. overseas-workflow.md & travel-prep-portals.md)
├── scripts/
│   ├── trip_bundle_v2.py           # Indexed v2 domain core (TripBundle/OptionView, FX, catalogs) & upgrade CLI
│   ├── v1_compat.py                # Quarantined v1 adapter, upgrade, validation, costing & energy
│   ├── provider_registry.py        # Declarative 26-provider allowlist/blacklist/attributions CLI
│   ├── driving_rules_registry.py   # Single-source overseas driving rules registry (lib + CLI)
│   ├── normalize_trip_request.py   # v1/v2 request normalizer & --inspect-meta
│   ├── normalize_mcp_results.py    # Fact pool & Source Entry normalizer
│   ├── bootstrap.py / configure_mcp.py / check_mcp_servers.py  # All 4 MCP profiles + --probe
│   ├── amap_keyring.py             # Legacy machine-bound Amap key cache only
│   ├── open_meteo_weather.py       # Keyless 16-day forecast & ERA5 climate baseline
│   ├── fx_rates.py                 # Keyless multi-currency FX Snapshot & daily cache
│   ├── overseas_transit.py         # Deterministic overseas rail & regional transit collector
│   ├── overseas_maps.py            # Card-free Geoapify / ORS / OpenChargeMap fallback CLI
│   ├── wttr_weather.py             # wttr.in fallback
│   ├── tripcom_scraper.py          # Offline Trip.com hotel/flight v2 snapshot parser
│   ├── cost_compare.py             # cost_comparison.v2 4-state 13-component multi-currency engine
│   ├── refuel_charge_planner.py    # energy_plan.v2 cumulative energy & 3x3 rental presets
│   ├── validate_trip_bundle.py / validate_overseas.py  # Dual-layer validator & single-context overseas phases
│   ├── render_pdf.py               # Bilingual hybrid PDF v2 planner & HTML projection (Page 2b ledger / Page 4.5 Travel Prep)
│   ├── pdf_backend.py              # Dual-adapter PDF engine port (Chrome / Adobe-GB1-2 simple / page counter)
│   ├── check_repo_hygiene.py       # Static repo guardrails (stdlib / v1 locks / universal 250-line cap)
│   ├── smoke_live_sources.py       # Opt-in live connectivity smoke CLI (never run by selftest/CI)
│   └── selftest.py                 # Unified offline test runner (--milestone m1|m2|all / --require-chrome)
├── templates/                      # travel_plan.html.j2, travel_plan.css
└── tests/                          # Pure stdlib unittest suite
```

## Star History

> The Star History image updates from live GitHub star data.

<a href="https://star-history.com/#tf1993614/travel-master&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=tf1993614/travel-master&type=Date&theme=dark" />
    <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=tf1993614/travel-master&type=Date" />
  </picture>
</a>

## Security And Keys

- `assets/amap_key.enc.json` is strictly a local machine/user-bound Amap cache; do not extend it to store new BYOK keys (`VARIFLIGHT_API_KEY`, `TOMTOM_API_KEY`, `GEOAPIFY_API_KEY`, `ORS_API_KEY`, `OCM_API_KEY`, `GOOGLE_MAPS_API_KEY`, `HERE_API_KEY`, `SERPAPI_API_KEY`, `TDX_CLIENT_ID`/`TDX_CLIENT_SECRET`).
- New BYOK keys live only in environment variables or user-level `~/.codex/config.toml`, are never written to repo `.mcp.json`, and are never echoed to stdout/stderr, `sources[].url`, or `--probe` errors.
- Never publish a shared decryptable Amap key in a public repository; use controlled proxy overrides (`TRAVEL_MASTER_*_MCP_URL`, full list in [references/mcp-setup.md](references/mcp-setup.md)).

```bash
python3 scripts/amap_keyring.py status --json
python3 scripts/check_mcp_servers.py --write-config .mcp.json
```

## License

This repository does not currently include a formal `LICENSE` file, so the badge is intentionally marked `not specified`. Add an explicit open-source license before public distribution or external contribution.
