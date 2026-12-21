#!/bin/sh
# Full test run. The risk-manager tests only collect on Python 3.10+, so on older
# interpreters they run through a temporary copy with postponed annotations.
set -e
cd "$(git rev-parse --show-toplevel)"
PY=.venv/bin/python
[ -x "$PY" ] || PY=python3
echo "== main suite"
$PY -m pytest -q --ignore=tests/test_risk_manager.py -p no:cacheprovider 2>&1 | tail -3
echo "== risk tests"
if $PY -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  $PY -m pytest -q tests/test_risk_manager.py -p no:cacheprovider 2>&1 | tail -1
else
  trap 'rm -f tests/_rm_shim_test.py' EXIT
  { echo "from __future__ import annotations"; cat tests/test_risk_manager.py; } > tests/_rm_shim_test.py
  $PY -m pytest -q tests/_rm_shim_test.py -p no:cacheprovider 2>&1 | tail -1
fi
echo "== cache-buster numbers in use: $(grep -oh 'static/[a-z]*\.\(js\|css\)?v=[0-9]*' dashboard/static/index.html | sed 's/.*v=//' | sort -u | tr '\n' ' ')"
