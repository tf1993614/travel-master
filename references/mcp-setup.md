# MCP & CLI Setup (Tiered Regional Profiles)

Use this guide whenever `scripts/check_mcp_servers.py` reports `missing`, `unready`, or `action_required`, or when setting up Codex / non-Codex MCP clients.

## Tiered Regional Profiles (`--profile` & `--trip-request`)

All three setup helpers (`scripts/bootstrap.py`, `scripts/configure_mcp.py`, `scripts/check_mcp_servers.py`) accept `--profile` and `--trip-request <normalized.json>` and default to 100% **static local inspection** (`probe_mode: "static_local"`, zero outbound network calls):

| Profile | Milestone Status | Required Baseline | Optional / CLI Slot |
| :--- | :--- | :--- | :--- |
| `mainland` (default, no-arg) | **Active (M1)** | `amap-maps`, `12306` | Built-in `open_meteo` (Python 3 stdlib) |
| `mainland_flights` | **Active (M1)** | `amap-maps`, `12306` | Keyless **Fliggy FlyAI** CLI (`flyai` / `npx`); optional BYOK **VariFlight** MCP (`VARIFLIGHT_API_KEY` or `TRAVEL_MASTER_VARIFLIGHT_MCP_URL`); offline `scripts/tripcom_scraper.py` |
| `overseas` | Reserved (M2) | Placeholder notice (does not touch existing TOML) | Activated in M2 |
| `all` | Reserved (M2) | Placeholder notice (does not touch existing TOML) | Activated in M2 |

- Passing `--trip-request trip_skeleton.json` derives `mainland` for pure domestic ground trips and `mainland_flights` whenever candidate options or `compare_modes` include flight templates (`flight_transit`, `flight_rental`, `air_rail_mix`).
- Pure `Mainland China` planning requires **only** `amap-maps` + `12306` (zero overseas keys or overseas network calls). Neither FlyAI nor VariFlight ever triggers `action_required` if absent.

## 1. Amap MCP (`amap-maps`)

Stdio configuration:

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

Or use a controlled Amap MCP proxy (writes `url` instead of an API key):

```bash
export TRAVEL_MASTER_AMAP_MCP_URL="https://your-controlled-amap-mcp.example/mcp"
python3 scripts/bootstrap.py --json
```

Key Amap tools: `maps_geo`, `maps_regeocode`, `maps_direction_driving`, `maps_direction_transit_integrated`, `maps_distance`, `maps_weather`, `maps_text_search`, `maps_around_search`, `maps_search_detail`.

## 2. 12306 MCP (`12306`)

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

## 3. Domestic Flights (`mainland_flights`: FlyAI CLI + Optional BYOK VariFlight)

- **Fliggy FlyAI CLI (keyless primary)**:
  - Runs as a local CLI tool (`flyai` on `PATH` or `npx`) and is **never written into Codex `~/.codex/config.toml` `[mcp_servers]`**.
  - `check_mcp_servers.py --profile mainland_flights --json` inspects `cli_tools` and reports `capability_slots.domestic_flights` statically.
- **VariFlight MCP (optional BYOK)**:
  - Register at <https://ai.variflight.com> and export `VARIFLIGHT_API_KEY` (or `TRAVEL_MASTER_VARIFLIGHT_MCP_URL` for a controlled proxy).
  - When `VARIFLIGHT_API_KEY` or `TRAVEL_MASTER_VARIFLIGHT_MCP_URL` is set, `configure_mcp.py --profile mainland_flights` adds `[mcp_servers.variflight]` (`npx -y @variflight-ai/variflight-mcp`) to user-level `~/.codex/config.toml`.
  - When unset, VariFlight is skipped gracefully (`optional_degraded`) without blocking planning; use FlyAI CLI or user-saved Trip.com snapshots (`scripts/tripcom_scraper.py`).

## 4. Profile-Isolated Non-Destructive Configuration Commands

### Codex (`~/.codex/config.toml`)

```bash
# Auto-derive profile from normalized request
python3 scripts/bootstrap.py --trip-request trip_skeleton.json --json
python3 scripts/check_mcp_servers.py --trip-request trip_skeleton.json --json

# Explicit profile configuration
python3 scripts/configure_mcp.py --profile mainland --json
python3 scripts/configure_mcp.py --profile mainland_flights --json
python3 scripts/configure_mcp.py --amap-key "$AMAP_MAPS_API_KEY" --json
```

- **Profile-isolated non-destructive merge**: `configure_mcp.py` strips and rewrites ONLY the servers managed by the active profile (`servers_written`), preserving unrelated Codex settings, unrelated `[mcp_servers.*]` sections, and existing user-configured `[mcp_servers.variflight]` sections when running `mainland`.
- If `restart_required: true` is returned, ask the user to restart the current Codex agent/session before retrying live MCP discovery.

### Generic Non-Codex MCP JSON

```bash
python3 scripts/check_mcp_servers.py --write-config .mcp.json
python3 scripts/check_mcp_servers.py --profile mainland_flights --write-config .mcp.json
```

Preserves existing `mcpServers` entries unless `--overwrite` is passed.

## 5. Credential Safety Redlines & Bundled Amap Key Cache

- **Zero stdout/stderr secret leakage**: `bootstrap.py`, `configure_mcp.py`, and `check_mcp_servers.py` NEVER echo raw `AMAP_MAPS_API_KEY` or `VARIFLIGHT_API_KEY` values to stdout or stderr.
- **No new BYOK keys in repo `.mcp.json` or `amap_keyring.py`**:
  - `check_mcp_servers.py --write-config` NEVER writes raw `VARIFLIGHT_API_KEY` into generic JSON config files (only `TRAVEL_MASTER_VARIFLIGHT_MCP_URL` proxy URLs are allowed).
  - `assets/amap_key.enc.json` (`scripts/amap_keyring.py`) is strictly legacy machine/user-bound Amap cache only—do NOT extend it to store VariFlight or future overseas keys, and never commit decryptable shared keys.
- **Amap key resolution priority**:
  1. `TRAVEL_MASTER_AMAP_MCP_URL` proxy
  2. `--amap-key` CLI flag
  3. `AMAP_MAPS_API_KEY` or `AMAP_WEB_KEY` environment variable
  4. Local machine-bound `assets/amap_key.enc.json` (inspect via `python3 scripts/amap_keyring.py status --json`)
  5. Prompt user to register at <https://lbs.amap.com/> (refuse to write placeholders into `~/.codex/config.toml`)
- **Blacklisted servers**: `check_mcp_servers.py` flags any configured blacklisted server (e.g., `@modelcontextprotocol/server-google-maps`, `amadeus`, `flightticketmcp`) under `blacklisted_servers_detected`.
