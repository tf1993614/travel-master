# Trip.com Scraper Schema

`scripts/tripcom_scraper.py` is a deterministic snapshot parser. It does not perform live scraping by default.

## Commands

Parse local snapshots:

```bash
python scripts/tripcom_scraper.py parse --input snapshot.html --trip trip_query.json --output tripcom_prices.json --pretty
```

Validate output:

```bash
python scripts/tripcom_scraper.py validate --input tripcom_prices.json
```

Print a live-capture plan without scraping:

```bash
python scripts/tripcom_scraper.py live-plan --kind hotel --city Guilin --check-in 2026-10-02 --check-out 2026-10-03
```

## Output

Top-level fields:

- `schema_version`: `tripcom_prices.v1`.
- `generated_at`: UTC generation time.
- `query`: trip metadata.
- `hotels`: normalized hotel price records.
- `flights`: normalized flight records, only when `--include-flights` is passed.
- `sources`: snapshot path, URL, page type, SHA-256, and capture time.
- `warnings`: blocked pages, malformed pages, or missing structured price data.
- `validation_errors`: non-fatal schema issues unless `--strict` is used.

Money amounts are strings to avoid floating-point drift.

## Safety Policy

Live capture requires separate user approval. Stop on captcha, login, consent, or verification gates. Do not bypass access controls. Prefer user-saved HTML snapshots for deterministic travel planning.

