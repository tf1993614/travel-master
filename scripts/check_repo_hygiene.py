#!/usr/bin/env python3
"""Deterministic pure-stdlib repository hygiene guardrails for travel-master."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"

ALLOWLISTED_THIRD_PARTY_IMPORTS: dict[str, set[str]] = {
    "amap_keyring.py": {"cryptography"},
}

LEGACY_V1_BOUNDARY_FILES: set[str] = {
    "v1_compat.py",
    "normalize_mcp_results.py",
    "check_repo_hygiene.py",
}

LEGACY_V1_FIELD_RE = re.compile(
    r"^(?:[a-z][a-z0-9_]*_cny(?:_per_[a-z0-9_]+)?|amap_source_id|train_no)$"
)

FORBIDDEN_HARDCODED_PROVIDER_CONSTANTS: dict[str, set[str]] = {
    "validate_trip_bundle.py": {"AMAP_LABEL", "RAIL_LABEL", "PRIMARY_WEATHER_LABELS"},
    "render_pdf.py": {"AMAP_LABEL", "RAIL_LABEL", "PRIMARY_WEATHER_LABELS"},
}

V1_FIXTURE_SHA256: dict[str, str] = {
    "fixtures/sample_mcp_bundle.json": "cafccca4c0eb0837fb02187a50116dec50f815fc2fe10d99ee4d6d15f9fcf700",
    "fixtures/sample_request.json": "abae254433e87d7dbe9b9ee841d370d941c5c2ace34288443f473f7407847d16",
    "fixtures/sample_tripcom_snapshot.json": "f3152e974c4a1c87eb4690a1823f63c23dcf675b9d855c09421ee3284edc86b2",
    "fixtures/tripcom/sample_hotel.html": "cef80e9f8b71fff124d44298c5a0434ca9de226a37f6958c1d1a878a5bd3ef69",
    "fixtures/tripcom/sample_flight.html": "46b75c8f6702425f67880d883f3e6d4ffbd5f2c65681abe84e5e6ba29d1dea4a",
    "fixtures/wttr/sample_guilin.json": "940adff1dd65c6771591daab9d360171e4de8775d68b82912158b9cc9dbf0989",
}

MAX_NEW_FUNCTION_LINES = 250

# Zeroed ratchet: every function across scripts/*.py must stay within MAX_NEW_FUNCTION_LINES (250).
# Never add exemptions back here; decompose functions instead.
LARGE_FUNCTION_BASELINE: dict[str, int] = {}

# Runtime script import DAG locks (both top-level and function-local imports).
ALLOWED_CLI_DELEGATION_EDGES: set[tuple[str, str, str]] = {
    ("trip_bundle_v2", "v1_compat", "main"),
}
SCRIPT_LAYER_ALLOWED_IMPORTS: dict[str, set[str]] = {
    "trip_bundle_v2": set(),
    "pdf_backend": set(),
    "provider_registry": set(),
    "driving_rules_registry": {"trip_bundle_v2"},
    "v1_compat": {"trip_bundle_v2", "provider_registry"},
}
HTML_TABLE_REGEX_RE = re.compile(r"<t(?:body|r)\b", re.IGNORECASE)

COLLECTOR_SCRIPT_NAMES: tuple[str, ...] = (
    "fx_rates.py",
    "overseas_transit.py",
    "overseas_maps.py",
    "open_meteo_weather.py",
    "tripcom_scraper.py",
    "normalize_mcp_results.py",
)

SOURCE_ID_KEY_RE = re.compile(r"^(?:source_id|[a-z][a-z0-9_]*_source_id)$")
DOC_SUBCOMMANDS: set[str] = {
    "upgrade",
    "parse",
    "validate",
    "live-plan",
    "capture-playwright",
    "status",
    "set",
    "clear",
    "delete",
}


def check_stdlib_only_imports(scripts_dir: Path) -> list[str]:
    """Verify scripts/*.py only import Python stdlib, sibling scripts, or allowlisted optional deps."""
    errors: list[str] = []
    local_modules = {p.stem for p in scripts_dir.glob("*.py")}
    stdlib_names = set(sys.stdlib_module_names) | {"__future__"}

    for path in sorted(scripts_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        allowed_extra = ALLOWLISTED_THIRD_PARTY_IMPORTS.get(path.name, set())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    if top not in stdlib_names and top not in local_modules and top not in allowed_extra:
                        errors.append(f"{path.name}:{node.lineno}: disallowed third-party import '{alias.name}'")
            elif isinstance(node, ast.ImportFrom):
                if node.level and node.level > 0:
                    continue
                if not node.module:
                    continue
                top = node.module.split(".", 1)[0]
                if top not in stdlib_names and top not in local_modules and top not in allowed_extra:
                    errors.append(f"{path.name}:{node.lineno}: disallowed third-party import from '{node.module}'")
    return errors


def check_legacy_v1_field_leaks(scripts_dir: Path) -> list[str]:
    """Prevent legacy v1 keys (*_cny, amap_source_id, train_no) and hardcoded provider labels outside boundaries."""
    errors: list[str] = []
    for path in sorted(scripts_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

        forbidden_consts = FORBIDDEN_HARDCODED_PROVIDER_CONSTANTS.get(path.name, set())
        if forbidden_consts:
            for node in tree.body:
                targets: list[str] = []
                if isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Name):
                            targets.append(t.id)
                elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    targets.append(node.target.id)
                for name in targets:
                    if name in forbidden_consts:
                        errors.append(
                            f"{path.name}:{node.lineno}: forbidden hardcoded provider constant '{name}' "
                            "(use scripts/provider_registry.py instead)"
                        )

        if path.name in LEGACY_V1_BOUNDARY_FILES:
            continue

        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                val = node.value.strip()
                if LEGACY_V1_FIELD_RE.match(val):
                    errors.append(
                        f"{path.name}:{node.lineno}: legacy v1 field literal '{val}' outside v1 compatibility boundary"
                    )
    return errors


def check_v1_fixture_immutability(root: Path) -> list[str]:
    """Verify the 6 v1 baseline fixtures have not been modified."""
    errors: list[str] = []
    for rel, expected_sha in V1_FIXTURE_SHA256.items():
        fpath = root / rel
        if not fpath.exists():
            errors.append(f"missing immutable v1 fixture: {rel}")
            continue
        actual_sha = hashlib.sha256(fpath.read_bytes()).hexdigest()
        if actual_sha != expected_sha:
            errors.append(
                f"immutable v1 fixture modified: {rel} (expected sha256 {expected_sha[:12]}, got {actual_sha[:12]})"
            )
    return errors


def check_doc_schema_key_sync(root: Path) -> list[str]:
    """Verify emitted tripcom_scraper JSON keys are all documented in references/tripcom_scraper_schema.md."""
    errors: list[str] = []
    schema_doc = root / "references" / "tripcom_scraper_schema.md"
    if not schema_doc.exists():
        return [f"missing schema doc: {schema_doc.relative_to(root)}"]
    doc_text = schema_doc.read_text(encoding="utf-8")

    emitted_keys: set[str] = set()
    for fixture_name in ("sample_hotel.html", "sample_flight_v2.html"):
        fixture_path = root / "fixtures" / "tripcom" / fixture_name
        proc = subprocess.run(
            [
                sys.executable,
                str(root / "scripts" / "tripcom_scraper.py"),
                "parse",
                "--input",
                str(fixture_path),
                "--include-flights",
            ],
            cwd=root,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            errors.append(f"tripcom_scraper parse failed on {fixture_name}: {proc.stderr.strip()}")
            continue
        data = json.loads(proc.stdout)
        emitted_keys.update(data.keys())
        for section in ("hotels", "flights", "sources"):
            for item in data.get(section) or []:
                if isinstance(item, dict):
                    emitted_keys.update(item.keys())

    for key in sorted(emitted_keys):
        if f"`{key}" not in doc_text and f'"{key}"' not in doc_text:
            errors.append(
                f"references/tripcom_scraper_schema.md missing emitted tripcom_scraper key '{key}'"
            )
    return errors


def check_function_length_ratchet(
    scripts_dir: Path,
    *,
    max_new_lines: int = MAX_NEW_FUNCTION_LINES,
    baseline: dict[str, int] | None = None,
) -> list[str]:
    """Enforce a shrinking function-length ratchet across scripts/*.py."""
    errors: list[str] = []
    limits = LARGE_FUNCTION_BASELINE if baseline is None else baseline

    for path in sorted(scripts_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            span = (node.end_lineno or node.lineno) - node.lineno + 1
            key = f"{path.name}:{node.name}"
            cap = limits.get(key, max_new_lines)
            if span > cap:
                errors.append(
                    f"{path.name}:{node.lineno}: function '{node.name}' is {span} lines (limit: {cap}; "
                    "decompose instead of growing monoliths)"
                )
    return errors


def _extract_equality_facts(test: ast.expr) -> dict[str, Any]:
    facts: dict[str, Any] = {}
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        for val in test.values:
            facts.update(_extract_equality_facts(val))
    elif isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq):
        if isinstance(test.left, ast.Name) and isinstance(test.comparators[0], ast.Constant):
            facts[test.left.id] = test.comparators[0].value
    return facts


def _assigned_names(stmt: ast.stmt) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(stmt):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names.add(node.id)
    return names


def _check_branch_contradiction(test: ast.expr, known: dict[str, Any]) -> str | None:
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        for val in test.values:
            msg = _check_branch_contradiction(val, known)
            if msg:
                return msg
        return None
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1):
        return None
    if not (isinstance(test.left, ast.Name) and test.left.id in known):
        return None
    var_name = test.left.id
    guaranteed = known[var_name]
    op = test.ops[0]
    comp = test.comparators[0]
    if isinstance(op, ast.In) and isinstance(comp, (ast.Tuple, ast.List, ast.Set)):
        if all(isinstance(e, ast.Constant) for e in comp.elts):
            allowed = tuple(e.value for e in comp.elts if isinstance(e, ast.Constant))
            if guaranteed not in allowed:
                return f"`{var_name} in {allowed!r}` is unreachable because `{var_name} == {guaranteed!r}`"
    elif isinstance(op, ast.Eq) and isinstance(comp, ast.Constant):
        if comp.value != guaranteed:
            return f"`{var_name} == {comp.value!r}` is unreachable because `{var_name} == {guaranteed!r}`"
    elif isinstance(op, ast.NotEq) and isinstance(comp, ast.Constant):
        if comp.value == guaranteed:
            return f"`{var_name} != {comp.value!r}` is unreachable because `{var_name} == {guaranteed!r}`"
    return None


def check_unreachable_branches(scripts_dir: Path) -> list[str]:
    """Catch mis-indented nested if/elif branches contradicting an enclosing constant-equality guard."""
    errors: list[str] = []

    def _walk_stmts(stmts: list[ast.stmt], known: dict[str, Any], filename: str) -> None:
        current = dict(known)
        for stmt in stmts:
            if isinstance(stmt, ast.If):
                msg = _check_branch_contradiction(stmt.test, current)
                if msg:
                    errors.append(f"{filename}:{stmt.lineno}: unreachable branch ({msg})")
                inner = dict(current)
                inner.update(_extract_equality_facts(stmt.test))
                _walk_stmts(stmt.body, inner, filename)
                _walk_stmts(stmt.orelse, current, filename)
                for mutated in _assigned_names(stmt):
                    current.pop(mutated, None)
            else:
                for attr in ("body", "orelse", "finalbody"):
                    sub = getattr(stmt, attr, None)
                    if isinstance(sub, list) and all(isinstance(x, ast.stmt) for x in sub):
                        _walk_stmts(sub, current, filename)
                for handler in getattr(stmt, "handlers", []) or []:
                    if isinstance(handler, ast.ExceptHandler):
                        _walk_stmts(handler.body, current, filename)
                for mutated in _assigned_names(stmt):
                    current.pop(mutated, None)

    for path in sorted(scripts_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _walk_stmts(node.body, {}, path.name)
    return errors


def check_urllib_timeout_handlers(scripts_dir: Path) -> list[str]:
    """Require try blocks catching urllib.error.URLError to also handle TimeoutError/OSError (Python 3.11+)."""
    errors: list[str] = []
    safe_tokens = ("TimeoutError", "OSError", "socket.timeout", "Exception", "BaseException")
    for path in sorted(scripts_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Try):
                continue
            handler_types = [ast.unparse(h.type) if h.type is not None else "BaseException" for h in node.handlers]
            has_url_error = any("URLError" in t for t in handler_types)
            has_timeout_guard = any(any(tok in t for tok in safe_tokens) for t in handler_types)
            if has_url_error and not has_timeout_guard:
                errors.append(
                    f"{path.name}:{node.lineno}: try block catches URLError without TimeoutError/OSError "
                    "(Python 3.11+ socket read timeouts bypass URLError)"
                )
    return errors


def _collect_json_source_id_keys(value: Any, found: set[str]) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            if isinstance(k, str) and SOURCE_ID_KEY_RE.match(k):
                found.add(k)
            _collect_json_source_id_keys(v, found)
    elif isinstance(value, list):
        for item in value:
            _collect_json_source_id_keys(item, found)


def check_source_id_ref_sync(root: Path) -> list[str]:
    """Verify every *_source_id key emitted by collectors or v2 fixtures is tracked by collect_v2_source_refs()."""
    errors: list[str] = []
    scripts_dir = root / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    try:
        from trip_bundle_v2 import V2_SOURCE_REF_KEYS
    except Exception as exc:  # pragma: no cover - defensive import guard
        return [f"failed to import V2_SOURCE_REF_KEYS from trip_bundle_v2.py: {exc}"]

    tracked = set(V2_SOURCE_REF_KEYS)
    ignored_v1 = {"amap_source_id"}

    for script_name in COLLECTOR_SCRIPT_NAMES:
        path = scripts_dir / script_name
        if not path.exists():
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                key = node.value
                if SOURCE_ID_KEY_RE.match(key) and key not in ignored_v1 and key not in tracked:
                    errors.append(
                        f"{script_name}:{node.lineno}: emitted/referenced '{key}' is not tracked in "
                        "trip_bundle_v2.V2_SOURCE_REF_KEYS"
                    )

    fixtures_v2 = root / "fixtures" / "v2"
    if fixtures_v2.is_dir():
        for jpath in sorted(fixtures_v2.glob("*.json")):
            try:
                data = json.loads(jpath.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            found: set[str] = set()
            _collect_json_source_id_keys(data, found)
            for key in sorted(found - tracked - ignored_v1):
                errors.append(
                    f"{jpath.relative_to(root)}: '{key}' is not tracked in "
                    "trip_bundle_v2.V2_SOURCE_REF_KEYS"
                )
    return errors


def _help_flags_for(root: Path, script_name: str, subcmd: str | None, cache: dict[tuple[str, str | None], set[str]]) -> set[str]:
    cache_key = (script_name, subcmd)
    if cache_key in cache:
        return cache[cache_key]
    cmd = [sys.executable, str(root / "scripts" / script_name)]
    if subcmd:
        cmd.append(subcmd)
    cmd.append("--help")
    proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
    flags = set(re.findall(r"--[a-z0-9-]+", proc.stdout)) if proc.returncode == 0 else set()
    if subcmd and not flags:
        proc2 = subprocess.run(
            [sys.executable, str(root / "scripts" / script_name), "--help"],
            cwd=root,
            capture_output=True,
            text=True,
        )
        flags = set(re.findall(r"--[a-z0-9-]+", proc2.stdout)) if proc2.returncode == 0 else set()
    cache[cache_key] = flags
    return flags


def check_doc_cli_flags(root: Path) -> list[str]:
    """Verify every documented `python3 scripts/<name>.py --flag` in markdown docs matches real --help flags."""
    errors: list[str] = []
    doc_paths = [
        p
        for p in [root / "SKILL.md", root / "README.md", root / "README.en.md", *sorted((root / "references").glob("*.md"))]
        if p.exists()
    ]
    flag_cache: dict[tuple[str, str | None], set[str]] = {}
    cmd_re = re.compile(r"python3\s+scripts/([a-z0-9_]+\.py)([^\n`]*)")

    for doc_path in doc_paths:
        joined = re.sub(r"\\\n\s*", " ", doc_path.read_text(encoding="utf-8"))
        for match in cmd_re.finditer(joined):
            script_name = match.group(1)
            rest = match.group(2)
            script_path = root / "scripts" / script_name
            if not script_path.exists():
                errors.append(f"{doc_path.relative_to(root)}: references missing script 'scripts/{script_name}'")
                continue
            tokens = rest.strip().split()
            subcmd = tokens[0] if tokens and tokens[0] in DOC_SUBCOMMANDS else None
            valid_flags = _help_flags_for(root, script_name, subcmd, flag_cache)
            for flag in re.findall(r"--[a-z0-9-]+", rest):
                if flag not in valid_flags:
                    ctx = f"{script_name} {subcmd}" if subcmd else script_name
                    errors.append(
                        f"{doc_path.relative_to(root)}: documented flag '{flag}' not found in `{ctx} --help`"
                    )
    return errors


def check_v2_fixture_formatting(root: Path) -> list[str]:
    """Ensure fixtures/v2/**/*.json are valid, human-diffable multi-line JSON (not 1-line minified blobs)."""
    errors: list[str] = []
    fixtures_v2 = root / "fixtures" / "v2"
    if not fixtures_v2.is_dir():
        return errors
    for jpath in sorted(fixtures_v2.rglob("*.json")):
        text = jpath.read_text(encoding="utf-8")
        try:
            json.loads(text)
        except json.JSONDecodeError as exc:
            errors.append(f"{jpath.relative_to(root)}: invalid JSON ({exc})")
            continue
        if len(text.splitlines()) <= 1 and len(text.strip()) > 120:
            errors.append(
                f"{jpath.relative_to(root)}: minified single-line JSON fixture (pretty-print with indent=2)"
            )
    return errors


def _is_type_checking_guard(test: ast.expr) -> bool:
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    if isinstance(test, ast.Attribute):
        return test.attr == "TYPE_CHECKING"
    return False


def _collect_runtime_local_imports(
    tree: ast.AST,
    src_mod: str,
    local_modules: set[str],
) -> list[tuple[str, str | None, int]]:
    """Collect runtime sibling script imports (top-level & function-local), skipping TYPE_CHECKING blocks."""
    edges: list[tuple[str, str | None, int]] = []

    def _walk(node: ast.AST, func_name: str | None) -> None:
        if isinstance(node, ast.If) and _is_type_checking_guard(node.test):
            for stmt in node.orelse:
                _walk(stmt, func_name)
            return
        next_func = node.name if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else func_name
        if isinstance(node, ast.Import):
            for alias in node.names:
                target = alias.name.split(".", 1)[0]
                if target in local_modules and target != src_mod:
                    edges.append((target, next_func, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            if not (node.level and node.level > 0) and node.module:
                target = node.module.split(".", 1)[0]
                if target in local_modules and target != src_mod:
                    edges.append((target, next_func, node.lineno))
        for child in ast.iter_child_nodes(node):
            _walk(child, next_func)

    _walk(tree, None)
    return edges


def check_script_import_dag(scripts_dir: Path) -> list[str]:
    """Enforce acyclic runtime script imports (including function-local) and core layer boundaries."""
    errors: list[str] = []
    local_modules = {p.stem for p in scripts_dir.glob("*.py")}
    graph: dict[str, set[str]] = {m: set() for m in local_modules}

    for path in sorted(scripts_dir.glob("*.py")):
        src = path.stem
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        allowed_targets = SCRIPT_LAYER_ALLOWED_IMPORTS.get(src)
        for target, func_name, lineno in _collect_runtime_local_imports(tree, src, local_modules):
            if func_name and (src, target, func_name) in ALLOWED_CLI_DELEGATION_EDGES:
                continue
            if allowed_targets is not None and target not in allowed_targets:
                ctx = f" in {func_name}()" if func_name else ""
                errors.append(
                    f"{path.name}:{lineno}: disallowed upward/cross-layer import '{target}'{ctx} "
                    f"(allowed sibling imports for {src}.py: {sorted(allowed_targets)})"
                )
            graph[src].add(target)

    # Deterministic DFS cycle detection across all non-allowlisted runtime edges
    state: dict[str, int] = {}  # 0/absent=unvisited, 1=visiting, 2=visited
    stack: list[str] = []
    reported_cycles: set[tuple[str, ...]] = set()

    def _dfs(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for nxt in sorted(graph.get(node, ())):
            st = state.get(nxt, 0)
            if st == 1:
                idx = stack.index(nxt)
                cycle = tuple(stack[idx:])
                min_pos = min(range(len(cycle)), key=lambda i: cycle[i])
                canonical = cycle[min_pos:] + cycle[:min_pos]
                if canonical not in reported_cycles:
                    reported_cycles.add(canonical)
                    chain = " -> ".join([*canonical, canonical[0]])
                    errors.append(f"circular script import detected: {chain}")
            elif st == 0:
                _dfs(nxt)
        stack.pop()
        state[node] = 2

    for mod in sorted(graph):
        if state.get(mod, 0) == 0:
            _dfs(mod)

    return errors


def _iter_targets_by_id(iter_expr: ast.expr) -> bool:
    if isinstance(iter_expr, ast.Attribute) and iter_expr.attr == "by_id":
        return True
    if (
        isinstance(iter_expr, ast.Call)
        and isinstance(iter_expr.func, ast.Attribute)
        and iter_expr.func.attr in {"items", "values", "keys"}
        and isinstance(iter_expr.func.value, ast.Attribute)
        and iter_expr.func.value.attr == "by_id"
    ):
        return True
    return False


def check_validator_pool_iteration(scripts_dir: Path) -> list[str]:
    """Prevent validators from iterating IndexedPool.by_id (first-seen-wins skips duplicate/missing-ID items)."""
    errors: list[str] = []
    for path in sorted(scripts_dir.glob("validate_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, (ast.For, ast.AsyncFor)) and _iter_targets_by_id(node.iter):
                errors.append(
                    f"{path.name}:{node.lineno}: validator iterates '.by_id' "
                    "(first-seen-wins map drops duplicate/missing-ID entries; iterate '.items' instead)"
                )
            elif isinstance(node, ast.comprehension) and _iter_targets_by_id(node.iter):
                lineno = getattr(node.iter, "lineno", 1)
                errors.append(
                    f"{path.name}:{lineno}: validator comprehension iterates '.by_id' "
                    "(first-seen-wins map drops duplicate/missing-ID entries; iterate '.items' instead)"
                )
    return errors


def _assign_targets_sys_stdin(target: ast.expr) -> bool:
    if not (isinstance(target, ast.Attribute) and target.attr == "stdin"):
        return False
    val = target.value
    if isinstance(val, ast.Name) and val.id == "sys":
        return True
    if isinstance(val, ast.Attribute) and val.attr == "sys":
        return True
    return False


def check_test_anti_patterns(root: Path) -> list[str]:
    """Prevent brittle HTML table regex scraping in PDF/golden tests and sys.stdin monkeypatching in validator tests."""
    errors: list[str] = []
    tests_dir = root / "tests"
    if not tests_dir.is_dir():
        return errors

    re_funcs = {"search", "findall", "finditer", "match", "compile"}
    for pattern in ("test_pdf_*.py", "test_m*_golden.py"):
        for path in sorted(tests_dir.glob(pattern)):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "re"
                    and node.func.attr in re_funcs
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)
                    and HTML_TABLE_REGEX_RE.search(node.args[0].value)
                ):
                    errors.append(
                        f"{path.relative_to(root)}:{node.lineno}: HTML table regex scraping in test "
                        "(assert directly against render_pdf.plan_document() instead)"
                    )

    for path in sorted(tests_dir.glob("test_validation_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                if any(_assign_targets_sys_stdin(t) for t in node.targets):
                    errors.append(
                        f"{path.relative_to(root)}:{node.lineno}: sys.stdin monkeypatching in validator test "
                        "(call evaluate_bundle(..., strict=...) directly instead)"
                    )
    return errors


def run_all_checks(root: Path = ROOT) -> dict[str, Any]:
    scripts_dir = root / "scripts"
    checks = {
        "stdlib_only_imports": check_stdlib_only_imports(scripts_dir),
        "legacy_v1_field_leaks": check_legacy_v1_field_leaks(scripts_dir),
        "v1_fixture_immutability": check_v1_fixture_immutability(root),
        "doc_schema_key_sync": check_doc_schema_key_sync(root),
        "function_length_ratchet": check_function_length_ratchet(scripts_dir),
        "unreachable_branches": check_unreachable_branches(scripts_dir),
        "urllib_timeout_handlers": check_urllib_timeout_handlers(scripts_dir),
        "source_id_ref_sync": check_source_id_ref_sync(root),
        "doc_cli_flags": check_doc_cli_flags(root),
        "v2_fixture_formatting": check_v2_fixture_formatting(root),
        "script_import_dag": check_script_import_dag(scripts_dir),
        "validator_pool_iteration": check_validator_pool_iteration(scripts_dir),
        "test_anti_patterns": check_test_anti_patterns(root),
    }
    all_errors = [err for errs in checks.values() for err in errs]
    return {
        "ok": len(all_errors) == 0,
        "error_count": len(all_errors),
        "checks": checks,
        "errors": all_errors,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON report")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = run_all_checks(ROOT)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif report["ok"]:
        print(f"repo hygiene passed ({len(report['checks'])} checks, 0 errors)")
    else:
        for err in report["errors"]:
            print(f"hygiene error: {err}", file=sys.stderr)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
