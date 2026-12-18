#!/usr/bin/env bash
# Every check of the CI, on your machine:  scripts/check.sh
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

step() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }

step "ruff"
uv run ruff format --check .
uv run ruff check .
step "typos"
uv run typos
step "mypy (Linux e Windows)"
uv run mypy
uv run mypy --platform win32
step "pytest"
QT_QPA_PLATFORM=offscreen uv run pytest --cov
