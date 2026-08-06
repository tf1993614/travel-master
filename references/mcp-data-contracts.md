# MCP Data Contracts

Normalize tool results into the trip bundle. Keep raw tool output in a scratch file if it is large, but copy the fields that support final claims into canonical objects.

## Route Segment

```json
{
  "id": "route-gz-nn",
  "option_ids": ["self_drive"],
  "mode": "driving",
  "scope": "intercity",
  "origin": "Guangzhou",
  "destination": "Nanning East",
  "origin_location": "113.2644,23.1291",
  "destination_location": "108.3735,22.8170",
  "distance_km": 558.4,
  "duration_min": 402,
  "toll_status": "provided",
  "toll_cny": 265,
  "source_id": "amap-driving-gz-nn"
}
```

`toll_status` is required for driving and rental-car routes:

- `provided`: an authoritative source supplied exact `toll_cny`.
- `confirmed_zero`: the route is confirmed to have no toll; `toll_cny` must be `0`.
- `missing_estimate`: Amap did not return an exact toll; `scripts/cost_compare.py` estimates tolls from `distance_km * cost_inputs.toll_cny_per_km`.

Do not encode a missing toll as `toll_cny: 0` unless `toll_status` explains whether this is `confirmed_zero` or `missing_estimate`.

## Ticket

```json
{
  "id": "ticket-gz-nn-g291",
  "option_ids": ["hsr", "hybrid"],
  "provider": "12306",
  "train_no": "G291",
  "from_station": "Guangzhou South",
  "to_station": "Nanning East",
  "depart_time": "08:21",
  "arrive_time": "12:18",
  "duration_min": 237,
  "seat_class": "second",
  "price_cny": 169.0,
  "count": 2,
  "source_id": "12306-gz-nn-2026-10-01"
}
```

## Hotel

```json
{
  "id": "hotel-nn-001",
  "city": "Nanning",
  "name": "Sample Hotel",
  "address": "Near Nanning East Station",
  "check_in": "2026-10-01",
  "check_out": "2026-10-02",
  "nights": 1,
  "rooms": 1,
  "nightly_rate_cny": 420,
  "rating": 4.6,
  "amap_source_id": "amap-hotel-nn-001",
  "source_id": "tripcom-hotel-nn-001"
}
```

`amap_source_id` confirms the lodging POI, address, or area with Amap. `source_id` may point to Trip.com, Amap, or another price source.

Amap lodging POI search usually does not include real-time hotel prices. Keep nightly rates tied to Trip.com, a saved booking snapshot, or another explicit price source unless the Amap result itself contains a price field.

## Food Recommendation

```json
{
  "name": "Sample Rice Noodles",
  "category": "Local noodles",
  "area_or_address": "Near Nanning East Station",
  "reason": "Included in recent local food lists and near the day route.",
  "price_hint_cny": "20-35",
  "source_id": "food-list-nanning-001",
  "amap_source_id": "amap-food-nanning-001"
}
```

`source_id` supports the recommendation reason, such as an external ranked list, travel note, or restaurant page. `amap_source_id` confirms the POI name, address, or area when available. If Amap cannot verify a restaurant or food stop, keep it as an inspiration note rather than a confirmed daily recommendation.

## Inspiration Note

```json
{
  "id": "inspiration-guilin-001",
  "theme": "Scenic route inspiration",
  "summary": "Recent travel notes cluster Two Rivers and Four Lakes with a Yangshuo day route.",
  "source_id": "travel-notes-guilin-route",
  "verified_source_ids": ["amap-driving-guilin-yangshuo"]
}
```

Use inspiration notes for route ideas and practical cautions. Verify factual claims such as distance, weather, hotels, and opening hours through Amap, 12306, Trip.com, or another authoritative source.

## Weather

```json
{
  "id": "weather-nn-2026-10-01",
  "city": "Nanning",
  "date": "2026-10-01",
  "forecast_date": "2026-10-01",
  "coverage_status": "exact",
  "summary": "Cloudy, 24-31 C",
  "source_id": "amap-weather-nn-2026-10-01"
}
```

Weather `source_id` may point to an Amap source, to a wttr.in/wttr.is source produced by `scripts/wttr_weather.py`, or to a web fallback source only when both Amap and the wttr script fail. The source must also carry structured coverage such as `forecast_date`, `covered_dates`, and `coverage_status`. Web fallback weather must be paired with failed Amap and wttr records in top-level `weather_attempts` and a `weather_web_fallback` risk entry. wttr and web fallback are valid only for weather; route, hotel/POI, gas-station, charging-station, and restaurant-location facts still need their normal authoritative sources.

## Source Entry

```json
{
  "id": "amap-driving-gz-nn",
  "provider": "Amap MCP",
  "label": "Driving route: Guangzhou to Nanning East",
  "retrieved_at": "2026-08-04T12:00:00+08:00",
  "details": "558.4 km, 402 min, toll 265 CNY"
}
```
