"""pytest plugin: write one outcome per test node id to $FACTORY_REPORT (JSON).

Used by both the factory's local gate and the Harbor verifier, so "which test
passed" is decided by the same code everywhere. Outcome per node id:
passed only if setup, call and teardown all succeeded and the test was not
skipped or xfailed. Anything else is "failed" or "skipped".
"""

import json
import os

_RESULTS = {}


def pytest_runtest_logreport(report):
    prev = _RESULTS.get(report.nodeid)
    if report.failed:
        _RESULTS[report.nodeid] = "failed"
    elif report.skipped:
        if prev != "failed":
            _RESULTS[report.nodeid] = "skipped"
    elif report.when == "call" and report.passed and prev is None:
        _RESULTS[report.nodeid] = "passed"


def pytest_collectreport(report):
    if report.failed:
        _RESULTS["__collect__::" + report.nodeid] = "failed"


def pytest_sessionfinish(session, exitstatus):
    path = os.environ.get("FACTORY_REPORT")
    if path:
        with open(path, "w") as fh:
            json.dump(_RESULTS, fh, indent=0, sort_keys=True)
