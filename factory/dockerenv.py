"""Local gate runtime: the exact task image, with a candidate worktree mounted at /app.

The image is built from templates/Dockerfile (the same file every task ships), so the
local gate and Harbor see the same Python, pytest, less and click install. Tests run with
--network none, like the Harbor task (network_mode = "no-network").
"""

import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from .config import Config
from .constants import PYTEST_TIMEOUT_SEC


def render_dockerfile(cfg: Config) -> str:
    return (cfg.templates_dir / "Dockerfile").read_text().format(
        repo_url=cfg.repo_url, base_commit=cfg.base_commit, python_image=cfg.python_image,
        test_requirements=cfg.test_requirements,
    )


def image_tag(cfg: Config) -> str:
    """Tag derived from the rendered Dockerfile, so any template change forces a rebuild."""
    digest = hashlib.sha256(render_dockerfile(cfg).encode()).hexdigest()[:12]
    return f"factory-{cfg.repo.split('/')[-1]}:{digest}"


def ensure_image(cfg: Config) -> str:
    tag = image_tag(cfg)
    probe = subprocess.run(["docker", "image", "inspect", tag], capture_output=True)
    if probe.returncode == 0:
        return tag
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "Dockerfile").write_text(render_dockerfile(cfg))
        subprocess.run(["docker", "build", "-q", "-t", tag, tmp], check=True)
    return tag


def toolchain_manifest(cfg: Config) -> str:
    """The task image's toolchain manifest (verify.py --manifest), cached per image tag. Shipped as
    tests/toolchain_manifest.json so the verifier can detect an agent that edited the stdlib or pytest."""
    image = ensure_image(cfg)
    path = cfg.work_dir / f"toolchain_manifest_{image.split(':')[1]}.json"
    if not path.exists():
        cmd = ["docker", "run", "--rm", "--network", "none", "-v", f"{cfg.templates_dir.resolve()}:/factory:ro",
               image, "python", "-S", "/factory/verify.py", "--manifest"]
        out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
        json.loads(out)
        cfg.work_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(out)
    return path.read_text()


def run_pytest(cfg: Config, worktree: Path, args: list, timeout=PYTEST_TIMEOUT_SEC):
    """Run pytest in the task image on `worktree`. Returns (outcomes: dict nodeid->outcome, log: str)."""
    image = ensure_image(cfg)
    with tempfile.TemporaryDirectory(dir=cfg.work_dir) as out:
        cmd = [
            "docker", "run", "--rm", "--network", "none",
            "-v", f"{worktree.resolve()}:/app",
            "-v", f"{cfg.templates_dir.resolve()}:/factory:ro",
            "-v", f"{Path(out).resolve()}:/out",
            "-w", "/app", image,
            "python", "-S", "/factory/verify.py", "--raw", "/out/report.json", *args,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            log = proc.stdout + proc.stderr
        except subprocess.TimeoutExpired as exc:
            return {}, f"TIMEOUT after {timeout}s: {exc}"
        report = Path(out) / "report.json"
        outcomes = json.loads(report.read_text()) if report.exists() else {}
    return outcomes, log


def run_script(cfg: Config, worktree: Path, script: Path, extra_mounts=(), timeout=3600):
    """Run a python script inside the task image (used by the mutation runner)."""
    image = ensure_image(cfg)
    cmd = ["docker", "run", "--rm", "--network", "none",
           "-v", f"{worktree.resolve()}:/app",
           "-v", f"{cfg.templates_dir.resolve()}:/factory:ro",
           "-v", f"{script.parent.resolve()}:/job",
           "-e", "PYTHONPATH=/factory", "-e", "PYTHONDONTWRITEBYTECODE=1"]
    for host, guest in extra_mounts:
        cmd += ["-v", f"{Path(host).resolve()}:{guest}"]
    cmd += ["-w", "/app", image, "python", f"/job/{script.name}"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return proc.returncode, proc.stdout + proc.stderr
