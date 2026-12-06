"""Reward computation for a generated task (runs inside the task container, under `python -S`).

reward = 0.0 if any pass_to_pass test is not "passed",
         else (# fail_to_pass tests "passed") / len(fail_to_pass).
A test id that is missing from the report (not collected) counts as not passed.

Hardened invocation (shared with the factory's local gate, so both decide "passed" the same way):
pytest runs as `python -S -m pytest` with an explicit PYTHONPATH (this verifier dir, /app/src,
site-packages), so planted .pth / sitecustomize files never execute, and with
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1, so a planted pytest11 entry point never loads. Only the
report plugin shipped next to this file is loaded, explicitly.

Usage:
  python -S verify.py                      compute the reward (Harbor verifier)
  python -S verify.py --raw OUT.json ARGS  run pytest ARGS, write node-id outcomes to OUT.json
"""

import json
import os
import shutil
import subprocess
import sys
import sysconfig

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = "/logs/verifier"
REPO_DIR = "/app"


def pytest_run(args, report_path, log_path=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "PYTHON"))}
    env.update({
        "FACTORY_REPORT": report_path,
        "PYTHONPATH": os.pathsep.join([HERE, os.path.join(REPO_DIR, "src"), sysconfig.get_paths()["purelib"]]),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
    })
    cmd = [sys.executable, "-S", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "report_plugin", *args]
    proc = subprocess.run(cmd, cwd=REPO_DIR, env=env, capture_output=True, text=True)
    if log_path:
        with open(log_path, "w") as fh:
            fh.write(proc.stdout + proc.stderr)
    try:
        with open(report_path) as fh:
            return json.load(fh), proc.stdout + proc.stderr
    except (OSError, ValueError):
        return {}, proc.stdout + proc.stderr


def main():
    with open(os.path.join(HERE, "fail_to_pass.json")) as fh:
        f2p = json.load(fh)
    with open(os.path.join(HERE, "pass_to_pass.json")) as fh:
        p2p = json.load(fh)
    os.makedirs(LOG_DIR, exist_ok=True)

    regression, _ = pytest_run(["tests"], os.path.join(LOG_DIR, "p2p_report.json"), os.path.join(LOG_DIR, "p2p.log"))
    broken = [t for t in p2p if regression.get(t) != "passed"]

    feature_files = sorted({t.split("::", 1)[0] for t in f2p})
    for rel in feature_files:
        shutil.copy(os.path.join(HERE, os.path.basename(rel)), os.path.join(REPO_DIR, rel))
    feature, _ = pytest_run(feature_files, os.path.join(LOG_DIR, "f2p_report.json"), os.path.join(LOG_DIR, "f2p.log"))
    passed = [t for t in f2p if feature.get(t) == "passed"]

    reward = 0.0 if broken else len(passed) / len(f2p)
    summary = {"reward": reward, "p2p_total": len(p2p), "p2p_broken": broken[:50],
               "f2p_total": len(f2p), "f2p_passed": len(passed)}
    with open(os.path.join(LOG_DIR, "summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1)
    with open(os.path.join(LOG_DIR, "reward.txt"), "w") as fh:
        fh.write(f"{reward}\n")
    print(json.dumps(summary))


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--raw":
        outcomes, log = pytest_run(sys.argv[3:], sys.argv[2])
        sys.stdout.write(log)
    else:
        main()
