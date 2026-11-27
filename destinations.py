import ipaddress
import logging
import socket
import sqlite3
import time
from functools import lru_cache

from storage import database

SERVICE_DOMAINS = {
    "Instagram": ("instagram.com", "cdninstagram.com", "ig.me"),
    "YouTube": (
        "youtube.com", "youtu.be", "googlevideo.com", "ytimg.com", "youtube-nocookie.com",
        "youtubekids.com", "youtubeeducation.com", "youtubei.googleapis.com", "youtube.googleapis.com",
        "youtubeembeddedplayer.googleapis.com", "youtube-ui.l.google.com", "youtubei.l.google.com",
        "upload.video.google.com",
        "yt3.ggpht.com", "yt4.ggpht.com",
    ),
    "Google Drive": (
        "drive.google.com", "docs.google.com", "drive.googleapis.com", "drivefrontend-pa.googleapis.com",
        "docs.googleusercontent.com", "drive-thirdparty.googleusercontent.com",
    ),
    "Google Play": (
        "play.google.com", "play.googleapis.com", "android.clients.google.com", "play-fe.googleapis.com",
        "play-lh.googleusercontent.com", "play-fe.googleusercontent.com",
    ),
    "Google Maps": ("maps.google.com", "maps.googleapis.com", "maps.gstatic.com"),
    "Google Photos": ("photos.google.com", "photoslibrary.googleapis.com"),
    "Google Meet": ("meet.google.com",),
    "Gmail": ("gmail.com", "mail.google.com", "gmail.googleapis.com"),
    "Google Accounts": ("accounts.google.com", "oauth2.googleapis.com"),
    "Firebase Cloud Messaging": ("mtalk.google.com", "mtalk4.google.com")
    + tuple(f"alt{number}-mtalk.google.com" for number in range(1, 9)),
    "WhatsApp": ("whatsapp.com", "whatsapp.net", "wa.me", "whatsapp.fbsbx.com", "chat-e2ee-mini.facebook.com"),
    "Facebook": ("facebook.com", "fb.com", "fb.me", "fb.watch"),
    "Messenger": ("messenger.com", "m.me", "messengerkids.com"),
    "Threads": ("threads.net", "threads.com"),
    "TikTok": ("tiktok.com", "tiktokcdn.com", "tiktokv.com", "tiktokcdn-us.com", "tiktokv.us"),
    "Telegram": ("telegram.org", "t.me", "telegra.ph"),
    "Signal": ("signal.org", "signal.me", "signal.group", "signal.art", "signal.tube"),
    "Snapchat": ("snapchat.com", "sc-cdn.net"),
    "X": ("x.com", "twitter.com", "twimg.com", "t.co"),
    "Reddit": ("reddit.com", "redd.it", "redditstatic.com", "redditmedia.com"),
    "Pinterest": ("pinterest.com", "pinimg.com", "pin.it"),
    "Netflix": ("netflix.com", "nflxvideo.net", "nflximg.net", "nflximg.com", "nflxso.net", "nflxext.com"),
    "Spotify": ("spotify.com", "scdn.co", "spotifycdn.com", "spotifycdn.net", "spotify.map.fastly.net"),
    "Discord": ("discord.com", "discord.gg", "discordapp.com", "discordapp.net", "discord.media"),
    "Twitch": ("twitch.tv", "ttvnw.net", "twitchcdn.net", "jtvnw.net"),
    "Disney+": ("disneyplus.com", "disney-plus.net", "dssott.com"),
    "Prime Video": ("primevideo.com", "aiv-cdn.net"),
    "SoundCloud": ("soundcloud.com", "sndcdn.com"),
    "ChatGPT": ("chatgpt.com", "chat.openai.com", "oaistatic.com", "oaiusercontent.com", "oaistatsig.com"),
    "OpenAI": ("openai.com",),
    "Claude": ("claude.ai", "anthropic.com"),
    "Gemini": ("gemini.google.com", "generativelanguage.googleapis.com"),
    "Perplexity": ("perplexity.ai",),
    "GitHub": ("github.com", "githubassets.com", "githubusercontent.com"),
    "GitLab": ("gitlab.com",),
    "Steam": ("steampowered.com", "steamcommunity.com", "steamstatic.com", "steamcontent.com"),
    "Battle.net": ("battle.net", "blizzard.com"),
    "Blizzard network": ("as57976.net",),
    "Roblox": ("roblox.com", "rbxcdn.com"),
    "Epic Games": ("epicgames.com",),
    "Xbox": ("xbox.com", "xboxlive.com"),
    "PlayStation": ("playstation.com", "playstation.net"),
    "Microsoft Teams": ("teams.microsoft.com", "teams.cloud.microsoft"),
    "OneDrive": ("onedrive.com", "onedrive.live.com", "1drv.ms"),
    "SharePoint": ("sharepoint.com",),
    "Zoom": ("zoom.us", "zoom.com"),
    "Slack": ("slack.com", "slack-edge.com", "slack-msgs.com", "slack-files.com"),
    "Dropbox": ("dropbox.com", "dropboxusercontent.com", "dropboxstatic.com"),
    "iCloud": ("icloud.com", "icloud-content.com"),
    "Apple Music": ("music.apple.com", "audio.itunes.apple.com"),
    "App Store": ("apps.apple.com", "appstore.com"),
    "Apple Push": ("push.apple.com",),
    "Wikipedia": ("wikipedia.org",),
    "Wikimedia": ("wikimedia.org",),
    "Bing": ("bing.com",),
    "VKontakte": ("vk.com", "vkontakte.ru"),
    "VK Video": ("vkvideo.ru",),
    "OK": ("ok.ru", "odnoklassniki.ru"),
    "Rutube": ("rutube.ru",),
    "Kinopoisk": ("kinopoisk.ru",),
    "Dzen": ("dzen.ru",),
    "Yandex Music": ("music.yandex.ru", "music.yandex.com", "music.yandex.kz"),
    "Yandex Disk": ("disk.yandex.ru", "disk.yandex.com", "yadi.sk"),
    "Yandex Maps": ("maps.yandex.ru", "maps.yandex.com"),
    "Yandex Mail": ("mail.yandex.ru", "mail.yandex.com"),
    "Yandex": ("yandex.ru", "yandex.com", "ya.ru", "yandex.kz", "yandex.by"),
    "Avito": ("avito.ru", "avito.st"),
    "Ozon": ("ozon.ru", "ozone.ru", "ozonusercontent.com"),
    "Wildberries": ("wildberries.ru", "wb.ru", "wbbasket.ru"),
    "Google": ("www.google.com",),
    "Google infrastructure": (
        "1e100.net", "google.com", "googleusercontent.com", "gstatic.com", "googleapis.com",
        "ggpht.com", "gvt1.com", "gvt2.com", "googlehosted.com",
    ),
    "Meta infrastructure": (
        "graph.facebook.com", "graph-fallback.facebook.com", "c10r.facebook.com",
        "edge-mqtt.facebook.com", "edge-chat.facebook.com", "mqtt-mini.facebook.com",
    ),
}

DOMAIN_SERVICES = {
    domain: service for service, domains in SERVICE_DOMAINS.items() for domain in domains
}
META_SHARED_DOMAINS = {"facebook.com", "facebook.net", "fbcdn.net", "fbcdn.com", "fbsbx.com"}
META_HOST_PREFIXES = {
    "WhatsApp": ("whatsapp", "fna-whatsapp"),
    "Instagram": ("instagram", "fna-instagram", "ig-telegraph", "igcdn-photos", "instagramimages", "instagramstatic"),
    "Messenger": ("messenger",),
    "Threads": ("threads",),
}
META_EDGE_PREFIXES = ("edge-dgw-", "edge-star-", "edge-ig-dgw-")


def domain_matches(hostname, domain):
    return hostname == domain or hostname.endswith("." + domain)


@lru_cache(maxsize=4096)
def service_name(hostname):
    hostname = hostname.rstrip(".").lower()
    labels = hostname.split(".")
    if ".".join(labels[-2:]) in META_SHARED_DOMAINS:
        for service, prefixes in META_HOST_PREFIXES.items():
            if any(label == prefix or label.startswith(prefix + "-") for label in labels[:-2] for prefix in prefixes):
                return service
        if labels[0].startswith(META_EDGE_PREFIXES):
            return "Meta infrastructure"
    suffix = hostname
    while suffix:
        if suffix in DOMAIN_SERVICES:
            return DOMAIN_SERVICES[suffix]
        if suffix in META_SHARED_DOMAINS:
            return "Meta infrastructure"
        suffix = suffix.partition(".")[2]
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
