#!/usr/bin/env bash
# Every check of the CI, on your machine, all at the same time:  scripts/check.sh
# The output of each one appears when it ends; the exit code is 0 only if all passed.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

uv sync --quiet --all-extras
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export QT_QPA_PLATFORM=offscreen

declare -A jobs
start() {
    local name=$1
    shift
    ("$@") >"$work/$name" 2>&1 &
    jobs[$name]=$!
}

style() { uv run ruff format --check . && uv run ruff check .; }

start ruff style
start typos uv run typos
start mypy-linux uv run mypy
start mypy-windows uv run mypy --platform win32 --cache-dir .mypy_cache/win32
start pytest uv run pytest -q -n 6

failed=0
for name in ruff typos mypy-linux mypy-windows pytest; do
    result=ok
    wait "${jobs[$name]}" || { result=FAILED; failed=1; }
    printf '\n\033[1m==> %s: %s\033[0m\n' "$name" "$result"
    cat "$work/$name"
done
exit "$failed"
