<a id="中文"></a>

<div align="center">

# Travel Master

**面向 AI Agent 的旅行路线规划 Skill（v2 M1）：从出发地、目的地、日期与人数出发，完成多方案（国内航班 / 高铁 / 自驾 / 租车）确定性成本与补能对比，输出带来源索引的固定模板 PDF 行程。**

<p>
  <a href="#中文"><img alt="中文" src="https://img.shields.io/badge/语言-中文默认-0f766e?style=for-the-badge"></a>
  <a href="README.en.md"><img alt="English" src="https://img.shields.io/badge/Language-English-334155?style=for-the-badge"></a>
</p>

![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![Codex Skill](https://img.shields.io/badge/Codex%20Skill-travel--master-0f766e)
![MCP](https://img.shields.io/badge/MCP-Amap%20%7C%2012306%20%7C%20FlyAI-purple)
![PDF](https://img.shields.io/badge/Output-PDF%20v2-orange)
![Selftest](https://img.shields.io/badge/selftest-M1%20passing-brightgreen)
![License](https://img.shields.io/badge/license-not%20specified-lightgrey)

</div>

Travel Master 是一个零第三方运行时依赖（纯 Python 3.11+ 标准库，`amap_keyring.py` 加密缓存可选 `cryptography`）的 Codex Skill 仓库。核心设计遵循**关注点分离**：实时数据交给 MCP / 免 Key 公开接口与用户离线快照，成本/补能/校验交给确定性脚本，最终版式交给混合 PDF v2 模板，杜绝 AI 临场编造票价、税费、续航、天气或总价。

> **M1 里程碑（国内规划增强与航空）已封版**：全面支持 `trip_bundle.v2`、国内航班税费/托运行李完整度门禁、动态多方案四态 13 科目成本引擎、跨日累计 EV/燃油补能规划、免 Key Open-Meteo 16 天/气候基线天气、分级 MCP Profile、双层 `--strict` 校验器与 Chrome/`simple` 1:1 页数一致的混合 PDF v2 引擎，并 100% 零改动向后兼容全部既有 v1 样本。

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

- **动态多方案四态成本与推荐引擎（`cost_comparison.v2`）**：
  - 支持 7 类 **Transport Option** 模板（`self_drive`、`hsr`、`hsr_rental`、`flight_transit`、`flight_rental`、`air_rail_mix`、`custom`），结构性不可行方案标注 `not_applicable` 与明确理由；
  - 覆盖 13 项规范成本科目，对国内航班强制执行税费与托运行李完整度门禁（杜绝裸票价直接比全包方案）；
  - 支持 4 组 **Preference Profile**（`balanced`、`budget_first`、`time_first`、`low_fatigue`）与 `<= 2.0` 平局决胜；绝不推荐 `incomplete` 方案，潜在更优未补全方案自动触发 **Blocked Contender** 条件推荐预警。
- **跨日累计补能与未知车款租车预设（`energy_plan.v2`）**：
  - 按 `(option_id, vehicle_id)` 跨日累计追踪续航里程，自动识别跨日续航超限（`stop_trigger: "cumulative"`）、酒店过夜充电重置（`overnight_charging_confirmed: true`）与租车末段满油/满电还车提醒（`return_refuel_reminder`）；
  - 目的地租车未指定具体车款时套用 ADR-0005 3×3 保守物理预设并强制披露 `rental_vehicle_assumed` 风险（绝不硬编码油价/电价）。
- **分级 MCP Profile 与声明式 `PROVIDER_REGISTRY`**：
  - 纯大陆行程默认仅需 `amap-maps` + `12306`（零海外 Key、零外网探测）；含航空行程自动推导 `mainland_flights`（检查免 Key Fliggy FlyAI CLI 与可选 BYOK VariFlight MCP）；`overseas`/`all` 预留至 M2；
  - `scripts/provider_registry.py` 统一管理区域×能力白名单、停服/违规黑名单与法定署名（如 Open-Meteo `CC BY 4.0`）。
- **免 Key 长窗口天气（`scripts/open_meteo_weather.py`）**：
  - 国内 1–4 日优先 Amap MCP，5–16 日使用 Open-Meteo 精确预报，`> 16` 日切换 5 年 ERA5 `historical_climate` 气候基线并自动附加 `CC BY 4.0` 署名。
- **双层校验器与 `--strict` 门禁（`scripts/validate_trip_bundle.py`）**：
  - 输出结构化 `errors`（硬阻断：拓扑/UTC 时序/硬缓冲底线/黑名单源/高危缺风险）与 `warnings`（可自愈排程质量告警上限 2 轮重排 vs 客观降级留痕）；Golden 样本零错零警通过 `--strict`。
- **混合 PDF v2 引擎与双引擎 1:1 页数一致（`scripts/render_pdf.py`）**：
  - 采用 C 版双栏骨干 + B 版 2×2 方案对比看板 + 紧凑登机牌航班头卡 + 条件 **Page 2b** 分项账本（主推方案 `> 6` 非零科目或含外币时触发）+ 条件 **Page 4.5** 骨架；
  - 纯 `Mainland China`（`<= 6` 科目）与 v1 样本自动折叠回标准 5 段版式，零境外字段泄漏；支持多脚本 CJK 字体栈，并通过纯 Python PDF 页数解析保证 Chrome 与 `simple` 引擎 1:1 页数一致。
- **Trip.com 安全策略**：默认只解析本地 HTML/JSON 快照（v2 支持航班税费、托运行李与退改规字段）；触发 `blocked_page_detected` 立即停止，严禁绕过验证码或登录门禁。

## 快速使用

### 示例 1：国内跨海航空 + 未知车款租车（北京 → 三亚 6 日）

```text
使用 $travel-master 规划北京到三亚 6 天 5 晚亲子海岛游，4 人出行，需要托运行李。
对比直飞 + 三亚机场租 SUV（未定具体车款）与直飞 + 打车方案，并说明为什么不适合全程自驾。
请结合 Open-Meteo 6 天天气预报、高德路线/POI 与还车满油提醒，输出带来源索引的 PDF 行程。
```

### 示例 2：自有纯电跨日累计补能 + 高铁多偏好对比（上海 → 杭州 / 安吉 3 日）

```text
使用 $travel-master 规划上海到杭州西湖和安吉 3 天 2 晚行程，2 人出行。
我们开自有纯电车（Model Y，可用续航 360 km），请对比纯电自驾、高铁往返和高铁 + 杭州东站租车三种方案，
输出跨日累计快充站与酒店过夜充电重置规划，并生成标准 5 段 PDF 行程。
```

### 示例 3：家庭亲子短中线多方案对比（广州 → 桂林 / 阳朔 5 日，v1 兼容）

```text
使用 $travel-master 帮我规划一家三口从广州到桂林、阳朔的 5 天亲子游，
比较全程自驾、全程高铁与高铁 + 租车三种方案，核验路线、天气、酒店和补能点，输出 PDF。
```

### 本地自检与核心脚本命令

```bash
# 1. 运行 M1 全量离线回归与 Chrome / simple 双引擎 1:1 页数门禁
PYTHONDONTWRITEBYTECODE=1 python3 scripts/selftest.py --milestone m1 --require-chrome -v

# 2. 对 v1 与 M1 Golden 样本执行 --strict 零错零警门禁校验
python3 scripts/validate_trip_bundle.py fixtures/v2/cn_flight_rental_sanya.json --strict --json
python3 scripts/validate_trip_bundle.py fixtures/v2/cn_ev_multiday_hangzhou.json --strict --json

# 3. 请求规范化 -> 按行程推导 Profile -> 静态依赖检查
python3 scripts/normalize_trip_request.py fixtures/v2/sample_request_v2.json --schema v2 --inspect-meta --pretty -o /tmp/trip_skeleton.json
python3 scripts/bootstrap.py --trip-request /tmp/trip_skeleton.json --json
python3 scripts/check_mcp_servers.py --trip-request /tmp/trip_skeleton.json --json

# 4. 配置 Codex MCP（profile 隔离非破坏性写入 ~/.codex/config.toml）
python3 scripts/configure_mcp.py --profile mainland --json
python3 scripts/configure_mcp.py --profile mainland_flights --json

# 5. 生成非 Codex 客户端通用 MCP JSON（绝不写入裸 VARIFLIGHT_API_KEY）
python3 scripts/check_mcp_servers.py --write-config .mcp.json

# 6. 显式将 v1 Trip Bundle 持久化升级为 v2
python3 scripts/trip_bundle_v2.py upgrade fixtures/sample_mcp_bundle.json --pretty -o /tmp/upgraded_v2.json
```

如果本机可解密 `assets/amap_key.enc.json`，上述配置命令会优先使用本地加密缓存的 Amap key；否则拒绝写入占位符，并提示前往 <https://lbs.amap.com/> 申请 key 或配置 `TRAVEL_MASTER_AMAP_MCP_URL` 代理。若返回 `restart_required: true`，请重启当前 Codex agent/session 后再执行实时 MCP 查询。

## 安装与接入

### 获取仓库

```bash
git clone https://github.com/tf1993614/travel-master.git
cd travel-master
PYTHONDONTWRITEBYTECODE=1 python3 scripts/selftest.py --milestone m1 --require-chrome
```

### 必要文件与运行环境

完整安装时请保留以下路径：`SKILL.md`、`GLOSSARY.md`、`agents/openai.yaml`、`references/`、`scripts/`、`templates/`、`fixtures/`、`tests/`，以及可选的本机绑定加密缓存 `assets/amap_key.enc.json`。

- **Python 3.11+**：所有规划/成本/补能/天气/校验/PDF 脚本均使用标准库（可选 `pip install cryptography` 仅用于 `scripts/amap_keyring.py`）。
- **Chrome / Chromium**（推荐）：用于精确 HTML/CSS 打印；缺失时 `render_pdf.py --pdf-engine auto` 自动回退至 1:1 页数一致的纯 Python `simple` 引擎。
- **Node.js (`npx`) & `uvx`**：分别用于 Amap MCP 与 12306 MCP（缺 `uvx` 可参考 `references/mcp-setup.md` 使用 `pipx`）；航空查询可选本地 `flyai` CLI 或 `VARIFLIGHT_API_KEY`。

### Codex

```bash
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
cp -R /path/to/travel-master "${CODEX_HOME:-$HOME/.codex}/skills/travel-master"
python3 "${CODEX_HOME:-$HOME/.codex}/skills/travel-master/scripts/configure_mcp.py" --json
```

`SKILL.md` 应位于 `${CODEX_HOME:-$HOME/.codex}/skills/travel-master/SKILL.md`，不要多嵌套一层目录。`agents/openai.yaml` 保持 `amap-maps` + `12306` 国内双工具基线，不会向纯国内用户索要海外工具或海外 Key。

### Claude Code

```bash
claude mcp add amap-maps --env AMAP_MAPS_API_KEY="$AMAP_MAPS_API_KEY" -- npx -y @amap/amap-maps-mcp-server
claude mcp add 12306 -- uvx --with 'mcp<2' mcp-server-12306
claude mcp list
```

提示 Claude Code：`使用本仓库中的 travel-master skill，先阅读 SKILL.md，然后严格按 references/workflow.md 执行。`

### opencode

```json
{
  "mcp": {
    "servers": {
      "amap-maps": {
        "type": "local",
        "command": ["npx", "-y", "@amap/amap-maps-mcp-server"],
        "environment": { "AMAP_MAPS_API_KEY": "{env:AMAP_MAPS_API_KEY}" }
      },
      "12306": {
        "type": "local",
        "command": ["uvx", "--with", "mcp<2", "mcp-server-12306"]
      }
    }
  }
}
```

## 文件结构

```text
travel-master/
├── SKILL.md                        # 精简主入口路由（<= 110 行）
├── GLOSSARY.md                     # 16 个核心领域术语单一事实源
├── README.md / README.en.md
├── agents/openai.yaml              # Codex Skill 声明（amap-maps + 12306 国内基线）
├── docs/adr/0001..0006-*.md        # v2 架构决策记录
├── fixtures/
│   ├── sample_mcp_bundle.json      # v1 广州->桂林兼容基线（零改动保留）
│   ├── sample_request.json
│   ├── sample_tripcom_snapshot.json
│   ├── tripcom/                    # sample_hotel.html, sample_flight.html, sample_flight_v2.html
│   ├── wttr/sample_guilin.json
│   └── v2/
│       ├── cn_flight_rental_sanya.json   # M1 Golden 1：北京->三亚 6 日航空+未知车款租车
│       ├── cn_ev_multiday_hangzhou.json  # M1 Golden 2：上海->杭州/安吉 3 日纯电累计补能+高铁
│       ├── open_meteo/                   # 离线地名/16日预报/ERA5气候样本
│       ├── sample_request_v2.json
│       └── sample_mcp_results_v2.json
├── references/                     # 9 份国内核心参考文档（工作流/契约/成本/MCP/PDF/Trip.com/评估）
├── scripts/
│   ├── trip_bundle_v2.py           # v2 共享领域核心、v1 内存适配与 upgrade CLI
│   ├── provider_registry.py        # 声明式数据源白名单/黑名单/法定署名与检查 CLI
│   ├── normalize_trip_request.py   # v1/v2 请求规范化与 --inspect-meta
│   ├── normalize_mcp_results.py    # 事实池与注册表 Source Entry 规范化
│   ├── bootstrap.py / configure_mcp.py / check_mcp_servers.py  # 分级 Profile 与静态检查
│   ├── amap_keyring.py             # Amap 本机加密缓存（仅限 Amap）
│   ├── open_meteo_weather.py       # 免 Key 16 天预报 & >16 天 ERA5 历史气候基线
│   ├── wttr_weather.py             # wttr.in 天气备源
│   ├── tripcom_scraper.py          # Trip.com 酒店/航班 v2 离线快照解析器
│   ├── cost_compare.py             # cost_comparison.v2 四态 13 科目多维推荐引擎
│   ├── refuel_charge_planner.py    # energy_plan.v2 跨日累计补能与 3×3 租车预设
│   ├── validate_trip_bundle.py     # 双层校验器 v2 与 --strict 门禁
│   ├── render_pdf.py               # 混合 PDF v2 确定性预分页与双引擎 1:1 渲染
│   └── selftest.py                 # 统一离线测试编排器（--milestone / --require-chrome）
├── templates/                      # travel_plan.html.j2, travel_plan.css
└── tests/                          # 纯 stdlib unittest 分层测试套件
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

- `assets/amap_key.enc.json` 仅为本机/当前用户绑定的 Amap 加密缓存，不可移植，且严禁扩展保存新增 BYOK 密钥（如 `VARIFLIGHT_API_KEY`）。
- 新增 BYOK 密钥仅通过环境变量或用户级 `~/.codex/config.toml` 配置，绝不写入仓库 `.mcp.json`，且所有脚本禁止向 stdout/stderr 打印真实密钥。
- 不要把可被新用户默认解密的共享 Amap key 提交到公开仓库；免 key 部署请设置受控代理 `TRAVEL_MASTER_AMAP_MCP_URL`。
- 查看缓存状态或重新配置：

```bash
python3 scripts/amap_keyring.py status --json
python3 scripts/check_mcp_servers.py --write-config .mcp.json
```

## 许可证

当前仓库尚未包含正式 `LICENSE` 文件，因此徽章显示为 `not specified`。公开分发或接受外部贡献前建议添加明确的开源许可证。

## 参考链接

- 版式参考：<https://github.com/tf1993614/Know-your-fate>
- Amap 开放平台：<https://lbs.amap.com/>
- 12306 MCP：<https://github.com/drfccv/mcp-server-12306>
- Open-Meteo API（CC BY 4.0）：<https://open-meteo.com/>
