# Trip Bundle v2 Compositional Schema, Region Model, and Compatibility Boundary

For `travel-master` v2, a **Trip Bundle** (`schema_version: "trip_bundle.v2"`) separates top-level normalized fact pools (`routes`, `tickets`, `vehicles`, `hotels`, `fx_rates`, `sources`) from ordered **Transport Options** (`transport_options[].legs[]`) that compose those facts by reference. **Travel Region** stays strictly two-valued (`mainland_china` vs `overseas`, derived from each **Place**'s ISO-3166-1 alpha-2 `jurisdiction` and rolled up as a set onto legs and trips), paired with an orthogonal structured **Border Crossing** (`none`, `mainland_hmt`, `international`, `schengen_internal`). All monetary facts store only their original quoted currency as string-decimal `Money` objects converted deterministically via **FX Snapshots** into the trip's **Settlement Currency**, while unversioned v1 bundles are handled through a single non-destructive in-memory compatibility adapter at script entrypoints.

## Considered Options

- **Inline legs replacing top-level `routes`/`tickets`** — rejected because multi-option plans frequently reuse identical outbound/return flights or ground segments (e.g., flight+transit vs flight+rental); duplicating facts across options invites LLM assembly drift and breaks alignment with existing normalizers and energy planners.
- **Third `cross_region` value for Travel Region** — rejected because Mainland–HMT crossings (such as Shenzhen–Hong Kong HSR via 12306) and international flights behave differently in data-source routing vs immigration rules; rolling up endpoint regions as a set while isolating immigration/customs semantics in **Border Crossing** avoids a leaky third enum.
- **Pre-converted settlement amounts on each quote** — rejected because it invites LLM arithmetic drift and stale conversions whenever an **FX Snapshot** updates.
- **Permanent `*_cny` dual-field branches inside every script** — rejected because it pollutes validation, costing, and PDF rendering with legacy branching; a single in-memory v1→v2 adapter keeps v1 fixtures and `scripts/selftest.py` passing untouched without leaking v1 debt into v2 core logic.

## Consequences

- `daily_plans` binds to a single primary **Transport Option** (`daily_plan_option_id`), lifting the v1 requirement that driving routes from unchosen options appear in daily plans.
- `vehicles[]` decouples owned vehicles from destination rentals so EV self-drive and gasoline flight-plus-rental options can coexist cleanly in one **Trip Bundle**.
- Multi-leg passes (e.g., JR Pass, Vignette) mount once on `transport_options[].passes[]` and are referenced via `pass_id` from `pass_covered` routes or tickets to prevent double-counting.
- Legacy v1 files passed to `--merge` scripts retain their original v1 business fields on disk; persistent v1→v2 conversion requires an explicit upgrade command.
