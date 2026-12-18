# Travel Master

Domain language for planning, comparing, validating, and publishing source-indexed travel itineraries across Mainland China and overseas destinations.

## Language

**Trip Bundle**:
The canonical structured record of a travel plan, containing trip inputs, comparable **Transport Options**, quotes, daily itineraries, risks, and **Source Entries**.
_Avoid_: Trip JSON, Plan file, Travel doc

**Place**:
A geographic origin, destination, or transport hub carrying a Chinese display name, an optional local or English name, a legal jurisdiction, and a local timezone.
_Avoid_: Location string, City tag, Spot

**Travel Region**:
The geographic data ecosystem of a **Place**—either `Mainland China` (Chinese mainland provinces) or `Overseas` (Hong Kong, Macao, Taiwan, and foreign countries)—derived from its jurisdiction and aggregated onto any **Transport Leg** or **Trip Bundle** that touches it.
_Avoid_: Domestic flag, Country mode, Foreign type

**Border Crossing**:
A jurisdiction transition on a trip or **Transport Leg**—such as international, Mainland–HMT, or Schengen-internal—that governs entry-document, customs, and transit-buffer requirements independently of **Travel Region**.
_Avoid_: International flag, Outbound flag

**Transport Option**:
A complete, comparable end-to-end travel alternative for a trip (such as self-drive, high-speed rail, flight plus local transit, or multi-modal open-jaw), assembled from one or more **Transport Legs**.
_Avoid_: Mode, Travel plan, Route option

**Transport Leg**:
A single point-to-point movement segment—intercity, cross-border, or in-destination—carried out by one mode of transport inside a **Transport Option**.
_Avoid_: Step, Hop, Sub-route

**Settlement Currency**:
The single target currency (defaulting to Chinese Yuan) into which a **Trip Bundle** converts foreign-currency quotes for cost comparison and reporting without overwriting original quoted prices.
_Avoid_: Display currency, Base currency, CNY total

**FX Snapshot**:
A dated, reference exchange-rate record backed by a **Source Entry** used to convert original quoted amounts into a **Trip Bundle**'s **Settlement Currency**.
_Avoid_: Currency cache, Hardcoded rate, Exchange table

**Source Entry**:
A timestamped citation recording the provider and factual details that back a claim in a **Trip Bundle**.
_Avoid_: Reference, Citation, Link

**Risk Entry**:
An explicit, scoped disclosure on a **Trip Bundle** recording a travel hazard, unverified estimate, or fallback assumption with a canonical code, severity, and optional **Transport Option** or jurisdiction scope.
_Avoid_: Risk item, Risk note, Risk flag

**Preference Profile**:
A named traveler priority setting that governs how **Transport Options** are weighed across cost, **Door-to-Door Duration**, transfers, and driving fatigue.
_Avoid_: Weight mode, Sort preset, Ranking mode

**Door-to-Door Duration**:
The end-to-end trunk transit time of a **Transport Option**, including hub transfers, connection waits, and check-in, security, or **Border Crossing** buffers, while excluding in-destination local driving.
_Avoid_: Travel time, Flight time, Total driving time

**Blocked Contender**:
An incomplete **Transport Option** whose missing facts prevent full evaluation while its known lower bounds could still outperform the recommended option, requiring a conditional recommendation warning.
_Avoid_: Missing option, Failed option, Provisional winner

**Daily Plan**:
A grounded itinerary day bound to a single primary **Transport Option**, recording its local timezone, weather, lodging state, scheduled timeline, local food stops, and notes.
_Avoid_: Day object, Daily page, Schedule card

**Entry Advisory**:
A jurisdiction-scoped summary of visa, permit, transit-clearance, arrival-card, or customs rules backed by official **Source Entries** and a mandatory pre-departure recheck notice rather than a clearance guarantee.
_Avoid_: Visa rule, Immigration guarantee, Entry status

**Driving Advisory**:
A jurisdiction-scoped overseas driving readiness summary covering driver-license eligibility, required pickup documents, traffic side, tolling schemes, restricted driving zones, parking norms, and electric-vehicle charging standards, backed by official **Source Entries** and a mandatory pre-departure recheck notice.
_Avoid_: Driving tip, IDP rule, Road rule

**Travel Prep**:
Pre-departure readiness guidance for cross-border or overseas trips, combining official-source **Entry Advisories**, conditional **Driving Advisories** when overseas driving applies, and stable destination practicalities such as payments, connectivity, and power standards.
_Avoid_: Outbound checklist, Practical tips, Travel notice
