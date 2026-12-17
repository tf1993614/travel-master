#!/usr/bin/env python3
"""Deterministic pure-stdlib repository hygiene guardrails for travel-master."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"

ALLOWLISTED_THIRD_PARTY_IMPORTS: dict[str, set[str]] = {
    "amap_keyring.py": {"cryptography"},
}

LEGACY_V1_BOUNDARY_FILES: set[str] = {
    "trip_bundle_v2.py",
    "cost_compare.py",
    "normalize_mcp_results.py",
    "normalize_trip_request.py",
    "validate_trip_bundle.py",
    "refuel_charge_planner.py",
    "tripcom_scraper.py",
    "check_repo_hygiene.py",
}

LEGACY_V1_FIELD_RE = re.compile(
    r"^(?:[a-z][a-z0-9_]*_cny(?:_per_[a-z0-9_]+)?|amap_source_id|train_no)$"
)

FORBIDDEN_HARDCODED_PROVIDER_CONSTANTS: dict[str, set[str]] = {
    "validate_trip_bundle.py": {"AMAP_LABEL", "RAIL_LABEL", "PRIMARY_WEATHER_LABELS"},
    "render_pdf.py": {"AMAP_LABEL", "RAIL_LABEL", "PRIMARY_WEATHER_LABELS"},
}

V1_FIXTURE_SHA256: dict[str, str] = {
    "fixtures/sample_mcp_bundle.json": "cafccca4c0eb0837fb02187a50116dec50f815fc2fe10d99ee4d6d15f9fcf700",
    "fixtures/sample_request.json": "abae254433e87d7dbe9b9ee841d370d941c5c2ace34288443f473f7407847d16",
    "fixtures/sample_tripcom_snapshot.json": "f3152e974c4a1c87eb4690a1823f63c23dcf675b9d855c09421ee3284edc86b2",
    "fixtures/tripcom/sample_hotel.html": "cef80e9f8b71fff124d44298c5a0434ca9de226a37f6958c1d1a878a5bd3ef69",
    "fixtures/tripcom/sample_flight.html": "46b75c8f6702425f67880d883f3e6d4ffbd5f2c65681abe84e5e6ba29d1dea4a",
    "fixtures/wttr/sample_guilin.json": "940adff1dd65c6771591daab9d360171e4de8775d68b82912158b9cc9dbf0989",
}

MAX_NEW_FUNCTION_LINES = 250

# Shrinking ratchet for pre-existing large functions in scripts/.
# Never raise these numbers; decompose functions and lower/remove entries over time.
LARGE_FUNCTION_BASELINE: dict[str, int] = {
    "check_mcp_servers.py:check": 296,
    "cost_compare.py:_evaluate_option": 512,
    "refuel_charge_planner.py:plan_v2": 278,
    "trip_bundle_v2.py:adapt_bundle_v1_to_v2": 505,
    "validate_trip_bundle.py:_validate_v1_bundle": 284,
    "validate_trip_bundle.py:_validate_v2_bundle": 1986,
}


def check_stdlib_only_imports(scripts_dir: Path) -> list[str]:
    """Verify scripts/*.py only import Python stdlib, sibling scripts, or allowlisted optional deps."""
    errors: list[str] = []
    local_modules = {p.stem for p in scripts_dir.glob("*.py")}
    stdlib_names = set(sys.stdlib_module_names) | {"__future__"}

    for path in sorted(scripts_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        allowed_extra = ALLOWLISTED_THIRD_PARTY_IMPORTS.get(path.name, set())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    if top not in stdlib_names and top not in local_modules and top not in allowed_extra:
                        errors.append(f"{path.name}:{node.lineno}: disallowed third-party import '{alias.name}'")
            elif isinstance(node, ast.ImportFrom):
                if node.level and node.level > 0:
                    continue
                if not node.module:
                    continue
                top = node.module.split(".", 1)[0]
                if top not in stdlib_names and top not in local_modules and top not in allowed_extra:
                    errors.append(f"{path.name}:{node.lineno}: disallowed third-party import from '{node.module}'")
    return errors


def check_legacy_v1_field_leaks(scripts_dir: Path) -> list[str]:
    """Prevent legacy v1 keys (*_cny, amap_source_id, train_no) and hardcoded provider labels outside boundaries."""
    errors: list[str] = []
    for path in sorted(scripts_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

        forbidden_consts = FORBIDDEN_HARDCODED_PROVIDER_CONSTANTS.get(path.name, set())
        if forbidden_consts:
            for node in tree.body:
                targets: list[str] = []
                if isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Name):
                            targets.append(t.id)
                elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    targets.append(node.target.id)
                for name in targets:
                    if name in forbidden_consts:
                        errors.append(
                            f"{path.name}:{node.lineno}: forbidden hardcoded provider constant '{name}' "
                            "(use scripts/provider_registry.py instead)"
                        )

        if path.name in LEGACY_V1_BOUNDARY_FILES:
            continue

        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                val = node.value.strip()
                if LEGACY_V1_FIELD_RE.match(val):
                    errors.append(
                        f"{path.name}:{node.lineno}: legacy v1 field literal '{val}' outside v1 compatibility boundary"
                    )
    return errors


def check_v1_fixture_immutability(root: Path) -> list[str]:
    """Verify the 6 v1 baseline fixtures have not been modified."""
    errors: list[str] = []
    for rel, expected_sha in V1_FIXTURE_SHA256.items():
        fpath = root / rel
        if not fpath.exists():
            errors.append(f"missing immutable v1 fixture: {rel}")
            continue
        actual_sha = hashlib.sha256(fpath.read_bytes()).hexdigest()
        if actual_sha != expected_sha:
            errors.append(
                f"immutable v1 fixture modified: {rel} (expected sha256 {expected_sha[:12]}, got {actual_sha[:12]})"
            )
    return errors


def check_doc_schema_key_sync(root: Path) -> list[str]:
    """Verify emitted tripcom_scraper JSON keys are all documented in references/tripcom_scraper_schema.md."""
    errors: list[str] = []
    schema_doc = root / "references" / "tripcom_scraper_schema.md"
    if not schema_doc.exists():
        return [f"missing schema doc: {schema_doc.relative_to(root)}"]
    doc_text = schema_doc.read_text(encoding="utf-8")

    emitted_keys: set[str] = set()
    for fixture_name in ("sample_hotel.html", "sample_flight_v2.html"):
        fixture_path = root / "fixtures" / "tripcom" / fixture_name
        proc = subprocess.run(
            [
                sys.executable,
                str(root / "scripts" / "tripcom_scraper.py"),
                "parse",
                "--input",
                str(fixture_path),
                "--include-flights",
            ],
            cwd=root,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            errors.append(f"tripcom_scraper parse failed on {fixture_name}: {proc.stderr.strip()}")
            continue
        data = json.loads(proc.stdout)
        emitted_keys.update(data.keys())
        for section in ("hotels", "flights", "sources"):
            for item in data.get(section) or []:
                if isinstance(item, dict):
                    emitted_keys.update(item.keys())

    for key in sorted(emitted_keys):
        if f"`{key}" not in doc_text and f'"{key}"' not in doc_text:
            errors.append(
                f"references/tripcom_scraper_schema.md missing emitted tripcom_scraper key '{key}'"
            )
    return errors


def check_function_length_ratchet(
    scripts_dir: Path,
    *,
    max_new_lines: int = MAX_NEW_FUNCTION_LINES,
    baseline: dict[str, int] | None = None,
) -> list[str]:
    """Enforce a shrinking function-length ratchet across scripts/*.py."""
    errors: list[str] = []
    limits = LARGE_FUNCTION_BASELINE if baseline is None else baseline

    for path in sorted(scripts_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            span = (node.end_lineno or node.lineno) - node.lineno + 1
            key = f"{path.name}:{node.name}"
            cap = limits.get(key, max_new_lines)
            if span > cap:
                errors.append(
                    f"{path.name}:{node.lineno}: function '{node.name}' is {span} lines (limit: {cap}; "
                    "decompose instead of growing monoliths)"
                )
    return errors


def run_all_checks(root: Path = ROOT) -> dict[str, Any]:
    scripts_dir = root / "scripts"
    checks = {
        "stdlib_only_imports": check_stdlib_only_imports(scripts_dir),
        "legacy_v1_field_leaks": check_legacy_v1_field_leaks(scripts_dir),
        "v1_fixture_immutability": check_v1_fixture_immutability(root),
        "doc_schema_key_sync": check_doc_schema_key_sync(root),
        "function_length_ratchet": check_function_length_ratchet(scripts_dir),
    }
    all_errors = [err for errs in checks.values() for err in errs]
    return {
        "ok": len(all_errors) == 0,
        "error_count": len(all_errors),
        "checks": checks,
        "errors": all_errors,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON report")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = run_all_checks(ROOT)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif report["ok"]:
        print(f"repo hygiene passed ({len(report['checks'])} checks, 0 errors)")
    else:
        for err in report["errors"]:
            print(f"hygiene error: {err}", file=sys.stderr)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
