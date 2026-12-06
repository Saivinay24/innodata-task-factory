"""LLM access with an on-disk cache keyed by prompt hash.

Every call is cached under llm_cache/<sha256>.json (request, response text, token usage,
cost), so a re-run with FACTORY_REPLAY=1 reproduces the exact same pipeline outputs with no
key and no network. Every live call is appended to runs/llm_calls.jsonl.

Backends:
  claude_cli  Claude Code headless (`claude -p`), tools disabled, no hooks, no project
              context; cost is the CLI's reported total_cost_usd (list price).
  openai      OpenAI chat completions API (OPENAI_API_KEY); cost is not priced here,
              tokens are logged.
"""

import hashlib
import json
import re
import subprocess
import time
from datetime import datetime, timezone

from .config import Config


class LLMError(RuntimeError):
    pass


def _key(backend, model, system, prompt):
    blob = json.dumps([backend, model, system, prompt], ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()


def _call_claude_cli(cfg: Config, model, system, prompt):
    cwd = cfg.work_dir / "llm_cwd"
    cwd.mkdir(parents=True, exist_ok=True)
    cmd = [
        "claude", "-p", "--model", model, "--output-format", "json",
        "--tools", "", "--system-prompt", system, "--strict-mcp-config",
        "--no-session-persistence", "--settings", '{"disableAllHooks":true}',
        "--setting-sources", "",
    ]
    proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, cwd=cwd, timeout=1800)
    try:
        data = json.loads(proc.stdout)
    except ValueError as exc:
        raise LLMError(f"claude cli returned non-JSON (rc={proc.returncode}): {proc.stdout[:400]} {proc.stderr[:400]}") from exc
    if data.get("is_error") or data.get("subtype") not in (None, "success"):
        raise LLMError(f"claude cli error: {json.dumps(data)[:600]}")
    usage = data.get("usage", {})
    return {
        "text": data.get("result", ""),
        "usage": {
            "input_tokens": usage.get("input_tokens", 0) + usage.get("cache_creation_input_tokens", 0)
            + usage.get("cache_read_input_tokens", 0),
            "output_tokens": usage.get("output_tokens", 0),
        },
        "cost_usd": data.get("total_cost_usd"),
        "resolved_model": ",".join(data.get("modelUsage", {}).keys()) or model,
    }


def _call_openai(cfg: Config, model, system, prompt):
    from openai import OpenAI

    client = OpenAI()
    resp = client.chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
    )
    return {
        "text": resp.choices[0].message.content or "",
        "usage": {"input_tokens": resp.usage.prompt_tokens, "output_tokens": resp.usage.completion_tokens},
        "cost_usd": None,
        "resolved_model": resp.model,
    }


def complete(cfg: Config, step, model, system, prompt):
    """Return the model's text for (system, prompt), from cache when available."""
    return complete_record(cfg, step, model, system, prompt)["text"]


def complete_record(cfg: Config, step, model, system, prompt):
    """Like complete(), but return the full cache record (text, usage, cost_usd, resolved_model).
    `cached` is True when the response came from llm_cache/ without a new call."""
    key = _key(cfg.llm_backend, model, system, prompt)
    cfg.cache_dir.mkdir(parents=True, exist_ok=True)
    path = cfg.cache_dir / f"{key}.json"
    if path.exists():
        return {**json.loads(path.read_text()), "cached": True}
    if cfg.replay:
        raise LLMError(f"replay mode: no cached response for step={step} key={key[:12]}")
    started = time.time()
    backend = {"claude_cli": _call_claude_cli, "openai": _call_openai}[cfg.llm_backend]
    out = backend(cfg, model, system, prompt)
    record = {
        "key": key,
        "step": step,
        "backend": cfg.llm_backend,
        "model": model,
        "resolved_model": out["resolved_model"],
        "at": datetime.now(timezone.utc).isoformat(),
        "seconds": round(time.time() - started, 1),
        "usage": out["usage"],
        "cost_usd": out["cost_usd"],
        "system": system,
        "prompt": prompt,
        "text": out["text"],
    }
    path.write_text(json.dumps(record, indent=1, ensure_ascii=False))
    cfg.runs_dir.mkdir(parents=True, exist_ok=True)
    meta = {k: record[k] for k in ("key", "step", "backend", "model", "resolved_model", "at", "seconds", "usage", "cost_usd")}
    with open(cfg.runs_dir / "llm_calls.jsonl", "a") as fh:
        fh.write(json.dumps(meta) + "\n")
    return {**record, "cached": False}


_FENCE = re.compile(r"```(?:json)?\s*\n(.*?)\n```", re.S)


def extract_json(text):
    """Parse the last fenced JSON block (or the whole text) from a model reply."""
    blocks = _FENCE.findall(text)
    for candidate in reversed(blocks) if blocks else [text]:
        try:
            return json.loads(candidate)
        except ValueError:
            continue
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except ValueError:
            pass
    raise LLMError(f"no JSON object in model reply: {text[:300]}")


def complete_json(cfg: Config, step, model, system, prompt):
    return extract_json(complete(cfg, step, model, system, prompt))


def total_cost(cfg: Config):
    """Sum cost and tokens over every cached call (the full spend that produced the outputs)."""
    total, n, tin, tout = 0.0, 0, 0, 0
    by_step = {}
    for p in sorted(cfg.cache_dir.glob("*.json")):
        rec = json.loads(p.read_text())
        n += 1
        c = rec.get("cost_usd") or 0.0
        total += c
        tin += rec["usage"]["input_tokens"]
        tout += rec["usage"]["output_tokens"]
        s = by_step.setdefault(rec["step"], {"calls": 0, "cost_usd": 0.0})
        s["calls"] += 1
        s["cost_usd"] = round(s["cost_usd"] + c, 4)
    return {"calls": n, "cost_usd": round(total, 4), "input_tokens": tin, "output_tokens": tout, "by_step": by_step}
