#!/usr/bin/env bash
# Every check of the .deb, all at the same time, each on its own clean system:
#
#   check.sh NEW.deb OLDER.deb
#
# - installed, run, opened and removed on the oldest and on the newest supported system. The bundle
#   carries its own Python and Qt; what can break is the system's libraries, and that shows at the
#   ends: the oldest glibc (Ubuntu 22.04, where the package is built) and the renamed libraries
#   (Debian 13);
# - upgraded by apt from OLDER to NEW, through two repositories signed with a throwaway key;
# - in GitHub Actions, on the runner itself (containers have no systemd): run by a user timer, as a
#   scheduled campaign will be, and with ping open to the app.
set -euo pipefail

new=$(realpath "$1")
older=$(realpath "$2")
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
work=$(mktemp -d)
chmod 755 "$work"   # apt reads the test repositories as a user of its own
trap 'rm -rf "$work"' EXIT

container() {   # container IMAGE ARGUMENTS OF test_in_container.sh...
    local image=$1
    shift
    docker run --rm -v "$here:/p:ro" -v "$(dirname "$new"):/deb:ro" -v "$work:/work:ro" \
        "$image" /p/test_in_container.sh "$@"
}

upgrade() {
    export GNUPGHOME="$work/gnupg"
    mkdir -m 700 "$GNUPGHOME"
    gpg --batch --quiet --passphrase '' --quick-gen-key "ISP Bench (teste)" ed25519 sign 1d
    python3 "$here/apt_repo.py" --test-key "$(dirname "$older")" "$work/repo-old"
    python3 "$here/apt_repo.py" --test-key "$(dirname "$new")" "$work/repo-new"
    container ubuntu:24.04 upgrade /work/repo-old /work/repo-new
}

runner() {
    sudo apt-get install -y -qq "$new" >/dev/null
    # The package's own source points at the published repository, not part of this test.
    sudo rm -f /etc/apt/sources.list.d/ispbench.sources
    echo "ping: $(cat /proc/sys/net/ipv4/ping_group_range)"
    ispbench doctor --output "$work/doctor.json" >/dev/null || true
    python3 -c 'import json, sys
checks = {c["id"]: c for c in json.load(open(sys.argv[1]))["checks"]}
print(checks["icmp"]); sys.exit(checks["icmp"]["level"] != "ok")' "$work/doctor.json"
    sudo loginctl enable-linger "$USER"
    XDG_RUNTIME_DIR="/run/user/$(id -u)"
    export XDG_RUNTIME_DIR
    for _ in $(seq 30); do systemctl --user is-system-running --quiet 2>/dev/null && break; sleep 1; done
    "$here/test_scheduler.sh" /usr/bin/ispbench deb
}

declare -A jobs
start() {
    local name=$1
    shift
    ("$@") >"$work/$name.log" 2>&1 &
    jobs[$name]=$!
}

start ubuntu-22.04 container ubuntu:22.04 deb "/deb/$(basename "$new")"
start debian-13 container debian:13 deb "/deb/$(basename "$new")"
start upgrade upgrade
[[ -z ${GITHUB_ACTIONS:-} ]] || start runner runner

failed=0
for name in "${!jobs[@]}"; do
    result=ok
    wait "${jobs[$name]}" || { result=FAILED; failed=1; }
    printf '\n\033[1m==> %s: %s\033[0m\n' "$name" "$result"
    cat "$work/$name.log"
done
exit "$failed"
