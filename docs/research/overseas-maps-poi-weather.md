# 境外地图、路线规划、POI 与天气数据源调研（MCP 与开放 API）

- **调研日期**：2026-12-15
- **关联 Issue**：`tf1993614/travel-master#3`
- **适用范围**：**Travel Region** 为 `Overseas`（含香港、澳门、台湾及海外国家/地区）；`Mainland China` 继续沿用现有高德（Amap）与 12306 链路。
- **核心约束**：按需加载、零强制付费订阅、免 Key 或个人免费额度 BYOK 优先、所有事实均核验自一手官方文档/源码/定价页。

---

## 1. 结论速览（TL;DR）

1. **为什么必须为 `Overseas`（含港澳台）建立独立数据源**：高德 Web 服务 API 官方文档明确说明，地理编码「暂时不支持返回台湾省的详细地址信息」，路径规划将「起点/终点不在中国境内」列为失败原因，天气查询依赖国内 `adcode` 编码表；其「世界地图/海外服务」属于需单独申请工单与独立计费的高级能力，不在个人免费 Web 服务及 `@amap/amap-maps-mcp-server` 默认额度内。
2. **全球天气首选 Open-Meteo（替代 `wttr.in` 作为主源）**：免 Key、免绑卡、非商用免费（`10,000 次/日`、`300,000 次/月`）、支持 **16 天预报**（`forecast_days=16`）、30+ 国家气象局高分辨率模型自动融合（含日本 JMA、韩国 KMA、欧洲 ECMWF、美国 NOAA、中国 CMA），并自带 **1940 年至今历史天气重分析（ERA5）** 与 **中文地名地理编码 API**；纯 Python `urllib` 即可对接，彻底解决现有 `scripts/wttr_weather.py`（`wttr.in`）仅 **3 天预报上限**、共享 World Weather Online 并发池限流与地名解析歧义问题。
3. **境外地图/路线/POI 分层策略（零强制付费）**：
   - **免绑卡 BYOK 首选 MCP（自驾 + 充电桩 + 商业 POI）**：**TomTom Maps MCP**（官方 `@tomtom-org/tomtom-mcp` / 托管 `https://mcp.tomtom.com/maps`，免绑卡 `2,500 次/日` 免费，含 `tomtom-ev-routing`、`tomtom-ev-search`、`tomtom-search-along-route` 与 `sectionType=toll` 收费路段标注）；或 **Mapbox MCP**（官方 `@mapbox/mcp-server` / 托管 `https://mcp.mapbox.com/mcp`，免绑卡试用 `10,000 Directions + 10,000 Geocoding + 5,000 Search Box / 月`，日本搜索有专门优化）。
   - **免绑卡纯 Python HTTP 备选（OSM 封装/开源生态）**：**Geoapify**（免绑卡 `3,000 credits/日`、单一 Key 统一覆盖 OSM Geocoding / Places / Routing）或 **OpenRouteService**（免绑卡 `2,000 次/日` 路线 + `extra_info: ["tollways"]`）+ **OpenChargeMap**（免绑卡 Key 全球充电桩库）+ **Overpass API**（免 Key 兜底）。**不应**将 OSMF 公共 **Nominatim** 或 **OSRM Demo** 硬编码为内置默认后端（Nominatim 官方政策含明确的 *Usage in LLMs* 限制条款，OSRM Demo 明确无 SLA）。
   - **高完备度 POI / 公共交通 / 精确过路费金额（按需升级）**：
     - **Google Maps Platform**：2025 年 3 月起取消 $200/月通用赠金，改为**按 SKU 独立免费月额度**（Essentials `10,000/月`、Pro `5,000/月`、Enterprise `1,000/月`）。正式生产 Key 需绑信用卡，但现已提供**免绑卡的 Maps Demo Key**（个人 Gmail 申请，每项 API `100 次/日`，超额暂停不扣费，仅限原型/个人测试，受地域 IP 限制）。官方已推出托管 MCP **Maps Experience agent tools**（原 Maps Grounding Lite，`https://mapstools.googleapis.com/mcp`），而社区旧包 `@modelcontextprotocol/server-google-maps` **已归档停维，切勿采用**。**关键坑点**：Google Maps 在**韩国（`KR`）无驾车/步行/骑行路线与路况**；请求过路费（`TOLLS`）或营业时间（`regularOpeningHours`）/充电桩（`evChargeOptions`）会直接触发 `1,000 次/月` 的 Enterprise SKU；中国大陆需代理访问。
     - **HERE Maps**：若需要 Google 之外的**原生多币种过路费金额估算（`return=tolls`）+ 公共交通（Public Transit v8）+ 实时充电桩（EV Charge Points v3）**，HERE Base Plan（需绑卡，含免费月额度）及其官方托管 MCP **HERE Location Reasoning**（`https://hlr.here.ai/mcp`）是最完整替代方案。

---

## 2. 现有基础盘点：为什么 Amap 与 `wttr.in` 无法直接支撑 `Overseas`

### 2.1 高德（Amap）的官方境外覆盖边界

当前仓库通过 `@amap/amap-maps-mcp-server`（npm `v0.0.8`）调用高德 Web 服务 API（见 `scripts/check_mcp_servers.py`）。核验高德开放平台一手文档结论如下：

| 高德 Web 服务 API | 一手文档核验结果 | 来源 |
| --- | --- | --- |
| 地理/逆地理编码（`georegeo`） | 支持中国大陆及香港、澳门地址转换，但原文明确标注：**「暂时不支持返回台湾省的详细地址信息」**；`country` 国内默认返回中国。 | [高德地理/逆地理编码文档](https://lbs.amap.com/api/webservice/guide/api/georegeo) |
| 路径规划（`direction`） | 失败原因第 3 条明确列出：**「起点/终点不在中国境内」**，常规免费 Web 服务路径规划面向中国境内路网。 | [高德路径规划文档](https://lbs.amap.com/api/webservice/guide/api/direction) |
| 天气查询（`weatherinfo`） | 严格基于中国行政区划 `adcode` 查询实况与未来天气，不覆盖海外城市。 | [高德天气查询文档](https://lbs.amap.com/api/webservice/guide/api/weatherinfo) |
| POI 搜索 2.0（`newpoisearch`） | `region` 参数仅支持中国 `citycode` / `adcode` / 中文城市名，默认全国范围内搜索。 | [高德搜索 POI 2.0 文档](https://lbs.amap.com/api/webservice/guide/api/newpoisearch) |
| 世界地图 / 海外服务 | 虽已推出覆盖 200+ 国家和地区的海外能力，但需通过控制台工单/商务开通与独立配额计费，个人认证基础免费配额（如基础搜索与天气均为 `5,000 次/月`）面向国内服务，无法作为零门槛免付费海外方案。 | [高德开放平台](https://lbs.amap.com/) |

**结论**：`GLOSSARY.md` 将 **Travel Region** 划分为 `Mainland China` 与 `Overseas`（含港澳台及海外国家）与高德底层边界完全吻合；港澳仅部分接口可用、台湾地址与海外路线/天气均受限，不应强行复用 Amap。

### 2.2 现有 `scripts/wttr_weather.py`（`wttr.in`）的局限核验

阅读 `scripts/wttr_weather.py` 及 `chubin/wttr.in` 一手 Go 源码后确认以下硬伤：

1. **预报窗口上限仅 3 天**：`?format=j1` 返回的 `weather` 数组仅包含今天起 **3 天**（`scripts/wttr_weather.py` 中 `select_day()` 对超出日期直接抛 `WttrWeatherError`），无法覆盖常规 5–14 天出境行程或提前 1–2 周行前校验（来源：[chubin/wttr.in README](https://github.com/chubin/wttr.in)）。
2. **上游共享池限流与稳定性风险**：`internal/weather/weatherer_wwo.go` 源码显示，公共 `wttr.in` 后端通过共享的 **World Weather Online (WWO)** 上游接口拉取数据，内置固定并发信号量（默认 `MaxConns = 100`，单次请求超时 10s），满载时直接返回 `ErrNoFreeConnection ("heating up, try again later")`（来源：[weatherer_wwo.go](https://github.com/chubin/wttr.in/blob/master/internal/weather/weatherer_wwo.go)）。
3. **无历史气候参考**：超出预报期的远期行程无法查询往年同期实测气候。
4. **地名解析歧义**：`wttr.in` 将自由文本交给 `internal/location/`（Nominatim / LocationIQ / OpenCage 链）做模糊地理编码，社区持续存在误解析案例（如开放 Issue [#1327 Wrong location for wttr.in/Tolyatti](https://github.com/chubin/wttr.in/issues/1327)）；`scripts/wttr_weather.py` 也不得不额外发出 `wttr_resolved_location` 告警。

---

## 3. 候选数据源全景横向对比

### 3.1 地图、地理编码、路线与 POI 数据源对比矩阵

| 数据源 | 类型与官方 MCP 状态 | 认证 / 绑卡要求 | 免费额度与速率限制 | 覆盖质量与双语地名 | 过路费能力 | 公共交通 / 步行 | EV 充电桩 & 加油站 & 营业时间 | 中国大陆可达性与接入复杂度 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Google Maps Platform**（Routes v2 + Places New + Geocoding v4 + Maps Experience agent tools） | REST API + **官方托管 MCP** `https://mapstools.googleapis.com/mcp`（Streamable HTTP）。旧 `@modelcontextprotocol/server-google-maps` **已归档停维** | **正式 Key**：API Key + **必绑信用卡**（GCP 计费账号）。<br>**Maps Demo Key**：个人 Gmail **免绑卡**（仅限原型/测试） | **2025-03 起按 SKU 独立免费月额度**：<br>• Essentials：`10,000/月`<br>• Pro：`5,000/月`<br>• Enterprise：`1,000/月`<br>• Demo Key：`100 次/日/API`（达限暂停）<br>• Routes QPM：`3,000/min` | **商业 POI 与中文地名（`languageCode=zh-CN`）全球最强**（港澳台/日/东南亚/欧美极佳）。<br>**重大短板**：**韩国（`KR`）官方无驾车/步行/骑行路线与路况** | **原生估算过路费金额**（`extraComputations: ["TOLLS"]`，支持 `TollPass` 折扣与 `avoidTolls`），但触发 **Enterprise SKU（1,000/月免费）** | **支持**（`travelMode: TRANSIT` 返回线路/班次/票价 `transitFare`；`WALK` 步行） | **最完备**：`regularOpeningHours`（Enterprise 1k/月）、`evChargeOptions`（接口/功率 kW）与 `fuelOptions`（Enterprise + Atmosphere 1k/月） | **中国大陆无法直连**（`*.googleapis.com` 需代理）；Demo Key 校验 IP 与账号所在地区。接入：托管 HTTP MCP（零本地依赖）或纯 Python REST |
| **TomTom Maps Platform** | REST API + **官方 MCP** `@tomtom-org/tomtom-mcp`（`npx` 或托管 `https://mcp.tomtom.com/maps`，Apache-2.0 活跃维护） | API Key，**免绑信用卡** | 非瓦片 API **`2,500 次/日`** 免费（瓦片 50k/日）；默认 **`5 QPS`** | 欧美/澳新/主流旅游城市覆盖强，支持多语言参数；东亚精细小店及中文别名弱于 Google | 仅支持**避开收费路**（`avoid=tollRoads`）与**收费路段标注**（`sectionType=toll`）；**无原生过路费金额计算** | **不支持公共交通**（仅驾车/卡车/步行/骑行等） | **EV 能力一流**：专用 EV Charging Availability API（3 分钟刷新实时空闲桩 + 功率/接口）+ `tomtom-ev-routing`；Places Search 支持 `openingHours` | 中国大陆直连可用性依网络/ISP 而异（无官方大陆节点承诺，详见 §5.3）。接入：远程 HTTP MCP 或 `npx`（Node 22+） |
| **Mapbox** | REST API + **官方 MCP** `@mapbox/mcp-server`（`npx` 或托管 `https://mcp.mapbox.com/mcp`，MIT 活跃维护） | Access Token；**免绑卡可试用**，绑卡解锁全额免费层 | **免绑卡试用/月**：Directions `10,000`、Temp Geocoding `10,000`、Search Box `5,000`。<br>**绑卡后免费/月**：Directions `100,000`、Temp Geocoding `100,000`、Search Box Requests `50,000` | 欧美强、**日本 Search Box 有专项优化**，支持 `language`；Temporary Geocoding **条款禁止持久缓存/落盘** | 仅支持**避开收费路**（`exclude=toll` / `cash_only_tolls`）；**无原生过路费金额计算** | **不支持公共交通**（仅 `driving` / `driving-traffic` / `walking` / `cycling`） | Search Box API 返回 `metadata.open_hours`、`show_closed_pois`、POI 分类；EV 充电桩专用实时可用性较 TomTom/HERE 弱 | 中国大陆直连可用性依网络环境波动（无官方 SLA 保障）。接入：远程 HTTP MCP 或 `npx` |
| **HERE Location Services** | REST API + **官方托管 MCP** **HERE Location Reasoning**（`https://hlr.here.ai/mcp`） | API Key / OAuth；**Base Plan 需绑信用卡**（免费额度内不扣费） | Base Plan 按月分服务免费（如常规 Geocoding/Routing v8 约 `30,000/月`、Search/Discover/Transit v8 约 `5,000/月`、EV Routing 约 `2,500/月`，以控制台实时价目为准） | 欧美/车规级路网极强、覆盖港澳台/日韩/东南亚；支持多语言 `lang` | **原生估算多币种过路费金额**（`return=tolls`，支持 `currency` 换算、ETC/vignette 通行证，计为额外事务） | **支持**（专用 **Public Transit API v8** + 步行） | **完备**：专用 **EV Charge Points API v3**（实时桩态）+ EV Routing v8；Search v7 含 `openingHours` | 中国大陆直连可用性依网络环境而定。接入：托管 MCP（`hlr.here.ai/mcp`）或纯 Python REST |
| **Geoapify** | 商业托管 OSM 封装 REST API（无官方第一方 MCP） | API Key，**免绑信用卡**（免费层可商用，需署名 OSM/Geoapify） | **`3,000 credits/日`**（≈90,000/月），速率上限 **`5 req/s`** | 底层基于 **OpenStreetMap** + 开源地址库；欧美覆盖极佳，东亚/东南亚商铺覆盖与更新速度明显弱于 Google；Places 支持 `lang=zh`，但 Routing 导航指令 `lang` **未列 `zh`** | 支持 `avoid=tolls` 及 `details=route_details` 道路属性；**无过路费金额计算** | Routing 支持 `drive`/`walk`/`bicycle`/`transit`/`approximated_transit`（依赖开源时刻表，非全覆盖） | Places / Place Details API 返回 OSM `opening_hours`、充电桩、加油站、酒店、餐厅分类，但受 OSM 字段填充率制约 | 欧洲托管节点，纯 Python `urllib` 极易集成，无本地运行时依赖 |
| **OSM 开源直连组合**（Nominatim + ORS / OSRM / Valhalla + Overpass + OpenChargeMap） | 多端点纯 REST API；社区 MCP 如 `NERVsystems/osmmcp`（Go，活跃）、`jagan-shanmugam/open-streetmap-mcp`（Python） | • Nominatim / OSRM / Overpass：**免 Key**<br>• ORS / OpenChargeMap / GraphHopper：**免费 Key，免绑卡** | • Nominatim：`1 req/s`，严禁批量/自动补全<br>• ORS Directions：`2,000 次/日`、`40 次/分`<br>• Overpass：建议 `<10,000 次/日`、`<1 GB/日`（动态 IP 槽位限流）<br>• GraphHopper Free：`500 credits/日`（最多 5 点）<br>• OSRM Demo：`1 req/s` 无 SLA | 全球覆盖；`accept-language=zh,en` & `namedetails=1` 支持双语，但**东亚/东南亚餐厅酒店营业时间与倒闭更新滞后**；韩国路网 OSM 反而**可规划驾车/步行路线**（补 Google 空缺） | • ORS：`avoid_features: ["tollways"]` + `extra_info: ["tollways"]`（仅 `0/1` 标注）<br>• OSRM Demo：无收费筛选/费率<br>• **全系无过路费金额** | **无通用公共交通时刻表路由**（仅驾车/步行/骑行） | • Overpass 可查 `amenity=charging_station`/`fuel`、`tourism=hotel`、`opening_hours`（但格式非标准化、缺失率高）<br>• **OpenChargeMap** 专攻全球 EV 充电桩（结构化 `OpeningTimes`/功率/接口，欧美澳强、亚洲偏稀） | 节点多在欧洲（`openstreetmap.de` 等），国内直连偶发延迟高或丢包；纯 Python HTTP 零依赖，但需严格遵守各公共服务器 Usage Policy |

### 3.2 全球天气数据源对比矩阵

| 天气数据源 | 认证 / 费用 | 预报天数 | 历史/远期气候支持 | 覆盖与精度 | 接口形式与接入复杂度 |
| --- | --- | --- | --- | --- | --- |
| **Open-Meteo**（**推荐主源**） | **免 Key、免绑卡**（非商用免费：`600/分`、`5,000/时`、`10,000/日`、`300,000/月`，CC BY 4.0 署名；商用需订阅或开源自托管） | **16 天**（`forecast_days=16`，含逐小时与逐日结构化 JSON） | **支持**：Historical Weather API 覆盖 **1940 年至今**（ERA5 / ERA5-Land / IFS 9 km），可为 16 天以外行程提供历史同期气候基线 | **全球全覆盖**；`best_match` 自动融合 30+ 国家气象模型（含 **JMA 日本、KMA 韩国、ECMWF 欧洲、NOAA 美国、BOM 澳洲、CMA 中国**），1–11 km 分辨率；内置免 Key 中文地理编码 API | 纯 REST JSON，纯 Python `urllib` 即可（可直接仿 `scripts/wttr_weather.py` 实现 `scripts/open_meteo_weather.py`） |
| **wttr.in**（现有 `scripts/wttr_weather.py`） | **免 Key**（公共免费服务） | **仅 3 天**（`?format=j1` 硬上限） | 不支持 | 全球（上游 World Weather Online），存在地名误解析风险与 100 并发共享池限流（`"heating up, try again later"`） | 纯 REST JSON，仓库已有 `scripts/wttr_weather.py`，适合退居 3 天内兜底备源 |
| **Google Weather API**（含 `Maps Experience agent tools` 的 `lookup_weather`） | API Key（绑卡 `10,000/月` Essentials 免费；或免绑卡 Maps Demo Key `100/日`） | **10 天**（`forecast/days:lookup` / `forecast/hours:lookup` 240 小时） | 仅 **24 小时**历史（`history/hours:lookup`） | **存在明确盲区**：**越南（`VN`）无实况与预报（仅预警）**、**中国大陆（`CN`）完全不支持**、日韩由 Weathernews 提供且无历史/分钟预报、印尼仅限内部使用 | 托管 HTTP MCP（`lookup_weather`）或 REST，大陆需代理 |
| **Amap 天气 API** | 高德 Web Key（个人认证 `5,000/月` 免费） | **4 天**（实况 + 未来预报） | 不支持 | **仅中国大陆（及部分港澳 `adcode`）**，台湾及海外不支持 | 继续保留给 `Mainland China` |

---

## 4. 重点候选的一手深度核验

### 4.1 Google Maps Platform（2025 新计费 + Demo Key + 官方 MCP + 韩国/天气盲区）

1. **2025 年 3 月计费重构（无通用 $200 赠金）**：
   - 自 2025 年 3 月 1 日起，原有的 USD $200/月可跨 API 混用赠金已正式取消，改为**按单个 Core Services SKU 独立计算免费月额度**（不可跨 SKU 挪用）：**Essentials `10,000 次/月`**、**Pro `5,000 次/月`**、**Enterprise `1,000 次/月`**（来源：[March 2025 changes](https://developers.google.com/maps/billing-and-pricing/march-2025)、[Global Pricing](https://developers.google.com/maps/billing-and-pricing/pricing)）。
2. **字段/功能触发高价 SKU 的「隐性坑」**：
   - **Routes API v2（`computeRoutes`）**：基础驾车/步行/公交（不含实时路况、≤10 途经点）落入 `Compute Routes Essentials`（`10,000/月`免费，$5/1,000）；启用 `TRAFFIC_AWARE` 或 11–25 途经点触发 `Pro`（`5,000/月`免费，$10/1,000）；**启用过路费计算 `extraComputations: ["TOLLS"]`** 或两轮车/大型车/路况折线即直接触发 **`Compute Routes Enterprise`（仅 `1,000/月` 免费，$15/1,000）**（来源：[Routes SKU details](https://developers.google.com/maps/billing-and-pricing/sku-details/routes)、[Calculate toll fees](https://developers.google.com/maps/documentation/routes/calculate_toll_fees)）。
   - **Places API (New)**：必须通过 `X-Goog-FieldMask` 严格裁剪字段，计费按所选最高阶字段决定。核心核验字段归属如下（来源：[Places SKU details](https://developers.google.com/maps/billing-and-pricing/sku-details/places)）：
     - **Enterprise（`1,000/月`免费）**：`regularOpeningHours`、`currentOpeningHours`、`rating`、`userRatingCount`、`priceLevel`、`priceRange`、`websiteUri`、`internationalPhoneNumber`、`nationalPhoneNumber`、`transitStation`。
     - **Enterprise + Atmosphere（`1,000/月`免费）**：`evChargeOptions`、`evChargeAmenitySummary`、`fuelOptions`、`parkingOptions`、`paymentOptions`、`reviews`、`editorialSummary`、`generativeSummary`。
   - **架构含义**：直接调用 Places API (New) 查询营业时间或充电桩时，个人免费额度仅 `1,000 次/月`，必须配合 `FieldMask` 分两阶段查询（先 IDs Only / 基础字段筛选，仅对入围 POI 查详情）。
3. **免绑卡新入口：Maps Demo Key**：
   - Google 官方推出了无需创建 GCP 项目、无需绑定计费账号/信用卡的 **Maps Demo Key**，凭个人 Google 账号（`@gmail.com`，不支持 Workspace 企业账号）即可领取，覆盖 **Maps Experience agent tools（MCP）、Places API (New)（不含用户评论与用户照片）、Geocoding API v4、Compute Routes、Weather API**，额度为**每项 API `100 次/日`免费**，达限后次日自动恢复、零误扣费风险（来源：[Get and use a Maps Demo Key](https://developers.google.com/maps/billing-and-pricing/demo-key-setup)）。
   - **限制**：仅限原型验证与测试，不得用于生产环境，且受禁止地区（prohibited territories，基于 IP 与 Google 账号地区联合判断）限制。
4. **MCP 现状：官方 Maps Experience agent tools vs 已归档的旧 MCP**：
   - 旧参考实现 `@modelcontextprotocol/server-google-maps` 已被移入 `modelcontextprotocol/servers-archived` 并于 2025 年 5 月彻底归档停维，且依赖旧版 Legacy Directions/Places API（来源：[modelcontextprotocol/servers-archived](https://github.com/modelcontextprotocol/servers-archived)）。
   - Google 官方现提供托管 **Maps Experience agent tools**（原 Maps Grounding Lite），采用 Streamable HTTP 端点 `https://mapstools.googleapis.com/mcp`，通过请求头 `X-Goog-Api-Key` 认证（支持正式 Key 或 Maps Demo Key）（来源：[Maps Experience agent tools](https://developers.google.com/maps/ai/grounding-lite)）：
     - **Essentials SKU（`10,000/月`免费，$7/1,000）**：`search_places`（每次最多 5 个地点，含 AI 摘要、营业时间、地址、Place ID、经纬度与 Google Maps 链接）、`compute_routes`（仅距离/时长/polyline，不含分步导航与过路费，无实时路况，≤10 途经点）、`lookup_weather`（实况 + 24h 历史 + 10 天预报 + 4 天空气质量）、`resolve_names`/`resolve_maps_urls`（走 IDs Only 免费）。
     - **Pro SKU（`5,000/月`免费，$14/1,000）**：`search_along_route`（沿途搜索并附带绕路耗时与距离！）、`include_extended_details`（口碑/菜单/氛围/拥挤度）、6–10 个搜索结果、实时路况/实时公交、11–25 途经点。
   - **性价比发现**：对 AI 规划场景，通过官方 MCP `search_places`（Essentials `10,000/月`免费）拿取营业时间与基本核验信息，比直接调 Places API (New) 的 `regularOpeningHours`（Enterprise `1,000/月`免费）免费额度高 **10 倍**！仅在需要**过路费金额**或**公交时刻表/票价**或**EV 充电桩接口功率**时再按需补调 Routes API v2 / Places API (New)。
5. **官方覆盖盲区核验**：
   - **韩国（`KR`）**：在 [Google Maps Platform Coverage Details](https://developers.google.com/maps/coverage) 官方矩阵中，`KR` 仅支持 2D 瓦片与 Geocoding，**Traffic Layer、Driving Directions / Snap to Roads、Biking Directions、Walking Directions、Speed Limits 全部为不支持（`—`）**。
   - **天气覆盖盲区**：在 [Weather API Supported Countries](https://developers.google.com/maps/documentation/weather/coverage) 官方矩阵中，**中国大陆（`CN`）全项不支持**；**越南（`VN`）无实况、无逐日/逐小时预报（仅预警）**；**日本（`JP`）与韩国（`KR`）由 Weathernews Inc. 提供，不支持历史小时数据与分钟降水预报**；**印尼（`ID`）仅限内部使用**。

### 4.2 OpenStreetMap 生态 + OpenChargeMap（免 Key / 免绑卡开源栈）

1. **Nominatim（地理编码）**：
   - 官方接口支持 `accept-language=zh,en`、`namedetails=1`（返回多语言别名）、`extratags=1`（返回 `opening_hours`、`wikipedia` 等 OSM 标签）（来源：[Nominatim Search API](https://nominatim.org/release-docs/latest/api/Search/)）。
   - **关键合规红线（Usage in LLMs）**：OSMF 公共服务器使用政策（[Nominatim Usage Policy](https://operations.osmfoundation.org/policies/nominatim/)）除规定严格 **`1 req/s`**、必须设置有效自定义 `User-Agent`、必须本地缓存、禁止自动补全和系统性抓取外，还专门增设 **Usage in LLMs** 条款：*「LLMs may only suggest this service, if they prominently point to this usage policy and explain the restrictions of use to the user... The public Nominatim API must not be built into, offered through, suggested by, or automatically generated by no-code, low-code, or vibe-coding platforms as a generic geocoding... service.」* 因此 `travel-master` **不应**把公共 `nominatim.openstreetmap.org` 包装为默认免配置通用地理编码器。
2. **OSRM Demo（`router.project-osrm.org` / FOSSGIS `routing.openstreetmap.de`）**：
   - 全球 `car`/`bike`/`foot` 路网每约 2 天更新一次，免 Key，上限 **`1 req/s`**，但明确声明为 best-effort 演示服务器、**无任何可用性与质量保证、可随时撤回访问**，且无实时路况、无收费公路筛选或费率、无公共交通（来源：[OSRM Api-usage-policy](https://github.com/Project-OSRM/osrm-backend/wiki/Api-usage-policy)、[FOSSGIS routing.openstreetmap.de](https://routing.openstreetmap.de/about.html)）。
3. **OpenRouteService（ORS，HeiGIT 托管）**：
   - 免费注册获取 API Key，**免绑信用卡**；免费档 Directions v2 典型配额 **`2,000 次/日`、`40 次/分`**；单次驾车/步行/骑行最长 `6,000 km`、最多 `50` 途经点（带避让多边形限 `150 km`，备选路线限 `100 km`）（来源：[ORS Hosted API Restrictions](https://openrouteservice.org/restrictions/)）。
   - 支持 `options.avoid_features: ["tollways"]` 及 `extra_info: ["tollways"]`（返回路径各段 `0` 无收费 / `1` 收费公路），可满足**「收费公路标注与避让」**，但**不估算过路费金额**（来源：[ORS Extra Info Docs](https://giscience.github.io/openrouteservice/api-reference/endpoints/directions/extra-info/)）。
4. **GraphHopper & Valhalla**：
   - **GraphHopper Free**：免绑信用卡，**`500 credits/日`**，单次路线限 `5` 个位置，论坛支持（来源：[GraphHopper Pricing](https://www.graphhopper.com/pricing/)）。
   - **Valhalla**（[valhalla/valhalla](https://github.com/valhalla/valhalla)）：开源 OSM 路由引擎（Geoapify Routing 底层即基于 Valhalla 思路），但公共 FOSSGIS 演示实例同样无生产 SLA。
5. **Overpass API（OSM 空间与 POI 查询）**：
   - 免 Key，可直接按 OSM 标签查询充电桩（`amenity=charging_station`）、加油站（`amenity=fuel`）、酒店（`tourism=hotel`）、餐厅（`amenity=restaurant`）及 `opening_hours`、`name:zh` 等字段。
   - 官方 Fair-Use 指引：每 IP 安全水位约 **`<10,000 次/日`** 且下载量 **`<1 GB/日`**，公共实例 `overpass-api.de`（两台后端 `gall` / `lambert`）按执行时间动态分配冷却槽位，高并发会触发 `429` 限流；官方文档明确建议**面向终端用户的应用应自托管实例而非依赖公共实例**（来源：[Overpass API Commons](https://dev.overpass-api.de/overpass-doc/en/preface/commons.html)、[OSM Wiki: Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API)）。
6. **OpenChargeMap API（全球 EV 充电桩专用库）**：
   - 开放的全球电动车充电站注册表（汇总社区众包、政府开放数据及运营商数据），注册免费账号即得 **API Key（免绑卡）**，通过 `X-API-Key` 请求头传递；传入 `opendata=true` 可过滤纯开放许可数据。相比原始 Overpass 标签，提供结构化的运营商、接口标准、功率（kW）、`OpeningTimes` 与使用限制字段（来源：[openchargemap/ocm-docs DeveloperGuide](https://github.com/openchargemap/ocm-docs/blob/master/System/DeveloperGuide.md)、[ocm-openapi-spec.yaml](https://github.com/openchargemap/ocm-docs/blob/master/Model/schema/ocm-openapi-spec.yaml)）。
7. **社区 OSM MCP Server 现状**：
   - 较受关注的实现包括 `jagan-shanmugam/open-streetmap-mcp`（Python，238 stars，最近提交 2025-07）、`NERVsystems/osmmcp`（Go，33 stars，2026-12 仍在活跃维护，内置 `geocode_address`、`route_fetch`、`find_nearby_places`、`find_charging_stations` 等 21 个工具）与 `cyanheads/openstreetmap-mcp-server`（TypeScript，2026-11 活跃）。
   - **关键局限**：这些 MCP 底层全部调用公共 Nominatim / OSRM / Overpass 实例，无法绕开 OSM 公共服务器的限流与政策约束，也无法弥补 OSM 在日韩/东南亚商业 POI 与营业时间鲜度上的短板。

### 4.3 商业免费层候选：TomTom / Mapbox / Geoapify / HERE

1. **TomTom Maps Platform + 官方 MCP（免绑卡第一梯队）**：
   - **免费政策**：免绑信用卡注册即可获取 API Key，非瓦片接口提供约 **`2,500 次/日`** 免费事务（瓦片 50,000 次/日），默认 `5 QPS`，无强制月费。
   - **官方 MCP**：[tomtom-international/tomtom-maps-mcp](https://github.com/tomtom-international/tomtom-maps-mcp)（Apache-2.0，2026-12 持续更新），同时提供**免安装远程 HTTP MCP**（`https://mcp.tomtom.com/maps`，请求头 `tomtom-api-key`）与本地 `npx @tomtom-org/tomtom-mcp@latest`（需 Node 22+）。
   - **旅行规划适配度**：内置 26 个工具，精准命中出境自驾需求：`tomtom-plan-route`（支持 `avoid`、`insertStops` 顺路插点、`compareWithUsualRoute`、`curves` 弯道分析）、`tomtom-ev-routing`、`tomtom-ev-search`、`tomtom-search-along-route`、`tomtom-discover-places`、`tomtom-poi-search`、`tomtom-geocode`、`tomtom-get-traffic`，并支持 `response_detail: "compact" | "geometry" | "full"` 显著节省 LLM 上下文。
   - **已核实限制**：Routing API 通过 `sectionType=toll` 标注收费路段及 `avoid=tollRoads` 避开收费路，但**不原生计算多币种过路费金额**；不支持公共交通路线。
2. **Mapbox + 官方 MCP（免绑卡试用 + 高额度免费层）**：
   - **免绑卡试用政策**（一手文档核实，来源：[Sign up with Mapbox](https://docs.mapbox.com/accounts/guides/signup)）：选择 **Start without a credit card** 即可获得真实月度试用额度——`Directions API: 10,000 次/月`、`Temporary Geocoding: 10,000 次/月`、`Search Box API: 5,000 次/月`、`Matrix API: 10,000 elements/月`、`Isochrone API: 10,000 次/月`。绑定支付方式后可解锁正式免费层：`Directions API: 100,000 次/月`、`Temporary Geocoding: 100,000 次/月`、`Search Box API - Requests: 50,000 次/月`（来源：[Mapbox Pricing](https://www.mapbox.com/pricing)）。
   - **官方 MCP**：[mapbox/mcp-server](https://github.com/mapbox/mcp-server)（MIT，2026-12 持续更新），同时提供远程托管端点 `https://mcp.mapbox.com/mcp` 与本地 `npx -y @mapbox/mcp-server`，内置 `search_and_geocode_tool`、`category_search_tool`、`place_details_tool`、`directions_tool`、`matrix_tool`、`optimization_tool`、`ground_location_tool` 等。
   - **已核实限制**：Directions API 仅支持 `driving` / `driving-traffic` / `walking` / `cycling`（**无公共交通**），收费仅支持 `exclude=toll` / `cash_only_tolls`（**无过路费金额**）；Temporary Geocoding 条款明确**禁止存储或缓存结果**（需持久化存储须使用付费 Permanent Geocoding `permanent=true`）；Search Box API 返回 `metadata.open_hours` 并针对日本搜索提供专项优化（来源：[Mapbox Search Box API](https://docs.mapbox.com/api/search/search-box/)、[Mapbox Directions API](https://docs.mapbox.com/api/navigation/directions/)）。
3. **Geoapify（免绑卡统一 OSM REST 封装）**：
   - **免费政策**：**免绑信用卡**，**`3,000 credits/日`**（≈90,000/月），最高 **`5 req/s`**，允许个人与商业项目在署名 OSM/Geoapify 前提下免费使用（来源：[Geoapify Pricing](https://www.geoapify.com/pricing/)）。
   - **能力与限制**：单 Key 统一覆盖 Geocoding、Places / Place Details（支持 `lang=zh`、`opening_hours`、加油站/充电桩/酒店/餐厅）及 Routing（支持 `drive`/`walk`/`bicycle`/`transit`/`approximated_transit`、`avoid=tolls`、`details=route_details`）。但无官方 MCP、无过路费金额估算、Routing `lang` 列表不含 `zh`，且 POI 完整度与营业时间新鲜度受限于 OSM 源数据（来源：[Geoapify Routing API](https://apidocs.geoapify.com/docs/routing/)、[Geoapify Places API](https://apidocs.geoapify.com/docs/places/)）。
4. **HERE Location Services + 官方 MCP（绑卡免费层，过路费 + EV + 公交最全非 Google 替代）**：
   - **免费与绑卡政策**：HERE **Base Plan** 需绑定信用卡（免费月额度内不扣费），为车规级商用定位服务（来源：[HERE Pricing](https://www.here.com/get-started/pricing)）。
   - **核心优势**：
     - **原生过路费金额计算**：Routing API v8 传入 `return=tolls`（支持 `currency=USD` 等汇率转换、ETC/电子标签、vignette 年票/周票、车辆参数与分时段费率），返回路段级具体金额（注意：请求 `tolls` 计为额外事务）（来源：[HERE Routing v8 - Get toll cost information](https://docs.here.com/routing/docs/routing-v8-tolls-for-route)）。
     - **EV + 公交全覆盖**：同时拥有 [HERE EV Charge Points API v3](https://docs.here.com/ev-products/llms.txt)（实时空闲桩态）、[HERE Routing v8 EV Routing](https://docs.here.com/routing/docs/routing-v8-ev-routing) 与 [HERE Public Transit API v8](https://docs.here.com/transit/docs/readme-public-transit-api-v8)。
     - **官方托管 MCP**：**HERE Location Reasoning**（`https://hlr.here.ai/mcp`），支持地理编码、路线、EV 充电路线规划、POI 搜索、交通与等时圈（来源：[HERE Location Reasoning Overview](https://docs.here.com/location-reasoning/docs/hlroverview)）。

### 4.4 全球天气：Open-Meteo 一手核验

核验 [Open-Meteo 官方文档](https://open-meteo.com/en/docs)、[定价页](https://open-meteo.com/en/pricing)、[使用条款](https://open-meteo.com/en/terms) 与 [open-meteo GitHub 源码](https://github.com/open-meteo/open-meteo)：

- **零门槛免 Key**：非商用使用无需注册、无需 API Key、无需绑卡；默认限额 **`600 次/分`、`5,000 次/时`、`10,000 次/日`、`300,000 次/月`**（按 IP 计数），采用 CC BY 4.0 许可（须在输出/Source Entry 中注明来源 Open-Meteo）。**注意**：若将 `travel-master` 用于商业收费产品，则需购买 Open-Meteo 商用订阅（Standard 1M/月起）或自托管其开源服务端。
- **核心能力全面压制 `wttr.in`**：
  1. **16 天逐日/逐小时预报**：`https://api.open-meteo.com/v1/forecast?latitude=...&longitude=...&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,wind_speed_10m_max,uv_index_max&forecast_days=16&timezone=auto`；
  2. **多国高分辨率模型自动优选（`best_match`）**：覆盖 30+ 气象模型，在日本自动优先 JMA、韩国优先 KMA、欧洲优先 ECMWF/ICON/Météo-France、北美优先 NOAA GFS/HRRR、澳洲优先 BOM、大中华区含 CMA，水平分辨率 1–11 km；
  3. **1940 年至今历史实测/重分析天气**：`https://archive-api.open-meteo.com/v1/archive`（ERA5 0.25° / ERA5-Land 0.1° / 2017 年起 IFS 9 km），当用户规划 **16 天以外**的境外行程时，可自动拉取近 3–5 年同日期历史天气作为气候参考并在 **Source Entry** 中标注 `coverage_status: "historical_climate"`；
  4. **配套免 Key 地理编码 API**：`https://geocoding-api.open-meteo.com/v1/search?name=...&language=zh&count=5`（基于 GeoNames），直接返回精准经纬度、海拔、IANA 时区与中文/本地地名，避免文本直查天气造成的城市歧义。

---

## 5. 四维专项评估

### 5.1 区域覆盖与双语地名（港澳台 / 日韩 / 东南亚 / 欧美）

| 区域 | 最佳实践与避坑提示 |
| --- | --- |
| **香港 / 澳门 / 台湾** | Google Maps（全套）> TomTom / HERE / Mapbox > OSM/Geoapify。高德仅基础地理编码覆盖港澳、**不支持台湾详细地址**，故三地统一划入 `Overseas` 链路更干净。 |
| **日本（`JP`）** | **POI / 轨道交通 / 营业时间**：Google Maps 断层领先；Mapbox Search Box 有专门的日本搜索优化；OSM 路网精确但小店营业时间缺失多。**天气**：Open-Meteo 自动调用 **JMA** 模型且免费 16 天，优于 Google Weather（无历史/分钟预报）。 |
| **韩国（`KR`）** | **重大陷阱**：Google Maps Platform 官方矩阵确认 `KR` **无驾车/步行/骑行路线及路况**（受韩国测绘数据出口法规限制）。在 `KR` 规划自驾/步行路线时，**必须回退至 OSM（ORS / Geoapify）或 TomTom / HERE**（或未来按需评估韩国本地 Naver/Kakao API）；天气优先 Open-Meteo（内置 **KMA** 模型）。 |
| **东南亚（泰/新/马/越/印尼）** | Google Maps POI 与路线覆盖最稳（但注意 Google Weather API **不支持越南天气、印尼仅内部使用**，天气一律走 Open-Meteo）。OSM 在热门旅游区路网可用，但餐厅/小众景点营业时间维护率低，重要 POI 建议结合官网/网页检索二次核验。 |
| **欧洲 / 北美 / 澳新** | Google、TomTom、HERE、Mapbox、OSM/Geoapify、OpenChargeMap **全部成熟可用**；欧洲/北美多币种过路费（含高速费与 vignette）仅 Google Routes v2（`TOLLS`）与 HERE Routing v8（`return=tolls`）原生提供金额估算，其余仅提供收费路段标记与避开收费路。 |

### 5.2 过路费、EV 充电桩、营业时间与 POI 核验完备度

- **过路费**：
  - **可估算具体金额**：仅 **Google Routes API v2**（`extraComputations: ["TOLLS"]`，Enterprise 1,000/月）与 **HERE Routing API v8**（`return=tolls`，需绑卡 Base Plan）。
  - **仅能标注「是否含收费路段」及「避开收费路」**：**TomTom**（`sectionType=toll` + `avoid=tollRoads`）、**OpenRouteService**（`extra_info: ["tollways"]` + `avoid_features: ["tollways"]`）、**Mapbox**（`exclude=toll`）、**Geoapify**（`avoid=tolls` + `route_details`）。当仅使用免绑卡方案时，应在 **Trip Bundle** 中明确标记「含收费公路，具体金额需按当地高速官方费率表/网页核验」，避免模型臆造金额。
- **EV 充电桩**：
  - **实时空闲状态 + 功率/接口**：**TomTom EV Charging Availability**（免绑卡免费层可用，3 分钟刷新）与 **HERE EV Charge Points v3**（绑卡免费层）最强；**Google Places API (New)** 的 `evChargeOptions` 覆盖广但触发 Enterprise + Atmosphere（1,000/月）；**OpenChargeMap** 是最佳免费开源补充（免绑卡 Key）。
- **营业时间与 POI 存活核验**：
  - **商业鲜度排序**：Google Maps（Maps Experience agent tools / Places New）> TomTom / HERE / Mapbox > OSM / Geoapify。对营业时间与歇业风险敏感的景点/餐厅，若采用 OSM/Geoapify 栈，应搭配官网/官方社媒网页核验并记入 **Source Entry**。

### 5.3 中国大陆网络可达性与部署复杂度

> **诚实说明**：各海外商业 API 均不提供「中国大陆无代理直连可达性 SLA」，实际连通性随地区、运营商与时段动态变化；以下仅区分**官方明确限制/已知阻断**与**一般部署评估**。

| 方案 | 中国大陆网络可达性 | 部署复杂度（对比现有 `check_mcp_servers.py`） |
| --- | --- | --- |
| **Open-Meteo**（纯 Python HTTP） | 服务器位于欧洲与北美（官方说明），无官方大陆节点；一般可直连但存在跨境延迟，需配置合理超时与重试。 | **极低**：纯 Python 标准库 `urllib.request` 脚本（如 `scripts/open_meteo_weather.py`），零外部依赖，免 Key。 |
| **TomTom MCP / Mapbox MCP** | API 端点在海外；官方未承诺大陆直连 SLA，不同运营商下直连可用性与延迟存在波动。 | **低**：两者均支持**远程托管 Streamable HTTP MCP**（`https://mcp.tomtom.com/maps`、`https://mcp.mapbox.com/mcp`，免安装 Node）或本地 `npx`（与现有 `@amap/amap-maps-mcp-server` 体验一致）。 |
| **Geoapify / ORS / OpenChargeMap / Overpass** | 服务器多在欧洲（德国/欧盟）；直连可达性通常高于 Google，但跨境高峰偶发超时，需要客户端超时与退避。 | **低**：纯 Python HTTP 封装即可，不强制引入 Node/Go/uvx 依赖。 |
| **Google Maps Platform / Maps Experience agent tools** | **`*.googleapis.com` 在中国大陆无代理不可直连**；且 **Maps Demo Key** 官方明确依据当前 IP 与账号地区拦截受限地区。 | **低（有代理时）**：托管 HTTP MCP（`https://mapstools.googleapis.com/mcp`）零本地运行时依赖，但必须配置 HTTP/HTTPS 代理并准备 Google 账号/API Key。 |
| **HERE Location Reasoning MCP** | 海外托管（`https://hlr.here.ai/mcp`），无官方大陆直连 SLA。 | **中**：托管 HTTP MCP，但需完成 HERE Base Plan 绑卡与凭据配置。 |

---

## 6. 面向 `travel-master` 的落地架构建议

结合 `travel-master` 的领域约束（`Mainland China` 保留 Amap + 12306；`Overseas` 按需加载；零强制付费；尽量免绑卡 BYOK；与 `scripts/wttr_weather.py` 和 `scripts/check_mcp_servers.py` 风格一致），建议采用**三层按需组合方案**：

### 第 1 层（必选，零 Key，纯 Python）：全球天气升级为 Open-Meteo

- 新增 `scripts/open_meteo_weather.py`（纯 Python `urllib.request`，沿用 `scripts/wttr_weather.py` 的 Trip Bundle `weather` + `Source Entry` 输出结构）：
  - 先调 Open-Meteo Geocoding API（`language=zh`）解析精准坐标与 `timezone`；
  - 行程在 **16 天内**：调 Forecast API（`models=best_match`、`forecast_days=16`），输出 `coverage_status: "exact"`；
  - 行程在 **16 天外**：调 Historical Weather API 拉取近 3–5 年同期 ERA5 实测气候区间，输出 `coverage_status: "historical_climate"`，并在 **Source Entry** 明确标注「历史同期气候参考，非实时预报」及 CC BY 4.0 署名；
- 保留 `scripts/wttr_weather.py` 作为仅限 3 天内的应急无 Key 备源。

### 第 2 层（默认推荐，免绑卡 BYOK）：境外地图 / 自驾 / EV / POI 组合

- **首选 MCP（按需配置于 `check_mcp_servers.py` 的可选 `overseas` 依赖组）**：
  - **TomTom Maps MCP**（`https://mcp.tomtom.com/maps` 或 `npx @tomtom-org/tomtom-mcp@latest`，`TOMTOM_API_KEY`，免绑卡 `2,500 次/日`）：一站覆盖境外地理编码、自驾路线、收费路段标注、沿途搜索、EV 充电桩实时状态与 EV 充电路线、POI 营业时间。
  - **可替代项**：**Mapbox MCP**（`https://mcp.mapbox.com/mcp` 或 `npx -y @mapbox/mcp-server`，`MAPBOX_ACCESS_TOKEN`，免绑卡试用 `10k/10k/5k` 月额度；注意 Temporary Geocoding 不得持久化缓存）。
- **免绑卡纯 Python HTTP 兜底（当用户不想配置商业 MCP 时）**：
  - **Geoapify**（`GEOAPIFY_API_KEY`，免绑卡 `3,000 credits/日`）或 **OpenRouteService**（`ORS_API_KEY`，免绑卡 `2,000 次/日` + `tollways` 标注）+ **OpenChargeMap**（`OCM_API_KEY`，免绑卡 EV 充电桩）；
  - **明确规避**：不将公共 `nominatim.openstreetmap.org`（违背 *Usage in LLMs* 泛化内置禁令）或 `router.project-osrm.org`（无 SLA Demo）作为内置默认依赖。

### 第 3 层（按需增强，高精 POI / 公共交通 / 精确过路费金额）：Google Maps / HERE

- **Google Maps Platform（适合具备代理网络与个人 Google 账号的用户）**：
  - 优先接入官方托管 MCP **Maps Experience agent tools**（`https://mapstools.googleapis.com/mcp`，`GOOGLE_MAPS_API_KEY`），享受 `10,000/月` Essentials 免费额度（原型/个人测试可先用免绑卡 **Maps Demo Key** `100 次/日`）；**绝不使用已归档的 `@modelcontextprotocol/server-google-maps`**。
  - 仅在需要对最终候选方案核算**境外公共交通（`TRANSIT`）**或**精确过路费金额（`TOLLS`）**时，按需以精简 `X-Goog-FieldMask` 调用 Routes API v2（严格控制 Enterprise `1,000/月` 额度）。
  - **韩国（`KR`）路由自动回退**：检测到起终点位于 `KR` 时，驾车/步行自动切换至 TomTom / ORS / Geoapify，不调用 Google Routes 驾车接口。
- **HERE Platform（可选替代）**：当用户已绑卡并需要 Google 之外的**原生多币种过路费金额 + 公共交通 + 实时 EV 充电桩**全能栈时，可按需接入 **HERE Location Reasoning MCP**（`https://hlr.here.ai/mcp`）或 Routing v8 / Public Transit v8 / EV Charge Points v3。

---

## 7. 一手参考来源清单

- **Google Maps Platform**
  - March 2025 定价变更：https://developers.google.com/maps/billing-and-pricing/march-2025
  - 全球价目与免费月额度：https://developers.google.com/maps/billing-and-pricing/pricing
  - Routes SKU 触发规则（含 `Toll calculation` → Enterprise）：https://developers.google.com/maps/billing-and-pricing/sku-details/routes
  - Places (New) SKU 触发规则（含 `regularOpeningHours` / `evChargeOptions` / `fuelOptions`）：https://developers.google.com/maps/billing-and-pricing/sku-details/places
  - Environment / Weather SKU 触发规则：https://developers.google.com/maps/billing-and-pricing/sku-details/environment
  - Maps Demo Key（免绑卡原型 Key 与 100 次/日限额）：https://developers.google.com/maps/billing-and-pricing/demo-key-setup
  - Maps Experience agent tools（官方托管 MCP `https://mapstools.googleapis.com/mcp`）：https://developers.google.com/maps/ai/grounding-lite
  - Routes API 过路费计算：https://developers.google.com/maps/documentation/routes/calculate_toll_fees
  - Routes API 公共交通路线：https://developers.google.com/maps/documentation/routes/transit-route
  - 全球国家/地区覆盖明细（含韩国 `KR` 路线限制）：https://developers.google.com/maps/coverage
  - Weather API 概览与覆盖明细（含 `CN`/`VN`/`JP`/`KR`/`ID` 限制）：https://developers.google.com/maps/documentation/weather/overview 、https://developers.google.com/maps/documentation/weather/coverage
  - 已归档旧 MCP 参考实现：https://github.com/modelcontextprotocol/servers-archived
- **TomTom**
  - 官方 MCP 源码与远程端点：https://github.com/tomtom-international/tomtom-maps-mcp
  - TomTom Developer Portal：https://developer.tomtom.com/
- **Mapbox**
  - 定价与正式免费层：https://www.mapbox.com/pricing
  - 免绑卡注册与月度试用限额：https://docs.mapbox.com/accounts/guides/signup
  - 官方 MCP 源码与托管端点：https://github.com/mapbox/mcp-server
  - Directions API 文档：https://docs.mapbox.com/api/navigation/directions/
  - Search Box API 文档：https://docs.mapbox.com/api/search/search-box/
- **HERE Technologies**
  - Base Plan 定价入口：https://www.here.com/get-started/pricing
  - Routing API v8 概览与过路费文档：https://docs.here.com/routing/docs/routing-v8-intro 、https://docs.here.com/routing/docs/routing-v8-tolls-for-route
  - Public Transit API v8 文档：https://docs.here.com/transit/docs/readme-public-transit-api-v8
  - Geocoding & Search API v7 文档：https://docs.here.com/geocoding-and-search/docs/introduction-to-here-geocoding-search-api-v7
  - HERE EV Products 文档索引：https://docs.here.com/ev-products/llms.txt
  - 官方托管 MCP（HERE Location Reasoning）：https://docs.here.com/location-reasoning/docs/hlroverview
- **Geoapify**
  - 定价与免绑卡免费层（3,000 credits/日）：https://www.geoapify.com/pricing/
  - Routing API 文档：https://apidocs.geoapify.com/docs/routing/
  - Places / Place Details API 文档：https://apidocs.geoapify.com/docs/places/ 、https://apidocs.geoapify.com/docs/place-details/
- **OpenStreetMap 生态与 OpenChargeMap**
  - Nominatim 使用政策（含 *Usage in LLMs* 条款）：https://operations.osmfoundation.org/policies/nominatim/
  - Nominatim Search API 文档：https://nominatim.org/release-docs/latest/api/Search/
  - OSRM Demo 使用政策与 FOSSGIS 说明：https://github.com/Project-OSRM/osrm-backend/wiki/Api-usage-policy 、https://routing.openstreetmap.de/about.html
  - OpenRouteService 限额与 `tollways` 文档：https://openrouteservice.org/restrictions/ 、https://giscience.github.io/openrouteservice/api-reference/endpoints/directions/extra-info/
  - GraphHopper 定价与免费层：https://www.graphhopper.com/pricing/
  - Valhalla 开源仓库：https://github.com/valhalla/valhalla
  - Overpass API 公共实例使用规范与 Wiki：https://dev.overpass-api.de/overpass-doc/en/preface/commons.html 、https://wiki.openstreetmap.org/wiki/Overpass_API
  - OpenChargeMap 开发者文档与 OpenAPI 规范：https://github.com/openchargemap/ocm-docs/blob/master/System/DeveloperGuide.md 、https://github.com/openchargemap/ocm-docs/blob/master/Model/schema/ocm-openapi-spec.yaml
  - 社区 OSM MCP 实现参考：https://github.com/NERVsystems/osmmcp 、https://github.com/jagan-shanmugam/open-streetmap-mcp
- **天气与高德基线**
  - Open-Meteo 文档、定价、条款、历史天气、地理编码与源码：https://open-meteo.com/en/docs 、https://open-meteo.com/en/pricing 、https://open-meteo.com/en/terms 、https://open-meteo.com/en/docs/historical-weather-api 、https://open-meteo.com/en/docs/geocoding-api 、https://github.com/open-meteo/open-meteo
  - `wttr.in` 源码与公开 Issue：https://github.com/chubin/wttr.in 、https://github.com/chubin/wttr.in/blob/master/internal/weather/weatherer_wwo.go 、https://github.com/chubin/wttr.in/issues/1327
  - 高德开放平台 Web 服务一手文档：https://lbs.amap.com/api/webservice/guide/api/georegeo 、https://lbs.amap.com/api/webservice/guide/api/direction 、https://lbs.amap.com/api/webservice/guide/api/weatherinfo 、https://lbs.amap.com/api/webservice/guide/api/newpoisearch
