"""Direct in-process seam tests for scripts/render_pdf.py (plan_document, render_html, publish_pdf)."""

from __future__ import annotations

import copy
import dataclasses
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

from tests.helpers import FIXTURES_DIR, FakePdfAdapter, count_pdf_pages, extract_footers, extract_sections
from tests.test_pdf_overseas import (
    make_hmt_bilingual_bundle,
    make_japan_jpy_redeye_bundle,
    make_schengen_openjaw_ev_drive_bundle,
)
from tests.test_pdf_regression import (
    _make_overflow_mutated_bundle,
    _make_pure_mainland_5_section_v2_bundle,
)
from tests.test_validation_core import make_clean_v2_bundle

MILESTONE = "all"


class TestPlanDocumentPureSeam(unittest.TestCase):
    def test_pure_mainland_and_v1_fold_to_five_section_layout_with_zero_cost_compare_calls(self) -> None:
        import cost_compare
        import render_pdf

        v2_bundle = _make_pure_mainland_5_section_v2_bundle()
        v2_bundle["cost_comparison"] = cost_compare.compare(v2_bundle)

        v1_bundle = json.loads((FIXTURES_DIR / "sample_mcp_bundle.json").read_text(encoding="utf-8"))
        v1_bundle["cost_comparison"] = cost_compare.compare(v1_bundle)

        with mock.patch.object(
            cost_compare,
            "compare",
            side_effect=AssertionError("plan_document must not call cost_compare"),
        ):
            doc_v2 = render_pdf.plan_document(v2_bundle)
            doc_v1 = render_pdf.plan_document(v1_bundle)

        self.assertIsInstance(doc_v2, render_pdf.PlannedDocument)
        self.assertIsInstance(doc_v2.gates, render_pdf.LayoutGates)
        self.assertFalse(doc_v2.gates.is_overseas)
        self.assertFalse(doc_v2.gates.is_overseas)
        self.assertFalse(doc_v2.gates.has_fx)
        self.assertFalse(doc_v2.gates.multi_tz)
        self.assertFalse(doc_v2.gates.need_ledger)
        self.assertFalse(doc_v2.gates.has_travel_prep)
        self.assertTrue(doc_v2.gates.is_five_section_layout)
        self.assertTrue(doc_v2.is_five_section_layout)
        self.assertIsNone(doc_v2.ledger)
        self.assertEqual(doc_v2.pages_of("ledger"), ())
        self.assertEqual(doc_v2.pages_of("travel_prep"), ())
        self.assertEqual([p.section for p in doc_v2.pages[:2]], ["overview", "costs"])
        self.assertEqual(len(doc_v2.day_pages()), 3)
        self.assertEqual([p.day_index for p in doc_v2.day_pages()], [1, 2, 3])
        self.assertEqual(len(doc_v2.day_pages(2)), 1)
        self.assertEqual(doc_v2.day_pages(2)[0].page_id, "day-2")
        self.assertEqual(
            doc_v2.footers(),
            tuple(f"第 {idx} / {doc_v2.total_pages} 页" for idx in range(1, doc_v2.total_pages + 1)),
        )
        self.assertTrue(any("Open-Meteo.com (CC BY 4.0)" in a for a in doc_v2.legal_attributions))

        with self.assertRaises(dataclasses.FrozenInstanceError):
            doc_v2.title = "mutated"  # type: ignore[misc]

        self.assertTrue(doc_v1.is_five_section_layout)
        self.assertIsNone(doc_v1.ledger)
        self.assertEqual(doc_v1.pages_of("ledger"), ())
        self.assertEqual(doc_v1.pages_of("travel_prep"), ())
        self.assertEqual(doc_v1.legal_attributions, ())
        self.assertEqual(
            doc_v1.footers(),
            tuple(f"第 {idx} / {doc_v1.total_pages} 页" for idx in range(1, doc_v1.total_pages + 1)),
        )

        # Also accepts a pre-loaded v1 TripBundle cleanly
        from trip_bundle_v2 import load_trip_bundle

        doc_v1_tb = render_pdf.plan_document(load_trip_bundle(v1_bundle))
        self.assertEqual(doc_v1_tb.pages, doc_v1.pages)
        self.assertEqual(doc_v1_tb.gates, doc_v1.gates)

    def test_overflow_pagination_caps_compact_and_continuation_states(self) -> None:
        import cost_compare
        import render_pdf

        overflow = _make_overflow_mutated_bundle()
        overflow["cost_comparison"] = cost_compare.compare(overflow)
        doc = render_pdf.plan_document(overflow)

        # Cost cards: 6 applicable -> 2 pages (4 + 2)
        cost_pages = doc.pages_of("costs")
        self.assertEqual(len(cost_pages), 2)
        self.assertEqual([p.item_count for p in cost_pages], [4, 2])
        self.assertEqual([p.is_continuation for p in cost_pages], [False, True])

        # Hotels: 7 hotels -> >= 2 pages, each <= 5
        hotel_pages = doc.pages_of("hotels")
        self.assertGreaterEqual(len(hotel_pages), 2)
        self.assertEqual(sum(p.item_count for p in hotel_pages), 7)
        for hp in hotel_pages:
            self.assertLessEqual(hp.item_count, render_pdf.MAX_HOTELS_PER_PAGE)

        # Extreme-dense Day 2 -> splits into compact main + continuation
        d2_pages = doc.day_pages(2)
        self.assertGreaterEqual(len(d2_pages), 2)
        self.assertTrue(d2_pages[0].compact)
        self.assertFalse(d2_pages[0].is_continuation)
        self.assertEqual(d2_pages[0].subkind, "compact")
        self.assertTrue(d2_pages[1].compact)
        self.assertTrue(d2_pages[1].is_continuation)
        self.assertEqual(d2_pages[1].subkind, "continuation")
        self.assertEqual(d2_pages[1].day_index, 2)

        # Travel Prep: 3 entry + 2 driving = 5 (>4) -> 2 pages (entry_and_practical, driving)
        self.assertTrue(doc.gates.has_travel_prep)
        tp_pages = doc.pages_of("travel_prep")
        self.assertEqual(len(tp_pages), 2)
        self.assertEqual([p.subkind for p in tp_pages], ["entry_and_practical", "driving"])
        self.assertEqual([p.item_count for p in tp_pages], [3, 2])
        self.assertEqual([p.is_continuation for p in tp_pages], [False, True])

        # Multi-page risks & sources + deduplicated legal attributions
        self.assertGreaterEqual(len(doc.pages_of("risks")), 2)
        self.assertGreaterEqual(len(doc.pages_of("sources")), 2)
        self.assertTrue(any("Open-Meteo.com (CC BY 4.0)" in a for a in doc.legal_attributions))
        self.assertTrue(any("Powered by Geoapify" in a for a in doc.legal_attributions))
        self.assertEqual(len(doc.legal_attributions), len(set(doc.legal_attributions)))

        # Continuous page numbers & footers
        self.assertEqual([p.page_number for p in doc.pages], list(range(1, doc.total_pages + 1)))
        self.assertEqual(
            doc.footers(),
            tuple(f"第 {i} / {doc.total_pages} 页" for i in range(1, doc.total_pages + 1)),
        )

    def test_single_page_travel_prep_empty_hotels_and_compact_non_split_day(self) -> None:
        import cost_compare
        import render_pdf

        bundle = _make_pure_mainland_5_section_v2_bundle()
        bundle["hotels"] = []
        for d in bundle["daily_plans"]:
            d["lodging"] = {"type": "self_arranged", "name": "亲友家中留宿", "reason": "探亲访友"}
        bundle["travel_prep"] = {
            "entry_advisories": [
                {"title": f"核验项 {i}", "passport_basis": "CN", "policy_summary": f"说明 {i}"} for i in range(1, 3)
            ],
            "driving_advisories": [
                {"jurisdiction": f"J{i}", "jurisdiction_name": f"地区 {i}", "traffic_side": "RHT", "required_documents": ["驾照"]}
                for i in range(1, 3)
            ],
            "practical_essentials": {"payments": "刷卡", "connectivity": "漫游", "power_and_plugs": "转换头", "emergency_and_local_rules": "112"},
        }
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
        bundle["cost_comparison"] = cost_compare.compare(bundle)

        doc = render_pdf.plan_document(bundle)
        self.assertFalse(doc.is_five_section_layout)
        tp_pages = doc.pages_of("travel_prep")
        self.assertEqual(len(tp_pages), 1)
        self.assertEqual(tp_pages[0].subkind, "combined")
        self.assertEqual(tp_pages[0].item_count, 4)

        hotel_pages = doc.pages_of("hotels")
        self.assertEqual(len(hotel_pages), 1)
        self.assertEqual(hotel_pages[0].subkind, "empty")
        self.assertEqual(hotel_pages[0].item_count, 0)

        d2_pages = doc.day_pages(2)
        self.assertEqual(len(d2_pages), 1)
        self.assertTrue(d2_pages[0].compact)
        self.assertFalse(d2_pages[0].is_continuation)
        self.assertEqual(d2_pages[0].subkind, "compact")

    def test_planned_ledger_quantized_decimals_across_domestic_fx_jpy_and_blocked(self) -> None:
        import cost_compare
        import render_pdf

        # 1. Domestic >6 components
        dom = make_clean_v2_bundle()
        dom["cost_comparison"] = cost_compare.compare(dom)
        dom_doc = render_pdf.plan_document(dom)
        self.assertTrue(dom_doc.gates.need_ledger)
        self.assertFalse(dom_doc.gates.has_fx)
        self.assertIsNotNone(dom_doc.ledger)
        assert dom_doc.ledger is not None
        self.assertGreater(len(dom_doc.ledger.rows), 6)
        self.assertEqual(sum((r.amount for r in dom_doc.ledger.rows), Decimal("0")), dom_doc.ledger.components_sum)
        self.assertEqual(dom_doc.ledger.components_sum, dom_doc.ledger.total)
        reco_dom = next(
            o for o in dom["cost_comparison"]["options"] if o["option_id"] == dom["cost_comparison"]["recommended_option_id"]
        )
        self.assertEqual(dom_doc.ledger.total, Decimal(reco_dom["total"]))

        # 2. Overseas HMT multi-currency <=6 components + Schengen mixed EUR/CHF
        hmt = make_hmt_bilingual_bundle()
        hmt["cost_comparison"] = cost_compare.compare(hmt)
        hmt_doc = render_pdf.plan_document(hmt)
        self.assertTrue(hmt_doc.gates.is_overseas)
        self.assertTrue(hmt_doc.gates.has_fx)
        self.assertTrue(hmt_doc.gates.need_ledger)
        assert hmt_doc.ledger is not None
        self.assertEqual(hmt_doc.ledger.components_sum, hmt_doc.ledger.total)
        hmt_hotels_row = hmt_doc.ledger.row("hotels")
        self.assertIsNotNone(hmt_hotels_row)
        assert hmt_hotels_row is not None
        self.assertEqual(
            dict((cur, amt) for amt, cur in hmt_hotels_row.original_amounts),
            {"HKD": Decimal("1236.00"), "MOP": Decimal("1100.00")},
        )
        self.assertEqual(hmt_doc.ledger.original_currency_totals["HKD"], Decimal("1610.00"))
        self.assertEqual(hmt_doc.ledger.original_currency_totals["MOP"], Decimal("1100.00"))

        schengen = make_schengen_openjaw_ev_drive_bundle()
        schengen["cost_comparison"] = cost_compare.compare(schengen)
        sch_doc = render_pdf.plan_document(schengen)
        assert sch_doc.ledger is not None
        hotel_row = sch_doc.ledger.row("hotels")
        self.assertIsNotNone(hotel_row)
        assert hotel_row is not None
        self.assertEqual(
            dict((cur, amt) for amt, cur in hotel_row.original_amounts),
            {"CHF": Decimal("243.50"), "EUR": Decimal("360.20")},
        )
        self.assertEqual(sch_doc.ledger.components_sum, sch_doc.ledger.total)

        # 3. JPY settlement currency (0 decimal places strictly quantized)
        jp = make_japan_jpy_redeye_bundle()
        jp["trip"]["currency"] = "JPY"
        jp["cost_comparison"] = cost_compare.compare(jp)
        jp_doc = render_pdf.plan_document(jp)
        assert jp_doc.ledger is not None
        self.assertEqual(jp_doc.ledger.settlement_currency, "JPY")
        self.assertEqual(jp_doc.ledger.total.as_tuple().exponent, 0)
        for row in jp_doc.ledger.rows:
            self.assertEqual(row.amount.as_tuple().exponent, 0)
        self.assertEqual(jp_doc.ledger.components_sum, jp_doc.ledger.total)

        # 4. blocked_incomplete -> no ledger
        blocked = make_clean_v2_bundle()
        blocked["tickets"][0]["taxes_included"] = None
        blocked["tickets"][0]["taxes_and_fees"] = None
        blocked["cost_comparison"] = cost_compare.compare(blocked)
        blk_doc = render_pdf.plan_document(blocked)
        self.assertEqual(blk_doc.recommendation_status, "blocked_incomplete")
        self.assertIsNone(blk_doc.recommended_option_id)
        self.assertFalse(blk_doc.gates.need_ledger)
        self.assertIsNone(blk_doc.ledger)
        self.assertEqual(blk_doc.pages_of("ledger"), ())

        # 5. Overflow ledger with many assumptions -> deterministic 2-page ledger split
        split_dom = copy.deepcopy(dom)
        reco_split = next(
            o
            for o in split_dom["cost_comparison"]["options"]
            if o["option_id"] == split_dom["cost_comparison"]["recommended_option_id"]
        )
        reco_split["assumptions"] = [
            f"第 {i} 条超长计价说明：跨城旺季机票、租车保险与酒店含税价格以出发前 7 天官方实时复核为准。"
            for i in range(1, 25)
        ]
        split_doc = render_pdf.plan_document(split_dom)
        assert split_doc.ledger is not None
        self.assertTrue(split_doc.ledger.is_split)
        ledger_pages = split_doc.pages_of("ledger")
        self.assertEqual([p.page_id for p in ledger_pages], ["costs-ledger", "costs-ledger-2"])
        self.assertEqual([p.is_continuation for p in ledger_pages], [False, True])
        self.assertEqual(ledger_pages[1].subkind, "continuation")

    def test_planned_risks_resolve_canonical_severities_including_critical_and_omitted(self) -> None:
        import cost_compare
        import render_pdf

        bundle = make_clean_v2_bundle()
        bundle["cost_comparison"] = cost_compare.compare(bundle)
        bundle["risks"] = [
            {"code": "option_not_applicable", "title": "不适用", "details": "跨海自驾不可用"},
            {"code": "rental_vehicle_assumed", "title": "预设车", "details": "采用保守预设"},
            {"code": "self_transfer_tight", "title": "紧凑自助", "details": "135 分钟自助换乘"},
            {"code": "self_transfer", "title": "自助换乘", "details": "非联程中转"},
            {"code": "driver_license_ineligible", "title": "驾照红线", "details": "日本禁驾"},
            {"code": "custom_critical", "severity": "critical", "title": "严重风险", "details": "critical 归一 high"},
        ]

        doc = render_pdf.plan_document(bundle)
        by_code = {r.code: r.severity for r in doc.risks}
        self.assertEqual(
            by_code,
            {
                "option_not_applicable": "info",
                "rental_vehicle_assumed": "info",
                "self_transfer_tight": "high",
                "self_transfer": "high",
                "driver_license_ineligible": "high",
                "custom_critical": "high",
            },
        )


class TestRenderHtmlPureSeam(unittest.TestCase):
    def test_render_html_accepts_planned_document_or_bundle_and_supports_zero_io_overrides(self) -> None:
        import cost_compare
        import render_pdf
        from trip_bundle_v2 import load_trip_bundle

        bundle = _make_pure_mainland_5_section_v2_bundle()
        bundle["cost_comparison"] = cost_compare.compare(bundle)
        doc = render_pdf.plan_document(bundle)

        html_from_doc = render_pdf.render_html(doc)
        html_from_raw = render_pdf.render_html(bundle)
        html_from_tb = render_pdf.render_html(load_trip_bundle(bundle))
        self.assertEqual(html_from_doc, html_from_raw)
        self.assertEqual(html_from_doc, html_from_tb)
        self.assertEqual(len(extract_sections(html_from_doc)), doc.total_pages)
        self.assertEqual(tuple(extract_footers(html_from_doc)), doc.footers())

        custom_tpl = "<html><title>{{ trip.title }}</title><style>{{ css }}</style><body>{{ pages }}</body></html>"
        custom_css = "/* zero-io-css */"
        with (
            mock.patch.object(Path, "read_text", side_effect=AssertionError("zero disk I/O expected")),
            mock.patch.object(cost_compare, "compare", side_effect=AssertionError("render_html must not call cost_compare")),
        ):
            custom_html = render_pdf.render_html(doc, template_text=custom_tpl, css_text=custom_css)

        self.assertIn("/* zero-io-css */", custom_html)
        self.assertIn(f"<title>{doc.title}</title>", custom_html)
        self.assertEqual(len(extract_sections(custom_html)), doc.total_pages)


class TestPublishPdfCrossSeamAndNoDeadShims(unittest.TestCase):
    def test_publish_pdf_validates_first_aborts_before_any_disk_write_and_reports_warnings(self) -> None:
        import cost_compare
        import refuel_charge_planner
        import render_pdf

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)

            # 1. Blocking error -> raises BundleValidationError BEFORE creating HTML or PDF or calling adapter
            bad_bundle = make_clean_v2_bundle()
            bad_bundle["cost_comparison"] = cost_compare.compare(bad_bundle)
            bad_bundle["energy_plan"] = refuel_charge_planner.plan_v2(bad_bundle)
            bad_bundle["hotels"][0]["source_id"] = ""

            fake = FakePdfAdapter()
            bad_pdf = tmpdir / "nested_err" / "out.pdf"
            bad_html = tmpdir / "nested_err" / "preview.html"
            with self.assertRaises(render_pdf.BundleValidationError) as exc_ctx:
                render_pdf.publish_pdf(bad_bundle, bad_pdf, html_output=bad_html, engine=fake)

            self.assertTrue(exc_ctx.exception.errors)
            self.assertIn("bundle validation failed", str(exc_ctx.exception))
            self.assertEqual(fake.calls, [])
            self.assertFalse(bad_pdf.exists())
            self.assertFalse(bad_html.exists())
            self.assertFalse(bad_pdf.parent.exists())

            # 2. skip_validation=True bypasses errors and delegates to adapter
            skipped_pdf = tmpdir / "skipped.pdf"
            out_path = render_pdf.publish_pdf(bad_bundle, skipped_pdf, engine=fake, skip_validation=True)
            self.assertEqual(out_path, skipped_pdf)
            self.assertEqual(len(fake.calls), 1)
            self.assertIsNone(fake.calls[0].html_path)
            self.assertFalse(skipped_pdf.with_suffix(".html").exists())
            self.assertTrue(skipped_pdf.exists())

            # 3. Warnings-only passes validation, invokes on_warning, writes optional html_output
            warn_bundle = make_clean_v2_bundle()
            warn_bundle["daily_plans"][1]["food_recommendations"] = warn_bundle["daily_plans"][1]["food_recommendations"][:1]
            warn_bundle["cost_comparison"] = cost_compare.compare(warn_bundle)
            warn_bundle["energy_plan"] = refuel_charge_planner.plan_v2(warn_bundle)

            seen_warnings: list[dict[str, object]] = []
            warn_fake = FakePdfAdapter()
            warn_pdf = tmpdir / "warn.pdf"
            warn_html = tmpdir / "warn.html"
            render_pdf.publish_pdf(
                warn_bundle,
                warn_pdf,
                html_output=warn_html,
                engine=warn_fake,
                on_warning=seen_warnings.append,
            )
            self.assertTrue(any(w.get("code") == "food_count_out_of_range" for w in seen_warnings))
            self.assertTrue(warn_html.is_file())
            self.assertEqual(len(warn_fake.calls), 1)
            self.assertEqual(warn_fake.calls[0].html_path, warn_html)

    def test_publish_pdf_hoists_fx_component_reconciliation_once_without_mutating_caller(self) -> None:
        import cost_compare
        import render_pdf

        bundle = make_hmt_bilingual_bundle()
        bundle["cost_comparison"] = cost_compare.compare(bundle)
        # Strip original_currency_components to exercise single hoisted fallback reconciliation
        for opt in bundle["cost_comparison"]["options"]:
            opt.pop("original_currency_components", None)
        caller_snapshot = copy.deepcopy(bundle)

        fake = FakePdfAdapter()
        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "hmt_hoisted.pdf"
            with mock.patch.object(cost_compare, "compare", wraps=cost_compare.compare) as spy:
                render_pdf.publish_pdf(bundle, out_pdf, engine=fake, skip_validation=True)
                self.assertEqual(spy.call_count, 1)

        # Caller dict was never mutated
        self.assertEqual(bundle, caller_snapshot)
        # Rendered HTML contains exact hoisted HKD & MOP amounts, not "—"
        self.assertEqual(len(fake.calls), 1)
        html_out = fake.calls[0].html_text
        self.assertIn("HKD 1,236.00", html_out)
        self.assertIn("MOP 1,100.00", html_out)

    def test_publish_pdf_enforces_adr0006_auto_fallback_vs_chrome_crash_refusal_in_process(self) -> None:
        import cost_compare
        import render_pdf
        from pdf_backend import AutoPdfAdapter, ChromeRenderError, PdfEngineUnavailableError

        bundle = _make_pure_mainland_5_section_v2_bundle()
        bundle["cost_comparison"] = cost_compare.compare(bundle)

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)

            # Case A: Chrome absent (PdfEngineUnavailableError) -> falls back to secondary adapter
            fallback_ok = FakePdfAdapter(name="simple-fake")
            auto_missing = AutoPdfAdapter(
                primary=FakePdfAdapter(name="chrome-missing", error=PdfEngineUnavailableError("Chrome unavailable")),
                fallback=fallback_ok,
            )
            pdf_a = tmpdir / "fallback.pdf"
            render_pdf.publish_pdf(bundle, pdf_a, engine=auto_missing, skip_validation=True)
            self.assertEqual(len(fallback_ok.calls), 1)
            self.assertTrue(pdf_a.exists())

            # Case B: Installed Chrome crashes (ChromeRenderError) -> refuses silent fallback loudly!
            fallback_unused = FakePdfAdapter(name="simple-unused")
            auto_crashed = AutoPdfAdapter(
                primary=FakePdfAdapter(name="chrome-crash", error=ChromeRenderError("Chrome exited with code 139")),
                fallback=fallback_unused,
            )
            pdf_b = tmpdir / "crashed.pdf"
            with self.assertRaises(ChromeRenderError) as exc_ctx:
                render_pdf.publish_pdf(bundle, pdf_b, engine=auto_crashed, skip_validation=True)
            self.assertIn("refusing to use", str(exc_ctx.exception))
            self.assertEqual(fallback_unused.calls, [])
            self.assertFalse(pdf_b.exists())

            # Case C: Invalid engine string fails BEFORE writing html_output
            bad_html = tmpdir / "invalid_engine.html"
            with self.assertRaises(ValueError):
                render_pdf.publish_pdf(
                    bundle,
                    tmpdir / "invalid_engine.pdf",
                    html_output=bad_html,
                    engine="phantomjs",
                    skip_validation=True,
                )
            self.assertFalse(bad_html.exists())

            # Case D: Named engine "simple" produces valid PDF matching PlannedDocument.total_pages
            expected_doc = render_pdf.plan_document(bundle)
            simple_pdf = tmpdir / "named_simple.pdf"
            written = render_pdf.publish_pdf(bundle, simple_pdf, engine="simple", skip_validation=True)
            self.assertEqual(written, simple_pdf)
            raw_pdf = simple_pdf.read_bytes()
            self.assertTrue(raw_pdf.startswith(b"%PDF"))
            self.assertEqual(count_pdf_pages(raw_pdf), expected_doc.total_pages)

            # Case E: Non-dict root raises BundleValidationError BEFORE any disk write (Spec #3b)
            bad_root_pdf = tmpdir / "non_dict.pdf"
            bad_root_html = tmpdir / "non_dict.html"
            fake_unused = FakePdfAdapter()
            with self.assertRaises(render_pdf.BundleValidationError) as non_dict_ctx:
                render_pdf.publish_pdf(
                    ["not-a-dict"],  # type: ignore[arg-type]
                    bad_root_pdf,
                    html_output=bad_root_html,
                    engine=fake_unused,
                )
            self.assertIn("trip bundle root must be a JSON object", non_dict_ctx.exception.errors)
            self.assertFalse(bad_root_pdf.exists())
            self.assertFalse(bad_root_html.exists())
            self.assertEqual(fake_unused.calls, [])

            # Case F: Malformed hotel extra_taxes_per_night never crashes plan_document
            bad_tax_bundle = copy.deepcopy(bundle)
            bad_tax_bundle["hotels"][0]["extra_taxes_per_night"] = "unparseable-tax"
            doc_bad_tax = render_pdf.plan_document(bad_tax_bundle)
            self.assertGreaterEqual(doc_bad_tax.total_pages, 5)

    def test_render_pdf_exposes_no_dead_backend_catalog_idl_or_private_risk_shims(self) -> None:
        import pdf_backend
        import render_pdf

        removed_symbols = (
            "find_chrome",
            "TemplateTextParser",
            "SIMPLE_PDF_SYMBOL_FALLBACKS",
            "sanitize_simple_pdf_text",
            "html_to_text_pages",
            "pdf_hex",
            "write_simple_pdf",
            "count_pdf_pages",
            "command_output",
            "render_with_chrome",
            "ChromeRenderError",
            "COMPONENT_LABELS",
            "FATIGUE_LABELS",
            "PROFILE_LABELS",
            "_detect_flight_idl_crossing",
            "_parse_iso_offset_minutes",
            "_infer_risk_severity",
            "_derive_fx_component_orig",
        )
        for name in removed_symbols:
            self.assertFalse(hasattr(render_pdf, name), f"dead shim {name!r} must be removed from render_pdf.py")
        self.assertFalse(hasattr(render_pdf.LayoutGates, "overseas"))
        self.assertFalse(hasattr(pdf_backend, "render_with_chrome"))


if __name__ == "__main__":
    unittest.main()
