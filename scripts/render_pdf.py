#!/usr/bin/env python3
"""Render a validated travel-master bundle to HTML and PDF."""

from __future__ import annotations

import argparse
import html
import json
import shutil
import subprocess
import sys
import textwrap
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from validate_trip_bundle import validate


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "templates" / "travel_plan.html.j2"
CSS = ROOT / "templates" / "travel_plan.css"


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def table(headers: list[str], rows: list[list[Any]]) -> str:
    head = "".join(f"<th>{esc(header)}</th>" for header in headers)
    body = "\n".join(
        "<tr>" + "".join(f"<td>{esc(cell)}</td>" for cell in row) + "</tr>" for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def option_label(option_id: str | None) -> str:
    return {
        "self_drive": "All self-drive",
        "hsr": "All high-speed rail",
        "hybrid": "HSR + rental car + HSR return",
    }.get(option_id or "", option_id or "Undecided")


def overview_html(bundle: dict[str, Any]) -> str:
    trip = bundle["trip"]
    comparison = bundle.get("cost_comparison", {})
    recommended = comparison.get("recommended_option_id")
    recommended_option = next(
        (item for item in comparison.get("options", []) if item.get("option_id") == recommended),
        None,
    )
    assumption_text = ""
    if recommended_option:
        assumption_text = "; ".join(recommended_option.get("assumptions") or [])
    if not assumption_text:
        assumption_text = "; ".join(
            sorted(
                {
                    assumption
                    for option in comparison.get("options", [])
                    for assumption in (option.get("assumptions") or [])
                }
            )
        )
    rows = [
        ["Origin", trip.get("origin")],
        ["Destination", trip.get("destination")],
        ["Dates", f"{trip.get('start_date')} to {trip.get('end_date')}"],
        ["Trip length", f"{trip.get('days', len(bundle.get('daily_plans', [])))} day(s)"],
        ["Travelers", trip.get("travelers")],
        ["Rooms", trip.get("rooms")],
        ["Recommended option", option_label(recommended)],
        ["Estimated total", (recommended_option or {}).get("total_cny")],
        ["Cost status", (recommended_option or {}).get("status")],
        ["Major assumptions", assumption_text],
    ]
    return table(["Field", "Value"], rows)


def costs_html(bundle: dict[str, Any]) -> str:
    options = bundle.get("cost_comparison", {}).get("options", [])
    rows = []
    for item in options:
        components = ", ".join(
            f"{key}: {value}" for key, value in (item.get("components") or {}).items()
        )
        missing = "; ".join(item.get("missing_required") or [])
        rows.append(
            [
                option_label(item.get("option_id")),
                item.get("status"),
                item.get("total_cny"),
                components,
                missing,
                "; ".join(item.get("assumptions") or []),
            ]
        )
    return table(["Option", "Status", "Total CNY", "Components", "Unavailable Data", "Assumptions"], rows)


def daily_html(bundle: dict[str, Any]) -> str:
    pages = []
    for day in bundle.get("daily_plans", []):
        timeline = table(
            ["Time", "Activity"],
            [[item.get("time"), item.get("activity")] for item in day.get("timeline", [])],
        )
        notes = "".join(f"<li>{esc(note)}</li>" for note in day.get("notes", []))
        energy = day.get("energy") or {}
        driving = day.get("driving") or {}
        lodging = day.get("lodging") or {}
        weather = day.get("weather") or {}
        pages.append(
            f"""
  <section class="page daily">
    <h2>Day {esc(day.get('day_index'))}: {esc(day.get('date'))} - {esc(day.get('location'))}</h2>
    <p><strong>Weather:</strong> {esc(weather.get('summary'))}</p>
    <p><strong>Driving:</strong> {esc(driving.get('summary', 'Not applicable'))}</p>
    <p><strong>Lodging:</strong> {esc(lodging.get('name'))}</p>
    <p><strong>Energy:</strong> {esc(energy.get('conclusion', 'Not applicable'))}</p>
    <h3>Timeline</h3>
    {timeline}
    <h3>Notes</h3>
    <ul>{notes}</ul>
  </section>
"""
        )
    return "\n".join(pages)


def hotels_html(bundle: dict[str, Any]) -> str:
    rows = []
    for hotel in bundle.get("hotels", []):
        rows.append(
            [
                hotel.get("city"),
                hotel.get("name"),
                hotel.get("address"),
                f"{hotel.get('check_in')} to {hotel.get('check_out')}",
                hotel.get("nightly_rate_cny"),
                hotel.get("rating"),
            ]
        )
    return table(["City", "Hotel", "Address", "Dates", "Nightly CNY", "Rating"], rows)


def risks_html(bundle: dict[str, Any]) -> str:
    risks = "".join(
        f"<li><strong>{esc(item.get('title', item.get('option_id', 'Risk')))}:</strong> {esc(item.get('details', item))}</li>"
        if isinstance(item, dict)
        else f"<li>{esc(item)}</li>"
        for item in bundle.get("risks", [])
    )
    return f"<h3>Risks And Rejected Options</h3><ul>{risks}</ul>"


def sources_html(bundle: dict[str, Any]) -> str:
    rows = [
        [src.get("id"), src.get("provider"), src.get("label"), src.get("retrieved_at"), src.get("details")]
        for src in bundle.get("sources", [])
    ]
    return "<h3>Source Index</h3>" + table(
        ["ID", "Provider", "Label", "Retrieved At", "Details"], rows
    )


def render_html(bundle: dict[str, Any]) -> str:
    template = TEMPLATE.read_text(encoding="utf-8")
    css = CSS.read_text(encoding="utf-8")
    trip = bundle["trip"]
    replacements = {
        "{{ trip.title }}": esc(trip.get("title")),
        "{{ trip.origin }}": esc(trip.get("origin")),
        "{{ trip.destination }}": esc(trip.get("destination")),
        "{{ trip.start_date }}": esc(trip.get("start_date")),
        "{{ trip.end_date }}": esc(trip.get("end_date")),
        "{{ trip.travelers }}": esc(trip.get("travelers")),
        "{{ css }}": css,
        "{{ overview }}": overview_html(bundle),
        "{{ costs }}": costs_html(bundle),
        "{{ daily_pages }}": daily_html(bundle),
        "{{ hotels }}": hotels_html(bundle),
        "{{ risks }}": risks_html(bundle),
        "{{ sources }}": sources_html(bundle),
    }
    for token, value in replacements.items():
        template = template.replace(token, value)
    return template


class TemplateTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []
        self.current: list[str] = []
        self.section_breaks: list[int] = []

    def flush(self) -> None:
        text = " ".join("".join(self.current).split())
        if text:
            self.lines.append(text)
        self.current = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "section":
            attrs_dict = {key: value or "" for key, value in attrs}
            if "page" in attrs_dict.get("class", ""):
                self.flush()
                self.section_breaks.append(len(self.lines))
        if tag in ("h1", "h2", "h3", "p", "tr", "li", "table", "ul"):
            self.flush()
        if tag == "li":
            self.current.append("- ")
        if tag in ("td", "th"):
            self.current.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in ("h1", "h2", "h3", "p", "tr", "li", "table", "ul"):
            self.flush()

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.current.append(data)

    def close(self) -> None:
        super().close()
        self.flush()


def html_to_text_pages(html_text: str) -> list[list[str]]:
    parser = TemplateTextParser()
    parser.feed(html_text)
    parser.close()
    breaks = parser.section_breaks or [0]
    breaks = sorted(set(breaks + [len(parser.lines)]))
    pages: list[list[str]] = []
    for start, end in zip(breaks, breaks[1:]):
        section_lines: list[str] = []
        for line in parser.lines[start:end]:
            section_lines.extend(textwrap.wrap(line, width=86) or [""])
        if not section_lines:
            section_lines = [""]
        for offset in range(0, len(section_lines), 58):
            pages.append(section_lines[offset : offset + 58])
    return pages or [["Travel plan"]]


def pdf_hex(text: str) -> str:
    return text.encode("utf-16-be", errors="replace").hex().upper()


def write_simple_pdf(pages: list[list[str]], output: Path) -> None:
    objects: list[bytes] = []
    page_object_ids = []
    font_id = 3
    next_id = 5

    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"")  # pages object filled later
    objects.append(
        b"<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light "
        b"/Encoding /UniGB-UCS2-H /DescendantFonts [4 0 R] >>"
    )
    objects.append(
        b"<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light "
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 2 >> >>"
    )

    for lines in pages:
        content_lines = ["BT", "/F1 10 Tf", "50 790 Td", "13 TL"]
        for line in lines:
            content_lines.append(f"<{pdf_hex(line)}> Tj")
            content_lines.append("T*")
        content_lines.append("ET")
        stream = "\n".join(content_lines).encode("ascii")
        content_id = next_id
        next_id += 1
        page_id = next_id
        next_id += 1
        objects.append(b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream")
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
    output.write_bytes(bytes(data))


def render_with_chrome(html_path: Path, output: Path) -> bool:
    browser = (
        shutil.which("google-chrome")
        or shutil.which("chromium")
        or shutil.which("chromium-browser")
    )
    if not browser:
        return False
    command = [
        browser,
        "--headless",
        "--disable-gpu",
        "--no-sandbox",
        f"--print-to-pdf={output}",
        html_path.resolve().as_uri(),
    ]
    try:
        subprocess.run(command, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    except Exception:
        return False
    return output.exists() and output.read_bytes().startswith(b"%PDF")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="trip bundle JSON path")
    parser.add_argument("output", help="PDF output path")
    parser.add_argument("--html-output", help="optional HTML preview output path")
    parser.add_argument("--pdf-engine", choices=["auto", "chrome", "simple"], default="auto")
    parser.add_argument("--skip-validation", action="store_true")
    args = parser.parse_args()

    try:
        bundle = json.loads(Path(args.input).read_text(encoding="utf-8"))
        if not args.skip_validation:
            errors = validate(bundle)
            if errors:
                raise ValueError("bundle validation failed: " + "; ".join(errors))
        html_text = render_html(bundle)
        output = Path(args.output)
        html_output = Path(args.html_output) if args.html_output else output.with_suffix(".html")
        html_output.write_text(html_text, encoding="utf-8")

        rendered = False
        if args.pdf_engine in ("auto", "chrome"):
            rendered = render_with_chrome(html_output, output)
            if args.pdf_engine == "chrome" and not rendered:
                raise RuntimeError("Chrome/Chromium PDF rendering failed or is unavailable")
        if not rendered:
            write_simple_pdf(html_to_text_pages(html_text), output)
        if not output.exists() or not output.read_bytes().startswith(b"%PDF"):
            raise RuntimeError("PDF output was not created correctly")
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(str(Path(args.output)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
