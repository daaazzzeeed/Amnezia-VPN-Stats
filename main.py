import argparse
import json
import logging
import shutil
import signal
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from collector import collect
from destinations import resolve_destinations
from reports import ranking_options, time_range, traffic_report
from storage import initialize

STATIC = Path(__file__).resolve().with_name("dashboard")
ASSETS = {
    "/": ("index.html", "text/html"),
    "/dashboard.css": ("dashboard.css", "text/css"),
    "/dashboard.js": ("dashboard.js", "text/javascript"),
    "/chart.js": ("chart.js", "text/javascript"),
    "/diagnostics.js": ("diagnostics.js", "text/javascript"),
    "/language.js": ("language.js", "text/javascript"),
    "/range.js": ("range.js", "text/javascript"),
}


def handler_for(args, state, observed_names):
    class DashboardHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == "/api/traffic":
                self.send_traffic(url.query)
            elif url.path in ASSETS:
                filename, content_type = ASSETS[url.path]
                self.send_body((STATIC / filename).read_bytes(), content_type)
            else:
                self.send_error(404)

        def send_traffic(self, query):
            params = {key: values[0] for key, values in parse_qs(query, keep_blank_values=True).items()}
            try:
                start, end, step = time_range(params, int(time.time()))
            except ValueError:
                self.send_error(400, "Invalid time range")
                return
            try:
                options = ranking_options(params)
            except ValueError:
                self.send_error(400, "Invalid destination ranking")
                return
            chart_focus = params.get("destination", "").strip()
            if len(chart_focus) > 253:
                self.send_error(400, "Invalid chart destination")
                return
            try:
                report = traffic_report(
                    args.db, start, end, step, params.get("client", ""), options, chart_focus
                )
            except sqlite3.Error as error:
                logging.warning("History unavailable: %s", error)
                self.send_error(503, "History unavailable")
                return
            report.update(state, hosts_enabled=args.hosts)
            report["capture"] = observed_names.snapshot() if observed_names else {"state": "disabled"}
            report["sample_interval"] = args.interval
            self.send_body(json.dumps(report).encode(), "application/json")

        def send_body(self, body, content_type):
            self.send_response(200)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            try:
                self.wfile.write(body)
            except ConnectionError:
                return

        def log_message(self, format, *values):
            logging.debug(format, *values)

    return DashboardHandler


def read_settings(path):
    expected_types = {
        "port": (int,),
        "db": (str,),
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
    return args


def read_labels(path):
    if path is None:
        return {}
    labels = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(labels, dict) or not all(isinstance(name, str) for name in labels.values()):
        raise ValueError("Client labels must be a JSON object with string values.")
    return labels


def stop_service(_signal, _frame):
    raise KeyboardInterrupt


def main():
    args = parse_args()
    try:
        labels = read_labels(args.labels)
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
    observed_names = None
    if args.capture_metadata:
        if not shutil.which(args.tcpdump_bin):
            raise SystemExit("Traffic metadata capture requires tcpdump on the host.")
        try:
            from capture import ObservedNames, capture_metadata
        except ImportError as error:
            raise SystemExit(f"Traffic metadata capture requires dpkt and cryptography: {error}") from error
        observed_names = ObservedNames()
    if args.check_config:
        print(args.port)
        return

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    initialize(args.db)
    state = {
        "status": {"ok": False, "updated": 0, "message": ""},
        "host_error": "",
        "flow_status": {"updated": 0, "active": 0},
    }
    stop = threading.Event()
    signal.signal(signal.SIGTERM, stop_service)

    with ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(args, state, observed_names)) as server:
        worker = threading.Thread(target=collect, args=(args, labels, state, stop, observed_names), daemon=True)
        worker.start()
        capture = None
        if observed_names:
            capture = threading.Thread(target=capture_metadata, args=(args, observed_names, stop), daemon=True)
            capture.start()
        if args.hosts and args.resolve_hostnames:
            resolver = threading.Thread(target=resolve_destinations, args=(args.db, stop), daemon=True)
            resolver.start()
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
            worker.join(timeout=6)
            if capture is not None:
                capture.join(timeout=3)


if __name__ == "__main__":
    main()
