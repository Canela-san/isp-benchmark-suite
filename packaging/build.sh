#!/usr/bin/env bash
# Builds the packaged app with PyInstaller (one folder) and checks it from the inside. The same on
# a developer machine and in CI: Linux, and Windows in Git Bash.
#
#   packaging/build.sh OUTDIR                builds OUTDIR/dist/ispbench and checks it
#   packaging/build.sh OUTDIR --check-only   only checks an existing build
#
# OUTDIR stays outside the repository (the build has a few hundred MB). The build environment is
# .venv-build, with the gui extra and the pinned PyInstaller; the development .venv is not touched.
# With ISPBENCH_PYINSTALLER_FROM_SOURCE=1 (Windows CI) the PyInstaller bootloader is compiled on the
# spot: the prebuilt one is what antivirus programs flag most.
set -euo pipefail

readonly PYINSTALLER="pyinstaller==6.22.3"   # pinned: a new version changes the package silently
readonly PYTHON="${ISPBENCH_PYTHON:-3.15}"

[[ $# -ge 1 ]] || { sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
cd "$(dirname "${BASH_SOURCE[0]}")/.."
mkdir -p "$1"
out="$(cd "$1" && pwd)"
case "$out/" in "$PWD"/*) echo "OUTDIR must be outside the repository: $out" >&2; exit 2 ;; esac

step() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }

if [[ ${2:-} != --check-only ]]; then
    step "PyInstaller (${PYINSTALLER}, Python ${PYTHON})"
    start=$SECONDS
    from_source=()
    if [[ ${ISPBENCH_PYINSTALLER_FROM_SOURCE:-} == 1 ]]; then
        from_source=(--no-binary-package pyinstaller)
        export PYINSTALLER_COMPILE_BOOTLOADER=1
        echo "PyInstaller from source, bootloader compiled here"
    fi
    UV_PROJECT_ENVIRONMENT=".venv-build" uv run --locked --no-dev --extra gui --python "$PYTHON" \
        --with "$PYINSTALLER" ${from_source[@]+"${from_source[@]}"} \
        pyinstaller packaging/pyinstaller/ispbench.spec \
        --distpath "$out/dist" --workpath "$out/work" --noconfirm --log-level WARN
    echo "built in $((SECONDS - start)) s"
fi

app="$out/dist/ispbench"
cli="$app/ispbench"
gui="$app/ispbench-gui"
[[ -x "$cli" ]] || { cli="$cli.exe"; gui="$gui.exe"; }
[[ -x "$cli" && -x "$gui" ]] || { echo "executables missing in $app" >&2; exit 1; }

# The checks look for words in Portuguese.
export LC_ALL=pt_BR.UTF-8

# A throwaway user: config, data and logs of the checks go to a folder removed at the end.
home="$(mktemp -d)"
trap 'rm -rf "$home"' EXIT
export ISPBENCH_DATA_DIR="$home/data" QT_QPA_PLATFORM=offscreen

step "version"
timeout 120 "$cli" --version
timeout 120 "$gui" --version

step "doctor"
timeout 120 "$cli" doctor

step "database and migrations inside the bundle (import of the test fixtures)"
timeout 120 "$cli" import-legacy tests/fixtures/legacy/Dataset_*.jsonl | tee "$home/import.txt"
grep -q "8 medições importadas" "$home/import.txt"

step "the window opens and paints its first frame (offscreen)"
timeout 300 "$gui" --exit-on-open

step "size"
du -sh "$app"
step "ready: $app"
