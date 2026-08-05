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

## Xiaohongshu MCP

Primary source: `xpzouying/xiaohongshu-mcp` at <https://github.com/xpzouying/xiaohongshu-mcp>.

Travel Master treats this upstream MCP server as a skill dependency and bundles the Linux amd64 `v2.4.3` release binaries. On first run, initialize the workspace config:

```bash
python scripts/bootstrap.py --json
```

This writes or merges `.mcp.json` and configures the MCP client entry below. It does not run a browser, ask for new secrets, or perform the interactive Xiaohongshu login.

The common local HTTP endpoint is:

```text
http://localhost:18060/mcp
```

For client configuration, use an HTTP or Streamable HTTP MCP server entry:

```json
{
  "mcpServers": {
    "xiaohongshu-mcp": {
      "url": "http://localhost:18060/mcp"
    }
  }
}
```

Bundled runtime commands:

```bash
python scripts/xiaohongshu_mcp.py status --json
python scripts/xiaohongshu_mcp.py login
python scripts/xiaohongshu_mcp.py start --background
```

The login command starts the bundled upstream login program in visible-browser mode. Enter Xiaohongshu credentials only in that browser window. Travel Master does not read, accept, or store plaintext Xiaohongshu passwords. Cookies default to `~/.travel-master/xiaohongshu/cookies.json`; override with `TRAVEL_MASTER_XHS_COOKIE_PATH`.

Upstream alternative runtime options:

- Release binaries from <https://github.com/xpzouying/xiaohongshu-mcp/releases>: `xiaohongshu-login-*` for first login, then `xiaohongshu-mcp-*` for the local MCP service.
- Docker image: `xpzouying/xiaohongshu-mcp`, which exposes port `18060`.
- Source build: clone the upstream repository and run the Go service as documented there.

The upstream service requires one interactive login before use. Once the service is running, `scripts/check_mcp_servers.py --json` should show `xiaohongshu-mcp` as configured and reachable.

Use Xiaohongshu for itinerary inspiration, scenic clusters, recent notes, food recommendations, and risk discovery. Do not treat social content as authoritative for distances, weather, prices, or opening hours.

## Auto-Configuration Policy

When the runtime permits writing to MCP config files and the required keys or services are available, configure missing MCP servers directly. When the runtime requires approval, credentials, network install, Docker, or browser login, ask before proceeding.

Never silently write secrets into a repository. Prefer environment variables or user-level config.

Use the first-run bootstrap to generate or merge a generic MCP JSON config:

```bash
python scripts/bootstrap.py --json
python scripts/bootstrap.py --config .mcp.json --amap-key "$AMAP_MAPS_API_KEY"
```

The lower-level helper remains available:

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
