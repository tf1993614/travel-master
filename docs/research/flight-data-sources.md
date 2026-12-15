# 国内外航班班次与票价数据源调研（MCP 与开放 API）

> 调研日期：2026-12-15  
> 适用项目：`travel-master`（依据 [`GLOSSARY.md`](../../GLOSSARY.md) 术语：`Trip Bundle`、`Travel Region` [`Mainland China` / `Overseas`]、`Border Crossing`、`Transport Option`、`Transport Leg`、`Source Entry`）  
> 核心约束：**零强制付费订阅**、**免 Key 或个人免费额度 BYOK 优先**、**绝不绕过验证码/登录反爬**、**所有事实核验自一手官方文档/源码**。

---

## 1. 核心结论与推荐分层架构

### 1.1 关键事实更新（截至 2026-12）

1. **传统海外“免费个人 GDS API”基本终结**：
   - **Amadeus Self-Service 已于 2026-07-17 永久关停**（2026 年 2 月暂停注册，7 月 17 日停用所有 Self-Service Key 与 `test.api.amadeus.com`，官方 `amadeus4dev/amadeus-python` 等仓库全部只读归档），仅保留商业合同制 Enterprise API。
   - **Kiwi.com Tequila API** 已关闭自助注册，转为仅限邀请的 B2B 合作模式；但 Kiwi.com 推出了**官方免 Key 远程 MCP（`https://mcp.kiwi.com`）**。
   - **Duffel** 虽无月费，但 Test Mode 仅有虚拟航司 `Duffel Airways (ZZ)`；Live Mode 需企业/KYC 审核与绑卡，且免费搜索额度绑定成交量（1,500 次/确认订单），**纯比价 0 订单场景免费额度为 0**（每次搜索收 `$0.005`）。
2. **中国国内市场在 2025–2026 年出现官方 MCP 突破，但传统 OTA/中航信开放平台仍严格 B2B 封闭**：
   - 携程/Trip.com 开放平台、携程商旅 MCP、去哪儿开放平台、航旅纵横/中航信均**不向个人开发者开放实时票价 API**；12306 从未公开官方 API。
   - **飞猪官方 FlyAI（`alibaba-flyai/flyai-skill` / `@fly-ai/flyai-cli`，底层接飞猪 MCP）** 支持零配置免 Key 体验与可选免费 `FLYAI_API_KEY`，原生中国大陆直连，覆盖国内与跨境/国际航班，是目前最契合国内与跨境零门槛起步的一手官方源。
   - **飞常准 AI 开放平台（`ai.variflight.com` / `variflight/variflight-mcp`）** 提供官方远程 MCP 与零依赖 HTTP API，注册赠**一次性 ¥50（5,000 积分）体验额度**（无强制月费，支持支付宝/Stripe 按量预充），覆盖国内全量与国际航线，兼顾班次、结构化票价与准点率/舒适度/行李信息。
3. **没有任何免费/轻量 MCP 能一次性提供完整的“退改签细则 + 税费明细 + 托运行李政策”**：
   - 飞猪 FlyAI、飞常准、Kiwi MCP、SerpApi（基础接口）均在退改签费用表或行李细则上存在缺口，必须以直达预订链（`jumpUrl` / `bookingUrl`）+ 现有 `scripts/tripcom_scraper.py` 离线快照解析做交叉核验与深度字段补齐。

### 1.2 面向 `travel-master` 的推荐路由架构

| 场景（按 `Travel Region` & `Border Crossing`） | 首选主源（Primary） | 备选 / 交叉比价源（Fallback） | 深度票规与离线兜底（Verification） |
| :--- | :--- | :--- | :--- |
| **`Mainland China`（中国大陆境内航班）** | **飞猪 FlyAI**（`@fly-ai/flyai-cli` / 飞猪 MCP，免 Key 起步，大陆直连） | **飞常准 Aviation MCP / HTTP API**（BYOK，¥50 一次性试用，补充准点率、航站楼、原始舱位价与中转） | **`scripts/tripcom_scraper.py`** 解析用户手动保存的携程/Trip.com 快照（核验含税总价、行李额、退改规则） |
| **`Border Crossing`（大陆 ↔ 港澳台/国际跨境）** | **飞猪 FlyAI**（中文/人民币视角、含国内航司直连库存） + **Kiwi.com 官方 MCP**（免 Key，补充海外航司与廉航） | **SerpApi Google Flights API / MCP**（BYOK，250 次/月免费循环额度，需海外网络可达，补充 `price_insights` 与 `baggage_prices`）或 **飞常准** | **`scripts/tripcom_scraper.py`** 解析用户保存的 Trip.com 国际航班快照（统一币种、补齐行李与退改条款） |
| **`Overseas`（纯海外航段）** | **Kiwi.com 官方远程 MCP**（`https://mcp.kiwi.com`，免 Key 免费） | **SerpApi Google Flights API / MCP**（BYOK，250 次/月循环额度，字段最全且含 `booking_options`） | 用户跳转官方 `bookingUrl` 核验（Kiwi 虚拟联程须强制标注自助中转风险与额外缓冲） |
| **仅班次/实时动态/延误核验（无票价需求）** | **飞常准 Aviation MCP**（国内最优） | **AeroDataBox / AirLabs / FlightAware AeroAPI**（仅海外参考，均无票价） | 航司官网/官方 App 快照 |

---

## 2. 候选数据源总览对比表

> 字段完整度说明：`●` 完整结构化返回，`◐` 部分/需二次调用或仅文本提示，`○` 缺失。

| 候选数据源 | 类型 | 国内覆盖 | 国际覆盖 | 认证与免费额度 | 商业/信用卡门槛 | 航班/时刻 | 经停/耗时 | 票价/币种 | 行李 | 退改规则 | 溯源时间戳 | 大陆直连可达性 | 综合建议 |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :--- |
| **飞猪 FlyAI (`flyai-cli` / MCP)** | 官方 OTA CLI/MCP | **高** | **中高** | 免 Key 体验 + 可选免费 `FLYAI_API_KEY` | 无（基础只读） | ● (无时区偏移) | ● | ● (CNY) | ○ | ○ | ○ (有 `jumpUrl`) | **原生直连** | **主推（国内+跨境）** |
| **飞常准 VariFlight Aviation MCP** | 官方航旅 MCP/API | **极高** | **中高** | 个人 BYOK / OAuth 2.1；一次性 ¥50 试用（约 100–200 次） | 无强制月费（预付积分制） | ● (含航站楼/准点) | ● | ● (`getFlightPriceByCities`) | ◐ (`flightHappinessIndex`) | ○ | ◐ | **原生直连** | **主推（BYOK 补充）** |
| **Kiwi.com 官方 MCP (`mcp.kiwi.com`)** | 官方远程 MCP | **低–中** | **高** (强廉航/联程) | 免 Key、免费远程 HTTP MCP | 无（需支持远程 MCP 客户端） | ● | ● | ● | ◐ | ○ | ○ (有 `bookingUrl`) | **海外托管（未验证直连稳定性）** | **主推（海外免 Key）** |
| **SerpApi Google Flights (+ MCP)** | 商业聚合 API/MCP | **中** (缺本土深折/部分廉航) | **极高** | 个人 BYOK；**250 次/月循环免费**（50 次/小时） | 无需信用卡 | ● (无时区偏移) | ● | ● (多币种 + 价格洞察) | ◐ (`baggage_prices` 需二次调用) | ◐ (仅 `extensions` 简述) | ● (`search_metadata.created_at`) | **不可直连（需海外代理/中转）** | **主推（海外 BYOK）** |
| **SearchApi.io Google Flights** | 商业聚合 API | 中 | 极高 | 一次性 100 次免费 | 之后 $40/月订阅 | ● | ● | ● | ◐ | ◐ | ● | 不可直连 | 备选（不如 SerpApi 持续免费） |
| **Amadeus Self-Service** | 传统 GDS API | — | — | **2026-07-17 已永久关停** | 仅剩商业合同 Enterprise | — | — | — | — | — | — | — | **淘汰（已下线）** |
| **Duffel Flights API** | 现代 NDC/GDS API | 低–中 (含东航/南航) | 极高 (~300 航司) | Sandbox 仅虚拟航司 `ZZ`；Live 0 订单无免费搜索 | **需企业 KYC + 绑卡**；超比收 `$0.005`/次 | ● (ISO 8601) | ● | ● (含税明细) | ● | ● (`conditions`) | ● (`expires_at`) | 海外托管（直连不稳定） | **淘汰（0 成交无免费额度+KYC）** |
| **Kiwi.com Tequila API** | B2B 搜索 API | 低–中 | 高 | **已关闭公开注册**（仅邀请） | 需 B2B 商务审核 | ● | ● | ● | ● | ◐ | ● | 海外托管 | **淘汰（无个人入口）** |
| **Skyscanner Travel APIs** | 联盟比价 API | 中 | 极高 | 无前置月费，但**禁止纯比价不导流** | 需严格 Partner 商务审核 | ● | ● | ● | ◐ | ○ | ● | 海外托管 | **淘汰（审批与导流门槛）** |
| **Travelpayouts / Aviasales Data API** | 联盟缓存 API | 低 | 中–高 | 联盟免费 Token（200 次/时） | 实时搜索需 ~5 万 MAU | ◐ | ◐ | ◐ (**2–7 天缓存价**) | ○ | ○ | ● (`expires_at`) | 海外托管 | **仅可作历史低价参考** |
| **`fast-flights` / `punitarani/fli`** | 开源 Google 爬虫/MCP | 中 | 极高 | 免 Key | 无 | ◐ (`fast-flights` 缺航班号) | ● | ● | ○ | ○ | ○ | **被墙（需代理）** | **不推荐作为主源（TOS+反爬风险）** |
| **`xiaonie7/FlightTicketMCP`** | 社区爬虫 MCP | — | — | 开源脚本（无头浏览器爬携程） | 无 | — | — | — | — | — | — | 大陆可跑但触发反爬 | **明确禁止（违背反爬约束）** |
| **Aviationstack / AeroDataBox / OpenSky / FlightAware / AirLabs** | 航班动态/时刻 API | 中–高 | 极高 | 免费层 100–1,000 次/月或 $5 信用（非商用） | 部分仅限个人/学术 | ● (OpenSky 无时刻表) | ◐ | **○（全部无票价）** | ○ | ○ | ● | 海外托管 | **不可用于票价查询** |
| **携程/去哪儿/航旅纵横/中航信/12306** | 国内官方平台 | 极高 | 高 | **无个人免费/BYOK 实时票价 API** | 企业营业执照 + CATA/代理资质 + 合同 | — | — | — | — | — | — | 原生直连 | **个人不可直连（需快照互补）** |
| **`scripts/tripcom_scraper.py`** | 本地离线快照解析器 | **极高** | **高** | **完全免 Key、离线本地解析** | 无（用户自行浏览器保存快照） | ◐ (依赖快照结构) | ◐ | ● (`amount` + `currency`) | 待扩展 | 待扩展 | ● (`captured_at` + SHA-256) | **100% 本地可用** | **核心离线核验与兜底** |

---

## 3. 逐项一手核查详述

### 3.1 中国国内 + 跨境官方主推数据源

#### 1. 飞猪 FlyAI（`alibaba-flyai/flyai-skill` / `@fly-ai/flyai-cli` / 飞猪 MCP）

- **一手信源**：
  - 官方 GitHub 仓库：[`alibaba-flyai/flyai-skill`](https://github.com/alibaba-flyai/flyai-skill)（MIT 许可，截至 2026-12-15 获 1,316 Stars，最近推送 `2026-11-30`）
  - 机票工具 Schema 与返回示例：[`skills/flyai/references/search-flight.md`](https://github.com/alibaba-flyai/flyai-skill/blob/main/skills/flyai/references/search-flight.md)
  - 中文官方说明：[`README.zh-CN.md`](https://github.com/alibaba-flyai/flyai-skill/blob/main/README.zh-CN.md)、开放主页 [`https://open.fly.ai/`](https://open.fly.ai/)、npm 包 [`@fly-ai/flyai-cli`](https://www.npmjs.com/package/@fly-ai/flyai-cli)
- **接入与认证**：
  - 安装 CLI：`npm i -g @fly-ai/flyai-cli`，底层调用飞猪 MCP 服务，输出单行 JSON 到 `stdout`。
  - **免 Key 起步**：不配置 API Key 时即可直接运行（体验模式）；如需增强结果，可在飞猪开放平台获取 `FLYAI_API_KEY` 并执行 `flyai config set FLYAI_API_KEY "<key>"`。
  - 定价边界：当前基础只读搜索体验免费；需注意飞猪开放平台针对商业化/高频 MCP 服务存在分层收费与企业认证规则，官方未在开源仓库公布固定个人月度 QPS 配额（单次结果通常截断为头部候选条数以适配 LLM 上下文）。
- **覆盖度**：同时支持中国大陆国内（如 `北京 -> 上海`）及跨境/国际航线（如 `上海 -> 东京` 往返/中转），直连阿里飞猪旅行库存，覆盖国内主流全服务航司与本土航司。
- **返回字段核验（源自 `search-flight.md` 实测示例）**：
  - 支持参数：`--origin`、`--destination`、`--dep-date`（含日期区间 `--dep-date-start/end`）、`--back-date`、`--journey-type`（`1` 直飞 / `2` 中转）、`--seat-class-name`、`--transport-no`、`--transfer-city`、`--dep-hour-start/end`、`--arr-hour-start/end`、`--total-duration-hour`、`--max-price`、`--sort-type`（1–8）。
  - 返回字段：`data.itemList[]` 包含 `adultPrice`（如 `"¥400.0"`）、`totalDuration`、`jumpUrl`（直达预订链接）、`journeys[].journeyType`（如 `"直达"`），以及 `segments[]` 中的 `depCityCode` / `depStationCode` / `depStationName` / `depTerm` / `depDateTime`、`arrCityCode` / `arrStationCode` / `arrStationName` / `arrTerm` / `arrDateTime`、`duration`、`marketingTransportName`（如 `"国航"`）、`marketingTransportNo`（如 `"CA1883"`）、`seatClassName`（如 `"经济舱"`）。
  - **缺失字段**：无显式 UTC 时区偏移（仅为当地时间字符串）、无行李额字段、无退改签费用规则、无税费/基建燃油分项、无服务端抓取时间戳（需客户端写入 `captured_at` 并连同 `jumpUrl` 记入 `Source Entry`）。
- **网络与合规**：中国大陆原生基础设施，直连稳定，官方授权只读检索，零反爬风险。

#### 2. 飞常准 VariFlight AI Open Platform（Aviation MCP / `variflight-skill`）

- **一手信源**：
  - 官方平台与文档：[`https://ai.variflight.com`](https://ai.variflight.com)、[`https://ai.variflight.com/docs/aviation`](https://ai.variflight.com/docs/aviation)（中文：[`https://ai.variflight.com/zh/docs/aviation`](https://ai.variflight.com/zh/docs/aviation)）
  - 官方 MCP 仓库：[`variflight/variflight-mcp`](https://github.com/variflight/variflight-mcp)（最近推送 `2026-10-10`），核心源码 [`index.ts`](https://github.com/variflight/variflight-mcp/blob/master/index.ts)、[`services/openalService.ts`](https://github.com/variflight/variflight-mcp/blob/master/services/openalService.ts)、[`services/shape.ts`](https://github.com/variflight/variflight-mcp/blob/master/services/shape.ts)
  - 官方零依赖 Skill 仓库：[`variflight/variflight-skill`](https://github.com/variflight/variflight-skill)（MIT 许可，[`SKILL.md`](https://github.com/variflight/variflight-skill/blob/master/SKILL.md)）
- **接入方式**：
  - 远程 Streamable HTTP MCP：`https://ai.variflight.com/servers/aviation/mcp`（Header `X-API-Key`，亦支持 OAuth 2.1 免手填 Key 登录）；空铁联运 MCP：`https://ai.variflight.com/servers/tripmatch/mcp`。
  - 本地 stdio：`npx -y @variflight-ai/variflight-mcp`（环境变量 `VARIFLIGHT_API_KEY`）。
  - 纯 HTTP API：`POST https://ai.variflight.com/api/v1/mcp/data`（Header `X-VARIFLIGHT-KEY`），无需 Node/MCP 运行时即可通过 Python 标准库调用。
- **认证、免费额度与计费（核验自官方文档与 `README.md`）**：
  - 个人注册即可申请 API Key，**无强制月度订阅**，采用预付积分计费（`1 积分 = ¥0.01 CNY`，支持支付宝与国际信用卡 Stripe 充值）。
  - **新用户赠一次性 ¥50（5,000 积分）体验额度**；协议握手、`getTodayDate` 及上游失败调用均不扣费。
  - 明确单次工具定价：
    - `getFlightPriceByCities`（结构化原始舱位票价，`price_mode: 'lowest'`）：**25 积分/次（¥0.25）**
    - `searchFlightItineraries`（在售航班最低价/最短耗时自然语言摘要）：**25 积分/次（¥0.25）**
    - `getFlightTransferInfo`（两城市间中转联程方案）：**25 积分/次（¥0.25）**
    - `flightHappinessIndex`（舒适度/准点率/机型/餐食/娱乐/**行李额**）：**25 积分/次（¥0.25）**
    - `searchFlightsByDepArr` / `searchFlightsByNumber`（航线直飞/按航班号详细时刻与实时动态）：**50 积分/次（¥0.50）**
    - `getFutureWeatherByAirport` / `getRealtimeLocationByAnum`：**10 积分/次（¥0.10）**
  - 按此换算，¥50 试用金可支撑 **200 次票价/中转查询**或 **100 次详细航班动态查询**；但需注意这是**一次性试用额度**而非每月自动刷新的免费额度，且分页参数 `offset` 每页单独计费（`index.ts` 注释明示 `"Each page is a separate billed call"`）。
- **覆盖度与字段**：
  - 国内民航班次、准点率、航站楼、登机口、代码共享（`ShareFlag` / `ShareFlightNo`）、经停标记（`StopFlag`）及在售舱位价覆盖属行业第一梯队；国际航线亦覆盖（源码示例含 `BJS -> LAX`）。
  - `FLIGHT_SUMMARY_FIELDS`（`services/shape.ts`）包含 `FlightNo`、`FlightCompany`、`ftype`、`StopFlag`、`FlightDepcode`、`FlightArrcode`、`FlightDepAirport`、`FlightArrAirport`、`FlightHTerminal`、`FlightTerminal`、`BoardGate`、`FlightDeptimePlanDate`、`FlightArrtimePlanDate`、`FlightState`、`OntimeRate`。
  - **短板**：票价查询按单程城市对调用，不包含结构化退改签阶梯费用表，也不直接输出多 OTA 比价预订深链。
- **网络与合规**：飞友科技本土合规服务，中国大陆直连极快。

---

### 3.2 国际与跨境官方免 Key / 个人免费额度 BYOK 候选

#### 3. Kiwi.com 官方远程 MCP（`https://mcp.kiwi.com`）

- **一手信源**：
  - 官方托管端点：`https://mcp.kiwi.com`（Streamable HTTP / SSE，Kiwi.com 联合 Alpic AI 官方构建发布）
  - 配置方式：`claude mcp add kiwi --transport http https://mcp.kiwi.com`
- **认证与费用**：
  - **完全免 Key、免费使用**，无需申请 Tequila B2B 合作权限，无需信用卡。
  - 在边缘侧内置 DDoS 防护与限流（面向正常对话式查询足够，严禁高频批量抓取）。
- **工具与返回字段**：
  - 暴露单工具 `search-flight`，支持单程/往返、城市名或机场 IATA 三字码、日期及 `±3 天` 灵活日期窗口、成人/儿童/婴儿人数、舱位等级（Economy / Premium Economy / Business / First）。
  - 输出结构化推荐方案，含票价、总耗时、中转航段、行李信息及直达 Kiwi.com 的 `bookingUrl`。
- **覆盖度与注意事项**：
  - **海外与跨境覆盖极强**，尤其擅长欧洲/美洲/东南亚低成本航空（LCC）及跨航司虚拟联程（Virtual Interlining）。
  - **重要风险提示**：Kiwi.com 经常拼接非联程独立出票（Self-transfer）组合，若 `travel-master` 采纳其方案，必须在 `Transport Option` / 风险栏显式标注“自助中转需提取行李/重新值机/核查过境签”，并加大转机缓冲时间。
  - **中国大陆国内航线弱**：受 TravelSky 生态割裂影响，国内航班覆盖不全且价格常高于国内本土 OTA。
  - **缺口与网络**：不含完整退改费用细则（需点击 `bookingUrl` 确认）；由于服务托管于海外基础设施，中国大陆直连可达性未获官方承诺，实际部署需按海外节点对待。

#### 4. SerpApi Google Flights API 与官方 MCP（`serpapi/serpapi-mcp`）

- **一手信源**：
  - Google Flights API 文档：[`https://serpapi.com/google-flights-api`](https://serpapi.com/google-flights-api)
  - Booking Options API 文档：[`https://serpapi.com/google-flights-booking-options-api`](https://serpapi.com/google-flights-booking-options-api)
  - 定价页：[`https://serpapi.com/pricing`](https://serpapi.com/pricing)
  - 官方 MCP 仓库：[`serpapi/serpapi-mcp`](https://github.com/serpapi/serpapi-mcp)（MIT 许可，197 Stars，截至 2026-12-15 当日仍有活跃推送），托管端点：`https://mcp.serpapi.com/mcp`（Bearer Token 鉴权）。
- **认证、额度与定价**：
  - **个人免费层（Free Plan）**：**250 次/月循环免费额度**，吞吐限制 50 次/小时，**无需信用卡**。1 小时内命中缓存及报错/失败请求不扣减额度。
  - 超出后付费套餐自 **$25/月（1,000 次）** 起，个人低频规划场景控制在 250 次/月内可实现零费用。
  - *对比 SearchApi.io（[`searchapi.io/docs/google-flights-api`](https://www.searchapi.io/docs/google-flights-api) / [`pricing`](https://www.searchapi.io/pricing)）*：注册仅赠**一次性 100 次**免费查询，耗尽后强制 $40/月订阅（10,000 次），不如 SerpApi 的每月循环 250 次适配零订阅约束。
- **字段完整度（两段式调用核验）**：
  - 第一段（`engine=google_flights`）：
    - 顶层 `search_metadata.created_at`（服务端 UTC ISO 8601 时间戳，极利于 `Source Entry` 溯源）、`best_flights`、`other_flights`、`price_insights`（`lowest_price`、`price_level`、`typical_price_range`、`price_history`）。
    - 每条方案含 `total_duration`（分钟）、`layovers[]`（中转机场、时长、是否过夜）、`price`（配合 `currency` 参数支持多币种）、`carbon_emissions`、`extensions[]`（含行李提示/退改提示文本）。
    - 每个航段 `flights[]` 含 `flight_number`、`airline`、`airplane`、`legroom`、`duration`、`departure_airport.{id,name,time}`、`arrival_airport.{id,name,time}`。
  - 第二段（携带 `booking_token` 请求 Booking Options API，额外消耗 1 次额度）：返回 `booking_options[]`（航司直订与各 OTA 报价及跳转请求）及 **`baggage_prices`**（随身/托运行李费用明细）。
  - **字段缺口**：起降 `time` 为机场当地时间但无显式 UTC 偏移；退改签细则仅见于非结构化 `extensions` 文案，缺少标准化的手续费数字表。
- **覆盖度、网络与合规**：
  - 国际与跨境覆盖全球顶尖；中国大陆国内干线可查三大航（国航 CA / 东航 MU / 南航 CZ），但受 TravelSky 隔离影响，国内深折舱位与部分本土廉航（如春秋 9C 等）常缺失或报价偏高/滞后。
  - **中国大陆网络不可直连**：`serpapi.com` 在中国大陆受网络封锁限制，本地直接调用需海外代理或通过海外服务器中转。
  - 合规边界：SerpApi 本质是对 Google Flights 结果的结构化代理服务（虽调用方无需自行绕过反爬/CAPTCHA，且付费计划附带其 US Legal Shield，但上游仍涉及 Google 服务条款灰色区，宜定位为个人 BYOK 备选源而非唯一强依赖）。

---

### 3.3 已下线、封闭或高商业门槛的传统 GDS / OTA API（不予采纳）

#### 5. Amadeus for Developers Self-Service（已于 2026-07-17 永久关停）

- **一手核验**：
  - 官方门户 [`https://developers.amadeus.com`](https://developers.amadeus.com) 已全面切换为 **Amadeus Enterprise API Portal**。
  - 官方 GitHub 仓库 [`amadeus4dev/amadeus-python`](https://github.com/amadeus4dev/amadeus-python) 经 `gh api repos/amadeus4dev/amadeus-python` 实测确认 `"archived": true`（同组织下 `amadeus-node`、`amadeus-java` 等 SDK 已于 2026-07-17 全部只读归档）。
- **时间线与现状**：2026 年 2 月暂停 Self-Service 新注册；**2026 年 7 月 17 日**永久关闭 Self-Service 门户、停用所有自助 API Key 并下线 `test.api.amadeus.com` 免费测试配额。
- **影响**：目前获取 Amadeus `Flight Offers Search` 仅能走企业商务签约（通常需 IATA/ARC 资质、定制看订比与合同定价）。GitHub 上基于 `amadeus-python` 的社区 MCP（如 `donghyun-chae/mcp-amadeus`）对个人开发者已完全不可用。

#### 6. Duffel Flights API（`duffel.com`）

- **一手信源**：[`https://duffel.com/pricing`](https://duffel.com/pricing)、[`https://duffel.com/docs`](https://duffel.com/docs)（`v2/offer-requests`、`Going Live`、[`duffel.com/flights`](https://duffel.com/flights)）。
- **核心问题（为何不适配本项目约束）**：
  1. **Sandbox 无真实数据**：注册后虽可即时拿 `duffel_test_` Token，但官方沙箱使用模拟航司 **Duffel Airways（代码 `ZZ`）**，无法用于真实航班规划。
  2. **Live Mode 有 KYC 与付费门槛**：切换 `duffel_live_` 需完成企业/身份 KYC 审核并绑定账单支付方式。
  3. **0 成交场景免费实时搜索额度为 0**：Duffel 虽无固定月费，但其免费搜索配额按看订比计算——**每 1 笔确认订单含 1,500 次免费搜索**，超出部分按 **`$0.005/次`** 计费。对于仅做比价规划、成交订单为 0 的 AI Agent，公式为 `0 × 1,500 = 0`，即**每次实时查询都会计费**。
- **补充价值**：其 API v2 Schema 规范度为行业标杆（含 ISO 8601 `departing_at`/`arriving_at`、`baggages`、`conditions` 退改惩罚条款、`expires_at` 报价过期时间戳，接入 ~300 航司含南航/东航）；若未来 `travel-master` 商业化并接入真实出票，可重新评估。海外节点托管，中国大陆直连不稳定。

#### 7. Kiwi.com Tequila API（`tequila.kiwi.com`）

- **一手现状**：[`https://tequila.kiwi.com`](https://tequila.kiwi.com) 已取消开放自助注册入口，转为**仅限邀请的 B2B 伙伴模式**（需邮件联系 `affiliates@kiwi.com` 商务审核），不再提供个人免费 API Key。个人/Agent 场景请直接使用上文官方远程 MCP（`https://mcp.kiwi.com`）。

#### 8. Skyscanner Travel APIs（`developers.skyscanner.net`）

- **一手信源**：[`https://developers.skyscanner.net/`](https://developers.skyscanner.net/)、[`https://www.partners.skyscanner.net/`](https://www.partners.skyscanner.net/)。
- **准入障碍**：无自助申请通道，所有 API Key 须经商务合作团队人工审核；虽无前置月费，但以导流成交分润为前提，官方文档明令禁止“只拉取实时票价而不向合作航司/OTA 导流下单”的纯比价应用。

#### 9. Travelpayouts / Aviasales Data Access API（`travelpayouts.com`）

- **一手信源**：[`https://www.travelpayouts.com/developers/api`](https://www.travelpayouts.com/developers/api)（端点如 `https://api.travelpayouts.com/v2/prices/latest`）。
- **局限**：注册联盟账户即可免费领 Token（默认约 200 次/小时/IP），但 **Data API 仅返回其他用户在 Aviasales 搜索留下的 2–7 天历史缓存价**（`latest` 为 48 小时内），既非实时可售库存，也缺完整航段/行李/退改字段；而其真正实时的 Flight Search API 需要约 50,000 MAU 流量门槛审核。仅可作为远期低价趋势参考，不能作为 `Trip Bundle` 的可核验实时报价源。

---

### 3.4 开源 Google Flights / 机票抓取库与社区 MCP（风险核验）

| 项目 | 仓库（一手验证） | 底层机制（经源码核验） | 违规/可靠性问题 | 结论 |
| :--- | :--- | :--- | :--- | :--- |
| **`fast-flights`** 及衍生 MCP（如 `HaroldLeo/google-flights-mcp`） | [`AWeirdDev/flights`](https://github.com/AWeirdDev/flights)（2,148 Stars，MIT，推送 `2026-11-15`） | [`fast_flights/fetcher.py`](https://github.com/AWeirdDev/flights/blob/dev/fast_flights/fetcher.py) 用 `primp` 伪装 Chrome 指纹构造 Base64 Protobuf `tfs` 参数直抓 `google.com/travel/flights` HTML；[`model.py`](https://github.com/AWeirdDev/flights/blob/dev/fast_flights/model.py) 的 `SingleFlight` **不含 `flight_number`、时区、行李、退改与预订链** | 违反 Google TOS；中国大陆被墙；高频易触发 Consent/CAPTCHA（README 甚至自带付费 Bright Data 与 SearchApi 集成兜底） | **不作为主源**（仅作海外开发测试参考） |
| **`fli` (Google Flights MCP/CLI)** | [`punitarani/fli`](https://github.com/punitarani/fli)（3,570 Stars，推送 `2026-11-25`） | 虽 README 宣称“Zero Scraping”，但源码与提交记录证实 Google 引入运行时 JS 校验头 `x-goog-batchexecute-bgr` 导致原 `GetShoppingResults` RPC 返回空包，已回退为 `GET google.com/travel/flights?tfs=...` 并解析内联 `AF_initDataCallback (ds:1)`；`bags` 等过滤条件无法完整映射 | 属非官方逆向抓取；页面/RPC 结构随时可能再次失效；违反 Google TOS；中国大陆被墙 | **不作为主源** |
| **`FlightTicketMCP`（国内社区 MCP）** | [`xiaonie7/FlightTicketMCP`](https://github.com/xiaonie7/FlightTicketMCP)（51 Stars，推送 `2025-09-01`） | 核验 [`flight_search_tools.py`](https://github.com/xiaonie7/FlightTicketMCP/blob/main/flight_ticket_mcp_server/tools/flight_search_tools.py) 源码发现：通过 `DrissionPage` 启动无头 Chromium 直接抓取 `flights.ctrip.com` 搜索页；[`.env.example`](https://github.com/xiaonie7/FlightTicketMCP/blob/main/.env.example) 含 `RANDOM_SEED=42` 模拟种子 | **直接触发携程反爬/验证码，违反本项目“绝不绕过反爬/登录”底线** | **严禁采纳** |
| **托管式 AI 订票 MCP（如 `LetsFG` / `FlightClaw`）** | [`LetsFG/LetsFG`](https://github.com/LetsFG/LetsFG)（2,334 Stars）、[`flightclaw/agents`](https://github.com/flightclaw/agents)（`mcp.flightclaw.com`） | 第三方创业公司托管的端到端订票代理 MCP（需 OAuth 登录/绑定支付方式），偏重海外航线与代订成交 | 上游票源、加价规则与 SLA 透明度不如一手官方源，不适合作为 `travel-master` 透明可溯源比价底座 | **暂不纳入主线** |

---

### 3.5 仅提供航班动态与时刻的开放 API（明确：均不含票价！）

以下主流航空数据 API 经常在社区教程中被误当作“航班查询 API”，经一手文档核验，**它们全部只提供运行态数据（时刻表、状态、延误、ADS-B 轨迹），完全不包含机票票价、余票或退改规则**：

1. **Aviationstack**（[`aviationstack.com/documentation`](https://aviationstack.com/documentation) / [`pricing`](https://aviationstack.com/pricing)）：免费层仅 **100 次/月**（非商用、限速 1 次/60 秒，且免费层不含历史及未来时刻表），付费 **$49.99/月**起；**无票价**。
2. **AeroDataBox**（[`aerodatabox.com`](https://aerodatabox.com)）：机场进出港时刻表（FIDS）与机型数据质量高；RapidAPI / API.Market 提供有限免费层（亦可通过馈送 ADS-B 换免费积分），付费约 **$7.50–$19/月**起；**无票价**。
3. **OpenSky Network REST API**（[`openskynetwork.github.io/opensky-api/rest.html`](https://openskynetwork.github.io/opensky-api/rest.html)）：面向非商用/学术研究免费的 ADS-B 实时航空器状态向量与历史轨迹（注册用户提额，ADS-B 馈送者可达 8,000 积分/天）；**无商业未来时刻表、无延误状态、无票价**。
4. **FlightAware AeroAPI**（[`flightaware.com/commercial/aeroapi`](https://flightaware.com/commercial/aeroapi/)）：Personal 层无月最低消费，每月赠 **$5 免费查询额度**（ADS-B 馈送者 **$10/月**，严格限个人/学术非商用，10 result sets/分钟，按 result set 约 15 条记录计费，需防超额扣费）；**无票价**。
5. **AirLabs**（[`airlabs.co/docs`](https://airlabs.co/docs) / [`pricing`](https://airlabs.co/pricing)）：免费层 **1,000 次/月**（非商用，`/schedules` 仅覆盖约未来 10 小时且分页结果严格截断），付费约 $45–$49/月起；**无票价**。

> **定位结论**：在 `travel-master` 中，上述 5 个 API **不能替代票价源**；如需航班班次核验或准点率，国内及跨境航线直接复用飞常准（VariFlight）已远优于上述海外接口。

---

### 3.6 中国国内航旅官方开放边界与 `scripts/tripcom_scraper.py` 的互补定位

#### 国内传统平台的真实开放边界
- **携程 / Trip.com 开放平台与携程商旅 MCP**：核心机票搜索/报价/出票 API 及携程商旅 MCP 共享平台均严格面向**企业客户**（需营业执照、航协 CATA/IATA 或旅行社资质及商务合同），无个人自助免费 BYOK 实时票价接口。
- **去哪儿开放平台（`open.qunar.com`）**：机票供应链与商旅 API 同样仅对企业及代理商开放。
- **航旅纵横（Umetrip）与中航信（TravelSky）**：航旅纵横无公开个人开放平台；中航信底层 CRS/IBE 接口严格面向持牌航司、CATA 一级代理与签约大型政企，绝不向个人开发者开放。
- **12306**：中国铁路官方客票系统（主营铁路，App 内机票系第三方聚合导流），且 12306 **从未向个人或商业第三方开放公开 API**。

#### 现有 `scripts/tripcom_scraper.py` 的不可替代定位

结合 [`references/tripcom-scraper-plan-grill.md`](../../references/tripcom-scraper-plan-grill.md) 与 [`scripts/tripcom_scraper.py`](../../scripts/tripcom_scraper.py) 源码（`tripcom_prices.v1`，内置 `BLOCKED_RE` 遇验证码/登录即停、不执行无授权抓包、对快照做 SHA-256 摘要并绑定 `captured_at` 与 `source_refs`），其在引入飞猪 FlyAI / 飞常准 / Kiwi MCP / SerpApi 后不仅不会过时，反而承担 **3 项不可替代的互补职责**：

1. **零 Key / 零额度 / 断网代理受限时的确定性兜底**：当用户未申请任何 BYOK Key、飞常准 ¥50 试用耗尽、SerpApi 250 次/月用完，或中国大陆用户无海外代理无法连接 SerpApi / Kiwi MCP 时，用户只需在自己浏览器中正常打开 Trip.com 航班页并手动“网页另存为 HTML”，即可由 `tripcom_scraper.py parse --kind flight_search --include-flights` 零风险转为结构化 JSON。
2. **补齐免费 MCP 普遍缺失的「退改签规则 + 托运行李额 + 含税总价」**：
   - 如第 2 节对比所示，飞猪 `search-flight`、飞常准 `getFlightPriceByCities`、Kiwi MCP 与 SerpApi 基础查询均无法稳定给出完整的结构化退改签费率与含税明细。
   - 当前 `scripts/tripcom_scraper.py` 的 `normalize_flight()` 已提取 `airline`、`flight_no`、`origin`、`destination`、`depart_time`、`arrive_time`、`cabin`、`stops`、`price.{amount,currency,raw_text}`、`booking_url`、`source_refs`，但尚未提取行李、退改、税费、航站楼、耗时与时区。**建议后续小步增强 `normalize_flight()`**，从用户保存的航班详情/预订确认页快照中补抽 `baggage`、`refund_policy`、`change_policy`、`taxes_included`、`duration_minutes`、`dep_terminal`、`arr_terminal`，直接喂入 `Trip Bundle`。
3. **中国大陆国内深折票价与海外购票渠道的交叉核验**：针对国内航线（TravelSky 生态）及跨境航线，Trip.com 快照可与飞猪 FlyAI、Kiwi MCP、SerpApi 形成多源交叉校验，避免单一数据源漏掉低价舱位或展示过期缓存价。

---

## 4. 对 `travel-master` 集成落地的工程建议

1. **统一 `Transport Leg` 标准化模型与强制缺口标注**：
   - 所有航班数据源接入后，应统一归一到 `travel-master` 的 `Transport Leg` 与 `Source Entry`：至少记录 `provider`、`captured_at`（UTC ISO 8601，若上游如飞猪/Kiwi 未返回则由客户端本地打标）、`source_url`（`jumpUrl` / `bookingUrl` 或快照 SHA-256）、`price_currency`、`taxes_included`（未明确时填 `unknown`，禁止猜测）、`baggage_verified`、`refund_change_verified`。
   - 对起降时间缺少时区偏移的数据源（飞猪 FlyAI、SerpApi），结合机场 IATA 三字码映射 IANA 时区再计算跨时区飞行耗时，避免 `Border Crossing` 航段误算转机时长。
2. **明确额度与降级顺序**：
   - `Mainland China`：优先 **飞猪 FlyAI**（免 Key）→ 需核对准点率/航站楼/全量班次或舱位价时调用 **飞常准**（BYOK，注意 ¥50 一次性额度节约，设置 `detail: "summary"` 与 `limit` 减少重复翻页扣费）→ 关键预订决策前由用户保存快照走 `scripts/tripcom_scraper.py` 补全退改与行李规则。
   - `Overseas` / `Border Crossing`：优先 **Kiwi.com 官方 MCP**（免 Key，需检测并警告虚拟联程自助中转） + **飞猪 FlyAI**（跨境中文报价对照）→ 需 Google Flights 价格水平（`price_insights`）或行李费明细时使用 **SerpApi**（BYOK，严格控制 250 次/月免费额度，必要时再二次调 `booking_options`）→ 离线/无代理环境回退至 `scripts/tripcom_scraper.py`。
3. **坚守合规底线**：
   - 不将 `fast-flights`、`punitarani/fli` 或 `xiaonie7/FlightTicketMCP` 等直接爬取 Google / 携程页面的工具设为默认依赖，确保不违反上游服务条款，也不触碰验证码/反爬绕过红线。

---

## 5. 一手参考来源索引

- 飞猪 FlyAI 官方仓库与机票 Schema：https://github.com/alibaba-flyai/flyai-skill · https://github.com/alibaba-flyai/flyai-skill/blob/main/skills/flyai/references/search-flight.md · https://open.fly.ai/
- 飞常准 AI 开放平台与官方 MCP/Skill 仓库：https://ai.variflight.com · https://ai.variflight.com/docs/aviation · https://github.com/variflight/variflight-mcp · https://github.com/variflight/variflight-skill
- Kiwi.com 官方远程 MCP 与 Tequila B2B 门户：https://mcp.kiwi.com · https://tequila.kiwi.com
- SerpApi Google Flights API、定价与官方 MCP 仓库：https://serpapi.com/google-flights-api · https://serpapi.com/google-flights-booking-options-api · https://serpapi.com/pricing · https://github.com/serpapi/serpapi-mcp
- SearchApi.io Google Flights API 与定价：https://www.searchapi.io/docs/google-flights-api · https://www.searchapi.io/pricing
- Amadeus Enterprise 门户与已归档 Self-Service SDK：https://developers.amadeus.com · https://github.com/amadeus4dev/amadeus-python
- Duffel 官方文档与定价：https://duffel.com/pricing · https://duffel.com/docs · https://duffel.com/flights
- Skyscanner 与 Travelpayouts 开发者文档：https://developers.skyscanner.net/ · https://www.travelpayouts.com/developers/api
- 开源抓取/社区 MCP 一手仓库：https://github.com/AWeirdDev/flights · https://github.com/punitarani/fli · https://github.com/xiaonie7/FlightTicketMCP · https://github.com/LetsFG/LetsFG · https://github.com/flightclaw/agents
- 航班动态/时刻类 API 文档：https://aviationstack.com/documentation · https://aerodatabox.com · https://openskynetwork.github.io/opensky-api/rest.html · https://flightaware.com/commercial/aeroapi/ · https://airlabs.co/docs
- 仓库内现有设计文档与脚本：`GLOSSARY.md` · `references/tripcom-scraper-plan-grill.md` · `scripts/tripcom_scraper.py`
