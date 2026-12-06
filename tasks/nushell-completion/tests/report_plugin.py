"""pytest plugin: stream every test report to the verifier over an inherited pipe.

Loaded with `-p report_plugin` while pytest parses its arguments, i.e. before any conftest.py
or test module is imported, so before a single line of the code under test runs.

At import it takes the pipe fd and the run nonce from the environment and deletes every
FACTORY_* variable from os.environ. Everything it needs later (the fd, the nonce, os.write,
json.dumps) is bound into closures here, so rebinding module globals or patching os.write /
json.dumps afterwards does not change what it sends.

It decides nothing. Each record is forwarded raw (node id, phase, outcome, xfail flag) the moment
pytest logs it, and the verifier process (a different uid, outside this interpreter) rebuilds the
outcomes and cross-checks them against pytest's own terminal summary and exit status.

Wire format: one JSON line per record, [nonce, seq, kind, payload]:
  H  header, payload = pid
  R  test report, payload = [nodeid, when, outcome, wasxfail]
  C  failed collection, payload = nodeid
  X  exception raised in a test's call phase, payload = [nodeid, exception type name, line number of
     the deepest traceback entry inside the test's own file (or null)]; taken from the CallInfo
     before any report object exists, so the verifier can check WHERE a canary failed
  T  trailer, payload = [number of R records, exitstatus]; the fd is closed right after it.
"""

import json
import os

import pytest


def _make_emitter():
    fd = int(os.environ["FACTORY_STREAM_FD"])
    nonce = os.environ["FACTORY_STREAM_NONCE"]
    for k in [k for k in os.environ if k.startswith("FACTORY_")]:
        del os.environ[k]
    write, dumps, close = os.write, json.dumps, os.close
    quiet = (pytest.skip.Exception, pytest.xfail.Exception)
    state = {"seq": 0, "reports": 0, "open": True}

    def emit(kind, payload):
        if not state["open"]:
            return
        data = (dumps([nonce, state["seq"], kind, payload], separators=(",", ":")) + "\n").encode()
        state["seq"] += 1
        while data:
            data = data[write(fd, data):]

    def report(rep):
        state["reports"] += 1
        emit("R", [rep.nodeid, rep.when, rep.outcome, getattr(rep, "wasxfail", None) is not None])

    def collect(rep):
        if rep.failed:
            emit("C", rep.nodeid)

    def crash(item, call):
        if call.when != "call" or call.excinfo is None or call.excinfo.errisinstance(quiet):
            return
        own = str(item.path)
        line = None
        for entry in call.excinfo.traceback:
            if str(entry.path) == own:
                line = entry.lineno + 1
        emit("X", [item.nodeid, call.excinfo.typename, line])

    def finish(exitstatus):
        emit("T", [state["reports"], int(exitstatus)])
        state["open"] = False
        close(fd)

    emit("H", os.getpid())
    return report, collect, crash, finish


if "FACTORY_STREAM_FD" in os.environ:
    _report, _collect, _crash, _finish = _make_emitter()

    # trylast: pytest's own reporting (terminal summary, session failure count, exit status) sees
    # each report before this hook does, so a hook impl that mutates the report object on its way
    # here cannot change what pytest itself counted; the verifier then sees the disagreement.
    # The closures are bound as default arguments (pluggy ignores defaulted parameters), so
    # rebinding this module's globals afterwards changes nothing.
    @pytest.hookimpl(trylast=True)
    def pytest_runtest_logreport(report, _r=_report):
        _r(report)

    # tryfirst wrapper: sees the raw CallInfo before any report object is built from it.
    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_makereport(item, call, _x=_crash):
        _x(item, call)
        yield

    @pytest.hookimpl(trylast=True)
    def pytest_collectreport(report, _c=_collect):
        _c(report)

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(session, exitstatus, _f=_finish):
        _f(exitstatus)

    del _report, _collect, _crash, _finish, _make_emitter
