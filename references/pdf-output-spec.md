# PDF v2 Output Specification (ADR-0006)

Every final PDF MUST render through `templates/travel_plan.html.j2`, `templates/travel_plan.css`, and `scripts/render_pdf.py`. Never author ad-hoc report layouts.

```bash
python3 scripts/render_pdf.py trip_bundle.json final_travel_plan.pdf \
  --html-output final_travel_plan.html \
  --pdf-engine auto
```

## Hybrid Editorial Layout & Conditional Page Order

PDF v2 combines an asymmetric dual-column editorial backbone (Overview, Daily Plan metadata rail + narrative stream, Hotel Overview, conditional Travel Prep checklist) with a 2×2 **Transport Option** comparison dashboard and compact ~20 mm boarding-pass flight cards.

### Full Conditional Page Order (Cross-Border / Complex Domestic)

1. **Page 1 — Overview**: left metadata rail (dates, travelers/rooms, region & currency, **Preference Profile** weights, conditional **Blocked Contender** / blocked-incomplete warning) + right editorial summary, schedule skeleton table (splits only if `> 10` days), and dynamic TOC note.
2. **Page 2 — Cost Dashboard**: 2×2 **Transport Option** comparison cards (status badge, total/range, **Door-to-Door Duration**, transfers, driving fatigue, scores, missing fields, `not_applicable` rationale strip).
3. **Page 2b (Conditional) — Audit Ledger (`id="costs-ledger"`)**: automatically rendered when the primary/recommended option has **`> 6` non-zero cost components** OR foreign currencies / **FX Snapshot** rates are present. Reconciles every non-zero component line-by-line to exact `total`.
4. **Page 3..N — Daily Plans (`id="day-{n}"`)**: one A4 page per day with left rail (weather, driving/energy summary, cumulative km / return-refuel reminder, typed `lodging`) and right column (compact ~20 mm boarding-pass flight header strip when flights occur, timeline with `kind` badges, local food table, notes).
5. **Page 4 — Hotel Overview (`id="hotels-{idx}"`)**: structured hotel table (single-language for pure `Mainland China`; bilingual columns activated only for `overseas`).
6. **Page 4.5 (Conditional) — Travel Prep (`class="...travel-prep..."`)**: structural skeleton rendered ONLY when `travel_prep` is present (cross-border / overseas trips in M2).
7. **Page 5 — Risk Appendix & Source Index**: height-chunked risk cards, rejected/not-applicable rationales, optional `inspiration_notes`, timestamped **Source Entry** table, and mandatory provider legal attributions (e.g., `Weather data by Open-Meteo.com (CC BY 4.0)`).

### Pure `Mainland China` & v1 Standard 5-Section Auto-Fold

When a bundle is pure `Mainland China` (`travel_regions == ["mainland_china"]`, `border_crossing.type == "none"`, `fx_rates == []`, no `travel_prep`) or an adapted v1 bundle:
- Omit bilingual columns, FX/timezone metadata, and Page 4.5 (**Travel Prep**).
- If the primary option has `<= 6` non-zero cost components, omit **Page 2b** as well → folds cleanly back into the classic **5-section backbone** (`Overview → Cost Dashboard → Daily Plans → Hotels → Risks & Source Index`) with zero overseas leakage.
- If the primary option has `> 6` non-zero cost components (e.g. `fixtures/v2/cn_flight_rental_sanya.json`), **Page 2b** renders single-currency domestic component audit rows without FX columns.

## Deterministic Pre-Pagination Thresholds

Every physical page is emitted as a fixed A4 frame `<section class="page page-shell">` (`height: 296.8mm`) carrying a unified continuous footer `第 X / Y 页`:

| Section | Deterministic Pagination Rule (`scripts/render_pdf.py`) |
| :--- | :--- |
| Overview schedule | `<= 10` days on Page 1; overflow splits onto `overview-cont-*` (16 rows/page) |
| Cost Dashboard | `MAX_APPLICABLE_CARDS_PER_PAGE = 4` (`> 4` applicable options split across pages) |
| Audit Ledger (Page 2b) | Triggered when primary option has `> 6` non-zero components OR foreign currency/FX present |
| Daily Plans | Target 1 page/day (`DAILY_NORMAL_MAX_MM = 246.0`); applies compact scale (`0.78`, max `242.0 mm`); splits to `D{n} (续)` only on extreme overflow |
| Hotels | `MAX_HOTELS_PER_PAGE = 5` rows per page (`HOTEL_TABLE_MAX_LINES = 26`) |
| Travel Prep (Page 4.5) | `TRAVEL_PREP_SPLIT_THRESHOLD = 4`: splits into 2 pages (`Entry + Practical` and `Driving`) when `len(entry_advisories) + len(driving_advisories) > 4` |
| Risks & Source Index | Height-chunked (`RISK_PAGE_MAX_MM = 232.0`, `SOURCE_TABLE_MAX_LINES = 30`) |

## Multi-Script CJK Fonts & Dual-Engine 1:1 Parity

- **CSS font stack** (`templates/travel_plan.css`):
  `"Noto Sans CJK SC", "Noto Sans CJK TC", "Noto Sans CJK JP", "Noto Sans CJK KR", "Source Han Sans SC", "PingFang SC", "Microsoft YaHei", sans-serif`.
- **Render engines (`--pdf-engine`)**:
  - `chrome`: headless Chrome/Chromium `--print-to-pdf` for exact HTML/CSS layout.
  - `auto` (default): uses Chrome when available and **fails hard** if Chrome errors (never silently degrades); falls back to `simple` only when Chrome is not installed.
  - `simple`: stdlib PDF-1.4 writer (`/STSong-Light` `/UniGB-UCS2-H`, Adobe-GB1-2 CIDFont) driven 1:1 by `<section class="page">` boundaries via upgraded `TemplateTextParser` (block breaks on `div`/`aside`/`header`/`footer`/`article`/`section`/`br` + spacing around inline badges).
- **Adobe-GB1-2 safe symbol fallbacks (`sanitize_simple_pdf_text`)**:
  - `✈` / `✈️` → `[航班]`
  - `✓` / `✔` / `☑` → `[x]`
  - `☐` → `[ ]`
  - `≥` → `>=`, `≤` → `<=`, `≈` → `~`, `≠` → `!=`
  - `⚠` → `[!]`, `⚡` → `[充]`, `©` → `(c)`, `€` → `EUR `, `£` → `GBP `, `₩` → `KRW `
  - Non-BMP characters (`ord(ch) > 0xFFFF`) stripped/replaced safely to protect UCS-2 encoding.
- **1:1 Page Parity Gate**: `count_pdf_pages()` (pure Python PDF `/Type /Page` parser) asserts that Chrome PDF page count equals `simple` PDF page count equals `len(<section class="...page...">)` (enforced via `scripts/selftest.py --require-chrome`).
