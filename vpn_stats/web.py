import json
import logging
import sqlite3
import time
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .auth import LoginAttempts, SESSION_SECONDS, valid_new_password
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
MAX_FORM_BYTES = 16384


def handler_for(args, state, observed_names, auth=None):
    attempts = LoginAttempts()

    class DashboardHandler(BaseHTTPRequestHandler):
        @property
        def public_request(self):
            return getattr(self, "headers", {}).get("X-Amnezia-Stats-Public") == "1"

        @property
        def cookie_name(self):
            return "__Host-amnezia_session" if self.public_request else "amnezia_session"

        def session(self):
            try:
                cookies = SimpleCookie(self.headers.get("Cookie", ""))
            except CookieError:
                return ""
            cookie = cookies.get(self.cookie_name)
            token = cookie.value if cookie else ""
            return token if len(token) == 43 and token.isascii() else ""

        def session_cookie(self, token):
            cookie = SimpleCookie()
            cookie[self.cookie_name] = token
            values = cookie[self.cookie_name]
            values["path"] = "/"
            values["httponly"] = True
            values["secure"] = self.public_request
            values["samesite"] = "Strict"
            values["max-age"] = SESSION_SECONDS if token else 0
            return ("Set-Cookie", values.OutputString())

        def redirect(self, location):
            self.send_body(b"", "text/plain", 303, (("Location", location),))

        def do_GET(self):
            try:
                url = urlsplit(self.path)
            except ValueError:
                self.send_error(400)
                return
            try:
                self.route_get(url.path, url.query)
            except (sqlite3.Error, OSError) as error:
                self.unavailable(error)

        def route_get(self, path, query):
            if path == "/healthz" and not self.public_request:
                self.send_json({"ok": state["status"]["ok"]})
            elif self.public_request and auth is None:
                self.send_json({"error": "authUnavailable"}, 503)
            elif path in ASSETS:
                file, content_type = ASSETS[path]
                self.send_body(file.read_bytes(), content_type)
            elif path == "/login" and auth:
                if auth.has_session(self.session()):
                    self.redirect("/")
                else:
                    self.send_page("auth.html")
            elif path in ("/", "/account", "/api/traffic"):
                if auth and not auth.has_session(self.session()):
                    if path == "/api/traffic":
                        self.send_json({"error": "signInRequired"}, 401)
                    else:
                        self.redirect("/login")
                elif path == "/api/traffic":
                    self.send_traffic(query)
                elif path == "/":
                    self.send_page("index.html")
                elif auth:
                    self.send_page("auth.html")
                else:
                    self.send_error(404)
            else:
                self.send_error(404)

        def do_POST(self):
            try:
                path = urlsplit(self.path).path
            except ValueError:
                self.send_error(400)
                return
            if not auth or path not in ("/login", "/account/password", "/logout"):
                self.send_error(404)
                return
            host = self.headers.get("Host")
            scheme = "https" if self.public_request else "http"
            if not host or self.headers.get("Origin") != f"{scheme}://{host}":
                self.send_json({"error": "requestRejected"}, 403)
                return
            try:
                self.route_post(path)
            except (sqlite3.Error, OSError, ValueError) as error:
                self.unavailable(error)

        def route_post(self, path):
            token = self.session()
            if path != "/login" and not auth.has_session(token):
                self.send_json({"error": "signInRequired"}, 401)
                return
            if path == "/logout":
                auth.logout(token)
                self.send_json({}, headers=(self.session_cookie(""),))
                return

            try:
                form = self.read_form()
            except ValueError:
                self.send_json({"error": "requestRejected"}, 400)
                return
            current = form.get("current_password", "")
            password = form.get("password", "")
            if path == "/account/password":
                if not valid_new_password(password):
                    self.send_json({"error": "passwordLength"}, 400)
                    return
                if password != form.get("confirmation"):
                    self.send_json({"error": "passwordMismatch"}, 400)
                    return
            self.authenticate(path, token, current, password)

        def read_form(self):
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_FORM_BYTES or self.headers.get_content_type() != "application/x-www-form-urlencoded":
                raise ValueError("Invalid form")
            self.connection.settimeout(5)
            body = self.rfile.read(size).decode("utf-8")
            fields = parse_qs(body, keep_blank_values=True, max_num_fields=6, errors="strict")
            if any(len(values) != 1 for values in fields.values()):
                raise ValueError("Duplicate form field")
            return {key: values[0] for key, values in fields.items()}

        def authenticate(self, path, token, current, password):
            if not attempts.workers.acquire(blocking=False):
                self.send_json({"error": "authBusy"}, 429, (("Retry-After", "1"),))
                return
            try:
                address = self.client_address[0]
                if self.public_request:
                    address = self.headers.get("X-Amnezia-Stats-Client", address)
                retry = attempts.reserve(address)
                if retry:
                    self.send_json({"error": "tooManyAttempts"}, 429, (("Retry-After", str(retry)),))
                    return
                signing_in = path == "/login"
                new_token = auth.login(password) if signing_in else auth.change_password(token, current, password)
                if new_token:
                    attempts.clear(address)
                    self.send_json({}, headers=(self.session_cookie(new_token),))
                else:
                    error = "wrongPassword" if signing_in else "wrongCurrentPassword"
                    self.send_json({"error": error}, 401)
            finally:
                attempts.workers.release()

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
            report = traffic_report(args.db, start, end, step, params.get("client", ""), options, chart_focus)
            report.update(state, hosts_enabled=args.hosts, auth_enabled=bool(auth))
            report["capture"] = observed_names.snapshot() if observed_names else {"state": "disabled"}
            report["sample_interval"] = args.interval
            self.send_json(report)

        def send_page(self, file):
            self.send_body((DASHBOARD / file).read_bytes(), "text/html")

        def send_json(self, data, status=200, headers=()):
            self.send_body(json.dumps(data).encode(), "application/json", status, headers)

        def unavailable(self, error):
            logging.warning("Dashboard request failed: %s", error)
            self.send_json({"error": "authUnavailable"}, 503)

        def send_body(self, body, content_type, status=200, headers=()):
            try:
                self.send_response(status)
                self.send_header("Content-Type", f"{content_type}; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
                for name, value in headers:
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)
            except (ConnectionError, TimeoutError):
                return

        def log_message(self, format, *values):
            logging.debug(format, *values)

        def end_headers(self):
            if auth and self.public_request:
                self.send_header("X-Amnezia-Stats-Auth", "1")
            super().end_headers()

    return DashboardHandler
