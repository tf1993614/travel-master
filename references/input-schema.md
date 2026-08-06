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
- `inspiration_notes`: optional route or scenic inspiration with source IDs and verification source IDs.
- `risks`: rejected options, stale data, weather, fatigue, ticket, hotel, and scraping risks.
- `sources`: source index. Every source entry needs `id`, `label`, `provider`, `retrieved_at`, and `details`.

Hotel `source_id` is the price or booking source. Amap lodging data should be stored in `amap_source_id` and treated as POI confirmation, not as a price source unless the Amap response explicitly includes price data.

## Daily Plan Shape

```json
{
  "day_index": 1,
  "date": "2026-10-01",
  "location": "Nanning",
  "weather": {
    "forecast_date": "2026-10-01",
    "coverage_status": "exact",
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
  "food_recommendations": [
    {
      "name": "Sample Rice Noodles",
      "category": "Local noodles",
      "area_or_address": "Near Nanning East Station",
      "reason": "Included in recent local food lists and near the day route.",
      "price_hint_cny": "20-35",
      "source_id": "food-list-nanning-001",
      "amap_source_id": "amap-food-nanning-001"
    }
  ],
  "timeline": [
    {"time": "08:00", "activity": "Depart Guangzhou", "source_id": "route-gz-nn"}
  ],
  "notes": ["Keep a 30 minute buffer before the evening check-in window."]
}
```

Final daily pages should include 3-5 food recommendations. External ranked lists, travel notes, or web pages may support the recommendation reason; Amap POI data should verify the restaurant or food stop when available. If Amap verification fails, keep the item in `inspiration_notes` instead of a confirmed daily recommendation.

Weather source priority is Amap, then `scripts/wttr_weather.py`, then ordinary web fetch only if both fail. Daily weather must include `forecast_date` equal to the daily plan date and `coverage_status` of `exact` or `fallback_unavailable`; `stale_reference` is only valid for risk/background notes, not final daily weather. Web fallback weather must have both `weather_attempts` records for failed Amap and wttr attempts and a `weather_web_fallback` risk entry explaining the failure chain.

Top-level `weather_attempts` records failed weather lookups:

```json
{
  "provider": "wttr.in",
  "location": "Nanning",
  "date": "2026-10-01",
  "status": "date_not_available",
  "command": "python scripts/wttr_weather.py Nanning --date 2026-10-01",
  "exit_code": 1,
  "error": "date is not available in wttr forecast"
}
```

## Source Rules

Use source IDs instead of inline long URLs in repeated plan fields. Keep the full source entry in `sources`.

Never use source IDs for unsupported facts. If a claim has no source, label it as an assumption and include it in `cost_comparison.assumptions` or `risks`.
