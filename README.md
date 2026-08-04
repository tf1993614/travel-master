<a id="中文"></a>

<div align="center">

# Travel Master

**面向 AI Agent 的旅行路线规划 Skill：从目的地、日期范围和出行人数出发，生成带来源索引的固定格式 PDF 行程。**

<p>
  <a href="#中文"><img alt="中文" src="https://img.shields.io/badge/语言-中文默认-0f766e?style=for-the-badge"></a>
  <a href="#english"><img alt="English" src="https://img.shields.io/badge/Language-English-334155?style=for-the-badge"></a>
</p>

![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![Codex Skill](https://img.shields.io/badge/Codex%20Skill-travel--master-0f766e)
![MCP](https://img.shields.io/badge/MCP-Amap%20%7C%2012306%20%7C%20Xiaohongshu-purple)
![PDF](https://img.shields.io/badge/Output-PDF-orange)
![Selftest](https://img.shields.io/badge/selftest-passing-brightgreen)
![License](https://img.shields.io/badge/license-not%20specified-lightgrey)

</div>

Travel Master 是一个可复用的 Codex skill 仓库，用来把“我要去哪里、什么时候去、几个人去”扩展成一份完整旅行计划：每日行程、天气、住宿、路线、补能、交通方案成本对比、风险附录和来源索引都会进入同一份固定模板 PDF。创建这个仓库的动机是把旅行规划里容易出错的部分拆开：实时信息交给 MCP 和外部来源确认，价格与成本交给确定性脚本计算，最终版式交给模板统一生成，避免 AI 临场编造距离、票价、酒店和总价。

## 目录

- [功能概览](#功能概览)
- [快速使用](#快速使用)
- [安装与接入](#安装与接入)
- [文件结构](#文件结构)
- [Star History](#star-history)
- [安全与密钥](#安全与密钥)
- [许可证](#许可证)
- [English](#english)

## 功能概览

- **固定格式 PDF 输出**：第一页行程总览，第二页交通与成本结论，第三页起每日计划，倒数第二页酒店总览，最后一页风险附录和来源索引。
- **每日计划**：包含当日位置、Amap 天气、适用时的自驾路线、住宿、补能结论、时间轴和注意事项。
- **三类交通成本比较**：全程自驾、全程高铁、高铁到目的地后租车自驾再高铁返程。
- **MCP 数据来源**：Amap MCP 用于路线、天气、酒店/POI、加油站和充电站；12306 MCP 用于高铁；小红书 MCP 用于路线和景点灵感。
- **确定性脚本**：价格解析、成本比较、补能规划、Trip.com 快照解析、bundle 校验和 PDF 渲染都在 `scripts/` 中。
- **Trip.com 安全策略**：默认只解析本地 HTML/JSON 快照；任何实时抓取都必须先经过计划和 grill checklist。

## 快速使用

典型提示词：

```text
Use $travel-master to plan a 5-day family trip from Guangzhou to Guilin and Yangshuo for 3 people.
Compare all-self-drive, all-HSR, and HSR + rental car + HSR return.
Include Amap route/weather/hotel confirmation, energy stops for self-drive, and output a source-indexed PDF.
```

本地自检：

```bash
PYTHONDONTWRITEBYTECODE=1 python scripts/selftest.py
python scripts/check_mcp_servers.py --json
```

生成通用 MCP JSON 配置：

```bash
python scripts/check_mcp_servers.py --write-config .mcp.json
```

如果本机可解密 `assets/amap_key.enc.json`，上面的命令会优先使用缓存的 Amap key；如果不可用，会写入明显占位符并提示用户去 <https://lbs.amap.com/> 申请自己的 key。

## 安装与接入

### 获取仓库

```bash
git clone https://github.com/tf1993614/travel-master.git
cd travel-master
PYTHONDONTWRITEBYTECODE=1 python scripts/selftest.py
```

如果你 fork 了此项目，请把 clone URL 替换成自己的仓库地址。

### 必要文件

完整安装时请保留这些路径：

- `SKILL.md`
- `agents/openai.yaml`
- `references/`
- `scripts/`
- `templates/`
- `fixtures/`
- `assets/amap_key.enc.json`（可选，本机绑定的 Amap 加密缓存）

Python 脚本主要使用标准库；`scripts/amap_keyring.py` 需要 `cryptography` 才能读写加密 Amap key 缓存：

```bash
python -m pip install cryptography
```

Node.js 和 `npx` 用于运行 MCP server：

```bash
node --version
npx --version
```

### Codex

把仓库复制到 Codex skills 目录：

```bash
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
cp -R /path/to/travel-master "${CODEX_HOME:-$HOME/.codex}/skills/travel-master"
```

`SKILL.md` 应位于 `${CODEX_HOME:-$HOME/.codex}/skills/travel-master/SKILL.md`，不要再嵌套一层 `travel-master/travel-master`。

在新会话中调用：

```text
Use $travel-master to create a PDF travel plan for ...
```

如果你的 Codex 版本使用 `~/.codex/config.toml` 管理 MCP，可按下面的结构配置。不要把真实 key 提交到公开仓库：

```toml
[mcp_servers.amap-maps]
command = "npx"
args = ["-y", "@amap/amap-maps-mcp-server"]

[mcp_servers.amap-maps.env]
AMAP_MAPS_API_KEY = "your-amap-key"

[mcp_servers."12306-mcp"]
command = "npx"
args = ["-y", "12306-mcp"]

[mcp_servers."xiaohongshu-mcp"]
url = "http://localhost:18060/mcp"
```

### Claude Code

Claude Code 不能直接读取 Codex skill 元数据时，可以把本仓库作为上下文目录使用，并按 MCP 文档添加 server：

```bash
claude mcp add amap-maps --env AMAP_MAPS_API_KEY="$AMAP_MAPS_API_KEY" -- npx -y @amap/amap-maps-mcp-server
claude mcp add 12306-mcp -- npx -y 12306-mcp
claude mcp add --transport http xiaohongshu-mcp http://localhost:18060/mcp
claude mcp list
```

使用时提示 Claude Code：

```text
Use the travel-master skill in this repository. Read SKILL.md first, then follow references/workflow.md.
```

### opencode

opencode 可通过交互式命令添加 MCP：

```bash
opencode mcp add
opencode mcp list
```

也可以在 opencode 配置中添加等价 server。示例：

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
      "12306-mcp": {
        "type": "local",
        "command": ["npx", "-y", "12306-mcp"]
      },
      "xiaohongshu-mcp": {
        "type": "remote",
        "url": "http://localhost:18060/mcp"
      }
    }
  }
}
```

## 文件结构

```text
travel-master/
├── SKILL.md
├── README.md
├── agents/
│   └── openai.yaml
├── assets/
│   └── amap_key.enc.json
├── fixtures/
│   ├── sample_mcp_bundle.json
│   ├── sample_request.json
│   ├── sample_tripcom_snapshot.json
│   └── tripcom/
│       ├── sample_flight.html
│       └── sample_hotel.html
├── references/
│   ├── cost-model.md
│   ├── evaluation-rubric.md
│   ├── input-schema.md
│   ├── mcp-data-contracts.md
│   ├── mcp-setup.md
│   ├── pdf-output-spec.md
│   ├── tripcom-scraper-plan-grill.md
│   ├── tripcom_scraper_schema.md
│   └── workflow.md
├── scripts/
│   ├── amap_keyring.py
│   ├── check_mcp_servers.py
│   ├── cost_compare.py
│   ├── normalize_mcp_results.py
│   ├── normalize_trip_request.py
│   ├── refuel_charge_planner.py
│   ├── render_pdf.py
│   ├── selftest.py
│   ├── tripcom_scraper.py
│   └── validate_trip_bundle.py
└── templates/
    ├── travel_plan.css
    └── travel_plan.html.j2
```

## Star History

> Star History 图片会随 GitHub star 数据实时更新。

<a href="https://star-history.com/#tf1993614/travel-master&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=tf1993614/travel-master&type=Date&theme=dark" />
    <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=tf1993614/travel-master&type=Date" />
  </picture>
</a>

## 安全与密钥

- `assets/amap_key.enc.json` 是本机/当前用户绑定的加密缓存，不是可移植的公共密钥。
- 换机器、换用户或缺少 `cryptography` 时，加密缓存可能不可用。
- 如果缓存不可用，运行：

```bash
python scripts/amap_keyring.py status --json
python scripts/check_mcp_servers.py --write-config .mcp.json
```

然后去 <https://lbs.amap.com/> 注册 Amap key，并通过 `--amap-key` 或 `AMAP_MAPS_API_KEY` 提供。

## 许可证

当前仓库尚未包含正式 `LICENSE` 文件，因此徽章显示为 `not specified`。如果你准备公开分发或接受外部贡献，建议先添加明确的开源许可证。

## 参考链接

- 版式参考：<https://github.com/tf1993614/Know-your-fate>
- Amap 开放平台：<https://lbs.amap.com/>
- Xiaohongshu MCP：<https://github.com/xpzouying/xiaohongshu-mcp>
- 12306 MCP 参考：<https://github.com/chaoliuzhu65-tech/universal-travel-planner-skill/tree/main>

---

<a id="english"></a>

<div align="center">

# Travel Master

**An AI-agent travel planning skill that turns destination, dates, and traveler count into a fixed-format, source-indexed PDF itinerary.**

<p>
  <a href="#中文"><img alt="中文" src="https://img.shields.io/badge/Language-中文-0f766e?style=for-the-badge"></a>
  <a href="#english"><img alt="English" src="https://img.shields.io/badge/Language-English-334155?style=for-the-badge"></a>
</p>

</div>

Travel Master is a reusable Codex skill repository for producing complete travel plans: daily schedules, weather, lodging, routes, energy stops, transportation cost comparisons, risk appendix, and source index are rendered into one consistent PDF template. The motivation is to separate fragile travel planning work into reliable layers: MCP servers and external sources confirm live facts, deterministic scripts compute prices and costs, and templates keep the final report stable.

## Contents

- [Features](#features)
- [Quick Start](#quick-start)
- [Installation And Integration](#installation-and-integration)
- [Repository Structure](#repository-structure)
- [Star History](#star-history-1)
- [Security And Keys](#security-and-keys)
- [License](#license)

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
python scripts/check_mcp_servers.py --json
```

Generate a generic MCP JSON config:

```bash
python scripts/check_mcp_servers.py --write-config .mcp.json
```

If `assets/amap_key.enc.json` can be decrypted on this machine, the helper uses it as the Amap key source. Otherwise it writes a placeholder and tells the user to register a key at <https://lbs.amap.com/>.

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

Node.js and `npx` are required for MCP servers:

```bash
node --version
npx --version
```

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

[mcp_servers."12306-mcp"]
command = "npx"
args = ["-y", "12306-mcp"]

[mcp_servers."xiaohongshu-mcp"]
url = "http://localhost:18060/mcp"
```

### Claude Code

Use this repository as context and add the MCP servers:

```bash
claude mcp add amap-maps --env AMAP_MAPS_API_KEY="$AMAP_MAPS_API_KEY" -- npx -y @amap/amap-maps-mcp-server
claude mcp add 12306-mcp -- npx -y 12306-mcp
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
      "12306-mcp": {
        "type": "local",
        "command": ["npx", "-y", "12306-mcp"]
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
- If unavailable, run:

```bash
python scripts/amap_keyring.py status --json
python scripts/check_mcp_servers.py --write-config .mcp.json
```

Then register an Amap key at <https://lbs.amap.com/> and provide it through `--amap-key` or `AMAP_MAPS_API_KEY`.

## License

This repository does not currently include a formal `LICENSE` file, so the badge is intentionally marked `not specified`. Add an explicit open-source license before public distribution or external contribution.
