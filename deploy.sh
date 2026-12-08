#!/usr/bin/env bash
set -euo pipefail

app_dir=/opt/amnezia-vpn-stats
settings=/etc/amnezia-vpn-stats/settings.json
service=amnezia-vpn-stats.service
proxy=amnezia-vpn-stats-web.service
proxy_dir=/etc/amnezia-vpn-stats-web
proxy_env="$proxy_dir/.env"
proxy_binary=/opt/amnezia-vpn-stats-web/bin/caddy
units=/etc/systemd/system
source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)

if [[ ${1:-} == --help ]]; then
    printf 'Usage: sudo ./deploy.sh [settings.json]\n'
    exit 0
fi
if [[ $# -gt 1 || $EUID -ne 0 || ! -d /run/systemd/system ]]; then
    printf 'Run sudo ./deploy.sh [settings.json] on a VPS with systemd.\n' >&2
    exit 1
fi
command -v flock >/dev/null || { printf 'Install flock from util-linux.\n' >&2; exit 1; }

install -d -m 0755 "$app_dir/releases"
install -d -m 0750 "$(dirname "$settings")"
exec 9>"$app_dir/.deploy.lock"
flock -n 9 || { printf 'Another deployment is running.\n' >&2; exit 1; }

env_source=
if [[ -f $proxy_env ]]; then
    env_source=$proxy_env
elif [[ -f $proxy_dir/settings ]]; then
    env_source="$proxy_dir/settings"
fi

services=("$service")
files=("$settings" "$units/$service")
if [[ -n $env_source ]]; then
    services+=("$proxy")
    files+=("$proxy_dir/Caddyfile" "$proxy_env" "$units/$proxy" /usr/local/sbin/amnezia-dashboard-password)
    "$proxy_binary" validate --config "$source_dir/deploy/Caddyfile" --adapter caddyfile --envfile "$env_source"
fi

stage=$(mktemp -d "$app_dir/.deploy.XXXXXX")
release=
previous=$(readlink "$app_dir/current" || true)
changed=0
running=()
for unit in "${services[@]}"; do
    if systemctl is-active --quiet "$unit"; then
        running+=("$unit")
    fi
done

activate() {
    ln -s "$1" "$stage/current"
    mv -Tf "$stage/current" "$app_dir/current"
}

cleanup() {
    local status=$?
    if [[ $status != 0 && $changed == 1 ]]; then
        printf 'Deployment failed. Restoring the previous installation.\n' >&2
        systemctl stop "${services[@]}" || true
        for file in "${files[@]}"; do
            if [[ -f $stage$file ]]; then
                cp -p -- "$stage$file" "$file"
            else
                rm -f -- "$file"
            fi
        done
        if [[ -n $previous ]]; then
            activate "$previous"
        else
            rm -f -- "$app_dir/current"
        fi
        systemctl daemon-reload
        if [[ ${#running[@]} != 0 ]]; then
            systemctl start "${running[@]}"
        fi
    fi
    if [[ $status != 0 && -n $release ]]; then
        rm -rf -- "$release"
    fi
    rm -rf -- "$stage"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

for file in "${files[@]}"; do
    if [[ -f $file ]]; then
        cp -p --parents -- "$file" "$stage"
    fi
done

config=${1:-$settings}
if [[ $# == 0 && ! -f $config ]]; then
    printf '{}\n' > "$stage/settings.json"
else
    install -m 0600 -- "$config" "$stage/settings.json"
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
install -m 0644 "$source_dir/deploy/$service" "$units/$service"
activate "$release"
systemctl daemon-reload
systemctl restart "$service"

/usr/bin/python3 - "$port" "$env_source" <<'PY'
import json
import sys
import time
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

url = f"http://127.0.0.1:{sys.argv[1]}"
opener = build_opener(ProxyHandler({}))
for _ in range(20):
    try:
        with opener.open(url + "/healthz", timeout=1) as response:
            if json.load(response)["ok"]:
                break
    except (OSError, ValueError, KeyError):
        pass
    time.sleep(1)
else:
    sys.exit("No successful AWG sample. Check journalctl -u amnezia-vpn-stats.")

if sys.argv[2]:
    request = Request(url + "/api/traffic", headers={"X-Forwarded-Proto": "https"})
    try:
        opener.open(request, timeout=1).close()
    except HTTPError as error:
        if error.code == 401 and error.headers.get("X-Amnezia-Stats-Auth") == "1":
            sys.exit(0)
    sys.exit("Enable dashboard authentication before deploying public HTTPS.")
PY

if [[ -n $env_source ]]; then
    if [[ $env_source != "$proxy_env" ]]; then
        install -m 0600 "$env_source" "$proxy_env"
    fi
    install -m 0644 "$source_dir/deploy/Caddyfile" "$proxy_dir/Caddyfile"
    install -m 0644 "$source_dir/deploy/$proxy" "$units/$proxy"
    install -m 0755 "$source_dir/deploy/amnezia-dashboard-password" /usr/local/sbin/
    systemctl daemon-reload
    systemctl restart "$proxy"
fi

systemctl enable "${services[@]}"
if [[ -n $env_source && $env_source != "$proxy_env" ]]; then
    rm -f -- "$env_source"
fi
printf 'Dashboard is listening on http://127.0.0.1:%s/\n' "$port"
