import ipaddress
import logging
import socket
import sqlite3
import time
from functools import lru_cache

from storage import database

SERVICE_DOMAINS = {
    "Instagram": ("instagram.com", "cdninstagram.com"),
    "YouTube": (
        "youtube.com", "youtu.be", "googlevideo.com", "ytimg.com", "youtube-nocookie.com",
        "youtubei.googleapis.com", "youtube.googleapis.com", "yt3.ggpht.com",
    ),
    "Google Drive": ("drive.google.com", "docs.google.com", "drive.googleapis.com"),
    "Google Play": ("play.google.com", "play.googleapis.com", "android.clients.google.com"),
    "Google Maps": ("maps.google.com", "maps.googleapis.com", "maps.gstatic.com"),
    "Google Photos": ("photos.google.com", "photoslibrary.googleapis.com"),
    "Google Meet": ("meet.google.com",),
    "Gmail": ("gmail.com", "mail.google.com", "gmail.googleapis.com"),
    "WhatsApp": ("whatsapp.com", "whatsapp.net"),
    "Facebook": ("facebook.com", "fbsbx.com"),
    "Messenger": ("messenger.com",),
    "TikTok": ("tiktok.com", "tiktokcdn.com", "tiktokv.com"),
    "Telegram": ("telegram.org", "t.me", "telegra.ph"),
    "Netflix": ("netflix.com", "nflxvideo.net", "nflximg.net"),
    "Spotify": ("spotify.com", "scdn.co"),
    "Discord": ("discord.com", "discord.gg", "discordapp.com", "discordapp.net"),
    "Twitch": ("twitch.tv", "ttvnw.net"),
    "Google": ("www.google.com",),
    "Google infrastructure": (
        "1e100.net", "google.com", "googleusercontent.com", "gstatic.com", "googleapis.com",
        "ggpht.com", "gvt1.com", "gvt2.com",
    ),
}


def domain_matches(hostname, domain):
    return hostname == domain or hostname.endswith("." + domain)


@lru_cache(maxsize=4096)
def service_name(hostname):
    if domain_matches(hostname, "fbcdn.net"):
        if any(label.startswith("instagram-") or label == "instagram" for label in hostname.split(".")):
            return "Instagram"
        return "Meta infrastructure"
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
