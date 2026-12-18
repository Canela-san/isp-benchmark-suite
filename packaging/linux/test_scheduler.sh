#!/usr/bin/env bash
# The packaged command run by the systemd user manager, as a scheduled campaign will be: a transient
# timer fires `ispbench doctor --output FILE`, and the report must show up.
#
#   test_scheduler.sh EXECUTABLE [EXPECTED_INSTALL_KIND]
#
# Needs a systemd user manager (a desktop session, or `loginctl enable-linger` on a server). Data
# goes to a throwaway folder, never to the user's own.
set -euo pipefail

executable=$1
expected=${2:-}
work=$(mktemp -d)
unit="ispbench-scheduler-test-$$"
trap 'systemctl --user stop "$unit.timer" "$unit.service" 2>/dev/null || true; rm -rf "$work"' EXIT

systemd-run --user --quiet --collect --unit "$unit" --on-active=1s \
    --setenv=ISPBENCH_DATA_DIR="$work/data" \
    "$executable" doctor --output "$work/report.json"

for _ in $(seq 120); do
    [[ -s $work/report.json ]] && break
    sleep 1
done
if [[ ! -s $work/report.json ]]; then
    echo "the timer did not run the command in 120 s" >&2
    journalctl --user -u "$unit.service" --no-pager -n 30 >&2 || true
    exit 1
fi

install=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["install"])' "$work/report.json")
echo "the systemd user timer ran $executable (install: $install)"
if [[ -n $expected && $install != "$expected" ]]; then
    echo "expected install kind $expected" >&2
    exit 1
fi
