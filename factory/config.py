"""Factory configuration. Every value can be overridden with an environment variable."""

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env(name, default):
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Config:
    # Target repository (the brief's compulsory choice) at a real release commit.
    repo: str = _env("FACTORY_REPO", "pallets/click")
    repo_url: str = _env("FACTORY_REPO_URL", "https://github.com/pallets/click.git")
    base_commit: str = _env("FACTORY_BASE_COMMIT", "cf19179e8e2fd54c601378cec9e0d21bb12b6fb1")
    base_tag: str = _env("FACTORY_BASE_TAG", "8.5.1")
    upstream_ref: str = _env("FACTORY_UPSTREAM_REF", "origin/main")
    license: str = _env("FACTORY_LICENSE", "BSD-3-Clause")
    python_image: str = _env("FACTORY_PYTHON_IMAGE", "python:3.12.16-slim")
    # pytest and its full dependency closure, pinned (measured with pip freeze in the task image).
    test_requirements: str = _env("FACTORY_TEST_REQUIREMENTS",
                                  "pytest==8.4.1 iniconfig==2.3.1 packaging==26.4 pluggy==1.7.0 Pygments==2.21.0")

    # LLM backend: "claude_cli" (Claude Code headless, uses the local login) or "openai" (API key).
    llm_backend: str = _env("FACTORY_LLM_BACKEND", "claude_cli")
    model_propose: str = _env("FACTORY_MODEL_PROPOSE", "opus")
    model_spec: str = _env("FACTORY_MODEL_SPEC", "opus")
    model_implement: str = _env("FACTORY_MODEL_IMPLEMENT", "opus")
    model_tests: str = _env("FACTORY_MODEL_TESTS", "opus")
    model_repair: str = _env("FACTORY_MODEL_REPAIR", "opus")
    # Blind-solve spec gate (L9): the solver that sees only instruction.md, and the coverage judge.
    model_blind: str = _env("FACTORY_MODEL_BLIND", "opus")
    model_judge: str = _env("FACTORY_MODEL_JUDGE", "opus")
    blind_gate: bool = _env("FACTORY_BLIND_GATE", "1") == "1"
    # G2b spec neutrality: rewrite instruction lines that prescribe an implementation technique.
    spec_neutrality: bool = _env("FACTORY_SPEC_NEUTRALITY", "1") == "1"
    replay: bool = _env("FACTORY_REPLAY", "0") == "1"

    # Paths.
    work_dir: Path = Path(_env("FACTORY_WORK_DIR", str(ROOT / ".work")))
    cache_dir: Path = Path(_env("FACTORY_CACHE_DIR", str(ROOT / "llm_cache")))
    tasks_dir: Path = Path(_env("FACTORY_TASKS_DIR", str(ROOT / "tasks")))
    runs_dir: Path = Path(_env("FACTORY_RUNS_DIR", str(ROOT / "runs")))
    evidence_dir: Path = Path(_env("FACTORY_EVIDENCE_DIR", str(ROOT / "evidence")))
    templates_dir: Path = ROOT / "templates"
    harbor_bin: str = _env("FACTORY_HARBOR_BIN", "harbor")
    task_namespace: str = _env("FACTORY_TASK_NAMESPACE", "click-factory")
    # task.toml [task].authors (Harbor's Author model: a table with a name).
    task_authors: str = _env("FACTORY_TASK_AUTHORS", "Team Davincible")

    @property
    def clone_dir(self) -> Path:
        return self.work_dir / "repo"



def load() -> Config:
    return Config()
