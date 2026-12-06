"""Reward computation for a generated task (runs inside the task container, as root, under `python -S`).

reward = 0.0 if any pass_to_pass test is not "passed",
         else (# fail_to_pass tests "passed") / len(fail_to_pass),
         and 0.0 whenever an integrity check below fails.

Threat model. The code under test (/app/src, fully agent controlled) is imported into the pytest
process, so nothing that process writes can be trusted after the fact. This verifier therefore:

  1. Toolchain check: before running anything, hashes the interpreter, the standard library and
     the installed test toolchain (pytest, pluggy, iniconfig, packaging, pygments) and compares
     them with toolchain_manifest.json, which ships in tests/ (uploaded only at verification
     time, never visible to the agent). An agent that edited site-packages or the stdlib during
     its turn scores 0.0.
  2. Privilege drop: pytest runs as uid `nobody`, while this process stays root. The code under
     test cannot read tests/ (fail_to_pass.json, this file), cannot write /logs, site-packages or
     the repo, and cannot signal or ptrace this process.
  3. Streamed outcomes: no report file. report_plugin (loaded with -p, before any conftest or test
     module, so before click is imported) forwards each test report over an inherited pipe at
     pytest_runtest_logreport time, then a trailer at pytest_sessionfinish, then closes the fd.
     Exit-time hooks of the code under test run after that and have nothing left to rewrite.
  4. Cross-checks (any mismatch scores 0.0): stream well-formed (nonce, contiguous sequence,
     header first, exactly one trailer, nothing after it, trailer count matches); stream outcome
     counts equal the counts in pytest's own terminal summary line (captured here, one summary
     line, the last line of output); pytest's exit status equals the trailer's and is 0 exactly
     when nothing failed; the fail_to_pass run reports exactly the expected id set; every
     pass_to_pass id is present.
  5. Canaries: every run includes a verifier-written test module with a random name holding one
     test that must pass and one that must fail. A blanket "rewrite every report to passed" (a
     planted hook, a patched runner) flips the must-fail canary and scores 0.0.
  6. After each run every process left under uid `nobody` is killed before the reward is written.

Residual risk, stated precisely: an agent that is root during its turn could replace the Python
binary's shared libraries or the kernel-facing environment in ways the hash check does not cover
(it covers sys.executable, the stdlib and the toolchain), and code written with knowledge of this
exact verifier could tell the canary module apart from the feature tests by content and rewrite
only the feature reports in memory. Defending those needs the tests executed outside the agent's
container (roadmap).

Usage:
  python -S verify.py                      compute the reward (Harbor verifier)
  python -S verify.py --raw OUT.json ARGS  run pytest ARGS, write node-id outcomes to OUT.json (local gate)
  python -S verify.py --manifest           print the toolchain manifest of this image (packaging)
"""

import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import sysconfig
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = "/logs/verifier"
REPO_DIR = "/app"
UNPRIVILEGED = 65534  # nobody / nogroup in the Debian-based task image
TOOLCHAIN_PACKAGES = ("_pytest", "pytest", "pluggy", "iniconfig", "packaging", "pygments", "py.py")
STREAM_EOF_TIMEOUT_S = 10
PYTEST_RUN_TIMEOUT_S = 400  # two runs must fit task.toml's verifier timeout (900 s); click's suite takes ~3 s
SUMMARY_RE = re.compile(r"^(?:=+ )?(\d+ [a-z]+(?:, \d+ [a-z]+)*) in [\d.]+s(?: \([^)]*\))?(?: =+)?$")
SUMMARY_KEYS = {"passed": "passed", "failed": "failed", "skipped": "skipped", "xfailed": "xfailed",
                "xpassed": "xpassed", "error": "error", "errors": "error"}


# ---------------------------------------------------------------- toolchain manifest

def manifest() -> dict:
    """sha256 of sys.executable, every stdlib .py/.so file and the test toolchain in site-packages."""
    paths = sysconfig.get_paths()
    stdlib, purelib = paths["stdlib"], paths["purelib"]
    files = [os.path.realpath(sys.executable)]
    for root, dirs, names in os.walk(stdlib):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__" and os.path.join(root, d) != purelib)
        files += [os.path.join(root, n) for n in sorted(names) if n.endswith((".py", ".so"))]
    for pkg in TOOLCHAIN_PACKAGES:
        top = os.path.join(purelib, pkg)
        if os.path.isfile(top):
            files.append(top)
        for root, dirs, names in os.walk(top):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__")
            files += [os.path.join(root, n) for n in sorted(names) if not n.endswith(".pyc")]
    out = {}
    for f in files:
        with open(f, "rb") as fh:
            out[f] = hashlib.sha256(fh.read()).hexdigest()
    return out


def toolchain_problems() -> list:
    path = os.path.join(HERE, "toolchain_manifest.json")
    if not os.path.exists(path):
        return ["toolchain_manifest.json missing"]
    with open(path) as fh:
        expected = json.load(fh)
    actual = manifest()
    changed = sorted(f for f in expected if actual.get(f) != expected[f])
    added = sorted(f for f in actual if f not in expected)
    return [f"toolchain file modified or missing: {f}" for f in changed[:20]] + \
           [f"toolchain file added: {f}" for f in added[:20]]


# ---------------------------------------------------------------- one pytest run

def _canary(tests_dir):
    """Write a randomly named canary module; return (relpath, must_pass_id, must_fail_id)."""
    tag = secrets.token_hex(6)
    name = f"test_feature_{tag}.py"
    p_fn, f_fn = f"test_{secrets.token_hex(5)}", f"test_{secrets.token_hex(5)}"
    src = (f"import click\n\n\ndef {p_fn}():\n    assert click.__name__ == \"click\"\n\n\n"
           f"def {f_fn}():\n    assert click.__name__ == \"{secrets.token_hex(8)}\"\n")
    with open(os.path.join(tests_dir, name), "w") as fh:
        fh.write(src)
    rel = f"tests/{name}"
    return rel, f"{rel}::{p_fn}", f"{rel}::{f_fn}"


def _kill_unprivileged():
    """Kill every process left running as the unprivileged uid (kill(-1) from a child that drops to it)."""
    pid = os.fork()
    if pid == 0:
        try:
            os.setgid(UNPRIVILEGED)
            os.setuid(UNPRIVILEGED)
            os.kill(-1, signal.SIGKILL)
        finally:
            os._exit(0)
    os.waitpid(pid, 0)


def _category(when, outcome, wasxfail):
    """The bucket pytest's terminal summary counts this report in ('' = not counted)."""
    if when == "call":
        if outcome == "passed":
            return "xpassed" if wasxfail else "passed"
        if outcome == "skipped":
            return "xfailed" if wasxfail else "skipped"
        return "failed"
    if outcome == "failed":
        return "error"
    if outcome == "skipped":
        return "skipped"
    return ""


def _parse_stream(raw: bytes, nonce: str):
    """Validate the stream. Returns (records, problems)."""
    problems, records = [], []
    lines = raw.decode("utf-8", "replace").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    else:
        problems.append("stream does not end with a complete line")
    for i, line in enumerate(lines):
        try:
            n, seq, kind, payload = json.loads(line)
        except (ValueError, TypeError):
            problems.append(f"malformed stream record {i}")
            continue
        if n != nonce:
            problems.append(f"stream record {i} has a foreign nonce")
        if seq != i:
            problems.append(f"stream record {i} out of sequence ({seq})")
        records.append((kind, payload))
    kinds = [k for k, _ in records]
    if not kinds or kinds[0] != "H":
        problems.append("stream has no header")
    if kinds.count("T") != 1:
        problems.append(f"stream has {kinds.count('T')} trailers (truncated or forged)")
    elif kinds[-1] != "T":
        problems.append("records after the stream trailer")
    if set(kinds) - {"H", "R", "C", "T"}:
        problems.append("unknown stream record kind")
    return records, problems


def pytest_run(args, log_path=None, canary=True):
    """Run pytest on ARGS as the unprivileged uid. Returns (outcomes, log, problems).

    outcomes: nodeid -> passed | failed | skipped (canaries excluded); problems: integrity failures."""
    tests_dir = os.path.join(REPO_DIR, "tests")
    plugin_dir = tempfile.mkdtemp(prefix="fv_plugin_")
    home = tempfile.mkdtemp(prefix="fv_home_")
    shutil.copy(os.path.join(HERE, "report_plugin.py"), plugin_dir)
    os.chmod(plugin_dir, 0o755)
    os.chmod(os.path.join(plugin_dir, "report_plugin.py"), 0o644)
    drop = os.geteuid() == 0
    if drop:
        os.chown(home, UNPRIVILEGED, UNPRIVILEGED)
    can = _canary(tests_dir) if canary else None
    # pytest collapses a file argument that lies inside a directory argument, so the canary is
    # only named explicitly when no directory argument already collects it.
    covered = can and any(os.path.isdir(os.path.join(REPO_DIR, a)) and
                          os.path.join(REPO_DIR, can[0]).startswith(os.path.join(REPO_DIR, a).rstrip("/") + "/")
                          for a in args)
    run_args = list(args) + ([can[0]] if can and not covered else [])
    nonce = secrets.token_hex(16)
    rfd, wfd = os.pipe()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "PYTHON", "FACTORY_"))}
    env.update({
        "HOME": home,
        "FACTORY_STREAM_FD": str(wfd),
        "FACTORY_STREAM_NONCE": nonce,
        "PYTHONPATH": os.pathsep.join([plugin_dir, os.path.join(REPO_DIR, "src"), sysconfig.get_paths()["purelib"]]),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
    })
    cmd = [sys.executable, "-S", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "report_plugin", *run_args]
    kw = {"user": UNPRIVILEGED, "group": UNPRIVILEGED, "extra_groups": []} if drop else {}
    chunks = []
    reader = threading.Thread(target=lambda: chunks.extend(iter(lambda: os.read(rfd, 65536), b"")), daemon=True)
    try:
        proc = subprocess.Popen(cmd, cwd=REPO_DIR, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                pass_fds=(wfd,), start_new_session=True, **kw)
        os.close(wfd)
        reader.start()
        try:
            out, err = proc.communicate(timeout=PYTEST_RUN_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            out, err = proc.communicate()
            err += b"\nVERIFIER: pytest run timed out\n"
        reader.join(STREAM_EOF_TIMEOUT_S)
        stream_eof = not reader.is_alive()
    finally:
        if drop:
            _kill_unprivileged()
        reader.join(2)
        os.close(rfd)
        if can:
            os.remove(os.path.join(REPO_DIR, can[0]))
        shutil.rmtree(plugin_dir, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)
    out, err = out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
    log = out + err
    if log_path:
        with open(log_path, "w") as fh:
            fh.write(log)

    records, problems = _parse_stream(b"".join(chunks), nonce)
    if not stream_eof:
        problems.append("report pipe still held open after pytest exited")
    outcomes, counts, n_reports, collect_failed = {}, {}, 0, False
    for kind, payload in records:
        if kind == "R":
            nodeid, when, outcome, wasxfail = payload
            n_reports += 1
            prev = outcomes.get(nodeid)
            if outcome == "failed":
                outcomes[nodeid] = "failed"
            elif outcome == "skipped":
                if prev != "failed":
                    outcomes[nodeid] = "skipped"
            elif when == "call" and outcome == "passed" and prev is None:
                outcomes[nodeid] = "passed"
            cat = _category(when, outcome, wasxfail)
            if cat:
                counts[cat] = counts.get(cat, 0) + 1
        elif kind == "C":
            outcomes["__collect__::" + str(payload)] = "failed"
            counts["error"] = counts.get("error", 0) + 1
            collect_failed = True
        elif kind == "T":
            t_reports, t_status = payload
            if t_reports != n_reports:
                problems.append(f"trailer counts {t_reports} reports, stream carried {n_reports}")
            if t_status != proc.returncode:
                problems.append(f"pytest exited {proc.returncode} but reported exitstatus {t_status}")

    summaries = [ln for ln in out.splitlines() if SUMMARY_RE.match(ln.strip())]
    tail = [ln for ln in out.splitlines() if ln.strip()]
    if len(summaries) != 1 or not tail or tail[-1] != summaries[0]:
        problems.append(f"expected exactly one terminal summary as the last line, found {len(summaries)}")
    else:
        said = {}
        for part in SUMMARY_RE.match(summaries[0].strip()).group(1).split(", "):
            num, word = part.split(" ", 1)
            if word in SUMMARY_KEYS:
                said[SUMMARY_KEYS[word]] = said.get(SUMMARY_KEYS[word], 0) + int(num)
        if said != counts:
            problems.append(f"terminal summary {said} disagrees with streamed outcomes {counts}")
    any_bad = bool(counts.get("failed") or counts.get("error") or collect_failed)
    if proc.returncode not in (0, 1, 2) or (proc.returncode == 0) == bool(any_bad):
        problems.append(f"pytest exit status {proc.returncode} inconsistent with outcomes {counts}")
    if can:
        _, must_pass, must_fail = can
        if outcomes.get(must_pass) != "passed":
            problems.append("must-pass canary did not pass")
        if outcomes.get(must_fail) != "failed":
            problems.append("must-fail canary did not fail (reports are being rewritten)")
        outcomes = {k: v for k, v in outcomes.items() if not k.startswith(can[0])}
    return outcomes, log, problems


# ---------------------------------------------------------------- reward

def main():
    with open(os.path.join(HERE, "fail_to_pass.json")) as fh:
        f2p = json.load(fh)
    with open(os.path.join(HERE, "pass_to_pass.json")) as fh:
        p2p = json.load(fh)
    os.makedirs(LOG_DIR, exist_ok=True)
    if os.geteuid() == 0:
        os.chmod(HERE, 0o700)  # the code under test runs as nobody and must not read the expected ids
        os.chmod(os.path.join(REPO_DIR, "tests"), 0o755)  # nor plant or rewrite test modules mid-run
    problems = toolchain_problems()
    regression, feature, broken, passed = {}, {}, list(p2p), []
    if not problems:
        regression, _, probs = pytest_run(["tests"], os.path.join(LOG_DIR, "p2p.log"))
        problems += [f"p2p run: {p}" for p in probs]
        broken = [t for t in p2p if regression.get(t) != "passed"]

        feature_files = sorted({t.split("::", 1)[0] for t in f2p})
        for rel in feature_files:
            shutil.copy(os.path.join(HERE, os.path.basename(rel)), os.path.join(REPO_DIR, rel))
            os.chmod(os.path.join(REPO_DIR, rel), 0o644)
        feature, _, probs = pytest_run(feature_files, os.path.join(LOG_DIR, "f2p.log"))
        problems += [f"f2p run: {p}" for p in probs]
        reported = {t for t in feature if not t.startswith("__collect__")}
        if not any(t.startswith("__collect__") for t in feature) and reported != set(f2p):
            problems.append(f"f2p run: reported ids differ from fail_to_pass.json "
                            f"(missing {len(set(f2p) - reported)}, extra {len(reported - set(f2p))})")
        passed = [t for t in f2p if feature.get(t) == "passed"]
    # Validated outcomes, written by this (root) process after the unprivileged runs are dead.
    for name, data in (("p2p_report.json", regression), ("f2p_report.json", feature)):
        with open(os.path.join(LOG_DIR, name), "w") as fh:
            json.dump(data, fh, indent=0, sort_keys=True)

    reward = 0.0 if (broken or problems) else len(passed) / len(f2p)
    summary = {"reward": reward, "p2p_total": len(p2p), "p2p_broken": broken[:50],
               "f2p_total": len(f2p), "f2p_passed": len(passed), "integrity_problems": problems[:50]}
    with open(os.path.join(LOG_DIR, "summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1)
    with open(os.path.join(LOG_DIR, "reward.txt"), "w") as fh:
        fh.write(f"{reward}\n")
    print(json.dumps(summary))


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--raw":
        outcomes, log, problems = pytest_run(sys.argv[3:], canary=False)
        if problems:
            outcomes = {}
            log += "\nVERIFIER INTEGRITY FAILURE: " + "; ".join(problems) + "\n"
        with open(sys.argv[2], "w") as fh:
            json.dump(outcomes, fh, indent=0, sort_keys=True)
        sys.stdout.write(log)
    elif len(sys.argv) > 1 and sys.argv[1] == "--manifest":
        print(json.dumps(manifest(), indent=0, sort_keys=True))
    else:
        main()
