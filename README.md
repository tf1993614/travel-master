<a id="中文"></a>

<div align="center">

# Travel Master

**面向 AI Agent 的全场景旅行路线规划 Skill（v2）：覆盖中国内地、港澳台及境外跨境行程，从出发地、目的地、日期与人数出发，完成多方案（国内/国际航班、高铁/境外铁路、自驾、租车）多币种确定性成本、补能与合规对比，输出带来源索引的双语固定模板 PDF 行程。**

<p>
  <a href="#中文"><img alt="中文" src="https://img.shields.io/badge/语言-中文默认-0f766e?style=for-the-badge"></a>
  <a href="README.en.md"><img alt="English" src="https://img.shields.io/badge/Language-English-334155?style=for-the-badge"></a>
</p>

![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![Codex Skill](https://img.shields.io/badge/Codex%20Skill-travel--master-0f766e)
![MCP](https://img.shields.io/badge/MCP-Amap%20%7C%2012306%20%7C%20FlyAI%20%7C%20Kiwi%20%7C%20TomTom-purple)
![PDF](https://img.shields.io/badge/Output-PDF%20v2-orange)
![Selftest](https://img.shields.io/badge/selftest-v2%20passing-brightgreen)
![License](https://img.shields.io/badge/license-not%20specified-lightgrey)

</div>

Travel Master 是一个零第三方运行时依赖（纯 Python 3.11+ 标准库，`amap_keyring.py` 加密缓存可选 `cryptography`）的 Codex Skill 仓库。核心设计遵循**关注点分离**：实时数据交给 MCP / 免 Key 公开接口与用户离线快照，多币种成本/补能/驾照合规/校验交给确定性脚本，最终版式交给混合 PDF v2 模板，杜绝 AI 临场编造票价、汇率、税费、续航、天气、免签断言或总价。

> **Travel Master v2（国内增强 + 境外与跨境全链路）**：支持 `trip_bundle.v2`、国内与跨境航班税费/托运行李完整度门禁、16 币种零汇差 **FX Snapshot** 折算、动态多方案四态 13 科目成本引擎、跨日累计 EV/燃油补能规划、境外自驾单源红线注册表（`CN → JP/KR/TW` 拦截与多照支持）、免 Key Open-Meteo / Frankfurter v2 / Transitous / HK MTR / 瑞士铁路与免绑卡境外地图脚本、正式激活的 `mainland` / `mainland_flights` / `overseas` / `all` 分级 MCP Profile + `--probe`、双层 `--strict` 校验器与 Chrome/`simple` 1:1 页数一致的双语混合 PDF v2 引擎（含条件 **Page 2b** 多币种账本与 **Page 4.5** Travel Prep 核对清单），同时 100% 零改动向后兼容全部既有 v1 样本且保持纯大陆零境外 Key 体验。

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

- **动态多方案四态多币种成本与推荐引擎（`cost_comparison.v2`）**：
  - 支持 7 类 **Transport Option** 模板（`self_drive`、`hsr`、`hsr_rental`、`flight_transit`、`flight_rental`、`air_rail_mix`、`custom`），结构性或法律不可行方案（如跨海自驾、`CN → JP/KR/TW` 驾照红线）标注 `not_applicable` 与明确理由；
  - 覆盖 13 项规范成本科目，强制执行航班税费与托运行李完整度门禁，并以原币种 `Money` + `scripts/fx_rates.py` 零汇差 **FX Snapshot** 按结算币精度（`JPY`/`KRW`/`VND` 0 位小数等）先科目舍入后累加；
  - 支持 4 组 **Preference Profile**（`balanced`、`budget_first`、`time_first`、`low_fatigue`）与 `<= 2.0` 平局决胜；绝不推荐 `incomplete` 方案，潜在更优未补全方案自动触发 **Blocked Contender** 条件推荐预警。
- **境外确定性数据脚本群（纯 Python 标准库、免 Key / 免绑卡优先）**：
  - **`scripts/fx_rates.py`**：主源 Frankfurter `/v2/rates`（全覆盖 16 个高频出行币种，含 `TWD`/`VND`/`MOP`）→ 备源 `open.er-api.com`（自动附法定署名）→ 可选海外末级备源 `fawazahmed0`，支持按日本地缓存；
  - **`scripts/overseas_transit.py`**：免 Key Transitous/MOTIS、香港 MTR 实时与官方票价 CSV（`fare_status: "exact"`）、瑞士 `transport.opendata.ch`，以及可选 BYOK 台湾 TDX 与 Google Routes `TRANSIT`，诚实区分精确票价、`reference_range` 与 `unavailable_schedule_only`；
  - **`scripts/overseas_maps.py`**：免绑卡 Geoapify（地理编码/路线/POI）、OpenRouteService（含 `tollways` 识别）与 OpenChargeMap 境外 EV 充电桩；
  - **`scripts/open_meteo_weather.py`**：国内 5–16 日与全部境外行程 1–16 日精确预报，`> 16` 日切换 5 年 ERA5 `historical_climate` 气候基线并自动附加 `CC BY 4.0` 署名。
- **跨日累计补能与境外自驾单源合规注册表（`energy_plan.v2` & `scripts/driving_rules_registry.py`）**：
  - 按 `(option_id, vehicle_id)` 跨日累计追踪续航里程，自动识别跨日续航超限（`stop_trigger: "cumulative"`）、酒店过夜充电重置（`overnight_charging_confirmed: true`）、未知车款租车 ADR-0005 3×3 保守预设（`rental_vehicle_assumed`）与还车满油/满电提醒（`return_refuel_reminder`）；
  - `scripts/driving_rules_registry.py` 作为单一事实源维护 `(driver_license_jurisdiction, destination_jurisdiction)` 驾照资格、双边互认、单边/IDP、左行/右行、高速贴 Vignette、ZTL 限行区与官方交通门户（不在 Markdown 复制第二份静态表）。
- **激活全量分级 MCP Profile、`--probe` 与声明式 `PROVIDER_REGISTRY`**：
  - 纯大陆行程默认仅需 `amap-maps` + `12306`（零海外 Key、零外网探测）；含国内航班推导 `mainland_flights`（免 Key Fliggy FlyAI CLI + 可选 BYOK VariFlight）；纯境外推导 `overseas`、跨境推导 `all`（正式激活 5 个境外能力槽位 + 无境外 Key 非阻断降级 + 显式 `--probe` 短超时连通性探测）；
  - `scripts/provider_registry.py` 统一管理 26 个合法 `provider_id`、区域×能力白名单、韩国 `KR` Google 路由拦截、停服/违规黑名单与法定署名。
- **双层校验器（`scripts/validate_trip_bundle.py` & `scripts/validate_overseas.py`）**：
  - 硬阻断 `errors` 覆盖拓扑、UTC 时序、硬缓冲底线、黑名单/越区源（禁 `amap` 覆港澳台/海外、禁 `12306` 覆纯海外铁路、禁 `google_maps` 路由韩国驾车/步行）、`fx_rates[]`、双向 `date_line_crossing`、两层 **Travel Prep**（含 15 法域官方门户核验与严禁断言免签红线）、驾照红线与 4 项境外自驾高危风险镜像；
  - 结构化 `warnings` 区分可自愈排程/驾驶提醒（上限 2 轮重排）与客观降级留痕（`overseas_poi_unverified`、`toll_estimate_unverified` 等）。
- **双语混合 PDF v2 引擎与双引擎 1:1 页数一致（`scripts/render_pdf.py`）**：
  - 采用 C 版双栏骨干 + B 版 2×2 方案对比看板 + 紧凑登机牌航班头卡（含 `跨国际日期变更线` 徽章）+ 条件 **Page 2b** 多币种分项账本 + 境外双语酒店/餐饮表 + 条件 **Page 4.5** 可勾选 **Travel Prep** 核对清单（`> 4` 条建议自动拆 2 页）；
  - 纯 `Mainland China`（`<= 6` 科目）与 v1 样本自动折叠回标准 5 段版式，零境外字段泄漏；支持简/繁/日/韩多脚本 CJK 字体栈与 Chrome / `simple` 1:1 页数一致。
- **按需上下文加载与 Trip.com 安全策略**：
  - 境外工作流（`references/overseas-workflow.md`）与 15 法域官方门户索引（`references/travel-prep-portals.md`）仅在涉及 `Overseas` / **Border Crossing** 时按需加载；`SKILL.md` 严守 `<= 110` 行上限；
  - Trip.com 默认仅解析用户本地快照，触发 `blocked_page_detected` 立即停止，严禁绕过验证码或登录门禁。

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

### 示例 3：境外跨境多币种、驾照红线预筛与 Travel Prep（日本 / 申根 / 港澳）

```text
使用 $travel-master 规划上海出发至巴黎进、苏黎世与米兰出的 9 天 8 晚开口程欧洲游，3 人持中国内地护照与内地驾照。
请对比跨国租车自驾与城际铁路方案，覆盖申根签证、瑞士高速贴 Vignette、意大利 ZTL 限行区、EUR/CHF 多币种账本与双语 PDF。
```

### 本地自检与核心脚本命令

```bash
# 1. 运行全量离线回归（M1 + M2）及 Chrome / simple 双引擎 1:1 页数门禁
PYTHONDONTWRITEBYTECODE=1 python3 scripts/selftest.py --milestone all --require-chrome -v

# 仅跑 M1 国内回归门禁
PYTHONDONTWRITEBYTECODE=1 python3 scripts/selftest.py --milestone m1 --require-chrome -v

# 2. 对 M1 + M2 Golden 样本执行 --strict 门禁校验（第 4 套降级样本预期常规 valid:true / --strict 返回非零）
python3 scripts/validate_trip_bundle.py fixtures/v2/cn_flight_rental_sanya.json --strict --json
python3 scripts/validate_trip_bundle.py fixtures/v2/cn_ev_multiday_hangzhou.json --strict --json
python3 scripts/validate_trip_bundle.py fixtures/v2/hmt_hsr_hk_macao.json --strict --json
python3 scripts/validate_trip_bundle.py fixtures/v2/overseas_jp_redline_tokyo_osaka.json --strict --json
python3 scripts/validate_trip_bundle.py fixtures/v2/overseas_schengen_openjaw_drive.json --strict --json
python3 scripts/validate_trip_bundle.py fixtures/v2/overseas_degraded_idl_us.json --json

# 可选（手动 opt-in，不随 selftest/CI 自动执行）：实测当前网络下免 Key 与已配置 BYOK 端点可达性
python3 scripts/smoke_live_sources.py --format markdown

# 3. 请求规范化 -> 按行程推导 Profile -> 静态依赖检查（或显式 --probe 探测）
python3 scripts/normalize_trip_request.py fixtures/v2/sample_request_v2.json --schema v2 --inspect-meta --pretty -o /tmp/trip_skeleton.json
python3 scripts/bootstrap.py --trip-request /tmp/trip_skeleton.json --json
python3 scripts/check_mcp_servers.py --trip-request /tmp/trip_skeleton.json --json
python3 scripts/check_mcp_servers.py --profile overseas --probe --probe-timeout 4.0 --json

# 4. 境外确定性采集与驾照合规单源预筛
python3 scripts/driving_rules_registry.py --license CN --destination JP --json
python3 scripts/driving_rules_registry.py --license CN --destination FR,CH,IT --origin CN --json
python3 scripts/fx_rates.py --base CNY --quotes HKD,MOP,JPY,EUR,CHF --pretty
python3 scripts/overseas_transit.py --provider hk_mtr --line AEL --origin HOK --destination AIR --pretty
python3 scripts/overseas_maps.py --provider ocm --mode ev --coords "46.842,8.634" --route-id route-zrh-mil --pretty

# 5. 配置 Codex MCP（profile 隔离非破坏性写入 ~/.codex/config.toml）
python3 scripts/configure_mcp.py --profile mainland --json
python3 scripts/configure_mcp.py --profile mainland_flights --json
python3 scripts/configure_mcp.py --profile overseas --json
python3 scripts/configure_mcp.py --profile all --json

# 6. 生成非 Codex 客户端通用 MCP JSON（绝不写入任何裸 BYOK Key）
python3 scripts/check_mcp_servers.py --write-config .mcp.json

# 7. 显式将 v1 Trip Bundle 持久化升级为 v2
python3 scripts/trip_bundle_v2.py upgrade fixtures/sample_mcp_bundle.json --pretty -o /tmp/upgraded_v2.json
```

如果本机可解密 `assets/amap_key.enc.json`，国内配置命令会优先使用本地加密缓存的 Amap key；否则拒绝写入占位符，并提示前往 <https://lbs.amap.com/> 申请 key 或配置 `TRAVEL_MASTER_AMAP_MCP_URL` 代理。若返回 `restart_required: true`，请重启当前 Codex agent/session 后再执行实时 MCP 查询。

## 安装与接入

### 获取仓库

```bash
git clone https://github.com/tf1993614/travel-master.git
cd travel-master
PYTHONDONTWRITEBYTECODE=1 python3 scripts/selftest.py --milestone all --require-chrome
```

### 必要文件与运行环境

完整安装时请保留以下路径：`SKILL.md`、`GLOSSARY.md`、`agents/openai.yaml`、`references/`、`scripts/`、`templates/`、`fixtures/`、`tests/`，以及可选的本机绑定加密缓存 `assets/amap_key.enc.json`。

- **Python 3.11+**：所有规划/汇率/境外铁路/境外地图/自驾注册表/成本/补能/天气/校验/PDF 脚本均使用标准库（可选 `pip install cryptography` 仅用于 `scripts/amap_keyring.py`）。
- **Chrome / Chromium**（推荐）：用于精确 HTML/CSS 打印；缺失时 `render_pdf.py --pdf-engine auto` 自动回退至 1:1 页数一致的纯 Python `simple` 引擎。
- **Node.js (`npx`) & `uvx`**：用于 Amap MCP、12306 MCP 与可选 TomTom/VariFlight MCP；纯大陆国内行程零海外依赖，境外可选免绑卡 BYOK 环境变量详见 [references/mcp-setup.md](references/mcp-setup.md)。

### Codex

```bash
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
cp -R /path/to/travel-master "${CODEX_HOME:-$HOME/.codex}/skills/travel-master"
python3 "${CODEX_HOME:-$HOME/.codex}/skills/travel-master/scripts/configure_mcp.py" --json
```

`SKILL.md` 应位于 `${CODEX_HOME:-$HOME/.codex}/skills/travel-master/SKILL.md`，不要多嵌套一层目录。`agents/openai.yaml` 严守 `amap-maps` + `12306` 国内双工具基线，不会向纯国内用户索要海外工具或海外 Key。

### Claude Code

```bash
claude mcp add amap-maps --env AMAP_MAPS_API_KEY="$AMAP_MAPS_API_KEY" -- npx -y @amap/amap-maps-mcp-server
claude mcp add 12306 -- uvx --with 'mcp<2' mcp-server-12306
claude mcp list
```

提示 Claude Code：`使用本仓库中的 travel-master skill，先阅读 SKILL.md，按行程区域加载 references/workflow.md（涉境外或跨境时按需加载 references/overseas-workflow.md 与 references/travel-prep-portals.md）。`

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
├── SKILL.md                        # 精简主入口路由（<= 110 行，已激活境外/跨境路由）
├── GLOSSARY.md                     # 17 个核心领域术语单一事实源
├── README.md / README.en.md
├── agents/openai.yaml              # Codex Skill 声明（严格保留 amap-maps + 12306 国内基线）
├── docs/adr/0001..0006-*.md        # v2 架构决策记录
├── fixtures/
│   ├── sample_mcp_bundle.json      # v1 广州->桂林兼容基线（SHA-256 锁定，零改动保留）
│   ├── sample_request.json / sample_tripcom_snapshot.json / tripcom/ / wttr/
│   └── v2/
│       ├── cn_flight_rental_sanya.json            # M1 Golden 1：北京->三亚 6 日航空+未知车款租车
│       ├── cn_ev_multiday_hangzhou.json           # M1 Golden 2：上海->杭州/安吉 3 日纯电累计补能+高铁
│       ├── hmt_hsr_hk_macao.json                  # M2 Golden 1：深圳->香港/澳门 3 日跨境高铁+HKD/MOP
│       ├── overseas_jp_redline_tokyo_osaka.json   # M2 Golden 2：上海->东京/大阪 6 日驾照红线+新干线区间
│       ├── overseas_schengen_openjaw_drive.json   # M2 Golden 3：上海->巴黎/苏黎世/米兰 9 日开口程自驾+Page 4.5 拆页
│       ├── overseas_degraded_idl_us.json          # M2 Golden 4：上海->美西 5 日双向跨日界线+无Key降级
│       ├── open_meteo/                            # 离线地名/16日预报/ERA5气候样本
│       ├── fx/                           # Frankfurter v2 / ExchangeRate-API / fawazahmed0 离线样本
│       ├── overseas_transit/             # Transitous / HK MTR / 瑞士 SBB / TDX / Google 离线样本
│       ├── overseas_maps/                # Geoapify / ORS / OpenChargeMap 离线样本
│       └── sample_request_v2.json / sample_mcp_results_v2.json
├── references/                     # 11 份核心与按需参考文档（含 overseas-workflow.md & travel-prep-portals.md）
├── scripts/
│   ├── trip_bundle_v2.py           # v2 索引共享领域核心（TripBundle/OptionView、FX 结算、目录）与 upgrade CLI
│   ├── v1_compat.py                # 隔离的 v1 内存适配、持久化升级、校验与成本/补能兼容层
│   ├── provider_registry.py        # 声明式 26 源白名单/黑名单/法定署名与检查 CLI
│   ├── driving_rules_registry.py   # 境外自驾驾照红线与交规单一事实源（库 + 只读 CLI）
│   ├── normalize_trip_request.py   # v1/v2 请求规范化与 --inspect-meta
│   ├── normalize_mcp_results.py    # 事实池与注册表 Source Entry 规范化
│   ├── bootstrap.py / configure_mcp.py / check_mcp_servers.py  # 全量 4 Profile + --probe
│   ├── amap_keyring.py             # Amap 本机加密缓存（仅限 Amap）
│   ├── open_meteo_weather.py       # 免 Key 16 天预报 & >16 天 ERA5 历史气候基线
│   ├── fx_rates.py                 # 免 Key 多币种 FX Snapshot 与按日本地缓存
│   ├── overseas_transit.py         # 境外铁路与区域公交确定性采集器
│   ├── overseas_maps.py            # 免绑卡 Geoapify / ORS / OpenChargeMap 备选脚本
│   ├── wttr_weather.py             # wttr.in 天气备源
│   ├── tripcom_scraper.py          # Trip.com 酒店/航班 v2 离线快照解析器
│   ├── cost_compare.py             # cost_comparison.v2 四态 13 科目多币种推荐引擎
│   ├── refuel_charge_planner.py    # energy_plan.v2 跨日累计补能与 3×3 租车预设
│   ├── validate_trip_bundle.py / validate_overseas.py  # 双层校验器 v2 与单上下文境外合规子阶段
│   ├── render_pdf.py               # 双语混合 PDF v2 文档规划与 HTML 投影（Page 2b 账本 / Page 4.5 Travel Prep）
│   ├── pdf_backend.py              # 双引擎 PDF 适配器（Chrome / Adobe-GB1-2 simple / 页数校验）
│   ├── check_repo_hygiene.py       # 仓库静态卫生守卫（纯 stdlib / v1 锁定 / 全局 250 行函数上限）
│   ├── smoke_live_sources.py       # 独立 opt-in 在线连通性冒烟工具（绝不随 selftest/CI 运行）
│   └── selftest.py                 # 统一离线测试编排器（--milestone m1|m2|all / --require-chrome）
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

- `assets/amap_key.enc.json` 仅为本机/当前用户绑定的 Amap 加密缓存，不可移植，且严禁扩展保存新增 BYOK 密钥（如 `VARIFLIGHT_API_KEY`、`TOMTOM_API_KEY`、`GEOAPIFY_API_KEY`、`ORS_API_KEY`、`OCM_API_KEY`、`GOOGLE_MAPS_API_KEY`、`HERE_API_KEY`、`SERPAPI_API_KEY`、`TDX_CLIENT_ID`/`TDX_CLIENT_SECRET`）。
- 新增 BYOK 密钥仅通过环境变量或用户级 `~/.codex/config.toml` 配置，绝不写入仓库 `.mcp.json`，且所有脚本禁止向 stdout/stderr、`sources[].url` 或 `--probe` 报错打印真实密钥。
- 不要把可被新用户默认解密的共享 Amap key 提交到公开仓库；免 key 部署请设置受控代理 `TRAVEL_MASTER_*_MCP_URL`（完整清单见 [references/mcp-setup.md](references/mcp-setup.md)）。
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
- Frankfurter API v2：<https://frankfurter.dev/>
