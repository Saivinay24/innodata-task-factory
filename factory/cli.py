"""Command line: python -m factory <command>.

  run       --n 5            generate, gate and package N tasks into tasks/
  validate  [--tasks a,b]    Harbor nop/oracle matrix (x2) on packaged tasks, evidence to evidence/
  prove     [--tasks a,b]    P3 proof layer: upstream absence, mutation, variation, exploit probes, certificates
  blind     [--tasks a,b]    L9 blind-solve spec gate: instruction-only solver, coverage judge, instruction repair
  ladder    --models haiku,sonnet,opus --k 2   L10 model ladder: rewards, heatmap, cost per verified solve
  harden    [--tasks a,b]    feed surviving mutants back to the test writer (append-only), re-gate, re-mutate, re-matrix
  certify   [--tasks a,b]    rebuild evidence/certificates/<task>.json from the latest evidence files
  rebuild                    run (--run-id replay) + every recorded harden stage: rebuilds tasks/ as shipped
  replay-check               rebuild from the cache (no key) into .work/replay_tasks and diff against tasks/
  expand    --pick 5 --new 6 archetype proposals + queued r2 proposals -> build -> spec gates -> difficulty gate
  layout                     brief layout check on every package in tasks/
  index                      print the deterministic API index the proposer sees
  cost                       LLM calls, tokens and cost behind the cached outputs
"""

import argparse
import json
import shutil
import sys
from datetime import datetime

from . import config, harbor_gate, llm, package, repo
from .constants import HARBOR_REPEATS


def _task_dirs(cfg, names):
    dirs = sorted(p for p in cfg.tasks_dir.iterdir() if (p / "task.toml").exists())
    if names:
        wanted = set(names.split(","))
        dirs = [d for d in dirs if d.name in wanted]
    return dirs


def cmd_run(cfg, args):
    from . import pipeline

    summary = pipeline.run(cfg, args.n, parallel=args.parallel, run_id=args.run_id)
    print(json.dumps({k: summary[k] for k in ("run_id", "valid", "discarded", "llm")}, indent=1))
    return 0 if len(summary["valid"]) >= args.n else 1


def cmd_validate(cfg, args):
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    out_root = cfg.work_dir / "harbor_jobs"
    rows = []
    for d in _task_dirs(cfg, args.tasks):
        m = harbor_gate.matrix(cfg, d, out_root, args.repeats)
        rows.append({"task": d.name, **m})
        print(f"{d.name}: nop={m['nop']} oracle={m['oracle']} ok={m['ok']}", flush=True)
    cfg.evidence_dir.mkdir(parents=True, exist_ok=True)
    path = cfg.evidence_dir / f"harbor_matrix_{stamp}.json"
    path.write_text(json.dumps({"at": stamp, "repeats": args.repeats, "rows": rows}, indent=1))
    print(f"evidence: {path}")
    return 0 if rows and all(r["ok"] for r in rows) else 1


def cmd_prove(cfg, args):
    from . import prove

    out = prove.run_all(cfg, _task_dirs(cfg, args.tasks), skip_exploits=args.skip_exploits)
    print(json.dumps(out, indent=1, default=str))
    return 0


def cmd_certify(cfg, args):
    from . import prove

    print(json.dumps(prove.certify(cfg, _task_dirs(cfg, args.tasks)), indent=1, default=str))
    return 0


def cmd_blind(cfg, args):
    from . import blind

    if args.control:
        out = blind.control(cfg, _task_dirs(cfg, args.tasks), args.model)
        print(json.dumps([{k: r[k] for k in ("task", "detected", "closed", "final_reward")} for r in out["rows"]], indent=1))
        print(f"evidence: {out['evidence']}")
        return 0
    out = blind.gate_all(cfg, _task_dirs(cfg, args.tasks), args.model)
    print(json.dumps(out["summary"], indent=1, default=str))
    print(f"evidence: {out['evidence']}")
    return 0 if all(v["label"] != "spec-gap" for v in out["summary"].values()) else 1


def cmd_ladder(cfg, args):
    from . import blind

    models = args.models.split(",")
    data = blind.ladder(cfg, _task_dirs(cfg, args.tasks), models, args.k, args.parallel)
    cfg.evidence_dir.mkdir(parents=True, exist_ok=True)
    path = cfg.evidence_dir / f"ladder_{data['at']}.json"
    path.write_text(json.dumps(data, indent=1, default=str))
    png = cfg.evidence_dir / f"ladder_heatmap_{data['at']}.png"
    blind.heatmap(data, png)
    print(json.dumps({k: data[k] for k in ("per_model", "discrimination", "total_solver_cost_usd")}, indent=1))
    print(f"evidence: {path}\nheatmap: {png}")
    return 0


def cmd_harden(cfg, args):
    from . import harden, mutate, prove

    src, rows = prove.latest(cfg, "mutation")
    by_task = {r["task"]: r for r in rows or []}
    dirs = [d for d in _task_dirs(cfg, args.tasks) if d.name in by_task]
    reports, after = [], []
    for d in dirs:
        rep = harden.harden_task(cfg, d, by_task[d.name])
        print(f"harden {d.name}: {rep['status']}", flush=True)
        if rep["status"] == "hardened":
            m = mutate.mutate_task(cfg, d)
            rep["mutation_before"] = {k: by_task[d.name][k] for k in ("mutants", "killed", "kill_rate")}
            rep["mutation_after"] = {k: m[k] for k in ("mutants", "killed", "kill_rate")}
            mx = harbor_gate.matrix(cfg, d, cfg.work_dir / "harbor_jobs", args.repeats)
            rep["matrix_after"] = {k: mx[k] for k in ("ok", "nop", "oracle")}
            after.append(m)
            print(f"  mutation {rep['mutation_before']['kill_rate']} -> {m['kill_rate']}; matrix ok={mx['ok']}", flush=True)
        reports.append(rep)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    cfg.evidence_dir.mkdir(parents=True, exist_ok=True)
    path = cfg.evidence_dir / f"harden_{stamp}.json"
    path.write_text(json.dumps({"at": stamp, "mutation_source": src and src.name, "reports": reports}, indent=1, default=str))
    if after:  # a new mutation evidence file: unchanged tasks carried over from the source file, marked
        merged = [next((m for m in after if m["task"] == t), {**r, "carried_from": src.name}) for t, r in by_task.items()]
        (cfg.evidence_dir / f"mutation_{stamp}.json").write_text(json.dumps(merged, indent=1, default=str))
    print(f"evidence: {path}")
    return 0


def replay_harden(cfg) -> list:
    """Re-apply every harden stage that shipped: for each task, the latest harden evidence whose status is
    'hardened', fed the same mutation survivors it saw (from that report's mutation_source file)."""
    from . import harden

    last = {}
    for h in sorted(cfg.evidence_dir.glob("harden_2*.json")):
        data = json.loads(h.read_text())
        for rep in data["reports"]:
            if rep["status"] == "hardened":
                last[rep["task"]] = (h.name, data["mutation_source"])
    out = []
    for task, (hname, msrc) in sorted(last.items()):
        rows = json.loads((cfg.evidence_dir / msrc).read_text())
        row = next(r for r in rows if r["task"] == task)
        rep = harden.harden_task(cfg, cfg.tasks_dir / task, row)
        print(f"replay harden {task} ({hname}, survivors from {msrc}): {rep['status']}", flush=True)
        out.append({"task": task, "harden_evidence": hname, "status": rep["status"]})
    return out


def replay_promoted(cfg) -> list:
    """Rebuild every task promoted from an expansion run (runs/<id>/promoted.json): the same candidate
    through build_candidate and the spec stages, plus the blind gate where it repaired the instruction.
    The keep/drop decision of the difficulty gate is recorded there, not re-run."""
    from pathlib import Path

    from . import blind, pipeline, specfix

    out = []
    for rec_path in sorted(config.ROOT.glob("runs/*/promoted.json")):
        rec = json.loads(rec_path.read_text())
        run_dir = cfg.runs_dir / rec["run_id"]
        results = [pipeline.build_candidate(cfg, c, run_dir) for c in rec["candidates"]]
        built = [Path(r["task_dir"]) for r in results if r["ok"]]
        specfix.fix_all(cfg, built, evidence=False)
        for d in built:
            if d.name in rec.get("blind_repaired", []):
                blind.gate_task(cfg, d)
        out += [{"task": r["slug"], "ok": r["ok"], "run": rec["run_id"]} for r in results]
        print(f"replay promoted {rec['run_id']}: {[(r['slug'], r['ok']) for r in results]}", flush=True)
    return out


def cmd_rebuild(cfg, args):
    from . import pipeline

    summary = pipeline.run(cfg, args.n, parallel=args.parallel, run_id=args.run_id)
    hardened = replay_harden(cfg)
    promoted = replay_promoted(cfg)
    ok = (len(summary["valid"]) >= args.n and all(h["status"] == "hardened" for h in hardened)
          and all(p["ok"] for p in promoted))
    print(json.dumps({"valid": summary["valid"], "discarded": summary["discarded"], "harden": hardened,
                      "promoted": promoted}, indent=1))
    return 0 if ok else 1


def cmd_promote(cfg, args):
    """Copy the tasks an expansion run kept (and that passed the proof layer) from staging into tasks/,
    and record them so `make replay` rebuilds them."""
    staged = config.ROOT / ".work" / "staging_tasks"
    summary = json.loads((cfg.runs_dir / args.run_id / "summary.json").read_text())
    slugs = args.slugs.split(",")
    assert set(slugs) <= set(summary["kept"]), f"not kept by the difficulty gate: {set(slugs) - set(summary['kept'])}"
    cands = [json.loads((cfg.runs_dir / args.run_id / s / "candidate.json").read_text()) for s in slugs]
    repaired = [s for s in slugs if (summary.get("blind_gate", {}).get(s) or {}).get("instruction_repaired")]
    for s in slugs:
        dst = cfg.tasks_dir / s
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(staged / s, dst)
    (cfg.runs_dir / args.run_id / "promoted.json").write_text(json.dumps(
        {"run_id": args.run_id, "slugs": slugs, "blind_repaired": repaired, "candidates": cands}, indent=1))
    print(f"promoted {slugs} into {cfg.tasks_dir}")
    return 0


def cmd_replay_check(cfg, args):
    """Keyless rebuild into a scratch dir, then a byte-for-byte diff against the shipped tasks/."""
    import dataclasses
    import filecmp
    import time

    shipped = cfg.tasks_dir
    scratch = dataclasses.replace(cfg, replay=True, blind_gate=False,
                                  tasks_dir=cfg.work_dir / "replay_tasks", runs_dir=cfg.work_dir / "replay_runs")
    if scratch.tasks_dir.exists():
        shutil.rmtree(scratch.tasks_dir)
    t0 = time.time()
    rc = cmd_rebuild(scratch, args)
    lines, same = [], 0
    names = sorted({p.name for p in shipped.iterdir() if (p / "task.toml").exists()}
                   | {p.name for p in scratch.tasks_dir.iterdir() if (p / "task.toml").exists()})
    for name in names:
        a, b = shipped / name, scratch.tasks_dir / name
        files = sorted({str(p.relative_to(a)) for p in a.rglob("*") if p.is_file()} |
                       {str(p.relative_to(b)) for p in b.rglob("*") if p.is_file()})
        diff = [f for f in files if not ((a / f).is_file() and (b / f).is_file() and filecmp.cmp(a / f, b / f, shallow=False))]
        same += not diff
        lines.append(f"{name}: {'IDENTICAL' if not diff else 'DIFFERS ' + ', '.join(diff)} ({len(files)} files)")
    verdict = f"{'IDENTICAL' if same == len(names) and rc == 0 else 'MISMATCH'} {same}/{len(names)}"
    report = "\n".join([f"replay-check {datetime.now().isoformat(timespec='seconds')}  rebuild rc={rc}  "
                         f"{round(time.time() - t0, 1)} s, FACTORY_REPLAY=1 (no LLM call possible)", *lines, verdict])
    print(report)
    cfg.evidence_dir.mkdir(parents=True, exist_ok=True)
    path = cfg.evidence_dir / f"replay_check_{datetime.now().strftime('%Y%m%d-%H%M')}.txt"
    path.write_text(report + "\n")
    print(f"evidence: {path}")
    return 0 if verdict.startswith("IDENTICAL") else 1


def cmd_expand(cfg, args):
    from pathlib import Path

    from . import difficulty

    shipped_dir = config.ROOT / "tasks"  # the shipped set, even when FACTORY_TASKS_DIR points at a staging dir
    shipped = sorted(p.name for p in shipped_dir.iterdir() if (p / "task.toml").exists())
    skip = []
    for run in filter(None, (args.skip_attempted_from or "").split(",")):  # earlier expand runs' attempts
        skip += json.loads((config.ROOT / "runs" / run / "summary.json").read_text())["attempted"]
    out = difficulty.expand(cfg, args.run_id, args.pick, args.new, Path(args.queued_from), shipped + skip, args.parallel)
    print(json.dumps({k: out[k] for k in ("attempted", "built", "kept", "archetypes")}, indent=1))
    return 0


def cmd_layout(cfg, args):
    bad = 0
    for d in _task_dirs(cfg, None):
        problems = package.check_layout(d)
        bad += bool(problems)
        print(f"{d.name}: {'OK' if not problems else problems}")
    return 1 if bad else 0


def cmd_index(cfg, args):
    repo.ensure_clone(cfg)
    print(repo.api_index(cfg))
    return 0


def cmd_cost(cfg, args):
    print(json.dumps(llm.total_cost(cfg), indent=1))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="factory")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--n", type=int, default=5)
    r.add_argument("--parallel", type=int, default=3)
    r.add_argument("--run-id", default=None)
    v = sub.add_parser("validate")
    v.add_argument("--tasks", default=None)
    v.add_argument("--repeats", type=int, default=HARBOR_REPEATS)
    pr = sub.add_parser("prove")
    pr.add_argument("--tasks", default=None)
    pr.add_argument("--skip-exploits", action="store_true")
    ce = sub.add_parser("certify")
    ce.add_argument("--tasks", default=None)
    b = sub.add_parser("blind")
    b.add_argument("--tasks", default=None)
    b.add_argument("--model", default=None)
    b.add_argument("--control", action="store_true", help="negative control on ablated copies")
    la = sub.add_parser("ladder")
    la.add_argument("--tasks", default=None)
    la.add_argument("--models", default="haiku,sonnet,opus")
    la.add_argument("--k", type=int, default=2)
    la.add_argument("--parallel", type=int, default=3)
    hd = sub.add_parser("harden")
    hd.add_argument("--tasks", default=None)
    hd.add_argument("--repeats", type=int, default=HARBOR_REPEATS)
    for name in ("rebuild", "replay-check"):
        rb = sub.add_parser(name)
        rb.add_argument("--n", type=int, default=5)
        rb.add_argument("--parallel", type=int, default=3)
        rb.add_argument("--run-id", default="replay")
    pm = sub.add_parser("promote")
    pm.add_argument("--run-id", default="r5-expand")
    pm.add_argument("--slugs", required=True)
    ex = sub.add_parser("expand")
    ex.add_argument("--pick", type=int, default=5)
    ex.add_argument("--new", type=int, default=6)
    ex.add_argument("--parallel", type=int, default=3)
    ex.add_argument("--run-id", default="r5-expand")
    ex.add_argument("--queued-from", default="runs/r2/proposals.json")
    ex.add_argument("--skip-attempted-from", default="", help="comma list of earlier expand run ids")
    sub.add_parser("layout")
    sub.add_parser("index")
    sub.add_parser("cost")
    args = ap.parse_args(argv)
    cfg = config.load()
    return {"run": cmd_run, "validate": cmd_validate, "prove": cmd_prove, "certify": cmd_certify, "blind": cmd_blind, "harden": cmd_harden, "ladder": cmd_ladder,
            "rebuild": cmd_rebuild, "expand": cmd_expand, "promote": cmd_promote, "replay-check": cmd_replay_check, "layout": cmd_layout, "index": cmd_index, "cost": cmd_cost}[args.cmd](cfg, args)


if __name__ == "__main__":
    sys.exit(main())
