"""Deterministic gates a candidate must clear before it is packaged.

G1 patch gate:      reference edits apply, touch only src/click/, produce a non-empty diff.
G2 test lint:       public API only, test count in range, and spec coverage: every string
                    literal a test asserts on appears in instruction.md (or is defined by the
                    test itself), so the hidden contract is fully stated in the instruction.
G3 behaviour gate:  in the task image, feature tests fail at base, pass with the patch, and
                    the full existing suite still passes with the patch (no regressions).
"""

import ast
import hashlib
import json
import re
from pathlib import Path

from . import dockerenv, repo
from .config import Config
from .constants import MAX_FEATURE_TESTS, MIN_ASSERTED_LITERAL_LEN, MIN_FEATURE_TESTS


def _norm(s):
    return re.sub(r"\s+", " ", s).strip()


def _root_is_click(node) -> bool:
    while isinstance(node, (ast.Attribute, ast.Call)):
        node = node.value if isinstance(node, ast.Attribute) else node.func
    return isinstance(node, ast.Name) and node.id == "click"


def new_api_names_unstated(tree, instruction: str, base_identifiers: set) -> list:
    """Names the tests reach through `click.` (attributes, keyword args of click calls) that do
    not exist in click today must be stated in instruction.md: the hidden API is never a guess."""
    used = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and _root_is_click(node.value):
            used.setdefault(node.attr, node.lineno)
        if isinstance(node, ast.Call) and _root_is_click(node.func):
            for kw in node.keywords:
                if kw.arg:
                    used.setdefault(kw.arg, node.lineno)
    return [f"line {ln}: new API name {name!r} is used by the tests but not stated in instruction.md"
            for name, ln in sorted(used.items(), key=lambda x: x[1])
            if name not in base_identifiers and not re.search(r"\b" + re.escape(name) + r"\b", instruction)]


def lint_tests(source: str, instruction: str, base_identifiers: set = frozenset()) -> list:
    """Return a list of human-readable violations (empty = pass)."""
    problems = []
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [f"test module does not parse: {exc}"]
    tests = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    if not MIN_FEATURE_TESTS <= len(tests) <= MAX_FEATURE_TESTS:
        problems.append(f"{len(tests)} test functions; need {MIN_FEATURE_TESTS}..{MAX_FEATURE_TESTS}")
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("click"):
            if any(part.startswith("_") for part in node.module.split(".")):
                problems.append(f"line {node.lineno}: imports private module {node.module}")
            for alias in node.names:
                if alias.name.startswith("_"):
                    problems.append(f"line {node.lineno}: imports private name {alias.name}")
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("click") and any(p.startswith("_") for p in alias.name.split(".")):
                    problems.append(f"line {node.lineno}: imports private module {alias.name}")
        if isinstance(node, ast.Attribute) and node.attr.startswith("_") and not node.attr.startswith("__"):
            problems.append(f"line {node.lineno}: touches private attribute .{node.attr}")

    asserted, elsewhere = [], set()
    assert_nodes = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            for sub in ast.walk(node):
                assert_nodes.add(id(sub))
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    asserted.append((node.lineno, sub.value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in assert_nodes:
            elsewhere.add(node.value)
    spec = _norm(instruction)
    for lineno, lit in asserted:
        if len(lit.strip()) < MIN_ASSERTED_LITERAL_LEN:
            continue
        if _norm(lit) in spec or lit in elsewhere or any(lit in e for e in elsewhere):
            continue
        problems.append(f"line {lineno}: asserted literal {lit!r} is not stated in instruction.md")
    if base_identifiers:
        problems += new_api_names_unstated(tree, instruction, base_identifiers)
    return problems


def base_identifiers(cfg: Config) -> set:
    """Every identifier token in src/ at the base commit."""
    names = set()
    for path in repo.src_files(cfg):
        names.update(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", repo.read_at(cfg, cfg.base_commit, path)))
    return names


def baseline(cfg: Config) -> dict:
    """Full-suite outcomes at the base commit, computed once and cached."""
    verifier = hashlib.sha256(b"".join((cfg.templates_dir / f).read_bytes()
                                       for f in ("verify.py", "report_plugin.py"))).hexdigest()[:12]
    path = cfg.work_dir / f"baseline_{dockerenv.image_tag(cfg).split(':')[1]}_{verifier}.json"
    if path.exists():
        return json.loads(path.read_text())
    wt = repo.make_worktree(cfg, "baseline")
    outcomes, log = dockerenv.run_pytest(cfg, wt, ["tests"])
    if not outcomes:
        raise RuntimeError(f"baseline run produced no report:\n{log[-3000:]}")
    path.write_text(json.dumps(outcomes, indent=0, sort_keys=True))
    return outcomes


def pass_to_pass(cfg: Config) -> list:
    return sorted(t for t, o in baseline(cfg).items() if o == "passed" and not t.startswith("__collect__"))


def behaviour_gate(cfg: Config, wt: Path, test_rel: str, test_source: str) -> dict:
    """Run G3. `wt` holds the patched source. Returns a result dict with ok, f2p and failure text."""
    base_wt = cfg.work_dir / "wt" / "baseline"
    if not base_wt.exists():
        baseline(cfg)
    (base_wt / test_rel).write_text(test_source)
    try:
        base_out, base_log = dockerenv.run_pytest(cfg, base_wt, [test_rel])
    finally:
        (base_wt / test_rel).unlink()

    (wt / test_rel).write_text(test_source)
    feat_out, feat_log = dockerenv.run_pytest(cfg, wt, [test_rel])
    feature_ids = sorted(t for t in feat_out if not t.startswith("__collect__"))
    collect_errors = [t for t, o in feat_out.items() if t.startswith("__collect__") and o == "failed"]

    failing_patched = [t for t in feature_ids if feat_out[t] != "passed"]
    passing_base = [t for t in feature_ids if base_out.get(t) == "passed"]
    f2p = [t for t in feature_ids if feat_out[t] == "passed" and base_out.get(t) != "passed"]

    result = {"feature_ids": feature_ids, "f2p": f2p, "passing_at_base": passing_base,
              "failing_with_patch": failing_patched, "regressions": [], "ok": False}
    if collect_errors or not feature_ids:
        result["failure"] = "Feature test module failed to collect with the reference patch applied:\n" + feat_log[-6000:]
        return result
    if failing_patched:
        result["failure"] = (f"{len(failing_patched)} feature test(s) FAIL with the reference patch applied: "
                             f"{failing_patched}\n\npytest output (patched):\n{feat_log[-8000:]}")
        return result
    if len(f2p) < MIN_FEATURE_TESTS:
        result["failure"] = (f"Only {len(f2p)} tests fail at base and pass with the patch (need {MIN_FEATURE_TESTS}). "
                             f"Tests that already PASS on unmodified click (they do not test the new feature): {passing_base}")
        return result

    full_out, full_log = dockerenv.run_pytest(cfg, wt, ["tests"])
    p2p = pass_to_pass(cfg)
    regressions = [t for t in p2p if full_out.get(t) != "passed"]
    result["regressions"] = regressions
    if regressions:
        result["failure"] = (f"The reference patch breaks {len(regressions)} existing test(s): {regressions[:20]}\n\n"
                             f"pytest output (full suite, patched):\n{full_log[-8000:]}")
        return result
    result["ok"] = True
    result["p2p_count"] = len(p2p)
    return result
