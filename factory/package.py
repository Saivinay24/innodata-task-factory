"""Write a Harbor task package from templates (str.format, no template engine)."""

import json
import shutil
from pathlib import Path

from . import dockerenv
from .config import Config


def _toml_str(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


# Typography normalisation for outward files (house style: no em or en dashes in prose a third
# party reads). Applied at packaging time so the LLM prompts, and their cache keys, are unchanged.
_TYPOGRAPHY = {"\u2014": "-", "\u2013": "-"}


def normalise_prose(text: str) -> str:
    for a, b in _TYPOGRAPHY.items():
        text = text.replace(a, b)
    return text


def write_task(cfg: Config, cand: dict, instruction: str, patch: str, test_rel: str, test_source: str,
               f2p: list, p2p: list, out_dir: Path) -> Path:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    for sub in ("solution", "tests", "environment"):
        (out_dir / sub).mkdir(parents=True)
    t = cfg.templates_dir
    (out_dir / "instruction.md").write_text(normalise_prose(instruction))
    (out_dir / "solution" / "solution.patch").write_text(patch)
    shutil.copy(t / "solve.sh", out_dir / "solution" / "solve.sh")
    (out_dir / "environment" / "Dockerfile").write_text(dockerenv.render_dockerfile(cfg))
    (out_dir / "tests" / Path(test_rel).name).write_text(test_source)
    (out_dir / "tests" / "fail_to_pass.json").write_text(json.dumps(f2p, indent=1) + "\n")
    (out_dir / "tests" / "pass_to_pass.json").write_text(json.dumps(p2p, indent=1) + "\n")
    (out_dir / "tests" / "test.sh").write_text((t / "test.sh").read_text().format(base_commit=cfg.base_commit))
    shutil.copy(t / "verify.py", out_dir / "tests" / "verify.py")
    shutil.copy(t / "report_plugin.py", out_dir / "tests" / "report_plugin.py")
    (out_dir / "tests" / "toolchain_manifest.json").write_text(dockerenv.toolchain_manifest(cfg))
    for f in (out_dir / "tests" / "test.sh", out_dir / "solution" / "solve.sh"):
        f.chmod(0o755)
    toml = (t / "task.toml").read_text().format(
        task_name=f"{cfg.task_namespace}/{cand['slug']}",
        description=_toml_str(cand["title"]), authors=_toml_str(cfg.task_authors),
        keywords=json.dumps([cand["category"], cfg.repo.split("/")[-1], "feature"]),
        repo=cfg.repo, repo_url=cfg.repo_url, base_commit=cfg.base_commit, base_tag=cfg.base_tag,
        license=cfg.license, category=cand["category"], subsystem=cand["primary_file"],
        generator=f"{cfg.llm_backend}:{cfg.model_implement}",
    )
    (out_dir / "task.toml").write_text(toml)
    return out_dir


REQUIRED = ["instruction.md", "task.toml", "solution/solution.patch", "solution/solve.sh",
            "environment/Dockerfile", "tests/test.sh", "tests/fail_to_pass.json", "tests/pass_to_pass.json",
            "tests/verify.py", "tests/report_plugin.py", "tests/toolchain_manifest.json"]


def check_layout(task_dir: Path) -> list:
    """Brief layout check (ledger L2). Returns missing/invalid items."""
    import tomllib

    problems = [f"missing {p}" for p in REQUIRED if not (task_dir / p).exists()]
    if (task_dir / "instruction.md").exists() and normalise_prose((task_dir / "instruction.md").read_text()) != (task_dir / "instruction.md").read_text():
        problems.append("instruction.md contains an em/en dash")
    if not list((task_dir / "tests").glob("test_*.py")):
        problems.append("no feature test file in tests/")
    try:
        meta = tomllib.loads((task_dir / "task.toml").read_text())["metadata"]
        if len(meta.get("base_commit", "")) != 40:
            problems.append("base_commit is not 40 chars")
        for k in ("repo", "license"):
            if not meta.get(k):
                problems.append(f"task.toml metadata.{k} missing")
    except Exception as exc:  # noqa: BLE001 - any parse problem is a layout failure
        problems.append(f"task.toml unreadable: {exc}")
    return problems
