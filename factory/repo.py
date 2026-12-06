"""Deterministic repository access: clone, per-candidate worktrees, API index, edits, diffs."""

import ast
import re
import shutil
import subprocess
import threading
from pathlib import Path

from .config import Config
from .constants import PATCH_ALLOWED_PREFIX, UPSTREAM_FETCH_TIMEOUT_S


class EditError(RuntimeError):
    pass


_GIT_LOCK = threading.Lock()  # worktree add/remove/prune mutate shared .git state


def git(cwd, *args, check=True, timeout=None):
    try:
        proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        if check:
            raise RuntimeError(f"git {' '.join(args)} timed out after {timeout}s")
        return ""
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def ensure_clone(cfg: Config) -> Path:
    """Clone the target repo once and fetch the upstream ref used by the absence check."""
    d = cfg.clone_dir
    if not (d / ".git").exists():
        d.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", cfg.repo_url, str(d)], check=True)
    if git(d, "cat-file", "-t", cfg.base_commit, check=False).strip() != "commit":
        git(d, "fetch", "-q", "origin")
    remote, _, branch = cfg.upstream_ref.partition("/")
    # best effort: a stalled network (or a sleeping laptop) must not hang every stage
    git(d, "fetch", "-q", remote, branch, check=False, timeout=UPSTREAM_FETCH_TIMEOUT_S)
    return d


def make_worktree(cfg: Config, name: str) -> Path:
    """Fresh detached worktree at the base commit (removes a stale one with the same name)."""
    with _GIT_LOCK:
        return _make_worktree(cfg, name)


def _make_worktree(cfg: Config, name: str) -> Path:
    clone = ensure_clone(cfg)
    wt = cfg.work_dir / "wt" / name
    if wt.exists():
        git(clone, "worktree", "remove", "--force", str(wt), check=False)
        if wt.exists():
            shutil.rmtree(wt)
    git(clone, "worktree", "prune")
    wt.parent.mkdir(parents=True, exist_ok=True)
    git(clone, "worktree", "add", "-q", "--detach", str(wt), cfg.base_commit)
    return wt


def read_at(cfg: Config, ref: str, path: str) -> str:
    return git(cfg.clone_dir, "show", f"{ref}:{path}", check=False)


def src_files(cfg: Config, ref=None):
    ref = ref or cfg.base_commit
    out = git(cfg.clone_dir, "ls-tree", "-r", "--name-only", ref, "src/")
    return [p for p in out.splitlines() if p.endswith(".py")]


def word_present(cfg: Config, ref: str, word: str) -> list:
    """Files under src/ at `ref` containing `word` as a whole identifier."""
    proc = subprocess.run(
        ["git", "grep", "-l", "-w", "-F", word, ref, "--", "src/"],
        cwd=cfg.clone_dir, capture_output=True, text=True,
    )
    return [line.split(":", 1)[1] for line in proc.stdout.splitlines() if ":" in line]


def api_index(cfg: Config) -> str:
    """Compact text map of the public API: per module, classes/functions with signatures."""
    lines = []
    for path in src_files(cfg):
        name = Path(path).name
        if name.startswith("_") and name != "__init__.py":
            continue
        tree = ast.parse(read_at(cfg, cfg.base_commit, path))
        lines.append(f"## {path}")
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
                methods = [n.name for n in node.body if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")]
                init = next((n for n in node.body if isinstance(n, ast.FunctionDef) and n.name == "__init__"), None)
                sig = ""
                if init is not None:
                    args = [a.arg for a in init.args.args[1:]] + [a.arg for a in init.args.kwonlyargs]
                    sig = "(" + ", ".join(args) + ")"
                lines.append(f"class {node.name}{sig}: methods {', '.join(methods)}")
            elif isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
                args = [a.arg for a in node.args.args] + [a.arg for a in node.args.kwonlyargs]
                lines.append(f"def {node.name}({', '.join(args)})")
    return "\n".join(lines)


def apply_edits(wt: Path, edits: list) -> list:
    """Apply search/replace edits atomically (all or nothing).

    Each search must occur exactly once in the file as modified by the previous edits.
    Returns touched paths.
    """
    pending = {}
    for i, e in enumerate(edits):
        path = e.get("path", "")
        if not path.startswith(PATCH_ALLOWED_PREFIX) or ".." in path:
            raise EditError(f"edit {i}: path {path!r} is outside {PATCH_ALLOWED_PREFIX}")
        f = wt / path
        search, replace = e.get("search", ""), e.get("replace", "")
        if path not in pending:
            pending[path] = f.read_text() if f.exists() else None
        text = pending[path]
        if text is None:
            if search:
                raise EditError(f"edit {i}: {path} does not exist")
            pending[path] = replace
            continue
        count = text.count(search) if search else 0
        if count != 1:
            raise EditError(f"edit {i}: search block found {count} times in {path} (must be exactly 1). "
                            f"First line of search: {search.splitlines()[0] if search else '<empty>'!r}")
        pending[path] = text.replace(search, replace, 1)
    for path, text in pending.items():
        (wt / path).parent.mkdir(parents=True, exist_ok=True)
        (wt / path).write_text(text)
    return list(pending)


def diff(wt: Path) -> str:
    git(wt, "add", "-A", "-N", ".")
    return git(wt, "diff", "--", "src/")


def reset_to_base(wt: Path, cfg: Config):
    git(wt, "checkout", "-q", "--", ".")
    git(wt, "clean", "-fdq")
    git(wt, "checkout", "-q", "--detach", cfg.base_commit)


def patched_files(patch: str) -> list:
    return sorted(set(re.findall(r"^\+\+\+ b/(\S+)", patch, re.M)))
