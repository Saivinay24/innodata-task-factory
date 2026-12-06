"""Stage 1: feature proposal (LLM) + deterministic upstream-absence and diversity selection."""

import re

from . import llm, repo
from .config import Config
from .constants import CATEGORIES, PROPOSAL_POOL_SIZE

SYSTEM = (
    "You are a senior maintainer of the Python library click. You design realistic, self-contained "
    "feature requests of the kind users file as GitHub issues. You answer with JSON only."
)

PROMPT = """Below is the public API index of {repo} at release {tag} (commit {commit}).

{index}

Propose {n} NEW feature-development tasks for this exact version. Rules:
- Each is a genuine new capability (new parameter, new ParamType, new behaviour), NOT a bug fix,
  refactor, docs or typing change, and NOT something click already has (for example: shell
  completion for bash/zsh/fish/powershell, "did you mean" suggestions, envvar support,
  Choice case_sensitive, IntRange/FloatRange clamp, deprecated=, hidden=, show_default,
  confirmation_option, password_option, version_option, File lazy mode, Tuple, UUID, DateTime).
- Each must be implementable in at most ~150 lines inside src/click/ and testable offline,
  deterministically, through the public API with click.testing.CliRunner (no network, no real
  terminal, no timing, no filesystem outside a temp dir).
- The tasks must be substantively different from each other: different behaviour, different
  rules, different code paths. Spread them across these categories (use these exact strings):
  {categories}
- new_symbols: the exact new public identifiers a user would type (parameter names, class names,
  function names). Each must be a distinctive identifier that does NOT appear anywhere in click's
  source today (avoid generic words like "name", "limit", "format", "group", "alias").
- primary_file: the one module under src/click/ where most of the work happens.

Return a JSON object in a ```json fence:
{{"candidates": [{{"slug": "kebab-case-id", "title": "...", "category": "...", "primary_file": "src/click/....py",
  "files": ["src/click/....py"], "summary": "3-5 sentences: user problem, proposed API, behaviour, error cases",
  "new_symbols": ["..."]}}]}}
"""


def propose(cfg: Config):
    index = repo.api_index(cfg)
    prompt = PROMPT.format(repo=cfg.repo, tag=cfg.base_tag, commit=cfg.base_commit, index=index,
                           n=PROPOSAL_POOL_SIZE, categories=", ".join(CATEGORIES))
    data = llm.complete_json(cfg, "propose", cfg.model_propose, SYSTEM, prompt)
    return data["candidates"]


def upstream_check(cfg: Config, cand: dict) -> dict:
    """Every new symbol must be absent (whole word) from src/ at the base commit and upstream."""
    hits = {}
    for sym in cand.get("new_symbols", []):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", sym):
            hits[sym] = ["<not an identifier>"]
            continue
        at_base = repo.word_present(cfg, cfg.base_commit, sym)
        at_main = repo.word_present(cfg, cfg.upstream_ref, sym)
        if at_base or at_main:
            hits[sym] = {"base": at_base, "upstream": at_main}
    return {"ok": not hits and bool(cand.get("new_symbols")), "hits": hits,
            "base_commit": cfg.base_commit, "upstream_ref": cfg.upstream_ref,
            "upstream_commit": repo.git(cfg.clone_dir, "rev-parse", cfg.upstream_ref).strip()}


def select(cfg: Config, candidates: list, n: int, exclude_slugs=(), exclude_categories=()):
    """Greedy diversity pick: new category first, then new primary file; upstream-absent only."""
    ok, rejected = [], []
    for c in candidates:
        if c.get("slug") in exclude_slugs:
            continue
        if c.get("category") not in CATEGORIES:
            rejected.append((c.get("slug"), "unknown category"))
            continue
        chk = upstream_check(cfg, c)
        c["upstream"] = chk
        if not chk["ok"]:
            rejected.append((c.get("slug"), f"upstream/base hit {chk['hits']}"))
            continue
        ok.append(c)
    picked = []
    used_cats, used_files = set(exclude_categories), set()
    for pass_no in range(3):
        for c in ok:
            if len(picked) >= n or c in picked:
                continue
            new_cat = c["category"] not in used_cats
            new_file = c["primary_file"] not in used_files
            if (pass_no == 0 and new_cat and new_file) or (pass_no == 1 and new_cat) or pass_no == 2:
                picked.append(c)
                used_cats.add(c["category"])
                used_files.add(c["primary_file"])
    return picked, rejected
