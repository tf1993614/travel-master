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


def display(value: Any, default: str = "Unavailable") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text if text else default


def table(headers: list[str], rows: list[list[Any]], class_name: str = "") -> str:
    if not rows:
        return '<p class="empty">No records available.</p>'
    class_attr = f' class="{esc(class_name)}"' if class_name else ""
    head = "".join(f"<th>{esc(header)}</th>" for header in headers)
    body = "\n".join(
        "<tr>" + "".join(f"<td>{esc(display(cell, ''))}</td>" for cell in row) + "</tr>" for row in rows
    )
    return f"<table{class_attr}><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def option_label(option_id: str | None) -> str:
    return {
        "self_drive": "All self-drive",
        "hsr": "All high-speed rail",
        "hybrid": "HSR + rental car + HSR return",
    }.get(option_id or "", option_id or "Undecided")


def list_html(items: list[Any], class_name: str = "lead-list") -> str:
    rendered = [f"<li>{esc(item)}</li>" for item in items if display(item, "")]
    if not rendered:
        return '<p class="empty">No notes available.</p>'
    return f'<ul class="{esc(class_name)}">' + "".join(rendered) + "</ul>"


def facts_html(rows: list[tuple[str, Any]]) -> str:
    rendered = []
    for label, value in rows:
        rendered.append(
            f'<div class="fact-row"><div class="fact-label">{esc(label)}</div><div class="fact-value">{esc(display(value))}</div></div>'
        )
    return '<div class="facts">' + "".join(rendered) + "</div>"


def route_statement(bundle: dict[str, Any]) -> str:
    trip = bundle["trip"]
    stops = [trip.get("origin")]
    for day in bundle.get("daily_plans", []):
        location = day.get("location")
        if location and location not in stops:
            stops.append(location)
    destination = trip.get("destination")
    if destination and destination not in stops:
        stops.append(destination)
    return "Recommended route: " + " -> ".join(esc(stop) for stop in stops if stop)


def trip_footer(trip: dict[str, Any]) -> str:
    return f"{display(trip.get('title'), 'Travel plan')} | {display(trip.get('start_date'), '')} to {display(trip.get('end_date'), '')}"


def page_shell(page_id: str, body: str, footer_title: str, page_number: int, class_name: str = "") -> str:
    classes = "page page-shell" + (f" {class_name}" if class_name else "")
    return f"""
  <section class="{classes}" id="{esc(page_id)}">
    <div class="page-body">
      {body}
    </div>
    <footer class="page-footer">
      <span class="footer-title">{esc(footer_title)}</span>
      <span class="footer-page">Page {page_number}</span>
    </footer>
  </section>
"""


def recommended_option(bundle: dict[str, Any]) -> dict[str, Any] | None:
    comparison = bundle.get("cost_comparison", {})
    recommended = comparison.get("recommended_option_id")
    return next(
        (item for item in comparison.get("options", []) if item.get("option_id") == recommended),
        None,
    )


def overview_body(bundle: dict[str, Any]) -> str:
    trip = bundle["trip"]
    comparison = bundle.get("cost_comparison", {})
    recommended = comparison.get("recommended_option_id")
    reco = recommended_option(bundle)
    assumption_text = ""
    if reco:
        assumption_text = "; ".join(reco.get("assumptions") or [])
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
    summary_cells = [
        ("Dates", f"{display(trip.get('start_date'), '')} to {display(trip.get('end_date'), '')}"),
        ("Travelers", trip.get("travelers")),
        ("Rooms", trip.get("rooms")),
        ("Recommended", option_label(recommended)),
    ]
    summary_html = '<div class="summary-grid">' + "".join(
        f'<div class="summary-cell"><div class="summary-label">{esc(label)}</div><div class="summary-value">{esc(display(value))}</div></div>'
        for label, value in summary_cells
    ) + "</div>"
    lead_items = [
        f"Origin: {display(trip.get('origin'))}; destination: {display(trip.get('destination'))}.",
        f"Estimated recommended total: {display((reco or {}).get('total_cny'))} CNY; status: {display((reco or {}).get('status'))}.",
    ]
    if assumption_text:
        lead_items.append(f"Major assumptions: {assumption_text}.")
    schedule_rows = []
    for day in bundle.get("daily_plans", []):
        timeline = day.get("timeline") or []
        lodging = day.get("lodging") or {}
        driving = day.get("driving") or {}
        task = timeline[0].get("activity") if timeline else day.get("location")
        schedule_rows.append(
            [
                f"Day {display(day.get('day_index'), '')} | {display(day.get('date'), '')}",
                driving.get("summary") or day.get("location"),
                task,
                lodging.get("name"),
            ]
        )
    return f"""
      <h1 class="cover-title">{esc(display(trip.get('title'), 'Travel plan'))}</h1>
      <p class="cover-meta">{esc(display(trip.get('origin'), ''))} to {esc(display(trip.get('destination'), ''))} | {esc(display(trip.get('start_date'), ''))} to {esc(display(trip.get('end_date'), ''))}</p>
      <div class="route-statement">{route_statement(bundle)}</div>
      {summary_html}
      {list_html(lead_items)}
      <h2 class="section-title">Itinerary Overview</h2>
      {table(["Date", "Route / City", "Main Task", "Lodging"], schedule_rows, "compact-table")}
      <p class="source-note">Source note: route, ticket, hotel, weather, price, and POI facts must be backed by the source index in the final appendix.</p>
    """


def costs_body(bundle: dict[str, Any]) -> str:
    options = bundle.get("cost_comparison", {}).get("options", [])
    reco = recommended_option(bundle)
    conclusion = []
    if reco:
        conclusion.append(
            f"Recommended option: {option_label(reco.get('option_id'))}; estimated total {display(reco.get('total_cny'))} CNY."
        )
        if reco.get("assumptions"):
            conclusion.append("Key assumptions: " + "; ".join(reco.get("assumptions") or []) + ".")
    conclusion.append("Totals are generated from deterministic cost inputs and should not be edited by hand.")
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
    return f"""
      <h1 class="page-title">Transportation And Cost Conclusion</h1>
      <h2 class="section-title">Core Conclusion</h2>
      {list_html(conclusion)}
      {table(["Option", "Status", "Total CNY", "Components", "Unavailable Data", "Assumptions"], rows, "cost-table")}
    """


def daily_pages(bundle: dict[str, Any], footer: str, start_page: int) -> list[str]:
    pages = []
    page_no = start_page
    for day in bundle.get("daily_plans", []):
        timeline = table(
            ["Time", "Activity"],
            [[item.get("time"), item.get("activity")] for item in day.get("timeline", [])],
            "timeline-table compact-table",
        )
        energy = day.get("energy") or {}
        driving = day.get("driving") or {}
        lodging = day.get("lodging") or {}
        weather = day.get("weather") or {}
        body = f"""
      <h1 class="page-title">D{esc(display(day.get('day_index'), ''))} | {esc(display(day.get('date'), ''))} | {esc(display(day.get('location'), ''))}</h1>
      {facts_html([
          ("Day Position", day.get("location")),
          ("Weather", weather.get("summary")),
          ("Driving", driving.get("summary", "Not applicable")),
          ("Lodging", lodging.get("name")),
          ("Energy", energy.get("conclusion", "Not applicable")),
      ])}
      <h2 class="section-title">Timeline</h2>
      {timeline}
      <h2 class="section-title">Notes</h2>
      {list_html(day.get("notes", []), "notes-list")}
    """
        pages.append(
            page_shell(f"day-{display(day.get('day_index'), '')}", body, footer, page_no, "daily")
        )
        page_no += 1
    return pages


def hotels_body(bundle: dict[str, Any]) -> str:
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
    return f"""
      <h1 class="page-title">Hotel Overview</h1>
      <h2 class="section-title">Hotel And Parking Evidence</h2>
      {table(["City", "Hotel", "Address", "Dates", "Nightly CNY", "Rating"], rows, "hotel-table compact-table")}
      <h2 class="section-title">Booking Checklist</h2>
      {list_html([
          "Confirm whether parking is hotel-owned, public, free overnight, and height-limited.",
          "Confirm EV charging availability, app requirements, price, and occupied-space risk when relevant.",
          "Re-check cancellation policy and tax-inclusive price on the target travel dates before booking.",
      ])}
    """


def risk_appendix_body(bundle: dict[str, Any]) -> str:
    risk_items = []
    for item in bundle.get("risks", []):
        if isinstance(item, dict):
            risk_items.append(f"{display(item.get('title', item.get('option_id', 'Risk')))}: {display(item.get('details', item))}")
        else:
            risk_items.append(item)
    inspiration_rows = [
        [
            item.get("theme"),
            item.get("summary"),
            item.get("source_id"),
            ", ".join(item.get("verified_source_ids") or []),
        ]
        for item in bundle.get("inspiration_notes", [])
    ]
    inspiration_html = ""
    if inspiration_rows:
        inspiration_html = (
            '<h2 class="section-title">Inspiration Notes</h2>'
            + table(["Theme", "Summary", "Source", "Verified By"], inspiration_rows, "compact-table")
        )
    return f"""
      <h1 class="page-title">Risk Appendix</h1>
      <h2 class="section-title">Risks And Rejected Options</h2>
      {list_html(risk_items, "notes-list")}
      {inspiration_html}
    """


def source_rows(bundle: dict[str, Any]) -> list[list[Any]]:
    return [
        [src.get("id"), src.get("provider"), src.get("label"), src.get("retrieved_at"), src.get("details")]
        for src in bundle.get("sources", [])
    ]


def estimated_table_row_lines(row: list[Any], column_widths: list[int]) -> int:
    counts = []
    for value, width in zip(row, column_widths):
        text = display(value, "")
        counts.append(max(1, (len(text) + width - 1) // width))
    return max(counts or [1])


def chunk_rows_by_estimated_height(
    rows: list[list[Any]],
    column_widths: list[int],
    max_lines: int,
) -> list[list[list[Any]]]:
    chunks: list[list[list[Any]]] = []
    current: list[list[Any]] = []
    current_lines = 0
    for row in rows:
        row_lines = estimated_table_row_lines(row, column_widths) + 1
        if current and current_lines + row_lines > max_lines:
            chunks.append(current)
            current = []
            current_lines = 0
        current.append(row)
        current_lines += row_lines
    if current:
        chunks.append(current)
    return chunks or [[]]


def source_index_pages(bundle: dict[str, Any], footer: str, start_page: int) -> list[str]:
    rows = source_rows(bundle)
    chunks = chunk_rows_by_estimated_height(rows, [18, 14, 25, 18, 31], 36)
    total = len(chunks)
    pages = []
    for index, chunk in enumerate(chunks, start=1):
        suffix = f" ({index}/{total})" if total > 1 else ""
        body = f"""
      <h1 class="page-title">Source Index{suffix}</h1>
      <p class="source-note">Every route, ticket, lodging, weather, price, POI, and inspiration fact should map back to these source records.</p>
      {table(["ID", "Provider", "Label", "Retrieved At", "Details"], chunk, "source-table")}
    """
        pages.append(
            page_shell(f"source-index-{index}", body, footer, start_page + index - 1, "appendix source-index")
        )
    return pages


def render_pages(bundle: dict[str, Any]) -> str:
    trip = bundle["trip"]
    footer = trip_footer(trip)
    pages = [
        page_shell("overview", overview_body(bundle), footer, 1, "overview"),
        page_shell("costs", costs_body(bundle), footer, 2, "costs"),
    ]
    next_page = 3
    daily = daily_pages(bundle, footer, next_page)
    pages.extend(daily)
    next_page += len(daily)
    pages.append(page_shell("hotels", hotels_body(bundle), footer, next_page, "hotels"))
    next_page += 1
    pages.append(page_shell("risk-appendix", risk_appendix_body(bundle), footer, next_page, "appendix"))
    next_page += 1
    pages.extend(source_index_pages(bundle, footer, next_page))
    return "\n".join(pages)


def render_html(bundle: dict[str, Any]) -> str:
    template = TEMPLATE.read_text(encoding="utf-8")
    css = CSS.read_text(encoding="utf-8")
    trip = bundle["trip"]
    replacements = {
        "{{ trip.title }}": esc(trip.get("title")),
        "{{ css }}": css,
        "{{ pages }}": render_pages(bundle),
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
