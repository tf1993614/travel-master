# Trip.com Scraper Output Schema (`tripcom_prices.v1`)

`scripts/tripcom_scraper.py` is a deterministic offline snapshot parser (`schema_version: "tripcom_prices.v1"`). It never performs live scraping by default.

## CLI Subcommands

```bash
python3 scripts/tripcom_scraper.py parse \
  --input snapshot.html \
  --kind flight_search \
  --include-flights \
  --retrieved-at "2026-09-25T10:00:00+08:00" \
  --strict --pretty -o tripcom_prices.json

python3 scripts/tripcom_scraper.py validate --input tripcom_prices.json --json
python3 scripts/tripcom_scraper.py live-plan --kind flight --city Sanya --check-in 2026-10-01 --check-out 2026-10-06
```

- `--input`, `--input-dir`, `--snapshot-manifest`: offline snapshot sources.
- `--kind`: `hotel_search` | `hotel_detail` | `flight_search` | `flight_detail`.
- `--include-flights`: required to emit `flights[]`.
- `--retrieved-at`: reproducible ISO-8601 capture timestamp for deterministic runs and tests.
- `--strict`: promote schema `validation_errors` to non-zero failures (`warnings` such as `blocked_page_detected` and `no_structured_price_data_found` are surfaced in `warnings[]` without failing `--strict`).

## Top-Level Output Fields

- `schema_version`: `"tripcom_prices.v1"`.
- `generated_at`: UTC ISO-8601 generation timestamp.
- `query`: optional trip metadata from `--trip`.
- `hotels[]`: normalized hotel price records (`provider`, `name`, `location`, `check_in`, `check_out`, `nights`, `room_name`, `price` with string-decimal `amount`/`currency`/`taxes_included`/`fees_included`/`raw_text`, `rating`, `review_count`, `booking_url`, `source_refs[]`).
- `flights[]`: normalized flight records (emitted when `--include-flights` is passed).
- `sources[]`: snapshot metadata (`source_id`, `path`, `url`, `domain`, `page_type`, `sha256`, `captured_at`).
- `blocked_page_detected`: boolean (`true` if any snapshot triggered `blocked_page_detected`).
- `warnings[]`: structured warnings including `blocked_page_detected` (captcha/login/verification gate) or `no_structured_price_data_found`.
- `validation_errors[]`: schema errors (non-fatal unless `--strict` is set).

## Flight Record v2 Fields (`flights[]`)

Money amounts are always stored as decimal strings (`{"amount": "1280.00", "currency": "CNY"}`) to prevent floating-point drift. Unknown fields remain `null` instead of being fabricated:

```json
{
  "provider": "trip.com",
  "flight_no": "CA1353",
  "airline": "Air China",
  "origin": "PEK",
  "destination": "SYX",
  "depart_time": "08:30",
  "arrive_time": "12:35",
  "cabin": "economy",
  "stops": 0,
  "price": {"amount": "1280.00", "currency": "CNY", "raw_text": "CNY 1280.00"},
  "taxes_included": false,
  "taxes_and_fees": {"amount": "120.00", "currency": "CNY"},
  "checked_baggage": {
    "included": true,
    "allowance": "20kg",
    "extra_fee": null
  },
  "refund_change_policy": {
    "status": "verified",
    "summary": "起飞前4小时外退票扣20%，改签扣10%加差价"
  },
  "booking_url": "https://www.trip.com/flights/sample/ca1353",
  "source_refs": ["src_001"]
}
```

- **`taxes_included` / `taxes_and_fees`**: feeds `cost_compare.py`'s flight tax completeness gate (`taxes_included: null` or `false` without `taxes_and_fees` marks the flight option `incomplete`).
- **`checked_baggage`**: `{included: bool | null, allowance: str | null, extra_fee: Money | null}` — feeds `cost_compare.py`'s checked-baggage gate when `needs_checked_baggage` is `true`.
- **`refund_change_policy`**: `{status: "verified" | "unverified", summary: str | null}` — when `"unverified"`, requires an `unverified_fare_rules` risk disclosure in the **Trip Bundle**.

## Safety Policy (`blocked_page_detected`)

Stop immediately whenever a page triggers `blocked_page_detected` (captcha, slide verification, login, consent, or robot check). Never attempt automated bypass; ask the user to supply a manually saved snapshot or switch to approved keyless/BYOK flight sources (`flyai` / `variflight`).
