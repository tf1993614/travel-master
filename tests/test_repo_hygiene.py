"""Offline tests for deterministic repository hygiene guardrails."""

from __future__ import annotations

import ast
import json
import tempfile
import unittest
from pathlib import Path

from tests.helpers import PY, ROOT, run_cli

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
                "script_import_dag",
                "validator_pool_iteration",
                "test_anti_patterns",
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
            self.assertTrue(
                any("ghost_source_id" in e and "trip_bundle_v2.V2_SOURCE_REF_KEYS" in e for e in sid_errs),
                sid_errs,
            )
            self.assertTrue(
                any("untracked_source_id" in e and "trip_bundle_v2.V2_SOURCE_REF_KEYS" in e for e in sid_errs),
                sid_errs,
            )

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

    def test_trip_bundle_v2_removes_transitional_v1_compat_aliases(self) -> None:
        import trip_bundle_v2 as v2
        import v1_compat

        for removed_name in (
            "adapt_bundle_v1_to_v2",
            "upgrade_bundle_v1_to_v2",
            "find_legacy_fields_in_v2",
            "_load_v1_compat",
        ):
            self.assertFalse(
                hasattr(v2, removed_name),
                f"trip_bundle_v2 must no longer expose transitional alias {removed_name!r}",
            )

        for canonical_name in (
            "adapt_bundle_v1_to_v2",
            "upgrade_bundle_v1_to_v2",
            "find_legacy_fields_in_v2",
        ):
            self.assertTrue(
                callable(getattr(v1_compat, canonical_name, None)),
                f"v1_compat must expose canonical helper {canonical_name!r}",
            )

        # Acyclic module DAG: trip_bundle_v2 must not import v1_compat at module top-level
        v2_tree = ast.parse((ROOT / "scripts" / "trip_bundle_v2.py").read_text(encoding="utf-8"))
        top_imports: set[str] = set()
        for node in v2_tree.body:
            if isinstance(node, ast.Import):
                top_imports.update(alias.name.split(".", 1)[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                top_imports.add(node.module.split(".", 1)[0])
        self.assertNotIn("v1_compat", top_imports)

    def test_source_id_ref_sync_sources_from_trip_bundle_v2_and_validator_removes_reexport(self) -> None:
        import trip_bundle_v2 as v2
        import validate_trip_bundle as vtb

        self.assertTrue(hasattr(v2, "V2_SOURCE_REF_KEYS"))
        self.assertFalse(
            hasattr(vtb, "V2_SOURCE_REF_KEYS"),
            "validate_trip_bundle must no longer re-export transitional V2_SOURCE_REF_KEYS",
        )
        self.assertNotIn("V2_SOURCE_REF_KEYS", getattr(vtb, "__all__", ()))

        # Verify check_repo_hygiene imports V2_SOURCE_REF_KEYS from trip_bundle_v2, not validate_trip_bundle
        hygiene_tree = ast.parse((ROOT / "scripts" / "check_repo_hygiene.py").read_text(encoding="utf-8"))
        v2_imports = [
            node.module
            for node in ast.walk(hygiene_tree)
            if isinstance(node, ast.ImportFrom)
            and any(alias.name == "V2_SOURCE_REF_KEYS" for alias in node.names)
        ]
        self.assertEqual(v2_imports, ["trip_bundle_v2"])

    def test_wave1_hygiene_ratchets_are_permanently_tightened(self) -> None:
        import check_repo_hygiene as hygiene

        self.assertEqual(
            hygiene.LARGE_FUNCTION_BASELINE,
            {},
            "Wave 1 contraction requires universal <=250-line limit with empty LARGE_FUNCTION_BASELINE",
        )
        self.assertEqual(
            hygiene.LEGACY_V1_BOUNDARY_FILES,
            {"v1_compat.py", "normalize_mcp_results.py", "check_repo_hygiene.py"},
            "LEGACY_V1_BOUNDARY_FILES must be narrowed to the exact 3 quarantined modules",
        )
        self.assertEqual(hygiene.check_function_length_ratchet(ROOT / "scripts"), [])
        self.assertEqual(hygiene.check_legacy_v1_field_leaks(ROOT / "scripts"), [])

    def test_wave1_navigation_docs_reflect_deepened_module_structure(self) -> None:
        agents_text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        for tok in (
            "scripts/trip_bundle_v2.py",
            "TripBundle",
            "OptionView",
            "scripts/v1_compat.py",
            "scripts/pdf_backend.py",
            "count_pdf_pages",
            "find_chrome",
            "scripts/provider_registry.py",
            "NON_PRICING_TOLL_PROVIDERS",
            "is_official_portal_url",
            "scripts/driving_rules_registry.py",
            "scripts/validate_overseas.py",
        ):
            self.assertIn(tok, agents_text, f"AGENTS.md missing Wave 1 navigation pointer {tok!r}")
        self.assertNotIn("shared warning/provider/risk helpers", agents_text)

        for readme_name in ("README.md", "README.en.md"):
            readme_text = (ROOT / readme_name).read_text(encoding="utf-8")
            for mod_name in ("v1_compat.py", "pdf_backend.py"):
                self.assertIn(mod_name, readme_text, f"{readme_name} scripts tree missing {mod_name}")

        schema_doc = (ROOT / "references" / "input-schema.md").read_text(encoding="utf-8")
        self.assertNotIn("scripts/trip_bundle_v2.py:adapt_bundle_v1_to_v2", schema_doc)
        self.assertIn("scripts/v1_compat.py:adapt_bundle_v1_to_v2", schema_doc)

        pdf_spec = (ROOT / "references" / "pdf-output-spec.md").read_text(encoding="utf-8")
        self.assertIn("scripts/pdf_backend.py", pdf_spec)

    def test_wave1_retro_hygiene_detectors_catch_import_cycles_pool_by_id_and_test_antipatterns(self) -> None:
        import check_repo_hygiene as hygiene

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            tmp_scripts = tmp_root / "scripts"
            tmp_tests = tmp_root / "tests"
            tmp_scripts.mkdir(parents=True)
            tmp_tests.mkdir(parents=True)

            # 1. Hidden function-local circular import & upward layer import
            (tmp_scripts / "trip_bundle_v2.py").write_text(
                "def main():\n    import v1_compat\n    return v1_compat\n",
                encoding="utf-8",
            )
            (tmp_scripts / "cost_compare.py").write_text(
                "import v1_compat\n",
                encoding="utf-8",
            )
            (tmp_scripts / "v1_compat.py").write_text(
                "import trip_bundle_v2\n"
                "def compare_v1():\n"
                "    from cost_compare import score\n"
                "    return score\n",
                encoding="utf-8",
            )
            (tmp_scripts / "validate_overseas.py").write_text(
                "from typing import TYPE_CHECKING\n"
                "if TYPE_CHECKING:\n"
                "    from validate_trip_bundle import _ValidationContext\n",
                encoding="utf-8",
            )
            (tmp_scripts / "validate_trip_bundle.py").write_text(
                "import validate_overseas\n",
                encoding="utf-8",
            )
            dag_errs = hygiene.check_script_import_dag(tmp_scripts)
            self.assertTrue(any("circular script import detected" in e and "cost_compare" in e for e in dag_errs), dag_errs)
            self.assertTrue(any("disallowed upward/cross-layer import 'cost_compare'" in e for e in dag_errs), dag_errs)
            # TYPE_CHECKING guard and trip_bundle_v2:main -> v1_compat CLI delegation must NOT trigger errors
            self.assertFalse(any("validate_overseas" in e for e in dag_errs), dag_errs)
            self.assertFalse(any("trip_bundle_v2.py" in e for e in dag_errs), dag_errs)

            # 2. Validator iterating IndexedPool.by_id (for-loop + comprehension) vs safe dict/get usage
            (tmp_scripts / "validate_sample.py").write_text(
                "def bad_iter(ctx):\n"
                "    for tid, tkt in ctx.bundle.tickets.by_id.items():\n"
                "        pass\n"
                "    ids = [k for k in ctx.bundle.routes.by_id]\n"
                "    safe_local = {'a': 1}\n"
                "    for k, v in safe_local.items():\n"
                "        pass\n"
                "    ok_lookup = ctx.bundle.tickets.by_id.get('t1')\n"
                "    return ids, ok_lookup\n",
                encoding="utf-8",
            )
            pool_errs = hygiene.check_validator_pool_iteration(tmp_scripts)
            self.assertEqual(len(pool_errs), 2, pool_errs)
            self.assertTrue(all(".by_id" in e and ".items" in e for e in pool_errs), pool_errs)

            # 3. Test anti-patterns: HTML table regex scraping + sys.stdin monkeypatching
            (tmp_tests / "test_pdf_bad.py").write_text(
                "import re\n"
                "FIXTURE = '<table><tbody><tr><td>ok</td></tr></tbody></table>'\n"
                "def check(html):\n"
                "    return re.findall(r'<tbody>(.*?)</tbody>', html, re.S)\n",
                encoding="utf-8",
            )
            (tmp_tests / "test_validation_bad.py").write_text(
                "import sys\n"
                "def check(mod):\n"
                "    mod.sys.stdin = None\n"
                "    sys.stdin = None\n",
                encoding="utf-8",
            )
            anti_errs = hygiene.check_test_anti_patterns(tmp_root)
            self.assertEqual(len(anti_errs), 3, anti_errs)
            self.assertTrue(any("HTML table regex scraping" in e for e in anti_errs), anti_errs)
            self.assertEqual(sum("sys.stdin monkeypatching" in e for e in anti_errs), 2, anti_errs)

    def test_check_repo_hygiene_sets_dont_write_bytecode(self) -> None:
        text = (ROOT / "scripts" / "check_repo_hygiene.py").read_text(encoding="utf-8")
        self.assertIn("sys.dont_write_bytecode = True", text)
        self.assertIn('os.environ["PYTHONDONTWRITEBYTECODE"] = "1"', text)


if __name__ == "__main__":
    unittest.main()
