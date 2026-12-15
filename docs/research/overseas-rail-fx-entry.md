# 境外城际铁路/公共交通、多币种汇率与跨境入境信息数据源调研

> **调研范围**：Wayfinder Research Ticket [#4](https://github.com/tf1993614/travel-master/issues/4)
> **适用边界**：服务于 `travel-master` 的 `Overseas` **Travel Region** 与 **Border Crossing** 规划场景，严格遵循项目核心约束——**零编造（所有价格与事实必须带 `Source Entry` 与时间戳）、零强制付费订阅（优先免 Key 或免费额度的 BYOK）、不做反爬/验证码绕过**。
> **核验日期**：`2026-12-15`（本文所有一手官方文档与公开免 Key 端点实测状态均基于该日期核验；未经一手源证实的字段已明确标注限制或留白。）

---

## 执行摘要（TL;DR）

| 调研领域 | 核心结论 | 推荐默认方案（免 Key / 免费 BYOK） | 关键红线 / 不可绕过缺口 |
|---|---|---|---|
| **A. 境外城际铁路与区域交通** | **时刻表/换乘路径高度开放，但动态定价城际高铁票价几乎无免费开放 API**；固定票制地区（香港、台湾）开放度最高 | **区域优先**：香港 MTR（免 Key REST + 官方 CSV 票价）、台湾 TDX（免费 Bronze OAuth2，含台铁/高铁时刻与票价）、瑞士 `transport.opendata.ch`（免 Key 时刻）；**跨洲通用**：Transitous/MOTIS（免 Key 时刻表）+ 可选 BYOK Google Routes API（`TRANSIT`） | `v6.db.transport.rest` 公共实例已停服；日本 ODPT **不含新干线**且 Hyperdia 已停更时刻表；欧洲/日本动态铁路票价禁止估算编造，须显式标记待官方渠道核价 |
| **B. 多币种汇率源** | **Frankfurter v2 重大升级**：已从早期仅 ECB（30 币种，缺 TWD/VND/MOP）扩展为聚合 **132 家央行/官方机构、200 币种（161 法币）**，全面覆盖 16 个核心出行币种 | **主源**：`api.frankfurter.dev/v2/rates`（免 Key、MIT 开源、含 CFETS/ECB/HKMA/AMCM/MAS 等央行参考价）<br>**备源 1**：`open.er-api.com/v6/latest/{BASE}`（免 Key、166 币种、带精确 UTC/Unix 时间戳，须署名） | 切勿使用 Frankfurter `/v1/`（仅 ECB 30 币种，缺 `TWD`/`VND`/`MOP`）；`fawazahmed0` 依赖的 `cdn.jsdelivr.net` 与 `*.pages.dev` 在中国内地直连存在高阻断风险，仅可作海外网络备源；均须标注“参考中间汇率，非银行/卡组织成交价” |
| **C. 跨境签证/入境与自驾法规** | **不存在免费权威实时签证 API**（IATA Timatic / TravelDoc / Sherpa 均为 B2B 定制商业接口）；开源静态签证表滞后且缺失过境/EVUS/港澳台签注细节 | **静态权威官网索引库 + 强制复核免责机制**：结构化维护各国使领馆/移民局官网、电子申报入口（Visit Japan Web、EVUS、SG Arrival Card、EES/ETIAS）及中国内地驾照合法性红线表 | **中国内地非 1949/1968 道路交通公约缔约方，无法申领合法 IDP**；日本与韩国**完全不认可中国内地驾照及任何翻译件**（须直接红牌阻断自驾方案）；所有入境条目必须强制标注“需出行前官网及承运航司复核” |

---

## 一、境外城际铁路与区域公共交通（Domain A）

### 1.1 结构性断层：时刻表/路径 vs 实时票价

在 `Mainland China` **Travel Region**，12306 提供了全国统一的时刻表与定价体系；但在 `Overseas` **Travel Region**，铁路与区域公交生态呈现出显著的**数据分层断层**：

1. **时刻表与换乘路径（Schedules & Routing）**：通过 GTFS / GTFS-RT、NeTEx、OJP（Open Journey Planner）及各国开放数据门户，全球主流城市与欧洲/港台铁路的班次、站点、运行时长均可在零付费条件下获取。
2. **固定票价的城市轨交与部分干线（Fixed-Tariff Fares）**：部分透明开放数据地区（如香港 MTR、台湾 TRA/THSR、部分发布 GTFS-Fares 的城市公交与东京都会区 ODPT 线路）直接以机器可读 JSON/CSV 公开官方标准票价。
3. **动态定价的跨城高铁与跨国铁路（Dynamic Intercity/HSR Fares）**：欧洲长途铁路（DB ICE Sparpreis、SNCF TGV/OUIGO、Eurostar、SBB 折扣票）、英国 Advance 票以及日本新干线（指定席/自由席/SmartEX 早鸟价/JR Pass 适用性）高度依赖收益管理系统与座位库存，**官方几乎不提供免费实时询价 API**，商业分销接口（如 Rail Europe、SBB SMAPI、英国 RDG Easy Fares、日本 Ekispert 标准版 / NAVITIME SDK）均面向 B2B 签约付费。

> **对 `travel-master` 数据契约的直接影响**：**Transport Leg** 的 `duration_min`、`from_station`、`to_station` 可由开放时刻表 API 写入；但若上游接口未返回权威票价字段，**严禁**像 `price_cny: 0` 或模型凭记忆估算写入 `Ticket`，必须新增/显式标注 `fare_status`（如 `"official_fixed"` / `"user_supplied"` / `"unverified_check_official"`）并附上官方购票入口。

### 1.2 全球与跨区域公共交通 API / 路由引擎实测评估

| 数据源 / 工具 | 认证与免费额度 | 地理覆盖 | 时刻表/路径 | 票价覆盖实情 | 关键约束与一手来源 |
|---|---|---|---|---|---|
| **Google Maps Routes API (`TRANSIT`)** | **BYOK（需绑定 Google Cloud 结算账号）**；Essentials SKU 含 **10,000 次/月免费额度**，超出约 $5/1,000 次（另有无结算账号的限额 Maps Demo Key 仅限原型测试） | 全球最强（涵盖日本新干线、欧美干线及城市公交） | 强（实时+计划班次、多段换乘、步行衔接） | **有条件返回** `travelAdvisory.transitFare`（及 `localizedValues.transitFare`）：须在 `X-Goog-FieldMask` 显式声明，且**仅当整条路径的所有换乘段均有票价数据时才返回**；欧洲动态高铁等缺价段会直接省略该字段 | 中国内地直连受阻；需用户自带 Key 与结算账号。[Google Routes API Docs](https://developers.google.com/maps/documentation/routes) / [Pricing & Usage Limits](https://developers.google.com/maps/billing-and-pricing/pricing) |
| **Transitous (`api.transitous.org`, MOTIS 2)** | **免 Key、免费**（非商业用途；重度路径请求超过 **720 次/24 小时**需提前与维护团队协商） | 全球多国聚合，**欧洲（德/瑞/法/奥等）与北美 GTFS/NeTEx 覆盖极佳** | 强（`/api/v1/plan` 返回多方案、实时/计划起止时间、换乘次数） | **无票价**（2026-12-15 实测苏黎世→伯尔尼 `GET /api/v1/plan` 返回 HTTP 200、6 条 `itineraries`，`debugOutput.fares: 0`，响应对象无 fare 字段） | 开源社区驱动，适合作为欧洲免 Key 时刻表主力，替代已停服的 `db.transport.rest`。[Transitous Docs](https://transitous.org/) / [API Usage](https://transitous.org/doc/) |
| **Transitland v2 API (Interline)** | **免费 BYOK**（`apikey`）：**Explorer 免费版**（非商用）5,000 REST 次/月 + 1,000 Routing 次/月；Hobbyist/Academic 申请免商 50,000 REST/月；Pay-As-You-Go 商用含 10,000 次/月免费额度 | 全球数千条 GTFS / GTFS-RT 源（欧美/澳新覆盖好，日本/东南亚铁路偏弱） | 中强（`/v2/rest/routes`、`/stops`、`/stops/{stop_key}/departures` 含实时离站） | **REST v2 无独立票价接口**；票价信息仅取决于原始静态 GTFS 包内是否自带 `fare_attributes.txt` 或 GTFS-Fares v2 文件 | 适合站点/班次查证，不直接承担端到端计价。[Transitland API v2](https://www.transit.land/documentation/datastore/api-v2) / [Plans & Quotas](https://www.transit.land/documentation/plans-quotas-and-billing) |
| **Mobility Database + OpenTripPlanner (OTP 2)** | Mobility Database REST API 免费；OTP 2 开源自托管（LGPL） | 100+ 国家 GTFS/GTFS-RT/GBFS 目录索引 | OTP 2 自建图引擎支持多式联运 | OTP 2 原生支持 **GTFS Fares v1** 及实验性 **GTFS Fares v2**（`"FaresV2": true`），前提是所导入的 GTFS 源本身含票价表 | Mobility Database 仅提供 feed 元数据与下载，不提供在线路径查询；OTP 2 需按区域构建并维护图实例，对轻量 CLI/Skill 运维过重。[Mobility Database](https://mobilitydatabase.org/) / [OTP Fares Docs](https://docs.opentripplanner.org/en/latest/Fares/) |
| **Navitia / Hove（原 Kisio Digital）** | 需 Bearer Token；公开注册受限，测试 `sandbox` 仅含巴黎虚拟数据 | 法国/欧洲历史覆盖较强，但公共开放度收缩 | 仅通过商业授权或区域交通局（如巴黎大区 IDFM PRIM）获取实时路由 | 公共沙盒不含真实商业铁路票价 | 维护方 Hove 已将核心开源仓库（`hove-io/navitia`）归档/闭源并转向商业模式，**不建议作为通用依赖**。[Navitia Docs](https://doc.navitia.io/) / [IDFM PRIM](https://prim.iledefrance-mobilites.fr/) |

### 1.3 重点区域铁路与城市交通数据源深潜

#### 1. 欧洲城际与跨境铁路（德 / 瑞 / 法 / 英 / 欧铁）

* **德国铁路 Deutsche Bahn（关键避坑）**：
  * **历史公共接口已失效**：DB 已永久关闭传统 HAFAS 后端（`mgate.exe`）；社区广泛引用的公共 REST 代理 **`v6.db.transport.rest` 因上游封禁与稳定性问题已正式停服**（2026-12-15 实测请求 `https://v6.db.transport.rest/` 直接触发 TLS `UNEXPECTED_EOF_WHILE_READING` 错误；亦已在 `derhuerst/db-rest` 仓库确认停服）。
  * **非官方客户端风险**：`public-transport/db-vendo-client` 虽改接 DB 新版 `vendo`/`movas` 移动端接口并支持 `bestprice` 询价，但其本质为逆向移动端接口，上游实施极严 IP 限流（社区观测约 **60 req/min/IPv4** 或 **100–150 req/5min** 即封禁），且违反“仅用官方/开放源、不碰反爬边界”的原则，**不建议在 `travel-master` 中直接集成**。
  * **官方开放源**：DB API Marketplace 的 **Timetables API** 提供 **Free 免费档**（需注册 API Key，约 60 次/分钟），可按 EVA 车站代码查询计划时刻（`/plan`）与实时变更（`/fchg`、`/rchg`），但**无免费官方票价 API**。实时票价应引导核查官网 [bahn.de](https://www.bahn.de/)。
  * 一手来源：[DB API Marketplace](https://developers.deutschebahn.com/)、[derhuerst/db-rest](https://github.com/derhuerst/db-rest)、[public-transport/db-vendo-client](https://github.com/public-transport/db-vendo-client)。
* **瑞士（SBB 与瑞士全国公交）**：
  * **`transport.opendata.ch`**（社区免费免 Key 封装）：**2026-12-15 实测 HTTP 200 可用**。调用 `GET https://transport.opendata.ch/v1/connections?from=Zurich&to=Geneva&limit=1` 返回 `duration`（`00d02:53:00`）、`products`（`["IC 1"]`）、`sections`、`capacity1st`/`capacity2nd`，**不含票价**。
  * **官方门户 `opentransportdata.swiss`**：免费注册 API Key 即可使用 **OJP 2.0** 路径规划、GTFS/NeTEx 时刻表与 SIRI-SX 延误预警；同样**不含票价**（SBB SMAPI 票务/定价为商业 B2B 授权，官网查价见 [sbb.ch](https://www.sbb.ch/)）。
  * 一手来源：[transport.opendata.ch](https://transport.opendata.ch/)、[opentransportdata.swiss](https://opentransportdata.swiss/en/)。
* **法国（SNCF）**：
  * `data.sncf.com` / `numerique.sncf.com` 免费开放 TGV、TER、Intercités 的 GTFS / GTFS-RT / NeTEx 时刻表与站台数据；但**无免费实时订票询价 API**（开放数据集中仅有历史/参考票价区间），实时票价须以 [sncf-connect.com](https://www.sncf-connect.com/) 为准。
* **英国（National Rail / Rail Delivery Group）**：
  * 英国官方已将原 NRDP 迁移至 **Rail Data Marketplace**（[raildata.org.uk](https://raildata.org.uk/)）。免费注册即可调用 **Darwin** 实时发车牌与时刻表（NRE OGL 许可）；但 **Easy Fares** 等票价 API 属于分级商业产品（仅提供极小额的 30 天 100 次 Demo 测试版）。
* **Rail Europe / Eurail**：
  * [raileurope.com](https://www.raileurope.com/) 仅面向消费者订票与 B2B 签约伙伴，**无公开免费开发者 API**。

#### 2. 日本新干线与都市轨交（重大覆盖缺口！）

* **公共交通开放数据中心（ODPT）**：
  * 官网 [odpt.org](https://www.odpt.org/) / [developer.odpt.org](https://developer.odpt.org/) / [ckan.odpt.org](https://ckan.odpt.org/)，个人开发者免费注册申请 `acl:consumerKey`，覆盖东京 Metro、都营地铁、筑波快线、百合海鸥号、多家巴士及部分航空/渡轮的静态时刻、票价与实时位置。
  * **核心缺口（一手目录原文核实）**：JR 东日本在 ODPT 开放数据目录明确写明：
    > 「東京都、神奈川県、埼玉県、千葉県とその周辺の一部の在来線を対象とします。**新幹線は含みません。**」（仅限东京都市圈及周边部分在来线，**不包含新干线**。）
  * JR 东海（东海道新干线）、JR 西日本、JR 九州等全国跨城干线亦未通过 ODPT 全面开放。
* **Hyperdia 状态核实**：
  * 老牌英文日本换乘查询网站 [hyperdia.com](https://www.hyperdia.com/) **已停止提供具体列车时刻表、车次与中途停站查询**，目前仅展示平均耗时与参考票价，不可用于真实班次规划。
* **商业日本交通 API（Ekispert / NAVITIME）**：
  * **駅すぱあと API（Val Laboratory，[docs.ekispert.com](https://docs.ekispert.com/)）**：商业 Standard 计划完整支持全日本新干线、特急、指定席/自由席票价；但其 **Free 免费计划**仅限简易站名查询与基础平均路径，**90 天免费评估版则限制数据覆盖区域**，不满足全境免费长期生产调用。
  * **NAVITIME API（[api-sdk.navitime.co.jp](https://api-sdk.navitime.co.jp/)）**：全境多式联运含新干线与 JR Pass 过滤，但属 B2B 商业授权（第三方市场仅有严格次数上限的试用）。
* **日本新干线权威核价/订票官网（引用索引，无免费公开 API）**：
  * 东海道 / 山阳 / 九州新干线（东京–名古屋–京都–大阪–广岛–博多）：**SmartEX**（[smart-ex.jp](https://smart-ex.jp/)）
  * 东北 / 上越 / 北陆 / 北海道新干线：**JR-East Train Reservation**（[eki-net.com](https://www.eki-net.com/)）
  * 西日本山阳 / 北陆及关西特急：**JR-West Online Train Reservation**（[westjr.co.jp/global](https://www.westjr.co.jp/global/en/)）

#### 3. 中国香港与中国台湾（免付费开放数据标杆）

* **中国香港（DATA.GOV.HK & MTR 港铁开放数据）— 免 Key、时刻+票价双全**：
  * **实时下班车 API（免 Key，2026-12-15 实测 HTTP 200）**：
    * 端点：`GET https://rt.data.gov.hk/v1/transport/mtr/getSchedule.php?line={LINE}&sta={STA}`（如 `line=AEL&sta=HOK`），返回 JSON 含 `sys_time`、`curr_time`、上/下行列表、`plat`（月台）、`time`、`ttnt`（距下班车分钟数）。
    * 覆盖线路：`AEL`、`TCL`、`TML`、`TKL`、`EAL`、`SIL`、`TWL`、`ISL`、`KTL`、`DRL`。
    * 规格书：[Next Train Data Dictionary PDF](https://opendata.mtr.com.hk/doc/Next_Train_DataDictionary_v1.7.pdf) / [DATA.GOV.HK 实时港铁数据集](https://data.gov.hk/en-data/dataset/mtr-data2-nexttrain-data)。
  * **官方静态全网票价 CSV（免 Key，2026-12-15 实测 HTTP 200）**：
    * 港铁重铁票价：`https://opendata.mtr.com.hk/data/mtr_lines_fares.csv`（实测表头含 `SRC_STATION_NAME`, `DEST_STATION_NAME`, `OCT_ADT_FARE` 成人八达通, `SINGLE_ADT_FARE` 成人单程票, `OCT_STD_FARE`, `OCT_JOYYOU_SIXTY_FARE` 等完整字段，如 Central→Admiralty 成人八达通 `4.90 HKD` / 单程票 `5.00 HKD`）。
    * 机场快线票价：`https://opendata.mtr.com.hk/data/airport_express_fares.csv`；完整数据字典：[DataDictionary.zip](https://opendata.mtr.com.hk/doc/DataDictionary.zip)。
    * 注：香港西九龙至中国内地跨境高铁票务统一走 12306 / 港铁高速铁路渠道。
* **中国台湾（交通部 TDX 运输资料流通服务平台）— 免费 BYOK、台铁+高铁时刻与票价双全**：
  * 门户：[tdx.transportdata.tw](https://tdx.transportdata.tw/)。
  * **认证方式**：采用 OAuth 2.0 `client_credentials` 模式，向 `https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token` 换取 `access_token`（有效期 `86400` 秒 / 24 小时，**脚本必须本地缓存 Token**）。
  * **免费额度（Bronze 铜级基本会员，0 TWD/月）**：频率上限 **5 次/分钟**、每月 **3 点免费额度**（未登录访客模式仅限 **20 次/IP/天**）；调用时建议带 `Accept-Encoding: gzip` 及 OData `$filter`/`$select` 减少开销。
  * **覆盖范围**：标准化 OData/JSON 接口涵盖 **台铁（`v3/Rail/TRA`）** 与 **台湾高铁（`v3/Rail/THSR`）** 的每日时刻表、起迄站（OD）时刻及**官方标准票价表**。

### 1.4 境外铁路/公交 MCP Server 生态核查

截至 2026-12-15，**不存在官方维护的全球统一境外铁路 MCP Server**；GitHub 上已有若干按区域/单一接口封装的社区 MCP 项目：

| MCP 仓库 | 底层数据源 | 能力范围 | 局限与评估 |
|---|---|---|---|
| [`cyanheads/transitland-mcp-server`](https://github.com/cyanheads/transitland-mcp-server) | Transitland v2 API（需免费 BYOK Key） | 全球 GTFS 线路、站点、实时离站查询 | 无端到端跨城票价；非官方维护 |
| [`malkreide/swiss-transport-mcp`](https://github.com/malkreide/swiss-transport-mcp) | `opentransportdata.swiss`（OJP 2.0、SIRI-SX） | 瑞士全网路径、实时发车、延误、编组与满载预测 | 仅限瑞士；不含票价 |
| [`Fabsbags/sbb-mcp`](https://github.com/Fabsbags/sbb-mcp) | SBB SMAPI | 瑞士时刻、票价与购票链接 | 依赖 SBB 商业 SMAPI 凭证，普通用户无法免付费接入 |
| [`jorekai/db-timetable-mcp`](https://github.com/jorekai/db-timetable-mcp) | DB Timetables API（官方免费 Key） | 德国车站搜索、到发车板与延误 | 仅德国站牌时刻，无路径比价/票价 |

> **工程建议**：相比强依赖碎片化、维护周期不确定的第三方 MCP，在 `travel-master` 中更适合通过**确定性 Python 脚本**直接调用上述稳定公开 REST/CSV 接口（香港 MTR、台湾 TDX、瑞士 `transport.opendata.ch`、Transitous/MOTIS，及可选 BYOK Google Routes API），统一输出标准化 `Route Segment` / `Ticket` 与 `Source Entry`。

---

## 二、多币种汇率数据源（Domain B）

本节聚焦**可由确定性 Python 脚本稳定调用、无需付费订阅、输出可审计日期/时间戳**的汇率 API，并以中国旅客高频境外目的地所涉 **16 个核心币种**作为硬性覆盖基准：
`CNY, HKD, MOP, TWD, JPY, KRW, THB, SGD, MYR, VND, USD, EUR, GBP, AUD, CAD, CHF`。

### 2.1 一手实测与核心参数对比（核验日期：`2026-12-15`）

| 数据源 | 认证 / 开源许可 | 实测覆盖币种总数 | 16 个核心出行币种覆盖情况 | 更新频率与响应时间戳字段 | 限流与署名要求 | 中国内地直连可达性评估 |
|---|---|---|---|---|---|---|
| **Frankfurter API v2**<br>`https://api.frankfurter.dev/v2/rates` | **免 Key**；MIT 开源（可 Docker 自建） | **200**（实测：161 法币 + 35 加密 + 4 贵金属）；聚合 **132 家央行/官方机构** | **16/16 全覆盖**（实测全部返回，含 `TWD`/`VND`/`MOP`/`CNY`，数据源含 `CFETS`、`ECB`、`HKMA`、`AMCM`、`MAS`、`BOJ` 等） | 每日央行参考价（按各央行工作日节奏，如 ECB 约 16:00 CET、CFETS/MAS/AMCM 每日发布）；每条返回 `date`（`YYYY-MM-DD`） | 无硬性日/月配额，有防滥用并发限流（实测连续快速请求易触发 TLS 握手超时，**必须本地按日缓存**）；MIT 许可无强制前端署名 | 独立海外域名，无 `jsdelivr`/`pages.dev` 已知封锁史，但直连存在跨境 TLS 抖动风险 → 需设超时并配本地缓存+备源 |
| **Frankfurter API v1（避坑！）**<br>`https://api.frankfurter.dev/v1/latest` | **免 Key**；MIT 开源 | **仅 30**（仅限 ECB 欧洲央行） | **13/16（缺失 `MOP`、`TWD`、`VND`！）** | 仅 ECB 工作日 16:00 CET；返回 `date`（`YYYY-MM-DD`） | 同上 | 同上；**切勿作为亚太出行唯一接口** |
| **ExchangeRate-API Open Access**<br>`https://open.er-api.com/v6/latest/{BASE}` | **免 Key**；免费个人及基础商用（禁止二次转售原始数据源） | **166**（实测 HTTP 200） | **16/16 全覆盖**（实测含 `MOP`/`TWD`/`VND`/`CNY`/`HKD` 等全部 16 币种） | 每日更新一次；**时间戳最完整**：`time_last_update_unix`、`time_last_update_utc`、`time_next_update_unix`、`time_next_update_utc`、`base_code` | 无固定 Key 配额，按 IP 动态防刷；按 24h 或每小时缓存绝不触限；触发 `HTTP 429` 后 **20 分钟自动解除**；**强制要求页面署名** `Rates By Exchange Rate API` 链接至官网 | 独立域名，未绑被封公共静态 CDN；仍建议纳入统一超时与降级链 |
| **fawazahmed0/exchange-api**<br>`cdn.jsdelivr.net/...` & `*.currency-api.pages.dev` | **免 Key**；**CC0-1.0**（公共领域，无署名要求） | **339**（实测 HTTP 200，含法币/加密/贵金属） | **16/16 全覆盖**（全小写 ISO 键，支持 `@{YYYY-MM-DD}` 历史日期） | 每日静态 JSON；返回 `date`（`YYYY-MM-DD`） | 无速率限制，静态 CDN 分发 | **中国内地直连高风险！** `cdn.jsdelivr.net` 因 ICP 备案撤销长期存在 DNS 污染/TCP 重置；`*.pages.dev` 在内地常遭 SNI/DNS 阻断或严重丢包。**仅可作海外网络环境末级备源** |
| **Open Exchange Rates**<br>`openexchangerates.org` | 需注册 Free API Key | 170+ | 覆盖全，但**免费版基准币严格锁定 `USD`**（换算 `CNY` 需交叉计算） | 每小时更新；返回 Unix `timestamp` | **1,000 次/月**；限非商业/个人用途 | 免费版受限且需 Key，不推荐作默认 |
| **CurrencyFreaks**<br>`currencyfreaks.com` | Key 免费版需注册；另有免 Key `open-rates` 端点 | 170+ | Key 免费版基准币**锁定 `USD`**；免 Key 端点支持任意基准币 | 每日更新 | Key 免费版 **1,000 次/月** | 生态成熟度与开源审计性弱于 Frankfurter v2 / `open.er-api.com` |
| **Fixer.io**<br>`fixer.io` | 需注册 Free API Key | 170+ | **免费版基准币严格锁定 `EUR`**（传其他 `base` 返回 `base_currency_access_restricted`） | 免费版每小时 | **仅 100 次/月**，且免费版长期不支持 HTTPS | **不适用** |

### 2.2 关键一手发现：Frankfurter v1 与 v2 的本质差异

许多二手技术文章仍停留在“Frankfurter 仅支持 30 个 ECB 币种、不支持新台币/越南盾/澳门元”的旧认知。经 `2026-12-15` 直接核验 [frankfurter.dev](https://frankfurter.dev/)、[lineofflight/frankfurter](https://github.com/lineofflight/frankfurter) 及在线端点：

* **`GET https://api.frankfurter.dev/v1/currencies`**（实测 HTTP 200）：确实仅返回 **30 个 ECB 币种**，明确缺失 `MOP`、`TWD`、`VND`。
* **`GET https://api.frankfurter.dev/v2/currencies`** 与 **`/v2/providers`**（实测 HTTP 200）：v2 架构升级为多央行聚合引擎，内置 **132 个官方机构数据源**，其中包括与华语及亚太出行高度相关的官方源：
  * `CFETS`（中国外汇交易中心人民币中间价，`https://www.chinamoney.com.cn/english/bmkcpr/`）
  * `HKMA`（香港金融管理局）
  * `AMCM`（澳门金融管理局，涵盖 `MOP`、`TWD`、`CNY` 等）
  * `MAS`（新加坡金融管理局，涵盖 `TWD`、`VND`、`CNY`、`SGD` 等）
  * `ECB`（欧洲央行）、`BOJ`（日本央行）
* **`GET https://api.frankfurter.dev/v2/rates?base=USD&quotes=CNY,HKD,MOP,TWD,JPY,KRW,THB,SGD,MYR,VND,EUR,GBP,AUD,CAD,CHF`**（实测 HTTP 200）：一次性返回全部 15 个目标报价（含 `CNY: 6.684`、`MOP: 8.0734`、`TWD: 33.083`、`VND: 26047`，每条均带 `date: "2026-12-15"`）。

### 2.3 对 `travel-master` 确定性 Python 汇率脚本的推荐架构

1. **三级降级链（免 Key 零门槛）**：
   * **Primary**：`https://api.frankfurter.dev/v2/rates?base={BASE}&quotes={QUOTES}`（央行参考价、MIT 开源、16/16 全覆盖；也可按需用 `providers=CFETS` 锚定中国外汇交易中心中间价，但注意 `CFETS` 覆盖 26 币种、不含 `TWD`/`VND`，因此默认使用 v2 聚合端点最稳妥）。
   * **Fallback 1**：`https://open.er-api.com/v6/latest/{BASE}`（16/16 全覆盖、自带 `time_last_update_utc` 与 `time_next_update_unix`；调用命中时必须在 `Source Entry` 与输出报告页脚写入官方要求的署名文本 `Rates By Exchange Rate API (https://www.exchangerate-api.com)`）。
   * **Fallback 2**（仅限海外/代理可达环境）：`fawazahmed0/exchange-api`（`cdn.jsdelivr.net` → `latest.currency-api.pages.dev`）。
2. **缓存与可审计 `Source Entry` 规范**：
   * 脚本应按 `(provider, base, YYYY-MM-DD)` 在本地缓存当日响应（对 `open.er-api.com` 严格遵循 `time_next_update_unix` 之前不重复请求），避免并发触发限流或跨境 TLS 抖动。
   * 写入 **Trip Bundle** 的 `Source Entry` 须同时记录 `rate_date`（数据源发布日期/UTC 时间）与 `retrieved_at`（脚本拉取 ISO-8601 时间），并强制附注：**“此处为官方/公开中间参考汇率，用于多方案比价换算；实际消费受发卡行货币转换费、现钞/现汇点差及消费当日清算汇率影响。”**

**Domain B 一手来源**：
* [Frankfurter Official Docs](https://frankfurter.dev/) / [GitHub `lineofflight/frankfurter`](https://github.com/lineofflight/frankfurter) / [OpenAPI v2](https://api.frankfurter.dev/v2/openapi.json)
* [ExchangeRate-API Open Access Docs](https://www.exchangerate-api.com/docs/free)
* [GitHub `fawazahmed0/exchange-api`](https://github.com/fawazahmed0/exchange-api)
* [Open Exchange Rates Free Plan](https://openexchangerates.org/signup/free) / [CurrencyFreaks](https://currencyfreaks.com/) / [Fixer.io](https://fixer.io/product)

---

## 三、权威跨境签证/入境与自驾法规参考源（Domain C）

### 3.1 商业合规数据库 vs 开源静态表的真实边界

| 数据源 | 性质与定价模式 | 能否用于 `travel-master` 自动调用？ | 一手核验结论与风险 |
|---|---|---|---|
| **IATA Timatic / Travel Centre** | 航空业事实执法标准（值机柜台核验依据）。[IATA Timatic](https://www.iata.org/en/services/compliance/timatic/) API 为**纯 B2B 企业定制签约收费**；公开网页 [iatatravelcentre.com](https://www.iatatravelcentre.com/) 为人工交互表单，无免费 API | **否**（付费墙 + 严禁自动化绕过） | 仅可在免责说明中提示用户“最终登机查验以承运航司实时 Timatic 系统为准” |
| **Sherpa Requirements API** | [joinsherpa.com](https://www.joinsherpa.com/) 提供签证/入境要求 API 与电子签集成，**商业定制报价**，需联系销售获取生产密钥 | **否**（商业 B2B，无永久免费公开层） | 无法满足“零强制付费”约束 |
| **ICTS TravelDoc API** | [traveldoc.aero](https://www.traveldoc.aero/)（ICTS Europe Systems），面向航司/OTA 的 **B2B 商业 API**，无免费开放层 | **否**（商业 B2B） | 同上 |
| **`ilyankou/passport-index-dataset`** | GitHub MIT 开源静态 CSV/JSON，抓取自 [passportindex.org](https://www.passportindex.org/) | **禁止作为权威决策源！** | 明确声明 `"as is" without warranty`；政策更新滞后；**无法表达关键合规条件**（如美国 10 年签强制 EVUS、经港/澳过境 7 天规则、赴台大通证+G 签注+入台证分离、新加坡/日本电子入境卡、免签停留累计上限等） |

> **核心架构判定**：截至 2026-12-15，**不存在符合零付费条件的权威实时跨境签证 API**。AI Agent 或确定性脚本**绝不可**对外宣称给出“最终合规放行结论”，而必须采用**“静态权威官网索引库 + 官方页面只读核验（如可达）+ 强制行前复核声明”**两层架构。

### 3.2 权威政府官方一手索引库（推荐内置于 `travel-master` 参考目录）

#### 1. 中国官方出入境与领事权威源

| 机构与网址 | 覆盖核心信息 | 结构化定位与使用边界 |
|---|---|---|
| **中国领事服务网（外交部领事司）**<br>[`https://cs.mfa.gov.cn/`](https://cs.mfa.gov.cn/) | 《中外互免签证协定一览表》（Word/PDF 定期更新）、持普通护照中国公民入境便利待遇、海外安全风险与领事提醒 | **权威双边协定索引**；因官方栏目调整与附件格式变化，建议作权威链接引用与人工/定期审校，避免脆弱 HTML 硬解析 |
| **国家移民管理局（NIA）**<br>[`https://www.nia.gov.cn/`](https://www.nia.gov.cn/) | 内地居民《往来港澳通行证》与签注、《大陆居民往来台湾通行证》办理；外国人 24 小时及 **240 小时（10 天）过境免签**（涵盖 54 国、24 省 60 个口岸）等政策公告 | **中国出入境证件与口岸过境政策最高权威源** |
| **公安部 / 中国政府网**<br>[`https://www.mps.gov.cn/`](https://www.mps.gov.cn/) / [`https://www.gov.cn/`](https://www.gov.cn/) | 中国内地与外国**机动车驾驶证互认换领协定**官方发布（已生效：法国、阿联酋、比利时、塞尔维亚） | 用于校验境外自驾“双边政府互认”名单 |

#### 2. 高频境外/跨境目的地官方入境与电子申报门户

| 目的地（Travel Region: `Overseas`） | 官方权威入口 URL | 持中国内地证件/护照核心核验要点（需行前复核） |
|---|---|---|
| **中国香港**（Border Crossing） | 香港入境事务处 [`https://www.immd.gov.hk/`](https://www.immd.gov.hk/) | 内地居民直接赴港须持**《往来港澳通行证》（EEP）+ 有效签注**；持中国护照经香港**过境**往返第三国/地区且持有效联程机票者，每次入境可免签注停留最多 **7 天** |
| **中国澳门**（Border Crossing） | 澳门特别行政区政府入口/治安警察局 [`https://www.gov.mo/`](https://www.gov.mo/) / [`https://www.fsm.gov.mo/`](https://www.fsm.gov.mo/) | 直接赴澳须持《往来港澳通行证》+ 有效签注；持护照或大通证+有效入台证经澳过境一般适用 **7 天**过境逗留规则（须严守不得逾期或违规滞留规定） |
| **中国台湾**（Border Crossing） | 台湾内政部移民署 [`https://www.immigration.gov.tw/`](https://www.immigration.gov.tw/) | 区分“身处大陆境内”（大通证 + 对应签注 + 入台证）与“旅居海外/港澳第三类人士”（移民署境外人士线上申办系统）；须严格区分两岸双向审批要求 |
| **日本** | 外务省 MOFA [`https://www.mofa.go.jp/j_info/visit/visa/`](https://www.mofa.go.jp/j_info/visit/visa/)<br>数字厅 **Visit Japan Web** [`https://services.digital.go.jp/visit-japan-web/`](https://services.digital.go.jp/visit-japan-web/) | 中国普通护照须提前通过使领馆/指定代办机构办理签证；**Visit Japan Web 仅用于入境审查与海关申报二维码（非签证）** |
| **申根区 / 欧盟** | 欧盟委员会申根签证门户 [`https://home-affairs.ec.europa.eu/policies/schengen-borders-and-visa_en`](https://home-affairs.ec.europa.eu/policies/schengen-borders-and-visa_en)<br>官方 90/180 天计算器 [`https://home-affairs.ec.europa.eu/policies/schengen-borders-and-visa/border-crossing/short-stay-visa-calculator_en`](https://home-affairs.ec.europa.eu/policies/schengen-borders-and-visa/border-crossing/short-stay-visa-calculator_en)<br>EES & ETIAS 官网 [`https://travel-europe.europa.eu/`](https://travel-europe.europa.eu/) | 中国普通护照仍须提前办理申根签证（ETIAS 仅面向免签国籍）；非欧盟旅客短期入境须按 **EES** 规则接受生物识别采集并遵守 90/180 天规则 |
| **美国** | 美国国务院签证门户 [`https://travel.state.gov/content/travel/en/us-visas.html`](https://travel.state.gov/content/travel/en/us-visas.html)<br>CBP **EVUS** [`https://www.evus.gov/`](https://www.evus.gov/) / ESTA [`https://esta.cbp.dhs.gov/`](https://esta.cbp.dhs.gov/) | 中国普通护照须办理 B1/B2 等签证（ESTA 仅限免签国）；**持 10 年期 B1/B2 签证的中国公民行前必须在 EVUS 完成登记**（有效期通常 2 年或随护照/签证失效） |
| **英国** | GOV.UK 签证自测 [`https://www.gov.uk/check-uk-visa`](https://www.gov.uk/check-uk-visa)<br>UK **ETA** 指南 [`https://www.gov.uk/guidance/apply-for-an-electronic-travel-authorisation-eta`](https://www.gov.uk/guidance/apply-for-an-electronic-travel-authorisation-eta) | UK ETA 适用于免签国籍短期访客；中国普通护照持有人仍须提前申请英国标准访客签证 |
| **新加坡** | 新加坡移民与关卡局 ICA [`https://www.ica.gov.sg/`](https://www.ica.gov.sg/) | 中新互免签证（2024-02-09 生效，普通护照单次最长 30 天）；**所有访客入境前均须在线提交 SG Arrival Card** |
| **泰国** | 泰国外交部 / 电子签 [`https://www.mfa.go.th/`](https://www.mfa.go.th/) / [`https://www.thaievisa.go.th/`](https://www.thaievisa.go.th/) | 中泰永久互免签证（2024-03-01 生效，普通护照单次最长 30 天，受累计停留限制）；须遵守行前数字入境登记规定 |
| **澳大利亚** | 澳大利亚内政部 [`https://immi.homeaffairs.gov.au/`](https://immi.homeaffairs.gov.au/) | 中国公民旅游探亲须通过 ImmiAccount 在线申请访客签证（Visitor visa subclass 600） |

### 3.3 境外自驾与国际驾照（IDP）核心法规事实与红线

在 `travel-master` 对比 `self_drive` 与 `rail`/`transit` **Transport Option** 时，境外自驾合法性是极易被大模型产生致命幻觉的高风险区域。经核验联合国条约库（[UN Treaty Collection](https://treaties.un.org/)）、日本警察厅/JAF、韩国道路交通公团及中国公安部官方发布：

1. **国际驾照（IDP）条约底层事实**：
   * 合法的国际驾照（International Driving Permit, IDP）分别依据 **《1949 年日内瓦道路交通公约》** 与 **《1968 年维也纳道路交通公约》**，由缔约国/地区政府或授权汽车协会签发。
   * **中国内地（中华人民共和国中央政府）既未加入 1949 公约，也未加入 1968 公约**。因此，**持中国内地驾驶证无法申领任何具有国际公约效力的合法 IDP**；电商平台或租车中介销售的“国际驾照翻译认证件 / IAA / IDL”仅属商业翻译件，**绝不等同于法律意义上的 IDP**。
   * **中国香港/中国澳门特区的法域差异（极易混淆！）**：中国政府在恢复行使主权时已向联合国通报将《1949 年日内瓦道路交通公约》继续适用于**香港特别行政区**（及澳门特区）。因此，**香港正式驾驶执照持有人可向香港运输署申领合法的 1949 公约 IDP**（持原件 + 1949 IDP + 护照可在日本合法短期自驾长达 1 年）。
2. **中国内地驾驶证境外自驾三类法域分类**：
   * **红线禁用区（`travel-master` 必须阻断/禁止生成内地驾照自驾方案）**：
     * **日本**：日本仅承认 **1949 年日内瓦公约 IDP**（连 1968 维也纳公约 IDP 亦不承认！）及极少数特定国家/地区的 JAF 官方译本。**中国内地驾驶证及任何第三方翻译件/所谓“国际驾照认证件”在日本均完全违法且无法取车**（来源：[JAF Driving in Japan](https://english.jaf.or.jp/)、日本警察厅 NPA）。
     * **韩国**：韩国道路交通公团（KoROAD，[`https://www.safedriving.or.kr/`](https://www.safedriving.or.kr/)）仅承认 1949/1968 公约缔约方 IDP 及互认国换证；中国内地既非缔约方亦非互认国，**不可在韩国租车自驾，亦不可免试换领韩国驾照**。
   * **政府双边互认协定区（公安部官方已生效 4 国）**：
     * **法国**（2021-08-17 生效，短期 ≤1 年凭中国驾照 + 官方认可翻译件直接互认驾车；>1 年可免试换证）、**阿联酋**（2015 年底签署实施）、**比利时**、**塞尔维亚**（2022-03-13 生效，短期 ≤1 年互认）。来源：[公安部 `mps.gov.cn`](https://www.mps.gov.cn/)。
   * **目的地单边短期认可区（须核验州/省法与租车行条款）**：
     * 如澳大利亚（通常要求 NAATI 认证翻译件）、新西兰（NZTA 认可翻译件）、德国（限 6 个月，须德文宣誓翻译或使领馆/ADAC 认证）、英国、美国（按各州 DMV 规定差异极大，如加州认可外国有效驾照而部分州要求 IDP）、加拿大各省等。即便当地法律允许，**仍须同时核验具体租车公司门店对证件/翻译件格式及主驾驶人信用卡的取车要求**。

### 3.4 确定性索引 vs 强制行前复核边界设计

| 信息类型 | 确定性脚本 / 静态索引可做之事 | 严禁自动做之事（必须人工/官网复核） |
|---|---|---|
| **官方入口与制度框架** | 按 `(护照/证件类型, 目的地, 行程类型)` 映射权威官网 URL、电子入境申报入口（EVUS / Visit Japan Web / SG Arrival Card / EES）、驾照法域红线（如日韩阻断内地驾照自驾） | 不得基于开源静态表（如 `passport-index-dataset`）直接断言“免签可直接裸飞” |
| **具体签证/过境放行与最新政策变动** | 写入带官方 URL 与 `retrieved_at` 的 `Source Entry`，并在 **Trip Bundle** 中自动注入 `border_crossing_verify_required` 风险项 | **所有签证免签时长、过境免签口岸清单、护照剩余有效期（常见 6 个月）、空白页数、返程机票/资金证明要求、入境申报表变更，均须显式标注“需在购买不可退票前及出发前 72 小时向目的地使领馆/移民局官网及承运航司复核”** |

---

## 四、面向 `travel-master` 落地的整合契约建议

为与仓库现有 [GLOSSARY.md](../../GLOSSARY.md) 和 [references/mcp-data-contracts.md](../../references/mcp-data-contracts.md) 无缝衔接，建议在后续实现阶段落地三项轻量约定：

1. **境外铁路/公交 `Ticket` 票价可信度字段**：
   * 扩展 `fare_status` 枚举：`official_api`（如香港 MTR CSV、台湾 TDX、Google Routes 返回的完整 `transitFare`）、`user_supplied`（用户提供的官网截图/订单快照）、`unverified_check_official`（仅获取到开放时刻表，动态票价未核实，此时 `price_cny` 留空或置为 `null`，严禁填 `0` 或编造价格，并给出官方购票 URL）。
2. **多币种换算 `fx_snapshot` 与 `Source Entry`**：
   * 新增确定性脚本（如 `scripts/fx_rates.py`），按 `Frankfurter v2 → open.er-api.com → (海外可选) fawazahmed0` 降级链拉取当日汇率并落盘缓存；**Trip Bundle** 中任何跨币种换算均引用同一个带 `rate_date`、`retrieved_at`、`provider`（若命中 `open.er-api.com` 则附带法定署名）的 `Source Entry`。
3. **跨境 `Border Crossing` 强制风险守卫与自驾拦截**：
   * 只要行程触发 **Border Crossing**，验证器即强制要求存在对应权威官方 URL 的 `Source Entry` 与 `verify_before_travel` 声明；当 `Travel Region == Overseas` 且目的地为日本/韩国且用户持中国内地驾驶证时，直接阻断/标红 `self_drive` **Transport Option**，防止生成违法行程。
