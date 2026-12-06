"""Diff-scoped mutation testing (ledger L5).

For each task: take the lines the reference patch ADDS under src/, generate mutants of those
lines only (token-level operator swaps, constant flips, statement/raise deletion, return-None),
keep the ones that still compile, and run the task's hidden feature tests against each mutant
inside the task image. A mutant is killed when at least one feature test fails or errors.
kill rate = killed / compiled mutants. Lines inside string literals (docstrings, embedded
script templates) are not mutated; no other equivalence filtering is done (reported raw).
"""

import ast
import io
import json
import re
import tokenize
from pathlib import Path

from . import dockerenv, repo
from .config import Config

# Max mutants per task: diff-scoped mutation on ~50-150 added lines yields 100-400 candidates;
# an even deterministic sample of 80 keeps a task under ~3 minutes while covering every operator.
MAX_MUTANTS = 80

# Per-mutant pytest timeout (s): the feature test file runs in ~1 s; a mutant that loops is killed.
MUTANT_TIMEOUT_SEC = 60

_OP_SWAPS = {
    "==": "!=", "!=": "==", "<": ">=", ">": "<=", "<=": ">", ">=": "<",
    "+": "-", "-": "+", "*": "//", "and": "or", "or": "and", "True": "False", "False": "True",
    "is": "is not", "in": "not in",
}
_BLOCK_KW = ("def ", "class ", "if ", "elif ", "else", "for ", "while ", "try", "except", "finally",
             "with ", "@", "return", "import ", "from ", "async ", "case ", "match ")


def added_lines(patch: str) -> dict:
    """{path: [post-image line numbers added]} for src/ files."""
    out, path, line = {}, None, 0
    for raw in patch.splitlines():
        if raw.startswith("+++ b/"):
            path = raw[6:]
            continue
        if raw.startswith("@@"):
            line = int(re.search(r"\+(\d+)", raw).group(1))
            continue
        if path is None or raw.startswith("---"):
            continue
        if raw.startswith("+"):
            if path.startswith("src/") and raw[1:].strip() and not raw[1:].strip().startswith("#"):
                out.setdefault(path, []).append(line)
            line += 1
        elif raw.startswith("-"):
            continue
        else:
            line += 1
    return out


def _line_mutants(text: str):
    """Yield (operator, mutated_line) for one source line."""
    indent = text[: len(text) - len(text.lstrip())]
    body = text.strip()
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(body + "\n").readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        toks = []
    for tok in toks:
        s, (_, c0), (_, c1) = tok.string, tok.start, tok.end
        if tok.type in (tokenize.OP, tokenize.NAME) and s in _OP_SWAPS:
            if s in ("is", "in") and body[c1:c1 + 4] == " not":
                continue
            yield f"swap {s}->{_OP_SWAPS[s]}", indent + body[:c0] + _OP_SWAPS[s] + body[c1:]
        elif tok.type == tokenize.NUMBER and re.fullmatch(r"\d+", s):
            yield f"const {s}->{int(s) + 1}", indent + body[:c0] + str(int(s) + 1) + body[c1:]
        elif tok.type == tokenize.STRING and len(s) > 2 and not s.startswith(('"""', "'''", 'f', 'r"', "r'")):
            yield "string->empty", indent + body[:c0] + '""' + body[c1:]
    if body.startswith("not ") or " not " in body:
        yield "drop not", indent + body.replace(" not ", " ", 1) if " not " in body else indent + body[4:]
    if body.startswith("return ") and body != "return None":
        yield "return->None", indent + "return None"
    if body.startswith("raise "):
        yield "delete raise", indent + "pass"
    elif not body.startswith(_BLOCK_KW) and not body.endswith((":", ",", "(", "[", "{", "\\")):
        yield "delete statement", indent + "pass"


def non_executable_lines(source: str) -> set:
    """Lines that hold no executable code: every line of a multi-line string literal (docstrings,
    embedded script templates), every bare string expression (docstrings) and every bare
    annotation without a value (`x: int`)."""
    skip = set()
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type == tokenize.STRING and tok.end[0] > tok.start[0]:
            skip.update(range(tok.start[0], tok.end[0] + 1))
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            skip.update(range(node.lineno, node.end_lineno + 1))
        if isinstance(node, ast.AnnAssign) and node.value is None:  # bare annotation, no runtime effect
            skip.update(range(node.lineno, node.end_lineno + 1))
    return skip


def generate_mutants(wt: Path, patch: str) -> list:
    """Mutants of executable added lines only (see non_executable_lines)."""
    mutants = []
    for path, lines in added_lines(patch).items():
        text = (wt / path).read_text()
        src = text.splitlines(keepends=True)
        skip = non_executable_lines(text)
        for ln in lines:
            if ln in skip:
                continue
            original = src[ln - 1].rstrip("\n")
            for op, new in _line_mutants(original):
                if new == original:
                    continue
                trial = src[:]
                trial[ln - 1] = new + "\n"
                try:
                    compile("".join(trial), path, "exec")
                except SyntaxError:
                    continue
                mutants.append({"path": path, "line": ln, "op": op, "original": original, "mutated": new})
    if len(mutants) > MAX_MUTANTS:
        step = len(mutants) / MAX_MUTANTS
        mutants = [mutants[int(i * step)] for i in range(MAX_MUTANTS)]
    for i, m in enumerate(mutants):
        m["id"] = i
    return mutants


RUNNER = '''
import json, subprocess, sys
job = json.load(open("/job/mutants.json"))
results = []
for m in job["mutants"]:
    path = "/app/" + m["path"]
    orig = open(path).read()
    lines = orig.splitlines(keepends=True)
    lines[m["line"] - 1] = m["mutated"] + "\\n"
    open(path, "w").write("".join(lines))
    try:
        p = subprocess.run([sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", job["test"]],
                           capture_output=True, text=True, timeout=job["timeout"])
        killed, how = p.returncode != 0, f"rc={p.returncode}"
    except subprocess.TimeoutExpired:
        killed, how = True, "timeout"
    finally:
        open(path, "w").write(orig)
    results.append({"id": m["id"], "killed": killed, "how": how})
p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", job["test"]], capture_output=True, text=True)
json.dump({"results": results, "clean_rc": p.returncode}, open("/job/results.json", "w"))
'''


def mutate_task(cfg: Config, task_dir: Path) -> dict:
    slug = task_dir.name
    patch = (task_dir / "solution" / "solution.patch").read_text()
    wt = repo.make_worktree(cfg, f"mut-{slug}")
    repo.git(wt, "apply", "--whitespace=nowarn", str((task_dir / "solution" / "solution.patch").resolve()))
    test_file = next((task_dir / "tests").glob("test_feature_*.py"))
    (wt / "tests" / test_file.name).write_text(test_file.read_text())
    mutants = generate_mutants(wt, patch)
    job = cfg.work_dir / "mutjobs" / slug
    job.mkdir(parents=True, exist_ok=True)
    (job / "mutants.json").write_text(json.dumps({"mutants": mutants, "test": f"tests/{test_file.name}",
                                                  "timeout": MUTANT_TIMEOUT_SEC}))
    (job / "runner.py").write_text(RUNNER)
    rc, log = dockerenv.run_script(cfg, wt, job / "runner.py")
    res = json.loads((job / "results.json").read_text())
    by_id = {r["id"]: r for r in res["results"]}
    for m in mutants:
        m.update(by_id.get(m["id"], {"killed": None}))
    killed = sum(1 for m in mutants if m.get("killed"))
    ops = {}
    for m in mutants:
        o = m["op"].split(" ")[0]
        d = ops.setdefault(o, {"total": 0, "killed": 0})
        d["total"] += 1
        d["killed"] += bool(m.get("killed"))
    return {"task": slug, "mutants": len(mutants), "killed": killed,
            "kill_rate": round(killed / len(mutants), 3) if mutants else None,
            "clean_run_passes": res["clean_rc"] == 0, "by_operator": ops,
            "survivors": [m for m in mutants if not m.get("killed")], "all": mutants}
