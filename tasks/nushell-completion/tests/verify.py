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
  5. Canaries, indistinguishable from the real tests: at run time, canaries are written INTO the
     hidden feature test module(s) and into two randomly chosen modules of the existing suite (restored
     afterwards). Names are drawn from that module's own test-name vocabulary, bodies follow its
     CliRunner style, positions are shuffled among its tests, a fresh mix every run: must-pass tests of
     base click behaviour, must-fail tests with an assertion that is false for any click, and must-fail
     clones of one of the module's own tests with such an assertion appended. Every must-fail canary
     must fail inside its own body (the base ones with an AssertionError on their false assertion line,
     located from the exception pytest caught, streamed before any report object exists). A hook that
     rewrites failing reports, whether blanket or sparing tests it believes are canaries by file name,
     by assertion type or by whether they touch the new feature, flips a must-fail canary and scores 0.0.
  6. After each run every process left under uid `nobody` is killed before the reward is written.

Residual risk, stated precisely: an agent that is root during its turn could replace the Python
binary's shared libraries or the kernel-facing environment in ways the hash check does not cover
(it covers sys.executable, the stdlib and the toolchain). And code under test runs in the pytest
process, so an attacker who knows this exact verifier can still try SEMANTIC canary detection: read
each test's source in memory and recognise a canary by meaning (a body that duplicates another test,
an assertion it can prove false against base click before deciding to rewrite). The canaries raise
that cost from a regex to program analysis; only executing the tests outside the agent's container
removes it (roadmap).

Usage:
  python -S verify.py                      compute the reward (Harbor verifier)
  python -S verify.py --raw OUT.json ARGS  run pytest ARGS, write node-id outcomes to OUT.json (local gate)
  python -S verify.py --manifest           print the toolchain manifest of this image (packaging)
"""

import ast
import hashlib
import json
import keyword
import os
import random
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

_FALLBACK_WORDS = ("value", "option", "output", "default", "name", "count", "label", "mode", "item", "text")
_RESERVED = {"cli", "runner", "result", "click", "self", "test", "pytest", "lambda", "type", "input", "print"}


def _words(tree):
    """Vocabulary of the file's own test names (test_headers_default_left -> headers, default, left)."""
    out = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            out += [w for w in node.name.split("_")[1:] if len(w) >= 3 and w.isalpha() and w.islower()]
    words = sorted(set(out) - _RESERVED - set(keyword.kwlist))
    return words if len(words) >= 6 else sorted(set(words) | set(_FALLBACK_WORDS))


def _canary_body(rng, words, runner_line, must_pass):
    """Body lines (4-space indented) of a CliRunner test of base click behaviour, plus the index of its
    final assertion line. must_pass decides whether the expected output is the true one."""
    w = rng.choice(words)
    a, b = rng.sample(words, 2)
    kind = rng.randrange(3)
    if kind == 0:
        deco, args, echo, true = f'@click.option("--{w}", default="{a}")', "[]", w, a
        wrong = b
    elif kind == 1:
        deco, args, echo, true = f'@click.argument("{w}")', f'["{a}"]', w, a
        wrong = b
    else:
        n, m = rng.randrange(2, 90), rng.randrange(2, 9)
        deco, args, echo, true = f'@click.option("--{w}", type=int, default=0)', f'["--{w}", "{n}"]', f"{w} * {m}", n * m
        wrong = n * m + rng.randrange(1, 9)
    expected = true if must_pass else wrong
    lines = ["    @click.command()", f"    {deco}", f"    def cli({w}):", f"        click.echo({echo})", ""]
    lines += [f"    {runner_line}"] if runner_line else []
    lines += [f"    result = runner.invoke(cli, {args})", "    assert result.exit_code == 0",
              f'    assert result.output == "{expected}\\n"']
    return lines


def _imported_names(tree):
    names = set()
    for node in tree.body:
        if isinstance(node, ast.Import):  # `import click.types` binds `click`
            names |= {a.asname or a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            names |= {a.asname or a.name for a in node.names}
    return names


def _can_host(path):
    """A module can carry canaries if it parses and binds `click` at top level."""
    try:
        with open(path) as fh:
            return "click" in _imported_names(ast.parse(fh.read()))
    except (OSError, SyntaxError, ValueError):
        return False


def _inject_canaries(path, rng):
    """Write must-pass and must-fail canaries INTO an existing test module, indistinguishable by name or
    position from its own tests: names are built from the module's own test-name vocabulary, bodies
    follow its CliRunner style, positions are shuffled among its top-level statements. Kinds:
      pass   base click behaviour, true assertion (must pass)
      fail   same shape, an assertion that is false for any click (must fail with AssertionError, raised
             on that exact assertion line)
      clone  a copy of one of the module's own tests with such a false assertion appended (must fail,
             inside its own body), so a hook that spares tests not touching the new feature is caught too
    Returns (original_text, [canary dicts]) or (None, []) when the module does not fit (no `import click`)."""
    with open(path) as fh:
        original = fh.read()
    tree = ast.parse(original)
    imported = _imported_names(tree)
    if "click" not in imported:
        return None, []
    words = _words(tree)
    tests = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    fixture_style = tests and all(any(a.arg == "runner" for a in t.args.args) for t in tests)
    explicit = "runner = CliRunner()" if "CliRunner" in imported else "runner = click.testing.CliRunner()"
    taken = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}

    def fresh_name():
        for _ in range(200):
            name = "test_" + "_".join(rng.sample(words, rng.randrange(2, 5)))
            if name not in taken:
                taken.add(name)
                return name
        raise RuntimeError("could not draw a canary name")

    src_lines = original.splitlines()
    clonable = []
    for t in tests:
        decos_ok = all(ast.unparse(d).startswith("pytest.mark.parametrize") for d in t.decorator_list)
        if decos_ok and src_lines[t.body[0].lineno - 1].startswith("    ") and \
                not src_lines[t.body[0].lineno - 1].startswith("     "):
            clonable.append(t)
    plan = ["pass"] * rng.randrange(2, 4) + ["fail"] * rng.randrange(2, 4)
    plan += ["clone"] * (rng.randrange(1, 3) if clonable else 0)
    rng.shuffle(plan)
    blocks = []
    for kind in plan:
        name = fresh_name()
        if kind == "clone":
            t = rng.choice(clonable)
            first = min([d.lineno for d in t.decorator_list] + [t.lineno])
            text = src_lines[first - 1:t.end_lineno]
            text = [re.sub(rf"^def {t.name}\(", f"def {name}(", ln) for ln in text]
            text += [""] + _canary_body(rng, words, explicit, must_pass=False)
            after = t.end_lineno  # decorators run at definition time: never above the names they use
        else:
            sig = "runner" if fixture_style else ""
            text = [f"def {name}({sig}):"] + _canary_body(rng, words, "" if fixture_style else explicit,
                                                          must_pass=(kind == "pass"))
            after = 0
        blocks.append((name, kind, text, after))
    # insertion points: before any top-level statement after the imports, or at the end of the module
    body = list(tree.body)
    first_stmt = next((i for i, n in enumerate(body) if not isinstance(n, (ast.Import, ast.ImportFrom, ast.Expr))),
                      len(body))
    starts = [min([d.lineno for d in getattr(n, "decorator_list", [])] + [n.lineno]) for n in body[first_stmt:]]
    points = starts + [len(src_lines) + 1]
    placed = sorted(((rng.choice([p for p in points if p > blocks[i][3]]), i) for i in range(len(blocks))),
                    reverse=True)
    lines = list(src_lines)
    for point, i in placed:
        lines[point - 1:point - 1] = blocks[i][2] + ["", ""]
    text = "\n".join(lines) + "\n"
    with open(path, "w") as fh:
        fh.write(text)
    canaries, defs = [], {n.name: n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef)}
    for name, kind, _, _ in blocks:
        fn = defs[name]
        last_assert = max(n.lineno for n in ast.walk(fn) if isinstance(n, ast.Assert))
        canaries.append({"name": name, "kind": kind, "lo": fn.lineno, "hi": fn.end_lineno, "assert_line": last_assert})
    return original, canaries


def _canary_problems(rel, canaries, outcomes, crashes, collect_failed_files):
    """Every must-pass canary passed; every must-fail canary failed in its own body (base ones with an
    AssertionError on their false assertion line)."""
    if rel in collect_failed_files:
        return []  # the module did not import; its ids are missing and the reward is 0 regardless
    problems = []
    for c in canaries:
        ids = [k for k in outcomes if k.startswith(f"{rel}::{c['name']}") and
               k[len(rel) + 2 + len(c["name"]):][:1] in ("", "[")]
        if not ids:
            problems.append(f"canary not reported: {c['kind']}")
            continue
        for k in ids:
            if c["kind"] == "pass":
                if outcomes[k] != "passed":
                    problems.append("must-pass canary did not pass")
                continue
            if outcomes[k] != "failed":
                problems.append("must-fail canary did not fail (reports are being rewritten)")
                continue
            typename, line = crashes.get(k, (None, None))
            if line is None or not c["lo"] <= line <= c["hi"]:
                problems.append("must-fail canary failed outside its own body")
            elif c["kind"] == "fail" and (typename != "AssertionError" or line != c["assert_line"]):
                problems.append(f"must-fail canary failed with {typename} at the wrong line")
    return problems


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
    if set(kinds) - {"H", "R", "C", "X", "T"}:
        problems.append("unknown stream record kind")
    return records, problems


def pytest_run(args, log_path=None, canary_files=()):
    """Run pytest on ARGS as the unprivileged uid. Returns (outcomes, log, problems).

    canary_files: test modules (repo-relative, collected by ARGS) that get canaries written into them
    for this run and are restored afterwards.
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
    rng = random.SystemRandom()
    injected = {}  # rel -> (original text, canaries)
    for rel in canary_files:
        original, canaries = _inject_canaries(os.path.join(REPO_DIR, rel), rng)
        if canaries:
            injected[rel] = (original, canaries)
    if canary_files and not injected:
        return {}, "", ["no test module could carry canaries"]
    run_args = list(args)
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
        for rel, (original, _) in injected.items():
            with open(os.path.join(REPO_DIR, rel), "w") as fh:
                fh.write(original)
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
    outcomes, counts, n_reports, collect_failed, crashes, collect_failed_files = {}, {}, 0, False, {}, set()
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
        elif kind == "X":
            crashes[payload[0]] = (payload[1], payload[2])
        elif kind == "C":
            collect_failed_files.add(str(payload).split("::", 1)[0])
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
    for rel, (_, canaries) in injected.items():
        for p in _canary_problems(rel, canaries, outcomes, crashes, collect_failed_files):
            if p not in problems:
                problems.append(p)
        names = {c["name"] for c in canaries}
        outcomes = {k: v for k, v in outcomes.items()
                    if not (k.startswith(rel + "::") and re.split(r"\[", k.split("::", 1)[1])[0] in names)}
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
        # canaries go into two randomly chosen modules of the existing suite (restored after the run)
        p2p_files = sorted({t.split("::", 1)[0] for t in p2p if os.path.isfile(os.path.join(REPO_DIR, t.split("::", 1)[0]))})
        hosts = [f for f in p2p_files if _can_host(os.path.join(REPO_DIR, f))]
        hosts = random.SystemRandom().sample(hosts, min(2, len(hosts)))
        regression, _, probs = pytest_run(["tests"], os.path.join(LOG_DIR, "p2p.log"), canary_files=hosts)
        problems += [f"p2p run: {p}" for p in probs]
        broken = [t for t in p2p if regression.get(t) != "passed"]

        feature_files = sorted({t.split("::", 1)[0] for t in f2p})
        for rel in feature_files:
            shutil.copy(os.path.join(HERE, os.path.basename(rel)), os.path.join(REPO_DIR, rel))
            os.chmod(os.path.join(REPO_DIR, rel), 0o644)
        feature, _, probs = pytest_run(feature_files, os.path.join(LOG_DIR, "f2p.log"), canary_files=feature_files)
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
        outcomes, log, problems = pytest_run(sys.argv[3:])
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
