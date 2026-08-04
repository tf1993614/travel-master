# Canonical Trip Bundle

Use one JSON file as the source of truth for calculation, validation, and rendering.

## Minimal Request Shape

```json
{
  "trip": {
    "title": "Guangzhou to Guangxi loop",
    "origin": "Guangzhou",
    "destination": "Guangxi",
    "start_date": "2026-10-01",
    "end_date": "2026-10-05",
    "travelers": 2,
    "rooms": 1,
    "currency": "CNY",
    "preferences": {
      "budget_tier": "comfort",
      "compare_modes": ["self_drive", "hsr", "hybrid"]
    }
  },
  "vehicle": {
    "model": "BYD Song Plus DM-i",
    "energy_type": "phev",
    "usable_range_km": 850,
    "reserve_ratio": 0.2,
    "fuel_consumption_l_per_100km": 5.2,
    "fuel_price_cny_per_l": 7.8,
    "charge_consumption_kwh_per_100km": 16.0,
    "charge_price_cny_per_kwh": 1.4
  }
}
```

## Final Bundle Sections

The final bundle consumed by `validate_trip_bundle.py` and `render_pdf.py` should contain:

- `trip`: canonical request.
- `vehicle`: vehicle data when self-drive or rental self-drive appears.
- `routes`: route segments with option IDs, mode, origin, destination, distance, duration, and sources.
- `tickets`: train or flight ticket facts with source timestamps.
- `hotels`: hotel facts and nightly quotes.
- `daily_plans`: one object per date.
- `cost_comparison`: output from `scripts/cost_compare.py`.
- `inspiration_notes`: Xiaohongshu-derived route or scenic inspiration with verification source IDs, or a `xiaohongshu_unavailable` risk.
- `risks`: rejected options, stale data, weather, fatigue, ticket, hotel, and scraping risks.
- `sources`: source index. Every source entry needs `id`, `label`, `provider`, `retrieved_at`, and `details`.

## Daily Plan Shape

```json
{
  "day_index": 1,
  "date": "2026-10-01",
  "location": "Nanning",
  "weather": {
    "summary": "Cloudy, 24-31 C",
    "source_id": "weather-nanning-2026-10-01"
  },
  "driving": {
    "summary": "Guangzhou to Nanning East, 560 km, 6 h 40 min",
    "route_id": "route-gz-nn"
  },
  "lodging": {
    "name": "Sample Nanning Hotel",
    "source_id": "hotel-nn-001"
  },
  "energy": {
    "conclusion": "No mandatory fuel stop; optional stop near Wuzhou service area.",
    "source_ids": ["energy-route-gz-nn"]
  },
  "timeline": [
    {"time": "08:00", "activity": "Depart Guangzhou", "source_id": "route-gz-nn"}
  ],
  "notes": ["Keep a 30 minute buffer before the evening check-in window."]
}
```

## Source Rules

Use source IDs instead of inline long URLs in repeated plan fields. Keep the full source entry in `sources`.

Never use source IDs for unsupported facts. If a claim has no source, label it as an assumption and include it in `cost_comparison.assumptions` or `risks`.
