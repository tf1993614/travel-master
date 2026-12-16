<a id="english"></a>

<div align="center">

# Travel Master

**An AI-agent travel planning skill (v2 M1) that turns origin, destinations, dates, and traveler count into a deterministic multi-option (domestic flights, HSR, self-drive, rentals) comparison and a source-indexed PDF itinerary.**

<p>
  <a href="README.md"><img alt="中文" src="https://img.shields.io/badge/Language-中文-0f766e?style=for-the-badge"></a>
  <a href="README.en.md"><img alt="English" src="https://img.shields.io/badge/Language-English-334155?style=for-the-badge"></a>
</p>

![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![Codex Skill](https://img.shields.io/badge/Codex%20Skill-travel--master-0f766e)
![MCP](https://img.shields.io/badge/MCP-Amap%20%7C%2012306%20%7C%20FlyAI-purple)
![PDF](https://img.shields.io/badge/Output-PDF%20v2-orange)
![Selftest](https://img.shields.io/badge/selftest-M1%20passing-brightgreen)
![License](https://img.shields.io/badge/license-not%20specified-lightgrey)

</div>

Travel Master is a stdlib-only Python 3.11+ Codex skill repository (optional `cryptography` is used solely by the legacy `amap_keyring.py` cache). It cleanly separates fragile live lookup from deterministic calculation and publication: MCP servers, keyless public endpoints, and user-saved snapshots supply timestamped facts; deterministic Python scripts run costing, energy planning, and dual-layer validation; and the bundled hybrid PDF v2 template publishes consistent reports without hallucinated prices or distances.

> **Milestone M1 (Domestic Enhancement & Flights) Sealed**: introduces `trip_bundle.v2`, domestic flight tax/checked-baggage completeness gates, 4-state 13-component multidimensional costing, cross-day cumulative EV/fuel planning with unknown-model rental presets, keyless Open-Meteo 16-day forecasts & ERA5 climate baselines, tiered MCP profiles, dual-layer `--strict` validation, and 1:1 Chrome/`simple` PDF v2 rendering—while keeping 100% zero-modification compatibility with all v1 fixtures.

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

- **Dynamic Multi-Option 4-State Costing (`cost_comparison.v2`)**:
  - Evaluates 7 **Transport Option** templates (`self_drive`, `hsr`, `hsr_rental`, `flight_transit`, `flight_rental`, `air_rail_mix`, `custom`) with explicit `not_applicable_reason` for infeasible options.
  - 13 canonical components with strict domestic flight tax and checked-baggage completeness gates (never compares bare airfare against all-in totals).
  - 4 **Preference Profiles** (`balanced`, `budget_first`, `time_first`, `low_fatigue`), `<= 2.0` tie-break rules, zero `incomplete` recommendations, and **Blocked Contender** (`conditional`) protection.
- **Cross-Day Cumulative Energy & Rental Presets (`energy_plan.v2`)**:
  - Tracks cumulative driving range per `(option_id, vehicle_id)` across multi-day legs (`stop_trigger: "cumulative"`), resets on planned stops or confirmed hotel `overnight_charging_confirmed: true`, and appends rental final-leg `return_refuel_reminder`.
  - Applies ADR-0005 3×3 conservative physical presets for unknown-model rentals with mandatory `rental_vehicle_assumed` risk disclosure (never hardcodes fuel or charging unit prices).
- **Tiered MCP Profiles & Declarative `PROVIDER_REGISTRY`**:
  - Pure `Mainland China` planning needs only `amap-maps` + `12306` (zero overseas keys or network probes). Flight trips automatically derive `mainland_flights` (keyless Fliggy FlyAI CLI + optional BYOK VariFlight MCP); `overseas` / `all` are reserved for M2.
  - `scripts/provider_registry.py` enforces region × capability allowlists, hard-blocked sunset/scraping providers, and legal attributions (e.g. Open-Meteo `CC BY 4.0`).
- **Keyless Long-Window Weather (`scripts/open_meteo_weather.py`)**:
  - Amap MCP covers Mainland China days 1–4; Open-Meteo provides keyless 5–16 day forecasts and `> 16` day 5-year ERA5 `historical_climate` baselines with automatic `CC BY 4.0` attribution.
- **Dual-Layer Validator & `--strict` Gate (`scripts/validate_trip_bundle.py`)**:
  - Emits blocking `errors` (topology, UTC timeline monotonicity, hard hub/rental buffers, blacklisted providers, missing mandatory risk mirrors) and structured `warnings` (self-healable pacing warnings vs objective degradation trails).
- **Hybrid PDF v2 Engine with 1:1 Chrome/`simple` Parity (`scripts/render_pdf.py`)**:
  - Dual-column editorial backbone + 2×2 option comparison cards + compact boarding-pass flight strip + conditional **Page 2b** audit ledger (`> 6` non-zero components or foreign currency) + conditional **Page 4.5** skeleton.
  - Pure `Mainland China` (`<= 6` components) and v1 bundles auto-fold into the clean 5-section layout with zero overseas leakage. Multi-script CJK font stack and Adobe-GB1-2 safe fallbacks keep Chrome and `simple` PDFs 1:1 identical in page count.
- **Trip.com Safety Model**: offline HTML/JSON snapshot parsing by default (supporting v2 flight tax/baggage/refund fields); stops immediately on `blocked_page_detected` (captcha/login) with zero bypass.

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

Run local verification and setup commands:

```bash
# 1. Full M1 offline regression suite + Chrome/simple 1:1 PDF page parity gate
PYTHONDONTWRITEBYTECODE=1 python3 scripts/selftest.py --milestone m1 --require-chrome -v

# 2. Strict zero-error zero-warning validation on M1 Golden fixtures
python3 scripts/validate_trip_bundle.py fixtures/v2/cn_flight_rental_sanya.json --strict --json
python3 scripts/validate_trip_bundle.py fixtures/v2/cn_ev_multiday_hangzhou.json --strict --json

# 3. Normalize request -> derive profile -> run static local dependency checks
python3 scripts/normalize_trip_request.py fixtures/v2/sample_request_v2.json --schema v2 --inspect-meta --pretty -o /tmp/trip_skeleton.json
python3 scripts/bootstrap.py --trip-request /tmp/trip_skeleton.json --json
python3 scripts/check_mcp_servers.py --trip-request /tmp/trip_skeleton.json --json

# 4. Profile-isolated non-destructive Codex MCP config
python3 scripts/configure_mcp.py --profile mainland --json
python3 scripts/configure_mcp.py --profile mainland_flights --json

# 5. Generic non-Codex MCP JSON (never writes raw VARIFLIGHT_API_KEY)
python3 scripts/check_mcp_servers.py --write-config .mcp.json

# 6. Explicitly upgrade a legacy v1 bundle to v2 on disk
python3 scripts/trip_bundle_v2.py upgrade fixtures/sample_mcp_bundle.json --pretty -o /tmp/upgraded_v2.json
```

If `assets/amap_key.enc.json` can be decrypted locally, the helper uses it; otherwise it refuses to write a placeholder and directs you to register an Amap key at <https://lbs.amap.com/> or set `TRAVEL_MASTER_AMAP_MCP_URL`. When `restart_required: true` is returned, restart the current Codex agent/session before running live MCP queries.

## Installation And Integration

### Get The Repository

```bash
git clone https://github.com/tf1993614/travel-master.git
cd travel-master
PYTHONDONTWRITEBYTECODE=1 python3 scripts/selftest.py --milestone m1 --require-chrome
```

### Requirements

Keep `SKILL.md`, `GLOSSARY.md`, `agents/openai.yaml`, `references/`, `scripts/`, `templates/`, `fixtures/`, and `tests/` together.

- **Python 3.11+**: stdlib-only runtime for all planning scripts (optional `pip install cryptography` only for `scripts/amap_keyring.py`).
- **Chrome / Chromium** (recommended): exact HTML/CSS print-to-PDF; falls back cleanly to 1:1 page-matched `simple` PDF when absent.
- **Node.js (`npx`) & `uvx`**: required for Amap MCP and 12306 MCP (`pipx` fallback documented in `references/mcp-setup.md`). Optional `flyai` CLI or `VARIFLIGHT_API_KEY` for domestic flights.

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

Prompt Claude Code: `Use the travel-master skill in this repository. Read SKILL.md first, then follow references/workflow.md.`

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
├── SKILL.md                        # Slim entry router (<= 110 lines)
├── GLOSSARY.md                     # 16 canonical domain terms
├── README.md / README.en.md
├── agents/openai.yaml              # Domestic baseline (amap-maps + 12306)
├── docs/adr/0001..0006-*.md        # v2 Architecture Decision Records
├── fixtures/
│   ├── sample_mcp_bundle.json      # Untouched v1 compatibility baseline
│   ├── sample_request.json / sample_tripcom_snapshot.json / wttr/ / tripcom/
│   └── v2/
│       ├── cn_flight_rental_sanya.json   # M1 Golden 1: Beijing -> Sanya 6d flight + rental SUV
│       ├── cn_ev_multiday_hangzhou.json  # M1 Golden 2: Shanghai -> Hangzhou/Anji 3d EV + HSR
│       ├── open_meteo/                   # Offline geocode / 16d forecast / ERA5 samples
│       └── sample_request_v2.json / sample_mcp_results_v2.json
├── references/                     # 9 domestic core workflow/contract/rubric docs
├── scripts/
│   ├── trip_bundle_v2.py           # Shared v2 domain core, v1 adapter & upgrade CLI
│   ├── provider_registry.py        # Declarative allowlist/blacklist/attributions CLI
│   ├── normalize_trip_request.py   # v1/v2 request normalizer & --inspect-meta
│   ├── normalize_mcp_results.py    # Fact pool & Source Entry normalizer
│   ├── bootstrap.py / configure_mcp.py / check_mcp_servers.py  # Tiered MCP profiles
│   ├── amap_keyring.py             # Legacy machine-bound Amap key cache only
│   ├── open_meteo_weather.py       # Keyless 16-day forecast & ERA5 climate baseline
│   ├── wttr_weather.py             # wttr.in fallback
│   ├── tripcom_scraper.py          # Offline Trip.com hotel/flight v2 snapshot parser
│   ├── cost_compare.py             # cost_comparison.v2 4-state 13-component engine
│   ├── refuel_charge_planner.py    # energy_plan.v2 cumulative energy & 3x3 rental presets
│   ├── validate_trip_bundle.py     # Dual-layer validator v2 & --strict gate
│   ├── render_pdf.py               # Hybrid PDF v2 engine with Chrome/simple 1:1 parity
│   └── selftest.py                 # Unified offline test runner (--milestone / --require-chrome)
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

- `assets/amap_key.enc.json` is strictly a local machine/user-bound Amap cache; do not extend it to store new BYOK keys (such as `VARIFLIGHT_API_KEY`).
- New BYOK keys live only in environment variables or user-level `~/.codex/config.toml`, are never written to repo `.mcp.json`, and are never echoed to stdout/stderr.
- Never publish a shared decryptable Amap key in a public repository; use a controlled proxy via `TRAVEL_MASTER_AMAP_MCP_URL` for keyless onboarding.

```bash
python3 scripts/amap_keyring.py status --json
python3 scripts/check_mcp_servers.py --write-config .mcp.json
```

## License

This repository does not currently include a formal `LICENSE` file, so the badge is intentionally marked `not specified`. Add an explicit open-source license before public distribution or external contribution.
