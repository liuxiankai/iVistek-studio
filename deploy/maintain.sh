#!/usr/bin/env bash
set -euo pipefail
project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
maintenance_side=server
for argument in "$@"; do
  if [[ "$argument" == '--station' ]]; then maintenance_side=station; fi
done
if [[ ! -x "$project_root/$maintenance_side/.venv/bin/python" ]]; then maintenance_side=station; fi
[[ -x "$project_root/$maintenance_side/.venv/bin/python" ]] || { echo 'Install the selected side dependencies first.' >&2; exit 1; }
command -v uv >/dev/null || { echo 'Please install uv and the selected side dependencies first.' >&2; exit 1; }
export PYTHONUTF8=1
exec uv run --project "$project_root/$maintenance_side" --no-sync python "$project_root/shared/tools/maintain.py" "$@"
