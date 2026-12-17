"""Offline tests for deterministic repository hygiene guardrails."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.helpers import PY, run_cli

MILESTONE = "m1"


class TestRepoHygieneGuardrails(unittest.TestCase):
    def test_repo_hygiene_cli_passes_cleanly_on_current_repo(self) -> None:
        res = run_cli([PY, "scripts/check_repo_hygiene.py", "--json"])
        report = json.loads(res.stdout)
        self.assertTrue(report["ok"], f"Hygiene errors: {report['errors']}")
        self.assertEqual(report["error_count"], 0)
        self.assertEqual(
            set(report["checks"].keys()),
            {
                "stdlib_only_imports",
                "legacy_v1_field_leaks",
                "v1_fixture_immutability",
                "doc_schema_key_sync",
                "function_length_ratchet",
            },
        )

    def test_hygiene_detectors_catch_third_party_import_v1_leak_and_monolith_growth(self) -> None:
        import check_repo_hygiene as hygiene

        with tempfile.TemporaryDirectory() as tmp:
            tmp_scripts = Path(tmp)

            # 1. Disallowed third-party import
            (tmp_scripts / "bad_import.py").write_text("import requests\n", encoding="utf-8")
            import_errs = hygiene.check_stdlib_only_imports(tmp_scripts)
            self.assertTrue(any("requests" in e for e in import_errs), import_errs)

            # 2. Legacy *_cny / amap_source_id leak outside boundary
            (tmp_scripts / "bad_v1_leak.py").write_text(
                "def read(x):\n    return x.get('total_cny') or x.get('amap_source_id')\n",
                encoding="utf-8",
            )
            leak_errs = hygiene.check_legacy_v1_field_leaks(tmp_scripts)
            self.assertTrue(any("total_cny" in e for e in leak_errs), leak_errs)
            self.assertTrue(any("amap_source_id" in e for e in leak_errs), leak_errs)

            # 3. Function-length ratchet catches new function > max_new_lines
            body = "\n".join("    x += 1" for _ in range(30))
            (tmp_scripts / "bad_monolith.py").write_text(
                f"def oversized(x):\n{body}\n    return x\n",
                encoding="utf-8",
            )
            ratchet_errs = hygiene.check_function_length_ratchet(
                tmp_scripts,
                max_new_lines=20,
                baseline={},
            )
            self.assertTrue(any("oversized" in e for e in ratchet_errs), ratchet_errs)

    def test_selftest_no_chrome_flag_and_mutual_exclusion(self) -> None:
        # --no-chrome and --require-chrome are mutually exclusive
        bad = run_cli(
            [PY, "scripts/selftest.py", "--no-chrome", "--require-chrome"],
            check=False,
        )
        self.assertNotEqual(bad.returncode, 0)

        # --no-chrome skips Chrome parity test cleanly while exiting 0
        ok = run_cli(
            [PY, "scripts/selftest.py", "--no-chrome", "--pattern", "test_m1_golden.py"],
        )
        self.assertIn("selftest passed", ok.stdout)
        self.assertIn("skipped=1", ok.stderr)


if __name__ == "__main__":
    unittest.main()
