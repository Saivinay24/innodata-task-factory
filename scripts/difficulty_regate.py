"""Re-run the difficulty gate on staged candidates after a verifier fix, at zero LLM cost.

Staged packages carry the verifier that was current when they were built. This refreshes ONLY
tests/verify.py and tests/report_plugin.py from templates/ (byte copies, exactly what package.py
writes), then reruns difficulty.gate: coverage and every solve are LLM-cache hits (same prompts, same
patches), only the Harbor scoring runs again. Writes difficulty_gate_regate_<stamp>.json to the
evidence dir and updates runs/<id>/summary.json["difficulty_regate"].
Usage: python scripts/difficulty_regate.py r5-expand,r6-expand
"""

import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from factory import config, difficulty  # noqa: E402

cfg = config.load()
staged = config.ROOT / ".work" / "staging_tasks"
out = {"at": datetime.now().strftime("%Y%m%d-%H%M"), "runs": {}}
for run in sys.argv[1].split(","):
    path = config.ROOT / "runs" / run / "summary.json"
    summary = json.loads(path.read_text())
    rows = {}
    for slug in summary["built"]:
        d = staged / slug
        for name in ("verify.py", "report_plugin.py"):
            shutil.copy(config.ROOT / "templates" / name, d / "tests" / name)
        if summary["blind_gate"].get(slug, {}).get("label") == "spec-gap":
            rows[slug] = summary["difficulty"][slug]
            continue
        rows[slug] = difficulty.gate(cfg, d)
        print(f"regate {slug}: keep={rows[slug]['keep']}", flush=True)
    summary["difficulty_regate"] = rows
    summary["kept_after_regate"] = [s for s, g in rows.items() if g.get("keep")]
    path.write_text(json.dumps(summary, indent=1, default=str))
    out["runs"][run] = {"built": summary["built"], "kept": summary["kept_after_regate"], "difficulty": rows}
cfg.evidence_dir.mkdir(parents=True, exist_ok=True)
p = cfg.evidence_dir / f"difficulty_gate_regate_{out['at']}.json"
p.write_text(json.dumps(out, indent=1, default=str))
print("evidence:", p.name, {r: v["kept"] for r, v in out["runs"].items()})
