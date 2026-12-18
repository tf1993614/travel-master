#!/usr/bin/env python3
"""Fetch keyless Open-Meteo geocoding, 16-day forecasts, and ERA5 historical climate baselines.

Pure Python 3.11+ standard library implementation aligned with ADR-0004 and Trip Bundle v2.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from provider_registry import PROVIDER_REGISTRY, required_attribution  # noqa: E402

PROVIDER_ID = "open_meteo"
PROVIDER_NAME = PROVIDER_REGISTRY[PROVIDER_ID]["display_name"]
OPEN_METEO_ATTRIBUTION = required_attribution(PROVIDER_ID) or "Weather data by Open-Meteo.com (CC BY 4.0)"
HISTORICAL_CLIMATE_DISCLAIMER = "历史同期气候参考，非实时预报"

GEOCODING_API_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_API_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_API_URL = "https://archive-api.open-meteo.com/v1/archive"

FORECAST_MAX_DAYS = 16
DEFAULT_CLIMATE_YEARS = 5
RAINY_DAY_THRESHOLD_MM = 1.0
VALID_MODES = ("auto", "geocode", "forecast", "historical_climate")

FORECAST_DAILY_FIELDS = (
    "weather_code",
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_sum",
    "precipitation_probability_max",
    "wind_speed_10m_max",
    "uv_index_max",
)

ARCHIVE_DAILY_FIELDS = (
    "weather_code",
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_sum",
    "wind_speed_10m_max",
)

WMO_WEATHER_ZH: dict[int, str] = {
    0: "晴",
    1: "晴间多云",
    2: "多云",
    3: "阴",
    45: "雾",
    48: "冻雾",
    51: "弱毛毛雨",
    53: "中等毛毛雨",
    55: "浓毛毛雨",
    56: "弱冻毛毛雨",
    57: "浓冻毛毛雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    66: "弱冻雨",
    67: "强冻雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    77: "雪粒",
    80: "小阵雨",
    81: "中阵雨",
    82: "强阵雨",
    85: "小阵雪",
    86: "大阵雪",
    95: "雷阵雨",
    96: "雷阵雨伴弱冰雹",
    99: "雷阵雨伴强冰雹",
}


class OpenMeteoError(RuntimeError):
    """Raised when Open-Meteo data cannot produce a canonical geocode or weather output."""


def slug(value: str) -> str:
    text = value.strip().lower()
    text = "".join(ch if ch.isalnum() else "-" for ch in text)
    text = re.sub(r"-+", "-", text).strip("-")
    return text or "location"


def to_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def to_int(value: Any) -> int | None:
    parsed = to_float(value)
    if parsed is None:
        return None
    return int(round(parsed))


def fmt_num(value: float | int | None) -> str:
    if value is None:
        return ""
    parsed = float(value)
    if parsed.is_integer():
        return str(int(parsed))
    return f"{parsed:.1f}".rstrip("0").rstrip(".")


def wmo_label_zh(code: int | None) -> str:
    if code is None:
        return "天气未知"
    return WMO_WEATHER_ZH.get(code, f"天气代码 {code}")


def parse_iso_date(value: str, field: str = "date") -> date:
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise OpenMeteoError(f"invalid {field} {value!r}; expected YYYY-MM-DD") from exc


def parse_reference_date(retrieved_at: str | None) -> date:
    if not retrieved_at:
        return date.today()
    raw = str(retrieved_at).strip()
    if len(raw) >= 10:
        try:
            return date.fromisoformat(raw[:10])
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
    except ValueError as exc:
        raise OpenMeteoError(f"invalid --retrieved-at timestamp {retrieved_at!r}") from exc


def resolve_target_dates(
    *,
    single_date: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[str]:
    if single_date and (start_date or end_date):
        raise OpenMeteoError("specify either --date or --start-date/--end-date, not both")
    if single_date:
        return [parse_iso_date(single_date, "--date").isoformat()]
    if start_date or end_date:
        if not start_date or not end_date:
            raise OpenMeteoError("--start-date and --end-date must be provided together")
        start = parse_iso_date(start_date, "--start-date")
        end = parse_iso_date(end_date, "--end-date")
        if end < start:
            raise OpenMeteoError("--end-date must be on or after --start-date")
        span = (end - start).days + 1
        return [(start + timedelta(days=offset)).isoformat() for offset in range(span)]
    return []


def build_geocode_url(
    location: str,
    *,
    lang: str = "zh",
    count: int = 5,
    country_code: str | None = None,
) -> str:
    query = location.strip()
    if not query:
        raise OpenMeteoError("location query must not be empty")
    params: dict[str, Any] = {
        "name": query,
        "count": max(1, count),
        "language": lang,
        "format": "json",
    }
    if country_code:
        params["countryCode"] = country_code.strip().upper()
    return f"{GEOCODING_API_URL}?{urllib.parse.urlencode(params)}"


def build_forecast_url(
    latitude: float,
    longitude: float,
    *,
    forecast_days: int = FORECAST_MAX_DAYS,
    tz: str = "auto",
) -> str:
    params = {
        "latitude": f"{latitude:.5f}".rstrip("0").rstrip("."),
        "longitude": f"{longitude:.5f}".rstrip("0").rstrip("."),
        "daily": ",".join(FORECAST_DAILY_FIELDS),
        "forecast_days": min(max(1, forecast_days), FORECAST_MAX_DAYS),
        "timezone": tz or "auto",
    }
    return f"{FORECAST_API_URL}?{urllib.parse.urlencode(params)}"


def build_archive_url(
    latitude: float,
    longitude: float,
    *,
    start_date: str,
    end_date: str,
    tz: str = "auto",
) -> str:
    params = {
        "latitude": f"{latitude:.5f}".rstrip("0").rstrip("."),
        "longitude": f"{longitude:.5f}".rstrip("0").rstrip("."),
        "start_date": start_date,
        "end_date": end_date,
        "daily": ",".join(ARCHIVE_DAILY_FIELDS),
        "timezone": tz or "auto",
    }
    return f"{ARCHIVE_API_URL}?{urllib.parse.urlencode(params)}"


def fetch_json(url: str, timeout: float = 12.0) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "travel-master-open-meteo/2.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read().decode("utf-8")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise OpenMeteoError(f"failed to fetch Open-Meteo response: {exc}") from exc
    return _parse_json_object(payload, label=url)


def load_json(path: str) -> dict[str, Any]:
    file_path = Path(path)
    try:
        text = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise OpenMeteoError(f"failed to read input file {path}: {exc}") from exc
    return _parse_json_object(text, label=path)


def _parse_json_object(text: str, *, label: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise OpenMeteoError(f"{label} did not contain valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise OpenMeteoError(f"{label} did not contain a JSON object")
    if data.get("error") is True:
        reason = data.get("reason") or "Open-Meteo returned an error response"
        raise OpenMeteoError(f"Open-Meteo API error: {reason}")
    return data


def _normalize_geocode_item(item: dict[str, Any], *, lang: str = "zh") -> dict[str, Any]:
    name = str(item.get("name") or "").strip()
    lat = to_float(item.get("latitude"))
    lon = to_float(item.get("longitude"))
    if not name or lat is None or lon is None:
        raise OpenMeteoError("Open-Meteo geocoding item missing name, latitude, or longitude")
    jurisdiction = str(item.get("country_code") or "").strip().upper() or None
    place: dict[str, Any] = {
        "name_zh": name,
        "jurisdiction": jurisdiction,
        "timezone": str(item.get("timezone") or "").strip() or None,
        "coords": {"lat": lat, "lon": lon},
    }
    if item.get("admin1"):
        place["admin1"] = str(item["admin1"])
    if item.get("country"):
        place["country"] = str(item["country"])
    if item.get("elevation") is not None:
        place["elevation_m"] = to_float(item.get("elevation"))
    if item.get("id") is not None:
        place["geoname_id"] = item["id"]
    if item.get("local_name"):
        place["local_name"] = str(item["local_name"]).strip()
    elif jurisdiction and jurisdiction != "CN" and (not str(lang or "").lower().startswith("zh") or name.isascii()):
        place["local_name"] = name
    return place


def normalize_geocode(
    data: dict[str, Any],
    location: str,
    *,
    lang: str = "zh",
    count: int = 5,
    country_code: str | None = None,
    retrieved_at: str | None = None,
) -> dict[str, Any]:
    raw_results = data.get("results")
    if not isinstance(raw_results, list) or not raw_results:
        raise OpenMeteoError(f"Open-Meteo geocoding returned no results for {location!r}")

    filtered = [item for item in raw_results if isinstance(item, dict)]
    if country_code:
        target_cc = country_code.strip().upper()
        filtered = [
            item for item in filtered if str(item.get("country_code") or "").strip().upper() == target_cc
        ]
    if not filtered:
        raise OpenMeteoError(
            f"Open-Meteo geocoding returned no results matching country_code={country_code!r} for {location!r}"
        )

    places = [_normalize_geocode_item(item, lang=lang) for item in filtered]
    top = places[0]
    retrieved = retrieved_at or datetime.now().astimezone().isoformat(timespec="seconds")
    loc_slug = slug(location)
    url = build_geocode_url(location, lang=lang, count=count, country_code=country_code)
    source = {
        "id": f"src-open-meteo-geocode-{loc_slug}",
        "provider": PROVIDER_NAME,
        "provider_id": PROVIDER_ID,
        "label": f"Open-Meteo 地名地理编码：{location}",
        "retrieved_at": retrieved,
        "attribution": OPEN_METEO_ATTRIBUTION,
        "url": url,
        "details": (
            f"匹配 {top['name_zh']}"
            f"（{top.get('admin1') or top.get('country') or top.get('jurisdiction') or ''}，"
            f"{top['coords']['lat']}, {top['coords']['lon']}，时区 {top.get('timezone') or 'unknown'}）；"
            f"{OPEN_METEO_ATTRIBUTION}"
        ),
    }
    return {
        "mode": "geocode",
        "query": location,
        "place": top,
        "results": places,
        "source": source,
        "sources": [source],
        "warnings": [],
    }


def _daily_series(daily: dict[str, Any], *keys: str) -> list[Any] | None:
    for key in keys:
        value = daily.get(key)
        if isinstance(value, list):
            return value
    return None


def _extract_daily_rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    daily = data.get("daily")
    if not isinstance(daily, dict):
        raise OpenMeteoError("Open-Meteo response missing 'daily' object")
    times = daily.get("time")
    if not isinstance(times, list) or not times:
        raise OpenMeteoError("Open-Meteo response 'daily.time' is empty or missing")

    codes = _daily_series(daily, "weather_code", "weathercode")
    t_max = _daily_series(daily, "temperature_2m_max")
    t_min = _daily_series(daily, "temperature_2m_min")
    precip_sum = _daily_series(daily, "precipitation_sum")
    precip_prob = _daily_series(daily, "precipitation_probability_max")
    wind_max = _daily_series(daily, "wind_speed_10m_max", "windspeed_10m_max")
    uv_max = _daily_series(daily, "uv_index_max")

    count = len(times)
    for name, series in (
        ("weather_code", codes),
        ("temperature_2m_max", t_max),
        ("temperature_2m_min", t_min),
        ("precipitation_sum", precip_sum),
        ("precipitation_probability_max", precip_prob),
        ("wind_speed_10m_max", wind_max),
        ("uv_index_max", uv_max),
    ):
        if series is not None and len(series) != count:
            raise OpenMeteoError(
                f"Open-Meteo daily.{name} length ({len(series)}) does not match daily.time length ({count})"
            )

    rows: list[dict[str, Any]] = []
    for idx, raw_date in enumerate(times):
        date_str = parse_iso_date(str(raw_date), f"daily.time[{idx}]").isoformat()
        rows.append(
            {
                "date": date_str,
                "weather_code": to_int(codes[idx]) if codes is not None else None,
                "min_temp_c": to_float(t_min[idx]) if t_min is not None else None,
                "max_temp_c": to_float(t_max[idx]) if t_max is not None else None,
                "precip_mm": to_float(precip_sum[idx]) if precip_sum is not None else None,
                "precip_probability_percent": to_float(precip_prob[idx]) if precip_prob is not None else None,
                "wind_speed_max_kmh": to_float(wind_max[idx]) if wind_max is not None else None,
                "uv_index_max": to_float(uv_max[idx]) if uv_max is not None else None,
            }
        )
    return rows


def _summarize_exact_day(row: dict[str, Any]) -> str:
    condition = wmo_label_zh(row.get("weather_code"))
    parts = [condition]
    min_t = row.get("min_temp_c")
    max_t = row.get("max_temp_c")
    if min_t is not None and max_t is not None:
        parts.append(f"{fmt_num(min_t)}-{fmt_num(max_t)}°C")
    elif max_t is not None:
        parts.append(f"最高 {fmt_num(max_t)}°C")
    elif min_t is not None:
        parts.append(f"最低 {fmt_num(min_t)}°C")

    if row.get("precip_probability_percent") is not None:
        parts.append(f"降水概率 {fmt_num(row['precip_probability_percent'])}%")
    if row.get("precip_mm") is not None:
        parts.append(f"降水量 {fmt_num(row['precip_mm'])} mm")
    if row.get("wind_speed_max_kmh") is not None:
        parts.append(f"最大风速 {fmt_num(row['wind_speed_max_kmh'])} km/h")
    if row.get("uv_index_max") is not None:
        parts.append(f"紫外线指数 {fmt_num(row['uv_index_max'])}")
    return "，".join(parts)


def normalize_forecast(
    data: dict[str, Any],
    location: str,
    *,
    target_dates: list[str] | None = None,
    retrieved_at: str | None = None,
    place: dict[str, Any] | None = None,
    tz: str = "auto",
) -> dict[str, Any]:
    rows = _extract_daily_rows(data)
    if len(rows) > FORECAST_MAX_DAYS:
        raise OpenMeteoError(
            f"Open-Meteo forecast payload has {len(rows)} days, exceeding the {FORECAST_MAX_DAYS}-day forecast window"
        )

    rows_by_date = {row["date"]: row for row in rows}
    if not target_dates:
        selected_dates = [rows[0]["date"]]
    else:
        if len(target_dates) > FORECAST_MAX_DAYS:
            raise OpenMeteoError(
                f"requested forecast range spans {len(target_dates)} days, exceeding the {FORECAST_MAX_DAYS}-day forecast window"
            )
        missing = [d for d in target_dates if d not in rows_by_date]
        if missing:
            available = f"{rows[0]['date']}..{rows[-1]['date']}"
            raise OpenMeteoError(
                f"requested date(s) {', '.join(missing)} not covered by Open-Meteo 16-day forecast (available: {available})"
            )
        selected_dates = list(target_dates)

    lat = to_float(data.get("latitude"))
    lon = to_float(data.get("longitude"))
    if lat is None and place:
        lat = to_float((place.get("coords") or {}).get("lat"))
    if lon is None and place:
        lon = to_float((place.get("coords") or {}).get("lon"))
    resolved_tz = str(data.get("timezone") or (place or {}).get("timezone") or tz or "auto")

    retrieved = retrieved_at or datetime.now().astimezone().isoformat(timespec="seconds")
    loc_slug = slug(location)
    date_tag = selected_dates[0] if len(selected_dates) == 1 else f"{selected_dates[0]}-to-{selected_dates[-1]}"
    source_id = f"src-open-meteo-weather-{loc_slug}-{date_tag}"
    url = (
        build_forecast_url(lat, lon, forecast_days=FORECAST_MAX_DAYS, tz=resolved_tz)
        if lat is not None and lon is not None
        else FORECAST_API_URL
    )

    daily_weather: list[dict[str, Any]] = []
    for day_date in selected_dates:
        row = rows_by_date[day_date]
        if row.get("min_temp_c") is None and row.get("max_temp_c") is None and row.get("weather_code") is None:
            raise OpenMeteoError(f"Open-Meteo forecast entry for {day_date} has no weather metrics")
        summary = _summarize_exact_day(row)
        weather_obj = {
            "id": f"weather-{loc_slug}-{day_date}",
            "city": location,
            "date": day_date,
            "forecast_date": day_date,
            "coverage_status": "exact",
            "summary": summary,
            "source_id": source_id,
            "details": {
                "weather_code": row["weather_code"],
                "condition": wmo_label_zh(row["weather_code"]),
                "min_temp_c": row["min_temp_c"],
                "max_temp_c": row["max_temp_c"],
                "precip_probability_percent": row["precip_probability_percent"],
                "precip_mm": row["precip_mm"],
                "wind_speed_max_kmh": row["wind_speed_max_kmh"],
                "uv_index_max": row["uv_index_max"],
                "timezone": resolved_tz,
                "latitude": lat,
                "longitude": lon,
            },
        }
        daily_weather.append(weather_obj)

    if len(selected_dates) == 1:
        label = f"Open-Meteo 天气预报：{location} {selected_dates[0]}"
        details_body = daily_weather[0]["summary"]
    else:
        label = f"Open-Meteo 天气预报：{location} {selected_dates[0]} 至 {selected_dates[-1]}"
        details_body = f"覆盖 {len(selected_dates)} 日精确预报（{selected_dates[0]} 至 {selected_dates[-1]}）"

    source: dict[str, Any] = {
        "id": source_id,
        "provider": PROVIDER_NAME,
        "provider_id": PROVIDER_ID,
        "label": label,
        "retrieved_at": retrieved,
        "covered_dates": selected_dates,
        "coverage_status": "exact",
        "attribution": OPEN_METEO_ATTRIBUTION,
        "url": url,
        "details": f"{details_body}；{OPEN_METEO_ATTRIBUTION}",
    }
    if len(selected_dates) == 1:
        source["forecast_date"] = selected_dates[0]

    result: dict[str, Any] = {
        "mode": "forecast",
        "location": location,
        "dates": selected_dates,
        "daily_weather": daily_weather,
        "source": source,
        "sources": [source],
        "warnings": [],
    }
    if len(selected_dates) == 1:
        result["date"] = selected_dates[0]
        result["weather"] = daily_weather[0]
    if place is not None:
        result["place"] = place
    return result


def _mean_rounded(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 1)


def _historical_samples_for_date(rows: list[dict[str, Any]], target: date) -> list[dict[str, Any]]:
    matched = [
        row
        for row in rows
        if (row_date := date.fromisoformat(row["date"])).year < target.year
        and (row_date.month, row_date.day) == (target.month, target.day)
    ]
    if not matched and (target.month, target.day) == (2, 29):
        matched = [
            row
            for row in rows
            if (row_date := date.fromisoformat(row["date"])).year < target.year
            and (row_date.month, row_date.day) == (2, 28)
        ]
    return sorted(matched, key=lambda item: item["date"])


def normalize_historical_climate(
    data: dict[str, Any],
    location: str,
    *,
    target_dates: list[str],
    retrieved_at: str | None = None,
    place: dict[str, Any] | None = None,
    tz: str = "auto",
) -> dict[str, Any]:
    if not target_dates:
        raise OpenMeteoError("historical_climate mode requires --date or --start-date/--end-date")

    rows = _extract_daily_rows(data)
    lat = to_float(data.get("latitude"))
    lon = to_float(data.get("longitude"))
    if lat is None and place:
        lat = to_float((place.get("coords") or {}).get("lat"))
    if lon is None and place:
        lon = to_float((place.get("coords") or {}).get("lon"))
    resolved_tz = str(data.get("timezone") or (place or {}).get("timezone") or tz or "auto")

    retrieved = retrieved_at or datetime.now().astimezone().isoformat(timespec="seconds")
    loc_slug = slug(location)
    date_tag = target_dates[0] if len(target_dates) == 1 else f"{target_dates[0]}-to-{target_dates[-1]}"
    source_id = f"src-open-meteo-climate-{loc_slug}-{date_tag}"

    archive_start = min(row["date"] for row in rows)
    archive_end = max(row["date"] for row in rows)
    url = (
        build_archive_url(lat, lon, start_date=archive_start, end_date=archive_end, tz=resolved_tz)
        if lat is not None and lon is not None
        else ARCHIVE_API_URL
    )

    daily_weather: list[dict[str, Any]] = []
    all_sample_years: set[int] = set()

    for day_date in target_dates:
        target = parse_iso_date(day_date, "target_date")
        samples = _historical_samples_for_date(rows, target)
        if not samples:
            raise OpenMeteoError(
                f"no ERA5 historical climate records prior to {target.year} matching {target.strftime('%m-%d')} "
                f"for requested date {day_date}"
            )

        sample_years = sorted({date.fromisoformat(item["date"]).year for item in samples})
        all_sample_years.update(sample_years)

        min_vals = [item["min_temp_c"] for item in samples if item.get("min_temp_c") is not None]
        max_vals = [item["max_temp_c"] for item in samples if item.get("max_temp_c") is not None]
        precip_vals = [item["precip_mm"] for item in samples if item.get("precip_mm") is not None]
        wind_vals = [item["wind_speed_max_kmh"] for item in samples if item.get("wind_speed_max_kmh") is not None]
        code_vals = [item["weather_code"] for item in samples if item.get("weather_code") is not None]

        if not min_vals and not max_vals and not code_vals:
            raise OpenMeteoError(f"ERA5 historical samples for {day_date} contain no valid weather metrics")

        avg_min = _mean_rounded(min_vals)
        avg_max = _mean_rounded(max_vals)
        avg_precip = _mean_rounded(precip_vals)
        avg_wind = _mean_rounded(wind_vals)
        rainy_ratio = (
            round(100.0 * sum(1 for val in precip_vals if val >= RAINY_DAY_THRESHOLD_MM) / len(precip_vals), 1)
            if precip_vals
            else None
        )

        dominant_code: int | None = None
        if code_vals:
            counts = Counter(code_vals)
            dominant_code = min(counts.keys(), key=lambda code: (-counts[code], code))
        dominant_cond = wmo_label_zh(dominant_code)

        year_span = (
            f"{sample_years[0]}-{sample_years[-1]}年"
            if len(sample_years) > 1
            else f"{sample_years[0]}年"
        )
        summary_parts = [f"{HISTORICAL_CLIMATE_DISCLAIMER}（{year_span}ERA5）：常见{dominant_cond}"]
        if avg_min is not None and avg_max is not None:
            summary_parts.append(f"历年均温 {fmt_num(avg_min)}-{fmt_num(avg_max)}°C")
        if avg_precip is not None:
            precip_text = f"日均降水量 {fmt_num(avg_precip)} mm"
            if rainy_ratio is not None:
                precip_text += f"（降水年份占比 {fmt_num(rainy_ratio)}%）"
            summary_parts.append(precip_text)
        if avg_wind is not None:
            summary_parts.append(f"平均最大风速 {fmt_num(avg_wind)} km/h")
        summary = "，".join(summary_parts)

        weather_obj = {
            "id": f"weather-{loc_slug}-{day_date}",
            "city": location,
            "date": day_date,
            "forecast_date": day_date,
            "coverage_status": "historical_climate",
            "disclaimer": HISTORICAL_CLIMATE_DISCLAIMER,
            "summary": summary,
            "source_id": source_id,
            "details": {
                "is_historical_baseline": True,
                "disclaimer": HISTORICAL_CLIMATE_DISCLAIMER,
                "dominant_weather_code": dominant_code,
                "condition": dominant_cond,
                "sample_years": sample_years,
                "sample_count": len(samples),
                "min_temp_c": avg_min,
                "max_temp_c": avg_max,
                "min_temp_c_range": [min(min_vals), max(min_vals)] if min_vals else None,
                "max_temp_c_range": [min(max_vals), max(max_vals)] if max_vals else None,
                "precip_mm": avg_precip,
                "rainy_day_ratio_percent": rainy_ratio,
                "wind_speed_max_kmh": avg_wind,
                "timezone": resolved_tz,
                "latitude": lat,
                "longitude": lon,
            },
        }
        daily_weather.append(weather_obj)

    sorted_years = sorted(all_sample_years)
    span_label = (
        f"{sorted_years[0]}-{sorted_years[-1]} 年（{len(sorted_years)} 年）"
        if len(sorted_years) > 1
        else f"{sorted_years[0]} 年"
    )
    if len(target_dates) == 1:
        label = f"Open-Meteo ERA5 历史同期气候：{location} {target_dates[0]}"
        details_body = daily_weather[0]["summary"]
    else:
        label = f"Open-Meteo ERA5 历史同期气候：{location} {target_dates[0]} 至 {target_dates[-1]}"
        details_body = (
            f"{HISTORICAL_CLIMATE_DISCLAIMER}；基于 {span_label} ERA5 历史同期数据，"
            f"覆盖 {len(target_dates)} 日（{target_dates[0]} 至 {target_dates[-1]}）"
        )

    source: dict[str, Any] = {
        "id": source_id,
        "provider": PROVIDER_NAME,
        "provider_id": PROVIDER_ID,
        "label": label,
        "retrieved_at": retrieved,
        "covered_dates": list(target_dates),
        "coverage_status": "historical_climate",
        "attribution": OPEN_METEO_ATTRIBUTION,
        "url": url,
        "details": f"{details_body}；{OPEN_METEO_ATTRIBUTION}",
    }
    if len(target_dates) == 1:
        source["forecast_date"] = target_dates[0]

    result: dict[str, Any] = {
        "mode": "historical_climate",
        "location": location,
        "dates": list(target_dates),
        "daily_weather": daily_weather,
        "source": source,
        "sources": [source],
        "warnings": [
            {
                "code": "historical_climate_baseline_only",
                "message": HISTORICAL_CLIMATE_DISCLAIMER,
            }
        ],
    }
    if len(target_dates) == 1:
        result["date"] = target_dates[0]
        result["weather"] = daily_weather[0]
    if place is not None:
        result["place"] = place
    return result


def _fetch_live_archive_years(
    latitude: float,
    longitude: float,
    target_dates: list[str],
    *,
    climate_years: int = DEFAULT_CLIMATE_YEARS,
    tz: str = "auto",
    timeout: float = 12.0,
) -> dict[str, Any]:
    parsed_targets = [parse_iso_date(d) for d in target_dates]
    ref_year = min(d.year for d in parsed_targets)
    merged_daily: dict[str, list[Any]] = {
        "time": [],
        "weather_code": [],
        "temperature_2m_max": [],
        "temperature_2m_min": [],
        "precipitation_sum": [],
        "wind_speed_10m_max": [],
    }
    meta: dict[str, Any] = {"latitude": latitude, "longitude": longitude, "timezone": tz}

    start_md = min(parsed_targets)
    end_md = max(parsed_targets)
    span_days = (end_md - start_md).days

    for offset in range(max(1, climate_years), 0, -1):
        hist_year = ref_year - offset
        try:
            hist_start = date(hist_year, start_md.month, start_md.day)
        except ValueError:
            hist_start = date(hist_year, 2, 28)
        hist_end = hist_start + timedelta(days=span_days)
        payload = fetch_json(
            build_archive_url(
                latitude,
                longitude,
                start_date=hist_start.isoformat(),
                end_date=hist_end.isoformat(),
                tz=tz,
            ),
            timeout=timeout,
        )
        meta["latitude"] = payload.get("latitude", latitude)
        meta["longitude"] = payload.get("longitude", longitude)
        meta["timezone"] = payload.get("timezone", tz)
        daily = payload.get("daily") or {}
        times = daily.get("time") or []
        merged_daily["time"].extend(times)
        for field in ARCHIVE_DAILY_FIELDS:
            series = daily.get(field)
            if isinstance(series, list):
                merged_daily[field].extend(series)
            else:
                merged_daily[field].extend([None] * len(times))

    return {**meta, "daily": merged_daily}


def _detect_offline_auto_mode(raw_data: dict[str, Any], target_dates: list[str]) -> str:
    if "daily" not in raw_data and "results" in raw_data:
        return "geocode"
    if not target_dates:
        return "forecast"

    rows = _extract_daily_rows(raw_data)
    available_dates = {row["date"] for row in rows}
    if all(d in available_dates for d in target_dates) and len(rows) <= FORECAST_MAX_DAYS:
        return "forecast"

    parsed_targets = [parse_iso_date(d) for d in target_dates]
    if all(_historical_samples_for_date(rows, target) for target in parsed_targets):
        return "historical_climate"
    return "forecast"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("location", help="Chinese or English city/place name")
    parser.add_argument("--mode", choices=list(VALID_MODES), default="auto")
    parser.add_argument("--date", help="target date YYYY-MM-DD")
    parser.add_argument("--start-date", help="start date YYYY-MM-DD for multi-day query")
    parser.add_argument("--end-date", help="end date YYYY-MM-DD for multi-day query")
    parser.add_argument("--lat", type=float, help="optional latitude override (skips live geocoding)")
    parser.add_argument("--lon", type=float, help="optional longitude override (skips live geocoding)")
    parser.add_argument("--country-code", help="optional ISO-3166-1 alpha-2 country filter for geocoding")
    parser.add_argument("--lang", default="zh", help="geocoding language (default: zh)")
    parser.add_argument("--count", type=int, default=5, help="max geocoding candidates (default: 5)")
    parser.add_argument("--climate-years", type=int, default=DEFAULT_CLIMATE_YEARS, help="prior years for ERA5 climate baseline (default: 5)")
    parser.add_argument("--timezone", default="auto", help="Open-Meteo timezone parameter (default: auto)")
    parser.add_argument("--timeout", type=float, default=12.0)
    parser.add_argument("--input", help="read saved Open-Meteo JSON response instead of network request")
    parser.add_argument("--geocode-input", help="optional saved Open-Meteo geocoding JSON for place metadata")
    parser.add_argument("--retrieved-at", help="override ISO-8601 retrieval timestamp for reproducible tests")
    parser.add_argument("--output", "-o")
    parser.add_argument("--pretty", action="store_true")
    return parser


def _resolve_place_for_weather(args: argparse.Namespace) -> dict[str, Any] | None:
    if args.geocode_input:
        geo = normalize_geocode(
            load_json(args.geocode_input),
            args.location,
            lang=args.lang,
            count=args.count,
            country_code=args.country_code,
            retrieved_at=args.retrieved_at,
        )
        return geo["place"]
    if args.lat is not None and args.lon is not None:
        return {
            "name_zh": args.location,
            "jurisdiction": args.country_code.upper() if args.country_code else None,
            "timezone": None if args.timezone == "auto" else args.timezone,
            "coords": {"lat": args.lat, "lon": args.lon},
        }
    if args.input:
        return None
    geo_data = fetch_json(
        build_geocode_url(
            args.location,
            lang=args.lang,
            count=args.count,
            country_code=args.country_code,
        ),
        timeout=args.timeout,
    )
    geo = normalize_geocode(
        geo_data,
        args.location,
        lang=args.lang,
        count=args.count,
        country_code=args.country_code,
        retrieved_at=args.retrieved_at,
    )
    return geo["place"]


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.mode == "geocode":
            data = (
                load_json(args.input)
                if args.input
                else fetch_json(
                    build_geocode_url(
                        args.location,
                        lang=args.lang,
                        count=args.count,
                        country_code=args.country_code,
                    ),
                    timeout=args.timeout,
                )
            )
            result = normalize_geocode(
                data,
                args.location,
                lang=args.lang,
                count=args.count,
                country_code=args.country_code,
                retrieved_at=args.retrieved_at,
            )
        else:
            target_dates = resolve_target_dates(
                single_date=args.date,
                start_date=args.start_date,
                end_date=args.end_date,
            )
            place = _resolve_place_for_weather(args)
            if args.input:
                raw_data = load_json(args.input)
                resolved_mode = (
                    _detect_offline_auto_mode(raw_data, target_dates)
                    if args.mode == "auto"
                    else args.mode
                )
            else:
                if not place:
                    raise OpenMeteoError("coordinates could not be resolved for Open-Meteo query")
                lat = place["coords"]["lat"]
                lon = place["coords"]["lon"]
                ref_date = parse_reference_date(args.retrieved_at)
                if args.mode == "auto":
                    if not target_dates:
                        resolved_mode = "forecast"
                    else:
                        parsed = [parse_iso_date(d) for d in target_dates]
                        max_ahead = max((d - ref_date).days for d in parsed)
                        if max_ahead < 0:
                            raise OpenMeteoError(
                                "requested date(s) are before reference date; pass --mode historical_climate for climate baseline"
                            )
                        resolved_mode = "historical_climate" if max_ahead >= FORECAST_MAX_DAYS else "forecast"
                else:
                    resolved_mode = args.mode

                if resolved_mode == "forecast":
                    raw_data = fetch_json(
                        build_forecast_url(lat, lon, forecast_days=FORECAST_MAX_DAYS, tz=args.timezone),
                        timeout=args.timeout,
                    )
                else:
                    if not target_dates:
                        raise OpenMeteoError("historical_climate mode requires --date or --start-date/--end-date")
                    raw_data = _fetch_live_archive_years(
                        lat,
                        lon,
                        target_dates,
                        climate_years=args.climate_years,
                        tz=args.timezone,
                        timeout=args.timeout,
                    )

            if resolved_mode == "geocode":
                result = normalize_geocode(
                    raw_data,
                    args.location,
                    lang=args.lang,
                    count=args.count,
                    country_code=args.country_code,
                    retrieved_at=args.retrieved_at,
                )
            elif resolved_mode == "forecast":
                result = normalize_forecast(
                    raw_data,
                    args.location,
                    target_dates=target_dates,
                    retrieved_at=args.retrieved_at,
                    place=place,
                    tz=args.timezone,
                )
            elif resolved_mode == "historical_climate":
                result = normalize_historical_climate(
                    raw_data,
                    args.location,
                    target_dates=target_dates,
                    retrieved_at=args.retrieved_at,
                    place=place,
                    tz=args.timezone,
                )
            else:
                raise OpenMeteoError(f"unsupported mode: {resolved_mode}")
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1

    text = json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None, sort_keys=True)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
