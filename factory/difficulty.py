"""Archetype dimension and difficulty gate (optional; FACTORY_ARCHETYPES=1, FACTORY_DIFFICULTY_GATE=1).

Why: the first five tasks span five behaviour categories and five click modules but share one shape
(add one new public API, ~150 line patch), and a single-shot Haiku solves four of them. Category and
file diversity is not difficulty diversity. Two additions:

  archetype   every proposal carries an interaction archetype (ARCHETYPES below) and the files it
              touches. The pick prefers archetypes and multi-file features the shipped set lacks.
  difficulty  a packaged task is kept only if it separates tiers on the blind ladder: the top model
              (Opus) reaches reward 1.0 on at least one of k attempts AND at least one attempt of a
              cheaper tier (Haiku, Sonnet) scores below 1.0. Pre-registered here, k=2. Every attempt
              is scored by the task's real verifier through Harbor (blind.solve + blind.score), so the
              rows are the same rows the ladder reports.

The gate never edits a task. It keeps or drops it; a dropped task is reported with its rows.
"""

import json
from datetime import datetime
from pathlib import Path

from . import blind, llm, propose, repo
from .config import Config
from .constants import CATEGORIES

ARCHETYPES = {
    "new-public-api": "adds one new public function, class or ParamType",
    "behaviour-behind-flag": "changes or extends existing behaviour behind a new parameter or flag on an existing API",
    "cross-module": "one feature that must change 2 or more source modules that interact (for example core.py and formatting.py, or core.py and shell_completion.py)",
    "deprecation-migration": "deprecates an existing parameter or behaviour with a warning and a replacement path that keeps old callers working",
    "config-plumbing": "threads a new setting through Context / default_map / environment so it reaches code far from where it is set",
}

ARCH_PROMPT = """Below is the public API index of {repo} at release {tag} (commit {commit}).

{index}

Propose {n} NEW feature-development tasks for this exact version. Each task has one interaction
ARCHETYPE from this list (use the exact key):
{archetypes}

Spread the {n} tasks across the archetypes other than "new-public-api"; at least half must be
"cross-module" or "config-plumbing" and change 2 or more source files under src/click/.
Rules:
- A genuine new capability, NOT a bug fix, refactor, docs or typing change, and NOT something click
  already has. Do not propose any of these existing ideas: {exclude}.
- Implementable in at most ~250 lines inside src/click/, testable offline and deterministically through
  the public API with click.testing.CliRunner (no network, no real terminal, no timing).
- new_symbols: the exact new public identifiers a user would type. Each must be distinctive and must
  NOT appear anywhere in click's source today.
- category: one of {categories}. primary_file: the module where most of the work happens. files: every
  module the feature must change.

Return a JSON object in a ```json fence:
{{"candidates": [{{"slug": "kebab-case-id", "title": "...", "archetype": "...", "category": "...",
  "primary_file": "src/click/....py", "files": ["src/click/....py", "..."],
  "summary": "3-5 sentences: user problem, proposed API, behaviour, error cases",
  "new_symbols": ["..."]}}]}}
"""

LABEL_PROMPT = """Label each click feature proposal with exactly one interaction archetype (use the exact key):
{archetypes}

Proposals:
{proposals}

Reply with a JSON object in a ```json fence: {{"labels": {{"<slug>": "<archetype>"}}}}
"""


def _arch_text():
    return "\n".join(f"- {k}: {v}" for k, v in ARCHETYPES.items())


def propose_archetypes(cfg: Config, n: int, exclude: list) -> list:
    prompt = ARCH_PROMPT.format(repo=cfg.repo, tag=cfg.base_tag, commit=cfg.base_commit, index=repo.api_index(cfg),
                                n=n, archetypes=_arch_text(), exclude="; ".join(exclude),
                                categories=", ".join(CATEGORIES))
    cands = llm.complete_json(cfg, "propose_archetype", cfg.model_propose, propose.SYSTEM, prompt)["candidates"]
    return [c for c in cands if c.get("archetype") in ARCHETYPES]


def label_archetypes(cfg: Config, cands: list) -> list:
    text = "\n".join(f"- {c['slug']}: {c['title']}. files={c['files']}. {c['summary']}" for c in cands)
    labels = llm.complete_json(cfg, "label_archetype", cfg.model_propose, propose.SYSTEM,
                               LABEL_PROMPT.format(archetypes=_arch_text(), proposals=text)).get("labels", {})
    return [{**c, "archetype": labels.get(c["slug"], c.get("archetype"))} for c in cands]


def pick(cfg: Config, cands: list, n: int, shipped_archetypes=("new-public-api",)) -> tuple:
    """Upstream-absent only; then archetypes the shipped set lacks, multi-file first, one per archetype
    before repeats."""
    ok, rejected = [], []
    for c in cands:
        if c.get("category") not in CATEGORIES or c.get("archetype") not in ARCHETYPES:
            rejected.append((c.get("slug"), "unknown category or archetype"))
            continue
        chk = propose.upstream_check(cfg, c)
        c["upstream"] = chk
        (ok if chk["ok"] else rejected).append(c if chk["ok"] else (c.get("slug"), f"upstream/base hit {chk['hits']}"))
    ok.sort(key=lambda c: (c["archetype"] in shipped_archetypes, -len(set(c["files"]) - {"src/click/__init__.py"})))
    picked, seen = [], set()
    for repeat in (False, True):
        for c in ok:
            if len(picked) < n and c not in picked and (repeat or c["archetype"] not in seen):
                picked.append(c)
                seen.add(c["archetype"])
    return picked, rejected


def gate(cfg: Config, task_dir: Path, k: int = 2, cheap=("haiku", "sonnet"), top: str = "opus") -> dict:
    """Keep iff top model full-solves >= 1 of k AND some cheaper-tier attempt scores < 1.0."""
    instruction = (task_dir / "instruction.md").read_text()
    cov = blind.coverage(cfg, task_dir, instruction)
    rows = []
    for model in (*cheap, top):
        for attempt in range(1, k + 1):
            sol = blind.solve(cfg, task_dir.name, instruction, model, attempt)
            res = blind.score(cfg, task_dir, sol["patch"], f"difficulty-{model}-a{attempt}")
            cls = blind.classify(res, cov)
            rows.append({"model": model, "attempt": attempt, "reward": res["reward"], "label": cls["label"],
                         "f2p_passed": res["f2p_passed"], "f2p_total": res["f2p_total"],
                         "p2p_broken": len(res["p2p_broken"]), "cost_usd": sol["cost_usd"],
                         "harbor_out": res["harbor_out"]})
            print(f"difficulty {task_dir.name} {model} a{attempt}: reward={res['reward']} {cls['label']}", flush=True)
    top_pass = any(r["reward"] == 1.0 for r in rows if r["model"] == top)
    cheap_fail = any((r["reward"] or 0.0) < 1.0 for r in rows if r["model"] in cheap)
    spec_gap = any(r["label"] == "spec-gap" for r in rows)
    keep = top_pass and cheap_fail and not spec_gap
    return {"task": task_dir.name, "keep": keep, "top_pass": top_pass, "cheaper_tier_fails": cheap_fail,
            "spec_gap_seen": spec_gap, "rows": rows, "uncovered": cov["uncovered"],
            "solver_cost_usd": round(sum(r["cost_usd"] for r in rows), 4),
            "rule": f"{top} reward 1.0 on >=1 of {k} AND any of {list(cheap)} below 1.0 on some attempt; no spec gap"}


def expand(cfg: Config, run_id: str, n_pick: int, n_new: int, queued_from: Path, shipped: list,
           parallel: int = 3) -> dict:
    """Part B run: queued proposals + new archetype proposals -> pick -> build -> spec gates -> difficulty."""
    from concurrent.futures import ThreadPoolExecutor

    from . import pipeline, specfix

    run_dir = cfg.runs_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    queued = [c for c in json.loads(queued_from.read_text()) if c["slug"] not in shipped]
    queued = label_archetypes(cfg, queued)
    exclude = [f"{c['slug']} ({c['title']})" for c in json.loads(queued_from.read_text())]
    fresh = propose_archetypes(cfg, n_new, exclude) if n_new else []
    pool = queued + [c for c in fresh if c["slug"] not in {q["slug"] for q in queued}]
    (run_dir / "proposals.json").write_text(json.dumps(pool, indent=1))
    picked, rejected = pick(cfg, pool, n_pick)
    (run_dir / "selection.json").write_text(json.dumps({"order": [(c["slug"], c["archetype"], c["files"]) for c in picked],
                                                        "rejected": rejected}, indent=1, default=str))
    print("picked:", [(c["slug"], c["archetype"]) for c in picked], flush=True)
    with ThreadPoolExecutor(max_workers=parallel) as ex:
        results = list(ex.map(lambda c: pipeline.build_candidate(cfg, c, run_dir), picked))
    built = [Path(r["task_dir"]) for r in results if r["ok"]]
    neutral = specfix.fix_all(cfg, built)
    gate_rows = blind.gate_all(cfg, built)["summary"] if built else {}
    diff = {}
    for d in built:
        if gate_rows.get(d.name, {}).get("label") == "spec-gap":
            diff[d.name] = {"task": d.name, "keep": False, "reason": "blind spec gate: spec gap"}
            continue
        diff[d.name] = gate(cfg, d)
    summary = {"run_id": run_id, "at": datetime.now().isoformat(timespec="seconds"),
               "attempted": [r["slug"] for r in results], "built": [d.name for d in built],
               "kept": [t for t, g in diff.items() if g["keep"]],
               "results": results, "spec_neutrality": neutral, "blind_gate": gate_rows, "difficulty": diff,
               "archetypes": {c["slug"]: c["archetype"] for c in picked}}
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
    cfg.evidence_dir.mkdir(parents=True, exist_ok=True)
    (cfg.evidence_dir / f"difficulty_gate_{datetime.now().strftime('%Y%m%d-%H%M')}.json").write_text(
        json.dumps({k: summary[k] for k in ("run_id", "at", "attempted", "built", "kept", "archetypes", "difficulty")},
                   indent=1, default=str))
    return summary
