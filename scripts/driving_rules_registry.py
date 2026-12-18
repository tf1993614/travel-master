#!/usr/bin/env python3
"""Declarative overseas driving rules single-source registry (ADR-0005 / Issue #27).

Single source of truth for `(driver_license_jurisdiction, destination_jurisdiction)`
driving eligibility, statutory redline blocking, traffic side / speed unit /
vignette / restricted-zone metadata, and official transport portals.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from typing import Any, Iterable

from trip_bundle_v2 import (
    DRIVING_ELIGIBILITY_STATUSES,
    SCHENGEN_JURISDICTIONS,
    validate_jurisdiction,
)


SCHEMA_VERSION = "driving_rules_registry.v1"

TRAFFIC_SIDES = ("LHT", "RHT")
SPEED_UNITS = ("kmh", "mph")
ELIGIBILITY_REDLINE_BLOCKED = "redline_blocked"
ALL_ELIGIBILITY_STATUSES = (*DRIVING_ELIGIBILITY_STATUSES, ELIGIBILITY_REDLINE_BLOCKED)

CN_REDLINE_DESTINATIONS: frozenset[str] = frozenset({"JP", "KR", "TW"})
CN_BILATERAL_MUTUAL_RECOGNITION: frozenset[str] = frozenset({"FR", "AE", "BE", "RS", "MO"})
CN_UNILATERAL_HIGH_FREQ: frozenset[str] = frozenset(
    {"HK", "US", "CA", "GB", "DE", "IT", "CH", "AT", "ES", "AU", "NZ", "TH", "MY", "SG"}
)

# EU/EEA + Switzerland mutual driving-license recognition area (Directive 2006/126/EC + CH bilateral).
EU_EEA_CH_JURISDICTIONS: frozenset[str] = SCHENGEN_JURISDICTIONS | frozenset({"CY", "IE"})

# Destinations where non-EU/non-local convention holders typically require an IDP alongside their home license.
CONVENTION_IDP_REQUIRED_DESTINATIONS: frozenset[str] = frozenset(
    {"JP", "KR", "TW", "IT", "AT", "ES", "TH", "MY", "AE", "RS"}
)

# European motorway jurisdictions requiring a mandatory passenger-car vignette / e-vignette (ADR-0005).
MANDATORY_VIGNETTE_JURISDICTIONS: frozenset[str] = frozenset(
    {"CH", "AT", "CZ", "SI", "HU", "SK", "BG", "RO"}
)

# Major left-hand traffic (LHT / right-hand drive) jurisdictions worldwide.
LHT_JURISDICTIONS: frozenset[str] = frozenset(
    {
        "AU",
        "BD",
        "BN",
        "BS",
        "BW",
        "CY",
        "FJ",
        "GB",
        "HK",
        "ID",
        "IE",
        "IN",
        "JM",
        "JP",
        "KE",
        "LK",
        "MO",
        "MT",
        "MU",
        "MY",
        "NA",
        "NP",
        "NZ",
        "PK",
        "SG",
        "TH",
        "TZ",
        "UG",
        "ZA",
        "ZW",
    }
)

# Major jurisdictions using miles per hour (mph) speed limits.
MPH_JURISDICTIONS: frozenset[str] = frozenset({"US", "GB"})

# Contracting parties / territories where the 1949 Geneva Convention on Road Traffic applies
# (including HK and MO by PRC treaty extension notification).
GENEVA_1949_PARTIES: frozenset[str] = frozenset(
    {
        "AE",
        "AR",
        "AT",
        "AU",
        "BE",
        "BG",
        "CA",
        "CL",
        "CY",
        "CZ",
        "DK",
        "EG",
        "ES",
        "FI",
        "FR",
        "GB",
        "GR",
        "HK",
        "HR",
        "HU",
        "IE",
        "IL",
        "IN",
        "IS",
        "IT",
        "JP",
        "KR",
        "LU",
        "MA",
        "MO",
        "MT",
        "MY",
        "NL",
        "NO",
        "NZ",
        "PE",
        "PH",
        "PL",
        "PT",
        "RO",
        "RS",
        "RU",
        "SE",
        "SG",
        "SI",
        "SK",
        "TH",
        "TR",
        "US",
        "ZA",
    }
)

# Additional 1968 Vienna Convention parties (e.g., DE, CH) recognized by KR/TW/Europe
# but NOT accepted for 1949-only Japan IDP entry (DE/CH use JAF translation in JP).
VIENNA_1968_PARTIES: frozenset[str] = frozenset(
    {
        "AT",
        "BE",
        "BG",
        "CH",
        "CZ",
        "DE",
        "DK",
        "EE",
        "ES",
        "FI",
        "FR",
        "GB",
        "GR",
        "HR",
        "HU",
        "IT",
        "KR",
        "LT",
        "LU",
        "LV",
        "NL",
        "NO",
        "PL",
        "PT",
        "RO",
        "RS",
        "RU",
        "SE",
        "SI",
        "SK",
        "TR",
        "UA",
        "AE",
        "TH",
        "ZA",
    }
)

# Non-1949 jurisdictions with bilateral JAF official Japanese translation reciprocity in Japan.
JP_JAF_TRANSLATION_JURISDICTIONS: frozenset[str] = frozenset({"CH", "DE", "TW", "MC"})

_STATUS_PRIORITY: dict[str, int] = {
    "bilateral_mutual_recognition": 4,
    "unilateral_conditional": 3,
    "idp_required": 2,
    "unverified_requires_check": 1,
    ELIGIBILITY_REDLINE_BLOCKED: 0,
}

DEFAULT_RECHECK_NOTICE = (
    "行前须再次核验目的地官方交通/交管门户及租车门店取车证件条款（主驾驶人实体信用卡、驾照原件、翻译件或合法 IDP 要求）。"
)

JURISDICTION_PROFILES: dict[str, dict[str, Any]] = {
    "JP": {
        "jurisdiction": "JP",
        "jurisdiction_name": "日本",
        "cn_category": "redline_blocked",
        "traffic_side": "LHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["distance_toll", "electronic_toll"],
            "summary": "高速公路按里程计费，广泛支持 ETC 卡及人工/精算车道，跨区域行程建议向租车行租借 ETC 卡或购买区域高速通票（如 KEP/CEP/HEP）。",
            "payment_guidance": "取车时优先向租车行申领 ETC 卡并确认结算方式，无 ETC 时切勿误入绿色 ETC 专用车道。",
        },
        "restricted_zones": {
            "has_zones": False,
            "summary": "无常态化城市拥堵费/ZTL 摄像头限行区，但东京/大阪等核心城区单行道与禁停管制严格，部分景区有季节性私家车限入。",
            "examples": [],
        },
        "parking_rules_summary": "严禁路边违停，城区须停入标有「P」的投币/计时停车场（Coin Parking）或酒店指定车位，夜间与市中心停车费较高。",
        "ev_charging_guidance": "日本公用直流快充以 CHAdeMO 为绝对主流，交流慢充为 Type 1（J1772）；租用纯电车须确认租车行是否附带 e-Mobility Power 充电卡。",
        "official_portal_url": "https://english.jaf.or.jp/driving-in-japan/drive-in-japan",
        "official_portal_name": "日本自动车联盟 (JAF) / 日本警察厅 (NPA)",
        "cn_block_reason": (
            "中国内地非《1949年日内瓦道路交通公约》或《1968年维也纳道路交通公约》缔约方；"
            "日本法律仅承认1949年日内瓦公约国际驾照（IDP）及瑞士/德国/法国/比利时/摩纳哥/中国台湾等特定法域的 JAF 官方日文译本，"
            "中国内地驾照及任何商业翻译认证件（如 IAA/IDL）在日本均无法律驾驶效力，严禁推荐自驾或租车。"
        ),
    },
    "KR": {
        "jurisdiction": "KR",
        "jurisdiction_name": "韩国",
        "cn_category": "redline_blocked",
        "traffic_side": "RHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["distance_toll", "electronic_toll"],
            "summary": "高速公路按里程收费，支持 Hi-Pass 不停车电子车道及现金/刷卡车道。",
            "payment_guidance": "未安装 Hi-Pass 车载终端与卡片时请走标有现金/刷卡的普通车道，勿误闯蓝色 Hi-Pass 专用道。",
        },
        "restricted_zones": {
            "has_zones": False,
            "summary": "常规访客租车无常态 ZTL 限行，但首尔南山隧道等个别路段设拥堵费且老旧高排放车辆限入绿色交通区。",
            "examples": [],
        },
        "parking_rules_summary": "首尔/釜山/济州核心区停车位紧张，须使用公营或商业停车场（주차장），切勿停在黄色双实线或消防设施旁。",
        "ev_charging_guidance": "韩国公用快充主流接口为 CCS1（DC Combo），充电站多支持国际信用卡或韩国充电漫游卡，济州岛快充覆盖率较高。",
        "official_portal_url": "https://www.safedriving.or.kr/",
        "official_portal_name": "韩国道路交通公团 (KoROAD)",
        "cn_block_reason": (
            "中国内地非《1949年日内瓦道路交通公约》或《1968年维也纳道路交通公约》缔约方，亦未与韩国签署驾照互认协定；"
            "韩国道路交通公团（KoROAD）仅认可1949/1968公约缔约方合法 IDP，"
            "中国内地驾照及商业翻译认证件（IAA/IDL）在韩国均无法律效力且无法合法租车自驾。"
        ),
    },
    "TW": {
        "jurisdiction": "TW",
        "jurisdiction_name": "中国台湾",
        "cn_category": "redline_blocked",
        "traffic_side": "RHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["electronic_toll"],
            "summary": "高速公路全面实行 eTag 全电子计程收费，无人工收费站。",
            "payment_guidance": "租车车辆通常已贴装 eTag，还车时由租车行按实际通行明细结算代扣费用。",
        },
        "restricted_zones": {
            "has_zones": False,
            "summary": "无常态化城市 ZTL 或拥堵费区，但台北等都会区高峰时段部分匝道实施高乘载管制，且机车专用道与待转规范严格。",
            "examples": [],
        },
        "parking_rules_summary": "红线全天禁停、黄线仅可临时上下客，路边停车格多开立缴费单并可于便利店缴纳或由租车行代结。",
        "ev_charging_guidance": "台湾公用直流快充并行 CCS1、CCS2 与 Tesla TPC/CCS2，出发前须核对租赁车款接口及第三方充电 App 支付方式。",
        "official_portal_url": "https://www.thb.gov.tw/",
        "official_portal_name": "交通部公路局 (THB)",
        "cn_block_reason": (
            "中国内地非《1949年日内瓦道路交通公约》或《1968年维也纳道路交通公约》缔约方，且两岸现行规定不互认中国内地驾驶证在台湾地区直接驾车；"
            "商业翻译认证件（IAA/IDL）在中国台湾无法律效力，严禁向仅持内地驾照的旅客推荐台湾自驾或租车。"
        ),
    },
    # --- 5 Bilateral Mutual-Recognition Jurisdictions for CN ---
    "FR": {
        "jurisdiction": "FR",
        "jurisdiction_name": "法国",
        "cn_category": "bilateral_mutual_recognition",
        "traffic_side": "RHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["distance_toll", "electronic_toll"],
            "summary": "干线高速（Autoroute）按里程收费（Péage），部分新路段启用无闸杆自由流（Péage en flux libre，须 72 小时内网上补缴）。",
            "payment_guidance": "收费站普遍支持带芯片 Visa/Mastercard 或现金，勿误入仅限橙色 t 标识的 Télépéage 车道；经过 Flux Libre 路段须记下运营商并 72 小时内在线缴费。",
        },
        "restricted_zones": {
            "has_zones": True,
            "summary": "巴黎、里昂、马赛、斯特拉斯堡等主要都会区实施 Crit'Air 环保贴低排放区（ZFE-m），无合规环保贴驶入将面临罚款。",
            "examples": ["巴黎大区 ZFE-m (Crit'Air)", "里昂 ZFE-m", "马赛 ZFE-m"],
        },
        "parking_rules_summary": "城区路边多为付费咪表（Payant）或居民区位，巴黎等核心城市建议优先停放地下公共停车场（Parking）并确认酒店停车费。",
        "ev_charging_guidance": "法国公用直流快充主流为 CCS2（IONITY、Fastned、Tesla Supercharger、TotalEnergies），高速服务区快充网络密集，多支持刷卡或 Chargemap/Electroverse。",
        "official_portal_url": "https://www.securite-routiere.gouv.fr/",
        "official_portal_name": "法国道路安全局 (Sécurité Routière)",
        "cn_eligibility_summary": (
            "中法驾驶证互认换领协议已于 2021-08-17 生效：中国内地驾照持有人在法国短期停留（≤ 1 年）"
            "可凭有效中国驾照原件及官方认可/宣誓法文翻译件直接合法驾驶。"
        ),
        "cn_required_documents": [
            "中国内地有效驾驶证原件",
            "经法国官方认可/宣誓翻译（traduction assermentée）的法文翻译件",
            "有效护照及申根签证/入境凭证",
            "主驾驶人名下实体国际信用卡（用于租车押金预授权）",
        ],
    },
    "AE": {
        "jurisdiction": "AE",
        "jurisdiction_name": "阿联酋",
        "cn_category": "bilateral_mutual_recognition",
        "traffic_side": "RHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["electronic_toll"],
            "summary": "迪拜采用 Salik、阿布扎比采用 Darb 全自动电子龙门架收费，无现金收费站。",
            "payment_guidance": "租车车辆已绑定 Salik/Darb 标签，通行费及车行服务费将在还车后统一从预授权信用卡扣除。",
        },
        "restricted_zones": {
            "has_zones": False,
            "summary": "无常态化城市 ZTL 限行区，但高速测速摄像头极密且部分路段含宽容度差异，阿布扎比零容忍超速。",
            "examples": [],
        },
        "parking_rules_summary": "迪拜（RTA 分区）及阿布扎比（Mawaqif）城区停车均需按区号通过手机/咪表付费，切勿占用蓝色/黑色居民专位或沙漠非铺装路肩。",
        "ev_charging_guidance": "阿联酋公用快充主流为 CCS2（DEWA EV Green Charger、ADNOC、Tesla），迪拜与阿布扎比主干道及大型商场覆盖完善。",
        "official_portal_url": "https://www.rta.ae/",
        "official_portal_name": "迪拜道路与交通管理局 (RTA)",
        "cn_eligibility_summary": (
            "中阿驾驶证互认协议已生效（2015 年起实施）：中国内地驾照持有人以访客身份短期入境阿联酋，"
            "凭有效中国驾照原件及经认可英文/阿文翻译件可直接租车自驾。"
        ),
        "cn_required_documents": [
            "中国内地有效驾驶证原件",
            "经官方/认证机构出具的英文或阿拉伯文翻译件（视租车行要求）",
            "有效护照及入境章/签证记录",
            "主驾驶人名下实体国际信用卡",
        ],
    },
    "BE": {
        "jurisdiction": "BE",
        "jurisdiction_name": "比利时",
        "cn_category": "bilateral_mutual_recognition",
        "traffic_side": "RHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["free"],
            "summary": "乘用车高速公路网络基本免费（仅安特卫普 Liefkenshoek 隧道对乘用车收费）。",
            "payment_guidance": "常规高速无需购票或高速贴；经由 Liefkenshoek 隧道时可刷卡或现金缴费。",
        },
        "restricted_zones": {
            "has_zones": True,
            "summary": "布鲁塞尔、安特卫普及根特均设有低排放区（LEZ），外国牌照车辆（含境外跨国租车）须行前免费在线登记，否则自动罚款。",
            "examples": ["布鲁塞尔 LEZ", "安特卫普 LEZ", "根特 LEZ"],
        },
        "parking_rules_summary": "布鲁塞尔等市中心实行蓝区（须放蓝色停车计时盘）与红/橙付费区，建议优先停在 P+R 或大型地下停车场。",
        "ev_charging_guidance": "比利时公用直流快充主流为 CCS2（Fastned、IONITY、Allego），高速及城市充电桩密度高。",
        "official_portal_url": "https://mobilit.belgium.be/",
        "official_portal_name": "比利时联邦交通部 (SPF Mobilité)",
        "cn_eligibility_summary": (
            "中比驾驶证互认协议有效：中国内地驾照持有人在比利时短期停留可凭有效驾照原件及官方认可法文/荷兰文/德文或英文翻译件驾驶，"
            "长期居留可按规申请换领，行前须与租车行确认翻译件公证格式。"
        ),
        "cn_required_documents": [
            "中国内地有效驾驶证原件",
            "经认证/宣誓的法文、荷兰文或英文驾照翻译件",
            "有效护照及申根签证/入境凭证",
            "主驾驶人名下实体国际信用卡",
        ],
    },
    "RS": {
        "jurisdiction": "RS",
        "jurisdiction_name": "塞尔维亚",
        "cn_category": "bilateral_mutual_recognition",
        "traffic_side": "RHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["distance_toll"],
            "summary": "高速公路按入口领卡、出口按里程结算，支持现金（RSD/EUR）、银行卡及 ENP 电子标签。",
            "payment_guidance": "未装 ENP 标签时切勿走 ENP 专用道；人工通道可刷 Visa/Mastercard 或付第纳尔/欧元纸币。",
        },
        "restricted_zones": {
            "has_zones": False,
            "summary": "无常态化城市 ZTL 或环保贴限行区，贝尔格莱德老城有步行街禁行路段。",
            "examples": [],
        },
        "parking_rules_summary": "贝尔格莱德城区按红/黄/绿区实行限时付费停车（1–3 小时上限），游客无本地短信缴费时建议使用公营车库（Parking Servis）。",
        "ev_charging_guidance": "塞尔维亚公用快充接口为 CCS2，充电桩集中于贝尔格莱德、诺维萨德及主干高速服务区，偏远山区桩位稀疏需提前规划。",
        "official_portal_url": "https://www.mup.gov.rs/",
        "official_portal_name": "塞尔维亚内务部 (MUP)",
        "cn_eligibility_summary": (
            "中塞驾驶证互认换领协议已于 2022-03-13 生效：中国内地驾照持有人在塞尔维亚短期停留（≤ 1 年）"
            "可凭有效中国驾照原件及经认可英文/塞文翻译件直接合法驾驶。"
        ),
        "cn_required_documents": [
            "中国内地有效驾驶证原件",
            "经认可英文或塞尔维亚文驾照翻译件",
            "有效护照",
            "主驾驶人名下实体国际信用卡",
        ],
    },
    "MO": {
        "jurisdiction": "MO",
        "jurisdiction_name": "中国澳门",
        "cn_category": "bilateral_mutual_recognition",
        "traffic_side": "LHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["free"],
            "summary": "澳门特别行政区境内无高速公路过路费，仅涉及跨海大桥限速及公共停车场收费。",
            "payment_guidance": "境内道路免过路费；公共停车场多支持澳门通、MPay、支付宝或现金缴费。",
        },
        "restricted_zones": {
            "has_zones": False,
            "summary": "无拥堵费区，但历史城区单行道密集且道路狭窄，严格执行让先线与斑马线礼让行人。",
            "examples": [],
        },
        "parking_rules_summary": "澳门街头车位极度紧张且违停拖车严厉，务必停入市政公共停车场或酒店专属车库，切勿停放黄实线区。",
        "ev_charging_guidance": "澳门公用充电桩以欧标 Type 2 / CCS2 及国标并存（公共停车场配备澳电 CEM 充电位），租用纯电车前需核对接口与支付 App。",
        "official_portal_url": "https://www.dsat.gov.mo/",
        "official_portal_name": "澳门特别行政区交通事务局 (DSAT)",
        "cn_eligibility_summary": (
            "内地与澳门驾驶证互认换领协议已于 2023-05-16 生效：持中国内地有效准驾车型驾驶证者入境澳门 14 日内"
            "可直接凭原件驾车；停留超过 14 日须在治安警察局交通厅办理免费登记方可继续驾驶（最长 1 年）。"
        ),
        "cn_required_documents": [
            "中国内地有效驾驶证原件（须为对应准驾车型）",
            "有效往来港澳通行证（含有效签注）或护照及入境申报表",
            "停留超过 14 日须办理的澳门治安警察局登记证明（短期 ≤14 日免登记）",
            "主驾驶人名下实体信用卡（租车押金）",
        ],
    },
    # --- 14 High-Frequency Unilateral Conditional / IDP Jurisdictions ---
    "HK": {
        "jurisdiction": "HK",
        "jurisdiction_name": "中国香港",
        "cn_category": "unilateral_conditional",
        "traffic_side": "LHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["electronic_toll"],
            "summary": "政府收费隧道全面实施「易通行」(HKeToll) 不停车电子缴费，无人工收费亭。",
            "payment_guidance": "租车车辆一般已贴车辆贴并由租车行代收代结隧道费，行前需确认代扣周期与手续费；大榄隧道等同步核实收费标准。",
        },
        "restricted_zones": {
            "has_zones": False,
            "summary": "市区无常态化 ZTL 拥堵费区，但大屿山南部及部分边境区域属封闭道路，须预先申领封闭道路通行许可证。",
            "examples": ["大屿山封闭道路（须许可证）"],
        },
        "parking_rules_summary": "香港市区路边双黄线/单黄线禁停管制严格，停车费高昂，建议优先使用商场或酒店室内停车场并提前核验时租。",
        "ev_charging_guidance": "香港公用直流快充主流为 CCS2，交流慢充为 Type 2（Mennekes），中电/港灯及商场快充站普及率高。",
        "official_portal_url": "https://www.td.gov.hk/",
        "official_portal_name": "香港特别行政区运输署 (Transport Department)",
        "cn_eligibility_summary": (
            "香港运输署允许访客（逗留不超过 12 个月）凭有效的中国内地正式驾驶证原件在港短期驾驶；"
            "租车自驾须同时满足租车公司驾龄与取车证件条款，并高度注意靠左行驶（右舵）与多环岛路权。"
        ),
        "cn_required_documents": [
            "中国内地有效正式驾驶证原件（非实习期/按租车行驾龄要求）",
            "有效往来港澳通行证（含签注）或护照及入境标签",
            "主驾驶人名下实体信用卡",
        ],
    },
    "US": {
        "jurisdiction": "US",
        "jurisdiction_name": "美国",
        "cn_category": "unilateral_conditional",
        "traffic_side": "RHT",
        "speed_unit": "mph",
        "toll_system": {
            "schemes": ["electronic_toll", "distance_toll"],
            "summary": "各州收费体系差异大（美东 E-ZPass、加州 FasTrak、佛州 SunPass/Toll-by-Plate），大量桥梁与快速路已全面无现金化。",
            "payment_guidance": "取车前确认租车行电子过路费方案（按天封顶或按次+管理费），部分州（如加州金门大桥）可在网上按车牌号自行补缴。",
        },
        "restricted_zones": {
            "has_zones": False,
            "summary": "多数城市无欧洲式 ZTL，但纽约曼哈顿核心区已实施拥堵定价（Congestion Relief Zone），且高速普遍设 HOV 多人拼车专用道。",
            "examples": ["纽约曼哈顿拥堵定价区（如行程涉及）"],
        },
        "parking_rules_summary": "严格遵守路缘漆色（红禁停、蓝残疾人专位、黄装卸）及街道清扫时段牌，大城市中心酒店代客/车库停车费常达 $30–$70/晚。",
        "ev_charging_guidance": "美国直流快充主流为 NACS（Tesla Supercharger）与 CCS1（Electrify America、EVgo、ChargePoint），取车时须核对车型接口及是否配备转接头。",
        "official_portal_url": "https://www.usa.gov/non-citizen-driving",
        "official_portal_name": "美国政府官方门户 (USA.gov / 各州 DMV)",
        "cn_eligibility_summary": (
            "美国交通法由各州独立立法：加州、内华达、纽约等多数热门旅游州单边认可中国内地驾照原件（建议附英文翻译件）短期驾驶；"
            "但佐治亚、德州部分门店及个别中西部/南部州可能要求合法 IDP 或拒收非公约驾照，跨州自驾须逐州及逐门店核验。"
        ),
        "cn_required_documents": [
            "中国内地有效驾驶证原件",
            "驾照英文翻译件/公证件（按途径州 DMV 及租车门店条款要求）",
            "有效护照及有效美国签证/EVUS 登记确认",
            "主驾驶人名下实体国际信用卡",
        ],
    },
    "CA": {
        "jurisdiction": "CA",
        "jurisdiction_name": "加拿大",
        "cn_category": "unilateral_conditional",
        "traffic_side": "RHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["electronic_toll"],
            "summary": "绝大部分高速公路免费，少数路段（如安大略省 407 ETR、魁北克 A25/A30 桥梁）实行全电子车牌计费。",
            "payment_guidance": "导航可勾选避开收费路段以绕行 407 ETR；如驶入电子收费高速，账单将经由租车行加收手续费后从信用卡扣款。",
        },
        "restricted_zones": {
            "has_zones": False,
            "summary": "无常态化 ZTL 拥堵费区，但落基山国家公园（班夫/贾斯珀）须购买 Parks Canada 国家公园通行证，冬季部分山路强制要求雪胎/防滑链。",
            "examples": [],
        },
        "parking_rules_summary": "多伦多/温哥华/蒙特利尔城区路边限时禁停牌复杂（蒙特利尔为法语标识），冬季除雪期注意夜间路边禁停令。",
        "ev_charging_guidance": "加拿大直流快充主流为 NACS 与 CCS1（Tesla、FLO、Electrify Canada、Circuit Électrique），寒冷季节需预留更大续航余量。",
        "official_portal_url": "https://tc.canada.ca/",
        "official_portal_name": "加拿大交通部 (Transport Canada / 各省交通厅)",
        "cn_eligibility_summary": (
            "加拿大各省单边认可持有效外国驾照的访客短期驾驶（常见 60–90 天，如安省/BC 省/阿尔伯塔省），"
            "非英/法文驾照须配官方认可或认证的英文/法文翻译件，跨省自驾须行前核对各省规定与门店条款。"
        ),
        "cn_required_documents": [
            "中国内地有效驾驶证原件",
            "经认可机构出具的英文或法文驾照翻译件",
            "有效护照及加拿大签证/eTA",
            "主驾驶人名下实体国际信用卡",
        ],
    },
    "GB": {
        "jurisdiction": "GB",
        "jurisdiction_name": "英国",
        "cn_category": "unilateral_conditional",
        "traffic_side": "LHT",
        "speed_unit": "mph",
        "toll_system": {
            "schemes": ["congestion_charge", "electronic_toll"],
            "summary": "常规高速大多免费（M6 Toll 除外），但伦敦拥堵费（Congestion Charge）、ULEZ 超低排放区及达特福德跨河通道（Dart Charge）均实行摄像头无现金收费。",
            "payment_guidance": "进入伦敦拥堵费区、ULEZ 或经 Dart Charge 须按规定时限（通常次日午夜前）在 TfL/GOV.UK 官网在线缴费，逾期自动触发高额罚单。",
        },
        "restricted_zones": {
            "has_zones": True,
            "summary": "大伦敦全面覆盖 ULEZ 超低排放区及市中心 Congestion Charge 拥堵费区，伯明翰、布里斯托、爱丁堡、格拉斯哥等多城设有清洁空气区/低排放区（CAZ/LEZ）。",
            "examples": ["伦敦 Congestion Charge", "大伦敦 ULEZ", "爱丁堡/格拉斯哥 LEZ"],
        },
        "parking_rules_summary": "路边双黄线全天禁停、红线（Red Route）严禁停靠，多采用按小时付费车库或 RingGo/PayByPhone 手机缴费；乡村单车道注意避让湾（Passing Place）。",
        "ev_charging_guidance": "英国直流快充主流为 CCS2（Gridserve、IONITY、Tesla、BP Pulse、InstaVolt），绝大多数高速快充支持非接触式信用卡直刷。",
        "official_portal_url": "https://www.gov.uk/driving-nongb-licence",
        "official_portal_name": "英国政府官方驾照门户 (GOV.UK / DVLA)",
        "cn_eligibility_summary": (
            "英国政府（DVLA）允许持有有效中国内地正式驾照的访客在入境后最长 12 个月内合法驾驶小型客车，"
            "建议携带正规英文翻译件以配合租车门店核验，并严守靠左行驶（右舵）与英里（mph）限速。"
        ),
        "cn_required_documents": [
            "中国内地有效驾驶证原件",
            "正规英文驾照翻译件（供租车门店及路检核验）",
            "有效护照及英国签证/ETA",
            "主驾驶人名下实体国际信用卡",
        ],
    },
    "DE": {
        "jurisdiction": "DE",
        "jurisdiction_name": "德国",
        "cn_category": "unilateral_conditional",
        "traffic_side": "RHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["free"],
            "summary": "德国高速公路（Autobahn）对 3.5 吨以下乘用车免费，无高速贴或过路费（个别私营隧道如 Warnow/Herren 除外）。",
            "payment_guidance": "乘用车行驶 Autobahn 无需购买 Vignette；跨境驶入邻国瑞士/奥地利/捷克前须提前购买对应国家高速贴。",
        },
        "restricted_zones": {
            "has_zones": True,
            "summary": "柏林、慕尼黑、斯图加特、法兰克福等数十座城市核心区实施环保低排放区（Umweltzone），须在前挡风玻璃粘贴绿色环保贴（Umweltplakette）。",
            "examples": ["柏林 Umweltzone", "慕尼黑 Umweltzone", "斯图加特 Umweltzone"],
        },
        "parking_rules_summary": "蓝色 P 牌下须留意白底补充时段及是否要求放置停车计时盘（Parkscheibe），市中心优先停入 Parkhaus 室内车库。",
        "ev_charging_guidance": "德国直流快充主流为 CCS2（EnBW、IONITY、Fastned、Aral Pulse、Tesla），Autobahn 沿线超充密集，支持信用卡直刷或主流欧洲漫游 App。",
        "official_portal_url": "https://bmdv.bund.de/",
        "official_portal_name": "德国联邦数字化与交通部 (BMDV)",
        "cn_eligibility_summary": (
            "德国法律允许持中国内地驾照的访客短期驾驶最长 6 个月，但法定强制要求随身携带经德国法院宣誓翻译、"
            "德国驻华使领馆或德国汽车俱乐部（ADAC）认证的德文翻译件，普通商业翻译件不被德国警方认可。"
        ),
        "cn_required_documents": [
            "中国内地有效驾驶证原件",
            "德国宣誓翻译、使领馆或 ADAC 官方认证的德文翻译件（法定必备）",
            "有效护照及申根签证/入境凭证",
            "主驾驶人名下实体国际信用卡",
        ],
    },
    "IT": {
        "jurisdiction": "IT",
        "jurisdiction_name": "意大利",
        "cn_category": "unilateral_conditional",
        "traffic_side": "RHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["distance_toll", "congestion_charge"],
            "summary": "高速公路（Autostrada）按里程收费（入口取票、出口缴费，切勿误入黄色 Telepass 专用道）；米兰核心区另收 Area C 拥堵费。",
            "payment_guidance": "出口选择蓝底「Carte」刷卡通道或白底现金/混合通道；进米兰 Area C 须当日激活通行券，过境自由流高速（如 A36 Pedemontana）须网上补缴。",
        },
        "restricted_zones": {
            "has_zones": True,
            "summary": "罗马、佛罗伦萨、米兰、博洛尼亚、比萨等几乎所有历史老城均设摄像头自动抓拍的 ZTL（交通限制区）及米兰 Area C/Area B，无许可驶入将按次累计高额罚款。",
            "examples": ["罗马 ZTL", "佛罗伦萨 ZTL", "米兰 Area C / Area B", "比萨 ZTL"],
        },
        "parking_rules_summary": "路边划白线免费（常限时长）、蓝线收费咪表、黄线居民/残疾人严禁停放；游览历史老城强烈建议将车停在 ZTL 外围停车场再换乘步行。",
        "ev_charging_guidance": "意大利公用直流快充主流为 CCS2（Free To X 高速服务区快充、Enel X Way、Ewiva、IONITY、Tesla），高速干线覆盖良好，乡村山区需提前规划。",
        "official_portal_url": "https://www.mit.gov.it/",
        "official_portal_name": "意大利基础设施与交通部 (MIT)",
        "cn_eligibility_summary": (
            "意大利对非欧盟驾照通常要求配合使领馆认证的意大利语翻译件或合法公约 IDP；中国内地非公约缔约方，"
            "行前务必确认使领馆认证意文译件及目标租车门店书面取车政策（部分门店拒收普通翻译认证件）。"
        ),
        "cn_required_documents": [
            "中国内地有效驾驶证原件",
            "经意大利驻华使领馆或当地法院认证的意大利语翻译件（行前与租车门店逐一核实）",
            "有效护照及申根签证/入境凭证",
            "主驾驶人名下实体国际信用卡",
        ],
    },
    "CH": {
        "jurisdiction": "CH",
        "jurisdiction_name": "瑞士",
        "cn_category": "unilateral_conditional",
        "traffic_side": "RHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["vignette"],
            "summary": "全国高速公路强制实行年度高速通票（Vignette / 官方电子 e-Vignette，40 CHF/年），另大圣伯纳德隧道与 Munt la Schera 隧道单独收费。",
            "payment_guidance": "在瑞士境内取车通常已含有效 Vignette；若从法国/德国/意大利跨境驾车入瑞，必须在边境前于瑞士联邦海关官网（via.admin.ch）购买电子 e-Vignette 或在边境加油站粘贴纸质贴。",
        },
        "restricted_zones": {
            "has_zones": False,
            "summary": "无常态化 ZTL，但日内瓦在空气污染预警日实行 Stick'AIR 环保贴限行，且采尔马特、米伦、翁根等无车山谷禁止私家车进入（须停在外围换乘火车）。",
            "examples": ["日内瓦 Stick'AIR 污染临时限行", "采尔马特/翁根无车区外围换乘"],
        },
        "parking_rules_summary": "白线付费、蓝线凭蓝色停车盘限停 1 小时、黄线严禁停放；瑞士超速与违停罚款极高，山区景点须提前核对换乘停车库（如 Täsch）。",
        "ev_charging_guidance": "瑞士公用直流快充主流为 CCS2（GOTTHARD Fastcharge、IONITY、Fastned、Swisscharge、Tesla），阿尔卑斯山口爬坡耗电较快，须保守预留电量。",
        "official_portal_url": "https://www.astra.admin.ch/",
        "official_portal_name": "瑞士联邦公路局 (ASTRA / FEDRO)",
        "cn_eligibility_summary": (
            "瑞士联邦公路局允许持有效外国驾照的访客短期驾驶最长 12 个月，中文等非拉丁字母驾照须附官方认可的英文、德文、法文或意文翻译件。"
        ),
        "cn_required_documents": [
            "中国内地有效驾驶证原件",
            "官方认可/公证的英文、德文、法文或意文驾照翻译件",
            "有效护照及申根签证/入境凭证",
            "主驾驶人名下实体国际信用卡",
        ],
    },
    "AT": {
        "jurisdiction": "AT",
        "jurisdiction_name": "奥地利",
        "cn_category": "unilateral_conditional",
        "traffic_side": "RHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["vignette", "section_toll"],
            "summary": "高速公路（Autobahn/Schnellstraße）强制购买纸质或数字高速贴（Vignette，含 1 天/10 天/2 个月/年票），部分阿尔卑斯山口与隧道（如 Brenner、Tauern、Arlberg）须另缴路段费（Streckenmaut）。",
            "payment_guidance": "跨境驶入奥地利前务必在 ASFINAG 官网购买数字高速贴（注意 1 日与 10 日票可即时生效，2 个月/年票个人网购有 18 天冷静期延迟）或在边境加油站贴好纸质 Vignette。",
        },
        "restricted_zones": {
            "has_zones": False,
            "summary": "乘用车无常规城市 ZTL，但蒂罗尔/萨尔茨堡等高速路段实行 IG-L 环保降速（多为 100 km/h，燃油车超速罚款更严），冬季 11/1–4/15 恶劣天气强制要求冬季胎。",
            "examples": [],
        },
        "parking_rules_summary": "维也纳几乎全城纳入短期付费停车区（Kurzparkzone，通常限停 2 小时），强烈建议停入 P+R 换乘车库或酒店地下车库。",
        "ev_charging_guidance": "奥地利直流快充主流为 CCS2（SMATRICS、IONITY、DA emobil、Tesla），主要高速走廊覆盖成熟，纯电车在部分 IG-L 路段可享标志明示的豁免政策。",
        "official_portal_url": "https://www.asfinag.at/",
        "official_portal_name": "奥地利联邦高速公路局 (ASFINAG / BMK)",
        "cn_eligibility_summary": (
            "奥地利允许非 EEA 访客短期驾驶最长 6 个月，但对非公约国中文驾照通常要求德文官方/认证翻译件（如 ÖAMTC/使领馆/公证译件），"
            "行前须核验取车国家与奥地利租车门店书面政策。"
        ),
        "cn_required_documents": [
            "中国内地有效驾驶证原件",
            "经官方认可/公证的德文驾照翻译件（行前与租车门店确认）",
            "有效护照及申根签证/入境凭证",
            "主驾驶人名下实体国际信用卡",
        ],
    },
    "ES": {
        "jurisdiction": "ES",
        "jurisdiction_name": "西班牙",
        "cn_category": "unilateral_conditional",
        "traffic_side": "RHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["distance_toll", "electronic_toll"],
            "summary": "多数国家干线（Autovía，A 字头）免费，部分特许高速（Autopista，AP 字头）按里程收费，支持刷卡、现金及 VIA-T 电子车道。",
            "payment_guidance": "未装 VIA-T 车载器切勿驶入蓝色带 T 标识的电子专用道，选择刷卡或人工通道；西班牙境内多数原收费 AP 路段近年已取消收费，以实地路牌为准。",
        },
        "restricted_zones": {
            "has_zones": True,
            "summary": "马德里（Madrid 360 / Distrito Centro）、巴塞罗那（ZBE Rondes）等人口超 5 万城市均实施低排放限行区（ZBE），须核验车辆 DGT 环保标或外牌登记。",
            "examples": ["马德里 ZBE (Distrito Centro)", "巴塞罗那 ZBE Rondes"],
        },
        "parking_rules_summary": "路边蓝线（ORA）对访客限时付费、绿线/橙线优先居民且费率高、黄线禁停；老城区巷道狭窄建议停外围地下公共车库。",
        "ev_charging_guidance": "西班牙直流快充主流为 CCS2（IONITY、Zunder、Iberdrola、Endesa X、Tesla），主干高速及沿海走廊分布较好，内陆偏远地区需预留余量。",
        "official_portal_url": "https://www.dgt.es/",
        "official_portal_name": "西班牙交通总局 (DGT)",
        "cn_eligibility_summary": (
            "西班牙交通总局（DGT）允许持有效外国驾照的访客短期驾驶最长 6 个月，但要求附官方认可西班牙语译件或合法 IDP；"
            "因不同门店对内地驾照公证/海牙认证西文译件标准不一，行前须与目标租车行书面确认。"
        ),
        "cn_required_documents": [
            "中国内地有效驾驶证原件",
            "经公证/认证的西班牙语驾照翻译件（行前与租车门店核实）",
            "有效护照及申根签证/入境凭证",
            "主驾驶人名下实体国际信用卡",
        ],
    },
    "AU": {
        "jurisdiction": "AU",
        "jurisdiction_name": "澳大利亚",
        "cn_category": "unilateral_conditional",
        "traffic_side": "LHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["electronic_toll"],
            "summary": "悉尼、墨尔本、布里斯班收费高速全面实行无现金电子收费（Linkt / e-TAG / 车牌识别），无人工收费亭。",
            "payment_guidance": "取车时核对租车行自动代扣协议，或驶过后 3–5 日内在 Linkt 官网按车牌购买 Visitor Pass 补缴，避免逾期产生高额行政罚金。",
        },
        "restricted_zones": {
            "has_zones": False,
            "summary": "无欧洲式 ZTL 或拥堵费区，但墨尔本市中心部分电车路口须执行独特的「勾形右转」(Hook Turn)，且内陆公路夜间需严防袋鼠等野生动物。",
            "examples": [],
        },
        "parking_rules_summary": "严格识读路边停车牌（如 2P 表示限停 2 小时、Clearway 时段严禁停靠否则直接拖车），必须顺着车流方向（车头朝左行方向）停放。",
        "ev_charging_guidance": "澳大利亚直流快充主流为 CCS2（Chargefox、Evie Networks、Tesla、NRMA），东海岸及大洋路覆盖较密，内陆长距离驾驶需严密核对快充间距。",
        "official_portal_url": "https://www.infrastructure.gov.au/",
        "official_portal_name": "澳大利亚联邦基础设施与交通部 (及各州交通局)",
        "cn_eligibility_summary": (
            "澳大利亚各州/领地普遍允许持有效中国内地正式驾照的短期访客凭驾照原件 + NAATI 官方三级认证英文翻译件合法驾驶，"
            "须严格遵守靠左行驶（右舵）及各州限速零容忍测速规定。"
        ),
        "cn_required_documents": [
            "中国内地有效正式驾驶证原件",
            "NAATI 官方认证英文翻译件（或使领馆官方认证件）",
            "有效护照及澳大利亚签证",
            "主驾驶人名下实体国际信用卡",
        ],
    },
    "NZ": {
        "jurisdiction": "NZ",
        "jurisdiction_name": "新西兰",
        "cn_category": "unilateral_conditional",
        "traffic_side": "LHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["electronic_toll"],
            "summary": "全国仅北岛 3 条电子收费公路（Northern Gateway、Tauranga Eastern Link、Takitimu Drive），全无现金车牌识别。",
            "payment_guidance": "经过北岛收费公路后须在 5 天内登录 NZTA 官网按车牌号在线缴费（单次仅数纽币），否则将产生逾期费及车行管理费。",
        },
        "restricted_zones": {
            "has_zones": False,
            "summary": "无拥堵费区或 ZTL，但南岛单车道桥梁（One-Lane Bridge）众多须严格看清红/白箭头让行标志，冬季南岛山口须备防滑链。",
            "examples": [],
        },
        "parking_rules_summary": "严禁逆向停放（须顺左行车流方向停靠，否则罚款），黄虚线（Broken Yellow Line）全线禁停，国家公园及景区按规定停入指定车位。",
        "ev_charging_guidance": "新西兰直流快充主流为 CCS2（ChargeNet 覆盖南北岛主干线、Zero、Tesla），南岛西海岸及偏远冰川段充电桩间距较长，须提前备好 ChargeNet 账户。",
        "official_portal_url": "https://www.nzta.govt.nz/",
        "official_portal_name": "新西兰交通局 (NZTA Waka Kotahi)",
        "cn_eligibility_summary": (
            "新西兰交通局（NZTA）允许持有效中国内地驾照的访客每次入境后最长 12 个月内合法驾驶，"
            "法定强制要求携带 NZTA 认可翻译机构出具的英文翻译件原件（或驻外使领馆/公证处认证件）及驾照原件。"
        ),
        "cn_required_documents": [
            "中国内地有效驾驶证原件",
            "NZTA 认可翻译机构出具的英文翻译件原件",
            "有效护照及新西兰签证/NZeTA",
            "主驾驶人名下实体国际信用卡",
        ],
    },
    "TH": {
        "jurisdiction": "TH",
        "jurisdiction_name": "泰国",
        "cn_category": "unilateral_conditional",
        "traffic_side": "LHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["electronic_toll", "distance_toll"],
            "summary": "曼谷周边高架与城际高速采用现金收费站、Easy Pass/M-Pass 以及无闸杆 M-Flow 电子车牌识别收费。",
            "payment_guidance": "未安装 Easy Pass 请走现金车道；如误入或使用 M-Flow 车道，须在 7 天内上网补缴或与租车行核实代扣，否则面临 10 倍罚款。",
        },
        "restricted_zones": {
            "has_zones": False,
            "summary": "无常态化城市 ZTL，但曼谷高峰期部分主干道与单行道管制复杂，景区摩托车穿行密集且交警临检频密。",
            "examples": [],
        },
        "parking_rules_summary": "路缘红白相间严禁停车、黄白相间仅可临时上下客、黑白相间允许停放，旅游区建议停入酒店或商场正规车场。",
        "ev_charging_guidance": "泰国公用直流快充主流为 CCS2（PTT EV Station PluZ、PEA VOLTA、EA Anywhere、Tesla），曼谷及清迈/普吉干线覆盖增长迅速。",
        "official_portal_url": "https://www.dlt.go.th/",
        "official_portal_name": "泰国陆路交通厅 (DLT)",
        "cn_eligibility_summary": (
            "泰国陆路交通厅（DLT）法定要求非东盟访客持有 1949/1968 公约合法 IDP 或办理泰国临时驾照；"
            "中国内地非公约缔约方，商业翻译认证件在当地执法抽查及事故保险理赔中存在显著合规风险，行前必须核验 DLT 临时驾照办理要求及租车/保险条款。"
        ),
        "cn_required_documents": [
            "中国内地有效驾驶证原件",
            "泰国 DLT 认可的临时驾照办理材料或官方认证英文译件（须行前向 DLT 及租车/保险公司书面确认效力，商业翻译件存在拒赔/罚款风险）",
            "有效护照及入境凭证",
            "主驾驶人名下实体国际信用卡",
        ],
    },
    "MY": {
        "jurisdiction": "MY",
        "jurisdiction_name": "马来西亚",
        "cn_category": "unilateral_conditional",
        "traffic_side": "LHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["electronic_toll"],
            "summary": "南北大道及城市高速全面实行无现金收费，支持 Touch 'n Go 实体卡、SmartTAG、RFID 及部分开放式信用卡感应车道（MyDebit/Visa/MC）。",
            "payment_guidance": "取车前务必确认是否附带 Touch 'n Go 卡并提前于便利店/加油站充值，切勿走错仅限 RFID 或 SmartTAG 的专用道。",
        },
        "restricted_zones": {
            "has_zones": False,
            "summary": "无城市 ZTL 限行区，但由新加坡跨境驾车进入柔佛/马来西亚须提前注册并激活车辆入境许可（VEP RFID）。",
            "examples": [],
        },
        "parking_rules_summary": "市政路边停车多使用电子停车 App（如 Flexi Parking、Smart Selangor）或商场停车卡，切勿占用黄色网格区或摩托车位。",
        "ev_charging_guidance": "马来西亚公用直流快充主流为 CCS2（Gentari、ChargEV、JomCharge、Shell Recharge、Tesla），南北大道主要休息站已配备快充。",
        "official_portal_url": "https://www.jpj.gov.my/",
        "official_portal_name": "马来西亚陆路交通局 (JPJ)",
        "cn_eligibility_summary": (
            "马来西亚陆路交通局（JPJ）对非东盟国家访客通常要求有效本国驾照原件配合英文认证翻译件/公证件或合法 IDP，"
            "行前须核验 JPJ 最新访客驾驶规定及租车门店书面认可的翻译件格式，并适应靠左行驶（右舵）。"
        ),
        "cn_required_documents": [
            "中国内地有效驾驶证原件",
            "经公证处或使领馆认证的英文驾照翻译件（行前与 JPJ 及租车门店确认）",
            "有效护照及马来西亚数字入境卡 (MDAC)",
            "主驾驶人名下实体国际信用卡",
        ],
    },
    "SG": {
        "jurisdiction": "SG",
        "jurisdiction_name": "新加坡",
        "cn_category": "unilateral_conditional",
        "traffic_side": "LHT",
        "speed_unit": "kmh",
        "toll_system": {
            "schemes": ["electronic_toll", "congestion_charge"],
            "summary": "市区主干道及快速路按高峰时段实行 ERP（电子道路拥堵收费），通过车载 IU/OBU 终端配合 NETS CashCard / CEPAS 卡自动扣费；外国牌照跨境入境另须申请 VEP。",
            "payment_guidance": "取车时核对车载 IU/OBU 是否已插入余额充足的 NETS CashCard/FlashPay 卡，余额不足经过 ERP 龙门架将触发行政罚款。",
        },
        "restricted_zones": {
            "has_zones": True,
            "summary": "中央商务区（CBD）、乌节路及主干快速路高峰时段启用 ERP 电子拥堵收费龙门架，部分公交专用道（红线/黄线）限时禁入。",
            "examples": ["新加坡 CBD / 乌节路 ERP 拥堵收费区", "全天红色公交专用道"],
        },
        "parking_rules_summary": "公共停车场广泛采用电子车牌/EPS（通过车载 IU 卡自动扣费）或 Parking.sg 手机按分钟计费，双黄线与锯齿线严禁停靠。",
        "ev_charging_guidance": "新加坡公用快充与慢充统一采用欧标 CCS2 / Type 2（SP Mobility、CDG ENGIE、Charge+、Shell Recharge），全岛停车场覆盖密度高。",
        "official_portal_url": "https://www.lta.gov.sg/",
        "official_portal_name": "新加坡陆路交通管理局 (LTA)",
        "cn_eligibility_summary": (
            "新加坡允许短期访客（逗留 ≤ 12 个月）凭有效外国驾照原件合法驾驶，中文等非英文驾照须附官方英文翻译件"
            "（使领馆、公证处或新加坡法院认证译本），并严守靠左行驶（右舵）与 ERP 收费规范。"
        ),
        "cn_required_documents": [
            "中国内地有效驾驶证原件",
            "官方认证英文驾照翻译件（使领馆或公证处认证译本）",
            "有效护照及 SG Arrival Card 电子入境卡记录",
            "主驾驶人名下实体国际信用卡",
        ],
    },
}


def _normalize_jurisdiction_list(values: str | Iterable[str], *, label: str) -> list[str]:
    if isinstance(values, str):
        raw_items = [part.strip() for part in values.split(",") if part.strip()]
    else:
        raw_items = []
        for item in values:
            for part in str(item or "").split(","):
                if part.strip():
                    raw_items.append(part.strip())
    if not raw_items:
        raise ValueError(f"at least one {label} jurisdiction is required")
    deduped: list[str] = []
    for item in raw_items:
        code = validate_jurisdiction(item)
        if code not in deduped:
            deduped.append(code)
    return deduped


def _normalize_licenses(license_jurisdictions: str | Iterable[str]) -> list[str]:
    return _normalize_jurisdiction_list(license_jurisdictions, label="driver license")


def get_jurisdiction_profile(jurisdiction: str) -> dict[str, Any] | None:
    """Return a defensive copy of the registered driving profile, or None if unlisted."""
    code = validate_jurisdiction(jurisdiction)
    profile = JURISDICTION_PROFILES.get(code)
    return copy.deepcopy(profile) if profile is not None else None


def traffic_side_for_jurisdiction(jurisdiction: str) -> str:
    """Return 'LHT' or 'RHT' for any ISO-3166-1 alpha-2 jurisdiction."""
    code = validate_jurisdiction(jurisdiction)
    profile = JURISDICTION_PROFILES.get(code)
    if profile is not None:
        return str(profile["traffic_side"])
    return "LHT" if code in LHT_JURISDICTIONS else "RHT"


def speed_unit_for_jurisdiction(jurisdiction: str) -> str:
    """Return 'mph' or 'kmh' for any ISO-3166-1 alpha-2 jurisdiction."""
    code = validate_jurisdiction(jurisdiction)
    profile = JURISDICTION_PROFILES.get(code)
    if profile is not None:
        return str(profile["speed_unit"])
    return "mph" if code in MPH_JURISDICTIONS else "kmh"


def is_traffic_side_switch(origin_jurisdiction: str, destination_jurisdiction: str) -> bool:
    """Return True when driving between origin and destination switches RHT <-> LHT."""
    return traffic_side_for_jurisdiction(origin_jurisdiction) != traffic_side_for_jurisdiction(
        destination_jurisdiction
    )


def is_mandatory_vignette_jurisdiction(jurisdiction: str) -> bool:
    """Return True when passenger-car motorway driving requires a mandatory vignette."""
    code = validate_jurisdiction(jurisdiction)
    if code in MANDATORY_VIGNETTE_JURISDICTIONS:
        return True
    profile = JURISDICTION_PROFILES.get(code)
    if profile is not None:
        return "vignette" in (profile.get("toll_system", {}).get("schemes") or [])
    return False


def get_restricted_zones(jurisdiction: str) -> dict[str, Any]:
    """Return structured restricted driving zone metadata for a jurisdiction."""
    code = validate_jurisdiction(jurisdiction)
    profile = JURISDICTION_PROFILES.get(code)
    if profile is not None:
        return copy.deepcopy(profile["restricted_zones"])
    return {
        "has_zones": False,
        "summary": f"{code} 尚未收录于内置限行区列表，行前请核验目的地主要城市是否设有低排放区（LEZ/ZTL）或拥堵收费区。",
        "examples": [],
    }


def _evaluate_cn_pair(dest_code: str, profile: dict[str, Any]) -> dict[str, Any]:
    if dest_code in CN_REDLINE_DESTINATIONS:
        return {
            "license_jurisdiction": "CN",
            "allowed": False,
            "is_redline_blocked": True,
            "eligibility_status": ELIGIBILITY_REDLINE_BLOCKED,
            "eligibility_summary": f"硬红线禁驾：CN 驾照在 {dest_code}（{profile['jurisdiction_name']}）无法律自驾效力。",
            "block_reason": profile["cn_block_reason"],
            "required_documents": [],
        }

    status = profile["cn_category"]
    return {
        "license_jurisdiction": "CN",
        "allowed": True,
        "is_redline_blocked": False,
        "eligibility_status": status,
        "eligibility_summary": profile["cn_eligibility_summary"],
        "block_reason": None,
        "required_documents": list(profile["cn_required_documents"]),
    }


def _evaluate_non_cn_pair(license_code: str, dest_code: str, profile: dict[str, Any]) -> dict[str, Any]:
    if license_code in EU_EEA_CH_JURISDICTIONS and dest_code in EU_EEA_CH_JURISDICTIONS:
        return {
            "license_jurisdiction": license_code,
            "allowed": True,
            "is_redline_blocked": False,
            "eligibility_status": "bilateral_mutual_recognition",
            "eligibility_summary": (
                f"{license_code} 与 {dest_code} 属于欧洲经济区/瑞士驾照互认体系，凭有效驾照原件即可短期合法驾驶。"
            ),
            "block_reason": None,
            "required_documents": [
                f"{license_code} 有效驾驶证原件",
                "有效护照或欧洲身份证件",
                "主驾驶人名下实体国际信用卡",
            ],
        }

    if {license_code, dest_code} == {"HK", "MO"}:
        return {
            "license_jurisdiction": license_code,
            "allowed": True,
            "is_redline_blocked": False,
            "eligibility_status": "bilateral_mutual_recognition",
            "eligibility_summary": f"香港与澳门特别行政区互认访客短期驾驶资格，持 {license_code} 有效驾照原件可按规在 {dest_code} 驾驶。",
            "block_reason": None,
            "required_documents": [
                f"{license_code} 有效驾驶证原件",
                "有效出入境证件",
                "主驾驶人名下实体信用卡",
            ],
        }

    if dest_code == "JP":
        if license_code in GENEVA_1949_PARTIES:
            return {
                "license_jurisdiction": license_code,
                "allowed": True,
                "is_redline_blocked": False,
                "eligibility_status": "idp_required",
                "eligibility_summary": (
                    f"{license_code} 适用《1949年日内瓦道路交通公约》，须持发证地签发的合法 1949 公约国际驾照（IDP）"
                    "配合驾照原件与护照在日本短期合法自驾（入境起最长 1 年）。"
                ),
                "block_reason": None,
                "required_documents": [
                    f"{license_code} 有效驾驶证原件",
                    f"由 {license_code} 主管机构签发的 1949 年日内瓦公约格式国际驾照（IDP）原件",
                    "有效护照（含日本入境许可记录）",
                    "主驾驶人名下实体国际信用卡",
                ],
            }
        if license_code in JP_JAF_TRANSLATION_JURISDICTIONS:
            return {
                "license_jurisdiction": license_code,
                "allowed": True,
                "is_redline_blocked": False,
                "eligibility_status": "unilateral_conditional",
                "eligibility_summary": (
                    f"{license_code} 驾照持有人在日本可凭原件配合 JAF 官方日文译本及护照合法短期驾驶（入境起最长 1 年）。"
                ),
                "block_reason": None,
                "required_documents": [
                    f"{license_code} 有效驾驶证原件",
                    "日本自动车联盟（JAF）或官方指定机构出具的正式日文翻译件",
                    "有效护照（含日本入境许可记录）",
                    "主驾驶人名下实体国际信用卡",
                ],
            }

    if dest_code == "KR" and license_code in (GENEVA_1949_PARTIES | VIENNA_1968_PARTIES | {"TW"}):
        return {
            "license_jurisdiction": license_code,
            "allowed": True,
            "is_redline_blocked": False,
            "eligibility_status": "idp_required",
            "eligibility_summary": (
                f"{license_code} 驾照持有人须持合法 1949/1968 公约或互认国际驾照（IDP）配合驾照原件及护照在韩国合法短期自驾。"
            ),
            "block_reason": None,
            "required_documents": [
                f"{license_code} 有效驾驶证原件",
                f"由 {license_code} 主管机构签发的合法 1949/1968 公约国际驾照（IDP）原件",
                "有效护照",
                "主驾驶人名下实体国际信用卡",
            ],
        }

    if dest_code == "TW":
        if license_code == "JP":
            return {
                "license_jurisdiction": license_code,
                "allowed": True,
                "is_redline_blocked": False,
                "eligibility_status": "unilateral_conditional",
                "eligibility_summary": "日本驾照持有人凭原件配合 JAF 官方中文译本及护照可在台湾短期互惠驾车。",
                "block_reason": None,
                "required_documents": [
                    "JP 有效驾驶证原件",
                    "JAF 或官方指定机构出具的正式中文译本",
                    "有效护照",
                    "主驾驶人名下实体国际信用卡",
                ],
            }
        if license_code in (GENEVA_1949_PARTIES | VIENNA_1968_PARTIES):
            return {
                "license_jurisdiction": license_code,
                "allowed": True,
                "is_redline_blocked": False,
                "eligibility_status": "idp_required",
                "eligibility_summary": (
                    f"{license_code} 驾照持有人须持合法互惠国际驾照（IDP）配合驾照原件与护照在中国台湾短期自驾（超 30 天须办理签证登记）。"
                ),
                "block_reason": None,
                "required_documents": [
                    f"{license_code} 有效驾驶证原件",
                    f"由 {license_code} 主管机构签发的合法国际驾照（IDP）原件",
                    "有效护照及入境证件",
                    "主驾驶人名下实体国际信用卡",
                ],
            }

    if license_code in (GENEVA_1949_PARTIES | VIENNA_1968_PARTIES):
        if dest_code in CONVENTION_IDP_REQUIRED_DESTINATIONS:
            return {
                "license_jurisdiction": license_code,
                "allowed": True,
                "is_redline_blocked": False,
                "eligibility_status": "idp_required",
                "eligibility_summary": (
                    f"{license_code} 为道路交通公约缔约方，前往 {dest_code}（{profile['jurisdiction_name']}）"
                    "建议/须持发证地签发的合法国际驾照（IDP）配合驾照原件与护照短期驾驶。"
                ),
                "block_reason": None,
                "required_documents": [
                    f"{license_code} 有效驾驶证原件",
                    f"由 {license_code} 主管机构签发的合法国际驾照（IDP）原件",
                    "有效护照",
                    "主驾驶人名下实体国际信用卡",
                ],
            }
        return {
            "license_jurisdiction": license_code,
            "allowed": True,
            "is_redline_blocked": False,
            "eligibility_status": "unilateral_conditional",
            "eligibility_summary": (
                f"{license_code} 驾照持有人可在 {dest_code}（{profile['jurisdiction_name']}）短期合法驾驶，"
                "若驾照非当地官方语言或拉丁字母印制，须附合法国际驾照（IDP）或官方认证翻译件。"
            ),
            "block_reason": None,
            "required_documents": [
                f"{license_code} 有效驾驶证原件",
                "合法国际驾照（IDP）或官方认可翻译件（非拉丁字母/非当地语言驾照必备）",
                "有效护照",
                "主驾驶人名下实体国际信用卡",
            ],
        }

    return {
        "license_jurisdiction": license_code,
        "allowed": True,
        "is_redline_blocked": False,
        "eligibility_status": "unverified_requires_check",
        "eligibility_summary": f"需向 {dest_code} 官方交通门户核验 {license_code} 驾照的公约或单边认可条件。",
        "block_reason": None,
        "required_documents": [
            f"{license_code} 有效驾驶证原件",
            "目的地官方要求的国际驾照（IDP）或经官方认证翻译件（行前核验）",
            "有效护照",
            "主驾驶人名下实体国际信用卡",
        ],
    }


def _evaluate_local_license_pair(license_code: str) -> dict[str, Any]:
    return {
        "license_jurisdiction": license_code,
        "allowed": True,
        "is_redline_blocked": False,
        "eligibility_status": "unilateral_conditional",
        "eligibility_summary": f"持目的地本地有效驾照（{license_code}）可直接合法驾驶。",
        "block_reason": None,
        "required_documents": [
            f"{license_code} 有效驾驶证原件",
            "有效护照或当地法定身份证件",
            "主驾驶人名下实体国际信用卡（用于租车押金预授权）",
        ],
    }


def _evaluate_single_pair(license_code: str, dest_code: str, profile: dict[str, Any]) -> dict[str, Any]:
    if license_code == dest_code:
        return _evaluate_local_license_pair(license_code)
    if license_code == "CN":
        return _evaluate_cn_pair(dest_code, profile)
    return _evaluate_non_cn_pair(license_code, dest_code, profile)


def _build_unlisted_profile(dest_code: str) -> dict[str, Any]:
    is_vignette = dest_code in MANDATORY_VIGNETTE_JURISDICTIONS
    if is_vignette:
        toll_system = {
            "schemes": ["vignette"],
            "summary": f"{dest_code} 属于已知强制高速公路通票（Vignette / 电子高速贴）法域，驶入收费高速前须提前购买对应期限高速贴。",
            "payment_guidance": f"进入 {dest_code} 收费高速公路前，请通过目的地官方高速通票网站或边境指定站点完成车牌绑定与购票，并留存电子收据。",
        }
    else:
        toll_system = {
            "schemes": [],
            "summary": f"{dest_code} 尚未收录于内置过路费规则表，行前请核验当地是否实行高速公路贴（Vignette）、无现金电子收费或人工收费站。",
            "payment_guidance": "取车前请与租车门店及目的地官方交通部门核实高速缴费方式，避免误闯无现金电子车道产生逾期罚金。",
        }

    return {
        "jurisdiction": dest_code,
        "jurisdiction_name": dest_code,
        "traffic_side": traffic_side_for_jurisdiction(dest_code),
        "speed_unit": speed_unit_for_jurisdiction(dest_code),
        "toll_system": toll_system,
        "restricted_zones": get_restricted_zones(dest_code),
        "parking_rules_summary": f"{dest_code} 尚未收录于内置停车细则，行前请向入住酒店及目的地官方交通门户核验市区停车规则与费用。",
        "ev_charging_guidance": f"{dest_code} 尚未收录于内置补能细则，若租赁纯电车，行前请核实当地直流快充接口标准、主流充电 App 及支付方式。",
        "official_portal_url": None,
        "official_portal_name": None,
        "official_portal_guidance": (
            f"法域 {dest_code} 尚未收录于内置自驾规则注册表；请行前核验目的地官方交通/交管部门（.gov/.go.*/官方交通署）网站、"
            "中国领事服务网（https://cs.mfa.gov.cn/）及目标租车门店书面取车条款，严禁凭非官方攻略直接推定合规。"
        ),
    }


def _evaluate_unlisted_pair(license_code: str, dest_code: str) -> dict[str, Any]:
    return {
        "license_jurisdiction": license_code,
        "allowed": True,
        "is_redline_blocked": False,
        "eligibility_status": "unverified_requires_check",
        "eligibility_summary": (
            f"法域 {dest_code} 未收录于内置自驾注册表，不自动阻断；须行前向 {dest_code} 官方交通门户、"
            "使领馆/领事服务网及租车公司核验持证合法性（是否认可本国驾照+官方翻译件或强制要求 1949/1968 公约 IDP）。"
        ),
        "block_reason": None,
        "required_documents": [
            f"{license_code} 有效驾驶证原件",
            f"行前按 {dest_code} 官方交通部门及租车门店要求备齐官方认可翻译件或合法国际驾照（IDP）",
            "有效护照及目的地入境证件",
            "主驾驶人名下实体国际信用卡（用于租车押金预授权）",
        ],
    }


def _select_best_license_evaluation(evaluated: list[dict[str, Any]]) -> dict[str, Any]:
    allowed = [item for item in evaluated if item["allowed"]]
    pool = allowed if allowed else evaluated
    return max(pool, key=lambda item: _STATUS_PRIORITY.get(item["eligibility_status"], 0))


def evaluate_driving_eligibility(
    license_jurisdictions: str | Iterable[str],
    destination_jurisdiction: str,
) -> dict[str, Any]:
    """Evaluate driving legality and metadata for `(license_jurisdictions, destination_jurisdiction)`."""
    licenses = _normalize_licenses(license_jurisdictions)
    dest_code = validate_jurisdiction(destination_jurisdiction)
    registered_profile = JURISDICTION_PROFILES.get(dest_code)
    is_registered = registered_profile is not None
    profile = registered_profile if is_registered else _build_unlisted_profile(dest_code)

    evaluated: list[dict[str, Any]] = []
    for lic in licenses:
        if lic == dest_code:
            evaluated.append(_evaluate_local_license_pair(lic))
        elif is_registered:
            evaluated.append(_evaluate_single_pair(lic, dest_code, profile))
        else:
            evaluated.append(_evaluate_unlisted_pair(lic, dest_code))

    chosen = _select_best_license_evaluation(evaluated)
    blocked_licenses = [item["license_jurisdiction"] for item in evaluated if item["is_redline_blocked"]]
    basis_for_side = chosen["license_jurisdiction"] if chosen["allowed"] else licenses[0]
    portal_guidance = profile.get("official_portal_guidance") or (
        f"请于出发前访问 {profile['official_portal_name']}（{profile['official_portal_url']}）复核最新交规与驾照认可要求。"
    )

    return {
        "schema_version": SCHEMA_VERSION,
        "destination": dest_code,
        "jurisdiction": dest_code,
        "jurisdiction_name": profile["jurisdiction_name"],
        "is_registered": is_registered,
        "declared_licenses": licenses,
        "license_basis": chosen["license_jurisdiction"] if chosen["allowed"] else None,
        "blocked_licenses": blocked_licenses,
        "allowed": chosen["allowed"],
        "is_redline_blocked": chosen["is_redline_blocked"],
        "eligibility_status": chosen["eligibility_status"],
        "eligibility_summary": chosen["eligibility_summary"],
        "block_reason": chosen["block_reason"],
        "required_documents": list(chosen["required_documents"]),
        "traffic_side": profile["traffic_side"],
        "speed_unit": profile["speed_unit"],
        "traffic_side_switch_from_license": is_traffic_side_switch(basis_for_side, dest_code),
        "mandatory_vignette": is_mandatory_vignette_jurisdiction(dest_code),
        "toll_system": copy.deepcopy(profile["toll_system"]),
        "restricted_zones": copy.deepcopy(profile["restricted_zones"]),
        "parking_rules_summary": profile["parking_rules_summary"],
        "ev_charging_guidance": profile["ev_charging_guidance"],
        "official_portal_url": profile["official_portal_url"],
        "official_portal_name": profile["official_portal_name"],
        "official_portal_guidance": portal_guidance,
        "recheck_before_departure": True,
        "recheck_notice": DEFAULT_RECHECK_NOTICE,
        "evaluated_licenses": evaluated,
    }


def evaluate_route_driving(
    license_jurisdictions: str | Iterable[str],
    destination_jurisdictions: str | Iterable[str],
    *,
    origin_jurisdiction: str | None = None,
) -> dict[str, Any]:
    """Evaluate driving eligibility and Driving Advisory guardrails across one or more route destinations."""
    licenses = _normalize_licenses(license_jurisdictions)
    destinations = _normalize_jurisdiction_list(destination_jurisdictions, label="destination")
    origin_code = validate_jurisdiction(origin_jurisdiction) if origin_jurisdiction else None

    per_dest = [evaluate_driving_eligibility(licenses, dest) for dest in destinations]
    blocked_destinations = [item["destination"] for item in per_dest if item["is_redline_blocked"]]
    vignette_required = [item["destination"] for item in per_dest if item["mandatory_vignette"]]
    restricted_zones = [
        item["destination"] for item in per_dest if item["restricted_zones"].get("has_zones")
    ]

    traffic_side_switches: list[dict[str, str]] = []
    for item in per_dest:
        base_jur = origin_code or item["license_basis"] or licenses[0]
        from_side = traffic_side_for_jurisdiction(base_jur)
        to_side = item["traffic_side"]
        if from_side != to_side:
            traffic_side_switches.append(
                {
                    "from_jurisdiction": base_jur,
                    "to_jurisdiction": item["destination"],
                    "from_side": from_side,
                    "to_side": to_side,
                }
            )

    return {
        "schema_version": SCHEMA_VERSION,
        "declared_licenses": licenses,
        "origin_jurisdiction": origin_code,
        "allowed": len(blocked_destinations) == 0,
        "is_redline_blocked": len(blocked_destinations) > 0,
        "blocked_destinations": blocked_destinations,
        "vignette_required_jurisdictions": vignette_required,
        "restricted_zone_jurisdictions": restricted_zones,
        "traffic_side_switches": traffic_side_switches,
        "destinations": per_dest,
    }


def list_jurisdictions(
    *,
    category: str | None = None,
    traffic_side: str | None = None,
    vignette_only: bool = False,
) -> dict[str, Any]:
    """List registered overseas driving jurisdictions with optional filters."""
    side_filter = traffic_side.strip().upper() if traffic_side else None
    if side_filter and side_filter not in TRAFFIC_SIDES:
        raise ValueError(f"invalid traffic_side {traffic_side!r}; expected one of {TRAFFIC_SIDES}")

    items: list[dict[str, Any]] = []
    for code in sorted(JURISDICTION_PROFILES):
        profile = JURISDICTION_PROFILES[code]
        if category and profile["cn_category"] != category:
            continue
        if side_filter and profile["traffic_side"] != side_filter:
            continue
        if vignette_only and not is_mandatory_vignette_jurisdiction(code):
            continue
        items.append(
            {
                "jurisdiction": code,
                "jurisdiction_name": profile["jurisdiction_name"],
                "cn_category": profile["cn_category"],
                "traffic_side": profile["traffic_side"],
                "speed_unit": profile["speed_unit"],
                "mandatory_vignette": is_mandatory_vignette_jurisdiction(code),
                "has_restricted_zones": bool(profile["restricted_zones"]["has_zones"]),
                "toll_schemes": list(profile["toll_system"]["schemes"]),
                "official_portal_url": profile["official_portal_url"],
                "official_portal_name": profile["official_portal_name"],
            }
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "filters": {
            "category": category,
            "traffic_side": side_filter,
            "vignette_only": bool(vignette_only),
        },
        "jurisdictions": items,
        "cn_redline_destinations": sorted(CN_REDLINE_DESTINATIONS),
        "cn_bilateral_mutual_recognition": sorted(CN_BILATERAL_MUTUAL_RECOGNITION),
        "cn_unilateral_high_freq": sorted(CN_UNILATERAL_HIGH_FREQ),
        "mandatory_vignette_jurisdictions": sorted(MANDATORY_VIGNETTE_JURISDICTIONS),
        "lht_jurisdictions": sorted(LHT_JURISDICTIONS),
    }


def _format_list_text(payload: dict[str, Any]) -> str:
    lines = [f"Registered overseas driving jurisdictions ({len(payload['jurisdictions'])}):"]
    for item in payload["jurisdictions"]:
        flags = []
        if item["mandatory_vignette"]:
            flags.append("vignette")
        if item["has_restricted_zones"]:
            flags.append("restricted_zones")
        flag_txt = f" [{', '.join(flags)}]" if flags else ""
        lines.append(
            f"  - {item['jurisdiction']} ({item['jurisdiction_name']}) | cn={item['cn_category']} | "
            f"{item['traffic_side']} {item['speed_unit']}{flag_txt} | {item['official_portal_url']}"
        )
    lines.append(f"\nCN hard-redline destinations: {', '.join(payload['cn_redline_destinations'])}")
    lines.append(
        f"Mandatory vignette jurisdictions: {', '.join(payload['mandatory_vignette_jurisdictions'])}"
    )
    return "\n".join(lines)


def _format_single_text(result: dict[str, Any]) -> str:
    status_label = "REDLINE_BLOCKED" if result["is_redline_blocked"] else "ALLOWED"
    basis = result["license_basis"] or "<none>"
    lines = [
        f"{','.join(result['declared_licenses'])} -> {result['destination']} "
        f"({result['jurisdiction_name']}): {status_label} "
        f"[status={result['eligibility_status']}, license_basis={basis}]",
        f"  road: {result['traffic_side']} | {result['speed_unit']} | "
        f"vignette={result['mandatory_vignette']} | restricted_zones={result['restricted_zones']['has_zones']}",
    ]
    if result["block_reason"]:
        lines.append(f"  block_reason: {result['block_reason']}")
    else:
        lines.append(f"  summary: {result['eligibility_summary']}")
    if result["required_documents"]:
        lines.append(f"  required_documents: {'; '.join(result['required_documents'])}")
    if result["official_portal_url"]:
        lines.append(f"  official_portal: {result['official_portal_url']}")
    else:
        lines.append(f"  official_portal_guidance: {result['official_portal_guidance']}")
    return "\n".join(lines)


def _format_route_text(route: dict[str, Any]) -> str:
    status_label = "REDLINE_BLOCKED" if route["is_redline_blocked"] else "ALLOWED"
    dest_codes = ", ".join(item["destination"] for item in route["destinations"])
    lines = [
        f"Route driving check ({','.join(route['declared_licenses'])} -> {dest_codes}): {status_label}",
        f"  vignette_required: {', '.join(route['vignette_required_jurisdictions']) or 'none'}",
        f"  restricted_zones: {', '.join(route['restricted_zone_jurisdictions']) or 'none'}",
        f"  traffic_side_switches: {len(route['traffic_side_switches'])}",
    ]
    for item in route["destinations"]:
        lines.append(_format_single_text(item))
    return "\n".join(lines)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="list registered overseas driving jurisdictions")
    parser.add_argument(
        "--license",
        action="append",
        metavar="JUR",
        help="driver license ISO-3166-1 alpha-2 code (repeatable or comma-separated, e.g. CN,HK)",
    )
    parser.add_argument(
        "--destination",
        action="append",
        metavar="JUR",
        help="destination ISO-3166-1 alpha-2 code (repeatable or comma-separated, e.g. FR,CH,IT)",
    )
    parser.add_argument(
        "--origin",
        metavar="JUR",
        help="optional trip origin ISO-3166-1 alpha-2 code for traffic-side switch detection",
    )
    parser.add_argument(
        "--category",
        choices=["redline_blocked", "bilateral_mutual_recognition", "unilateral_conditional"],
        help="filter --list by CN eligibility category",
    )
    parser.add_argument(
        "--traffic-side",
        choices=list(TRAFFIC_SIDES),
        help="filter --list by traffic side (LHT or RHT)",
    )
    parser.add_argument(
        "--vignette-only",
        action="store_true",
        help="filter --list to jurisdictions requiring a mandatory motorway vignette",
    )
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.list:
        if args.license or args.destination:
            parser.error("--list cannot be combined with --license or --destination")
        payload = list_jurisdictions(
            category=args.category,
            traffic_side=args.traffic_side,
            vignette_only=args.vignette_only,
        )
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(_format_list_text(payload))
        return 0

    if not args.license or not args.destination:
        parser.error("provide either --list or both --license and --destination")

    try:
        destinations = _normalize_jurisdiction_list(args.destination, label="destination")
        if len(destinations) == 1:
            result = evaluate_driving_eligibility(args.license, destinations[0])
            if args.origin:
                origin_code = validate_jurisdiction(args.origin)
                result["origin_jurisdiction"] = origin_code
                result["traffic_side_switch_from_origin"] = is_traffic_side_switch(
                    origin_code, destinations[0]
                )
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print(_format_single_text(result))
            return 0 if result["allowed"] else 1

        route = evaluate_route_driving(
            args.license,
            destinations,
            origin_jurisdiction=args.origin,
        )
        if args.json:
            print(json.dumps(route, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(_format_route_text(route))
        return 0 if route["allowed"] else 1
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
