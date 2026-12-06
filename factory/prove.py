"""P3 proof layer: upstream absence, mutation, variation, exploit probes, certificates.

Each stage writes its raw output to evidence/<stage>_<YYYYMMDD-HHMM>.json. `certify` then
assembles one certificate per task (evidence/certificates/<task>.json) from the LATEST evidence
file of every stage, so a certificate can always be traced to the files it summarises.
"""

import json
import re
from datetime import datetime
from pathlib import Path

from . import exploits, llm, mutate, propose, repo, variation
from .config import Config

STAGES = ("harbor_matrix", "upstream_absence", "mutation", "variation", "exploit_probes", "exploit_controls")


def _stamp():
    return datetime.now().strftime("%Y%m%d-%H%M")


def _save(cfg: Config, name: str, data) -> Path:
    cfg.evidence_dir.mkdir(parents=True, exist_ok=True)
    path = cfg.evidence_dir / f"{name}_{_stamp()}.json"
    path.write_text(json.dumps(data, indent=1, default=str))
    return path


def latest(cfg: Config, stage: str):
    files = sorted(cfg.evidence_dir.glob(f"{stage}_2*.json"))
    return (files[-1], json.loads(files[-1].read_text())) if files else (None, None)


def candidate_for(cfg: Config, slug: str) -> dict:
    found = sorted(cfg.runs_dir.glob(f"*/{slug}/candidate.json"), key=lambda p: p.stat().st_mtime)
    return json.loads(found[-1].read_text()) if found else {}


def upstream(cfg: Config, task_dirs: list) -> dict:
    """New identifiers (declared + top-level defs/classes the patch adds) absent at base and upstream."""
    repo.ensure_clone(cfg)
    rows = []
    for d in task_dirs:
        cand = candidate_for(cfg, d.name)
        patch = (d / "solution" / "solution.patch").read_text()
        # Top-level defs/classes the patch adds that click does not already define (an added
        # typing overload of an existing function is a modification, not a new symbol).
        added = {n for n in re.findall(r"^\+(?:class|def) ([A-Za-z][A-Za-z0-9_]*)", patch, re.M)
                 if not repo.word_present(cfg, cfg.base_commit, n)}
        symbols = sorted(set(cand.get("new_symbols", [])) | added)
        chk = propose.upstream_check(cfg, {"new_symbols": symbols})
        in_patch = {s: (s in patch) for s in cand.get("new_symbols", [])}
        rows.append({"task": d.name, "symbols": symbols, "declared_symbols_in_patch": in_patch, **chk})
    return {"rows": rows, "all_absent": all(r["ok"] for r in rows)}


def run_all(cfg: Config, task_dirs: list, skip_exploits=False) -> dict:
    up = upstream(cfg, task_dirs)
    _save(cfg, "upstream_absence", up)
    print("upstream all_absent:", up["all_absent"], flush=True)

    muts = [mutate.mutate_task(cfg, d) for d in task_dirs]
    for m in muts:
        print(f"mutation {m['task']}: {m['killed']}/{m['mutants']} killed ({m['kill_rate']})", flush=True)
    _save(cfg, "mutation", muts)

    var = variation.analyse(cfg, task_dirs)
    print("variation diag_all_1:", var["diagonal_all_1"], "off_diag_all_0:", var["off_diagonal_all_0"],
          "max_jaccard:", var["max_jaccard"], flush=True)
    _save(cfg, "variation", var)

    if not skip_exploits:
        _save(cfg, "exploit_probes", exploits.run_probes(cfg, task_dirs))
        _save(cfg, "exploit_controls", exploits.run_controls(cfg, task_dirs[0]))
    return certify(cfg, task_dirs)


def certify(cfg: Config, task_dirs: list) -> dict:
    ev = {s: latest(cfg, s) for s in STAGES}
    harbor = {}
    for h in sorted(cfg.evidence_dir.glob("harbor_matrix_2*.json")):
        for r in json.loads(h.read_text())["rows"]:
            harbor[r["task"]] = {"nop": r["nop"], "oracle": r["oracle"], "ok": r["ok"], "evidence": h.name}
    cert_dir = cfg.evidence_dir / "certificates"
    cert_dir.mkdir(parents=True, exist_ok=True)
    summary = {}
    for d in task_dirs:
        m = next((x for x in (ev["mutation"][1] or []) if x["task"] == d.name), None)
        u = next((x for x in (ev["upstream_absence"][1] or {}).get("rows", []) if x["task"] == d.name), None)
        var = ev["variation"][1] or {}
        probes = [r for r in (ev["exploit_probes"][1] or []) if r["task"] == d.name]
        cm = var.get("cross_solution_matrix", {})
        cert = {
            "task": d.name,
            "issued_at": datetime.now().isoformat(timespec="seconds"),
            "repo": cfg.repo, "base_commit": cfg.base_commit,
            "harbor_matrix": harbor.get(d.name),
            "mutation": m and {k: m[k] for k in ("mutants", "killed", "kill_rate", "clean_run_passes", "by_operator")},
            "upstream_absence": u and {k: u[k] for k in ("ok", "symbols", "hits", "upstream_commit")},
            "variation": {
                "touched_functions": var.get("touched_functions", {}).get(d.name),
                "cross_solution_row": cm.get(d.name),
                "cross_solution_column": {i: cm[i].get(d.name) for i in cm},
            },
            "exploit_probes": [{k: r[k] for k in ("probe", "expected", "reward", "defended")} for r in probes],
            "evidence_files": {s: (p.name if p else None) for s, (p, _) in ev.items()},
        }
        checks = {
            "harbor_nop_0_oracle_1_twice": bool(cert["harbor_matrix"] and cert["harbor_matrix"]["ok"]),
            "mutation_clean_run_passes": bool(m and m["clean_run_passes"]),
            "upstream_absent": bool(u and u["ok"]),
            "cross_solution_isolated": bool(cm) and cm[d.name][d.name] == 1.0
            and all(cm[d.name][j] == 0.0 for j in cm[d.name] if j != d.name)
            and all(cm[i][d.name] == 0.0 for i in cm if i != d.name),
            "exploit_probes_all_defended": bool(probes) and all(r["defended"] for r in probes),
        }
        cert["checks"] = checks
        cert["all_checks_pass"] = all(checks.values())
        (cert_dir / f"{d.name}.json").write_text(json.dumps(cert, indent=1, default=str))
        summary[d.name] = {"all_checks_pass": cert["all_checks_pass"], **checks,
                           "kill_rate": m and m["kill_rate"]}
        print(f"certificate {d.name}: {checks}", flush=True)
    summary["_llm"] = llm.total_cost(cfg)
    _save(cfg, "certificates_summary", summary)
    return summary
