#!/usr/bin/env python3
"""Unified offline unittest orchestrator for travel-master."""

from __future__ import annotations

import argparse
import fnmatch
import os
import re
import shutil
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterable


ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = ROOT / "tests"
SCRIPTS_DIR = ROOT / "scripts"

for _entry in (str(ROOT), str(SCRIPTS_DIR)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)


def find_chrome() -> str | None:
    return (
        shutil.which("google-chrome")
        or shutil.which("chromium")
        or shutil.which("chromium-browser")
    )


def default_jobs() -> int:
    return max(1, min(8, os.cpu_count() or 1))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--milestone",
        choices=["m1", "m2", "all"],
        default="all",
        help="filter discovered tests by milestone tag (default: all)",
    )
    chrome_group = parser.add_mutually_exclusive_group()
    chrome_group.add_argument(
        "--require-chrome",
        action="store_true",
        help="require Chrome/Chromium PDF parity checks instead of skipping when absent",
    )
    chrome_group.add_argument(
        "--no-chrome",
        action="store_true",
        help="skip headless Chrome PDF parity checks for fast TDD inner loops",
    )
    parser.add_argument(
        "--pattern",
        default="test_*.py",
        help="unittest discovery filename pattern (default: test_*.py)",
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=default_jobs(),
        help="parallel test-module workers (default: min(8, cpu_count); use 1 for sequential)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="run unittest with verbose output",
    )
    return parser.parse_args(argv)


def _iter_test_cases(suite: unittest.TestSuite) -> Iterable[unittest.TestCase]:
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _iter_test_cases(item)
        else:
            yield item


def _case_milestones(case: unittest.TestCase) -> set[str]:
    cls_tag = getattr(case.__class__, "MILESTONE", None)
    mod = sys.modules.get(case.__class__.__module__)
    mod_tag = getattr(mod, "MILESTONE", None) if mod is not None else None
    raw = cls_tag if cls_tag is not None else (mod_tag if mod_tag is not None else "m1")
    if isinstance(raw, str):
        return {raw.strip().lower()}
    return {str(tag).strip().lower() for tag in raw}


def discover_suite(
    *,
    milestone: str = "all",
    pattern: str = "test_*.py",
) -> unittest.TestSuite:
    loader = unittest.TestLoader()
    discovered = loader.discover(
        start_dir=str(TESTS_DIR),
        pattern=pattern,
        top_level_dir=str(ROOT),
    )
    if milestone == "all":
        return discovered

    filtered = unittest.TestSuite()
    for case in _iter_test_cases(discovered):
        tags = _case_milestones(case)
        if milestone in tags or "all" in tags:
            filtered.addTest(case)
    return filtered


def _matching_test_files(pattern: str) -> list[str]:
    return sorted(
        p.name
        for p in TESTS_DIR.iterdir()
        if p.is_file() and fnmatch.fnmatch(p.name, pattern)
    )


def _parse_unittest_summary(stderr_text: str) -> tuple[int, int]:
    ran = 0
    skipped = 0
    ran_m = re.search(r"Ran (\d+) tests? in ", stderr_text)
    if ran_m:
        ran = int(ran_m.group(1))
    skip_m = re.search(r"skipped=(\d+)", stderr_text)
    if skip_m:
        skipped = int(skip_m.group(1))
    return ran, skipped


def _run_parallel_modules(args: argparse.Namespace, test_files: list[str]) -> int:
    t0 = time.monotonic()
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    def _run_one(filename: str) -> tuple[str, subprocess.CompletedProcess[str]]:
        cmd = [
            sys.executable,
            str(Path(__file__).resolve()),
            "--milestone",
            args.milestone,
            "--pattern",
            filename,
            "--jobs",
            "1",
        ]
        if args.require_chrome:
            cmd.append("--require-chrome")
        elif args.no_chrome:
            cmd.append("--no-chrome")
        if args.verbose:
            cmd.append("-v")
        proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True)
        return filename, proc

    workers = max(1, min(args.jobs, len(test_files)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(_run_one, test_files))

    total_ran = 0
    total_skipped = 0
    failed = False
    for filename, proc in results:
        ran, skipped = _parse_unittest_summary(proc.stderr)
        total_ran += ran
        total_skipped += skipped
        if proc.returncode != 0:
            failed = True
            print(f"=== FAILED: {filename} (exit {proc.returncode}) ===", file=sys.stderr)
            if proc.stdout:
                print(proc.stdout.rstrip(), file=sys.stderr)
            if proc.stderr:
                print(proc.stderr.rstrip(), file=sys.stderr)
        elif args.verbose and ran > 0:
            lines = [
                ln
                for ln in proc.stderr.splitlines()
                if not ln.startswith("------")
                and not ln.startswith("Ran ")
                and ln.strip() not in {"", "OK"}
                and not ln.startswith("OK (")
            ]
            if lines:
                print("\n".join(lines), file=sys.stderr)

    elapsed = time.monotonic() - t0
    print("-" * 70, file=sys.stderr)
    print(f"Ran {total_ran} tests in {elapsed:.3f}s (jobs={workers})", file=sys.stderr)
    if failed:
        print("\nFAILED", file=sys.stderr)
        return 1
    if total_skipped:
        print(f"\nOK (skipped={total_skipped})", file=sys.stderr)
    else:
        print("\nOK", file=sys.stderr)
    print("selftest passed")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.no_chrome:
        os.environ["TRAVEL_MASTER_SKIP_CHROME"] = "1"
        os.environ["TRAVEL_MASTER_REQUIRE_CHROME"] = "0"
    elif args.require_chrome:
        os.environ["TRAVEL_MASTER_SKIP_CHROME"] = "0"
        os.environ["TRAVEL_MASTER_REQUIRE_CHROME"] = "1"
        if not find_chrome():
            print(
                "error: --require-chrome was specified, but no Chrome/Chromium binary "
                "(google-chrome, chromium, chromium-browser) was found on PATH.",
                file=sys.stderr,
            )
            return 1
    else:
        os.environ["TRAVEL_MASTER_SKIP_CHROME"] = "0"
        os.environ["TRAVEL_MASTER_REQUIRE_CHROME"] = "0"

    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"

    matched_files = _matching_test_files(args.pattern)
    if args.jobs > 1 and len(matched_files) > 1:
        return _run_parallel_modules(args, matched_files)

    suite = discover_suite(milestone=args.milestone, pattern=args.pattern)
    verbosity = 2 if args.verbose else 1
    runner = unittest.TextTestRunner(verbosity=verbosity)
    result = runner.run(suite)

    if not result.wasSuccessful():
        return 1

    print("selftest passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
