import logging
import shutil
import signal
import sqlite3
import threading
from http.server import ThreadingHTTPServer

from .auth import AuthStore, set_dashboard_password
from .collector import collect
from .resolver import resolve_destinations
from .settings import parse_args, read_labels
from .storage import initialize
from .web import handler_for


def stop_service(_signal, _frame):
    raise KeyboardInterrupt


def main():
    args = parse_args()
    auth = AuthStore(args.auth_db) if args.auth_db else None
    try:
        if args.set_password:
            set_dashboard_password(auth)
            print("Dashboard password saved.")
            return
        if auth:
            auth.password_record()
        labels = read_labels(args.labels)
    except (OSError, ValueError, sqlite3.Error) as error:
        raise SystemExit(str(error)) from error
    observed_names = None
    if args.capture_metadata:
        if not shutil.which(args.tcpdump_bin):
            raise SystemExit("Traffic metadata capture requires tcpdump on the host.")
        try:
            from .capture import capture_metadata
            from .observations import ObservedNames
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

    with ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(args, state, observed_names, auth)) as server:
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
