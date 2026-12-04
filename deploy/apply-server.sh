#!/usr/bin/env bash
# Executed by the deployment account from a verified, extracted release.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
revision=$(cat REVISION)
[[ "$revision" =~ ^[0-9a-f]{40}$ && "$revision" == "${1:?expected commit SHA}" ]]
settings="$HOME/.config/ivistek-deploy"
root=$(cat "$settings/install-root")
[[ "$root" == /* && "$root" != / ]]
export PATH="$HOME/.local/bin:$PATH"
exec 9>"$settings/deploy.lock"
flock -n 9 || { echo '已有发布在运行' >&2; exit 1; }
# A dedicated supervisor socket/program is provisioned once by the operator.
ctl=(supervisorctl -c "$settings/supervisord.conf")
"${ctl[@]}" pid | grep -Eq '^[1-9][0-9]*$'
program_state() {
    local line
    line=$("${ctl[@]}" status ivistek-server) || true
    awk '$1=="ivistek-server" {print $2}' <<< "$line"
}
start_program() {
    local state
    for ((i=0; i<45; i++)); do
        state=$(program_state)
        case "$state" in
            RUNNING) return 0 ;;
            STOPPED|EXITED) "${ctl[@]}" start ivistek-server; return ;;
            STOPPING|STARTING) sleep 1 ;;
            *) echo "Supervisor 状态异常：$state" >&2; return 1 ;;
        esac
    done
    return 1
}
before=$(program_state)
case "$before" in
    RUNNING|STOPPED|EXITED) ;;
    *) echo '请检查 Supervisor 的 ivistek-server 程序状态。' >&2; exit 1 ;;
esac
test ! -e "$root/control/maintenance" || { echo '请先恢复上次维护。' >&2; exit 1; }
if [[ -f "$root/installation.json" ]]; then
    active=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["active"])' "$root/installation.json")
else
    active=''
fi
if [[ "$active" != "$revision" && "$active" != "$revision".retry.* ]]; then
    # Bootstrap management from this bundle's locked environment, independent of the running version.
    uv sync --project server --frozen --no-dev --python 3.13
    manage=(uv run --project server --no-sync python shared/tools/deploy.py)
    if [[ -z "$active" ]]; then
        [[ ! -e "$root" ]] || { echo '首次安装需要新目录，请检查上次安装现场。' >&2; exit 1; }
        "${manage[@]}" install --side server --root "$root" --release "$revision" \
            --config "$settings/server.toml" --prebuilt-web
    else
        version=$revision
        if [[ -e "$root/releases/$revision" ]]; then version="$revision.retry.$(date +%s).$RANDOM"; fi
        uv run --project server --no-sync python -m ivistek_platform.deploy_check --root "$root"
        if ! "${manage[@]}" upgrade --root "$root" --release "$version" --prebuilt-web; then
            # Resume a previously running installation only if the manager left it out of maintenance.
            if [[ "$before" == RUNNING && ! -e "$root/control/maintenance" ]]; then
                start_program
            fi
            exit 1
        fi
    fi
fi
start_program
