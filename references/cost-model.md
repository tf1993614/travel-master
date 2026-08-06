# Cost Model

All final totals must come from `scripts/cost_compare.py`.

## Option IDs

- `self_drive`: complete route by the user's car.
- `hsr`: high-speed rail outbound and return; local transit assumptions for in-destination travel.
- `hybrid`: high-speed rail to destination, rental car during the destination route, high-speed rail return.

## Cost Components

Use these components when available:

- Tickets: `tickets[].price_cny * tickets[].count`.
- Hotel: `hotels[].nightly_rate_cny * hotels[].nights * hotels[].rooms`.
- Driving energy: `distance_km / 100 * consumption * unit_price`.
- Toll: route `toll_cny` only when `toll_status` is `provided` or `confirmed_zero`; use `distance_km * toll_cny_per_km` when `toll_status` is `missing_estimate`.
- Parking: `parking_cny_per_day * driving_days`, where driving days are counted from daily plans that reference driving/rental route IDs. If daily route references are unavailable, use explicit `cost_inputs.driving_days`; for hybrid fallback, use `rental_days`.
- Rental: `rental_cny_per_day * rental_days`.
- Local transit: explicit quote if available, otherwise assumption.

## Assumption Rules

Mark assumptions explicitly:

- Fuel or charging unit price.
- Consumption or range.
- Toll rate when exact toll is absent.
- Parking and local transit budgets.
- Rental daily rate if no live quote is available.

Do not invent exact toll values when Amap driving output omits tolls. Do not write `toll_cny: 0` for missing tolls; use `toll_status: "missing_estimate"` and `cost_inputs.toll_cny_per_km`, or leave the affected driving option incomplete.

If a component is unknown and materially changes the recommendation, set `status` to `incomplete` for that option instead of inventing a total.
