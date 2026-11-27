import json
import logging
import sqlite3
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .destination_report import ranking_options
from .periods import time_range
from .reports import traffic_report

DASHBOARD = Path(__file__).resolve().parents[1] / "dashboard"
CONTENT_TYPES = {".css": "text/css", ".js": "text/javascript"}
ASSETS = {
    f"/{path.name}": (path, CONTENT_TYPES[path.suffix])
    for path in DASHBOARD.iterdir()
    if path.is_file() and path.suffix in CONTENT_TYPES
}
ASSETS["/"] = (DASHBOARD / "index.html", "text/html")


def handler_for(args, state, observed_names):
    class DashboardHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == "/api/traffic":
                self.send_traffic(url.query)
            elif url.path in ASSETS:
                file, content_type = ASSETS[url.path]
                self.send_body(file.read_bytes(), content_type)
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
