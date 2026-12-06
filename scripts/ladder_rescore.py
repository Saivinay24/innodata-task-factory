"""Re-score the L10 ladder rows of tasks whose hidden tests changed after the ladder ran.

The blind patches are regenerated from llm_cache/ (same prompts, no new solver spend), scored
again through Harbor against the CURRENT tests, and merged with the untouched rows of the saved
ladder. Writes evidence/ladder_<ts>_final.json and the heatmap. Usage:
  python scripts/ladder_rescore.py evidence/ladder_X.json prompt-max-attempts[,other-task]
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from factory import blind, config  # noqa: E402

cfg = config.load()
src = Path(sys.argv[1])
changed = sys.argv[2].split(",")
old = json.loads(src.read_text())
dirs = [cfg.tasks_dir / t for t in changed]
fresh = blind.ladder(cfg, dirs, old["models"], old["k"], parallel=3)
task_dirs = {t: cfg.tasks_dir / t for t in old["tasks"]}
covs = {t: blind.coverage(cfg, task_dirs[t], (task_dirs[t] / "instruction.md").read_text()) for t in old["tasks"]}
rows = [r for r in old["rows"] if r["task"] not in changed] + fresh["rows"]
for r in rows:
    r["classification"] = blind.classify(r, covs[r["task"]])
merged = blind.summarise_ladder(cfg, rows, old["models"], old["tasks"], old["k"], covs)
merged["rescored_tasks"], merged["base_ladder"] = changed, src.name
out = cfg.evidence_dir / f"ladder_{merged['at']}_final.json"
out.write_text(json.dumps(merged, indent=1, default=str))
blind.heatmap(merged, cfg.evidence_dir / f"ladder_heatmap_{merged['at']}_final.png")
print(json.dumps({k: merged[k] for k in ("per_model", "total_solver_cost_usd")}, indent=1))
print("evidence:", out)
