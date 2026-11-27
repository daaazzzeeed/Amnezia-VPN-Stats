import sqlite3
from contextlib import contextmanager


@contextmanager
def database(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize(path):
    with database(path) as db:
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
            CREATE TABLE IF NOT EXISTS destination_names (
                host TEXT PRIMARY KEY, hostname TEXT NOT NULL,
                service TEXT NOT NULL, expires INTEGER NOT NULL
            );
        """)


def save_peers(db, clients, timestamp):
    db.executemany("""
        INSERT INTO peers (id, name, address, handshake, seen) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET name=excluded.name, address=excluded.address,
            handshake=excluded.handshake, seen=excluded.seen
    """, ((key, peer.name, peer.address, peer.handshake, timestamp) for key, peer in clients.items()))


def split_by_minute(start, end, *counts):
    duration = end - start
    first_minute = start // 60 * 60
    for minute in range(first_minute, end, 60):
        left = max(start, minute) - start
        right = min(end, minute + 60) - start
        portions = tuple(count * right // duration - count * left // duration for count in counts)
        yield minute, right - left, portions


def save_traffic(db, peer, start, end, download, upload):
    has_traffic = bool(download or upload)
    rows = (
        (peer, minute, received, sent, seconds if has_traffic else 0)
        for minute, seconds, (received, sent) in split_by_minute(start, end, download, upload)
    )
    db.executemany("""
        INSERT INTO minutes (peer, minute, download, upload, active) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(peer, minute) DO UPDATE SET download=download+excluded.download,
            upload=upload+excluded.upload, active=min(60, active+excluded.active)
    """, rows)


def save_host_traffic(db, totals, start, end):
    rows = (
        (peer, minute, host, volume, seconds)
        for (peer, host), total in totals.items()
        for minute, seconds, (volume,) in split_by_minute(start, end, total)
    )
    db.executemany("""
        INSERT INTO host_minutes (peer, minute, host, bytes, active) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(peer, minute, host) DO UPDATE SET
            bytes=bytes+excluded.bytes, active=min(60, active+excluded.active)
    """, rows)


def delete_old_history(db, cutoff):
    db.execute("DELETE FROM minutes WHERE minute < ?", (cutoff,))
    db.execute("DELETE FROM host_minutes WHERE minute < ?", (cutoff,))
    db.execute("DELETE FROM destination_names WHERE expires < ?", (cutoff,))
    db.execute("DELETE FROM peers WHERE seen < ?", (cutoff,))
