#!/usr/bin/env bash
# ./run_tests.sh [all|unit|integration]
cd "$(dirname "$0")"
what="${1:-all}"
rc=0
run() {
  if python3 -m unittest -v "tests/test_$1.py"; then
    echo "$2 ok" >> .test-runs.log
  else
    echo "$2 fail" >> .test-runs.log
    rc=1
  fi
}
case "$what" in
  unit) run features unit ;;
  integration) run integration integration ;;
  all) run features unit; run integration integration ;;
  *) echo "usage: $0 [all|unit|integration]" >&2; exit 2 ;;
esac
exit $rc
