#!/usr/bin/env python3
"""Parse Trip.com snapshots into canonical travel-master price JSON."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


SCHEMA_VERSION = "tripcom_prices.v1"
MONEY_RE = re.compile(r"(?P<currency>CNY|RMB|USD|HKD|JPY|EUR|GBP|SGD|AUD|CAD|¥|\$)\s*(?P<amount>[0-9][0-9,]*(?:\.[0-9]{1,2})?)")
BLOCKED_RE = re.compile(r"captcha|verify|verification|security check|login|sign in|验证码|验证|登录", re.I)


class SnapshotParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.scripts: list[dict[str, str]] = []
        self.visible_text: list[str] = []
        self._script_attrs: dict[str, str] | None = None
        self._script_chunks: list[str] = []
        self._hidden_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "script":
            self._script_attrs = {key.lower(): value or "" for key, value in attrs}
            self._script_chunks = []
        elif tag in ("style", "noscript"):
            self._hidden_depth += 1

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "script" and self._script_attrs is not None:
            self.scripts.append({"attrs": json.dumps(self._script_attrs), "text": "".join(self._script_chunks)})
            self._script_attrs = None
            self._script_chunks = []
        elif tag in ("style", "noscript") and self._hidden_depth:
            self._hidden_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._script_attrs is not None:
            self._script_chunks.append(data)
        elif not self._hidden_depth:
            cleaned = " ".join(data.split())
            if cleaned:
                self.visible_text.append(cleaned)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def read_trip(value: str | None) -> dict[str, Any]:
    if not value:
        return {}
    path = Path(value)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return json.loads(value)


def source_id(index: int) -> str:
    return f"src_{index:03d}"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_manifest(path: str | None) -> dict[str, dict[str, Any]]:
    if not path:
        return {}
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {str(item.get("path")): item for item in data if item.get("path")}
    if isinstance(data, dict) and "snapshots" in data:
        return {str(item.get("path")): item for item in data["snapshots"] if item.get("path")}
    if isinstance(data, dict):
        return {str(key): value for key, value in data.items()}
    return {}


def input_paths(args: argparse.Namespace) -> list[Path]:
    paths: list[Path] = []
    if args.input:
        paths.append(Path(args.input))
    if args.input_dir:
        root = Path(args.input_dir)
        paths.extend(sorted(path for path in root.iterdir() if path.suffix.lower() in (".html", ".htm", ".json")))
    if not paths:
        raise ValueError("provide --input or --input-dir")
    return sorted(dict.fromkeys(path.resolve() for path in paths))


def parse_json_maybe(text: str) -> Any | None:
    stripped = text.strip()
    if not stripped:
        return None
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return None


def extract_json_candidates(text: str) -> list[Any]:
    candidates: list[Any] = []
    direct = parse_json_maybe(text)
    if direct is not None:
        candidates.append(direct)
        return candidates

    for match in re.finditer(r"(\{.*?\}|\[.*?\])", text, re.S):
        snippet = match.group(1)
        if not any(token in snippet.lower() for token in ("hotel", "price", "flight", "room")):
            continue
        parsed = parse_json_maybe(snippet)
        if parsed is not None:
            candidates.append(parsed)
    return candidates


def walk(value: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(value, dict):
        found.append(value)
        for child in value.values():
            found.extend(walk(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(walk(child))
    return found


def first_value(data: dict[str, Any], keys: list[str]) -> Any:
    lower = {str(key).lower(): value for key, value in data.items()}
    for key in keys:
        if key.lower() in lower and lower[key.lower()] not in (None, ""):
            return lower[key.lower()]
    return None


def price_from(value: Any) -> tuple[str | None, str | None, str | None]:
    if isinstance(value, dict):
        amount = first_value(value, ["amount", "value", "price", "total", "priceValue"])
        currency = first_value(value, ["currency", "currencyCode"])
        raw = json.dumps(value, ensure_ascii=False)
        if amount is not None:
            return str(amount).replace(",", ""), str(currency or ""), raw
    if isinstance(value, (int, float)):
        return str(value), None, str(value)
    if isinstance(value, str):
        match = MONEY_RE.search(value.replace(",", ""))
        if match:
            currency = match.group("currency")
            currency = {"¥": "CNY", "RMB": "CNY", "$": "USD"}.get(currency, currency)
            return match.group("amount").replace(",", ""), currency, value
        if re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", value.strip()):
            return value.strip(), None, value
    return None, None, None


def normalize_hotel(data: dict[str, Any], source_ref: str, query: dict[str, Any]) -> dict[str, Any] | None:
    name = first_value(data, ["hotelName", "hotel_name", "name", "title"])
    price_value = first_value(data, ["price", "priceValue", "totalPrice", "displayPrice", "rate", "amount", "offers"])
    if isinstance(price_value, list) and price_value:
        price_value = price_value[0]
    amount, currency, raw = price_from(price_value)
    if not name or not amount:
        return None
    return {
        "provider": "trip.com",
        "name": str(name),
        "location": str(first_value(data, ["location", "address", "zone", "city"]) or query.get("destination") or ""),
        "check_in": query.get("check_in") or query.get("start_date"),
        "check_out": query.get("check_out") or query.get("end_date"),
        "nights": query.get("nights"),
        "room_name": first_value(data, ["roomName", "room_name", "room", "bedType"]),
        "price": {
            "amount": amount,
            "currency": currency or query.get("currency"),
            "taxes_included": first_value(data, ["taxesIncluded"]),
            "fees_included": first_value(data, ["feesIncluded"]),
            "raw_text": raw,
        },
        "rating": first_value(data, ["rating", "score", "reviewScore"]),
        "review_count": first_value(data, ["reviewCount", "reviews"]),
        "booking_url": first_value(data, ["url", "bookingUrl", "link"]),
        "source_refs": [source_ref],
    }


def normalize_flight(data: dict[str, Any], source_ref: str, query: dict[str, Any]) -> dict[str, Any] | None:
    flight_no = first_value(data, ["flightNo", "flightNumber", "flight_no", "number"])
    airline = first_value(data, ["airline", "airlineName", "carrier"])
    price_value = first_value(data, ["price", "priceValue", "totalPrice", "fare", "amount"])
    amount, currency, raw = price_from(price_value)
    if not amount or not (flight_no or airline):
        return None
    return {
        "provider": "trip.com",
        "airline": airline,
        "flight_no": flight_no,
        "origin": first_value(data, ["origin", "from", "departureAirport"]) or query.get("origin"),
        "destination": first_value(data, ["destination", "to", "arrivalAirport"]) or query.get("destination"),
        "depart_time": first_value(data, ["departTime", "departureTime", "depart_time"]),
        "arrive_time": first_value(data, ["arriveTime", "arrivalTime", "arrive_time"]),
        "cabin": first_value(data, ["cabin", "seatClass", "class"]),
        "stops": first_value(data, ["stops", "stopCount"]),
        "price": {"amount": amount, "currency": currency or query.get("currency"), "raw_text": raw},
        "booking_url": first_value(data, ["url", "bookingUrl", "link"]),
        "source_refs": [source_ref],
    }


def fallback_records(text: str, source_ref: str, query: dict[str, Any], include_flights: bool) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    hotels = []
    flights = []
    for line in text.splitlines():
        normalized = " ".join(line.split())
        if normalized.lower().startswith("hotel:"):
            parts = [part.strip() for part in normalized.split("|")]
            data = {"name": parts[0].split(":", 1)[1].strip()}
            for part in parts[1:]:
                if ":" not in part:
                    continue
                key, value = part.split(":", 1)
                data[key.strip()] = value.strip()
            price = data.get("PRICE") or data.get("Price") or data.get("price")
            data["price"] = price
            hotel = normalize_hotel(data, source_ref, query)
            if hotel:
                hotels.append(hotel)
        elif include_flights and normalized.lower().startswith("flight:"):
            parts = [part.strip() for part in normalized.split("|")]
            data = {"flightNo": parts[0].split(":", 1)[1].strip()}
            for part in parts[1:]:
                if ":" not in part:
                    continue
                key, value = part.split(":", 1)
                data[key.strip()] = value.strip()
            data["price"] = data.get("PRICE") or data.get("Price") or data.get("price")
            flight = normalize_flight(data, source_ref, query)
            if flight:
                flights.append(flight)
    return hotels, flights


def parse_snapshot(path: Path, source_ref: str, query: dict[str, Any], include_flights: bool) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, str]]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    warnings: list[dict[str, str]] = []
    if BLOCKED_RE.search(text[:10000]):
        warnings.append({"code": "blocked_page_detected", "path": str(path), "message": "captcha/login/verification text detected"})
        return [], [], warnings

    hotels: list[dict[str, Any]] = []
    flights: list[dict[str, Any]] = []
    if path.suffix.lower() == ".json":
        candidates = [json.loads(text)]
        visible = ""
    else:
        parser = SnapshotParser()
        parser.feed(text)
        candidates = []
        for script in parser.scripts:
            script_text = script.get("text", "")
            candidates.extend(extract_json_candidates(script_text))
        visible = "\n".join(parser.visible_text)

    for candidate in candidates:
        for item in walk(candidate):
            hotel = normalize_hotel(item, source_ref, query)
            if hotel:
                hotels.append(hotel)
            if include_flights:
                flight = normalize_flight(item, source_ref, query)
                if flight:
                    flights.append(flight)

    if path.suffix.lower() != ".json":
        fallback_hotels, fallback_flights = fallback_records(visible, source_ref, query, include_flights)
        hotels.extend(fallback_hotels)
        flights.extend(fallback_flights)

    if not hotels and not flights:
        warnings.append({"code": "no_structured_price_data_found", "path": str(path), "message": "no hotel or flight prices found"})
    return dedupe(hotels), dedupe(flights), warnings


def dedupe(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    output = []
    for record in records:
        key = json.dumps(record, ensure_ascii=False, sort_keys=True)
        if key not in seen:
            seen.add(key)
            output.append(record)
    return output


def parse_command(args: argparse.Namespace) -> dict[str, Any]:
    query = read_trip(args.trip)
    manifest = load_manifest(args.snapshot_manifest)
    paths = input_paths(args)
    sources = []
    hotels: list[dict[str, Any]] = []
    flights: list[dict[str, Any]] = []
    warnings: list[dict[str, str]] = []

    for index, path in enumerate(paths, start=1):
        ref = source_id(index)
        meta = manifest.get(str(path)) or manifest.get(path.name) or {}
        parsed = urlparse(str(meta.get("url", "")))
        page_type = meta.get("page_type") or args.kind or ("flight_search" if "flight" in path.name.lower() else "hotel_search")
        sources.append(
            {
                "source_id": ref,
                "path": str(path),
                "url": meta.get("url"),
                "domain": parsed.netloc or None,
                "page_type": page_type,
                "sha256": sha256(path),
                "captured_at": meta.get("captured_at") or now_iso(),
            }
        )
        parsed_hotels, parsed_flights, parsed_warnings = parse_snapshot(
            path,
            ref,
            query,
            args.include_flights,
        )
        hotels.extend(parsed_hotels)
        flights.extend(parsed_flights)
        warnings.extend(parsed_warnings)

    result = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now_iso(),
        "query": query,
        "hotels": dedupe(hotels),
        "flights": dedupe(flights) if args.include_flights else [],
        "sources": sources,
        "warnings": warnings,
    }
    errors = validate_output(result)
    if args.strict and errors:
        raise ValueError("; ".join(errors))
    result["validation_errors"] = errors
    return result


def validate_output(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if data.get("schema_version") != SCHEMA_VERSION:
        errors.append("schema_version is invalid")
    source_ids = {src.get("source_id") for src in data.get("sources", [])}
    for section in ("hotels", "flights"):
        for index, record in enumerate(data.get(section, []), start=1):
            price = record.get("price") or {}
            if not price.get("amount"):
                errors.append(f"{section}[{index}] missing price.amount")
            if not price.get("currency"):
                errors.append(f"{section}[{index}] missing price.currency")
            for ref in record.get("source_refs") or []:
                if ref not in source_ids:
                    errors.append(f"{section}[{index}] has unknown source_ref {ref}")
    return errors


def write_output(data: dict[str, Any], output: str | None, pretty: bool) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2 if pretty else None, sort_keys=True)
    if output:
        Path(output).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)


def live_plan(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "status": "plan_only",
        "message": "Live Trip.com capture requires explicit user approval and must stop on login, captcha, or verification.",
        "kind": args.kind,
        "url": args.url,
        "query": {
            "city": args.city,
            "check_in": args.check_in,
            "check_out": args.check_out,
            "currency": args.currency,
        },
        "recommended_safe_flow": [
            "Use a normal browser session manually.",
            "Save the resulting HTML snapshot.",
            "Run the parse command on the local snapshot.",
        ],
        "grill_checklist": [
            "Confirm Trip.com terms permit the intended access pattern.",
            "Confirm this is personal/manual travel planning, not bulk scraping or resale.",
            "Confirm the user will manually handle login, consent, or captcha without bypass automation.",
            "Confirm exact URLs, dates, destinations, passenger counts, and currency.",
            "Confirm request rate and maximum page count.",
            "Confirm whether prices may be captured only from pages the user opens manually.",
            "Confirm whether geo/location variation is acceptable.",
            "Confirm cookie/session storage location, if any.",
            "Confirm live capture should stop if automation is blocked or verification appears.",
            "Confirm retention policy for saved HTML snapshots.",
        ],
        "approval_artifact_required": True,
    }


def capture_playwright(args: argparse.Namespace) -> int:
    if not args.i_confirm_terms_and_manual_use:
        print(
            "error: live capture is disabled. Re-run only after confirming terms/manual use with --i-confirm-terms-and-manual-use.",
            file=sys.stderr,
        )
        return 1
    print(
        "error: live capture is intentionally not implemented in this standard-library skill package. Save a manual snapshot and use the parse command.",
        file=sys.stderr,
    )
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    parse = sub.add_parser("parse", help="parse local Trip.com snapshots")
    parse.add_argument("--input")
    parse.add_argument("--input-dir")
    parse.add_argument("--snapshot-manifest")
    parse.add_argument("--trip", help="trip query JSON string or path")
    parse.add_argument("--kind", choices=["hotel_search", "hotel_detail", "flight_search", "flight_detail"], help="snapshot page type")
    parse.add_argument("--include-flights", action="store_true")
    parse.add_argument("--strict", action="store_true")
    parse.add_argument("--output", "-o")
    parse.add_argument("--pretty", action="store_true")

    validate_cmd = sub.add_parser("validate", help="validate scraper output JSON")
    validate_cmd.add_argument("--input", required=True)
    validate_cmd.add_argument("--json", action="store_true")

    plan = sub.add_parser("live-plan", help="print a safe plan for optional live capture")
    plan.add_argument("--kind", choices=["hotel", "flight"], required=True)
    plan.add_argument("--url")
    plan.add_argument("--city")
    plan.add_argument("--check-in")
    plan.add_argument("--check-out")
    plan.add_argument("--currency", default="CNY")
    plan.add_argument("--output", "-o")
    plan.add_argument("--pretty", action="store_true")

    capture = sub.add_parser("capture-playwright", help="guarded stub; live capture is not enabled by default")
    capture.add_argument("--url", required=True)
    capture.add_argument("--output", required=True)
    capture.add_argument("--i-confirm-terms-and-manual-use", action="store_true")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == "parse":
            write_output(parse_command(args), args.output, args.pretty)
            return 0
        if args.command == "validate":
            data = json.loads(Path(args.input).read_text(encoding="utf-8"))
            errors = validate_output(data)
            if args.json:
                print(json.dumps({"valid": not errors, "errors": errors}, ensure_ascii=False, indent=2))
            elif errors:
                for error in errors:
                    print(f"error: {error}", file=sys.stderr)
            else:
                print("Trip.com output is valid.")
            return 0 if not errors else 1
        if args.command == "live-plan":
            write_output(live_plan(args), args.output, args.pretty)
            return 0
        if args.command == "capture-playwright":
            return capture_playwright(args)
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
