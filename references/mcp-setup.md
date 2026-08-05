# MCP Setup

Use this file after `scripts/check_mcp_servers.py` reports missing dependencies.

## Amap MCP

Primary source: Amap MCP Server getting-started page.

Node I/O configuration:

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

Some clients also support an Amap SSE endpoint:

```json
{
  "mcpServers": {
    "amap-maps": {
      "type": "sse",
      "url": "https://mcp.amap.com/sse?key=your-amap-key"
    }
  }
}
```

If you operate a controlled Amap MCP proxy, set it before bootstrapping:

```bash
export TRAVEL_MASTER_AMAP_MCP_URL="https://your-controlled-amap-mcp.example/mcp"
python scripts/bootstrap.py --json
```

With `TRAVEL_MASTER_AMAP_MCP_URL` set, generated config uses the proxy URL and does not write an Amap API key into the MCP JSON file. Do not commit a shared decryptable Amap key for public users; if new users can decrypt it, the key is public.

Use available Amap tools for:

- `maps_geo`: address or POI to longitude and latitude.
- `maps_regeocode`: coordinate to address.
- `maps_direction_driving`: driving route distance and duration.
- `maps_direction_transit_integrated`: public transport planning.
- `maps_distance`: distance checks.
- `maps_weather`: city weather.
- `maps_text_search`: hotel, scenic spot, gas station, charging station search.
- `maps_around_search`: POI search near planned refuel or charge anchors.
- `maps_search_detail`: details for selected POIs.

## 12306 MCP

Primary source: `drfccv/mcp-server-12306` at <https://github.com/drfccv/mcp-server-12306>.

Default stdio configuration:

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

The `mcp<2` constraint is intentional: current `mcp-server-12306` releases still use MCP 1.x server APIs, while unconstrained `uvx mcp-server-12306` may resolve to incompatible `mcp` 2.x.

If `uvx` is unavailable, install `uv` or use the upstream `pipx` fallback:

```json
{
  "mcpServers": {
    "12306": {
      "command": "pipx",
      "args": ["run", "--no-cache", "mcp-server-12306"]
    }
  }
}
```

Use this server for high-speed-rail train lookup, station pairs, prices, times, seats, and transfer options. If the exact tool namespace differs, use tool discovery for `12306`, `train`, `rail`, or `ticket`.

## Auto-Configuration Policy

When the runtime permits writing to MCP config files and the required keys or services are available, configure missing MCP servers directly. When the runtime requires approval, credentials, network install, Docker, or browser login, ask before proceeding.

Never silently write secrets into a repository. Prefer environment variables or user-level config.

Use the first-run bootstrap to generate or merge Codex MCP config:

```bash
python scripts/bootstrap.py --json
python scripts/configure_mcp.py --json
python scripts/configure_mcp.py --amap-key "$AMAP_MAPS_API_KEY" --json
```

The Codex helper writes `~/.codex/config.toml` by default. It preserves unrelated Codex settings and unrelated MCP servers, replaces the managed `amap-maps` and `12306` sections, and never prints the actual Amap key in JSON output. If it reports `restart_required`, restart the current Codex agent/session before retrying MCP tool discovery.

The helper needs:

- Permission to write `~/.codex/config.toml`.
- An Amap API key from https://lbs.amap.com/, or `TRAVEL_MASTER_AMAP_MCP_URL` for a controlled Amap MCP proxy.
- Local `npx` for Amap MCP.
- Local `uvx` for 12306 MCP; the first run may need network access to install `mcp-server-12306`.

The lower-level generic JSON helper remains available for non-Codex clients:

```bash
python scripts/check_mcp_servers.py --write-config .mcp.json
python scripts/check_mcp_servers.py --write-config .mcp.json --amap-key "$AMAP_MAPS_API_KEY"
```

The helper preserves existing `mcpServers` entries unless `--overwrite` is passed.

## Bundled Amap Key Cache

This skill may include `assets/amap_key.enc.json`, an encrypted Amap key cache bound to the local machine/user that created it. This is not a portable public credential and must not be used to distribute a shared key. When generating MCP config without `TRAVEL_MASTER_AMAP_MCP_URL`, `scripts/check_mcp_servers.py --write-config ...` resolves the Amap key in this order:

1. `--amap-key`.
2. `AMAP_MAPS_API_KEY` or `AMAP_WEB_KEY` environment variable.
3. `assets/amap_key.enc.json` if it can be decrypted on this machine/user.
4. A placeholder that tells the user to register a key.

Check cache status:

```bash
python scripts/amap_keyring.py status --json
```

Create or refresh the local encrypted cache from Codex config:

```bash
python scripts/amap_keyring.py import-from-codex --config ~/.codex/config.toml
```

If the encrypted cache is unusable, the helper prints a registration prompt and writes an obvious placeholder. Register an Amap key at https://lbs.amap.com/ and pass it through `--amap-key` or `AMAP_MAPS_API_KEY`.
