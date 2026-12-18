"""TDD regression tests for PDF v2 hybrid layout, deterministic pre-pagination, and dual-engine 1:1 parity."""

from __future__ import annotations

import copy
import json
import re
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any

from tests.helpers import (
    FIXTURES_DIR,
    PY,
    count_pdf_pages,
    ensure_chrome_or_skip,
    extract_footers as _extract_footers,
    extract_sections as _extract_sections,
    run_cli,
)
from tests.test_validation_core import make_clean_v2_bundle

MILESTONE = "m1"


def _merge_cost_and_energy(bundle: dict[str, Any], tmpdir: Path, name: str = "bundle") -> Path:
    raw_path = tmpdir / f"{name}_raw.json"
    cost_path = tmpdir / f"{name}_cost.json"
    full_path = tmpdir / f"{name}_full.json"
    raw_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    run_cli([PY, "scripts/cost_compare.py", str(raw_path), "--merge", "-o", str(cost_path)])
    run_cli([PY, "scripts/refuel_charge_planner.py", str(cost_path), "--merge", "-o", str(full_path)])
    return full_path


def _render_simple(
    bundle_path: Path,
    tmpdir: Path,
    prefix: str,
    *,
    skip_validation: bool = False,
) -> tuple[str, Path, int]:
    html_path = tmpdir / f"{prefix}.html"
    simple_pdf = tmpdir / f"{prefix}_simple.pdf"
    extra = ["--skip-validation"] if skip_validation else []
    run_cli(
        [
            PY,
            "scripts/render_pdf.py",
            str(bundle_path),
            str(simple_pdf),
            "--html-output",
            str(html_path),
            "--pdf-engine",
            "simple",
            *extra,
        ]
    )
    html_text = html_path.read_text(encoding="utf-8")
    simple_bytes = simple_pdf.read_bytes()
    assert simple_bytes.startswith(b"%PDF")
    simple_pages = count_pdf_pages(simple_bytes)
    return html_text, simple_pdf, simple_pages


def _make_pure_mainland_5_section_v2_bundle() -> dict[str, Any]:
    """Pure Mainland China v2 bundle with <= 6 non-zero components on the primary option (folds to 5 sections)."""
    bundle = make_clean_v2_bundle()
    bundle["cost_inputs"] = {
        "local_transit_per_day": {"amount": "180", "currency": "CNY"},
        "meal_per_person_day": {"amount": "180", "currency": "CNY"},
    }
    return bundle


def _make_overflow_mutated_bundle() -> dict[str, Any]:
    """Programmatically mutated bundle triggering every overflow pagination threshold simultaneously."""
    bundle = make_clean_v2_bundle()

    # 1. > 4 applicable options (6 applicable + 1 not_applicable)
    base_opt = copy.deepcopy(bundle["transport_options"][1])
    for extra_i in range(1, 5):
        opt_copy = copy.deepcopy(base_opt)
        opt_copy["id"] = f"flight_transit_alt_{extra_i}"
        opt_copy["name"] = f"直飞 + 备选当地交通 {extra_i}"
        bundle["transport_options"].append(opt_copy)

    # 2. > 5 hotels (7 hotels -> >= 2 pages, each <= 5 rows)
    base_hotel = copy.deepcopy(bundle["hotels"][0])
    for h_i in range(2, 8):
        h_copy = copy.deepcopy(base_hotel)
        h_copy["id"] = f"hotel-yalong-{h_i:02d}"
        h_copy["name"] = f"亚龙湾精选度假酒店 {h_i} 号"
        h_copy["address"] = f"三亚市吉阳区亚龙湾旅游度假区滨海大道 {h_i}00 号（附带免费地下停车场）"
        bundle["hotels"].append(h_copy)

    # 3. Extreme-dense Day 2 (16 long timeline items + 5 verbose food items + 8 long notes -> D2 + D2 (续))
    day2 = bundle["daily_plans"][1]
    day2["timeline"] = [
        {
            "time": f"{7 + idx // 2:02d}:{(idx % 2) * 30:02d}",
            "kind": ["sightseeing", "meal", "practical", "free_time"][idx % 4],
            "activity": (
                f"第 {idx + 1} 项高密度深度游览与实地打卡体验：沿亚龙湾森林步道步行观景、"
                "拍摄全海景玻璃栈道并预留充分休息补水时间与讲解互动环节。"
            ),
            "source_id": "src-amap-route-d2",
        }
        for idx in range(16)
    ]
    day2["food_recommendations"] = [
        {
            "name": f"三亚海鲜与椰子鸡特色老店 {f_i}",
            "category": "海南本地风味菜系",
            "area_or_address": f"三亚市吉阳区亚龙湾商业中心第 {f_i} 街区临海步行街",
            "reason": f"第 {f_i} 家口碑推荐餐厅，食材新鲜明码标价，适合家庭同行并在游览后就近用餐。",
            "price_hint": {"min": "85", "max": "150", "currency": "CNY"},
            "source_id": "src-food-sanya",
        }
        for f_i in range(1, 6)
    ]
    day2["notes"] = [
        f"第 {n_i} 条当日深度注意事项：热带海滨紫外线较强，请携带防晒霜、防蚊喷雾与足量饮用水，并提前确认景区观光车末班发车时刻。"
        for n_i in range(1, 9)
    ]

    # 4. > 4 Travel Prep advisories (3 entry + 2 driving = 5 -> split into 2 pages)
    bundle["travel_prep"] = {
        "entry_advisories": [
            {
                "title": f"目的地入境与签证核验 {e_i}",
                "passport_basis": "CN 护照",
                "policy_summary": f"第 {e_i} 条入境核验说明：需提前核验签证有效期、停留天数与回程机票预订单。",
                "official_portal_url": f"https://example.gov/entry-{e_i}",
            }
            for e_i in range(1, 4)
        ],
        "driving_advisories": [
            {
                "jurisdiction": j_code,
                "jurisdiction_name": j_name,
                "traffic_side": "RHT",
                "speed_unit": "km/h",
                "eligibility_status": "permitted_with_translation",
                "required_documents": ["中国驾照原件", "官方认证译本", "主驾驶人国际信用卡"],
                "toll_system": {"summary": "高速通行贴/电子收费核验"},
                "restricted_zones": {"summary": "历史城区限行区 (ZTL) 需提前规避"},
                "official_portal_url": f"https://example.gov/drive-{j_code.lower()}",
            }
            for j_code, j_name in (("CH", "瑞士"), ("IT", "意大利"))
        ],
        "practical_essentials": {
            "payments": "Visa/Mastercard 信用卡广泛受理，备少量现金。",
            "connectivity": "行前开通国际漫游或购买当地 eSIM 流量包。",
            "power_and_plugs": "欧标/瑞标电源插头，需携带多功能转换插头。",
            "emergency_and_local_rules": "欧盟通用紧急报警电话 112，注意周日商铺营业时间。",
        },
        "disclaimer": "以上入境与自驾政策仅供参考，出发前请以官方使领馆和承运航司最新通知为准。",
    }

    # 5. Multi-page Risk Appendix (18 verbose risks + inspiration_notes)
    for r_i in range(1, 19):
        bundle["risks"].append(
            {
                "code": f"overflow_risk_{r_i:02d}",
                "severity": ["high", "medium", "low", "info"][r_i % 4],
                "title": f"第 {r_i} 项行程专项风险与预案提示",
                "details": (
                    f"第 {r_i} 条详细风险评估说明：假期高峰期机场安检、高速路段及热门景区可能出现排队延误，"
                    "建议提前 30 分钟抵达枢纽并保留室内备选方案以应对突发性天气变化。"
                ),
            }
        )
    bundle["inspiration_notes"] = [
        {
            "id": "insp-sanya-01",
            "theme": "热带海滨观景路线灵感",
            "summary": "游记建议清晨前往太阳湾盘山公路观景台，避开午后强日照并顺路串联亚龙湾海滩。",
            "source_id": "src-amap-route-d2",
            "verified_source_ids": ["src-amap-route-d2"],
        }
    ]

    # 6. Multi-page Source Index (26+ sources including Open-Meteo + Geoapify legal attributions)
    bundle["sources"].append(
        {
            "id": "src-geoapify-poi-extra",
            "provider": "Geoapify",
            "provider_id": "geoapify",
            "label": "Supplemental POI reference",
            "retrieved_at": "2026-09-20T10:00:00+08:00",
            "details": "Supplemental POI lookup with OSM attribution.",
        }
    )
    for s_i in range(1, 22):
        bundle["sources"].append(
            {
                "id": f"src-overflow-audit-{s_i:02d}",
                "provider": "Amap MCP",
                "label": f"亚龙湾周边路线与景点核验记录 {s_i:02d}",
                "retrieved_at": "2026-09-20T10:00:00+08:00",
                "details": f"第 {s_i} 条高德路径与 POI 核验明细，含营业时间、停车场入口坐标及步行接驳耗时说明。",
            }
        )

    return bundle


class TestPdfV2DomesticAndV1AutoFold(unittest.TestCase):
    def test_v1_bundle_folds_to_standard_5_section_hybrid_layout_with_zero_overseas_leakage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            cost_bundle = tmpdir / "v1_with_cost.json"
            run_cli(
                [
                    PY,
                    "scripts/cost_compare.py",
                    str(FIXTURES_DIR / "sample_mcp_bundle.json"),
                    "--merge",
                    "-o",
                    str(cost_bundle),
                ]
            )
            html_text, _pdf, total_pages = _render_simple(cost_bundle, tmpdir, "v1")

            self.assertIn('<html lang="zh-CN">', html_text)
            for font in ("Noto Sans CJK SC", "Noto Sans CJK TC", "Noto Sans CJK JP", "Noto Sans CJK KR"):
                self.assertIn(font, html_text)

            sections = _extract_sections(html_text)
            self.assertEqual(total_pages, len(sections))
            section_ids = [pid for pid, _, _ in sections]
            section_classes = [cls for _, cls, _ in sections]

            # Exact 5-section order: Overview -> Costs (no Page 2b) -> Daily Plans -> Hotels (no Page 4.5) -> Risks -> Sources
            self.assertEqual(section_ids[0], "overview")
            self.assertTrue(section_ids[1].startswith("costs"))
            self.assertNotIn("costs-ledger", section_ids)
            self.assertFalse(any("travel-prep" in cls for cls in section_classes))
            self.assertTrue(any("daily" in cls for cls in section_classes))
            self.assertTrue(any("hotels" in cls for cls in section_classes))
            self.assertTrue(any("appendix" in cls for cls in section_classes))
            self.assertTrue(any("source-index" in cls for cls in section_classes))

            # Unified footer "第 X / Y 页" on every page
            self.assertEqual(_extract_footers(html_text), [f"第 {idx} / {total_pages} 页" for idx in range(1, total_pages + 1)])

            # Zero overseas/FX/TZ/Page 4.5 leakage
            self.assertNotIn("当地原文与地址", html_text)
            self.assertNotIn("当地原文名与导航地址", html_text)
            self.assertNotIn("FX Snapshot", html_text)
            self.assertNotIn("出发前跨境核对清单", html_text)
            self.assertNotIn("Asia/Shanghai", html_text)
            # Preserves v1 inspiration_notes and does not fabricate Open-Meteo attribution
            self.assertIn("Scenic route inspiration", html_text)
            self.assertNotIn("Open-Meteo", html_text)

    def test_pure_mainland_v2_bundle_le_6_components_folds_to_5_sections_with_zero_overseas_leakage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = _make_pure_mainland_5_section_v2_bundle()
            full_path = _merge_cost_and_energy(bundle, tmpdir, "mainland5")
            merged_data = json.loads(full_path.read_text(encoding="utf-8"))
            reco_id = merged_data["cost_comparison"]["recommended_option_id"]
            reco_opt = next(o for o in merged_data["cost_comparison"]["options"] if o["option_id"] == reco_id)
            self.assertLessEqual(len(reco_opt["components"]), 6)

            html_text, _pdf, total_pages = _render_simple(full_path, tmpdir, "mainland5")

            sections = _extract_sections(html_text)
            self.assertEqual(total_pages, len(sections))
            section_ids = [pid for pid, _, _ in sections]
            section_classes = [cls for _, cls, _ in sections]

            self.assertEqual(section_ids[0], "overview")
            self.assertTrue(section_ids[1].startswith("costs"))
            self.assertNotIn("costs-ledger", section_ids)
            self.assertFalse(any("travel-prep" in cls for cls in section_classes))

            self.assertEqual(_extract_footers(html_text), [f"第 {idx} / {total_pages} 页" for idx in range(1, total_pages + 1)])

            self.assertNotIn("当地原文与地址", html_text)
            self.assertNotIn("当地原文名与导航地址", html_text)
            self.assertNotIn("FX Snapshot", html_text)
            self.assertNotIn("参考汇率", html_text)
            self.assertNotIn("出发前跨境核对清单", html_text)
            self.assertNotIn("Asia/Shanghai", html_text)

            # Uses Open-Meteo weather -> MUST display CC BY 4.0 legal attribution
            self.assertIn("Open-Meteo", html_text)
            self.assertIn("CC BY 4.0", html_text)

            # Rental final day (Day 3) displays return-refuel reminder
            day3_html = next(body for pid, _, body in sections if pid == "day-3")
            self.assertTrue("还车" in day3_html and ("满油" in day3_html or "补能" in day3_html))


class TestPdfV2Page2bLedgerAndBlockedIncomplete(unittest.TestCase):
    def test_gt_6_components_domestic_triggers_page_2b_and_reconciles_exact_sum(self) -> None:
        import render_pdf

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = make_clean_v2_bundle()  # > 6 non-zero components
            full_path = _merge_cost_and_energy(bundle, tmpdir, "gt6")
            merged = json.loads(full_path.read_text(encoding="utf-8"))
            reco_id = merged["cost_comparison"]["recommended_option_id"]
            reco_opt = next(o for o in merged["cost_comparison"]["options"] if o["option_id"] == reco_id)
            self.assertGreater(len(reco_opt["components"]), 6)

            doc = render_pdf.plan_document(merged)
            self.assertTrue(doc.gates.need_ledger)
            self.assertFalse(doc.gates.has_fx)
            self.assertEqual([p.page_id for p in doc.pages_of("ledger")], ["costs-ledger"])
            self.assertIsNotNone(doc.ledger)
            assert doc.ledger is not None
            self.assertEqual(len(doc.ledger.rows), len(reco_opt["components"]))
            self.assertEqual(sum((r.amount for r in doc.ledger.rows), Decimal("0")), doc.ledger.components_sum)
            self.assertEqual(doc.ledger.components_sum, doc.ledger.total)
            self.assertEqual(doc.ledger.total, Decimal(reco_opt["total"]))

            html_text, _pdf, total_pages = _render_simple(full_path, tmpdir, "gt6")
            sections = _extract_sections(html_text)
            self.assertEqual(total_pages, doc.total_pages)
            self.assertEqual(total_pages, len(sections))
            self.assertIn("costs-ledger", [pid for pid, _, _ in sections])

            ledger_html = next(body for pid, _, body in sections if pid == "costs-ledger")
            self.assertNotIn("FX Snapshot", ledger_html)
            self.assertNotIn("原始币种报价", ledger_html)
            self.assertIn(doc.ledger.formatted_total, ledger_html)
            self.assertEqual(tuple(_extract_footers(html_text)), doc.footers())

    def test_fx_multicurrency_triggers_page_2b_with_original_currencies_even_when_le_6_components(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = _make_pure_mainland_5_section_v2_bundle()
            bundle["trip"]["travel_regions"] = ["mainland_china", "overseas"]
            bundle["trip"]["border_crossing"] = {
                "type": "international",
                "from_jurisdiction": "CN",
                "to_jurisdiction": "IT",
                "override_reason": None,
            }
            bundle["trip"]["destinations"][0]["jurisdiction"] = "IT"
            bundle["trip"]["destinations"][0]["timezone"] = "Europe/Rome"
            bundle["trip"]["destinations"][0]["local_name"] = "Milano"
            bundle["fx_rates"] = [
                {
                    "base": "EUR",
                    "quote": "CNY",
                    "rate": "7.85",
                    "rate_date": "2026-09-25",
                    "source_id": "src-fx-ecb",
                }
            ]
            bundle["sources"].append(
                {
                    "id": "src-fx-ecb",
                    "provider": "Frankfurter (ECB)",
                    "label": "EUR/CNY FX snapshot",
                    "retrieved_at": "2026-09-25T09:00:00+08:00",
                    "details": "1 EUR = 7.85 CNY",
                }
            )
            bundle["hotels"][0]["nightly_rate"] = {"amount": "150", "currency": "EUR"}
            bundle["hotels"][0]["local_name"] = "Grand Hotel Milano"
            bundle["vehicles"][0]["rental_terms"]["daily_rate"] = {"amount": "65", "currency": "EUR"}
            bundle["vehicles"][0]["fuel_price_per_l"] = {"amount": "1.85", "currency": "EUR"}
            bundle["routes"][3]["fare"] = {"amount": "350", "currency": "EUR"}
            bundle["routes"][4]["fare"] = {"amount": "350", "currency": "EUR"}
            bundle["cost_inputs"] = {}

            raw_path = tmpdir / "fx_raw.json"
            cost_path = tmpdir / "fx_cost.json"
            raw_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            run_cli([PY, "scripts/cost_compare.py", str(raw_path), "--merge", "-o", str(cost_path)])
            merged = json.loads(cost_path.read_text(encoding="utf-8"))
            reco_id = merged["cost_comparison"]["recommended_option_id"]
            self.assertEqual(reco_id, "flight_rental")
            reco_opt = next(o for o in merged["cost_comparison"]["options"] if o["option_id"] == reco_id)
            self.assertLessEqual(len(reco_opt["components"]), 6)
            self.assertTrue(merged["cost_comparison"]["fx_rates_used"])

            import render_pdf

            doc = render_pdf.plan_document(merged)
            self.assertTrue(doc.gates.has_fx)
            self.assertTrue(doc.gates.need_ledger)
            self.assertIsNotNone(doc.ledger)
            assert doc.ledger is not None
            hotels_row = doc.ledger.row("hotels")
            rental_row = doc.ledger.row("rental")
            self.assertIsNotNone(hotels_row)
            self.assertIsNotNone(rental_row)
            assert hotels_row is not None and rental_row is not None
            self.assertEqual(hotels_row.original_amounts, ((Decimal("600.00"), "EUR"),))
            self.assertEqual(rental_row.original_amounts, ((Decimal("195.00"), "EUR"),))
            self.assertTrue(all(r.original_display != "—" for r in doc.ledger.rows))
            self.assertEqual(sum((r.amount for r in doc.ledger.rows), Decimal("0")), doc.ledger.components_sum)
            self.assertEqual(doc.ledger.components_sum, doc.ledger.total)
            self.assertEqual(doc.ledger.total, Decimal(reco_opt["total"]))

            html_text, _pdf, _pages = _render_simple(cost_path, tmpdir, "fx", skip_validation=True)
            sections = _extract_sections(html_text)
            self.assertIn("costs-ledger", [pid for pid, _, _ in sections])

            ledger_html = next(body for pid, _, body in sections if pid == "costs-ledger")
            self.assertIn("FX Snapshot", ledger_html)
            self.assertIn("1 EUR = 7.85 CNY", ledger_html)
            self.assertIn("EUR 600.00", ledger_html)
            self.assertIn("EUR 195.00", ledger_html)
            self.assertIn(doc.ledger.formatted_total, ledger_html)

    def test_blocked_incomplete_skips_page_2b_safely_and_displays_blocking_alert(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = make_clean_v2_bundle()
            bundle["tickets"][0]["taxes_included"] = None
            bundle["tickets"][0]["taxes_and_fees"] = None

            raw_path = tmpdir / "blocked_raw.json"
            cost_path = tmpdir / "blocked_cost.json"
            raw_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            run_cli([PY, "scripts/cost_compare.py", str(raw_path), "--merge", "-o", str(cost_path)])
            merged = json.loads(cost_path.read_text(encoding="utf-8"))
            self.assertIsNone(merged["cost_comparison"]["recommended_option_id"])
            self.assertEqual(merged["cost_comparison"]["recommendation_status"], "blocked_incomplete")

            html_text, _pdf, total_pages = _render_simple(cost_path, tmpdir, "blocked", skip_validation=True)
            sections = _extract_sections(html_text)
            section_ids = [pid for pid, _, _ in sections]

            self.assertNotIn("costs-ledger", section_ids)
            overview_html = next(body for pid, _, body in sections if pid == "overview")
            costs_html = next(body for pid, _, body in sections if pid.startswith("costs"))
            self.assertIn("blocked_incomplete", overview_html)
            self.assertIn("blocked_incomplete", costs_html)
            self.assertIn("不参与正式评分", costs_html)
            self.assertEqual(_extract_footers(html_text), [f"第 {i} / {total_pages} 页" for i in range(1, total_pages + 1)])


class TestPdfV2BoardingPassFlightHeaderStrip(unittest.TestCase):
    def test_flight_days_render_compact_boarding_pass_and_non_flight_days_omit_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = make_clean_v2_bundle()
            full_path = _merge_cost_and_energy(bundle, tmpdir, "bp")
            html_text, _pdf, _pages = _render_simple(full_path, tmpdir, "bp")
            sections = _extract_sections(html_text)
            day1_html = next(body for pid, _, body in sections if pid == "day-1")
            day2_html = next(body for pid, _, body in sections if pid == "day-2")
            day3_html = next(body for pid, _, body in sections if pid == "day-3")

            self.assertIn('class="f-boarding"', day1_html)
            self.assertIn("PEK T3", day1_html)
            self.assertIn("SYX T1", day1_html)
            self.assertIn("08:30", day1_html)
            self.assertIn("12:35", day1_html)
            self.assertIn("CA1353", day1_html)
            self.assertIn("直飞", day1_html)
            self.assertIn("4h 05m", day1_html)
            self.assertIn("20kg", day1_html)
            self.assertNotIn("is-self-transfer", day1_html)

            self.assertNotIn("f-boarding", day2_html)

            self.assertIn('class="f-boarding"', day3_html)
            self.assertIn("CA1354", day3_html)
            self.assertIn("17:30", day3_html)
            self.assertIn("21:35", day3_html)

    def test_overnight_self_transfer_and_multileg_flight_day_render_offset_and_alert(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = make_clean_v2_bundle()
            bundle["tickets"][0]["depart_at"] = "2026-10-01T22:40:00+08:00"
            bundle["tickets"][0]["arrive_at"] = "2026-10-02T05:15:00+08:00"
            bundle["tickets"][0]["duration_min"] = 395
            bundle["tickets"][0]["flight_details"]["stops"] = 1
            bundle["tickets"][0]["flight_details"]["is_self_transfer"] = True
            bundle["tickets"][0]["flight_details"]["checked_baggage"] = {
                "included": False,
                "allowance": None,
                "extra_fee": {"amount": "180", "currency": "CNY"},
            }
            tkt2 = copy.deepcopy(bundle["tickets"][0])
            tkt2["id"] = "ticket-conn-2"
            tkt2["service_no"] = "MU5102"
            tkt2["origin_hub"]["code"] = "CAN"
            tkt2["origin_hub"]["terminal"] = "T2"
            tkt2["depart_at"] = "2026-10-02T08:30:00+08:00"
            tkt2["arrive_at"] = "2026-10-02T10:15:00+08:00"
            tkt2["duration_min"] = 105
            tkt2["flight_details"]["stops"] = 0
            tkt2["flight_details"]["is_self_transfer"] = False
            bundle["tickets"].append(tkt2)
            conn_leg = copy.deepcopy(bundle["transport_options"][0]["legs"][0])
            conn_leg["id"] = "leg-fr-out-2"
            conn_leg["ticket_id"] = "ticket-conn-2"
            conn_leg["connection"] = {"is_self_transfer": True, "min_connection_min": 195}
            bundle["transport_options"][0]["legs"].insert(1, conn_leg)
            bundle["daily_plans"][0]["leg_ids"].insert(1, "leg-fr-out-2")

            raw_path = tmpdir / "st_raw.json"
            cost_path = tmpdir / "st_cost.json"
            raw_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            run_cli([PY, "scripts/cost_compare.py", str(raw_path), "--merge", "-o", str(cost_path)])
            html_text, _pdf, _pages = _render_simple(cost_path, tmpdir, "st", skip_validation=True)
            sections = _extract_sections(html_text)
            day1_html = next(body for pid, _, body in sections if pid == "day-1")
            self.assertEqual(day1_html.count("f-boarding"), 2)
            self.assertIn("+1天", day1_html)
            self.assertIn("经停/中转 1 次", day1_html)
            self.assertIn("不含托运", day1_html)
            self.assertIn("CNY 180.00", day1_html)
            self.assertIn("is-self-transfer", day1_html)
            self.assertIn("自助中转警示", day1_html)
            self.assertIn("MU5102", day1_html)
            self.assertIn("CAN T2", day1_html)


class TestPdfV2DeterministicOverflowPagination(unittest.TestCase):
    def test_overflow_mutations_cards_hotels_dense_day_risks_sources_and_travel_prep_split(self) -> None:
        import render_pdf

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = _make_overflow_mutated_bundle()
            raw_path = tmpdir / "overflow_raw.json"
            cost_path = tmpdir / "overflow_cost.json"
            raw_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            run_cli([PY, "scripts/cost_compare.py", str(raw_path), "--merge", "-o", str(cost_path)])
            merged = json.loads(cost_path.read_text(encoding="utf-8"))

            doc = render_pdf.plan_document(merged)
            html_text, _pdf, simple_pages = _render_simple(cost_path, tmpdir, "overflow", skip_validation=True)
            sections = _extract_sections(html_text)
            section_by_id = {pid: (cls, body) for pid, cls, body in sections}
            total_pages = len(sections)
            self.assertEqual(simple_pages, doc.total_pages)
            self.assertEqual(simple_pages, total_pages)

            # Cost cards: 6 applicable -> 2 pages (4 cards + 2 cards), not_applicable on last cost card page
            cost_pages = doc.pages_of("costs")
            self.assertEqual(len(cost_pages), 2)
            self.assertEqual([p.item_count for p in cost_pages], [4, 2])
            self.assertNotIn("b-na-strip", section_by_id[cost_pages[0].page_id][1])
            self.assertIn("b-na-strip", section_by_id[cost_pages[1].page_id][1])

            # Hotels: 7 hotels -> >= 2 pages, each <= 5 rows
            hotel_pages = doc.pages_of("hotels")
            self.assertGreaterEqual(len(hotel_pages), 2)
            self.assertEqual(sum(p.item_count for p in hotel_pages), 7)
            for hp in hotel_pages:
                self.assertLessEqual(hp.item_count, render_pdf.MAX_HOTELS_PER_PAGE)

            # Extreme-dense Day 2 -> splits into day-2 and day-2-cont-1 ("D2 (续)")
            day2_pages = doc.day_pages(2)
            self.assertGreaterEqual(len(day2_pages), 2)
            self.assertTrue(day2_pages[0].compact)
            self.assertFalse(day2_pages[0].is_continuation)
            self.assertTrue(day2_pages[1].compact)
            self.assertTrue(day2_pages[1].is_continuation)
            self.assertIn("D2 (续)", section_by_id[day2_pages[1].page_id][1])

            # Travel Prep: 3 entry + 2 driving = 5 (>4) -> 2 pages (Entry+Practical, then Driving)
            tp_pages = doc.pages_of("travel_prep")
            self.assertEqual(len(tp_pages), 2)
            self.assertEqual([p.subkind for p in tp_pages], ["entry_and_practical", "driving"])
            tp1_html = section_by_id[tp_pages[0].page_id][1]
            tp2_html = section_by_id[tp_pages[1].page_id][1]
            self.assertIn("Entry Advisories", tp1_html)
            self.assertIn("支付与货币", tp1_html)
            self.assertNotIn("Driving Advisories", tp1_html)
            self.assertIn("Driving Advisories", tp2_html)

            # Risks: >= 2 pages, preserves inspiration_notes & not_applicable rationale
            risk_pages = doc.pages_of("risks")
            self.assertGreaterEqual(len(risk_pages), 2)
            all_risks_html = "\n".join(section_by_id[p.page_id][1] for p in risk_pages)
            self.assertIn("热带海滨观景路线灵感", all_risks_html)
            self.assertIn("未采纳方案淘汰理由", all_risks_html)

            # Sources: >= 2 pages + required legal attributions (Open-Meteo CC BY 4.0 & Geoapify OSM)
            src_pages = doc.pages_of("sources")
            self.assertGreaterEqual(len(src_pages), 2)
            self.assertTrue(any("Open-Meteo.com (CC BY 4.0)" in a for a in doc.legal_attributions))
            self.assertTrue(any("Powered by Geoapify" in a for a in doc.legal_attributions))
            self.assertIn("Open-Meteo.com (CC BY 4.0)", section_by_id[src_pages[0].page_id][1])
            self.assertIn("Powered by Geoapify", section_by_id[src_pages[0].page_id][1])

            # Unified sequential footer "第 X / Y 页" on every page
            self.assertEqual(tuple(_extract_footers(html_text)), doc.footers())

    def test_travel_prep_le_4_advisories_stays_single_page_and_empty_hotels_renders_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = _make_pure_mainland_5_section_v2_bundle()
            bundle["hotels"] = []
            for d in bundle["daily_plans"]:
                d["lodging"] = {"type": "self_arranged", "name": "亲友家中留宿", "reason": "探亲访友"}
            bundle["travel_prep"] = {
                "entry_advisories": [
                    {"title": f"核验项 {i}", "passport_basis": "CN", "policy_summary": f"说明 {i}"}
                    for i in range(1, 3)
                ],
                "driving_advisories": [
                    {"jurisdiction": f"J{i}", "jurisdiction_name": f"地区 {i}", "traffic_side": "RHT", "required_documents": ["驾照"]}
                    for i in range(1, 3)
                ],
                "practical_essentials": {
                    "payments": "刷卡",
                    "connectivity": "漫游",
                    "power_and_plugs": "转换头",
                    "emergency_and_local_rules": "112",
                },
            }

            raw_path = tmpdir / "tp4_raw.json"
            cost_path = tmpdir / "tp4_cost.json"
            raw_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            run_cli([PY, "scripts/cost_compare.py", str(raw_path), "--merge", "-o", str(cost_path)])
            html_text, _pdf, _pages = _render_simple(cost_path, tmpdir, "tp4", skip_validation=True)
            sections = _extract_sections(html_text)
            tp_pages = [pid for pid, cls, _ in sections if "travel-prep" in cls]
            self.assertEqual(len(tp_pages), 1)
            hotel_html = next(body for pid, cls, body in sections if "hotels" in cls)
            self.assertIn("本行程无需酒店预订", hotel_html)
            self.assertNotIn("<table", hotel_html)

    def test_dense_single_day_applies_compact_density_mode_before_splitting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bundle = _make_pure_mainland_5_section_v2_bundle()
            day2 = bundle["daily_plans"][1]
            day2["timeline"] = [
                {
                    "time": f"{8 + idx // 2:02d}:{(idx % 2) * 30:02d}",
                    "kind": "sightseeing",
                    "activity": f"第 {idx + 1} 项景点游览：步行游览亚龙湾热带海滩与森林公园全景栈道并拍照打卡与讲解体验。",
                    "source_id": "src-amap-route-d2",
                }
                for idx in range(12)
            ]
            day2["food_recommendations"] = [
                {
                    "name": f"亚龙湾精选餐厅 {i}",
                    "category": "海南本地风味菜",
                    "area_or_address": f"亚龙湾核心商业中心步行街 {i} 号",
                    "reason": "位置便利，明码标价且食材新鲜，适合午餐或晚餐就近安排。",
                    "price_hint": {"min": "80", "max": "130", "currency": "CNY"},
                    "source_id": "src-food-sanya",
                }
                for i in range(1, 6)
            ]
            day2["notes"] = [
                "备好高倍防晒霜、墨镜、遮阳帽与足量饮用水，避免正午强日照暴晒。",
                "提前核对景区观光车发车班次与末班车时间，预留充足返程缓冲。",
                "海边傍晚风大温差明显，建议随身携带轻便防风外套与备用充电宝。",
                "如遇阵雨可优先调整至室内展馆或商业街咖啡馆休整等待放晴。",
                "当日驾车路段注意景区门口限速与停车场入口指示牌，避免违停。",
            ]

            raw_path = tmpdir / "compact_raw.json"
            cost_path = tmpdir / "compact_cost.json"
            raw_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            run_cli([PY, "scripts/cost_compare.py", str(raw_path), "--merge", "-o", str(cost_path)])
            html_text, _pdf, _pages = _render_simple(cost_path, tmpdir, "compact", skip_validation=True)
            sections = _extract_sections(html_text)
            day2_pages = [(pid, cls) for pid, cls, _ in sections if pid == "day-2" or pid.startswith("day-2-cont-")]
            self.assertEqual(len(day2_pages), 1)
            self.assertIn("daily-compact", day2_pages[0][1])


class TestPdfV2SimpleEngineAndValidationIntegration(unittest.TestCase):
    def test_template_text_parser_flushes_block_containers_and_separates_inline_badges(self) -> None:
        import pdf_backend

        sample_html = """<!doctype html>
<html lang="zh-CN">
<head><style>.hidden { color: red; }</style></head>
<body>
  <section class="page page-shell" id="p1">
    <header><h1>测试行程</h1></header>
    <aside><div>行程周期</div><div>3天2晚</div></aside>
    <div class="b-card-top"><span class="st-pill">完整</span><span class="tag-mini">综合推荐</span><span class="tag-mini">最低总价</span></div>
    <div>出发地<br>北京 → 三亚</div>
    <footer><span>页脚标题</span><span>第 1 / 1 页</span></footer>
  </section>
</body>
</html>"""
        pages = pdf_backend.html_to_text_pages(sample_html)
        self.assertEqual(len(pages), 1)
        lines = pages[0]
        joined = "\n".join(lines)
        self.assertNotIn("color: red", joined)
        self.assertIn("测试行程", lines)
        self.assertIn("行程周期", lines)
        self.assertIn("3天2晚", lines)
        self.assertIn("出发地", lines)
        self.assertIn("北京 → 三亚", lines)
        self.assertIn("完整 综合推荐 最低总价", lines)
        self.assertNotIn("完整综合推荐", joined)
        self.assertIn("页脚标题 第 1 / 1 页", lines)

    def test_write_simple_pdf_applies_adobe_gb1_2_symbol_fallbacks_in_valid_pdf_stream(self) -> None:
        import pdf_backend

        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "symbols.pdf"
            pdf_backend.write_simple_pdf(
                [
                    [
                        "PEK ───── ✈ ───── SYX",
                        "✓ 已核验托运行李 | ≥ ¥1,280.00 | ≤ 3h | ▪ 备注 • © Open-Meteo",
                    ]
                ],
                out_pdf,
            )
            raw = out_pdf.read_bytes()
            self.assertTrue(raw.startswith(b"%PDF"))
            self.assertEqual(pdf_backend.count_pdf_pages(raw), 1)

            hex_tokens = re.findall(rb"<([0-9A-F]+)>\s*Tj", raw)
            self.assertTrue(hex_tokens)
            decoded = "\n".join(bytes.fromhex(tok.decode("ascii")).decode("utf-16-be") for tok in hex_tokens)

            self.assertIn("[航班]", decoded)
            self.assertIn("[x]", decoded)
            self.assertIn(">=", decoded)
            self.assertIn("<=", decoded)
            self.assertIn("(c)", decoded)
            for forbidden in ("✈", "✓", "≥", "≤", "▪", "•", "©"):
                self.assertNotIn(forbidden, decoded)

    def test_pre_render_validation_blocks_errors_allows_warnings_only_and_honors_skip_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)

            # Case 1: warnings-only bundle (trigger food_count_out_of_range warning with zero errors)
            warn_bundle = make_clean_v2_bundle()
            warn_bundle["daily_plans"][1]["food_recommendations"] = warn_bundle["daily_plans"][1]["food_recommendations"][:1]
            warn_path = _merge_cost_and_energy(warn_bundle, tmpdir, "warn_only")
            val_res = run_cli([PY, "scripts/validate_trip_bundle.py", str(warn_path), "--json"])
            val_data = json.loads(val_res.stdout)
            self.assertEqual(val_data["errors"], [])
            self.assertTrue(val_data["warnings"])

            warn_pdf = tmpdir / "warn_ok.pdf"
            render_warn = run_cli(
                [PY, "scripts/render_pdf.py", str(warn_path), str(warn_pdf), "--pdf-engine", "simple"]
            )
            self.assertTrue(warn_pdf.exists())
            self.assertTrue(warn_pdf.read_bytes().startswith(b"%PDF"))
            self.assertIn("warning", render_warn.stderr.lower())
            self.assertIn("food_count_out_of_range", render_warn.stderr)

            # Case 2: blocking error bundle -> must refuse rendering & exit non-zero
            err_bundle = json.loads(warn_path.read_text(encoding="utf-8"))
            err_bundle["hotels"][0]["source_id"] = ""
            err_path = tmpdir / "err_bundle.json"
            err_path.write_text(json.dumps(err_bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

            blocked_pdf = tmpdir / "blocked.pdf"
            render_err = run_cli(
                [PY, "scripts/render_pdf.py", str(err_path), str(blocked_pdf), "--pdf-engine", "simple"],
                check=False,
            )
            self.assertNotEqual(render_err.returncode, 0)
            self.assertIn("bundle validation failed", render_err.stderr)
            self.assertFalse(blocked_pdf.exists())

            # Case 3: --skip-validation overrides validation errors
            skipped_pdf = tmpdir / "skipped.pdf"
            run_cli(
                [
                    PY,
                    "scripts/render_pdf.py",
                    str(err_path),
                    str(skipped_pdf),
                    "--pdf-engine",
                    "simple",
                    "--skip-validation",
                ]
            )
            self.assertTrue(skipped_pdf.exists())
            self.assertTrue(skipped_pdf.read_bytes().startswith(b"%PDF"))

    def test_fx_audit_ledger_consumes_cost_compare_orig_components_and_canonical_labels(self) -> None:
        import cost_compare
        import render_pdf

        # 1. H3 / C6: needs_checked_baggage=False with USD baggage extra_fee & USD tax + group rail_pass (per_person=False)
        #    MUST display exact USD amounts on Page 2b (NOT "—")!
        b = make_clean_v2_bundle()
        b["trip"]["preferences"]["needs_checked_baggage"] = False
        b["fx_rates"] = [
            {
                "base": "USD",
                "quote": "CNY",
                "rate": "7.20",
                "rate_date": "2026-09-20",
                "rate_type": "reference_mid",
                "source_id": "src-fx-usd-cny",
            }
        ]
        b["sources"].append(
            {
                "id": "src-fx-usd-cny",
                "provider": "Frankfurter (ECB)",
                "provider_id": "frankfurter",
                "label": "FX USD/CNY",
                "retrieved_at": "2026-09-20T09:00:00+08:00",
                "details": "1 USD = 7.20 CNY",
            }
        )
        b["tickets"][0]["taxes_included"] = False
        b["tickets"][0]["taxes_and_fees"] = {"amount": "25", "currency": "USD"}
        b["tickets"][0]["flight_details"]["checked_baggage"] = {
            "included": False,
            "allowance": "0kg",
            "extra_fee": {"amount": "60", "currency": "USD"},
        }
        for opt_idx in (0, 1):
            b["transport_options"][opt_idx]["passes"] = [
                {
                    "id": f"pass-group-{opt_idx}",
                    "kind": "rail_pass",
                    "name": "团队通票",
                    "cost": {"amount": "80", "currency": "USD"},
                    "per_person": False,
                }
            ]
        b["cost_comparison"] = cost_compare.compare(b)

        # 2. C5 / H6: Canonical ADR-0005 driving_advisories eligibility_status & risk codes without explicit severity
        b["trip"]["travel_regions"] = ["mainland_china", "overseas"]
        b["travel_prep"] = {
            "entry_advisories": [],
            "driving_advisories": [
                {
                    "jurisdiction": "FR",
                    "eligibility_status": "bilateral_mutual_recognition",
                    "traffic_side": "RHT",
                    "required_documents": ["中国驾照", "认证法语译本"],
                    "tolling_notes": "高速人工/ETC收费",
                    "source_ids": ["src-flyai-out"],
                },
                {
                    "jurisdiction": "AU",
                    "eligibility_status": "unilateral_conditional",
                    "traffic_side": "LHT",
                    "required_documents": ["中国驾照", "NAATI 翻译件"],
                    "tolling_notes": "电子无杆收费",
                    "source_ids": ["src-flyai-out"],
                },
                {
                    "jurisdiction": "JP",
                    "eligibility_status": "idp_required",
                    "traffic_side": "LHT",
                    "required_documents": ["合法日内瓦公约 IDP"],
                    "tolling_notes": "ETC",
                    "source_ids": ["src-flyai-out"],
                },
            ],
            "practical_essentials": {},
        }
        b["risks"].extend(
            [
                {"code": "option_not_applicable", "title": "方案不适用测试", "details": "跨海自驾不可用"},
                {"code": "self_transfer_tight", "title": "紧凑自助中转测试", "details": "135 分钟自助换乘"},
                {"code": "driver_license_ineligible", "title": "驾照红线测试", "details": "日本禁驾"},
            ]
        )
        # Strip explicit severity on the newly appended risks to verify PlannedDocument canonical resolution
        for r in b["risks"][-3:]:
            r.pop("severity", None)

        doc = render_pdf.plan_document(b)
        html_out = render_pdf.render_html(doc)

        # Verify Page 2b displays exact USD 100.00 (25 * 4 travelers) and USD 80.00 (group pass), NOT "—"
        self.assertIsNotNone(doc.ledger)
        assert doc.ledger is not None
        tax_row = doc.ledger.row("ticket_taxes_and_baggage")
        pass_row = doc.ledger.row("passes")
        self.assertIsNotNone(tax_row)
        self.assertIsNotNone(pass_row)
        assert tax_row is not None and pass_row is not None
        self.assertEqual(tax_row.original_amounts, ((Decimal("480.00"), "CNY"), (Decimal("100.00"), "USD")))
        self.assertEqual(pass_row.original_amounts, ((Decimal("80.00"), "USD"),))
        self.assertIn("USD 100.00", html_out)
        self.assertIn("USD 80.00", html_out)
        self.assertNotIn("<td><strong>税费与托运行李</strong></td><td class='num'>—</td>", html_out)
        self.assertNotIn("<td><strong>通票 / 高速贴</strong></td><td class='num'>—</td>", html_out)

        # Verify canonical ADR-0005 eligibility statuses render localized Chinese labels, NEVER raw snake_case
        self.assertNotIn("bilateral_mutual_recognition", html_out)
        self.assertNotIn("unilateral_conditional", html_out)
        self.assertNotIn("idp_required", html_out)
        self.assertIn("双边互认", html_out)
        self.assertIn("国际驾照", html_out)

        # Verify PlannedDocument resolves canonical Risk Entry severities without private helpers
        from trip_bundle_v2 import normalize_risk_severity

        risk_severities = {r.code: r.severity for r in doc.risks}
        self.assertEqual(risk_severities["option_not_applicable"], "info")
        self.assertEqual(risk_severities["self_transfer_tight"], "high")
        self.assertEqual(risk_severities["driver_license_ineligible"], "high")
        self.assertEqual(normalize_risk_severity({"code": "rental_vehicle_assumed"}), "info")
        self.assertEqual(normalize_risk_severity({"code": "self_transfer"}), "high")


class TestPdfV2ChromeSimpleParity(unittest.TestCase):
    def _require_or_skip_chrome(self) -> None:
        ensure_chrome_or_skip(self)

    def _assert_parity(self, bundle: dict[str, Any], tmpdir: Path, prefix: str) -> int:
        import render_pdf

        doc = render_pdf.plan_document(bundle)
        html_path = tmpdir / f"{prefix}.html"
        simple_pdf = tmpdir / f"{prefix}_simple.pdf"
        chrome_pdf = tmpdir / f"{prefix}_chrome.pdf"
        render_pdf.publish_pdf(bundle, simple_pdf, html_output=html_path, engine="simple", skip_validation=True)
        render_pdf.publish_pdf(bundle, chrome_pdf, html_output=html_path, engine="chrome", skip_validation=True)

        html_text = html_path.read_text(encoding="utf-8")
        simple_bytes = simple_pdf.read_bytes()
        chrome_bytes = chrome_pdf.read_bytes()
        self.assertTrue(simple_bytes.startswith(b"%PDF"))
        self.assertTrue(chrome_bytes.startswith(b"%PDF"))
        simple_pages = count_pdf_pages(simple_bytes)
        chrome_pages = count_pdf_pages(chrome_bytes)
        self.assertEqual(chrome_pages, doc.total_pages)
        self.assertEqual(chrome_pages, len(_extract_sections(html_text)))
        self.assertEqual(
            chrome_pages,
            simple_pages,
            f"[{prefix}] Chrome ({chrome_pages}p) vs simple ({simple_pages}p) PDF page count mismatch",
        )
        return chrome_pages

    def test_chrome_vs_simple_1_to_1_parity_on_standard_domestic_and_ledger_samples(self) -> None:
        import cost_compare
        import refuel_charge_planner

        self._require_or_skip_chrome()
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            # 1. Domestic > 6 components triggering Page 2b
            b_gt6 = make_clean_v2_bundle()
            b_gt6["cost_comparison"] = cost_compare.compare(b_gt6)
            b_gt6["energy_plan"] = refuel_charge_planner.plan_v2(b_gt6)

            # 2. blocked_incomplete bundle (recommended_option_id: None)
            blocked = make_clean_v2_bundle()
            blocked["tickets"][0]["taxes_included"] = None
            blocked["tickets"][0]["taxes_and_fees"] = None
            blocked["cost_comparison"] = cost_compare.compare(blocked)

            with ThreadPoolExecutor(max_workers=2) as pool:
                f_gt6 = pool.submit(self._assert_parity, b_gt6, tmpdir, "p_gt6")
                f_blk = pool.submit(self._assert_parity, blocked, tmpdir, "p_blk")
                self.assertGreaterEqual(f_gt6.result(), 8)
                self.assertGreaterEqual(f_blk.result(), 7)

    def test_chrome_vs_simple_1_to_1_parity_on_overflow_mutated_bundle(self) -> None:
        import cost_compare

        self._require_or_skip_chrome()
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            overflow = _make_overflow_mutated_bundle()
            overflow["cost_comparison"] = cost_compare.compare(overflow)
            pages = self._assert_parity(overflow, tmpdir, "p_ov")
            self.assertGreaterEqual(pages, 14)


if __name__ == "__main__":
    unittest.main()
