import argparse
import json
from pathlib import Path


def read_settings(path):
    expected_types = {
        "port": (int,),
        "db": (str,),
        "auth_db": (str, type(None)),
        "interface": (str,),
        "container": (str, type(None)),
        "awg_bin": (str,),
        "hosts": (bool,),
        "conntrack_bin": (str,),
        "conntrack_on_host": (bool,),
        "interval": (int,),
        "retention_days": (int,),
        "labels": (str, type(None)),
        "clients_table": (str, type(None)),
        "resolve_hostnames": (bool,),
        "capture_metadata": (bool,),
        "tcpdump_bin": (str,),
    }
    settings = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(settings, dict):
        raise ValueError("The settings file must contain a JSON object.")
    for key, value in settings.items():
        if key not in expected_types:
            raise ValueError(f"Unknown setting: {key}")
        if type(value) not in expected_types[key] or value == "":
            raise ValueError(f"Invalid value for setting: {key}")
    return settings


def parse_args():
    config_parser = argparse.ArgumentParser(add_help=False)
    config_parser.add_argument("--config", type=Path, help="JSON settings file")
    config, _ = config_parser.parse_known_args()

    parser = argparse.ArgumentParser(description="AmneziaWG monitoring service", parents=[config_parser])
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", type=Path, default=Path("traffic.sqlite3"))
    parser.add_argument("--auth-db", type=Path, help="SQLite database for the dashboard password and sessions")
    parser.add_argument("--set-password", action="store_true", help="set the dashboard password and end existing sessions")
    parser.add_argument("--interface", default="awg0")
    parser.add_argument("--container", help="Docker container running AmneziaWG")
    parser.add_argument("--awg-bin", default="awg")
    parser.add_argument("--hosts", action="store_true", help="collect destination IPs from conntrack snapshots")
    parser.add_argument("--conntrack-bin", default="conntrack")
    parser.add_argument("--conntrack-on-host", action="store_true",
                        help="use the host's conntrack in the AWG container's network namespace")
    parser.add_argument("--interval", type=int, default=15)
    parser.add_argument("--retention-days", type=int, default=30)
    parser.add_argument("--labels", type=Path, help="JSON file mapping VPN addresses or peer keys to names")
    parser.add_argument("--clients-table", help="path to the Amnezia clientsTable in the AWG installation")
    parser.add_argument("--resolve-hostnames", action="store_true", help="look up destination PTR records")
    parser.add_argument("--capture-metadata", action="store_true", help="observe DNS and TLS/QUIC hostnames on AWG")
    parser.add_argument("--tcpdump-bin", default="tcpdump")
    parser.add_argument("--check-config", action="store_true", help="validate settings and print the configured port")

    if config.config:
        try:
            parser.set_defaults(**read_settings(config.config))
        except (OSError, ValueError) as error:
            parser.error(str(error))

    args = parser.parse_args()
    if not 1 <= args.interval <= 60 or args.retention_days < 7:
        parser.error("Polling interval must be 1 to 60 seconds and retention at least 7 days.")
    if not 0 <= args.port <= 65535 or (args.check_config and args.port == 0):
        parser.error("Invalid dashboard port.")
    if args.conntrack_on_host and not (args.hosts and args.container):
        parser.error("--conntrack-on-host requires --hosts and --container.")
    if args.capture_metadata and not args.hosts:
        parser.error("--capture-metadata requires --hosts.")
    if args.set_password and not args.auth_db:
        parser.error("--set-password requires an auth_db setting or --auth-db.")
    if args.auth_db and args.auth_db.resolve() == args.db.resolve():
        parser.error("Use separate paths for auth_db and db.")
    return args


def read_labels(path):
    if path is None:
        return {}
    labels = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(labels, dict) or not all(isinstance(name, str) for name in labels.values()):
        raise ValueError("Client labels must be a JSON object with string values.")
    return labels
