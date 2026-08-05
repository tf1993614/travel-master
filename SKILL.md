---
name: travel-master
description: Create complete source-indexed PDF travel plans when a user provides a destination, travel date range, traveler count, or asks for itinerary planning, route planning, self-drive planning, high-speed-rail comparison, hotel planning, Trip.com price capture, refueling or charging stops, or a reusable travel PDF report. Uses Amap MCP, 12306 MCP from drfccv/mcp-server-12306, deterministic cost scripts, and the bundled PDF template.
---

# Travel Master

## Core Rule

Produce a complete PDF travel plan from user trip inputs. Do not invent live prices, ticket availability, weather, route distances, hotel details, or POI facts. Query the required MCP servers or mark the field as unavailable with a source note and a next action.

## Workflow

1. On first run in a workspace, run `python scripts/bootstrap.py --json`. This idempotently creates or merges `.mcp.json`, configuring 12306 as `uvx --with mcp<2 mcp-server-12306` and Amap using the key or proxy priority documented below. The bootstrap does not run Docker, open a browser, or ask for new secrets.
2. Read [references/workflow.md](references/workflow.md) for the full procedure.
3. Read [references/input-schema.md](references/input-schema.md) before normalizing a request or building a trip bundle.
4. Run `python scripts/check_mcp_servers.py --json` and follow [references/mcp-setup.md](references/mcp-setup.md) if Amap or 12306 appears in `missing`, `unready`, or `action_required`. To generate a generic workspace MCP config manually, run `python scripts/check_mcp_servers.py --write-config .mcp.json`; this configures 12306 as `uvx --with mcp<2 mcp-server-12306`, uses `TRAVEL_MASTER_AMAP_MCP_URL` when set, otherwise loads the Amap key in priority order: `--amap-key`, environment variables, then the local encrypted key cache at `assets/amap_key.enc.json`. If no Amap proxy or key is usable, stop and guide the user to register one at `https://lbs.amap.com/`. Ask before writing user-level config paths or storing new API keys.
5. Gather data:
   - Amap MCP: geocoding, route distance and duration, weather, hotels or lodging POIs, gas stations, charging stations.
   - 12306 MCP (`drfccv/mcp-server-12306`): high-speed-rail train options, prices, seats, and transfer facts.
   - Inspiration notes: route ideas, scenic clusters, food stops, and practical warnings from source-indexed notes or approved external sources. Verify route/weather/hotel facts with Amap or deterministic sources before using them as facts.
   - Trip.com: use `scripts/tripcom_scraper.py` only as described in [references/tripcom-scraper-plan-grill.md](references/tripcom-scraper-plan-grill.md).
6. Use scripts for deterministic work:
   - `scripts/normalize_trip_request.py`
   - `scripts/normalize_mcp_results.py`
   - `scripts/cost_compare.py`
   - `scripts/refuel_charge_planner.py`
   - `scripts/validate_trip_bundle.py`
   - `scripts/render_pdf.py`
7. Render every final PDF through files under `templates/`; do not create one-off report formats.

## Required Trip Inputs

Ask for missing required inputs before final planning:

- Origin city or address.
- Destination city or route area.
- Start date and end date.
- Traveler count.
- Room count or room sharing assumption.
- Vehicle model when self-drive or hybrid rental self-drive is considered. If the model is unknown, ask for energy type, usable range, consumption, and preferred reserve.

Optional inputs that materially improve the plan: budget tier, elderly or child travelers, hotel level, driving fatigue tolerance, scenic priorities, food restrictions, luggage volume, pet needs, and must-visit or must-avoid places.

## PDF Contract

The final output is one PDF file with fixed page order:

1. Trip option overview.
2. Transportation and cost conclusion.
3. One page per travel day, starting on page 3.
4. Hotel information overview on the penultimate page.
5. Risk appendix, rejected-option rationale, and source index on the last page.

Each daily page must include that day location, weather, route or driving section when applicable, lodging, refueling or charging conclusion when applicable, detailed timeline, and notes.

## Quality Gates

Before giving the PDF to the user:

1. Run `python scripts/validate_trip_bundle.py trip_bundle.json`.
2. Run `python scripts/render_pdf.py trip_bundle.json output.pdf`.
3. Confirm the PDF exists and starts with `%PDF`.
4. Make sure all kilometer, duration, ticket, hotel, weather, and price claims have source entries with timestamps.
