<a id="中文"></a>

<div align="center">

# Travel Master

**面向 AI Agent 的旅行路线规划 Skill：从目的地、日期范围和出行人数出发，生成带来源索引的固定格式 PDF 行程。**

<p>
  <a href="#中文"><img alt="中文" src="https://img.shields.io/badge/语言-中文默认-0f766e?style=for-the-badge"></a>
  <a href="README.en.md"><img alt="English" src="https://img.shields.io/badge/Language-English-334155?style=for-the-badge"></a>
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
- [English README](README.en.md)

## 功能概览

- **固定格式 PDF 输出**：第一页行程总览，第二页交通与成本结论，第三页起每日计划，倒数第二页酒店总览，最后一页风险附录和来源索引。
- **每日计划**：包含当日位置、Amap 天气、适用时的自驾路线、住宿、补能结论、时间轴和注意事项。
- **三类交通成本比较**：全程自驾、全程高铁、高铁到目的地后租车自驾再高铁返程。
- **MCP 数据来源**：Amap MCP 用于路线、天气、酒店/POI、加油站和充电站；12306 MCP 用于高铁；小红书 MCP 用于路线和景点灵感。
- **确定性脚本**：价格解析、成本比较、补能规划、Trip.com 快照解析、bundle 校验和 PDF 渲染都在 `scripts/` 中。
- **Trip.com 安全策略**：默认只解析本地 HTML/JSON 快照；任何实时抓取都必须先经过计划和 grill checklist。

## 快速使用

中文示例：

### 家庭亲子游

```text
使用 $travel-master 帮我规划一家三口从广州到桂林、阳朔的 5 天亲子游。
请比较全程自驾、全程高铁、高铁到桂林后租车自驾再高铁返程三种方案。
需要用高德地图确认路线、天气、酒店和景点位置，给出自驾补能点，并输出带来源索引的 PDF 行程。
```

### 周末短途游

```text
使用 $travel-master 规划上海出发到杭州和安吉的 3 天周末游，两个人出行。
重点比较高铁和自驾的总成本，确认天气、适合下雨天的备选景点、酒店位置和每天通勤时间。
最后生成固定格式 PDF 行程，并在结尾列出所有来源。
```

### 老人友好行程

```text
使用 $travel-master 为父母规划北京到青岛的 4 天轻松行程。
每天步行强度要低，上午不要太早出发，午后安排休息时间。
请标注医院、交通风险、天气风险、酒店周边餐饮，并输出来源可核验的 PDF。
```

### 新能源车自驾

```text
使用 $travel-master 规划深圳到厦门的新能源车 4 天自驾游。
请用高德地图确认每段路线、服务区或城市充电站、备选充电点、预计补能时间和拥堵风险。
同时比较直接自驾和高铁加当地租车的费用差异，输出 PDF 行程。
```

### 多城市长线游

```text
使用 $travel-master 规划成都出发到重庆、武隆的 6 天行程，4 人出行。
请结合小红书灵感、高德地图景点位置和 12306 车次，安排每天的城市移动、住宿区域和景点顺序。
需要酒店总览、交通成本表、风险附录和来源索引。
```

本地自检：

```bash
PYTHONDONTWRITEBYTECODE=1 python scripts/selftest.py
python scripts/bootstrap.py --json
python scripts/check_mcp_servers.py --json
```

生成通用 MCP JSON 配置：

```bash
python scripts/check_mcp_servers.py --write-config .mcp.json
```

首次运行推荐使用 `scripts/bootstrap.py`；它会生成或合并 `.mcp.json`，把小红书 MCP 配为 `xiaohongshu-mcp -> http://localhost:18060/mcp`，并把 12306 MCP 配为 `uvx --with mcp<2 mcp-server-12306`，对应 <https://github.com/drfccv/mcp-server-12306>。

如果本机可解密 `assets/amap_key.enc.json`，上面的命令会优先使用缓存的 Amap key；如果不可用，会写入明显占位符并提示用户去 <https://lbs.amap.com/> 申请自己的 key。

小红书 MCP 作为内置依赖来自 <https://github.com/xpzouying/xiaohongshu-mcp>。本仓库已内置 `v2.4.3` 的 Linux amd64 主程序和登录程序；首次使用运行 `python scripts/xiaohongshu_mcp.py login`，在弹出的浏览器里输入账号密码，再运行 `python scripts/xiaohongshu_mcp.py start --background` 启动本地 MCP 服务。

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
- `bin/xiaohongshu-mcp/v2.4.3/`（内置 Linux amd64 小红书 MCP 二进制）
- `assets/amap_key.enc.json`（可选，本机绑定的 Amap 加密缓存）

Python 脚本主要使用标准库；`scripts/amap_keyring.py` 需要 `cryptography` 才能读写加密 Amap key 缓存：

```bash
python -m pip install cryptography
```

Node.js 和 `npx` 用于运行 Amap MCP；12306 MCP 默认通过 `uvx` 运行：

```bash
node --version
npx --version
uvx --version
```

如果本机没有 `uvx`，请安装 `uv`，或参考 `references/mcp-setup.md` 改用 `pipx` 兜底配置。

小红书 MCP 默认通过本地 HTTP 服务接入：

```bash
python scripts/bootstrap.py --json
python scripts/xiaohongshu_mcp.py status --json
python scripts/xiaohongshu_mcp.py login
python scripts/xiaohongshu_mcp.py start --background
```

登录程序会打开上游浏览器登录页。Travel Master 不接收、不保存明文账号密码；用户只在浏览器页面内输入。登录 cookie 默认保存在 `~/.travel-master/xiaohongshu/cookies.json`，可用 `TRAVEL_MASTER_XHS_COOKIE_PATH` 覆盖。

### Codex

把仓库复制到 Codex skills 目录：

```bash
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
cp -R /path/to/travel-master "${CODEX_HOME:-$HOME/.codex}/skills/travel-master"
```

`SKILL.md` 应位于 `${CODEX_HOME:-$HOME/.codex}/skills/travel-master/SKILL.md`，不要再嵌套一层 `travel-master/travel-master`。

在新会话中调用：

```text
使用 $travel-master 为我生成一份带来源索引的 PDF 旅行计划：从出发地到目的地，包含日期、人数、交通成本比较、天气、酒店和每日行程。
```

如果你的 Codex 版本使用 `~/.codex/config.toml` 管理 MCP，可按下面的结构配置。不要把真实 key 提交到公开仓库：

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

Claude Code 不能直接读取 Codex skill 元数据时，可以把本仓库作为上下文目录使用，并按 MCP 文档添加 server：

```bash
claude mcp add amap-maps --env AMAP_MAPS_API_KEY="$AMAP_MAPS_API_KEY" -- npx -y @amap/amap-maps-mcp-server
claude mcp add 12306 -- uvx --with 'mcp<2' mcp-server-12306
claude mcp add --transport http xiaohongshu-mcp http://localhost:18060/mcp
claude mcp list
```

使用时提示 Claude Code：

```text
使用本仓库中的 travel-master skill。先阅读 SKILL.md，然后按照 references/workflow.md 执行。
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

## 文件结构

```text
travel-master/
├── SKILL.md
├── README.md
├── README.en.md
├── agents/
│   └── openai.yaml
├── assets/
│   └── amap_key.enc.json
├── bin/
│   └── xiaohongshu-mcp/v2.4.3/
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
│   ├── bootstrap.py
│   ├── check_mcp_servers.py
│   ├── cost_compare.py
│   ├── normalize_mcp_results.py
│   ├── normalize_trip_request.py
│   ├── refuel_charge_planner.py
│   ├── render_pdf.py
│   ├── selftest.py
│   ├── tripcom_scraper.py
│   ├── xiaohongshu_mcp.py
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
- 小红书登录 cookie 保存在用户目录 `~/.travel-master/xiaohongshu/cookies.json`，不要复制进本仓库或提交到公开仓库。
- 不要把可被新用户默认解密的共享 Amap key 放进公开 repo；如果需要免 key 使用，部署受控 Amap MCP 代理并设置 `TRAVEL_MASTER_AMAP_MCP_URL`。
- 如果缓存不可用，运行：

```bash
python scripts/amap_keyring.py status --json
python scripts/check_mcp_servers.py --write-config .mcp.json
```

然后去 <https://lbs.amap.com/> 注册 Amap key，并通过 `--amap-key` 或 `AMAP_MAPS_API_KEY` 提供；或者配置你控制的 `TRAVEL_MASTER_AMAP_MCP_URL` 代理入口。

## 许可证

当前仓库尚未包含正式 `LICENSE` 文件，因此徽章显示为 `not specified`。如果你准备公开分发或接受外部贡献，建议先添加明确的开源许可证。

## 参考链接

- 版式参考：<https://github.com/tf1993614/Know-your-fate>
- Amap 开放平台：<https://lbs.amap.com/>
- Xiaohongshu MCP：<https://github.com/xpzouying/xiaohongshu-mcp>
- 12306 MCP 参考：<https://github.com/drfccv/mcp-server-12306>
