import ipaddress
import logging
import socket
import sqlite3
import time

from .services import service_name
from .storage import database
from .protocols.hostname import normalize_hostname

PTR_TTL = 7 * 86400
NO_PTR_TTL = 6 * 3600
RETRY_TTL = 5 * 60


def reverse_hostname(address):
    if not ipaddress.ip_address(address).is_global:
        return "", NO_PTR_TTL
    try:
        hostname = normalize_hostname(socket.gethostbyaddr(address)[0])
    except socket.herror as error:
        return "", NO_PTR_TTL if error.errno in (1, 4) else RETRY_TTL
    except OSError:
        return "", RETRY_TTL
    if hostname == address:
        hostname = ""
    return hostname, PTR_TTL if hostname else NO_PTR_TTL


def resolve_destinations(path, stop):
    while not stop.is_set():
        now = int(time.time())
        addresses = []
        try:
            with database(path) as db:
                addresses = db.execute("""
                    WITH traffic AS (
                        SELECT host, bytes FROM host_minutes WHERE minute >= ?
                        UNION ALL
                        SELECT host, download + upload FROM destination_minutes
                        WHERE minute >= ? AND hostname = ''
                    )
                    SELECT traffic.host FROM traffic
                    LEFT JOIN destination_names AS names ON names.host = traffic.host
                    WHERE names.expires IS NULL OR names.expires <= ?
                    GROUP BY traffic.host
                    ORDER BY SUM(traffic.bytes) DESC
                    LIMIT 12
                """, (now - 86400, now - 86400, now)).fetchall()
            for (address,) in addresses:
                if stop.is_set():
                    return
                hostname, ttl = reverse_hostname(address)
                expires = int(time.time()) + ttl
                with database(path) as db:
                    db.execute("""
                        INSERT INTO destination_names (host, hostname, service, expires) VALUES (?, ?, ?, ?)
                        ON CONFLICT(host) DO UPDATE SET hostname=excluded.hostname,
                            service=excluded.service, expires=excluded.expires
                    """, (address, hostname, service_name(hostname), expires))
        except (sqlite3.Error, ValueError) as error:
            logging.warning("Destination lookup failed: %s", error)
        stop.wait(10 if addresses else 30)
