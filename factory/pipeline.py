"""Orchestrator: candidate -> spec -> implementation + tests -> gates -> bounded repair -> package."""

import json
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from . import gates, generate, llm, package, propose, repo
from .config import Config
from .constants import MAX_REPAIR_ROUNDS


class Log:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, event, **data):
        rec = {"at": datetime.now().isoformat(timespec="seconds"), "event": event, **data}
        with open(self.path, "a") as fh:
            fh.write(json.dumps(rec, default=str) + "\n")
        print(f"[{rec['at']}] {self.path.parent.name}: {event} {json.dumps(data, default=str)[:300]}", flush=True)


def build_candidate(cfg: Config, cand: dict, run_dir: Path) -> dict:
    """Generate and gate one task. Returns a result dict; writes the package only on success."""
    slug = cand["slug"]
    cdir = run_dir / slug
    cdir.mkdir(parents=True, exist_ok=True)
    log = Log(cdir / "log.jsonl")
    (cdir / "candidate.json").write_text(json.dumps(cand, indent=1))
    test_rel = f"tests/test_feature_{slug.replace('-', '_')}.py"
    rounds = []
    try:
        instruction = generate.write_spec(cfg, cand)
        (cdir / "instruction.md").write_text(instruction)
        log("spec", chars=len(instruction))
        impl = generate.implement(cfg, cand, instruction)
        (cdir / "implement.json").write_text(json.dumps(impl, indent=1))
        tests = generate.write_tests(cfg, instruction)
        (cdir / "tests_round0.py").write_text(tests)
        log("authored", edits=len(impl.get("edits", [])))

        wt = repo.make_worktree(cfg, slug)
        failure = None
        try:
            repo.apply_edits(wt, impl.get("edits", []))
        except repo.EditError as exc:
            failure = f"Reference implementation edits did not apply: {exc}"

        for round_no in range(MAX_REPAIR_ROUNDS + 1):
            patch = repo.diff(wt)
            gate = None
            if failure is None and not patch.strip():
                failure = "The reference implementation produced an empty diff."
            if failure is None:
                problems = gates.lint_tests(tests, instruction, gates.base_identifiers(cfg))
                if problems:
                    failure = "Hidden test module violates the test rules:\n- " + "\n- ".join(problems)
            if failure is None:
                gate = gates.behaviour_gate(cfg, wt, test_rel, tests)
                if not gate["ok"]:
                    failure = gate["failure"]
            rounds.append({"round": round_no, "failure": failure, "gate": gate and {k: v for k, v in gate.items() if k != "failure"}})
            log("gate", round=round_no, ok=failure is None, failure=(failure or "")[:400])
            if failure is None:
                break
            if round_no == MAX_REPAIR_ROUNDS:
                log("discard", reason="repair budget exhausted")
                result = {"slug": slug, "ok": False, "reason": "repair budget exhausted", "rounds": rounds}
                (cdir / "result.json").write_text(json.dumps(result, indent=1))
                return result
            rep = generate.repair(cfg, cand, instruction, patch, wt, test_rel, tests, failure, round_no + 1)
            (cdir / f"repair_round{round_no + 1}.json").write_text(json.dumps(rep, indent=1))
            log("repair", round=round_no + 1, fault=rep.get("fault"), diagnosis=rep.get("diagnosis"))
            failure = None
            try:
                repo.apply_edits(wt, rep.get("src_edits") or [])
            except repo.EditError as exc:
                failure = f"Repair edits did not apply (worktree unchanged): {exc}"
            if rep.get("test_module"):
                tests = rep["test_module"].strip() + "\n"
                (cdir / f"tests_round{round_no + 1}.py").write_text(tests)

        task_dir = cfg.tasks_dir / slug
        package.write_task(cfg, cand, instruction, patch, test_rel, tests, gate["f2p"], gates.pass_to_pass(cfg), task_dir)
        layout = package.check_layout(task_dir)
        result = {"slug": slug, "ok": not layout, "layout_problems": layout, "task_dir": str(task_dir),
                  "rounds": rounds, "repairs": len(rounds) - 1, "f2p": len(gate["f2p"]),
                  "category": cand["category"], "primary_file": cand["primary_file"]}
        log("packaged", task_dir=str(task_dir), repairs=len(rounds) - 1, f2p=len(gate["f2p"]))
    except Exception as exc:  # noqa: BLE001 - a crash discards this candidate, never the run
        result = {"slug": slug, "ok": False, "reason": f"crash: {exc}", "trace": traceback.format_exc(), "rounds": rounds}
        log("crash", error=str(exc))
    (cdir / "result.json").write_text(json.dumps(result, indent=1))
    return result


def run(cfg: Config, n: int, parallel: int = 3, run_id: str = None) -> dict:
    repo.ensure_clone(cfg)
    gates.baseline(cfg)
    run_id = run_id or datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = cfg.runs_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    pool = propose.propose(cfg)
    (run_dir / "proposals.json").write_text(json.dumps(pool, indent=1))
    picked, rejected = propose.select(cfg, pool, len(pool))
    (run_dir / "selection.json").write_text(json.dumps({"order": [c["slug"] for c in picked], "rejected": rejected}, indent=1))
    print(f"pool={len(pool)} eligible={len(picked)} rejected={rejected}", flush=True)

    results, queue = [], list(picked)
    while queue and sum(r["ok"] for r in results) < n:
        need = n - sum(r["ok"] for r in results)
        batch, queue = queue[:max(need, 1)], queue[max(need, 1):]
        with ThreadPoolExecutor(max_workers=parallel) as ex:
            results.extend(ex.map(lambda c: build_candidate(cfg, c, run_dir), batch))
    if cfg.spec_neutrality:  # G2b: instruction states behaviour, never an implementation technique
        from . import specfix

        neutral = specfix.fix_all(cfg, [Path(r["task_dir"]) for r in results if r["ok"]], evidence=not cfg.replay)
        (run_dir / "spec_neutrality.json").write_text(json.dumps(neutral, indent=1))
    if cfg.blind_gate:  # L9: instruction-only solver; spec gaps repair instruction.md before emit
        from . import blind

        valid_dirs = [Path(r["task_dir"]) for r in results if r["ok"]]
        gate = blind.gate_all(cfg, valid_dirs)
        (run_dir / "blind_gate.json").write_text(json.dumps(gate["summary"], indent=1, default=str))
        for r in results:
            if r["ok"]:
                r["blind"] = gate["summary"].get(r["slug"])
    summary = {"run_id": run_id, "requested": n, "valid": [r["slug"] for r in results if r["ok"]],
               "discarded": [{"slug": r["slug"], "reason": r.get("reason")} for r in results if not r["ok"]],
               "results": results, "llm": llm.total_cost(cfg)}
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
    return summary
