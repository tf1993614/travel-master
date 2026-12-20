# PDF v2 Output Specification (ADR-0006)

Every final PDF MUST render through `templates/travel_plan.html.j2`, `templates/travel_plan.css`, and `scripts/render_pdf.py`. Never author ad-hoc report layouts.

```bash
python3 scripts/render_pdf.py trip_bundle.json final_travel_plan.pdf \
  --html-output final_travel_plan.html \
  --pdf-engine auto
```

## Hybrid Editorial Layout & Conditional Page Order

PDF v2 combines an asymmetric dual-column editorial backbone (Overview, **Daily Plan** metadata rail + narrative stream, Hotel Overview, conditional **Travel Prep** checklist) with a 2×2 **Transport Option** comparison dashboard and compact ~20 mm boarding-pass flight cards.

### Full Conditional Page Order (Overseas / Cross-Border / Complex Domestic)

1. **Page 1 — Overview (`id="overview"`)**:
   - Left metadata rail: dates, travelers/rooms, region & **Settlement Currency**, **Preference Profile** weights, **FX Snapshot** block (showing exact rate pairs + `rate_date` + provider name when foreign currencies exist), cross-border **Entry Advisory** summary tags (deriving Chinese labels from `scope` + `jurisdictions[]` when `title` is omitted), and conditional **Blocked Contender** (`c-rail-warn`) warning box.
   - Right editorial column: executive summary, schedule skeleton table (splits onto `overview-cont-*` if `> 10` days, or `> 9` days when `blocked_contenders` is non-empty and renders the conditional alert banner), and dynamic TOC note.
2. **Page 2 — Cost Dashboard (`id="costs-1"`)**:
   - 2×2 **Transport Option** comparison cards (status badge, **Settlement Currency** total / `estimated` range, **Door-to-Door Duration**, transfers, driving fatigue, scores, missing fields, `not_applicable` rationale strip).
3. **Page 2b (Conditional) — Multi-Currency Audit Ledger (`id="costs-ledger"`)**:
   - Automatically rendered when the primary/recommended option has **`> 6` non-zero cost components** OR foreign currencies / **FX Snapshot** rates are present.
   - Formats `JPY`/`KRW`/`VND` as integer zero-decimal amounts (never `.00`), displays multi-currency rows (e.g. `EUR` + `CHF` or `HKD` + `MOP`) with original amounts + applied direct/reciprocal FX rates, and reconciles every rounded component row 100% to `total`.
4. **Page 3..N — Daily Plans (`id="day-{n}"`)**:
   - Left rail: local date, IANA timezone badge (shown on overseas/multi-TZ trips), IDL crossing indicator (`跨国际日期变更线 · 跳日衔接` / `同日重复`, `date_line_crossing`) when `date_gap_reason` / `date_repeat_reason` is set, weather, driving/energy summary, cumulative km / return-refuel reminder, typed `lodging`.
   - Right column: compact ~20 mm boarding-pass flight header strip (IATA/terminal, `+1天`/`+2天`/`-1天` day offset, `跨国际日期变更线` pill when a flight crosses IDL, checked baggage, self-transfer warning), monotonic timeline with `kind` badges, local food table (bilingual `local_name` contrast on overseas trips), and notes.
5. **Page 4 — Hotel Overview (`id="hotels-{idx}"`)**:
   - Structured hotel table: single-language 4-column layout for pure `Mainland China`; bilingual 3-column layout (`中文名与入住日期` / `当地原文名与导航地址` / `价格、税费与停车说明`, showing original currency + Settlement Currency conversion, city taxes, and parking notes) activated automatically for `Overseas`.
6. **Page 4.5 (Conditional) — Travel Prep Checklist (`id="travel-prep-1"` / `id="travel-prep-2"`)**:
   - Rendered whenever `travel_prep` is present (cross-border / overseas trips).
   - Displays checkable `[ ]` **Entry Advisories** (with scope/jurisdictions/passport basis, `待官网复核` pill when `unverified_requires_check`, and official portal URL), 2-column **Driving Advisory** cards (traffic side, speed unit, eligibility & license basis, checkable `required_documents[]`, `收费/限行` incl. `toll_system.payment_guidance` & `restricted_zones`, `停车规范` from `parking_rules_summary`, `纯电补能` from `ev_charging_guidance`, official portal URL), 4-cell **Practical Essentials** table, and prominent official + carrier recheck disclaimer banner.
   - Auto-splits into 2 pages (`travel-prep-1`: Entry + Practical; `travel-prep-2`: Driving; or balanced single-type split) when `len(entry_advisories) + len(driving_advisories) > 4` (`TRAVEL_PREP_SPLIT_THRESHOLD = 4`), applying `.travel-prep-compact` density scaling for rich driving cards to preserve 1:1 Chrome parity.
7. **Page 5 — Risk Appendix & Source Index**:
   - Height-chunked tiered risk cards, rejected/`not_applicable` rationales, optional `inspiration_notes`, timestamped **Source Entry** table, and mandatory provider legal attributions (e.g. `Weather data by Open-Meteo.com (CC BY 4.0)`, `Rates By Exchange Rate API`, `Routing by Transitous / MOTIS`, `© TomTom`, `Powered by Geoapify`, `© openrouteservice.org`, `Charging location data © OpenChargeMap (CC BY 4.0)`, `Map data © Google`, `© HERE`).

### Pure `Mainland China` & v1 Standard 5-Section Auto-Fold

When a bundle is pure `Mainland China` (`travel_regions == ["mainland_china"]`, `border_crossing.type == "none"`, `fx_rates == []`, no `travel_prep`) or an adapted v1 bundle:
- Omit bilingual columns, FX/timezone metadata, and Page 4.5 (**Travel Prep**).
- If the primary option has `<= 6` non-zero cost components, omit **Page 2b** as well → folds cleanly back into the classic **5-section backbone** (`Overview → Cost Dashboard → Daily Plans → Hotels → Risks & Source Index`) with zero overseas leakage.
- If the primary option has `> 6` non-zero cost components (e.g. `fixtures/v2/cn_flight_rental_sanya.json`), **Page 2b** renders single-currency domestic component audit rows without FX columns.

## Deterministic Pre-Pagination Thresholds

Every physical page is emitted as a fixed A4 frame `<section class="page page-shell">` (`height: 296.8mm`) carrying a unified continuous footer `第 X / Y 页`:

| Section | Deterministic Pagination Rule (`scripts/render_pdf.py`) |
| :--- | :--- |
| Overview schedule | `<= 10` days on Page 1 (`<= 9` days when `blocked_contenders` alert banner is shown); overflow splits onto `overview-cont-*` (16 rows/page) |
| Cost Dashboard | `MAX_APPLICABLE_CARDS_PER_PAGE = 4` (`> 4` applicable options split across pages) |
| Audit Ledger (Page 2b) | Triggered when primary option has `> 6` non-zero components OR foreign currency/FX present |
| Daily Plans | Target 1 page/day (`DAILY_NORMAL_MAX_MM = 246.0`); applies compact scale (`0.78`, max `242.0 mm`); splits to `D{n} (续)` only on extreme overflow |
| Hotels | `MAX_HOTELS_PER_PAGE = 5` rows per page (`HOTEL_TABLE_MAX_LINES = 26`) |
| Travel Prep (Page 4.5) | `TRAVEL_PREP_SPLIT_THRESHOLD = 4`: splits into `travel-prep-1` (`Entry + Practical`) and `travel-prep-2` (`Driving`) when `len(entry_advisories) + len(driving_advisories) > 4` |
| Risks & Source Index | Height-chunked (`RISK_PAGE_MAX_MM = 232.0`, `SOURCE_TABLE_MAX_LINES = 30`) |

## Multi-Script CJK Fonts & Dual-Engine 1:1 Parity

- **CSS font stack** (`templates/travel_plan.css`):
  `"Noto Sans CJK SC", "Noto Sans CJK TC", "Noto Sans CJK HK", "Noto Sans CJK JP", "Noto Sans CJK KR", "Source Han Sans SC", "PingFang SC", "Microsoft YaHei", sans-serif` — covers Simplified Chinese, Traditional Chinese (HK/MO/TW), Japanese Kana/Kanji, Korean Hangul, and European Latin accents (`é`, `ü`, `à`, `CHF`, `EUR`).
- **Render engines (`--pdf-engine`, implemented via `scripts/pdf_backend.py`)**:
  - `chrome`: headless Chrome/Chromium `--print-to-pdf` for exact HTML/CSS layout.
  - `auto` (default): uses Chrome when available and **fails hard** if Chrome errors (never silently degrades); falls back to `simple` only when Chrome is not installed.
  - `simple`: stdlib PDF-1.4 writer (`/STSong-Light` `/UniGB-UCS2-H`, Adobe-GB1-2 CIDFont) driven 1:1 by `<section class="page">` boundaries via `TemplateTextParser` (block breaks on `div`/`aside`/`header`/`footer`/`article`/`section`/`br` + spacing around inline badges).
- **Adobe-GB1-2 safe symbol fallbacks (`sanitize_simple_pdf_text`)**:
  - `✈` / `✈️` → `[航班]`
  - `✓` / `✔` / `☑` → `[x]`, `☐` → `[ ]`
  - `≥` → `>=`, `≤` → `<=`, `≈` → `~`, `≠` → `!=`
  - `⚠` → `[!]`, `⚡` → `[充]`, `©` → `(c)`, `€` → `EUR `, `£` → `GBP `, `₩` → `KRW `, `–` → `-`, `↔` → `<->`
  - Non-BMP characters (`ord(ch) > 0xFFFF`) stripped/replaced safely to protect UCS-2 encoding.
- **1:1 Page Parity Gate**: `count_pdf_pages()` (`scripts/pdf_backend.py`, pure Python PDF `/Type /Page` parser) asserts that Chrome PDF page count equals `simple` PDF page count equals `len(<section class="...page...">)` (enforced via `scripts/selftest.py --require-chrome`).
