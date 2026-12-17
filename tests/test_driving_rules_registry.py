"""Unit and CLI contract tests for the overseas driving rules registry (Issue #27)."""

from __future__ import annotations

import json
import unittest

from tests.helpers import PY, ROOT, run_cli  # noqa: F401 - ensures scripts/ is on sys.path

MILESTONE = "m2"


class TestDrivingRulesEligibility(unittest.TestCase):
    def test_cn_license_redline_blocked_in_jp_kr_tw_while_convention_licenses_allowed(self) -> None:
        import driving_rules_registry as dr

        for dest in ("JP", "KR", "TW"):
            with self.subTest(license="CN", dest=dest):
                res = dr.evaluate_driving_eligibility(["CN"], dest)
                self.assertFalse(res["allowed"])
                self.assertTrue(res["is_redline_blocked"])
                self.assertEqual(res["eligibility_status"], dr.ELIGIBILITY_REDLINE_BLOCKED)
                self.assertIsNone(res["license_basis"])
                self.assertTrue(res["block_reason"])
                self.assertIn("1949", res["block_reason"])
                self.assertEqual(res["required_documents"], [])
                self.assertTrue(res["official_portal_url"].startswith("https://"))

        # 1949 Geneva Convention holders must NOT be false-blocked in JP/KR/TW
        for lic, dest in (
            ("HK", "JP"),
            ("MO", "JP"),
            ("US", "JP"),
            ("GB", "JP"),
            ("AU", "JP"),
            ("FR", "JP"),
            ("BE", "JP"),
            ("HK", "KR"),
            ("US", "KR"),
            ("HK", "TW"),
            ("US", "TW"),
        ):
            with self.subTest(license=lic, dest=dest):
                res = dr.evaluate_driving_eligibility([lic], dest)
                self.assertTrue(res["allowed"])
                self.assertFalse(res["is_redline_blocked"])
                self.assertEqual(res["eligibility_status"], "idp_required")
                self.assertEqual(res["license_basis"], lic)
                self.assertIsNone(res["block_reason"])
                self.assertTrue(res["required_documents"])
                self.assertTrue(any("IDP" in doc for doc in res["required_documents"]))
                self.assertTrue(res["recheck_before_departure"])

        # JAF official translation reciprocity in JP (non-1949 Geneva parties: CH, DE, TW)
        for lic in ("CH", "DE", "TW"):
            with self.subTest(license=lic, dest="JP"):
                res = dr.evaluate_driving_eligibility([lic], "JP")
                self.assertTrue(res["allowed"])
                self.assertFalse(res["is_redline_blocked"])
                self.assertEqual(res["eligibility_status"], "unilateral_conditional")
                self.assertEqual(res["license_basis"], lic)
                self.assertTrue(any("JAF" in doc for doc in res["required_documents"]))

    def test_multi_license_allows_when_any_license_eligible_and_records_winning_basis(self) -> None:
        import driving_rules_registry as dr

        # CN is blocked in JP, but HK is eligible via 1949 Geneva IDP -> must ALLOW with license_basis="HK"
        res = dr.evaluate_driving_eligibility(["CN", "HK"], "JP")
        self.assertTrue(res["allowed"])
        self.assertFalse(res["is_redline_blocked"])
        self.assertEqual(res["license_basis"], "HK")
        self.assertEqual(res["eligibility_status"], "idp_required")
        self.assertEqual(res["declared_licenses"], ["CN", "HK"])
        self.assertEqual(res["blocked_licenses"], ["CN"])
        self.assertEqual(len(res["evaluated_licenses"]), 2)
        self.assertTrue(res["evaluated_licenses"][0]["is_redline_blocked"])
        self.assertTrue(res["evaluated_licenses"][1]["allowed"])

        # Comma-separated & mixed-case input normalizes and deduplicates cleanly
        res_csv = dr.evaluate_driving_eligibility("cn, us, CN", "kr")
        self.assertTrue(res_csv["allowed"])
        self.assertEqual(res_csv["license_basis"], "US")
        self.assertEqual(res_csv["declared_licenses"], ["CN", "US"])

        # All declared licenses blocked -> hard redline block
        res_blocked = dr.evaluate_driving_eligibility(["cn", "CN"], "TW")
        self.assertFalse(res_blocked["allowed"])
        self.assertTrue(res_blocked["is_redline_blocked"])
        self.assertIsNone(res_blocked["license_basis"])
        self.assertEqual(res_blocked["blocked_licenses"], ["CN"])

        # Empty license list or invalid ISO-2 jurisdiction raises ValueError
        with self.assertRaises(ValueError):
            dr.evaluate_driving_eligibility([], "JP")
        with self.assertRaises(ValueError):
            dr.evaluate_driving_eligibility(["CN"], "JAPAN")

    def test_all_bilateral_and_unilateral_jurisdictions_return_complete_metadata(self) -> None:
        import driving_rules_registry as dr
        from trip_bundle_v2 import DRIVING_ELIGIBILITY_STATUSES

        bilateral_expected = {
            "FR": ("RHT", "kmh", True),
            "AE": ("RHT", "kmh", False),
            "BE": ("RHT", "kmh", True),
            "RS": ("RHT", "kmh", False),
            "MO": ("LHT", "kmh", False),
        }
        unilateral_expected = {
            "HK": ("LHT", "kmh", False),
            "US": ("RHT", "mph", False),
            "CA": ("RHT", "kmh", False),
            "GB": ("LHT", "mph", True),
            "DE": ("RHT", "kmh", True),
            "IT": ("RHT", "kmh", True),
            "CH": ("RHT", "kmh", False),
            "AT": ("RHT", "kmh", False),
            "ES": ("RHT", "kmh", True),
            "AU": ("LHT", "kmh", False),
            "NZ": ("LHT", "kmh", False),
            "TH": ("LHT", "kmh", False),
            "MY": ("LHT", "kmh", False),
            "SG": ("LHT", "kmh", True),
        }

        for jur, (side, unit, has_zones) in bilateral_expected.items():
            with self.subTest(group="bilateral", jur=jur):
                res = dr.evaluate_driving_eligibility(["CN"], jur)
                self.assertTrue(res["allowed"])
                self.assertFalse(res["is_redline_blocked"])
                self.assertTrue(res["is_registered"])
                self.assertEqual(res["license_basis"], "CN")
                self.assertEqual(res["eligibility_status"], "bilateral_mutual_recognition")
                self.assertIn(res["eligibility_status"], DRIVING_ELIGIBILITY_STATUSES)
                self.assertEqual(res["traffic_side"], side)
                self.assertEqual(res["speed_unit"], unit)
                self.assertTrue(res["required_documents"])
                self.assertIsInstance(res["toll_system"]["schemes"], list)
                self.assertTrue(res["toll_system"]["summary"])
                self.assertTrue(res["toll_system"]["payment_guidance"])
                self.assertEqual(res["restricted_zones"]["has_zones"], has_zones)
                self.assertTrue(res["restricted_zones"]["summary"])
                self.assertTrue(res["parking_rules_summary"])
                self.assertTrue(res["ev_charging_guidance"])
                self.assertTrue(res["official_portal_url"].startswith("https://"))
                self.assertTrue(res["recheck_before_departure"])

        for jur, (side, unit, has_zones) in unilateral_expected.items():
            with self.subTest(group="unilateral", jur=jur):
                res = dr.evaluate_driving_eligibility(["CN"], jur)
                self.assertTrue(res["allowed"])
                self.assertFalse(res["is_redline_blocked"])
                self.assertTrue(res["is_registered"])
                self.assertEqual(res["license_basis"], "CN")
                self.assertEqual(res["eligibility_status"], "unilateral_conditional")
                self.assertIn(res["eligibility_status"], DRIVING_ELIGIBILITY_STATUSES)
                self.assertEqual(res["traffic_side"], side)
                self.assertEqual(res["speed_unit"], unit)
                self.assertTrue(res["required_documents"])
                self.assertIsInstance(res["toll_system"]["schemes"], list)
                self.assertTrue(res["toll_system"]["summary"])
                self.assertTrue(res["toll_system"]["payment_guidance"])
                self.assertEqual(res["restricted_zones"]["has_zones"], has_zones)
                self.assertTrue(res["restricted_zones"]["summary"])
                self.assertTrue(res["parking_rules_summary"])
                self.assertTrue(res["ev_charging_guidance"])
                self.assertTrue(res["official_portal_url"].startswith("https://"))
                self.assertTrue(res["recheck_before_departure"])

        # Specific high-risk toll & restricted-zone signals
        self.assertIn("vignette", dr.evaluate_driving_eligibility(["CN"], "CH")["toll_system"]["schemes"])
        self.assertIn("vignette", dr.evaluate_driving_eligibility(["CN"], "AT")["toll_system"]["schemes"])
        self.assertIn("congestion_charge", dr.evaluate_driving_eligibility(["CN"], "GB")["toll_system"]["schemes"])
        self.assertIn("ZTL", dr.evaluate_driving_eligibility(["CN"], "IT")["restricted_zones"]["summary"])

        # Multi-license prioritization: CN bilateral beats non-EU foreign license in FR
        fr_multi = dr.evaluate_driving_eligibility(["US", "CN"], "FR")
        self.assertEqual(fr_multi["license_basis"], "CN")
        self.assertEqual(fr_multi["eligibility_status"], "bilateral_mutual_recognition")

        # EU/EEA mutual recognition for EU license holders (e.g., FR -> DE, DE -> CH)
        eu_res = dr.evaluate_driving_eligibility(["FR"], "DE")
        self.assertTrue(eu_res["allowed"])
        self.assertEqual(eu_res["eligibility_status"], "bilateral_mutual_recognition")

    def test_validator_guardrail_helpers_and_multi_destination_route_evaluation(self) -> None:
        import driving_rules_registry as dr

        # Mandatory vignette jurisdictions
        for jur in ("CH", "AT", "CZ", "SI", "HU", "SK"):
            self.assertTrue(dr.is_mandatory_vignette_jurisdiction(jur))
        for jur in ("FR", "DE", "IT", "JP", "US"):
            self.assertFalse(dr.is_mandatory_vignette_jurisdiction(jur))

        # Traffic side & traffic-side switch helpers
        self.assertEqual(dr.traffic_side_for_jurisdiction("CN"), "RHT")
        self.assertEqual(dr.traffic_side_for_jurisdiction("HK"), "LHT")
        self.assertEqual(dr.traffic_side_for_jurisdiction("MO"), "LHT")
        self.assertEqual(dr.traffic_side_for_jurisdiction("ZA"), "LHT")
        self.assertEqual(dr.traffic_side_for_jurisdiction("IS"), "RHT")
        self.assertTrue(dr.is_traffic_side_switch("CN", "HK"))
        self.assertTrue(dr.is_traffic_side_switch("CN", "MO"))
        self.assertTrue(dr.is_traffic_side_switch("CN", "GB"))
        self.assertTrue(dr.is_traffic_side_switch("HK", "FR"))
        self.assertFalse(dr.is_traffic_side_switch("CN", "FR"))
        self.assertFalse(dr.is_traffic_side_switch("HK", "JP"))

        # Speed unit helper
        self.assertEqual(dr.speed_unit_for_jurisdiction("US"), "mph")
        self.assertEqual(dr.speed_unit_for_jurisdiction("GB"), "mph")
        self.assertEqual(dr.speed_unit_for_jurisdiction("DE"), "kmh")

        # Restricted zone lookup
        it_zones = dr.get_restricted_zones("IT")
        self.assertTrue(it_zones["has_zones"])
        self.assertIn("ZTL", it_zones["summary"])
        ch_zones = dr.get_restricted_zones("CH")
        self.assertFalse(ch_zones["has_zones"])

        # Profile lookup returns defensive copy (mutation does not corrupt registry)
        fr_profile = dr.get_jurisdiction_profile("FR")
        self.assertIsNotNone(fr_profile)
        fr_profile["traffic_side"] = "LHT"
        self.assertEqual(dr.get_jurisdiction_profile("FR")["traffic_side"], "RHT")
        self.assertIsNone(dr.get_jurisdiction_profile("IS"))

        # Multi-destination Schengen open-jaw route evaluation
        route_eu = dr.evaluate_route_driving(["CN"], ["FR", "CH", "IT"])
        self.assertTrue(route_eu["allowed"])
        self.assertFalse(route_eu["is_redline_blocked"])
        self.assertEqual(route_eu["blocked_destinations"], [])
        self.assertEqual(route_eu["vignette_required_jurisdictions"], ["CH"])
        self.assertEqual(route_eu["restricted_zone_jurisdictions"], ["FR", "IT"])
        self.assertEqual(route_eu["traffic_side_switches"], [])
        self.assertEqual([d["destination"] for d in route_eu["destinations"]], ["FR", "CH", "IT"])

        # Traffic-side switch aggregation on CN -> HK/MO
        route_hmt = dr.evaluate_route_driving(["CN"], ["HK", "MO"])
        self.assertTrue(route_hmt["allowed"])
        self.assertEqual(len(route_hmt["traffic_side_switches"]), 2)
        self.assertEqual(route_hmt["traffic_side_switches"][0]["to_side"], "LHT")

        # Mixed route hitting a redline destination blocks the whole route
        route_blocked = dr.evaluate_route_driving(["CN"], ["FR", "JP"])
        self.assertFalse(route_blocked["allowed"])
        self.assertTrue(route_blocked["is_redline_blocked"])
        self.assertEqual(route_blocked["blocked_destinations"], ["JP"])

        # Registry listing includes all 22 registered jurisdictions and filters cleanly
        listing = dr.list_jurisdictions()
        self.assertEqual(len(listing["jurisdictions"]), 22)
        self.assertEqual(set(listing["cn_redline_destinations"]), {"JP", "KR", "TW"})
        self.assertEqual(set(listing["cn_bilateral_mutual_recognition"]), {"FR", "AE", "BE", "RS", "MO"})
        vignette_list = dr.list_jurisdictions(vignette_only=True)
        self.assertEqual({j["jurisdiction"] for j in vignette_list["jurisdictions"]}, {"CH", "AT"})
        lht_list = dr.list_jurisdictions(traffic_side="LHT")
        self.assertTrue(all(j["traffic_side"] == "LHT" for j in lht_list["jurisdictions"]))
        self.assertIn("JP", {j["jurisdiction"] for j in lht_list["jurisdictions"]})

    def test_unlisted_long_tail_jurisdictions_fallback_without_false_blocking(self) -> None:
        import driving_rules_registry as dr

        for lic, dest, expected_side, expected_switch, expected_vignette in (
            ("CN", "IS", "RHT", False, False),
            ("CN", "ZA", "LHT", True, False),
            ("CN", "CZ", "RHT", False, True),
            ("HK", "IS", "RHT", True, False),
        ):
            with self.subTest(license=lic, dest=dest):
                res = dr.evaluate_driving_eligibility([lic], dest)
                self.assertTrue(res["allowed"])
                self.assertFalse(res["is_redline_blocked"])
                self.assertFalse(res["is_registered"])
                self.assertEqual(res["eligibility_status"], "unverified_requires_check")
                self.assertEqual(res["license_basis"], lic)
                self.assertIsNone(res["block_reason"])
                self.assertEqual(res["traffic_side"], expected_side)
                self.assertEqual(res["traffic_side_switch_from_license"], expected_switch)
                self.assertEqual(res["mandatory_vignette"], expected_vignette)
                if expected_vignette:
                    self.assertIn("vignette", res["toll_system"]["schemes"])
                self.assertTrue(res["required_documents"])
                self.assertTrue(res["recheck_before_departure"])
                self.assertTrue(res["recheck_notice"])
                self.assertIsNone(res["official_portal_url"])
                self.assertIn("cs.mfa.gov.cn", res["official_portal_guidance"])

        # Route mixing registered + unlisted vignette jurisdictions works cleanly
        route = dr.evaluate_route_driving(["CN"], ["DE", "CZ", "AT"])
        self.assertTrue(route["allowed"])
        self.assertEqual(route["vignette_required_jurisdictions"], ["CZ", "AT"])

    def test_local_license_in_unlisted_jurisdiction_is_eligible_not_unverified(self) -> None:
        import driving_rules_registry as dr

        for jur in ("IS", "CN", "ZA"):
            with self.subTest(jurisdiction=jur):
                res = dr.evaluate_driving_eligibility([jur], jur)
                self.assertTrue(res["allowed"])
                self.assertFalse(res["is_redline_blocked"])
                self.assertFalse(res["is_registered"])
                self.assertEqual(res["license_basis"], jur)
                self.assertEqual(res["eligibility_status"], "unilateral_conditional")
                self.assertIn("本地有效驾照", res["eligibility_summary"])
                self.assertFalse(res["traffic_side_switch_from_license"])

        # Multi-license where one matches the unlisted destination picks the local license
        res_multi = dr.evaluate_driving_eligibility(["US", "IS"], "IS")
        self.assertTrue(res_multi["allowed"])
        self.assertEqual(res_multi["license_basis"], "IS")
        self.assertEqual(res_multi["eligibility_status"], "unilateral_conditional")
        self.assertEqual(
            {item["license_jurisdiction"]: item["eligibility_status"] for item in res_multi["evaluated_licenses"]},
            {"US": "unverified_requires_check", "IS": "unilateral_conditional"},
        )


class TestDrivingRulesRegistryCLI(unittest.TestCase):
    def test_cli_list_json_and_text_modes_and_filters(self) -> None:
        res_json = run_cli([PY, "scripts/driving_rules_registry.py", "--list", "--json"])
        payload = json.loads(res_json.stdout)
        self.assertEqual(payload["schema_version"], "driving_rules_registry.v1")
        self.assertEqual(len(payload["jurisdictions"]), 22)
        self.assertEqual(set(payload["cn_redline_destinations"]), {"JP", "KR", "TW"})
        self.assertIn("CH", payload["mandatory_vignette_jurisdictions"])

        res_text = run_cli([PY, "scripts/driving_rules_registry.py", "--list"])
        self.assertIn("JP", res_text.stdout)
        self.assertIn("FR", res_text.stdout)

        res_vig = run_cli(
            [PY, "scripts/driving_rules_registry.py", "--list", "--vignette-only", "--json"]
        )
        vig_codes = {item["jurisdiction"] for item in json.loads(res_vig.stdout)["jurisdictions"]}
        self.assertEqual(vig_codes, {"CH", "AT"})

        res_lht = run_cli(
            [PY, "scripts/driving_rules_registry.py", "--list", "--traffic-side", "LHT", "--json"]
        )
        lht_items = json.loads(res_lht.stdout)["jurisdictions"]
        self.assertTrue(lht_items)
        self.assertTrue(all(item["traffic_side"] == "LHT" for item in lht_items))

        res_bilateral = run_cli(
            [
                PY,
                "scripts/driving_rules_registry.py",
                "--list",
                "--category",
                "bilateral_mutual_recognition",
                "--json",
            ]
        )
        bilateral_codes = {item["jurisdiction"] for item in json.loads(res_bilateral.stdout)["jurisdictions"]}
        self.assertEqual(bilateral_codes, {"FR", "AE", "BE", "RS", "MO"})

    def test_cli_single_destination_redline_allowed_and_unlisted_exit_codes(self) -> None:
        # CN -> JP redline blocked -> exit code 1
        res_blocked = run_cli(
            [PY, "scripts/driving_rules_registry.py", "--license", "CN", "--destination", "JP", "--json"],
            check=False,
        )
        self.assertEqual(res_blocked.returncode, 1)
        data_blocked = json.loads(res_blocked.stdout)
        self.assertFalse(data_blocked["allowed"])
        self.assertTrue(data_blocked["is_redline_blocked"])
        self.assertEqual(data_blocked["eligibility_status"], "redline_blocked")

        # Human-readable text output on redline block also exits 1
        res_blocked_text = run_cli(
            [PY, "scripts/driving_rules_registry.py", "--license", "CN", "--destination", "JP"],
            check=False,
        )
        self.assertEqual(res_blocked_text.returncode, 1)
        self.assertIn("REDLINE_BLOCKED", res_blocked_text.stdout)

        # HK -> JP allowed via 1949 IDP -> exit code 0
        res_hk_jp = run_cli(
            [PY, "scripts/driving_rules_registry.py", "--license", "HK", "--destination", "JP", "--json"]
        )
        data_hk_jp = json.loads(res_hk_jp.stdout)
        self.assertTrue(data_hk_jp["allowed"])
        self.assertEqual(data_hk_jp["eligibility_status"], "idp_required")
        self.assertEqual(data_hk_jp["license_basis"], "HK")

        # Multi-license CLI (both repeatable and comma-separated) -> allowed with basis HK
        for lic_args in (["--license", "CN", "--license", "HK"], ["--license", "CN,HK"]):
            res_multi = run_cli(
                [
                    PY,
                    "scripts/driving_rules_registry.py",
                    *lic_args,
                    "--destination",
                    "JP",
                    "--origin",
                    "CN",
                    "--json",
                ]
            )
            data_multi = json.loads(res_multi.stdout)
            self.assertTrue(data_multi["allowed"])
            self.assertEqual(data_multi["license_basis"], "HK")
            self.assertFalse(data_multi["traffic_side_switch_from_license"])
            self.assertTrue(data_multi["traffic_side_switch_from_origin"])

        # Unlisted long-tail destinations IS / ZA -> exit code 0, unverified_requires_check
        for dest, side in (("IS", "RHT"), ("ZA", "LHT")):
            res_unlisted = run_cli(
                [PY, "scripts/driving_rules_registry.py", "--license", "CN", "--destination", dest, "--json"]
            )
            data_unlisted = json.loads(res_unlisted.stdout)
            self.assertTrue(data_unlisted["allowed"])
            self.assertFalse(data_unlisted["is_redline_blocked"])
            self.assertEqual(data_unlisted["eligibility_status"], "unverified_requires_check")
            self.assertEqual(data_unlisted["traffic_side"], side)
            self.assertTrue(data_unlisted["recheck_before_departure"])

        # Human-readable text output on allowed destination
        res_fr_text = run_cli(
            [PY, "scripts/driving_rules_registry.py", "--license", "CN", "--destination", "FR"]
        )
        self.assertIn("ALLOWED", res_fr_text.stdout)
        self.assertIn("securite-routiere.gouv.fr", res_fr_text.stdout)

    def test_cli_multi_destination_route_and_invalid_input_handling(self) -> None:
        # Schengen multi-country route -> exit code 0
        res_eu = run_cli(
            [
                PY,
                "scripts/driving_rules_registry.py",
                "--license",
                "CN",
                "--destination",
                "FR,CH,IT",
                "--json",
            ]
        )
        data_eu = json.loads(res_eu.stdout)
        self.assertTrue(data_eu["allowed"])
        self.assertEqual(data_eu["vignette_required_jurisdictions"], ["CH"])
        self.assertEqual(data_eu["restricted_zone_jurisdictions"], ["FR", "IT"])
        self.assertEqual(len(data_eu["destinations"]), 3)

        # Multi-destination route with a redline hit -> exit code 1
        res_mix = run_cli(
            [
                PY,
                "scripts/driving_rules_registry.py",
                "--license",
                "CN",
                "--destination",
                "FR",
                "--destination",
                "JP",
                "--json",
            ],
            check=False,
        )
        self.assertEqual(res_mix.returncode, 1)
        data_mix = json.loads(res_mix.stdout)
        self.assertFalse(data_mix["allowed"])
        self.assertEqual(data_mix["blocked_destinations"], ["JP"])

        # Multi-destination text output
        res_eu_text = run_cli(
            [PY, "scripts/driving_rules_registry.py", "--license", "CN", "--destination", "FR,CH"]
        )
        self.assertIn("FR", res_eu_text.stdout)
        self.assertIn("CH", res_eu_text.stdout)

        # Invalid jurisdiction code -> exit code 1 with error message on stderr
        res_bad = run_cli(
            [PY, "scripts/driving_rules_registry.py", "--license", "CN", "--destination", "JAPAN", "--json"],
            check=False,
        )
        self.assertEqual(res_bad.returncode, 1)
        self.assertIn("error:", res_bad.stderr)

        # Missing required destination when not --list -> non-zero exit
        res_missing = run_cli(
            [PY, "scripts/driving_rules_registry.py", "--license", "CN"],
            check=False,
        )
        self.assertNotEqual(res_missing.returncode, 0)


if __name__ == "__main__":
    unittest.main()
