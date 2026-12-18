# MCP & CLI Setup (Tiered Regional Profiles & Connectivity Probe)

Use this guide whenever `scripts/check_mcp_servers.py` reports `missing`, `unready`, or `action_required`, or when activating `overseas` / `all` profiles, running `--probe`, or configuring Codex / non-Codex MCP clients.

## Tiered Regional Profiles (`--profile` & `--trip-request`)

All three setup helpers (`scripts/bootstrap.py`, `scripts/configure_mcp.py`, `scripts/check_mcp_servers.py`) accept `--profile` and `--trip-request <normalized.json>` and default to 100% **static local inspection** (`probe_mode: "static_local"`, zero outbound network calls):

| Profile | Status | Managed MCP Servers (`PROFILE_MANAGED_SERVERS`) | Capability Slots & Built-In Scripts |
| :--- | :--- | :--- | :--- |
| `mainland` (default, no-arg) | **Active** | `amap-maps`, `12306` | `mainland_maps`, `mainland_rail`, `mainland_weather` (`open_meteo_weather.py`) |
| `mainland_flights` | **Active** | `amap-maps`, `12306`, `variflight` | Adds `domestic_flights`: keyless **Fliggy FlyAI** CLI (`flyai`/`npx`), optional BYOK **VariFlight** MCP (`VARIFLIGHT_API_KEY`), offline `scripts/tripcom_scraper.py` |
| `overseas` | **Active** | `kiwi-flights`, `tomtom-maps`, `google-maps`, `here-maps`, `serpapi` | `overseas_maps` (keyless-degradable), `overseas_flights` (`kiwi-flights` keyless remote / `flyai` / optional `serpapi` / `tripcom_snapshot`), `overseas_weather` (`open_meteo_weather.py`), `overseas_fx` (`fx_rates.py`), `overseas_transit` (`overseas_transit.py`) |
| `all` | **Active** | `amap-maps`, `12306`, `variflight`, `kiwi-flights`, `tomtom-maps`, `google-maps`, `here-maps`, `serpapi` | All 4 mainland slots + all 5 overseas slots (derived automatically for cross-border `CN ↔ overseas` trips) |

- `--trip-request trip_skeleton.json` deterministically derives `mainland`, `mainland_flights`, `overseas`, or `all` from `travel_regions[]`, `border_crossing`, and candidate flight templates.
- **Pure `Mainland China` Zero-Leakage Guarantee**: no-arg / `--profile mainland` requires **only** `amap-maps` + `12306` (zero overseas prompts, zero overseas keys, zero outbound network probes).
- **Non-Blocking Overseas Slots**: missing overseas BYOK keys never populate `action_required` — `overseas_maps` degrades cleanly to `status: "degraded_keyless"`, and `overseas_flights` falls back to `status: "snapshot_only"` (`scripts/tripcom_scraper.py`).

## Explicit Short-Timeout Connectivity Probe (`--probe`)

By default, `check_mcp_servers.py` and `bootstrap.py` run **zero network requests** (`probe_mode: "static_local"`). Pass `--probe` explicitly when you want short-timeout HTTP connectivity checks (`probe_mode: "active_probe"`) against configured/active remote endpoints (honoring `TRAVEL_MASTER_*_MCP_URL` proxy overrides):

```bash
python3 scripts/check_mcp_servers.py --profile overseas --probe --probe-timeout 4.0 --json
python3 scripts/bootstrap.py --trip-request trip_skeleton.json --probe --probe-timeout 4.0 --json
```

`probe_results[]` reports `{name, provider_id, url (redacted), reachable, status_code, error_kind, latency_ms, guidance}` — classifying `2xx/3xx` reachability, `http_4xx`/`http_5xx`, timeouts, and DNS/connection failures with Mainland direct-network fallback guidance (without ever echoing credentials).

For a standalone opt-in connectivity & latency check across all default keyless public sources (Open-Meteo, Frankfurter `/v2/rates`, `open.er-api.com`, Transitous/MOTIS, HK MTR, Swiss `transport.opendata.ch`, Kiwi remote MCP, local FlyAI CLI) plus auto-detected BYOK env vars (never executed by `selftest.py` or CI), run:

```bash
python3 scripts/smoke_live_sources.py --format both --output-json /tmp/live-smoke.json --output-markdown /tmp/live-smoke.md
```

## 1. Mainland Baseline (`amap-maps` & `12306`)

### Amap MCP (`amap-maps`, Mainland China ONLY)

```json
{
  "mcpServers": {
    "amap-maps": {
      "command": "npx",
      "args": ["-y", "@amap/amap-maps-mcp-server"],
      "env": {
        "AMAP_MAPS_API_KEY": "your-amap-key"
      }
    }
  }
}
```

Or use a controlled Amap MCP proxy (`TRAVEL_MASTER_AMAP_MCP_URL`, writes `url` instead of an API key):

```bash
export TRAVEL_MASTER_AMAP_MCP_URL="https://your-controlled-amap-mcp.example/mcp"
python3 scripts/bootstrap.py --json
```

Key Amap tools: `maps_geo`, `maps_regeocode`, `maps_direction_driving`, `maps_direction_transit_integrated`, `maps_distance`, `maps_weather`, `maps_text_search`, `maps_around_search`, `maps_search_detail`.

### 12306 MCP (`12306`, Mainland & Mainland–HMT Cross-Border Rail)

Upstream: `drfccv/mcp-server-12306` (<https://github.com/drfccv/mcp-server-12306>).

```json
{
  "mcpServers": {
    "12306": {
      "command": "uvx",
      "args": ["--with", "mcp<2", "mcp-server-12306"]
    }
  }
}
```

`--with mcp<2` is intentional because current `mcp-server-12306` releases depend on MCP 1.x server APIs. If `uvx` is absent, install `uv` or use `pipx run --no-cache mcp-server-12306`.

## 2. Domestic Flights (`mainland_flights`: FlyAI CLI + Optional VariFlight)

- **Fliggy FlyAI CLI (keyless primary)**: runs as a local CLI tool (`flyai` on `PATH` or `npx`; optional `FLYAI_API_KEY` if required by a custom endpoint) and is **never written into `~/.codex/config.toml` `[mcp_servers]`**.
- **VariFlight MCP (optional BYOK)**: register at <https://ai.variflight.com> and export `VARIFLIGHT_API_KEY` (or `TRAVEL_MASTER_VARIFLIGHT_MCP_URL`). When set, `configure_mcp.py --profile mainland_flights` (or `all`) writes `[mcp_servers.variflight]` (`npx -y @variflight-ai/variflight-mcp`) into `~/.codex/config.toml`; when unset, skips gracefully (`optional_degraded`).

## 3. Overseas & Cross-Border Sources (`overseas` / `all`)

### Managed Overseas MCP Endpoints (`configure_mcp.py --profile overseas|all`)

- **`kiwi-flights` (keyless remote MCP — always written for `overseas` / `all`)**: hosted at `https://mcp.kiwi.com` (override via `TRAVEL_MASTER_KIWI_FLIGHTS_MCP_URL`).
- **`tomtom-maps` (no-card primary overseas maps MCP — written only when `TOMTOM_API_KEY` or `TRAVEL_MASTER_TOMTOM_MAPS_MCP_URL` is set)**: `npx -y @tomtom-org/tomtom-mcp` (or remote `https://mcp.tomtom.com/maps`).
- **`google-maps` (optional official hosted MCP — written only when `GOOGLE_MAPS_API_KEY` or `TRAVEL_MASTER_GOOGLE_MAPS_MCP_URL` is set)**: `https://mapstools.googleapis.com/mcp` (`X-Goog-Api-Key`). Remember: bypass `google_maps` for `KR` driving/walking!
- **`here-maps` (optional hosted MCP — written only when `HERE_API_KEY` or `TRAVEL_MASTER_HERE_MAPS_MCP_URL` is set)**: `https://hlr.here.ai/mcp`.
- **`serpapi` (optional BYOK Google Flights MCP — written only when `SERPAPI_API_KEY` or `TRAVEL_MASTER_SERPAPI_MCP_URL` is set)**: `https://mcp.serpapi.com/mcp` (250 free queries/month, no card).

### Built-In Pure-Stdlib Overseas CLI Scripts & Optional HTTP BYOK Env Vars

- **Keyless built-ins** (always `ready` with Python 3.11+):
  - `scripts/open_meteo_weather.py` (`overseas_weather`)
  - `scripts/fx_rates.py` (`overseas_fx`: Frankfurter `/v2/rates` + ExchangeRate-API)
  - `scripts/overseas_transit.py` (`overseas_transit`: Transitous/MOTIS, HK MTR, Swiss `transport.opendata.ch`)
- **No-card / optional HTTP script BYOK env vars** (never written into MCP config; read directly from environment):
  - `GEOAPIFY_API_KEY` (`scripts/overseas_maps.py --provider geoapify` — 3,000 credits/day, no card)
  - `ORS_API_KEY` (`scripts/overseas_maps.py --provider ors` — 2,000 req/day, no card, includes `tollways` detection)
  - `OCM_API_KEY` (optional, `scripts/overseas_maps.py --provider ocm` — OpenChargeMap EV charging POIs)
  - `TDX_CLIENT_ID` & `TDX_CLIENT_SECRET` (optional, `scripts/overseas_transit.py --provider tdx_taiwan` — Taiwan THSR/TRA OAuth2)

## 4. Profile-Isolated Non-Destructive Configuration Commands

### Codex (`~/.codex/config.toml`)

```bash
# Auto-derive profile from normalized request
python3 scripts/bootstrap.py --trip-request trip_skeleton.json --json
python3 scripts/check_mcp_servers.py --trip-request trip_skeleton.json --json

# Explicit profile configuration (profile-isolated non-destructive merge)
python3 scripts/configure_mcp.py --profile mainland --json
python3 scripts/configure_mcp.py --profile mainland_flights --json
python3 scripts/configure_mcp.py --profile overseas --json
python3 scripts/configure_mcp.py --profile all --json
```

- **Profile-isolated non-destructive merge**: `configure_mcp.py` updates ONLY servers belonging to the active profile (`servers_written`), preserving unrelated Codex settings, unrelated `[mcp_servers.*]` blocks, and existing `amap-maps`/`12306`/`variflight` entries when running `--profile overseas`.
- If `restart_required: true` is returned, ask the user to restart the current Codex agent/session before retrying live MCP discovery.

### Generic Non-Codex MCP JSON

```bash
python3 scripts/check_mcp_servers.py --write-config .mcp.json
python3 scripts/check_mcp_servers.py --profile overseas --write-config .mcp.json
python3 scripts/check_mcp_servers.py --profile all --write-config .mcp.json
```

Preserves existing `mcpServers` entries unless `--overwrite` is passed.

## 5. Complete BYOK Environment Variable Reference & Secret Safety Redlines

### Supported Secret & Proxy Environment Variables

- **API Key / Credential Env Vars (`ALL_SECRET_ENV_VARS`)**:
  - Mainland / Flights: `AMAP_MAPS_API_KEY`, `AMAP_WEB_KEY`, `VARIFLIGHT_API_KEY`, `FLYAI_API_KEY`
  - Overseas MCP & Scripts: `TOMTOM_API_KEY`, `GOOGLE_MAPS_API_KEY`, `HERE_API_KEY`, `GEOAPIFY_API_KEY`, `ORS_API_KEY`, `OCM_API_KEY`, `SERPAPI_API_KEY`, `TDX_CLIENT_ID`, `TDX_CLIENT_SECRET`
- **Controlled Proxy URL Overrides (`PROXY_ENV_OVERRIDES`)**:
  - `TRAVEL_MASTER_AMAP_MCP_URL`
  - `TRAVEL_MASTER_VARIFLIGHT_MCP_URL`
  - `TRAVEL_MASTER_KIWI_FLIGHTS_MCP_URL`
  - `TRAVEL_MASTER_TOMTOM_MAPS_MCP_URL`
  - `TRAVEL_MASTER_GOOGLE_MAPS_MCP_URL`
  - `TRAVEL_MASTER_HERE_MAPS_MCP_URL`
  - `TRAVEL_MASTER_SERPAPI_MCP_URL`

### Hard Secret Safety Redlines

- **Zero stdout/stderr secret leakage**: `bootstrap.py`, `configure_mcp.py`, `check_mcp_servers.py`, `overseas_maps.py`, and `overseas_transit.py` NEVER echo raw API keys/secrets to stdout, stderr, `sources[].url`, or `--probe` diagnostics (sensitive query params and auth headers are automatically redacted).
- **No new BYOK keys in repo `.mcp.json` or `amap_keyring.py`**:
  - `check_mcp_servers.py --write-config` NEVER writes raw BYOK keys (`VARIFLIGHT_API_KEY`, `TOMTOM_API_KEY`, `GOOGLE_MAPS_API_KEY`, `HERE_API_KEY`, `SERPAPI_API_KEY`, `GEOAPIFY_API_KEY`, `ORS_API_KEY`, `OCM_API_KEY`, `TDX_CLIENT_ID`, `TDX_CLIENT_SECRET`) into generic JSON config files — only keyless `kiwi-flights` or `TRAVEL_MASTER_*_MCP_URL` proxy URLs are written.
  - `assets/amap_key.enc.json` (`scripts/amap_keyring.py`) is strictly legacy machine/user-bound Amap cache only — NEVER extend it to store VariFlight or overseas keys, and never commit decryptable shared keys.
- **Amap key resolution priority**: `TRAVEL_MASTER_AMAP_MCP_URL` → `--amap-key` → `AMAP_MAPS_API_KEY` / `AMAP_WEB_KEY` → local `assets/amap_key.enc.json` (`python3 scripts/amap_keyring.py status --json`) → prompt user to register at <https://lbs.amap.com/> (refuse placeholders).
- **Blacklisted servers**: `check_mcp_servers.py` flags configured blacklisted servers (`@modelcontextprotocol/server-google-maps`, `amadeus`, `flightticketmcp`, `db-vendo-client`, etc.) under `blacklisted_servers_detected`.
