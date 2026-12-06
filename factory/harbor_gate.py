"""Run the brief's validation matrix with Harbor and parse the reward."""

import json
import subprocess
import time
from datetime import datetime
from pathlib import Path

from .config import Config


def run(cfg: Config, task_dir: Path, agent: str, out_root: Path) -> dict:
    """One `harbor run -a <agent>`; returns reward (None on crash) and paths."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = out_root / f"{task_dir.name}__{agent}__{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    cmd = [cfg.harbor_bin, "run", "-p", str(task_dir), "-a", agent, "-k", "1", "-o", str(out), "--no-delete", "-y"]
    t0 = time.time()
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    secs = round(time.time() - t0, 1)
    (out / "harbor_stdout.txt").write_text(proc.stdout + "\n--- stderr ---\n" + proc.stderr)
    reward, errors = None, None
    results = sorted(out.glob("*/result.json"))
    if results:
        data = json.loads(results[-1].read_text())
        evals = data.get("stats", {}).get("evals", {})
        for ev in evals.values():
            rs = ev.get("reward_stats", {}).get("reward", {})
            if rs:
                reward = float(next(iter(rs.keys())))
            errors = ev.get("n_errors")
    return {"agent": agent, "reward": reward, "errors": errors, "seconds": secs, "rc": proc.returncode,
            "out": str(out), "cmd": " ".join(cmd), "at": stamp}


def matrix(cfg: Config, task_dir: Path, out_root: Path, repeats: int) -> dict:
    runs = []
    for _ in range(repeats):
        for agent in ("nop", "oracle"):
            runs.append(run(cfg, task_dir, agent, out_root))
    nop = [r["reward"] for r in runs if r["agent"] == "nop"]
    oracle = [r["reward"] for r in runs if r["agent"] == "oracle"]
    ok = all(r == 0.0 for r in nop) and all(r == 1.0 for r in oracle)
    return {"ok": ok, "nop": nop, "oracle": oracle, "runs": runs}
