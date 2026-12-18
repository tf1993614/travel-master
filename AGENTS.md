# AGENTS.md

## Agent skills

### Issue tracker

Issues and specs are tracked in GitHub Issues (`tf1993614/travel-master`) via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Uses the five default canonical triage labels (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context repo (`GLOSSARY.md` and `docs/adr/` at the repo root). See `docs/agents/domain.md`.

## Repo navigation & checks

- **Shared core**: consult `scripts/trip_bundle_v2.py` (v1→v2 adapter, `Place`/`Travel Region`/`Border Crossing`, `Money`/FX, rental presets, buffers, canonical risk/template maps), `scripts/provider_registry.py` (allowlist, aliases, blacklist, attributions), `scripts/driving_rules_registry.py` (overseas license/driving single source), and `scripts/validate_overseas.py` (shared warning/provider/risk helpers) before adding helpers or constants in downstream scripts.
- **Verification**: run `PYTHONDONTWRITEBYTECODE=1 python3 scripts/selftest.py --milestone all --require-chrome -v` before committing/merging (`--no-chrome` for fast TDD inner loops); run `python3 scripts/check_repo_hygiene.py` and `ruff check --select F,E9,B scripts/ tests/` (use `uvx ruff` if `ruff` is not on `PATH`).
- **Git & baselines**: host `git` is `2.25.1` — use `git diff main...HEAD` (`.git` points to `./.travel-master-git`); keep the 6 v1 baseline fixtures immutable (`check_repo_hygiene.py` locks their SHA-256); treat `prototype/*` and `research/*` branches as read-only sources (clean-port only).
- **Code review**: read `CODING_STANDARDS.md` during `/code-review` only (not needed during implementation).
