#!/bin/bash
# Oracle: apply the reference implementation (source changes only) to the repo.
set -e
cd /app
git apply --whitespace=nowarn /solution/solution.patch
