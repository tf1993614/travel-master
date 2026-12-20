"""Direct in-process unit and contract tests for scripts/pdf_backend.py."""

from __future__ import annotations

import os
import re
import stat
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

from tests.helpers import PY, ensure_chrome_or_skip, run_cli

MILESTONE = "all"


class TestTemplateTextParserAndHtmlToPages(unittest.TestCase):
    def test_flushes_block_containers_separates_inline_badges_and_splits_pages_1_to_1(self) -> None:
        from pdf_backend import TemplateTextParser, html_to_text_pages

        sample_html = """<!doctype html>
<html lang="zh-CN">
<head><title>Ignored Title</title><style>.hidden { color: red; }</style><script>var x = 1;</script></head>
<body>
  <section class="page page-shell" id="p1">
    <header><h1>测试行程</h1></header>
    <aside><div>行程周期</div><div>3天2晚</div></aside>
    <div class="b-card-top"><span class="st-pill">完整</span><span class="tag-mini">综合推荐</span><span class="tag-mini">最低总价</span></div>
    <table><tr><th>项目</th><th>金额</th></tr><tr><td>机票</td><td>¥1,200</td></tr></table>
    <ul><li>第一条备忘</li><li>第二条备忘</li></ul>
    <div>出发地<br>北京 → 三亚</div>
    <footer><span>页脚标题</span><span>第 1 / 2 页</span></footer>
  </section>
  <section class="page page-shell" id="p2">
    <h2>第二页</h2>
    <footer><span>页脚标题</span><span>第 2 / 2 页</span></footer>
  </section>
</body>
</html>"""

        parser = TemplateTextParser()
        parser.feed(sample_html)
        parser.close()
        self.assertEqual(len(parser.pages), 2)
        self.assertEqual(len(parser.section_breaks), 2)

        pages = html_to_text_pages(sample_html)
        self.assertEqual(len(pages), 2)

        p1_lines = pages[0]
        p1_joined = "\n".join(p1_lines)
        self.assertNotIn("color: red", p1_joined)
        self.assertNotIn("var x = 1", p1_joined)
        self.assertNotIn("Ignored Title", p1_joined)
        self.assertIn("测试行程", p1_lines)
        self.assertIn("行程周期", p1_lines)
        self.assertIn("3天2晚", p1_lines)
        self.assertIn("完整 综合推荐 最低总价", p1_lines)
        self.assertNotIn("完整综合推荐", p1_joined)
        self.assertIn("项目 | 金额", p1_lines)
        self.assertIn("机票 | ¥1,200", p1_lines)
        self.assertIn("- 第一条备忘", p1_lines)
        self.assertIn("- 第二条备忘", p1_lines)
        self.assertIn("出发地", p1_lines)
        self.assertIn("北京 → 三亚", p1_lines)
        self.assertIn("页脚标题 第 1 / 2 页", p1_lines)

        self.assertIn("第二页", pages[1])
        self.assertIn("页脚标题 第 2 / 2 页", pages[1])

    def test_plain_html_without_page_sections_chunks_at_58_lines_and_handles_empty(self) -> None:
        from pdf_backend import html_to_text_pages

        self.assertEqual(html_to_text_pages(""), [["Travel plan"]])
        self.assertEqual(html_to_text_pages("<html><head><style>a{}</style></head><body></body></html>"), [["Travel plan"]])

        many_paragraphs = "".join(f"<p>Line {i}</p>" for i in range(1, 65))
        pages = html_to_text_pages(f"<div>{many_paragraphs}</div>")
        self.assertEqual(len(pages), 2)
        self.assertEqual(len(pages[0]), 58)
        self.assertEqual(len(pages[1]), 6)

    def test_empty_page_section_preserves_1_to_1_placeholder_page(self) -> None:
        from pdf_backend import html_to_text_pages

        html_text = '<section class="page" id="p1"></section><section class="page" id="p2"><p>OK</p></section>'
        pages = html_to_text_pages(html_text)
        self.assertEqual(pages, [[""], ["OK"]])


class TestSimplePdfSanitizationAndBytes(unittest.TestCase):
    def test_sanitize_preserves_currency_spacing_strips_variation_selectors_and_guards_non_bmp(self) -> None:
        from pdf_backend import SIMPLE_PDF_SYMBOL_FALLBACKS, sanitize_simple_pdf_text

        keys = list(SIMPLE_PDF_SYMBOL_FALLBACKS.keys())
        for sym in ("€", "£", "₩", "฿", "₫", "₹"):
            self.assertLess(
                keys.index(f"{sym} "),
                keys.index(sym),
                f"{sym!r} with trailing space must precede bare {sym!r}",
            )

        raw = "✈️ ✈ ⚠️ ✓ ✗ ☑ ☐ ≥ ≤ ≈ ≠ ▪ • – ↔ ➔ ➜ ⇒ ★ ☆ ⚡ © ® ™ € 95 €180 £ 40 £85 ₩ 12,000 ₩45,000 ฿ 500 ₫ 1000 ₹ 200 \ufe0e\ufe0f 😀"
        cleaned = sanitize_simple_pdf_text(raw)

        self.assertIn("[航班] [航班] [!] [x] [!] [x] [ ] >= <= ~ != - - - <-> -> -> => * * [充] (c) (R) (TM)", cleaned)
        self.assertIn("EUR 95 EUR 180", cleaned)
        self.assertIn("GBP 40 GBP 85", cleaned)
        self.assertIn("KRW 12,000 KRW 45,000", cleaned)
        self.assertIn("THB 500 VND 1000 INR 200", cleaned)
        self.assertNotIn("EUR  95", cleaned)
        self.assertNotIn("GBP  40", cleaned)
        self.assertNotIn("KRW  12,000", cleaned)
        self.assertNotIn("\ufe0e", cleaned)
        self.assertNotIn("\ufe0f", cleaned)
        self.assertTrue(cleaned.endswith("?"))
        self.assertFalse(any(ord(ch) > 0xFFFF for ch in cleaned))

    def test_build_simple_pdf_bytes_and_write_simple_pdf_emit_valid_gb1_2_pdf(self) -> None:
        from pdf_backend import build_simple_pdf_bytes, count_pdf_pages, write_simple_pdf

        with self.assertRaises(ValueError):
            build_simple_pdf_bytes([])

        dense_page = [f"第 {i} 行 ✈ € 95 ✓" for i in range(1, 75)]
        pdf_bytes = build_simple_pdf_bytes([["第一页 © Open-Meteo"], dense_page])
        self.assertTrue(pdf_bytes.startswith(b"%PDF-1.4\n"))
        self.assertIn(b"/STSong-Light", pdf_bytes)
        self.assertIn(b"/UniGB-UCS2-H", pdf_bytes)
        self.assertEqual(count_pdf_pages(pdf_bytes), 2)

        hex_tokens = re.findall(rb"<([0-9A-F]+)>\s*Tj", pdf_bytes)
        decoded = "\n".join(bytes.fromhex(tok.decode("ascii")).decode("utf-16-be") for tok in hex_tokens)
        self.assertIn("第一页 (c) Open-Meteo", decoded)
        self.assertIn("[航班] EUR 95 [x]", decoded)
        self.assertNotIn("EUR  95", decoded)
        self.assertNotIn("✈", decoded)

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "nested" / "out.pdf"
            returned = write_simple_pdf([["Hello 世界"]], out_path)
            self.assertEqual(returned, out_path)
            self.assertEqual(count_pdf_pages(out_path.read_bytes()), 1)

    def test_count_pdf_pages_handles_direct_reversed_leaf_and_flatedecode_streams(self) -> None:
        from pdf_backend import count_pdf_pages

        with self.assertRaises(ValueError):
            count_pdf_pages(b"not a pdf")
        with self.assertRaises(ValueError):
            count_pdf_pages(b"%PDF-1.4\n<< /Type /Catalog >>\n%%EOF\n")

        self.assertEqual(count_pdf_pages(b"%PDF-1.4\n<< /Type /Pages /Count 7 >>\n%%EOF\n"), 7)
        self.assertEqual(count_pdf_pages(b"%PDF-1.4\n<< /Count 4 /Kids [] /Type /Pages >>\n%%EOF\n"), 4)
        self.assertEqual(
            count_pdf_pages(b"%PDF-1.4\n<< /Type /Page >>\n<< /Type /Page >>\n<< /Type /Page >>\n%%EOF\n"),
            3,
        )

        compressed_obj = zlib.compress(b"2 0 obj << /Type /Pages /Count 9 >> endobj")
        flate_pdf = b"%PDF-1.5\n1 0 obj\n<< /Filter /FlateDecode >>\nstream\n" + compressed_obj + b"\nendstream\nendobj\n%%EOF\n"
        self.assertEqual(count_pdf_pages(flate_pdf), 9)


class TestAdaptersAndAutoFallbackPolicy(unittest.TestCase):
    _SAMPLE_HTML = (
        '<!doctype html><html><body>'
        '<section class="page page-shell" id="p1"><h1>第一页</h1></section>'
        '<section class="page page-shell" id="p2"><h2>第二页 ✈ € 95</h2></section>'
        '</body></html>'
    )

    def test_simple_pdf_adapter_satisfies_port_and_preserves_1_to_1_pages(self) -> None:
        from pdf_backend import PdfEnginePort, SimplePdfAdapter, count_pdf_pages

        adapter = SimplePdfAdapter()
        self.assertIsInstance(adapter, PdfEnginePort)
        self.assertEqual(adapter.name, "simple")

        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "sub" / "simple.pdf"
            returned = adapter.render(self._SAMPLE_HTML, out_pdf)
            self.assertEqual(returned, out_pdf)
            raw = out_pdf.read_bytes()
            self.assertTrue(raw.startswith(b"%PDF"))
            self.assertEqual(count_pdf_pages(raw), 2)

    def test_auto_adapter_uses_primary_without_invoking_fallback_when_primary_succeeds(self) -> None:
        from pdf_backend import AutoPdfAdapter, PdfEnginePort, count_pdf_pages
        from tests.helpers import FakePdfAdapter

        primary = FakePdfAdapter(name="fake-chrome")
        fallback = FakePdfAdapter(name="fake-simple")
        auto = AutoPdfAdapter(primary=primary, fallback=fallback)
        self.assertIsInstance(auto, PdfEnginePort)
        self.assertIsInstance(primary, PdfEnginePort)
        self.assertEqual(auto.name, "auto")

        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "auto_ok.pdf"
            html_path = Path(tmp) / "auto_ok.html"
            returned = auto.render(self._SAMPLE_HTML, out_pdf, html_path=html_path)
            self.assertEqual(returned, out_pdf)
            self.assertEqual(len(primary.calls), 1)
            self.assertEqual(primary.calls[0].html_path, html_path)
            self.assertEqual(len(fallback.calls), 0)
            self.assertEqual(count_pdf_pages(out_pdf.read_bytes()), 2)

    def test_auto_adapter_falls_back_exclusively_on_pdf_engine_unavailable_error(self) -> None:
        from pdf_backend import AutoPdfAdapter, PdfEngineUnavailableError, count_pdf_pages
        from tests.helpers import FakePdfAdapter

        primary = FakePdfAdapter(
            name="missing-chrome",
            error=PdfEngineUnavailableError("Chrome/Chromium is unavailable"),
        )
        fallback = FakePdfAdapter(name="fake-simple", page_count=2)
        auto = AutoPdfAdapter(primary=primary, fallback=fallback)

        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "auto_fallback.pdf"
            html_path = Path(tmp) / "preview.html"
            returned = auto.render(self._SAMPLE_HTML, out_pdf, html_path=html_path)
            self.assertEqual(returned, out_pdf)
            self.assertEqual(len(primary.calls), 1)
            self.assertEqual(len(fallback.calls), 1)
            self.assertEqual(fallback.calls[0].html_text, self._SAMPLE_HTML)
            self.assertEqual(fallback.calls[0].html_path, html_path)
            self.assertEqual(count_pdf_pages(out_pdf.read_bytes()), 2)

    def test_auto_adapter_refuses_silent_fallback_loudly_on_chrome_render_error(self) -> None:
        from pdf_backend import AutoPdfAdapter, ChromeRenderError
        from tests.helpers import FakePdfAdapter

        primary = FakePdfAdapter(
            name="broken-chrome",
            error=ChromeRenderError("Chrome/Chromium exited with code 139"),
        )
        fallback = FakePdfAdapter(name="fake-simple")
        auto = AutoPdfAdapter(primary=primary, fallback=fallback)

        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "should_not_exist.pdf"
            with self.assertRaises(ChromeRenderError) as ctx:
                auto.render(self._SAMPLE_HTML, out_pdf)
            msg = str(ctx.exception)
            self.assertIn("refusing to use", msg)
            self.assertIn("code 139", msg)
            self.assertEqual(len(primary.calls), 1)
            self.assertEqual(len(fallback.calls), 0)
            self.assertFalse(out_pdf.exists())

    def test_auto_adapter_does_not_swallow_unexpected_primary_errors(self) -> None:
        from pdf_backend import AutoPdfAdapter
        from tests.helpers import FakePdfAdapter

        primary = FakePdfAdapter(name="perm-err", error=PermissionError("disk read-only"))
        fallback = FakePdfAdapter(name="fake-simple")
        auto = AutoPdfAdapter(primary=primary, fallback=fallback)

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(PermissionError):
                auto.render(self._SAMPLE_HTML, Path(tmp) / "out.pdf")
        self.assertEqual(len(fallback.calls), 0)

    def test_resolve_pdf_engine_handles_names_adapters_and_invalid_inputs(self) -> None:
        from pdf_backend import (
            AutoPdfAdapter,
            ChromePdfAdapter,
            SimplePdfAdapter,
            resolve_pdf_engine,
        )
        from tests.helpers import FakePdfAdapter

        self.assertIsInstance(resolve_pdf_engine("auto"), AutoPdfAdapter)
        self.assertIsInstance(resolve_pdf_engine(" Auto "), AutoPdfAdapter)
        self.assertIsInstance(resolve_pdf_engine("chrome"), ChromePdfAdapter)
        self.assertIsInstance(resolve_pdf_engine("simple"), SimplePdfAdapter)

        fake = FakePdfAdapter()
        self.assertIs(resolve_pdf_engine(fake), fake)

        with self.assertRaises(ValueError):
            resolve_pdf_engine("weasyprint")
        with self.assertRaises(TypeError):
            resolve_pdf_engine(object())  # type: ignore[arg-type]


def _make_executable_stub(directory: Path, name: str, body: str) -> str:
    script = directory / name
    script.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return str(script)


class TestChromeBackendAndHelpersContract(unittest.TestCase):
    _SAMPLE_HTML = (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        "<style>@page { size: A4; margin: 0; } html, body { margin: 0; padding: 0; }"
        " .page { box-sizing: border-box; width: 210mm; height: 297mm; overflow: hidden; break-after: page; }"
        " .page:last-child { break-after: auto; }</style></head><body>"
        '<section class="page page-shell" id="p1"><h1>第一页</h1></section>'
        '<section class="page page-shell" id="p2"><h2>第二页</h2></section>'
        "</body></html>"
    )

    def test_command_output_formats_empty_combined_and_truncated_streams(self) -> None:
        from pdf_backend import command_output

        empty = subprocess.CompletedProcess(args=["chrome"], returncode=1, stdout=b"", stderr=b"   ")
        self.assertEqual(command_output(empty), "no stdout/stderr")

        combined = subprocess.CompletedProcess(args=["chrome"], returncode=1, stdout=b"out-line\n", stderr=b"err-line\n")
        self.assertEqual(command_output(combined), "out-line\nerr-line")

        long_proc = subprocess.CompletedProcess(args=["chrome"], returncode=1, stdout=b"A" * 50, stderr=b"TAIL")
        self.assertEqual(command_output(long_proc, limit=10), "AAAAA\nTAIL")

    def test_find_chrome_prefers_google_chrome_then_chromium_then_chromium_browser(self) -> None:
        from pdf_backend import find_chrome

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            with mock.patch.dict(os.environ, {"PATH": str(tmpdir)}):
                self.assertIsNone(find_chrome())

                cb = _make_executable_stub(tmpdir, "chromium-browser", "exit 0")
                self.assertEqual(find_chrome(), cb)

                ch = _make_executable_stub(tmpdir, "chromium", "exit 0")
                self.assertEqual(find_chrome(), ch)

                gc = _make_executable_stub(tmpdir, "google-chrome", "exit 0")
                self.assertEqual(find_chrome(), gc)

    def test_chrome_missing_raises_unavailable_and_auto_falls_back_to_simple(self) -> None:
        from pdf_backend import (
            AutoPdfAdapter,
            ChromePdfAdapter,
            PdfEngineUnavailableError,
            count_pdf_pages,
            render_with_chrome,
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            html_path = tmpdir / "doc.html"
            html_path.write_text(self._SAMPLE_HTML, encoding="utf-8")
            out_pdf = tmpdir / "out.pdf"

            self.assertFalse(render_with_chrome(html_path, out_pdf, chrome_finder=lambda: None))

            chrome = ChromePdfAdapter(chrome_finder=lambda: None)
            with self.assertRaises(PdfEngineUnavailableError):
                chrome.render(self._SAMPLE_HTML, out_pdf)

            auto = AutoPdfAdapter(primary=chrome)
            returned = auto.render(self._SAMPLE_HTML, out_pdf)
            self.assertEqual(returned, out_pdf)
            self.assertEqual(count_pdf_pages(out_pdf.read_bytes()), 2)

    def test_chrome_failure_modes_raise_chrome_render_error_and_auto_refuses_fallback(self) -> None:
        from pdf_backend import (
            AutoPdfAdapter,
            ChromePdfAdapter,
            ChromeRenderError,
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)

            # 1. Non-zero exit code -> ChromeRenderError + Auto refuses fallback
            fail_stub = _make_executable_stub(
                tmpdir,
                "chrome_fail",
                'echo "fatal crash stderr" >&2\nexit 42',
            )
            chrome_fail = ChromePdfAdapter(chrome_finder=lambda: fail_stub)
            out_fail = tmpdir / "fail.pdf"
            with self.assertRaises(ChromeRenderError) as exc_fail:
                AutoPdfAdapter(primary=chrome_fail).render(self._SAMPLE_HTML, out_fail)
            self.assertIn("refusing to use", str(exc_fail.exception))
            self.assertIn("42", str(exc_fail.exception))
            self.assertIn("fatal crash stderr", str(exc_fail.exception))
            self.assertFalse(out_fail.exists())

            # 2. Exits 0 without creating PDF -> ChromeRenderError
            noop_stub = _make_executable_stub(tmpdir, "chrome_noop", "exit 0")
            stale_pdf = tmpdir / "stale.pdf"
            stale_pdf.write_bytes(b"%PDF-1.4\n<< /Type /Pages /Count 1 >>\n%%EOF\n")
            with self.assertRaises(ChromeRenderError):
                ChromePdfAdapter(chrome_finder=lambda: noop_stub).render(self._SAMPLE_HTML, stale_pdf)
            self.assertFalse(stale_pdf.exists())

            # 3. Exits 0 writing corrupt non-PDF bytes -> ChromeRenderError
            corrupt_stub = _make_executable_stub(
                tmpdir,
                "chrome_corrupt",
                'for arg in "$@"; do\n'
                '  case "$arg" in --print-to-pdf=*) out="${arg#--print-to-pdf=}" ;; esac\n'
                'done\n'
                'printf "NOT_A_PDF" > "$out"\n',
            )
            with self.assertRaises(ChromeRenderError):
                ChromePdfAdapter(chrome_finder=lambda: corrupt_stub).render(
                    self._SAMPLE_HTML, tmpdir / "corrupt.pdf"
                )

            # 4. Exits 0 writing valid header but 0-page PDF -> ChromeRenderError
            zero_page_stub = _make_executable_stub(
                tmpdir,
                "chrome_zero",
                'for arg in "$@"; do\n'
                '  case "$arg" in --print-to-pdf=*) out="${arg#--print-to-pdf=}" ;; esac\n'
                'done\n'
                'printf "%%PDF-1.4\\n<< /Type /Pages /Count 0 >>\\n%%%%EOF\\n" > "$out"\n',
            )
            with self.assertRaises(ChromeRenderError):
                ChromePdfAdapter(chrome_finder=lambda: zero_page_stub).render(
                    self._SAMPLE_HTML, tmpdir / "zero.pdf"
                )

            # 5. Timeout -> ChromeRenderError
            slow_stub = _make_executable_stub(tmpdir, "chrome_slow", "sleep 2")
            with self.assertRaises(ChromeRenderError) as exc_to:
                ChromePdfAdapter(chrome_finder=lambda: slow_stub, timeout=0.15).render(
                    self._SAMPLE_HTML, tmpdir / "timeout.pdf"
                )
            self.assertIn("timed out", str(exc_to.exception))

            # 6. OSError launching binary -> ChromeRenderError
            with self.assertRaises(ChromeRenderError):
                ChromePdfAdapter(chrome_finder=lambda: str(tmpdir / "does_not_exist_bin")).render(
                    self._SAMPLE_HTML, tmpdir / "oserr.pdf"
                )

    def test_chrome_adapter_success_supports_temp_html_and_explicit_html_path(self) -> None:
        from pdf_backend import ChromePdfAdapter, build_simple_pdf_bytes, count_pdf_pages

        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            valid_pdf = tmpdir / "template.pdf"
            valid_pdf.write_bytes(build_simple_pdf_bytes([["Page 1"], ["Page 2"]]))
            args_log = tmpdir / "args.log"

            ok_stub = _make_executable_stub(
                tmpdir,
                "chrome_ok",
                f'printf "%s\\n" "$@" > "{args_log}"\n'
                'for arg in "$@"; do\n'
                '  case "$arg" in --print-to-pdf=*) out="${arg#--print-to-pdf=}" ;; esac\n'
                'done\n'
                f'cp "{valid_pdf}" "$out"\n',
            )

            finder_calls = 0

            def counting_finder() -> str:
                nonlocal finder_calls
                finder_calls += 1
                return ok_stub

            adapter = ChromePdfAdapter(chrome_finder=counting_finder)

            # Case A: html_path=None writes temporary HTML file and passes file:// URI
            out_a = tmpdir / "nested" / "a.pdf"
            returned_a = adapter.render(self._SAMPLE_HTML, out_a)
            self.assertEqual(returned_a, out_a)
            self.assertEqual(finder_calls, 1)
            self.assertEqual(count_pdf_pages(out_a.read_bytes()), 2)
            recorded_a = args_log.read_text(encoding="utf-8").splitlines()
            self.assertIn("--headless", recorded_a)
            self.assertIn("--no-sandbox", recorded_a)
            self.assertTrue(any(arg.startswith("--print-to-pdf=") for arg in recorded_a))
            self.assertTrue(recorded_a[-1].startswith("file://"))

            # Case B: explicit html_path passes exact file:// URI of html_path
            explicit_html = tmpdir / "preview.html"
            explicit_html.write_text(self._SAMPLE_HTML, encoding="utf-8")
            out_b = tmpdir / "b.pdf"
            returned_b = adapter.render(self._SAMPLE_HTML, out_b, html_path=explicit_html)
            self.assertEqual(returned_b, out_b)
            self.assertEqual(finder_calls, 2)
            recorded_b = args_log.read_text(encoding="utf-8").splitlines()
            self.assertEqual(recorded_b[-1], explicit_html.resolve().as_uri())

            # Case C: render_with_chrome helper returns True on valid output
            from pdf_backend import render_with_chrome

            out_c = tmpdir / "c.pdf"
            self.assertTrue(render_with_chrome(explicit_html, out_c, chrome_finder=counting_finder))
            self.assertEqual(finder_calls, 3)
            self.assertEqual(count_pdf_pages(out_c.read_bytes()), 2)

    def test_helpers_imports_lightweight_pdf_backend_without_loading_render_pdf(self) -> None:
        import pdf_backend
        import selftest
        from tests import helpers

        self.assertIs(helpers.count_pdf_pages, pdf_backend.count_pdf_pages)
        self.assertIs(helpers.find_chrome, pdf_backend.find_chrome)
        self.assertIs(selftest.find_chrome, pdf_backend.find_chrome)

        probe = run_cli(
            [
                PY,
                "-c",
                (
                    "import sys, tests.helpers; "
                    "assert 'pdf_backend' in sys.modules; "
                    "assert 'render_pdf' not in sys.modules"
                ),
            ]
        )
        self.assertEqual(probe.returncode, 0)

        # FakePdfAdapter supports write_output=False and custom pdf_bytes
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            silent_fake = helpers.FakePdfAdapter(write_output=False)
            silent_out = tmpdir / "no_disk.pdf"
            silent_fake.render(self._SAMPLE_HTML, silent_out)
            self.assertEqual(len(silent_fake.calls), 1)
            self.assertFalse(silent_out.exists())

            custom_fake = helpers.FakePdfAdapter(pdf_bytes=b"%PDF-1.4\n<< /Type /Pages /Count 5 >>\n%%EOF\n")
            custom_out = tmpdir / "custom.pdf"
            custom_fake.render(self._SAMPLE_HTML, custom_out)
            self.assertEqual(helpers.count_pdf_pages(custom_out.read_bytes()), 5)

    def test_real_chrome_adapter_and_auto_adapter_match_simple_adapter_1_to_1(self) -> None:
        from pdf_backend import (
            AutoPdfAdapter,
            ChromePdfAdapter,
            SimplePdfAdapter,
            count_pdf_pages,
        )

        ensure_chrome_or_skip(self)
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            simple_out = SimplePdfAdapter().render(self._SAMPLE_HTML, tmpdir / "simple.pdf")
            chrome_out = ChromePdfAdapter().render(self._SAMPLE_HTML, tmpdir / "chrome.pdf")
            auto_out = AutoPdfAdapter().render(self._SAMPLE_HTML, tmpdir / "auto.pdf")

            self.assertEqual(count_pdf_pages(simple_out.read_bytes()), 2)
            self.assertEqual(count_pdf_pages(chrome_out.read_bytes()), 2)
            self.assertEqual(count_pdf_pages(auto_out.read_bytes()), 2)


if __name__ == "__main__":
    unittest.main()
