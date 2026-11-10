#!/usr/bin/env bash
set -euo pipefail
project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
start_server=1
start_station=1
stop_requested=0
for argument in "$@"; do
  case "$argument" in
    --server) start_station=0 ;;
    --station) start_server=0 ;;
    --stop) stop_requested=1 ;;
  esac
done
runtime_side=server
web_args=(--web)
if [[ "$start_server" == 0 ]]; then
  runtime_side=station
  web_args=()
fi
cd -- "$project_root/$runtime_side"
command -v uv >/dev/null || { echo 'Please install uv first.' >&2; exit 1; }
if [[ "$stop_requested" == 0 ]]; then
  echo 'Preparing locked dependencies...'
  if [[ "$start_server" == 1 ]]; then
    command -v node >/dev/null || { echo 'Please install Node.js 22.17+ first.' >&2; exit 1; }
    command -v pnpm >/dev/null || { echo 'Please install pnpm 10 first.' >&2; exit 1; }
    if [[ "${IVISTEK_TRAINING:-0}" == '1' ]]; then
      uv sync --frozen --inexact --extra training
    else
      uv sync --frozen --inexact
    fi
    if [[ "${IVISTEK_INFERENCE:-0}" == '1' ]]; then
      uv sync --frozen --inexact --extra inference
    fi
    (cd web && pnpm install --frozen-lockfile)
  fi
  if [[ "$start_station" == 1 ]]; then
    uv sync --frozen --project "$project_root/station"
  fi
fi
export PYTHONUTF8=1
exec uv run --frozen --no-sync python ../shared/tools/dev.py "${web_args[@]}" "$@"
