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
                "unreachable_branches",
                "urllib_timeout_handlers",
                "source_id_ref_sync",
                "doc_cli_flags",
                "v2_fixture_formatting",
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

    def test_m2_retro_hygiene_detectors_catch_dead_branch_timeout_source_id_doc_flags_and_minified_json(self) -> None:
        import check_repo_hygiene as hygiene

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            tmp_scripts = tmp_root / "scripts"
            tmp_refs = tmp_root / "references"
            tmp_fixtures_v2 = tmp_root / "fixtures" / "v2"
            tmp_scripts.mkdir(parents=True)
            tmp_refs.mkdir(parents=True)
            tmp_fixtures_v2.mkdir(parents=True)

            # 1. Unreachable nested branch (H1/C1 regression class)
            (tmp_scripts / "bad_branch.py").write_text(
                "def check(t_type, prov):\n"
                "    if t_type == 'rail' and prov:\n"
                "        if prov == '12306':\n"
                "            return 1\n"
                "        elif t_type in ('ferry', 'coach', 'transit_pass'):\n"
                "            return 2\n"
                "    return 0\n",
                encoding="utf-8",
            )
            branch_errs = hygiene.check_unreachable_branches(tmp_scripts)
            self.assertTrue(any("t_type in ('ferry', 'coach', 'transit_pass')" in e for e in branch_errs), branch_errs)

            # 2. Bare urllib.error.URLError without TimeoutError/OSError (C7 regression class)
            (tmp_scripts / "bad_urllib.py").write_text(
                "import urllib.error, urllib.request\n"
                "def fetch(url):\n"
                "    try:\n"
                "        return urllib.request.urlopen(url).read()\n"
                "    except urllib.error.URLError:\n"
                "        return b''\n",
                encoding="utf-8",
            )
            timeout_errs = hygiene.check_urllib_timeout_handlers(tmp_scripts)
            self.assertTrue(any("bad_urllib.py" in e and "TimeoutError" in e for e in timeout_errs), timeout_errs)

            # 3. Untracked *_source_id in collector or v2 fixture (H2/A3 regression class)
            (tmp_scripts / "overseas_transit.py").write_text(
                "def build():\n    return {'ghost_source_id': 'src-1'}\n",
                encoding="utf-8",
            )
            (tmp_fixtures_v2 / "sample.json").write_text(
                '{\n  "ticket": {"untracked_source_id": "src-2"}\n}\n',
                encoding="utf-8",
            )
            sid_errs = hygiene.check_source_id_ref_sync(tmp_root)
            self.assertTrue(any("ghost_source_id" in e for e in sid_errs), sid_errs)
            self.assertTrue(any("untracked_source_id" in e for e in sid_errs), sid_errs)

            # 4. Documented CLI flag mismatch (H5/C3 regression class)
            (tmp_scripts / "demo_cli.py").write_text(
                "import argparse\n"
                "p = argparse.ArgumentParser()\n"
                "p.add_argument('--real-flag')\n"
                "p.parse_args()\n",
                encoding="utf-8",
            )
            (tmp_refs / "guide.md").write_text(
                "```bash\npython3 scripts/demo_cli.py --real-flag x --bogus-flag y\n```\n",
                encoding="utf-8",
            )
            cli_errs = hygiene.check_doc_cli_flags(tmp_root)
            self.assertTrue(any("--bogus-flag" in e for e in cli_errs), cli_errs)

            # 5. Minified single-line v2 JSON fixture
            blob = json.dumps({"trip": {"title": "x" * 140, "days": 3}})
            (tmp_fixtures_v2 / "minified.json").write_text(blob + "\n", encoding="utf-8")
            fmt_errs = hygiene.check_v2_fixture_formatting(tmp_root)
            self.assertTrue(any("minified.json" in e for e in fmt_errs), fmt_errs)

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
