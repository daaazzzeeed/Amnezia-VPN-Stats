import argparse
import json
import logging
import random
import re
import sqlite3
import subprocess
import threading
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from hosts import read_flows, traffic_by_host

STATIC = Path(__file__).with_name("dashboard")
PERIODS = {"15m": 900, "1h": 3600, "6h": 21600, "12h": 43200, "24h": 86400, "7d": 604800}
CHART_STEPS = (60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 28800, 86400, 604800)
MAX_TIMESTAMP = 253402300740  # 9999-12-31 23:59 UTC
DEMO_CLIENTS = [
    {"id": "phone", "name": "Мой телефон", "address": "10.8.1.2"},
    {"id": "laptop", "name": "Ноутбук", "address": "10.8.1.3"},
    {"id": "tablet", "name": "Планшет", "address": "10.8.1.4"},
]
SERVICES = ("YouTube", "Instagram", "Telegram", "203.0.113.42")


def connect(path):
    connection = sqlite3.connect(path, timeout=5)
    connection.row_factory = sqlite3.Row
    return connection


def init_db(path):
    with closing(connect(path)) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS peers (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, address TEXT NOT NULL,
                handshake INTEGER NOT NULL, seen INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS minutes (
                peer TEXT NOT NULL, minute INTEGER NOT NULL,
                download INTEGER NOT NULL, upload INTEGER NOT NULL,
                active INTEGER NOT NULL,
                PRIMARY KEY (peer, minute)
            );
            CREATE INDEX IF NOT EXISTS minutes_time ON minutes(minute);
            CREATE TABLE IF NOT EXISTS host_minutes (
                peer TEXT NOT NULL, minute INTEGER NOT NULL, host TEXT NOT NULL,
                bytes INTEGER NOT NULL, active INTEGER NOT NULL,
                PRIMARY KEY (peer, minute, host)
            );
            CREATE INDEX IF NOT EXISTS host_minutes_time ON host_minutes(minute);
        """)


def read_awg(args, field):
    command = [args.awg_bin, "show", args.interface, field]
    if args.container:
        command = ["docker", "exec", args.container, *command]
    result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=5)
    return dict(line.split("\t", 1) for line in result.stdout.splitlines() if line)


def minute_slices(start, end, *volumes):
    elapsed = end - start
    for minute in range(start // 60 * 60, end, 60):
        left = max(start, minute) - start
        right = min(end, minute + 60) - start
        # Only the interval totals are known. Split across minute boundaries proportionally.
        parts = tuple(volume * right // elapsed - volume * left // elapsed for volume in volumes)
        yield minute, right - left, parts


def record_interval(db, peer, start, end, download, upload):
    for minute, seconds, (downloaded, uploaded) in minute_slices(start, end, download, upload):
        active = seconds if download or upload else 0
        db.execute("""
            INSERT INTO minutes VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(peer, minute) DO UPDATE SET
                download=download+excluded.download, upload=upload+excluded.upload,
                active=min(60, active+excluded.active)
        """, (peer, minute, downloaded, uploaded, active))


def record_hosts(db, start, end, totals):
    for (peer, host), total in totals.items():
        for minute, seconds, (volume,) in minute_slices(start, end, total):
            db.execute("""
                INSERT INTO host_minutes VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(peer, minute, host) DO UPDATE SET
                    bytes=bytes+excluded.bytes, active=min(60, active+excluded.active)
            """, (peer, minute, host, volume, seconds))


def collect(args, labels, state, stop):
    previous = {}
    previous_time = None
    last_cleanup = 0
    previous_flows = None
    previous_flow_time = None
    while not stop.is_set():
        started = time.monotonic()
        try:
            transfers = read_awg(args, "transfer")
            addresses = read_awg(args, "allowed-ips")
            handshakes = read_awg(args, "latest-handshakes")
            observed_at = int(time.time())
            elapsed = observed_at - previous_time if previous_time is not None else 0
            current = {peer: tuple(map(int, raw.split())) for peer, raw in transfers.items()}
            with closing(connect(args.db)) as db, db:
                for peer, (rx, tx) in current.items():
                    address = addresses.get(peer, "").replace("(none)", "")
                    first_ip = re.split(r"[,/\s]", address, maxsplit=1)[0]
                    name = labels.get(peer) or labels.get(first_ip) or first_ip or f"Клиент {peer[:8]}"
                    db.execute("""
                        INSERT INTO peers VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET name=excluded.name,
                            address=excluded.address, handshake=excluded.handshake, seen=excluded.seen
                    """, (peer, name, address, int(handshakes.get(peer, 0)), observed_at))
                    if not 0 < elapsed <= args.interval * 2 or peer not in previous:
                        continue
                    old_rx, old_tx = previous[peer]
                    if rx < old_rx or tx < old_tx:
                        continue
                    record_interval(db, peer, previous_time, observed_at, tx - old_tx, rx - old_rx)
                if observed_at - last_cleanup >= 3600:
                    cutoff = observed_at - args.retention_days * 86400
                    db.execute("DELETE FROM minutes WHERE minute < ?", (cutoff,))
                    db.execute("DELETE FROM host_minutes WHERE minute < ?", (cutoff,))
                    db.execute("DELETE FROM peers WHERE seen < ?", (cutoff,))
                    last_cleanup = observed_at
            if elapsed != 0 or previous_time is None:
                previous, previous_time = current, observed_at
            state["status"] = {"ok": True, "updated": observed_at, "message": ""}
        except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as error:
            previous, previous_time = {}, None
            old_status = state["status"]
            state["status"] = {
                "ok": False, "updated": old_status["updated"],
                "message": "Сборщик не смог прочитать данные AWG или записать замер.",
            }
            logging.warning("Ошибка сбора: %s", error)
        if args.hosts and state["status"]["ok"]:
            try:
                flows = read_flows(args, {peer: addresses.get(peer, "") for peer in previous})
                flow_time = int(time.time())
                if previous_flows is not None and 0 < flow_time - previous_flow_time <= args.interval * 2:
                    totals = traffic_by_host(previous_flows, flows)
                    if totals:
                        with closing(connect(args.db)) as db, db:
                            record_hosts(db, previous_flow_time, flow_time, totals)
                if flow_time != previous_flow_time:
                    previous_flows, previous_flow_time = flows, flow_time
                state["host_error"] = ""
            except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as error:
                previous_flows, previous_flow_time = None, None
                if isinstance(error, ValueError):
                    message = str(error)
                else:
                    message = "Не удалось прочитать потоки conntrack. Проверьте утилиту и права доступа."
                if state["host_error"] != message:
                    logging.warning("Ошибка учёта хостов: %s", error)
                state["host_error"] = message
        elif args.hosts:
            previous_flows, previous_flow_time = None, None
        stop.wait(max(0, args.interval - (time.monotonic() - started)))


def demo_rows(start, end, client_id):
    for index, peer in enumerate(DEMO_CLIENTS):
        if client_id not in ("", peer["id"]):
            continue
        factor = (1, 0.62, 0.25)[index]
        for minute in range(start, end, 60):
            rng = random.Random(minute + index * 19)
            hour = (minute // 3600 + 3) % 24
            cycle = (minute // 60 + 29 * index) % 97
            daytime = 0.2 if 2 <= hour < 8 else 1.0
            video = rng.uniform(0.5, 1.4) * (14 if 46 < cycle < 77 else 1.8)
            social = rng.uniform(0.2, 0.8) * (7 if 15 < cycle < 35 else 0.7)
            telegram = rng.random() * (2.2 if 10 < cycle < 18 else 0.4)
            other = rng.uniform(0.1, 1.1)
            if rng.random() < (0.25 + index * 0.1):
                continue
            volumes = [int(value * factor * daytime * 1048576) for value in (video, social, telegram, other)]
            active = rng.choice((15, 30, 45, 60))
            yield minute, sum(volumes), int(sum(volumes) * rng.uniform(0.04, 0.13)), active, volumes


def live_data(path, start, end, client_id, step):
    with closing(connect(path)) as db:
        db.execute("BEGIN")
        clients = [dict(row) for row in db.execute(
            "SELECT id, name, address, handshake, seen FROM peers ORDER BY name, id"
        )]
        rows = db.execute("""
            SELECT minute, SUM(download), SUM(upload), SUM(active)
            FROM minutes WHERE minute >= ? AND minute < ? AND (? = '' OR peer = ?)
            GROUP BY minute ORDER BY minute
        """, (start, end, client_id, client_id)).fetchall()
        filters = (start, end, client_id, client_id)
        totals = {}
        for order in ("bytes DESC, name", "active DESC, name"):
            top = db.execute(f"""
                SELECT host AS name, SUM(bytes) AS bytes, SUM(active) AS active
                FROM host_minutes WHERE minute >= ? AND minute < ? AND (? = '' OR peer = ?)
                GROUP BY host ORDER BY {order} LIMIT 10
            """, filters)
            totals.update((row["name"], dict(row)) for row in top)
        counted = 0
        host_rows = []
        chart_hosts = list(totals)[:4]
        if chart_hosts:
            counted = db.execute("""
                SELECT SUM(bytes) FROM host_minutes
                WHERE minute >= ? AND minute < ? AND (? = '' OR peer = ?)
            """, filters).fetchone()[0]
            placeholders = ", ".join("?" for _ in chart_hosts)
            host_rows = db.execute(f"""
                SELECT (minute - ?) / ? AS bucket, host, SUM(bytes)
                FROM host_minutes WHERE minute >= ? AND minute < ? AND (? = '' OR peer = ?)
                AND host IN ({placeholders}) GROUP BY bucket, host
            """, (start, step, *filters, *chart_hosts)).fetchall()
    return clients, ((*row, None) for row in rows), list(totals.values()), counted, chart_hosts, host_rows


def time_range(query, now):
    params = {key: values[0] for key, values in query.items()}
    fields = {"start", "end", "duration", "period"} & params.keys()
    if fields == {"start", "end"}:
        start, end = int(params["start"]), int(params["end"])
    elif fields in ({"duration"}, {"period"}, set()):
        duration = int(params["duration"]) if "duration" in fields else PERIODS.get(params.get("period", "24h"), 0)
        end = (now + 59) // 60 * 60
        start = end - duration
    else:
        raise ValueError("Выберите длительность или задайте начало и конец.")
    if not 0 <= start < end <= MAX_TIMESTAMP or start % 60 or end % 60:
        raise ValueError("Укажите корректный диапазон с точностью до минуты.")
    duration = end - start
    step = next((size for size in CHART_STEPS if duration <= size * 72), None)
    if step is None:
        days_per_column = (duration + 86400 * 72 - 1) // (86400 * 72)
        step = days_per_column * 86400
    return start, end, step


def dashboard_data(args, state, query, client_id, now):
    start, end, step = time_range(query, now)
    chart_hosts = list(SERVICES) if args.demo else []
    counted = 0
    service_totals = []
    host_rows = []
    demo_end = min(end, (now + 59) // 60 * 60)
    demo_start = max(start, (now + 59) // 60 * 60 - args.retention_days * 86400)
    if args.demo:
        clients = [dict(peer, handshake=now - (index + 1) * 37, seen=now)
                   for index, peer in enumerate(DEMO_CLIENTS)]
        rows = demo_rows(demo_start, demo_end, client_id)
        service_totals = [{"name": name, "bytes": 0, "active": 0} for name in SERVICES]
    else:
        clients, rows, service_totals, counted, chart_hosts, host_rows = live_data(args.db, start, end, client_id, step)
    series = [
        {"time": timestamp, "end": min(timestamp + step, end), "download": 0, "upload": 0,
         "services": [0] * len(chart_hosts), "observed": False}
        for timestamp in range(start, end, step)
    ]
    active_total = 0
    for minute, download, upload, active, volumes in rows:
        bucket = series[(minute - start) // step]
        bucket["observed"] = True
        bucket["download"] += download
        bucket["upload"] += upload
        active_total += active
        if volumes:
            assigned_upload = 0
            cumulative_volume = 0
            for index, volume in enumerate(volumes):
                cumulative_volume += volume
                cumulative_upload = upload * cumulative_volume // download
                combined = volume + cumulative_upload - assigned_upload
                assigned_upload = cumulative_upload
                bucket["services"][index] += combined
                service_totals[index]["bytes"] += combined
                if volume >= 104857:
                    service_totals[index]["active"] += active
    if args.demo:
        for bucket in series:
            bucket["observed"] = bucket["time"] < demo_end and bucket["end"] > demo_start and demo_start < demo_end
        counted = sum(row["bytes"] for row in service_totals)
        if demo_start >= demo_end:
            chart_hosts, service_totals = [], []
    else:
        positions = {host: index for index, host in enumerate(chart_hosts)}
        for bucket, host, volume in host_rows:
            series[bucket]["services"][positions[host]] = volume
    return {
        "demo": args.demo, "status": state["status"], "clients": clients,
        "start": start, "end": end, "step": step, "series": series, "active": active_total,
        "services": service_totals, "chart_hosts": chart_hosts, "host_bytes": counted,
        "hosts_enabled": args.hosts, "host_error": state["host_error"],
    }


def handler_for(args, state):
    class DashboardHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == "/api/traffic":
                query = parse_qs(url.query, keep_blank_values=True)
                peer = query.get("client", [""])[0]
                try:
                    body = json.dumps(dashboard_data(args, state, query, peer, int(time.time()))).encode()
                except ValueError:
                    self.send_error(400, "Invalid time range")
                    return
                except sqlite3.Error as error:
                    logging.warning("Ошибка чтения истории: %s", error)
                    self.send_error(503, "History unavailable")
                    return
                self.serve(body, "application/json")
                return
            assets = {
                "/": ("index.html", "text/html"),
                "/dashboard.css": ("dashboard.css", "text/css"),
                "/dashboard.js": ("dashboard.js", "text/javascript"),
            }
            if url.path not in assets:
                self.send_error(404)
                return
            filename, content_type = assets[url.path]
            self.serve((STATIC / filename).read_bytes(), content_type)

        def serve(self, body, content_type):
            self.send_response(200)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *values):
            logging.debug(format, *values)

    return DashboardHandler


def main():
    parser = argparse.ArgumentParser(description="Дашборд трафика AmneziaWG")
    parser.add_argument("--demo", action="store_true", help="показать демонстрационные данные без AWG")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", type=Path, default=Path("traffic.sqlite3"))
    parser.add_argument("--interface", default="awg0")
    parser.add_argument("--container", help="имя контейнера AWG, если используется Docker")
    parser.add_argument("--awg-bin", default="awg")
    parser.add_argument("--hosts", action="store_true", help="учитывать IP назначения по снимкам conntrack")
    parser.add_argument("--conntrack-bin", default="conntrack", help="путь к conntrack в пространстве AWG")
    parser.add_argument("--interval", type=int, default=15)
    parser.add_argument("--retention-days", type=int, default=30)
    parser.add_argument("--labels", type=Path, help="JSON-словарь: VPN-адрес или публичный ключ → имя")
    args = parser.parse_args()
    if not 1 <= args.interval <= 60 or args.retention_days < 7:
        parser.error("интервал должен быть от 1 до 60 секунд, срок хранения — от 7 дней")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    labels = {}
    if args.labels and not args.demo:
        try:
            labels = json.loads(args.labels.read_text(encoding="utf-8"))
            if not isinstance(labels, dict) or not all(isinstance(name, str) for name in labels.values()):
                raise ValueError("ожидается JSON-словарь со строковыми именами")
        except (OSError, ValueError) as error:
            parser.error(str(error))
    if not args.demo:
        init_db(args.db)
    state = {"status": {"ok": args.demo, "updated": 0, "message": ""}, "host_error": ""}
    stop = threading.Event()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(args, state))
    worker = None
    if not args.demo:
        worker = threading.Thread(target=collect, args=(args, labels, state, stop), daemon=True)
        worker.start()
    print(f"http://127.0.0.1:{server.server_port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        if worker:
            worker.join(timeout=6)


if __name__ == "__main__":
    main()
