"""M1 Golden fixture end-to-end tests and static Skill/doc contract gates (Issue #21)."""

from __future__ import annotations

import copy
import json
import re
import tempfile
import unittest
from pathlib import Path

from tests.helpers import (
    FIXTURES_DIR,
    PY,
    count_pdf_pages,
    find_chrome,
    require_chrome_enabled,
    run_cli,
)

MILESTONE = "m1"

WORKTREE_ROOT = FIXTURES_DIR.parent
V2_FIXTURES_DIR = FIXTURES_DIR / "v2"
SANYA_GOLDEN = V2_FIXTURES_DIR / "cn_flight_rental_sanya.json"
HANGZHOU_GOLDEN = V2_FIXTURES_DIR / "cn_ev_multiday_hangzhou.json"


def _extract_sections(html_text: str) -> list[tuple[str, str, str]]:
    pattern = re.compile(
        r'<section\s+class="([^"]*page[^"]*)"\s+id="([^"]+)">(.*?)</section>',
        re.S,
    )
    return [(m.group(2), m.group(1), m.group(3)) for m in pattern.finditer(html_text)]


def _extract_footers(html_text: str) -> list[str]:
    return re.findall(r'<span class="footer-page">([^<]+)</span>', html_text)


class TestM1GoldenSanyaFlightRental(unittest.TestCase):
    """M1 Golden 1: Beijing -> Sanya 6-day domestic sea-crossing flight + unknown-model rental."""

    def test_sanya_golden_end_to_end_cost_energy_strict_validation_and_dual_engine_pdf(self) -> None:
        self.assertTrue(SANYA_GOLDEN.exists(), f"Missing M1 Golden fixture: {SANYA_GOLDEN}")
        bundle = json.loads(SANYA_GOLDEN.read_text(encoding="utf-8"))

        # Schema & trip baseline
        self.assertEqual(bundle.get("schema_version"), "trip_bundle.v2")
        self.assertEqual(bundle["trip"]["days"], 6)
        self.assertEqual(bundle["trip"]["travel_regions"], ["mainland_china"])
        self.assertEqual(bundle["trip"]["border_crossing"]["type"], "none")
        self.assertEqual(len(bundle["daily_plans"]), 6)

        # Options: flight_rental + flight_transit applicable, self_drive not_applicable with reason
        opts_by_id = {opt["id"]: opt for opt in bundle["transport_options"]}
        self.assertEqual(opts_by_id["flight_rental"]["applicability"], "applicable")
        self.assertEqual(opts_by_id["flight_transit"]["applicability"], "applicable")
        self.assertEqual(opts_by_id["self_drive"]["applicability"], "not_applicable")
        self.assertTrue(opts_by_id["self_drive"].get("not_applicable_reason"))

        # Unknown-model rental vehicle (no explicit model / usable_range_km -> conservative preset)
        rental_veh = next(v for v in bundle["vehicles"] if v.get("ownership") == "rental")
        self.assertNotIn("model", rental_veh)
        self.assertNotIn("usable_range_km", rental_veh)
        self.assertTrue(any(r.get("code") == "rental_vehicle_assumed" for r in bundle["risks"]))

        # Open-Meteo > 4 days exact forecast with CC BY 4.0 attribution
        om_sources = [s for s in bundle["sources"] if s.get("provider_id") == "open_meteo"]
        self.assertTrue(om_sources, "Expected Open-Meteo weather source in Sanya golden fixture")
        self.assertIn("CC BY 4.0", om_sources[0].get("attribution", ""))
        self.assertEqual(len(om_sources[0].get("covered_dates", [])), 6)

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)

            # 1. Reconcile cost_compare.py deterministic output
            cost_res = run_cli([PY, "scripts/cost_compare.py", str(SANYA_GOLDEN)])
            computed_cost = json.loads(cost_res.stdout)
            self.assertEqual(computed_cost, bundle["cost_comparison"])
            self.assertEqual(computed_cost["schema_version"], "cost_comparison.v2")
            self.assertEqual(computed_cost["recommendation_status"], "recommended")
            self.assertEqual(computed_cost["recommended_option_id"], "flight_rental")

            reco_opt = next(o for o in computed_cost["options"] if o["option_id"] == "flight_rental")
            self.assertGreater(len(reco_opt["components"]), 6)
            self.assertIn("ticket_taxes_and_baggage", reco_opt["components"])

            # 2. Reconcile refuel_charge_planner.py deterministic output
            energy_res = run_cli([PY, "scripts/refuel_charge_planner.py", str(SANYA_GOLDEN)])
            computed_energy = json.loads(energy_res.stdout)
            self.assertEqual(computed_energy, bundle["energy_plan"])
            self.assertEqual(computed_energy["schema_version"], "energy_plan.v2")
            veh_plan = computed_energy["options"][0]["vehicles"][0]
            self.assertEqual(veh_plan["spec_source"], "conservative_default")
            self.assertEqual(veh_plan["practical_range_km"], 440.0)
            self.assertTrue(veh_plan["needs_rental_vehicle_assumed_risk"])
            self.assertTrue(veh_plan["legs"][-1]["return_refuel_reminder"])

            # 3. validate_trip_bundle.py --strict --json: ZERO errors, ZERO warnings
            val_res = run_cli([PY, "scripts/validate_trip_bundle.py", str(SANYA_GOLDEN), "--strict", "--json"])
            val_data = json.loads(val_res.stdout)
            self.assertTrue(val_data["valid"])
            self.assertEqual(val_data["errors"], [])
            self.assertEqual(val_data["warnings"], [])

            # 4. render_pdf.py --pdf-engine simple: Page 2b triggered, zero Page 4.5, CC BY 4.0 & return refuel
            html_path = tmpdir / "sanya.html"
            simple_pdf = tmpdir / "sanya_simple.pdf"
            run_cli(
                [
                    PY,
                    "scripts/render_pdf.py",
                    str(SANYA_GOLDEN),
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

            sections = _extract_sections(html_text)
            section_ids = [pid for pid, _, _ in sections]
            section_classes = [cls for _, cls, _ in sections]
            self.assertEqual(simple_pages, len(sections))
            self.assertIn("costs-ledger", section_ids)
            self.assertFalse(any("travel-prep" in cls for cls in section_classes))
            self.assertIn("CC BY 4.0", html_text)
            self.assertNotIn("FX Snapshot", html_text)
            self.assertNotIn("出发前跨境核对清单", html_text)
            self.assertEqual(
                _extract_footers(html_text),
                [f"第 {i} / {simple_pages} 页" for i in range(1, simple_pages + 1)],
            )
            day6_html = next(body for pid, _, body in sections if pid == "day-6")
            self.assertTrue("还车" in day6_html and ("满油" in day6_html or "补能" in day6_html))

            # 5. Chrome vs simple 1:1 PDF page parity
            chrome = find_chrome()
            if chrome is None:
                if require_chrome_enabled():
                    self.fail("Chrome binary required (--require-chrome) but not found")
                self.skipTest("Chrome binary not found; skipping Chrome parity assertion")
            chrome_pdf = tmpdir / "sanya_chrome.pdf"
            run_cli(
                [
                    PY,
                    "scripts/render_pdf.py",
                    str(SANYA_GOLDEN),
                    str(chrome_pdf),
                    "--pdf-engine",
                    "chrome",
                ]
            )
            chrome_bytes = chrome_pdf.read_bytes()
            self.assertTrue(chrome_bytes.startswith(b"%PDF"))
            self.assertEqual(count_pdf_pages(chrome_bytes), simple_pages)


class TestM1GoldenHangzhouEvMultiday(unittest.TestCase):
    """M1 Golden 2: Shanghai -> Hangzhou/Northern Zhejiang 3-day owned EV + HSR + HSR-rental."""

    def test_hangzhou_golden_ev_cumulative_reset_4_profiles_5_section_fold_and_chrome_parity(self) -> None:
        self.assertTrue(HANGZHOU_GOLDEN.exists(), f"Missing M1 Golden fixture: {HANGZHOU_GOLDEN}")
        bundle = json.loads(HANGZHOU_GOLDEN.read_text(encoding="utf-8"))

        self.assertEqual(bundle.get("schema_version"), "trip_bundle.v2")
        self.assertEqual(bundle["trip"]["days"], 3)
        self.assertEqual(bundle["trip"]["travel_regions"], ["mainland_china"])
        self.assertEqual(bundle["trip"]["border_crossing"]["type"], "none")
        self.assertEqual(bundle.get("fx_rates"), [])
        self.assertNotIn("travel_prep", bundle)
        self.assertEqual(len(bundle["daily_plans"]), 3)

        opts_by_id = {opt["id"]: opt for opt in bundle["transport_options"]}
        for oid in ("self_drive", "hsr", "hsr_rental"):
            self.assertIn(oid, opts_by_id)
            self.assertEqual(opts_by_id[oid]["applicability"], "applicable")

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)

            # 1. Reconcile cost_compare.py & verify <= 6 non-zero components on primary option
            cost_res = run_cli([PY, "scripts/cost_compare.py", str(HANGZHOU_GOLDEN)])
            computed_cost = json.loads(cost_res.stdout)
            self.assertEqual(computed_cost, bundle["cost_comparison"])
            self.assertEqual(computed_cost["recommendation_status"], "recommended")
            self.assertEqual(computed_cost["recommended_option_id"], "self_drive")
            primary_opt = next(o for o in computed_cost["options"] if o["option_id"] == "self_drive")
            self.assertLessEqual(len(primary_opt["components"]), 6)

            # 2. Verify all 4 Preference Profiles run deterministically and differentiate trade-offs
            winners_by_profile: dict[str, str] = {}
            for profile in ("balanced", "budget_first", "time_first", "low_fatigue"):
                variant = copy.deepcopy(bundle)
                variant["trip"]["preferences"]["priority"] = profile
                variant_path = tmpdir / f"hz_{profile}.json"
                variant_path.write_text(json.dumps(variant, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                prof_res = run_cli([PY, "scripts/cost_compare.py", str(variant_path)])
                prof_cost = json.loads(prof_res.stdout)
                self.assertEqual(prof_cost["priority_profile"], profile)
                self.assertEqual(prof_cost["recommendation_status"], "recommended")
                winners_by_profile[profile] = prof_cost["recommended_option_id"]

            self.assertEqual(winners_by_profile["budget_first"], "self_drive")
            self.assertEqual(winners_by_profile["balanced"], "hsr")
            self.assertEqual(winners_by_profile["time_first"], "hsr_rental")
            self.assertEqual(winners_by_profile["low_fatigue"], "hsr")
            self.assertEqual(set(winners_by_profile.values()), {"self_drive", "hsr", "hsr_rental"})

            # 3. Reconcile refuel_charge_planner.py: cross-day cumulative charging stop + overnight reset
            energy_res = run_cli([PY, "scripts/refuel_charge_planner.py", str(HANGZHOU_GOLDEN)])
            computed_energy = json.loads(energy_res.stdout)
            self.assertEqual(computed_energy, bundle["energy_plan"])
            self.assertEqual(computed_energy["schema_version"], "energy_plan.v2")
            veh_plan = computed_energy["options"][0]["vehicles"][0]
            self.assertEqual(veh_plan["ownership"], "owned")
            self.assertEqual(veh_plan["energy_bucket"], "ev")
            legs = veh_plan["legs"]
            self.assertEqual(len(legs), 3)
            self.assertEqual(legs[0]["mandatory_stop_count"], 0)
            self.assertEqual(legs[1]["stop_trigger"], "cumulative")
            self.assertEqual(legs[1]["mandatory_stop_count"], 1)
            self.assertEqual(legs[1]["stops"][0]["status"], "poi_selected")
            self.assertTrue(legs[2]["overnight_charging_reset"])
            self.assertEqual(legs[2]["cumulative_km_before"], 0.0)
            self.assertEqual(legs[2]["mandatory_stop_count"], 0)

            # 4. validate_trip_bundle.py --strict --json: ZERO errors, ZERO warnings
            val_res = run_cli([PY, "scripts/validate_trip_bundle.py", str(HANGZHOU_GOLDEN), "--strict", "--json"])
            val_data = json.loads(val_res.stdout)
            self.assertTrue(val_data["valid"])
            self.assertEqual(val_data["errors"], [])
            self.assertEqual(val_data["warnings"], [])

            # 5. render_pdf.py --pdf-engine simple: pure Mainland China 5-section fold, zero overseas leakage
            html_path = tmpdir / "hangzhou.html"
            simple_pdf = tmpdir / "hangzhou_simple.pdf"
            run_cli(
                [
                    PY,
                    "scripts/render_pdf.py",
                    str(HANGZHOU_GOLDEN),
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

            sections = _extract_sections(html_text)
            section_ids = [pid for pid, _, _ in sections]
            section_classes = [cls for _, cls, _ in sections]
            self.assertEqual(simple_pages, len(sections))
            self.assertEqual(section_ids[0], "overview")
            self.assertTrue(section_ids[1].startswith("costs"))
            self.assertNotIn("costs-ledger", section_ids)
            self.assertFalse(any("travel-prep" in cls for cls in section_classes))
            self.assertNotIn("当地原文与地址", html_text)
            self.assertNotIn("当地原文名与导航地址", html_text)
            self.assertNotIn("FX Snapshot", html_text)
            self.assertNotIn("参考汇率", html_text)
            self.assertNotIn("出发前跨境核对清单", html_text)
            self.assertNotIn("Asia/Shanghai", html_text)
            self.assertEqual(
                _extract_footers(html_text),
                [f"第 {i} / {simple_pages} 页" for i in range(1, simple_pages + 1)],
            )

            # 6. Chrome vs simple 1:1 PDF page parity
            chrome = find_chrome()
            if chrome is None:
                if require_chrome_enabled():
                    self.fail("Chrome binary required (--require-chrome) but not found")
                self.skipTest("Chrome binary not found; skipping Chrome parity assertion")
            chrome_pdf = tmpdir / "hangzhou_chrome.pdf"
            run_cli(
                [
                    PY,
                    "scripts/render_pdf.py",
                    str(HANGZHOU_GOLDEN),
                    str(chrome_pdf),
                    "--pdf-engine",
                    "chrome",
                ]
            )
            chrome_bytes = chrome_pdf.read_bytes()
            self.assertTrue(chrome_bytes.startswith(b"%PDF"))
            self.assertEqual(count_pdf_pages(chrome_bytes), simple_pages)


class TestV1StrictBaselinePreserved(unittest.TestCase):
    """Existing v1 sample_mcp_bundle.json passes --strict with zero errors and zero warnings."""

    def test_v1_sample_bundle_passes_strict_with_zero_errors_zero_warnings(self) -> None:
        v1_bundle = FIXTURES_DIR / "sample_mcp_bundle.json"
        self.assertTrue(v1_bundle.exists())
        with tempfile.TemporaryDirectory() as tmp:
            merged = Path(tmp) / "v1_merged.json"
            run_cli([PY, "scripts/cost_compare.py", str(v1_bundle), "--merge", "-o", str(merged)])
            val_res = run_cli([PY, "scripts/validate_trip_bundle.py", str(merged), "--strict", "--json"])
            val_data = json.loads(val_res.stdout)
            self.assertTrue(val_data["valid"])
            self.assertEqual(val_data["errors"], [])
            self.assertEqual(val_data["warnings"], [])


class TestSkillEntryAndOpenAiYamlContract(unittest.TestCase):
    """Static contract gates for slim SKILL.md (<= 110 lines) and domestic baseline agents/openai.yaml."""

    def test_skill_md_slim_length_triggers_order_and_valid_reference_pointers(self) -> None:
        skill_path = WORKTREE_ROOT / "SKILL.md"
        text = skill_path.read_text(encoding="utf-8")
        lines = text.splitlines()
        self.assertLessEqual(len(lines), 110, f"SKILL.md must be <= 110 lines, got {len(lines)}")

        # Parse YAML frontmatter
        fm_match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        self.assertIsNotNone(fm_match, "SKILL.md must start with YAML frontmatter")
        frontmatter = fm_match.group(1)
        self.assertIn("name: travel-master", frontmatter)
        self.assertNotIn("wttr.in", frontmatter.lower(), "Remove obsolete wttr.in primary trigger from frontmatter")
        self.assertTrue(
            any(tok in frontmatter.lower() for tok in ("flight", "国内航班", "航空")),
            "Frontmatter trigger description must cover domestic flights",
        )
        self.assertTrue(
            any(tok in frontmatter.lower() for tok in ("multi-option", "multi-modal", "多方案", "transport option")),
            "Frontmatter trigger description must cover multi-option comparison",
        )

        # 9-step main workflow: Intake & normalize_trip_request BEFORE bootstrap / check_mcp_servers
        norm_pos = text.find("normalize_trip_request.py")
        boot_pos = text.find("bootstrap.py")
        check_pos = text.find("check_mcp_servers.py")
        self.assertGreater(norm_pos, 0, "SKILL.md must reference scripts/normalize_trip_request.py")
        self.assertGreater(boot_pos, norm_pos, "normalize_trip_request.py must precede bootstrap.py in 9-step workflow")
        self.assertGreater(check_pos, norm_pos, "normalize_trip_request.py must precede check_mcp_servers.py")
        self.assertIn("9.", text, "SKILL.md must contain a 9-step workflow skeleton")

        # Delivery gates present
        self.assertIn("validate_trip_bundle.py", text)
        self.assertIn("render_pdf.py", text)
        self.assertIn("%PDF", text)

        # Every markdown link to references/*.md must resolve to an existing file
        ref_links = re.findall(r"\((references/[^)#]+)\)", text)
        self.assertGreaterEqual(len(ref_links), 6, "SKILL.md context pointer table must link core references/*.md")
        for rel in ref_links:
            target = WORKTREE_ROOT / rel
            self.assertTrue(target.exists(), f"Broken reference pointer in SKILL.md: {rel}")

    def test_openai_yaml_keeps_domestic_two_tool_baseline(self) -> None:
        yaml_path = WORKTREE_ROOT / "agents" / "openai.yaml"
        text = yaml_path.read_text(encoding="utf-8")

        # Extract tool values under dependencies.tools without requiring PyYAML
        tool_values = re.findall(r'^\s*value:\s*"([^"]+)"', text, re.M)
        self.assertEqual(
            tool_values,
            ["amap-maps", "12306"],
            f"agents/openai.yaml dependencies.tools must stay strictly domestic baseline, got {tool_values}",
        )
        # Updated description mentions flights / multi-option
        short_desc_match = re.search(r'^\s*short_description:\s*"([^"]+)"', text, re.M)
        self.assertIsNotNone(short_desc_match)
        short_desc = short_desc_match.group(1).lower()
        self.assertTrue(
            any(tok in short_desc for tok in ("flight", "multi-option", "multi-modal", "航空", "多方案")),
            f"agents/openai.yaml short_description should reflect M1 flights/multi-option capability: {short_desc!r}",
        )


class TestDomesticDocsSingleSourceOfTruth(unittest.TestCase):
    """Verify M1 core references/* and README* stay synchronized with landed M1 scripts & GLOSSARY."""

    def test_references_and_readmes_cover_m1_contracts_without_broken_links(self) -> None:
        refs = WORKTREE_ROOT / "references"
        required_anchors: dict[Path, list[str]] = {
            refs / "workflow.md": [
                "normalize_trip_request.py",
                "check_mcp_servers.py",
                "flight_rental",
                "route_backtrack",
                "high_sightseeing_density",
                "2",
                "Blocked Contender",
            ],
            refs / "input-schema.md": [
                "trip_bundle.v2",
                "--schema v2",
                "--inspect-meta",
                "daily_plan_option_id",
                "return_home",
                "self_arranged",
            ],
            refs / "cost-model.md": [
                "cost_comparison.v2",
                "ticket_taxes_and_baggage",
                "hub_transfers",
                "entry_and_option_fees",
                "budget_first",
                "low_fatigue",
                "Blocked Contender",
                "conditional",
            ],
            refs / "mcp-data-contracts.md": [
                "PROVIDER_REGISTRY",
                "provider_registry.py",
                "open_meteo_weather.py",
                "CC BY 4.0",
                "energy_plan.v2",
                "rental_vehicle_assumed",
                "--strict",
            ],
            refs / "mcp-setup.md": [
                "mainland_flights",
                "--trip-request",
                "VARIFLIGHT_API_KEY",
                "FlyAI",
                "overseas",
            ],
            refs / "pdf-output-spec.md": [
                "Page 2b",
                "Page 4.5",
                "Noto Sans CJK",
                "1:1",
                "[航班]",
            ],
            refs / "tripcom-scraper-plan-grill.md": [
                "blocked_page_detected",
                "taxes_included",
                "checked_baggage",
                "refund_change_policy",
            ],
            refs / "tripcom_scraper_schema.md": [
                "taxes_included",
                "taxes_and_fees",
                "checked_baggage",
                "refund_change_policy",
                "blocked_page_detected",
            ],
            refs / "evaluation-rubric.md": [
                "PASS (Degraded)",
                "Criticism Agent",
                "Blocked Contender",
                "三亚",
                "杭州",
            ],
            WORKTREE_ROOT / "README.md": [
                "open_meteo_weather.py",
                "provider_registry.py",
                "trip_bundle_v2.py",
                "--milestone m1 --require-chrome",
                "cn_flight_rental_sanya.json",
                "cn_ev_multiday_hangzhou.json",
            ],
            WORKTREE_ROOT / "README.en.md": [
                "open_meteo_weather.py",
                "provider_registry.py",
                "trip_bundle_v2.py",
                "--milestone m1 --require-chrome",
                "cn_flight_rental_sanya.json",
                "cn_ev_multiday_hangzhou.json",
            ],
        }

        for path, tokens in required_anchors.items():
            self.assertTrue(path.exists(), f"Expected documentation file missing: {path}")
            content = path.read_text(encoding="utf-8")
            for tok in tokens:
                self.assertIn(tok, content, f"{path.relative_to(WORKTREE_ROOT)} missing expected M1 anchor {tok!r}")

        # Verify zero broken local relative markdown links across references/*.md
        for md in sorted(refs.glob("*.md")):
            text = md.read_text(encoding="utf-8")
            for link in re.findall(r"\]\(([^)]+)\)", text):
                if link.startswith(("http://", "https://", "#", "mailto:")):
                    continue
                target_rel = link.split("#", 1)[0]
                if not target_rel:
                    continue
                resolved = (md.parent / target_rel).resolve()
                self.assertTrue(
                    resolved.exists(),
                    f"Broken link {link!r} in {md.relative_to(WORKTREE_ROOT)}",
                )
