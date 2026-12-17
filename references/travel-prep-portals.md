# Official Entry Portals & Practical Essentials Index (15 High-Frequency Jurisdictions)

> **Metadata**: `last_verified_date: 2026-12-17`
> **Load Condition**: Read this file **only** when assembling `travel_prep` (`entry_advisories[]` and `practical_essentials`) for a **Trip Bundle** involving `Overseas` or a non-`none` **Border Crossing**.

> **Zero-Fabrication Redline (严禁断言免签)**:
> - **严禁**凭记忆、经验或第三方攻略直接断言“免签可直接入境”“免签直入”或保证边检放行；
> - 每条 `verification_status: "official_source_checked"` 的 **Entry Advisory** 必须关联 `provider_id: "official_portal"` 的时间戳 **Source Entry** 与官方政府/使领馆/移民局/承运航司域名 URL；
> - 全部 **Entry Advisory** 均必须设置 `recheck_before_departure: true`，且 `travel_prep.disclaimer` 必须同时要求行前通过**目的地官方使领馆/出入境门户**与**承运航司（Timatic 口径）**双重复核最新政策与电子申报要求。

---

## China Official Outbound & Consular Anchors (CN)

- **中国领事服务网（外交部）**：<https://cs.mfa.gov.cn/> — 领事提醒、各国/地区入境须知、免签/互免协定最新公告与长尾法域兜底入口。
- **国家移民管理局（NIA）**：<https://www.nia.gov.cn/> — 中国公民出入境证件办理（护照、往来港澳通行证及签注、往来台湾通行证及签注）与口岸通关政策。
- **中华人民共和国公安部**：<https://www.mps.gov.cn/> — 出入境管理法规与双边互认官方通告锚点。

---

## 15 High-Frequency Jurisdiction & Region Groups

Each group lists:
- **Official Entry / E-Declaration Portals** (for `entry_advisories[].official_portal_url` and `official_portal` **Source Entries**);
- **Scope & Policy Focus** (what to verify by `passport_basis`, never assumed without checking);
- **Stable `practical_essentials` Baseline** (safe to cite via `Bundled reference` / `provider_id: "bundled_reference"` for the 4 required keys: `payments`, `connectivity`, `power_and_plugs`, `emergency_and_local_rules`).

### 1. `HK` — 中国香港 (Hong Kong SAR)
- **Official Portals**: 入境事务处 (ImmD) <https://www.immd.gov.hk/> · 国家移民管理局 <https://www.nia.gov.cn/>
- **Scope & Verification Focus**: `scope: "hmt_crossing"`（港澳台须按法域拆分为独立条目，禁止与 `MO`/`TW` 合并）。内地居民赴港核验《往来港澳通行证》及有效赴港签注（个人游/团队游/多次签）；经港过境第三国/地区核验护照 + 联程机票 7 天过境安排与口岸最新公告。
- **Practical Essentials (`Bundled reference`)**:
  - `payments`: 港币（HKD）；八达通（实体/手机卡）、支付宝/微信（含港版）与 Visa/Mastercard 覆盖广，小店与的士建议备少量现金。
  - `connectivity`: 内地漫游日包、香港本地 5G eSIM/实体卡或大湾区流量包。
  - `power_and_plugs`: 220V / 50Hz，英标三孔方脚插头（Type G），需带转换插头。
  - `emergency_and_local_rules`: 紧急求助 `999`；公共室内与交通工具严格禁烟，地铁车厢禁止饮食，扶梯靠右站立。

### 2. `MO` — 中国澳门 (Macao SAR)
- **Official Portals**: 澳门特区政府入口网站 <https://www.gov.mo/> · 治安警察局出入境事务厅 <https://www.fsm.gov.mo/> · 国家移民管理局 <https://www.nia.gov.cn/>
- **Scope & Verification Focus**: `scope: "hmt_crossing"`（须独立条目，禁止与 `HK` 合并）。内地居民核验《往来港澳通行证》及有效赴澳签注；经澳往返第三国核验过境停留期限；港珠澳大桥/横琴/拱北/青茂等口岸通关时段与随身免税额以官方公告为准。
- **Practical Essentials (`Bundled reference`)**:
  - `payments`: 澳门元（MOP），港币常按 1:1 流通但可能找零澳门元；支付宝、微信、MPay 及银联/Visa 普及，巴士建议备零钱或澳门通。
  - `connectivity`: 内地大湾区漫游包、澳门本地流量卡或 eSIM。
  - `power_and_plugs`: 220V / 50Hz，英标三孔方脚插头（Type G），需带转换插头。
  - `emergency_and_local_rules`: 紧急求助 `999`；过马路严格走斑马线，禁烟区域罚款较严，娱乐场有年龄与着装规定。

### 3. `TW` — 中国台湾 (Taiwan)
- **Official Portals**: 内政部移民署 <https://www.immigration.gov.tw/> · 国家移民管理局 <https://www.nia.gov.cn/>
- **Scope & Verification Focus**: `scope: "hmt_crossing"`（独立条目）。按旅客实际身份与出发地核验大陆居民往来台湾通行证（大通证）+ 有效签注 + 入台证（或旅居海外第三类大陆居民入台证、港澳/外国护照对应入境/网签要求）；切勿将内地出发与第三地出发口径混为一谈。
- **Practical Essentials (`Bundled reference`)**:
  - `payments`: 新台币（TWD）；悠游卡/一卡通覆盖捷运、公交与便利店，夜市及传统餐饮以现金为主，商场支持 Visa/Mastercard。
  - `connectivity`: 机场运营商预付 SIM/eSIM 或国际漫游流量包。
  - `power_and_plugs`: 110V / 60Hz，美标两扁脚/三孔插头（Type A/B），多数双扁插头可直插但需确认电器支持 100–240V 宽电压。
  - `emergency_and_local_rules`: 报警 `110`、火警/急救 `119`；捷运站内黄线以内严禁饮食（含嚼口香糖、喝水），注意台风与地震应急指引。

### 4. `JP` — 日本 (Japan)
- **Official Portals**: 日本外务省签证信息 <https://www.mofa.go.jp/j_info/visit/visa/> · Visit Japan Web（入境审查与海关电子申报）<https://services.digital.go.jp/visit-japan-web/>
- **Scope & Verification Focus**: `scope: "destination"`（或 `transit`）。核验对应护照的短期停留签证/电子签（eVISA）或免签资格，以及行前填报 Visit Japan Web 获取入境/海关二维码；注意肉制品、生鲜果蔬入境检疫红线。
- **Practical Essentials (`Bundled reference`)**:
  - `payments`: 日元（JPY）；Suica/PASMO/ICOCA（支持 Apple Pay 绑卡充值）覆盖都市交通与便利店，部分拉面店/神社/地方公交仅收现金，建议随身备日元现金 + Visa/Mastercard/JCB。
  - `connectivity`: 日本本地 eSIM/流量卡、随身 Wi-Fi 或国际漫游。
  - `power_and_plugs`: 100V（东日本 50Hz / 西日本 60Hz），两扁脚插头（Type A），三孔插头需二转三转换器并确认宽电压。
  - `emergency_and_local_rules`: 报警 `110`、急救/火警 `119`；垃圾分类严格、街头垃圾桶较少，电车内请静音勿通话，无强制小费文化。

### 5. `KR` — 韩国 (South Korea)
- **Official Portals**: 韩国签证门户 <https://www.visa.go.kr/> · K-ETA 电子旅行许可 <https://www.k-eta.go.kr/>
- **Scope & Verification Focus**: `scope: "destination"`（或 `transit`）。区分济州岛专项入境政策与韩国本土（首尔/釜山等）签证/团体签/K-ETA 要求，核验过境免签适用航线与停留上限，严禁把济州政策套用到本土城市。
- **Practical Essentials (`Bundled reference`)**:
  - `payments`: 韩元（KRW）；Visa/Mastercard 刷卡极普及，建议配 T-money 交通卡或 WOWPASS 预付卡，少量现金用于传统市场与交通卡充值。
  - `connectivity`: 韩国本地 5G eSIM/SIM 卡或国际漫游；地图导航推荐配合 KakaoMap/Naver Map（注意韩国 `KR` 驾车/步行禁用 Google 路由）。
  - `power_and_plugs`: 220V / 60Hz，德标/欧标双圆脚插头（Type C/F），需带圆脚转换插头。
  - `emergency_and_local_rules`: 报警 `112`、急救/火警 `119`、旅游咨询 `1330`（支持中文）；餐厅一般不收小费，公共场所禁烟严格。

### 6. `SG` — 新加坡 (Singapore)
- **Official Portals**: 新加坡移民与关卡局 (ICA) <https://www.ica.gov.sg/>
- **Scope & Verification Focus**: `scope: "destination"`（或 `transit`）。按 `passport_basis` 核验签证/互免停留天数、护照 6 个月以上有效期、返程机票及**入境前 3 天内强制提交 SG Arrival Card (SGAC)** 电子入境卡要求（官方免费，勿通过付费中介）。
- **Practical Essentials (`Bundled reference`)**:
  - `payments`: 新加坡元（SGD）；地铁与巴士支持 SimplyGo（直接拍非接 Visa/Mastercard），Alipay+/微信及刷卡普及，小贩中心建议备少量现金。
  - `connectivity`: 新加坡本地 eSIM/预付卡或国际漫游。
  - `power_and_plugs`: 230V / 50Hz，英标三孔方脚插头（Type G），需带转换插头。
  - `emergency_and_local_rules`: 报警 `999`、急救/火警 `995`；严禁携带电子烟及口香糖入境，公共区域禁烟、禁乱扔垃圾，地铁内禁止饮食。

### 7. `TH` — 泰国 (Thailand)
- **Official Portals**: 泰国外交部 <https://www.mfa.go.th/> · 泰国官方电子签 <https://www.thaievisa.go.th/> · 泰国电子入境卡 (TDAC) <https://tdac.immigration.go.th/>
- **Scope & Verification Focus**: `scope: "destination"`。按 `passport_basis` 核验停留天数、行前官方电子入境卡（TDAC）申报窗口、抽查现金标准、往返机票及酒店订单要求。
- **Practical Essentials (`Bundled reference`)**:
  - `payments`: 泰铢（THB）；夜市、街边小吃、突突车与部分轮渡以现金为主，商场及便利店支持支付宝/微信/Visa/Mastercard（部分有最低消费门槛）。
  - `connectivity`: 泰国本地旅游 SIM/eSIM（AIS/TrueMove）或国际漫游。
  - `power_and_plugs`: 220V / 50Hz，兼容扁脚与圆脚插座（Type A/B/C/O），两扁脚通常可直插，三孔建议备转换头。
  - `emergency_and_local_rules`: 报警 `191`、旅游警察 `1155`（含中文服务）、急救 `1669`；参观寺庙需遮盖肩膝，尊重当地王室与宗教礼仪，电子烟入境违法。

### 8. `MY` — 马来西亚 (Malaysia)
- **Official Portals**: 马来西亚移民局 <https://www.imi.gov.my/> · Malaysia Digital Arrival Card (MDAC) <https://imigresen-online.imi.gov.my/mdac/main>
- **Scope & Verification Focus**: `scope: "destination"`（或 `transit`）。按 `passport_basis` 核验入境停留期限与行前 **MDAC 电子入境卡**（通常须于抵境前 3 天内在线提交）及东马（沙巴/砂拉越）跨区国内抵达的独立出入境盖章要求。
- **Practical Essentials (`Bundled reference`)**:
  - `payments`: 马来西亚林吉特（MYR）；Touch 'n Go eWallet、支付宝/微信及非接 Visa/Mastercard 覆盖高，夜市与离岛建议备现金。
  - `connectivity`: 马来西亚本地 eSIM/SIM 卡或东南亚区域流量包。
  - `power_and_plugs`: 240V / 50Hz，英标三孔方脚插头（Type G），需带转换插头。
  - `emergency_and_local_rules`: 紧急求助 `999`；尊重清真与多元宗教习俗，打车建议使用 Grab 等明码标价平台。

### 9. `SCHENGEN` — 申根区多国核心 (`FR` 法国 / `IT` 意大利 / `DE` 德国 / `ES` 西班牙 / `CH` 瑞士)
- **Official Portals**:
  - 欧盟申根边境与签证总览：<https://home-affairs.ec.europa.eu/policies/schengen-borders-and-visa_en>
  - 欧盟官方 90/180 天停留计算器：<https://home-affairs.ec.europa.eu/policies/schengen-borders-and-visa/border-crossing/short-stay-visa-calculator_en>
  - 欧盟出入境系统 EES / 旅行授权 ETIAS 官方门户：<https://travel-europe.europa.eu/>
  - 各国官方签证/移民门户：`FR` <https://france-visas.gouv.fr/> · `IT` <https://vistoperitalia.esteri.it/> · `DE` <https://www.auswaertiges-amt.de/> · `ES` <https://www.exteriores.gob.es/> · `CH` <https://www.sem.admin.ch/>
- **Scope & Verification Focus**: 当行程涉及 `>= 2` 个申根目的地时，可使用单条 `scope: "schengen_area"` 合并覆盖 `jurisdictions: ["FR", "CH", ...]`（须全部为申根法域）；向**主要停留国**（停留天数最多，天数相同则向首入申根国）递交申根签证申请；核验 90/180 天上限、涵盖医疗遣返 `>= 30,000 EUR` 的旅行保险、以及 EES 生物识别录入或免签护照的 ETIAS 生效状态。注意 `CH`（瑞士）属申根区但**非欧盟关税同盟**，退税需在瑞士出境或进入欧盟边境海关单独盖章。
- **Practical Essentials (`Bundled reference`)**:
  - `payments`: `FR`/`IT`/`DE`/`ES` 使用欧元（EUR），`CH` 使用瑞士法郎（CHF）；芯片非接 Visa/Mastercard 覆盖极高（建议带芯片+PIN 卡用于自助购票机/油站），备少量现金用于小额消费、公共洗手间或市集。
  - `connectivity`: 欧洲多国 eSIM/流量卡；**重点核对是否包含非欧盟的瑞士 `CH`**，避免跨瑞法/瑞意边境产生高额漫游费。
  - `power_and_plugs`: 230V / 50Hz；`FR`/`DE`/`ES` 通用欧标双圆脚（Type C/E/F），`IT` 含三圆脚（Type C/F/L），`CH` 需注意瑞士专用三圆脚（Type J，双圆细脚 Type C 通常可插）。
  - `emergency_and_local_rules`: 泛欧统一紧急电话 `112`；热门景区与火车站重点防范扒窃，多数城市酒店收取到店城市税（City Tax），周日部分德/瑞/法商超歇业。

### 10. `GB` — 英国 (United Kingdom)
- **Official Portals**: 英国政府签证资格核查 <https://www.gov.uk/check-uk-visa> · UK ETA 电子旅行授权官方指南 <https://www.gov.uk/guidance/apply-for-an-electronic-travel-authorisation-eta>
- **Scope & Verification Focus**: `scope: "destination"`（或 `transit`）。英国**不属于申根区**，需独立核验英国访问签证（Standard Visitor Visa）或免签护照的 **UK ETA**；经伦敦等机场第三国转机（尤其自助中转或跨机场转机）须专门核验 Direct Airside Transit Visa (DATV) / Visitor in Transit 规则。
- **Practical Essentials (`Bundled reference`)**:
  - `payments`: 英镑（GBP）；非接刷卡（Contactless Visa/Mastercard/Apple Pay）近乎全场景通用，伦敦地铁/公交直接拍卡封顶计费（或使用 Oyster 卡），几乎无需大量现金。
  - `connectivity`: 英国本地 eSIM/预付卡或覆盖英国的欧洲漫游卡（部分欧盟卡不含英国，下单前核实）。
  - `power_and_plugs`: 230V / 50Hz，英标三孔方脚插头（Type G），需带转换插头。
  - `emergency_and_local_rules`: 紧急求助 `999`、非紧急医疗咨询 `111`；车辆靠左行驶，过马路留意地面 `LOOK RIGHT / LOOK LEFT` 提示；餐厅账单常含 12.5% 可选服务费。

### 11. `US` — 美国 (United States)
- **Official Portals**: 美国国务院签证门户 <https://travel.state.gov/content/travel/en/us-visas.html> · EVUS 电子签证更新系统 <https://www.evus.gov/> · ESTA 电子旅行授权 <https://esta.cbp.dhs.gov/>
- **Scope & Verification Focus**: `scope: "destination"`（或 `transit`）。持中国大陆 10 年 B1/B2 签证者**出发前必须核验 EVUS 登记有效**；持免签国（VWP）护照者须提前申请 **ESTA**；美国机场**无国际免检中转区**，所有经美转机旅客（含联程）均须办理入境清关与行李重托，需留足充裕转机时间与合规签证/授权。
- **Practical Essentials (`Bundled reference`)**:
  - `payments`: 美元（USD）；Visa/Mastercard/Amex 信用卡全场景普及（租车与酒店押金强烈建议使用实体芯片信用卡），餐厅堂食通常需支付 15%–20% 小费，商品标价多不含州销售税。
  - `connectivity`: 美国本地 eSIM/预付卡（T-Mobile/AT&T 网络）或国际漫游包。
  - `power_and_plugs`: 120V / 60Hz，美标两扁脚/三孔插头（Type A/B），需确认电器支持 100–240V 宽电压。
  - `emergency_and_local_rules`: 紧急求助 `911`；医疗费用极高，强烈建议购买高额境外医疗旅行险；跨州消费税与饮酒/停车法规存在差异。

### 12. `CA` — 加拿大 (Canada)
- **Official Portals**: 加拿大移民、难民及公民部 (IRCC) <https://www.canada.ca/en/immigration-refugees-citizenship/services/visit-canada.html>
- **Scope & Verification Focus**: `scope: "destination"`（或 `transit`）。按 `passport_basis` 核验访问签证（Visitor Visa）或电子旅行证（eTA），以及经加过境签证（Transit Visa）与官方 ArriveCAN 可选快捷申报规则。
- **Practical Essentials (`Bundled reference`)**:
  - `payments`: 加拿大元（CAD）；非接 Visa/Mastercard 普及，堂食小费约 15%–18%，商品标价一般不含联邦与省消费税（GST/HST/PST）。
  - `connectivity`: 北美多国 eSIM/加拿大本地预付卡或漫游包。
  - `power_and_plugs`: 120V / 60Hz，美标两扁脚/三孔插头（Type A/B），确认宽电压兼容。
  - `emergency_and_local_rules`: 紧急求助 `911`；冬季与落基山国家公园行程须关注极端天气、雪胎规定与野生动物安全距离。

### 13. `AU` — 澳大利亚 (Australia)
- **Official Portals**: 澳大利亚内政部移民与公民事务 <https://immi.homeaffairs.gov.au/>
- **Scope & Verification Focus**: `scope: "destination"`（或 `transit`）。按 `passport_basis` 核验电子访客签（如 Subclass 600 / ETA / eVisitor）及过境签（Subclass 771）规则；澳大利亚生物安全检疫极严，所有食品、动植物制品、中药材与带泥户外装备须如实申报。
- **Practical Essentials (`Bundled reference`)**:
  - `payments`: 澳元（AUD）；非接刷卡高度普及（悉尼/墨尔本等地交通支持非接卡或 Opal/Myki 交通卡），部分商户刷卡收取约 1%–1.5% 附加费，无需强制小费。
  - `connectivity`: 澳洲本地 eSIM/预付卡（Telstra 郊区与国家公园覆盖最佳，Optus/Vodafone 市区性价比高）。
  - `power_and_plugs`: 230V / 50Hz，澳标八字三扁脚插头（Type I），与中国大陆三孔插头形状一致，两扁脚设备需转换插头。
  - `emergency_and_local_rules`: 紧急求助 `000`；紫外线强烈需防晒，海滩游泳须在红黄旗帜之间；严守入境检疫申报规定避免高额罚款。

### 14. `NZ` — 新西兰 (New Zealand)
- **Official Portals**: 新西兰移民局 (INZ) <https://www.immigration.govt.nz/> · 新西兰电子旅客申报 (NZTD) <https://www.travellerdeclaration.govt.nz/>
- **Scope & Verification Focus**: `scope: "destination"`（或 `transit`）。按 `passport_basis` 核验访问签证（Visitor Visa）或免签护照的 NZeTA（含 IVL 游客保护税），以及行前填写 **NZTD（New Zealand Traveller Declaration）**；同样执行极严格的生物安全检疫。
- **Practical Essentials (`Bundled reference`)**:
  - `payments`: 新西兰元（NZD）；Visa/Mastercard 普及，部分商户收非接刷卡附加费，无强制小费文化。
  - `connectivity`: 新西兰本地 eSIM/预付卡（Spark/One NZ），南岛偏远山谷与峡湾部分路段无信号，需提前下载离线地图。
  - `power_and_plugs`: 230V / 50Hz，澳标八字三扁脚插头（Type I），两扁脚设备需带转换插头。
  - `emergency_and_local_rules`: 紧急求助 `111`；户外与徒步天气变化极快（四季一日体验），严格申报所有食品与户外鞋具泥土。

### 15. `AE` — 阿联酋 (United Arab Emirates — 高频目的地与欧非中转枢纽)
- **Official Portals**: 阿联酋政府官方签证与入境门户 <https://u.ae/en/information-and-services/visa-and-emirates-id> · 中国领事服务网 <https://cs.mfa.gov.cn/>
- **Scope & Verification Focus**: `scope: "destination"` 或 `transit`（经迪拜 DXB / 阿布扎比 AUH 中转欧洲/非洲时常见）。按 `passport_basis` 核验免签/落地签停留天数、护照 6 个月有效期要求以及中转出境入住酒店政策。
- **Practical Essentials (`Bundled reference`)**:
  - `payments`: 阿联酋迪拉姆（AED）；Visa/Mastercard、Apple Pay 在迪拜/阿布扎比几乎全覆盖，迪拜地铁与公交使用 Nol 卡。
  - `connectivity`: 机场免费游客 SIM 体验卡、本地 eSIM 或中东漫游包；部分网络语音通话应用（VoIP）受本地监管限制。
  - `power_and_plugs`: 230V / 50Hz，英标三孔方脚插头（Type G），需带转换插头。
  - `emergency_and_local_rules`: 报警 `999`、急救 `998`；尊重伊斯兰文化与公共场所着装礼仪，斋月期间留意公共餐饮规定，部分处方药需携带英文处方并提前核对禁限药清单。

---

## Long-Tail Unlisted Jurisdictions Fallback Rule

When a trip touches a jurisdiction **not** listed in the 15 high-frequency groups above (for example `IS`, `NO`, `PT`, `ZA`, `TR`, `VN`, `ID`, `MV`):

1. **Read-Only Official Domain Verification First**:
   - Check the country page on 中国领事服务网 (<https://cs.mfa.gov.cn/>) AND the destination's official government, embassy, or immigration portal domain (`.gov`, `.gov.*`, `.go.*`, `.gouv.*`, `.govt.*`, `.gob.*`, `.europa.eu`, `.admin.ch`, `.gc.ca`, etc.).
   - If verified cleanly, emit `verification_status: "official_source_checked"`, attach the timestamped `provider_id: "official_portal"` **Source Entry** with the official URL, and keep `recheck_before_departure: true`.
2. **Honest Fallback When Unreachable (`unverified_requires_check`)**:
   - If the official portal cannot be reached or policy details cannot be confirmed cleanly, set `verification_status: "unverified_requires_check"`, set `official_portal_url` to the official portal (or `https://cs.mfa.gov.cn/`), state what must be checked before booking/departure, and **never** write unconditional visa-free entry claims (blocked by `scripts/validate_trip_bundle.py`).
3. **Strictly Forbidden Sources**:
   - **Never** use third-party blogs, social posts, forums, Wikipedia, or static open-source visa tables (including blacklisted `passport_index_dataset` / `passport-index-dataset`) as factual proof for **Entry Advisories**.

---

## Overseas Driving Rules — Single-Source-of-Truth Decoupling

> **DO NOT duplicate a static overseas driver-license or driving-rules table in Markdown.**
> All `(driver_license_jurisdiction, destination_jurisdiction)` eligibility rules, redline blocks, mutual-recognition lists, traffic side, speed units, tolling/vignette flags, restricted driving zones, and official transport portal URLs are maintained exclusively in **`scripts/driving_rules_registry.py`**.

Query the registry directly during Step 4 prescreening and when populating `travel_prep.driving_advisories[]`:

```bash
# Check one or multiple driver licenses against one or multiple overseas destinations
python3 scripts/driving_rules_registry.py --license CN --destination JP --json
python3 scripts/driving_rules_registry.py --license CN,HK --destination JP --json
python3 scripts/driving_rules_registry.py --license CN --destination FR,CH,IT --origin CN --json

# List all registered jurisdictions or filter by vignette / traffic side
python3 scripts/driving_rules_registry.py --list --json
```
