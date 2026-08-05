<a id="english"></a>

<div align="center">

# Travel Master

**An AI-agent travel planning skill that turns destination, dates, and traveler count into a fixed-format, source-indexed PDF itinerary.**

<p>
  <a href="README.md"><img alt="中文" src="https://img.shields.io/badge/Language-中文-0f766e?style=for-the-badge"></a>
  <a href="README.en.md"><img alt="English" src="https://img.shields.io/badge/Language-English-334155?style=for-the-badge"></a>
</p>

![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![Codex Skill](https://img.shields.io/badge/Codex%20Skill-travel--master-0f766e)
![MCP](https://img.shields.io/badge/MCP-Amap%20%7C%2012306-purple)
![PDF](https://img.shields.io/badge/Output-PDF-orange)
![Selftest](https://img.shields.io/badge/selftest-passing-brightgreen)
![License](https://img.shields.io/badge/license-not%20specified-lightgrey)

</div>

Travel Master is a reusable Codex skill repository for producing complete travel plans: daily schedules, weather, lodging, routes, energy stops, transportation cost comparisons, risk appendix, and source index are rendered into one consistent PDF template. The motivation is to separate fragile travel planning work into reliable layers: MCP servers and external sources confirm live facts, deterministic scripts compute prices and costs, and templates keep the final report stable.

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

- **Fixed PDF output**: overview, transport/cost conclusion, daily pages, hotel overview, final risk appendix, and source index.
- **Daily itinerary pages**: location, Amap or wttr.in weather, driving route when applicable, lodging, energy conclusion, timeline, and notes.
- **Three transport options**: all self-drive, all high-speed rail, and HSR + rental car + HSR return.
- **MCP-backed data**: Amap for routes/baseline weather/hotel POIs/energy POIs and 12306 for train tickets, prices, and seats.
- **Deterministic scripts**: request normalization, wttr.in weather enrichment, Trip.com snapshot parsing, cost comparison, energy planning, validation, and PDF rendering.
- **Trip.com safety model**: local snapshots by default; live capture requires an explicit plan and grill checklist.

## Quick Start

Example prompt:

```text
Use $travel-master to plan a 5-day family trip from Guangzhou to Guilin and Yangshuo for 3 people.
Compare all-self-drive, all-HSR, and HSR + rental car + HSR return.
Include Amap route/weather/hotel confirmation, energy stops for self-drive, and output a source-indexed PDF.
```

Run local checks:

```bash
PYTHONDONTWRITEBYTECODE=1 python scripts/selftest.py
python scripts/bootstrap.py --json
python scripts/check_mcp_servers.py --json
```

Configure Codex MCP:

```bash
python scripts/configure_mcp.py --json
```

Generate a generic MCP JSON config for non-Codex clients:

```bash
python scripts/check_mcp_servers.py --write-config .mcp.json
```

Prefer `scripts/bootstrap.py` for first-run setup. It creates or merges Codex `~/.codex/config.toml`, sets 12306 MCP to `uvx --with mcp<2 mcp-server-12306` from <https://github.com/drfccv/mcp-server-12306>, and configures Amap MCP from the local key or proxy settings.

If `assets/amap_key.enc.json` can be decrypted on this machine, the helper uses it as the Amap key source. Otherwise it does not write a placeholder and tells the user to register a key at <https://lbs.amap.com/> or provide `TRAVEL_MASTER_AMAP_MCP_URL`. If the result includes `restart_required`, restart the current Codex agent/session before using MCP.

## Installation And Integration

### Get The Repository

```bash
git clone https://github.com/tf1993614/travel-master.git
cd travel-master
PYTHONDONTWRITEBYTECODE=1 python scripts/selftest.py
```

If you fork this project, replace the clone URL with your own repository.

### Required Files

Keep these paths together:

- `SKILL.md`
- `agents/openai.yaml`
- `references/`
- `scripts/`
- `templates/`
- `fixtures/`
- `assets/amap_key.enc.json` (optional, local-machine encrypted Amap key cache)

Most scripts use only the Python standard library. `scripts/amap_keyring.py` requires `cryptography` to decrypt or refresh the Amap key cache:

```bash
python -m pip install cryptography
```

Node.js and `npx` are required for Amap MCP. The 12306 MCP server runs through `uvx` by default:

```bash
node --version
npx --version
uvx --version
```

If `uvx` is unavailable, install `uv` or use the `pipx` fallback in `references/mcp-setup.md`.

### Codex

Copy the repository into the Codex skills directory:

```bash
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
cp -R /path/to/travel-master "${CODEX_HOME:-$HOME/.codex}/skills/travel-master"
```

`SKILL.md` should live at `${CODEX_HOME:-$HOME/.codex}/skills/travel-master/SKILL.md`; do not create a nested `travel-master/travel-master` directory.

Invoke it in a new session:

```text
Use $travel-master to create a PDF travel plan for ...
```

If your Codex version uses `~/.codex/config.toml` for MCP servers, run the automatic config helper. Do not commit real keys:

```bash
python scripts/configure_mcp.py --json
python scripts/configure_mcp.py --amap-key "$AMAP_MAPS_API_KEY" --json
```

It writes a structure like this. If it returns `restart_required`, restart the current Codex agent/session:

```toml
[mcp_servers.amap-maps]
command = "npx"
args = ["-y", "@amap/amap-maps-mcp-server"]

[mcp_servers.amap-maps.env]
AMAP_MAPS_API_KEY = "your-amap-key"

[mcp_servers."12306"]
command = "uvx"
args = ["--with", "mcp<2", "mcp-server-12306"]
```

### Claude Code

Use this repository as context and add the MCP servers:

```bash
claude mcp add amap-maps --env AMAP_MAPS_API_KEY="$AMAP_MAPS_API_KEY" -- npx -y @amap/amap-maps-mcp-server
claude mcp add 12306 -- uvx --with 'mcp<2' mcp-server-12306
claude mcp list
```

Then prompt Claude Code:

```text
Use the travel-master skill in this repository. Read SKILL.md first, then follow references/workflow.md.
```

### opencode

Add MCP servers interactively:

```bash
opencode mcp add
opencode mcp list
```

Equivalent config shape:

```json
{
  "mcp": {
    "servers": {
      "amap-maps": {
        "type": "local",
        "command": ["npx", "-y", "@amap/amap-maps-mcp-server"],
        "environment": {
          "AMAP_MAPS_API_KEY": "{env:AMAP_MAPS_API_KEY}"
        }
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
├── SKILL.md
├── README.md
├── README.en.md
├── agents/
├── assets/
├── fixtures/
├── references/
├── scripts/
└── templates/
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

- `assets/amap_key.enc.json` is a local-machine/user-bound encrypted cache, not a portable public credential.
- It may fail after moving the repo to another machine or user.
- Do not publish a shared Amap key that new users can decrypt by default. For keyless user onboarding, deploy a controlled Amap MCP proxy and set `TRAVEL_MASTER_AMAP_MCP_URL`.
- If unavailable, run:

```bash
python scripts/amap_keyring.py status --json
python scripts/check_mcp_servers.py --write-config .mcp.json
```

Then register an Amap key at <https://lbs.amap.com/> and provide it through `--amap-key` or `AMAP_MAPS_API_KEY`, or configure your controlled `TRAVEL_MASTER_AMAP_MCP_URL` proxy endpoint.

## License

This repository does not currently include a formal `LICENSE` file, so the badge is intentionally marked `not specified`. Add an explicit open-source license before public distribution or external contribution.
