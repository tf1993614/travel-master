#!/usr/bin/env python3
"""Fetch wttr.in weather and normalize it for travel-master trip bundles."""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any


VALID_DOMAINS = {"wttr.in", "wttr.is"}


class WttrWeatherError(RuntimeError):
    """Raised when wttr data cannot support a canonical weather object."""


def slug(value: str) -> str:
    text = value.strip().lower()
    text = "".join(ch if ch.isalnum() else "-" for ch in text)
    text = re.sub("-+", "-", text).strip("-")
    return text or "location"


def text_value(value: Any) -> str:
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict) and item.get("value") not in (None, ""):
                return str(item["value"])
            if isinstance(item, str) and item:
                return item
    if isinstance(value, dict) and value.get("value") not in (None, ""):
        return str(value["value"])
    if value not in (None, ""):
        return str(value)
    return ""


def number(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def format_number(value: Any) -> str:
    parsed = number(value)
    if parsed is None:
        return str(value)
    if parsed.is_integer():
        return str(int(parsed))
    return f"{parsed:.1f}".rstrip("0").rstrip(".")


def first_item(value: Any) -> dict[str, Any]:
    if isinstance(value, list) and value and isinstance(value[0], dict):
        return value[0]
    return {}


def nearest_area_label(data: dict[str, Any]) -> str:
    area = first_item(data.get("nearest_area"))
    names = [
        text_value(area.get("areaName")),
        text_value(area.get("region")),
        text_value(area.get("country")),
    ]
    return ", ".join(item for item in names if item)


def choose_hour(day: dict[str, Any]) -> dict[str, Any]:
    hourly = [item for item in day.get("hourly", []) if isinstance(item, dict)]
    if not hourly:
        return {}

    def distance_from_noon(hour: dict[str, Any]) -> int:
        try:
            return abs(int(str(hour.get("time") or "1200")) - 1200)
        except ValueError:
            return 0

    return min(hourly, key=distance_from_noon)


def max_hourly(day: dict[str, Any], field: str) -> float | None:
    values = [number(item.get(field)) for item in day.get("hourly", []) if isinstance(item, dict)]
    values = [item for item in values if item is not None]
    return max(values) if values else None


def sum_hourly(day: dict[str, Any], field: str) -> float | None:
    values = [number(item.get(field)) for item in day.get("hourly", []) if isinstance(item, dict)]
    values = [item for item in values if item is not None]
    return sum(values) if values else None


def weather_description(hour: dict[str, Any], fallback: str = "Weather unavailable") -> str:
    return text_value(hour.get("weatherDesc")) or fallback


def select_day(data: dict[str, Any], forecast_date: str | None) -> dict[str, Any]:
    days = [item for item in data.get("weather", []) if isinstance(item, dict)]
    if not days:
        raise WttrWeatherError("wttr response did not include forecast days")
    if forecast_date is None:
        return days[0]
    for day in days:
        if str(day.get("date") or "") == forecast_date:
            return day
    available = ", ".join(str(day.get("date")) for day in days if day.get("date"))
    raise WttrWeatherError(f"date {forecast_date} is not available in wttr forecast; available dates: {available}")


def append_metric(parts: list[str], label: str, value: Any, suffix: str = "") -> None:
    if value in (None, ""):
        return
    parts.append(f"{label} {format_number(value)}{suffix}")


def summarize_day(day: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    hour = choose_hour(day)
    desc = weather_description(hour)
    min_temp = day.get("mintempC")
    max_temp = day.get("maxtempC")
    avg_temp = day.get("avgtempC")
    chance_rain = max_hourly(day, "chanceofrain")
    precip_mm = sum_hourly(day, "precipMM")
    humidity = hour.get("humidity")
    wind_speed = hour.get("windspeedKmph")
    wind_dir = hour.get("winddir16Point") or hour.get("winddirDegree")
    uv_index = day.get("uvIndex") or hour.get("uvIndex")
    visibility = hour.get("visibility")

    parts = [desc]
    if min_temp not in (None, "") and max_temp not in (None, ""):
        parts.append(f"{format_number(min_temp)}-{format_number(max_temp)} C")
    append_metric(parts, "avg", avg_temp, " C")
    append_metric(parts, "rain chance", chance_rain, "%")
    append_metric(parts, "precip", precip_mm, " mm")
    append_metric(parts, "humidity", humidity, "%")
    if wind_speed not in (None, ""):
        wind = f"wind {wind_dir} {format_number(wind_speed)} km/h" if wind_dir else f"wind {format_number(wind_speed)} km/h"
        parts.append(wind)
    append_metric(parts, "UV", uv_index)
    append_metric(parts, "visibility", visibility, " km")

    details = {
        "condition": desc,
        "min_temp_c": number(min_temp),
        "max_temp_c": number(max_temp),
        "avg_temp_c": number(avg_temp),
        "rain_chance_percent": chance_rain,
        "precip_mm": precip_mm,
        "humidity_percent": number(humidity),
        "wind_speed_kmph": number(wind_speed),
        "wind_direction": str(wind_dir) if wind_dir not in (None, "") else "",
        "uv_index": number(uv_index),
        "visibility_km": number(visibility),
    }
    return ", ".join(parts), details


def build_url(domain: str, location: str, lang: str | None = None) -> str:
    if domain not in VALID_DOMAINS:
        raise WttrWeatherError(f"unsupported wttr domain: {domain}")
    quoted_location = urllib.parse.quote(location.strip().replace(" ", "+"), safe="+:@,.-_")
    params = {"format": "j1"}
    if lang:
        params["lang"] = lang
    return f"https://{domain}/{quoted_location}?{urllib.parse.urlencode(params)}"


def fetch_json(url: str, timeout: float) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "travel-master-wttr-weather/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read().decode("utf-8")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise WttrWeatherError(f"failed to fetch wttr weather: {exc}") from exc
    try:
        data = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise WttrWeatherError("wttr response was not valid JSON") from exc
    if not isinstance(data, dict):
        raise WttrWeatherError("wttr response JSON was not an object")
    return data


def normalize_weather(
    data: dict[str, Any],
    location: str,
    forecast_date: str | None = None,
    domain: str = "wttr.in",
    retrieved_at: str | None = None,
    lang: str | None = "zh",
) -> dict[str, Any]:
    day = select_day(data, forecast_date)
    selected_date = str(day.get("date") or forecast_date or "")
    if not selected_date:
        raise WttrWeatherError("selected wttr forecast day did not include a date")

    summary, metrics = summarize_day(day)
    retrieved = retrieved_at or datetime.now().astimezone().isoformat(timespec="seconds")
    location_slug = slug(location)
    domain_slug = domain.replace(".", "-")
    weather_id = f"weather-{location_slug}-{selected_date}"
    source_id = f"src-{domain_slug}-weather-{location_slug}-{selected_date}"
    url = build_url(domain, location, lang=lang)
    raw_location = nearest_area_label(data)

    weather = {
        "id": weather_id,
        "city": location,
        "date": selected_date,
        "forecast_date": selected_date,
        "coverage_status": "exact",
        "summary": summary,
        "source_id": source_id,
        "details": metrics,
    }
    source = {
        "id": source_id,
        "provider": domain,
        "label": f"Weather: {location} {selected_date}",
        "retrieved_at": retrieved,
        "forecast_date": selected_date,
        "covered_dates": [selected_date],
        "coverage_status": "exact",
        "details": f"{summary}; query={url}",
    }
    warnings: list[dict[str, str]] = []
    if raw_location:
        warnings.append({"code": "wttr_resolved_location", "message": raw_location})

    return {
        "location": location,
        "date": selected_date,
        "weather": weather,
        "source": source,
        "sources": [source],
        "raw_location": raw_location,
        "warnings": warnings,
    }


def load_json(path: str) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise WttrWeatherError(f"{path} did not contain a JSON object")
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("location", help="city, attraction, coordinate, IP, or wttr-supported location query")
    parser.add_argument("--date", help="forecast date in YYYY-MM-DD; defaults to the first wttr forecast day")
    parser.add_argument("--lang", default="zh", help="wttr language code, default: zh")
    parser.add_argument("--domain", choices=sorted(VALID_DOMAINS), default="wttr.in")
    parser.add_argument("--timeout", type=float, default=12.0)
    parser.add_argument("--input", help="read saved wttr JSON instead of making a network request")
    parser.add_argument("--retrieved-at", help="override source timestamp, mainly for reproducible tests")
    parser.add_argument("--output", "-o")
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()

    try:
        data = load_json(args.input) if args.input else fetch_json(build_url(args.domain, args.location, args.lang), args.timeout)
        result = normalize_weather(data, args.location, args.date, args.domain, args.retrieved_at, args.lang)
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1

    text = json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None, sort_keys=True)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
