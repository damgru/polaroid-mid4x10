#!/bin/sh
# Host tests for the Mac-side QLC+ stall watcher; needs only python3.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
fail=0
for t in "$here"/tests/qlc-stall-watch/*_test.py; do
    if python3 -I -B "$t"; then
        echo "PASS $(basename "$t" .py)"
    else
        echo "FAIL $(basename "$t" .py)"
        fail=1
    fi
done
exit "$fail"
