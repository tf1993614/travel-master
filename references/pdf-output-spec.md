# PDF Output Specification

Every final PDF must use `templates/travel_plan.html.j2` and `templates/travel_plan.css`.

## Fixed Page Order

1. Overview.
2. Transportation and cost conclusion.
3. Daily plan pages, one page per day.
4. Hotel overview.
5. Risk appendix and source index.

The renderer may also write an HTML preview, but the user-facing deliverable is the PDF.

`scripts/render_pdf.py` should use Chrome or Chromium print-to-PDF when available for the exact HTML/CSS layout. If that renderer is unavailable and `--pdf-engine auto` or `--pdf-engine simple` is used, the fallback PDF must still derive its content from the rendered template HTML, preserve source timestamps, and paginate all text rather than truncating sections.

## Required Overview Content

- Trip title.
- Origin and destination.
- Date range and trip length.
- Traveler and room count.
- Recommended option.
- Total estimated cost and confidence status.
- Major assumptions.

## Required Cost Page Content

- A comparison table for `self_drive`, `hsr`, and `hybrid`.
- Component-level cost breakdown.
- Chosen recommendation and rationale.
- Explicit unavailable data warnings.
- Each incomplete option's `missing_required` fields from `scripts/cost_compare.py`.

## Required Daily Page Content

- Date and day number.
- Day location.
- Weather.
- Driving plan if applicable.
- Lodging.
- Refueling or charging conclusion if applicable.
- Timeline.
- Notes.

## Required Final Page Content

- Hotel overview on the penultimate page.
- Rejected-option rationale and risks on the final page.
- Source index on the final page. Keep route kilometers and durations in source details.
