# Trip.com Scraper Plan And Grill

Use this file before creating or changing live Trip.com scraping behavior.

## Planner Result

The scraper should be deterministic first:

- Parse saved Trip.com hotel or flight HTML snapshots.
- Extract embedded JSON-LD, Next.js data, Apollo state, or visible price-like blocks when present.
- Output canonical JSON with fields that can feed the cost model and source index.
- Preserve uncertainty instead of forcing a price.

Live capture is optional and requires a separate user approval because it may require network access, browser automation, rate-limit handling, and captcha or login decisions.

## Grill Checklist Before Live Capture

Ask and resolve these decisions before live scraping:

- Is live scraping permitted for this trip, or should the script only parse user-provided snapshots?
- What pages are allowed: hotel search, hotel detail, flight search, or all?
- What rate limit should be used?
- Should the script stop on captcha or login rather than attempting bypass?
- Where should raw snapshots be saved?
- Which fields are mandatory for the plan: price, taxes, room type, cancellation, rating, address, flight number, baggage, or refund policy?

Recommended defaults:

- Snapshot parsing is always allowed.
- Live capture requires explicit approval.
- Stop on captcha or login.
- Save snapshots under a user-provided output directory, outside the skill package for real trips.
- Treat prices as stale unless they have a retrieval timestamp and source URL.

## Script Contract

`scripts/tripcom_scraper.py` supports:

```bash
python scripts/tripcom_scraper.py parse --input snapshot.html --kind hotel_search --output tripcom.json
python scripts/tripcom_scraper.py parse --input snapshot.html --kind flight_search --include-flights --output tripcom.json
python scripts/tripcom_scraper.py live-plan --kind hotel --city "Guilin" --check-in 2026-10-02 --check-out 2026-10-03
```

The `live-plan` command prints an execution plan and does not scrape.
It must also emit the grill checklist and mark that an approval artifact is required before any live scraper behavior is added.
