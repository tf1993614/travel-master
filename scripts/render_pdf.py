#!/usr/bin/env python3
"""Render a validated travel-master bundle to HTML and PDF."""

from __future__ import annotations

import argparse
import html
import json
import re
import shlex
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


class ChromeRenderError(RuntimeError):
    """Raised when an installed Chrome/Chromium renderer fails."""


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def display(value: Any, default: str = "暂无数据") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text if text else default


def table(headers: list[str], rows: list[list[Any]], class_name: str = "") -> str:
    if not rows:
        return '<p class="empty">暂无记录。</p>'
    class_attr = f' class="{esc(class_name)}"' if class_name else ""
    head = "".join(f"<th>{esc(header)}</th>" for header in headers)
    body = "\n".join(
        "<tr>" + "".join(f"<td>{esc(display(cell, ''))}</td>" for cell in row) + "</tr>" for row in rows
    )
    return f"<table{class_attr}><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def option_label(option_id: str | None) -> str:
    return {
        "self_drive": "全程自驾",
        "hsr": "全程高铁",
        "hybrid": "高铁 + 租车 + 高铁返程",
    }.get(option_id or "", option_id or "待定")


def status_label(status: Any) -> str:
    return {
        "complete": "完整",
        "incomplete": "缺数据",
        "unavailable": "不可用",
    }.get(display(status, ""), display(status))


def component_label(component: str) -> str:
    return {
        "driving_energy": "燃油/补能",
        "hotels": "住宿",
        "local_transit": "市内交通",
        "meals": "餐饮",
        "misc": "杂项",
        "parking": "停车",
        "rental": "租车",
        "tickets": "票务",
        "tolls": "高速费",
    }.get(component, component)


def missing_required_label(item: Any) -> str:
    return {
        "self_drive driving route": "全程自驾路线",
    }.get(display(item, ""), display(item))


def zh_assumption(item: Any) -> str:
    text = display(item, "")
    patterns = [
        (r"Meals use ([\d.]+) CNY/person/day\.", "餐饮按 {0} CNY/人/天估算"),
        (r"Parking uses ([\d.]+) CNY/day for ([\d.]+) driving day\(s\)\.", "停车按 {0} CNY/天估算，共 {1} 个用车日"),
        (r"Fuel cost uses ([\d.]+) L/100km at ([\d.]+) CNY/L\.", "油耗按 {0} L/100km、油价 {1} CNY/L 估算"),
        (r"Rental uses ([\d.]+) CNY/day for ([\d.]+) days\.", "租车按 {0} CNY/天估算，共 {1} 天"),
        (r"Toll estimate uses ([\d.]+) CNY/km where exact toll is missing\.", "缺少精确高速费时按 {0} CNY/km 估算"),
        (r"Local transit uses ([\d.]+) CNY/day\.", "市内交通按 {0} CNY/天估算"),
    ]
    for pattern, template in patterns:
        match = re.fullmatch(pattern, text)
        if match:
            return template.format(*match.groups())
    return text


def format_assumptions(items: list[Any]) -> str:
    return "；".join(zh_assumption(item) for item in items if display(item, ""))


def format_components(components: dict[str, Any]) -> str:
    return "；".join(
        f"{component_label(key)}：{display(value, '')}" for key, value in components.items()
    )


def format_missing_required(items: list[Any]) -> str:
    return "；".join(missing_required_label(item) for item in items if display(item, ""))


def split_route_parts(value: Any) -> list[str]:
    text = display(value, "")
    parts = re.split(r"\s*(?:->|→)\s*", text)
    return [part.strip(" \t\r\n,，;；.。") for part in parts if part.strip(" \t\r\n,，;；.。")]


def add_route_stop(stops: list[str], stop: Any) -> None:
    text = display(stop, "").strip()
    if not text:
        return
    if stops and stops[-1] == text:
        return
    stops.append(text)


def broad_destination(value: Any) -> bool:
    text = display(value, "")
    return any(marker in text for marker in ("：", ":", "、", "，", ","))


def list_html(items: list[Any], class_name: str = "lead-list") -> str:
    rendered = [f"<li>{esc(item)}</li>" for item in items if display(item, "")]
    if not rendered:
        return '<p class="empty">暂无备注。</p>'
    return f'<ul class="{esc(class_name)}">' + "".join(rendered) + "</ul>"


def facts_html(rows: list[tuple[str, Any]]) -> str:
    rendered = []
    for label, value in rows:
        rendered.append(
            f'<div class="fact-row"><div class="fact-label">{esc(label)}</div><div class="fact-value">{esc(display(value))}</div></div>'
        )
    return '<div class="facts">' + "".join(rendered) + "</div>"


def food_recommendations_html(day: dict[str, Any]) -> str:
    rows = []
    for item in day.get("food_recommendations") or []:
        if not isinstance(item, dict):
            continue
        rows.append(
            [
                item.get("name"),
                item.get("category"),
                item.get("area_or_address"),
                item.get("reason"),
                item.get("price_hint_cny"),
            ]
        )
    return table(["名称", "类型", "区域/地址", "推荐理由", "价格提示"], rows, "food-table compact-table")


def route_statement(bundle: dict[str, Any]) -> str:
    trip = bundle["trip"]
    stops: list[str] = []
    add_route_stop(stops, trip.get("origin"))
    for day in bundle.get("daily_plans", []):
        for part in split_route_parts(day.get("location")):
            add_route_stop(stops, part)
    destination = trip.get("destination")
    if destination and not broad_destination(destination):
        add_route_stop(stops, destination)
    origin = display(trip.get("origin"), "")
    if origin and stops and stops[-1].startswith(origin) and stops[-1] != origin:
        add_route_stop(stops, origin)
    return "推荐路线：" + " → ".join(esc(stop) for stop in stops if stop) + "。"


def trip_footer(trip: dict[str, Any]) -> str:
    return f"{display(trip.get('title'), '旅行方案')} | {display(trip.get('start_date'), '')} 至 {display(trip.get('end_date'), '')}"


def page_shell(page_id: str, body: str, footer_title: str, page_number: int, class_name: str = "") -> str:
    classes = "page page-shell" + (f" {class_name}" if class_name else "")
    return f"""
  <section class="{classes}" id="{esc(page_id)}">
    <div class="page-body">
      {body}
    </div>
    <footer class="page-footer">
      <span class="footer-title">{esc(footer_title)}</span>
      <span class="footer-page">第 {page_number} 页</span>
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
        ("日期", f"{display(trip.get('start_date'), '')} 至 {display(trip.get('end_date'), '')}"),
        ("人数", trip.get("travelers")),
        ("房间", trip.get("rooms")),
        ("推荐", option_label(recommended)),
    ]
    summary_html = '<div class="summary-grid">' + "".join(
        f'<div class="summary-cell"><div class="summary-label">{esc(label)}</div><div class="summary-value">{esc(display(value))}</div></div>'
        for label, value in summary_cells
    ) + "</div>"
    lead_items = [
        f"出发地：{display(trip.get('origin'))}；目的地：{display(trip.get('destination'))}。",
        f"推荐方案估算总额：{display((reco or {}).get('total_cny'))} CNY；数据状态：{status_label((reco or {}).get('status'))}。",
    ]
    if assumption_text:
        lead_items.append(f"主要估算假设：{format_assumptions(assumption_text.split('; '))}。")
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
      <h1 class="cover-title">{esc(display(trip.get('title'), '旅行方案'))}</h1>
      <p class="cover-meta">{esc(display(trip.get('origin'), ''))} → {esc(display(trip.get('destination'), ''))} | {esc(display(trip.get('start_date'), ''))} 至 {esc(display(trip.get('end_date'), ''))}</p>
      <div class="route-statement">{route_statement(bundle)}</div>
      {summary_html}
      {list_html(lead_items)}
      <h2 class="section-title">日程总览</h2>
      {table(["日期", "路线/城市", "主任务", "住宿"], schedule_rows, "compact-table")}
      <p class="source-note">来源说明：路线、票务、酒店、天气、价格和 POI 信息需在最终附录的来源索引中对应。</p>
    """


def costs_body(bundle: dict[str, Any]) -> str:
    options = bundle.get("cost_comparison", {}).get("options", [])
    reco = recommended_option(bundle)
    conclusion = []
    if reco:
        conclusion.append(
            f"推荐方案：{option_label(reco.get('option_id'))}；估算总额 {display(reco.get('total_cny'))} CNY。"
        )
        if reco.get("assumptions"):
            conclusion.append("关键假设：" + format_assumptions(reco.get("assumptions") or []) + "。")
    conclusion.append("总额由结构化成本输入生成，不建议手工修改。")
    rows = []
    for item in options:
        components = format_components(item.get("components") or {})
        missing = format_missing_required(item.get("missing_required") or [])
        rows.append(
            [
                option_label(item.get("option_id")),
                status_label(item.get("status")),
                item.get("total_cny"),
                components,
                missing,
                format_assumptions(item.get("assumptions") or []),
            ]
        )
    return f"""
      <h1 class="page-title">交通与成本结论</h1>
      <h2 class="section-title">核心结论</h2>
      {list_html(conclusion)}
      {table(["方案", "状态", "总额 CNY", "成本构成", "缺失数据", "估算假设"], rows, "cost-table")}
    """


def daily_pages(bundle: dict[str, Any], footer: str, start_page: int) -> list[str]:
    pages = []
    page_no = start_page
    for day in bundle.get("daily_plans", []):
        timeline = table(
            ["时间", "安排"],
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
          ("当天位置", day.get("location")),
          ("天气", weather.get("summary")),
          ("交通/自驾", driving.get("summary", "不适用")),
          ("住宿", lodging.get("name")),
          ("补能", energy.get("conclusion", "不适用")),
      ])}
      <h2 class="section-title">时间轴</h2>
      {timeline}
      <h2 class="section-title">美食推荐</h2>
      {food_recommendations_html(day)}
      <h2 class="section-title">备注</h2>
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
                f"{hotel.get('check_in')} 至 {hotel.get('check_out')}",
                hotel.get("nightly_rate_cny"),
                hotel.get("rating"),
            ]
        )
    return f"""
      <h1 class="page-title">住宿总览</h1>
      <h2 class="section-title">酒店与停车依据</h2>
      {table(["城市", "酒店", "地址", "日期", "每晚 CNY", "评分"], rows, "hotel-table compact-table")}
      <h2 class="section-title">预订核对项</h2>
      {list_html([
          "确认停车位属于酒店自有还是公共车位，是否免费过夜，以及是否限高。",
          "如涉及新能源车，确认充电桩可用性、所需 App、价格和被占用风险。",
          "预订前按实际出行日期复核取消政策和含税总价。",
      ])}
    """


def risk_appendix_body(bundle: dict[str, Any]) -> str:
    risk_items = []
    for item in bundle.get("risks", []):
        if isinstance(item, dict):
            risk_items.append(f"{display(item.get('title', item.get('option_id', '风险')))}：{display(item.get('details', item))}")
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
            '<h2 class="section-title">灵感记录</h2>'
            + table(["主题", "摘要", "来源", "核验来源"], inspiration_rows, "compact-table")
        )
    return f"""
      <h1 class="page-title">风险附录</h1>
      <h2 class="section-title">风险与未采纳方案</h2>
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
    chunks = chunk_rows_by_estimated_height(rows, [18, 14, 25, 18, 31], 34)
    total = len(chunks)
    pages = []
    for index, chunk in enumerate(chunks, start=1):
        suffix = f" ({index}/{total})" if total > 1 else ""
        body = f"""
      <h1 class="page-title">来源索引{suffix}</h1>
      <p class="source-note">每条路线、票务、住宿、天气、价格、POI 和灵感事实都应能对应到下列来源记录。</p>
      {table(["ID", "来源", "标签", "检索时间", "详情"], chunk, "source-table")}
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


def command_output(completed: subprocess.CompletedProcess[bytes], limit: int = 2000) -> str:
    stdout = completed.stdout.decode("utf-8", errors="replace").strip()
    stderr = completed.stderr.decode("utf-8", errors="replace").strip()
    combined = "\n".join(part for part in (stdout, stderr) if part)
    if not combined:
        return "no stdout/stderr"
    if len(combined) > limit:
        return combined[-limit:]
    return combined


def render_with_chrome(html_path: Path, output: Path) -> bool:
    browser = (
        shutil.which("google-chrome")
        or shutil.which("chromium")
        or shutil.which("chromium-browser")
    )
    if not browser:
        return False
    output = output.resolve()
    if output.exists():
        output.unlink()
    command = [
        browser,
        "--headless",
        "--disable-gpu",
        "--no-sandbox",
        "--disable-dev-shm-usage",
        f"--print-to-pdf={output}",
        html_path.resolve().as_uri(),
    ]
    try:
        completed = subprocess.run(command, check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    except subprocess.TimeoutExpired as exc:
        raise ChromeRenderError("Chrome/Chromium PDF rendering timed out after 60s") from exc
    except OSError as exc:
        raise ChromeRenderError(f"Chrome/Chromium PDF rendering could not start: {exc}") from exc
    if completed.returncode != 0:
        command_text = " ".join(shlex.quote(part) for part in command)
        raise ChromeRenderError(
            f"Chrome/Chromium exited with code {completed.returncode}. "
            f"Command: {command_text}. Output: {command_output(completed)}"
        )
    if not output.exists() or not output.read_bytes().startswith(b"%PDF"):
        raise ChromeRenderError("Chrome/Chromium finished but did not create a valid PDF")
    return True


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
            try:
                rendered = render_with_chrome(html_output, output)
            except ChromeRenderError as exc:
                if args.pdf_engine == "chrome":
                    raise
                raise RuntimeError(
                    "Chrome/Chromium is installed but PDF rendering failed; refusing to use "
                    f"the text-only fallback for final layout. Use --pdf-engine simple only "
                    f"when a degraded PDF is acceptable. {exc}"
                ) from exc
            if args.pdf_engine == "chrome" and not rendered:
                raise RuntimeError("Chrome/Chromium is unavailable")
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
