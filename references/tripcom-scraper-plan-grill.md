# Trip.com Snapshot Parsing, Live-Capture Grill & Safety Gate

Use this file before parsing Trip.com hotel/flight snapshots or discussing any live capture.

## Core Policy: Offline Snapshot First, Zero Anti-Bot Bypass

`scripts/tripcom_scraper.py` is deterministic and **offline-snapshot-first**:

- **Snapshot parsing is always allowed**: parse user-saved Trip.com hotel or flight HTML/JSON snapshots (`__NEXT_DATA__`, JSON-LD, embedded script JSON, or visible `HOTEL:` / `FLIGHT:` lines).
- **v2 Domestic Flight Completeness Support**: when invoked with `--kind flight_search --include-flights` (or `--kind flight_detail --include-flights`), the parser extracts the v2 fields required by `cost_comparison.v2` without inventing missing values:
  - `taxes_included` (`true` / `false` / `null`) and `taxes_and_fees` (`Money` or `null`)
  - `checked_baggage` (`{included, allowance, extra_fee}`)
  - `refund_change_policy` (`{status: "verified" | "unverified", summary}`)
- **Zero-Bypass Hard Redline (`blocked_page_detected`)**:
  - If a snapshot contains captcha, slide verification, human/robot check, login, or sign-in gates (`BLOCKED_RE`), the script immediately emits a `blocked_page_detected` warning and refuses to fabricate prices.
  - **NEVER** bypass, solve, click through, or evade a captcha, login, or anti-bot gate. `capture-playwright` is intentionally a disabled stub returning exit code `1`.

## Grill Checklist Before Any Live Capture

Live capture is disabled by default and requires explicit user approval after answering:

1. Is live capture permitted, or should only user-saved snapshots be parsed? (Recommended default: snapshot parsing only.)
2. Which page types are in scope (`hotel_search`, `hotel_detail`, `flight_search`, `flight_detail`)?
3. What rate limit and stop-on-block policy applies? (Mandatory: stop immediately on `blocked_page_detected` / captcha / login.)
4. Where will raw snapshots be stored outside the skill package?
5. Which fields are mandatory for the plan (`fare`, `taxes_included`, `taxes_and_fees`, `checked_baggage`, `refund_change_policy`, hotel `nightly_rate`, `cancellation`, `rating`, `address`)?

## Script Commands

```bash
# Parse saved hotel snapshot
python3 scripts/tripcom_scraper.py parse \
  --input fixtures/tripcom/sample_hotel.html \
  --kind hotel_search --pretty -o tripcom_hotels.json

# Parse saved v2 flight snapshot (taxes, checked baggage, refund/change rules)
python3 scripts/tripcom_scraper.py parse \
  --input fixtures/tripcom/sample_flight_v2.html \
  --kind flight_search --include-flights \
  --retrieved-at "2026-09-25T10:00:00+08:00" \
  --pretty -o tripcom_flights.json

# Validate normalized snapshot JSON
python3 scripts/tripcom_scraper.py validate --input tripcom_flights.json --json

# Print safe live-capture plan (never scrapes)
python3 scripts/tripcom_scraper.py live-plan \
  --kind flight --city "Sanya" --check-in 2026-10-01 --check-out 2026-10-06 --pretty
```
