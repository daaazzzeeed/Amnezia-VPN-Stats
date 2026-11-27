#!/usr/bin/env bash
set -euo pipefail

service=amnezia-vpn-stats.service
app_dir=/opt/amnezia-vpn-stats
config_dir=/etc/amnezia-vpn-stats
settings="$config_dir/settings.json"
unit="/etc/systemd/system/$service"
source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)

usage() {
    printf 'Usage: sudo ./deploy.sh [settings.json]\n'
}

if [[ ${1:-} == --help ]]; then
    usage
    exit 0
fi
if [[ $# -gt 1 ]]; then
    usage >&2
    exit 2
fi
if [[ $EUID -ne 0 || ! -d /run/systemd/system || ! -x /usr/bin/python3 ]]; then
    printf 'Run this script as root on a Linux VPS with systemd and Python 3.\n' >&2
    exit 1
fi
if ! command -v flock >/dev/null; then
    printf 'Install flock from util-linux before deploying.\n' >&2
    exit 1
fi

install -d -m 0755 "$app_dir" "$app_dir/releases"
install -d -m 0750 "$config_dir"
exec 9>"$app_dir/.deploy.lock"
if ! flock -n 9; then
    printf 'Another deployment is running.\n' >&2
    exit 1
fi
stage=$(mktemp -d "$app_dir/.deploy.XXXXXX")
release=
previous_release=$(readlink "$app_dir/current" || true)
was_running=0
if systemctl is-active --quiet "$service"; then
    was_running=1
fi
changed=0

activate_release() {
    ln -s "$1" "$stage/current"
    mv -Tf "$stage/current" "$app_dir/current"
}

cleanup() {
    local result=$?
    if [[ $result -ne 0 && $changed -eq 1 ]]; then
        printf 'Deployment failed. Restoring the previous configuration.\n' >&2
        systemctl stop "$service" || true
        if [[ -n $previous_release ]]; then
            activate_release "$previous_release" || true
        else
            rm -f -- "$app_dir/current"
        fi
        if [[ -f $stage/previous-settings.json ]]; then
            install -m 0600 "$stage/previous-settings.json" "$settings"
        else
            rm -f -- "$settings"
        fi
        if [[ -f $stage/previous.service ]]; then
            install -m 0644 "$stage/previous.service" "$unit"
        else
            rm -f -- "$unit"
        fi
        systemctl daemon-reload || true
        if [[ $was_running -eq 1 ]]; then
            systemctl restart "$service" || true
        fi
    fi
    if [[ $result -ne 0 && -n $release ]]; then
        rm -rf -- "$release"
    fi
    rm -rf -- "$stage"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if [[ -f $settings ]]; then
    cp -- "$settings" "$stage/previous-settings.json"
fi
if [[ -f $unit ]]; then
    cp -- "$unit" "$stage/previous.service"
fi

if [[ $# -eq 1 ]]; then
    install -m 0600 -- "$1" "$stage/settings.json"
elif [[ -f $settings ]]; then
    install -m 0600 "$settings" "$stage/settings.json"
else
    printf '{}\n' > "$stage/settings.json"
fi

release=$(mktemp -d "$app_dir/releases/release.XXXXXX")
install -d -m 0755 "$release/dashboard" "$release/vpn_stats/protocols" "$release/vpn_stats/data"
install -m 0644 "$source_dir/main.py" "$release/"
install -m 0644 "$source_dir"/dashboard/*.{html,css,js} "$release/dashboard/"
install -m 0644 "$source_dir"/vpn_stats/*.py "$release/vpn_stats/"
install -m 0644 "$source_dir"/vpn_stats/protocols/*.py "$release/vpn_stats/protocols/"
install -m 0644 "$source_dir"/vpn_stats/data/*.json "$release/vpn_stats/data/"
port=$(/usr/bin/python3 -B "$release/main.py" --config "$stage/settings.json" --check-config)

changed=1
install -m 0600 "$stage/settings.json" "$settings"
install -m 0644 "$source_dir/deploy/$service" "$unit"
activate_release "$release"
systemctl daemon-reload
systemctl restart "$service"

if ! /usr/bin/python3 - "$port" <<'PY'
import json
import sys
import time
from urllib.request import ProxyHandler, build_opener

url = f"http://127.0.0.1:{sys.argv[1]}/api/traffic?period=15m"
opener = build_opener(ProxyHandler({}))
for _ in range(20):
    time.sleep(1)
    try:
        with opener.open(url, timeout=1) as response:
            report = json.load(response)
        if report["status"]["ok"]:
            sys.exit(0)
    except (OSError, ValueError, KeyError):
        continue
sys.exit("The dashboard did not report a successful AWG sample. Check the service journal.")
PY
then
    journalctl -u "$service" -n 15 --no-pager >&2 || true
    exit 1
fi

systemctl is-active --quiet "$service"
systemctl enable "$service"
printf 'Dashboard is listening on http://127.0.0.1:%s/\n' "$port"
