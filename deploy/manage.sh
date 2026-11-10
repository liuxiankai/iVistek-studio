#!/usr/bin/env bash
set -euo pipefail
project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
deployment_side=server
if [[ ! -x "$project_root/server/.venv/bin/python" ]]; then deployment_side=station; fi
[[ -x "$project_root/$deployment_side/.venv/bin/python" ]] || { echo 'Install the selected side dependencies first.' >&2; exit 1; }
export PYTHONUTF8=1
exec uv run --project "$project_root/$deployment_side" --no-sync python "$project_root/shared/tools/deploy.py" "$@"
