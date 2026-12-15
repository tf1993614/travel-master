#!/usr/bin/env python3
"""Unified offline unittest orchestrator for travel-master."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import unittest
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


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--milestone",
        choices=["m1", "m2", "all"],
        default="all",
        help="filter discovered tests by milestone tag (default: all)",
    )
    parser.add_argument(
        "--require-chrome",
        action="store_true",
        help="require Chrome/Chromium PDF parity checks instead of skipping when absent",
    )
    parser.add_argument(
        "--pattern",
        default="test_*.py",
        help="unittest discovery filename pattern (default: test_*.py)",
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


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.require_chrome:
        os.environ["TRAVEL_MASTER_REQUIRE_CHROME"] = "1"
        if not find_chrome():
            print(
                "error: --require-chrome was specified, but no Chrome/Chromium binary "
                "(google-chrome, chromium, chromium-browser) was found on PATH.",
                file=sys.stderr,
            )
            return 1
    else:
        os.environ["TRAVEL_MASTER_REQUIRE_CHROME"] = "0"

    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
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
