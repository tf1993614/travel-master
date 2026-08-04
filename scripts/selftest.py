#!/usr/bin/env python3
"""Run travel-master fixture checks without network access."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def run(command: list[str]) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        raise RuntimeError(
            "command failed: "
            + " ".join(command)
            + "\nstdout:\n"
            + result.stdout
            + "\nstderr:\n"
            + result.stderr
        )
    return result


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        normalized = tmpdir / "normalized.json"
        tripcom = tmpdir / "tripcom.json"
        cost_bundle = tmpdir / "bundle_with_costs.json"
        pdf = tmpdir / "sample.pdf"

        run([PY, "scripts/normalize_trip_request.py", "fixtures/sample_request.json", "--output", str(normalized), "--pretty"])
        normalized_data = json.loads(normalized.read_text(encoding="utf-8"))
        assert normalized_data["trip"]["days"] == 2

        run(
            [
                PY,
                "scripts/tripcom_scraper.py",
                "parse",
                "--input",
                "fixtures/tripcom/sample_hotel.html",
                "--trip",
                '{"destination":"Guilin","check_in":"2026-10-01","check_out":"2026-10-02","currency":"CNY"}',
                "--output",
                str(tripcom),
                "--pretty",
            ]
        )
        tripcom_data = json.loads(tripcom.read_text(encoding="utf-8"))
        assert tripcom_data["hotels"], "Trip.com parser did not extract hotels"

        run(
            [
                PY,
                "scripts/cost_compare.py",
                "fixtures/sample_mcp_bundle.json",
                "--merge",
                "--output",
                str(cost_bundle),
                "--pretty",
            ]
        )
        bundle_data = json.loads(cost_bundle.read_text(encoding="utf-8"))
        assert bundle_data["cost_comparison"]["options"]

        run([PY, "scripts/refuel_charge_planner.py", "fixtures/sample_mcp_bundle.json", "--pretty"])
        run([PY, "scripts/validate_trip_bundle.py", str(cost_bundle)])
        run([PY, "scripts/render_pdf.py", str(cost_bundle), str(pdf), "--pdf-engine", "simple"])
        assert pdf.read_bytes().startswith(b"%PDF")

    print("selftest passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

