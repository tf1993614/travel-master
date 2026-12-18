#!/usr/bin/env python3
"""Fetch and cache keyless multi-currency FX Snapshots for Trip Bundle v2.

Pure Python 3.11+ standard library implementation aligned with ADR-0001 and ADR-0004.
Primary: Frankfurter API v2 (/v2/rates, 132 central banks, full 16-currency coverage).
Fallback 1: ExchangeRate-API Open Access (open.er-api.com/v6/latest/{BASE}).
Optional Fallback 2 (opt-in overseas only): fawazahmed0 currency API.
"""

from __future__ import annotations

import argparse
import email.utils
import json
import os
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from provider_registry import PROVIDER_REGISTRY, required_attribution  # noqa: E402
from trip_bundle_v2 import (  # noqa: E402
    decimal_to_plain_str,
    parse_decimal,
    validate_currency,
)

SCHEMA_VERSION = "fx_snapshot.v2"
CACHE_SCHEMA_VERSION = "fx_cache.v1"
RATE_TYPE = "reference_mid"
REFERENCE_MID_DISCLAIMER = (
    "参考中间汇率，非银行或发卡行实时成交价；仅用于多方案比价换算，"
    "实际消费受发卡行货币转换费、现钞/现汇点差及清算当日汇率影响。"
)

CORE_16_CURRENCIES: tuple[str, ...] = (
    "CNY",
    "HKD",
    "MOP",
    "TWD",
    "VND",
    "JPY",
    "KRW",
    "THB",
    "SGD",
    "MYR",
    "USD",
    "EUR",
    "GBP",
    "AUD",
    "CAD",
    "CHF",
)

FRANKFURTER_V2_RATES_URL = "https://api.frankfurter.dev/v2/rates"
OPEN_ER_API_URL_TEMPLATE = "https://open.er-api.com/v6/latest/{base}"
FAWAZAHMED0_URL_TEMPLATE = (
    "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@{tag}/v1/currencies/{base}.json"
)
FAWAZAHMED0_MIRROR_URL_TEMPLATE = (
    "https://{tag}.currency-api.pages.dev/v1/currencies/{base}.json"
)
VALID_PROVIDERS = ("auto", "frankfurter", "open_er_api", "fawazahmed0")

FetcherFunc = Callable[[str, float], Any]


class FxRatesError(RuntimeError):
    """Raised when FX Snapshot retrieval or parsing fails."""


def parse_iso_date(value: str, field: str = "date") -> str:
    try:
        return date.fromisoformat(str(value).strip()).isoformat()
    except ValueError as exc:
        raise FxRatesError(f"invalid {field} {value!r}; expected YYYY-MM-DD") from exc


def resolve_quotes(base: str, raw_quotes: str | list[str] | tuple[str, ...] | None) -> list[str]:
    base_code = validate_currency(base)
    tokens: list[str] = []
    if raw_quotes is None:
        raw_items = ["core16"]
    elif isinstance(raw_quotes, str):
        raw_items = [part.strip() for part in raw_quotes.split(",") if part.strip()]
    else:
        raw_items = [str(part).strip() for part in raw_quotes if str(part).strip()]

    if not raw_items:
        raise FxRatesError("quotes list must not be empty")

    seen: set[str] = set()
    for item in raw_items:
        if item.lower() == "core16":
            for code in CORE_16_CURRENCIES:
                if code != base_code and code not in seen:
                    seen.add(code)
                    tokens.append(code)
        else:
            code = validate_currency(item)
            if code != base_code and code not in seen:
                seen.add(code)
                tokens.append(code)

    if not tokens:
        raise FxRatesError(f"no target quote currencies remain after excluding base currency {base_code}")
    return tokens


def build_frankfurter_url(
    base: str,
    quotes: list[str],
    *,
    rate_date: str | None = None,
) -> str:
    base_code = validate_currency(base)
    params: dict[str, str] = {
        "base": base_code,
        "quotes": ",".join(quotes),
    }
    if rate_date:
        params["date"] = parse_iso_date(rate_date, "--date")
    return f"{FRANKFURTER_V2_RATES_URL}?{urllib.parse.urlencode(params)}"


def build_open_er_api_url(base: str) -> str:
    base_code = validate_currency(base)
    return OPEN_ER_API_URL_TEMPLATE.format(base=urllib.parse.quote(base_code, safe=""))


def build_fawazahmed0_url(base: str, *, rate_date: str | None = None, mirror: bool = False) -> str:
    base_lower = validate_currency(base).lower()
    tag = parse_iso_date(rate_date, "--date") if rate_date else "latest"
    template = FAWAZAHMED0_MIRROR_URL_TEMPLATE if mirror else FAWAZAHMED0_URL_TEMPLATE
    return template.format(
        tag=urllib.parse.quote(tag, safe=""),
        base=urllib.parse.quote(base_lower, safe=""),
    )


def fetch_json(url: str, timeout: float = 12.0) -> Any:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "travel-master-fx-rates/2.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            text = response.read().decode("utf-8")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise FxRatesError(f"failed to fetch FX rates from {url}: {exc}") from exc
    return _parse_json_payload(text, label=url)


def load_json(path: str) -> Any:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise FxRatesError(f"failed to read input file {path}: {exc}") from exc
    return _parse_json_payload(text, label=path)


def _parse_json_payload(text: str, *, label: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise FxRatesError(f"{label} did not contain valid JSON: {exc}") from exc


def _format_positive_rate(raw_rate: Any, pair_label: str) -> str:
    try:
        dec = parse_decimal(raw_rate, f"rate({pair_label})")
    except ValueError as exc:
        raise FxRatesError(str(exc)) from exc
    if dec <= 0:
        raise FxRatesError(f"FX rate must be positive for {pair_label}, got {raw_rate!r}")
    return decimal_to_plain_str(dec)


def _invert_rate_str(rate_str: str) -> str:
    dec = parse_decimal(rate_str, "rate")
    inv = Decimal("1") / dec
    formatted = f"{inv:.8g}"
    if "e" in formatted.lower():
        formatted = decimal_to_plain_str(Decimal(formatted))
    if "." in formatted:
        formatted = formatted.rstrip("0").rstrip(".")
    return formatted


def parse_frankfurter_payload(
    payload: Any,
    base: str,
) -> dict[str, Any]:
    """Parse Frankfurter /v2/rates JSON array (or defensive object-with-rates map)."""
    base_code = validate_currency(base)
    rates: dict[str, dict[str, str]] = {}

    if isinstance(payload, list):
        if not payload:
            raise FxRatesError("Frankfurter /v2/rates payload is empty")
        for idx, item in enumerate(payload):
            if not isinstance(item, dict):
                raise FxRatesError(f"Frankfurter /v2/rates item[{idx}] must be an object")
            item_base = validate_currency(item.get("base"))
            if item_base != base_code:
                raise FxRatesError(
                    f"Frankfurter item[{idx}] base {item_base!r} does not match requested base {base_code!r}"
                )
            quote_code = validate_currency(item.get("quote"))
            item_date = parse_iso_date(str(item.get("date") or ""), f"item[{idx}].date")
            rate_str = _format_positive_rate(item.get("rate"), f"{base_code}->{quote_code}")
            rates[quote_code] = {"rate": rate_str, "rate_date": item_date}
    elif isinstance(payload, dict) and isinstance(payload.get("rates"), dict):
        if payload.get("base") is not None:
            payload_base = validate_currency(payload.get("base"))
            if payload_base != base_code:
                raise FxRatesError(
                    f"Frankfurter payload base {payload_base!r} does not match requested base {base_code!r}"
                )
        item_date = parse_iso_date(str(payload.get("date") or ""), "date")
        for raw_quote, raw_rate in payload["rates"].items():
            quote_code = validate_currency(raw_quote)
            rate_str = _format_positive_rate(raw_rate, f"{base_code}->{quote_code}")
            rates[quote_code] = {"rate": rate_str, "rate_date": item_date}
    else:
        raise FxRatesError("Frankfurter /v2/rates payload must be a JSON array or an object with 'rates'")

    if not rates:
        raise FxRatesError("Frankfurter /v2/rates payload contained no usable rates")

    latest_date = max(entry["rate_date"] for entry in rates.values())
    return {
        "provider_id": "frankfurter",
        "base": base_code,
        "rate_date": latest_date,
        "rates": rates,
        "time_last_update_utc": None,
        "time_next_update_unix": None,
    }


def _extract_open_er_date(payload: dict[str, Any]) -> str:
    last_unix = payload.get("time_last_update_unix")
    if isinstance(last_unix, (int, float)) and not isinstance(last_unix, bool) and last_unix > 0:
        return datetime.fromtimestamp(int(last_unix), tz=timezone.utc).date().isoformat()
    last_utc = str(payload.get("time_last_update_utc") or "").strip()
    if last_utc:
        try:
            return email.utils.parsedate_to_datetime(last_utc).astimezone(timezone.utc).date().isoformat()
        except (TypeError, ValueError) as exc:
            raise FxRatesError(f"invalid ExchangeRate-API time_last_update_utc {last_utc!r}") from exc
    raise FxRatesError("ExchangeRate-API response missing time_last_update_unix / time_last_update_utc")


def parse_open_er_api_payload(
    payload: Any,
    base: str,
) -> dict[str, Any]:
    """Parse ExchangeRate-API Open Access (/v6/latest/{BASE}) JSON object."""
    base_code = validate_currency(base)
    if not isinstance(payload, dict):
        raise FxRatesError("ExchangeRate-API payload must be a JSON object")
    if payload.get("result") != "success":
        err_type = payload.get("error-type") or payload.get("result") or "unknown"
        raise FxRatesError(f"ExchangeRate-API returned non-success result: {err_type}")

    payload_base = validate_currency(payload.get("base_code"))
    if payload_base != base_code:
        raise FxRatesError(
            f"ExchangeRate-API base_code {payload_base!r} does not match requested base {base_code!r}"
        )

    rate_date = _extract_open_er_date(payload)
    raw_rates = payload.get("rates")
    if not isinstance(raw_rates, dict) or not raw_rates:
        raise FxRatesError("ExchangeRate-API payload missing non-empty 'rates' map")

    rates: dict[str, dict[str, str]] = {}
    for raw_quote, raw_rate in raw_rates.items():
        try:
            quote_code = validate_currency(raw_quote)
        except ValueError:
            continue
        if quote_code == base_code:
            continue
        rate_str = _format_positive_rate(raw_rate, f"{base_code}->{quote_code}")
        rates[quote_code] = {"rate": rate_str, "rate_date": rate_date}

    if not rates:
        raise FxRatesError("ExchangeRate-API payload contained no usable quote rates")

    next_unix_raw = payload.get("time_next_update_unix")
    next_unix = (
        int(next_unix_raw)
        if isinstance(next_unix_raw, (int, float)) and not isinstance(next_unix_raw, bool) and next_unix_raw > 0
        else None
    )
    last_utc = str(payload.get("time_last_update_utc") or "").strip() or None
    return {
        "provider_id": "open_er_api",
        "base": base_code,
        "rate_date": rate_date,
        "rates": rates,
        "time_last_update_utc": last_utc,
        "time_next_update_unix": next_unix,
    }


def parse_fawazahmed0_payload(
    payload: Any,
    base: str,
) -> dict[str, Any]:
    """Parse fawazahmed0 currency-api lowercase JSON payload ({date, <base_lower>: {<quote_lower>: rate}})."""
    base_code = validate_currency(base)
    if not isinstance(payload, dict):
        raise FxRatesError("fawazahmed0 payload must be a JSON object")
    rate_date = parse_iso_date(str(payload.get("date") or ""), "date")
    raw_rates = payload.get(base_code.lower())
    if not isinstance(raw_rates, dict) or not raw_rates:
        raise FxRatesError(f"fawazahmed0 payload missing non-empty '{base_code.lower()}' rate map")

    rates: dict[str, dict[str, str]] = {}
    for raw_quote, raw_rate in raw_rates.items():
        try:
            quote_code = validate_currency(raw_quote)
        except ValueError:
            continue
        if quote_code == base_code:
            continue
        try:
            rate_str = _format_positive_rate(raw_rate, f"{base_code}->{quote_code}")
        except FxRatesError:
            continue
        rates[quote_code] = {"rate": rate_str, "rate_date": rate_date}

    if not rates:
        raise FxRatesError("fawazahmed0 payload contained no usable quote rates")

    return {
        "provider_id": "fawazahmed0",
        "base": base_code,
        "rate_date": rate_date,
        "rates": rates,
        "time_last_update_utc": None,
        "time_next_update_unix": None,
    }


def _build_source_entry(
    *,
    provider_id: str,
    base: str,
    quotes: list[str],
    rate_date: str,
    retrieved_at: str,
    url: str,
    time_last_update_utc: str | None = None,
) -> dict[str, Any]:
    meta = PROVIDER_REGISTRY[provider_id]
    display_name = str(meta["display_name"])
    attr = required_attribution(provider_id)
    source_id = f"src-fx-{provider_id.replace('_', '-')}-{base.lower()}-{rate_date}"
    update_clause = f"，更新时间戳 {time_last_update_utc}" if time_last_update_utc else ""
    details = (
        f"覆盖 {len(quotes)} 个目标币种（基准 {base}，发布日期 {rate_date}{update_clause}）；"
        f"{REFERENCE_MID_DISCLAIMER}"
    )
    if attr:
        details = f"{details}；{attr}"
    source: dict[str, Any] = {
        "id": source_id,
        "provider": display_name,
        "provider_id": provider_id,
        "label": f"{display_name} 参考汇率快照：{base} 基准（{rate_date}）",
        "rate_date": rate_date,
        "retrieved_at": retrieved_at,
        "url": url,
        "details": details,
    }
    if attr:
        source["attribution"] = attr
    return source


def _format_fx_entry(
    *,
    base: str,
    quote_code: str,
    rate_str: str,
    rate_date: str,
    retrieved_at: str,
    source_id: str,
    invert: bool,
) -> dict[str, Any]:
    if invert:
        out_base, out_quote, out_rate = quote_code, base, _invert_rate_str(rate_str)
    else:
        out_base, out_quote, out_rate = base, quote_code, rate_str
    return {
        "base": out_base,
        "quote": out_quote,
        "rate": out_rate,
        "rate_date": rate_date,
        "rate_type": RATE_TYPE,
        "retrieved_at": retrieved_at,
        "source_id": source_id,
        "disclaimer": REFERENCE_MID_DISCLAIMER,
    }


def build_snapshot_output(
    parsed: dict[str, Any],
    *,
    quotes: list[str],
    retrieved_at: str,
    url: str,
    invert: bool = False,
    cache_hit: bool = False,
    cache_date: str | None = None,
    fallback_used: bool = False,
    warnings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    provider_id = str(parsed["provider_id"])
    base = str(parsed["base"])
    rates_map: dict[str, dict[str, str]] = parsed["rates"]

    missing = [code for code in quotes if code not in rates_map]
    if missing:
        raise FxRatesError(
            f"provider {provider_id!r} missing requested quote currency(ies): {', '.join(missing)}"
        )

    selected_dates = [rates_map[code]["rate_date"] for code in quotes]
    rate_date = max(selected_dates) if selected_dates else str(parsed["rate_date"])
    source = _build_source_entry(
        provider_id=provider_id,
        base=base,
        quotes=quotes,
        rate_date=rate_date,
        retrieved_at=retrieved_at,
        url=url,
        time_last_update_utc=parsed.get("time_last_update_utc"),
    )

    fx_rates = [
        _format_fx_entry(
            base=base,
            quote_code=quote_code,
            rate_str=rates_map[quote_code]["rate"],
            rate_date=rates_map[quote_code]["rate_date"],
            retrieved_at=retrieved_at,
            source_id=source["id"],
            invert=invert,
        )
        for quote_code in quotes
    ]

    covered = sorted({base, *quotes})
    return {
        "schema_version": SCHEMA_VERSION,
        "provider_id": provider_id,
        "provider": source["provider"],
        "base": base,
        "quotes": list(quotes),
        "covered_currencies": covered,
        "rate_date": rate_date,
        "retrieved_at": retrieved_at,
        "inverted": invert,
        "cache_hit": cache_hit,
        "cache_key": {
            "provider_id": provider_id,
            "base": base,
            "rate_date": cache_date or rate_date,
        },
        "fallback_used": fallback_used,
        "disclaimer": REFERENCE_MID_DISCLAIMER,
        "fx_rates": fx_rates,
        "source": source,
        "sources": [source],
        "warnings": list(warnings or []),
    }


def _parse_reference_datetime(retrieved_at: str) -> tuple[str, int]:
    raw = str(retrieved_at).strip()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise FxRatesError(f"invalid --retrieved-at timestamp {retrieved_at!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.date().isoformat(), int(dt.timestamp())


def _resolve_cache_dir(
    cache_dir: str | Path | None,
    *,
    no_cache: bool,
    offline_mode: bool,
) -> Path | None:
    if no_cache:
        return None
    if cache_dir is not None and str(cache_dir).strip():
        return Path(cache_dir)
    env_dir = os.environ.get("TRAVEL_MASTER_FX_CACHE_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    if offline_mode:
        return None
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    if xdg:
        return Path(xdg) / "travel-master" / "fx"
    return Path.home() / ".cache" / "travel-master" / "fx"


def _cache_file_path(cache_dir: Path, provider_id: str, base: str, cache_date: str) -> Path:
    return cache_dir / f"{provider_id}_{base}_{cache_date}.json"


def _read_cache_entry(
    cache_dir: Path,
    provider_id: str,
    base: str,
    cache_date: str,
    *,
    required_quotes: list[str],
    ref_unix: int,
) -> tuple[dict[str, Any], str] | None:
    path = _cache_file_path(cache_dir, provider_id, base, cache_date)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or data.get("schema_version") != CACHE_SCHEMA_VERSION:
        return None
    if data.get("provider_id") != provider_id or data.get("base") != base or data.get("cache_date") != cache_date:
        return None

    next_unix = data.get("time_next_update_unix")
    if isinstance(next_unix, (int, float)) and not isinstance(next_unix, bool) and next_unix > 0:
        if ref_unix >= int(next_unix):
            return None

    raw_rates = data.get("rates")
    if not isinstance(raw_rates, dict):
        return None
    clean_rates: dict[str, dict[str, str]] = {}
    for code, entry in raw_rates.items():
        if not isinstance(entry, dict):
            continue
        try:
            q_code = validate_currency(code)
            r_str = _format_positive_rate(entry.get("rate"), f"{base}->{q_code}")
            r_date = parse_iso_date(str(entry.get("rate_date") or ""), "cache.rate_date")
        except (FxRatesError, ValueError):
            continue
        clean_rates[q_code] = {"rate": r_str, "rate_date": r_date}

    if any(code not in clean_rates for code in required_quotes):
        return None

    rate_date = str(data.get("rate_date") or cache_date)
    url = str(data.get("url") or "")
    parsed = {
        "provider_id": provider_id,
        "base": base,
        "rate_date": rate_date,
        "rates": clean_rates,
        "time_last_update_utc": data.get("time_last_update_utc"),
        "time_next_update_unix": int(next_unix) if isinstance(next_unix, (int, float)) and not isinstance(next_unix, bool) and next_unix > 0 else None,
    }
    return parsed, url


def _write_cache_entry(
    cache_dir: Path,
    parsed: dict[str, Any],
    *,
    cache_date: str,
    url: str,
    retrieved_at: str,
) -> None:
    provider_id = str(parsed["provider_id"])
    base = str(parsed["base"])
    path = _cache_file_path(cache_dir, provider_id, base, cache_date)
    cache_dir.mkdir(parents=True, exist_ok=True)

    merged_rates: dict[str, dict[str, str]] = {}
    if path.is_file():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            if (
                isinstance(existing, dict)
                and existing.get("schema_version") == CACHE_SCHEMA_VERSION
                and existing.get("provider_id") == provider_id
                and existing.get("base") == base
                and existing.get("cache_date") == cache_date
                and isinstance(existing.get("rates"), dict)
            ):
                for code, entry in existing["rates"].items():
                    if isinstance(entry, dict) and "rate" in entry and "rate_date" in entry:
                        merged_rates[str(code)] = {
                            "rate": str(entry["rate"]),
                            "rate_date": str(entry["rate_date"]),
                        }
        except (OSError, json.JSONDecodeError):
            pass

    merged_rates.update(parsed["rates"])
    envelope = {
        "schema_version": CACHE_SCHEMA_VERSION,
        "provider_id": provider_id,
        "base": base,
        "cache_date": cache_date,
        "rate_date": str(parsed["rate_date"]),
        "cached_at": retrieved_at,
        "time_last_update_utc": parsed.get("time_last_update_utc"),
        "time_next_update_unix": parsed.get("time_next_update_unix"),
        "url": url,
        "rates": merged_rates,
    }
    payload_text = json.dumps(envelope, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    fd, tmp_name = tempfile.mkstemp(dir=str(cache_dir), prefix=".fx_cache_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload_text)
        os.replace(tmp_name, path)
    except OSError:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


_FX_PROVIDERS: dict[
    str,
    tuple[Callable[[str, list[str], str | None], str], Callable[[Any, str], dict[str, Any]]],
] = {
    "frankfurter": (
        lambda base, quotes, rate_date: build_frankfurter_url(base, quotes, rate_date=rate_date),
        parse_frankfurter_payload,
    ),
    "open_er_api": (
        lambda base, _quotes, _rate_date: build_open_er_api_url(base),
        parse_open_er_api_payload,
    ),
    "fawazahmed0": (
        lambda base, _quotes, rate_date: build_fawazahmed0_url(base, rate_date=rate_date),
        parse_fawazahmed0_payload,
    ),
}


def _provider_entry(
    provider_id: str,
) -> tuple[Callable[[str, list[str], str | None], str], Callable[[Any, str], dict[str, Any]]]:
    entry = _FX_PROVIDERS.get(provider_id)
    if entry is None:
        raise FxRatesError(f"unsupported FX provider: {provider_id!r}")
    return entry


def _provider_url(provider_id: str, base: str, quotes: list[str], *, rate_date: str | None) -> str:
    url_builder, _ = _provider_entry(provider_id)
    return url_builder(base, quotes, rate_date)


def _parse_provider_payload(provider_id: str, payload: Any, base: str) -> dict[str, Any]:
    _, parser = _provider_entry(provider_id)
    return parser(payload, base)


def _build_merged_snapshot_output(
    primary_parsed: dict[str, Any],
    primary_url: str,
    fallback_parsed: dict[str, Any],
    fallback_url: str,
    *,
    quotes: list[str],
    retrieved_at: str,
    warnings: list[dict[str, Any]],
    invert: bool = False,
) -> dict[str, Any]:
    base = str(primary_parsed["base"])
    p_rates: dict[str, dict[str, str]] = primary_parsed["rates"]
    f_rates: dict[str, dict[str, str]] = fallback_parsed["rates"]
    p_quotes = [q for q in quotes if q in p_rates]
    f_quotes = [q for q in quotes if q not in p_rates and q in f_rates]
    missing = [q for q in quotes if q not in p_rates and q not in f_rates]
    if missing:
        raise FxRatesError(f"missing requested quote currency(ies) across fallback chain: {', '.join(missing)}")

    p_date = max(p_rates[q]["rate_date"] for q in p_quotes)
    f_date = max(f_rates[q]["rate_date"] for q in f_quotes)
    p_source = _build_source_entry(
        provider_id=str(primary_parsed["provider_id"]),
        base=base,
        quotes=p_quotes,
        rate_date=p_date,
        retrieved_at=retrieved_at,
        url=primary_url,
        time_last_update_utc=primary_parsed.get("time_last_update_utc"),
    )
    f_source = _build_source_entry(
        provider_id=str(fallback_parsed["provider_id"]),
        base=base,
        quotes=f_quotes,
        rate_date=f_date,
        retrieved_at=retrieved_at,
        url=fallback_url,
        time_last_update_utc=fallback_parsed.get("time_last_update_utc"),
    )

    fx_rates: list[dict[str, Any]] = []
    for quote_code in quotes:
        if quote_code in p_rates:
            entry = p_rates[quote_code]
            sid = p_source["id"]
        else:
            entry = f_rates[quote_code]
            sid = f_source["id"]
        fx_rates.append(
            _format_fx_entry(
                base=base,
                quote_code=quote_code,
                rate_str=entry["rate"],
                rate_date=entry["rate_date"],
                retrieved_at=retrieved_at,
                source_id=sid,
                invert=invert,
            )
        )

    rate_date = max(p_date, f_date)
    return {
        "schema_version": SCHEMA_VERSION,
        "provider_id": str(fallback_parsed["provider_id"]),
        "provider": f_source["provider"],
        "base": base,
        "quotes": list(quotes),
        "covered_currencies": sorted({base, *quotes}),
        "rate_date": rate_date,
        "retrieved_at": retrieved_at,
        "inverted": invert,
        "cache_hit": False,
        "cache_key": {
            "provider_id": str(fallback_parsed["provider_id"]),
            "base": base,
            "rate_date": rate_date,
        },
        "fallback_used": True,
        "disclaimer": REFERENCE_MID_DISCLAIMER,
        "fx_rates": fx_rates,
        "source": f_source,
        "sources": [p_source, f_source],
        "warnings": list(warnings),
    }


def _load_one_provider(
    provider_id: str,
    *,
    base: str,
    quotes: list[str],
    rate_date: str | None,
    cache_date: str,
    ref_unix: int,
    retrieved_at: str,
    input_path: str | None,
    offline_mode: bool,
    cache_dir: Path | None,
    timeout: float,
    fetcher: FetcherFunc,
) -> tuple[dict[str, Any], str, bool]:
    default_url = _provider_url(provider_id, base, quotes, rate_date=rate_date)
    if cache_dir is not None:
        cached = _read_cache_entry(
            cache_dir,
            provider_id,
            base,
            cache_date,
            required_quotes=quotes,
            ref_unix=ref_unix,
        )
        if cached is not None:
            parsed_cached, cached_url = cached
            return parsed_cached, cached_url or default_url, True

    used_url = default_url
    if input_path is not None:
        raw = load_json(input_path)
    elif offline_mode:
        raise FxRatesError(
            f"offline mode (--input) does not allow live fallback to {provider_id!r} without a fallback input file"
        )
    else:
        try:
            raw = fetcher(default_url, timeout)
        except FxRatesError:
            if provider_id != "fawazahmed0":
                raise
            used_url = build_fawazahmed0_url(base, rate_date=rate_date, mirror=True)
            raw = fetcher(used_url, timeout)
    parsed = _parse_provider_payload(provider_id, raw, base)
    if cache_dir is not None:
        _write_cache_entry(
            cache_dir,
            parsed,
            cache_date=cache_date,
            url=used_url,
            retrieved_at=retrieved_at,
        )
    return parsed, used_url, False


def fetch_fx_snapshot(
    *,
    base: str = "CNY",
    quotes: str | list[str] | tuple[str, ...] | None = "core16",
    provider: str = "auto",
    rate_date: str | None = None,
    invert: bool = False,
    input_path: str | None = None,
    fallback_input_path: str | None = None,
    overseas_fallback_input_path: str | None = None,
    enable_overseas_fallback: bool = False,
    retrieved_at: str | None = None,
    cache_dir: str | Path | None = None,
    no_cache: bool = False,
    timeout: float = 12.0,
    fetcher: FetcherFunc | None = None,
) -> dict[str, Any]:
    """Fetch or parse a canonical Trip Bundle v2 FX Snapshot with deterministic failover & daily cache."""
    base_code = validate_currency(base)
    quote_list = resolve_quotes(base_code, quotes)
    if provider not in VALID_PROVIDERS:
        raise FxRatesError(f"unsupported provider {provider!r}; expected one of {VALID_PROVIDERS}")
    normalized_date = parse_iso_date(rate_date, "--date") if rate_date else None
    retrieved = retrieved_at or datetime.now().astimezone().isoformat(timespec="seconds")
    ref_date, ref_unix = _parse_reference_datetime(retrieved)
    lookup_date = normalized_date or ref_date
    fetch_fn = fetcher or fetch_json
    offline_mode = input_path is not None
    resolved_cache_dir = _resolve_cache_dir(cache_dir, no_cache=no_cache, offline_mode=offline_mode)

    if provider != "auto":
        parsed, url, cache_hit = _load_one_provider(
            provider,
            base=base_code,
            quotes=quote_list,
            rate_date=normalized_date,
            cache_date=lookup_date,
            ref_unix=ref_unix,
            retrieved_at=retrieved,
            input_path=input_path,
            offline_mode=offline_mode,
            cache_dir=resolved_cache_dir,
            timeout=timeout,
            fetcher=fetch_fn,
        )
        return build_snapshot_output(
            parsed,
            quotes=quote_list,
            retrieved_at=retrieved,
            url=url,
            invert=invert,
            cache_hit=cache_hit,
            cache_date=lookup_date,
            fallback_used=False,
        )

    # Auto failover chain: frankfurter -> open_er_api (-> optional fawazahmed0 when opted in)
    chain: list[str] = ["frankfurter", "open_er_api"]
    if enable_overseas_fallback or overseas_fallback_input_path is not None:
        chain.append("fawazahmed0")

    provider_inputs: dict[str, str | None] = {
        "frankfurter": input_path,
        "open_er_api": fallback_input_path,
        "fawazahmed0": overseas_fallback_input_path,
    }
    warnings: list[dict[str, Any]] = []
    errors: list[str] = []
    primary_partial: tuple[dict[str, Any], str] | None = None

    for idx, pid in enumerate(chain):
        next_pid = chain[idx + 1] if idx + 1 < len(chain) else None
        try:
            parsed, url, cache_hit = _load_one_provider(
                pid,
                base=base_code,
                quotes=quote_list,
                rate_date=normalized_date,
                cache_date=lookup_date,
                ref_unix=ref_unix,
                retrieved_at=retrieved,
                input_path=provider_inputs[pid],
                offline_mode=offline_mode,
                cache_dir=resolved_cache_dir,
                timeout=timeout,
                fetcher=fetch_fn,
            )
        except FxRatesError as exc:
            errors.append(f"{pid}: {exc}")
            if next_pid is not None:
                warnings.append(
                    {
                        "code": "fx_primary_fallback" if idx == 0 else "fx_secondary_fallback",
                        "provider": pid,
                        "fallback_provider": next_pid,
                        "message": f"汇率源 {pid} 不可用（{exc}），自动切入备源 {next_pid}。",
                    }
                )
            continue

        missing = [code for code in quote_list if code not in parsed["rates"]]
        if not missing:
            return build_snapshot_output(
                parsed,
                quotes=quote_list,
                retrieved_at=retrieved,
                url=url,
                invert=invert,
                cache_hit=cache_hit,
                cache_date=lookup_date,
                fallback_used=idx > 0,
                warnings=warnings,
            )

        errors.append(f"{pid}: missing requested quote currency(ies): {', '.join(missing)}")
        if primary_partial is None:
            primary_partial = (parsed, url)
        else:
            p_parsed, p_url = primary_partial
            union_missing = [
                code
                for code in quote_list
                if code not in p_parsed["rates"] and code not in parsed["rates"]
            ]
            if not union_missing:
                return _build_merged_snapshot_output(
                    p_parsed,
                    p_url,
                    parsed,
                    url,
                    quotes=quote_list,
                    retrieved_at=retrieved,
                    warnings=warnings,
                    invert=invert,
                )

        if next_pid is not None:
            warnings.append(
                {
                    "code": "fx_primary_fallback" if idx == 0 else "fx_secondary_fallback",
                    "provider": pid,
                    "fallback_provider": next_pid,
                    "missing_quotes": missing,
                    "message": (
                        f"汇率源 {pid} 缺失目标币种 {', '.join(missing)}，自动切入备源 {next_pid}。"
                    ),
                }
            )

    raise FxRatesError("; ".join(errors) if errors else "all FX providers failed")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="CNY", help="ISO-4217 base currency (default: CNY)")
    parser.add_argument(
        "--quotes",
        default="core16",
        help="comma-separated ISO-4217 quote currencies or 'core16' (default: core16)",
    )
    parser.add_argument("--provider", choices=list(VALID_PROVIDERS), default="auto")
    parser.add_argument(
        "--enable-overseas-fallback",
        action="store_true",
        help="opt-in to fawazahmed0 as tier-3 fallback in auto mode (overseas network only; off by default)",
    )
    parser.add_argument("--date", help="optional target rate date YYYY-MM-DD")
    parser.add_argument(
        "--invert",
        action="store_true",
        help="emit inverted quote->base rates instead of exact upstream base->quote rates",
    )
    parser.add_argument("--input", help="offline primary raw JSON response path (zero network calls)")
    parser.add_argument(
        "--fallback-input",
        help="offline ExchangeRate-API fallback raw JSON response path (for offline failover testing)",
    )
    parser.add_argument(
        "--overseas-fallback-input",
        help="optional offline fawazahmed0 tier-3 fallback JSON response path",
    )
    parser.add_argument("--retrieved-at", help="override ISO-8601 retrieval timestamp for reproducible output")
    parser.add_argument("--cache-dir", help="explicit isolated cache directory path")
    parser.add_argument("--no-cache", action="store_true", help="disable local daily cache reads and writes")
    parser.add_argument("--timeout", type=float, default=12.0, help="HTTP timeout in seconds (default: 12.0)")
    parser.add_argument("--output", "-o", help="optional output JSON file path")
    parser.add_argument("--pretty", action="store_true", help="pretty-print JSON output")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = fetch_fx_snapshot(
            base=args.base,
            quotes=args.quotes,
            provider=args.provider,
            rate_date=args.date,
            invert=args.invert,
            input_path=args.input,
            fallback_input_path=args.fallback_input,
            overseas_fallback_input_path=args.overseas_fallback_input,
            enable_overseas_fallback=args.enable_overseas_fallback,
            retrieved_at=args.retrieved_at,
            cache_dir=args.cache_dir,
            no_cache=args.no_cache,
            timeout=args.timeout,
        )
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
