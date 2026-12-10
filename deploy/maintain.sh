#!/usr/bin/env bash
set -euo pipefail
project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
[[ -x "$project_root/server/.venv/bin/python" ]] || { echo 'Install the selected side dependencies first.' >&2; exit 1; }
command -v uv >/dev/null || { echo 'Please install uv and the selected side dependencies first.' >&2; exit 1; }
export PYTHONUTF8=1
exec uv run --project "$project_root/server" --no-sync python "$project_root/shared/tools/maintain.py" "$@"
