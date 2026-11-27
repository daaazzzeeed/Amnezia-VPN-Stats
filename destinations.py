import ipaddress
import logging
import socket
import sqlite3
import time

from storage import database

SERVICE_DOMAINS = {
    "Instagram": ("instagram.com", "cdninstagram.com"),
    "YouTube": ("youtube.com", "youtu.be", "googlevideo.com", "ytimg.com"),
    "WhatsApp": ("whatsapp.com", "whatsapp.net"),
    "Facebook": ("facebook.com", "fbsbx.com"),
    "Messenger": ("messenger.com",),
    "TikTok": ("tiktok.com", "tiktokcdn.com", "tiktokv.com"),
    "Telegram": ("telegram.org", "t.me", "telegra.ph"),
    "Netflix": ("netflix.com", "nflxvideo.net", "nflximg.net"),
    "Spotify": ("spotify.com", "scdn.co"),
    "Discord": ("discord.com", "discord.gg", "discordapp.com", "discordapp.net"),
    "Twitch": ("twitch.tv", "ttvnw.net"),
    "Google": ("1e100.net", "google.com", "googleusercontent.com", "gstatic.com"),
}


def domain_matches(hostname, domain):
    return hostname == domain or hostname.endswith("." + domain)


def service_name(hostname):
    if domain_matches(hostname, "fbcdn.net"):
        if any(label.startswith("instagram-") or label == "instagram" for label in hostname.split(".")):
            return "Instagram"
        return "Meta"
    for name, domains in SERVICE_DOMAINS.items():
        if any(domain_matches(hostname, domain) for domain in domains):
            return name
    return ""


def reverse_hostname(address):
    if not ipaddress.ip_address(address).is_global:
        return ""
    try:
        hostname = socket.gethostbyaddr(address)[0].rstrip(".").lower()
    except OSError:
        return ""
    if hostname == address or "." not in hostname:
        return ""
    return hostname


def resolve_destinations(path, stop):
    while not stop.is_set():
        now = int(time.time())
        addresses = []
        try:
            with database(path) as db:
                addresses = db.execute("""
                    SELECT traffic.host
                    FROM host_minutes AS traffic
                    LEFT JOIN destination_names AS names ON names.host = traffic.host
                    WHERE traffic.minute >= ? AND (names.expires IS NULL OR names.expires <= ?)
                    GROUP BY traffic.host
                    ORDER BY SUM(traffic.bytes) DESC
                    LIMIT 12
                """, (now - 86400, now)).fetchall()
            for (address,) in addresses:
                if stop.is_set():
                    return
                hostname = reverse_hostname(address)
                expires = int(time.time()) + (604800 if hostname else 21600)
                with database(path) as db:
                    db.execute("""
                        INSERT INTO destination_names (host, hostname, service, expires) VALUES (?, ?, ?, ?)
                        ON CONFLICT(host) DO UPDATE SET hostname=excluded.hostname,
                            service=excluded.service, expires=excluded.expires
                    """, (address, hostname, service_name(hostname), expires))
        except (sqlite3.Error, ValueError) as error:
            logging.warning("Destination lookup failed: %s", error)
        stop.wait(10 if addresses else 30)
