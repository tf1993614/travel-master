# Coding Standards (Review-Only Judgement Calls)

Read during `/code-review`. Mechanical checks (stdlib-only imports, legacy `*_cny`/`amap_source_id`/`train_no` leaks, v1 fixture immutability, Trip.com schema key sync, function-length ratchet, unreachable nested branches, `urllib` `TimeoutError` guards, `*_source_id` reference sync, documented CLI `--help` flag sync, multi-line `fixtures/v2/` JSON formatting, and `ruff F,E9,B`) are enforced automatically by `scripts/check_repo_hygiene.py` and `.github/workflows/selftest.yml`; skip re-auditing those here.

## 1. Producer Owns the Math

- Downstream consumers (`render_pdf.py`, `validate_trip_bundle.py`) consume structured outputs emitted by upstream deterministic engines (`cost_compare.py`, `refuel_charge_planner.py`) rather than re-deriving component totals, FX conversions, or energy stops from raw `cost_inputs` or `routes[]`.
- When a renderer needs an audit breakdown (such as original-currency components on Page 2b), emit it directly from `cost_compare.py` and render it as-is.

## 2. Cross-Script Contract Symmetry

- Shared business preconditions must enforce identical predicates across every script that inspects them (for example: multi-day empty `hotels[]` requiring `lodging_not_required_reason` or overnight legs; timeline items resolving `leg_id` directly or via `ticket_id`; `date_line_crossing` verified against primary-option ticket timestamps).
- Keep `cost_compare.py` strictly decoupled from `daily_plans[]` so every applicable **Transport Option** is evaluated symmetrically regardless of which option backs the **Daily Plan**.

## 3. Single Source of Truth Across Modules and Docs

- Place any domain constant, enum, canonical risk code, template requirement map, or **Trip Bundle** walker used by two or more scripts in `scripts/trip_bundle_v2.py`, `scripts/provider_registry.py`, or `scripts/driving_rules_registry.py`.
- Keep `references/*.md` field names, CLI flags, HTML section IDs, and `--strict` semantics synchronized with the actual CLI outputs of `scripts/*.py`.
- Prefer updating the canonical shared adapter (`adapt_bundle_v1_to_v2`) over maintaining parallel v1/v2 validation or rendering branches.

## 4. Bypass-Path Testing for Guardrails

- Every new validator floor, redline, or hard block (buffers, self-transfer, `date_line_crossing`, regional provider blocks, overseas driving redlines) must include tests for **omission and boundary bypass paths** — not only happy-path + simple numeric violations:
  - Missing buffer at `timeline[0]` or `timeline[-1]`;
  - Timeline item carrying `ticket_id` without repeating `leg_id`;
  - Exemption/reason tags (such as `date_line_crossing` or `lodging_not_required_reason`) supplied without the supporting evidence they require;
  - Mixed-region (`mainland_china` + `overseas`) items lacking optional per-item `jurisdiction`;
  - Non-primary ticket/item types (`ferry`, `coach`, `transit_pass`, `public_transit`) and partial-scope passes on multi-jurisdiction routes (e.g., `CH`-only `toll_pass` across `FR -> AT -> CH`).

## 5. Guardrail Short-Circuits & Scope Widening

- Audit validators and registries for early `continue`/`return` branches or branch ordering that silently skip a sibling check (for example, returning early after validating `poi_source_id` without checking `hotel.source_id`, or checking `is_registered` before local `license == destination`).
- Verify scoped exemptions (such as a jurisdiction-scoped `toll_pass` or option-scoped risk) only waive the jurisdictions or options they actually declare, never the entire route or bundle.

## 6. Probe & Live-Client Protocol Symmetry

- Any `--probe` or live smoke client must resolve the exact credential forms accepted by config validation (`http_headers`, `env_http_headers`, `bearer_token_env_var`) with end-to-end secret redaction across URLs, headers, and error details.
- Match upstream protocol semantics on probe requests (for example, MCP Streamable HTTP JSON-RPC `POST initialize` / `HTTP 405` fallback instead of treating plain `GET` 405 as unreachable).

## 7. Scope Fencing & Domestic Inertness

- Keep rules belonging to a deferred milestone out of active validator or runtime paths until that milestone's fixtures and tests land.
- Overseas and cross-border extensions (such as `overseas`/`all` MCP profiles, `Travel Prep`, and PDF Page 4.5 / bilingual columns) must remain inert on pure `Mainland China` and v1 inputs.

## 8. Domain Language & ADRs

- Apply the canonical vocabulary in `GLOSSARY.md` (avoid listed `_Avoid_` synonyms in code docstrings, CLI text, and `references/`).
- Surface any conflict with `docs/adr/0001`–`0006` explicitly rather than silently overriding an ADR.
