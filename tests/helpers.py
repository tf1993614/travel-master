"""Shared offline test helpers for travel-master unittest suites."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from typing import Iterator

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
FIXTURES_DIR = ROOT / "fixtures"
PY = sys.executable

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


def require_chrome_enabled() -> bool:
    return os.environ.get("TRAVEL_MASTER_REQUIRE_CHROME", "").strip().lower() in {"1", "true", "yes"}


def find_chrome() -> str | None:
    return (
        shutil.which("google-chrome")
        or shutil.which("chromium")
        or shutil.which("chromium-browser")
    )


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


def _extract_pages_count(blob: bytes) -> int | None:
    patterns = (
        rb"/Type\s*/Pages\b[^>]{0,400}?/Count\s+(\d+)",
        rb"/Count\s+(\d+)[^>]{0,400}?/Type\s*/Pages\b",
    )
    counts: list[int] = []
    for pattern in patterns:
        for match in re.finditer(pattern, blob, re.S):
            counts.append(int(match.group(1)))
    if counts:
        return max(counts)
    leaf_pages = re.findall(rb"/Type\s*/Page\b(?!s)", blob)
    if leaf_pages:
        return len(leaf_pages)
    return None


def count_pdf_pages(pdf_bytes: bytes) -> int:
    """Pure-Python PDF page count parser supporting uncompressed and FlateDecode object streams."""
    if not pdf_bytes.startswith(b"%PDF"):
        raise ValueError("input does not start with %PDF header")

    direct = _extract_pages_count(pdf_bytes)
    if direct is not None:
        return direct

    # Fallback: scan FlateDecode streams (e.g., PDF 1.5+ /ObjStm compressed objects).
    decompressed_chunks: list[bytes] = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf_bytes, re.S):
        raw = match.group(1)
        try:
            decompressed_chunks.append(zlib.decompress(raw))
        except zlib.error:
            continue
    if decompressed_chunks:
        combined = b"\n".join(decompressed_chunks)
        from_streams = _extract_pages_count(combined)
        if from_streams is not None:
            return from_streams

    raise ValueError("could not determine PDF page count")
