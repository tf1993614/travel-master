"""M2 static documentation & Skill routing contract gates (Issue #31)."""

from __future__ import annotations

import re
import sys
import unittest

from tests.helpers import ROOT, SCRIPTS_DIR

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from check_mcp_servers import (  # noqa: E402
    ALL_SECRET_ENV_VARS,
    PROFILE_MANAGED_SERVERS,
    PROXY_ENV_OVERRIDES,
)
from provider_registry import BLACKLISTED_PROVIDERS, PROVIDER_REGISTRY  # noqa: E402
from trip_bundle_v2 import (  # noqa: E402
    RISK_CROSS_BORDER_RENTAL_AUTHORIZATION,
    RISK_DRIVER_LICENSE_JURISDICTION_ASSUMED,
    RISK_EV_CHARGING_POI_UNAVAILABLE,
    RISK_OVERSEAS_POI_UNVERIFIED,
    RISK_PASSPORT_JURISDICTION_ASSUMED,
    RISK_RESTRICTED_DRIVING_ZONE,
    RISK_TOLL_ESTIMATE_UNVERIFIED,
    RISK_TRAFFIC_SIDE_SWITCH,
    RISK_TRANSIT_VISA_REQUIRED,
    RISK_VIGNETTE_REQUIRED,
)
from validate_overseas import NON_PRICING_TOLL_PROVIDERS, is_official_portal_url  # noqa: E402

MILESTONE = "m2"

REFERENCES_DIR = ROOT / "references"


class TestTravelPrepPortalsContract(unittest.TestCase):
    """Static contract for references/travel-prep-portals.md (15 jurisdictions, official URLs, no driving table copy)."""

    def test_travel_prep_portals_metadata_redline_15_groups_and_driving_decoupling(self) -> None:
        doc_path = REFERENCES_DIR / "travel-prep-portals.md"
        self.assertTrue(doc_path.exists(), f"Missing required doc: {doc_path}")
        text = doc_path.read_text(encoding="utf-8")

        # 1. Header metadata & anti-visa-free-assertion redline
        self.assertRegex(
            text,
            r"last_verified_date:\s*20\d{2}-\d{2}-\d{2}",
            "travel-prep-portals.md must declare top-level last_verified_date: YYYY-MM-DD",
        )
        self.assertTrue(
            ("免签" in text and any(tok in text for tok in ("严禁", "禁止", "不得")))
            and any(tok in text for tok in ("航司", "承运", "Timatic")),
            "travel-prep-portals.md must include an explicit redline banning direct visa-free entry assertions and requiring carrier/official recheck",
        )

        # 2. Chinese official anchors
        for anchor in ("https://cs.mfa.gov.cn/", "https://www.nia.gov.cn/"):
            self.assertIn(anchor, text, f"Missing Chinese official anchor {anchor}")

        # 3. All required high-frequency jurisdiction/region groups (15 numbered groups + Schengen members)
        required_codes = (
            "HK",
            "MO",
            "TW",
            "JP",
            "KR",
            "SG",
            "TH",
            "MY",
            "SCHENGEN",
            "FR",
            "IT",
            "DE",
            "ES",
            "CH",
            "GB",
            "US",
            "CA",
            "AU",
            "NZ",
        )
        for code in required_codes:
            self.assertRegex(
                text,
                rf"\b{code}\b",
                f"travel-prep-portals.md missing jurisdiction/region code {code}",
            )

        numbered_groups = re.findall(r"^###\s+(\d+)\.\s+", text, re.M)
        self.assertGreaterEqual(
            len(numbered_groups),
            15,
            f"Expected >= 15 high-frequency jurisdiction/region groups, found {len(numbered_groups)}",
        )

        # 4. Every http(s) URL in travel-prep-portals.md must pass validate_overseas.is_official_portal_url()
        urls = sorted(set(re.findall(r"https?://[^\s)>\]`\"']+", text)))
        self.assertGreaterEqual(len(urls), 25, "Expected official portal URLs across all 15 groups and China anchors")
        for url in urls:
            clean_url = url.rstrip(".,;:")
            self.assertTrue(
                is_official_portal_url(clean_url),
                f"Non-official or disallowed portal URL in references/travel-prep-portals.md: {clean_url}",
            )

        # 5. Bundled reference practical_essentials 4 canonical keys + long-tail fallback rules
        for token in (
            "Bundled reference",
            "payments",
            "connectivity",
            "power_and_plugs",
            "emergency_and_local_rules",
            "unverified_requires_check",
            "passport_index_dataset",
        ):
            self.assertIn(token, text, f"travel-prep-portals.md missing required contract token {token!r}")

        # 6. Single-source-of-truth decoupling: point to driving_rules_registry.py CLI, NO duplicated static driving table
        self.assertIn("scripts/driving_rules_registry.py", text)
        self.assertIn("--license", text)
        self.assertIn("--destination", text)
        self.assertNotRegex(
            text,
            r"\|\s*.*traffic_side.*\|\s*.*speed_unit",
            "travel-prep-portals.md must NOT duplicate a static driving/traffic_side/speed_unit table from driving_rules_registry.py",
        )
        self.assertNotIn(
            "bilateral_mutual_recognition",
            text,
            "Do not duplicate driving eligibility enum matrices in travel-prep-portals.md; query scripts/driving_rules_registry.py",
        )


class TestOverseasWorkflowContract(unittest.TestCase):
    """Static contract for references/overseas-workflow.md synced with landed M2 scripts & validator codes."""

    def test_overseas_workflow_synced_with_real_m2_scripts_and_validator_codes(self) -> None:
        doc_path = REFERENCES_DIR / "overseas-workflow.md"
        self.assertTrue(doc_path.exists(), f"Missing required doc: {doc_path}")
        text = doc_path.read_text(encoding="utf-8")

        # 1. Progressive overseas intake & Settlement Currency
        for token in (
            "traveler_documents",
            "passport_jurisdictions",
            "driver_license_jurisdictions",
            "Settlement Currency",
            "FX Snapshot",
        ):
            self.assertIn(token, text, f"overseas-workflow.md missing intake/FX term {token!r}")

        # 2. Step 4 driving-license prescreen & KR Google bypass & regional blocks
        for token in (
            "scripts/driving_rules_registry.py",
            "--license",
            "--destination",
            "JP",
            "KR",
            "TW",
            "google_maps",
            "12306",
            "amap",
        ):
            self.assertIn(token, text, f"overseas-workflow.md missing regional/driving guardrail {token!r}")

        # 3. Non-pricing toll providers & degradation codes synced directly from validate_overseas.py / trip_bundle_v2.py
        for provider_id in sorted(NON_PRICING_TOLL_PROVIDERS):
            self.assertIn(provider_id, text, f"overseas-workflow.md missing non-pricing toll provider {provider_id!r}")
        for risk_code in (
            RISK_VIGNETTE_REQUIRED,
            RISK_RESTRICTED_DRIVING_ZONE,
            RISK_TRAFFIC_SIDE_SWITCH,
            RISK_CROSS_BORDER_RENTAL_AUTHORIZATION,
            RISK_PASSPORT_JURISDICTION_ASSUMED,
            RISK_DRIVER_LICENSE_JURISDICTION_ASSUMED,
            RISK_TRANSIT_VISA_REQUIRED,
            RISK_OVERSEAS_POI_UNVERIFIED,
            RISK_TOLL_ESTIMATE_UNVERIFIED,
            RISK_EV_CHARGING_POI_UNAVAILABLE,
        ):
            self.assertIn(risk_code, text, f"overseas-workflow.md missing canonical risk code {risk_code!r}")
        for warn_code in ("traffic_side_day1_reminder_missing", "parking_not_verified"):
            self.assertIn(warn_code, text, f"overseas-workflow.md missing overseas warning code {warn_code!r}")

        # 4. Real CLI invocations for all 4 deterministic overseas scripts
        for cli_anchor in (
            "scripts/fx_rates.py",
            "--quotes",
            "frankfurter",
            "open_er_api",
            "scripts/overseas_transit.py",
            "transitous",
            "hk_mtr",
            "swiss_opendata_transport",
            "tdx_taiwan",
            "reference_range",
            "unavailable_schedule_only",
            "scripts/open_meteo_weather.py",
            "historical_climate",
            "CC BY 4.0",
            "scripts/overseas_maps.py",
            "--provider geoapify",
            "--provider ors",
            "--provider ocm",
        ):
            self.assertIn(cli_anchor, text, f"overseas-workflow.md missing CLI anchor {cli_anchor!r}")

        # 5. Cross-TZ, IDL, overseas EV POI degradation, Travel Prep & 6-item final answer checklist
        for token in (
            "date_line_crossing",
            "date_gap_reason",
            "date_repeat_reason",
            "local_name",
            "ev_charging_guidance",
            "travel-prep-portals.md",
            "entry_advisories",
            "driving_advisories",
            "practical_essentials",
            "recheck_before_departure",
            "Timatic",
        ):
            self.assertIn(token, text, f"overseas-workflow.md missing workflow anchor {token!r}")

        # 6. Every referenced scripts/*.py exists on disk
        for script_rel in sorted(set(re.findall(r"scripts/[a-zA-Z0-9_]+\.py", text))):
            self.assertTrue((ROOT / script_rel).exists(), f"Broken script reference in overseas-workflow.md: {script_rel}")


class TestSkillOverseasRoutingContract(unittest.TestCase):
    """Static contract for activated SKILL.md overseas routing (<= 110 lines) & domestic agents/openai.yaml."""

    def test_skill_md_activates_overseas_routing_within_110_lines(self) -> None:
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        lines = text.splitlines()
        self.assertLessEqual(len(lines), 110, f"SKILL.md must stay <= 110 lines, got {len(lines)}")

        fm_match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        self.assertIsNotNone(fm_match, "SKILL.md must start with YAML frontmatter")
        fm_low = fm_match.group(1).lower()
        self.assertIn("name: travel-master", fm_low)
        self.assertNotIn("wttr.in", fm_low)
        for group_name, tokens in (
            ("flights", ("flight", "国内航班", "航空")),
            ("multi-option", ("multi-option", "multi-modal", "多方案", "transport option")),
            ("overseas/cross-border", ("overseas", "cross-border", "出境", "港澳台", "跨境")),
            ("multi-currency", ("multi-currency", "fx", "currency", "多币种", "汇率")),
        ):
            self.assertTrue(
                any(tok in fm_low for tok in tokens),
                f"SKILL.md frontmatter description missing {group_name} trigger branch",
            )

        # Ordering & activated M2 script wiring
        norm_pos = text.find("normalize_trip_request.py")
        boot_pos = text.find("bootstrap.py")
        check_pos = text.find("check_mcp_servers.py")
        self.assertGreater(norm_pos, 0)
        self.assertGreater(boot_pos, norm_pos)
        self.assertGreater(check_pos, norm_pos)

        for script_tok in (
            "scripts/driving_rules_registry.py",
            "scripts/fx_rates.py",
            "scripts/overseas_transit.py",
            "scripts/overseas_maps.py",
            "scripts/open_meteo_weather.py",
        ):
            self.assertIn(script_tok, text, f"SKILL.md must wire M2 script {script_tok}")

        # Context pointers must link ALL 11 references/*.md files including the two new overseas references
        ref_links = set(re.findall(r"\((references/[^)#]+\.md)\)", text))
        expected_refs = {
            "references/workflow.md",
            "references/overseas-workflow.md",
            "references/travel-prep-portals.md",
            "references/input-schema.md",
            "references/cost-model.md",
            "references/mcp-data-contracts.md",
            "references/mcp-setup.md",
            "references/pdf-output-spec.md",
            "references/tripcom-scraper-plan-grill.md",
            "references/tripcom_scraper_schema.md",
            "references/evaluation-rubric.md",
        }
        missing_refs = sorted(expected_refs - ref_links)
        self.assertEqual(missing_refs, [], f"SKILL.md context pointer table missing references: {missing_refs}")
        for rel in sorted(ref_links):
            self.assertTrue((ROOT / rel).exists(), f"Broken reference link in SKILL.md: {rel}")

    def test_openai_yaml_keeps_domestic_two_tool_baseline_and_updates_v2_description(self) -> None:
        text = (ROOT / "agents" / "openai.yaml").read_text(encoding="utf-8")
        tool_values = re.findall(r'^\s*value:\s*"([^"]+)"', text, re.M)
        self.assertEqual(
            tool_values,
            ["amap-maps", "12306"],
            f"agents/openai.yaml dependencies.tools must remain strictly ['amap-maps', '12306'], got {tool_values}",
        )
        short_desc = re.search(r'^\s*short_description:\s*"([^"]+)"', text, re.M)
        default_prompt = re.search(r'^\s*default_prompt:\s*"([^"]+)"', text, re.M)
        self.assertIsNotNone(short_desc)
        self.assertIsNotNone(default_prompt)
        combined = f"{short_desc.group(1)} {default_prompt.group(1)}".lower()
        self.assertTrue(
            any(tok in combined for tok in ("overseas", "cross-border", "出境", "跨境")),
            "agents/openai.yaml descriptions should reflect full v2 domestic + overseas/cross-border scope",
        )


class TestCoreV2DocsContract(unittest.TestCase):
    """Static sync gates for the 6 upgraded core references/*.md documents against real M1+M2 scripts."""

    def test_workflow_md_full_v2_and_overseas_pointers(self) -> None:
        text = (REFERENCES_DIR / "workflow.md").read_text(encoding="utf-8")
        self.assertNotIn("M1 — Domestic & Flights", text)
        self.assertNotIn("in M2", text)
        for token in (
            "overseas-workflow.md",
            "travel-prep-portals.md",
            "driving_rules_registry.py",
            "fx_rates.py",
            "overseas_transit.py",
            "overseas_maps.py",
            "--probe",
            "overseas_poi_unverified",
            "toll_estimate_unverified",
            "traffic_side_day1_reminder_missing",
            "parking_not_verified",
            "Timatic",
            "FX Snapshot",
        ):
            self.assertIn(token, text, f"references/workflow.md missing v2 anchor {token!r}")

    def test_input_schema_and_cost_model_cover_full_v2_overseas_contracts(self) -> None:
        schema_text = (REFERENCES_DIR / "input-schema.md").read_text(encoding="utf-8")
        for token in (
            "traveler_documents",
            "passport_jurisdictions",
            "driver_license_jurisdictions",
            "travel_prep",
            "entry_advisories",
            "driving_advisories",
            "practical_essentials",
            "date_gap_reason",
            "date_repeat_reason",
            "date_line_crossing",
            "transit_jurisdictions",
            "ev_charging_guidance",
            "local_name",
        ):
            self.assertIn(token, schema_text, f"references/input-schema.md missing v2 field {token!r}")

        cost_text = (REFERENCES_DIR / "cost-model.md").read_text(encoding="utf-8")
        for token in ("exact", "live_exact", "reference_range", "unavailable_schedule_only", "BHD", "JPY", "FX Snapshot"):
            self.assertIn(token, cost_text, f"references/cost-model.md missing v2 costing anchor {token!r}")

    def test_mcp_data_contracts_synced_with_provider_registry_and_m2_scripts(self) -> None:
        text = (REFERENCES_DIR / "mcp-data-contracts.md").read_text(encoding="utf-8")
        self.assertNotIn("(M1)", text)
        for pid in sorted(PROVIDER_REGISTRY.keys()):
            self.assertIn(pid, text, f"references/mcp-data-contracts.md missing registered provider {pid!r}")
        for bid in sorted(BLACKLISTED_PROVIDERS.keys()):
            self.assertIn(bid, text, f"references/mcp-data-contracts.md missing blacklisted provider {bid!r}")
        for token in (
            "fx_rates.py",
            "overseas_transit.py",
            "overseas_maps.py",
            "driving_rules_registry.py",
            "validate_overseas.py",
            "overseas_poi_unverified",
            "toll_estimate_unverified",
            "passport_jurisdiction_assumed",
            "driver_license_jurisdiction_assumed",
            "traffic_side_day1_reminder_missing",
            "parking_not_verified",
        ):
            self.assertIn(token, text, f"references/mcp-data-contracts.md missing M2 script/warning anchor {token!r}")

    def test_mcp_setup_activates_overseas_all_profiles_probe_and_byok_env_vars(self) -> None:
        text = (REFERENCES_DIR / "mcp-setup.md").read_text(encoding="utf-8")
        self.assertNotIn("Reserved (M2)", text)
        self.assertNotIn("Activated in M2", text)
        for token in (
            "--probe",
            "--probe-timeout",
            "overseas_maps",
            "overseas_flights",
            "overseas_weather",
            "overseas_fx",
            "overseas_transit",
            "active_probe",
            "static_local",
        ):
            self.assertIn(token, text, f"references/mcp-setup.md missing M2 profile/probe anchor {token!r}")
        for srv in PROFILE_MANAGED_SERVERS["all"]:
            self.assertIn(srv, text, f"references/mcp-setup.md missing managed server {srv!r}")
        for env_var in ALL_SECRET_ENV_VARS:
            self.assertIn(env_var, text, f"references/mcp-setup.md missing BYOK secret env var {env_var!r}")
        for proxy_env in PROXY_ENV_OVERRIDES.values():
            self.assertIn(proxy_env, text, f"references/mcp-setup.md missing proxy env var {proxy_env!r}")

    def test_pdf_output_spec_covers_full_v2_overseas_pages_and_idl_badges(self) -> None:
        text = (REFERENCES_DIR / "pdf-output-spec.md").read_text(encoding="utf-8")
        self.assertNotIn("in M2", text)
        for token in (
            "当地原文名与导航地址",
            "跨国际日期变更线",
            "date_line_crossing",
            "ev_charging_guidance",
            "parking_rules_summary",
            "travel-prep-1",
            "travel-prep-2",
            "TRAVEL_PREP_SPLIT_THRESHOLD",
            "FX Snapshot",
            "JPY",
        ):
            self.assertIn(token, text, f"references/pdf-output-spec.md missing M2 PDF anchor {token!r}")


class TestEvaluationRubricV2Contract(unittest.TestCase):
    """Static contract for full v2 references/evaluation-rubric.md (3-tier Must Pass, Red Flags, Prompts 1-7)."""

    def test_evaluation_rubric_has_3_tiers_overseas_red_flags_3_state_protocol_and_7_prompts(self) -> None:
        text = (REFERENCES_DIR / "evaluation-rubric.md").read_text(encoding="utf-8")
        self.assertNotIn("activates in M2", text)
        self.assertNotIn("M1: Prompts 1–3", text)

        # 3-tier Must Pass
        for heading in ("### Tier 1:", "### Tier 2:", "### Tier 3:"):
            self.assertIn(heading, text, f"evaluation-rubric.md missing {heading}")

        # 3-state Criticism Agent protocol
        for verdict in ("Criticism Agent", "`PASS`", "`PASS (Degraded)`", "`FAIL`"):
            self.assertIn(verdict, text, f"evaluation-rubric.md missing 3-state verdict token {verdict}")

        # Overseas Red Flags & Tier 3 anchors
        for token in (
            "amap",
            "12306",
            "KR",
            "google_maps",
            "免签",
            "JP",
            "TW",
            "driving_rules_registry.py",
            "FX Snapshot",
            "date_line_crossing",
            "Travel Prep",
            "overseas_poi_unverified",
            "toll_estimate_unverified",
            "Page 4.5",
        ):
            self.assertIn(token, text, f"evaluation-rubric.md missing Tier 3 / Red Flag token {token!r}")

        # All 7 Forward Test Prompts (Prompts 1..7) with explicit target branch and assertions
        for idx in range(1, 8):
            self.assertRegex(
                text,
                rf"\*\*Prompt {idx}\b",
                f"evaluation-rubric.md missing Forward Test Prompt {idx}",
            )
        for scenario_tok in ("香港", "澳门", "东京", "大阪", "申根", "ZTL", "Vignette", "日期变更线"):
            self.assertIn(scenario_tok, text, f"evaluation-rubric.md Prompts 4-7 missing scenario anchor {scenario_tok!r}")


class TestReadmesAndLinksContract(unittest.TestCase):
    """Static contract for full v2 README.md / README.en.md and zero broken markdown links repo-wide."""

    def test_readmes_cover_full_v2_while_preserving_m1_anchors(self) -> None:
        required_m1_and_m2_tokens = (
            "--milestone m1 --require-chrome",
            "--milestone all --require-chrome",
            "open_meteo_weather.py",
            "provider_registry.py",
            "trip_bundle_v2.py",
            "cn_flight_rental_sanya.json",
            "cn_ev_multiday_hangzhou.json",
            "fx_rates.py",
            "overseas_transit.py",
            "overseas_maps.py",
            "driving_rules_registry.py",
            "validate_overseas.py",
            "--profile overseas",
            "--profile all",
            "--probe",
            "overseas-workflow.md",
            "travel-prep-portals.md",
            "Page 4.5",
        )
        for name in ("README.md", "README.en.md"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertNotIn("预留至 M2", text, f"{name} still contains stale M2 reserved wording")
            self.assertNotIn("reserved for M2", text.lower(), f"{name} still contains stale M2 reserved wording")
            for tok in required_m1_and_m2_tokens:
                self.assertIn(tok, text, f"{name} missing required v2 anchor {tok!r}")

    def test_all_markdown_internal_links_resolve(self) -> None:
        md_files = [ROOT / "SKILL.md", ROOT / "README.md", ROOT / "README.en.md", *sorted(REFERENCES_DIR.glob("*.md"))]
        for md in md_files:
            text = md.read_text(encoding="utf-8")
            # Strip fenced code blocks before scanning links
            clean = re.sub(r"```.*?```", "", text, flags=re.S)
            for link in re.findall(r"\]\(([^)]+)\)", clean):
                if link.startswith(("http://", "https://", "#", "mailto:")):
                    continue
                target_rel = link.split("#", 1)[0].strip()
                if not target_rel:
                    continue
                resolved = (md.parent / target_rel).resolve()
                self.assertTrue(
                    resolved.exists(),
                    f"Broken relative markdown link {link!r} in {md.relative_to(ROOT)}",
                )





