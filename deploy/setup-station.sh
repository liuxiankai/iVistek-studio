#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../station"
uv sync --frozen
export PYTHONUTF8=1
exec uv run --no-sync python -m ivistek_station.setup.web --config ../deploy/station.toml "$@"
