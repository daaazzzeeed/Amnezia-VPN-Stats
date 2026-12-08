import json
import logging
import sqlite3
import time
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from threading import BoundedSemaphore
from urllib.parse import parse_qs, parse_qsl, urlsplit

from .auth import LoginAttempts, SESSION_SECONDS, valid_new_password
from .destination_report import ranking_options
from .gemini import configured_model, review_rest
from .insights import insights_report, report_timezone
from .periods import time_range
from .reports import traffic_report

DASHBOARD = Path(__file__).resolve().parents[1] / "dashboard"
CONTENT_TYPES = {".css": "text/css", ".js": "text/javascript"}
PAGES = {"/": "index.html", "/login": "auth.html", "/account": "auth.html"}
REPORT_PATHS = ("/api/traffic", "/api/insights")
AUTH_ACTIONS = ("/login", "/account/password", "/logout", "/api/rest-review")
MAX_FORM_BYTES = 16384


def handler_for(args, state, observed_names, auth=None):
    attempts = LoginAttempts()
    review_worker = BoundedSemaphore()
    model = configured_model() if auth else ""
    pages = PAGES if auth else {"/": PAGES["/"]}

    class DashboardHandler(BaseHTTPRequestHandler):
        @property
        def public(self):
            return getattr(self, "headers", {}).get("X-Forwarded-Proto") == "https"

        @property
        def cookie_name(self):
            return "__Host-amnezia_session" if self.public else "amnezia_session"

        def session(self):
            try:
                cookie = SimpleCookie(self.headers.get("Cookie", "")).get(self.cookie_name)
            except CookieError:
                return ""
            token = cookie.value if cookie else ""
            return token if len(token) == 43 and token.isascii() else ""

        def send_session(self, token):
            cookie = SimpleCookie()
            cookie[self.cookie_name] = token
            cookie[self.cookie_name].update({
                "path": "/", "httponly": True, "secure": self.public, "samesite": "Strict",
                "max-age": SESSION_SECONDS if token else 0,
            })
            self.send_json({}, headers=(("Set-Cookie", cookie[self.cookie_name].OutputString()),))

        def do_GET(self):
            self.dispatch(self.read)

        def do_POST(self):
            self.dispatch(self.write)

        def dispatch(self, route):
            try:
                url = urlsplit(self.path)
            except ValueError:
                self.send_error(400)
                return
            try:
                route(url)
            except (OSError, sqlite3.Error, ValueError) as error:
                logging.warning("Dashboard request failed: %s", error)
                self.send_json({"error": "authUnavailable"}, 503)

        def read(self, url):
            path = url.path
            if self.public and auth is None:
                self.send_json({"error": "authUnavailable"}, 503)
                return
            if path == "/healthz" and not self.public:
                self.send_json({"ok": state["status"]["ok"]})
                return
            asset = DASHBOARD / path.removeprefix("/")
            if asset.parent == DASHBOARD and asset.suffix in CONTENT_TYPES and asset.is_file():
                self.send_body(asset.read_bytes(), CONTENT_TYPES[asset.suffix])
                return
            if path not in pages and path not in REPORT_PATHS:
                self.send_error(404)
                return

            signed_in = auth is None or auth.has_session(self.session())
            if path == "/login" and signed_in:
                self.redirect("./")
            elif path != "/login" and not signed_in:
                if path in REPORT_PATHS:
                    self.send_json({"error": "signInRequired"}, 401)
                else:
                    self.redirect("login")
            elif path in REPORT_PATHS:
                self.send_report(path, url.query)
            else:
                self.send_body((DASHBOARD / pages[path]).read_bytes(), "text/html")

        def write(self, url):
            path = url.path
            if auth is None or path not in AUTH_ACTIONS:
                self.send_error(404)
                return
            scheme = "https" if self.public else "http"
            host = self.headers.get("Host")
            if not host or self.headers.get("Origin") != f"{scheme}://{host}":
                self.send_json({"error": "requestRejected"}, 403)
                return

            token = self.session()
            if path != "/login" and not auth.has_session(token):
                self.send_json({"error": "signInRequired"}, 401)
                return
            if path == "/logout":
                auth.logout(token)
                self.send_session("")
                return

            try:
                form = self.read_form()
            except ValueError:
                self.send_json({"error": "requestRejected"}, 400)
                return
            if path == "/api/rest-review":
                self.send_rest_review(form)
                return
            password = form.get("password", "")
            if path == "/login":
                self.authenticate(lambda: auth.login(password), "wrongPassword")
            elif not valid_new_password(password):
                self.send_json({"error": "passwordLength"}, 400)
            elif password != form.get("confirmation"):
                self.send_json({"error": "passwordMismatch"}, 400)
            else:
                current = form.get("current_password", "")
                self.authenticate(lambda: auth.change_password(token, current, password), "wrongCurrentPassword")

        def read_form(self):
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_FORM_BYTES or self.headers.get_content_type() != "application/x-www-form-urlencoded":
                raise ValueError("Invalid form")
            self.connection.settimeout(5)
            body = self.rfile.read(size).decode("utf-8")
            fields = parse_qsl(body, keep_blank_values=True, max_num_fields=6, errors="strict")
            form = dict(fields)
            if len(form) != len(fields):
                raise ValueError("Duplicate form field")
            return form

        def authenticate(self, verify, wrong_password):
            if not attempts.workers.acquire(blocking=False):
                self.send_json({"error": "authBusy"}, 429, (("Retry-After", "1"),))
                return
            try:
                address = self.client_address[0]
                if self.public:
                    address = self.headers.get("X-Forwarded-For", address).split(",")[-1].strip()
                retry = attempts.reserve(address)
                if retry:
                    self.send_json({"error": "tooManyAttempts"}, 429, (("Retry-After", str(retry)),))
                elif token := verify():
                    attempts.clear(address)
                    self.send_session(token)
                else:
                    self.send_json({"error": wrong_password}, 401)
            finally:
                attempts.workers.release()

        def send_report(self, path, query):
            params = {key: values[0] for key, values in parse_qs(query, keep_blank_values=True).items()}
            client = params.get("client", "")
            try:
                start, end, step = time_range(params, int(time.time()))
                if path == "/api/insights":
                    zone = report_timezone(params.get("tz", "UTC"))
                else:
                    options = ranking_options(params)
                    chart_focus = params.get("destination", "").strip()
                    if len(chart_focus) > 253:
                        raise ValueError("Invalid chart destination")
            except ValueError as error:
                self.send_error(400, str(error))
                return
            if path == "/api/insights":
                report = insights_report(args.db, start, end, client, zone, args.hosts)
                report["gemini_enabled"] = bool(model)
            else:
                report = traffic_report(args.db, start, end, step, client, options, chart_focus)
                report["capture"] = observed_names.snapshot() if observed_names else {"state": "disabled"}
            report.update(state, hosts_enabled=args.hosts, auth_enabled=bool(auth), sample_interval=args.interval)
            self.send_json(report)

        def send_rest_review(self, form):
            if not model:
                self.send_json({"error": "insightsAiUnavailable"}, 503)
                return
            try:
                start, end, _ = time_range(form, int(time.time()))
                zone = report_timezone(form.get("tz", "UTC"))
                client = form.get("client", "")
                if not client or len(client) > 253:
                    raise ValueError("Select a client")
            except ValueError:
                self.send_json({"error": "requestRejected"}, 400)
                return
            if not review_worker.acquire(blocking=False):
                self.send_json({"error": "insightsAiBusy"}, 429)
                return
            try:
                self.send_json(review_rest(args.db, start, end, client, zone, model))
            except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
                logging.warning("Gemini rest review failed (%s)", type(error).__name__)
                self.send_json({"error": "insightsAiUnavailable"}, 503)
            finally:
                review_worker.release()

        def redirect(self, location):
            self.send_body(b"", "text/plain", 303, (("Location", location),))

        def send_json(self, data, status=200, headers=()):
            self.send_body(json.dumps(data).encode(), "application/json", status, headers)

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

        def end_headers(self):
            if auth and self.public:
                self.send_header("X-Amnezia-Stats-Auth", "1")
            super().end_headers()

        def log_message(self, format, *values):
            logging.debug(format, *values)

    return DashboardHandler
