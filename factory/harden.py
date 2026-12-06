"""Optional hardening round: feed surviving mutants back to the test writer (GAPS item 1).

For a task whose hidden tests let mutants of the reference patch survive:
  1. The test writer sees instruction.md, the reference patch (context only, to find where a
     mutated line is reached from) and each surviving mutant as a behaviour change
     (file, line, original text, mutated text). Unlike first-pass test writing, hardening is
     implementation-aware by nature; the lint below still forbids asserting unstated behaviour. It may ADD test functions that detect a
     survivor, asserting only behaviour instruction.md states; for each survivor it cannot
     kill without asserting unstated behaviour, it says so with a reason (equivalent mutant,
     private default never reached, unspecified message, and so on).
  2. Append only: existing tests are never edited or removed, so the suite cannot get weaker.
  3. The extended module must pass every generation gate again: test lint (public API, spec
     coverage of asserted literals and new API names, test count cap) and the behaviour gate
     (new tests fail at base, pass with the reference patch, 2434 existing tests stay green).
  4. Only then is the package rewritten (test file + fail_to_pass.json); the caller re-runs
     mutation and the Harbor nop/oracle matrix. The pre-hardening numbers stay in evidence/.
"""

import ast
import json
import re
from pathlib import Path

from . import gates, llm, repo
from .config import Config
from .constants import MAX_FEATURE_TESTS

HARDEN_SYSTEM = (
    "You extend hidden acceptance tests for a click feature. You only test behaviour the "
    "specification states, through the public API."
)

HARDEN_PROMPT = """These hidden tests verify the specification below. Mutation testing changed single lines
of a reference implementation, and the mutants listed here were NOT detected by any test.

=== instruction.md ===
{instruction}

=== current hidden test module (keep as is; you only add) ===
{tests}

=== reference implementation (git diff vs base; context only, to see where each mutant is
reached from, e.g. which call sites rely on a default) ===
{patch}

=== surviving mutants (behaviour changes no test detects) ===
{mutants}

Before judging a mutant "not killable", check every call site in the diff and in click that reaches
the mutated line: a default that a public caller relies on (it does not pass that argument) IS
observable, and existing behaviour that the specification says must not change IS specified.

For each surviving mutant decide:
- killable: a correct implementation of the specification can never behave like the mutant on
  some public, specified input. Write a NEW test function that fails on the mutant and passes on
  any correct implementation, asserting only behaviour the specification states.
- not killable under the spec: the mutant is equivalent, or changes only behaviour the
  specification leaves open (a private default never reached through the public API, an internal
  name, a message the spec says is unspecified). Say why in one sentence.

Rules: same rules as the existing tests (public API only, `import click`, CliRunner, exact strings
copied from the spec, deterministic, no warnings). At most {room} new test functions, named
test_<behaviour>, not clashing with existing names. Do not repeat existing tests.

Reply with a JSON object in a ```json fence:
{{"verdicts": [{{"mutant": <id>, "killable": true|false, "reason": "<one sentence>"}}],
  "new_tests": "<python source of the new test functions only (plus any imports they need), or null>"}}
"""


def _mutant_text(survivors: list) -> str:
    return "\n".join(f"[{m['id']}] {m['path']} line {m['line']} ({m['op']}):\n    original: {m['original'].strip()}\n"
                     f"    mutated:  {m['mutated'].strip()}" for m in survivors)


def harden_task(cfg: Config, task_dir: Path, mutation_row: dict) -> dict:
    """One hardening round for one task. Returns a report; rewrites the package only if every gate passes."""
    survivors = mutation_row.get("survivors", [])
    test_file = next((task_dir / "tests").glob("test_feature_*.py"))
    tests = test_file.read_text()
    instruction = (task_dir / "instruction.md").read_text()
    n_now = sum(1 for n in ast.parse(tests).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_"))
    room = MAX_FEATURE_TESTS - n_now
    report = {"task": task_dir.name, "survivors": len(survivors), "tests_before": n_now, "room": room}
    if not survivors:
        return {**report, "status": "no survivors"}
    if room <= 0:
        return {**report, "status": "test cap reached"}
    reply = llm.complete_json(cfg, "harden", cfg.model_tests, HARDEN_SYSTEM,
                              HARDEN_PROMPT.format(instruction=instruction, tests=tests,
                                                   patch=(task_dir / "solution" / "solution.patch").read_text(),
                                                   mutants=_mutant_text(survivors), room=room))
    report["verdicts"] = reply.get("verdicts", [])
    new_src = (reply.get("new_tests") or "").strip()
    new_src = re.sub(r"^```(?:python)?\n|\n```$", "", new_src).strip()
    if not new_src:
        return {**report, "status": "no new tests (all survivors judged not killable under the spec)"}
    base_ids = gates.base_identifiers(cfg)
    # Keep each new test function only if it passes the lint on its own (an added test that
    # asserts unstated behaviour is dropped, never the lint relaxed).
    new_tree = ast.parse(new_src)
    header = "\n".join(ast.get_source_segment(new_src, n) for n in new_tree.body
                       if not (isinstance(n, ast.FunctionDef) and n.name.startswith("test_")))
    kept, dropped = [], []
    for n in new_tree.body:
        if isinstance(n, ast.FunctionDef) and n.name.startswith("test_"):
            seg = ast.get_source_segment(new_src, n)
            probs = gates.lint_tests(tests.rstrip() + "\n\n" + header + "\n\n" + seg + "\n", instruction, base_ids)
            (dropped if probs else kept).append((n.name, seg, probs))
    report["dropped_by_lint"] = [{"test": n, "problems": p} for n, _, p in dropped]
    if not kept:
        return {**report, "status": "rejected by test lint", "new_tests": new_src}
    new_src = (header + "\n\n\n" if header.strip() else "") + "\n\n\n".join(seg for _, seg, _ in kept)
    extended = tests.rstrip() + "\n\n\n" + new_src + "\n"
    problems = gates.lint_tests(extended, instruction, base_ids)
    names = [n.name for n in ast.parse(extended).body if isinstance(n, ast.FunctionDef)]
    if len(names) != len(set(names)):
        problems.append("new test names clash with existing ones")
    if problems:
        return {**report, "status": "rejected by test lint", "problems": problems, "new_tests": new_src}
    wt = repo.make_worktree(cfg, f"harden-{task_dir.name}")
    repo.git(wt, "apply", "--whitespace=nowarn", str((task_dir / "solution" / "solution.patch").resolve()))
    test_rel = f"tests/{test_file.name}"
    gate = gates.behaviour_gate(cfg, wt, test_rel, extended)
    if not gate["ok"]:
        return {**report, "status": "rejected by behaviour gate", "failure": gate.get("failure", "")[-3000:],
                "new_tests": new_src}
    old_f2p = json.loads((task_dir / "tests" / "fail_to_pass.json").read_text())
    if not set(old_f2p) <= set(gate["f2p"]):
        return {**report, "status": "rejected: an existing fail_to_pass id was lost", "new_tests": new_src}
    test_file.write_text(extended)
    (task_dir / "tests" / "fail_to_pass.json").write_text(json.dumps(gate["f2p"], indent=1) + "\n")
    return {**report, "status": "hardened", "tests_after": len(gate["f2p"]), "added": len(gate["f2p"]) - len(old_f2p),
            "new_tests": new_src}
