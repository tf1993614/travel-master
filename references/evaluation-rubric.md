# Evaluation Rubric

Use this rubric for criticism agents and forward tests.

## Must Pass

- The skill asks for origin, dates, travelers, rooms, and vehicle model or vehicle fallback data.
- The workflow compares `self_drive`, `hsr`, and `hybrid`.
- Amap is required for weather, route, hotel or lodging POI, and energy POI facts.
- 12306 is required for high-speed-rail facts.
- Inspiration notes are used only for planning ideas unless facts are verified elsewhere.
- Deterministic scripts handle cost calculation and PDF rendering.
- The PDF page order matches the output spec.
- The final page contains rejected-option risks and a source index.
- Missing live data is not fabricated.
- Trip.com live scraping is gated by the plan and grill checklist.

## Red Flags

- The agent computes totals manually in prose.
- The agent estimates train prices without 12306 or a clearly labeled assumption.
- The daily pages omit weather, lodging, timeline, or energy conclusions.
- Source entries lack timestamps.
- The PDF format changes per trip.
- Trip.com captcha or login is bypassed.

## Forward Test Prompts

1. "Use travel-master to plan a 5 day Guangzhou to Guangxi family trip for 3 people, compare self-drive, HSR, and hybrid, and produce the PDF."
2. "Use travel-master to plan a Shanghai to Hangzhou EV weekend trip for 2 people, with charging stops and high-speed-rail fallback."
