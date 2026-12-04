#!/usr/bin/env bash
# Run on an ephemeral Linux runner with the deployment ports free.
set -euo pipefail
artifact=$(cd "${1:?artifact directory required}" && pwd)
stage=$(mktemp -d)
export HOME="$stage/home"
settings="$HOME/.config/ivistek-deploy"
root="$stage/installation"
ctl=(supervisorctl -c "$settings/supervisord.conf")
cleanup() {
    "${ctl[@]}" shutdown >/dev/null 2>&1 || true
    rm -rf -- "$stage"
}
trap cleanup EXIT
mkdir -p "$settings" "$stage/package"
(cd "$artifact" && sha256sum -c SHA256SUMS)
cd "$stage/package"
tar -xzf "$artifact/server.tar.gz"
revision=$(cat REVISION)
cp deploy/server.toml deploy/supervisord.conf "$settings/"
printf '%s\n' "$root" > "$settings/install-root"
supervisord -c "$settings/supervisord.conf"
bash deploy/apply-server.sh "$revision"
probe() {
    curl --retry 12 --retry-all-errors --retry-delay 1 --max-time 5 -fsS \
        http://127.0.0.1:8100/api/account/session | jq -e '.team == true and .user == null'
    test "$(curl -sS -o /dev/null -w '%{http_code}' http://127.0.0.1:8100/api/projects)" = 401
}
probe
bash deploy/apply-server.sh "$revision"
test "$(jq -r '.active' "$root/installation.json")" = "$revision"
# A second version of the same fixture exercises on-disk transitions.
uv run --project server --no-sync python shared/tools/deploy.py upgrade \
    --root "$root" --release rehearsal --prebuilt-web
bash deploy/apply-server.sh "$revision"
probe
test "$(jq -r '.previous' "$root/installation.json")" = rehearsal
[[ "$(jq -r '.active' "$root/installation.json")" == "$revision".retry.* ]]
python3 "$root/control/dispatch.py" rollback
test "$(jq -r '.active' "$root/installation.json")" = rehearsal
"${ctl[@]}" start ivistek-server
probe
