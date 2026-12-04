#!/usr/bin/env bash
# Run after pnpm build in the same clean checkout as the Quality run.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out=$(mkdir -p -- "${1:?output directory required}" && cd "$1" && pwd)
test -s server/web/dist/index.html
test -d server/web/dist/assets
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
git archive HEAD server/.python-version server/pyproject.toml server/uv.lock \
    server/platform server/inference server/trainer server/plugins shared \
    deploy/server.toml deploy/supervisord.conf deploy/apply-server.sh | tar -xf - -C "$stage"
mkdir -p "$stage/server/web"
cp -R server/web/dist "$stage/server/web/"
git rev-parse HEAD > "$stage/REVISION"
tar -czf "$out/server.tar.gz" -C "$stage" REVISION deploy shared server
(cd "$out" && sha256sum server.tar.gz > SHA256SUMS)
