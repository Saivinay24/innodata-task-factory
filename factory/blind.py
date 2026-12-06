"""Blind-solve spec gate (ledger L9) and the model ladder (ledger L10).

Question this stage answers: is instruction.md alone enough to solve the task?

  solve     A solver that sees ONLY instruction.md and the repository at the base commit (never
            the hidden tests, never the reference patch) picks the files it needs, then writes
            search/replace edits. One format retry is allowed when its edits do not apply; that
            retry is told only the apply error, nothing about tests.
  score     The blind patch is scored by the task's real verifier through Harbor: a copy of the
            task whose solution/solution.patch is the blind patch, run with `-a oracle`.
            Reward = the same number an agent would get (0 on any regression, else the share of
            hidden feature tests that pass).
  coverage  A judge maps every hidden test to the instruction text that states what it asserts.
            The judge must quote instruction.md verbatim; the quote is checked deterministically
            (normalised substring, minimum length). A test with no valid quote for any of its
            assertions is UNCOVERED. Coverage is a property of (instruction, tests), so it is
            computed once per instruction and reused for every solver.
  classify  A failing hidden test that is covered is a model-weakness failure (the spec states it,
            the solver missed it). A failing uncovered test is a spec-gap failure. A regression in
            the existing suite is a model-weakness failure (the instruction says existing
            behaviour must not change).
  repair    On any spec-gap failure, an instruction-repair step adds the missing behaviour to
            instruction.md (behaviour only, never tests or implementation), the test lint and the
            coverage judge re-run, and the blind solver tries again (max 2 rounds). A repaired
            task then re-runs the full Harbor matrix (nop 0.0, oracle 1.0, twice).
"""

import ast
import json
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from . import gates, harbor_gate, llm, repo
from .config import Config
from .constants import HARBOR_REPEATS, MAX_BLIND_FILES, MAX_INSTRUCTION_REPAIRS, MIN_QUOTE_CHARS
from .package import normalise_prose

SOLVER_SYSTEM = (
    "You are a software engineer resolving a feature request in the open-source Python library "
    "click. You have the request text and the repository source, nothing else."
)

PICK_PROMPT = """Feature request:

=== instruction.md ===
{instruction}

The repository is click at release {tag}. Every source file under src/click/:
{files}

Public API by module:
{index}

Which source files must you read and edit to implement this request? Reply with a JSON object
in a ```json fence: {{"files": ["src/click/<file>.py", ...]}} with 1 to {max_files} paths from the list.
"""

SOLVE_PROMPT = """Implement this feature request in click (edit only files under src/click/).

=== instruction.md ===
{instruction}

=== current source files ===
{sources}

Return a JSON object in a ```json fence:
{{"edits": [{{"path": "src/click/<file>.py", "search": "<exact existing text, copied verbatim, unique in the file, a few lines long>", "replace": "<new text>"}}],
  "notes": "one paragraph on the design"}}
Rules: each "search" must match the current file byte-for-byte (including indentation) and occur
exactly once; to create a new file use an empty "search". Keep every existing behaviour and test
passing; pytest runs with filterwarnings=error, so emit no warnings.
(attempt {attempt})
"""

FORMAT_RETRY = """

Your previous reply could not be applied: {error}
Return the complete corrected JSON object (all edits, not only the failing one)."""

JUDGE_SYSTEM = (
    "You audit whether a feature specification states everything its hidden acceptance tests "
    "check. You are strict: 'implied', 'conventional' or 'obvious' is not 'stated'."
)

JUDGE_PROMPT = """=== instruction.md (the only text a solver sees) ===
{instruction}

=== hidden test module ===
{tests}

For EVERY test function, list each distinct behaviour its assertions check (exit code, exact output
fragment, returned value, raised exception and its message, call-time vs later error, and so on).
For each behaviour, give its source:
- "spec": copy ONE contiguous span from instruction.md, verbatim, character for character, that
  states it. Do not paraphrase; do not join spans; do not re-escape characters.
- "existing": the behaviour is click's existing, unchanged behaviour that a solver can read in the
  repository (for example exit code 0 when a command finishes normally, or click's standard
  "Usage: ... Error: ..." block for a usage error). Quote null. Never use this for anything the
  new feature introduces or changes.
- "none": the behaviour is new and instruction.md does not state it. Quote null.

Reply with a JSON object in a ```json fence:
{{"tests": [{{"test": "<function name>", "checks": [{{"behaviour": "<short>", "source": "spec"|"existing"|"none", "quote": "<verbatim span or null>"}}]}}]}}
"""

REPAIR_SYSTEM = (
    "You edit a feature specification so that it fully states the required behaviour. You add "
    "missing behaviour statements; you never describe tests, test names or implementation."
)

REPAIR_PROMPT = """A blind solver implemented this specification and failed hidden acceptance tests that
check behaviour the specification never states. Add the missing behaviour to the specification.

=== instruction.md (current) ===
{instruction}

=== behaviour checked by the hidden tests but NOT stated in instruction.md ===
{gaps}

=== the hidden tests concerned (context only; never mention them) ===
{tests}
{lint}
Rules:
- Return the COMPLETE new instruction.md with the same sections. Keep every existing statement.
- Add each missing behaviour as a precise, testable statement in the right section (Requirements,
  Public API, Exact messages, Examples). User-visible strings must appear verbatim in Exact messages.
- Describe behaviour only: no test names, no private functions, no files to edit, no hints about how.
Reply with the markdown only, no preamble.
"""


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("`", "")).strip()


def _now():
    return datetime.now().strftime("%Y%m%d-%H%M")


# ---------------------------------------------------------------- solve

def _file_list(cfg: Config) -> list:
    return repo.src_files(cfg)


def solve(cfg: Config, slug: str, instruction: str, model: str, attempt: int) -> dict:
    """Instruction-only solve. Returns {patch, files, cost_usd, calls, error, fresh_calls}."""
    repo.ensure_clone(cfg)
    rec_cost, calls, fresh = 0.0, 0, 0
    files_all = _file_list(cfg)

    def call(step, system, prompt):
        nonlocal rec_cost, calls, fresh
        r = llm.complete_record(cfg, step, model, system, prompt)
        rec_cost += r.get("cost_usd") or 0.0
        calls += 1
        fresh += not r["cached"]
        return r["text"]

    pick_prompt = PICK_PROMPT.format(instruction=instruction, tag=cfg.base_tag, files="\n".join(files_all),
                                     index=repo.api_index(cfg), max_files=MAX_BLIND_FILES)
    pick_prompt += f"\n(attempt {attempt})\n"
    try:
        picked = llm.extract_json(call("blind_pick", SOLVER_SYSTEM, pick_prompt)).get("files", [])
    except llm.LLMError:
        picked = []
    picked = [f for f in picked if f in files_all][:MAX_BLIND_FILES]
    files = list(dict.fromkeys(picked + ["src/click/__init__.py"]))
    sources = "\n\n".join(f"--- {p} ---\n{repo.read_at(cfg, cfg.base_commit, p)}" for p in files)
    prompt = SOLVE_PROMPT.format(instruction=instruction, sources=sources, attempt=attempt)

    wt = repo.make_worktree(cfg, f"blind-{slug}-{model}-{attempt}")
    error = None
    for fmt_try in range(2):
        try:
            reply = llm.extract_json(call("blind_solve", SOLVER_SYSTEM, prompt))
            repo.apply_edits(wt, reply.get("edits", []))
            error = None
            break
        except (llm.LLMError, repo.EditError, AttributeError, TypeError) as exc:
            error = f"{type(exc).__name__}: {exc}"[:800]
            prompt = prompt + FORMAT_RETRY.format(error=error)
    patch = repo.diff(wt) if error is None else ""
    return {"patch": patch, "files": files, "cost_usd": round(rec_cost, 4), "calls": calls,
            "fresh_calls": fresh, "error": error}


# ---------------------------------------------------------------- score

def score(cfg: Config, task_dir: Path, patch: str, tag: str) -> dict:
    """Score a patch with the task's real verifier through Harbor (`-a oracle` on a task copy)."""
    root = cfg.work_dir / "blind_tasks"
    root.mkdir(parents=True, exist_ok=True)
    dst = root / f"{task_dir.name}__{tag}"
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(task_dir, dst)
    (dst / "solution" / "solution.patch").write_text(patch)
    if not patch.strip():  # nothing to apply: the run is a nop for this solver
        (dst / "solution" / "solve.sh").write_text("#!/bin/bash\nexit 0\n")
        (dst / "solution" / "solve.sh").chmod(0o755)
    r = harbor_gate.run(cfg, dst, "oracle", cfg.work_dir / "harbor_jobs_blind")
    ver = sorted(Path(r["out"]).glob("*/*/verifier"))
    f2p_report, summary, f2p_log = {}, {}, ""
    if ver:
        v = ver[-1]
        f2p_report = json.loads((v / "f2p_report.json").read_text()) if (v / "f2p_report.json").exists() else {}
        summary = json.loads((v / "summary.json").read_text()) if (v / "summary.json").exists() else {}
        f2p_log = (v / "f2p.log").read_text() if (v / "f2p.log").exists() else ""
    f2p = json.loads((task_dir / "tests" / "fail_to_pass.json").read_text())
    failing = [t for t in f2p if f2p_report.get(t) != "passed"]
    return {"reward": r["reward"], "harbor_out": r["out"], "seconds": r["seconds"],
            "f2p_total": len(f2p), "f2p_passed": len(f2p) - len(failing), "failing": failing,
            "p2p_broken": summary.get("p2p_broken", []), "f2p_log_tail": f2p_log[-3000:]}


# ---------------------------------------------------------------- coverage + classify

def _test_file(task_dir: Path) -> Path:
    return next((task_dir / "tests").glob("test_feature_*.py"))


def test_sources(task_dir: Path) -> dict:
    src = _test_file(task_dir).read_text()
    tree = ast.parse(src)
    return {n.name: ast.get_source_segment(src, n) for n in tree.body
            if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")}


def coverage(cfg: Config, task_dir: Path, instruction: str) -> dict:
    """Per hidden test: the judge's checks with deterministically validated quotes."""
    tests_src = _test_file(task_dir).read_text()
    data = llm.complete_json(cfg, "blind_judge", cfg.model_judge, JUDGE_SYSTEM,
                             JUDGE_PROMPT.format(instruction=instruction, tests=tests_src))
    spec = _norm(instruction)
    names = set(test_sources(task_dir))
    out = {}
    for t in data.get("tests", []):
        name = t.get("test", "")
        if name not in names:
            continue
        checks = []
        for c in t.get("checks", []):
            q, src = c.get("quote"), c.get("source", "spec")
            if src == "existing":  # unchanged click behaviour, readable in the repo by any solver
                valid = True
            else:
                valid = bool(q) and len(_norm(q)) >= MIN_QUOTE_CHARS and _norm(q) in spec
            checks.append({"behaviour": c.get("behaviour"), "source": src, "quote": q, "quote_valid": valid})
        out[name] = {"checks": checks, "covered": bool(checks) and all(c["quote_valid"] for c in checks)}
    for name in names - set(out):  # the judge skipped it: cannot be shown covered
        out[name] = {"checks": [], "covered": False, "note": "judge returned no entry"}
    lint = gates.lint_tests(tests_src, instruction, gates.base_identifiers(cfg))
    return {"tests": out, "uncovered": sorted(n for n, v in out.items() if not v["covered"]), "lint": lint}


def classify(result: dict, cov: dict) -> dict:
    """Split one solver run's failures into spec-gap and model-weakness."""
    spec_gap, weakness = [], []
    for nodeid in result["failing"]:
        name = re.sub(r"\[.*\]$", "", nodeid.split("::")[-1])
        (weakness if cov["tests"].get(name, {}).get("covered") else spec_gap).append(name)
    if result["p2p_broken"]:
        weakness.append(f"regression:{len(result['p2p_broken'])} existing tests")
    crashed = bool(result["p2p_broken"]) and result["f2p_passed"] == 0
    if result["reward"] == 1.0:
        label = "pass"
    elif crashed:
        # Nothing passes and existing tests break (e.g. the patch makes `import click` fail):
        # no failure here can be attributed to the instruction.
        label = "regression"
        spec_gap = []
    elif spec_gap:
        label = "spec-gap"
    elif result["p2p_broken"]:
        # The solver broke an existing click test (a constraint that lives in the repo, e.g.
        # tests/test_imports.py's allowed-import list). A model-weakness subtype, reported apart.
        label = "regression"
    else:
        label = "model-weakness"
    return {"label": label, "spec_gap_tests": sorted(set(spec_gap)), "model_weakness": weakness}


# ---------------------------------------------------------------- repair

def _lint_tests(task_dir: Path, lint: list) -> set:
    """Test functions that contain the lines a lint finding points at."""
    src = _test_file(task_dir).read_text()
    lines = {int(m) for p in lint for m in re.findall(r"^line (\d+):", p)}
    return {n.name for n in ast.parse(src).body if isinstance(n, ast.FunctionDef)
            and any(n.lineno <= ln <= n.end_lineno for ln in lines)}


def repair_instruction(cfg: Config, task_dir: Path, instruction: str, cov: dict, gap_tests: list,
                       round_no: int) -> str:
    srcs = test_sources(task_dir)
    lint = ""
    if cov["lint"]:  # deterministic lint findings: literals / API names the tests use but the text never states
        lint = ("\n=== deterministic lint: strings and API names the hidden tests use that instruction.md must "
                "state verbatim ===\n" + "\n".join(f"- {p}" for p in cov["lint"]) + "\n")
        gap_tests = sorted(set(gap_tests) | _lint_tests(task_dir, cov["lint"]))
    gaps = []
    for name in gap_tests:
        for c in cov["tests"].get(name, {}).get("checks", []):
            if not c["quote_valid"]:
                gaps.append(f"- {c['behaviour']}")
    tests = "\n\n".join(srcs[n] for n in gap_tests if n in srcs)
    prompt = REPAIR_PROMPT.format(instruction=instruction, gaps="\n".join(dict.fromkeys(gaps)) or "- (see lint and tests)",
                                  tests=tests, lint=lint) + f"\n(instruction repair round {round_no})\n"
    text = llm.complete(cfg, "blind_repair", cfg.model_repair, REPAIR_SYSTEM, prompt).strip()
    text = re.sub(r"^```(?:markdown|md)?\n|\n```$", "", text).strip() + "\n"
    return normalise_prose(text)


# ---------------------------------------------------------------- gate

def run_one(cfg: Config, task_dir: Path, instruction: str, model: str, attempt: int, tag_extra="") -> dict:
    sol = solve(cfg, task_dir.name, instruction, model, attempt)
    res = score(cfg, task_dir, sol["patch"], f"{model}-a{attempt}{tag_extra}")
    print(f"blind {task_dir.name} {model} a{attempt}: reward={res['reward']} "
          f"({res['f2p_passed']}/{res['f2p_total']}) cost=${sol['cost_usd']} err={sol['error']}", flush=True)
    return {"task": task_dir.name, "model": model, "attempt": attempt, **{k: sol[k] for k in
            ("files", "cost_usd", "calls", "fresh_calls", "error")}, "patch_lines": sol["patch"].count("\n"), **res}


def gate_task(cfg: Config, task_dir: Path, model: str = None) -> dict:
    """L9 for one task: blind solve with the gate model, classify, repair the instruction on spec gaps."""
    model = model or cfg.model_blind
    instr_path = task_dir / "instruction.md"
    original = instr_path.read_text()
    instruction = original
    rounds = []
    for round_no in range(MAX_INSTRUCTION_REPAIRS + 1):
        cov = coverage(cfg, task_dir, instruction)
        run = run_one(cfg, task_dir, instruction, model, 1, tag_extra=f"-r{round_no}")
        cls = classify(run, cov)
        rounds.append({"round": round_no, "instruction_chars": len(instruction), "uncovered": cov["uncovered"],
                       "lint": cov["lint"], "run": run, "classification": cls, "coverage": cov["tests"]})
        # Repair when a blind failure is a spec gap, or when the deterministic lint finds a test
        # literal / API name the instruction does not state (a gap even if the solver guessed it).
        if (cls["label"] != "spec-gap" and not cov["lint"]) or round_no == MAX_INSTRUCTION_REPAIRS:
            break
        instruction = repair_instruction(cfg, task_dir, instruction, cov, cls["spec_gap_tests"], round_no + 1)
    final = rounds[-1]
    # Only an instruction that passes the lint and leaves no spec-gap failure replaces the original.
    if final["lint"] or final["classification"]["label"] == "spec-gap":
        instruction = original
    if instruction != original:
        instr_path.write_text(instruction)
    repaired = instruction != original
    out = {"task": task_dir.name, "model": model, "rounds": rounds, "instruction_repaired": repaired,
           "final_label": rounds[-1]["classification"]["label"], "final_reward": rounds[-1]["run"]["reward"],
           "latent_uncovered_passed": [n for n in rounds[-1]["uncovered"]
                                       if n not in rounds[-1]["classification"]["spec_gap_tests"]]}
    if repaired:
        (cfg.work_dir / "blind_instr_history").mkdir(parents=True, exist_ok=True)
        (cfg.work_dir / "blind_instr_history" / f"{task_dir.name}.original.md").write_text(original)
        m = harbor_gate.matrix(cfg, task_dir, cfg.work_dir / "harbor_jobs", HARBOR_REPEATS)
        out["matrix_after_repair"] = {k: m[k] for k in ("ok", "nop", "oracle")}
    return out


def gate_all(cfg: Config, task_dirs: list, model: str = None) -> dict:
    rows = [gate_task(cfg, d, model) for d in task_dirs]
    data = {"at": _now(), "model": model or cfg.model_blind, "rows": rows,
            "summary": {r["task"]: {"label": r["final_label"], "reward": r["final_reward"],
                                    "instruction_repaired": r["instruction_repaired"],
                                    "repair_rounds": len(r["rounds"]) - 1,
                                    "matrix_after_repair": r.get("matrix_after_repair")} for r in rows}}
    cfg.evidence_dir.mkdir(parents=True, exist_ok=True)
    path = cfg.evidence_dir / f"blind_gate_{data['at']}.json"
    path.write_text(json.dumps(data, indent=1, default=str))
    data["evidence"] = str(path)
    return data


# ---------------------------------------------------------------- ladder (L10)

def ladder(cfg: Config, task_dirs: list, models: list, k: int, parallel: int = 3) -> dict:
    """Every model x task x attempt: blind solve (parallel LLM), then Harbor score (serial)."""
    jobs = [(d, m, a) for d in task_dirs for m in models for a in range(1, k + 1)]
    instr = {d.name: (d / "instruction.md").read_text() for d in task_dirs}
    covs = {d.name: coverage(cfg, d, instr[d.name]) for d in task_dirs}

    def _solve(job):
        d, m, a = job
        return job, solve(cfg, d.name, instr[d.name], m, a)

    with ThreadPoolExecutor(max_workers=parallel) as ex:
        solved = list(ex.map(_solve, jobs))
    rows = []
    for (d, m, a), sol in solved:
        res = score(cfg, d, sol["patch"], f"ladder-{m}-a{a}")
        cls = classify(res, covs[d.name])
        print(f"ladder {d.name} {m} a{a}: reward={res['reward']} {cls['label']} cost=${sol['cost_usd']}", flush=True)
        rows.append({"task": d.name, "model": m, "attempt": a, **{x: sol[x] for x in
                     ("files", "cost_usd", "calls", "fresh_calls", "error")},
                     "patch_lines": sol["patch"].count("\n"), **res, "classification": cls})
    return summarise_ladder(cfg, rows, models, [d.name for d in task_dirs], k, covs)


def summarise_ladder(cfg: Config, rows, models, tasks, k, covs) -> dict:
    cell = {t: {m: [r["reward"] or 0.0 for r in rows if r["task"] == t and r["model"] == m] for m in models}
            for t in tasks}
    per_model = {}
    for m in models:
        mr = [r for r in rows if r["model"] == m]
        cost = sum(r["cost_usd"] for r in mr)
        solved_any = sum(1 for t in tasks if any(x == 1.0 for x in cell[t][m]))
        full_runs = sum(1 for r in mr if r["reward"] == 1.0)
        per_model[m] = {"runs": len(mr), "mean_reward": round(sum(r["reward"] or 0 for r in mr) / max(len(mr), 1), 3),
                        "full_solves": full_runs, "tasks_solved_any_attempt": solved_any,
                        "solver_cost_usd": round(cost, 4),
                        "full_solves_per_dollar": round(full_runs / cost, 2) if cost else None,
                        "labels": {lab: sum(1 for r in mr if r["classification"]["label"] == lab)
                                   for lab in ("pass", "model-weakness", "regression", "spec-gap")}}
    lo, hi = models[0], models[-1]
    disc = {}
    for t in tasks:
        means = {m: round(sum(cell[t][m]) / len(cell[t][m]), 3) for m in models}
        disc[t] = {"mean_reward": means, "gap_strong_minus_weak": round(means[hi] - means[lo], 3),
                   "separates": means[hi] == 1.0 and means[lo] < 1.0,
                   "uncovered_tests": covs[t]["uncovered"]}
    return {"at": _now(), "models": models, "k": k, "tasks": tasks, "n_runs": len(rows),
            "cells": cell, "per_model": per_model, "discrimination": disc,
            "total_solver_cost_usd": round(sum(r["cost_usd"] for r in rows), 4), "rows": rows}


def resummarise(cfg: Config, ladder_path: Path) -> dict:
    """Re-classify and re-summarise a saved ladder (no LLM, no Harbor) after a classifier change."""
    old = json.loads(Path(ladder_path).read_text())
    task_dirs = {d.name: d for d in cfg.tasks_dir.iterdir() if (d / "task.toml").exists()}
    covs = {t: coverage(cfg, task_dirs[t], (task_dirs[t] / "instruction.md").read_text()) for t in old["tasks"]}
    for r in old["rows"]:
        r["classification"] = classify(r, covs[r["task"]])
    new = summarise_ladder(cfg, old["rows"], old["models"], old["tasks"], old["k"], covs)
    new["at"], new["resummarised_from"] = old["at"], Path(ladder_path).name
    return new


def heatmap(ladder_data: dict, out_png: Path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    tasks, models, k = ladder_data["tasks"], ladder_data["models"], ladder_data["k"]
    cols = [(m, a) for m in models for a in range(k)]
    grid = [[(ladder_data["cells"][t][m][a] if a < len(ladder_data["cells"][t][m]) else float("nan"))
             for (m, a) in cols] for t in tasks]
    fig, ax = plt.subplots(figsize=(1.1 * len(cols) + 3.2, 0.62 * len(tasks) + 1.6), dpi=200)
    im = ax.imshow(grid, cmap="Blues", vmin=0, vmax=1, aspect="auto")
    ax.set_xticks(range(len(cols)))
    ax.set_xticklabels([f"{m}\nrun {a + 1}" for m, a in cols], fontsize=8)
    ax.set_yticks(range(len(tasks)))
    ax.set_yticklabels(tasks, fontsize=8)
    label = {(r["task"], r["model"], r["attempt"]): r.get("classification", {}).get("label")
             for r in ladder_data.get("rows", [])}
    for i, row in enumerate(grid):
        for j, v in enumerate(row):
            m, a = cols[j]
            lab = label.get((tasks[i], m, a + 1))
            note = "" if lab in (None, "pass") else f"\n{lab}"
            ax.text(j, i, f"{v:.2f}{note}", ha="center", va="center", fontsize=8,
                    color="white" if v > 0.6 else "#1f2937")
    ax.set_xticks([x - 0.5 for x in range(1, len(cols))], minor=True)
    ax.set_yticks([y - 0.5 for y in range(1, len(tasks))], minor=True)
    ax.grid(which="minor", color="white", linewidth=1.5)
    ax.tick_params(which="minor", length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    cb = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
    cb.set_label("Harbor reward (share of hidden tests passed)", fontsize=8)
    cb.ax.tick_params(labelsize=7)
    fig.tight_layout()
    fig.savefig(out_png, facecolor="white")
    plt.close(fig)


# ---------------------------------------------------------------- negative control

# Sections removed from instruction.md for the spec-gate control: the verbatim messages and the
# worked examples are where a hidden contract lives, so removing them must create a spec gap.
CONTROL_ABLATE = ("## Exact messages", "## Examples")


def ablate(instruction: str, sections=CONTROL_ABLATE) -> str:
    """Drop whole level-2 sections (heading to the next level-2 heading)."""
    out, skip = [], False
    for line in instruction.splitlines(keepends=True):
        if line.startswith("## "):
            skip = any(line.startswith(s) for s in sections)
        if not skip:
            out.append(line)
    return "".join(out)


def control(cfg: Config, task_dirs: list, model: str = None) -> dict:
    """Prove the gate is live: on a copy of each task with the Exact messages and Examples
    sections removed, the gate must detect a spec gap and the repair loop must close it.
    The canonical tasks are never touched."""
    root = cfg.work_dir / "control_tasks"
    root.mkdir(parents=True, exist_ok=True)
    rows = []
    for d in task_dirs:
        dst = root / d.name
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(d, dst)
        full = (d / "instruction.md").read_text()
        (dst / "instruction.md").write_text(ablate(full))
        r = gate_task(cfg, dst, model)
        r["ablated_chars"] = len(full) - len(ablate(full))
        r["lint_on_ablated"] = r["rounds"][0]["lint"]
        r["detected"] = r["rounds"][0]["classification"]["label"] == "spec-gap" or bool(r["rounds"][0]["lint"])
        r["closed"] = r["instruction_repaired"] and r["final_label"] == "pass"
        r["final_instruction"] = (dst / "instruction.md").read_text()
        rows.append(r)
        print(f"control {d.name}: round0 reward={r['rounds'][0]['run']['reward']} label={r['rounds'][0]['classification']['label']} "
              f"lint={len(r['lint_on_ablated'])} -> final {r['final_label']} reward={r['final_reward']} "
              f"repaired={r['instruction_repaired']}", flush=True)
    data = {"at": _now(), "model": model or cfg.model_blind, "ablated_sections": CONTROL_ABLATE, "rows": rows}
    path = cfg.evidence_dir / f"blind_control_{data['at']}.json"
    path.write_text(json.dumps(data, indent=1, default=str))
    data["evidence"] = str(path)
    return data
