#!/usr/bin/env python3
"""Standalone stdlib-only dual-adapter PDF backend for travel-master."""

from __future__ import annotations

import re
import shlex
import shutil
import subprocess
import tempfile
import textwrap
import zlib
from collections.abc import Callable, Sequence
from html.parser import HTMLParser
from pathlib import Path
from typing import Protocol, runtime_checkable


DEFAULT_CHROME_TIMEOUT_SECONDS: float = 60.0
PDF_ENGINE_NAMES: tuple[str, ...] = ("auto", "chrome", "simple")

__all__ = [
    "AutoPdfAdapter",
    "ChromePdfAdapter",
    "ChromeRenderError",
    "DEFAULT_CHROME_TIMEOUT_SECONDS",
    "PDF_ENGINE_NAMES",
    "PdfEnginePort",
    "PdfEngineUnavailableError",
    "SIMPLE_PDF_SYMBOL_FALLBACKS",
    "SimplePdfAdapter",
    "TemplateTextParser",
    "build_simple_pdf_bytes",
    "command_output",
    "count_pdf_pages",
    "find_chrome",
    "html_to_text_pages",
    "pdf_hex",
    "render_with_chrome",
    "resolve_pdf_engine",
    "sanitize_simple_pdf_text",
    "write_simple_pdf",
]


class PdfEngineUnavailableError(RuntimeError):
    """Raised when a requested PDF engine binary (e.g. Chrome/Chromium) is not installed."""


class ChromeRenderError(RuntimeError):
    """Raised when an installed Chrome/Chromium renderer fails, times out, or writes invalid output."""


@runtime_checkable
class PdfEnginePort(Protocol):
    """Boundary port for rendering pre-paginated HTML into a PDF file."""

    name: str

    def render(
        self,
        html_text: str,
        output: Path,
        *,
        html_path: Path | None = None,
    ) -> Path: ...


def find_chrome() -> str | None:
    """Locate a host Chrome or Chromium executable on PATH, if installed."""
    return (
        shutil.which("google-chrome")
        or shutil.which("chromium")
        or shutil.which("chromium-browser")
    )


# Safe symbol fallbacks for Adobe-GB1-2 (/STSong-Light /UniGB-UCS2-H) in `simple` PDF mode.
# Insertion order matters: e.g. `"€ "` MUST precede `"€"` to avoid double spaces.
SIMPLE_PDF_SYMBOL_FALLBACKS: dict[str, str] = {
    "✈️": "[航班]",
    "✈": "[航班]",
    "⚠️": "[!]",
    "⚠": "[!]",
    "✓": "[x]",
    "✔": "[x]",
    "✗": "[!]",
    "✘": "[!]",
    "☑": "[x]",
    "☐": "[ ]",
    "≥": ">=",
    "≤": "<=",
    "≈": "~",
    "≠": "!=",
    "▪": "-",
    "•": "-",
    "–": "-",
    "↔": "<->",
    "➔": "->",
    "➜": "->",
    "⇒": "=>",
    "★": "*",
    "☆": "*",
    "⚡": "[充]",
    "©": "(c)",
    "®": "(R)",
    "™": "(TM)",
    "€ ": "EUR ",
    "€": "EUR ",
    "£ ": "GBP ",
    "£": "GBP ",
    "₩ ": "KRW ",
    "₩": "KRW ",
    "฿ ": "THB ",
    "฿": "THB ",
    "₫ ": "VND ",
    "₫": "VND ",
    "₹ ": "INR ",
    "₹": "INR ",
    "\ufe0e": "",
    "\ufe0f": "",
}


class TemplateTextParser(HTMLParser):
    """HTML-to-lines parser preserving 1:1 `<section class='page'>` boundaries without text gluing."""

    BLOCK_TAGS = frozenset(
        {
            "h1",
            "h2",
            "h3",
            "h4",
            "p",
            "tr",
            "li",
            "table",
            "ul",
            "ol",
            "div",
            "aside",
            "header",
            "footer",
            "article",
            "nav",
            "section",
            "br",
        }
    )
    INLINE_SEP_TAGS = frozenset({"span", "b", "strong", "em", "i", "label", "a", "code", "small"})
    SKIP_TAGS = frozenset({"head", "style", "script"})

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []
        self.current: list[str] = []
        self.section_breaks: list[int] = []
        self.pages: list[list[str]] = []
        self._in_page_section = False
        self._skip_depth = 0

    def _append_space_if_needed(self) -> None:
        if self.current and not self.current[-1].endswith((" ", "\t")):
            self.current.append(" ")

    def flush(self) -> None:
        text = " ".join("".join(self.current).split())
        if text:
            self.lines.append(text)
            if self._in_page_section and self.pages:
                self.pages[-1].append(text)
        self.current = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in self.SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return

        if tag == "section":
            attrs_dict = {key: value or "" for key, value in attrs}
            classes = attrs_dict.get("class", "").split()
            if "page" in classes:
                self.flush()
                self.section_breaks.append(len(self.lines))
                self.pages.append([])
                self._in_page_section = True
                return

        if tag in self.BLOCK_TAGS:
            self.flush()
        if tag == "li":
            self.current.append("- ")
        elif tag in ("td", "th"):
            if self.current:
                self.current.append(" | ")
        elif tag in self.INLINE_SEP_TAGS:
            self._append_space_if_needed()

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self.SKIP_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return

        if tag in self.BLOCK_TAGS:
            self.flush()
        elif tag in self.INLINE_SEP_TAGS:
            self._append_space_if_needed()

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if data.strip():
            self.current.append(data)

    def close(self) -> None:
        super().close()
        self.flush()


def sanitize_simple_pdf_text(text: str) -> str:
    """Normalize Unicode symbols outside Adobe-GB1-2 to safe ASCII/Chinese fallbacks."""
    cleaned = text
    for symbol, replacement in SIMPLE_PDF_SYMBOL_FALLBACKS.items():
        if symbol in cleaned:
            cleaned = cleaned.replace(symbol, replacement)
    if any(ord(ch) > 0xFFFF for ch in cleaned):
        cleaned = "".join("?" if ord(ch) > 0xFFFF else ch for ch in cleaned)
    return cleaned


def html_to_text_pages(html_text: str) -> list[list[str]]:
    """Convert pre-paginated HTML into 1:1 text pages (one page per `<section class='page'>`)."""
    parser = TemplateTextParser()
    parser.feed(html_text)
    parser.close()

    if parser.pages:
        pages: list[list[str]] = []
        for raw_section_lines in parser.pages:
            wrapped: list[str] = []
            for line in raw_section_lines:
                wrapped.extend(textwrap.wrap(sanitize_simple_pdf_text(line), width=86) or [""])
            pages.append(wrapped or [""])
        return pages

    fallback_lines: list[str] = []
    for line in parser.lines:
        fallback_lines.extend(textwrap.wrap(sanitize_simple_pdf_text(line), width=86) or [""])
    if not fallback_lines:
        return [["Travel plan"]]
    return [fallback_lines[i : i + 58] for i in range(0, len(fallback_lines), 58)]


def pdf_hex(text: str) -> str:
    return sanitize_simple_pdf_text(text).encode("utf-16-be", errors="replace").hex().upper()


def build_simple_pdf_bytes(pages: Sequence[Sequence[str]]) -> bytes:
    """Build valid PDF-1.4 bytes with 1 PDF page per entry in `pages` and Adobe-GB1-2 safe symbols."""
    if not pages:
        raise ValueError("pages must contain at least one page")

    objects: list[bytes] = []
    page_object_ids: list[int] = []
    font_id = 3
    next_id = 5

    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"")  # filled after page objects are assembled
    objects.append(
        b"<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light "
        b"/Encoding /UniGB-UCS2-H /DescendantFonts [4 0 R] >>"
    )
    objects.append(
        b"<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light "
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 2 >> >>"
    )

    for raw_lines in pages:
        lines = [sanitize_simple_pdf_text(line) for line in raw_lines]
        line_count = max(1, len(lines))
        if line_count <= 58:
            font_pt = 9.5
            leading = 13.0
            start_y = 795
        else:
            leading = max(6.0, 780.0 / line_count)
            font_pt = max(5.2, min(9.5, leading * 0.78))
            start_y = 808

        content_lines = ["BT", f"/F1 {font_pt:.2f} Tf", f"42 {start_y} Td", f"{leading:.2f} TL"]
        for line in lines:
            content_lines.append(f"<{pdf_hex(line)}> Tj")
            content_lines.append("T*")
        content_lines.append("ET")
        stream = "\n".join(content_lines).encode("ascii")
        content_id = next_id
        next_id += 1
        page_id = next_id
        next_id += 1
        objects.append(
            b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream"
        )
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>"
            ).encode("ascii")
        )
        page_object_ids.append(page_id)

    kids = " ".join(f"{page_id} 0 R" for page_id in page_object_ids)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_object_ids)} >>".encode("ascii")

    data = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj_id, obj in enumerate(objects, start=1):
        offsets.append(len(data))
        data.extend(f"{obj_id} 0 obj\n".encode("ascii"))
        data.extend(obj)
        data.extend(b"\nendobj\n")
    xref_offset = len(data)
    data.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    data.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        data.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    data.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(data)


def write_simple_pdf(pages: Sequence[Sequence[str]], output: Path) -> Path:
    """Write a valid PDF-1.4 document with 1 PDF page per entry in `pages` and GB1-2 safe symbols."""
    out_path = Path(output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(build_simple_pdf_bytes(pages))
    return out_path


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

    decompressed_chunks: list[bytes] = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf_bytes, re.S):
        raw = match.group(1)
        try:
            decompressed_chunks.append(zlib.decompress(raw))
        except zlib.error:
            continue
    if decompressed_chunks:
        from_streams = _extract_pages_count(b"\n".join(decompressed_chunks))
        if from_streams is not None:
            return from_streams

    raise ValueError("could not determine PDF page count")


def command_output(completed: subprocess.CompletedProcess[bytes], limit: int = 2000) -> str:
    """Format stdout/stderr from a completed subprocess, keeping the tail up to `limit` chars."""
    stdout = completed.stdout.decode("utf-8", errors="replace").strip()
    stderr = completed.stderr.decode("utf-8", errors="replace").strip()
    combined = "\n".join(part for part in (stdout, stderr) if part)
    if not combined:
        return "no stdout/stderr"
    if len(combined) > limit:
        return combined[-limit:]
    return combined


def _run_chrome_print_to_pdf(
    browser: str,
    html_path: Path,
    output: Path,
    *,
    timeout: float = DEFAULT_CHROME_TIMEOUT_SECONDS,
) -> Path:
    resolved_output = Path(output).resolve()
    resolved_output.parent.mkdir(parents=True, exist_ok=True)
    if resolved_output.exists():
        resolved_output.unlink()
    command = [
        browser,
        "--headless",
        "--disable-gpu",
        "--no-sandbox",
        "--disable-dev-shm-usage",
        f"--print-to-pdf={resolved_output}",
        Path(html_path).resolve().as_uri(),
    ]
    try:
        completed = subprocess.run(
            command,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise ChromeRenderError(f"Chrome/Chromium PDF rendering timed out after {timeout:g}s") from exc
    except OSError as exc:
        raise ChromeRenderError(f"Chrome/Chromium PDF rendering could not start: {exc}") from exc
    if completed.returncode != 0:
        command_text = " ".join(shlex.quote(part) for part in command)
        raise ChromeRenderError(
            f"Chrome/Chromium exited with code {completed.returncode}. "
            f"Command: {command_text}. Output: {command_output(completed)}"
        )
    if not resolved_output.exists():
        raise ChromeRenderError("Chrome/Chromium finished but did not create a valid PDF")
    pdf_bytes = resolved_output.read_bytes()
    if not pdf_bytes.startswith(b"%PDF"):
        raise ChromeRenderError("Chrome/Chromium finished but did not create a valid PDF")
    try:
        page_count = count_pdf_pages(pdf_bytes)
    except ValueError as exc:
        raise ChromeRenderError(f"Chrome/Chromium produced an unreadable PDF: {exc}") from exc
    if page_count < 1:
        raise ChromeRenderError("Chrome/Chromium produced an empty 0-page PDF")
    return Path(output)


def render_with_chrome(
    html_path: Path,
    output: Path,
    *,
    chrome_finder: Callable[[], str | None] = find_chrome,
    timeout: float = DEFAULT_CHROME_TIMEOUT_SECONDS,
) -> bool:
    """Render an HTML file to PDF with headless Chrome/Chromium.

    Returns `False` if Chrome/Chromium is not installed, `True` on valid PDF output,
    or raises `ChromeRenderError` when an installed browser fails, times out, or writes
    invalid/0-page output.
    """
    browser = chrome_finder()
    if not browser:
        return False
    _run_chrome_print_to_pdf(browser, html_path, output, timeout=timeout)
    return True


class ChromePdfAdapter:
    """PDF engine adapter backed by headless Chrome/Chromium print-to-PDF."""

    name: str = "chrome"

    def __init__(
        self,
        *,
        chrome_finder: Callable[[], str | None] = find_chrome,
        timeout: float = DEFAULT_CHROME_TIMEOUT_SECONDS,
    ) -> None:
        self.chrome_finder = chrome_finder
        self.timeout = timeout

    def render(
        self,
        html_text: str,
        output: Path,
        *,
        html_path: Path | None = None,
    ) -> Path:
        browser = self.chrome_finder()
        if not browser:
            raise PdfEngineUnavailableError("Chrome/Chromium is unavailable")
        out_path = Path(output)
        if html_path is not None and Path(html_path).is_file():
            return _run_chrome_print_to_pdf(browser, Path(html_path), out_path, timeout=self.timeout)
        with tempfile.TemporaryDirectory() as tmp:
            temp_html = Path(tmp) / "document.html"
            temp_html.write_text(html_text, encoding="utf-8")
            return _run_chrome_print_to_pdf(browser, temp_html, out_path, timeout=self.timeout)


class SimplePdfAdapter:
    """Pure-Python fallback PDF adapter with 1:1 `<section class='page'>` parity."""

    name: str = "simple"

    def render(
        self,
        html_text: str,
        output: Path,
        *,
        html_path: Path | None = None,
    ) -> Path:
        del html_path
        pages = html_to_text_pages(html_text)
        out_path = write_simple_pdf(pages, output)
        actual_pages = count_pdf_pages(out_path.read_bytes())
        if actual_pages != len(pages):
            raise RuntimeError(
                f"simple PDF page-count mismatch: expected {len(pages)}, got {actual_pages}"
            )
        return out_path


class AutoPdfAdapter:
    """Composite PDF adapter enforcing ADR-0006 fail-loud semantics.

    Falls back to `fallback` (default: `SimplePdfAdapter`) EXCLUSIVELY when
    `primary` raises `PdfEngineUnavailableError` (Chrome/Chromium absent).
    Loudly re-raises `ChromeRenderError` without invoking fallback whenever an
    installed Chrome/Chromium fails, times out, or writes invalid output.
    """

    name: str = "auto"

    def __init__(
        self,
        primary: PdfEnginePort | None = None,
        fallback: PdfEnginePort | None = None,
    ) -> None:
        self.primary: PdfEnginePort = primary if primary is not None else ChromePdfAdapter()
        self.fallback: PdfEnginePort = fallback if fallback is not None else SimplePdfAdapter()

    def render(
        self,
        html_text: str,
        output: Path,
        *,
        html_path: Path | None = None,
    ) -> Path:
        try:
            return self.primary.render(html_text, output, html_path=html_path)
        except PdfEngineUnavailableError:
            return self.fallback.render(html_text, output, html_path=html_path)
        except ChromeRenderError as exc:
            if "refusing to use" in str(exc):
                raise
            raise ChromeRenderError(
                "Chrome/Chromium is installed but PDF rendering failed; refusing to use "
                "the text-only fallback for final layout. Use --pdf-engine simple only "
                f"when a degraded PDF is acceptable. {exc}"
            ) from exc


def resolve_pdf_engine(engine: str | PdfEnginePort) -> PdfEnginePort:
    """Resolve an engine name (`auto`, `chrome`, `simple`) or return a `PdfEnginePort` instance."""
    if isinstance(engine, str):
        normalized = engine.strip().lower()
        if normalized == "auto":
            return AutoPdfAdapter()
        if normalized == "chrome":
            return ChromePdfAdapter()
        if normalized == "simple":
            return SimplePdfAdapter()
        raise ValueError(
            f"unsupported pdf engine: {engine!r} (expected one of {', '.join(PDF_ENGINE_NAMES)})"
        )
    if isinstance(engine, PdfEnginePort):
        return engine
    raise TypeError(f"expected PDF engine name or PdfEnginePort adapter, got {type(engine).__name__}")
