"""Shared offline test helpers for travel-master unittest suites."""

from __future__ import annotations

import contextlib
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
FIXTURES_DIR = ROOT / "fixtures"
PY = sys.executable

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from pdf_backend import (  # noqa: E402, F401
    build_simple_pdf_bytes,
    count_pdf_pages,
    find_chrome,
)


def require_chrome_enabled() -> bool:
    return os.environ.get("TRAVEL_MASTER_REQUIRE_CHROME", "").strip().lower() in {"1", "true", "yes"}


def skip_chrome_enabled() -> bool:
    return os.environ.get("TRAVEL_MASTER_SKIP_CHROME", "").strip().lower() in {"1", "true", "yes"}


def ensure_chrome_or_skip(test_case: unittest.TestCase) -> str:
    if skip_chrome_enabled():
        test_case.skipTest("Chrome PDF parity skipped (--no-chrome)")
    chrome_bin = find_chrome()
    if not chrome_bin:
        if require_chrome_enabled():
            test_case.fail("--require-chrome was requested but no Chrome/Chromium binary was found")
        test_case.skipTest("Chrome/Chromium not installed; skipped Chrome PDF parity check")
    return chrome_bin


def run_cli(
    command: list[str],
    *,
    env: dict[str, str] | None = None,
    check: bool = True,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy() if env is None else dict(env)
    merged_env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=merged_env,
        input=input_text,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if check and result.returncode != 0:
        raise AssertionError(
            "command failed: "
            + " ".join(command)
            + f"\nreturncode: {result.returncode}"
            + "\nstdout:\n"
            + result.stdout
            + "\nstderr:\n"
            + result.stderr
        )
    return result


@contextlib.contextmanager
def isolated_bin_env(
    *,
    commands: tuple[str, ...] = ("npx", "uvx"),
    extra_env: dict[str, str] | None = None,
    strip_env: tuple[str, ...] = (),
) -> Iterator[tuple[dict[str, str], Path]]:
    """Build a subprocess environment with an isolated PATH containing ONLY requested stub commands.

    This guarantees tests never depend on (or accidentally detect) host-installed
    `npx`, `uvx`, `flyai`, etc.
    """
    with tempfile.TemporaryDirectory() as tmp:
        bin_dir = Path(tmp) / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        for cmd in commands:
            stub = bin_dir / cmd
            stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            stub.chmod(stub.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

        env = os.environ.copy()
        for key in strip_env:
            env.pop(key, None)
        if extra_env:
            env.update(extra_env)
        env["PATH"] = str(bin_dir)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        yield env, bin_dir


def extract_sections(html_text: str) -> list[tuple[str, str, str]]:
    """Extract (page_id, css_classes, inner_html) for every rendered `<section class="...page...">`."""
    pattern = re.compile(
        r'<section\s+class="([^"]*page[^"]*)"\s+id="([^"]+)">(.*?)</section>',
        re.S,
    )
    return [(m.group(2), m.group(1), m.group(3)) for m in pattern.finditer(html_text)]


def extract_footers(html_text: str) -> list[str]:
    """Extract continuous page footer text strings (`第 X / Y 页`)."""
    return re.findall(r'<span class="footer-page">([^<]+)</span>', html_text)


@dataclass(frozen=True)
class FakePdfRenderCall:
    """Recorded invocation against `FakePdfAdapter.render`."""

    html_text: str
    output: Path
    html_path: Path | None


class FakePdfAdapter:
    """Reusable in-memory `PdfEnginePort` test double for backend and `publish_pdf` tests."""

    def __init__(
        self,
        *,
        name: str = "fake",
        error: Exception | None = None,
        page_count: int | None = None,
        pdf_bytes: bytes | None = None,
        write_output: bool = True,
    ) -> None:
        self.name = name
        self.error = error
        self.page_count = page_count
        self.pdf_bytes = pdf_bytes
        self.write_output = write_output
        self.calls: list[FakePdfRenderCall] = []

    def render(
        self,
        html_text: str,
        output: Path,
        *,
        html_path: Path | None = None,
    ) -> Path:
        out_path = Path(output)
        self.calls.append(
            FakePdfRenderCall(
                html_text=html_text,
                output=out_path,
                html_path=Path(html_path) if html_path is not None else None,
            )
        )
        if self.error is not None:
            raise self.error
        if self.write_output:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            if self.pdf_bytes is not None:
                payload = self.pdf_bytes
            else:
                pages = self.page_count if self.page_count is not None else max(1, len(extract_sections(html_text)))
                payload = build_simple_pdf_bytes([[f"Fake page {idx}"] for idx in range(1, pages + 1)])
            out_path.write_bytes(payload)
        return out_path
