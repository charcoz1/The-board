#!/bin/sh
# Full test run. Exits non-zero if ANY test fails, so a release can never continue past it.
# The risk-manager tests only collect on Python 3.10+, so on older interpreters they run
# through a temporary copy with postponed annotations.
cd "$(git rev-parse --show-toplevel)" || exit 2
PY=.venv/bin/python
[ -x "$PY" ] || PY=python3
OUT=$(mktemp)
trap 'rm -f "$OUT" tests/_rm_shim_test.py' EXIT
FAIL=0

run() {  # run <label> <pytest args...>
  label=$1; shift
  echo "== $label"
  if $PY -m pytest -q -p no:cacheprovider "$@" > "$OUT" 2>&1; then
    tail -1 "$OUT"
  else
    FAIL=1
    grep -E "^(FAILED|ERROR)|passed|failed|error" "$OUT" | tail -12
  fi
}

run "main suite" --ignore=tests/test_risk_manager.py
if $PY -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  run "risk tests" tests/test_risk_manager.py
else
  { echo "from __future__ import annotations"; cat tests/test_risk_manager.py; } > tests/_rm_shim_test.py
  run "risk tests" tests/_rm_shim_test.py
fi
echo "== cache-buster numbers in use: $(grep -oh 'static/[a-z]*\.\(js\|css\)?v=[0-9]*' dashboard/static/index.html | sed 's/.*v=//' | sort -u | tr '\n' ' ')"
if [ $FAIL -ne 0 ]; then
  echo "TESTS FAILED: do not ship. (tests/test_office_upgrade.py fetches live data and can fail when the network is slow; re-run it alone before blaming the change.)"
  exit 1
fi
echo "ALL TESTS PASSED"
