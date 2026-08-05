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
![MCP](https://img.shields.io/badge/MCP-Amap%20%7C%2012306%20%7C%20Xiaohongshu-purple)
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
- **Daily itinerary pages**: location, Amap weather, driving route when applicable, lodging, energy conclusion, timeline, and notes.
- **Three transport options**: all self-drive, all high-speed rail, and HSR + rental car + HSR return.
- **MCP-backed data**: Amap for routes/weather/hotel POIs/energy POIs, 12306 for train tickets, Xiaohongshu for itinerary inspiration.
- **Deterministic scripts**: request normalization, Trip.com snapshot parsing, cost comparison, energy planning, validation, and PDF rendering.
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

Generate a generic MCP JSON config:

```bash
python scripts/check_mcp_servers.py --write-config .mcp.json
```

Prefer `scripts/bootstrap.py` for first-run setup. It creates or merges `.mcp.json`, configures Xiaohongshu MCP as `xiaohongshu-mcp -> http://localhost:18060/mcp`, and sets 12306 MCP to `uvx --with mcp<2 mcp-server-12306`, from <https://github.com/drfccv/mcp-server-12306>.

If `assets/amap_key.enc.json` can be decrypted on this machine, the helper uses it as the Amap key source. Otherwise it writes a placeholder and tells the user to register a key at <https://lbs.amap.com/>.

The bundled Xiaohongshu MCP dependency comes from <https://github.com/xpzouying/xiaohongshu-mcp>. This repository includes the `v2.4.3` Linux amd64 server and login binaries. On first use, run `python scripts/xiaohongshu_mcp.py login`, enter credentials only in the opened browser, then run `python scripts/xiaohongshu_mcp.py start --background`.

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
- `bin/xiaohongshu-mcp/v2.4.3/` (bundled Linux amd64 Xiaohongshu MCP binaries)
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

Xiaohongshu MCP is connected through a local HTTP service by default:

```bash
python scripts/bootstrap.py --json
python scripts/xiaohongshu_mcp.py status --json
python scripts/xiaohongshu_mcp.py login
python scripts/xiaohongshu_mcp.py start --background
```

The login helper opens the upstream browser login page. Travel Master does not receive or store plaintext credentials. Cookies default to `~/.travel-master/xiaohongshu/cookies.json`; override with `TRAVEL_MASTER_XHS_COOKIE_PATH`.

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

If your Codex version uses `~/.codex/config.toml` for MCP servers, use a structure like:

```toml
[mcp_servers.amap-maps]
command = "npx"
args = ["-y", "@amap/amap-maps-mcp-server"]

[mcp_servers.amap-maps.env]
AMAP_MAPS_API_KEY = "your-amap-key"

[mcp_servers."12306"]
command = "uvx"
args = ["--with", "mcp<2", "mcp-server-12306"]

[mcp_servers."xiaohongshu-mcp"]
url = "http://localhost:18060/mcp"
```

### Claude Code

Use this repository as context and add the MCP servers:

```bash
claude mcp add amap-maps --env AMAP_MAPS_API_KEY="$AMAP_MAPS_API_KEY" -- npx -y @amap/amap-maps-mcp-server
claude mcp add 12306 -- uvx --with 'mcp<2' mcp-server-12306
claude mcp add --transport http xiaohongshu-mcp http://localhost:18060/mcp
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
      },
      "xiaohongshu-mcp": {
        "type": "remote",
        "url": "http://localhost:18060/mcp"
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
├── bin/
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
- Xiaohongshu login cookies are stored under `~/.travel-master/xiaohongshu/cookies.json`; do not copy them into this repository or commit them.
- Do not publish a shared Amap key that new users can decrypt by default. For keyless user onboarding, deploy a controlled Amap MCP proxy and set `TRAVEL_MASTER_AMAP_MCP_URL`.
- If unavailable, run:

```bash
python scripts/amap_keyring.py status --json
python scripts/check_mcp_servers.py --write-config .mcp.json
```

Then register an Amap key at <https://lbs.amap.com/> and provide it through `--amap-key` or `AMAP_MAPS_API_KEY`, or configure your controlled `TRAVEL_MASTER_AMAP_MCP_URL` proxy endpoint.

## License

This repository does not currently include a formal `LICENSE` file, so the badge is intentionally marked `not specified`. Add an explicit open-source license before public distribution or external contribution.
