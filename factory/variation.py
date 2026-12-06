"""Variation evidence (ledger L7): touched-function Jaccard and the cross-solution matrix.

Touched functions: for every line the reference patch adds or changes, the innermost enclosing
function/class in the patched file (qualified name), or "<module>" for top-level lines.
Cross-solution matrix: cell (i, j) = share of task j's fail_to_pass tests that pass when only
task i's reference patch is applied. Distinct features should give 1.0 on the diagonal and
0.0 elsewhere: no task's solution satisfies another task's tests.
"""

import ast
import json
from itertools import combinations
from pathlib import Path

from . import dockerenv, mutate, repo
from .config import Config


def _qualnames(tree):
    spans = []

    def visit(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                q = f"{prefix}.{child.name}" if prefix else child.name
                start = min([d.lineno for d in child.decorator_list] + [child.lineno])
                spans.append((start, child.end_lineno, q))
                visit(child, q)
            else:
                visit(child, prefix)

    visit(tree, "")
    return spans


def touched_functions(wt: Path, patch: str) -> set:
    touched = set()
    for path, lines in mutate.added_lines(patch).items():
        spans = _qualnames(ast.parse((wt / path).read_text()))
        for ln in lines:
            inner = [s for s in spans if s[0] <= ln <= s[1]]
            name = max(inner, key=lambda s: s[0])[2] if inner else "<module>"
            touched.add(f"{path}::{name}")
    return touched


def jaccard(a: set, b: set) -> float:
    return round(len(a & b) / len(a | b), 3) if a | b else 0.0


def _patched_worktree(cfg: Config, task_dir: Path, name: str) -> Path:
    wt = repo.make_worktree(cfg, name)
    repo.git(wt, "apply", "--whitespace=nowarn", str((task_dir / "solution" / "solution.patch").resolve()))
    return wt


def analyse(cfg: Config, task_dirs: list) -> dict:
    touched, wts = {}, {}
    for d in task_dirs:
        wt = _patched_worktree(cfg, d, f"var-{d.name}")
        wts[d.name] = wt
        touched[d.name] = sorted(touched_functions(wt, (d / "solution" / "solution.patch").read_text()))
    pairs = {f"{a}|{b}": jaccard(set(touched[a]), set(touched[b])) for a, b in combinations(sorted(touched), 2)}
    pairs_no_init = {
        k: jaccard({t for t in touched[k.split('|')[0]] if "__init__.py" not in t},
                   {t for t in touched[k.split('|')[1]] if "__init__.py" not in t})
        for k in pairs
    }

    matrix = {}
    for i in task_dirs:
        row = {}
        wt = wts[i.name]
        for j in task_dirs:
            f2p = json.loads((j / "tests" / "fail_to_pass.json").read_text())
            tf = next((j / "tests").glob("test_feature_*.py"))
            (wt / "tests" / tf.name).write_text(tf.read_text())
            out, _ = dockerenv.run_pytest(cfg, wt, [f"tests/{tf.name}"])
            (wt / "tests" / tf.name).unlink()
            row[j.name] = round(sum(out.get(t) == "passed" for t in f2p) / len(f2p), 3)
        matrix[i.name] = row
    diag_ok = all(matrix[d.name][d.name] == 1.0 for d in task_dirs)
    off_ok = all(v == 0.0 for i, r in matrix.items() for j, v in r.items() if i != j)
    return {"touched_functions": touched, "jaccard": pairs, "jaccard_excluding_init_exports": pairs_no_init,
            "max_jaccard": max(pairs.values()) if pairs else 0.0,
            "max_jaccard_excluding_init_exports": max(pairs_no_init.values()) if pairs_no_init else 0.0,
            "cross_solution_matrix": matrix, "diagonal_all_1": diag_ok, "off_diagonal_all_0": off_ok}
