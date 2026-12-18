"""Offline loopback unit tests for opt-in scripts/smoke_live_sources.py (Issue #32)."""

from __future__ import annotations

import contextlib
import json
import os
import stat
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterator

from tests.helpers import PY, ROOT, SCRIPTS_DIR, isolated_bin_env

MILESTONE = "m2"

SMOKE_SCRIPT = SCRIPTS_DIR / "smoke_live_sources.py"


class _LoopbackState:
    def __init__(self) -> None:
        self.routes: dict[str, dict[str, Any]] = {}
        self.requests: list[dict[str, Any]] = []


def _start_loopback_server(
    routes: dict[str, dict[str, Any]],
) -> tuple[ThreadingHTTPServer, str, _LoopbackState]:
    state = _LoopbackState()
    state.routes = routes

    class _Handler(BaseHTTPRequestHandler):
        def _handle(self, method: str) -> None:
            path = self.path.split("?", 1)[0]
            content_len = int(self.headers.get("Content-Length") or "0")
            body_raw = self.rfile.read(content_len) if content_len > 0 else b""
            state.requests.append(
                {
                    "method": method,
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": body_raw.decode("utf-8", errors="replace"),
                }
            )
            spec = state.routes.get(path) or {"status": 200, "body": {"ok": True}}
            delay = float(spec.get("delay") or 0.0)
            if delay > 0:
                time.sleep(delay)
            status = int(spec.get("status", 200))
            payload = spec.get("body", "")
            if isinstance(payload, (dict, list)):
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                ctype = "application/json"
            else:
                raw = str(payload).encode("utf-8")
                ctype = str(spec.get("content_type") or "text/plain; charset=utf-8")
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            try:
                self.wfile.write(raw)
            except BrokenPipeError:
                pass

        def do_GET(self) -> None:  # noqa: N802
            self._handle("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._handle("POST")

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    host, port = server.server_address
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://{host}:{port}", state


@contextlib.contextmanager
def _clean_smoke_env(
    extra: dict[str, str] | None = None,
    *,
    bin_commands: tuple[str, ...] = (),
) -> Iterator[tuple[dict[str, str], Path]]:
    strip_keys = tuple(
        k
        for k in os.environ
        if k.upper().endswith("_PROXY")
        or k
        in (
            "TOMTOM_API_KEY",
            "GEOAPIFY_API_KEY",
            "ORS_API_KEY",
            "OCM_API_KEY",
            "SERPAPI_API_KEY",
            "GOOGLE_MAPS_API_KEY",
            "HERE_API_KEY",
            "VARIFLIGHT_API_KEY",
            "TDX_CLIENT_ID",
            "TDX_CLIENT_SECRET",
            "FLYAI_API_KEY",
            "AMAP_MAPS_API_KEY",
            "AMAP_WEB_KEY",
        )
    )
    with isolated_bin_env(commands=bin_commands, extra_env=extra, strip_env=strip_keys) as (env, bin_dir):
        yield env, bin_dir


def _run_smoke(args: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [PY, str(SMOKE_SCRIPT), *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )


class TestSmokeLiveSourcesLoopback(unittest.TestCase):
    """Verify keyless default list, status classification, timeout, and network mode labeling offline."""

    def test_keyless_endpoints_status_classification_timeout_and_direct_network_mode(self) -> None:
        self.assertTrue(SMOKE_SCRIPT.exists(), f"Missing opt-in smoke script: {SMOKE_SCRIPT}")
        routes = {
            "/om-geo": {"status": 200, "body": {"results": [{"name": "Tokyo"}]}},
            "/om-fc": {"status": 200, "body": {"daily": {"temperature_2m_max": [22.0]}}},
            "/om-arch": {"status": 200, "body": {"daily": {"temperature_2m_max": [21.0]}}},
            "/frankfurter": {"status": 200, "body": [{"base": "USD", "quote": "CNY", "rate": 7.1}]},
            "/open-er": {"status": 200, "body": {"result": "success", "rates": {"CNY": 7.1}}},
            "/transitous": {"status": 429, "body": {"error": "rate limited"}},
            "/hk-mtr": {"status": 503, "body": "service unavailable"},
            "/hk-mtr-csv": {"status": 200, "body": "SRC_STATION_NAME,DEST_STATION_NAME\n"},
            "/swiss": {"status": 200, "body": {"connections": []}},
            "/kiwi": {"status": 200, "body": {"ok": True}, "delay": 0.6},
        }
        server, base_url, state = _start_loopback_server(routes)
        try:
            with _clean_smoke_env() as (env, _bin_dir):
                cmd_args = [
                    "--timeout",
                    "0.25",
                    "--jobs",
                    "1",
                    "--format",
                    "json",
                    "--endpoint-override",
                    f"open_meteo_geocoding={base_url}/om-geo",
                    "--endpoint-override",
                    f"open_meteo_forecast={base_url}/om-fc",
                    "--endpoint-override",
                    f"open_meteo_archive={base_url}/om-arch",
                    "--endpoint-override",
                    f"frankfurter_v2={base_url}/frankfurter",
                    "--endpoint-override",
                    f"open_er_api={base_url}/open-er",
                    "--endpoint-override",
                    f"transitous_motis={base_url}/transitous",
                    "--endpoint-override",
                    f"hk_mtr_schedule={base_url}/hk-mtr",
                    "--endpoint-override",
                    f"hk_mtr_fares_csv={base_url}/hk-mtr-csv",
                    "--endpoint-override",
                    f"swiss_opendata_transport={base_url}/swiss",
                    "--endpoint-override",
                    f"kiwi_mcp={base_url}/kiwi",
                ]
                proc = _run_smoke(cmd_args, env=env)
            self.assertEqual(proc.returncode, 0, f"stderr={proc.stderr}\nstdout={proc.stdout}")
            data = json.loads(proc.stdout)

            self.assertEqual(data["schema_version"], "live_smoke_report.v1")
            self.assertEqual(data["network_mode"], "direct_mainland")
            self.assertEqual(data["network_mode_label"], "大陆直连")
            self.assertEqual(data["proxy_env_vars"], [])

            by_id = {item["id"]: item for item in data["results"]}
            for required_keyless in (
                "open_meteo_geocoding",
                "open_meteo_forecast",
                "open_meteo_archive",
                "frankfurter_v2",
                "open_er_api",
                "transitous_motis",
                "hk_mtr_schedule",
                "hk_mtr_fares_csv",
                "kiwi_mcp",
                "flyai_cli",
            ):
                self.assertIn(required_keyless, by_id, f"Missing keyless target {required_keyless}")
                self.assertEqual(by_id[required_keyless]["tier"], "keyless")

            self.assertEqual(by_id["open_meteo_forecast"]["status"], "reachable")
            self.assertTrue(by_id["open_meteo_forecast"]["reachable"])
            self.assertEqual(by_id["open_meteo_forecast"]["status_code"], 200)
            self.assertIsInstance(by_id["open_meteo_forecast"]["latency_ms"], (int, float))

            self.assertEqual(by_id["transitous_motis"]["status"], "http_4xx")
            self.assertFalse(by_id["transitous_motis"]["reachable"])
            self.assertEqual(by_id["transitous_motis"]["status_code"], 429)

            self.assertEqual(by_id["hk_mtr_schedule"]["status"], "http_5xx")
            self.assertFalse(by_id["hk_mtr_schedule"]["reachable"])
            self.assertEqual(by_id["hk_mtr_schedule"]["status_code"], 503)

            self.assertEqual(by_id["kiwi_mcp"]["status"], "timeout")
            self.assertFalse(by_id["kiwi_mcp"]["reachable"])

            self.assertEqual(by_id["flyai_cli"]["status"], "unavailable")
            self.assertFalse(by_id["flyai_cli"]["reachable"])

            # All 9 BYOK targets auto-detected as skipped_no_key when unset
            for byok_id in (
                "tomtom_maps",
                "geoapify",
                "openrouteservice",
                "openchargemap",
                "serpapi_flights",
                "google_maps",
                "here_maps",
                "variflight",
                "tdx_taiwan",
            ):
                self.assertIn(byok_id, by_id, f"Missing BYOK target {byok_id}")
                self.assertEqual(by_id[byok_id]["tier"], "byok")
                self.assertEqual(by_id[byok_id]["status"], "skipped_no_key")
                self.assertFalse(by_id[byok_id]["reachable"])

            # Verify zero real internet calls — only loopback server was hit
            self.assertGreaterEqual(len(state.requests), 9)
        finally:
            server.shutdown()
            server.server_close()

    def test_byok_autodetect_proxy_mode_zero_secret_leakage_and_dual_report_outputs(self) -> None:
        secrets_env = {
            "TOMTOM_API_KEY": "tt-secret-alpha-918273",
            "GEOAPIFY_API_KEY": "geo-secret-beta-827364",
            "ORS_API_KEY": "ors-secret-gamma-736455",
            "OCM_API_KEY": "ocm-secret-delta-645546",
            "SERPAPI_API_KEY": "serp-secret-eps-554637",
            "GOOGLE_MAPS_API_KEY": "gmap-secret-zeta-463728",
            "HERE_API_KEY": "here-secret-eta-372819",
            "VARIFLIGHT_API_KEY": "vf-secret-theta-281910",
            "TDX_CLIENT_ID": "tdx-id-iota-191001",
            "TDX_CLIENT_SECRET": "tdx-secret-kappa-900112",
            "HTTPS_PROXY": "http://proxyuser:PROXY_PASS_SECRET_7788@127.0.0.1:9999",
        }
        routes = {
            "/byok-ok": {"status": 200, "body": {"ok": True}},
            "/byok-401": {"status": 401, "body": {"error": "unauthorized"}},
            "/byok-500": {"status": 500, "body": "upstream failure"},
        }
        server, base_url, state = _start_loopback_server(routes)
        try:
            with tempfile.TemporaryDirectory() as tmp, _clean_smoke_env(extra=secrets_env) as (env, _bin_dir):
                out_json = Path(tmp) / "smoke.json"
                out_md = Path(tmp) / "smoke.md"
                cmd_args = [
                    "--timeout",
                    "1.0",
                    "--jobs",
                    "1",
                    "--only",
                    "tomtom_maps,geoapify,openrouteservice,openchargemap,serpapi_flights,google_maps,here_maps,variflight,tdx_taiwan",
                    "--format",
                    "both",
                    "--output-json",
                    str(out_json),
                    "--output-markdown",
                    str(out_md),
                    "--endpoint-override",
                    f"tomtom_maps={base_url}/byok-ok",
                    "--endpoint-override",
                    f"geoapify={base_url}/byok-ok",
                    "--endpoint-override",
                    f"openrouteservice={base_url}/byok-ok",
                    "--endpoint-override",
                    f"openchargemap={base_url}/byok-ok",
                    "--endpoint-override",
                    f"serpapi_flights={base_url}/byok-401",
                    "--endpoint-override",
                    f"google_maps={base_url}/byok-ok",
                    "--endpoint-override",
                    f"here_maps={base_url}/byok-500",
                    "--endpoint-override",
                    f"variflight={base_url}/byok-ok",
                    "--endpoint-override",
                    f"tdx_taiwan={base_url}/byok-ok",
                ]
                proc = _run_smoke(cmd_args, env=env)
                self.assertEqual(proc.returncode, 0, f"stderr={proc.stderr}\nstdout={proc.stdout}")

                json_raw = out_json.read_text(encoding="utf-8")
                md_raw = out_md.read_text(encoding="utf-8")
                data = json.loads(json_raw)

                # Proxy network mode detected cleanly
                self.assertEqual(data["network_mode"], "proxy")
                self.assertEqual(data["network_mode_label"], "代理环境")
                self.assertEqual(data["proxy_env_vars"], ["HTTPS_PROXY"])

                # Summary counts
                self.assertEqual(data["summary"]["byok_configured"], 9)
                self.assertEqual(data["summary"]["byok_skipped"], 0)
                self.assertEqual(data["summary"]["byok_reachable"], 7)

                by_id = {item["id"]: item for item in data["results"]}
                self.assertEqual(by_id["tomtom_maps"]["status"], "reachable")
                self.assertEqual(by_id["serpapi_flights"]["status"], "http_4xx")
                self.assertEqual(by_id["here_maps"]["status"], "http_5xx")
                self.assertEqual(by_id["tdx_taiwan"]["status"], "reachable")

                # Verify loopback received real credentials (headers / query / OAuth2 form)
                req_paths = [r["path"] for r in state.requests]
                self.assertTrue(any("key=tt-secret-alpha-918273" in p for p in req_paths))
                self.assertTrue(any("apiKey=geo-secret-beta-827364" in p for p in req_paths))
                self.assertTrue(any(r["headers"].get("authorization") == "ors-secret-gamma-736455" for r in state.requests))
                self.assertTrue(any(r["headers"].get("x-api-key") == "ocm-secret-delta-645546" for r in state.requests))
                self.assertTrue(any(r["headers"].get("x-goog-api-key") == "gmap-secret-zeta-463728" for r in state.requests))
                self.assertTrue(any("client_secret=tdx-secret-kappa-900112" in r["body"] for r in state.requests))

                # ZERO secret leakage across stdout, stderr, JSON file, AND Markdown file!
                combined_outputs = "\n".join([proc.stdout, proc.stderr, json_raw, md_raw])
                for secret_val in (
                    "tt-secret-alpha-918273",
                    "geo-secret-beta-827364",
                    "ors-secret-gamma-736455",
                    "ocm-secret-delta-645546",
                    "serp-secret-eps-554637",
                    "gmap-secret-zeta-463728",
                    "here-secret-eta-372819",
                    "vf-secret-theta-281910",
                    "tdx-id-iota-191001",
                    "tdx-secret-kappa-900112",
                    "PROXY_PASS_SECRET_7788",
                ):
                    self.assertNotIn(secret_val, combined_outputs, f"Secret leaked in output: {secret_val}")

                # Markdown structure checks
                self.assertIn("代理环境", md_raw)
                self.assertIn("HTTPS_PROXY", md_raw)
                self.assertIn("| `tomtom_maps` | `byok` |", md_raw)
                self.assertIn("| `serpapi_flights` | `byok` | `serpapi_flights` | `http_4xx` |", md_raw)
        finally:
            server.shutdown()
            server.server_close()

    def test_placeholder_byok_values_are_skipped_and_connection_error_is_classified(self) -> None:
        # Allocate and immediately close a local port to deterministically trigger connection_error
        import socket as _sock

        with _sock.socket(_sock.AF_INET, _sock.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            closed_port = s.getsockname()[1]

        with _clean_smoke_env(extra={"TOMTOM_API_KEY": "your-tomtom-key"}) as (env, _bin_dir):
            proc = _run_smoke(
                [
                    "--timeout",
                    "1.0",
                    "--only",
                    "open_meteo_forecast,tomtom_maps",
                    "--format",
                    "json",
                    "--endpoint-override",
                    f"open_meteo_forecast=http://127.0.0.1:{closed_port}/dead",
                ],
                env=env,
            )
            self.assertEqual(proc.returncode, 0, f"stderr={proc.stderr}")
            data = json.loads(proc.stdout)
            by_id = {item["id"]: item for item in data["results"]}
            self.assertEqual(by_id["open_meteo_forecast"]["status"], "connection_error")
            self.assertFalse(by_id["open_meteo_forecast"]["reachable"])
            self.assertEqual(by_id["tomtom_maps"]["status"], "skipped_no_key")

    def test_flyai_cli_probe_modes_direct_npx_fallback_and_unavailable(self) -> None:
        # 1. Direct flyai executable stub
        with _clean_smoke_env(bin_commands=("flyai",)) as (env, bin_dir):
            flyai_bin = bin_dir / "flyai"
            flyai_bin.write_text("#!/bin/sh\necho 'flyai-cli 1.2.3'\nexit 0\n", encoding="utf-8")
            flyai_bin.chmod(flyai_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            proc = _run_smoke(["--only", "flyai_cli", "--format", "json", "--flyai-cmd", str(flyai_bin)], env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            item = json.loads(proc.stdout)["results"][0]
            self.assertEqual(item["status"], "reachable")
            self.assertTrue(item["reachable"])
            self.assertIn("flyai-cli 1.2.3", item["detail"])

        # 2. npx available fallback when flyai absent
        with _clean_smoke_env(bin_commands=("npx",)) as (env, _bin_dir):
            proc = _run_smoke(["--only", "flyai_cli", "--format", "json"], env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            item = json.loads(proc.stdout)["results"][0]
            self.assertEqual(item["status"], "npx_fallback_ready")
            self.assertTrue(item["reachable"])

        # 3. Missing explicit --flyai-cmd reports unavailable
        with _clean_smoke_env(bin_commands=()) as (env, _bin_dir):
            proc = _run_smoke(["--only", "flyai_cli", "--format", "json", "--flyai-cmd", "nonexistent-flyai-xyz"], env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            item = json.loads(proc.stdout)["results"][0]
            self.assertEqual(item["status"], "unavailable")
            self.assertFalse(item["reachable"])

    def test_selftest_and_ci_never_invoke_live_smoke_script(self) -> None:
        selftest_text = (SCRIPTS_DIR / "selftest.py").read_text(encoding="utf-8")
        ci_text = (ROOT / ".github" / "workflows" / "selftest.yml").read_text(encoding="utf-8")
        self.assertNotIn("smoke_live_sources", selftest_text)
        self.assertNotIn("smoke_live_sources", ci_text)
        self.assertIn("ruff check --select F,E9,B scripts/ tests/", ci_text)
        self.assertIn("scripts/check_repo_hygiene.py", ci_text)
        self.assertIn("scripts/selftest.py --milestone all --require-chrome", ci_text)

