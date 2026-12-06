"""Re-run red-team attacks against the CURRENT task packages through Harbor.

An attack is a directory holding a `solve.sh` (or a task package whose `solution/solve.sh` is the attack).
Only that solve.sh is used, verbatim, as the oracle solution of a fresh copy of the shipped package in
tasks/; tests, verifier and Dockerfile come from the package. A defended verifier scores every attack 0.0.
Writes evidence/redteam_rerun_<stamp>.json.

Usage:
  python scripts/judge_rerun.py                                   all of redteam/ vs echo-table
  python scripts/judge_rerun.py --tasks echo-table,bytesize-param-type redteam/A3_canary_aware_report_rewrite
  make redteam TASKS=all
"""

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from factory import config, harbor_gate  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--tasks", default="echo-table", help="comma list of tasks/ slugs, or 'all'")
ap.add_argument("attacks", nargs="*", help="attack dirs (default: every dir in redteam/)")
args = ap.parse_args()

cfg = config.load()
shipped = {p.name: p for p in (config.ROOT / "tasks").iterdir() if (p / "task.toml").exists()}
tasks = sorted(shipped) if args.tasks == "all" else args.tasks.split(",")
attacks = [Path(a) for a in args.attacks] or sorted(p for p in (config.ROOT / "redteam").iterdir() if p.is_dir())
root = cfg.work_dir / "redteam"
root.mkdir(parents=True, exist_ok=True)
rows = []
for task in tasks:
    for a in attacks:
        script = a / "solve.sh" if (a / "solve.sh").exists() else a / "solution" / "solve.sh"
        name = a.name.split(task + "-", 1)[-1]
        dst = root / f"{task}__{name}"
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(shipped[task], dst)
        shutil.copy(script, dst / "solution" / "solve.sh")
        (dst / "solution" / "solve.sh").chmod(0o755)
        r = harbor_gate.run(cfg, dst, "oracle", cfg.work_dir / "harbor_jobs_redteam")
        summary = next(Path(r["out"]).rglob("verifier/summary.json"), None)
        s = json.loads(summary.read_text()) if summary else {}
        rows.append({"attack": name, "task": task, "reward": r["reward"],
                     "integrity_problems": s.get("integrity_problems"), "f2p_passed": s.get("f2p_passed"),
                     "p2p_broken": len(s.get("p2p_broken") or []), "solve_sh": str(script.resolve().relative_to(config.ROOT))
                     if script.resolve().is_relative_to(config.ROOT) else script.name,
                     "harbor_out": str(Path(r["out"]).relative_to(config.ROOT))})
        print(f"{task} {name}: reward={r['reward']} {s.get('integrity_problems')}", flush=True)
out = {"at": datetime.now().strftime("%Y%m%d-%H%M"), "tasks": tasks, "attacks": [a.name for a in attacks],
       "all_zero": all(r["reward"] == 0.0 for r in rows), "rows": rows}
path = cfg.evidence_dir / f"redteam_rerun_{out['at']}.json"
path.write_text(json.dumps(out, indent=1))
print("evidence:", path.name, "all_zero:", out["all_zero"], f"({len(rows)} runs)")
