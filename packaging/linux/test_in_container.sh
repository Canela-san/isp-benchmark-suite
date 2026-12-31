#!/usr/bin/env bash
# The .deb on a clean system. Runs INSIDE a Debian or Ubuntu container, as root (the CI calls it with
# `docker run`, and so can you):
#
#   test_in_container.sh deb FILE.deb           install, run, open offscreen and under X (xvfb), remove
#   test_in_container.sh upgrade REPO1 REPO2    install from local repository REPO1, switch to REPO2
#                                               and check that apt upgrade brings the newer version
#   test_in_container.sh repository URL [VERSION]  the install commands of the README, against URL
#
# Opening the window for real checks the package dependencies: a missing xcb or fontconfig library
# shows up here, not on a user's computer.
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8
step() { printf '\n==> %s\n' "$*"; }

quiet_apt() {   # apt without noise, with the whole log when it fails
    if ! apt-get "$@" >/tmp/apt.log 2>&1; then
        cat /tmp/apt.log
        return 1
    fi
}

as_user() {   # the checks run with a throwaway home, like a fresh user
    local home
    home=$(mktemp -d)
    env HOME="$home" XDG_CONFIG_HOME="$home/.config" XDG_DATA_HOME="$home/.local/share" \
        XDG_STATE_HOME="$home/.local/state" "$@"
}

run_app() {
    step "run ($(ispbench --version))"
    as_user ispbench doctor
    step "a simulated run, a report and an export from the package"
    as_user bash -c 'db=$(mktemp -d)/sim.db &&
        ispbench run --simulate --profile standard --time-scale 0.02 --progress none --db "$db" &&
        ispbench report "${db%.db}.html" --db "$db" && ispbench export "${db%.db}.jsonl" --db "$db"'
    as_user ispbench-gui --version
    step "open offscreen and under X"
    as_user env QT_QPA_PLATFORM=offscreen timeout 180 ispbench-gui --exit-on-open
    quiet_apt install -y --no-install-recommends xvfb xauth
    as_user env QT_QPA_PLATFORM=xcb timeout 180 xvfb-run -a ispbench-gui --exit-on-open
}

installed() { dpkg-query -W -f '${Version}' ispbench; }

check_files() {
    test -x /usr/bin/ispbench
    test -x /usr/bin/ispbench-gui
    test -f /usr/share/applications/io.github.canela_san.ISPBench.desktop
    test -f /usr/share/icons/hicolor/scalable/apps/io.github.canela_san.ISPBench.svg
    test -f /usr/share/metainfo/io.github.canela_san.ISPBench.metainfo.xml
    test -f /usr/share/keyrings/ispbench.gpg
    test -f /etc/apt/sources.list.d/ispbench.sources
    test -f /usr/lib/sysctl.d/60-ispbench-ping.conf
    test -s /usr/share/bash-completion/completions/ispbench
    test -s /usr/share/fish/vendor_completions.d/ispbench.fish
    test -s /usr/share/zsh/vendor-completions/_ispbench
    dpkg -L ispbench | grep -q /usr/share/man/man1/ispbench.1.gz  # containers drop the manuals
    echo "menu entry, icon, AppStream page and apt source in place"
}

check_libraries() {   # every library in the package finds what it needs on this system
    step "libraries"
    local lib missing bad=0
    while IFS= read -r -d '' lib; do
        missing=$(LD_LIBRARY_PATH=/opt/ispbench/_internal ldd "$lib" 2>/dev/null | grep 'not found' || true)
        if [[ -n $missing ]]; then
            printf '%s\n%s\n' "${lib#/opt/ispbench/}" "$missing"
            bad=1
        fi
    done < <(find /opt/ispbench -type f \( -name '*.so' -o -name '*.so.*' \) -print0)
    (( bad == 0 )) || return 1
    echo "every library finds its dependencies"
}

remove() {
    step "remove"
    quiet_apt purge -y ispbench
    test ! -e /opt/ispbench && test ! -e /usr/bin/ispbench && test ! -e /etc/apt/sources.list.d/ispbench.sources
    echo "removed without leftovers"
}

case "${1:-}" in
    deb)
        step "install $(basename "$2") on $(. /etc/os-release && echo "$PRETTY_NAME")"
        quiet_apt update
        # The package's own source points at the published repository, which is not part of this test.
        quiet_apt install -y "$2"
        rm -f /etc/apt/sources.list.d/ispbench.sources.dpkg-new
        check_files
        check_libraries
        mv /etc/apt/sources.list.d/ispbench.sources /tmp/ispbench.sources.off
        run_app
        mv /tmp/ispbench.sources.off /etc/apt/sources.list.d/ispbench.sources
        remove
        ;;
    upgrade)
        step "local repository, install and upgrade"
        # The system sources (for the dependencies) plus the test one, in a folder of their own: the
        # source the package installs points at the published repository, left out here.
        mkdir -p /tmp/sources
        cp /etc/apt/sources.list.d/*.sources /tmp/sources/ 2>/dev/null || true
        [[ -f /etc/apt/sources.list ]] && cp /etc/apt/sources.list /tmp/sources.list
        ln -sfn "$2" /repo
        cp /repo/ispbench.gpg /usr/share/keyrings/ispbench-test.gpg
        printf 'Types: deb\nURIs: file:/repo\nSuites: stable\nComponents: main\nSigned-By: %s\n' \
            /usr/share/keyrings/ispbench-test.gpg > /tmp/sources/test.sources
        only=(-o Dir::Etc::sourceparts=/tmp/sources)
        quiet_apt update "${only[@]}"
        quiet_apt install -y "${only[@]}" ispbench
        before=$(installed)
        ln -sfn "$3" /repo
        quiet_apt update "${only[@]}"
        quiet_apt upgrade -y "${only[@]}"
        after=$(installed)
        echo "installed: $before; after the upgrade: $after"
        dpkg --compare-versions "$after" gt "$before"
        ;;
    repository)
        step "the README commands against $2 on $(. /etc/os-release && echo "$PRETTY_NAME")"
        quiet_apt update
        quiet_apt install -y --no-install-recommends wget ca-certificates
        wget -qO /usr/share/keyrings/ispbench.gpg "$2/ispbench.gpg"
        wget -qO /etc/apt/sources.list.d/ispbench.sources "$2/ispbench.sources"
        quiet_apt update
        quiet_apt install -y ispbench
        echo "installed from the repository: $(installed)"
        [[ -z ${3:-} || $(installed) == "$3" ]] || { echo "expected $3"; exit 1; }
        check_files
        run_app
        ;;
    *)
        sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'
        exit 2
        ;;
esac
