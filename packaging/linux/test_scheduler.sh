#!/usr/bin/env bash
# A campaign of the installed package in the real systemd user manager: created, listed among the
# timers, fired, and removed. Then the outage watch: turned on, seen running, and turned off.
#
#   test_scheduler.sh [MEDIUM]      (after installing the .deb; MEDIUM is one this computer is NOT
#                                    on: wifi by default, ethernet on a notebook)
#
# Needs a systemd user manager (a desktop session, or `loginctl enable-linger` on a server). The
# data goes to a throwaway folder. The scenario is on the Wi-Fi and a server is on the cable, so
# the run it fires ends at once, noting that it was skipped; everything else is the real thing.
set -euo pipefail

work=$(mktemp -d)
export ISPBENCH_DATA_DIR="$work/data"
trap 'ispbench campaign remove Teste >/dev/null 2>&1 || true
      ispbench watch off >/dev/null 2>&1 || true; rm -rf "$work"' EXIT

ispbench scenario add Casa --medium "${1:-wifi}" >/dev/null
# With a time still to come (23:59) it starts today, and a run now stands for the 00:00 one.
ispbench campaign add Teste --at 00:00,23:59 --days 30
timer=$(basename "$(ls "${XDG_CONFIG_HOME:-$HOME/.config}"/systemd/user/ispbench-campaign-*.timer)")
systemctl --user is-active "$timer"
systemctl --user list-timers --no-pager "$timer"

service=${timer%.timer}.service
systemctl --user start "$service"
[[ $(systemctl --user show --property=Result --value "$service") == success ]]

ispbench campaign list --json >"$work/list.json"
python3 - "$work/list.json" <<'PY'
import json
import sys

campaign = json.load(open(sys.argv[1]))[0]
print({key: campaign[key] for key in ("stage", "done", "skipped", "missed")})
sys.exit(campaign["skipped"] != 1)
PY

ispbench campaign remove Teste
if systemctl --user is-active --quiet "$timer"; then
    echo "the timer stayed after the campaign was removed" >&2
    exit 1
fi
[[ ! -e ${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$timer ]]
echo "the systemd user manager ran the campaign and forgot it"

ispbench watch on Casa
for _ in $(seq 20); do
    [[ -e $ISPBENCH_DATA_DIR/watch.json ]] && break
    sleep 1
done
systemctl --user is-active ispbench-watch.service
ispbench watch
[[ -e $ISPBENCH_DATA_DIR/watch.json ]]
ispbench watch off
if systemctl --user is-active --quiet ispbench-watch.service; then
    echo "the watch stayed on after it was turned off" >&2
    exit 1
fi
[[ ! -e ${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/ispbench-watch.service ]]
echo "the watch ran and stopped"
