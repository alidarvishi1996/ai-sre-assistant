#!/usr/bin/env bash
# Run from a checkout. All application tests in this script are offline.
set -euo pipefail
cd "$(dirname "$0")/.."
uv lock --check
uv sync --locked
uv pip check
uv run --locked ruff check services scripts tests
uv run --locked ruff format --check services scripts tests
uv run --locked mypy services scripts
uv run --locked pytest -q -m 'not live'
