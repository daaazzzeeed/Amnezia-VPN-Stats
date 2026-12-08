import argparse
import json
from pathlib import Path


SETTINGS = {
    "port": (int, 8765, "Dashboard port"),
    "db": (Path, Path("traffic.sqlite3"), "Traffic history database"),
    "auth_db": (Path, None, "Dashboard password and session database"),
    "interface": (str, "awg0", "AmneziaWG interface"),
    "container": (str, None, "Docker container running AmneziaWG"),
    "awg_bin": (str, "awg", "AmneziaWG command"),
    "hosts": (bool, False, "Collect destination IPs from conntrack snapshots"),
    "conntrack_bin": (str, "conntrack", "Conntrack command"),
    "conntrack_on_host": (bool, False, "Run the host's conntrack in the container's network namespace"),
    "interval": (int, 15, "Sampling interval in seconds"),
    "retention_days": (int, 30, "Days of traffic history to keep"),
    "labels": (Path, None, "JSON file mapping VPN addresses or peer keys to names"),
    "clients_table": (str, None, "Path to Amnezia's client names table"),
    "resolve_hostnames": (bool, False, "Look up destination PTR records"),
    "capture_metadata": (bool, False, "Observe DNS and TLS/QUIC hostnames on AWG"),
    "tcpdump_bin": (str, "tcpdump", "Packet capture command"),
}


def read_settings(path):
    settings = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(settings, dict):
        raise ValueError("The settings file must contain a JSON object.")
    for key, value in settings.items():
        if key not in SETTINGS:
            raise ValueError(f"Unknown setting: {key}")
        value_type, default, _ = SETTINGS[key]
        if value is None and default is None:
            continue
        json_type = str if value_type is Path else value_type
        if type(value) is not json_type or value == "":
            raise ValueError(f"Invalid value for setting: {key}")
    return settings


def parse_args():
    config_parser = argparse.ArgumentParser(add_help=False)
    config_parser.add_argument("--config", type=Path, help="JSON settings file")
    config, _ = config_parser.parse_known_args()

    parser = argparse.ArgumentParser(description="AmneziaWG monitoring service", parents=[config_parser])
    for key, (value_type, default, description) in SETTINGS.items():
        flag = "--" + key.replace("_", "-")
        argument = {"action": "store_true"} if value_type is bool else {"type": value_type}
        parser.add_argument(flag, default=default, help=description, **argument)
    parser.add_argument("--set-password", action="store_true", help="set the password and end existing sessions")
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
