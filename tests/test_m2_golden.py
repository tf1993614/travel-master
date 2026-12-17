"""M2 Golden Trip Bundle end-to-end, dual --strict, Chrome parity, and negative mutation tests (Issue #32)."""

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
    extract_footers,
    extract_sections,
    run_cli,
)

MILESTONE = "m2"

V2_FIXTURES_DIR = FIXTURES_DIR / "v2"
HMT_GOLDEN = V2_FIXTURES_DIR / "hmt_hsr_hk_macao.json"
JP_REDLINE_GOLDEN = V2_FIXTURES_DIR / "overseas_jp_redline_tokyo_osaka.json"
SCHENGEN_GOLDEN = V2_FIXTURES_DIR / "overseas_schengen_openjaw_drive.json"
DEGRADED_IDL_US_GOLDEN = V2_FIXTURES_DIR / "overseas_degraded_idl_us.json"


def _assert_ledger_reconciles_total(
    test_case: unittest.TestCase,
    ledger_html: str,
    expected_total: str,
    *,
    currency: str = "CNY",
) -> None:
    first_tbody = re.search(r"<tbody>(.*?)</tbody>", ledger_html, re.S)
    test_case.assertIsNotNone(first_tbody, "Page 2b ledger missing <tbody>")
    rows = re.findall(r"<tr([^>]*)>(.*?)</tr>", first_tbody.group(1), re.S)
    comp_sum = Decimal("0")
    printed_total: Decimal | None = None
    pat = r"¥([\d,]+\.\d{2})" if currency == "CNY" else rf"{re.escape(currency)}\s+([\d,]+(?:\.\d+)?)"
    for attrs, row_inner in rows:
        vals = re.findall(pat, row_inner)
        test_case.assertTrue(vals, f"Expected {currency} value in Page 2b ledger row: {row_inner[:120]}")
        val_dec = Decimal(vals[-1].replace(",", ""))
        if "row-total" in attrs:
            printed_total = val_dec
        else:
            comp_sum += val_dec
    test_case.assertIsNotNone(printed_total)
    test_case.assertEqual(comp_sum, printed_total)
    test_case.assertEqual(printed_total, Decimal(expected_total))


class TestM2GoldenHmtHsrHkMacao(unittest.TestCase):
    """M2 Golden 1 (Prompt 4): Shenzhen -> Hong Kong + Macao 3-day cross-border HSR & dual-currency HKD/MOP."""

    def test_hmt_golden_end_to_end_strict_zero_warnings_page2b_and_hmt_travel_prep(self) -> None:
        self.assertTrue(HMT_GOLDEN.exists(), f"Missing M2 Golden 1 fixture: {HMT_GOLDEN}")
        bundle = json.loads(HMT_GOLDEN.read_text(encoding="utf-8"))

        # 1. Trip schema & Mainland-HMT topology
        self.assertEqual(bundle.get("schema_version"), "trip_bundle.v2")
        self.assertEqual(bundle["trip"]["days"], 3)
        self.assertEqual(bundle["trip"]["travelers"], 2)
        self.assertEqual(bundle["trip"]["travel_regions"], ["mainland_china", "overseas"])
        self.assertEqual(bundle["trip"]["border_crossing"]["type"], "mainland_hmt")
        self.assertEqual(len(bundle["daily_plans"]), 3)

        # 2. FX Snapshot covers HKD & MOP; 12306 cross-border CN<->HK rail; zero amap in HK/MO
        fx_pairs = {(fx["base"], fx["quote"]) for fx in bundle["fx_rates"]}
        self.assertTrue(any("HKD" in p for p in fx_pairs))
        self.assertTrue(any("MOP" in p for p in fx_pairs))
        src_pids = {s["provider_id"] for s in bundle["sources"]}
        self.assertIn("12306", src_pids)
        self.assertIn("hk_mtr", src_pids)
        self.assertNotIn("amap", src_pids)

        # 3. Multi-option comparison: >= 2 applicable options + self-drive not_applicable
        opts_by_id = {opt["id"]: opt for opt in bundle["transport_options"]}
        applicable_opts = [opt for opt in bundle["transport_options"] if opt["applicability"] == "applicable"]
        self.assertGreaterEqual(len(applicable_opts), 2)
        self.assertIn("opt-hsr-ferry", opts_by_id)
        self.assertEqual(opts_by_id["opt-hsr-ferry"]["applicability"], "applicable")

        # 4. Separate HK & MO hmt_crossing Entry Advisories
        entries = bundle["travel_prep"]["entry_advisories"]
        hmt_entries = [e for e in entries if e.get("scope") == "hmt_crossing"]
        self.assertEqual(sorted(e["jurisdictions"] for e in hmt_entries), [["HK"], ["MO"]])

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)

            # 5. Deterministic reconciliation: cost_compare.py & refuel_charge_planner.py
            cost_res = run_cli([PY, "scripts/cost_compare.py", str(HMT_GOLDEN)])
            computed_cost = json.loads(cost_res.stdout)
            self.assertEqual(computed_cost, bundle["cost_comparison"])
            self.assertEqual(computed_cost["recommendation_status"], "recommended")
            self.assertEqual(computed_cost["recommended_option_id"], "opt-hsr-ferry")

            energy_res = run_cli([PY, "scripts/refuel_charge_planner.py", str(HMT_GOLDEN)])
            computed_energy = json.loads(energy_res.stdout)
            self.assertEqual(computed_energy, bundle["energy_plan"])

            # 6. Strict validation: ZERO errors, ZERO warnings
            val_res = run_cli([PY, "scripts/validate_trip_bundle.py", str(HMT_GOLDEN), "--strict", "--json"])
            val_data = json.loads(val_res.stdout)
            self.assertTrue(val_data["valid"])
            self.assertEqual(val_data["errors"], [])
            self.assertEqual(val_data["warnings"], [])

            # 7. PDF render (simple engine): Page 2b multi-currency ledger, bilingual tables, 1-page Page 4.5
            html_path = tmpdir / "hmt.html"
            simple_pdf = tmpdir / "hmt_simple.pdf"
            run_cli(
                [
                    PY,
                    "scripts/render_pdf.py",
                    str(HMT_GOLDEN),
                    str(simple_pdf),
                    "--html-output",
                    str(html_path),
                    "--pdf-engine",
                    "simple",
                ]
            )
            html_text = html_path.read_text(encoding="utf-8")
            simple_bytes = simple_pdf.read_bytes()
            self.assertTrue(simple_bytes.startswith(b"%PDF"))
            simple_pages = count_pdf_pages(simple_bytes)
            sections = extract_sections(html_text)
            section_ids = [pid for pid, _, _ in sections]
            self.assertEqual(simple_pages, len(sections))
            self.assertEqual(extract_footers(html_text), [f"第 {i} / {simple_pages} 页" for i in range(1, simple_pages + 1)])

            self.assertIn("costs-ledger", section_ids)
            ledger_html = next(body for pid, _, body in sections if pid == "costs-ledger")
            self.assertIn("HKD", ledger_html)
            self.assertIn("MOP", ledger_html)
            reco_opt = next(o for o in computed_cost["options"] if o["option_id"] == "opt-hsr-ferry")
            _assert_ledger_reconciles_total(self, ledger_html, reco_opt["total"])

            tp_pages = [(pid, body) for pid, cls, body in sections if "travel-prep" in cls]
            self.assertEqual(len(tp_pages), 1)
            self.assertIn("港澳台签注", tp_pages[0][1])

            hotel_html = next(body for _pid, cls, body in sections if "hotels" in cls)
            self.assertIn("当地原文名与导航地址", hotel_html)
            day1_html = next(body for pid, _, body in sections if pid == "day-1")
            self.assertIn("当地原文与地址", day1_html)


class TestM2GoldenJapanRedlineTokyoOsaka(unittest.TestCase):
    """M2 Golden 2 (Prompt 5): Shanghai -> Tokyo + Osaka 6d, CN->JP redline, Shinkansen reference_range, JPY 0dp, red-eye."""

    def test_japan_golden_end_to_end_redline_estimated_jpy0dp_redeye_and_strict_zero_warnings(self) -> None:
        self.assertTrue(JP_REDLINE_GOLDEN.exists(), f"Missing M2 Golden 2 fixture: {JP_REDLINE_GOLDEN}")
        bundle = json.loads(JP_REDLINE_GOLDEN.read_text(encoding="utf-8"))

        # 1. Trip baseline: 6 days, international CN -> JP
        self.assertEqual(bundle.get("schema_version"), "trip_bundle.v2")
        self.assertEqual(bundle["trip"]["days"], 6)
        self.assertEqual(bundle["trip"]["travelers"], 2)
        self.assertEqual(bundle["trip"]["travel_regions"], ["mainland_china", "overseas"])
        self.assertEqual(bundle["trip"]["border_crossing"]["type"], "international")
        self.assertEqual(bundle["trip"]["traveler_documents"]["driver_license_jurisdictions"], ["CN"])
        self.assertEqual(len(bundle["daily_plans"]), 6)

        # 2. CN -> JP driving redline: flight_rental is not_applicable with statutory reason & high-severity risk
        opts_by_id = {opt["id"]: opt for opt in bundle["transport_options"]}
        self.assertEqual(opts_by_id["opt-jp-rental"]["applicability"], "not_applicable")
        reason = opts_by_id["opt-jp-rental"].get("not_applicable_reason", "")
        self.assertTrue("1949" in reason or "日内瓦" in reason or "驾照红线" in reason)
        self.assertTrue(any(r.get("code") == "driver_license_ineligible" for r in bundle["risks"]))

        # 3. Shinkansen ticket uses reference_range & early-arrival pre-night hotel reconciliation
        shinkansen_tkt = next(t for t in bundle["tickets"] if t["id"] == "tkt-shinkansen-tyo-osa")
        self.assertEqual(shinkansen_tkt["fare_status"], "reference_range")
        self.assertEqual(shinkansen_tkt["fare_range"]["currency"], "JPY")
        tokyo_hotel = next(h for h in bundle["hotels"] if h["id"] == "hotel-tokyo-shinjuku")
        self.assertTrue(tokyo_hotel.get("includes_early_checkin_night"))

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)

            # 4. Deterministic cost_compare & refuel_charge_planner reconciliation
            cost_res = run_cli([PY, "scripts/cost_compare.py", str(JP_REDLINE_GOLDEN)])
            computed_cost = json.loads(cost_res.stdout)
            self.assertEqual(computed_cost, bundle["cost_comparison"])
            self.assertEqual(computed_cost["recommendation_status"], "estimated_recommended")
            self.assertEqual(computed_cost["recommended_option_id"], "opt-flight-shinkansen")
            reco_opt = next(o for o in computed_cost["options"] if o["option_id"] == "opt-flight-shinkansen")
            self.assertEqual(reco_opt["status"], "estimated")
            self.assertIsNotNone(reco_opt["total_range"])

            # Verify JPY 0-decimal per-component rounding when settled in JPY
            jpy_variant = copy.deepcopy(bundle)
            jpy_variant["trip"]["currency"] = "JPY"
            jpy_path = tmpdir / "jp_jpy_settlement.json"
            jpy_path.write_text(json.dumps(jpy_variant, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            jpy_cost = json.loads(run_cli([PY, "scripts/cost_compare.py", str(jpy_path)]).stdout)
            jpy_reco = next(o for o in jpy_cost["options"] if o["option_id"] == "opt-flight-shinkansen")
            self.assertNotIn(".", str(jpy_reco["total"]))
            comp_sum = sum(Decimal(v) for v in jpy_reco["components"].values())
            self.assertEqual(comp_sum, Decimal(jpy_reco["total"]))
            for comp_val in jpy_reco["components"].values():
                self.assertNotIn(".", str(comp_val), f"JPY component must be 0dp integer: {comp_val}")

            energy_res = run_cli([PY, "scripts/refuel_charge_planner.py", str(JP_REDLINE_GOLDEN)])
            computed_energy = json.loads(energy_res.stdout)
            self.assertEqual(computed_energy, bundle["energy_plan"])

            # 5. Strict validation: ZERO errors, ZERO warnings
            val_res = run_cli([PY, "scripts/validate_trip_bundle.py", str(JP_REDLINE_GOLDEN), "--strict", "--json"])
            val_data = json.loads(val_res.stdout)
            self.assertTrue(val_data["valid"])
            self.assertEqual(val_data["errors"], [])
            self.assertEqual(val_data["warnings"], [])

            # 6. PDF render (simple engine): JPY 0dp formatting, estimated range, red-eye & early check-in, JP bilingual, Travel Prep
            html_path = tmpdir / "jp.html"
            simple_pdf = tmpdir / "jp_simple.pdf"
            run_cli(
                [
                    PY,
                    "scripts/render_pdf.py",
                    str(JP_REDLINE_GOLDEN),
                    str(simple_pdf),
                    "--html-output",
                    str(html_path),
                    "--pdf-engine",
                    "simple",
                ]
            )
            html_text = html_path.read_text(encoding="utf-8")
            simple_bytes = simple_pdf.read_bytes()
            self.assertTrue(simple_bytes.startswith(b"%PDF"))
            simple_pages = count_pdf_pages(simple_bytes)
            sections = extract_sections(html_text)
            self.assertEqual(simple_pages, len(sections))
            self.assertEqual(extract_footers(html_text), [f"第 {i} / {simple_pages} 页" for i in range(1, simple_pages + 1)])

            ledger_html = next(body for pid, _, body in sections if pid == "costs-ledger")
            self.assertNotRegex(ledger_html, r"JPY\s+[\d,]+\.\d{2}")
            _assert_ledger_reconciles_total(self, ledger_html, reco_opt["total"])

            day1_html = next(body for pid, _, body in sections if pid == "day-1")
            self.assertIn("MU575", day1_html)
            self.assertIn("+1天", day1_html)
            day2_html = next(body for pid, _, body in sections if pid == "day-2")
            self.assertIn("含早到提前入住夜", day2_html)
            hotel_html = next(body for _pid, cls, body in sections if "hotels" in cls)
            self.assertIn("京王プラザホテル東京", hotel_html)
            tp_pages = [(pid, body) for pid, cls, body in sections if "travel-prep" in cls]
            self.assertEqual(len(tp_pages), 1)
            self.assertIn("Visit Japan Web", tp_pages[0][1])


class TestM2GoldenSchengenOpenJawDrive(unittest.TestCase):
    """M2 Golden 3 (Prompt 6): Shanghai -> Paris -> Zurich/Milan 9d open-jaw EUR+CHF EV drive & Page 4.5 2-page split."""

    def test_schengen_golden_openjaw_multicurrency_vignette_ztl_page45_split_and_strict_zero_warnings(self) -> None:
        self.assertTrue(SCHENGEN_GOLDEN.exists(), f"Missing M2 Golden 3 fixture: {SCHENGEN_GOLDEN}")
        bundle = json.loads(SCHENGEN_GOLDEN.read_text(encoding="utf-8"))

        # 1. Trip baseline: 9 days, 3 travelers, open-jaw FR -> CH -> IT
        self.assertEqual(bundle.get("schema_version"), "trip_bundle.v2")
        self.assertEqual(bundle["trip"]["days"], 9)
        self.assertEqual(bundle["trip"]["travelers"], 3)
        self.assertEqual(bundle["trip"]["travel_regions"], ["mainland_china", "overseas"])
        self.assertEqual(bundle["trip"]["border_crossing"]["type"], "international")
        self.assertEqual(len(bundle["daily_plans"]), 9)

        # 2. Both international & schengen_internal border crossings + EUR & CHF FX Snapshot
        leg_bcs = {
            (lg.get("border_crossing") or {}).get("type")
            for opt in bundle["transport_options"]
            for lg in opt.get("legs") or []
        }
        self.assertIn("international", leg_bcs)
        self.assertIn("schengen_internal", leg_bcs)
        fx_curs = {fx["base"] for fx in bundle["fx_rates"]} | {fx["quote"] for fx in bundle["fx_rates"]}
        self.assertTrue({"EUR", "CHF"}.issubset(fx_curs))

        # 3. Consolidated schengen_area Entry Advisory + FR/CH/IT Driving Advisories (> 4 total -> Page 4.5 2-page split)
        entry_advs = bundle["travel_prep"]["entry_advisories"]
        drive_advs = bundle["travel_prep"]["driving_advisories"]
        self.assertTrue(
            any(e.get("scope") == "schengen_area" and {"FR", "CH", "IT"}.issubset(set(e.get("jurisdictions", []))) for e in entry_advs)
        )
        self.assertEqual({d["jurisdiction"] for d in drive_advs}, {"FR", "CH", "IT"})
        self.assertGreater(len(entry_advs) + len(drive_advs), 4)

        # 4. Mandatory driving risk mirrors present + overseas EV charging POIs carry local_name
        risk_codes = {r["code"] for r in bundle["risks"]}
        self.assertTrue(
            {"vignette_required", "restricted_driving_zone", "cross_border_rental_authorization"}.issubset(risk_codes)
        )
        self.assertTrue(bundle["energy_pois"])
        self.assertTrue(all(p.get("local_name") for p in bundle["energy_pois"]))

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)

            # 5. Deterministic cost_compare & refuel_charge_planner reconciliation
            cost_res = run_cli([PY, "scripts/cost_compare.py", str(SCHENGEN_GOLDEN)])
            computed_cost = json.loads(cost_res.stdout)
            self.assertEqual(computed_cost, bundle["cost_comparison"])
            self.assertEqual(computed_cost["recommended_option_id"], "opt-flight-rental")
            self.assertIn(computed_cost["recommendation_status"], ("recommended", "estimated_recommended"))

            energy_res = run_cli([PY, "scripts/refuel_charge_planner.py", str(SCHENGEN_GOLDEN)])
            computed_energy = json.loads(energy_res.stdout)
            self.assertEqual(computed_energy, bundle["energy_plan"])
            ev_legs = computed_energy["options"][0]["vehicles"][0]["legs"]
            self.assertTrue(any(lg.get("stops") for lg in ev_legs))
            self.assertTrue(ev_legs[-1].get("return_refuel_reminder"))

            # 6. Strict validation: ZERO errors, ZERO warnings
            val_res = run_cli([PY, "scripts/validate_trip_bundle.py", str(SCHENGEN_GOLDEN), "--strict", "--json"])
            val_data = json.loads(val_res.stdout)
            self.assertTrue(val_data["valid"])
            self.assertEqual(val_data["errors"], [])
            self.assertEqual(val_data["warnings"], [])

            # 7. PDF render (simple engine): EUR+CHF Page 2b ledger, Page 4.5 2-page split (travel-prep-1 & travel-prep-2), EV guidance
            html_path = tmpdir / "schengen.html"
            simple_pdf = tmpdir / "schengen_simple.pdf"
            run_cli(
                [
                    PY,
                    "scripts/render_pdf.py",
                    str(SCHENGEN_GOLDEN),
                    str(simple_pdf),
                    "--html-output",
                    str(html_path),
                    "--pdf-engine",
                    "simple",
                ]
            )
            html_text = html_path.read_text(encoding="utf-8")
            simple_bytes = simple_pdf.read_bytes()
            self.assertTrue(simple_bytes.startswith(b"%PDF"))
            simple_pages = count_pdf_pages(simple_bytes)
            sections = extract_sections(html_text)
            self.assertEqual(simple_pages, len(sections))
            self.assertEqual(extract_footers(html_text), [f"第 {i} / {simple_pages} 页" for i in range(1, simple_pages + 1)])

            reco_opt = next(o for o in computed_cost["options"] if o["option_id"] == "opt-flight-rental")
            ledger_html = next(body for pid, _, body in sections if pid == "costs-ledger")
            self.assertIn("EUR", ledger_html)
            self.assertIn("CHF", ledger_html)
            _assert_ledger_reconciles_total(self, ledger_html, reco_opt["total"])

            tp_pages = [(pid, body) for pid, cls, body in sections if "travel-prep" in cls]
            self.assertEqual([pid for pid, _ in tp_pages], ["travel-prep-1", "travel-prep-2"])
            self.assertIn("e-Vignette", tp_pages[1][1])
            self.assertIn("ZTL", tp_pages[1][1])
            self.assertIn("CCS2", tp_pages[1][1])


class TestM2GoldenDegradedIdlUs(unittest.TestCase):
    """M2 Golden 4 (Prompt 7): Shanghai -> US West Coast 5d keyless degraded + bidirectional IDL + Blocked Contender."""

    EXPECTED_WARNING_CODES = frozenset({"overseas_poi_unverified", "toll_estimate_unverified"})

    def test_degraded_idl_us_golden_passes_normal_exact_warnings_fails_strict_and_renders_idl_bc_pdf(self) -> None:
        self.assertTrue(DEGRADED_IDL_US_GOLDEN.exists(), f"Missing M2 Golden 4 fixture: {DEGRADED_IDL_US_GOLDEN}")
        bundle = json.loads(DEGRADED_IDL_US_GOLDEN.read_text(encoding="utf-8"))

        # 1. Trip baseline: 5 days, bidirectional IDL repeat (Day 2) + skip (Day 5)
        self.assertEqual(bundle.get("schema_version"), "trip_bundle.v2")
        self.assertEqual(bundle["trip"]["days"], 5)
        self.assertEqual(bundle["trip"]["travelers"], 2)
        self.assertEqual(bundle["trip"]["travel_regions"], ["mainland_china", "overseas"])
        self.assertEqual(bundle["trip"]["border_crossing"]["type"], "international")
        self.assertEqual(len(bundle["daily_plans"]), 5)
        self.assertEqual(bundle["daily_plans"][1].get("date_repeat_reason"), "date_line_crossing")
        self.assertEqual(bundle["daily_plans"][4].get("date_gap_reason"), "date_line_crossing")

        # 2. Historical climate + CC BY 4.0 attribution; keyless hotel omits poi_source_id; ORS route missing_estimate
        self.assertTrue(all(d["weather"]["coverage_status"] == "historical_climate" for d in bundle["daily_plans"]))
        om_sources = [s for s in bundle["sources"] if s.get("provider_id") == "open_meteo"]
        self.assertTrue(om_sources)
        self.assertIn("CC BY 4.0", om_sources[0].get("attribution", ""))
        self.assertTrue(any(not h.get("poi_source_id") for h in bundle["hotels"]))
        self.assertTrue(any(r.get("toll_status") == "missing_estimate" and r.get("has_tolls") is True for r in bundle["routes"]))
        risk_codes = {r["code"] for r in bundle["risks"]}
        self.assertTrue({"overseas_poi_unverified", "toll_estimate_unverified"}.issubset(risk_codes))

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)

            # 3. Deterministic cost_compare & refuel_charge_planner: conditional + Blocked Contender
            cost_res = run_cli([PY, "scripts/cost_compare.py", str(DEGRADED_IDL_US_GOLDEN)])
            computed_cost = json.loads(cost_res.stdout)
            self.assertEqual(computed_cost, bundle["cost_comparison"])
            self.assertEqual(computed_cost["recommendation_status"], "conditional")
            self.assertEqual(computed_cost["recommended_option_id"], "opt-flight-rental")
            self.assertEqual(
                [bc["option_id"] for bc in computed_cost["blocked_contenders"]],
                ["opt-flight-rail-degraded"],
            )
            bc_opt = next(o for o in computed_cost["options"] if o["option_id"] == "opt-flight-rail-degraded")
            self.assertEqual(bc_opt["status"], "incomplete")
            self.assertTrue(bc_opt["is_blocked_contender"])
            self.assertTrue(bc_opt["missing_required"])

            energy_res = run_cli([PY, "scripts/refuel_charge_planner.py", str(DEGRADED_IDL_US_GOLDEN)])
            computed_energy = json.loads(energy_res.stdout)
            self.assertEqual(computed_energy, bundle["energy_plan"])

            # 4. Dual-path validation: normal PASSES (valid: true, exact warning set), --strict EXITS NON-ZERO!
            norm_res = run_cli([PY, "scripts/validate_trip_bundle.py", str(DEGRADED_IDL_US_GOLDEN), "--json"])
            norm_data = json.loads(norm_res.stdout)
            self.assertTrue(norm_data["valid"])
            self.assertEqual(norm_data["errors"], [])
            actual_warn_codes = {w["code"] for w in norm_data["warnings"]}
            self.assertEqual(actual_warn_codes, self.EXPECTED_WARNING_CODES)

            strict_res = run_cli(
                [PY, "scripts/validate_trip_bundle.py", str(DEGRADED_IDL_US_GOLDEN), "--strict", "--json"],
                check=False,
            )
            self.assertNotEqual(strict_res.returncode, 0, "Degraded fixture MUST exit non-zero under --strict")
            strict_data = json.loads(strict_res.stdout)
            self.assertFalse(strict_data["valid"])
            self.assertEqual(strict_data["errors"], [])
            self.assertEqual({w["code"] for w in strict_data["warnings"]}, self.EXPECTED_WARNING_CODES)

            # 5. PDF render (simple engine): conditional Blocked Contender banner, IDL badges, historical climate, CC BY 4.0
            html_path = tmpdir / "us_idl.html"
            simple_pdf = tmpdir / "us_idl_simple.pdf"
            run_cli(
                [
                    PY,
                    "scripts/render_pdf.py",
                    str(DEGRADED_IDL_US_GOLDEN),
                    str(simple_pdf),
                    "--html-output",
                    str(html_path),
                    "--pdf-engine",
                    "simple",
                ]
            )
            html_text = html_path.read_text(encoding="utf-8")
            simple_bytes = simple_pdf.read_bytes()
            self.assertTrue(simple_bytes.startswith(b"%PDF"))
            simple_pages = count_pdf_pages(simple_bytes)
            sections = extract_sections(html_text)
            self.assertEqual(simple_pages, len(sections))
            self.assertEqual(extract_footers(html_text), [f"第 {i} / {simple_pages} 页" for i in range(1, simple_pages + 1)])

            overview_html = next(body for pid, _, body in sections if pid == "overview")
            self.assertIn("条件推荐预警", overview_html)
            self.assertIn("Blocked Contender", overview_html)

            day1_html = next(body for pid, _, body in sections if pid == "day-1")
            day2_html = next(body for pid, _, body in sections if pid == "day-2")
            day4_html = next(body for pid, _, body in sections if pid == "day-4")
            day5_html = next(body for pid, _, body in sections if pid == "day-5")
            for day_html in (day1_html, day2_html, day4_html, day5_html):
                self.assertIn("跨国际日期变更线", day_html)
            self.assertIn("历史同期气候参考", day1_html)

            src_html = next(body for _pid, cls, body in sections if "source-index" in cls)
            self.assertIn("Open-Meteo.com (CC BY 4.0)", src_html)
            self.assertIn("openrouteservice.org", src_html)


class TestM2GoldenChromeParity(unittest.TestCase):
    """Parallel Chrome vs simple 1:1 PDF page parity across all 4 M2 Golden fixtures."""

    def test_all_four_m2_golden_fixtures_chrome_vs_simple_1_to_1_parity(self) -> None:
        ensure_chrome_or_skip(self)

        targets = (
            ("hmt", HMT_GOLDEN, 9),
            ("jp", JP_REDLINE_GOLDEN, 12),
            ("schengen", SCHENGEN_GOLDEN, 16),
            ("us_idl", DEGRADED_IDL_US_GOLDEN, 11),
        )

        def _check_one(stem: str, fixture: Path, tmpdir: Path) -> tuple[str, int, int, int]:
            html_path = tmpdir / f"{stem}.html"
            simple_pdf = tmpdir / f"{stem}_simple.pdf"
            chrome_pdf = tmpdir / f"{stem}_chrome.pdf"
            run_cli(
                [
                    PY,
                    "scripts/render_pdf.py",
                    str(fixture),
                    str(simple_pdf),
                    "--html-output",
                    str(html_path),
                    "--pdf-engine",
                    "simple",
                ]
            )
            run_cli(
                [
                    PY,
                    "scripts/render_pdf.py",
                    str(fixture),
                    str(chrome_pdf),
                    "--pdf-engine",
                    "chrome",
                ]
            )
            simple_bytes = simple_pdf.read_bytes()
            chrome_bytes = chrome_pdf.read_bytes()
            self.assertTrue(simple_bytes.startswith(b"%PDF"))
            self.assertTrue(chrome_bytes.startswith(b"%PDF"))
            hex_tokens = re.findall(rb"<([0-9A-F]+)>\s*Tj", simple_bytes)
            self.assertTrue(hex_tokens, f"{stem}: expected UTF-16-BE text objects in simple PDF")
            decoded = "".join(bytes.fromhex(tok.decode("ascii")).decode("utf-16-be") for tok in hex_tokens)
            self.assertFalse(any(ord(ch) > 0xFFFF for ch in decoded), f"{stem}: non-BMP surrogate in simple PDF")
            section_count = len(extract_sections(html_path.read_text(encoding="utf-8")))
            return stem, count_pdf_pages(simple_bytes), count_pdf_pages(chrome_bytes), section_count

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = [pool.submit(_check_one, stem, fixture, tmpdir) for stem, fixture, _ in targets]
                results = [fut.result() for fut in futures]

            min_pages_by_stem = {stem: min_p for stem, _, min_p in targets}
            for stem, simple_pages, chrome_pages, section_count in results:
                self.assertEqual(
                    chrome_pages,
                    simple_pages,
                    f"{stem}: Chrome ({chrome_pages}) != simple ({simple_pages}) page count",
                )
                self.assertEqual(
                    chrome_pages,
                    section_count,
                    f"{stem}: PDF pages ({chrome_pages}) != pre-paginated HTML sections ({section_count})",
                )
                self.assertGreaterEqual(chrome_pages, min_pages_by_stem[stem])


class TestM2GoldenNegativeMutations(unittest.TestCase):
    """Programmatic negative mutations verifying M2 validator guardrails catch regressions on Golden fixtures."""

    def _validate_mutated(self, bundle: dict[str, Any], tmpdir: Path, name: str) -> dict[str, Any]:
        p = tmpdir / f"{name}.json"
        p.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        res = run_cli([PY, "scripts/validate_trip_bundle.py", str(p), "--json"], check=False)
        return json.loads(res.stdout)

    def test_hmt_negative_mutations_amap_overseas_and_merged_hmt_entry(self) -> None:
        base = json.loads(HMT_GOLDEN.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)

            # 1. Injecting Amap into HK hotel POI must hard-fail
            bad_amap = copy.deepcopy(base)
            bad_amap["sources"].append(
                {
                    "id": "src-bad-amap-hk",
                    "provider": "Amap MCP",
                    "provider_id": "amap",
                    "label": "错误越区高德香港 POI",
                    "retrieved_at": "2026-10-08T09:00:00+08:00",
                    "details": "违规越区测试",
                }
            )
            bad_amap["hotels"][0]["poi_source_id"] = "src-bad-amap-hk"
            data = self._validate_mutated(bad_amap, tmpdir, "hmt_amap")
            self.assertFalse(data["valid"])
            self.assertTrue(any("amap" in e.lower() for e in data["errors"]), data["errors"])

            # 2. Merging HK + MO into a single hmt_crossing advisory must hard-fail
            bad_hmt_merge = copy.deepcopy(base)
            bad_hmt_merge["travel_prep"]["entry_advisories"] = [
                {
                    **bad_hmt_merge["travel_prep"]["entry_advisories"][0],
                    "jurisdictions": ["HK", "MO"],
                }
            ]
            data2 = self._validate_mutated(bad_hmt_merge, tmpdir, "hmt_merged")
            self.assertFalse(data2["valid"])
            self.assertTrue(any("hmt_crossing" in e for e in data2["errors"]), data2["errors"])

    def test_japan_negative_mutations_cn_jp_redline_and_12306_pure_overseas_rail(self) -> None:
        base = json.loads(JP_REDLINE_GOLDEN.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)

            # 1. Enabling CN -> JP rental driving option must trigger statutory redline hard error
            bad_jp_drive = copy.deepcopy(base)
            bad_jp_drive["routes"].append(
                {
                    "id": "route-jp-bad-drive",
                    "mode": "rental_car",
                    "origin": {"name_zh": "东京", "jurisdiction": "JP", "timezone": "Asia/Tokyo"},
                    "destination": {"name_zh": "大阪", "jurisdiction": "JP", "timezone": "Asia/Tokyo"},
                    "travel_regions": ["overseas"],
                    "distance_km": 500.0,
                    "duration_min": 360,
                    "toll_status": "provided",
                    "toll": {"amount": "12000", "currency": "JPY"},
                    "source_id": "src-tomtom-jp",
                }
            )
            jp_rental = next(o for o in bad_jp_drive["transport_options"] if o["id"] == "opt-jp-rental")
            jp_rental["applicability"] = "applicable"
            jp_rental["not_applicable_reason"] = None
            jp_rental["legs"] = [
                {
                    "id": "leg-jp-illegal-drive",
                    "role": "intercity",
                    "mode": "rental_car",
                    "origin": {"name_zh": "东京", "jurisdiction": "JP", "timezone": "Asia/Tokyo"},
                    "destination": {"name_zh": "大阪", "jurisdiction": "JP", "timezone": "Asia/Tokyo"},
                    "border_crossing": {"type": "none", "from_jurisdiction": "JP", "to_jurisdiction": "JP"},
                    "route_id": "route-jp-bad-drive",
                    "day_index": 4,
                }
            ]
            data = self._validate_mutated(bad_jp_drive, tmpdir, "jp_redline")
            self.assertFalse(data["valid"])
            self.assertTrue(any("redline" in e.lower() and "JP" in e for e in data["errors"]), data["errors"])

            # 2. Citing 12306 on pure-overseas Shinkansen rail must hard-fail
            bad_12306 = copy.deepcopy(base)
            bad_12306["sources"].append(
                {
                    "id": "src-bad-12306-jp",
                    "provider": "12306 MCP",
                    "provider_id": "12306",
                    "label": "错误 12306 新干线",
                    "retrieved_at": "2026-10-01T09:00:00+08:00",
                    "details": "违规纯海外铁路测试",
                }
            )
            shinkansen = next(t for t in bad_12306["tickets"] if t["id"] == "tkt-shinkansen-tyo-osa")
            shinkansen["provider"] = "12306 MCP"
            shinkansen["source_id"] = "src-bad-12306-jp"
            data2 = self._validate_mutated(bad_12306, tmpdir, "jp_12306")
            self.assertFalse(data2["valid"])
            self.assertTrue(any("12306" in e for e in data2["errors"]), data2["errors"])

    def test_schengen_negative_mutations_missing_vignette_ztl_and_cross_border_rental_risks(self) -> None:
        base = json.loads(SCHENGEN_GOLDEN.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            for missing_code in (
                "vignette_required",
                "restricted_driving_zone",
                "cross_border_rental_authorization",
            ):
                mut = copy.deepcopy(base)
                mut["risks"] = [r for r in mut["risks"] if r.get("code") != missing_code]
                data = self._validate_mutated(mut, tmpdir, f"schengen_no_{missing_code}")
                self.assertFalse(data["valid"], f"Expected failure when removing {missing_code}")
                self.assertTrue(
                    any(missing_code in e for e in data["errors"]),
                    f"Expected error mentioning {missing_code}, got {data['errors']}",
                )

    def test_us_degraded_idl_negative_mutations_confirmed_zero_toll_missing_poi_risk_and_fake_idl(self) -> None:
        base = json.loads(DEGRADED_IDL_US_GOLDEN.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)

            # 1. Non-pricing ORS tolled route claiming confirmed_zero must hard-fail
            bad_toll = copy.deepcopy(base)
            ors_route = next(r for r in bad_toll["routes"] if r["id"] == "route-lax-sb-ors")
            ors_route["toll_status"] = "confirmed_zero"
            ors_route["toll"] = {"amount": "0", "currency": "USD"}
            data = self._validate_mutated(bad_toll, tmpdir, "us_confirmed_zero")
            self.assertFalse(data["valid"])
            self.assertTrue(any("confirmed_zero" in e for e in data["errors"]), data["errors"])

            # 2. Removing overseas_poi_unverified risk while omitting poi_source_id must hard-fail
            bad_poi = copy.deepcopy(base)
            bad_poi["risks"] = [r for r in bad_poi["risks"] if r.get("code") != "overseas_poi_unverified"]
            data2 = self._validate_mutated(bad_poi, tmpdir, "us_missing_poi_risk")
            self.assertFalse(data2["valid"])
            self.assertTrue(any("overseas_poi_unverified" in e for e in data2["errors"]), data2["errors"])

            # 3. Abusing date_gap_reason="date_line_crossing" on a normal +1 day (Day 3) must hard-fail
            bad_idl = copy.deepcopy(base)
            bad_idl["daily_plans"][2]["date_gap_reason"] = "date_line_crossing"
            data3 = self._validate_mutated(bad_idl, tmpdir, "us_fake_idl")
            self.assertFalse(data3["valid"])
            self.assertTrue(any("date_gap_reason" in e for e in data3["errors"]), data3["errors"])




