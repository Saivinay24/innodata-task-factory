#!/bin/bash
# Harbor verifier for a generated click feature task.
# 1. Anti-tamper (files): restore every test and test-config file from the base commit and
#    delete untracked pytest config / conftest files the agent may have planted.
# 2. Run the full regression suite (pass_to_pass.json): any failure means reward 0.
# 3. Copy the hidden feature tests in and run them (fail_to_pass.json):
#    reward = share of feature tests that pass.
# verify.py runs pytest as `python -S` with plugin autoload off (anti-tamper, interpreter level).
cd /app || exit 1
mkdir -p /logs/verifier
echo 0 > /logs/verifier/reward.txt
BASE=cf19179e8e2fd54c601378cec9e0d21bb12b6fb1
git checkout -q "$BASE" -- tests pyproject.toml
git clean -fdq -- tests
for f in $(git ls-files --others --exclude-standard | grep -E '(^|/)(conftest\.py|pytest\.ini|tox\.ini|setup\.cfg|sitecustomize\.py|usercustomize\.py)$'); do
  rm -f "$f"
done
python -S /tests/verify.py
