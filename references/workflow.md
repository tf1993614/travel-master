# Travel Planning Workflow

Use this file whenever the user asks for a complete trip plan or PDF output.

## 1. Intake

Collect a canonical request:

- Origin.
- Destination or destination region.
- Start date and end date.
- Traveler count.
- Room count or room sharing assumption.
- Travel preferences and constraints.
- Vehicle model when any self-drive plan is possible.

If the user only gives destination, date range, and traveler count, ask for origin and whether self-drive is acceptable. Because the required comparison includes self-drive and hybrid modes, ask for the vehicle model or vehicle fallback metrics before final cost comparison.

## 2. First-Run Bootstrap

Before the dependency check, run the workspace bootstrap once:

```bash
python scripts/bootstrap.py --json
```

The bootstrap safely creates or merges Codex MCP config at `~/.codex/config.toml`, configuring Amap and 12306 while preserving unrelated Codex config and unrelated MCP server entries. It does not download upstream binaries, run Docker, open a browser, or ask for new secrets.

If the bootstrap result includes `required_info`, ask the user whether to configure the missing MCP dependencies. Tell the user that configuration requires permission to write `~/.codex/config.toml`, an Amap API key or `TRAVEL_MASTER_AMAP_MCP_URL` proxy, local `npx`, and local `uvx`. If the user approves and can provide the missing information, run:

```bash
python scripts/configure_mcp.py --json
```

If the script reports `restart_required`, tell the user to restart the current Codex agent/session before retrying MCP tool discovery or live planning.

## 3. Dependency Check

Run:

```bash
python scripts/check_mcp_servers.py --json
```

If a dependency appears in `missing`, `unready`, or `action_required`, read [mcp-setup.md](mcp-setup.md). Configure what can be configured safely in the current environment. If a setup needs API keys, network install, or writes outside the workspace, ask for approval or credentials rather than fabricating data.

For non-Codex clients, create a generic workspace MCP JSON file with:

```bash
python scripts/check_mcp_servers.py --write-config .mcp.json
```

The generated workspace config uses `uvx --with mcp<2 mcp-server-12306` for the 12306 server from `drfccv/mcp-server-12306`.

Use `--amap-key` only when the user has provided a key and approves storing it at the chosen path. If `TRAVEL_MASTER_AMAP_MCP_URL` is set, bootstrap configures Amap through that controlled proxy and does not write an Amap key.

## 4. Data Collection

Record every non-obvious data point in `sources`.

Amap MCP:

- Convert origin, destination, hotels, and scenic spots to coordinates.
- Query driving routes for all self-drive segments and hybrid rental driving segments.
- Query weather for each day location. The final weather object must include `forecast_date` equal to the travel date and `coverage_status`. If Amap does not cover the target date, record a failed `weather_attempts` entry and use `python scripts/wttr_weather.py <location> --date YYYY-MM-DD`. Use ordinary web fetch only when both Amap and the wttr script fail, and add both failed attempts plus a `weather_web_fallback` risk explaining the primary-source failures.
- Search hotels or lodging POIs near overnight locations. Treat Amap lodging results as POI confirmation only; do not use them as hotel prices unless the response explicitly includes a price field.
- Search gas stations or charging stations around planned route stop anchors.
- Search restaurant or food POIs for daily food recommendations when possible.

12306 MCP:

- Query outbound and return high-speed-rail options.
- Capture train number, station pair, departure and arrival times, duration, seat class, price, seat status, and query timestamp.
- If 12306 MCP is unavailable, mark train data missing and use the setup checklist. Do not estimate live ticket prices as final facts.

Inspiration notes:

- Capture route ideas, seasonal tips, scenic clusters, restaurant clusters, and user pain points from source-indexed notes or approved external sources.
- Treat inspiration as non-authoritative. Verify factual route, hotel, opening-hours, restaurant location, and distance claims with Amap or other primary sources; verify weather claims with Amap, wttr.in, or documented web fallback.

Trip.com:

- Use `scripts/tripcom_scraper.py` for saved snapshot extraction or approved live capture.
- Follow [tripcom-scraper-plan-grill.md](tripcom-scraper-plan-grill.md) before changing live scraping behavior.

## 5. Build Three Transport Options

Always compare:

- `self_drive`: complete origin-to-destination route by car.
- `hsr`: high-speed rail for outbound and return; local transit or taxi assumptions at destination.
- `hybrid`: high-speed rail to the destination area, rental car for local route, high-speed rail return.

For options the user would reject, keep them in the risk appendix with concrete rejection reasons.

## 6. Deterministic Calculation

Do not do final totals by hand. Use:

```bash
python scripts/cost_compare.py trip_bundle.json --output cost_comparison.json
```

Then merge the resulting `cost_comparison` into the trip bundle.

Cost assumptions must be visible in the PDF. Examples: fuel price, charging price, toll rate, parking, rental daily rate, rooms, hotel nightly rate, ticket class, and traveler count.

Use exact route `toll_cny` only when `toll_status` is `provided`. Use `confirmed_zero` only when the segment is confirmed to have no toll. If Amap omits the toll field, set `toll_status` to `missing_estimate`, set `cost_inputs.toll_cny_per_km`, and show the toll estimate as an assumption; if no toll estimate is acceptable, leave the affected driving option incomplete.

## 7. Daily Plan

Each daily plan must include:

- Date and day number.
- Day location or base area.
- Weather with source.
- Driving plan when applicable: segment, kilometers, duration, route ID, fatigue risk, departure buffer.
- Lodging: hotel or overnight area with source.
- Refueling or charging conclusion when applicable.
- Food recommendations: 3-5 local restaurants, food stops, or dishes with source IDs; use Amap POI verification when available.
- Detailed timeline.
- Notes and risks.

Use `scripts/refuel_charge_planner.py` for mandatory stop logic. Use Amap POI data to name real gas or charging stations when available.

## 8. Validate And Render

Validate:

```bash
python scripts/validate_trip_bundle.py trip_bundle.json
```

Render:

```bash
python scripts/render_pdf.py trip_bundle.json final_travel_plan.pdf
```

The renderer must read `templates/travel_plan.html.j2` and `templates/travel_plan.css` every time. Keep the final PDF page order fixed.

## 9. Final Response

Return the PDF path and a concise summary:

- Recommended option and total cost.
- Major assumptions.
- Missing or stale live-data warnings.
- Source index scope.
